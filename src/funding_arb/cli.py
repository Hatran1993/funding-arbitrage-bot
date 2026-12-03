"""CLI entrypoints for Phase 1 paper/sim."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from funding_arb.config import REPO_ROOT, load_config
from funding_arb.sim.engine import SimEngine
from funding_arb.sim.replay_data import load_or_fetch


def cmd_fetch(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    if args.days:
        cfg["sim"]["days"] = args.days
    frames = load_or_fetch(cfg)
    for sym, fr in frames.items():
        print(f"{sym}: {len(fr)} hourly frames")
    return 0


def _prepare_persistent_scenario(cfg: dict, hours: int = 168) -> None:
    """Write synthetic frames with persistent |Δf| above fee floors for the full universe.

    Uses 0.35 bps/h Δf → 72h ≈ 25.2 bps, clearing Phase 0 min_mr + ε + basis buffers
    (including wide_universe basis_buffer 4.0). Spreads/mids reused from live cache when
    present so SPY keeps ~10× HL/RX mark scale; otherwise cohort defaults.
    """
    from funding_arb.sim.replay_data import ReplayFrame, load_frames, save_frames

    replay = Path(cfg["sim"]["replay_dir"])
    if not replay.is_absolute():
        replay = REPO_ROOT / replay
    replay.mkdir(parents=True, exist_ok=True)
    start = 1_700_000_000_000
    # Defaults only when no live cache — not used as fee thresholds.
    cohort_defaults = {
        "majors_crypto": (50000.0, 0.2, 0.05),
        "alts_crypto": (50.0, 1.0, 2.0),
        "commodities": (100.0, 0.3, 1.0),
        "equities_etf": (200.0, 1.0, 2.0),
    }
    sym_cohort = {}
    for cname, syms in (cfg.get("cohorts") or {}).items():
        for s in syms:
            sym_cohort[s] = cname

    delta = 3.5e-5  # 0.35 bps/h
    for sym in cfg["universe"]:
        cache = replay / f"{sym}_frames.json"
        if cache.exists():
            try:
                prev = load_frames(cache)
                mid_hl, mid_rx = prev[-1].hl_mid, prev[-1].rx_mid
                s_hl, s_rx = prev[-1].hl_spread_bps, prev[-1].rx_spread_bps
            except Exception:
                mid_rx, s_hl, s_rx = cohort_defaults.get(sym_cohort.get(sym, ""), (100.0, 1.0, 1.0))
                mid_hl = mid_rx * (10.0 if sym == "SPY" else 1.0)
        else:
            mid_rx, s_hl, s_rx = cohort_defaults.get(sym_cohort.get(sym, ""), (100.0, 1.0, 1.0))
            mid_hl = mid_rx * (10.0 if sym == "SPY" else 1.0)

        frames = [
            ReplayFrame(
                ts_ms=start + i * 3_600_000,
                canonical=sym,
                hl_funding=0.0,
                rx_funding=delta,
                hl_mid=mid_hl,
                rx_mid=mid_rx,
                hl_index=mid_hl,
                rx_index=mid_rx,
                hl_spread_bps=s_hl,
                rx_spread_bps=s_rx,
            )
            for i in range(hours)
        ]
        save_frames(cache, frames)
    cfg["sim"]["use_live_history"] = False


def cmd_sim(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    if args.days:
        cfg["sim"]["days"] = args.days
    if args.seed is not None:
        cfg["sim"]["seed"] = args.seed
    if args.scenario == "persistent":
        hours = int(cfg["sim"]["days"]) * 24
        _prepare_persistent_scenario(cfg, hours=hours)
        out_name = "sim_metrics_persistent.json"
    else:
        out_name = "sim_metrics_live.json"
    engine = SimEngine(cfg)
    metrics = engine.run()
    out_dir = Path(cfg["sim"]["output_dir"])
    if not out_dir.is_absolute():
        out_dir = REPO_ROOT / out_dir
    path = engine.write_report(metrics, out_dir)
    # Keep scenario-specific copy; also refresh primary sim_metrics.json for the run.
    scenario_path = out_dir / out_name
    scenario_path.write_text(path.read_text())
    print(json.dumps(metrics.to_dict(), indent=2))
    print(f"Wrote {path} and {scenario_path}")
    # Exit code 0 even if Net PnL ≤ 0 — report carries status. Use --require-positive for CI gate.
    if args.require_positive and metrics.net_pnl_usd <= 0:
        print("FAIL: Net PnL not positive", file=sys.stderr)
        return 2
    return 0


def cmd_live_snapshot(args: argparse.Namespace) -> int:
    """Read-only public market snapshot (no orders, no secrets)."""
    from funding_arb.adapters.hyperliquid import HyperliquidAdapter
    from funding_arb.adapters.risex import RisexAdapter

    cfg = load_config(args.config)
    c = args.symbol
    hl = HyperliquidAdapter(
        info_url=cfg["venues"]["hyperliquid"]["info_url"],
        symbol_map={c: cfg["symbol_map"][c]["hyperliquid"]},
        maker_bps=cfg["venues"]["hyperliquid"]["fees"]["maker_bps"],
        taker_bps=cfg["venues"]["hyperliquid"]["fees"]["taker_bps"],
    )
    rx = RisexAdapter(
        rest_url=cfg["venues"]["risex"]["rest_url"],
        symbol_map={c: cfg["symbol_map"][c]["risex"]},
        maker_bps=cfg["venues"]["risex"]["fees"]["maker_bps"],
        taker_bps=cfg["venues"]["risex"]["fees"]["taker_bps"],
    )
    hs, rs = hl.get_market_snapshot(c), rx.get_market_snapshot(c)
    print(
        json.dumps(
            {
                "symbol": c,
                "hl": {
                    "mid": hs.mid,
                    "funding_h": hs.funding.rate_hourly,
                    "spread_bps": hs.book.spread_bps,
                },
                "rx": {
                    "mid": rs.mid,
                    "funding_h": rs.funding.rate_hourly,
                    "spread_bps": rs.book.spread_bps,
                },
                "diff_h": rs.funding.rate_hourly - hs.funding.rate_hourly,
            },
            indent=2,
        )
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="funding-arb", description="Funding arb Phase 1 paper/sim")
    p.add_argument(
        "--config",
        default=None,
        help="Path to YAML config (default: config/default.yaml; use config/wide_universe.yaml for alts/HIP-3)",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("fetch-history", help="Fetch public funding history into data/replay/")
    f.add_argument("--days", type=int, default=None)
    f.set_defaults(func=cmd_fetch)

    s = sub.add_parser("sim", help="Run multi-day paper simulation")
    s.add_argument("--days", type=int, default=None)
    s.add_argument("--seed", type=int, default=None)
    s.add_argument(
        "--scenario",
        choices=["live", "persistent"],
        default="live",
        help="live=public funding history; persistent=synthetic edge above Phase 0 min_mr (exit-criteria demo)",
    )
    s.add_argument("--require-positive", action="store_true", help="Exit 2 if Net PnL ≤ 0")
    s.set_defaults(func=cmd_sim)

    l = sub.add_parser("snapshot", help="Live public mid/funding snapshot")
    l.add_argument("--symbol", default="BTC")
    l.set_defaults(func=cmd_live_snapshot)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
