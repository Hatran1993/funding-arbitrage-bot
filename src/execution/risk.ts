import type {
  ArbOpportunity,
  ArbPosition,
  Balance,
  ExchangeId,
  Position,
} from "../domain/types.js";

export interface RiskLimits {
  /** Max notional per single arb leg. */
  maxPositionSize: number;
  /** Max aggregate open notional across all arbs. */
  maxOpenNotional: number;
  /** Minimum free quote balance required on each venue. */
  minFreeBalance: number;
  /** Quote asset used for balance checks (e.g. USDC). */
  quoteAsset: string;
  /** Max concurrent open arb positions. */
  maxOpenArbs: number;
}

export type RiskDecision =
  | { ok: true; sizedOpportunity: ArbOpportunity }
  | { ok: false; reason: string };

export interface RiskContext {
  opportunity: ArbOpportunity;
  balances: Balance[];
  openArbs: ArbPosition[];
  /** Existing exchange positions (used to detect conflicting one-sided exposure). */
  positions: Position[];
  limits: RiskLimits;
}

function freeBalance(balances: Balance[], exchange: ExchangeId, asset: string): number {
  return balances
    .filter((b) => b.exchange === exchange && b.asset === asset)
    .reduce((sum, b) => sum + b.available, 0);
}

function openNotional(arbs: ArbPosition[]): number {
  return arbs
    .filter((a) => a.status === "open" || a.status === "closing")
    .reduce((sum, a) => sum + a.size, 0);
}

/**
 * Apply risk guards and clamp suggested size. Never raises; returns a
 * structured decision so the executor can dry-run or log rejections.
 */
export function evaluateRisk(ctx: RiskContext): RiskDecision {
  const { opportunity, balances, openArbs, positions, limits } = ctx;

  if (opportunity.netEdge <= 0) {
    return { ok: false, reason: "net edge is non-positive" };
  }

  if (opportunity.suggestedSize <= 0) {
    return { ok: false, reason: "strategy suggested zero size (below min edge)" };
  }

  const active = openArbs.filter((a) => a.status === "open" || a.status === "closing");
  if (active.length >= limits.maxOpenArbs) {
    return {
      ok: false,
      reason: `max open arbs reached (${active.length}/${limits.maxOpenArbs})`,
    };
  }

  const alreadyOpen = active.find((a) => a.symbol === opportunity.symbol);
  if (alreadyOpen) {
    return {
      ok: false,
      reason: `arb already open for ${opportunity.symbol} (${alreadyOpen.id})`,
    };
  }

  const conflicting = positions.filter(
    (p) =>
      p.symbol === opportunity.symbol &&
      p.size > 0 &&
      (p.exchange === opportunity.longExchange ||
        p.exchange === opportunity.shortExchange),
  );
  if (conflicting.length > 0) {
    return {
      ok: false,
      reason: `existing position conflicts on ${opportunity.symbol}`,
    };
  }

  let size = Math.min(opportunity.suggestedSize, limits.maxPositionSize);
  const remainingCapacity = limits.maxOpenNotional - openNotional(active);
  if (remainingCapacity <= 0) {
    return { ok: false, reason: "max open notional exhausted" };
  }
  size = Math.min(size, remainingCapacity);

  const longFree = freeBalance(
    balances,
    opportunity.longExchange,
    limits.quoteAsset,
  );
  const shortFree = freeBalance(
    balances,
    opportunity.shortExchange,
    limits.quoteAsset,
  );

  if (longFree < limits.minFreeBalance) {
    return {
      ok: false,
      reason: `insufficient ${limits.quoteAsset} on ${opportunity.longExchange}`,
    };
  }
  if (shortFree < limits.minFreeBalance) {
    return {
      ok: false,
      reason: `insufficient ${limits.quoteAsset} on ${opportunity.shortExchange}`,
    };
  }

  // Cap by the weaker venue's free balance (conservative margin proxy).
  size = Math.min(size, longFree, shortFree);
  if (size <= 0) {
    return { ok: false, reason: "sized to zero after balance caps" };
  }

  return {
    ok: true,
    sizedOpportunity: { ...opportunity, suggestedSize: size },
  };
}
