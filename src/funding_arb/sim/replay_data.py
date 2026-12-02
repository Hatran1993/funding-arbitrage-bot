"""Build / load multi-day replay frames from public APIs or cache."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional

from funding_arb.adapters.hyperliquid import HyperliquidAdapter
from funding_arb.adapters.risex import RisexAdapter
from funding_arb.types import FundingSnapshot, MarketSnapshot, TopOfBook


@dataclass
class ReplayFrame:
    ts_ms: int
    canonical: str
    hl_funding: float
    rx_funding: float
    hl_mid: float
    rx_mid: float
    hl_index: float
    rx_index: float
    hl_spread_bps: float
    rx_spread_bps: float
    hl_oi: float = 0.0
    rx_oi: float = 0.0

    def to_snapshots(self) -> dict[str, MarketSnapshot]:
        def book(mid: float, spread_bps: float, ts: int) -> TopOfBook:
            half = mid * (spread_bps / 1e4) / 2.0
            return TopOfBook(
                bid=mid - half,
                ask=mid + half,
                bid_size=1.0,
                ask_size=1.0,
                ts_ms=ts,
            )

        hl_book = book(self.hl_mid, self.hl_spread_bps, self.ts_ms)
        rx_book = book(self.rx_mid, self.rx_spread_bps, self.ts_ms)
        return {
            "hyperliquid": MarketSnapshot(
                venue="hyperliquid",
                canonical=self.canonical,
                mark=self.hl_mid,
                index=self.hl_index,
                mid=self.hl_mid,
                book=hl_book,
                funding=FundingSnapshot(self.hl_funding, self.hl_funding, None, self.ts_ms),
                open_interest=self.hl_oi,
                ts_ms=self.ts_ms,
            ),
            "risex": MarketSnapshot(
                venue="risex",
                canonical=self.canonical,
                mark=self.rx_mid,
                index=self.rx_index,
                mid=self.rx_mid,
                book=rx_book,
                funding=FundingSnapshot(self.rx_funding, self.rx_funding, None, self.ts_ms),
                open_interest=self.rx_oi,
                ts_ms=self.ts_ms,
            ),
        }


def _hour_bucket_ms(ts_ms: int) -> int:
    return (ts_ms // 3_600_000) * 3_600_000


def fetch_and_build_frames(
    *,
    cfg: dict[str, Any],
    canonicals: list[str],
    days: int,
    replay_dir: Path,
) -> dict[str, list[ReplayFrame]]:
    replay_dir.mkdir(parents=True, exist_ok=True)
    out: dict[str, list[ReplayFrame]] = {}
    now_ms = int(time.time() * 1000)
    start_ms = now_ms - days * 24 * 3600 * 1000

    hl_map = {c: cfg["symbol_map"][c]["hyperliquid"] for c in canonicals}
    rx_map = {c: cfg["symbol_map"][c]["risex"] for c in canonicals}
    hl_fees = cfg["venues"]["hyperliquid"]["fees"]
    rx_fees = cfg["venues"]["risex"]["fees"]

    hl = HyperliquidAdapter(
        info_url=cfg["venues"]["hyperliquid"]["info_url"],
        symbol_map=hl_map,
        maker_bps=hl_fees["maker_bps"],
        taker_bps=hl_fees["taker_bps"],
    )
    rx = RisexAdapter(
        rest_url=cfg["venues"]["risex"]["rest_url"],
        symbol_map=rx_map,
        maker_bps=rx_fees["maker_bps"],
        taker_bps=rx_fees["taker_bps"],
    )

    # Live spread snapshot once (basis series multi-day still thin — Phase 0).
    live_spreads: dict[str, tuple[float, float, float, float]] = {}
    for c in canonicals:
        try:
            hs = hl.get_market_snapshot(c)
            rs = rx.get_market_snapshot(c)
            live_spreads[c] = (hs.book.spread_bps, rs.book.spread_bps, hs.mid, rs.mid)
        except Exception:
            # Phase 0 snapshot fallbacks
            defaults = {"BTC": (0.17, 0.02, 60000.0, 60000.0), "ETH": (0.60, 0.06, 1700.0, 1700.0)}
            live_spreads[c] = defaults.get(c, (1.0, 1.0, 100.0, 100.0))

    for c in canonicals:
        cache_path = replay_dir / f"{c}_frames.json"
        try:
            hl_hist = hl.funding_history(c, start_ms)
            rx_hist = rx.funding_history(c, limit=min(days * 24 + 24, 1000))
        except Exception as e:
            if cache_path.exists():
                out[c] = load_frames(cache_path)
                continue
            raise RuntimeError(f"Failed to fetch history for {c} and no cache: {e}") from e

        hl_by_hour: dict[int, float] = {}
        hl_idx: dict[int, float] = {}
        for row in hl_hist:
            t = _hour_bucket_ms(int(row["time"]))
            if t < start_ms:
                continue
            hl_by_hour[t] = float(row["fundingRate"])

        rx_by_hour: dict[int, tuple[float, float]] = {}
        for row in rx_hist:
            # end_time is settlement instant
            t = _hour_bucket_ms(_ns_to_ms(row["end_time"]))
            if t < start_ms:
                continue
            rx_by_hour[t] = (float(row["funding_rate"]), float(row["index_price"]))

        s_hl, s_rx, mid_hl0, mid_rx0 = live_spreads[c]
        # Align on intersection of hours
        hours = sorted(set(hl_by_hour) & set(rx_by_hour))
        if len(hours) < 24:
            # If intersection thin, use union with forward-fill
            hours = sorted(set(hl_by_hour) | set(rx_by_hour))
        frames: list[ReplayFrame] = []
        last_hl_f = 0.0
        last_rx_f = 0.0
        last_rx_idx = mid_rx0
        for t in hours:
            if t in hl_by_hour:
                last_hl_f = hl_by_hour[t]
            if t in rx_by_hour:
                last_rx_f, last_rx_idx = rx_by_hour[t]
            # Price path: pin to latest index / live mid (no multi-day basis series — Phase 0 gap).
            # Small synthetic basis noise from spread only.
            hl_mid = last_rx_idx * (mid_hl0 / mid_rx0) if mid_rx0 else mid_hl0
            frames.append(
                ReplayFrame(
                    ts_ms=t,
                    canonical=c,
                    hl_funding=last_hl_f,
                    rx_funding=last_rx_f,
                    hl_mid=hl_mid,
                    rx_mid=last_rx_idx,
                    hl_index=hl_mid,
                    rx_index=last_rx_idx,
                    hl_spread_bps=s_hl,
                    rx_spread_bps=s_rx,
                )
            )
        save_frames(cache_path, frames)
        # Also dump raw histories for audit
        (replay_dir / f"{c}_hl_funding.json").write_text(json.dumps(hl_hist[-days * 24 :], indent=2))
        (replay_dir / f"{c}_rx_funding.json").write_text(json.dumps(rx_hist[: days * 24], indent=2))
        out[c] = frames
    return out


def _ns_to_ms(ns: int | str) -> int:
    return int(int(ns) / 1_000_000)


def save_frames(path: Path, frames: list[ReplayFrame]) -> None:
    path.write_text(json.dumps([asdict(f) for f in frames], indent=2))


def load_frames(path: Path) -> list[ReplayFrame]:
    data = json.loads(path.read_text())
    return [ReplayFrame(**row) for row in data]


def load_or_fetch(cfg: dict[str, Any]) -> dict[str, list[ReplayFrame]]:
    sim = cfg["sim"]
    replay_dir = Path(sim["replay_dir"])
    if not replay_dir.is_absolute():
        from funding_arb.config import REPO_ROOT

        replay_dir = REPO_ROOT / replay_dir
    canonicals = list(cfg["universe"])
    days = int(sim["days"])

    if not sim.get("use_live_history", True):
        out = {}
        for c in canonicals:
            p = replay_dir / f"{c}_frames.json"
            if not p.exists():
                raise FileNotFoundError(f"Missing replay cache {p}; set sim.use_live_history true once")
            out[c] = load_frames(p)
        return out

    try:
        return fetch_and_build_frames(cfg=cfg, canonicals=canonicals, days=days, replay_dir=replay_dir)
    except Exception:
        # Fall back to cache if present
        out = {}
        missing = []
        for c in canonicals:
            p = replay_dir / f"{c}_frames.json"
            if p.exists():
                out[c] = load_frames(p)
            else:
                missing.append(c)
        if missing:
            raise
        return out
