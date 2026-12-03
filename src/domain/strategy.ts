import type {
  ArbOpportunity,
  CanonicalSymbol,
  ExchangeId,
  FeeSchedule,
  FundingRate,
} from "./types.js";

export interface StrategyConfig {
  /** Minimum net edge (decimal) required to open an arb. */
  minNetEdge: number;
  /** Default notional size (quote) for new arbs. */
  defaultSize: number;
  /** Symbols to evaluate; empty means all observed. */
  symbols: CanonicalSymbol[];
}

export interface EdgeInput {
  long: FundingRate;
  short: FundingRate;
  longFees: FeeSchedule;
  shortFees: FeeSchedule;
  /** Assume market (taker) fills for round-trip open+close. */
  useTaker?: boolean;
}

/**
 * Round-trip fee cost as a fraction of notional:
 * open long + open short + close long + close short.
 */
export function estimateRoundTripFee(
  longFees: FeeSchedule,
  shortFees: FeeSchedule,
  useTaker = true,
): number {
  const longRate = useTaker ? longFees.takerFeeRate : longFees.makerFeeRate;
  const shortRate = useTaker ? shortFees.takerFeeRate : shortFees.makerFeeRate;
  return 2 * longRate + 2 * shortRate;
}

/** Gross edge = short funding − long funding (earn high, pay low). */
export function calculateGrossEdge(longRate: number, shortRate: number): number {
  return shortRate - longRate;
}

export function calculateNetEdge(input: EdgeInput): number {
  const gross = calculateGrossEdge(input.long.rate, input.short.rate);
  const fees = estimateRoundTripFee(
    input.longFees,
    input.shortFees,
    input.useTaker ?? true,
  );
  return gross - fees;
}

/**
 * For one symbol, pick the lowest-funding venue as long and highest as short.
 * Returns null when fewer than two venues have data or venues are the same.
 */
export function findBestPairForSymbol(
  rates: FundingRate[],
  feesByExchange: Record<ExchangeId, FeeSchedule>,
  symbol: CanonicalSymbol,
  size: number,
  minNetEdge: number,
): ArbOpportunity | null {
  const forSymbol = rates.filter((r) => r.symbol === symbol);
  if (forSymbol.length < 2) {
    return null;
  }

  const sorted = [...forSymbol].sort((a, b) => a.rate - b.rate);
  const long = sorted[0]!;
  const short = sorted[sorted.length - 1]!;

  if (long.exchange === short.exchange) {
    return null;
  }

  const longFees = feesByExchange[long.exchange];
  const shortFees = feesByExchange[short.exchange];
  if (!longFees || !shortFees) {
    return null;
  }

  const grossEdge = calculateGrossEdge(long.rate, short.rate);
  const netEdge = calculateNetEdge({
    long,
    short,
    longFees,
    shortFees,
  });

  return {
    symbol,
    longExchange: long.exchange,
    shortExchange: short.exchange,
    longRate: long.rate,
    shortRate: short.rate,
    grossEdge,
    netEdge,
    longMarkPrice: long.markPrice,
    shortMarkPrice: short.markPrice,
    suggestedSize: netEdge >= minNetEdge ? size : 0,
  };
}

/**
 * Scan all symbols across exchanges and return opportunities sorted by
 * net edge (descending). Opportunities below minNetEdge are included with
 * suggestedSize = 0 so callers can inspect rejected edges.
 */
export function findOpportunities(
  rates: FundingRate[],
  feesByExchange: Record<ExchangeId, FeeSchedule>,
  config: StrategyConfig,
): ArbOpportunity[] {
  const symbols =
    config.symbols.length > 0
      ? config.symbols
      : [...new Set(rates.map((r) => r.symbol))];

  const opportunities: ArbOpportunity[] = [];
  for (const symbol of symbols) {
    const opp = findBestPairForSymbol(
      rates,
      feesByExchange,
      symbol,
      config.defaultSize,
      config.minNetEdge,
    );
    if (opp) {
      opportunities.push(opp);
    }
  }

  return opportunities.sort((a, b) => b.netEdge - a.netEdge);
}

/** True when the opportunity clears the configured edge threshold. */
export function isActionable(opp: ArbOpportunity, minNetEdge: number): boolean {
  return opp.netEdge >= minNetEdge && opp.suggestedSize > 0;
}
