"""Expected Net PnL / edge calculation with hard gate.

Point proxies must NEVER override a failing Net PnL gate.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from funding_arb.types import FeeSchedule, MarketSnapshot, Side


@dataclass(frozen=True)
class EdgeEstimate:
    canonical: str
    # Direction: short the venue with higher funding, long the lower.
    short_venue: str
    long_venue: str
    funding_diff_hourly: float  # |f_short - f_long| expected receive rate on the pair
    expected_funding_bps: float  # over hold horizon, bps of notional
    rt_fee_bps: float
    slip_bps: float
    basis_buffer_bps: float
    min_edge_bps: float
    expected_net_bps: float
    passes_gate: bool
    hold_hours: float
    notional_usd: float
    reason: str = ""

    @property
    def expected_net_usd(self) -> float:
        return self.expected_net_bps / 1e4 * self.notional_usd


def round_trip_fee_bps(
    hl_fees: FeeSchedule,
    rx_fees: FeeSchedule,
    *,
    prefer_maker: bool,
    hl_maker: Optional[bool] = None,
    rx_maker: Optional[bool] = None,
) -> float:
    """Open+close both venues = 4 fills.

    Default maker-prefer path (`mr`): RISEx maker both ways, HL taker both ways
    → 2*HL_taker + 2*RX_maker (Phase 0 §6.1).
    """
    if hl_maker is None:
        hl_maker = False if prefer_maker else False  # hedge HL as taker under prefer_maker
    if rx_maker is None:
        rx_maker = True if prefer_maker else False
    # Actually for all-taker prefer_maker=False: both taker
    if not prefer_maker:
        hl_maker, rx_maker = False, False
    return 2 * hl_fees.bps(hl_maker) + 2 * rx_fees.bps(rx_maker)


def slip_proxy_bps(hl: MarketSnapshot, rx: MarketSnapshot, *, prefer_maker: bool) -> float:
    """Phase 0 method: top-of-book spread proxy (impact-at-size still unverified)."""
    s_hl, s_rx = hl.book.spread_bps, rx.book.spread_bps
    if prefer_maker:
        # mr: cross HL twice + soft RX buffer once
        return 2 * s_hl + s_rx
    return 2 * (s_hl + s_rx)


def estimate_edge(
    *,
    canonical: str,
    hl: MarketSnapshot,
    rx: MarketSnapshot,
    hl_fees: FeeSchedule,
    rx_fees: FeeSchedule,
    hold_hours: float,
    epsilon_bps: float,
    basis_buffer_bps: float,
    prefer_maker: bool,
    notional_usd: float,
    min_edge_fallback_bps: Optional[float] = None,
    # Trailing mean of (f_rx - f_hl) when provided; entry should use this, not a spike hour.
    mean_diff_rx_minus_hl: Optional[float] = None,
    # Pin short venue (open position); otherwise derived from mean/spot.
    short_venue: Optional[str] = None,
) -> EdgeEstimate:
    f_hl = hl.funding.predicted_hourly if hl.funding.predicted_hourly is not None else hl.funding.rate_hourly
    f_rx = rx.funding.predicted_hourly if rx.funding.predicted_hourly is not None else rx.funding.rate_hourly
    spot_rx_minus_hl = f_rx - f_hl
    signal = mean_diff_rx_minus_hl if mean_diff_rx_minus_hl is not None else spot_rx_minus_hl

    if short_venue is None:
        if signal >= 0:
            short_venue, long_venue = "risex", "hyperliquid"
            diff = signal
        else:
            short_venue, long_venue = "hyperliquid", "risex"
            diff = -signal
    else:
        long_venue = "hyperliquid" if short_venue == "risex" else "risex"
        diff = signal if short_venue == "risex" else -signal
        if diff < 0:
            diff = 0.0

    # Entry: require spot direction to agree with trailing signal (when lookback used).
    direction_ok = True
    if mean_diff_rx_minus_hl is not None and short_venue is not None:
        spot_for_short = spot_rx_minus_hl if short_venue == "risex" else -spot_rx_minus_hl
        if spot_for_short <= 0:
            direction_ok = False
            diff = 0.0

    expected_funding_bps = max(0.0, diff) * hold_hours * 1e4
    rt_fees = round_trip_fee_bps(hl_fees, rx_fees, prefer_maker=prefer_maker)
    slip = slip_proxy_bps(hl, rx, prefer_maker=prefer_maker)
    min_edge = rt_fees + slip
    if min_edge_fallback_bps is not None:
        # Use the max of live-computed and sourced fallback floor.
        min_edge = max(min_edge, min_edge_fallback_bps)

    expected_net = expected_funding_bps - min_edge - basis_buffer_bps
    passes = direction_ok and expected_net >= epsilon_bps
    reason = (
        f"fund_bps={expected_funding_bps:.3f} min_edge={min_edge:.3f} "
        f"basis_buf={basis_buffer_bps:.3f} net={expected_net:.3f} ε={epsilon_bps}"
    )
    if mean_diff_rx_minus_hl is not None:
        reason += f" mean_d(rx-hl)={mean_diff_rx_minus_hl:.3e}"
    if not passes:
        reason = "REJECT Net PnL gate: " + reason

    return EdgeEstimate(
        canonical=canonical,
        short_venue=short_venue,
        long_venue=long_venue,
        funding_diff_hourly=max(0.0, diff),
        expected_funding_bps=expected_funding_bps,
        rt_fee_bps=rt_fees,
        slip_bps=slip,
        basis_buffer_bps=basis_buffer_bps,
        min_edge_bps=min_edge,
        expected_net_bps=expected_net,
        passes_gate=passes,
        hold_hours=hold_hours,
        notional_usd=notional_usd,
        reason=reason,
    )


def sides_for_edge(edge: EdgeEstimate) -> dict[str, Side]:
    """Map venue -> Side for an open."""
    return {
        edge.short_venue: Side.SELL,
        edge.long_venue: Side.BUY,
    }
