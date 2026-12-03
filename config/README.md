# Config defaults (Phase 1 paper / simulation)

This directory holds **versioned, sourced** thresholds. Strategy code must not invent fee numbers.

## User-approved Phase 1 defaults

| Knob | Default | Rationale |
|---|---|---|
| `rotate.enabled` | **OFF** | Point weights unpublished (Phase 0 §5); avoid churn until observed. Strategy §8.2. |
| `universe` | **BTC, ETH** | Highest liquidity / lowest min-edge in Phase 0 §6.2. Optional symbols stay commented. |
| `execution.prefer_maker` | **true** | Maker-prefer on RISEx; hedge on HL as taker when needed (`mr` path). |
| `epsilon_bps` | **1.0** | Small positive buffer *beyond* break-even (`min_edge`). Not a fee. |
| `entry_lookback_hours` | **72** | Entry edge uses trailing mean \|Δf\| over the hold horizon (no spike extrapolation). |
| `min_hold_hours` | **24** | Soft edge-exit only after min hold; risk flatten still immediate. |
| Secrets / live signing | **none** | Phase 1 is paper/sim only. |

## ε / min expected Net PnL

Break-even floors come from Phase 0 research (`docs/phase-0-research.md` §6), Tier-0/1 docs fees + snapshot top-of-book slip proxy:

| Symbol | Path | `min_edge_bps` (sourced snapshot 2026-12-02) | ε buffer | Gate = min_edge + ε |
|---|---|---:|---:|---:|
| BTC | maker-RX + taker-HL (`mr`) | 11.4 | 1.0 | **12.4 bps** of notional / cycle |
| ETH | `mr` | 12.3 | 1.0 | **13.3 bps** |
| BTC | all-maker (`mm`) | 5.2 | 1.0 | 6.2 (alt if both legs maker-fill in sim) |
| ETH | `mm` | 5.7 | 1.0 | 6.7 |

**Fee sources (do not invent):**

