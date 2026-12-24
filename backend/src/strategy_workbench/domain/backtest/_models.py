from __future__ import annotations

import math
from dataclasses import dataclass, field, fields
from datetime import date, datetime
from enum import StrEnum
from typing import Literal, get_args

from strategy_workbench.domain.analytics.facade.metrics import (
    DrawdownPoint,
    EquityCurvePoint,
    MetricDefinition,
    MetricScope,
    MetricValue,
    MonthlyReturnPoint,
    RollingMetricPoint,
)
from strategy_workbench.domain.factor.facade.expression import MissingPolicy
from strategy_workbench.domain.strategy.facade.constraints import (
    ApplicabilityCondition,
    AppliedStage,
    ContractUnit,
    FieldApplicability,
    ScalarConstraint,
)
from strategy_workbench.domain.strategy.facade.provenance import (
    StrategyProvenance,
    StrategySource,
)
from strategy_workbench.domain.strategy.facade.specification import ParameterValue, StrategySpec


class ExecutionCore(StrEnum):
    RUST = "rust"
    PYTHON = "python"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    CANCEL_REQUESTED = "cancel_requested"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    FAILED = "failed"

    @property
    def is_terminal(self) -> bool:
        """종결 여부의 정본. 취소 요청은 실행이 멈춘 상태가 아니다."""
        return self in (RunStatus.CANCELLED, RunStatus.COMPLETED, RunStatus.FAILED)


class WarningSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"


# 유니버스 식별자의 편집기 카탈로그 마커. 1.1 까지는 `DataStep.universe_id` 와 공유해서
# `domain/strategy` 가 갖고 있었지만, 1.2 에서 유니버스는 전략 문서가 아니라 실행 설정의
# 사실이므로 owner 가 여기로 왔다(P2-03).
CATALOG_UNIVERSE = {"catalog": "universe"}

# 결측 정책을 지정하지 않은 실행이 쓰는 값. 1.1 까지의 기본값(`drop`)을 그대로 이어받는다 —
# 바꾸면 같은 문서의 팩터 값이 조용히 달라진다.
#
# 1.2 문서에는 결측 정책이 없으므로(P2-03) 실행 설정과 팩터 sandbox 요청이 **같은 상수**를 읽어야
# 편집 화면의 실행 플랜(`plan_hash`)과 실제 실행이 갈리지 않는다. P2-02 는 sandbox 요청이
# `missing` 을 생략하면 문서의 `graph.missing_policy` 로 떨어지게 했지만, 1.2 에는 떨어질 문서
# 값이 없어 그 경로가 이 기본값으로 바뀌었다. P3-01 이 실행 설정의 `missing` 을 sandbox 요청에
# 실어 보내면 `None` 경로 자체가 사라진다.
DEFAULT_MISSING_POLICY = MissingPolicy.DROP


class Market(StrEnum):
    KRX = "KRX"


class DataFrequency(StrEnum):
    DAILY = "daily"


class ExecutionTiming(StrEnum):
    NEXT_OPEN = "next_open"


class SellTax(StrEnum):
    """매도 체결에 붙는 거래세 방식(spec D7).

    `krx_statutory` 는 시장·날짜별 법정 세율표(`_krx_tax.py`)를, `custom` 은 `sell_tax_bps` 하나를,
    `none` 은 세금 없음을 뜻한다.
    """

    KRX_STATUTORY = "krx_statutory"
    CUSTOM = "custom"
    NONE = "none"


class ParticipationBasis(StrEnum):
    """참여율을 곱할 기준 거래량(spec D7).

    `session_volume` 은 체결 세션의 거래량을, `adv20` 은 판단일까지 20세션 평균 거래대금을 판단일
    종가로 나눈 주식 수(`_participation.py`)를 뜻한다. 기본은 `adv20` 이다(#342 DOMAIN-V2-02) —
    `session_volume` 은 체결 시점에 모르는 그날 전체 거래량으로 시가 체결 수량을 정해 결과가 낙관
    쪽이라, 옛 실행 설정과 견주는 선택지로만 남기고 결과에 경고를 붙인다.
    """

    SESSION_VOLUME = "session_volume"
    ADV20 = "adv20"


