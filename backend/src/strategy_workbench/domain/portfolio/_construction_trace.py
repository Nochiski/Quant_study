"""Immutable audit projection emitted by the portfolio compiler.

The objects in this module explain the arithmetic that already creates ``TargetTape``. They are
not a second portfolio calculator and deliberately stay outside the tape's canonical payload, so
turning tracing on cannot change a backtest input or its hash.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from strategy_workbench.domain.strategy.facade.specification import FactorDirection

from ._models import CandidateSide, ExclusionReason, TargetTape


class FactorContributionStatus(StrEnum):
    OK = "ok"
    MISSING = "missing"
    FUTURE_DATA = "future_data"


class PortfolioConstraintEffect(StrEnum):
    NOT_SELECTED = "not_selected"
    UNCHANGED = "unchanged"
    ADJUSTED = "adjusted"
    REMOVED = "removed"


@dataclass(frozen=True)
class FactorContributionTrace:
    """One term of the compiler-owned normalized weighted-sum score."""

    factor_id: str
    value: float | None
    configured_weight: float
    direction: FactorDirection
    weighted_value: float | None
    normalized_contribution: float | None
    status: FactorContributionStatus


@dataclass(frozen=True)
class PortfolioCandidateTrace:
    """The linked score -> selection -> constrained target path for one security."""

    as_of: date
    security_id: str
    factor_contributions: tuple[FactorContributionTrace, ...]
    composite_score: float | None
    rank: int | None
    eligible: bool
    selected: bool
    side: CandidateSide | None
    unconstrained_target_weight: float | None
    constrained_target_weight: float
    previous_weight: float | None
    estimated_order_delta: float | None
    constraint_effect: PortfolioConstraintEffect
    exclusion_reasons: tuple[ExclusionReason, ...]


@dataclass(frozen=True)
class PortfolioFrameSummary:
    """trace 한 프레임 전체의 선정 깔때기 수(기준일 미리보기, lang2 P4-03).

    유니버스 멤버만 센다. 한 종목이 사유를 여럿 가질 수 있어(규칙 탈락이면서 팩터 값 없음) 사유별
    수를 더해도 `universe` 가 되지 않으므로, 순위에 든 수(`eligible`)를 따로 싣는다. 소비자는 수를
    다시 세지 않는다.
    """

    universe: int
    eligible: int
    eligibility_failed: int
    eligibility_rank_cut: int
    # 값이 없어 뺀 종목(거르기 필드·팩터 값 없음)
    missing: int


@dataclass(frozen=True)
class SelectionFunnel:
    """한 프레임에서 단계를 지날 때마다 남는 종목 수.

    `above_threshold` 까지는 뒤 단계가 앞 단계의 부분집합이다.

    `selected` 는 그 프레임의 후보 판정이 뽑았다고 한 수다. 보유 유지 모드에서는 장부(진입 대기 +
    보유)의 종목 수라, 그날 거르기에서 떨어진 보유 종목도 들어 앞 단계보다 클 수 있다.

    `filtered` 는 거르기 규칙 · 순위 컷 · 국면 · 유동성을 지난 수, `scored` 는 그중 팩터 값이
    있는 수, `above_threshold` 는 점수 하한까지 지나 순위에 든 수, `selected` 는 뽑힌 수다.
    """

    universe: int
    filtered: int
    scored: int
    above_threshold: int
    selected: int


@dataclass(frozen=True)
class PortfolioConstructionTrace:
    signal_as_of: date
    execution_on: date
    candidates: tuple[PortfolioCandidateTrace, ...]
    summary: PortfolioFrameSummary


@dataclass(frozen=True)
class PortfolioTraceSelection:
    """Bound the optional audit without changing the compiler's executable scope.

    `security_ids` 가 비면 종목별 감사 없이 프레임 요약만 만든다(기준일 미리보기, lang2 P4-03).
    """

    # None resolves through PortfolioRebalanceSchedule, never through calendar arithmetic here.
    as_of: date | None
    security_ids: tuple[str, ...]
    include_order_delta: bool = False

    def __post_init__(self) -> None:
        if any(not item.strip() for item in self.security_ids):
            raise ValueError("portfolio trace selection must not contain blank security ids")
        if len(self.security_ids) != len(set(self.security_ids)):
            raise ValueError("portfolio trace selection security ids must be unique")


@dataclass(frozen=True)
class TargetTapeTraceResult:
    """Exact executable tape plus an out-of-band audit for one selected frame."""

    tape: TargetTape
    trace: PortfolioConstructionTrace | None
