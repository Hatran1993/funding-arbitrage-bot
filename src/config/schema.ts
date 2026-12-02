import type { CanonicalSymbol } from "../domain/types.js";
import type { StrategyConfig } from "../domain/strategy.js";
import type { RiskLimits } from "../execution/risk.js";

export interface BotConfig {
  dryRun: boolean;
  pollIntervalMs: number;
  strategy: StrategyConfig;
  risk: RiskLimits;
  exchanges: {
    hyperliquid: {
      apiUrl: string;
      walletAddress?: string;
      privateKey?: string;
      testnet: boolean;
    };
    risex: {
      apiUrl: string;
      apiKey?: string;
      apiSecret?: string;
      testnet: boolean;
    };
  };
}

export const DEFAULT_CONFIG: BotConfig = {
  dryRun: true,
  pollIntervalMs: 60_000,
  strategy: {
    minNetEdge: 0.0002,
    defaultSize: 100,
    symbols: ["BTC", "ETH"] as CanonicalSymbol[],
  },
  risk: {
    maxPositionSize: 500,
    maxOpenNotional: 1_000,
    minFreeBalance: 50,
    quoteAsset: "USDC",
    maxOpenArbs: 3,
  },
  exchanges: {
    hyperliquid: {
      apiUrl: "https://api.hyperliquid.xyz",
      testnet: false,
    },
    risex: {
      apiUrl: "https://api.risex.exchange",
      testnet: false,
    },
  },
};
