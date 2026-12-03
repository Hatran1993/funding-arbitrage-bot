"""Shared paper/sim fill + account state for venue adapters.

No real order signing. Fills are simulated from top-of-book + fee schedule.
"""

from __future__ import annotations

import time
import uuid
from typing import Callable, Optional

from funding_arb.types import (
    AccountState,
    FeeSchedule,
    Fill,
    OrderRequest,
    OrderType,
    Position,
    Side,
    TimeInForce,
    TopOfBook,
)


class PaperTradingMixin:
    """Mixin: local positions + simulated fills. Requires fee_schedule() + get_top_of_book()."""

    venue_id: str
    _equity_usd: float
    _positions: dict[str, Position]
    _maker_fill_prob: float
    _taker_fill_prob: float
    _rng: Callable[[], float]
    _clock_ms: Callable[[], int]
    _healthy: bool

    def _init_paper(
        self,
        *,
        equity_usd: float,
        maker_fill_prob: float = 0.85,
        taker_fill_prob: float = 1.0,
        rng: Optional[Callable[[], float]] = None,
        clock_ms: Optional[Callable[[], int]] = None,
    ) -> None:
        self._equity_usd = equity_usd
        self._positions = {}
        self._maker_fill_prob = maker_fill_prob
        self._taker_fill_prob = taker_fill_prob
        self._rng = rng or (lambda: 0.0)  # deterministic default: always "succeed"
        self._clock_ms = clock_ms or (lambda: int(time.time() * 1000))
        self._healthy = True

    def fee_schedule(self) -> FeeSchedule:  # type: ignore[override]
        raise NotImplementedError

    def get_top_of_book(self, canonical: str) -> TopOfBook:  # type: ignore[override]
        raise NotImplementedError

    def get_account(self) -> AccountState:
        used = sum(abs(p.size) * p.entry_price for p in self._positions.values())
        return AccountState(
            venue=self.venue_id,
            equity_usd=self._equity_usd,
            available_margin_usd=max(0.0, self._equity_usd - used / 3.0),
            positions=dict(self._positions),
        )

    def cancel_all(self, canonical: Optional[str] = None) -> None:
        return None

    def health(self) -> dict:
        return {"venue": self.venue_id, "ok": self._healthy, "mode": "paper"}

    def set_healthy(self, ok: bool) -> None:
        self._healthy = ok

    def place_order(self, order: OrderRequest) -> list[Fill]:
        if not self._healthy:
            raise RuntimeError(f"{self.venue_id} unhealthy — refuse order")
        if order.venue != self.venue_id:
            raise ValueError(f"Order venue {order.venue} != {self.venue_id}")

        book = self.get_top_of_book(order.canonical)
        is_maker = bool(order.post_only or order.tif == TimeInForce.ALO)
        if order.order_type == OrderType.MARKET:
            is_maker = False

        fill_prob = self._maker_fill_prob if is_maker else self._taker_fill_prob
        if self._rng() > fill_prob:
            return []  # no fill (maker miss)

        if is_maker:
            # Assume join mid/touch without crossing.
            px = book.bid if order.side is Side.BUY else book.ask
            if order.price is not None:
                px = order.price
        else:
            px = book.ask if order.side is Side.BUY else book.bid

        fees = self.fee_schedule()
        fee_bps = fees.bps(is_maker)
        notional = abs(order.size) * px
        fee_usd = notional * fee_bps / 1e4
        cid = order.client_id or str(uuid.uuid4())
        fill = Fill(
            venue=self.venue_id,
            canonical=order.canonical,
            side=order.side,
            size=abs(order.size),
            price=px,
            fee_usd=fee_usd,
            is_maker=is_maker,
            ts_ms=self._clock_ms(),
            order_client_id=cid,
            partial=False,
        )
        self._apply_fill(fill)
        return [fill]

    def _apply_fill(self, fill: Fill) -> None:
        signed = fill.size * fill.side.signed
        pos = self._positions.get(fill.canonical)
        if pos is None or pos.size == 0:
            self._positions[fill.canonical] = Position(
                venue=self.venue_id,
                canonical=fill.canonical,
                size=signed,
                entry_price=fill.price,
            )
        else:
            new_size = pos.size + signed
            if pos.size == 0 or (pos.size > 0) == (signed > 0):
                # increase / same direction — VWAP entry
                total = abs(pos.size) + abs(signed)
                entry = (abs(pos.size) * pos.entry_price + abs(signed) * fill.price) / total
                pos.size = new_size
                pos.entry_price = entry
            else:
                # reduce / flip
                closed = min(abs(pos.size), abs(signed))
                # realized basis approx booked by accounting layer; keep entry on residual
                if abs(new_size) < 1e-12:
                    pos.size = 0.0
                elif (pos.size > 0) != (new_size > 0):
                    pos.size = new_size
                    pos.entry_price = fill.price
                else:
                    pos.size = new_size
            self._positions[fill.canonical] = pos
        self._equity_usd -= fill.fee_usd
