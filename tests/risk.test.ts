import { describe, expect, it } from "vitest";

import type { ArbOpportunity, ArbPosition, Balance, Position } from "../src/domain/types.js";
import { evaluateRisk } from "../src/execution/risk.js";
import { defaultRisk } from "./helpers.js";

function opp(partial?: Partial<ArbOpportunity>): ArbOpportunity {
  return {
    symbol: "BTC",
    longExchange: "hyperliquid",
    shortExchange: "risex",
    longRate: 0.0001,
    shortRate: 0.002,
    grossEdge: 0.0019,
    netEdge: 0.0005,
    longMarkPrice: 60_000,
    shortMarkPrice: 60_100,
    suggestedSize: 200,
    ...partial,
  };
}

const balances: Balance[] = [
  { exchange: "hyperliquid", asset: "USDC", available: 1_000, total: 1_000 },
  { exchange: "risex", asset: "USDC", available: 1_000, total: 1_000 },
];

describe("evaluateRisk", () => {
  it("accepts a healthy opportunity and clamps to maxPositionSize", () => {
    const decision = evaluateRisk({
      opportunity: opp({ suggestedSize: 900 }),
      balances,
      openArbs: [],
      positions: [],
      limits: defaultRisk,
    });
    expect(decision.ok).toBe(true);
    if (decision.ok) {
      expect(decision.sizedOpportunity.suggestedSize).toBe(500);
    }
  });

  it("rejects non-positive net edge", () => {
    const decision = evaluateRisk({
      opportunity: opp({ netEdge: 0 }),
      balances,
      openArbs: [],
      positions: [],
      limits: defaultRisk,
    });
    expect(decision.ok).toBe(false);
    if (!decision.ok) expect(decision.reason).toMatch(/non-positive/i);
  });

  it("rejects when max open arbs reached", () => {
    const openArbs: ArbPosition[] = [
      {
        id: "1",
        symbol: "ETH",
        longExchange: "hyperliquid",
        shortExchange: "risex",
        size: 100,
        openedAtMs: 1,
        longEntryPrice: 1,
        shortEntryPrice: 1,
        status: "open",
      },
      {
        id: "2",
        symbol: "SOL",
        longExchange: "hyperliquid",
        shortExchange: "risex",
        size: 100,
        openedAtMs: 1,
        longEntryPrice: 1,
        shortEntryPrice: 1,
        status: "open",
      },
      {
        id: "3",
        symbol: "ARB",
        longExchange: "hyperliquid",
        shortExchange: "risex",
        size: 100,
        openedAtMs: 1,
        longEntryPrice: 1,
        shortEntryPrice: 1,
        status: "open",
      },
    ];
    const decision = evaluateRisk({
      opportunity: opp(),
      balances,
      openArbs,
      positions: [],
      limits: defaultRisk,
    });
    expect(decision.ok).toBe(false);
    if (!decision.ok) expect(decision.reason).toMatch(/max open arbs/i);
  });

  it("rejects duplicate symbol arb", () => {
    const decision = evaluateRisk({
      opportunity: opp(),
      balances,
      openArbs: [
        {
          id: "btc-1",
          symbol: "BTC",
          longExchange: "hyperliquid",
          shortExchange: "risex",
          size: 100,
          openedAtMs: 1,
          longEntryPrice: 1,
          shortEntryPrice: 1,
          status: "open",
        },
      ],
      positions: [],
      limits: defaultRisk,
    });
    expect(decision.ok).toBe(false);
    if (!decision.ok) expect(decision.reason).toMatch(/already open/i);
  });

  it("rejects conflicting one-sided exchange position", () => {
    const positions: Position[] = [
      {
        exchange: "hyperliquid",
        symbol: "BTC",
        side: "long",
        size: 0.1,
        entryPrice: 60_000,
        unrealizedPnl: 0,
        leverage: 1,
      },
    ];
    const decision = evaluateRisk({
      opportunity: opp(),
      balances,
      openArbs: [],
      positions,
      limits: defaultRisk,
    });
    expect(decision.ok).toBe(false);
    if (!decision.ok) expect(decision.reason).toMatch(/conflicts/i);
  });

  it("rejects insufficient free balance", () => {
    const decision = evaluateRisk({
      opportunity: opp(),
      balances: [
        { exchange: "hyperliquid", asset: "USDC", available: 10, total: 10 },
        { exchange: "risex", asset: "USDC", available: 1_000, total: 1_000 },
      ],
      openArbs: [],
      positions: [],
      limits: defaultRisk,
    });
    expect(decision.ok).toBe(false);
    if (!decision.ok) expect(decision.reason).toMatch(/insufficient/i);
  });

  it("caps size by remaining open notional", () => {
    const decision = evaluateRisk({
      opportunity: opp({ suggestedSize: 400 }),
      balances,
      openArbs: [
        {
          id: "eth-1",
          symbol: "ETH",
          longExchange: "hyperliquid",
          shortExchange: "risex",
          size: 800,
          openedAtMs: 1,
          longEntryPrice: 1,
          shortEntryPrice: 1,
          status: "open",
        },
      ],
      positions: [],
      limits: defaultRisk,
    });
    expect(decision.ok).toBe(true);
    if (decision.ok) {
      expect(decision.sizedOpportunity.suggestedSize).toBe(200);
    }
  });
});
