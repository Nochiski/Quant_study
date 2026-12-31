"""보유 유지 모드의 장부 — 청산 규칙 구역(`exit`)이 활성인 전략의 프레임 사이 상태.

이 모듈이 소유하는 것: 종목 상태 전이(진입 대기 → 보유 → 청산 대기), 거래 판정과 체결 확인 규칙,
청산 판정과 여러 규칙이 함께 걸릴 때 기록하는 사유의 우선순위, 빈 자리 진입과 진입 비중, 재진입
대기, 잔량 정리. 후보의 eligibility · 점수 · 순위는 맡지 않는다 — 컴파일러(`_compiler.py`)가 기존
파이프라인으로 매긴 순위를 받아 쓴다.

체결 여부는 여기서 알 수 없다(tape 는 실행 전에 만든다). 그래서 「주문을 낸 다음 프레임에 그 종목의
거래가 있었으면 체결」로 보고(거래 판정은 `_traded_price`), 확인하지 못한 전이에는 엔진이 어느
쪽이었든 같은 상태로 모이는 주문(비중 0 재발행)을 낸다. 거래가 없는 프레임에 낸 주문은 엔진이
버리므로, 청산 대기는 거래가 있던 프레임에 낸 주문의 다음 프레임에도 거래가 있어야 정리된 것으로
본다.

체결로 본 청산도 전량이 팔렸는지는 모른다(참여율 한도). 그래서 장부에서 지운 종목은 지운 프레임부터
`EXIT_SWEEP_SESSIONS` 프레임 동안 비중 0 을 계속 싣는다(잔량 정리). 이미 0 이면 엔진에 주문이 생기지
않는다. 관측 행이 없는 종목은 그리드를 떠난 것으로 본다 — 보유 종목이면 유니버스 이탈로 청산하고,
청산 대기 종목이면 확인을 기다리지 않고 지운다(계좌의 정산은 엔진의 사건 처리 몫이다).

손익은 체결가가 아니라 가격 팩터의 관측 값으로 재고, 비율 비교는 10진으로 정확히 한다. 이진
부동소수로는 `90 / 100 − 1` 이 `−0.09999999999999998` 이라 정확히 −10% 인 종가가 손절 폭 0.1 에
걸리지 않는데, 원화 호가는 정수라 이 경계가 실제로 나온다.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Context, Decimal

from strategy_workbench.domain.strategy.facade.specification import (
    ExitStep,
    StrategySpec,
    exit_unsupported_settings,
)

from ._models import (
    ExclusionReason,
    PortfolioObservation,
    TargetChange,
    published_factor_value,
)

_WIDE_ENOUGH_FOR_TWO_FLOAT_REPRS = Context(prec=60)

EXIT_SWEEP_SESSIONS = 20


class ExitPriceNotPositiveError(ValueError):
    """청산 규칙이 가격으로 읽은 팩터 값이 0 이하라 손익을 잴 수 없다.

    `field_name` 은 그 값을 낸 `exit` 칸(`price_factor_id` 또는 `execution_price_factor_id`)이다.
    """

    def __init__(
        self, *, field_name: str, factor_id: str, security_id: str, as_of: date, value: float
    ) -> None:
        super().__init__(
            f"{field_name}={factor_id!r} security_id={security_id!r} as_of={as_of} value={value!r}"
        )
        self.field_name = field_name


@dataclass(frozen=True)
class _PendingEntry:
    """진입 주문을 낸 종목.

    `signal_traded_price` 는 진입 신호 프레임의 거래 판정 값이다. 체결 기준가 팩터가 없으면 이 값
    (그 프레임의 가격 팩터 값)이 진입 기준가가 된다.
    """

    weight: float
    signal_traded_price: float
    sector_id: str | None


@dataclass(frozen=True)
class _Holding:
    weight: float
    entry_price: float
    peak_price: float
    sessions_held: int
    sector_id: str | None


@dataclass(frozen=True)
class _PendingExit:
    reason: ExclusionReason
    last_order_traded: bool


_Position = _PendingEntry | _Holding | _PendingExit


@dataclass(frozen=True)
class HoldingBook:
    """프레임 사이에 이어지는 상태.

    `positions` 는 세 상태(진입 대기 · 보유 · 청산 대기)의 종목이다. 자리는 진입 대기와 보유만
    차지한다 — 청산 주문이 나간 자리는 같은 프레임에 새 후보로 채워 같은 세션에 팔고 산다.
    `reentry_cooldowns` 는 재진입 대기 중인 종목과 진입 후보에서 더 뺄 프레임 수, `sweeps` 는
    장부에서 지운 뒤 잔량 정리 중인 종목과 비중 0 을 더 실을 프레임 수다. 둘은 서로 별개이고 자리를
    차지하지 않는다.
    """

    positions: Mapping[str, _Position] = field(default_factory=dict)
    reentry_cooldowns: Mapping[str, int] = field(default_factory=dict)
    sweeps: Mapping[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class HoldingBookStep:
    """한 프레임을 지난 장부와 그 프레임이 낸 주문.

    Attributes:
        weights: 프레임 결정 뒤의 진입 대기 + 보유 종목 → 진입 때 정한 비중.
        changes: 이 프레임의 주문. 진입은 진입 비중, 청산(새 청산 · 재발행)과 잔량 정리는 0 이고
            `security_id` 오름차순이다.
        exit_reasons: 이 프레임에 비중 0 을 낸 종목 → 사유.
        cooling: 장부에는 없지만 재진입 대기라 진입 후보에서 뺀 종목.
        passed_over: 빈 자리가 있었는데 못 들어간 후보 → 사유(거래 없음 · 섹터 상한).
        unknown_sector_ids: 섹터를 몰라 섹터 상한 계산에서 뺀 장부 종목. 상한이 걸릴 수 없는
            프레임이면 비어 있다.
    """

    book: HoldingBook
    weights: Mapping[str, float]
    changes: tuple[TargetChange, ...]
    exit_reasons: Mapping[str, ExclusionReason]
    entered: frozenset[str]
    cooling: frozenset[str]
    passed_over: Mapping[str, ExclusionReason]
    unknown_sector_ids: tuple[str, ...]


def open_holding_book(spec: StrategySpec) -> HoldingBook:
    """빈 장부로 보유 유지 모드를 시작한다.

    Raises:
        ValueError: 보유 유지 모드가 다루지 않는 설정이다. 문서 검증이 같은 표
            (`exit_unsupported_settings`)로 먼저 막으므로 검증을 건너뛴 spec 만 여기 온다.
    """
    unsupported = exit_unsupported_settings(spec)
    if unsupported:
        raise ValueError(
            "exit rules do not support these settings — "
            + ", ".join(
                f"{item.path}={item.actual} (required {item.required})" for item in unsupported
            )
        )
    return HoldingBook()


def entry_weight_before_cap(spec: StrategySpec) -> float:
    """종목 상한을 적용하기 전의 진입 비중 — 총 익스포저를 자리 수로 나눈 값."""
    return spec.risk.gross_exposure / spec.portfolio.selection_count


def advance_holding_book(
    spec: StrategySpec,
    book: HoldingBook,
    observations: Mapping[str, PortfolioObservation],
    ranked_ids: Sequence[str],
    *,
    sector_cap_tolerance: float,
) -> HoldingBookStep:
    """한 프레임: 체결 확인 → 청산 판정 → 빈 자리 진입 → 잔량 정리.

    Args:
        observations: 이 프레임(신호일)의 관측. 행이 없는 종목은 키가 없다.
        ranked_ids: 진입 후보의 순위 순 `security_id`(eligible 종목만).
        sector_cap_tolerance: 섹터 비중 합의 부동소수 오차를 상한 초과로 보지 않는 여유.

    Raises:
        ExitPriceNotPositiveError: 가격으로 읽은 팩터 값이 0 이하다.
        ValueError: 청산 규칙이 읽는 팩터 값이 유한하지 않거나 필수 칸이 비었다.
    """
    rules = spec.exit
    positions: dict[str, _Position] = {}
    exit_reasons: dict[str, ExclusionReason] = {}
    first_exit_orders: list[str] = []
    left_book: list[str] = []
    for security_id in sorted(book.positions):
        position = book.positions[security_id]
        observation = observations.get(security_id)
        traded_price = _traded_price(rules, observation)
        if isinstance(position, _PendingExit):
            if observation is None or (position.last_order_traded and traded_price is not None):
                left_book.append(security_id)
                continue
            positions[security_id] = replace(position, last_order_traded=traded_price is not None)
            exit_reasons[security_id] = position.reason
            continue
        if isinstance(position, _PendingEntry):
            if traded_price is None:
                positions[security_id] = _PendingExit(
                    ExclusionReason.EXIT_UNCONFIRMED_ENTRY, last_order_traded=False
                )
                exit_reasons[security_id] = ExclusionReason.EXIT_UNCONFIRMED_ENTRY
                first_exit_orders.append(security_id)
                continue
            entry_price = (
                position.signal_traded_price
                if rules.execution_price_factor_id is None
                else traded_price
            )
            holding = _Holding(
                weight=position.weight,
                entry_price=entry_price,
                peak_price=entry_price,
                sessions_held=1,
                sector_id=position.sector_id,
            )
        else:
            holding = replace(position, sessions_held=position.sessions_held + 1)
        price = _price(observation, _price_factor_id(rules), "price_factor_id")
        if observation is not None:
            holding = replace(
                holding,
                sector_id=observation.sector_id,
                peak_price=holding.peak_price if price is None else max(holding.peak_price, price),
            )
        reason = _exit_reason(rules, holding, observation, price)
        if reason is None:
            positions[security_id] = holding
        else:
            positions[security_id] = _PendingExit(
                reason, last_order_traded=traded_price is not None
            )
            exit_reasons[security_id] = reason
            first_exit_orders.append(security_id)

    entry_weight = min(entry_weight_before_cap(spec), spec.risk.max_name_weight)
    sector_weights: dict[str, float] = {}
    for position in positions.values():
        if not isinstance(position, _PendingExit) and position.sector_id:
            sector_weights[position.sector_id] = (
                sector_weights.get(position.sector_id, 0.0) + position.weight
            )
    entered: set[str] = set()
    passed_over: dict[str, ExclusionReason] = {}
    occupied = sum(not isinstance(position, _PendingExit) for position in positions.values())
    for security_id in ranked_ids:
        if occupied + len(entered) >= spec.portfolio.selection_count:
            break
        if security_id in positions or security_id in book.reentry_cooldowns:
            continue
        observation = observations[security_id]
        traded_price = _traded_price(rules, observation)
        if traded_price is None:
            passed_over[security_id] = ExclusionReason.ENTRY_NOT_TRADED
            continue
        sector_id = observation.sector_id
        if sector_id:
            sector_weight = sector_weights.get(sector_id, 0.0) + entry_weight
            if sector_weight - spec.risk.max_sector_weight > sector_cap_tolerance:
                passed_over[security_id] = ExclusionReason.ENTRY_SECTOR_CAP
                continue
            sector_weights[sector_id] = sector_weight
        positions[security_id] = _PendingEntry(entry_weight, traded_price, sector_id)
        entered.add(security_id)

    weights: dict[str, float] = {}
    unknown_sector_ids: list[str] = []
    for security_id in sorted(positions):
        position = positions[security_id]
        if isinstance(position, _PendingExit):
            continue
        weights[security_id] = position.weight
        if not position.sector_id:
            unknown_sector_ids.append(security_id)
    could_bind = sum(weights.values()) - spec.risk.max_sector_weight > sector_cap_tolerance
    sweeps = {**book.sweeps, **dict.fromkeys(left_book, EXIT_SWEEP_SESSIONS)}
    swept = {
        security_id: frames
        for security_id, frames in sweeps.items()
        if security_id not in positions
    }
    return HoldingBookStep(
        book=HoldingBook(
            positions,
            _next_reentry_cooldowns(rules, book, first_exit_orders),
            {security_id: frames - 1 for security_id, frames in swept.items() if frames > 1},
        ),
        weights=weights,
        changes=tuple(
            TargetChange(security_id, weights[security_id] if security_id in entered else 0.0)
            for security_id in sorted(entered | exit_reasons.keys() | swept.keys())
        ),
        exit_reasons=exit_reasons,
        entered=frozenset(entered),
        cooling=frozenset(book.reentry_cooldowns.keys() - positions.keys()),
        passed_over=passed_over,
        unknown_sector_ids=tuple(unknown_sector_ids) if could_bind else (),
    )


def _next_reentry_cooldowns(
    rules: ExitStep, book: HoldingBook, first_exit_orders: Sequence[str]
) -> dict[str, int]:
    """다음 프레임부터 진입을 막을 종목과 남은 프레임 수.

    프레임 x 에 청산 주문을 처음 낸 종목은 x+1 … x+N 동안 막힌다. 재발행은 다시 세지 않는다.
    """
    remaining = {
        security_id: frames - 1
        for security_id, frames in book.reentry_cooldowns.items()
        if frames > 1
    }
    if rules.reentry_cooldown_sessions is not None:
        remaining.update(dict.fromkeys(first_exit_orders, rules.reentry_cooldown_sessions))
    return remaining


def _traded_price(rules: ExitStep, observation: PortfolioObservation | None) -> float | None:
    """거래 판정: 이 프레임에 그 종목의 거래가 있었으면 그 근거가 된 값, 없었으면 `None`.

    체결 기준가 팩터를 설정했으면 그 값을, 아니면 가격 팩터 값을 본다. 가격 필드에는 거래정지일에도
    거래소 기준가(직전 종가)가 실릴 수 있어 가격 팩터만으로는 정지 종목을 거래된 것으로 본다. 체결
    확인 · 청산 주문의 유효성 · 진입 후보 자격이 모두 이 함수 하나를 읽는다.
    """
    if rules.execution_price_factor_id is None:
        return _price(observation, _price_factor_id(rules), "price_factor_id")
    return _price(observation, rules.execution_price_factor_id, "execution_price_factor_id")


def _price_factor_id(rules: ExitStep) -> str:
    if rules.price_factor_id is None:
        raise ValueError("exit rules require exit.price_factor_id")
    return rules.price_factor_id


def _exit_reason(
    rules: ExitStep,
    holding: _Holding,
    observation: PortfolioObservation | None,
    price: float | None,
) -> ExclusionReason | None:
    """보유 종목 하나의 청산 사유. 여러 규칙이 함께 걸리면 아래 판정 순서의 첫 사유 하나다.

    관측 행이 없는 종목은 유니버스 이탈이다. 가격이 관측되지 않으면 가격 규칙(손절 · 고점 대비 ·
    익절)은 판정하지 않는다.
    """
    if observation is None or not observation.universe_member:
        return ExclusionReason.NOT_IN_UNIVERSE
    if price is not None:
        if rules.stop_loss is not None and _fell_by(price, holding.entry_price, rules.stop_loss):
            return ExclusionReason.EXIT_STOP_LOSS
        if rules.trailing_stop is not None and _fell_by(
            price, holding.peak_price, rules.trailing_stop
        ):
            return ExclusionReason.EXIT_TRAILING_STOP
        if rules.take_profit is not None and _rose_by(
            price, holding.entry_price, rules.take_profit
        ):
            return ExclusionReason.EXIT_TAKE_PROFIT
    if rules.hold_factor_id is not None:
        if rules.hold_minimum is None:
            raise ValueError("exit.hold_factor_id requires exit.hold_minimum")
        value = _observed(observation, rules.hold_factor_id)
        if value is None or value < rules.hold_minimum:
            return ExclusionReason.EXIT_HOLD_CONDITION
    if (
        rules.max_holding_sessions is not None
        and holding.sessions_held >= rules.max_holding_sessions
    ):
        return ExclusionReason.EXIT_HOLDING_PERIOD
    return None


def _fell_by(price: float, reference: float, drop: float) -> bool:
    """`price / reference − 1 ≤ −drop` 를 10진으로 정확히 판정한다(`reference > 0`)."""
    exact = _WIDE_ENOUGH_FOR_TWO_FLOAT_REPRS
    floor = exact.multiply(_decimal(reference), exact.subtract(Decimal(1), _decimal(drop)))
    return _decimal(price) <= floor


def _rose_by(price: float, reference: float, gain: float) -> bool:
    """`price / reference − 1 ≥ gain` 를 10진으로 정확히 판정한다(`reference > 0`)."""
    exact = _WIDE_ENOUGH_FOR_TWO_FLOAT_REPRS
    ceiling = exact.multiply(_decimal(reference), exact.add(Decimal(1), _decimal(gain)))
    return _decimal(price) >= ceiling


def _decimal(value: float) -> Decimal:
    return Decimal(repr(value))


def _price(
    observation: PortfolioObservation | None, factor_id: str, field_name: str
) -> float | None:
    """가격으로 읽는 팩터의 관측 값. 관측되지 않았으면 `None`, 0 이하면 올린다."""
    value = _observed(observation, factor_id)
    if value is not None and value <= 0 and observation is not None:
        raise ExitPriceNotPositiveError(
            field_name=field_name,
            factor_id=factor_id,
            security_id=observation.security_id,
            as_of=observation.as_of,
            value=value,
        )
    return value


def _observed(observation: PortfolioObservation | None, factor_id: str) -> float | None:
    """기준일까지 공개된 팩터 값. 행 · 값이 없거나 공개 전이면 `None` 이다(look-ahead 금지)."""
    if observation is None:
        return None
    value = published_factor_value(observation, factor_id)
    if value is None:
        return None
    if not math.isfinite(value):
        raise ValueError(
            "exit rule factor value must be finite — "
            f"factor_id={factor_id!r} security_id={observation.security_id!r} "
            f"as_of={observation.as_of} value={value!r}"
        )
    return float(value)
