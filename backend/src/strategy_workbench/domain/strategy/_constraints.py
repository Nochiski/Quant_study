"""Strategy scalar constraint catalog: the single owner of per-field bounds and contract metadata.

WORKFLOW P1-04. The semantic validator (`_validation.py`) consumes these declarations to emit
scalar issues, and the runtime schema/contract API (P1-05) reads the same declarations to expose
range, unit, stage and description metadata. Defaults are not repeated here: they live on the
dataclass fields and are read through `dataclasses.fields`.

Cross-field and graph rules (exposure relations, required companion fields, parameter bounds,
factor graph validity) stay in the validator and are listed in `SEMANTIC_ONLY_CODES` so a test can
prove every validation code has exactly one owner.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import get_type_hints

from ._models import AppliedStage, StrategySpec


class ContractUnit(StrEnum):
    RATIO = "ratio"
    COUNT = "count"
    SESSIONS = "sessions"
    BASIS_POINTS = "bps"
    # Compared against a referenced dataset field, so the unit is that field's unit.
    FIELD = "field"


@dataclass(frozen=True)
class ScalarConstraint:
    """Bounds and contract metadata for one numeric authoring field.

    `pointer` is the JSON Pointer inside the authoring document (identity-free canonical shape).
    `code` is the validation issue code the validator emits when the bound is violated. 전략
    문서 행만 갖는다 — 실행 설정 행(`RUN_ENVIRONMENT_CONSTRAINTS`)은 `RunEnvironment` 가 칸
    이름을 실은 예외로 거절하고 진단 코드를 내지 않는다(#357 C-P3-8).
    """

    pointer: str
    stage: AppliedStage
    unit: ContractUnit
    message: str
    code: str = ""
    minimum: float | None = None
    maximum: float | None = None
    exclusive_minimum: bool = False
    exclusive_maximum: bool = False
    display_unit: str | None = None
    example: float | int | None = None
    description_key: str = ""

    @property
    def path(self) -> str:
        """Dotted path used by `StrategyValidation.issues[].path` (wire compatibility)."""
        return self.pointer.strip("/").replace("/", ".")

    def satisfied_by(self, value: float | int) -> bool:
        if isinstance(value, float) and not math.isfinite(value):
            return False  # NaN and infinities satisfy no contract, even a one-sided bound.
        if self.minimum is not None:
            if self.exclusive_minimum and not value > self.minimum:
                return False
            if not self.exclusive_minimum and not value >= self.minimum:
                return False
        if self.maximum is not None:
            if self.exclusive_maximum and not value < self.maximum:
                return False
            if not self.exclusive_maximum and not value <= self.maximum:
                return False
        return True


@dataclass(frozen=True)
class ApplicabilityCondition:
    """When a field is read by the pipeline: another field `equals` a value, or is `not_null`.

    The condition is data so the runtime schema can publish it (`x-applicable-when`) and the
    validator can evaluate it from the same row; neither restates the rule.
    """

    pointer: str
    equals: str | None = None
    not_null: bool = False

    def __post_init__(self) -> None:
        if (self.equals is None) == (not self.not_null):
            raise ValueError(
                "applicability condition must be exactly one of equals/not_null — "
                f"pointer={self.pointer!r} equals={self.equals!r} not_null={self.not_null}"
            )
        if self.equals is not None and not isinstance(self.equals, str):
            # 프론트는 `x-applicable-when.equals`를 JSON 값 그대로 비교한다. 문자열(enum 값)만
            # 허용해야 Python 쪽 `str(value)` 비교와 어긋나지 않는다.
            raise TypeError(
                "applicability `equals` must be the enum's string value — "
                f"pointer={self.pointer!r} equals={self.equals!r}"
            )

    @property
    def path(self) -> str:
        return self.pointer.strip("/").replace("/", ".")

    def describe(self) -> str:
        return f"{self.path} = {self.equals}" if self.equals is not None else f"{self.path} 설정"

    def holds_for(self, document: object) -> bool:
        value = resolve_scalar(document, self.pointer)
        if self.not_null:
            return value is not None
        return value is not None and str(getattr(value, "value", value)) == self.equals


@dataclass(frozen=True)
class FieldApplicability:
    """A flat field that the pipeline reads only in one mode (spec D4).

    Writing it in another mode is not an error — the flat 1.1 shape keeps defaults for every
    field — but the value has no effect, so compile reports a warning when the document sets it
    explicitly.
    """

    pointer: str
    # 모두 성립해야 읽힌다(AND). 예: short_selection_count는 long_short이면서 top_n일 때만.
    conditions: tuple[ApplicabilityCondition, ...]
    description_key: str
    # 이미 blocking error 규칙이 같은 관계를 소유하는 행: 스키마에는 조건을 노출하되 validator는
    # 그 error 하나만 낸다(같은 사실을 warning으로 두 번 보고하지 않는다).
    owned_by_error: str | None = None

    @property
    def path(self) -> str:
        return self.pointer.strip("/").replace("/", ".")

    def __post_init__(self) -> None:
        if not self.conditions:
            raise ValueError(f"field applicability needs a condition — pointer={self.pointer!r}")

    def applies_to(self, document: object) -> bool:
        return all(condition.holds_for(document) for condition in self.conditions)


FIELD_APPLICABILITY: tuple[FieldApplicability, ...] = (
    FieldApplicability(
        "/portfolio/tie_breaker_direction",
        (ApplicabilityCondition("/portfolio/tie_breaker_factor_id", not_null=True),),
        "strategy.contract.applicable.tie_breaker_direction",
    ),
    # `_compiler.py::_selection_counts`: top_n이면 selection_count(+long_short이면
    # short_selection_count),
    # percentile이면 selection_percentile로 양쪽 count를 계산한다.
    FieldApplicability(
        "/portfolio/selection_count",
        (ApplicabilityCondition("/portfolio/selection_method", equals="top_n"),),
        "strategy.contract.applicable.selection_count",
    ),
    FieldApplicability(
        "/portfolio/short_selection_count",
        (
            ApplicabilityCondition("/portfolio/side", equals="long_short"),
            ApplicabilityCondition("/portfolio/selection_method", equals="top_n"),
        ),
        "strategy.contract.applicable.short_selection_count",
    ),
    FieldApplicability(
        "/portfolio/selection_percentile",
        (ApplicabilityCondition("/portfolio/selection_method", equals="percentile"),),
        "strategy.contract.applicable.selection_percentile",
    ),
    FieldApplicability(
        "/portfolio/rebalance_every_n_sessions",
        (ApplicabilityCondition("/portfolio/rebalance", equals="every_n_sessions"),),
        "strategy.contract.applicable.rebalance_every_n_sessions",
    ),
    FieldApplicability(
        "/portfolio/minimum_liquidity",
        (ApplicabilityCondition("/portfolio/liquidity_field_id", not_null=True),),
        "strategy.contract.applicable.minimum_liquidity",
        owned_by_error="strategy.portfolio.liquidity_field",
    ),
    FieldApplicability(
        "/risk/sector_neutral",
        (ApplicabilityCondition("/portfolio/side", equals="long_short"),),
        "strategy.contract.applicable.sector_neutral",
        owned_by_error="strategy.risk.sector_neutral_side",
    ),
    FieldApplicability(
        "/risk/risk_field_id",
        (ApplicabilityCondition("/portfolio/weighting", equals="risk"),),
        "strategy.contract.applicable.risk_field_id",
    ),
    # 적용 조건 warning 전용 행이다. `risk_field_id` 와의 배타는 별개 validator error
    # (`strategy.risk.risk_source_conflict`)가 소유하므로 `owned_by_error` 를 붙이지 않는다 —
    # 붙이면 `weighting: equal` 에 남겨 둔 `risk_factor_id` 가 아무 경고 없이 무시된다(spec D3 S6).
    FieldApplicability(
        "/risk/risk_factor_id",
        (ApplicabilityCondition("/portfolio/weighting", equals="risk"),),
        "strategy.contract.applicable.risk_factor_id",
    ),
    FieldApplicability(
        "/signal/regime_minimum",
        (ApplicabilityCondition("/signal/regime_field_id", not_null=True),),
        "strategy.contract.applicable.regime_minimum",
        owned_by_error="strategy.signal.regime_field",
    ),
    FieldApplicability(
        "/exit/hold_minimum",
        (ApplicabilityCondition("/exit/hold_factor_id", not_null=True),),
        "strategy.contract.applicable.hold_minimum",
        owned_by_error="strategy.exit.hold_condition",
    ),
)


STRATEGY_SCALAR_CONSTRAINTS: tuple[ScalarConstraint, ...] = (
    ScalarConstraint(
        pointer="/portfolio/selection_count",
        code="strategy.portfolio.selection_count",
        stage=AppliedStage.PORTFOLIO,
        unit=ContractUnit.COUNT,
        minimum=1,
        example=20,
        description_key="strategy.contract.portfolio.selection_count",
        message="선택 종목 수는 1 이상이어야 합니다.",
    ),
    ScalarConstraint(
        pointer="/portfolio/short_selection_count",
        code="strategy.portfolio.short_selection_count",
        stage=AppliedStage.PORTFOLIO,
        unit=ContractUnit.COUNT,
        minimum=1,
        example=20,
        description_key="strategy.contract.portfolio.short_selection_count",
        message="숏 선택 종목 수는 1 이상이어야 합니다.",
    ),
    ScalarConstraint(
        pointer="/portfolio/selection_percentile",
        code="strategy.portfolio.selection_percentile",
        stage=AppliedStage.PORTFOLIO,
        unit=ContractUnit.RATIO,
        display_unit="%",
        minimum=0.0,
        exclusive_minimum=True,
        maximum=0.5,
        example=0.1,
        description_key="strategy.contract.portfolio.selection_percentile",
        message="선택 분위수는 0보다 크고 0.5 이하여야 합니다.",
    ),
    ScalarConstraint(
        pointer="/portfolio/rebalance_every_n_sessions",
        code="strategy.portfolio.rebalance_every_n_sessions",
        stage=AppliedStage.PORTFOLIO,
        unit=ContractUnit.SESSIONS,
        minimum=1,
        example=21,
        description_key="strategy.contract.portfolio.rebalance_every_n_sessions",
        message="리밸런싱 세션 간격은 1 이상이어야 합니다.",
    ),
    ScalarConstraint(
        pointer="/portfolio/turnover_buffer_count",
        code="strategy.portfolio.turnover_buffer_count",
        stage=AppliedStage.PORTFOLIO,
        unit=ContractUnit.COUNT,
        minimum=0,
        example=0,
        description_key="strategy.contract.portfolio.turnover_buffer_count",
        message="회전율 버퍼는 음수일 수 없습니다.",
    ),
    ScalarConstraint(
        pointer="/portfolio/minimum_trade_weight",
        code="strategy.portfolio.minimum_trade_weight",
        stage=AppliedStage.PORTFOLIO,
        unit=ContractUnit.RATIO,
        display_unit="%",
        minimum=0.0,
        maximum=1.0,
        example=0.0,
        description_key="strategy.contract.portfolio.minimum_trade_weight",
        message="최소 거래 비중은 0 이상 1 이하여야 합니다.",
    ),
    ScalarConstraint(
        pointer="/portfolio/minimum_liquidity",
        code="strategy.portfolio.minimum_liquidity",
        # Applied while filtering candidates (eligibility), in the liquidity field's unit.
        stage=AppliedStage.ELIGIBILITY,
        unit=ContractUnit.FIELD,
        minimum=0.0,
        description_key="strategy.contract.portfolio.minimum_liquidity",
        message="최소 유동성은 음수일 수 없습니다.",
    ),
    ScalarConstraint(
        pointer="/risk/gross_exposure",
        code="strategy.risk.gross_exposure",
        stage=AppliedStage.RISK,
        unit=ContractUnit.RATIO,
        display_unit="%",
        minimum=0.0,
        exclusive_minimum=True,
        example=1.0,
        description_key="strategy.contract.risk.gross_exposure",
        message="총 익스포저는 0보다 커야 합니다.",
    ),
    ScalarConstraint(
        pointer="/risk/max_name_weight",
        code="strategy.risk.max_name_weight",
        stage=AppliedStage.RISK,
        unit=ContractUnit.RATIO,
        display_unit="%",
        minimum=0.0,
        exclusive_minimum=True,
        maximum=1.0,
        example=0.05,
        description_key="strategy.contract.risk.max_name_weight",
        message="종목 한도는 0보다 크고 1 이하여야 합니다.",
    ),
    ScalarConstraint(
        pointer="/risk/max_sector_weight",
        code="strategy.risk.max_sector_weight",
        stage=AppliedStage.RISK,
        unit=ContractUnit.RATIO,
        display_unit="%",
        minimum=0.0,
        exclusive_minimum=True,
        maximum=1.0,
        example=0.25,
        description_key="strategy.contract.risk.max_sector_weight",
        message="섹터 한도는 0보다 크고 1 이하여야 합니다.",
    ),
    ScalarConstraint(
        pointer="/exit/stop_loss",
        code="strategy.exit.stop_loss",
        stage=AppliedStage.PORTFOLIO,
        unit=ContractUnit.RATIO,
        display_unit="%",
        minimum=0.0,
        exclusive_minimum=True,
        maximum=1.0,
        exclusive_maximum=True,
        example=0.08,
        description_key="strategy.contract.exit.stop_loss",
        message="손절 폭은 0보다 크고 1보다 작아야 합니다(8%는 0.08).",
    ),
    ScalarConstraint(
        pointer="/exit/take_profit",
        code="strategy.exit.take_profit",
        stage=AppliedStage.PORTFOLIO,
        unit=ContractUnit.RATIO,
        display_unit="%",
        minimum=0.0,
        exclusive_minimum=True,
        example=0.2,
        description_key="strategy.contract.exit.take_profit",
        message="익절 폭은 0보다 커야 합니다(20%는 0.2).",
    ),
    ScalarConstraint(
        pointer="/exit/trailing_stop",
        code="strategy.exit.trailing_stop",
        stage=AppliedStage.PORTFOLIO,
        unit=ContractUnit.RATIO,
        display_unit="%",
        minimum=0.0,
        exclusive_minimum=True,
        maximum=1.0,
        exclusive_maximum=True,
        example=0.1,
        description_key="strategy.contract.exit.trailing_stop",
        message="고점 대비 하락 폭은 0보다 크고 1보다 작아야 합니다(10%는 0.1).",
    ),
    ScalarConstraint(
        pointer="/exit/max_holding_sessions",
        code="strategy.exit.max_holding_sessions",
        stage=AppliedStage.PORTFOLIO,
        unit=ContractUnit.SESSIONS,
        minimum=1,
        example=20,
        description_key="strategy.contract.exit.max_holding_sessions",
        message="보유 세션 상한은 1 이상이어야 합니다.",
    ),
    ScalarConstraint(
        pointer="/exit/reentry_cooldown_sessions",
        code="strategy.exit.reentry_cooldown_sessions",
        stage=AppliedStage.PORTFOLIO,
        unit=ContractUnit.SESSIONS,
        minimum=1,
        example=5,
        description_key="strategy.contract.exit.reentry_cooldown_sessions",
        message="재진입 대기 세션 수는 1 이상이어야 합니다.",
    ),
)

# Validation codes that are cross-field, graph or parameter rules: owned by the validator only.
SEMANTIC_ONLY_CODES: frozenset[str] = frozenset(
    {
        "strategy.schema_version.unsupported",
        "strategy.field.inapplicable",
        "strategy.title.empty",
        "strategy.factor.required",
        "strategy.eligibility.rule_value",
        "strategy.factor.duplicate",
        # 팩터 출력이 종목별 숫자 점수가 아니다(P2-07). 실행 경계의 방어 검사
        # (`application/portfolio_design` `_reject_non_numeric_factor_outputs`)도 같은 코드를 낸다 —
        # 한 사실에 코드 하나다.
        "strategy.factor.output_type",
        # 연결된 어댑터가 연산에 필요한 필드 타입을 주지 않는다(P2-07, capability 진단).
        "strategy.operator.unsupported",
        # 그래프 밖 필드 참조가 연결된 데이터에 없거나 숫자 필드가 아니다(P2-07).
        "strategy.field.missing",
        "strategy.field.value_type",
        # 원주가 필드가 과거 세션을 읽는 연산자에 흘러든다(BACKLOG-018, warning).
        "strategy.field.unadjusted_price",
        # 문서가 승격 예약 접두사(`PROMOTION_NODE_PREFIX`)로 시작하는 node_id 를 쓴다
        # (리뷰 #232 DEFECT-232-01).
        "strategy.factor.reserved_node_id",
        "strategy.portfolio.liquidity_field",
        "strategy.risk.net_exposure",
        "strategy.risk.long_only_exposure",
        "strategy.risk.risk_field",
        "strategy.risk.risk_source_conflict",
        "strategy.portfolio.tie_breaker_factor_missing",
        "strategy.portfolio.tie_breaker_factor_excluded",
        "strategy.risk.risk_factor_missing",
        "strategy.risk.risk_factor_excluded",
        "strategy.risk.sector_neutral_side",
        "strategy.signal.regime_field",
        "strategy.exit.price_factor_required",
        "strategy.exit.execution_price_factor_recommended",
        "strategy.exit.factor_missing",
        "strategy.exit.factor_excluded",
        "strategy.exit.hold_condition",
        "strategy.exit.unsupported_mode",
        "strategy.exit.inactive_setting",
        # 실행 설정의 결측 처리가 빈 팩터 값을 채운다. 실행 설정을 봐야 알므로 파이프라인을
        # 준비하는 쪽(`application/portfolio_design`)이 낸다 — 문장은 `exit_missing_policy_issue`
        # 가 소유한다.
        "strategy.exit.missing_policy_fills",
        # 가격 팩터 값이 0 이하다. 팩터 값을 봐야 알므로 tape 컴파일을 돌린 쪽
        # (`application/portfolio_design`)이 낸다 — 문장은 `exit_price_issue` 가 소유한다.
        "strategy.exit.price_not_positive",
        "strategy.signal.no_alpha_factor",
        # 정규화 없이 단위가 다른 알파 팩터를 더한다(P2-07, warning).
        "strategy.signal.unit_mismatch",
        "strategy.parameter.duplicate",
        "strategy.parameter.bounds",
        "strategy.parameter.default",
        "strategy.parameter.step",
        "strategy.parameter.choice",
        "strategy.number.non_finite",
    }
)


# Codes for FactorGraph expression issues. Two producers share them: the strategy validator
# (aliasing `domain.factor` graph issues) and the portfolio pipeline, which rejects a graph it
# cannot evaluate yet. They are listed apart from SEMANTIC_ONLY_CODES because they are not
# "owned by the validator only" — the registry, not a call site, is what owns them.
EXPRESSION_CODES: frozenset[str] = frozenset(
    {
        # `domain.factor`의 `FACTOR_GRAPH_CODES`를 그대로 옮긴 것. 두 집합이 어긋나면 그래프
        # 진단이 전략 문서에 도착하지 못하므로 테스트가 대응을 고정한다(P1-05).
        "strategy.expression.branch_type",
        "strategy.expression.branch_unit",
        "strategy.expression.cycle",
        "strategy.expression.duplicate_node",
        "strategy.expression.empty",
        "strategy.expression.field_missing",
        "strategy.expression.group_field_missing",
        "strategy.expression.group_field_type",
        "strategy.expression.input_missing",
        "strategy.expression.input_type",
        "strategy.expression.insufficient_history",
        "strategy.expression.lag_periods",
        "strategy.expression.operand_type",
        "strategy.expression.output_missing",
        "strategy.expression.parameter_missing",
        "strategy.expression.predicate_type",
        "strategy.expression.time_series_window",
        "strategy.expression.unit_mismatch",
        "strategy.expression.winsor_bounds",
        # 전략·포트폴리오 쪽에서만 나는 표현식 진단.
        "strategy.expression.parameter_type",
        "strategy.expression.calculation_non_finite",
    }
)

_FACTOR_GRAPH_PREFIX = "factor.graph."
_EXPRESSION_PREFIX = "strategy.expression."


def expression_code(factor_code: str) -> str:
    """`domain.factor` 그래프 진단 코드를 전략 문서 네임스페이스로 옮긴다(P1-05).

    전략 문서를 읽는 소비자에게 `factor.*`는 없는 네임스페이스다 — 코드 → 마커 매핑도 422 번역도
    `strategy.*`만 안다. 전환을 손으로 적은 표 대신 접두사 치환 하나로 두어, 그래프 코드가 늘어도
    alias가 빠지지 않게 한다. 결과가 `EXPRESSION_CODES`에 없으면 `semantic_issue`가 거절한다.
    """
    if not factor_code.startswith(_FACTOR_GRAPH_PREFIX):
        raise ValueError(
            "only factor graph codes can be aliased into the strategy namespace — "
            f"code={factor_code!r} expected_prefix={_FACTOR_GRAPH_PREFIX!r}"
        )
    return _EXPRESSION_PREFIX + factor_code[len(_FACTOR_GRAPH_PREFIX) :]


def field_applicability_index() -> Mapping[str, FieldApplicability]:
    return {row.pointer: row for row in FIELD_APPLICABILITY}


def scalar_constraint_index() -> Mapping[str, ScalarConstraint]:
    return {constraint.pointer: constraint for constraint in STRATEGY_SCALAR_CONSTRAINTS}


def field_default(pointer: str) -> object:
    """Dataclass default for an authoring pointer, read from the model (never restated here)."""
    segments = pointer.strip("/").split("/")
    current: type = StrategySpec
    for segment in segments[:-1]:
        hints = get_type_hints(current)
        current = hints[segment]
    for field in dataclasses.fields(current):
        if field.name == segments[-1]:
            if field.default is not dataclasses.MISSING:
                return field.default
            if field.default_factory is not dataclasses.MISSING:
                return field.default_factory()
            # A required field has no default: never publish None as if it were one.
            raise KeyError(f"required field has no default — pointer={pointer!r}")
    raise KeyError(f"unknown authoring pointer — pointer={pointer!r}")


def resolve_scalar(document: object, pointer: str) -> object:
    """포인터를 속성으로 따라가 값을 읽는다. 전략 문서(`StrategySpec`)와 실행 설정
    (`RunEnvironment`)처럼 포인터 모양의 dataclass 값이면 문서 종류를 가리지 않는다(#352)."""
    current: object = document
    for segment in pointer.strip("/").split("/"):
        current = getattr(current, segment)
    return current
