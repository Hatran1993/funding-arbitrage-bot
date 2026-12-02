# Phase 1 paper / sim notes

Full report (xyz growth filter): Project store `docs/phase-1-sim-report.md`.

## Configs

| File | Universe |
|---|---|
| `config/default.yaml` | BTC + ETH baseline |
| `config/wide_universe.yaml` | Broad alts + HIP-3 (prior) |
| `config/xyz_growth_filtered.yaml` | **Strict** xyz growth/OI/vol/cross + Risex map (19 symbols) |

Filter audit: `scripts/filter_xyz_universe.py` → `data/xyz_filter_audit.json`.

## Run (xyz filtered)

```bash
python3 scripts/filter_xyz_universe.py
python -m funding_arb.cli --config config/xyz_growth_filtered.yaml fetch-history --days 7
python -m funding_arb.cli --config config/xyz_growth_filtered.yaml sim --scenario live --days 7
python -m funding_arb.cli --config config/xyz_growth_filtered.yaml sim --scenario persistent --days 7
```

## Snapshot (2026-12-02)

| Scenario | Net PnL | Commodities | Equities/ETF | Notes |
|---|---:|---:|---:|---|
| Live 7d | **-14.59** | 0 (flat) | -14.52 | 3k+ gate rejects |
| Persistent | **+65.62** | +9.80 | +55.82 | Exit Net PnL > 0 **MET**; 19/0 cycles |

Artifacts: `data/sim_out_xyz_filtered/sim_metrics_*.json`.
