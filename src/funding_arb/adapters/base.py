"""Exchange-agnostic VenueAdapter interface.

Strategy / execution never call venue HTTP APIs directly — only through this ABC.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

from funding_arb.types import (
    AccountState,
    FeeSchedule,
    Fill,
    FundingSnapshot,
    MarketSnapshot,
    OrderRequest,
    SymbolMeta,
    TopOfBook,
)


class VenueAdapter(ABC):
    """Unified market-data + account + order surface for one venue."""

    venue_id: str

    @abstractmethod
    def fee_schedule(self) -> FeeSchedule:
        ...

    @abstractmethod
    def list_symbols(self) -> list[SymbolMeta]:
        ...

    @abstractmethod
    def get_symbol_meta(self, canonical: str) -> SymbolMeta:
        ...

    @abstractmethod
    def get_top_of_book(self, canonical: str) -> TopOfBook:
        ...

    @abstractmethod
    def get_funding(self, canonical: str) -> FundingSnapshot:
        ...

    @abstractmethod
    def get_market_snapshot(self, canonical: str) -> MarketSnapshot:
        ...

    @abstractmethod
    def get_account(self) -> AccountState:
        ...

    @abstractmethod
    def place_order(self, order: OrderRequest) -> list[Fill]:
        """Place order; paper/sim may fill immediately or partially."""

    @abstractmethod
    def cancel_all(self, canonical: Optional[str] = None) -> None:
        ...

    @abstractmethod
    def health(self) -> dict:
        """Latency / error / maintenance flags."""

    def normalize_funding_sign(self, rate: float) -> float:
        """Return rate where + means longs pay shorts (HL & RISEx convention)."""
        return rate
