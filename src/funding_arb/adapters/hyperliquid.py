"""Hyperliquid VenueAdapter — public info reads + paper fills (no signing).

Supports core perps and HIP-3 dexes (`xyz:`, `io:`, …) via qualified coin names
and `metaAndAssetCtxs` with `"dex"` (Phase 0 §1.6 / §3).
"""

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


def hl_dex_for_coin(coin: str) -> Optional[str]:
    """Return HIP-3 dex name for qualified coins (`xyz:NVDA` → `xyz`); None = core."""
    if ":" in coin:
        return coin.split(":", 1)[0]
    return None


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
        self._symbol_map = symbol_map  # canonical -> HL coin (may be xyz:NVDA)
        self._fees = FeeSchedule(maker_bps=maker_bps, taker_bps=taker_bps)
        self._meta_cache: dict[str, SymbolMeta] = {}
        self._ctx_by_canonical: dict[str, dict[str, Any]] = {}
        self._dex_meta_loaded: set[Optional[str]] = set()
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

    def _ensure_meta_for_coin(self, coin: str) -> None:
        dex = hl_dex_for_coin(coin)
        if dex in self._dex_meta_loaded:
            return
        body: dict[str, Any] = {"type": "metaAndAssetCtxs"}
        if dex is not None:
            body["dex"] = dex
        data = self._post(body)
        universe, ctxs = data[0]["universe"], data[1]
        for i, asset in enumerate(universe):
            name = asset["name"]
            canonical = None
            for c, v in self._symbol_map.items():
                if v == name:
                    canonical = c
                    break
            if canonical is None:
                continue
            self._meta_cache[canonical] = SymbolMeta(
                canonical=canonical,
                venue_symbol=name,
                tick_size=10 ** (-int(asset.get("szDecimals", 4))) * 0.1,
                lot_size=10 ** (-int(asset.get("szDecimals", 4))),
                min_size=10 ** (-int(asset.get("szDecimals", 4))),
                max_leverage=float(asset.get("maxLeverage", 10)),
            )
            self._ctx_by_canonical[canonical] = ctxs[i]
        self._dex_meta_loaded.add(dex)

    def _ensure_meta(self) -> None:
        for coin in self._symbol_map.values():
            self._ensure_meta_for_coin(coin)

    def list_symbols(self) -> list[SymbolMeta]:
        self._ensure_meta()
        return list(self._meta_cache.values())

    def get_symbol_meta(self, canonical: str) -> SymbolMeta:
        coin = self._symbol_map[canonical]
        try:
            self._ensure_meta_for_coin(coin)
        except Exception:
            pass
        if canonical not in self._meta_cache:
            return SymbolMeta(
                canonical=canonical,
                venue_symbol=coin,
                tick_size=0.01,
                lot_size=0.001,
                min_size=0.001,
                max_leverage=20.0,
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
        return TopOfBook(
            bid=float(bids[0]["px"]),
            ask=float(asks[0]["px"]),
            bid_size=float(bids[0]["sz"]),
            ask_size=float(asks[0]["sz"]),
            ts_ms=int(book.get("time") or time.time() * 1000),
        )

    def _fresh_ctx(self, canonical: str) -> dict[str, Any]:
        coin = self._symbol_map[canonical]
        dex = hl_dex_for_coin(coin)
        body: dict[str, Any] = {"type": "metaAndAssetCtxs"}
        if dex is not None:
            body["dex"] = dex
        data = self._post(body)
        universe, ctxs = data[0]["universe"], data[1]
        idx = next(i for i, a in enumerate(universe) if a["name"] == coin)
        ctx = ctxs[idx]
        self._ctx_by_canonical[canonical] = ctx
        return ctx

    def get_funding(self, canonical: str) -> FundingSnapshot:
        if canonical in self._snapshot_override:
            return self._snapshot_override[canonical].funding
        ctx = self._fresh_ctx(canonical)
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
        ctx = self._fresh_ctx(canonical)
        book = self.get_top_of_book(canonical)
        mark = float(ctx["markPx"])
        index = float(ctx.get("oraclePx") or mark)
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
