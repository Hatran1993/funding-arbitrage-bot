"""Cross-venue entry basis gate (OPEN only).

Formula (unit-normalized mids):
  hl_unit   = hl_mid / hl_per_rx_scale   # scale=1 for 1:1; SPY↔xyz:SP500 ≈10
  rx_unit   = rx_mid
  short_px  = hl_unit if short_venue==hyperliquid else rx_unit
  long_px   = rx_unit if short_venue==hyperliquid else hl_unit
  mid       = (short_px + long_px) / 2
  basis_frac = (short_px - long_px) / mid
  basis_bps  = basis_frac * 10_000

Require basis_frac >= min_frac (default 0.0015 = 15 bps), i.e. short-side
unit price strictly above long-side by the threshold — favorable for
short-expensive / long-cheap entry.

OPEN ONLY — never consulted for CLOSE / FLATTEN / HOLD (strategy soft-exit
and risk flatten run without this gate).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from funding_arb.types import MarketSnapshot


@dataclass(frozen=True)
class EntryBasisGate:
    enabled: bool = False
    min_frac: float = 0.0015  # 15 bps
    # HL mark ≈ scale × RX mark for comparable unit (SPY: xyz:SP500 ≈ 10 × SPY).
    hl_per_rx_scale: dict[str, float] | None = None

    @classmethod
    def from_cfg(cls, cfg: dict[str, Any]) -> "EntryBasisGate":
        raw = (cfg.get("strategy") or {}).get("entry_basis") or {}
        scales = raw.get("hl_per_rx_scale") or {}
        return cls(
            enabled=bool(raw.get("enabled", False)),
            min_frac=float(raw.get("min_frac", 0.0015)),
            hl_per_rx_scale={str(k): float(v) for k, v in scales.items()},
        )

    @property
    def min_bps(self) -> float:
        return self.min_frac * 10_000


@dataclass(frozen=True)
class EntryBasisResult:
    basis_frac: float
    basis_bps: float
    short_px: float
    long_px: float
    mid: float
    hl_unit: float
    rx_unit: float
    scale: float
    passes: bool
    reason: str


def unit_prices(
    *,
    canonical: str,
    hl: MarketSnapshot,
    rx: MarketSnapshot,
    hl_per_rx_scale: dict[str, float] | None,
) -> tuple[float, float, float]:
    scale = 1.0
    if hl_per_rx_scale and canonical in hl_per_rx_scale:
        scale = float(hl_per_rx_scale[canonical])
    if scale <= 0:
        scale = 1.0
    hl_unit = hl.mid / scale
    rx_unit = rx.mid
    return hl_unit, rx_unit, scale


def evaluate_entry_basis(
    *,
    canonical: str,
    hl: MarketSnapshot,
    rx: MarketSnapshot,
    short_venue: str,
    long_venue: str,
    gate: EntryBasisGate,
) -> EntryBasisResult:
    hl_unit, rx_unit, scale = unit_prices(
        canonical=canonical, hl=hl, rx=rx, hl_per_rx_scale=gate.hl_per_rx_scale
    )
    short_px = hl_unit if short_venue == "hyperliquid" else rx_unit
    long_px = rx_unit if short_venue == "hyperliquid" else hl_unit
    mid = (short_px + long_px) / 2.0
    if mid <= 0:
        frac = float("-inf")
    else:
        frac = (short_px - long_px) / mid
    bps = frac * 10_000
    if not gate.enabled:
        return EntryBasisResult(
            basis_frac=frac,
            basis_bps=bps,
            short_px=short_px,
            long_px=long_px,
            mid=mid,
            hl_unit=hl_unit,
            rx_unit=rx_unit,
            scale=scale,
            passes=True,
            reason="entry_basis gate disabled",
        )
    passes = frac >= gate.min_frac
    reason = (
        f"entry_basis={(short_px - long_px):.6f}/mid={mid:.6f} "
        f"→ {bps:.3f} bps (need ≥ {gate.min_bps:.1f}); "
        f"short={short_venue}@{short_px:.6f} long={long_venue}@{long_px:.6f} "
        f"hl_unit={hl_unit:.6f} rx_unit={rx_unit:.6f} scale={scale:g}"
    )
    if not passes:
        reason = "REJECT entry basis gate: " + reason
    return EntryBasisResult(
        basis_frac=frac,
        basis_bps=bps,
        short_px=short_px,
        long_px=long_px,
        mid=mid,
        hl_unit=hl_unit,
        rx_unit=rx_unit,
        scale=scale,
        passes=passes,
        reason=reason,
    )
