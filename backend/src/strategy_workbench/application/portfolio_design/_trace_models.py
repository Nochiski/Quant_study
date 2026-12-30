"""Commands and immutable projections for the scoped strategy trace API (WORKFLOW P5-01)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import ClassVar, TypeAlias

from strategy_workbench.domain.backtest.facade.environment import RunEnvironment
from strategy_workbench.domain.equity.facade.research_data import CellKind, SecurityRef
from strategy_workbench.domain.factor.facade.expression import MissingPolicy
from strategy_workbench.domain.factor.facade.trace import TraceValueStatus
from strategy_workbench.domain.portfolio.facade.construction import (
    CandidateDecision,
    ExclusionReason,
    PortfolioCandidateTrace,
    PortfolioFrameSummary,
    TargetPosition,
)
from strategy_workbench.domain.strategy.facade.provenance import (
    StrategyProvenance,
    StrategySource,
)
from strategy_workbench.domain.strategy.facade.specification import ParameterValue

from ._models import PortfolioStartingHolding

TraceComputedValue: TypeAlias = float | bool | None


@dataclass(frozen=True)
class StrategyTraceRequest:
    strategy_source: StrategySource
    # 비우면 종목별 추적 없이 기준일 요약(`summary`)만 받는다(lang2 P4-03).
    security_ids: tuple[str, ...]
    factor_id: str
    # None asks the compiler-owned rebalance schedule for its latest executable signal frame.
    as_of: date | None = None
    node_ids: tuple[str, ...] = ()
    include_raw: bool = False
    starting_holdings: tuple[PortfolioStartingHolding, ...] | None = None
    offset: int = 0
    limit: int = 200
    # preview 와 같은 optional 실행 설정(P2-01). `as_of` 범위 판정과 관측 조회가 이 값을 읽는다.
    environment: RunEnvironment | None = None
    parameter_values: Mapping[str, ParameterValue] = field(default_factory=dict)

    MAX_SECURITY_IDS: ClassVar[int] = 100
    MAX_NODE_IDS: ClassVar[int] = 100
    MAX_LIMIT: ClassVar[int] = 500
    MAX_SCAN_ROWS: ClassVar[int] = 10_000

    def __post_init__(self) -> None:
        if not self.factor_id.strip():
            raise ValueError("trace factor_id must not be blank")
        if len(self.security_ids) > self.MAX_SECURITY_IDS:
            raise ValueError(
                "trace security_ids count is out of range — "
                f"count={len(self.security_ids)} max={self.MAX_SECURITY_IDS}"
            )
        if any(not item.strip() for item in self.security_ids):
            raise ValueError("trace security_ids must not contain blank ids")
        if len(self.security_ids) != len(set(self.security_ids)):
            raise ValueError("trace security_ids must be unique")
        if len(self.node_ids) > self.MAX_NODE_IDS:
            raise ValueError(
                f"trace node_ids exceed cap — count={len(self.node_ids)} max={self.MAX_NODE_IDS}"
            )
        if any(not item.strip() for item in self.node_ids):
            raise ValueError("trace node_ids must not contain blank ids")
        if len(self.node_ids) != len(set(self.node_ids)):
            raise ValueError("trace node_ids must be unique")
        if self.offset < 0 or not 1 <= self.limit <= self.MAX_LIMIT:
            raise ValueError(
                "trace page is out of range — "
                f"offset={self.offset} limit={self.limit} max_limit={self.MAX_LIMIT}"
            )
        if self.offset + self.limit > self.MAX_SCAN_ROWS:
            raise ValueError(
                "trace page exceeds bounded scan window — "
                f"offset={self.offset} limit={self.limit} max={self.MAX_SCAN_ROWS}"
            )
        if self.starting_holdings is not None:
            ids = [item.security_id for item in self.starting_holdings]
            if len(ids) > self.MAX_SECURITY_IDS or len(ids) != len(set(ids)):
                raise ValueError(
                    "trace starting_holdings must be unique and within the security cap — "
                    f"count={len(ids)} max={self.MAX_SECURITY_IDS}"
                )


@dataclass(frozen=True)
class StrategyTraceInput:
    node_id: str
    value: TraceComputedValue


@dataclass(frozen=True)
class StrategyTraceRow:
    node_id: str
    operation: str
    as_of: date
    security_id: str
    value: TraceComputedValue
    status: TraceValueStatus
    inputs: tuple[StrategyTraceInput, ...]


@dataclass(frozen=True)
class StrategyTracePage:
    rows: tuple[StrategyTraceRow, ...]
    offset: int
    limit: int
    returned: int
    has_more: bool


@dataclass(frozen=True)
class RawStrategyTraceRow:
    as_of: date
    security_id: str
    field_id: str
    value: float | str | bool | None
    available_date: date
    kind: CellKind


@dataclass(frozen=True)
class StrategyTargetTrace:
    signal_as_of: date
    execution_on: date
    targets: tuple[TargetPosition, ...]
    candidates: tuple[CandidateDecision, ...]
    construction: tuple[PortfolioCandidateTrace, ...]


@dataclass(frozen=True)
class StrategyTraceSummaryTarget:
    """선정 종목 한 줄. 이름·티커는 실행 설정의 유니버스에서 찾고, 모르면 `security` 가 None."""

    position: TargetPosition
    security: SecurityRef | None


@dataclass(frozen=True)
class StrategyTraceSummary:
    """기준일 미리보기가 그리는 수와 그날의 선정(lang2 P4-03). 수는 컴파일러가 센 그대로다."""

    signal_as_of: date
    execution_on: date
    counts: PortfolioFrameSummary
    # N = 전략이 그 기준일에 고른 종목 전부, 순위 순
    targets: tuple[StrategyTraceSummaryTarget, ...]


@dataclass(frozen=True)
class StrategyFactorPreviewRow:
    security_id: str
    value: float
    security: SecurityRef | None


@dataclass(frozen=True)
class StrategyFactorPreview:
    valid_count: int
    missing_count: int
    missing: MissingPolicy
    top: tuple[StrategyFactorPreviewRow, ...]


@dataclass(frozen=True)
class StrategyTraceResponse:
    spec_hash: str
    snapshot_id: str
    registry_version: str
    plan_hash: str
    provenance: StrategyProvenance
    factor_id: str
    as_of: date
    trace: StrategyTracePage
    raw: tuple[RawStrategyTraceRow, ...]
    raw_truncated: bool
    target: StrategyTargetTrace | None
    factor_preview: StrategyFactorPreview
    # `target` 처럼 기준일이 리밸런스 신호일일 때만 있다.
    summary: StrategyTraceSummary | None = None
    warnings: tuple[str, ...] = ()
    factor_evaluation_version: str | None = None
    parameter_values: Mapping[str, ParameterValue] = field(
        default_factory=dict,
        metadata={
            "description": (
                "기본값을 포함한 해소 평가 값. spec_hash/provenance는 문서 의미, "
                "plan_hash는 계산 구조이며 파라미터 값 변경으로 바꾸지 않는다."
            )
        },
    )


class SecuritySeriesChange(StrEnum):
    """신호일에 이 종목의 보유가 어떻게 바뀌나. 체결은 그 프레임의 `execution_on` 이다."""

    ENTRY = "entry"
    EXIT = "exit"


@dataclass(frozen=True)
class SecuritySeriesRequest:
    """한 종목을 실행 기간 전체로 따라가는 조회(대표 종목으로 확인).

    `line_field_ids` 는 선으로 낼 필드다 — 그 필드의 수준을 따라가는 시계열 노드(지수이동평균 등)만
    선이 된다. 어느 필드가 차트 눈금에 맞는지는 호출자가 정한다.
    """

    strategy_source: StrategySource
    security_id: str
    line_field_ids: tuple[str, ...] = ()
    environment: RunEnvironment | None = None
    parameter_values: Mapping[str, ParameterValue] = field(default_factory=dict)

    MAX_LINES: ClassVar[int] = 6

    def __post_init__(self) -> None:
        if not self.security_id.strip():
            raise ValueError("series security_id must not be blank")


@dataclass(frozen=True)
class SecuritySeriesPoint:
    as_of: date
    value: float | None


@dataclass(frozen=True)
class SecuritySeriesLine:
    """한 노드의 날짜별 값. 값의 눈금은 `field_id` 의 눈금 그대로다.

    `signature` 는 노드 이름과 무관한 식의 모양이다(`LevelSeriesNode.signature`). 두 버전의 선이
    같은 식인지는 이 값으로 가린다 — 연산 · 기간이 같아도 시차(`lag`)나 입력 사슬이 다르면 다른
    선이다.
    """

    factor_id: str
    node_id: str
    operator: str
    window: int
    lag: int
    field_id: str
    signature: str
    points: tuple[SecuritySeriesPoint, ...]


@dataclass(frozen=True)
class SecuritySeriesDecision:
    """한 신호일의 실행 계획이 이 종목에 내린 판정.

    `held` 는 이 프레임의 목표에 이 종목이 있는가다(보유 유지 모드에서는 진입 대기 · 보유).
    `eligible` · `selected` · `rank` 는 그날 이 종목의 관측 행이 없으면 None 이다.
    """

    signal_as_of: date
    execution_on: date
    held: bool
    change: SecuritySeriesChange | None
    eligible: bool | None
    selected: bool | None
    rank: int | None
    exclusion_reasons: tuple[ExclusionReason, ...]


@dataclass(frozen=True)
class SecuritySeriesResponse:
    security: SecurityRef
    strategy: StrategyProvenance
    data_snapshot_id: str
    target_tape_hash: str
    parameter_values: Mapping[str, ParameterValue]
    # 선이 따라가는 필드와 그 필드의 날짜별 값(가격). 선이 없으면 None · 빈 튜플이다.
    price_field_id: str | None
    prices: tuple[SecuritySeriesPoint, ...]
    lines: tuple[SecuritySeriesLine, ...]
    decisions: tuple[SecuritySeriesDecision, ...]


@dataclass(frozen=True)
class SelectionFunnelRequest:
    """조건을 지날 때마다 남는 종목 수를 묻는다(선정 미리보기)."""

    strategy_source: StrategySource
    environment: RunEnvironment | None = None
    parameter_values: Mapping[str, ParameterValue] = field(default_factory=dict)

    # 단계별 평균을 낼 프레임 수와, 그중 조건별 통과 수를 읽을 프레임 수. 조건은 유니버스 전체의
    # 노드 값을 읽어 행이 많으므로 더 적게 뽑는다.
    FRAME_SAMPLE: ClassVar[int] = 60
    CONDITION_FRAME_SAMPLE: ClassVar[int] = 12
    MAX_CONDITION_ROWS: ClassVar[int] = 400_000


@dataclass(frozen=True)
class SelectionFunnelAverage:
    """표본 프레임에 걸친 하루 평균 종목 수. 칸의 뜻은 `SelectionFunnel` 과 같다."""

    universe: float
    filtered: float
    scored: float
    above_threshold: float
    selected: float


@dataclass(frozen=True)
class ConditionPassAverage:
    """거르기를 지난 종목 가운데 이 조건까지 차례로 모두 참인 종목의 하루 평균 수."""

    node_id: str
    passed: float


@dataclass(frozen=True)
class SelectionFunnelResponse:
    strategy: StrategyProvenance
    data_snapshot_id: str
    target_tape_hash: str
    frame_count: int
    sampled_frames: int
    stages: SelectionFunnelAverage | None
    # 청산 규칙 구역이 켜진 전략이면 `stages.selected` 는 그날 뽑은 수가 아니라 장부(진입 대기 +
    # 보유)의 종목 수다 — 앞 단계보다 클 수 있다.
    holds_positions: bool
    # 합성에 드는 팩터가 하나이고 그 출력이 조건들의 곱일 때만 싣는다. 아니면 None 이다.
    condition_factor_id: str | None
    condition_sampled_frames: int
    # 조건을 보기 전의 수: 조건을 읽은 같은 표본 프레임에서 거르기를 지난 종목의 하루 평균.
    # 단계 표와 표본이 달라(`sampled_frames` 대 `condition_sampled_frames`) 조건 표의 출발점을
    # 따로 싣는다.
    condition_base: float | None
    conditions: tuple[ConditionPassAverage, ...]
