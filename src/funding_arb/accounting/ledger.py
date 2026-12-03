"""Per-fill ledger and per-cycle Net PnL (cash only — points excluded)."""

from __future__ import annotations

from dataclasses import dataclass, field

from funding_arb.types import CyclePnL, Fill, IntentKind


@dataclass
class Ledger:
    fills: list[Fill] = field(default_factory=list)
    cycles: list[CyclePnL] = field(default_factory=list)
    _open_cycles: dict[str, CyclePnL] = field(default_factory=dict)
    equity_curve: list[tuple[int, float]] = field(default_factory=list)
    _cash_pnl: float = 0.0
    # Fees/slip from aborted opens (in cash PnL but not attributed to closed cycles).
    aborted_fees_usd: float = 0.0
    aborted_slippage_usd: float = 0.0
    aborted_open_count: int = 0

    def record_fills(
        self,
        fills: list[Fill],
        *,
        kind: IntentKind,
        mid_ref: float | None = None,
        mid_by_venue: dict[str, float] | None = None,
    ) -> None:
        for f in fills:
            self.fills.append(f)
            self._cash_pnl -= f.fee_usd
            # Slippage vs *venue* mid (critical for SPY↔xyz:SP500 ~10× scale).
            ref = None
            if mid_by_venue and f.venue in mid_by_venue:
                ref = mid_by_venue[f.venue]
            elif mid_ref is not None:
                ref = mid_ref
            if ref and ref > 0:
                if f.side.value == "buy":
                    slip = (f.price - ref) * f.size
                else:
                    slip = (ref - f.price) * f.size
                slip = max(0.0, slip)
            else:
                slip = 0.0
            self._cash_pnl -= slip

            cyc = self._open_cycles.get(f.canonical)
            if kind is IntentKind.OPEN:
                if cyc is None:
                    cyc = CyclePnL(canonical=f.canonical, opened_ts_ms=f.ts_ms)
                    self._open_cycles[f.canonical] = cyc
                cyc.fees_usd += f.fee_usd
                cyc.slippage_usd += slip
            elif kind in (IntentKind.CLOSE, IntentKind.FLATTEN):
                if cyc is None:
                    cyc = CyclePnL(canonical=f.canonical, opened_ts_ms=f.ts_ms)
                    self._open_cycles[f.canonical] = cyc
                cyc.fees_usd += f.fee_usd
                cyc.slippage_usd += slip
                cyc.closed_ts_ms = f.ts_ms
            else:
                if cyc is not None:
                    cyc.fees_usd += f.fee_usd
                    cyc.slippage_usd += slip

    def apply_funding(
        self,
        *,
        canonical: str,
        hl_rate: float,
        rx_rate: float,
        hl_size: float,
        rx_size: float,
        hl_index: float,
        rx_index: float,
    ) -> float:
        """Funding payment for one hour: size * index * rate; +size = long pays if rate>0."""
        hl_pay = hl_size * hl_index * hl_rate  # positive size & rate => we pay (negative pnl)
        rx_pay = rx_size * rx_index * rx_rate
        hl_funding_pnl = -hl_pay
        rx_funding_pnl = -rx_pay
        funding_pnl = hl_funding_pnl + rx_funding_pnl
        self._cash_pnl += funding_pnl
        cyc = self._open_cycles.get(canonical)
        if cyc is not None:
            cyc.funding_usd += funding_pnl
            cyc.hl_funding_usd += hl_funding_pnl
            cyc.rx_funding_usd += rx_funding_pnl
        return funding_pnl

    def apply_basis_mark(
        self,
        *,
        canonical: str,
        hl_size: float,
        rx_size: float,
        hl_mark: float,
        rx_mark: float,
        hl_entry: float,
        rx_entry: float,
    ) -> float:
        """Unrealized→realized basis approx when marking; used at close."""
        hl_pnl = hl_size * (hl_mark - hl_entry)
        rx_pnl = rx_size * (rx_mark - rx_entry)
        basis = hl_pnl + rx_pnl
        return basis

    def close_cycle(self, canonical: str, basis_usd: float, ts_ms: int) -> CyclePnL:
        cyc = self._open_cycles.pop(canonical, CyclePnL(canonical=canonical, opened_ts_ms=ts_ms))
        cyc.basis_usd += basis_usd
        cyc.closed_ts_ms = ts_ms
        self._cash_pnl += basis_usd
        self.cycles.append(cyc)
        return cyc

    def discard_open_cycle(self, canonical: str) -> None:
        """Drop an aborted open (fees already in cash PnL) without counting a strategy cycle."""
        cyc = self._open_cycles.pop(canonical, None)
        if cyc is not None:
            self.aborted_fees_usd += cyc.fees_usd
            self.aborted_slippage_usd += cyc.slippage_usd
            self.aborted_open_count += 1

    def mark_equity(self, ts_ms: int) -> float:
        self.equity_curve.append((ts_ms, self._cash_pnl))
        return self._cash_pnl

    @property
    def net_pnl_usd(self) -> float:
        return self._cash_pnl
