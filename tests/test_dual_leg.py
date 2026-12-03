"""Dual-leg simulator: latency ordering + partial fill + skew flatten."""

import random

from funding_arb.adapters.hyperliquid import HyperliquidAdapter
from funding_arb.adapters.risex import RisexAdapter
from funding_arb.execution.dual_leg import DualLegSimulator
from funding_arb.types import (
    FundingSnapshot,
    IntentKind,
    MarketSnapshot,
    Side,
    StrategyIntent,
    TargetLeg,
    TopOfBook,
)


def _adapters(rng: random.Random):
    def book(mid=100.0):
        return TopOfBook(mid - 0.05, mid + 0.05, 10, 10, 0)

    snap = lambda venue, c="BTC": MarketSnapshot(
        venue=venue,
        canonical=c,
        mark=100,
        index=100,
        mid=100,
        book=book(),
        funding=FundingSnapshot(0, 0, None, 0),
        open_interest=0,
        ts_ms=0,
    )
    hl = HyperliquidAdapter(
        symbol_map={"BTC": "BTC"},
        maker_bps=1.5,
        taker_bps=4.5,
        equity_usd=10000,
        maker_fill_prob=1.0,
        taker_fill_prob=1.0,
        rng=lambda: 0.0,
        snapshot_override={"BTC": snap("hyperliquid")},
    )
    rx = RisexAdapter(
        symbol_map={"BTC": "BTC/USDC"},
        maker_bps=1.0,
        taker_bps=3.0,
        equity_usd=10000,
        maker_fill_prob=1.0,
        taker_fill_prob=1.0,
        rng=lambda: 0.0,
        snapshot_override={"BTC": snap("risex")},
    )
    return {"hyperliquid": hl, "risex": rx}


def test_dual_leg_fills_both_venues():
    rng = random.Random(1)
    adapters = _adapters(rng)
    sim = DualLegSimulator(
        adapters,
        latency_ms={"hyperliquid": 50, "risex": 200},
        partial_enabled=False,
        rng=rng,
    )
    intent = StrategyIntent(
        kind=IntentKind.OPEN,
        canonical="BTC",
        legs=[
            TargetLeg("hyperliquid", "BTC", Side.BUY, 1.0, prefer_maker=False),
            TargetLeg("risex", "BTC", Side.SELL, 1.0, prefer_maker=True),
        ],
    )
    result = sim.execute(intent)
    venues = {f.venue for f in result.fills}
    assert venues == {"hyperliquid", "risex"}
    assert result.skew_usd < 50


def test_partial_fill_triggers_size_match():
    rng = random.Random(0)  # first random() for partial check
    adapters = _adapters(rng)
    # Force partial: probability 1.0
    sim = DualLegSimulator(
        adapters,
        latency_ms={"hyperliquid": 10, "risex": 100},
        partial_enabled=True,
        partial_probability=1.0,
        min_fill_ratio=0.5,
        max_fill_ratio=0.5,
        max_skew_usd=10_000,
        max_skew_seconds=100,
        rng=rng,
    )
    intent = StrategyIntent(
        kind=IntentKind.OPEN,
        canonical="BTC",
        legs=[
            TargetLeg("hyperliquid", "BTC", Side.BUY, 2.0, prefer_maker=False),
            TargetLeg("risex", "BTC", Side.SELL, 2.0, prefer_maker=False),
        ],
    )
    result = sim.execute(intent)
    assert any(f.partial for f in result.fills)
    # Dual-leg matches USD notional (not raw base size) so SPY↔SP500 scale works.
    hl_usd = sum(f.size * f.price for f in result.fills if f.venue == "hyperliquid")
    rx_usd = sum(f.size * f.price for f in result.fills if f.venue == "risex")
    assert abs(hl_usd - rx_usd) / max(hl_usd, rx_usd) < 0.02