class ImpactModel(StrEnum):
    """체결가에 얹는 시장충격 모델(spec D7).

    `fixed_bps` 는 체결가의 `slippage_bps` 를, `sqrt` 는 `impact_coefficient` × 일간 변동성 ×
    √(Q / ADV)(`_impact.py`, Q = 참여 한도 적용 후·여력 제한 전 주문 수량)를 뜻한다.
    `sqrt` 에서는 `slippage_bps` 를 쓰지 않는다.
    """

    FIXED_BPS = "fixed_bps"
    SQRT = "sqrt"


# 실행 설정 칸의 설명 키 네임스페이스(`run_environment.field.<칸>`). 스키마의 칸 키와 적용 조건 행이
# 같은 값을 쓴다 — 전략 필드(`strategy.field.*`)와 섞지 않고, 진단 코드(`run_environment.required`
# 등)와도 가른다(#357 C-P3-8).
RUN_ENVIRONMENT_KEY_NAMESPACE = "run_environment.field"

# 실행 설정 수치 필드의 범위·단위. 1.1 까지는 전략 제약 카탈로그의 `/execution/*` 행이
# SoT 였고 여기서 필드 이름으로 다시 걸어 썼지만, 1.2 가 `execution` 섹션을 지우면서 그 행들이
# 전략 문서 포인터를 잃었다. 그래서 owner 를 실행 설정이 있는 이 노드로 옮긴다(P2-03 결정 항목).
# 포인터는 실행 설정 문서 기준(`/fee_bps` …)이고, `__post_init__` 검증과 런타임 스키마의
# `minimum`/`maximum` 이 같은 행을 읽는다 — 수치를 두 곳에 적지 않는다.
#
# 범위 위반은 `__post_init__` 이 칸 이름을 실은 `InvalidRunFieldError` 로 거절한다(요청 검증 422
# `backtest.run.field_invalid`). 진단 코드(`code`)는 전략 문서 validator 의 것이라 행에 없다.
# bp 비용 칸 하나가 대금 전체(100%)를 넘으면 경제적으로 성립하지 않는다 — 참여율 상한 1.0과 같은
# 자연 단위 경계다. 더 좁은 임의 상한은 두지 않는다(#342 V2-04).
BPS_OF_NOTIONAL = 10_000.0

RUN_ENVIRONMENT_CONSTRAINTS: dict[str, ScalarConstraint] = {
    "participation_rate": ScalarConstraint(
        pointer="/participation_rate",
        stage=AppliedStage.EXECUTION,
        unit=ContractUnit.RATIO,
        display_unit="%",
        minimum=0.0,
        exclusive_minimum=True,
        maximum=1.0,
        example=0.1,
        message="참여율은 0보다 크고 1 이하여야 합니다.",
    ),
    "fee_bps": ScalarConstraint(
        pointer="/fee_bps",
        stage=AppliedStage.EXECUTION,
        unit=ContractUnit.BASIS_POINTS,
        display_unit="bp",
        minimum=0.0,
        maximum=BPS_OF_NOTIONAL,
        example=15.0,
        message="수수료는 0 이상 10000 이하(대금의 100% 이하)여야 합니다.",
    ),
    "slippage_bps": ScalarConstraint(
        pointer="/slippage_bps",
        stage=AppliedStage.EXECUTION,
        unit=ContractUnit.BASIS_POINTS,
        display_unit="bp",
        minimum=0.0,
        maximum=BPS_OF_NOTIONAL,
        example=10.0,
        message="슬리피지는 0 이상 10000 이하(대금의 100% 이하)여야 합니다.",
    ),
    # √ 충격의 계수 k(무차원). 기본값은 아래 필드 선언이 소유한다(`_impact.py` 머리말).
    # 상한은 문헌의 "1 안팎"을 넉넉히 덮고 오타 입력(100·1000)을 막는다.
    "impact_coefficient": ScalarConstraint(
        pointer="/impact_coefficient",
        stage=AppliedStage.EXECUTION,
        unit=ContractUnit.RATIO,
        minimum=0.0,
        maximum=10.0,
        example=1.0,
        message="가격 충격 계수는 0 이상 10 이하의 숫자여야 합니다.",
    ),
    # `sell_tax` 가 `custom` 일 때만 값이 있다(없으면 `None`). 범위 검사는 값이 있을 때만 한다.
    "sell_tax_bps": ScalarConstraint(
        pointer="/sell_tax_bps",
        stage=AppliedStage.EXECUTION,
        unit=ContractUnit.BASIS_POINTS,
        display_unit="bp",
        minimum=0.0,
        maximum=BPS_OF_NOTIONAL,
        example=20.0,
        message="매도 거래세는 0 이상 10000 이하(대금의 100% 이하)여야 합니다.",
    ),
}

