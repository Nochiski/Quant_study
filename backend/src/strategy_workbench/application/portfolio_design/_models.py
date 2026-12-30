from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from math import isfinite
from typing import TypeVar

from strategy_workbench.domain.backtest.facade.environment import RunEnvironment
from strategy_workbench.domain.factor.facade.trace import TraceSelection
from strategy_workbench.domain.portfolio.facade.construction import (
    PortfolioTraceSelection,
    TargetTape,
)
from strategy_workbench.domain.strategy.facade.specification import ParameterValue, StrategySpec

_T = TypeVar("_T")


@dataclass(frozen=True)
class EngineRequirementSummary:
    schedule: str
    actions: tuple[str, ...]
    events: tuple[str, ...]
    features: tuple[str, ...]


@dataclass(frozen=True)
class EngineCapabilityIssue:
    category: str
    name: str
    support: str
    reason: str | None


@dataclass(frozen=True)
class EngineCompatibility:
    compatible: bool
    requirements: EngineRequirementSummary
    issues: tuple[EngineCapabilityIssue, ...]


@dataclass(frozen=True)
class PortfolioPreviewRequest:
    spec: StrategySpec
    # 없으면 1.1 문서에서 브리지로 만든다(P2-01). 주어지면 문서의 `data`·`execution` 보다
    # 우선한다. 우선순위 판정은 `resolve_environment` 하나가 소유한다.
    environment: RunEnvironment | None = None
    # 저장 문서 의미는 바꾸지 않고 평가에 쓸 값만 덮어쓴다. 생략하면 문서 기본값이다.
    parameter_values: Mapping[str, ParameterValue] = field(default_factory=dict)


@dataclass(frozen=True)
class PortfolioStartingHolding:
    security_id: str
    weight: float

    def __post_init__(self) -> None:
        if not self.security_id.strip() or not isfinite(self.weight):
            raise ValueError(
                "starting holding requires a security id and finite weight — "
                f"security_id={self.security_id!r} weight={self.weight!r}"
            )


@dataclass(frozen=True)
class PortfolioPipelineOptions:
    """Optional projections/inputs for the truthful pipeline, never a second calculator.

    `starting_holdings is None` preserves the observation adapter's opening book. An explicit
    tuple, including an empty one, replaces it and treats every omitted security as zero.
    """

    trace_factor_id: str | None = None
    trace_selection: TraceSelection | None = None
    construction_trace_selection: PortfolioTraceSelection | None = None
    starting_holdings: tuple[PortfolioStartingHolding, ...] | None = None
    require_engine_compatible: bool = False
    # 문서 기본값 대신 쓸 파라미터 값(spec D4). 해소·허용 판정은 `resolve_parameter_values` 가 한다.
    parameter_values: Mapping[str, ParameterValue] = field(default_factory=dict)
    # 팩터 id → 그 팩터를 평가하며 함께 남길 노드 값의 범위. 기준일 추적(`trace_*`)과 달리 날짜를
    # 하나로 좁히지 않아, 한 종목의 노드 값을 기간 전체로 읽는 데 쓴다.
    series_selections: Mapping[str, TraceSelection] = field(default_factory=dict)
    # 값이 있으면 기간 계열의 날짜를 신호일 가운데 고르게 뽑은 이 수만큼으로 좁힌다(종목 전체를
    # 읽는 계열의 행 수를 묶는다). 뽑는 규칙은 `evenly_spaced` 다.
    series_signal_sample: int | None = None

    def __post_init__(self) -> None:
        if (self.trace_factor_id is None) != (self.trace_selection is None):
            raise ValueError("trace factor id and selection must be supplied together")
        if self.trace_factor_id is not None and self.trace_factor_id in self.series_selections:
            raise ValueError(
                "a factor cannot be traced for one date and for the whole range at once — "
                f"factor_id={self.trace_factor_id!r}"
            )
        if self.starting_holdings is not None:
            ids = [item.security_id for item in self.starting_holdings]
            if len(ids) != len(set(ids)):
                raise ValueError(f"starting holdings require unique security ids — ids={ids!r}")


@dataclass(frozen=True)
class PortfolioPreview:
    """The tape a run will consume, plus the caveats the observation source reported.

    `warnings` are the raw observation adapter's own messages, passed through verbatim. They ride
    into `RunManifest.warnings` so a caveat visible in the preview cannot disappear from the run
    that used the same data.
    """

    tape: TargetTape
    engine: EngineCompatibility
    warnings: tuple[str, ...] = ()
    parameter_values: Mapping[str, ParameterValue] = field(
        default_factory=dict,
        metadata={
            "description": (
                "문서 기본값을 포함해 해소한 평가 파라미터. "
                "tape.strategy_hash는 저장 문서 의미이고 "
                "값별 계산 출력은 tape_hash로 구분한다."
            )
        },
    )


def evenly_spaced(items: Sequence[_T], count: int) -> tuple[_T, ...]:
    """`items` 에서 처음과 끝을 포함해 고르게 `count` 개를 뽑는다. 모자라면 전부다."""
    if count <= 0:
        return ()
    if len(items) <= count:
        return tuple(items)
    if count == 1:
        return (items[-1],)
    last = len(items) - 1
    return tuple(items[round(index * last / (count - 1))] for index in range(count))
