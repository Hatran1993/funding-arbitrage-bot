"""Dual-leg fill simulator with latency and partial fills.

Strategy emits TargetLegs; this router places them through VenueAdapters only.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Optional

from funding_arb.adapters.base import VenueAdapter
from funding_arb.types import (
    Fill,
    OrderRequest,
    OrderType,
    Side,
    StrategyIntent,
    TimeInForce,
)


@dataclass
class DualLegResult:
    fills: list[Fill] = field(default_factory=list)
    skew_usd: float = 0.0
    skew_seconds: float = 0.0
    flattened: bool = False
    hedged: bool = False
    notes: list[str] = field(default_factory=list)


class DualLegSimulator:
    def __init__(
        self,
        adapters: dict[str, VenueAdapter],
        *,
        latency_ms: dict[str, int],
        partial_enabled: bool = True,
        partial_probability: float = 0.15,
        min_fill_ratio: float = 0.4,
        max_fill_ratio: float = 0.9,
        max_skew_usd: float = 250.0,
        max_skew_seconds: float = 5.0,
        rng: Optional[random.Random] = None,
    ) -> None:
        self.adapters = adapters
        self.latency_ms = latency_ms
        self.partial_enabled = partial_enabled
        self.partial_probability = partial_probability
        self.min_fill_ratio = min_fill_ratio
        self.max_fill_ratio = max_fill_ratio
        self.max_skew_usd = max_skew_usd
        self.max_skew_seconds = max_skew_seconds
        self.rng = rng or random.Random(0)

    def execute(self, intent: StrategyIntent) -> DualLegResult:
        if not intent.legs:
            return DualLegResult(notes=["no legs"])

        result = DualLegResult()
        # Sort legs by latency ascending so faster venue fills first (skew risk on slower).
        legs = sorted(intent.legs, key=lambda leg: self.latency_ms.get(leg.venue, 0))

        filled_notional: dict[str, float] = {}
        latencies: list[float] = []

        for i, leg in enumerate(legs):
            adapter = self.adapters[leg.venue]
            size = leg.size
            partial = False
            if self.partial_enabled and i == 0 and self.rng.random() < self.partial_probability:
                ratio = self.rng.uniform(self.min_fill_ratio, self.max_fill_ratio)
                size = leg.size * ratio
                partial = True
                result.notes.append(f"partial {leg.venue} ratio={ratio:.2f}")

            order = OrderRequest(
                venue=leg.venue,
                canonical=leg.canonical,
                side=leg.side,
                size=size,
                order_type=OrderType.LIMIT if leg.prefer_maker else OrderType.MARKET,
                tif=TimeInForce.ALO if leg.prefer_maker else TimeInForce.IOC,
                post_only=leg.prefer_maker,
                reduce_only=intent.kind.value in ("close", "flatten"),
                client_id=f"{intent.kind.value}-{leg.venue}-{leg.canonical}",
            )
            fills = adapter.place_order(order)
            # Maker miss → one taker retry (still prefer_maker for pricing/fees when it fills).
            if not fills and leg.prefer_maker and intent.kind.value == "open":
                result.notes.append(f"maker miss {leg.venue}; retry taker")
                order = OrderRequest(
                    venue=leg.venue,
                    canonical=leg.canonical,
                    side=leg.side,
                    size=size,
                    order_type=OrderType.MARKET,
                    tif=TimeInForce.IOC,
                    post_only=False,
                    reduce_only=False,
                    client_id=f"{intent.kind.value}-{leg.venue}-{leg.canonical}-taker-retry",
                )
                fills = adapter.place_order(order)
            for f in fills:
                if partial:
                    f.partial = True
                result.fills.append(f)
                filled_notional[leg.venue] = filled_notional.get(leg.venue, 0.0) + f.size * f.price * f.side.signed
            latencies.append(self.latency_ms.get(leg.venue, 0) / 1000.0)

            # Size-match second leg by USD notional (required for SPY↔xyz:SP500 scale mismatch).
            if i == 0 and fills and len(legs) > 1:
                filled_usd = sum(f.size * f.price for f in fills)
                # Estimate second-leg mid from its adapter book.
                try:
                    book2 = self.adapters[legs[1].venue].get_top_of_book(legs[1].canonical)
                    px2 = book2.mid
                except Exception:
                    px2 = fills[0].price
                if px2 > 0:
                    matched = filled_usd / px2
                    legs[1].size = min(legs[1].size, matched)

        result.hedged = len(filled_notional) >= 2 and all(abs(v) > 0 for v in filled_notional.values())

        # Hedge skew: difference in absolute notional across venues
        notionals = [abs(v) for v in filled_notional.values()]
        if len(notionals) >= 2:
            result.skew_usd = abs(notionals[0] - notionals[1])
        elif len(notionals) == 1:
            result.skew_usd = notionals[0]
        result.skew_seconds = abs(latencies[-1] - latencies[0]) if len(latencies) >= 2 else 0.0

        # Flatten only when notional skew breaches; latency alone on a matched hedge is OK.
        unhedged = not result.hedged
        skew_breach = result.skew_usd > self.max_skew_usd
        lag_breach = unhedged and result.skew_seconds > self.max_skew_seconds
        if skew_breach or lag_breach:
            result.notes.append(
                f"skew breach usd={result.skew_usd:.2f} t={result.skew_seconds:.3f}s hedged={result.hedged} — flatten"
            )
            result.flattened = self._flatten_residual(intent.canonical, result)
            if result.flattened:
                result.hedged = False

        return result

    def _flatten_residual(self, canonical: str, result: DualLegResult) -> bool:
        """Marketable reduce on whichever venue still has unhedged size."""
        flattened_any = False
        for venue, adapter in self.adapters.items():
            acct = adapter.get_account()
            pos = acct.positions.get(canonical)
            if pos is None or abs(pos.size) < 1e-12:
                continue
            # Compare to peer
            peers = [
                a.get_account().positions.get(canonical)
                for vid, a in self.adapters.items()
                if vid != venue
            ]
            peer_size = peers[0].size if peers and peers[0] else 0.0
            # Ideal: sizes equal magnitude opposite sign. Residual = size + peer_size
            residual = pos.size + peer_size
            if abs(residual) < 1e-12:
                continue
            # Flatten this venue toward hedge
            side = Side.SELL if residual > 0 else Side.BUY
            order = OrderRequest(
                venue=venue,
                canonical=canonical,
                side=side,
                size=abs(residual),
                order_type=OrderType.MARKET,
                tif=TimeInForce.IOC,
                post_only=False,
                reduce_only=True,
                client_id=f"flatten-{venue}-{canonical}",
            )
            fills = adapter.place_order(order)
            result.fills.extend(fills)
            flattened_any = True
            result.notes.append(f"flattened {venue} residual={residual:.6f}")
        return flattened_any
