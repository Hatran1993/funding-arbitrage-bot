"""HIP-3 coin dex parsing + SPY notional-matched sizing."""

from funding_arb.adapters.hyperliquid import hl_dex_for_coin
from funding_arb.strategy.edge import estimate_edge
from funding_arb.types import FeeSchedule, FundingSnapshot, MarketSnapshot, TopOfBook


def test_hl_dex_for_coin():
    assert hl_dex_for_coin("BTC") is None
    assert hl_dex_for_coin("xyz:NVDA") == "xyz"
    assert hl_dex_for_coin("io:SKHX") == "io"
    assert hl_dex_for_coin("xyz:SP500") == "xyz"


def test_spy_scale_edge_uses_venue_mids_not_average():
    """SPY RX mid ~737 vs HL SP500 ~7380 — gate still works on funding bps of notional."""
    def snap(venue, mid, funding, spr):
        half = mid * (spr / 1e4) / 2
        return MarketSnapshot(
            venue=venue,
            canonical="SPY",
            mark=mid,
            index=mid,
            mid=mid,
            book=TopOfBook(mid - half, mid + half, 1, 1, 0),
            funding=FundingSnapshot(funding, funding, None, 0),
            open_interest=0,
            ts_ms=0,
        )

    hl = snap("hyperliquid", 7380.0, 0.0, 0.5)
    rx = snap("risex", 738.0, 5e-5, 1.0)
    # sizes for equal notional
    notional = 2000.0
    hl_sz = notional / hl.mid
    rx_sz = notional / rx.mid
    assert abs(hl_sz * hl.mid - rx_sz * rx.mid) < 1e-6
    assert abs(hl.mid / rx.mid - 10.0) < 0.05

    edge = estimate_edge(
        canonical="SPY",
        hl=hl,
        rx=rx,
        hl_fees=FeeSchedule(1.5, 4.5),
        rx_fees=FeeSchedule(1.0, 3.0),
        hold_hours=72,
        epsilon_bps=1.0,
        basis_buffer_bps=2.0,
        prefer_maker=True,
        notional_usd=notional,
        min_edge_fallback_bps=None,  # no invented HIP-3 floor
        mean_diff_rx_minus_hl=5e-5,
    )
    assert edge.passes_gate
    assert edge.expected_funding_bps == 5e-5 * 72 * 1e4
