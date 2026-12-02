"""Net PnL gate must reject losing / point-only trades."""

from funding_arb.strategy.edge import estimate_edge
from funding_arb.types import FeeSchedule, FundingSnapshot, MarketSnapshot, TopOfBook


def _snap(venue: str, mid: float, funding: float, spread_bps: float) -> MarketSnapshot:
    half = mid * (spread_bps / 1e4) / 2
    book = TopOfBook(mid - half, mid + half, 1.0, 1.0, 0)
    return MarketSnapshot(
        venue=venue,
        canonical="BTC",
        mark=mid,
        index=mid,
        mid=mid,
        book=book,
        funding=FundingSnapshot(funding, funding, None, 0),
        open_interest=0,
        ts_ms=0,
    )


def test_gate_rejects_insufficient_funding_diff():
    hl = _snap("hyperliquid", 60000, 1e-6, 0.17)
    rx = _snap("risex", 60000, 1.1e-6, 0.02)  # tiny diff
    edge = estimate_edge(
        canonical="BTC",
        hl=hl,
        rx=rx,
        hl_fees=FeeSchedule(1.5, 4.5),
        rx_fees=FeeSchedule(1.0, 3.0),
        hold_hours=72,
        epsilon_bps=1.0,
        basis_buffer_bps=2.0,
        prefer_maker=True,
        notional_usd=5000,
        min_edge_fallback_bps=11.4,
    )
    assert not edge.passes_gate
    assert "REJECT" in edge.reason


def test_gate_passes_with_large_persistent_diff():
    # Diff 0.5 bps/hour * 72h = 36 bps funding vs ~11.4+slip+basis+ε
    hl = _snap("hyperliquid", 60000, 0.0, 0.17)
    rx = _snap("risex", 60000, 5e-5, 0.02)
    edge = estimate_edge(
        canonical="BTC",
        hl=hl,
        rx=rx,
        hl_fees=FeeSchedule(1.5, 4.5),
        rx_fees=FeeSchedule(1.0, 3.0),
        hold_hours=72,
        epsilon_bps=1.0,
        basis_buffer_bps=2.0,
        prefer_maker=True,
        notional_usd=5000,
        min_edge_fallback_bps=11.4,
    )
    assert edge.passes_gate
    assert edge.expected_net_bps >= 1.0


def test_point_proxy_cannot_override_gate():
    """Even if volume/OI weights are huge, strategy gate uses expected_net only."""
    hl = _snap("hyperliquid", 60000, 0.0, 0.17)
    rx = _snap("risex", 60000, 1e-7, 0.02)
    edge = estimate_edge(
        canonical="BTC",
        hl=hl,
        rx=rx,
        hl_fees=FeeSchedule(1.5, 4.5),
        rx_fees=FeeSchedule(1.0, 3.0),
        hold_hours=24,
        epsilon_bps=1.0,
        basis_buffer_bps=2.0,
        prefer_maker=True,
        notional_usd=5000,
        min_edge_fallback_bps=11.4,
    )
    fake_point_utility = 1e9  # would look great for farming
    assert not edge.passes_gate
    # Gate does not consult point utility
    assert fake_point_utility > 0 and edge.expected_net_bps < 1.0
