from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from strategy_workbench.domain.factor.facade.expression import product_condition_node_ids

from ._canonical import factor_node_fingerprint
from ._models import (
    SignalNormalization,
    StrategySpec,
    composite_factors,
    exit_rules_enabled,
    inverse_risk_factor_id,
)

# 결합 전 정규화를 문장으로 옮기는 결합자. 진단 메시지와 같은 규칙으로 backend 가 한글 문장을
# 완성해 내보낸다(`docs/development/error-messages.md`). 로케일별 문구는 frontend i18n 이 따로
# 갖는다.
_NORMALIZATION_SUMMARY: dict[SignalNormalization, str] = {
    SignalNormalization.NONE: "원시값 그대로 방향·가중치 가중합으로",
    SignalNormalization.RANK: "횡단면 순위로 맞춘 뒤 방향·가중치 가중합으로",
    SignalNormalization.ZSCORE: "횡단면 표준화 뒤 방향·가중치 가중합으로",
}


@dataclass(frozen=True)
class StrategyExplanationStep:
    stage: str
    summary: str
    details: tuple[str, ...]


@dataclass(frozen=True)
class FactorCondition:
    """팩터의 조건 하나. `node_id` 는 판정 노드이고 `fingerprint` 는 그 식의 구조 지문이다."""

    node_id: str
    fingerprint: str


@dataclass(frozen=True)
class FactorConditions:
    """팩터 출력이 조건들의 곱일 때 그 조건들. 그 모양이 아니면 `conditions` 가 비어 있다."""

    factor_id: str
    conditions: tuple[FactorCondition, ...]


@dataclass(frozen=True)
class StrategyExplanation:
    steps: tuple[StrategyExplanationStep, ...]
    # 팩터 선언 순서. 화면이 조건 목록을 보이고 두 버전의 조건 차이를 지문으로 가린다.
    factor_conditions: tuple[FactorConditions, ...] = ()


def _percent(fraction: float) -> str:
    """문서에 적은 비율을 반올림 없이 퍼센트로 적는다(`0.0825` → `8.25%`)."""
    return f"{(Decimal(repr(fraction)) * 100).normalize():f}%"


def _exit_steps(spec: StrategySpec) -> tuple[StrategyExplanationStep, ...]:
    """청산 규칙 구역이 활성일 때만 한 단계를 더한다 — 비활성 문서의 설명은 그대로다."""
    if not exit_rules_enabled(spec):
        return ()
    step = spec.exit
    labels = {factor.factor_id: factor.label for factor in spec.factors}

    def name(factor_id: str | None) -> str:
        return "미지정" if factor_id is None else labels.get(factor_id, factor_id)

    details = [
        f"가격 팩터: {name(step.price_factor_id)} (종가 뒤 관측 값으로 판정, 다음 세션 체결)",
    ]
    if step.execution_price_factor_id is None:
        details += [
            "진입 기준가: 진입 신호 세션의 가격 팩터 값",
            "거래 판정: 가격 팩터 값이 있는 세션을 거래가 있던 세션으로 봄",
        ]
    else:
        execution = name(step.execution_price_factor_id)
        details += [
            f"진입 기준가: 체결 세션의 {execution} 값",
            f"거래 판정: {execution} 값이 있는 세션을 거래가 있던 세션으로 봄",
        ]
    if step.stop_loss is not None:
        details.append(f"손절: 진입 기준가 대비 -{_percent(step.stop_loss)} 이하")
    if step.trailing_stop is not None:
        details.append(f"고점 대비 하락: 진입 뒤 최고값 대비 -{_percent(step.trailing_stop)} 이하")
    if step.take_profit is not None:
        details.append(f"익절: 진입 기준가 대비 +{_percent(step.take_profit)} 이상")
    if step.hold_factor_id is not None:
        details.append(
            f"유지 조건: {name(step.hold_factor_id)} 값이 {step.hold_minimum} 미만이거나 "
            "없으면 청산"
        )
    if step.max_holding_sessions is not None:
        details.append(f"보유 기간: 체결 세션부터 {step.max_holding_sessions}세션")
    if step.reentry_cooldown_sessions is not None:
        details.append(
            f"재진입 대기: 청산 주문을 낸 종목은 {step.reentry_cooldown_sessions}세션 동안 "
            "다시 사지 않음"
        )
    return (
        StrategyExplanationStep(
            "exit",
            "청산 규칙에 걸릴 때까지 보유하고 빈 자리만 새 종목으로 채움",
            tuple(details),
        ),
    )


def explain_strategy(spec: StrategySpec) -> StrategyExplanation:
    """전략 문서가 말하는 단계만 설명한다.

    `data`·`execution` 단계는 1.2 에서 문서를 떠나 실행 설정(`RunEnvironment`)이 소유하므로
    여기서 설명하지 않는다 — 전략 설명이 실행 설정을 문장으로 복제하면 같은 사실의 owner 가
    둘이 된다(P2-03).
    """
    # 합성에 들어가는 팩터만 센다. 리스크 역가중 팩터는 합성에서 빠지므로(spec D3 S6) 세면
    # 설명이 실제 계산보다 팩터를 하나 더 결합한다고 말한다.
    factor_names = tuple(factor.label for factor in composite_factors(spec))
    risk_factor_id = inverse_risk_factor_id(spec)
    risk_factor_details = tuple(
        f"리스크 역가중 팩터: {factor.label} (원시값의 역수로 비중)"
        for factor in spec.factors
        if factor.factor_id == risk_factor_id
    )
    return StrategyExplanation(
        steps=(
            StrategyExplanationStep(
                "signal",
                f"팩터 {len(factor_names)}개를 "
                f"{_NORMALIZATION_SUMMARY[spec.signal.normalization]} 결합",
                factor_names,
            ),
            StrategyExplanationStep(
                "portfolio",
                f"{spec.portfolio.side} · {spec.portfolio.selection_count}종목 · "
                f"{spec.portfolio.rebalance}",
                (
                    f"선택 방식: {spec.portfolio.selection_method}",
                    *(
                        (
                            f"동점 해소: {spec.portfolio.tie_breaker_factor_id} · "
                            f"{spec.portfolio.tie_breaker_direction.value} "
                            "(주 점수가 같을 때만, 결측은 뒤, 최종 동점은 기존 종목 ID 순서)",
                        )
                        if spec.portfolio.tie_breaker_factor_id is not None
                        else ()
                    ),
                    f"가중 방식: {spec.portfolio.weighting}",
                    f"최소 거래 비중: {spec.portfolio.minimum_trade_weight:.2%}",
                ),
            ),
            StrategyExplanationStep(
                "risk",
                f"gross {spec.risk.gross_exposure:.2f} / net {spec.risk.net_exposure:.2f}",
                (
                    f"종목당 최대 {spec.risk.max_name_weight:.1%}",
                    f"섹터당 최대 {spec.risk.max_sector_weight:.1%}",
                    f"섹터 중립: {spec.risk.sector_neutral}",
                    *risk_factor_details,
                ),
            ),
            *_exit_steps(spec),
        ),
        factor_conditions=tuple(
            FactorConditions(
                factor.factor_id,
                tuple(
                    FactorCondition(node_id, factor_node_fingerprint(factor.graph, node_id))
                    for node_id in product_condition_node_ids(factor.graph)
                ),
            )
            for factor in spec.factors
        ),
    )
