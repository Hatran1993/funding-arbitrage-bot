"""Independent risk guard — may veto opens and force flatten."""

from __future__ import annotations

from dataclasses import dataclass

from funding_arb.adapters.base import VenueAdapter
from funding_arb.types import IntentKind, MarketSnapshot, StrategyIntent, TargetLeg, Side


@dataclass
class RiskDecision:
    allow: bool
    flatten: bool = False
    reason: str = ""


class RiskGuard:
    def __init__(
        self,
        *,
        max_leverage: float,
        min_margin_buffer_pct: float,
        flatten_on_funding_flip: bool,
        kill_switch_on_venue_down: bool,
        max_skew_usd: float,
    ) -> None:
        self.max_leverage = max_leverage
        self.min_margin_buffer_pct = min_margin_buffer_pct
        self.flatten_on_funding_flip = flatten_on_funding_flip
        self.kill_switch_on_venue_down = kill_switch_on_venue_down
        self.max_skew_usd = max_skew_usd
        self._entry_short_venue: dict[str, str] = {}

    def note_entry(self, canonical: str, short_venue: str) -> None:
        self._entry_short_venue[canonical] = short_venue

    def clear_entry(self, canonical: str) -> None:
        self._entry_short_venue.pop(canonical, None)

    def check_open(
        self,
        adapters: dict[str, VenueAdapter],
        snaps: dict[str, MarketSnapshot],
        notional_usd: float,
    ) -> RiskDecision:
        for vid, adapter in adapters.items():
            h = adapter.health()
            if self.kill_switch_on_venue_down and not h.get("ok", True):
                return RiskDecision(False, reason=f"venue down: {vid}")
            acct = adapter.get_account()
            if acct.equity_usd <= 0:
                return RiskDecision(False, reason=f"no equity on {vid}")
            lev = notional_usd / max(acct.equity_usd, 1e-9)
            if lev > self.max_leverage:
                return RiskDecision(False, reason=f"leverage {lev:.2f} > max {self.max_leverage}")
            buffer_pct = acct.available_margin_usd / max(acct.equity_usd, 1e-9) * 100
            if buffer_pct < self.min_margin_buffer_pct:
                return RiskDecision(
                    False, reason=f"margin buffer {buffer_pct:.1f}% < {self.min_margin_buffer_pct}%"
                )
        return RiskDecision(True, reason="ok")

    def check_hold(
        self,
        canonical: str,
        snaps: dict[str, MarketSnapshot],
        adapters: dict[str, VenueAdapter],
    ) -> RiskDecision:
        for vid, adapter in adapters.items():
            if self.kill_switch_on_venue_down and not adapter.health().get("ok", True):
                return RiskDecision(False, flatten=True, reason=f"venue down flatten: {vid}")

        if self.flatten_on_funding_flip and canonical in self._entry_short_venue:
            hl, rx = snaps["hyperliquid"], snaps["risex"]
            f_hl = hl.funding.rate_hourly
            f_rx = rx.funding.rate_hourly
            short = self._entry_short_venue[canonical]
            # Flip if the short venue is no longer the higher-rate venue.
            if short == "risex" and f_rx < f_hl:
                return RiskDecision(False, flatten=True, reason="funding flip vs entry")
            if short == "hyperliquid" and f_hl < f_rx:
                return RiskDecision(False, flatten=True, reason="funding flip vs entry")
        return RiskDecision(True, reason="hold ok")

    def flatten_intent(
        self, canonical: str, adapters: dict[str, VenueAdapter], prefer_maker: bool
    ) -> StrategyIntent:
        legs: list[TargetLeg] = []
        for vid, adapter in adapters.items():
            pos = adapter.get_account().positions.get(canonical)
            if pos is None or abs(pos.size) < 1e-12:
                continue
            side = Side.SELL if pos.size > 0 else Side.BUY
            legs.append(
                TargetLeg(
                    venue=vid,
                    canonical=canonical,
                    side=side,
                    size=abs(pos.size),
                    prefer_maker=False,  # flatten is urgent — taker
                )
            )
        return StrategyIntent(kind=IntentKind.FLATTEN, canonical=canonical, legs=legs, reason="risk flatten")
