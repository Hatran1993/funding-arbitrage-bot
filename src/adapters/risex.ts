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
 * RiseX (Risex) adapter.
 *
 * Uses a conventional REST layout behind HttpTransport so tests can stub
 * responses without network access. Paths:
 * - GET /v1/funding-rates
 * - GET /v1/positions
 * - GET /v1/balances
 * - POST /v1/orders
 * - DELETE /v1/orders/:id
 */
export class RiseXAdapter implements ExchangeAdapter {
  readonly id = "risex" as const;
  private readonly transport: HttpTransport;
  private readonly apiUrl: string;
  private readonly apiKey?: string;
  private readonly apiSecret?: string;

  constructor(
    credentials: ExchangeCredentials,
    transport: HttpTransport = fetch,
  ) {
    this.transport = transport;
    this.apiUrl = credentials.apiUrl.replace(/\/$/, "");
    this.apiKey = credentials.apiKey;
    this.apiSecret = credentials.apiSecret;
  }

  toNativeSymbol(symbol: CanonicalSymbol): string {
    return toNativeSymbol(this.id, symbol);
  }

  fromNativeSymbol(native: string): CanonicalSymbol {
    return fromNativeSymbol(this.id, native);
  }

  async getFundingRates(symbols?: CanonicalSymbol[]): Promise<FundingRate[]> {
    const raw = await this.request<RiseXFundingResponse>("GET", "/v1/funding-rates");
    const now = Date.now();
    const rates: FundingRate[] = [];
    for (const row of raw.data) {
      const symbol = this.fromNativeSymbol(row.symbol);
      if (symbols && symbols.length > 0 && !symbols.includes(symbol)) {
        continue;
      }
      rates.push({
        exchange: this.id,
        symbol,
        rate: Number(row.fundingRate),
        nextFundingTimeMs: Number(row.nextFundingTime),
        markPrice: Number(row.markPrice),
        fetchedAtMs: now,
      });
    }
    return rates;
  }

  async getPositions(symbols?: CanonicalSymbol[]): Promise<Position[]> {
    const raw = await this.request<RiseXPositionsResponse>("GET", "/v1/positions");
    const positions: Position[] = [];
    for (const row of raw.data) {
      const size = Number(row.size);
      if (size === 0) continue;
      const symbol = this.fromNativeSymbol(row.symbol);
      if (symbols && symbols.length > 0 && !symbols.includes(symbol)) {
        continue;
      }
      const side: Side =
        row.side === "buy" || row.side === "long" ? "long" : "short";
      positions.push({
        exchange: this.id,
        symbol,
        side,
        size: Math.abs(size),
        entryPrice: Number(row.entryPrice),
        unrealizedPnl: Number(row.unrealizedPnl ?? 0),
        leverage: Number(row.leverage ?? 1),
      });
    }
    return positions;
  }

  async getBalances(): Promise<Balance[]> {
    const raw = await this.request<RiseXBalancesResponse>("GET", "/v1/balances");
    return raw.data.map((row) => ({
      exchange: this.id,
      asset: row.asset,
      available: Number(row.available),
      total: Number(row.total),
    }));
  }

  async placeOrder(order: OrderRequest): Promise<OrderResult> {
    const body = {
      symbol: this.toNativeSymbol(order.symbol),
      side: order.side === "long" ? "buy" : "sell",
      size: String(order.size),
      type: order.type,
      price: order.price !== undefined ? String(order.price) : undefined,
      reduceOnly: Boolean(order.reduceOnly),
      clientOrderId: order.clientOrderId,
    };
    const raw = await this.request<RiseXOrderResponse>("POST", "/v1/orders", body);
    const status =
      raw.data.status === "filled" || raw.data.status === "FILLED"
        ? "filled"
        : raw.data.status === "rejected" || raw.data.status === "REJECTED"
          ? "rejected"
          : "pending";

    return {
      exchange: this.id,
      orderId: String(raw.data.orderId),
      clientOrderId: order.clientOrderId,
      symbol: order.symbol,
      side: order.side,
      size: order.size,
      filledSize: Number(raw.data.filledSize ?? 0),
      avgPrice: Number(raw.data.avgPrice ?? 0),
      status,
      fee: Number(raw.data.fee ?? 0),
      timestampMs: Date.now(),
    };
  }

  async cancelOrder(orderId: string): Promise<void> {
    await this.request("DELETE", `/v1/orders/${encodeURIComponent(orderId)}`);
  }

  async getFees(): Promise<FeeSchedule> {
    return { takerFeeRate: 0.0004, makerFeeRate: 0.00015 };
  }

  private async request<T>(
    method: string,
    path: string,
    body?: unknown,
  ): Promise<T> {
    const headers: Record<string, string> = {
      Accept: "application/json",
    };
    if (this.apiKey) {
      headers["X-API-KEY"] = this.apiKey;
    }
    if (this.apiSecret) {
      // Placeholder auth header — live HMAC signing can replace this.
      headers["X-API-SIGN"] = this.apiSecret;
    }
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
    }

    const res = await this.transport(`${this.apiUrl}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    if (!res.ok) {
      const text = await res.text();
      throw new Error(`RiseX ${method} ${path} failed: ${res.status} ${text}`);
    }
    if (res.status === 204) {
      return undefined as T;
    }
    return (await res.json()) as T;
  }
}

interface RiseXFundingResponse {
  data: Array<{
    symbol: string;
    fundingRate: string | number;
    nextFundingTime: string | number;
    markPrice: string | number;
  }>;
}

interface RiseXPositionsResponse {
  data: Array<{
    symbol: string;
    side: string;
    size: string | number;
    entryPrice: string | number;
    unrealizedPnl?: string | number;
    leverage?: string | number;
  }>;
}

interface RiseXBalancesResponse {
  data: Array<{
    asset: string;
    available: string | number;
    total: string | number;
  }>;
}

interface RiseXOrderResponse {
  data: {
    orderId: string | number;
    status: string;
    filledSize?: string | number;
    avgPrice?: string | number;
    fee?: string | number;
  };
}
