"""Rotate ON only when new-cycle Net PnL clears; never farm-at-loss."""

from funding_arb.strategy.edge import EdgeEstimate
from funding_arb.strategy.risk import RiskGuard
from funding_arb.strategy.rules import FundingArbStrategy, OpenPosition
from funding_arb.types import FundingSnapshot, IntentKind, MarketSnapshot, TopOfBook


def _cfg(rotate: bool = True) -> dict:
    return {
        "strategy": {
            "rotate": {"enabled": rotate, "min_hold_hours": 24},
            "epsilon_bps": 1.0,
            "hold_horizon_hours": 72,
            "entry_lookback_hours": 72,
            "min_hold_hours": 24,
            "basis_buffer_bps": 4.0,
            "prefer_maker": True,
            "target_notional_usd": 2000.0,
            "min_edge_fallback_bps": {},
            "trade_window": {
                "enabled": True,
                "clock": "UTC",
                "minute_start_inclusive": 10,
                "minute_end_inclusive": 55,
                "hourly_sim_action_minute": 30,
            },
            "entry_basis": {
                "enabled": True,
                "min_frac": 0.0015,
                "applies_to": ["open"],
                "hl_per_rx_scale": {},
            },
        }
    }


def _snap(venue: str, mid: float) -> MarketSnapshot:
    half = mid * 0.0001
    return MarketSnapshot(
        venue=venue,
        canonical="AAPL",
        mark=mid,
        index=mid,
        mid=mid,
        book=TopOfBook(mid - half, mid + half, 1.0, 1.0, 0),
        funding=FundingSnapshot(0.0, 0.0, None, 0),
        open_interest=0,
        ts_ms=0,
    )


def _edge(*, passes: bool, net_bps: float = 5.0, rt: float = 2.6, slip: float = 1.0) -> EdgeEstimate:
    return EdgeEstimate(
        canonical="AAPL",
        short_venue="risex",
        long_venue="hyperliquid",
        funding_diff_hourly=1e-5,
        expected_funding_bps=20.0,
        rt_fee_bps=rt,
        slip_bps=slip,
        basis_buffer_bps=4.0,
        min_edge_bps=rt + slip + 4.0 + 1.0,
        expected_net_bps=net_bps,
        passes_gate=passes,
        hold_hours=72,
        notional_usd=2000.0,
        reason="test",
    )


def _pos(edge: EdgeEstimate) -> OpenPosition:
    return OpenPosition(
        canonical="AAPL",
        short_venue=edge.short_venue,
        long_venue=edge.long_venue,
        size_base=1.0,
        notional_usd=2000.0,
        opened_ts_ms=0,
        entry_edge=edge,
        hours_held=24.0,
    )


def _strategy() -> FundingArbStrategy:
    return FundingArbStrategy(
        _cfg(True),
        RiskGuard(
            max_leverage=3.0,
            min_margin_buffer_pct=0.0,
            flatten_on_funding_flip=False,
            kill_switch_on_venue_down=False,
            max_skew_usd=150,
            max_portfolio_notional_usd=150000.0,
            concentration_cap_frac=0.40,
            venue_net_dir_gross_cap_frac=0.40,
            venue_balance_min_positions=4,
        ),
    )


def test_rotate_rejects_when_new_cycle_fails_gate():
    s = _strategy()
    edge = _edge(passes=False, net_bps=-1.0)
    # Favorable basis so only Net PnL gate blocks.
    hl = _snap("hyperliquid", 100.0)
    rx = _snap("risex", 100.5)  # short RX more expensive → favorable
    out = s._maybe_rotate(
        open_pos=_pos(edge),
        edge=edge,
        hl=hl,
        rx=rx,
        remaining=10.0,
        action_ts=30 * 60_000,
    )
    assert out is None
    assert s.state.rotates_rejected_gate == 1
    assert s.state.rotates_signaled == 0


def test_rotate_rejects_when_remaining_below_rt_cost():
    s = _strategy()
    edge = _edge(passes=True, net_bps=8.0, rt=2.6, slip=1.0)
    hl = _snap("hyperliquid", 100.0)
    rx = _snap("risex", 100.5)
    # remaining 2.0 < (2.6+1.0)+1.0 ε
    out = s._maybe_rotate(
        open_pos=_pos(edge),
        edge=edge,
        hl=hl,
        rx=rx,
        remaining=2.0,
        action_ts=30 * 60_000,
    )
    assert out is None
    assert s.state.rotates_rejected_budget == 1


def test_rotate_signals_close_when_gates_clear():
    s = _strategy()
    edge = _edge(passes=True, net_bps=8.0, rt=2.6, slip=1.0)
    hl = _snap("hyperliquid", 100.0)
    rx = _snap("risex", 100.5)
    out = s._maybe_rotate(
        open_pos=_pos(edge),
        edge=edge,
        hl=hl,
        rx=rx,
        remaining=10.0,
        action_ts=30 * 60_000,
    )
    assert out is not None
    assert out.kind == IntentKind.CLOSE
    assert out.reason.startswith("rotate:")
    assert s.state.rotates_signaled == 1
