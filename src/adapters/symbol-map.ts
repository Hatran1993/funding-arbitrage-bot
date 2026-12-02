import type { CanonicalSymbol, ExchangeId } from "../domain/types.js";

/**
 * Venue-native symbol tables. Canonical form is the bare asset (BTC, ETH).
 * Unknown symbols pass through unchanged so tests can inject custom pairs.
 */
const NATIVE: Record<ExchangeId, Record<CanonicalSymbol, string>> = {
  hyperliquid: {
    BTC: "BTC",
    ETH: "ETH",
    SOL: "SOL",
    ARB: "ARB",
  },
  risex: {
    BTC: "BTC-PERP",
    ETH: "ETH-PERP",
    SOL: "SOL-PERP",
    ARB: "ARB-PERP",
  },
};

export function toNativeSymbol(
  exchange: ExchangeId,
  symbol: CanonicalSymbol,
): string {
  return NATIVE[exchange][symbol] ?? symbol;
}

export function fromNativeSymbol(
  exchange: ExchangeId,
  native: string,
): CanonicalSymbol {
  const table = NATIVE[exchange];
  for (const [canonical, mapped] of Object.entries(table)) {
    if (mapped === native) {
      return canonical;
    }
  }
  // RiseX-style suffix fallback
  if (exchange === "risex" && native.endsWith("-PERP")) {
    return native.slice(0, -"-PERP".length);
  }
  return native;
}

export function knownSymbols(exchange: ExchangeId): CanonicalSymbol[] {
  return Object.keys(NATIVE[exchange]);
}
