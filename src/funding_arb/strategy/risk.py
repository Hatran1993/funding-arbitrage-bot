"""Independent risk guard — may veto opens and force flatten.

Strategy §6.1–6.2 (chien-luoc-arbitrage-funding.md):
  - Concentration: notional_symbol ≤ concentration_cap × MaxPortfolioNotional (always on)
  - Per-venue: |NetDir|/Gross ≤ venue_net_dir_gross_cap (hard) ONLY when open position
    count ≥ venue_balance_min_positions (default 4). Below that, L/S balance is not enforced.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from funding_arb.adapters.base import VenueAdapter
from funding_arb.types import IntentKind, MarketSnapshot, Side, StrategyIntent, TargetLeg


@dataclass
class RiskDecision:
    allow: bool
    flatten: bool = False
    reason: str = ""


@dataclass
class RiskStats:
    veto_concentration: int = 0
    veto_venue_balance: int = 0
    veto_leverage_margin: int = 0
    veto_venue_down: int = 0
    breach_concentration_obs: int = 0
    breach_venue_balance_obs: int = 0
    max_concentration_frac: float = 0.0
    max_venue_net_dir_gross: float = 0.0
    max_portfolio_notional_usd: float = 0.0

    def to_dict(self) -> dict:
        return {
            "veto_concentration": self.veto_concentration,
            "veto_venue_balance": self.veto_venue_balance,
            "veto_leverage_margin": self.veto_leverage_margin,
            "veto_venue_down": self.veto_venue_down,
            "breach_concentration_obs": self.breach_concentration_obs,
            "breach_venue_balance_obs": self.breach_venue_balance_obs,
            "max_concentration_frac": round(self.max_concentration_frac, 6),
            "max_venue_net_dir_gross": round(self.max_venue_net_dir_gross, 6),
            "max_portfolio_notional_usd": self.max_portfolio_notional_usd,
            "concentration_cap_frac": None,  # filled by guard.snapshot
            "venue_net_dir_gross_cap_frac": None,
        }


class RiskGuard:
    def __init__(
        self,
        *,
        max_leverage: float,
        min_margin_buffer_pct: float,
        flatten_on_funding_flip: bool,
        kill_switch_on_venue_down: bool,
        max_skew_usd: float,
        max_portfolio_notional_usd: float,
        concentration_cap_frac: float = 0.40,
        venue_net_dir_gross_cap_frac: float = 0.40,
        venue_balance_min_positions: int = 4,
    ) -> None:
        self.max_leverage = max_leverage
        self.min_margin_buffer_pct = min_margin_buffer_pct
        self.flatten_on_funding_flip = flatten_on_funding_flip
        self.kill_switch_on_venue_down = kill_switch_on_venue_down
        self.max_skew_usd = max_skew_usd
        self.max_portfolio_notional_usd = float(max_portfolio_notional_usd)
        self.concentration_cap_frac = float(concentration_cap_frac)
        self.venue_net_dir_gross_cap_frac = float(venue_net_dir_gross_cap_frac)
        self.venue_balance_min_positions = int(venue_balance_min_positions)
        self._entry_short_venue: dict[str, str] = {}
        self.stats = RiskStats(max_portfolio_notional_usd=self.max_portfolio_notional_usd)

    def note_entry(self, canonical: str, short_venue: str) -> None:
        self._entry_short_venue[canonical] = short_venue

    def clear_entry(self, canonical: str) -> None:
        self._entry_short_venue.pop(canonical, None)

    def snapshot_stats(self) -> dict:
        d = self.stats.to_dict()
        d["concentration_cap_frac"] = self.concentration_cap_frac
        d["venue_net_dir_gross_cap_frac"] = self.venue_net_dir_gross_cap_frac
        d["venue_balance_min_positions"] = self.venue_balance_min_positions
        d["max_position_notional_usd"] = self.concentration_cap_frac * self.max_portfolio_notional_usd
        return d

    @staticmethod
    def _open_position_count(adapters: dict[str, VenueAdapter]) -> int:
        """Count distinct symbols with a non-flat leg on any venue (arb pairs)."""
        syms: set[str] = set()
        for adapter in adapters.values():
            for canonical, pos in adapter.get_account().positions.items():
                if abs(pos.size) > 1e-12:
                    syms.add(canonical)
        return len(syms)

    @staticmethod
    def _mid_for(adapter: VenueAdapter, canonical: str, fallback: float) -> float:
        ov = getattr(adapter, "_snapshot_override", {}) or {}
        if canonical in ov:
            return float(ov[canonical].mid)
        return fallback

    @classmethod
    def _venue_long_short_notional(cls, adapter: VenueAdapter) -> tuple[float, float]:
        """USD long/short notionals on one venue from account positions × mid."""
        long_n = short_n = 0.0
        acct = adapter.get_account()
        for canonical, pos in acct.positions.items():
            if abs(pos.size) < 1e-12:
                continue
            mid = cls._mid_for(adapter, canonical, pos.entry_price)
            notional = abs(pos.size) * mid
            if pos.size > 0:
                long_n += notional
            else:
                short_n += notional
        return long_n, short_n

    def _symbol_notional_usd(
        self,
        adapters: dict[str, VenueAdapter],
        canonical: str,
    ) -> float:
        """Pair notional ≈ max venue leg USD (legs are size-matched in USD)."""
        best = 0.0
        for adapter in adapters.values():
            pos = adapter.get_account().positions.get(canonical)
            if pos is None or abs(pos.size) < 1e-12:
                continue
            mid = self._mid_for(adapter, canonical, pos.entry_price)
            best = max(best, abs(pos.size) * mid)
        return best

    def check_open(
        self,
        adapters: dict[str, VenueAdapter],
        snaps: dict[str, MarketSnapshot],
        notional_usd: float,
        *,
        canonical: str = "",
        sides: Optional[dict[str, Side]] = None,
    ) -> RiskDecision:
        for vid, adapter in adapters.items():
            h = adapter.health()
            if self.kill_switch_on_venue_down and not h.get("ok", True):
                self.stats.veto_venue_down += 1
                return RiskDecision(False, reason=f"venue down: {vid}")
            acct = adapter.get_account()
            if acct.equity_usd <= 0:
                self.stats.veto_leverage_margin += 1
                return RiskDecision(False, reason=f"no equity on {vid}")
            lev = notional_usd / max(acct.equity_usd, 1e-9)
            if lev > self.max_leverage:
                self.stats.veto_leverage_margin += 1
                return RiskDecision(False, reason=f"leverage {lev:.2f} > max {self.max_leverage}")
            buffer_pct = acct.available_margin_usd / max(acct.equity_usd, 1e-9) * 100
            if buffer_pct < self.min_margin_buffer_pct:
                self.stats.veto_leverage_margin += 1
                return RiskDecision(
                    False, reason=f"margin buffer {buffer_pct:.1f}% < {self.min_margin_buffer_pct}%"
                )

        # §6.1 Concentration vs MaxPortfolioNotional (capacity, not current book).
        existing = self._symbol_notional_usd(adapters, canonical) if canonical else 0.0
        post_notional = existing + notional_usd
        conc_frac = post_notional / max(self.max_portfolio_notional_usd, 1e-9)
        self.stats.max_concentration_frac = max(self.stats.max_concentration_frac, conc_frac)
        if post_notional > self.concentration_cap_frac * self.max_portfolio_notional_usd + 1e-9:
            self.stats.veto_concentration += 1
            return RiskDecision(
                False,
                reason=(
                    f"concentration: post_notional={post_notional:.2f} > "
                    f"{self.concentration_cap_frac:.0%}×MaxPortfolio="
                    f"{self.concentration_cap_frac * self.max_portfolio_notional_usd:.2f}"
                ),
            )

        # §6.2 Per-venue |NetDir|/Gross — ONLY when open positions ≥ min (default 4).
        open_n = self._open_position_count(adapters)
        # After this open we'd have open_n+1 if currently flat on canonical.
        post_open_n = open_n + (0 if existing > 1e-9 else 1)
        enforce_venue_balance = post_open_n >= self.venue_balance_min_positions
        if sides and enforce_venue_balance:
            for vid, side in sides.items():
                adapter = adapters[vid]
                long_n, short_n = self._venue_long_short_notional(adapter)
                add_long = notional_usd if side is Side.BUY else 0.0
                add_short = notional_usd if side is Side.SELL else 0.0
                new_long, new_short = long_n + add_long, short_n + add_short
                new_gross = new_long + new_short
                if new_gross <= 1e-9:
                    continue
                new_net = new_long - new_short
                new_ratio = abs(new_net) / new_gross
                self.stats.max_venue_net_dir_gross = max(self.stats.max_venue_net_dir_gross, new_ratio)
                old_gross = long_n + short_n
                if old_gross <= 1e-6:
                    continue
                if new_ratio <= self.venue_net_dir_gross_cap_frac + 1e-12:
                    continue
                old_net = long_n - short_n
                # Allow only if this open reduces |NetDir| (balancing opposite side).
                if abs(new_net) + 1e-6 < abs(old_net):
                    continue
                self.stats.veto_venue_balance += 1
                return RiskDecision(
                    False,
                    reason=(
                        f"venue_balance {vid}: |NetDir|/Gross={new_ratio:.3f} > "
                        f"{self.venue_net_dir_gross_cap_frac:.0%} "
                        f"(same-side add; open_positions={post_open_n}>="
                        f"{self.venue_balance_min_positions}; "
                        f"long={new_long:.0f} short={new_short:.0f})"
                    ),
                )
        elif sides:
            # Still track projected ratio for metrics when rule is inactive (< min positions).
            for vid, side in sides.items():
                adapter = adapters[vid]
                long_n, short_n = self._venue_long_short_notional(adapter)
                add_long = notional_usd if side is Side.BUY else 0.0
                add_short = notional_usd if side is Side.SELL else 0.0
                new_gross = long_n + short_n + add_long + add_short
                if new_gross <= 1e-9:
                    continue
                new_ratio = abs((long_n + add_long) - (short_n + add_short)) / new_gross
                self.stats.max_venue_net_dir_gross = max(self.stats.max_venue_net_dir_gross, new_ratio)

        return RiskDecision(True, reason="ok")

    def observe_portfolio(
        self,
        adapters: dict[str, VenueAdapter],
        universe: list[str],
    ) -> None:
        """Streaming observation — count breaches without inventing flatten policy."""
        for canonical in universe:
            n = self._symbol_notional_usd(adapters, canonical)
            if n <= 0:
                continue
            frac = n / max(self.max_portfolio_notional_usd, 1e-9)
            self.stats.max_concentration_frac = max(self.stats.max_concentration_frac, frac)
            if frac > self.concentration_cap_frac + 1e-12:
                self.stats.breach_concentration_obs += 1

        open_n = self._open_position_count(adapters)
        for adapter in adapters.values():
            long_n, short_n = self._venue_long_short_notional(adapter)
            gross = long_n + short_n
            if gross <= 1e-9:
                continue
            ratio = abs(long_n - short_n) / gross
            self.stats.max_venue_net_dir_gross = max(self.stats.max_venue_net_dir_gross, ratio)
            # Breach obs only when rule is active (≥ min open positions).
            if (
                open_n >= self.venue_balance_min_positions
                and ratio > self.venue_net_dir_gross_cap_frac + 1e-12
            ):
                self.stats.breach_venue_balance_obs += 1

    def check_hold(
        self,
        canonical: str,
        snaps: dict[str, MarketSnapshot],
        adapters: dict[str, VenueAdapter],
        *,
        mean_diff_rx_minus_hl: float | None = None,
        hours_held: float = 0.0,
        min_hold_hours: float = 0.0,
    ) -> RiskDecision:
        for vid, adapter in adapters.items():
            if self.kill_switch_on_venue_down and not adapter.health().get("ok", True):
                return RiskDecision(False, flatten=True, reason=f"venue down flatten: {vid}")

        # Funding-flip flatten uses trailing mean (not a single noisy hour) and only after min hold.
        if (
            self.flatten_on_funding_flip
            and canonical in self._entry_short_venue
            and hours_held >= min_hold_hours
            and mean_diff_rx_minus_hl is not None
        ):
            short = self._entry_short_venue[canonical]
            # mean_diff = trailing (f_rx - f_hl); short RX requires mean > 0.
            if short == "risex" and mean_diff_rx_minus_hl < 0:
                return RiskDecision(False, flatten=True, reason="trailing funding flip vs entry")
            if short == "hyperliquid" and mean_diff_rx_minus_hl > 0:
                return RiskDecision(False, flatten=True, reason="trailing funding flip vs entry")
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
