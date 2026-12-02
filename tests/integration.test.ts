import { describe, expect, it } from "vitest";

import { ArbExecutor } from "../src/execution/executor.js";
import { findOpportunities } from "../src/domain/strategy.js";
import { executorConfig, makeVenues } from "./helpers.js";

describe("funding arb integration (mocked venues)", () => {
  it("fetch → edge → open → close lifecycle", async () => {
    // Gross 0.003 − round-trip fees (~0.0014) ⇒ net ~0.0016 > minNetEdge 0.0002
    const { hl, rx } = makeVenues({ hlRate: 0.00005, rxRate: 0.00305 });

    const rates = [
      ...(await hl.getFundingRates(["BTC"])),
      ...(await rx.getFundingRates(["BTC"])),
    ];
    expect(rates).toHaveLength(2);

    const fees = {
      hyperliquid: await hl.getFees(),
      risex: await rx.getFees(),
    };
    const opps = findOpportunities(rates, fees, {
      minNetEdge: 0.0002,
      defaultSize: 150,
      symbols: ["BTC"],
    });
    expect(opps[0]?.suggestedSize).toBe(150);

    const executor = new ArbExecutor(
      [hl, rx],
      executorConfig({
        dryRun: false,
        strategy: { minNetEdge: 0.0002, defaultSize: 150, symbols: ["BTC"] },
      }),
    );

    const opened = await executor.openArb(opps[0]!);
    expect(opened.rejectedReason).toBeUndefined();
    expect(opened.position?.status).toBe("open");
    expect(hl.positions[0]?.side).toBe("long");
    expect(rx.positions[0]?.side).toBe("short");

    const closed = await executor.closeArb(opened.position!.id);
    expect(closed.rejectedReason).toBeUndefined();
    expect(hl.positions).toHaveLength(0);
    expect(rx.positions).toHaveLength(0);
  });
});
