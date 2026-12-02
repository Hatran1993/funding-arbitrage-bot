import { describe, expect, it } from "vitest";

import {
  calculateGrossEdge,
  calculateNetEdge,
  estimateRoundTripFee,
  findOpportunities,
  isActionable,
} from "../src/domain/strategy.js";
import type { FeeSchedule, FundingRate } from "../src/domain/types.js";
import { defaultStrategy } from "./helpers.js";

const fees: Record<"hyperliquid" | "risex", FeeSchedule> = {
  hyperliquid: { takerFeeRate: 0.0003, makerFeeRate: 0.0001 },
  risex: { takerFeeRate: 0.0004, makerFeeRate: 0.00015 },
};

function rate(
  exchange: "hyperliquid" | "risex",
  symbol: string,
  r: number,
  mark = 100,
): FundingRate {
  return {
    exchange,
    symbol,
    rate: r,
    markPrice: mark,
    nextFundingTimeMs: Date.now() + 3_600_000,
    fetchedAtMs: Date.now(),
  };
}

describe("edge calculation", () => {
  it("computes gross edge as short − long", () => {
    expect(calculateGrossEdge(0.0001, 0.001)).toBeCloseTo(0.0009);
  });

  it("estimates round-trip taker fees across both venues", () => {
    // 2 * 0.0003 + 2 * 0.0004 = 0.0014
    expect(estimateRoundTripFee(fees.hyperliquid, fees.risex)).toBeCloseTo(0.0014);
  });

  it("subtracts fees from gross for net edge", () => {
    const net = calculateNetEdge({
      long: rate("hyperliquid", "BTC", 0.0001),
      short: rate("risex", "BTC", 0.002),
      longFees: fees.hyperliquid,
      shortFees: fees.risex,
    });
    expect(net).toBeCloseTo(0.002 - 0.0001 - 0.0014);
  });
});

describe("findOpportunities", () => {
  it("longs low funding and shorts high funding", () => {
    const opps = findOpportunities(
      [
        rate("hyperliquid", "BTC", 0.0001, 60_000),
        rate("risex", "BTC", 0.002, 60_100),
      ],
      fees,
      defaultStrategy,
    );
    expect(opps).toHaveLength(1);
    expect(opps[0]!.longExchange).toBe("hyperliquid");
    expect(opps[0]!.shortExchange).toBe("risex");
    expect(opps[0]!.grossEdge).toBeCloseTo(0.0019);
  });

  it("sets suggestedSize to 0 when below min edge", () => {
    const opps = findOpportunities(
      [
        rate("hyperliquid", "BTC", 0.0001),
        rate("risex", "BTC", 0.00015), // tiny gross, fees dominate
      ],
      fees,
      { ...defaultStrategy, minNetEdge: 0.0002 },
    );
    expect(opps[0]!.suggestedSize).toBe(0);
    expect(isActionable(opps[0]!, 0.0002)).toBe(false);
  });

  it("returns empty when only one venue has the symbol", () => {
    const opps = findOpportunities(
      [rate("hyperliquid", "BTC", 0.001)],
      fees,
      defaultStrategy,
    );
    expect(opps).toHaveLength(0);
  });

  it("sorts by net edge descending", () => {
    const opps = findOpportunities(
      [
        rate("hyperliquid", "BTC", 0.0, 60_000),
        rate("risex", "BTC", 0.003, 60_000),
        rate("hyperliquid", "ETH", 0.0, 3_000),
        rate("risex", "ETH", 0.001, 3_000),
      ],
      fees,
      { ...defaultStrategy, symbols: ["BTC", "ETH"], minNetEdge: 0 },
    );
    expect(opps[0]!.symbol).toBe("BTC");
    expect(opps[1]!.symbol).toBe("ETH");
  });
});
