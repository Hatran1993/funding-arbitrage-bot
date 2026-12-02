import { randomUUID } from "node:crypto";

import type {
  Balance,
  CanonicalSymbol,
  ExchangeId,
  FeeSchedule,
  FundingRate,
  OrderRequest,
  OrderResult,
  Position,
  Side,
} from "../domain/types.js";
import type { ExchangeAdapter } from "../ports/exchange.js";
import { fromNativeSymbol, toNativeSymbol } from "./symbol-map.js";

export interface MockMarketState {
  rate: number;
  markPrice: number;
  nextFundingTimeMs?: number;
}

/**
 * In-memory exchange used by unit/integration tests and dry-run demos.
 * No network calls. State is mutable for scenario setup.
 */
export class MockExchangeAdapter implements ExchangeAdapter {
  readonly markets = new Map<CanonicalSymbol, MockMarketState>();
  balances: Balance[] = [];
  positions: Position[] = [];
  orders: OrderResult[] = [];
  /** When set, the next placeOrder call with matching side is rejected. */
  rejectNext: Side | "any" | null = null;
  fees: FeeSchedule = { takerFeeRate: 0.0005, makerFeeRate: 0.0002 };

  constructor(
    readonly id: ExchangeId,
    markets: Record<CanonicalSymbol, MockMarketState> = {},
  ) {
    for (const [symbol, state] of Object.entries(markets)) {
      this.markets.set(symbol, state);
    }
  }

  toNativeSymbol(symbol: CanonicalSymbol): string {
    return toNativeSymbol(this.id, symbol);
  }

  fromNativeSymbol(native: string): CanonicalSymbol {
    return fromNativeSymbol(this.id, native);
  }

  setBalance(asset: string, available: number, total = available): void {
    this.balances = this.balances.filter(
      (b) => !(b.exchange === this.id && b.asset === asset),
    );
    this.balances.push({
      exchange: this.id,
      asset,
      available,
      total,
    });
  }

  async getFundingRates(symbols?: CanonicalSymbol[]): Promise<FundingRate[]> {
    const now = Date.now();
    const entries = [...this.markets.entries()].filter(
      ([symbol]) => !symbols || symbols.length === 0 || symbols.includes(symbol),
    );
    return entries.map(([symbol, state]) => ({
      exchange: this.id,
      symbol,
      rate: state.rate,
      nextFundingTimeMs: state.nextFundingTimeMs ?? now + 3_600_000,
      markPrice: state.markPrice,
      fetchedAtMs: now,
    }));
  }

  async getPositions(symbols?: CanonicalSymbol[]): Promise<Position[]> {
    return this.positions.filter(
      (p) => !symbols || symbols.length === 0 || symbols.includes(p.symbol),
    );
  }

  async getBalances(): Promise<Balance[]> {
    return [...this.balances];
  }

  async placeOrder(order: OrderRequest): Promise<OrderResult> {
    const market = this.markets.get(order.symbol);
    const mark = market?.markPrice ?? order.price ?? 0;

    if (
      this.rejectNext === "any" ||
      (this.rejectNext !== null && this.rejectNext === order.side)
    ) {
      this.rejectNext = null;
      const rejected: OrderResult = {
        exchange: this.id,
        orderId: randomUUID(),
        clientOrderId: order.clientOrderId,
        symbol: order.symbol,
        side: order.side,
        size: order.size,
        filledSize: 0,
        avgPrice: 0,
        status: "rejected",
        fee: 0,
        timestampMs: Date.now(),
      };
      this.orders.push(rejected);
      return rejected;
    }

    const notional = order.size * mark;
    const fee = notional * this.fees.takerFeeRate;
    const result: OrderResult = {
      exchange: this.id,
      orderId: randomUUID(),
      clientOrderId: order.clientOrderId,
      symbol: order.symbol,
      side: order.side,
      size: order.size,
      filledSize: order.size,
      avgPrice: mark,
      status: "filled",
      fee,
      timestampMs: Date.now(),
    };
    this.orders.push(result);
    this.applyFill(order, mark);
    return result;
  }

  async cancelOrder(_orderId: string): Promise<void> {
    // no-op for mock fills (immediate)
  }

  async getFees(): Promise<FeeSchedule> {
    return { ...this.fees };
  }

  private applyFill(order: OrderRequest, mark: number): void {
    if (order.reduceOnly) {
      this.positions = this.positions.filter((p) => p.symbol !== order.symbol);
      return;
    }

    const existing = this.positions.find((p) => p.symbol === order.symbol);
    if (existing) {
      existing.side = order.side;
      existing.size = order.size;
      existing.entryPrice = mark;
      return;
    }

    this.positions.push({
      exchange: this.id,
      symbol: order.symbol,
      side: order.side,
      size: order.size,
      entryPrice: mark,
      unrealizedPnl: 0,
      leverage: 1,
    });
  }
}
