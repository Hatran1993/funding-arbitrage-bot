export type {
  ArbOpportunity,
  ArbPosition,
  Balance,
  CanonicalSymbol,
  ExchangeId,
  FeeSchedule,
  FundingRate,
  OrderRequest,
  OrderResult,
  Position,
  Side,
} from "./domain/types.js";

export {
  calculateGrossEdge,
  calculateNetEdge,
  estimateRoundTripFee,
  findBestPairForSymbol,
  findOpportunities,
  isActionable,
  type StrategyConfig,
} from "./domain/strategy.js";

export type { ExchangeAdapter, ExchangeCredentials, HttpTransport } from "./ports/exchange.js";

export { HyperliquidAdapter } from "./adapters/hyperliquid.js";
export { RiseXAdapter } from "./adapters/risex.js";
export { MockExchangeAdapter } from "./adapters/mock.js";
export { fromNativeSymbol, toNativeSymbol } from "./adapters/symbol-map.js";

export { evaluateRisk, type RiskLimits, type RiskDecision } from "./execution/risk.js";
export { ArbExecutor, type ExecutorConfig } from "./execution/executor.js";

export { loadConfig } from "./config/load.js";
export { DEFAULT_CONFIG, type BotConfig } from "./config/schema.js";
