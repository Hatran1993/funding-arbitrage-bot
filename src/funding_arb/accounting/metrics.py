"""Phase 1 metrics: Net PnL, Risex volume, OI-time, max drawdown, hedge skew (+ cohorts)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from funding_arb.accounting.ledger import Ledger
from funding_arb.types import CyclePnL, Fill


@dataclass
class CohortMetrics:
    name: str
    symbols: list[str]
    net_pnl_usd: float = 0.0
    risex_volume_usd: float = 0.0
    oi_time_usd_hours: float = 0.0
    max_abs_skew_usd: float = 0.0
    cycles: int = 0
    winning_cycles: int = 0
    losing_cycles: int = 0
    rejected_gate: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "symbols": self.symbols,
            "net_pnl_usd": round(self.net_pnl_usd, 6),
            "risex_volume_usd": round(self.risex_volume_usd, 4),
            "oi_time_usd_hours": round(self.oi_time_usd_hours, 4),
            "max_abs_skew_usd": round(self.max_abs_skew_usd, 4),
            "cycles": self.cycles,
            "winning_cycles": self.winning_cycles,
            "losing_cycles": self.losing_cycles,
            "rejected_gate": self.rejected_gate,
        }


@dataclass
class Metrics:
    net_pnl_usd: float = 0.0
    risex_volume_usd: float = 0.0
    oi_time_usd_hours: float = 0.0
    max_drawdown_usd: float = 0.0
    max_abs_skew_usd: float = 0.0
    skew_events: int = 0
    cycles: int = 0
    winning_cycles: int = 0
    losing_cycles: int = 0
    rejected_gate: int = 0
    rejected_for_points: int = 0
    hours_simulated: float = 0.0
    cohorts: dict[str, CohortMetrics] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "net_pnl_usd": round(self.net_pnl_usd, 6),
            "risex_volume_usd": round(self.risex_volume_usd, 4),
            "oi_time_usd_hours": round(self.oi_time_usd_hours, 4),
            "max_drawdown_usd": round(self.max_drawdown_usd, 6),
            "max_abs_skew_usd": round(self.max_abs_skew_usd, 4),
            "skew_events": self.skew_events,
            "cycles": self.cycles,
            "winning_cycles": self.winning_cycles,
            "losing_cycles": self.losing_cycles,
            "rejected_gate": self.rejected_gate,
            "rejected_for_points": self.rejected_for_points,
            "hours_simulated": self.hours_simulated,
            "cohorts": {k: v.to_dict() for k, v in self.cohorts.items()},
            "exit_criteria": {
                "net_pnl_positive": self.net_pnl_usd > 0,
                "no_losing_for_points": True,
            },
            "notes": self.notes,
        }


def risex_volume(fills: list[Fill], symbols: Optional[set[str]] = None) -> float:
    total = 0.0
    for f in fills:
        if f.venue != "risex":
            continue
        if symbols is not None and f.canonical not in symbols:
            continue
        total += f.size * f.price
    return total


def max_drawdown(equity_curve: list[tuple[int, float]]) -> float:
    peak = 0.0
    max_dd = 0.0
    for _, eq in equity_curve:
        peak = max(peak, eq)
        max_dd = min(max_dd, eq - peak)
    return abs(max_dd)


def build_cohort_metrics(
    *,
    name: str,
    symbols: list[str],
    cycles: list[CyclePnL],
    fills: list[Fill],
    oi_time_by_sym: dict[str, float],
    skew_by_sym: dict[str, float],
    rejected_by_sym: dict[str, int],
) -> CohortMetrics:
    sym_set = set(symbols)
    cyc = [c for c in cycles if c.canonical in sym_set]
    return CohortMetrics(
        name=name,
        symbols=list(symbols),
        net_pnl_usd=sum(c.net_usd for c in cyc),
        risex_volume_usd=risex_volume(fills, sym_set),
        oi_time_usd_hours=sum(oi_time_by_sym.get(s, 0.0) for s in symbols),
        max_abs_skew_usd=max((skew_by_sym.get(s, 0.0) for s in symbols), default=0.0),
        cycles=len(cyc),
        winning_cycles=sum(1 for c in cyc if c.net_usd > 0),
        losing_cycles=sum(1 for c in cyc if c.net_usd <= 0),
        rejected_gate=sum(rejected_by_sym.get(s, 0) for s in symbols),
    )


def build_metrics(
    ledger: Ledger,
    *,
    oi_time_usd_hours: float,
    max_abs_skew_usd: float,
    skew_events: int,
    rejected_gate: int,
    rejected_for_points: int,
    hours_simulated: float,
    cohorts_cfg: Optional[dict[str, list[str]]] = None,
    oi_time_by_sym: Optional[dict[str, float]] = None,
    skew_by_sym: Optional[dict[str, float]] = None,
    rejected_by_sym: Optional[dict[str, int]] = None,
) -> Metrics:
    wins = sum(1 for c in ledger.cycles if c.net_usd > 0)
    losses = sum(1 for c in ledger.cycles if c.net_usd <= 0)
    m = Metrics(
        net_pnl_usd=ledger.net_pnl_usd,
        risex_volume_usd=risex_volume(ledger.fills),
        oi_time_usd_hours=oi_time_usd_hours,
        max_drawdown_usd=max_drawdown(ledger.equity_curve),
        max_abs_skew_usd=max_abs_skew_usd,
        skew_events=skew_events,
        cycles=len(ledger.cycles),
        winning_cycles=wins,
        losing_cycles=losses,
        rejected_gate=rejected_gate,
        rejected_for_points=rejected_for_points,
        hours_simulated=hours_simulated,
    )
    if cohorts_cfg:
        oi_map = oi_time_by_sym or {}
        skew_map = skew_by_sym or {}
        rej_map = rejected_by_sym or {}
        for name, syms in cohorts_cfg.items():
            m.cohorts[name] = build_cohort_metrics(
                name=name,
                symbols=syms,
                cycles=ledger.cycles,
                fills=ledger.fills,
                oi_time_by_sym=oi_map,
                skew_by_sym=skew_map,
                rejected_by_sym=rej_map,
            )
    if m.net_pnl_usd > 0:
        m.notes.append("Exit criterion Net PnL > 0: MET")
    else:
        m.notes.append("Exit criterion Net PnL > 0: NOT MET")
    m.notes.append(
        f"Point-farm gate: rejected {rejected_for_points} opportunities with E[Net PnL] < ε"
    )
    return m
