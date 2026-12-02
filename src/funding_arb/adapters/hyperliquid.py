"""Hyperliquid VenueAdapter — public info reads + paper fills (no signing)."""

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


class HyperliquidAdapter(PaperTradingMixin, VenueAdapter):
    venue_id = "hyperliquid"

    def __init__(
        self,
        *,
        info_url: str = "https://api.hyperliquid.xyz/info",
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
        self.info_url = info_url
        self._symbol_map = symbol_map  # canonical -> HL coin
        self._fees = FeeSchedule(maker_bps=maker_bps, taker_bps=taker_bps)
        self._meta_cache: dict[str, SymbolMeta] = {}
        self._asset_index: dict[str, int] = {}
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

    def _post(self, body: dict[str, Any]) -> Any:
        return http_json(self.info_url, method="POST", body=body)

    def _ensure_meta(self) -> None:
        if self._meta_cache:
            return
        data = self._post({"type": "meta"})
        universe = data["universe"]
        for i, asset in enumerate(universe):
            name = asset["name"]
            # reverse-map HL name -> canonical if present
            canonical = None
            for c, v in self._symbol_map.items():
                if v == name:
                    canonical = c
                    break
            if canonical is None:
                continue
            self._asset_index[canonical] = i
            self._meta_cache[canonical] = SymbolMeta(
                canonical=canonical,
                venue_symbol=name,
                tick_size=10 ** (-int(asset.get("szDecimals", 4))) * 0.1,
                lot_size=10 ** (-int(asset.get("szDecimals", 4))),
                min_size=10 ** (-int(asset.get("szDecimals", 4))),
                max_leverage=float(asset.get("maxLeverage", 10)),
            )

    def list_symbols(self) -> list[SymbolMeta]:
        self._ensure_meta()
        return list(self._meta_cache.values())

    def get_symbol_meta(self, canonical: str) -> SymbolMeta:
        self._ensure_meta()
        if canonical not in self._meta_cache:
            # Offline / override path: synthesize from map
            return SymbolMeta(
                canonical=canonical,
                venue_symbol=self._symbol_map[canonical],
                tick_size=0.1 if canonical == "BTC" else 0.01,
                lot_size=1e-5 if canonical == "BTC" else 1e-4,
                min_size=1e-5 if canonical == "BTC" else 1e-4,
                max_leverage=40.0 if canonical == "BTC" else 25.0,
            )
        return self._meta_cache[canonical]

    def set_snapshot(self, snap: MarketSnapshot) -> None:
        self._snapshot_override[snap.canonical] = snap

    def get_top_of_book(self, canonical: str) -> TopOfBook:
        if canonical in self._snapshot_override:
            return self._snapshot_override[canonical].book
        coin = self._symbol_map[canonical]
        book = self._post({"type": "l2Book", "coin": coin})
        levels = book["levels"]
        bids, asks = levels[0], levels[1]
        bid = float(bids[0]["px"])
        ask = float(asks[0]["px"])
        return TopOfBook(
            bid=bid,
            ask=ask,
            bid_size=float(bids[0]["sz"]),
            ask_size=float(asks[0]["sz"]),
            ts_ms=int(book.get("time") or time.time() * 1000),
        )

    def get_funding(self, canonical: str) -> FundingSnapshot:
        if canonical in self._snapshot_override:
            return self._snapshot_override[canonical].funding
        coin = self._symbol_map[canonical]
        data = self._post({"type": "metaAndAssetCtxs"})
        universe, ctxs = data[0]["universe"], data[1]
        idx = next(i for i, a in enumerate(universe) if a["name"] == coin)
        ctx = ctxs[idx]
        rate = float(ctx["funding"])
        return FundingSnapshot(
            rate_hourly=rate,
            predicted_hourly=rate,
            next_funding_time_ms=None,
            ts_ms=int(time.time() * 1000),
        )

    def get_market_snapshot(self, canonical: str) -> MarketSnapshot:
        if canonical in self._snapshot_override:
            return self._snapshot_override[canonical]
        coin = self._symbol_map[canonical]
        data = self._post({"type": "metaAndAssetCtxs"})
        universe, ctxs = data[0]["universe"], data[1]
        idx = next(i for i, a in enumerate(universe) if a["name"] == coin)
        ctx = ctxs[idx]
        book = self.get_top_of_book(canonical)
        mark = float(ctx["markPx"])
        index = float(ctx["oraclePx"])
        mid = float(ctx.get("midPx") or book.mid)
        funding = FundingSnapshot(
            rate_hourly=float(ctx["funding"]),
            predicted_hourly=float(ctx["funding"]),
            next_funding_time_ms=None,
            ts_ms=int(time.time() * 1000),
        )
        return MarketSnapshot(
            venue=self.venue_id,
            canonical=canonical,
            mark=mark,
            index=index,
            mid=mid,
            book=book,
            funding=funding,
            open_interest=float(ctx.get("openInterest") or 0),
            ts_ms=funding.ts_ms,
        )

    def funding_history(self, canonical: str, start_ms: int, end_ms: Optional[int] = None) -> list[dict]:
        coin = self._symbol_map[canonical]
        body: dict[str, Any] = {"type": "fundingHistory", "coin": coin, "startTime": start_ms}
        if end_ms is not None:
            body["endTime"] = end_ms
        return self._post(body)