# 모드에 따라 읽히는 실행 설정 칸(#352). 전략 문서의 `FIELD_APPLICABILITY` 와 같은 표기라 실행
# 설정 스키마가 `x-applicable-when` 으로 발행하고, 패널은 조건이 서지 않는 칸을 끄고 요청에 싣지
# 않으며 조건이 서는 칸은 비우지 못하게 한다. 모델은 세율 칸(`sell_tax_bps`) 행만 강제한다 — 조건이
# 설 때만 값이 있어야 한다(`__post_init__`). 다른 칸은 조건이 서지 않으면 읽히지 않을 뿐이다.
# 조건 문장은 따로 두지 않는다 — 패널은 칸을 끄기만 하므로 설명 키는 칸 자신의 것이다.
RUN_ENVIRONMENT_APPLICABILITY: dict[str, FieldApplicability] = {
    name: FieldApplicability(
        pointer=f"/{name}",
        conditions=(ApplicabilityCondition(f"/{mode_field}", equals=mode.value),),
        description_key=f"{RUN_ENVIRONMENT_KEY_NAMESPACE}.{name}",
    )
    for name, (mode_field, mode) in (
        ("slippage_bps", ("impact_model", ImpactModel.FIXED_BPS)),
        ("impact_coefficient", ("impact_model", ImpactModel.SQRT)),
        ("sell_tax_bps", ("sell_tax", SellTax.CUSTOM)),
    )
}

# canonical JSON 이 `15` 와 `15.0` 으로 갈리지 않게 float 으로 정규화할 필드. 제약 행과 같은
# 집합이므로 이름을 다시 적지 않는다.
NUMERIC_ENVIRONMENT_FIELDS: tuple[str, ...] = tuple(RUN_ENVIRONMENT_CONSTRAINTS)


class InvalidRunFieldError(ValueError):
    """실행 요청의 칸 하나가 규칙을 어겼다. `field` 는 그 칸의 이름이다(이슈 #260).

    `ValueError` 라 pydantic 이 요청 본문 검증 오류로 감싼다. 칸 이름을 예외에 실어 두면 inbound 가
    `loc` 이 객체까지만 가리키는 `__post_init__` 오류에서도 어느 칸인지 말할 수 있다.
    """

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


def _describe_bound(constraint: ScalarConstraint) -> str:
    """`0 < x <= 1` 모양의 기대 범위 문장(진단 메시지용)."""
    parts: list[str] = []
    if constraint.minimum is not None:
        parts.append(f"{constraint.minimum} {'<' if constraint.exclusive_minimum else '<='} x")
    if constraint.maximum is not None:
        parts.append(f"x {'<' if constraint.exclusive_maximum else '<='} {constraint.maximum}")
    return " and ".join(parts) if parts else "any finite number"


