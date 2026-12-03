"""Entry basis gate: (short_unit - long_unit) / mid >= min_frac."""

from funding_arb.strategy.entry_basis import EntryBasisGate, evaluate_entry_basis
from funding_arb.types import FundingSnapshot, MarketSnapshot, TopOfBook


def _snap(venue: str, mid: float) -> MarketSnapshot:
    half = mid * 1e-4
    return MarketSnapshot(
        venue=venue,
        canonical="TEST",
        mark=mid,
        index=mid,
        mid=mid,
        book=TopOfBook(bid=mid - half, ask=mid + half, bid_size=1.0, ask_size=1.0, ts_ms=0),
        funding=FundingSnapshot(0.0, 0.0, None, 0),
        open_interest=0.0,
        ts_ms=0,
    )


def test_favorable_15bps_passes():
    # short RX @ 100.16, long HL @ 100 → ≈15.98 bps > 15
    gate = EntryBasisGate(enabled=True, min_frac=0.0015)
    r = evaluate_entry_basis(
        canonical="AAPL",
        hl=_snap("hyperliquid", 100.0),
        rx=_snap("risex", 100.16),
        short_venue="risex",
        long_venue="hyperliquid",
        gate=gate,
    )
    assert r.passes
    assert r.basis_bps >= 15.0


def test_unfavorable_blocks():
    gate = EntryBasisGate(enabled=True, min_frac=0.0015)
    r = evaluate_entry_basis(
        canonical="AAPL",
        hl=_snap("hyperliquid", 100.15),
        rx=_snap("risex", 100.0),
        short_venue="risex",
        long_venue="hyperliquid",
        gate=gate,
    )
    assert not r.passes


def test_spy_uses_scale():
    # HL SP500 ≈ 10× SPY; after /10, HL unit 100 vs RX 100.2 → short RX favorable
    gate = EntryBasisGate(enabled=True, min_frac=0.0015, hl_per_rx_scale={"SPY": 10.0})
    r = evaluate_entry_basis(
        canonical="SPY",
        hl=_snap("hyperliquid", 1000.0),
        rx=_snap("risex", 100.2),
        short_venue="risex",
        long_venue="hyperliquid",
        gate=gate,
    )
    assert abs(r.hl_unit - 100.0) < 1e-9
    assert r.passes
