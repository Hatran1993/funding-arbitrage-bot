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

# Multi-day paper sim on live public funding history
python -m funding_arb.cli sim --scenario live --days 7

# Exit-criteria demo: persistent synthetic edge above Phase 0 min_mr floors
python -m funding_arb.cli sim --scenario persistent --days 7

# Read-only live mids/funding (no orders)
python -m funding_arb.cli snapshot --symbol BTC
```

Config defaults (rotate **OFF**, universe **BTC+ETH**, maker-prefer, ε from Phase 0 min-edge + 1 bps buffer): see [`config/README.md`](config/README.md) and [`config/default.yaml`](config/default.yaml).

Sim metrics: `data/sim_out/sim_metrics_live.json`, `data/sim_out/sim_metrics_persistent.json`. Phase 1 write-up: [`docs/phase-1-notes.md`](docs/phase-1-notes.md).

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
