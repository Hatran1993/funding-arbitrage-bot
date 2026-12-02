# Phase 0 research notes (Hyperliquid ↔ RISEx)

Canonical full write-up:

`/cursor/stores/bc-01a23609-9301-70aa-b038-d07d7e50937e/docs/phase-0-research.md`

This repo file is a short, source-linked summary. **No unverified numbers for production.** Gaps marked `[CHƯA XÁC MINH]`.

## Repo state

Stub repo at research time. Phase 0 = docs/measurement only.

## Fee floors (sourced)

| Venue | Source | Tier-0/1 taker | Tier-0/1 maker |
|---|---|---:|---:|
| Hyperliquid | Docs + `userFees` | 4.5 bps | 1.5 bps |
| RISEx | Docs fees page | 3.0 bps | 1.0 bps |

RT open+close both venues: **15 bps** all-taker, **5 bps** all-maker, **11 bps** maker-RISEx + taker-HL.

## Funding

Both venues: **1h** settlement; +rate → longs pay shorts. HL: core `metaAndAssetCtxs` / `fundingHistory` / `predictedFundings`. RISEx: `current_funding_rate` + history; predicted via WS `expected_funding_rate`.

## Symbol overlap (corrected for HIP-3)

**Do not use core `meta` alone** for equities/commodities. Query:

- `{"type":"perpDexs"}`
- `{"type":"metaAndAssetCtxs","dex":"xyz"}` (tradeXYZ)
- `{"type":"metaAndAssetCtxs","dex":"io"}` (EntropyIO — prefix **`io:`**, not `oi:`)

**Counts (62 RISEx active):** mapped **61** · unmatched **1** (`QQQ`).

Naming quirks (sourced marks): `BZ`→`xyz:BRENTOIL`, `XAU`→`xyz:GOLD`, `XAG`→`xyz:SILVER`, `SKHYNIX`→`xyz:SKHX` (reject `xyz:SKHY`), `CL`→`xyz:CL` (WTI). `SPY`↔`xyz:SP500` same underlying with **≈10×** notional scale (user-confirmed). `QQQ` left unmatched (do not map to `TQQQ`). Multi-dex equities default to `xyz:` with `io:` alternate.

Full tables: store doc §3.

## Phase 1 universe

Still **BTC/ETH first** under Net PnL gate. HIP-3 overlap enables more symbols later only after per-market edge/depth/fee checks — not by default.

## Points (official)

Season 1 Ignite: 200k pts/week; volume + OI/hold + costs; weights unpublished. Net PnL > 0 hard gate.

## Links

- https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals
- https://hyperliquid.gitbook.io/Hyperliquid-docs/trading/funding
- https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees
- https://docs.risechain.com/docs/risex/trading/funding
- https://docs.risechain.com/docs/risex/trading/fees
- https://docs.risechain.com/docs/risex/rewards/points
- https://developer.rise.trade/reference/llms.txt
