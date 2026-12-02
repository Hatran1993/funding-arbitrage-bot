/** Canonical exchange identifiers used across the bot. */
export type ExchangeId = "hyperliquid" | "risex";

/** Direction of a perpetual position. */
export type Side = "long" | "short";

/** Normalized market symbol, e.g. BTC, ETH. */
export type CanonicalSymbol = string;

/** Funding rate snapshot for one market on one exchange. */
export interface FundingRate {
  exchange: ExchangeId;
  symbol: CanonicalSymbol;
  /** Hourly funding rate as a decimal (e.g. 0.0001 = 1 bp/hour). */
  rate: number;
  /** Next funding settlement time (ms epoch). */
  nextFundingTimeMs: number;
  /** Mark / mid price used for sizing and PnL estimates. */
  markPrice: number;
  fetchedAtMs: number;
}

export interface Balance {
  exchange: ExchangeId;
  asset: string;
  available: number;
  total: number;
}

export interface Position {
  exchange: ExchangeId;
  symbol: CanonicalSymbol;
  side: Side;
  size: number;
  entryPrice: number;
  unrealizedPnl: number;
  leverage: number;
}

export type OrderType = "market" | "limit";
export type OrderStatus = "pending" | "filled" | "cancelled" | "rejected";

export interface OrderRequest {
  symbol: CanonicalSymbol;
  side: Side;
  size: number;
  type: OrderType;
  /** Limit price; required when type === "limit". */
  price?: number;
  reduceOnly?: boolean;
  clientOrderId?: string;
}

export interface OrderResult {
  exchange: ExchangeId;
  orderId: string;
  clientOrderId?: string;
  symbol: CanonicalSymbol;
  side: Side;
  size: number;
  filledSize: number;
  avgPrice: number;
  status: OrderStatus;
  fee: number;
  timestampMs: number;
}

/** Detected cross-exchange funding opportunity. */
export interface ArbOpportunity {
  symbol: CanonicalSymbol;
  longExchange: ExchangeId;
  shortExchange: ExchangeId;
  longRate: number;
  shortRate: number;
  /** Gross edge = shortRate - longRate (per funding period, hourly-normalized). */
  grossEdge: number;
  /** Net edge after estimated round-trip fees. */
  netEdge: number;
  longMarkPrice: number;
  shortMarkPrice: number;
  /** Suggested notional size in quote currency after risk checks (0 if blocked). */
  suggestedSize: number;
}

export interface ArbPosition {
  id: string;
  symbol: CanonicalSymbol;
  longExchange: ExchangeId;
  shortExchange: ExchangeId;
  size: number;
  openedAtMs: number;
  longEntryPrice: number;
  shortEntryPrice: number;
  status: "open" | "closing" | "closed";
}

export interface FeeSchedule {
  /** Taker fee as a fraction of notional (e.g. 0.0005 = 5 bps). */
  takerFeeRate: number;
  /** Maker fee as a fraction of notional. */
  makerFeeRate: number;
}
