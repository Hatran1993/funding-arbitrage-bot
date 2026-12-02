#!/usr/bin/env node
import { HyperliquidAdapter } from "../adapters/hyperliquid.js";
import { MockExchangeAdapter } from "../adapters/mock.js";
import { RiseXAdapter } from "../adapters/risex.js";
import { loadConfig } from "../config/load.js";
import { ArbExecutor } from "../execution/executor.js";
import type { ExchangeAdapter } from "../ports/exchange.js";

function parseArgs(argv: string[]): {
  dryRun?: boolean;
  once: boolean;
  demo: boolean;
  configPath?: string;
} {
  const args = {
    once: false,
    demo: false,
    dryRun: undefined as boolean | undefined,
    configPath: undefined as string | undefined,
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--dry-run") args.dryRun = true;
    else if (a === "--live") args.dryRun = false;
    else if (a === "--once") args.once = true;
    else if (a === "--demo") args.demo = true;
    else if (a === "--config" && argv[i + 1]) {
      args.configPath = argv[++i];
    } else if (a === "--help" || a === "-h") {
      printHelp();
      process.exit(0);
    }
  }
  return args;
}

function printHelp(): void {
  console.log(`funding-arbitrage-bot

Usage:
  npm run dry-run -- [--once] [--demo] [--config path]
  npm run dev -- [--dry-run|--live] [--once] [--demo]

Flags:
  --dry-run   Do not place live orders (default from config/env)
  --live      Attempt live orders (requires credentials)
  --once      Scan and optionally open once, then exit
  --demo      Use in-memory mock venues with sample funding skew
  --config    Path to JSON config (default: ./config/default.json)
`);
}

function buildDemoAdapters(): ExchangeAdapter[] {
  // Skew is intentionally large so net edge clears default minNetEdge + fees.
  const hl = new MockExchangeAdapter("hyperliquid", {
    BTC: { rate: 0.00005, markPrice: 60_000 },
    ETH: { rate: -0.0001, markPrice: 3_000 },
  });
  hl.setBalance("USDC", 10_000);
  hl.fees = { takerFeeRate: 0.00035, makerFeeRate: 0.0001 };

  const rx = new MockExchangeAdapter("risex", {
    BTC: { rate: 0.003, markPrice: 60_050 },
    ETH: { rate: 0.0025, markPrice: 3_005 },
  });
  rx.setBalance("USDC", 10_000);
  rx.fees = { takerFeeRate: 0.0004, makerFeeRate: 0.00015 };

  return [hl, rx];
}

function buildLiveAdapters(config: ReturnType<typeof loadConfig>): ExchangeAdapter[] {
  return [
    new HyperliquidAdapter({
      apiUrl: config.exchanges.hyperliquid.apiUrl,
      walletAddress: config.exchanges.hyperliquid.walletAddress,
      privateKey: config.exchanges.hyperliquid.privateKey,
      testnet: config.exchanges.hyperliquid.testnet,
    }),
    new RiseXAdapter({
      apiUrl: config.exchanges.risex.apiUrl,
      apiKey: config.exchanges.risex.apiKey,
      apiSecret: config.exchanges.risex.apiSecret,
      testnet: config.exchanges.risex.testnet,
    }),
  ];
}

async function runOnce(executor: ArbExecutor): Promise<void> {
  const scan = await executor.scan();
  console.log(`Fetched ${scan.rates.length} funding rows`);
  for (const opp of scan.opportunities) {
    console.log(
      `  ${opp.symbol}: long ${opp.longExchange}@${opp.longRate.toFixed(6)} ` +
        `short ${opp.shortExchange}@${opp.shortRate.toFixed(6)} ` +
        `net=${opp.netEdge.toFixed(6)} size=${opp.suggestedSize}`,
    );
  }

  if (scan.actionable.length === 0) {
    console.log("No actionable opportunities.");
    return;
  }

  const result = await executor.openBest();
  if (!result) {
    console.log("Nothing opened.");
    return;
  }
  if (result.rejectedReason) {
    console.log(`Rejected: ${result.rejectedReason}`);
    return;
  }
  console.log(
    `${result.dryRun ? "[dry-run] " : ""}Opened arb ${result.position?.id} ` +
      `on ${result.opportunity.symbol} size=${result.opportunity.suggestedSize}`,
  );
}

async function main(): Promise<void> {
  const args = parseArgs(process.argv.slice(2));
  const config = loadConfig({
    configPath: args.configPath,
    dryRunFlag: args.dryRun,
  });

  const adapters = args.demo ? buildDemoAdapters() : buildLiveAdapters(config);
  const executor = new ArbExecutor(adapters, {
    strategy: config.strategy,
    risk: config.risk,
    dryRun: config.dryRun,
  });

  console.log(
    `funding-arb starting (dryRun=${config.dryRun}, demo=${args.demo}, symbols=${config.strategy.symbols.join(",")})`,
  );

  if (args.once || args.demo) {
    await runOnce(executor);
    return;
  }

  // Service loop — live path still respects dryRun for order placement.
  for (;;) {
    try {
      await runOnce(executor);
    } catch (err) {
      console.error("scan cycle failed:", err);
    }
    await new Promise((r) => setTimeout(r, config.pollIntervalMs));
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
