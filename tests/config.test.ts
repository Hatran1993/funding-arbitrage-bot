import { describe, expect, it, afterEach } from "vitest";
import { writeFileSync, unlinkSync, mkdtempSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";

import { loadConfig } from "../src/config/load.js";

const originalEnv = { ...process.env };

afterEach(() => {
  for (const key of Object.keys(process.env)) {
    if (!(key in originalEnv)) {
      delete process.env[key];
    }
  }
  for (const [key, value] of Object.entries(originalEnv)) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
});

describe("loadConfig", () => {
  it("loads defaults and file overrides without secrets in file", () => {
    const dir = mkdtempSync(join(tmpdir(), "fab-config-"));
    const path = join(dir, "cfg.json");
    writeFileSync(
      path,
      JSON.stringify({
        dryRun: false,
        strategy: { minNetEdge: 0.001, defaultSize: 50, symbols: ["BTC"] },
      }),
    );

    const cfg = loadConfig({ configPath: path });
    expect(cfg.dryRun).toBe(false);
    expect(cfg.strategy.minNetEdge).toBe(0.001);
    expect(cfg.strategy.symbols).toEqual(["BTC"]);
    expect(cfg.exchanges.hyperliquid.privateKey).toBeUndefined();

    unlinkSync(path);
  });

  it("reads secrets only from environment", () => {
    process.env.HYPERLIQUID_PRIVATE_KEY = "sk-test";
    process.env.RISEX_API_KEY = "key";
    process.env.RISEX_API_SECRET = "secret";
    process.env.DRY_RUN = "true";

    const dir = mkdtempSync(join(tmpdir(), "fab-config-"));
    const path = join(dir, "cfg.json");
    writeFileSync(path, JSON.stringify({ dryRun: false }));

    const cfg = loadConfig({ configPath: path });
    expect(cfg.dryRun).toBe(true);
    expect(cfg.exchanges.hyperliquid.privateKey).toBe("sk-test");
    expect(cfg.exchanges.risex.apiKey).toBe("key");
    expect(cfg.exchanges.risex.apiSecret).toBe("secret");
  });

  it("honors dryRunFlag over env", () => {
    process.env.DRY_RUN = "false";
    const cfg = loadConfig({ dryRunFlag: true, configPath: "/nonexistent-fallback-skip" });
    // Missing file should not throw when path does not exist — loadConfig only
    // throws when explicitly missing after existsSync; we pass a missing path.
    expect(cfg.dryRun).toBe(true);
  });
});