@dataclass(frozen=True, kw_only=True)
class RunEnvironment:
    """한 번의 실행이 놓인 환경 — 시장·빈도·기간·유니버스·체결·비용·결측 정책(spec D6).

    전략 문서가 아니라 실행이 소유하는 사실이다. 같은 전략을 다른 기간·유니버스·수수료로
    돌려도 `spec_hash` 는 그대로고 `environment_hash` 만 갈린다. 그래서 실행 설정을 바꿔도
    전략 revision 이 늘지 않는다.

    `Market`·`DataFrequency`·`ExecutionTiming` 은 `DataStep`·`ExecutionStep` 이 사라진 P2-03
    에서 이 모듈로 옮겨 왔다. `domain/strategy` 는 이 enum 을 더 이상 공개하지 않는다 —
    호환 재수출을 두면 `domain.strategy → domain.backtest` 화살표가 생겨 기존 반대 방향과
    순환이 된다. `MissingPolicy` 는 `domain.factor` 가 계속 소유한다.
    """

    market: Market = Market.KRX
    frequency: DataFrequency = DataFrequency.DAILY
    start: date
    end: date
    universe_id: str = field(metadata=CATALOG_UNIVERSE)
    timing: ExecutionTiming = ExecutionTiming.NEXT_OPEN
    participation_rate: float = 0.1
    participation_basis: ParticipationBasis = ParticipationBasis.ADV20
    fee_bps: float = 15.0
    slippage_bps: float = 10.0
    impact_model: ImpactModel = ImpactModel.FIXED_BPS
    impact_coefficient: float = 1.0
    sell_tax: SellTax = SellTax.KRX_STATUTORY
    sell_tax_bps: float | None = None
    missing: MissingPolicy = DEFAULT_MISSING_POLICY

    def __post_init__(self) -> None:
        # 수치는 float 으로 정규화한다. `fee_bps=15` 와 `fee_bps=15.0` 은 같은 실행 설정인데
        # canonical JSON 이 `15` 와 `15.0` 으로 갈려 `environment_hash` 가 달라진다.
        for name in NUMERIC_ENVIRONMENT_FIELDS:
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, float(value))
        if self.start > self.end:
            raise InvalidRunFieldError(
                "end",
                "run environment end must be on or after start — "
                f"start={self.start} end={self.end} universe_id={self.universe_id!r}",
            )
        if not self.universe_id.strip():
            raise InvalidRunFieldError(
                "universe_id",
                "run environment requires a universe id — "
                f"universe_id={self.universe_id!r} range={self.start}..{self.end}",
            )
        # 세율 칸은 적용 조건이 설 때만 읽힌다. 다른 방식에 값이 오면 무엇이 적용됐는지 매니페스트만
        # 보고 알 수 없으므로 받지 않는다.
        rate = RUN_ENVIRONMENT_APPLICABILITY["sell_tax_bps"]
        if rate.applies_to(self) != (self.sell_tax_bps is not None):
            raise InvalidRunFieldError(
                "sell_tax_bps",
                "sell_tax_bps is required exactly when "
                f"{' and '.join(condition.describe() for condition in rate.conditions)} — "
                f"sell_tax={self.sell_tax.value} sell_tax_bps={self.sell_tax_bps!r}",
            )
        for name, constraint in RUN_ENVIRONMENT_CONSTRAINTS.items():
            value = getattr(self, name)
            if value is not None and not constraint.satisfied_by(value):
                raise InvalidRunFieldError(
                    name,
                    "run environment value is out of range — "
                    f"field={name} value={value!r} expected={_describe_bound(constraint)} "
                    f"({constraint.message})",
                )


@dataclass(frozen=True)
class MetricWindow:
    scope: MetricScope
    start: date
    end: date
    label: str | None = None

    def __post_init__(self) -> None:
        if self.scope is MetricScope.FULL:
            raise ValueError("full scope is implicit and cannot be configured as a window")
        if self.start > self.end:
            raise ValueError("metric window start must be before or equal to end")


@dataclass(frozen=True, kw_only=True)
class BacktestRunOptions:
    """실행 옵션의 기본값·타입·검증. 요청과 편집기 계약이 같은 정의를 읽는다."""

    core: ExecutionCore = ExecutionCore.RUST
    initial_cash: float = 100_000_000.0
    benchmark_security_id: str | None = None
    annualization_days: int = 252

    def __post_init__(self) -> None:
        # NaN 은 `<= 0` 비교를 빠져나가고 inf 는 양수라, 유한성을 따로 보지 않으면 접수된 뒤
        # 엔진에서 `InvalidOperation` 으로 죽는다(#268 리뷰 P3-5).
        if not math.isfinite(self.initial_cash) or self.initial_cash <= 0:
            raise InvalidRunFieldError(
                "initial_cash",
                "initial_cash must be a finite positive number — "
                f"initial_cash={self.initial_cash!r}",
            )
        if self.annualization_days <= 0:
            raise InvalidRunFieldError(
                "annualization_days",
                "annualization_days must be positive — "
                f"annualization_days={self.annualization_days!r}",
            )


