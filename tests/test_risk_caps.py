"""Concentration always on; venue |NetDir|/Gross only when ≥4 open positions."""

from funding_arb.strategy.risk import RiskGuard
from funding_arb.types import AccountState, MarketSnapshot, Position, Side, TopOfBook, FundingSnapshot


class _Fake:
    venue_id = "hyperliquid"

    def __init__(self):
        self._positions = {}
        self._snapshot_override = {}
        self._equity = 25000.0

    def health(self):
        return {"ok": True}

    def get_account(self):
        return AccountState(
            venue=self.venue_id,
            equity_usd=self._equity,
            available_margin_usd=self._equity,
            positions=dict(self._positions),
        )

    def set_pos(self, canonical, size, mid):
        self._positions[canonical] = Position(
            venue=self.venue_id, canonical=canonical, size=size, entry_price=mid
        )
        self._snapshot_override[canonical] = MarketSnapshot(
            venue=self.venue_id,
            canonical=canonical,
            mark=mid,
            index=mid,
            mid=mid,
            book=TopOfBook(mid * 0.999, mid * 1.001, 1, 1, 0),
            funding=FundingSnapshot(0, 0, None, 0),
            open_interest=0,
            ts_ms=0,
        )


def _guard(**kw):
    return RiskGuard(
        max_leverage=3.0,
        min_margin_buffer_pct=0.0,
        flatten_on_funding_flip=False,
        kill_switch_on_venue_down=False,
        max_skew_usd=150,
        max_portfolio_notional_usd=10000.0,  # 40% = 4000
        concentration_cap_frac=0.40,
        venue_net_dir_gross_cap_frac=0.40,
        venue_balance_min_positions=4,
        **kw,
    )


def test_concentration_always_blocks():
    g = _guard()
    hl = _Fake()
    rx = _Fake(); rx.venue_id = "risex"
    adapters = {"hyperliquid": hl, "risex": rx}
    snaps = {}
    # 5000 > 40% of 10000
    d = g.check_open(adapters, snaps, 5000.0, canonical="AAPL", sides={"hyperliquid": Side.SELL, "risex": Side.BUY})
    assert not d.allow and "concentration" in d.reason


def test_venue_balance_skipped_below_4():
    g = _guard()
    hl = _Fake()
    rx = _Fake(); rx.venue_id = "risex"
    # 3 open shorts already on HL — would fail L/S if enforced, but count stays <4 until this open
    for i, sym in enumerate(["A", "B", "C"]):
        hl.set_pos(sym, -1.0, 1000.0)
        rx.set_pos(sym, 1.0, 1000.0)
    adapters = {"hyperliquid": hl, "risex": rx}
    # 4th open same side: post_open_n = 4 → NOW enforced; same-side worsens skew → veto
    d = g.check_open(
        adapters, {}, 1000.0, canonical="D",
        sides={"hyperliquid": Side.SELL, "risex": Side.BUY},
    )
    assert not d.allow and "venue_balance" in d.reason

    # With only 2 open, 3rd same-side should pass venue balance
    g2 = _guard()
    hl2 = _Fake(); rx2 = _Fake(); rx2.venue_id = "risex"
    for sym in ["A", "B"]:
        hl2.set_pos(sym, -1.0, 1000.0)
        rx2.set_pos(sym, 1.0, 1000.0)
    d2 = g2.check_open(
        {"hyperliquid": hl2, "risex": rx2}, {}, 1000.0, canonical="C",
        sides={"hyperliquid": Side.SELL, "risex": Side.BUY},
    )
    assert d2.allow, d2.reason
