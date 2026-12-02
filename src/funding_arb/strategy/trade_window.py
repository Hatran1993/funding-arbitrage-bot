"""Trade-time window: open/close only during allowed minutes of each hour.

Clock: **UTC** (Hyperliquid funding hour buckets and replay `ts_ms` are UTC epoch ms;
RISEx `end_time` is converted to the same UTC hour floor). Venue-local clocks are
not used.

Assumption: funding settlement / rate flips cluster near minute **:00**, so we
forbid open/close in minutes 0–9 and 56–59. Positions may **hold** through the
forbidden band; only OPEN / CLOSE / FLATTEN actions are gated.

Hourly Phase 1 replay frames are floored to `:00` UTC via `_hour_bucket_ms`.
Those steps are remapped to `hourly_sim_action_minute` (default 30) inside the
allowed window so the sim can still place orders without trading at settle.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional


@dataclass(frozen=True)
class TradeWindow:
    enabled: bool = False
    clock: str = "UTC"
    minute_start_inclusive: int = 10
    minute_end_inclusive: int = 55
    hourly_sim_action_minute: int = 30

    @classmethod
    def from_cfg(cls, cfg: dict[str, Any]) -> "TradeWindow":
        raw = (cfg.get("strategy") or {}).get("trade_window") or {}
        tw = cls(
            enabled=bool(raw.get("enabled", False)),
            clock=str(raw.get("clock", "UTC")),
            minute_start_inclusive=int(raw.get("minute_start_inclusive", 10)),
            minute_end_inclusive=int(raw.get("minute_end_inclusive", 55)),
            hourly_sim_action_minute=int(raw.get("hourly_sim_action_minute", 30)),
        )
        if tw.clock.upper() != "UTC":
            raise ValueError(f"trade_window.clock must be UTC (got {tw.clock!r})")
        if not (0 <= tw.minute_start_inclusive <= tw.minute_end_inclusive <= 59):
            raise ValueError("trade_window minutes must satisfy 0 <= start <= end <= 59")
        if not (tw.minute_start_inclusive <= tw.hourly_sim_action_minute <= tw.minute_end_inclusive):
            raise ValueError(
                "hourly_sim_action_minute must lie inside [minute_start_inclusive, minute_end_inclusive]"
            )
        return tw


def minute_of_hour_utc(ts_ms: int) -> int:
    return datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).minute


def action_ts_ms(frame_ts_ms: int, window: TradeWindow) -> int:
    """Timestamp used for open/close decisions and fills.

    Hour-bucket frames (`minute==0`) are deferred to `hourly_sim_action_minute`
    in the same UTC hour. Other timestamps are left unchanged.
    """
    dt = datetime.fromtimestamp(frame_ts_ms / 1000.0, tz=timezone.utc)
    if dt.minute == 0 and window.enabled:
        dt = dt.replace(minute=window.hourly_sim_action_minute, second=0, microsecond=0)
        return int(dt.timestamp() * 1000)
    return frame_ts_ms


def allows_open_close(ts_ms: int, window: TradeWindow) -> bool:
    if not window.enabled:
        return True
    m = minute_of_hour_utc(ts_ms)
    return window.minute_start_inclusive <= m <= window.minute_end_inclusive


def gate_reason(ts_ms: int, window: TradeWindow) -> Optional[str]:
    if allows_open_close(ts_ms, window):
        return None
    m = minute_of_hour_utc(ts_ms)
    return (
        f"trade window blocked: minute={m:02d} UTC not in "
        f"[{window.minute_start_inclusive:02d},{window.minute_end_inclusive:02d}] "
        f"(hold ok; no open/close near funding :00)"
    )
