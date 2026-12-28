"""전략 문서의 청산 규칙 구역(`exit`) — 읽기 · 해시 · 합성 제외 · 검증 · 설명.

구역을 적지 않은 문서는 구역이 없던 때와 같은 payload 를 낸다. 리터럴 golden(`spec_hash` ·
실행 지문 · tape 해시)은 기존 테스트가 그대로 고정하고, 여기서는 구역을 적었을 때의 모양을 본다.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest

from strategy_workbench.domain.factor.facade.expression import FactorGraph, FieldNode
from strategy_workbench.domain.strategy.facade.document import (
    authoring_document,
    hydrate_strategy_document,
)
from strategy_workbench.domain.strategy.facade.explanation import explain_strategy
from strategy_workbench.domain.strategy.facade.specification import (
    ExitStep,
    FactorDirection,
    FactorSignal,
    PortfolioSide,
    PortfolioStep,
    RebalanceFrequency,
    RiskStep,
    SelectionMethod,
    StrategyIdentity,
    StrategySpec,
    WeightingMethod,
    canonical_strategy_payload,
    composite_factors,
    exit_rules_enabled,
    strategy_semantic_hash,
    strategy_spec_hash,
)
from strategy_workbench.domain.strategy.facade.validation import (
    ValidationSeverity,
    exit_price_issue,
    validate_strategy,
)

DRAFT = StrategyIdentity("draft", 0)


def _factor(factor_id: str) -> FactorSignal:
    return FactorSignal(
        factor_id=factor_id,
        label=f"{factor_id} 이름",
        direction=FactorDirection.HIGH,
        graph=FactorGraph(
            nodes=(FieldNode(node_id="source", field_id=f"f.{factor_id}", kind="field"),),
            output_node_id="source",
        ),
    )


def _spec(exit_step: ExitStep, *factor_ids: str) -> StrategySpec:
    """보유 유지 모드가 받는 설정(매 세션 · 롱 전용 · 균등 · 상위 N)의 문서."""
    return StrategySpec(
        identity=DRAFT,
        title="청산 규칙",
        factors=tuple(_factor(name) for name in factor_ids or ("alpha", "mark", "open", "keep")),
        portfolio=PortfolioStep(
            rebalance=RebalanceFrequency.EVERY_N_SESSIONS, rebalance_every_n_sessions=1
        ),
        exit=exit_step,
    )


FULL = ExitStep(
    price_factor_id="mark",
    execution_price_factor_id="open",
    stop_loss=0.08,
    take_profit=0.2,
    trailing_stop=0.1,
    max_holding_sessions=20,
    hold_factor_id="keep",
    hold_minimum=1.0,
    reentry_cooldown_sessions=5,
)


def _errors(spec: StrategySpec) -> set[tuple[str, str]]:
    return {
        (issue.code, issue.path)
        for issue in validate_strategy(spec).issues
        if issue.severity is ValidationSeverity.ERROR
    }


def test_a_document_without_the_section_serialises_as_it_did_before_the_section_existed() -> None:
    spec = _spec(ExitStep())

    assert "exit" not in canonical_strategy_payload(spec)
    assert "exit" not in json.loads(authoring_document(spec))
    assert not exit_rules_enabled(spec)


def test_only_written_cells_enter_the_payload_so_new_cells_never_move_old_hashes() -> None:
    spec = _spec(ExitStep(price_factor_id="mark", stop_loss=0.08))

    assert canonical_strategy_payload(spec)["exit"] == {
        "price_factor_id": "mark",
        "stop_loss": 0.08,
    }
    assert strategy_spec_hash(spec) != strategy_spec_hash(_spec(ExitStep()))


def test_the_section_round_trips_through_the_authoring_document() -> None:
    spec = _spec(FULL)
    document: dict[str, Any] = json.loads(authoring_document(spec))

    assert document["exit"]["max_holding_sessions"] == 20
    hydrated = hydrate_strategy_document(document, identity=DRAFT)
    assert hydrated.ok and hydrated.spec == spec


def test_an_unknown_cell_in_the_section_is_a_structural_error_with_a_suggestion() -> None:
    document = json.loads(authoring_document(_spec(FULL)))
    document["exit"]["stop_lose"] = 0.1

    hydrated = hydrate_strategy_document(document, identity=DRAFT)

    assert [(issue.code, issue.pointer) for issue in hydrated.issues] == [
        ("structure.unknown_key", "/exit/stop_lose")
    ]
    assert "`stop_loss`" in hydrated.issues[0].message


def test_semantic_hash_follows_rule_values_but_not_the_names_of_referenced_factors() -> None:
    spec = _spec(FULL)
    renamed = replace(
        spec,
        factors=tuple(
            replace(factor, factor_id=f"renamed_{factor.factor_id}") for factor in spec.factors
        ),
        exit=replace(
            FULL,
            price_factor_id="renamed_mark",
            execution_price_factor_id="renamed_open",
            hold_factor_id="renamed_keep",
        ),
    )

    assert strategy_semantic_hash(renamed) == strategy_semantic_hash(spec)
    assert strategy_semantic_hash(_spec(replace(FULL, stop_loss=0.09))) != strategy_semantic_hash(
        spec
    )
    swapped = _spec(replace(FULL, price_factor_id="open", execution_price_factor_id="mark"))
    assert strategy_semantic_hash(swapped) != strategy_semantic_hash(spec), (
        "참조가 다른 팩터를 가리키면 다른 전략이다"
    )


def test_referenced_factors_leave_the_composite_score_only_while_the_section_is_active() -> None:
    assert [factor.factor_id for factor in composite_factors(_spec(FULL))] == ["alpha"]
    inactive = _spec(ExitStep(price_factor_id="mark"))
    assert [factor.factor_id for factor in composite_factors(inactive)] == [
        "alpha",
        "mark",
        "open",
        "keep",
    ], "규칙이 없으면 참조 칸은 읽히지 않아 그 팩터는 알파로 남는다(문서는 검증 error 다)"


def test_a_supported_document_is_valid_and_tells_which_factors_left_the_composite() -> None:
    validation = validate_strategy(_spec(FULL))

    assert validation.valid
    excluded = [
        (issue.path, issue.message)
        for issue in validation.issues
        if issue.code == "strategy.exit.factor_excluded"
    ]
    assert [path for path, _ in excluded] == [
        "exit.price_factor_id",
        "exit.execution_price_factor_id",
        "exit.hold_factor_id",
    ]
    assert excluded[0][1].endswith("팩터='mark 이름'")


@pytest.mark.parametrize(
    ("exit_step", "expected"),
    [
        pytest.param(
            ExitStep(stop_loss=0.08),
            ("strategy.exit.price_factor_required", "exit.price_factor_id"),
            id="가격 팩터 없음",
        ),
        pytest.param(
            replace(FULL, price_factor_id="absent"),
            ("strategy.exit.factor_missing", "exit.price_factor_id"),
            id="가격 팩터가 문서에 없음",
        ),
        pytest.param(
            replace(FULL, execution_price_factor_id="absent"),
            ("strategy.exit.factor_missing", "exit.execution_price_factor_id"),
            id="체결 기준가 팩터가 문서에 없음",
        ),
        pytest.param(
            replace(FULL, hold_factor_id="absent"),
            ("strategy.exit.factor_missing", "exit.hold_factor_id"),
            id="유지 조건 팩터가 문서에 없음",
        ),
        pytest.param(
            replace(FULL, hold_minimum=None),
            ("strategy.exit.hold_condition", "exit.hold_minimum"),
            id="유지 조건 팩터만 있음",
        ),
        pytest.param(
            replace(FULL, hold_factor_id=None),
            ("strategy.exit.hold_condition", "exit.hold_factor_id"),
            id="유지 조건 기준값만 있음",
        ),
        pytest.param(
            replace(FULL, stop_loss=1.0),
            ("strategy.exit.stop_loss", "exit.stop_loss"),
            id="손절 폭 1 이상",
        ),
        pytest.param(
            replace(FULL, take_profit=0.0),
            ("strategy.exit.take_profit", "exit.take_profit"),
            id="익절 폭 0 이하",
        ),
        pytest.param(
            replace(FULL, trailing_stop=1.0),
            ("strategy.exit.trailing_stop", "exit.trailing_stop"),
            id="고점 대비 폭 1 이상",
        ),
        pytest.param(
            replace(FULL, max_holding_sessions=0),
            ("strategy.exit.max_holding_sessions", "exit.max_holding_sessions"),
            id="보유 세션 0 이하",
        ),
        pytest.param(
            replace(FULL, reentry_cooldown_sessions=0),
            ("strategy.exit.reentry_cooldown_sessions", "exit.reentry_cooldown_sessions"),
            id="재진입 대기 0 이하",
        ),
        pytest.param(
            replace(FULL, hold_minimum=float("nan")),
            ("strategy.number.non_finite", "exit.hold_minimum"),
            id="유지 조건 기준값이 유한하지 않음",
        ),
    ],
)
def test_section_errors(exit_step: ExitStep, expected: tuple[str, str]) -> None:
    assert expected in _errors(_spec(exit_step))


@pytest.mark.parametrize(
    ("portfolio", "risk", "path"),
    [
        pytest.param(
            {"side": PortfolioSide.LONG_SHORT}, {"net_exposure": 0.0}, "portfolio.side", id="롱숏"
        ),
        pytest.param(
            {"weighting": WeightingMethod.RANK}, {}, "portfolio.weighting", id="균등 외 비중"
        ),
        pytest.param(
            {"selection_method": SelectionMethod.PERCENTILE},
            {},
            "portfolio.selection_method",
            id="분위수 선정",
        ),
        pytest.param(
            {"rebalance": RebalanceFrequency.MONTHLY}, {}, "portfolio.rebalance", id="월 리밸런싱"
        ),
        pytest.param(
            {"rebalance_every_n_sessions": 2},
            {},
            "portfolio.rebalance_every_n_sessions",
            id="매 세션이 아님",
        ),
        pytest.param(
            {"turnover_buffer_count": 1}, {}, "portfolio.turnover_buffer_count", id="회전율 버퍼"
        ),
        pytest.param(
            {"minimum_trade_weight": 0.01},
            {},
            "portfolio.minimum_trade_weight",
            id="최소 거래 비중",
        ),
        pytest.param({}, {"sector_neutral": True}, "risk.sector_neutral", id="섹터 중립"),
    ],
)
def test_settings_the_holding_mode_cannot_honour_are_errors(
    portfolio: dict[str, Any], risk: dict[str, Any], path: str
) -> None:
    spec = _spec(FULL)
    unsupported = replace(
        spec, portfolio=replace(spec.portfolio, **portfolio), risk=replace(RiskStep(), **risk)
    )

    assert _errors(unsupported) >= {("strategy.exit.unsupported_mode", path)}
    assert not any(
        code.startswith("strategy.exit.")
        for code, _ in _errors(replace(unsupported, exit=ExitStep()))
    ), "같은 설정도 구역이 없으면 청산 구역의 오류가 아니다"


def test_the_unsupported_setting_diagnostic_says_what_to_change_the_cell_to() -> None:
    spec = _spec(FULL)
    monthly = replace(spec, portfolio=replace(spec.portfolio, rebalance=RebalanceFrequency.MONTHLY))

    (message,) = [
        issue.message
        for issue in validate_strategy(monthly).issues
        if (issue.code, issue.path) == ("strategy.exit.unsupported_mode", "portfolio.rebalance")
    ]
    assert message == (
        "청산 규칙은 이 설정과 함께 쓸 수 없습니다. 이 칸을 every_n_sessions 로 바꾸세요: "
        "actual='monthly' required='every_n_sessions'"
    )


def test_no_alpha_is_left_when_every_factor_is_read_by_the_section() -> None:
    spec = _spec(ExitStep(price_factor_id="mark", stop_loss=0.08), "mark")

    assert ("strategy.signal.no_alpha_factor", "factors") in _errors(spec)


def test_no_alpha_reported_by_the_tie_breaker_rule_also_names_the_exit_factors() -> None:
    spec = _spec(ExitStep(price_factor_id="mark", stop_loss=0.08), "mark", "keep")
    tied = replace(spec, portfolio=replace(spec.portfolio, tie_breaker_factor_id="keep"))

    (message,) = [
        issue.message
        for issue in validate_strategy(tied).issues
        if issue.code == "strategy.signal.no_alpha_factor"
    ]
    assert message.startswith("보조·역가중 팩터와 청산 규칙이 읽는 팩터를 빼고 나면")
    assert "tie_breaker_factor_id='keep' exit_factors=['mark']" in message


def test_cells_that_only_modify_rules_are_unread_settings_without_any_rule() -> None:
    spec = _spec(
        ExitStep(
            price_factor_id="mark", execution_price_factor_id="open", reentry_cooldown_sessions=5
        )
    )

    assert not exit_rules_enabled(spec), "재진입 대기는 수식어라 혼자서는 구역을 켜지 않는다"
    assert _errors(spec) == {
        ("strategy.exit.inactive_setting", "exit.price_factor_id"),
        ("strategy.exit.inactive_setting", "exit.execution_price_factor_id"),
        ("strategy.exit.inactive_setting", "exit.reentry_cooldown_sessions"),
    }
    assert _errors(_spec(ExitStep(hold_minimum=1.0))) == {
        ("strategy.exit.hold_condition", "exit.hold_factor_id")
    }


def test_explanation_adds_the_exit_step_only_when_the_section_is_active() -> None:
    assert [step.stage for step in explain_strategy(_spec(ExitStep())).steps] == [
        "signal",
        "portfolio",
        "risk",
    ]
    step = explain_strategy(_spec(FULL)).steps[-1]

    assert step.stage == "exit"
    assert step.details == (
        "가격 팩터: mark 이름 (종가 뒤 관측 값으로 판정, 다음 세션 체결)",
        "진입 기준가: 체결 세션의 open 이름 값",
        "거래 판정: open 이름 값이 있는 세션을 거래가 있던 세션으로 봄",
        "손절: 진입 기준가 대비 -8% 이하",
        "고점 대비 하락: 진입 뒤 최고값 대비 -10% 이하",
        "익절: 진입 기준가 대비 +20% 이상",
        "유지 조건: keep 이름 값이 1.0 미만이거나 없으면 청산",
        "보유 기간: 체결 세션부터 20세션",
        "재진입 대기: 청산 주문을 낸 종목은 5세션 동안 다시 사지 않음",
    )
    unrounded = _spec(ExitStep(price_factor_id="mark", stop_loss=0.0825))
    assert explain_strategy(unrounded).steps[-1].details[-1] == (
        "손절: 진입 기준가 대비 -8.25% 이하"
    ), "문서에 적은 값이 반올림 없이 보인다"
    without_execution_factor = _spec(ExitStep(price_factor_id="mark", stop_loss=0.08))
    assert explain_strategy(without_execution_factor).steps[-1].details[1:3] == (
        "진입 기준가: 진입 신호 세션의 가격 팩터 값",
        "거래 판정: 가격 팩터 값이 있는 세션을 거래가 있던 세션으로 봄",
    )


def test_rules_without_an_execution_price_factor_warn_that_a_halt_can_pass_as_a_fill() -> None:
    def recommended(exit_step: ExitStep) -> list[tuple[str, ValidationSeverity]]:
        return [
            (issue.path, issue.severity)
            for issue in validate_strategy(_spec(exit_step)).issues
            if issue.code == "strategy.exit.execution_price_factor_recommended"
        ]

    assert recommended(ExitStep(price_factor_id="mark", stop_loss=0.08)) == [
        ("exit.execution_price_factor_id", ValidationSeverity.WARNING)
    ]
    assert recommended(FULL) == [], "체결 기준가 팩터를 적은 문서"
    assert recommended(ExitStep()) == [], "구역이 꺼진 문서"
    assert recommended(ExitStep(stop_loss=0.08)) == [], "가격 팩터가 없으면 그 error 하나만 낸다"


def test_the_price_diagnostic_points_at_the_cell_that_named_the_factor() -> None:
    issue = exit_price_issue("execution_price_factor_id", "security_id='a' value=-1.0")

    assert (issue.code, issue.path) == (
        "strategy.exit.price_not_positive",
        "exit.execution_price_factor_id",
    )
    assert issue.message.endswith("security_id='a' value=-1.0")
