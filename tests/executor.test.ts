import { describe, expect, it } from "vitest";

import { ArbExecutor } from "../src/execution/executor.js";
import { executorConfig, makeVenues } from "./helpers.js";

describe("ArbExecutor", () => {
  it("scans funding and finds actionable BTC arb", async () => {
    const { hl, rx } = makeVenues({ hlRate: 0.0001, rxRate: 0.002 });
    const executor = new ArbExecutor([hl, rx], executorConfig());
    const scan = await executor.scan();

    expect(scan.rates).toHaveLength(4);
    const btc = scan.actionable.find((o) => o.symbol === "BTC");
    expect(btc).toBeDefined();
    expect(btc!.longExchange).toBe("hyperliquid");
    expect(btc!.shortExchange).toBe("risex");
  });

  it("opens and closes an arb in dry-run without placing orders", async () => {
    const { hl, rx } = makeVenues({ hlRate: 0.0001, rxRate: 0.002 });
    const executor = new ArbExecutor(
      [hl, rx],
      executorConfig({ dryRun: true }),
    );

    const opened = await executor.openBest();
    expect(opened).not.toBeNull();
    expect(opened!.dryRun).toBe(true);
    expect(opened!.position?.status).toBe("open");
    expect(hl.orders).toHaveLength(0);
    expect(rx.orders).toHaveLength(0);

    const closed = await executor.closeArb(opened!.position!.id);
    expect(closed.dryRun).toBe(true);
    expect(closed.position.status).toBe("closed");
  });

  it("places dual-leg orders when not dry-run", async () => {
    const { hl, rx } = makeVenues({ hlRate: 0.0001, rxRate: 0.002 });
    const executor = new ArbExecutor(
      [hl, rx],
      executorConfig({ dryRun: false }),
    );

    const opened = await executor.openBest();
    expect(opened?.rejectedReason).toBeUndefined();
    expect(opened?.longOrder?.status).toBe("filled");
    expect(opened?.shortOrder?.status).toBe("filled");
    expect(hl.orders[0]?.side).toBe("long");
    expect(rx.orders[0]?.side).toBe("short");

    const closed = await executor.closeArb(opened!.position!.id);
    expect(closed.rejectedReason).toBeUndefined();
    expect(hl.orders.length).toBe(2);
    expect(rx.orders.length).toBe(2);
    expect(hl.orders[1]?.side).toBe("short");
    expect(rx.orders[1]?.side).toBe("long");
    expect(closed.position.status).toBe("closed");
  });

  it("rejects open when risk fails (low balance)", async () => {
    const { hl, rx } = makeVenues({
      hlRate: 0.0001,
      rxRate: 0.002,
      balance: 10,
    });
    const executor = new ArbExecutor([hl, rx], executorConfig({ dryRun: false }));
    const opened = await executor.openBest();
    expect(opened?.rejectedReason).toMatch(/insufficient/i);
    expect(hl.orders).toHaveLength(0);
  });

  it("unwinds when one leg rejects", async () => {
    const { hl, rx } = makeVenues({ hlRate: 0.0001, rxRate: 0.002 });
    rx.rejectNext = "short";
    const executor = new ArbExecutor(
      [hl, rx],
      executorConfig({ dryRun: false }),
    );

    const opened = await executor.openBest();
    expect(opened?.rejectedReason).toMatch(/rejected/i);
    // Long filled then reduce-only unwind should appear on HL.
    expect(hl.orders.length).toBeGreaterThanOrEqual(2);
    expect(executor.getOpenPositions().filter((p) => p.status === "open")).toHaveLength(0);
  });
});
