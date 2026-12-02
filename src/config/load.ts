import { readFileSync, existsSync } from "node:fs";
import { resolve } from "node:path";

import { DEFAULT_CONFIG, type BotConfig } from "./schema.js";

function envBool(name: string, fallback: boolean): boolean {
  const raw = process.env[name];
  if (raw === undefined || raw === "") return fallback;
  return ["1", "true", "yes", "on"].includes(raw.toLowerCase());
}

function envNumber(name: string, fallback: number): number {
  const raw = process.env[name];
  if (raw === undefined || raw === "") return fallback;
  const n = Number(raw);
  return Number.isFinite(n) ? n : fallback;
}

function deepMerge<T extends Record<string, unknown>>(base: T, override: Partial<T>): T {
  const out: Record<string, unknown> = { ...base };
  for (const [key, value] of Object.entries(override)) {
    if (
      value &&
      typeof value === "object" &&
      !Array.isArray(value) &&
      typeof base[key] === "object" &&
      base[key] !== null &&
      !Array.isArray(base[key])
    ) {
      out[key] = deepMerge(
        base[key] as Record<string, unknown>,
        value as Record<string, unknown>,
      );
    } else if (value !== undefined) {
      out[key] = value;
    }
  }
  return out as T;
}

function loadFileConfig(path: string): Partial<BotConfig> {
  if (!existsSync(path)) {
    throw new Error(`config file not found: ${path}`);
  }
  const raw = readFileSync(path, "utf8");
  return JSON.parse(raw) as Partial<BotConfig>;
}

/**
 * Load config from defaults ← optional JSON file ← environment overrides.
 * Secrets are read only from the environment (never from committed files).
 */
export function loadConfig(options: {
  configPath?: string;
  dryRunFlag?: boolean;
} = {}): BotConfig {
  const configPath =
    options.configPath ??
    process.env.CONFIG_PATH ??
    resolve(process.cwd(), "config/default.json");

  let fileConfig: Partial<BotConfig> = {};
  if (existsSync(configPath)) {
    fileConfig = loadFileConfig(configPath);
  }

  let cfg = deepMerge(
    DEFAULT_CONFIG as unknown as Record<string, unknown>,
    fileConfig as unknown as Record<string, unknown>,
  ) as unknown as BotConfig;

  // Env overrides (non-secret + secret).
  cfg = {
    ...cfg,
    dryRun:
      options.dryRunFlag !== undefined
        ? options.dryRunFlag
        : envBool("DRY_RUN", cfg.dryRun),
    pollIntervalMs: envNumber("POLL_INTERVAL_MS", cfg.pollIntervalMs),
    strategy: {
      ...cfg.strategy,
      minNetEdge: envNumber("MIN_NET_EDGE", cfg.strategy.minNetEdge),
      defaultSize: envNumber("DEFAULT_SIZE", cfg.strategy.defaultSize),
      symbols: process.env.SYMBOLS
        ? process.env.SYMBOLS.split(",").map((s) => s.trim()).filter(Boolean)
        : cfg.strategy.symbols,
    },
    risk: {
      ...cfg.risk,
      maxPositionSize: envNumber("MAX_POSITION_SIZE", cfg.risk.maxPositionSize),
      maxOpenNotional: envNumber("MAX_OPEN_NOTIONAL", cfg.risk.maxOpenNotional),
      minFreeBalance: envNumber("MIN_FREE_BALANCE", cfg.risk.minFreeBalance),
      maxOpenArbs: envNumber("MAX_OPEN_ARBS", cfg.risk.maxOpenArbs),
      quoteAsset: process.env.QUOTE_ASSET ?? cfg.risk.quoteAsset,
    },
    exchanges: {
      hyperliquid: {
        ...cfg.exchanges.hyperliquid,
        apiUrl:
          process.env.HYPERLIQUID_API_URL ?? cfg.exchanges.hyperliquid.apiUrl,
        walletAddress:
          process.env.HYPERLIQUID_WALLET_ADDRESS ??
          cfg.exchanges.hyperliquid.walletAddress,
        privateKey:
          process.env.HYPERLIQUID_PRIVATE_KEY ??
          cfg.exchanges.hyperliquid.privateKey,
        testnet: envBool(
          "HYPERLIQUID_TESTNET",
          cfg.exchanges.hyperliquid.testnet,
        ),
      },
      risex: {
        ...cfg.exchanges.risex,
        apiUrl: process.env.RISEX_API_URL ?? cfg.exchanges.risex.apiUrl,
        apiKey: process.env.RISEX_API_KEY ?? cfg.exchanges.risex.apiKey,
        apiSecret: process.env.RISEX_API_SECRET ?? cfg.exchanges.risex.apiSecret,
        testnet: envBool("RISEX_TESTNET", cfg.exchanges.risex.testnet),
      },
    },
  };

  return cfg;
}