@dataclass(frozen=True)
class BacktestRunSpec(BacktestRunOptions):
    """A request names its strategy once: `strategy` (legacy inline spec) or `strategy_source`.

    `strategy` stays for existing HTTP and CLI callers; new callers use `strategy_source`
    so a run can name a saved revision (P1-09). The run service rejects a request carrying both
    or neither (one coded 422, `backtest.run.invalid`).
    After resolution the run spec stored in the manifest carries both: `strategy` is the exact
    spec that was executed and `strategy_source` says where it came from.
    """

    strategy: StrategySpec | None = None
    strategy_source: StrategySource | None = None
    # 실행 설정(1.2 부터 필수). 타입은 optional 로 남긴다 — 요청 본문에서 빠졌을 때
    # pydantic 의 타입 오류가 아니라 코드화된 진단(`backtest.run.environment_required`)으로
    # 거절해야 프론트가 번역할 코드를 얻는다. 해소는 `require_environment` 하나가 한다.
    environment: RunEnvironment | None = None
    metric_windows: tuple[MetricWindow, ...] = ()
    # 전략 파라미터 값(parameter_id → 값, 검증 랩 spec D4). 빠진 파라미터는 문서 기본값이다.
    # 접수가 `resolve_parameter_values` 로 선언된 파라미터 전부를 선언 타입 값으로 채워 실행 spec 에
    # 박으므로 실행 지문과 매니페스트는 해소된 값을 싣는다. 저장 리비전의 provenance·`spec_hash` 는
    # 그대로다.
    parameter_values: dict[str, ParameterValue] = field(default_factory=dict)
    # 인라인 초안이 속한 계열(편집 중인 전략의 `strategy_id`, 검증 랩 spec D2). 저장 리비전
    # 실행은 리비전의 전략이 계열이라 비워 둔다. 출처 정보라 `strategy_source` 처럼 실행 지문에
    # 넣지 않는다.
    lineage_strategy_id: str | None = None


@dataclass(frozen=True)
class ResolvedBacktestRunSpec(BacktestRunOptions):
    """접수 후 실행 입력. 전략·환경은 필수이며 요청 출처는 실행 값과 분리한다."""

    strategy: StrategySpec
    environment: RunEnvironment
    metric_windows: tuple[MetricWindow, ...] = ()
    parameter_values: dict[str, ParameterValue] = field(default_factory=dict)

    @classmethod
    def from_request(
        cls,
        request: BacktestRunSpec,
        *,
        strategy: StrategySpec,
        environment: RunEnvironment,
        parameter_values: dict[str, ParameterValue],
    ) -> ResolvedBacktestRunSpec:
        # 실행 칸의 owner는 이 타입이다. 새 요청 전용 칸이 실행에 자동 유입되지 않는다.
        values = {item.name: getattr(request, item.name) for item in fields(cls)}
        values.update(strategy=strategy, environment=environment, parameter_values=parameter_values)
        return cls(**values)

    def to_wire(
        self,
        *,
        strategy_source: StrategySource | None = None,
        lineage_strategy_id: str | None = None,
    ) -> BacktestRunSpec:
        """기존 manifest·연구 저장 계약 투영. 실행 중에는 이 요청 타입을 사용하지 않는다."""
        return BacktestRunSpec(
            **{item.name: getattr(self, item.name) for item in fields(self)},
            strategy_source=strategy_source,
            lineage_strategy_id=lineage_strategy_id,
        )


@dataclass(frozen=True)
class DataWarning:
    code: str
    message: str
    severity: WarningSeverity = WarningSeverity.WARNING


@dataclass(frozen=True)
class RunManifest:
    """What a finished run was made of.

    `strategy_hash` and `strategy_provenance.spec_hash` always carry the same value: one run
    executed one strategy.
    """

    run_id: str
    created_at: datetime
    completed_at: datetime
    engine_version: str
    run_fingerprint: str
    run_spec: BacktestRunSpec
    strategy_hash: str
    data_snapshot_id: str
    target_tape_hash: str
    metric_registry_version: str
    # 이 run 이 실제로 쓴 실행 설정과 그 hash. `strategy_hash` 와 별개 축이라, 같은 전략을
    # 다른 기간·비용으로 돌린 두 run 을 매니페스트만 보고 구분할 수 있다.
    environment: RunEnvironment
    environment_hash: str
    strategy_provenance: StrategyProvenance
    warnings: tuple[DataWarning, ...] = ()
    # v3는 평면 실행 값 사본 6개를 제거한 표현 판본이다. 실행 지문에는 넣지 않는다.
    schema_version: str = "backtest-run-v3"
    # 기록되지 않은 과거 실행은 미상(None)이다. 현재 판본을 소급 채우지 않는다.
    factor_evaluation_version: str | None = None

    def __post_init__(self) -> None:
        # The two fields have different producers — `strategy_hash` is the compiler's, carried on
        # the TargetTape, and `spec_hash` is the application's, recorded when the run request was
        # resolved. Nothing but this check keeps a manifest from naming two strategies for one run
        # if the spec handed to the two sides ever diverges (DEFECT-105).
        if self.strategy_hash != self.strategy_provenance.spec_hash:
            raise ValueError(
                "manifest records two strategies for one run — "
                f"run_id={self.run_id} target_tape.strategy_hash={self.strategy_hash} "
                f"provenance.spec_hash={self.strategy_provenance.spec_hash} "
                f"provenance.kind={self.strategy_provenance.kind.value} "
                f"strategy_id={self.strategy_provenance.strategy_id} "
                f"revision={self.strategy_provenance.revision}"
            )


