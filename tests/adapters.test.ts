import { describe, expect, it, vi } from "vitest";

import { HyperliquidAdapter } from "../src/adapters/hyperliquid.js";
import { RiseXAdapter } from "../src/adapters/risex.js";
import { fromNativeSymbol, toNativeSymbol } from "../src/adapters/symbol-map.js";
import { jsonResponse } from "./helpers.js";

describe("symbol mapping", () => {
  it("maps canonical symbols to venue-native forms", () => {
    expect(toNativeSymbol("hyperliquid", "BTC")).toBe("BTC");
    expect(toNativeSymbol("risex", "BTC")).toBe("BTC-PERP");
    expect(fromNativeSymbol("risex", "ETH-PERP")).toBe("ETH");
    expect(fromNativeSymbol("hyperliquid", "SOL")).toBe("SOL");
  });

  it("falls back for unknown RiseX -PERP tickers", () => {
    expect(fromNativeSymbol("risex", "DOGE-PERP")).toBe("DOGE");
  });
});

describe("HyperliquidAdapter (stubbed transport)", () => {
  it("fetches and maps funding rates offline", async () => {
    const transport = vi.fn(async () =>
      jsonResponse([
        { universe: [{ name: "BTC" }, { name: "ETH" }] },
        [
          { funding: "0.0001", markPx: "60000" },
          { funding: "-0.0002", markPx: "3000" },
        ],
      ]),
    );

    const adapter = new HyperliquidAdapter(
      { apiUrl: "https://api.hyperliquid.xyz" },
      transport,
    );
    const rates = await adapter.getFundingRates(["BTC"]);
    expect(rates).toHaveLength(1);
    expect(rates[0]).toMatchObject({
      exchange: "hyperliquid",
      symbol: "BTC",
      rate: 0.0001,
      markPrice: 60_000,
    });
    expect(transport).toHaveBeenCalledOnce();
  });

  it("maps clearinghouse balances and positions", async () => {
    const transport = vi.fn(async (_url: string, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body));
      if (body.type === "clearinghouseState") {
        return jsonResponse({
          marginSummary: { accountValue: "1000", totalMarginUsed: "200" },
          assetPositions: [
            {
              position: {
                coin: "BTC",
                szi: "0.5",
                entryPx: "59000",
                unrealizedPnl: "10",
                leverage: { value: "2" },
              },
            },
          ],
        });
      }
      return jsonResponse({});
    });

    const adapter = new HyperliquidAdapter(
      {
        apiUrl: "https://api.hyperliquid.xyz",
        walletAddress: "0xabc",
      },
      transport,
    );

    const balances = await adapter.getBalances();
    expect(balances[0]).toMatchObject({
      asset: "USDC",
      available: 800,
      total: 1000,
    });

    const positions = await adapter.getPositions();
    expect(positions[0]).toMatchObject({
      symbol: "BTC",
      side: "long",
      size: 0.5,
      entryPrice: 59_000,
    });
  });

  it("posts orders through transport and maps fill status", async () => {
    const transport = vi.fn(async () =>
      jsonResponse({
        status: "ok",
        response: {
          data: {
            statuses: [{ filled: { totalSz: "0.01", avgPx: "60000", oid: "42" } }],
          },
        },
      }),
    );
    const adapter = new HyperliquidAdapter(
      { apiUrl: "https://api.hyperliquid.xyz" },
      transport,
    );
    const result = await adapter.placeOrder({
      symbol: "BTC",
      side: "long",
      size: 0.01,
      type: "market",
    });
    expect(result.status).toBe("filled");
    expect(result.orderId).toBe("42");
    expect(result.avgPrice).toBe(60_000);
  });
});

describe("RiseXAdapter (stubbed transport)", () => {
  it("fetches funding rates and remaps -PERP symbols", async () => {
    const transport = vi.fn(async () =>
      jsonResponse({
        data: [
          {
            symbol: "BTC-PERP",
            fundingRate: "0.0008",
            nextFundingTime: 1_700_000_000_000,
            markPrice: "60100",
          },
        ],
      }),
    );
    const adapter = new RiseXAdapter(
      { apiUrl: "https://api.risex.exchange", apiKey: "k", apiSecret: "s" },
      transport,
    );
    const rates = await adapter.getFundingRates();
    expect(rates[0]).toMatchObject({
      exchange: "risex",
      symbol: "BTC",
      rate: 0.0008,
      markPrice: 60_100,
    });
  });

  it("places buy/sell orders with native symbols", async () => {
    const transport = vi.fn(async (_url: string, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body));
      expect(body.symbol).toBe("ETH-PERP");
      expect(body.side).toBe("sell");
      return jsonResponse({
        data: {
          orderId: "rx-1",
          status: "filled",
          filledSize: "1",
          avgPrice: "3000",
          fee: "1.2",
        },
      });
    });

    const adapter = new RiseXAdapter(
      { apiUrl: "https://api.risex.exchange" },
      transport,
    );
    const result = await adapter.placeOrder({
      symbol: "ETH",
      side: "short",
      size: 1,
      type: "market",
    });
    expect(result).toMatchObject({
      orderId: "rx-1",
      status: "filled",
      avgPrice: 3_000,
      fee: 1.2,
    });
  });

  it("maps balances and positions", async () => {
    const transport = vi.fn(async (url: string) => {
      if (url.endsWith("/v1/balances")) {
        return jsonResponse({
          data: [{ asset: "USDC", available: "500", total: "600" }],
        });
      }
      if (url.endsWith("/v1/positions")) {
        return jsonResponse({
          data: [
            {
              symbol: "BTC-PERP",
              side: "sell",
              size: "0.2",
              entryPrice: "61000",
              unrealizedPnl: "-5",
              leverage: "3",
            },
          ],
        });
      }
      return jsonResponse({ data: [] });
    });

    const adapter = new RiseXAdapter(
      { apiUrl: "https://api.risex.exchange" },
      transport,
    );
    expect(await adapter.getBalances()).toEqual([
      { exchange: "risex", asset: "USDC", available: 500, total: 600 },
    ]);
    expect(await adapter.getPositions()).toEqual([
      expect.objectContaining({
        symbol: "BTC",
        side: "short",
        size: 0.2,
      }),
    ]);
  });
});
