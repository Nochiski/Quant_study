from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, fields, is_dataclass, replace
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import TypeGuard, TypeVar

from strategy_workbench.domain.backtest.facade.environment import RunEnvironment
from strategy_workbench.domain.factor.facade.cross_section import (
    cross_sectional_rank,
    cross_sectional_zscore,
)
from strategy_workbench.domain.strategy.facade.specification import (
    CROSS_SECTIONAL_ELIGIBILITY_OPERATORS,
    EligibilityOperator,
    EligibilityRule,
    FactorDirection,
    PortfolioSide,
    RebalanceFrequency,
    SelectionMethod,
    SignalNormalization,
    StrategySpec,
    WeightingMethod,
    composite_factors,
    exit_rules_enabled,
    inverse_risk_factor_id,
    strategy_spec_hash,
)

from ._construction_trace import (
    FactorContributionStatus,
    FactorContributionTrace,
    PortfolioCandidateTrace,
    PortfolioConstraintEffect,
    PortfolioConstructionTrace,
    PortfolioFrameSummary,
    PortfolioTraceSelection,
    SelectionFunnel,
    TargetTapeTraceResult,
)
from ._holding_book import (
    HoldingBook,
    HoldingBookStep,
    advance_holding_book,
    entry_weight_before_cap,
    open_holding_book,
)
from ._krx_short_sale import ShortSaleRule, bans_all_shorts, is_short_banned, short_sale_rule
from ._models import (
    OMITTED_FROM_TAPE_HASH_WHEN_DEFAULT,
    CandidateDecision,
    CandidateSide,
    ExclusionReason,
    PortfolioObservation,
    PortfolioWarning,
    PortfolioWarningCode,
    TargetFrame,
    TargetPosition,
    TargetTape,
    published_factor_value,
)

_T = TypeVar("_T")
_CHECKPOINT_BATCH = 256

# 절대 규칙 = 횡단면이 아닌 나머지. 목록을 여기 다시 적지 않고 owner(`domain/strategy`)의
# 횡단면 집합에서 뺀다 — 연산자가 늘면 두 집합이 같이 움직인다.
_ABSOLUTE_ELIGIBILITY_OPERATORS: frozenset[EligibilityOperator] = (
    frozenset(EligibilityOperator) - CROSS_SECTIONAL_ELIGIBILITY_OPERATORS
)

# 후보를 선정 순위에서 빼는 사유. `_score_candidate`(1-pass)와 횡단면 2-pass 가 같은 집합으로
# `eligible` 을 다시 계산한다 — 2-pass 가 덧붙인 사유를 이 집합이 모르면 잘린 종목이 다시
# 순위에 들어간다.
_BLOCKING_EXCLUSIONS: frozenset[ExclusionReason] = frozenset(
    {
        ExclusionReason.NOT_IN_UNIVERSE,
        ExclusionReason.FUTURE_DATA,
        ExclusionReason.MISSING_ELIGIBILITY,
        ExclusionReason.ELIGIBILITY_FAILED,
        ExclusionReason.ELIGIBILITY_RANK_CUT,
        ExclusionReason.MISSING_FACTOR,
        ExclusionReason.SCORE_THRESHOLD,
        ExclusionReason.REGIME_BLOCKED,
        ExclusionReason.LIQUIDITY_FAILED,
    }
)

# 팩터 값을 보기 전에 후보를 빼는 사유(거르기 규칙 · 순위 컷 · 국면 · 유동성). 선정 깔때기의
# 「거르기 통과」 단계다.
_FILTER_EXCLUSIONS: frozenset[ExclusionReason] = frozenset(
    {
        ExclusionReason.FUTURE_DATA,
        ExclusionReason.MISSING_ELIGIBILITY,
        ExclusionReason.ELIGIBILITY_FAILED,
        ExclusionReason.ELIGIBILITY_RANK_CUT,
        ExclusionReason.REGIME_BLOCKED,
        ExclusionReason.LIQUIDITY_FAILED,
    }
)

# 값이 없어 순위에 들지 못한 사유 — 프레임 요약의 "결측 제외"(lang2 P4-03). 규칙 위반·순위 컷과
# 달리 데이터가 고르지 못하게 한 종목이다. `MISSING_RISK` 는 선정 뒤 비중 단계의 일이라 넣지 않는다.
_MISSING_VALUE_EXCLUSIONS: frozenset[ExclusionReason] = frozenset(
    {ExclusionReason.MISSING_ELIGIBILITY, ExclusionReason.MISSING_FACTOR}
)


def _noop_progress(fraction: float) -> None:
    return None


def _noop_checkpoint() -> None:
    return None


def _checkpointed(items: Iterable[_T], checkpoint: Callable[[], None]) -> Iterator[_T]:
    for index, item in enumerate(items):
        if index % _CHECKPOINT_BATCH == 0:
            checkpoint()
        yield item


class NonFinitePortfolioCalculationError(ArithmeticError):
    """Portfolio arithmetic produced a value that cannot enter an auditable TargetTape."""

    def __init__(self, *, stage: str, value: float, context: str) -> None:
        super().__init__(
            "portfolio calculation produced a non-finite value — "
            f"stage={stage!r} value={value!r} context={context}"
        )
        self.stage = stage
        self.value = value
        self.context = context


@dataclass(frozen=True)
class PortfolioRebalanceSchedule:
    """Compiler-owned rebalance pairs shared by preflight and TargetTape construction."""

    sessions: tuple[date, ...]
    pairs: tuple[tuple[date, date], ...]
    rebalance: RebalanceFrequency
    rebalance_every_n_sessions: int

    @property
    def first_signal_as_of(self) -> date | None:
        return self.pairs[0][0] if self.pairs else None

    def resolve_signal_as_of(self, requested: date | None) -> date | None:
        """Resolve an explicit date or the latest executable signal without calendar guessing."""
        if requested is not None:
            return requested
        return self.pairs[-1][0] if self.pairs else None


def compile_rebalance_schedule(
    spec: StrategySpec,
    sessions: tuple[date, ...],
    *,
    checkpoint: Callable[[], None] = _noop_checkpoint,
) -> PortfolioRebalanceSchedule:
    ordered_sessions = tuple(sorted(set(sessions)))
    if len(ordered_sessions) != len(sessions):
        raise ValueError("portfolio sessions must be unique")
    return PortfolioRebalanceSchedule(
        sessions=ordered_sessions,
        pairs=_rebalance_pairs(spec, ordered_sessions, checkpoint=checkpoint),
        rebalance=spec.portfolio.rebalance,
        rebalance_every_n_sessions=spec.portfolio.rebalance_every_n_sessions,
    )


def compile_target_tape(
    spec: StrategySpec,
    *,
    environment: RunEnvironment,
    data_snapshot_id: str,
    sessions: tuple[date, ...],
    observations: tuple[PortfolioObservation, ...],
    schedule: PortfolioRebalanceSchedule | None = None,
    checkpoint: Callable[[], None] = _noop_checkpoint,
    progress: Callable[[float], None] = _noop_progress,
) -> TargetTape:
    """Compile the canonical executable tape without retaining an audit projection.

    `progress` 는 관측 색인(0~0.4), 프레임 컴파일(0.4~0.8), 프레임별 정규화(0.8~0.9), 해시(~1.0)
    진행을 받는다.
    """
    return _compile_target_tape(
        spec,
        environment=environment,
        data_snapshot_id=data_snapshot_id,
        sessions=sessions,
        observations=observations,
        schedule=schedule,
        trace_selection=None,
        checkpoint=checkpoint,
        progress=progress,
    ).tape


def compile_target_tape_with_trace(
    spec: StrategySpec,
    *,
    environment: RunEnvironment,
    data_snapshot_id: str,
    sessions: tuple[date, ...],
    observations: tuple[PortfolioObservation, ...],
    trace_selection: PortfolioTraceSelection,
    schedule: PortfolioRebalanceSchedule | None = None,
    checkpoint: Callable[[], None] = _noop_checkpoint,
    progress: Callable[[float], None] = _noop_progress,
) -> TargetTapeTraceResult:
    """Compile once and return an out-of-band audit from that same calculation."""
    return _compile_target_tape(
        spec,
        environment=environment,
        data_snapshot_id=data_snapshot_id,
        sessions=sessions,
        observations=observations,
        schedule=schedule,
        trace_selection=trace_selection,
        checkpoint=checkpoint,
        progress=progress,
    )


