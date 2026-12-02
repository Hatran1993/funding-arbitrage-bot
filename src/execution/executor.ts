import { randomUUID } from "node:crypto";

import { findOpportunities, isActionable, type StrategyConfig } from "../domain/strategy.js";
import type {
  ArbOpportunity,
  ArbPosition,
  ExchangeId,
  FeeSchedule,
  FundingRate,
  OrderResult,
} from "../domain/types.js";
import type { ExchangeAdapter } from "../ports/exchange.js";
import { evaluateRisk, type RiskLimits } from "./risk.js";

export interface ExecutorConfig {
  strategy: StrategyConfig;
  risk: RiskLimits;
  dryRun: boolean;
}

export interface ScanResult {
  rates: FundingRate[];
  opportunities: ArbOpportunity[];
  actionable: ArbOpportunity[];
}

export interface OpenArbResult {
  dryRun: boolean;
  opportunity: ArbOpportunity;
  position?: ArbPosition;
  longOrder?: OrderResult;
  shortOrder?: OrderResult;
  rejectedReason?: string;
}

export interface CloseArbResult {
  dryRun: boolean;
  position: ArbPosition;
  longOrder?: OrderResult;
  shortOrder?: OrderResult;
  rejectedReason?: string;
}

/**
 * Orchestrates scan → risk → dual-leg open/close against exchange adapters.
 * In dry-run mode, no orders are placed; a synthetic position is recorded.
 */
export class ArbExecutor {
  private readonly adapters: Map<ExchangeId, ExchangeAdapter>;
  private openPositions: ArbPosition[] = [];

  constructor(
    adapters: ExchangeAdapter[],
    private readonly config: ExecutorConfig,
  ) {
    this.adapters = new Map(adapters.map((a) => [a.id, a]));
  }

  getOpenPositions(): readonly ArbPosition[] {
    return this.openPositions;
  }

  async scan(): Promise<ScanResult> {
    const rates = (
      await Promise.all(
        [...this.adapters.values()].map((a) =>
          a.getFundingRates(this.config.strategy.symbols),
        ),
      )
    ).flat();

    const feesEntries = await Promise.all(
      [...this.adapters.values()].map(
        async (a) => [a.id, await a.getFees()] as [ExchangeId, FeeSchedule],
      ),
    );
    const feesByExchange = Object.fromEntries(feesEntries) as Record<
      ExchangeId,
      FeeSchedule
    >;

    const opportunities = findOpportunities(
      rates,
      feesByExchange,
      this.config.strategy,
    );
    const actionable = opportunities.filter((o) =>
      isActionable(o, this.config.strategy.minNetEdge),
    );

    return { rates, opportunities, actionable };
  }

  async openBest(): Promise<OpenArbResult | null> {
    const { actionable } = await this.scan();
    if (actionable.length === 0) {
      return null;
    }
    return this.openArb(actionable[0]!);
  }