@dataclass(frozen=True)
class RawSnapshot:
    session: date
    cash: float
    equity: float
    gross_exposure: float
    net_exposure: float


@dataclass(frozen=True)
class RawPosition:
    session: date
    security_id: str
    quantity: str
    average_price: float
    market_price: float
    market_value: float
    unrealized_pnl: float


@dataclass(frozen=True)
class RawOrder:
    order_id: str
    decision_id: str
    session: date
    security_id: str
    side: str
    quantity: str
    order_type: str
    time_in_force: str


@dataclass(frozen=True)
class RawOrderUpdate:
    """엔진 주문 상태 기록을 그대로 투영한다. 사유 코드는 견적 owner만 판정한다."""

    session: date
    order_id: str
    status: str
    detail: str | None = None
    reason_code: str | None = None
    cap_volume: int | None = None


@dataclass(frozen=True)
class RawFill:
    fill_id: str
    order_id: str
    session: date
    security_id: str
    side: str
    quantity: str
    price: float
    fee: float
    slippage_per_share: float
    # 체결 세션의 유동성 캡 기준 거래량 — 엔진이 참여 한도를 곱한 값이다(V4-04 2/2). 그 전에 쓴
    # `result.json`(`backtest-artifacts-v1`)에는 없어 None 으로 읽힌다.
    cap_volume: int | None = None
    # 구판 산출물은 체결별 세금을 싣지 않았으므로 None으로 구별한다.
    sell_tax: float | None = None
    # 상장폐지 정산(N-108). 시장에 낸 주문이 아니라 `order_id`에 맞는 주문이 없다. 이 칸이 없던 옛
    # 결과에는 정산 자체가 없었다.
    delisting: bool = False


class RunCostKind(StrEnum):
    """실행 결과 비용 기록의 어휘. 실행 어댑터가 엔진 비용 종류를 이 어휘로 옮기고 모르는 종류는
    실패시켜, 새 비용이 거래 분석 합계에서 조용히 0으로 사라지지 않게 한다."""

    SHORT_BORROW = "short_borrow"
    MARGIN_INTEREST = "margin_interest"
    SELL_TAX = "sell_tax"


# 포지션을 들고 있는 동안 쌓이는 비용(거래 분석의 `total_carry_cost`).
CARRY_COST_KINDS = frozenset({RunCostKind.SHORT_BORROW, RunCostKind.MARGIN_INTEREST})


@dataclass(frozen=True)
class RawCost:
    session: date
    # 저장 결과 읽기 계약은 문자열 그대로다(옛 결과 호환).
    # 새 결과는 어댑터가 `RunCostKind`로 만든다.
    kind: str
    security_id: str | None
    amount: float


@dataclass(frozen=True)
class RawTrade:
    security_id: str
    opened_on: date
    closed_on: date
    side: str
    quantity: str
    entry_price: float
    exit_price: float
    pnl: float
    fees: float
    slippage_cost: float


@dataclass(frozen=True)
class RawRounding:
    """라우터가 목표 금액 Δ(목표 − 현재 평가액)를 1주 단위 수량 × 판단 세션 종가로 내린 기록
    (V4-04 2/2). 부호가 있고, 1주 미만이라 주문이 나가지 않은 목표도 남는다.
    """

    session: date
    security_id: str
    target_notional: float
    rounded_notional: float


