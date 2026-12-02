"""UTC trade-window helpers for open/close gating."""

from datetime import datetime, timezone

from funding_arb.strategy.trade_window import (
    TradeWindow,
    action_ts_ms,
    allows_open_close,
    gate_reason,
    minute_of_hour_utc,
)


def _ts(hour: int, minute: int) -> int:
    dt = datetime(2026, 12, 2, hour, minute, 0, tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def test_allows_minutes_10_through_55():
    tw = TradeWindow(enabled=True)
    assert allows_open_close(_ts(12, 10), tw)
    assert allows_open_close(_ts(12, 55), tw)
    assert not allows_open_close(_ts(12, 9), tw)
    assert not allows_open_close(_ts(12, 56), tw)
    assert not allows_open_close(_ts(12, 0), tw)


def test_hour_bucket_remaps_to_action_minute():
    tw = TradeWindow(enabled=True, hourly_sim_action_minute=30)
    raw = _ts(15, 0)
    act = action_ts_ms(raw, tw)
    assert minute_of_hour_utc(act) == 30
    assert allows_open_close(act, tw)
    assert gate_reason(act, tw) is None


def test_disabled_window_allows_all():
    tw = TradeWindow(enabled=False)
    assert allows_open_close(_ts(1, 0), tw)
    assert action_ts_ms(_ts(1, 0), tw) == _ts(1, 0)
