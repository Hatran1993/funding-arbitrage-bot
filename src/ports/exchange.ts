import type {
  Balance,
  CanonicalSymbol,
  ExchangeId,
  FeeSchedule,
  FundingRate,
  OrderRequest,
  OrderResult,
  Position,
} from "../domain/types.js";

/**
 * Exchange adapter port. All network I/O is behind this interface so
 * strategies and tests can run fully offline with in-memory stubs.
 */
export interface ExchangeAdapter {
  readonly id: ExchangeId;

  /** Map a canonical symbol (BTC) to the venue-native ticker. */
  toNativeSymbol(symbol: CanonicalSymbol): string;

  /** Map a venue-native ticker back to the canonical symbol. */
  fromNativeSymbol(native: string): CanonicalSymbol;

  getFundingRates(symbols?: CanonicalSymbol[]): Promise<FundingRate[]>;

  getPositions(symbols?: CanonicalSymbol[]): Promise<Position[]>;

  getBalances(): Promise<Balance[]>;

  placeOrder(order: OrderRequest): Promise<OrderResult>;

  cancelOrder(orderId: string): Promise<void>;

  getFees(): Promise<FeeSchedule>;
}

/** Factory options shared by live adapters (secrets come from config/env). */
export interface ExchangeCredentials {
  apiUrl: string;
  apiKey?: string;
  apiSecret?: string;
  privateKey?: string;
  walletAddress?: string;
  testnet?: boolean;
}

/**
 * Optional HTTP transport so live adapters can be injected with a stub
 * (fetch mock) during unit tests without hitting the network.
 */
export type HttpTransport = (
  input: string,
  init?: RequestInit,
) => Promise<Response>;