@dataclass(frozen=True)
class RawCorporateAction:
    """엔진이 보유에 실제로 적용한 분할·병합(`CORPORATE_ACTION_APPLIED`)을 그대로 옮긴 기록.

    엔진은 같은 세션의 어떤 체결보다 먼저 적용한다. 수량은 정수 문자열이고 `ratio` 는 구주 1주당
    신주 수(Decimal 문자열)다. 엔진은 `old × ratio` 를 1e-9 에서 반올림한 이론 수량을 0 쪽으로 내려
    `new_quantity` 로 두고, 버린 단주 `settled_quantity`(이론 수량 − 새 수량, 숏이면 음수)를 정산
    세션 시가로 `cash_paid` 만큼 현금 정산한다. 단주는 엔진 규칙(`scale_quantity`)으로 정한 값이라
    소비자가 비율로 다시 곱하지 않는다.
    """

    session: date
    security_id: str
    ratio: str
    old_quantity: str
    new_quantity: str
    settled_quantity: str
    cash_paid: float


@dataclass(frozen=True)
class RawArtifactBundle:
    snapshots: tuple[RawSnapshot, ...]
    positions: tuple[RawPosition, ...]
    orders: tuple[RawOrder, ...]
    fills: tuple[RawFill, ...]
    costs: tuple[RawCost, ...]
    trades: tuple[RawTrade, ...]
    # 목표 금액 → 수량 반올림 기록. v1 파일에는 없어 비어 읽힌다.
    roundings: tuple[RawRounding, ...] = ()
    # v2: 체결에 `cap_volume` 을, 번들에 `roundings` 를 싣는다. v1 파일도 같은 모델로 읽는다(빈 칸은
    # None·빈 튜플).
    schema_version: str = "backtest-artifacts-v2"
    # None은 과거 결과에 상태 기록 자체가 없음을 뜻한다. 새 결과의 빈 기록은 ()다.
    order_updates: tuple[RawOrderUpdate, ...] | None = None
    # 보유에 적용된 분할·병합. None은 과거 결과에 기록 자체가 없음을, 새 결과의 빈 기록은 ()다.
    corporate_actions: tuple[RawCorporateAction, ...] | None = None


@dataclass(frozen=True)
class BacktestSeries:
    equity: tuple[EquityCurvePoint, ...]
    drawdown: tuple[DrawdownPoint, ...]
    monthly_returns: tuple[MonthlyReturnPoint, ...]
    rolling_sharpe: tuple[RollingMetricPoint, ...]
    # 롤링 샤프 창의 수익률 개수(#303). 기본값 None 은 이 칸이 없던 옛 `result.json` 을 410 없이
    # 읽게 한다 — 그 run 이 쓰지 않은 창 길이를 지어내 채우지 않는다. 새 결과는 늘 값을 싣는다.
    rolling_sharpe_window_sessions: int | None = None


@dataclass(frozen=True)
class BacktestRunResult:
    manifest: RunManifest
    metric_definitions: tuple[MetricDefinition, ...]
    metrics: tuple[MetricValue, ...]
    series: BacktestSeries
    artifacts: RawArtifactBundle


# run 진행 단계 어휘의 단일 정본(도메인 리뷰 B DR-B-03). 실행 유스케이스만 단계를 정하고, 실행기는
# 자기 작업 안의 비율과 설명만 보고한다 — engine 구간 동안 단계는 `engine` 하나다. 프론트가 단계를
# 번역하면 이 어휘가 키 목록이다(#336 V1-07). run 기록은 상태가 바뀔 때만 단계를 저장해 저장된 값도
# 이 어휘 안이고, 저장소는 읽을 때 거르지 않는다 — 값의 이름을 바꾸거나 지우면 옛 기록(특히 종결
# `completed`·`cancelled`·`failed`)이 OpenAPI enum 밖 값을 싣는다.
RunStage = Literal[
    "queued",
    "tape",
    "data",
    "engine",
    "artifact",
    "cancellation",
    "completed",
    "cancelled",
    "failed",
]


@dataclass(frozen=True)
class RunProgressEvent:
    sequence: int
    run_id: str
    status: RunStatus
    progress: float
    stage: RunStage
    message: str
    occurred_at: datetime


