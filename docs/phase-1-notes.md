# Phase 1 paper / sim notes

Full report: Project store `docs/phase-1-sim-report.md`.

## Run

```bash
pip install -e ".[dev]"
python -m funding_arb.cli fetch-history --days 7
python -m funding_arb.cli sim --scenario live --days 7
python -m funding_arb.cli sim --scenario persistent --days 7   # exit-criteria demo
pytest -q
```

## Snapshot results (2026-12-02)

| Scenario | Net PnL | Cycles | Gate rejects | Notes |
|---|---:|---:|---:|---|
| Live 7d public history | 0.00 | 0 | 336 | Flat — edge below Phase 0 `min_mr`+ε |
| Persistent synthetic | +12.84 | 2 wins | 142 (warmup) | Exit Net PnL > 0 **MET** |

Artifacts: `data/sim_out/sim_metrics_live.json`, `data/sim_out/sim_metrics_persistent.json`.
