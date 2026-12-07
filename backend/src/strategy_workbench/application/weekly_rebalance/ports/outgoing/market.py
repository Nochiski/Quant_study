"""Outgoing port: 호가·현재가·종목 상태(S07 실행기)와 주문안이 보는 종목 표시. 주문하지 않는다."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from strategy_workbench.domain.rebalance.facade.rebalance import Quote
from strategy_workbench.domain.risk.facade.risk import SecurityFlag, TradeStatus

__all__ = ["MarketError", "MarketSource", "PriceInfo", "SecurityFlagSource"]


class MarketError(Exception):
    """호가·현재가를 읽지 못했다."""


@dataclass(frozen=True)
class PriceInfo:
    symbol: str
    name: str
    last_price_krw: int


class MarketSource(Protocol):
    def quote(self, symbol: str) -> Quote: ...

    def price(self, symbol: str) -> PriceInfo: ...

    def trade_status(self, symbol: str) -> TradeStatus:
        """주문 직전 리스크 판정용 종목 표시·상하한가·그날 VI. 읽지 못하면 `MarketError`."""
        ...


class SecurityFlagSource(Protocol):
    def flags(self, symbols: Sequence[str]) -> Mapping[str, frozenset[SecurityFlag]]:
        """종목마다 지금 붙은 거래소 표시(투자경고 등). 하나라도 읽지 못하면 `MarketError`."""
        ...
