"""이벤트 타입.

- StrategyEvent: 엔진 → 전략으로 전달되는 호출 원인.
- OrderEvent / FillEvent: 엔진 내부의 주문·체결 기록.
  FillEvent는 포트폴리오 상태를 바꿀 수 있는 유일한 거래 이벤트이며,
  전략에도 전달될 수 있어 StrategyEvent 합 타입에 포함된다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import Enum
from math import isfinite

from backtest_engine.types.actions import StrategyAction
from backtest_engine.types.instruments import InstrumentId
from backtest_engine.types.market import MarketSnapshot
from backtest_engine.types.orders import OrderType, Side, TimeInForce


@dataclass(frozen=True)
class TimerEvent:
    """schedule로 예약된 시각에 도착하는 호출. (스키마만 정의, v1 미전달)"""

    ts: datetime
    name: str


class OrderStatus(Enum):
    NEW = "new"
    TRIGGERED = "triggered"  # STOP_LIMIT이 발동했지만 지정가 미충족으로 대기 (4b 확장)
    OPEN = "open"  # 이 세션에 체결되지 못했지만 대기 유지 — 사유(유동성·여력)를 detail에 남김
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    REPLACED = "replaced"


@dataclass(frozen=True)
class OrderUpdateEvent:
    """주문 상태 변화 통지. EventStore에 기록되고, ORDER_UPDATE를 선언한 전략에 전달된다 (4c)."""

    ts: datetime
    order_id: str
    status: OrderStatus
    detail: str | None = None
    # 자유 문구와 별개인 견적 owner의 판정. 옛 기록에는 없으므로 None이다.
    reason_code: str | None = None
    cap_volume: int | None = None


class CorporateActionType(Enum):
    SPLIT = "split"  # 주식 수 증가 + 가격 반비례 확인
    REVERSE_SPLIT = "reverse_split"  # 주식 수 감소 + 가격 반비례 확인
    SHARE_COUNT_CHANGE = "share_count_change"  # 주식 수 변화만 확인 (가격 미확인) — 알림 전용


# 유동성 한도가 0주라 체결되지 않은 주문 상태 이벤트의 사유 코드(#411). Rust 세션도 같은 값을
# 내며 두 코어 결과는 `tests/test_order_diagnostics.py`가 대조한다.
LIQUIDITY_CAP_ZERO = "liquidity_cap_zero"

# 가격 반비례가 확인되어 엔진이 보유 수량·대기 주문에 적용하는 사건(알림 전용 제외)의 정본.
# workbench domain의 `PRICE_ADJUSTING_ACTIONS`(문자열)는 어댑터 테스트가 이 집합과 대조한다.
PRICE_ADJUSTING_ACTION_TYPES = frozenset(
    {CorporateActionType.SPLIT, CorporateActionType.REVERSE_SPLIT}
)


@dataclass(frozen=True)
class CorporateActionEvent:
    """상장주식수 변동 사건 통지 (D1).

    ratio는 구주 1주당 신주 수(SPLIT이면 > 1). 엔진은 SPLIT/REVERSE_SPLIT에만 포지션을
    조정하고, SHARE_COUNT_CHANGE는 기록·알림만 한다. detail은 검출 근거.
    """

    ts: datetime
    instrument: InstrumentId
    action_type: CorporateActionType
    ratio: Decimal
    detail: str

    def __post_init__(self) -> None:
        if self.ratio <= 0:
            raise ValueError(
                f"corporate action ratio must be > 0 — instrument={self.instrument.symbol} "
                f"ts={self.ts} ratio={self.ratio}"
            )


@dataclass(frozen=True)
class CorporateActionApplied:
    """엔진이 포지션에 실제로 적용한 자본변동 기록. Fill과 함께 회계 재계산의 입력이다."""

    ts: datetime
    instrument: InstrumentId
    action: CorporateActionEvent
    old_quantity: Decimal
    new_quantity: Decimal
    old_average_price: float
    new_average_price: float
    cash_paid: float  # 단주(소수 부분) 정산 현금, 세션 시가 기준


@dataclass(frozen=True)
class DelistingEvent:
    """상장이 끝난 종목의 보유를 현금으로 바꾸는 정산. 주문이 아니라 회계 사건이다.

    ts는 정산 세션(상장 마지막 날의 다음 세션)이다. 엔진은 그 세션의 자본변동 뒤·주문 체결 앞에
    남은 주문을 취소하고 마지막 종가로 정산한다. 보유가 없으면 아무 일도 하지 않는다. worthless면
    회수할 값이 없다고 보고 0원에 비용 없이 없앤다. 어느 종목이 그런지는 호출자가 정한다.
    """

    ts: datetime
    instrument: InstrumentId
    worthless: bool = False


@dataclass(frozen=True)
class OrderEvent:
    """전략 판단을 실제로 제출 가능한 매매 지시로 변환한 결과.

    decision_id와 source_action을 남겨 어떤 전략 판단에서 나온 주문인지 추적한다.
    quantity는 항상 양수, 방향은 Side로만 표현한다.

    order_type/limit_price/stop_price/time_in_force는 4b에서 추가된 평면 필드다.
    기본값(MARKET/None/None/DAY)은 v1 주문과 같아 기존 생성 코드가 그대로 돈다.
    """

    order_id: str
    decision_id: str
    ts: datetime
    instrument: InstrumentId
    quantity: Decimal
    side: Side
    source_action: StrategyAction
    order_type: OrderType = OrderType.MARKET
    limit_price: Decimal | None = None
    stop_price: Decimal | None = None
    time_in_force: TimeInForce = TimeInForce.DAY
    group_id: str | None = None  # BasketAction의 leg면 같은 그룹 id (5c)

    def __post_init__(self) -> None:
        if self.quantity <= 0:
            raise ValueError(
                f"order quantity must be > 0 — order_id={self.order_id} "
                f"instrument={self.instrument.symbol} quantity={self.quantity}"
            )
        needs_limit = self.order_type in (OrderType.LIMIT, OrderType.STOP_LIMIT)
        needs_stop = self.order_type in (OrderType.STOP, OrderType.STOP_LIMIT)
        if needs_limit != (self.limit_price is not None):
            raise ValueError(
                f"limit_price must be set iff order type is LIMIT/STOP_LIMIT — "
                f"order_id={self.order_id} order_type={self.order_type.value} "
                f"limit_price={self.limit_price}"
            )
        if needs_stop != (self.stop_price is not None):
            raise ValueError(
                f"stop_price must be set iff order type is STOP/STOP_LIMIT — "
                f"order_id={self.order_id} order_type={self.order_type.value} "
                f"stop_price={self.stop_price}"
            )
        for label, price in (("limit_price", self.limit_price), ("stop_price", self.stop_price)):
            if price is not None and price <= 0:
                raise ValueError(f"{label} must be > 0 — order_id={self.order_id} {label}={price}")


@dataclass(frozen=True)
class OpenOrderSnapshot:
    """전략에 보여주는 대기 주문: 원 주문과 현재 잔량. ctx.open_orders()의 원소."""

    order: OrderEvent
    remaining: Decimal

    @property
    def order_id(self) -> str:
        return self.order.order_id

    @property
    def instrument(self) -> InstrumentId:
        return self.order.instrument

    @property
    def side(self) -> Side:
        return self.order.side


@dataclass(frozen=True)
class FillEvent:
    """주문 중 실제로 체결됐다고 시뮬레이션된 부분.

    포트폴리오 상태를 바꿀 수 있는 유일한 거래 이벤트다.
    fee는 총액, slippage는 주당 금액으로 고정한다.
    한 Order에서 여러 Fill이 나올 수 있으므로 order_id로 묶는다.

    side는 설계 노트 스키마에 없지만, "fills와 bars만으로 equity curve를
    재계산할 수 있어야 한다"는 불변조건을 위해 Fill 자체에 방향을 남긴다.
    """

    fill_id: str
    order_id: str
    ts: datetime
    instrument: InstrumentId
    quantity: Decimal
    side: Side
    price: float
    fee: float
    slippage_per_share: float
    # 체결 세션 bar 의 유동성 캡 기준 거래량(`Bar.cap_volume`) — 브로커가 참여 한도를 곱한 그
    # 값이다. 참여율(체결 수량 ÷ 기준 거래량)을 결과만으로 다시 잴 수 있게 남긴다(검증 랩 V4-04).
    cap_volume: int
    # 최종 체결 수량·가격으로 계획할 때 확정한 거래세. 청구·기록·거래 분석이 이 값을 읽는다.
    sell_tax: float = 0.0
    # 상장폐지 정산(`DelistingEvent`)이다. 주문 없이 생겨 `order_id`가 가리키는 ORDER 기록이 없고,
    # 시장 거래가 아니라 `cap_volume`은 0이며, 회수할 값이 없으면 가격이 0이다.
    delisting: bool = False

    def __post_init__(self) -> None:
        if not isfinite(self.sell_tax) or self.sell_tax < 0:
            raise ValueError(
                f"fill sell_tax must be finite and >= 0 — "
                f"fill_id={self.fill_id} sell_tax={self.sell_tax}"
            )
        if self.cap_volume < 0:
            raise ValueError(
                f"fill cap_volume must be >= 0 — fill_id={self.fill_id} "
                f"order_id={self.order_id} cap_volume={self.cap_volume}"
            )
        if self.quantity <= 0:
            raise ValueError(
                f"fill quantity must be > 0 — fill_id={self.fill_id} "
                f"order_id={self.order_id} quantity={self.quantity}"
            )
        if self.price < 0 or (self.price == 0 and not self.delisting):
            raise ValueError(
                f"fill price must be > 0 — fill_id={self.fill_id} "
                f"order_id={self.order_id} instrument={self.instrument.symbol} "
                f"price={self.price}"
            )


class CostKind(Enum):
    SHORT_BORROW = "short_borrow"  # 숏 포지션 차입 비용 (세션 종료 평가액 기준)
    MARGIN_INTEREST = "margin_interest"  # 음수 현금 이자 (세션 종료 잔액 기준)
    SELL_TAX = "sell_tax"  # 매도 거래세 (매도 체결 금액 기준, 체결 직후)


@dataclass(frozen=True)
class CostAccrued:
    """Fill 없이 현금을 줄이는 비용 발생 기록. 회계 재계산의 입력이다 (5단계)."""

    ts: datetime
    kind: CostKind
    instrument: InstrumentId | None
    amount: float  # 항상 > 0, 현금에서 차감

    def __post_init__(self) -> None:
        if self.amount <= 0:
            raise ValueError(
                f"cost amount must be > 0 — kind={self.kind.value} ts={self.ts} "
                f"instrument={self.instrument.symbol if self.instrument else None} "
                f"amount={self.amount}"
            )


@dataclass(frozen=True)
class TargetRounding:
    """목표 금액 Δ 를 1주 단위 수량으로 내린 기록 — 반올림 오차를 결과만으로 재기 위한 것(V4-04).

    라우터가 비중·금액 목표를 주문 수량으로 바꾸는 곳에서 목표마다 하나씩 남긴다. 1주 미만이라
    주문이 나가지 않은 목표도 남는다. 두 금액 모두 부호가 있고 판단 세션 종가 기준이다.
    """

    ts: datetime
    instrument: InstrumentId
    # 목표 금액 − 현재 평가액.
    target_notional: float
    # 내린 수량 × 판단 세션 종가.
    rounded_notional: float


StrategyEvent = MarketSnapshot | TimerEvent | FillEvent | OrderUpdateEvent | CorporateActionEvent
