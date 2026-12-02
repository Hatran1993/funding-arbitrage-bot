# Phase 0 research notes (Hyperliquid ↔ RISEx)

Canonical full write-up lives in the Project store:

`/cursor/stores/bc-01a23609-9301-70aa-b038-d07d7e50937e/docs/phase-0-research.md`

This repo file is a short, source-linked summary for implementers. **No unverified numbers are hard-coded for production use.** Mark remaining gaps `[CHƯA XÁC MINH]`.

## Repo state

`funding-arbitrage-bot` is a stub (`README` only) as of this research. Phase 0 is documentation / measurement only — no Phase 1 adapters yet.

## Fee floors (sourced)

| Venue | Source | Tier-0/1 taker | Tier-0/1 maker |
|---|---|---:|---:|
| Hyperliquid | Docs + `POST /info` `userFees` | 4.5 bps | 1.5 bps |
| RISEx | Docs fees page | 3.0 bps | 1.0 bps |

Round-trip open+close both venues: **15 bps** all-taker, **5 bps** all-maker, **11 bps** maker-RISEx + taker-HL.

## Funding

| Venue | Interval | Sign | Key public fields |
|---|---|---|---|
| HL | 1h | + → longs pay shorts | `metaAndAssetCtxs.funding`, `fundingHistory`, `predictedFundings` |
| RISEx | 1h | same | `current_funding_rate`, `funding_rate_8h`, history endpoint; predicted via WS `expected_funding_rate` |

## Symbol overlap (active crypto)

Direct: AAVE, AERO, ARB, BNB, BTC, CHIP, DOGE, ENA, ETH, ETHFI, HYPE, LIT, MON, NEAR, ONDO, PUMP, SOL, STRK, TAO, VVV, WLD, XMR, XRP, ZEC, ZRO.

Aliased: RISEx `1000PEPE` ↔ HL `kPEPE` (marks ≈ equal; lot math still to unit-test).

## Points (official)

Season 1 Ignite: 200k points / week; factors include volume (maker+taker), OI/hold, fees/slippage/markouts, referrals (+10%). **Weights unpublished and change weekly** — do not invent \(w_v,w_{oi}\). Keep Net PnL > 0 hard gate; log activity for later regression.

## Min-edge method

`min_edge_bps ≈ RT_fees + top_of_book_slip_proxy` (impact-at-size `[CHƯA XÁC MINH]`).  
Per-symbol snapshot table is in the store doc §6.2.

## Still open

Point weights; account fee tiers; size impact; multi-day basis series; point treatment of hedged flow; deposit/withdraw latency.

## Links

- https://hyperliquid.gitbook.io/Hyperliquid-docs/trading/funding
- https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees
- https://docs.risechain.com/docs/risex/trading/funding
- https://docs.risechain.com/docs/risex/trading/fees
- https://docs.risechain.com/docs/risex/rewards/points
- https://developer.rise.trade/reference/llms.txt
