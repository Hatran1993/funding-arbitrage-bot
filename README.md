# funding-arbitrage-bot

Exchange-agnostic **funding-rate arbitrage** between Hyperliquid and RISEx, with a hard constraint: **Net PnL must stay positive** (never farm Risex points at a cash loss).

**Phase:** 1 — paper / simulation only. No live order signing. No secrets required.

Strategy doc & Phase 0 research live in the Project store; a short Phase 0 summary is under `docs/phase-0-research.md`.

## Quick start (Phase 1 sim)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# Optional: refresh public funding history into data/replay/
python -m funding_arb.cli fetch-history --days 7

# BTC/ETH baseline
python -m funding_arb.cli sim --scenario live --days 7

# Wide universe (prior): alts + HIP-3
python -m funding_arb.cli --config config/wide_universe.yaml sim --scenario live --days 7

# Strict xyz growth filter (tradeXYZ): growth + vol/OI>150k USD + cross + Risex map
python3 scripts/filter_xyz_universe.py
python -m funding_arb.cli --config config/xyz_growth_filtered.yaml fetch-history --days 7
python -m funding_arb.cli --config config/xyz_growth_filtered.yaml sim --scenario live --days 7
python -m funding_arb.cli --config config/xyz_growth_filtered.yaml sim --scenario persistent --days 7

# Read-only live mids/funding (no orders)
python -m funding_arb.cli snapshot --symbol BTC
python -m funding_arb.cli --config config/xyz_growth_filtered.yaml snapshot --symbol NVDA
```

Config: rotate **OFF**, maker-prefer — [`config/README.md`](config/README.md), [`config/xyz_growth_filtered.yaml`](config/xyz_growth_filtered.yaml).

Metrics: `data/sim_out*/sim_metrics_*.json`. Notes: [`docs/phase-1-notes.md`](docs/phase-1-notes.md).

## Architecture

```
Strategy / Risk  →  DualLegSimulator  →  VenueAdapter (HL | RISEx)
                         ↑
                   paper fills only in Phase 1
```

- `VenueAdapter` is the only venue boundary — strategy never hardcodes HL/RISEx HTTP.
- Hyperliquid + RISEx adapters: **real public reads** where useful; **mock/replay fills**.
- Dual-leg simulator: per-venue latency, partial fills, skew flatten.
- Net PnL gate: `E[funding − fees − slip − basis buffer] ≥ ε` before any open/rotate.
- Rotate policy default **OFF** until point weights are observed.

## Metrics (Phase 1 checklist)

| Metric | Meaning |
|---|---|
| Net PnL | Cash after funding, basis, fees, slippage (points excluded) |
| Volume Risex | Sum of Risex fill notional |
| OI-time | ∫ \|Risex position\| × mid dt (USD·hours) |
| Max drawdown | Peak-to-trough on sim equity curve |
| Hedge skew | Max \|notional leg imbalance\| during dual-leg execution |

## Tests

```bash
pytest -q
```

## Phase 2 warning

Do **not** enable live trading or add signing secrets in this phase. Paper/sim only.
