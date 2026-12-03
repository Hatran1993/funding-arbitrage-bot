"""RISEx VenueAdapter — public REST reads + paper fills (no signing / no secrets)."""

from __future__ import annotations

import time
from typing import Any, Callable, Optional

from funding_arb.adapters.base import VenueAdapter
from funding_arb.adapters.http_util import http_json
from funding_arb.adapters.paper_mixin import PaperTradingMixin
from funding_arb.types import (
    FeeSchedule,
    FundingSnapshot,
    MarketSnapshot,
    SymbolMeta,
    TopOfBook,
)


def _ns_to_ms(ns: int | str) -> int:
    return int(int(ns) / 1_000_000)


class RisexAdapter(PaperTradingMixin, VenueAdapter):
    venue_id = "risex"

    def __init__(
        self,
        *,
        rest_url: str = "https://api.rise.trade",
        symbol_map: dict[str, str],
        maker_bps: float,
        taker_bps: float,
        equity_usd: float = 10000.0,
        maker_fill_prob: float = 0.85,
        taker_fill_prob: float = 1.0,
        rng: Optional[Callable[[], float]] = None,
        clock_ms: Optional[Callable[[], int]] = None,
        snapshot_override: Optional[dict[str, MarketSnapshot]] = None,
    ) -> None:
        self.rest_url = rest_url.rstrip("/")
        self._symbol_map = symbol_map  # canonical -> RISEx name e.g. BTC/USDC
        self._fees = FeeSchedule(maker_bps=maker_bps, taker_bps=taker_bps)
        self._markets_by_canonical: dict[str, dict[str, Any]] = {}
        self._market_id: dict[str, str] = {}
        self._snapshot_override = snapshot_override or {}
        self._init_paper(
            equity_usd=equity_usd,
            maker_fill_prob=maker_fill_prob,
            taker_fill_prob=taker_fill_prob,
            rng=rng,
            clock_ms=clock_ms,
        )

    def fee_schedule(self) -> FeeSchedule:
        return self._fees

    def _get(self, path: str, params: Optional[dict[str, Any]] = None) -> Any:
        url = f"{self.rest_url}{path}"
        if params:
            q = "&".join(f"{k}={v}" for k, v in params.items())
            url = f"{url}?{q}"
        return http_json(url)

    def _ensure_markets(self) -> None:
        if self._markets_by_canonical:
            return
        payload = self._get("/v1/markets")
        markets = payload["data"]["markets"]
        name_to_market = {m["config"]["name"]: m for m in markets}
        for canonical, name in self._symbol_map.items():
            m = name_to_market.get(name)
            if m is None:
                continue
            self._markets_by_canonical[canonical] = m
            self._market_id[canonical] = str(m["market_id"])

    def list_symbols(self) -> list[SymbolMeta]:
        self._ensure_markets()
        out = []
        for canonical, m in self._markets_by_canonical.items():
            cfg = m["config"]
            out.append(
                SymbolMeta(
                    canonical=canonical,
                    venue_symbol=cfg["name"],
                    tick_size=float(cfg["step_price"]),
                    lot_size=float(cfg["step_size"]),
                    min_size=float(cfg.get("min_order_size") or cfg["step_size"]),
                    max_leverage=float(cfg.get("max_leverage") or 20),
                )
            )
        return out

    def get_symbol_meta(self, canonical: str) -> SymbolMeta:
        try:
            self._ensure_markets()
        except Exception:
            pass
        m = self._markets_by_canonical.get(canonical)
        if m is None:
            defaults = {
                "BTC": (0.1, 1e-6, 0.00015, 50.0),
                "ETH": (0.01, 0.001, 0.005, 50.0),
            }
            tick, lot, mn, lev = defaults.get(canonical, (0.01, 0.001, 0.01, 20.0))
            return SymbolMeta(
                canonical=canonical,
                venue_symbol=self._symbol_map[canonical],
                tick_size=tick,
                lot_size=lot,
                min_size=mn,
                max_leverage=lev,
            )
        cfg = m["config"]
        return SymbolMeta(
            canonical=canonical,
            venue_symbol=cfg["name"],
            tick_size=float(cfg["step_price"]),
            lot_size=float(cfg["step_size"]),
            min_size=float(cfg.get("min_order_size") or cfg["step_size"]),
            max_leverage=float(cfg.get("max_leverage") or 20),
        )

    def set_snapshot(self, snap: MarketSnapshot) -> None:
        self._snapshot_override[snap.canonical] = snap

    def get_top_of_book(self, canonical: str) -> TopOfBook:
        if canonical in self._snapshot_override:
            return self._snapshot_override[canonical].book
        self._ensure_markets()
        mid = self._market_id[canonical]
        payload = self._get("/v1/orderbook", {"market_id": mid})
        data = payload["data"]
        bids, asks = data["bids"], data["asks"]
        return TopOfBook(
            bid=float(bids[0]["price"]),
            ask=float(asks[0]["price"]),
            bid_size=float(bids[0]["quantity"]),
            ask_size=float(asks[0]["quantity"]),
            ts_ms=int(time.time() * 1000),
        )

    def get_funding(self, canonical: str) -> FundingSnapshot:
        if canonical in self._snapshot_override:
            return self._snapshot_override[canonical].funding
        self._ensure_markets()
        m = self._markets_by_canonical[canonical]
        pred = float(m.get("predicted_funding_rate") or 0)
        # REST predicted often 0 — fall back to current (Phase 0 unknown #5).
        rate = float(m["current_funding_rate"])
        return FundingSnapshot(
            rate_hourly=rate,
            predicted_hourly=pred if pred != 0 else rate,
            next_funding_time_ms=_ns_to_ms(m["next_funding_time"]),
            ts_ms=int(time.time() * 1000),
        )

    def get_market_snapshot(self, canonical: str) -> MarketSnapshot:
        if canonical in self._snapshot_override:
            return self._snapshot_override[canonical]
        self._ensure_markets()
        # Refresh market list for live rates
        self._markets_by_canonical.clear()
        self._ensure_markets()
        m = self._markets_by_canonical[canonical]
        book = self.get_top_of_book(canonical)
        funding = self.get_funding(canonical)
        return MarketSnapshot(
            venue=self.venue_id,
            canonical=canonical,
            mark=float(m["mark_price"]),
            index=float(m["index_price"]),
            mid=float(m.get("last_price") or book.mid),
            book=book,
            funding=funding,
            open_interest=float(m.get("open_interest") or 0),
            ts_ms=funding.ts_ms,
        )

    def funding_history(
        self, canonical: str, *, limit: int = 168, start_ns: Optional[int] = None, end_ns: Optional[int] = None
    ) -> list[dict]:
        self._ensure_markets()
        mid = self._market_id[canonical]
        params: dict[str, Any] = {"limit": min(limit, 1000), "page": 1}
        if start_ns is not None:
            params["start_time"] = start_ns
        if end_ns is not None:
            params["end_time"] = end_ns
        payload = self._get(f"/v1/markets/id/{mid}/funding-rate-history", params)
        return list(payload["data"]["records"])