  async openArb(opportunity: ArbOpportunity): Promise<OpenArbResult> {
    const balances = (
      await Promise.all([...this.adapters.values()].map((a) => a.getBalances()))
    ).flat();
    const positions = (
      await Promise.all([...this.adapters.values()].map((a) => a.getPositions()))
    ).flat();

    const decision = evaluateRisk({
      opportunity,
      balances,
      openArbs: this.openPositions,
      positions,
      limits: this.config.risk,
    });

    if (!decision.ok) {
      return {
        dryRun: this.config.dryRun,
        opportunity,
        rejectedReason: decision.reason,
      };
    }

    const sized = decision.sizedOpportunity;
    const longAdapter = this.requireAdapter(sized.longExchange);
    const shortAdapter = this.requireAdapter(sized.shortExchange);

    // Convert quote notional to base size using average mark.
    const mid =
      (sized.longMarkPrice + sized.shortMarkPrice) / 2 || sized.longMarkPrice;
    const baseSize = mid > 0 ? sized.suggestedSize / mid : 0;
    if (baseSize <= 0) {
      return {
        dryRun: this.config.dryRun,
        opportunity: sized,
        rejectedReason: "invalid mark price for sizing",
      };
    }

    if (this.config.dryRun) {
      const position: ArbPosition = {
        id: `dry-${randomUUID()}`,
        symbol: sized.symbol,
        longExchange: sized.longExchange,
        shortExchange: sized.shortExchange,
        size: sized.suggestedSize,
        openedAtMs: Date.now(),
        longEntryPrice: sized.longMarkPrice,
        shortEntryPrice: sized.shortMarkPrice,
        status: "open",
      };
      this.openPositions.push(position);
      return { dryRun: true, opportunity: sized, position };
    }

    const [longOrder, shortOrder] = await Promise.all([
      longAdapter.placeOrder({
        symbol: sized.symbol,
        side: "long",
        size: baseSize,
        type: "market",
      }),
      shortAdapter.placeOrder({
        symbol: sized.symbol,
        side: "short",
        size: baseSize,
        type: "market",
      }),
    ]);

    if (longOrder.status === "rejected" || shortOrder.status === "rejected") {
      // Best-effort unwind of the successful leg.
      await this.unwindPartial(longOrder, shortOrder, sized.symbol, baseSize);
      return {
        dryRun: false,
        opportunity: sized,
        longOrder,
        shortOrder,
        rejectedReason: "one or both legs rejected",
      };
    }

    const position: ArbPosition = {
      id: randomUUID(),
      symbol: sized.symbol,
      longExchange: sized.longExchange,
      shortExchange: sized.shortExchange,
      size: sized.suggestedSize,
      openedAtMs: Date.now(),
      longEntryPrice: longOrder.avgPrice,
      shortEntryPrice: shortOrder.avgPrice,
      status: "open",
    };
    this.openPositions.push(position);

    return { dryRun: false, opportunity: sized, position, longOrder, shortOrder };
  }

  async closeArb(positionId: string): Promise<CloseArbResult> {
    const position = this.openPositions.find((p) => p.id === positionId);
    if (!position || position.status !== "open") {
      return {
        dryRun: this.config.dryRun,
        position: position ?? {
          id: positionId,
          symbol: "?",
          longExchange: "hyperliquid",
          shortExchange: "risex",
          size: 0,
          openedAtMs: 0,
          longEntryPrice: 0,
          shortEntryPrice: 0,
          status: "closed",
        },
        rejectedReason: "position not found or not open",
      };
    }

    position.status = "closing";
    const mid =
      (position.longEntryPrice + position.shortEntryPrice) / 2 ||
      position.longEntryPrice;
    const baseSize = mid > 0 ? position.size / mid : 0;

    if (this.config.dryRun) {
      position.status = "closed";
      return { dryRun: true, position };
    }

    const longAdapter = this.requireAdapter(position.longExchange);
    const shortAdapter = this.requireAdapter(position.shortExchange);

    const [longOrder, shortOrder] = await Promise.all([
      longAdapter.placeOrder({
        symbol: position.symbol,
        side: "short",
        size: baseSize,
        type: "market",
        reduceOnly: true,
      }),
      shortAdapter.placeOrder({
        symbol: position.symbol,
        side: "long",
        size: baseSize,
        type: "market",
        reduceOnly: true,
      }),
    ]);

    if (longOrder.status === "rejected" || shortOrder.status === "rejected") {
      position.status = "open";
      return {
        dryRun: false,
        position,
        longOrder,
        shortOrder,
        rejectedReason: "close leg rejected",
      };
    }

    position.status = "closed";
    return { dryRun: false, position, longOrder, shortOrder };
  }

  private requireAdapter(id: ExchangeId): ExchangeAdapter {
    const adapter = this.adapters.get(id);
    if (!adapter) {
      throw new Error(`no adapter registered for ${id}`);
    }
    return adapter;
  }

  private async unwindPartial(
    longOrder: OrderResult,
    shortOrder: OrderResult,
    symbol: string,
    baseSize: number,
  ): Promise<void> {
    try {
      if (longOrder.status === "filled" && shortOrder.status === "rejected") {
        const adapter = this.requireAdapter(longOrder.exchange);
        await adapter.placeOrder({
          symbol,
          side: "short",
          size: baseSize,
          type: "market",
          reduceOnly: true,
        });
      } else if (
        shortOrder.status === "filled" &&
        longOrder.status === "rejected"
      ) {
        const adapter = this.requireAdapter(shortOrder.exchange);
        await adapter.placeOrder({
          symbol,
          side: "long",
          size: baseSize,
          type: "market",
          reduceOnly: true,
        });
      }
    } catch {
      // Leave residual risk visible to the operator via rejectedReason.
    }
  }
}