def _compile_target_tape(
    spec: StrategySpec,
    *,
    # 체결 시점은 전략 문서가 아니라 실행 설정이 소유한다(1.2, spec D3 S2). tape hash payload 와
    # `TargetTape.execution_timing` 이 같은 값을 읽어야 같은 전략·다른 체결 시점이 같은 tape 로
    # 취급되지 않는다.
    environment: RunEnvironment,
    data_snapshot_id: str,
    sessions: tuple[date, ...],
    observations: tuple[PortfolioObservation, ...],
    schedule: PortfolioRebalanceSchedule | None,
    trace_selection: PortfolioTraceSelection | None,
    checkpoint: Callable[[], None],
    progress: Callable[[float], None] = _noop_progress,
) -> TargetTapeTraceResult:
    prepared_schedule = schedule or compile_rebalance_schedule(
        spec, sessions, checkpoint=checkpoint
    )
    ordered_sessions = tuple(sorted(set(sessions)))
    if len(ordered_sessions) != len(sessions):
        raise ValueError("portfolio sessions must be unique")
    if (
        prepared_schedule.sessions != ordered_sessions
        or prepared_schedule.rebalance is not spec.portfolio.rebalance
        or prepared_schedule.rebalance_every_n_sessions != spec.portfolio.rebalance_every_n_sessions
    ):
        raise ValueError("portfolio rebalance schedule does not match the strategy and sessions")
    by_date: dict[date, list[PortfolioObservation]] = {}
    seen: set[tuple[date, str]] = set()
    for index, observation in enumerate(_checkpointed(observations, checkpoint)):
        if index % _CHECKPOINT_BATCH == 0:
            progress(0.4 * index / len(observations))
        key = (observation.as_of, observation.security_id)
        if key in seen:
            raise ValueError(f"duplicate portfolio observation: key={key}")
        seen.add(key)
        by_date.setdefault(observation.as_of, []).append(observation)
    # 중복 검사용 키 집합은 관측 행 수만큼이라 프레임 조립 동안 쥐지 않는다
    del seen

    compiled: list[TargetFrame] = []
    construction_trace: PortfolioConstructionTrace | None = None
    trace_as_of = (
        prepared_schedule.resolve_signal_as_of(trace_selection.as_of)
        if trace_selection is not None
        else None
    )
    # The book is folded frame by frame: the compiler owns `previous_weight` from the second
    # rebalance on, and `PortfolioObservation.previous_weight` seeds only the first (D-002).
    carried: dict[str, float] | None = None
    holding_book = open_holding_book(spec) if exit_rules_enabled(spec) else None
    unknown_sector_frames: list[tuple[date, int]] = []
    short_sale_frames: list[tuple[TargetFrame, ShortSaleRule]] = []
    frame_count = max(len(prepared_schedule.pairs), 1)
    for frame_index, (signal_as_of, execution_on) in enumerate(
        _checkpointed(prepared_schedule.pairs, checkpoint)
    ):
        progress(0.4 + 0.4 * frame_index / frame_count)
        frame_observations = tuple(by_date.get(signal_as_of, ()))
        previous_weights = (
            {
                item.security_id: item.previous_weight
                for item in _checkpointed(frame_observations, checkpoint)
            }
            if carried is None
            else carried
        )
        selected_ids = (
            set(trace_selection.security_ids)
            if trace_selection is not None and trace_as_of == signal_as_of
            else None
        )
        include_order_delta = (
            trace_selection is not None
            and selected_ids is not None
            and trace_selection.include_order_delta
        )
        if holding_book is None:
            frame_result = _compile_frame(
                spec,
                signal_as_of,
                execution_on,
                frame_observations,
                previous_weights,
                trace_security_ids=selected_ids,
                include_order_delta=include_order_delta,
                checkpoint=checkpoint,
            )
        else:
            if carried is None:
                _reject_opening_weights(previous_weights, signal_as_of)
            frame_result, holding_book = _compile_holding_frame(
                spec,
                signal_as_of,
                execution_on,
                frame_observations,
                holding_book,
                previous_weights,
                trace_security_ids=selected_ids,
                include_order_delta=include_order_delta,
                checkpoint=checkpoint,
            )
        frame = frame_result.frame
        if frame_result.unknown_sector_ids:
            unknown_sector_frames.append((signal_as_of, len(frame_result.unknown_sector_ids)))
        _require_finite_tree(
            frame,
            stage="frame",
            context=f"signal_as_of={signal_as_of} execution_on={execution_on}",
            checkpoint=checkpoint,
        )
        compiled.append(frame)
        short_sale_frames.append((frame, frame_result.short_sale_rule))
        if selected_ids is not None:
            construction_trace = PortfolioConstructionTrace(
                signal_as_of=signal_as_of,
                execution_on=execution_on,
                candidates=frame_result.trace_candidates,
                summary=_frame_summary(frame.candidates, checkpoint=checkpoint),
            )
            _require_finite_tree(
                construction_trace,
                stage="construction_trace",
                context=f"signal_as_of={signal_as_of} execution_on={execution_on}",
                checkpoint=checkpoint,
            )
        carried = {
            target.security_id: target.weight for target in _checkpointed(frame.targets, checkpoint)
        }
    frames = tuple(compiled)
    progress(0.8)
    checkpoint()
    strategy_hash = strategy_spec_hash(spec)
    # 튜플의 정규화는 원소별 정규화 목록과 같다. 프레임 단위로 풀어 진행을 보고한다(4년 구간에서
    # 정규화·해시가 보고 없이 약 5초 걸렸다, 이슈 #162).
    canonical_frames: list[object] = []
    for frame_index, frame in enumerate(_checkpointed(frames, checkpoint)):
        progress(0.8 + 0.1 * frame_index / frame_count)
        canonical_frames.append(_canonical_payload(frame, checkpoint=checkpoint))
    progress(0.9)
    payload = {
        "data_snapshot_id": data_snapshot_id,
        "strategy_hash": strategy_hash,
        "execution_timing": environment.timing.value,
        "frames": canonical_frames,
    }
    tape_hash = _hash_payload(payload, checkpoint=checkpoint)
    progress(1.0)
    return TargetTapeTraceResult(
        tape=TargetTape(
            data_snapshot_id=data_snapshot_id,
            strategy_hash=strategy_hash,
            tape_hash=tape_hash,
            frames=frames,
            execution_timing=environment.timing.value,
            warnings=(
                *_sector_unknown_warnings(spec, unknown_sector_frames, len(frames)),
                *_short_sale_warnings(short_sale_frames),
            ),
        ),
        trace=construction_trace,
    )


_WARNING_FRAME_LIST_LIMIT = 5


def _sector_unknown_warnings(
    spec: StrategySpec,
    affected: list[tuple[date, int]],
    frame_total: int,
) -> tuple[PortfolioWarning, ...]:
    """섹터 제약에서 뺀 종목을 tape 한 건의 경고로 모은다(프레임마다 한 줄이면 수백 줄이 된다)."""
    if not affected:
        return ()
    counts = [count for _, count in affected]
    listed = ", ".join(
        f"{as_of.isoformat()}({count}종목)" for as_of, count in affected[:_WARNING_FRAME_LIST_LIMIT]
    )
    rest = len(affected) - _WARNING_FRAME_LIST_LIMIT
    if rest > 0:
        listed += f" 외 {rest}개 프레임"
    message = (
        "섹터 정보가 없는 종목을 섹터 제약"
        f"(max_sector_weight={spec.risk.max_sector_weight:g}, "
        f"sector_neutral={spec.risk.sector_neutral}) 계산에서 제외했습니다. "
        f"영향 프레임 {len(affected)}/{frame_total}개, 프레임당 제외 종목 "
        f"{min(counts)}~{max(counts)}개입니다. 종목 상한"
        f"(max_name_weight={spec.risk.max_name_weight:g})은 그대로 적용했습니다. "
        f"프레임(signal_as_of): {listed}"
    )
    return (PortfolioWarning(code=PortfolioWarningCode.SECTOR_UNKNOWN_EXCLUDED, message=message),)


def _short_sale_warnings(
    frames: list[tuple[TargetFrame, ShortSaleRule]],
) -> tuple[PortfolioWarning, ...]:
    """공매도 금지로 숏을 비우거나 줄인 리밸런싱을 tape 한 건의 경고로 모은다."""
    emptied = [frame for frame, rule in frames if bans_all_shorts(rule)]
    index_only = sum(rule is ShortSaleRule.INDEX_MEMBERS_ONLY for _, rule in frames)
    financials = sum(rule is ShortSaleRule.FINANCIALS_BANNED for _, rule in frames)
    sentences: list[str] = []
    if emptied:
        sentences.append(
            f"공매도 금지로 숏을 비운 리밸런싱이 {len(emptied)}/{len(frames)}회입니다"
            f"(execution_on={emptied[0].execution_on}~{emptied[-1].execution_on}). "
            "이때 롱은 전략의 순 비중까지만 담았습니다."
        )
        all_cash = sum(not frame.targets for frame in emptied)
        if all_cash:
            sentences.append(f"그중 {all_cash}회는 전부 현금입니다.")
    if index_only:
        sentences.append(
            f"코스피200·코스닥150 종목만 공매도할 수 있던 기간의 {index_only}회도 "
            "전 종목 금지로 계산했습니다."
        )
    if financials:
        sentences.append(
            f"금융주 공매도만 금지된 기간의 리밸런싱이 {financials}/{len(frames)}회입니다. "
            "이때 금융주는 숏 후보에 넣지 않습니다. 금융주 명단은 근사입니다."
        )
    if not sentences:
        return ()
    return (
        PortfolioWarning(code=PortfolioWarningCode.SHORT_SALE_BANNED, message=" ".join(sentences)),
    )


