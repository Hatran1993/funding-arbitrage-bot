"""Strategy rules §3 with hard Net PnL gate. Rotate optional (Net PnL still hard)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from funding_arb.adapters.base import VenueAdapter
from funding_arb.strategy.edge import EdgeEstimate, estimate_edge, sides_for_edge
from funding_arb.strategy.entry_basis import EntryBasisGate, evaluate_entry_basis
from funding_arb.strategy.risk import RiskGuard
from funding_arb.strategy.trade_window import TradeWindow, action_ts_ms, gate_reason
from funding_arb.types import (
    FeeSchedule,
    IntentKind,
    MarketSnapshot,
    StrategyIntent,
    TargetLeg,
)


@dataclass
class OpenPosition:
    canonical: str
    short_venue: str
    long_venue: str
    size_base: float
    notional_usd: float
    opened_ts_ms: int
    entry_edge: EdgeEstimate
    hours_held: float = 0.0


@dataclass
class StrategyState:
    open: dict[str, OpenPosition] = field(default_factory=dict)
    rejected_for_points: int = 0  # counts of would-be point farms blocked by gate
    rejected_gate: int = 0
    rejected_trade_window: int = 0  # open/close deferred outside minutes 10–55 UTC
    rejected_entry_basis: int = 0  # OPEN blocked: cross-venue basis < min favorable bps
    rejected_by_sym: dict[str, int] = field(default_factory=dict)
    rotates_signaled: int = 0  # CLOSE intents tagged as rotate (Net PnL path cleared)
    rotates_rejected_gate: int = 0  # would-rotate but new cycle fails Net PnL / basis
    rotates_rejected_budget: int = 0  # remaining edge < rotate cost (+ε)


class FundingArbStrategy:
    """Exchange-agnostic: only sees VenueAdapter snapshots + intents."""

    def __init__(self, cfg: dict[str, Any], risk: RiskGuard) -> None:
        self.cfg = cfg
        self.risk = risk
        self.state = StrategyState()
        sc = cfg["strategy"]
        self.rotate_enabled = bool(sc["rotate"]["enabled"])
        rot = sc.get("rotate") or {}
        self.rotate_min_hold_hours = float(rot.get("min_hold_hours", sc.get("min_hold_hours", 24)))
        self.epsilon_bps = float(sc["epsilon_bps"])
        self.hold_horizon_hours = float(sc["hold_horizon_hours"])
        self.entry_lookback_hours = float(sc.get("entry_lookback_hours", 24))
        self.min_hold_hours = float(sc.get("min_hold_hours", 24))
        self.basis_buffer_bps = float(sc["basis_buffer_bps"])
        self.prefer_maker = bool(sc["prefer_maker"])
        self.target_notional = float(sc["target_notional_usd"])
        self.min_edge_fallback = {k: float(v) for k, v in sc.get("min_edge_fallback_bps", {}).items()}
        self.trade_window = TradeWindow.from_cfg(cfg)
        self.entry_basis = EntryBasisGate.from_cfg(cfg)

    def _fees(self, adapters: dict[str, VenueAdapter]) -> dict[str, FeeSchedule]:
        return {vid: a.fee_schedule() for vid, a in adapters.items()}

    def _hold_outside_window(self, canonical: str, ts_ms: int, *, want: str) -> StrategyIntent:
        self.state.rejected_trade_window += 1
        reason = gate_reason(ts_ms, self.trade_window) or "trade window blocked"
        return StrategyIntent(
            kind=IntentKind.HOLD,
            canonical=canonical,
            reason=f"{reason}; deferred {want}",
        )

    def evaluate(
        self,
        *,
        canonical: str,
        snaps: dict[str, MarketSnapshot],
        adapters: dict[str, VenueAdapter],
        ts_ms: int,
        step_hours: float,
        mean_diff_rx_minus_hl: Optional[float] = None,
    ) -> StrategyIntent:
        # Map hour-bucket :00 frames into the allowed UTC minute band before gating.
        action_ts = action_ts_ms(ts_ms, self.trade_window)
        hl, rx = snaps["hyperliquid"], snaps["risex"]
        fees = self._fees(adapters)
        edge = estimate_edge(
            canonical=canonical,
            hl=hl,
            rx=rx,
            hl_fees=fees["hyperliquid"],
            rx_fees=fees["risex"],
            hold_hours=self.hold_horizon_hours,
            epsilon_bps=self.epsilon_bps,
            basis_buffer_bps=self.basis_buffer_bps,
            prefer_maker=self.prefer_maker,
            notional_usd=self.target_notional,
            min_edge_fallback_bps=self.min_edge_fallback.get(canonical),
            mean_diff_rx_minus_hl=mean_diff_rx_minus_hl,
        )

        open_pos = self.state.open.get(canonical)

        # --- already open: hold / close ---
        if open_pos is not None:
            open_pos.hours_held += step_hours
            risk = self.risk.check_hold(
                canonical,
                snaps,
                adapters,
                mean_diff_rx_minus_hl=mean_diff_rx_minus_hl,
                hours_held=open_pos.hours_held,
                min_hold_hours=self.min_hold_hours,
            )
            if risk.flatten:
                if gate_reason(action_ts, self.trade_window):
                    return self._hold_outside_window(canonical, action_ts, want="flatten")
                intent = self.risk.flatten_intent(canonical, adapters, self.prefer_maker)
                return intent

            # Forward-looking remaining edge (not a countdown to entry horizon).
            remaining = self._remaining_edge(open_pos, hl, rx, fees, mean_diff_rx_minus_hl)
            # Soft exit after min hold when forward edge no longer clears close costs + ε.
            if open_pos.hours_held >= self.min_hold_hours and remaining < self.epsilon_bps:
                if gate_reason(action_ts, self.trade_window):
                    return self._hold_outside_window(canonical, action_ts, want="close")
                return self._close_intent(open_pos, reason=f"forward edge {remaining:.3f} < ε")

            # Controlled rotate (strategy §3.6): close+reopen only if post-rotate Net PnL > 0.
            if self.rotate_enabled and open_pos.hours_held >= self.rotate_min_hold_hours:
                rot = self._maybe_rotate(
                    open_pos=open_pos,
                    edge=edge,
                    hl=hl,
                    rx=rx,
                    remaining=remaining,
                    action_ts=action_ts,
                )
                if rot is not None:
                    return rot

            return StrategyIntent(
                kind=IntentKind.HOLD,
                canonical=canonical,
                reason=f"hold; forward≈{remaining:.3f} bps held={open_pos.hours_held:.0f}h",
                expected_net_pnl_bps=remaining,
            )

        # --- flat: consider open ---
        # Demonstrate point-farm rejection: if someone asked to rotate/open for points only.
        if not edge.passes_gate:
            self.state.rejected_gate += 1
            # Explicitly refuse "open for points" even if volume/OI would look good.
            self.state.rejected_for_points += 1
            self.state.rejected_by_sym[canonical] = self.state.rejected_by_sym.get(canonical, 0) + 1
            return StrategyIntent(
                kind=IntentKind.HOLD,
                canonical=canonical,
                reason=edge.reason,
                expected_net_pnl_bps=edge.expected_net_bps,
                expected_net_pnl_usd=edge.expected_net_usd,
            )

        if gate_reason(action_ts, self.trade_window):
            return self._hold_outside_window(canonical, action_ts, want="open")

        # OPEN ONLY (not CLOSE/FLATTEN): short unit price must exceed long by ≥ min_frac.
        basis = evaluate_entry_basis(
            canonical=canonical,
            hl=hl,
            rx=rx,
            short_venue=edge.short_venue,
            long_venue=edge.long_venue,
            gate=self.entry_basis,
        )
        if not basis.passes:
            self.state.rejected_entry_basis += 1
            self.state.rejected_by_sym[canonical] = self.state.rejected_by_sym.get(canonical, 0) + 1
            return StrategyIntent(
                kind=IntentKind.HOLD,
                canonical=canonical,
                reason=basis.reason,
                expected_net_pnl_bps=edge.expected_net_bps,
                expected_net_pnl_usd=edge.expected_net_usd,
            )

        sides = sides_for_edge(edge)
        risk = self.risk.check_open(
            adapters,
            snaps,
            self.target_notional,
            canonical=canonical,
            sides=sides,
        )
        if not risk.allow:
            return StrategyIntent(kind=IntentKind.HOLD, canonical=canonical, reason=f"risk veto: {risk.reason}")

        # Per-venue base size from USD notional — handles SPY↔xyz:SP500 ~10× mark scale.
        hl_size = self.target_notional / max(hl.mid, 1e-9)
        rx_size = self.target_notional / max(rx.mid, 1e-9)
        legs = [
            TargetLeg(
                venue="hyperliquid",
                canonical=canonical,
                side=sides["hyperliquid"],
                size=hl_size,
                prefer_maker=False if self.prefer_maker else False,  # HL hedge taker under prefer_maker
            ),
            TargetLeg(
                venue="risex",
                canonical=canonical,
                side=sides["risex"],
                size=rx_size,
                prefer_maker=self.prefer_maker,
            ),
        ]
        return StrategyIntent(
            kind=IntentKind.OPEN,
            canonical=canonical,
            legs=legs,
            reason=f"{edge.reason} | {basis.reason}",
            expected_net_pnl_bps=edge.expected_net_bps,
            expected_net_pnl_usd=edge.expected_net_usd,
        )

    def _maybe_rotate(
        self,
        *,
        open_pos: OpenPosition,
        edge: EdgeEstimate,
        hl: MarketSnapshot,
        rx: MarketSnapshot,
        remaining: float,
        action_ts: int,
    ) -> Optional[StrategyIntent]:
        """Same-symbol refresh: CLOSE now so a later OPEN can recreate volume.

        Hard rules (strategy §3.6 / §4.2):
          - Never rotate if the *new* cycle fails Net PnL gate (no farm-at-loss).
          - cost(rotate) = full RT fees+slip of close+reopen must fit in remaining edge.
          - Entry basis required for prospective reopen; risk re-checked on next OPEN.
        """
        if not edge.passes_gate:
            self.state.rotates_rejected_gate += 1
            self.state.rejected_for_points += 1
            return None

        basis = evaluate_entry_basis(
            canonical=open_pos.canonical,
            hl=hl,
            rx=rx,
            short_venue=edge.short_venue,
            long_venue=edge.long_venue,
            gate=self.entry_basis,
        )
        if not basis.passes:
            self.state.rotates_rejected_gate += 1
            return None

        # Risk re-checked on the subsequent OPEN after this CLOSE (avoids double-counting
        # the position we are about to flatten in concentration / venue L/S).
        rotate_cost_bps = edge.rt_fee_bps + edge.slip_bps  # close + reopen ≈ 1 full RT
        if remaining < rotate_cost_bps + self.epsilon_bps:
            self.state.rotates_rejected_budget += 1
            return None

        if gate_reason(action_ts, self.trade_window):
            return self._hold_outside_window(open_pos.canonical, action_ts, want="rotate")

        self.state.rotates_signaled += 1
        return self._close_intent(
            open_pos,
            reason=(
                f"rotate: remaining={remaining:.3f} >= cost={rotate_cost_bps:.3f}+ε; "
                f"new_cycle net={edge.expected_net_bps:.3f} bps | {basis.reason}"
            ),
        )

    def _remaining_edge(
        self,
        pos: OpenPosition,
        hl: MarketSnapshot,
        rx: MarketSnapshot,
        fees: dict[str, FeeSchedule],
        mean_diff_rx_minus_hl: Optional[float] = None,
    ) -> float:
        # Look forward over the same horizon used at entry (persistence via trailing mean).
        edge = estimate_edge(
            canonical=pos.canonical,
            hl=hl,
            rx=rx,
            hl_fees=fees["hyperliquid"],
            rx_fees=fees["risex"],
            hold_hours=self.hold_horizon_hours,
            epsilon_bps=self.epsilon_bps,
            basis_buffer_bps=self.basis_buffer_bps,
            prefer_maker=self.prefer_maker,
            notional_usd=pos.notional_usd,
            min_edge_fallback_bps=self.min_edge_fallback.get(pos.canonical),
            mean_diff_rx_minus_hl=mean_diff_rx_minus_hl,
            short_venue=pos.short_venue,
        )
        # Forward edge vs close-only costs (open fees are sunk).
        close_cost = edge.rt_fee_bps / 2.0 + edge.slip_bps / 2.0 + self.basis_buffer_bps
        return edge.expected_funding_bps - close_cost

    def _close_intent(self, pos: OpenPosition, reason: str) -> StrategyIntent:
        # Close = opposite sides of current positions — sizes filled by executor from account.
        # We emit sides to flatten each venue; DualLeg / risk flatten uses account sizes.
        # Here we rebuild from entry direction.
        from funding_arb.types import Side

        legs = [
            TargetLeg(
                venue=pos.short_venue,
                canonical=pos.canonical,
                side=Side.BUY,  # cover short
                size=pos.size_base,
                prefer_maker=self.prefer_maker,
            ),
            TargetLeg(
                venue=pos.long_venue,
                canonical=pos.canonical,
                side=Side.SELL,  # sell long
                size=pos.size_base,
                prefer_maker=self.prefer_maker,
            ),
        ]
        return StrategyIntent(kind=IntentKind.CLOSE, canonical=pos.canonical, legs=legs, reason=reason)

    def on_opened(self, intent: StrategyIntent, edge: Optional[EdgeEstimate], ts_ms: int, size_base: float) -> None:
        if edge is None:
            return
        self.state.open[intent.canonical] = OpenPosition(
            canonical=intent.canonical,
            short_venue=edge.short_venue,
            long_venue=edge.long_venue,
            size_base=size_base,
            notional_usd=self.target_notional,
            opened_ts_ms=ts_ms,
            entry_edge=edge,
        )
        self.risk.note_entry(intent.canonical, edge.short_venue)

    def on_closed(self, canonical: str) -> None:
        self.state.open.pop(canonical, None)
        self.risk.clear_entry(canonical)
