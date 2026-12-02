# Phase 1 paper / sim notes

Full report (wide universe): Project store `docs/phase-1-sim-report.md`.

## Configs

| File | Universe |
|---|---|
| `config/default.yaml` | BTC + ETH baseline |
| `config/wide_universe.yaml` | Alts + HIP-3 stocks/commodities (QQQ excluded; SPY↔`xyz:SP500` ~10×) |

## Run (wide)

```bash
pip install -e ".[dev]"
python -m funding_arb.cli --config config/wide_universe.yaml fetch-history --days 7
python -m funding_arb.cli --config config/wide_universe.yaml sim --scenario live --days 7
python -m funding_arb.cli --config config/wide_universe.yaml sim --scenario persistent --days 7
pytest -q
```

## Snapshot results (2026-12-02, wide)

| Scenario | Net PnL | Alts | Commodities | Equities/ETF | Notes |
|---|---:|---:|---:|---:|---|
| Live 7d | **-40.36** | -19.59 | 0 (flat) | -20.91 | Gate rejects 9.5k; majors flat |
| Persistent | **+30.21** | +4.61 | -3.77 | +23.58 | Exit Net PnL > 0 **MET** |

Artifacts: `data/sim_out_wide/sim_metrics_*.json`.
