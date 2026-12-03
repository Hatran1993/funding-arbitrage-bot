"""End-to-end sim on synthetic frames with guaranteed positive funding edge."""

from __future__ import annotations

import json
from pathlib import Path

from funding_arb.config import load_config
from funding_arb.sim.engine import SimEngine
from funding_arb.sim.replay_data import ReplayFrame, save_frames


def _write_synthetic(replay_dir: Path, hours: int = 96) -> None:
    replay_dir.mkdir(parents=True, exist_ok=True)
    start = 1_700_000_000_000
    for sym, mid in [("BTC", 60000.0), ("ETH", 1700.0)]:
        frames = []
        for i in range(hours):
            # Persistent RX > HL funding: ~0.4 bps/h → 72h ≈ 28.8 bps > min_mr+ε
            frames.append(
                ReplayFrame(
                    ts_ms=start + i * 3_600_000,
                    canonical=sym,
                    hl_funding=0.0,
                    rx_funding=4e-5,
                    hl_mid=mid,
                    rx_mid=mid,
                    hl_index=mid,
                    rx_index=mid,
                    hl_spread_bps=0.17 if sym == "BTC" else 0.60,
                    rx_spread_bps=0.02 if sym == "BTC" else 0.06,
                )
            )
        save_frames(replay_dir / f"{sym}_frames.json", frames)


def test_synthetic_multiday_net_pnl_positive(tmp_path: Path, monkeypatch):
    replay = tmp_path / "replay"
    out = tmp_path / "out"
    _write_synthetic(replay, hours=120)

    cfg = load_config()
    cfg["sim"]["use_live_history"] = False
    cfg["sim"]["replay_dir"] = str(replay)
    cfg["sim"]["output_dir"] = str(out)
    cfg["sim"]["days"] = 5
    cfg["sim"]["seed"] = 1
    # Make maker fills reliable in unit test
    cfg["execution"]["partial_fill"]["enabled"] = False
    cfg["execution"]["maker_fill_probability"] = 1.0

    engine = SimEngine(cfg)
    metrics = engine.run()
    engine.write_report(metrics, out)

    assert metrics.hours_simulated > 24
    assert metrics.net_pnl_usd > 0
    assert metrics.rejected_for_points >= 0
    # No cycle should be opened when gate fails — losing_cycles may be 0 with strong edge
    assert metrics.risex_volume_usd > 0
    assert metrics.oi_time_usd_hours > 0
    data = json.loads((out / "sim_metrics.json").read_text())
    assert data["metrics"]["net_pnl_usd"] > 0


def test_weak_edge_opens_nothing(tmp_path: Path):
    replay = tmp_path / "replay"
    replay.mkdir()
    start = 1_700_000_000_000
    for sym, mid in [("BTC", 60000.0), ("ETH", 1700.0)]:
        frames = [
            ReplayFrame(
                ts_ms=start + i * 3_600_000,
                canonical=sym,
                hl_funding=1e-6,
                rx_funding=1.05e-6,
                hl_mid=mid,
                rx_mid=mid,
                hl_index=mid,
                rx_index=mid,
                hl_spread_bps=0.17,
                rx_spread_bps=0.02,
            )
            for i in range(72)
        ]
        save_frames(replay / f"{sym}_frames.json", frames)

    cfg = load_config()
    cfg["sim"]["use_live_history"] = False
    cfg["sim"]["replay_dir"] = str(replay)
    cfg["sim"]["output_dir"] = str(tmp_path / "out")
    cfg["execution"]["partial_fill"]["enabled"] = False

    metrics = SimEngine(cfg).run()
    assert metrics.cycles == 0
    assert metrics.rejected_gate > 0
    assert metrics.rejected_for_points > 0
    assert metrics.risex_volume_usd == 0
