import type {
  Balance,
  CanonicalSymbol,
  FeeSchedule,
  FundingRate,
  OrderRequest,
  OrderResult,
  Position,
  Side,
} from "../domain/types.js";
import type {
  ExchangeAdapter,
  ExchangeCredentials,
  HttpTransport,
} from "../ports/exchange.js";
import { fromNativeSymbol, toNativeSymbol } from "./symbol-map.js";

/**
 * Hyperliquid adapter.
 *
 * Live calls go through the injected `HttpTransport` (defaults to fetch).
 * Tests inject a stub transport so no real network is used.
 *
 * API shapes follow Hyperliquid's info/exchange JSON-RPC style endpoints:
 * - POST /info { type: "metaAndAssetCtxs" } for funding + marks
 * - POST /info { type: "clearinghouseState", user } for balances/positions
 * - POST /exchange for signed orders (signing left to a future live path)
 */
export class HyperliquidAdapter implements ExchangeAdapter {
  readonly id = "hyperliquid" as const;
  private readonly transport: HttpTransport;
  private readonly apiUrl: string;
  private readonly walletAddress?: string;

  constructor(
    credentials: ExchangeCredentials,
    transport: HttpTransport = fetch,
  ) {
    this.transport = transport;
    this.apiUrl = credentials.apiUrl.replace(/\/$/, "");
    this.walletAddress = credentials.walletAddress;
  }

  toNativeSymbol(symbol: CanonicalSymbol): string {
    return toNativeSymbol(this.id, symbol);
  }

  fromNativeSymbol(native: string): CanonicalSymbol {
    return fromNativeSymbol(this.id, native);
  }

  async getFundingRates(symbols?: CanonicalSymbol[]): Promise<FundingRate[]> {
    const body = { type: "metaAndAssetCtxs" };
    const raw = await this.postJson<[HyperliquidMeta, HyperliquidAssetCtx[]]>(
      "/info",
      body,
    );
    const [meta, ctxs] = raw;
    const now = Date.now();
    const rates: FundingRate[] = [];

    for (let i = 0; i < meta.universe.length; i++) {
      const asset = meta.universe[i]!;
      const ctx = ctxs[i];
      if (!ctx) continue;
      const symbol = this.fromNativeSymbol(asset.name);
      if (symbols && symbols.length > 0 && !symbols.includes(symbol)) continue;

      rates.push({
        exchange: this.id,
        symbol,
        rate: Number(ctx.funding),
        nextFundingTimeMs: now + 3_600_000,
        markPrice: Number(ctx.markPx),
        fetchedAtMs: now,
      });
    }
    return rates;
  }

  async getPositions(symbols?: CanonicalSymbol[]): Promise<Position[]> {
    const state = await this.clearinghouse();
    const positions: Position[] = [];
    for (const ap of state.assetPositions) {
      const size = Number(ap.position.szi);
      if (size === 0) continue;
      const symbol = this.fromNativeSymbol(ap.position.coin);
      if (symbols && symbols.length > 0 && !symbols.includes(symbol)) {
        continue;
      }
      const side: Side = size > 0 ? "long" : "short";
      positions.push({
        exchange: this.id,
        symbol,
        side,
        size: Math.abs(size),
        entryPrice: Number(ap.position.entryPx),
        unrealizedPnl: Number(ap.position.unrealizedPnl),
        leverage: Number(ap.position.leverage?.value ?? 1),
      });
    }
    return positions;
  }

  async getBalances(): Promise<Balance[]> {
    const state = await this.clearinghouse();
    const total = Number(state.marginSummary.accountValue);
    const used = Number(state.marginSummary.totalMarginUsed);
    return [
      {
        exchange: this.id,
        asset: "USDC",
        available: Math.max(0, total - used),
        total,
      },
    ];
  }

  async placeOrder(order: OrderRequest): Promise<OrderResult> {
    // Live signing is intentionally out of scope for the offline-first core.
    // The exchange endpoint is still invoked so transport stubs can assert payloads.
    const native = this.toNativeSymbol(order.symbol);
    const isBuy = order.side === "long";
    const payload = {
      action: {
        type: "order",
        orders: [
          {
            a: native,
            b: isBuy,
            s: String(order.size),
            r: Boolean(order.reduceOnly),
            t: { limit: { tif: "Ioc" } },
            p: order.price !== undefined ? String(order.price) : undefined,
          },
        ],
      },
    };

    const response = await this.postJson<HyperliquidOrderResponse>(
      "/exchange",
      payload,
    );
    const status = response.status === "ok" ? "filled" : "rejected";
    const filled = response.response?.data?.statuses?.[0]?.filled;

    return {
      exchange: this.id,
      orderId: filled?.oid ?? "unknown",
      clientOrderId: order.clientOrderId,
      symbol: order.symbol,
      side: order.side,
      size: order.size,
      filledSize: filled ? Number(filled.totalSz) : 0,
      avgPrice: filled ? Number(filled.avgPx) : 0,
      status,
      fee: 0,
      timestampMs: Date.now(),
    };
  }

  async cancelOrder(orderId: string): Promise<void> {
    await this.postJson("/exchange", {
      action: { type: "cancel", cancels: [{ oid: orderId }] },
    });
  }

  async getFees(): Promise<FeeSchedule> {
    // Hyperliquid typical taker/maker; live fee schedule can be wired later.
    return { takerFeeRate: 0.00035, makerFeeRate: 0.0001 };
  }

  private async clearinghouse(): Promise<HyperliquidClearinghouse> {
    if (!this.walletAddress) {
      throw new Error("HYPERLIQUID_WALLET_ADDRESS is required for account state");
    }
    return this.postJson<HyperliquidClearinghouse>("/info", {
      type: "clearinghouseState",
      user: this.walletAddress,
    });
  }

  private async postJson<T>(path: string, body: unknown): Promise<T> {
    const res = await this.transport(`${this.apiUrl}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      const text = await res.text();
      throw new Error(`Hyperliquid ${path} failed: ${res.status} ${text}`);
    }
    return (await res.json()) as T;
  }
}

interface HyperliquidMeta {
  universe: Array<{ name: string }>;
}

interface HyperliquidAssetCtx {
  funding: string;
  markPx: string;
}

interface HyperliquidClearinghouse {
  marginSummary: {
    accountValue: string;
    totalMarginUsed: string;
  };
  assetPositions: Array<{
    position: {
      coin: string;
      szi: string;
      entryPx: string;
      unrealizedPnl: string;
      leverage?: { value: string };
    };
  }>;
}

interface HyperliquidOrderResponse {
  status: string;
  response?: {
    data?: {
      statuses?: Array<{
        filled?: { totalSz: string; avgPx: string; oid: string };
      }>;
    };
  };
}