# run 실패 코드 어휘의 단일 정본. 앞 넷은 시작 요청 422 의 diagnostic 코드와 같은 문자열이고,
# `equity_wiped_out` 은 전략이 자본을 다 잃어 엔진이 멈춘 실행, `internal` 은 분류되지 않은 내부
# 오류, `interrupted` 는 서버가 다시 시작돼 끝나지 못한 run 이다(검증 랩 spec D3).
# `data_not_ready` 는 데이터 원천이 백테스트 데이터를 낼 준비가 안 된 실행이다(원장 표·카탈로그 뷰가
# 없거나 낡음, 조치는 서버 사유 문장, #369). `no_positions` 는 tape 가 한 번도 종목을 고르지 않은
# 실행(기간 안 리밸런싱일이 없거나 선정이 빔, #360), `benchmark_unknown` 은 데이터 원천이 모르는
# 벤치마크 id 다(#361). `worker_exited` 는 run 을 돌리던 worker 프로세스가 결과 없이 끝난
# 실행(부팅 실패·비정상 종료), `worker_mismatch` 는 worker 가 서버와 다른 데이터·규칙·코드 판본을
# 읽은 실행이다(run-worker spec D5·D6). 프론트는 이 어휘를 `backtest.run.error.<code>` 로 번역한다.
# 시작 422 의 `backtest.error.*` 와 키를 나누는 까닭은 같은 코드라도 시작 거절은 실행 전에 고칠
# 것을, run 실패는 실행 중에 난 일을 말하기 때문이다(`frontend/docs/development/api-state.md`).
RunFailureCode = Literal[
    "portfolio.strategy.invalid",
    "portfolio.data.unavailable",
    "portfolio.raw_observation.invalid",
    "backtest.run.invalid",
    "backtest.run.equity_wiped_out",
    "backtest.run.data_not_ready",
    "backtest.run.no_positions",
    "backtest.run.benchmark_unknown",
    "backtest.run.internal",
    "backtest.run.interrupted",
    "backtest.run.worker_exited",
    "backtest.run.worker_mismatch",
]
RUN_FAILURE_CODES: frozenset[str] = frozenset(get_args(RunFailureCode))

# 실행 접수 거절 코드 어휘의 단일 정본. 시작 요청 422·404·409 detail 과 실험 attempt·창 선택의
# `error_code` 가 같은 문자열이고, 프론트는 `backtest.error.<code>` 로 번역한다. 어떤 오류가 어느
# 코드인지는 실행 유스케이스의 `rejection_code` 가 정한다. 값은 지우거나 이름을 바꾸지 않는다 —
# 저장된 attempt·창 선택이 그 값을 싣고 있어 읽을 때 검증에 걸려 실험 조회가 500 이 된다. 바꿔야
# 하면 그 PR 이 읽기 쪽 호환(옛 값을 새 값으로 옮기기)을 둔다.
AdmissionRejectionCode = Literal[
    "backtest.run.environment_required",
    "backtest.run.parameter_invalid",
    "backtest.run.invalid",
    "backtest.strategy.not_found",
    "backtest.strategy.stale",
    "backtest.strategy.requires_upgrade",
    "portfolio.strategy.invalid",
]


@dataclass(frozen=True)
class BacktestRunState:
    run_id: str
    status: RunStatus
    progress: float
    stage: RunStage
    message: str
    created_at: datetime
    updated_at: datetime
    error: str | None = None
    # 실패의 기계 판독 분류(`failed`, 그리고 실패와 취소가 겹쳐 `cancelled` 로 끝난 run 에도 사유
    # 보존을 위해 실린다). 시작 요청이 데이터를 읽지 않게 되면서(#158) 데이터 의존 실패가 422
    # 코드 대신 이 필드로 온다 — 어휘 SoT 는 `RunFailureCode`.
    error_code: RunFailureCode | None = None
    # 산출물의 위치(서버 경로)는 싣지 않는다 — run 상태는 그대로 API 응답이고, 산출물은 저장소가
    # run_id 로 찾는다(#277).
    artifact_sha256: str | None = None
    # 처음 `running` 이 된 시각. 접수 대기를 뺀 계산 시간(끝난 시각 − 시작)의 기준이다(로드맵
    # M6 시간 추정). 시작 전에 끝났거나 이 칸이 생기기 전(연구 DB v6 이전)에 돈 run 은 없다.
    started_at: datetime | None = None


@dataclass(frozen=True)
class BacktestCancelResult(BacktestRunState):
    """취소 요청 뒤의 run 상태. 요청자는 빠졌지만 다른 소유자(실험)가 써서 run 이 계속 돌면
    `kept_by_owners` 가 참이다 — 화면은 이 칸으로 "실험이 쓰는 실행" 을 알린다(#382)."""

    kept_by_owners: bool = False


@dataclass(frozen=True)
class BacktestStartResponse:
    run: BacktestRunState
