import { MockExchangeAdapter } from "../src/adapters/mock.js";
import type { StrategyConfig } from "../src/domain/strategy.js";
import type { RiskLimits } from "../src/execution/risk.js";
import type { ExecutorConfig } from "../src/execution/executor.js";

export function makeVenues(opts?: {
  hlRate?: number;
  rxRate?: number;
  balance?: number;
}): { hl: MockExchangeAdapter; rx: MockExchangeAdapter } {
  const hl = new MockExchangeAdapter("hyperliquid", {
    BTC: { rate: opts?.hlRate ?? 0.0001, markPrice: 60_000 },
    ETH: { rate: -0.00005, markPrice: 3_000 },
  });
  hl.setBalance("USDC", opts?.balance ?? 5_000);
  hl.fees = { takerFeeRate: 0.0003, makerFeeRate: 0.0001 };

  const rx = new MockExchangeAdapter("risex", {
    BTC: { rate: opts?.rxRate ?? 0.001, markPrice: 60_100 },
    ETH: { rate: 0.0005, markPrice: 3_010 },
  });
  rx.setBalance("USDC", opts?.balance ?? 5_000);
  rx.fees = { takerFeeRate: 0.0004, makerFeeRate: 0.00015 };

  return { hl, rx };
}

export const defaultStrategy: StrategyConfig = {
  minNetEdge: 0.0002,
  defaultSize: 200,
  symbols: ["BTC", "ETH"],
};

export const defaultRisk: RiskLimits = {
  maxPositionSize: 500,
  maxOpenNotional: 1_000,
  minFreeBalance: 50,
  quoteAsset: "USDC",
  maxOpenArbs: 3,
};

export function executorConfig(partial?: Partial<ExecutorConfig>): ExecutorConfig {
  return {
    strategy: defaultStrategy,
    risk: defaultRisk,
    dryRun: true,
    ...partial,
  };
}

export function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}