- Hyperliquid **validator-operated** Tier 0: taker 4.5 bps, maker 1.5 bps — [HL fees docs](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) + live `userFees` (`cross=0.00045`, `add=0.00015`). Used by `default.yaml` (BTC/ETH).
- Hyperliquid **HIP-3 growth mode** (tradeXYZ, `deployerFeeScale=1`, Tier 0, no staking/referral): taker **0.9 bps**, maker **0.3 bps**.
  - HL docs: `growthModeScale = 0.1` (≥90% cut) and `scaleIfHip3 = 2` when scale=1 → `0.045% × 2 × 0.1 = 0.009%` taker / `0.015% × 2 × 0.1 = 0.003%` maker.
  - Matches [trade[XYZ] Growth Mode Tier 0 table](https://docs.trade.xyz/perp-mechanics/fees/) (0.0090% / 0.0030%).
  - Live `metaAndAssetCtxs` `dex=xyz`: filtered markets have `growthMode=enabled`, `deployerFeeScale=1.0`.
  - Audit: `data/xyz_growth_fee_verification.json`. Used by `xyz_spread_filtered.yaml`.
  - **Do not** use validator 4.5/1.5 on growth HIP-3 (understates edge) or standard HIP-3 9.0/3.0 without growth (overstates fees).
- RISEx Tier 1: taker 3.0 bps, maker 1.0 bps — [RISEx fees docs](https://docs.risechain.com/docs/risex/trading/fees).

Round-trip = open+close on both venues (4 fills). Validator path examples: `tt=15`, `mm=5`, `mr=11` bps before slip. Growth-xyz + RISEx all-maker RT fees ≈ `2×0.3 + 2×1.0 = 2.6` bps before slip.

Slippage in Phase 1 sim uses live/replay top-of-book spread proxies (same method as Phase 0). Impact-at-size remains `[CHƯA XÁC MINH]` — not hard-coded.

## Net PnL gate (non-negotiable)

`E[Net PnL_cycle] >= epsilon` after fees + slip buffer + basis buffer. Point proxies (volume / OI-time) rank opportunities **only after** the gate passes. Never open or rotate to farm points at expected Net PnL ≤ 0.

## Files

- `default.yaml` — BTC/ETH baseline paper/sim
- `wide_universe.yaml` — alts + HIP-3 stocks/commodities (QQQ excluded; SPY↔`xyz:SP500` notional-matched)
- Override with `--config path/to.yaml`

### Wide universe notes

- HL HIP-3 coins use qualified names (`xyz:NVDA`, `xyz:GOLD`, `xyz:SKHX` — never `xyz:SKHY`).
- Prefer `xyz:` when multi-dex (`io:` alternate unused in Phase 1).
- Per-symbol `min_edge_fallback_bps` only lists Phase 0 §6.2 snapshot values; HIP-3 / others use live fee+slip only (impact-at-size `[CHƯA XÁC MINH]`).
- Cohort keys: `majors_crypto`, `alts_crypto`, `commodities`, `equities_etf`.

### Strict xyz growth filter (`xyz_growth_filtered.yaml`)

User filter (ALL required), applied via `scripts/filter_xyz_universe.py` → `data/xyz_filter_audit.json`:

1. HL dex **`xyz`** only (tradeXYZ / XYZ in `perpDexs`)
2. `growthMode == "enabled"` on universe meta
3. `dayNtlVlm` **> 150k USD** and `openInterest * markPx` **> 150k USD**
4. Cross-capable: reject `marginMode` ∈ {`noCross`,`strictIsolated`} and `onlyIsolated=true`
5. Phase 0 RISEx map; QQQ excluded; no `io:`

### Strict xyz + spread filter (`xyz_spread_filtered.yaml`)

Same as above **plus**:

6. HL TOB spread **< 0.07% (7 bps)**
7. RISEx TOB spread **< 0.07% (7 bps)**
8. **Trade window (UTC):** open/close/flatten only when minute ∈ **[10, 55]** inclusive. Holds may continue through the forbidden band (near funding `:00`).
   - Clock is **UTC** (replay `ts_ms` / HL hour buckets), not a venue-local wall clock.
   - Hourly sim frames are floored to `:00` UTC → open/close fills are stamped at `hourly_sim_action_minute` (default **:30**) inside the window.
   - Assumption: avoid trading around funding settle near `:00`.

Formula: `spread_frac = (best_ask - best_bid) / mid` with `mid = (bid+ask)/2`; require `spread_frac < 0.0007`.

HL growth-mode fees in this config: maker **0.3** / taker **0.9** bps (`data/xyz_growth_fee_verification.json`).

Refresh: `python3 scripts/filter_xyz_universe.py --out data/xyz_spread_filter_audit.json`

### Tighter spreads (`xyz_tight_spread_filtered.yaml`)

Same stack as `xyz_spread_filtered.yaml` (growth fees + trade window) but:

6′. HL TOB spread **< 0.03% (3 bps)**
7′. RISEx TOB spread **< 0.04% (4 bps)**

Refresh: `python3 scripts/filter_xyz_universe.py --out data/xyz_tight_spread_filter_audit.json`

### Entry basis gate (`xyz_entry_basis_filtered.yaml`)

Same as `xyz_tight_spread_filtered.yaml` plus **OPEN-only** cross-venue basis:

```
hl_unit = hl_mid / hl_per_rx_scale   # SPY scale=10; else 1
rx_unit = rx_mid
basis_frac = (short_unit - long_unit) / ((short_unit+long_unit)/2)
require basis_frac >= 0.0015   # 15 bps; short more expensive than long
```

CLOSE/FLATTEN unchanged (strategy soft-exit / risk still apply).

### Risk caps (`xyz_risk_caps_filtered.yaml`)

Same as entry-basis stack plus Risk Guard (strategy §6.1–6.2):

- **Concentration (always):** `notional ≤ 40% × MaxPortfolioNotional` (`starting_equity × max_leverage` unless overridden).
- **Per-venue |NetDir|/Gross ≤ 40%:** enforced **only when open positions ≥ 4** (`venue_balance_min_positions`).

### Rotate ON (`xyz_rotate_on_filtered.yaml`)

Same as risk-caps stack with `strategy.rotate.enabled: true` (§3.6):

- After `min_hold_hours`, emit CLOSE (rotate) only if the *new* cycle still passes Net PnL ≥ ε, entry basis ≥15 bps, and remaining edge covers full RT rotate cost + ε.
- Never rotate to farm volume/points at expected Net PnL ≤ 0.
- Metrics note: `Rotate=ON: signaled / rejected_gate / rejected_budget`.