def _rebalance_pairs(
    spec: StrategySpec,
    sessions: tuple[date, ...],
    *,
    checkpoint: Callable[[], None] = _noop_checkpoint,
) -> tuple[tuple[date, date], ...]:
    selected: set[int] = set()
    if spec.portfolio.rebalance is RebalanceFrequency.EVERY_N_SESSIONS:
        interval = spec.portfolio.rebalance_every_n_sessions
        selected.update(
            index
            for index in _checkpointed(range(len(sessions)), checkpoint)
            if (index + 1) % interval == 0
        )
    else:
        grouped: dict[tuple[int, ...], int] = {}
        for index, session in _checkpointed(enumerate(sessions), checkpoint):
            if spec.portfolio.rebalance is RebalanceFrequency.WEEKLY:
                iso = session.isocalendar()
                key = (iso.year, iso.week)
            elif spec.portfolio.rebalance is RebalanceFrequency.MONTHLY:
                key = (session.year, session.month)
            else:
                key = (session.year, (session.month - 1) // 3 + 1)
            grouped[key] = index
        selected.update(grouped.values())
    pairs: list[tuple[date, date]] = []
    for index in _checkpointed(sorted(selected), checkpoint):
        if index + 1 < len(sessions):
            pairs.append((sessions[index], sessions[index + 1]))
    return tuple(pairs)


@dataclass(frozen=True)
class _ScoredCandidate:
    decision: CandidateDecision
    contributions: tuple[FactorContributionTrace, ...]
    # 1-pass 절대 eligibility 규칙(`gt`~`eq`)을 전부 통과했는가. 2-pass 횡단면 모집단의 자격이며
    # `decision.eligible`(유동성·레짐·팩터 결측·점수 문턱까지 반영)과 다르다 — 유동성 필터에
    # 걸린 종목까지 분모에서 빼면 "상위 20%"의 모집단이 단계마다 달라진다(spec D3 S5).
    passes_absolute_eligibility: bool


@dataclass(frozen=True)
class _TargetWeightResult:
    constrained: dict[str, float]
    unconstrained: dict[str, float]
    reasons: dict[str, ExclusionReason]
    unknown_sector_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class _FrameCompilation:
    frame: TargetFrame
    trace_candidates: tuple[PortfolioCandidateTrace, ...] = ()
    # 섹터 제약에서 뺀 종목(이슈 #203). tape 단위 경고로 모은다.
    unknown_sector_ids: tuple[str, ...] = ()
    # 이 프레임에 적용한 공매도 규칙. 숏이 없는 전략은 언제나 `ALLOWED` 다.
    short_sale_rule: ShortSaleRule = ShortSaleRule.ALLOWED


@dataclass(frozen=True)
class _SideSelection:
    long_ids: set[str]
    short_ids: set[str]
    buffer_retained: set[str]


@dataclass(frozen=True)
class _RankedFrame:
    """한 프레임의 후보 판정과 순위. 선정·비중은 아직 정하지 않았다."""

    decisions: list[CandidateDecision]
    ranked: list[CandidateDecision]
    observations_by_id: dict[str, PortfolioObservation]
    contributions_by_id: dict[str, tuple[FactorContributionTrace, ...]]


def _rank_candidates(
    spec: StrategySpec,
    decisions: Iterable[CandidateDecision],
    observations: Mapping[str, PortfolioObservation],
    *,
    short: bool,
    checkpoint: Callable[[], None] = _noop_checkpoint,
) -> list[CandidateDecision]:
    # 각 측의 기존 최종 ID 순서는 보존한다(롱 오름차순·숏 내림차순).
    eligible = sorted(
        (item for item in _checkpointed(decisions, checkpoint) if item.eligible),
        key=lambda item: item.security_id,
        reverse=short,
    )
    factor_id = spec.portfolio.tie_breaker_factor_id
    direction = spec.portfolio.tie_breaker_direction

    def key(item: CandidateDecision) -> tuple[float, bool, float]:
        primary = (1 if short else -1) * (item.composite_score or 0.0)
        if factor_id is None:
            return primary, False, 0.0
        # 결측 정책은 평가기에서 이미 적용했다. 공개 전 값은 순위에 누출하지 않는다.
        value = published_factor_value(observations[item.security_id], factor_id)
        if value is None:
            return primary, True, 0.0
        if not math.isfinite(value):
            raise ValueError(
                f"동점 해소 팩터 값은 유한해야 합니다: factor_id={factor_id!r} "
                f"security_id={item.security_id!r} value={value!r}"
            )
        return primary, False, (-1 if direction is FactorDirection.HIGH else 1) * value

    return sorted(eligible, key=key)


def _short_ranking(
    spec: StrategySpec,
    decisions: Iterable[CandidateDecision],
    observations: Mapping[str, PortfolioObservation],
    long_ids: set[str],
    *,
    short_banned_ids: frozenset[str],
    checkpoint: Callable[[], None],
) -> list[CandidateDecision]:
    ranked = [
        item
        for item in _rank_candidates(
            spec, decisions, observations, short=True, checkpoint=checkpoint
        )
        if item.security_id not in short_banned_ids
    ]
    # 보조 방향은 양측에 같아 롱 후보가 숏 순위 앞에도 올 수 있다. 선정·버퍼·비중은
    # 같은 숏 모집단을 읽는다. 미설정 문서의 기존 순위·점수차 비중 계산은 그대로 둔다.
    if spec.portfolio.tie_breaker_factor_id is None:
        return ranked
    return [item for item in _checkpointed(ranked, checkpoint) if item.security_id not in long_ids]


def _select_sides(
    spec: StrategySpec,
    ranked: list[CandidateDecision],
    observations: Mapping[str, PortfolioObservation],
    previous_weights: Mapping[str, float],
    *,
    short_banned_ids: frozenset[str],
    checkpoint: Callable[[], None],
) -> _SideSelection:
    """순위와 회전 완충으로 롱·숏 종목을 고른다."""
    long_count, short_count = _selection_counts(spec, len(ranked))
    long_ids = {item.security_id for item in ranked[:long_count]}
    short_ranked = _short_ranking(
        spec,
        ranked,
        observations,
        long_ids,
        short_banned_ids=short_banned_ids,
        checkpoint=checkpoint,
    )
    short_ids = (
        {
            item.security_id
            for item in [
                candidate for candidate in short_ranked if candidate.security_id not in long_ids
            ][:short_count]
        }
        if spec.portfolio.side is PortfolioSide.LONG_SHORT
        else set()
    )
    buffer_retained = _apply_turnover_buffer(
        spec,
        ranked,
        previous_weights,
        long_ids=long_ids,
        short_ids=short_ids,
        long_count=long_count,
        short_count=short_count,
        short_ranked=short_ranked,
        short_banned_ids=short_banned_ids,
        checkpoint=checkpoint,
    )
    return _SideSelection(long_ids, short_ids, buffer_retained)


def _rank_frame(
    spec: StrategySpec,
    observations: tuple[PortfolioObservation, ...],
    *,
    trace_security_ids: set[str] | None,
    checkpoint: Callable[[], None],
) -> _RankedFrame:
    """후보마다 eligibility·합성 점수를 판정하고 순위를 매긴다."""
    # 정규화는 후보 하나로 판단할 수 없는 횡단면 사실이라 점수 계산보다 먼저 프레임 전체에서 센다.
    normalized_signals = _cross_sectional_signals(spec, observations, checkpoint=checkpoint)
    scored = [
        _score_candidate(
            spec,
            observation,
            normalized_signals=normalized_signals,
            include_trace=(
                trace_security_ids is not None and observation.security_id in trace_security_ids
            ),
        )
        for observation in _checkpointed(observations, checkpoint)
    ]
    contributions_by_id = {
        item.decision.security_id: item.contributions for item in _checkpointed(scored, checkpoint)
    }
    decisions = _apply_cross_sectional_eligibility(
        spec, observations, scored, checkpoint=checkpoint
    )
    observations_by_id = {
        item.security_id: item for item in _checkpointed(observations, checkpoint)
    }
    ranked = _rank_candidates(
        spec, decisions, observations_by_id, short=False, checkpoint=checkpoint
    )
    rank_by_id = {
        item.security_id: index
        for index, item in _checkpointed(enumerate(ranked, start=1), checkpoint)
    }
    return _RankedFrame(
        decisions=[
            replace(decision, rank=rank_by_id.get(decision.security_id))
            for decision in _checkpointed(decisions, checkpoint)
        ],
        ranked=ranked,
        observations_by_id=observations_by_id,
        contributions_by_id=contributions_by_id,
    )


def _compile_frame(
    spec: StrategySpec,
    signal_as_of: date,
    execution_on: date,
    observations: tuple[PortfolioObservation, ...],
    previous_weights: Mapping[str, float],
    *,
    trace_security_ids: set[str] | None = None,
    include_order_delta: bool = False,
    checkpoint: Callable[[], None] = _noop_checkpoint,
) -> _FrameCompilation:
    """One rebalance. `previous_weights` is the book carried in, never read off observations.

    Raises:
        ValueError: 청산 규칙 구역이 활성인 spec 이다. 보유 유지 모드는 프레임 사이 장부가 있어야
            해서 `_compile_target_tape` 만 다룬다 — 여기서 받으면 규칙이 조용히 무시된다.
    """
    if exit_rules_enabled(spec):
        raise ValueError(
            "exit rules need the holding book folded by compile_target_tape — "
            f"signal_as_of={signal_as_of} title={spec.title!r}"
        )
    ranked_frame = _rank_frame(
        spec, observations, trace_security_ids=trace_security_ids, checkpoint=checkpoint
    )
    decisions = ranked_frame.decisions
    ranked = ranked_frame.ranked
    observations_by_id = ranked_frame.observations_by_id
    contributions_by_id = ranked_frame.contributions_by_id
    rule = (
        short_sale_rule(execution_on)
        if spec.portfolio.side is PortfolioSide.LONG_SHORT
        else ShortSaleRule.ALLOWED
    )
    short_banned_ids = frozenset(
        security_id for security_id in observations_by_id if is_short_banned(rule, security_id)
    )
    selection = _select_sides(
        spec,
        ranked,
        observations_by_id,
        previous_weights,
        short_banned_ids=short_banned_ids,
        checkpoint=checkpoint,
    )
    # 금지를 알릴 종목은 금지가 없었을 때의 선정을 한 번 더 구해야 안다.
    banned_shorts: set[str] = set()
    if short_banned_ids:
        unrestricted = _select_sides(
            spec,
            ranked,
            observations_by_id,
            previous_weights,
            short_banned_ids=frozenset(),
            checkpoint=checkpoint,
        )
        held_shorts = {
            security_id for security_id, weight in previous_weights.items() if weight < 0
        }
        banned_shorts = (
            (unrestricted.short_ids | held_shorts) & short_banned_ids
        ) - selection.long_ids
    weight_result = _target_weights(
        spec,
        ranked,
        observations_by_id,
        previous_weights,
        long_ids=selection.long_ids,
        short_ids=selection.short_ids,
        rule=rule,
        short_banned_ids=short_banned_ids,
        checkpoint=checkpoint,
    )
    decisions = [
        _finalize_decision(
            decision,
            previous_weights.get(decision.security_id, 0.0),
            selection.long_ids,
            selection.short_ids,
            weight_result.constrained,
            weight_result.reasons,
            selection.buffer_retained,
            banned_shorts,
        )
        for decision in _checkpointed(decisions, checkpoint)
    ]
    targets = tuple(
        TargetPosition(
            security_id=decision.security_id,
            weight=decision.target_weight,
            composite_score=decision.composite_score or 0.0,
            rank=decision.rank or 0,
            side=decision.side or CandidateSide.LONG,
        )
        for decision in _checkpointed(
            sorted(decisions, key=lambda item: item.security_id), checkpoint
        )
        if decision.selected and decision.target_weight != 0
    )
    ordered_decisions = tuple(sorted(decisions, key=lambda item: item.security_id))
    trace_candidates = (
        tuple(
            _candidate_trace(
                decision,
                contributions_by_id[decision.security_id],
                previous_weights.get(decision.security_id, 0.0),
                weight_result.unconstrained.get(decision.security_id),
                include_order_delta=include_order_delta,
            )
            for decision in _checkpointed(ordered_decisions, checkpoint)
            if decision.security_id in trace_security_ids
        )
        if trace_security_ids is not None
        else ()
    )
    return _FrameCompilation(
        frame=TargetFrame(
            signal_as_of=signal_as_of,
            execution_on=execution_on,
            targets=targets,
            candidates=ordered_decisions,
        ),
        trace_candidates=trace_candidates,
        unknown_sector_ids=weight_result.unknown_sector_ids,
        short_sale_rule=rule,
    )


def _reject_opening_weights(previous_weights: Mapping[str, float], signal_as_of: date) -> None:
    """보유 유지 모드는 빈 장부에서 시작한다. 진입 기준가를 모르는 시작 보유는 받지 않는다."""
    opening = sorted(security_id for security_id, weight in previous_weights.items() if weight != 0)
    if opening:
        raise ValueError(
            "exit rules start from an empty book and cannot take opening weights — "
            f"signal_as_of={signal_as_of} count={len(opening)} security_ids={opening[:5]}"
        )


def _compile_holding_frame(
    spec: StrategySpec,
    signal_as_of: date,
    execution_on: date,
    observations: tuple[PortfolioObservation, ...],
    book: HoldingBook,
    previous_weights: Mapping[str, float],
    *,
    trace_security_ids: set[str] | None,
    include_order_delta: bool,
    checkpoint: Callable[[], None],
) -> tuple[_FrameCompilation, HoldingBook]:
    """보유 유지 모드의 한 프레임. 후보 판정 · 순위는 `_rank_frame` 그대로, 선정은 장부가 정한다."""
    ranked_frame = _rank_frame(
        spec, observations, trace_security_ids=trace_security_ids, checkpoint=checkpoint
    )
    step = advance_holding_book(
        spec,
        book,
        ranked_frame.observations_by_id,
        [item.security_id for item in ranked_frame.ranked],
        sector_cap_tolerance=_SECTOR_CAP_TOLERANCE,
    )
    observed = {
        decision.security_id: _holding_decision(decision, step)
        for decision in _checkpointed(ranked_frame.decisions, checkpoint)
    }
    decisions = tuple(
        sorted(
            (
                *observed.values(),
                *(
                    _unobserved_exit(signal_as_of, security_id, reason)
                    for security_id, reason in step.exit_reasons.items()
                    if security_id not in observed
                ),
            ),
            key=lambda item: item.security_id,
        )
    )
    decisions_by_id = {item.security_id: item for item in decisions}
    targets = tuple(
        _holding_target(security_id, weight, decisions_by_id.get(security_id))
        for security_id, weight in _checkpointed(step.weights.items(), checkpoint)
    )
    before_cap = entry_weight_before_cap(spec)
    trace_candidates = (
        tuple(
            _candidate_trace(
                decision,
                ranked_frame.contributions_by_id.get(decision.security_id, ()),
                previous_weights.get(decision.security_id, 0.0),
                before_cap
                if decision.security_id in step.entered
                else step.weights.get(decision.security_id),
                include_order_delta=include_order_delta,
            )
            for decision in _checkpointed(decisions, checkpoint)
            if decision.security_id in trace_security_ids
        )
        if trace_security_ids is not None
        else ()
    )
    return (
        _FrameCompilation(
            frame=TargetFrame(
                signal_as_of=signal_as_of,
                execution_on=execution_on,
                targets=targets,
                candidates=decisions,
                changes=step.changes,
            ),
            trace_candidates=trace_candidates,
            unknown_sector_ids=step.unknown_sector_ids,
        ),
        step.book,
    )


def _holding_target(
    security_id: str, weight: float, decision: CandidateDecision | None
) -> TargetPosition:
    """장부 종목 하나의 목표. 점수 · 순위는 이 프레임의 후보 판정 값이고, 없으면 지어내지 않는다."""
    return TargetPosition(
        security_id=security_id,
        weight=weight,
        composite_score=None if decision is None else decision.composite_score,
        rank=None if decision is None else decision.rank,
        side=CandidateSide.LONG,
    )


def _unobserved_exit(as_of: date, security_id: str, reason: ExclusionReason) -> CandidateDecision:
    """관측 행이 없어 비중 0 만 나간 장부 종목의 감사 기록. 그날 그리드에 없어 유니버스 밖이다."""
    return CandidateDecision(
        as_of=as_of,
        security_id=security_id,
        eligible=False,
        selected=False,
        composite_score=None,
        rank=None,
        side=None,
        target_weight=0.0,
        sector_id=None,
        exclusion_reasons=tuple(dict.fromkeys((ExclusionReason.NOT_IN_UNIVERSE, reason))),
    )


def _holding_decision(decision: CandidateDecision, step: HoldingBookStep) -> CandidateDecision:
    """후보 판정에 장부의 결과를 얹는다. 보유 종목은 진입 조건이 풀려도 선정으로 남는다."""
    weight = step.weights.get(decision.security_id)
    exit_reason = step.exit_reasons.get(decision.security_id)
    reasons = list(decision.exclusion_reasons)
    if exit_reason is not None:
        reasons.append(exit_reason)
    elif weight is None and decision.eligible:
        reasons.append(
            ExclusionReason.EXIT_REENTRY_COOLDOWN
            if decision.security_id in step.cooling
            else step.passed_over.get(decision.security_id, ExclusionReason.OUTSIDE_SELECTION)
        )
    return replace(
        decision,
        selected=weight is not None,
        side=None if weight is None else CandidateSide.LONG,
        target_weight=0.0 if weight is None else weight,
        exclusion_reasons=tuple(dict.fromkeys(reasons)),
    )


def _frame_summary(
    candidates: tuple[CandidateDecision, ...],
    *,
    checkpoint: Callable[[], None] = _noop_checkpoint,
) -> PortfolioFrameSummary:
    """프레임 후보의 최종 사유로 선정 깔때기를 센다. 유니버스 밖 종목은 세지 않는다."""
    members = [
        item
        for item in _checkpointed(candidates, checkpoint)
        if ExclusionReason.NOT_IN_UNIVERSE not in item.exclusion_reasons
    ]
    return PortfolioFrameSummary(
        universe=len(members),
        eligible=sum(item.eligible for item in members),
        eligibility_failed=sum(
            ExclusionReason.ELIGIBILITY_FAILED in item.exclusion_reasons for item in members
        ),
        eligibility_rank_cut=sum(
            ExclusionReason.ELIGIBILITY_RANK_CUT in item.exclusion_reasons for item in members
        ),
        missing=sum(
            not _MISSING_VALUE_EXCLUSIONS.isdisjoint(item.exclusion_reasons) for item in members
        ),
    )


def selection_funnel(candidates: tuple[CandidateDecision, ...]) -> SelectionFunnel:
    """프레임 후보의 최종 사유로 단계별 통과 수를 센다. 판정을 다시 하지 않고 사유를 읽는다."""
    members = [
        set(item.exclusion_reasons)
        for item in candidates
        if ExclusionReason.NOT_IN_UNIVERSE not in item.exclusion_reasons
    ]
    filtered = [reasons for reasons in members if _FILTER_EXCLUSIONS.isdisjoint(reasons)]
    scored = [reasons for reasons in filtered if ExclusionReason.MISSING_FACTOR not in reasons]
    return SelectionFunnel(
        universe=len(members),
        filtered=len(filtered),
        scored=len(scored),
        above_threshold=sum(ExclusionReason.SCORE_THRESHOLD not in reasons for reasons in scored),
        selected=sum(item.selected for item in candidates),
    )


def passed_filters(candidate: CandidateDecision) -> bool:
    """유니버스 안에서 거르기 단계를 지난 후보인가(`SelectionFunnel.filtered` 와 같은 술어)."""
    reasons = candidate.exclusion_reasons
    return ExclusionReason.NOT_IN_UNIVERSE not in reasons and _FILTER_EXCLUSIONS.isdisjoint(
        reasons
    )


def _signal_value(
    spec: StrategySpec,
    observation: PortfolioObservation,
    factor_id: str,
    raw: float,
    normalized_signals: Mapping[tuple[str, str], float],
) -> float:
    """가중 합에 들어갈 값 하나. `none` 이면 원시값, 그 밖에는 정규화 값이다.

    `none` 이 아닌데 조회가 빗나가면 **기본값으로 떨어지지 않고 올린다.** default 를 원시값으로
    두면 정규화된 값과 원시값이 같은 가중 합에 섞여, 이 PR 이 없애려던 단위 지배가 진단도 예외도
    없이 되살아난다(P2-04 리뷰 P2-2). 지금은 `_cross_sectional_signals` 의 모집단 술어와
    `_score_candidate` 의 값 단위 탈락 술어가 글자 그대로 같아서 도달 불가이지만, 그 전제를
    건드리는 변경(예: 모집단을 eligible 종목으로 좁히기)이 오면 조용히 틀리는 대신 멈춰야 한다.
    """
    if spec.signal.normalization is SignalNormalization.NONE:
        return raw
    try:
        return normalized_signals[(factor_id, observation.security_id)]
    except KeyError as error:
        raise ValueError(
            "normalized signal missing for a scored factor value — "
            f"as_of={observation.as_of} security_id={observation.security_id!r} "
            f"factor_id={factor_id!r} normalization={spec.signal.normalization.value!r} "
            f"population_size={len(normalized_signals)}"
        ) from error


def _apply_cross_sectional_eligibility(
    spec: StrategySpec,
    observations: tuple[PortfolioObservation, ...],
    scored: list[_ScoredCandidate],
    *,
    checkpoint: Callable[[], None] = _noop_checkpoint,
) -> list[CandidateDecision]:
    """2-pass: 프레임 모집단의 순위로 `top_*` 규칙을 적용해 탈락 사유를 덧붙인다 (spec D3 S5).

    **모집단**은 규칙마다 따로 센다 — 유니버스 멤버 중 절대 규칙(`gt`~`eq`)을 전부 통과했고 그
    규칙의 `field_id` 값이 기준일까지 공개된 종목이다. 결측·공개일 초과 종목은 탈락시키면서
    **분모에서도 뺀다**: 값을 모르는 종목을 분모에 세면 "거래대금 상위 20%"가 데이터 커버리지에
    따라 실제 20%보다 적은 종목을 남긴다.

    **동점**은 값 내림차순 → `security_id` 오름차순으로 자른다. 두 키가 전순서를 이뤄 같은 입력이
    언제나 같은 컷을 낸다(비결정 선정 방지).

    절대 규칙과 횡단면 규칙은 AND 다. 규칙이 여러 개면 각자의 모집단에서 잘리고, 한 번이라도
    잘린 종목은 최종적으로 탈락한다.
    """
    rules = tuple(
        rule
        for rule in spec.eligibility.rules
        if rule.operator in CROSS_SECTIONAL_ELIGIBILITY_OPERATORS
    )
    decisions = [item.decision for item in _checkpointed(scored, checkpoint)]
    if not rules:
        return decisions
    eligible_for_population = {
        item.decision.security_id: item.passes_absolute_eligibility
        for item in _checkpointed(scored, checkpoint)
    }
    # 1-pass 의 `_score_candidate` 와 **같은 방식**으로 필드를 찾는다(관측당 dict 한 벌, 중복
    # `field_id` 면 마지막 항목이 이긴다). 한쪽이 선형 탐색이면 중복이 들어왔을 때 절대 규칙과
    # 횡단면 모집단이 서로 다른 값을 읽는다 — 포트 계약이 중복을 거절하므로 실 파이프라인에서는
    # 안 나지만, 이 함수는 공개 도메인 facade 를 통해 임의 관측으로도 불린다(리뷰 DEFECT-P3-2).
    fields_by_security = {
        observation.security_id: {item.field_id: item for item in observation.fields}
        for observation in _checkpointed(observations, checkpoint)
    }
    added: dict[str, list[ExclusionReason]] = {}
    for rule in rules:
        population: list[tuple[str, float]] = []
        for observation in _checkpointed(observations, checkpoint):
            if not observation.universe_member:
                continue  # 1-pass 가 이미 NOT_IN_UNIVERSE 로 탈락시켰다
            if not eligible_for_population[observation.security_id]:
                # 절대 규칙에서 이미 떨어진 종목에는 횡단면 사유를 덧붙이지 않는다. 모집단 밖이라
                # 순위가 없고, 탈락 사유 목록에 도달하지도 않은 규칙 이야기가 섞이면 trace 화면이
                # 실제로 걸린 규칙을 가린다.
                continue
            field = fields_by_security[observation.security_id].get(rule.field_id)
            if field is None or not _number(field.value):
                added.setdefault(observation.security_id, []).append(
                    ExclusionReason.MISSING_ELIGIBILITY
                )
                continue
            if field.available_date > observation.as_of:
                added.setdefault(observation.security_id, []).append(ExclusionReason.FUTURE_DATA)
                continue
            population.append((observation.security_id, float(field.value)))
        population.sort(key=lambda item: (-item[1], item[0]))
        kept = _cross_sectional_cut(rule, len(population))
        for security_id, _value in _checkpointed(population[kept:], checkpoint):
            added.setdefault(security_id, []).append(ExclusionReason.ELIGIBILITY_RANK_CUT)
    if not added:
        return decisions
    return [
        _with_exclusions(decision, added.get(decision.security_id, ()))
        for decision in _checkpointed(decisions, checkpoint)
    ]


def _with_exclusions(
    decision: CandidateDecision, extra: Iterable[ExclusionReason]
) -> CandidateDecision:
    """탈락 사유를 덧붙이고 `eligible` 을 다시 판정한다. 순서는 1-pass 사유가 먼저다."""
    reasons = tuple(dict.fromkeys((*decision.exclusion_reasons, *extra)))
    if reasons == decision.exclusion_reasons:
        return decision
    return replace(
        decision,
        exclusion_reasons=reasons,
        eligible=not any(reason in _BLOCKING_EXCLUSIONS for reason in reasons),
    )


def _cross_sectional_signals(
    spec: StrategySpec,
    observations: tuple[PortfolioObservation, ...],
    *,
    checkpoint: Callable[[], None] = _noop_checkpoint,
) -> dict[tuple[str, str], float]:
    """`signal.normalization` 을 프레임 횡단면에 적용한 팩터 값 — 키는 (factor_id, security_id).

    `none` 이면 빈 맵을 돌려주고 `_score_candidate` 가 원시값을 그대로 쓴다(1.1 의미, spec D4).

    모집단은 `domain.factor` 의 횡단면 연산자와 같은 동료 집단 규칙을 따른다: 한 프레임은 기준일
    하나이므로 남는 구분자는 `universe_member` 이고, 유니버스 밖 행은 유니버스 안 종목의 순위를
    움직이지 못한다(D-001). 세 부류가 모집단에서 빠지며, 빠지는 사유는 `_score_candidate` 가
    같은 값을 점수에서 버리는 사유와 같다.

    1. 값이 `None` — 결측. `missing` 정책은 팩터 그래프 평가에서 이미 적용됐으므로
       (`application/portfolio_design/_service.py`), 여기까지 남은 `None` 은 정책으로도 채우지
       못한 결측이고 `MISSING_FACTOR` 로 탈락한다. 즉 정규화는 항상 결측 처리 **뒤**에 온다.
    2. 공개일이 기준일보다 늦은 값 — `FUTURE_DATA`. 모집단에 넣으면 아직 알 수 없는 값이 다른
       종목의 순위를 바꾸는 look-ahead 가 된다.
    3. 유한하지 않은 값 — `_score_candidate` 가 `NonFinitePortfolioCalculationError` 로 올린다.
       여기서는 건너뛰기만 해서 그 예외의 stage/context 가 그대로 유지되게 한다.
    """
    method = spec.signal.normalization
    if method is SignalNormalization.NONE:
        return {}
    # 분기는 exhaustive 다. 값을 하나 더 늘렸을 때 catch-all 이 그것을 조용히 다른 정규화로
    # 돌리면 진단도 예외도 없이 다른 종목이 선정된다(spec S5 가 `_compare` 에서 짚은 실패 모양).
    if method is SignalNormalization.RANK:
        normalize = cross_sectional_rank
    elif method is SignalNormalization.ZSCORE:
        normalize = cross_sectional_zscore
    else:
        raise ValueError(
            f"unknown signal normalization — method={method!r} "
            f"supported={[item.value for item in SignalNormalization]}"
        )
    # 문서에 없는 팩터 값이 관측에 섞여 와도 모집단에 넣지 않는다. 합성에 안 들어가는 값이다.
    # 리스크 역가중 팩터도 같다 — 역가중은 정규화 전 원시값을 읽는다(spec D3 S6).
    scored_factor_ids = {factor.factor_id for factor in composite_factors(spec)}
    populations: dict[tuple[str, bool], list[tuple[str, float]]] = {}
    for observation in _checkpointed(observations, checkpoint):
        for value in observation.factor_values:
            if value.factor_id not in scored_factor_ids:
                continue
            if value.value is None or not _number(value.value):
                continue
            if value.available_date > observation.as_of:
                continue
            key = (value.factor_id, observation.universe_member)
            populations.setdefault(key, []).append((observation.security_id, float(value.value)))
    normalized: dict[tuple[str, str], float] = {}
    for (factor_id, _member), samples in _checkpointed(populations.items(), checkpoint):
        scores = normalize([value for _, value in samples])
        paired = zip(samples, scores, strict=True)
        for (security_id, _raw), score in _checkpointed(paired, checkpoint):
            normalized[(factor_id, security_id)] = score
    return normalized


def _score_candidate(
    spec: StrategySpec,
    observation: PortfolioObservation,
    *,
    normalized_signals: Mapping[tuple[str, str], float],
    include_trace: bool,
) -> _ScoredCandidate:
    """Score one candidate. FUTURE_DATA covers dated values only.

    Fields and factor values carry an `available_date`, so a value published after `as_of` is
    excluded below. `universe_member` and `sector_id` carry none: a retroactive reconstitution or
    sector reclassification passes this function unchallenged and reaches selection and the sector
    exposure constraint (D-006). Answering both with the as_of vintage is the observation
    adapter's contract, not something this compiler can verify.
    """
    reasons: list[ExclusionReason] = []
    if not observation.universe_member:
        reasons.append(ExclusionReason.NOT_IN_UNIVERSE)
    fields = {item.field_id: item for item in observation.fields}
    # 1-pass: 절대 규칙만 본다. `top_*` 는 프레임 전체 모집단이 있어야 판정되므로
    # `_apply_cross_sectional_eligibility` 가 2-pass 로 붙인다(spec D3 S5).
    passes_absolute_eligibility = True
    for rule in spec.eligibility.rules:
        if rule.operator in CROSS_SECTIONAL_ELIGIBILITY_OPERATORS:
            continue
        field = fields.get(rule.field_id)
        if field is None or not _number(field.value):
            reasons.append(ExclusionReason.MISSING_ELIGIBILITY)
            passes_absolute_eligibility = False
        elif field.available_date > observation.as_of:
            reasons.append(ExclusionReason.FUTURE_DATA)
            passes_absolute_eligibility = False
        elif not _compare(float(field.value), rule.operator, rule.value):
            reasons.append(ExclusionReason.ELIGIBILITY_FAILED)
            passes_absolute_eligibility = False
    if spec.portfolio.liquidity_field_id and spec.portfolio.minimum_liquidity is not None:
        liquidity = fields.get(spec.portfolio.liquidity_field_id)
        if (
            liquidity is None
            or not _number(liquidity.value)
            or liquidity.available_date > observation.as_of
            or float(liquidity.value) < spec.portfolio.minimum_liquidity
        ):
            reasons.append(ExclusionReason.LIQUIDITY_FAILED)
    if spec.signal.regime_field_id and spec.signal.regime_minimum is not None:
        regime = fields.get(spec.signal.regime_field_id)
        if (
            regime is None
            or not _number(regime.value)
            or regime.available_date > observation.as_of
            or float(regime.value) < spec.signal.regime_minimum
        ):
            reasons.append(ExclusionReason.REGIME_BLOCKED)

    factors = {item.factor_id: item for item in observation.factor_values}
    score = 0.0
    denominator = 0.0
    contributions: list[FactorContributionTrace] = []
    # 리스크 역가중 팩터는 합성에서 빠진다(spec D3 S6): 그 값의 결측·공개일은 알파 탈락
    # (`MISSING_FACTOR`·`FUTURE_DATA`)이 아니라 비중 단계의 `MISSING_RISK` 로만 드러난다.
    for factor in composite_factors(spec):
        value = factors.get(factor.factor_id)
        if value is None or value.value is None:
            reasons.append(ExclusionReason.MISSING_FACTOR)
            if include_trace:
                contributions.append(
                    FactorContributionTrace(
                        factor_id=factor.factor_id,
                        value=None,
                        configured_weight=factor.weight,
                        direction=factor.direction,
                        weighted_value=None,
                        normalized_contribution=None,
                        status=FactorContributionStatus.MISSING,
                    )
                )
            continue
        if not _number(value.value):
            raise NonFinitePortfolioCalculationError(
                stage="factor_input",
                value=value.value,
                context=(
                    f"as_of={observation.as_of} security_id={observation.security_id!r} "
                    f"factor_id={factor.factor_id!r}"
                ),
            )
        if value.available_date > observation.as_of:
            reasons.append(ExclusionReason.FUTURE_DATA)
            if include_trace:
                contributions.append(
                    FactorContributionTrace(
                        factor_id=factor.factor_id,
                        value=value.value,
                        configured_weight=factor.weight,
                        direction=factor.direction,
                        weighted_value=None,
                        normalized_contribution=None,
                        status=FactorContributionStatus.FUTURE_DATA,
                    )
                )
            continue
        direction = 1.0 if factor.direction is FactorDirection.HIGH else -1.0
        signal_value = _signal_value(
            spec, observation, factor.factor_id, value.value, normalized_signals
        )
        weighted_value = _finite(
            direction * factor.weight * signal_value,
            # Preserve the executable compiler's historical failure code/stage: the term is part
            # of the same composite-score operation, merely retained for the audit projection.
            stage="composite_score",
            context=(
                f"as_of={observation.as_of} security_id={observation.security_id!r} "
                f"factor_id={factor.factor_id!r}"
            ),
        )
        score = _finite(
            score + weighted_value,
            stage="composite_score",
            context=(
                f"as_of={observation.as_of} security_id={observation.security_id!r} "
                f"factor_id={factor.factor_id!r}"
            ),
        )
        denominator = _finite(
            denominator + abs(factor.weight),
            stage="composite_denominator",
            context=f"security_id={observation.security_id!r}",
        )
        if include_trace:
            contributions.append(
                FactorContributionTrace(
                    factor_id=factor.factor_id,
                    value=value.value,
                    configured_weight=factor.weight,
                    direction=factor.direction,
                    weighted_value=weighted_value,
                    normalized_contribution=None,
                    status=FactorContributionStatus.OK,
                )
            )
    composite_score = (
        _finite(
            score / denominator,
            stage="composite_score",
            context=f"as_of={observation.as_of} security_id={observation.security_id!r}",
        )
        if denominator
        else None
    )
    if composite_score is not None and spec.signal.score_threshold is not None:
        passes = (
            abs(composite_score) >= abs(spec.signal.score_threshold)
            if spec.portfolio.side is PortfolioSide.LONG_SHORT
            else composite_score >= spec.signal.score_threshold
        )
        if not passes:
            reasons.append(ExclusionReason.SCORE_THRESHOLD)
    normalized = tuple(
        replace(
            item,
            normalized_contribution=(
                _finite(
                    item.weighted_value / denominator,
                    stage="factor_contribution",
                    context=(
                        f"as_of={observation.as_of} security_id={observation.security_id!r} "
                        f"factor_id={item.factor_id!r}"
                    ),
                )
                if denominator and item.weighted_value is not None
                else None
            ),
        )
        for item in contributions
    )
    return _ScoredCandidate(
        passes_absolute_eligibility=passes_absolute_eligibility,
        decision=CandidateDecision(
            as_of=observation.as_of,
            security_id=observation.security_id,
            eligible=not any(reason in _BLOCKING_EXCLUSIONS for reason in reasons),
            selected=False,
            composite_score=composite_score,
            rank=None,
            side=None,
            target_weight=0.0,
            sector_id=observation.sector_id,
            exclusion_reasons=tuple(dict.fromkeys(reasons)),
        ),
        contributions=normalized,
    )


def _candidate_trace(
    decision: CandidateDecision,
    contributions: tuple[FactorContributionTrace, ...],
    previous_weight: float,
    unconstrained_weight: float | None,
    *,
    include_order_delta: bool,
) -> PortfolioCandidateTrace:
    if decision.side is None:
        constraint_effect = PortfolioConstraintEffect.NOT_SELECTED
    elif (
        not decision.selected
        or unconstrained_weight is None
        or (unconstrained_weight != 0 and decision.target_weight == 0)
    ):
        constraint_effect = PortfolioConstraintEffect.REMOVED
    elif math.isclose(
        unconstrained_weight,
        decision.target_weight,
        rel_tol=1e-12,
        abs_tol=1e-15,
    ):
        constraint_effect = PortfolioConstraintEffect.UNCHANGED
    else:
        constraint_effect = PortfolioConstraintEffect.ADJUSTED
    estimated_delta = (
        _finite(
            decision.target_weight - previous_weight,
            stage="estimated_order_delta",
            context=(f"as_of={decision.as_of} security_id={decision.security_id!r}"),
        )
        if include_order_delta
        else None
    )
    return PortfolioCandidateTrace(
        as_of=decision.as_of,
        security_id=decision.security_id,
        factor_contributions=contributions,
        composite_score=decision.composite_score,
        rank=decision.rank,
        eligible=decision.eligible,
        selected=decision.selected,
        side=decision.side,
        unconstrained_target_weight=unconstrained_weight,
        constrained_target_weight=decision.target_weight,
        previous_weight=previous_weight if include_order_delta else None,
        estimated_order_delta=estimated_delta,
        constraint_effect=constraint_effect,
        exclusion_reasons=decision.exclusion_reasons,
    )


def _selection_counts(spec: StrategySpec, eligible_count: int) -> tuple[int, int]:
    if spec.portfolio.selection_method is SelectionMethod.PERCENTILE:
        count = max(1, math.ceil(eligible_count * spec.portfolio.selection_percentile))
        return min(count, eligible_count), min(count, eligible_count)
    return (
        min(spec.portfolio.selection_count, eligible_count),
        min(spec.portfolio.short_selection_count, eligible_count),
    )


def _apply_turnover_buffer(
    spec: StrategySpec,
    ranked: list[CandidateDecision],
    previous_weights: Mapping[str, float],
    *,
    long_ids: set[str],
    short_ids: set[str],
    long_count: int,
    short_count: int,
    short_ranked: list[CandidateDecision],
    short_banned_ids: frozenset[str],
    checkpoint: Callable[[], None] = _noop_checkpoint,
) -> set[str]:
    retained: set[str] = set()
    buffer_count = spec.portfolio.turnover_buffer_count
    if buffer_count == 0:
        return retained
    short_positions = {item.security_id: index for index, item in enumerate(short_ranked, start=1)}
    for index, candidate in _checkpointed(enumerate(ranked), checkpoint):
        previous = previous_weights.get(candidate.security_id, 0.0)
        if previous > 0 and index < long_count + buffer_count:
            if candidate.security_id not in long_ids:
                retained.add(candidate.security_id)
            long_ids.add(candidate.security_id)
            short_ids.discard(candidate.security_id)
        from_bottom = short_positions.get(
            candidate.security_id, len(short_ranked) + buffer_count + 1
        )
        if (
            previous < 0
            and candidate.security_id not in short_banned_ids
            and spec.portfolio.side is PortfolioSide.LONG_SHORT
            and from_bottom <= short_count + buffer_count
        ):
            if candidate.security_id not in short_ids:
                retained.add(candidate.security_id)
            short_ids.add(candidate.security_id)
            long_ids.discard(candidate.security_id)
    return retained


def _target_weights(
    spec: StrategySpec,
    ranked: list[CandidateDecision],
    observations: dict[str, PortfolioObservation],
    previous_weights: Mapping[str, float],
    *,
    long_ids: set[str],
    short_ids: set[str],
    rule: ShortSaleRule,
    short_banned_ids: frozenset[str],
    checkpoint: Callable[[], None] = _noop_checkpoint,
) -> _TargetWeightResult:
    if spec.portfolio.side is not PortfolioSide.LONG_SHORT:
        long_budget, short_budget = spec.risk.gross_exposure, 0.0
    elif bans_all_shorts(rule):
        long_budget, short_budget = max(spec.risk.net_exposure, 0.0), 0.0
    else:
        long_budget = (spec.risk.gross_exposure + spec.risk.net_exposure) / 2
        short_budget = max((spec.risk.gross_exposure - spec.risk.net_exposure) / 2, 0.0)
    reasons: dict[str, ExclusionReason] = {}
    long_scores = _weight_scores(
        spec, ranked, observations, long_ids, reasons, short=False, checkpoint=checkpoint
    )
    short_scores = _weight_scores(
        spec,
        _short_ranking(
            spec,
            ranked,
            observations,
            long_ids,
            short_banned_ids=short_banned_ids,
            checkpoint=checkpoint,
        ),
        observations,
        short_ids,
        reasons,
        short=True,
        checkpoint=checkpoint,
    )
    unconstrained = _proportional_allocate(long_scores, long_budget, checkpoint=checkpoint)
    unconstrained.update(
        {
            security_id: -weight
            for security_id, weight in _proportional_allocate(
                short_scores, short_budget, checkpoint=checkpoint
            ).items()
        }
    )
    weights = _capped_allocate(
        long_scores, long_budget, spec.risk.max_name_weight, checkpoint=checkpoint
    )
    weights.update(
        {
            security_id: -weight
            for security_id, weight in _capped_allocate(
                short_scores,
                short_budget,
                spec.risk.max_name_weight,
                checkpoint=checkpoint,
            ).items()
        }
    )
    # 금지로 롱 예산까지 0이면 모두 비운다. 최소 거래로 지킬 이전 비중이 없다.
    emptied_by_ban = bans_all_shorts(rule) and long_budget == 0
    for security_id in _checkpointed(() if emptied_by_ban else observations, checkpoint):
        proposed = weights.get(security_id, 0.0)
        previous = previous_weights.get(security_id, 0.0)
        sign_compatible = (security_id in long_ids and previous >= 0) or (
            security_id in short_ids and previous <= 0
        )
        within_name_cap = abs(previous) <= spec.risk.max_name_weight
        if (
            sign_compatible
            and within_name_cap
            and abs(proposed - previous) < spec.portfolio.minimum_trade_weight
        ):
            if proposed != previous:
                reasons[security_id] = ExclusionReason.MINIMUM_TRADE
            if previous != 0:
                weights[security_id] = previous
    sector_result = _apply_sector_constraints(spec, weights, observations, checkpoint=checkpoint)
    return _TargetWeightResult(
        constrained=_apply_side_budgets(
            sector_result.weights, long_budget, short_budget, checkpoint=checkpoint
        ),
        unconstrained=unconstrained,
        reasons=reasons,
        unknown_sector_ids=sector_result.unknown_sector_ids,
    )


def _apply_side_budgets(
    weights: dict[str, float],
    long_budget: float,
    short_budget: float,
    *,
    checkpoint: Callable[[], None] = _noop_checkpoint,
) -> dict[str, float]:
    result = dict(weights)
    current_long = sum(max(weight, 0.0) for weight in _checkpointed(result.values(), checkpoint))
    current_short = sum(
        abs(min(weight, 0.0)) for weight in _checkpointed(result.values(), checkpoint)
    )
    long_scale = min(long_budget / current_long, 1.0) if current_long > 0 else 0.0
    short_scale = min(short_budget / current_short, 1.0) if current_short > 0 else 0.0
    for security_id, weight in _checkpointed(tuple(result.items()), checkpoint):
        result[security_id] = weight * (long_scale if weight > 0 else short_scale)
    return result


def _weight_scores(
    spec: StrategySpec,
    ranked: list[CandidateDecision],
    observations: dict[str, PortfolioObservation],
    selected: set[str],
    reasons: dict[str, ExclusionReason],
    *,
    short: bool,
    checkpoint: Callable[[], None] = _noop_checkpoint,
) -> dict[str, float]:
    scores: dict[str, float] = {}
    strengths = (
        _margin_strengths(ranked, selected, short=short)
        if spec.portfolio.weighting is WeightingMethod.FACTOR_SCORE
        else {}
    )
    for order, candidate in _checkpointed(enumerate(ranked, start=1), checkpoint):
        if candidate.security_id not in selected:
            continue
        if spec.portfolio.weighting is WeightingMethod.EQUAL:
            score = 1.0
        elif spec.portfolio.weighting is WeightingMethod.FACTOR_SCORE:
            score = strengths[candidate.security_id]
        elif spec.portfolio.weighting is WeightingMethod.RANK:
            score = float(len(selected) - min(order, len(selected)) + 1)
        else:
            risk = _risk_value(spec, observations[candidate.security_id])
            if risk is None or risk <= 0:
                reasons[candidate.security_id] = ExclusionReason.MISSING_RISK
                continue
            score = 1 / risk
        scores[candidate.security_id] = _finite(
            score,
            stage="weight_score",
            context=f"security_id={candidate.security_id!r} weighting={spec.portfolio.weighting}",
        )
    return scores


def _margin_strengths(
    ranked: list[CandidateDecision], selected: set[str], *, short: bool
) -> dict[str, float]:
    """점수 비례 가중(`weighting: factor_score`)의 선정 종목별 강도다. 비중은 이 값에 비례한다.

    규칙(PLAN 결정 5): 선호 점수 p 는 롱이면 합성 점수, 숏이면 그 부호를 뒤집은 값이다.
    선정이 2종목 이상이면 선정 종목 강도 = p − 기준점, 기준점 = `min(선정 최저 p 이하인 eligible
    비선정 종목 중 최고 p, 선정 최저 p − 평균 간격)`, 평균 간격 = `(선정 최고 p − 선정 최저 p) /
    (선정 수 − 1)` 이다. 컷 아래 종목이 없으면 뒤 항만 쓴다. 선정 1종목이거나 강도가
    모두 0 이면(선정 전원 동점이고 아래 종목 없음) 균등 배분한다.

    - 합성 점수는 방향을 이미 반영해서 **클수록 매수 선호**다(spec D4). 절댓값을 쓰면
      `direction: low` 와 공매도 쪽에서 순서가 뒤집혔다(2차 리뷰 R2-P204-001).
    - 기준점이 "선정 최저 − 평균 간격" 이하라서 선정 종목은 최소 평균 간격만큼의 강도를 갖는다.
      eligible 최저를 바닥으로 두면 그 종목이 0 이 되어 1종목·동점 프레임이 비었고(3차 리뷰
      R3-P204-001), 컷 아래 최고만 쓰면 근접 동점 종목이 dust 비중을 받았다(4차 리뷰
      R4-P204-001). 그래서 최고/최저 강도 비는 선정 수를 넘지 않는다.
    - 선정 최저와 동점인 비선정 종목도 기준점 후보에 넣는다(`<=`). 빼면 동점이 풀리고 묶일 때
      기준점이 튀어 자기 점수가 올라도 자기 비중이 주는 경우가 생겼다(5차 리뷰 R5-P204-001).
      평균 간격 하한이 있어 동점 후보가 들어와도 선정 종목의 강도는 0 이 되지 않는다(간격이
      0 이면 강도가 모두 0 이라 균등 배분).
    - 컷 아래 종목이 선정 최저에서 멀면 그 점수가 기준점이 되어 비중이 균등 쪽으로 평평해진다.
      하한은 기준점이 선정 최저에 너무 가까운 쪽만 막는다(PLAN 결정 5 의 알려진 성질).
    - 두 항 모두 점수의 평행 이동·양의 배율에 공변이라 비중은 불변이다. 그래서 x 에 `low` 를 준
      문서와 −x 에 `high` 를 준 문서가 `rank`(두 합성 점수가 상수 1 차이)에서도 같은 비중을 낸다.
    - 기준점은 같은 프레임의 eligible 후보에서만 구하므로 날짜를 가로지르지 않는다.
    """
    sign = -1.0 if short else 1.0
    preference = {
        candidate.security_id: sign * (candidate.composite_score or 0.0) for candidate in ranked
    }
    chosen = [value for security_id, value in preference.items() if security_id in selected]
    if not chosen:
        return {}
    if len(chosen) == 1:
        return {security_id: 1.0 for security_id in preference if security_id in selected}
    lowest = min(chosen)
    reference = lowest - (max(chosen) - lowest) / (len(chosen) - 1)
    below = [
        value
        for security_id, value in preference.items()
        if security_id not in selected and value <= lowest
    ]
    if below:
        reference = min(reference, max(below))
    strengths = {
        security_id: value - reference
        for security_id, value in preference.items()
        if security_id in selected
    }
    if not any(strength > 0.0 for strength in strengths.values()):
        return {security_id: 1.0 for security_id in strengths}
    return strengths


def _proportional_allocate(
    scores: dict[str, float],
    budget: float,
    *,
    checkpoint: Callable[[], None] = _noop_checkpoint,
) -> dict[str, float]:
    """Allocate before name/sector/min-trade constraints using the exact weight scores."""
    if not scores or budget <= 0:
        return {security_id: 0.0 for security_id in scores}
    denominator = _finite(
        sum(score for score in _checkpointed(scores.values(), checkpoint)),
        stage="unconstrained_allocation_denominator",
        context=f"count={len(scores)} budget={budget!r}",
    )
    if denominator <= 0:
        return {security_id: 0.0 for security_id in scores}
    return {
        security_id: _finite(
            budget * score / denominator,
            stage="unconstrained_allocation",
            context=f"security_id={security_id!r} budget={budget!r}",
        )
        for security_id, score in _checkpointed(scores.items(), checkpoint)
    }


def _capped_allocate(
    scores: dict[str, float],
    budget: float,
    cap: float,
    *,
    checkpoint: Callable[[], None] = _noop_checkpoint,
) -> dict[str, float]:
    allocation = {security_id: 0.0 for security_id in scores}
    # 남은 종목은 `scores` 의 순서(순위 순)를 지킨다. 합과 남은 예산 차감이 순회 순서를 따르므로,
    # 문자열 set 을 쓰면 해시 seed 마다 마지막 자리가 갈려 같은 입력의 tape 해시가 프로세스마다
    # 달라진다(T0-02).
    remaining = dict.fromkeys(scores)
    remaining_budget = max(budget, 0.0)
    while remaining and remaining_budget > 1e-15:
        checkpoint()
        denominator = _finite(
            sum(scores[security_id] for security_id in _checkpointed(remaining, checkpoint)),
            stage="allocation_denominator",
            context=f"remaining={len(remaining)} budget={remaining_budget!r}",
        )
        if denominator <= 0:
            break
        proposed = {
            security_id: _finite(
                remaining_budget * scores[security_id] / denominator,
                stage="allocation",
                context=f"security_id={security_id!r} budget={remaining_budget!r}",
            )
            for security_id in _checkpointed(remaining, checkpoint)
        }
        capped = [security_id for security_id, weight in proposed.items() if weight > cap]
        if not capped:
            for security_id, weight in _checkpointed(proposed.items(), checkpoint):
                allocation[security_id] = _finite(
                    allocation[security_id] + weight,
                    stage="allocation",
                    context=f"security_id={security_id!r}",
                )
            break
        for security_id in _checkpointed(capped, checkpoint):
            room = max(cap - allocation[security_id], 0.0)
            allocation[security_id] = _finite(
                allocation[security_id] + room,
                stage="allocation_cap",
                context=f"security_id={security_id!r} cap={cap!r}",
            )
            remaining_budget = _finite(
                remaining_budget - room,
                stage="remaining_budget",
                context=f"security_id={security_id!r} cap={cap!r}",
            )
            del remaining[security_id]
    return allocation


# 등가중 합의 부동소수 오차(예: 20 x 0.05 = 1.0000000000000002)를 상한 초과로 보지 않는 여유.
_SECTOR_CAP_TOLERANCE = 1e-12


@dataclass(frozen=True)
class _SectorConstraintResult:
    weights: dict[str, float]
    # 섹터를 몰라 섹터 제약에서 뺀 종목 중 비중이 0이 아닌 것. 비중 0은 제약할 것이 없어
    # 세지 않는다. 섹터 제약이 이 프레임에서 걸릴 수 없으면 비운다.
    unknown_sector_ids: tuple[str, ...]


def _apply_sector_constraints(
    spec: StrategySpec,
    weights: dict[str, float],
    observations: dict[str, PortfolioObservation],
    *,
    checkpoint: Callable[[], None] = _noop_checkpoint,
) -> _SectorConstraintResult:
    """섹터 상한과 섹터 중립을 적용한다. 섹터를 모르는 종목은 두 제약 모두에서 뺀다.

    모르는 섹터를 한 섹터로 묶으면 서로 다른 섹터일 수 있는 종목이 상한 하나를 나눠 쓴다. 섹터
    원천이 없는 실데이터에서는 전 종목이 그 묶음에 들어가 비중 합이 `max_sector_weight` 로
    조용히 줄었다(이슈 #203). 뺀 종목은 호출자가 경고로 알린다.
    """
    result = dict(weights)
    sectors: dict[str, list[str]] = {}
    unknown: list[str] = []
    neutral = spec.risk.sector_neutral and spec.portfolio.side is PortfolioSide.LONG_SHORT
    # 한 섹터의 노출은 프레임 전체 노출을 넘지 못한다. 중립이 꺼져 있고 전체 노출이 상한 이하면
    # 섹터를 몰라도 결과가 같으므로 제외를 알리지 않는다(매 실행 붙는 경고는 무시하게 된다).
    total_exposure = sum(abs(weight) for weight in weights.values())
    could_bind = neutral or total_exposure - spec.risk.max_sector_weight > _SECTOR_CAP_TOLERANCE
    for security_id in _checkpointed(weights, checkpoint):
        sector = observations[security_id].sector_id
        # 빈 문자열도 전처럼 "모름"으로 본다(`or` 판정과 같은 집합).
        if not sector:
            if could_bind and result[security_id] != 0:
                unknown.append(security_id)
            continue
        sectors.setdefault(sector, []).append(security_id)
    for security_ids in _checkpointed(sectors.values(), checkpoint):
        exposure = sum(abs(result[item]) for item in security_ids)
        if exposure > spec.risk.max_sector_weight:
            scale = spec.risk.max_sector_weight / exposure
            for security_id in _checkpointed(security_ids, checkpoint):
                result[security_id] *= scale
        if neutral:
            longs = sum(max(result[item], 0.0) for item in security_ids)
            shorts = sum(abs(min(result[item], 0.0)) for item in security_ids)
            matched = min(longs, shorts)
            for security_id in _checkpointed(security_ids, checkpoint):
                weight = result[security_id]
                if weight > 0:
                    result[security_id] = weight * matched / longs if longs > 0 else 0.0
                elif weight < 0:
                    result[security_id] = weight * matched / shorts if shorts > 0 else 0.0
    return _SectorConstraintResult(weights=result, unknown_sector_ids=tuple(sorted(unknown)))


def _finalize_decision(
    decision: CandidateDecision,
    previous_weight: float,
    long_ids: set[str],
    short_ids: set[str],
    weights: dict[str, float],
    weight_reasons: dict[str, ExclusionReason],
    buffer_retained: set[str],
    banned_shorts: set[str],
) -> CandidateDecision:
    reasons = list(decision.exclusion_reasons)
    if decision.security_id in buffer_retained:
        reasons.append(ExclusionReason.TURNOVER_BUFFER)
    side = (
        CandidateSide.LONG
        if decision.security_id in long_ids
        else CandidateSide.SHORT
        if decision.security_id in short_ids
        else None
    )
    selected = side is not None and decision.security_id not in weight_reasons
    if decision.security_id in banned_shorts:
        reasons.append(ExclusionReason.SHORT_SALE_BANNED)
    elif decision.eligible and side is None:
        reasons.append(ExclusionReason.OUTSIDE_SELECTION)
    weight_reason = weight_reasons.get(decision.security_id)
    if weight_reason is not None:
        reasons.append(weight_reason)
        selected = weight_reason is ExclusionReason.MINIMUM_TRADE and previous_weight != 0
        if selected:
            side = CandidateSide.LONG if previous_weight > 0 else CandidateSide.SHORT
    return replace(
        decision,
        selected=selected,
        side=side,
        target_weight=weights.get(decision.security_id, 0.0) if selected else 0.0,
        exclusion_reasons=tuple(dict.fromkeys(reasons)),
    )


def _risk_value(spec: StrategySpec, observation: PortfolioObservation) -> float | None:
    """역가중 원천 값 하나. 팩터면 **정규화 전 원시 출력**, 아니면 데이터 필드 (spec D3 S6).

    `rank`(1.2 기본값) 출력의 역수는 횡단면 최하위가 0 이라 무의미한 가중이 된다. 그래서 값은
    정규화 맵이 아니라 `PortfolioObservation.factor_values` 에서 읽는다. 결측·공개일 초과·비유한은
    `None` 으로 돌려주고 호출자가 `MISSING_RISK` 로 뺀다(`<= 0` 과 같은 분기).
    """
    factor_id = inverse_risk_factor_id(spec)
    if factor_id is None:
        return _field(observation, spec.risk.risk_field_id)
    value = published_factor_value(observation, factor_id)
    return float(value) if _number(value) else None


def _field(observation: PortfolioObservation, field_id: str | None) -> float | None:
    if field_id is None:
        return None
    value = next((item for item in observation.fields if item.field_id == field_id), None)
    if value is None or value.available_date > observation.as_of or not _number(value.value):
        return None
    return float(value.value)


def _compare(value: float, operator: EligibilityOperator, threshold: float) -> bool:
    """후보 하나의 값으로 판정하는 절대 규칙 비교 (spec D3 S5).

    분기는 **exhaustive** 다. 예전 구현의 마지막 줄은 catch-all `return value == threshold` 라
    모집단이 필요한 `top_*` 가 들어와도 예외 없이 "값이 같은가"로 답했다 — 진단도 로그도 없이
    다른 종목이 선정되는 조용한 오필터다. 모르는 연산자는 여기서 멈춘다.
    """
    if operator is EligibilityOperator.GREATER_THAN:
        return value > threshold
    if operator is EligibilityOperator.GREATER_THAN_OR_EQUAL:
        return value >= threshold
    if operator is EligibilityOperator.LESS_THAN:
        return value < threshold
    if operator is EligibilityOperator.LESS_THAN_OR_EQUAL:
        return value <= threshold
    if operator is EligibilityOperator.EQUAL:
        return value == threshold
    raise ValueError(
        "absolute eligibility comparison received an operator it cannot decide alone — "
        f"operator={operator!r} value={value!r} threshold={threshold!r} "
        f"expected={[member.value for member in _ABSOLUTE_ELIGIBILITY_OPERATORS]} "
        f"cross_sectional={[member.value for member in CROSS_SECTIONAL_ELIGIBILITY_OPERATORS]}"
    )


def _cross_sectional_cut(rule: EligibilityRule, population_size: int) -> int:
    """`top_*` 규칙이 남길 종목 수. 둘 다 소수점을 버리고 모집단 크기로 잘린다.

    비율은 **문서가 쓴 10진 표기 그대로** 곱한다(`Decimal(str(value))`). 이진 부동소수로
    곱하면 `100 × 0.29` 가 `28.999…` 라 `floor` 가 28 을 내고, "상위 29%" 문서가 진단도 예외도
    없이 한 종목을 더 떨군다. `repr(float)` 는 그 float 로 되돌아가는 최단 10진 표기라
    문서에 적힌 리터럴을 그대로 복원한다.
    """
    if not _number(rule.value):
        # validator(`strategy.eligibility.rule_value`·`strategy.number.non_finite`)가 먼저
        # 막지만, 검증을 건너뛴 경로가 생기면 `math.floor(Decimal("NaN"))` 의 맨몸 ValueError
        # 대신 어떤 규칙이었는지 말하고 멈춘다.
        raise ValueError(
            "cross-sectional eligibility cut received a non-finite size — "
            f"operator={rule.operator!r} field_id={rule.field_id!r} value={rule.value!r} "
            f"population_size={population_size}"
        )
    if rule.operator is EligibilityOperator.TOP_PERCENT:
        kept = math.floor(Decimal(population_size) * Decimal(str(rule.value)))
    elif rule.operator is EligibilityOperator.TOP_COUNT:
        kept = math.floor(Decimal(str(rule.value)))
    else:
        raise ValueError(
            "cross-sectional eligibility cut received an operator it cannot size — "
            f"operator={rule.operator!r} field_id={rule.field_id!r} value={rule.value!r} "
            f"expected={[member.value for member in CROSS_SECTIONAL_ELIGIBILITY_OPERATORS]}"
        )
    return max(0, min(kept, population_size))


def _number(value: object) -> TypeGuard[int | float]:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _finite(value: float, *, stage: str, context: str) -> float:
    if not math.isfinite(value):
        raise NonFinitePortfolioCalculationError(stage=stage, value=value, context=context)
    return value


def _require_finite_tree(
    value: object,
    *,
    stage: str,
    context: str,
    checkpoint: Callable[[], None],
) -> None:
    """Defense-in-depth at the immutable frame boundary, independent of calculation branches."""
    if isinstance(value, float):
        _finite(value, stage=stage, context=context)
        return
    if is_dataclass(value) and not isinstance(value, type):
        checkpoint()
        for model_field in fields(value):
            _require_finite_tree(
                getattr(value, model_field.name),
                stage=stage,
                context=f"{context} field={model_field.name!r}",
                checkpoint=checkpoint,
            )
        return
    if isinstance(value, (tuple, list)):
        for item in _checkpointed(value, checkpoint):
            _require_finite_tree(item, stage=stage, context=context, checkpoint=checkpoint)
        return
    if isinstance(value, Mapping):
        for key, item in _checkpointed(value.items(), checkpoint):
            _require_finite_tree(
                item,
                stage=stage,
                context=f"{context} key={key!r}",
                checkpoint=checkpoint,
            )


def _canonical_payload(
    value: object,
    *,
    checkpoint: Callable[[], None],
) -> object:
    """Checkpointed ``asdict`` equivalent used by the TargetTape hash contract."""
    if isinstance(value, float):
        return _finite(value, stage="canonicalization", context="TargetTape payload")
    if is_dataclass(value) and not isinstance(value, type):
        checkpoint()
        return {
            model_field.name: _canonical_payload(
                getattr(value, model_field.name), checkpoint=checkpoint
            )
            for model_field in fields(value)
            if not (
                model_field.metadata.get("tape-hash")
                == OMITTED_FROM_TAPE_HASH_WHEN_DEFAULT["tape-hash"]
                and getattr(value, model_field.name) == model_field.default
            )
        }
    if isinstance(value, (tuple, list)):
        return [
            _canonical_payload(item, checkpoint=checkpoint)
            for item in _checkpointed(value, checkpoint)
        ]
    if isinstance(value, Mapping):
        return {
            key: _canonical_payload(item, checkpoint=checkpoint)
            for key, item in _checkpointed(value.items(), checkpoint)
        }
    return value


def _hash_payload(payload: Mapping[str, object], *, checkpoint: Callable[[], None]) -> str:
    """Stream the legacy JSON byte contract so cancellation also reaches hashing."""
    encoder = json.JSONEncoder(
        sort_keys=True,
        separators=(",", ":"),
        default=_json_default,
        allow_nan=False,
    )
    digest = hashlib.sha256()
    for chunk in _checkpointed(encoder.iterencode(payload), checkpoint):
        digest.update(chunk.encode())
    checkpoint()
    return digest.hexdigest()


def _json_default(value: object) -> str:
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Enum):
        return str(value.value)
    raise TypeError(f"unsupported TargetTape value: {type(value).__name__}")
