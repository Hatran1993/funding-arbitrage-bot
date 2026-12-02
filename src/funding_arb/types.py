"""Shared domain types — venue-agnostic."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class Side(str, Enum):
    BUY = "buy"
    SELL = "sell"

    def opposite(self) -> "Side":
        return Side.SELL if self is Side.BUY else Side.BUY

    @property
    def signed(self) -> int:
        return 1 if self is Side.BUY else -1


class OrderType(str, Enum):
    LIMIT = "limit"
    MARKET = "market"


class TimeInForce(str, Enum):
    GTC = "gtc"
    IOC = "ioc"
    ALO = "alo"  # post-only / add-liquidity-only


class IntentKind(str, Enum):
    OPEN = "open"
    HOLD = "hold"
    CLOSE = "close"
    FLATTEN = "flatten"
    ROTATE = "rotate"  # disabled by default in Phase 1


@dataclass(frozen=True)
class SymbolMeta:
    canonical: str
    venue_symbol: str
    tick_size: float
    lot_size: float
    min_size: float
    max_leverage: float
    contract_size: float = 1.0


@dataclass
class TopOfBook:
    bid: float
    ask: float
    bid_size: float
    ask_size: float
    ts_ms: int

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2.0

    @property
    def spread_bps(self) -> float:
        m = self.mid
        if m <= 0:
            return 0.0
        return (self.ask - self.bid) / m * 1e4


@dataclass
class FundingSnapshot:
    rate_hourly: float  # fraction per hour; + => longs pay shorts
    predicted_hourly: Optional[float]
    next_funding_time_ms: Optional[int]
    ts_ms: int


@dataclass
class MarketSnapshot:
    venue: str
    canonical: str
    mark: float
    index: float
    mid: float
    book: TopOfBook
    funding: FundingSnapshot
    open_interest: float
    ts_ms: int


@dataclass
class FeeSchedule:
    maker_bps: float
    taker_bps: float

    def bps(self, maker: bool) -> float:
        return self.maker_bps if maker else self.taker_bps


@dataclass
class OrderRequest:
    venue: str
    canonical: str
    side: Side
    size: float  # base asset units
    order_type: OrderType = OrderType.LIMIT
    tif: TimeInForce = TimeInForce.GTC
    price: Optional[float] = None
    post_only: bool = False
    reduce_only: bool = False
    client_id: str = ""


@dataclass
class Fill:
    venue: str
    canonical: str
    side: Side
    size: float
    price: float
    fee_usd: float
    is_maker: bool
    ts_ms: int
    order_client_id: str = ""
    partial: bool = False


@dataclass
class Position:
    venue: str
    canonical: str
    size: float  # signed: + long, - short
    entry_price: float
    unrealized_pnl: float = 0.0


@dataclass
class AccountState:
    venue: str
    equity_usd: float
    available_margin_usd: float
    positions: dict[str, Position] = field(default_factory=dict)


@dataclass
class TargetLeg:
    venue: str
    canonical: str
    side: Side
    size: float
    prefer_maker: bool = True


@dataclass
class StrategyIntent:
    kind: IntentKind
    canonical: str
    legs: list[TargetLeg] = field(default_factory=list)
    reason: str = ""
    expected_net_pnl_bps: float = 0.0
    expected_net_pnl_usd: float = 0.0


@dataclass
class CyclePnL:
    canonical: str
    funding_usd: float = 0.0
    hl_funding_usd: float = 0.0
    rx_funding_usd: float = 0.0
    basis_usd: float = 0.0
    fees_usd: float = 0.0
    slippage_usd: float = 0.0
    opened_ts_ms: int = 0
    closed_ts_ms: Optional[int] = None

    @property
    def net_usd(self) -> float:
        return self.funding_usd + self.basis_usd - self.fees_usd - self.slippage_usd
