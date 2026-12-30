"""Saved/draft strategy resolution and bounded projection over the truthful portfolio pipeline."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from statistics import fmean

from strategy_workbench.application.strategy_design.facade.ports import (
    StrategyNotFoundError,
    StrategyRepositoryPort,
)
from strategy_workbench.domain.backtest.facade.environment import require_environment
from strategy_workbench.domain.equity.facade.research_data import SecurityRef
from strategy_workbench.domain.factor.facade.expression import (
    LevelSeriesNode,
    level_series_nodes,
    product_condition_node_ids,
)
from strategy_workbench.domain.factor.facade.trace import FactorTrace, NodeTrace, TraceSelection
from strategy_workbench.domain.portfolio.facade.construction import (
    PortfolioConstructionTrace,
    PortfolioTraceSelection,
    TargetFrame,
    TargetPosition,
    passed_filters,
    selection_funnel,
)
from strategy_workbench.domain.strategy.facade.provenance import (
    InlineDraft,
    SavedRevisionReference,
    StrategyProvenance,
    StrategySource,
    StrategySourceKind,
)
from strategy_workbench.domain.strategy.facade.specification import (
    FactorDirection,
    StrategySpec,
    composite_factors,
    exit_rules_enabled,
)
from strategy_workbench.domain.strategy.facade.validation import validate_strategy

from ._models import PortfolioPipelineOptions, PortfolioPreviewRequest, evenly_spaced
from ._service import (
    InvalidPortfolioRequestError,
    InvalidPortfolioTraceSelectionError,
    PortfolioDesignService,
    PortfolioPipelineCancelledError,
    TraceObservationCapabilityError,
)
from ._trace_models import (
    ConditionPassAverage,
    RawStrategyTraceRow,
    SecuritySeriesChange,
    SecuritySeriesDecision,
    SecuritySeriesLine,
    SecuritySeriesPoint,
    SecuritySeriesRequest,
    SecuritySeriesResponse,
    SelectionFunnelAverage,
    SelectionFunnelRequest,
    SelectionFunnelResponse,
    StrategyFactorPreview,
    StrategyFactorPreviewRow,
    StrategyTargetTrace,
    StrategyTraceInput,
    StrategyTracePage,
    StrategyTraceRequest,
    StrategyTraceResponse,
    StrategyTraceRow,
    StrategyTraceSummary,
    StrategyTraceSummaryTarget,
)
from .ports.outgoing.raw_observations import RawObservation
from .ports.outgoing.security_directory import SecurityDirectoryPort

MAX_RAW_ROWS = 2_000
# 한 선이 낼 수 있는 세션 수(측정 구간 + 워밍업). 약 16년치다.
MAX_SERIES_SESSIONS = 4_000


class InvalidStrategyTraceRequestError(ValueError):
    """A valid envelope names a factor/date/node scope that cannot be traced."""


class StrategyTraceSourceNotFoundError(LookupError):
    """The requested immutable strategy revision does not exist."""


class StaleStrategyTraceSourceError(RuntimeError):
    """The saved revision's server hash differs from the caller's expected hash."""


class StrategyTraceSourceRequiresUpgradeError(RuntimeError):
    """The saved revision is frozen under a retired schema version; trace it after upgrading."""


class StrategyTraceCancelledError(RuntimeError):
    """The caller disconnected or otherwise cancelled a trace calculation."""


class StrategyTraceCapabilityError(RuntimeError):
    """A configured provider cannot satisfy a required truthful-trace capability."""

    def __init__(self, capability: str, message: str) -> None:
        super().__init__(message)
        self.capability = capability


class StrategyTraceService:
    """Resolve one StrategySpec, then query the existing portfolio calculation owner."""

    def __init__(
        self,
        portfolio_design: PortfolioDesignService,
        strategy_repository: StrategyRepositoryPort,
        securities: SecurityDirectoryPort,
    ) -> None:
        self._portfolio_design = portfolio_design
        self._strategy_repository = strategy_repository
        self._securities = securities

    def trace(
        self,
        request: StrategyTraceRequest,
        *,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> StrategyTraceResponse:
        spec, provenance = self._resolve_source(request.strategy_source)
        _raise_if_cancelled(cancelled)
        # `as_of` 범위 판정이 실행 설정을 필요로 한다. 파이프라인이 하는 것과 같은 문서 검증을
        # 여기서 먼저 한 번 돌려, 잘못된 문서가 실행 설정 진단보다 먼저 코드화된 진단으로
        # 거절되게 한다(진단 순서의 owner 는 validator 다).
        validation = validate_strategy(spec)
        if not validation.valid:
            raise InvalidPortfolioRequestError(validation)
        # preview·run 과 같은 관문이다 — 없으면 domain 오류를 그대로 올려, 세
        # 경로가 같은 접수 거절 코드·detail 로 거절한다(#351).
        environment = require_environment(
            request.environment, requested_by=f"strategy.trace({spec.title!r})"
        )
        if request.as_of is not None and not environment.start <= request.as_of <= environment.end:
            raise InvalidStrategyTraceRequestError(
                "trace as_of is outside the run range — "
                f"as_of={request.as_of} range={environment.start}..{environment.end}"
            )
        factors = {factor.factor_id: factor for factor in spec.factors}
        if request.factor_id not in factors:
            raise InvalidStrategyTraceRequestError(
                "trace factor_id is not present in the strategy — "
                f"factor_id={request.factor_id!r} available={sorted(factors)!r}"
            )

        selection = TraceSelection(
            node_ids=request.node_ids or None,
            security_ids=tuple(sorted(request.security_ids)),
            as_of=(request.as_of,) if request.as_of is not None else None,
            # One look-ahead row is enough to answer `has_more` without an unbounded response.
            max_rows=request.offset + request.limit + 1,
        )
        try:
            pipeline = self._portfolio_design.run_pipeline(
                PortfolioPreviewRequest(
                    spec, environment=environment, parameter_values=request.parameter_values
                ),
                options=PortfolioPipelineOptions(
                    trace_factor_id=request.factor_id,
                    trace_selection=selection,
                    construction_trace_selection=PortfolioTraceSelection(
                        as_of=request.as_of,
                        security_ids=tuple(sorted(request.security_ids)),
                        include_order_delta=request.starting_holdings is not None,
                    ),
                    starting_holdings=request.starting_holdings,
                    require_engine_compatible=True,
                ),
                cancelled=cancelled,
            )
        except InvalidPortfolioTraceSelectionError as error:
            raise InvalidStrategyTraceRequestError(str(error)) from error
        except TraceObservationCapabilityError as error:
            raise StrategyTraceCapabilityError(error.capability, str(error)) from error
        except PortfolioPipelineCancelledError as error:
            raise StrategyTraceCancelledError(str(error)) from error
        _raise_if_cancelled(cancelled)
        provenance = _executed_provenance(
            request.strategy_source, spec, provenance, pipeline.preview.tape.strategy_hash
        )
        record = next(
            item for item in pipeline.factor_evaluations if item.factor_id == request.factor_id
        )
        if record.trace is None:  # pragma: no cover - options above require this invariant
            raise RuntimeError("truthful pipeline omitted its requested factor trace")
        resolved_as_of = request.as_of
        if resolved_as_of is None:
            if pipeline.construction_trace is None:
                raise InvalidStrategyTraceRequestError(
                    "trace default date could not resolve an executable TargetTape signal frame"
                )
            resolved_as_of = pipeline.construction_trace.signal_as_of
        rows_list: list[StrategyTraceRow] = []
        for node in record.trace.nodes:
            _raise_if_cancelled(cancelled)
            for index, value in enumerate(node.values):
                if index % 128 == 0:
                    _raise_if_cancelled(cancelled)
                rows_list.append(
                    StrategyTraceRow(
                        node_id=node.node_id,
                        operation=node.operation,
                        as_of=value.as_of,
                        security_id=value.security_id,
                        value=value.value,
                        status=value.status,
                        inputs=tuple(
                            StrategyTraceInput(node_id=input_id, value=input_value)
                            for input_id, input_value in zip(
                                node.input_node_ids, value.inputs, strict=True
                            )
                        ),
                    )
                )
        rows = tuple(rows_list)
        page_rows = rows[request.offset : request.offset + request.limit]
        raw, raw_truncated = _raw_projection(
            pipeline.raw_observations,
            request,
            as_of=resolved_as_of,
            cancelled=cancelled,
        )
        _raise_if_cancelled(cancelled)
        securities = self._securities.universe_securities(
            environment.market.value, environment.universe_id, resolved_as_of
        )
        _raise_if_cancelled(cancelled)
        target, summary = _target_projection(
            pipeline.preview.tape.frames,
            resolved_as_of,
            set(request.security_ids),
            pipeline.construction_trace,
            lambda: securities,
            cancelled=cancelled,
        )
        # 모집단은 PIT 관측의 유니버스 구성이다. 선정 targets나 요청한 추적 종목으로 좁히지 않는다.
        members: set[str] = set()
        for index, observation in enumerate(pipeline.raw_observations):
            if index % 128 == 0:
                _raise_if_cancelled(cancelled)
            if observation.as_of == resolved_as_of and observation.universe_member:
                members.add(observation.security_id)
        values: dict[str, float] = {}
        for index, value in enumerate(record.values):
            if index % 128 == 0:
                _raise_if_cancelled(cancelled)
            if (
                value.as_of == resolved_as_of
                and value.security_id in members
                and value.value is not None
            ):
                values[value.security_id] = value.value
        factor = next(item for item in spec.factors if item.factor_id == request.factor_id)
        direction = -1 if factor.direction is FactorDirection.HIGH else 1
        names = {ref.security_id: ref for ref in securities}
        top = sorted(
            values, key=lambda security_id: (direction * values[security_id], security_id)
        )[:5]
        _raise_if_cancelled(cancelled)
        return StrategyTraceResponse(
            factor_preview=StrategyFactorPreview(
                valid_count=len(values),
                missing_count=len(members) - len(values),
                missing=environment.missing,
                top=tuple(
                    StrategyFactorPreviewRow(
                        security_id=key, value=values[key], security=names.get(key)
                    )
                    for key in top
                ),
            ),
            spec_hash=provenance.spec_hash,
            snapshot_id=pipeline.data_snapshot_id,
            registry_version=record.plan.registry_version,
            plan_hash=record.plan.plan_hash,
            factor_evaluation_version=record.plan.evaluation_version,
            provenance=provenance,
            parameter_values=pipeline.preview.parameter_values,
            factor_id=request.factor_id,
            as_of=resolved_as_of,
            trace=StrategyTracePage(
                rows=page_rows,
                offset=request.offset,
                limit=request.limit,
                returned=len(page_rows),
                has_more=len(rows) > request.offset + request.limit or record.trace.truncated,
            ),
            raw=raw,
            raw_truncated=raw_truncated,
            target=target,
            summary=summary,
            # 원시 관측 경고 뒤에 tape 컴파일 경고(섹터 제약 제외 등, 이슈 #203)를 붙인다.
            warnings=(
                *pipeline.preview.warnings,
                *(item.message for item in pipeline.preview.tape.warnings),
            ),
        )

    def security_series(
        self,
        request: SecuritySeriesRequest,
        *,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> SecuritySeriesResponse:
        """한 종목의 수준 시계열 노드 값과 신호일별 실행 계획 판정을 기간 전체로 돌려준다.

        값은 백테스트가 쓰는 파이프라인 한 번의 결과에서 읽는다 — 선은 팩터 평가기의 노드 값,
        판정은 실행 계획(TargetTape) 프레임의 후보 판정과 목표다. 여기서 다시 계산하지 않는다.

        Raises:
            InvalidPortfolioRequestError: 전략 문서가 검증을 통과하지 못할 때.
            InvalidStrategyTraceRequestError: 모르는 종목이거나 기간이 너무 길 때.
            StrategyTraceCancelledError: 호출자가 취소했을 때.
        """
        spec, provenance = self._resolve_source(request.strategy_source)
        _raise_if_cancelled(cancelled)
        validation = validate_strategy(spec)
        if not validation.valid:
            raise InvalidPortfolioRequestError(validation)
        environment = require_environment(
            request.environment, requested_by=f"strategy.security_series({spec.title!r})"
        )
        security = next(iter(self._securities.describe_securities((request.security_id,))), None)
        if security is None:
            raise InvalidStrategyTraceRequestError(
                f"series security_id is not a known security — security_id={request.security_id!r}"
            )
        wanted = set(request.line_field_ids)
        lines_by_factor: dict[str, list[LevelSeriesNode]] = {}
        seen: set[str] = set()
        for factor in spec.factors:
            for node in level_series_nodes(factor.graph):
                if node.field_id not in wanted or node.signature in seen:
                    continue
                if len(seen) == request.MAX_LINES:
                    break
                seen.add(node.signature)
                lines_by_factor.setdefault(factor.factor_id, []).append(node)
        # 선이 따라가는 필드 자체의 값(가격)도 같은 평가에서 읽는다. 첫 선의 필드 하나다.
        price_source = next(
            (
                (factor_id, nodes[0].field_node_id, nodes[0].field_id)
                for factor_id, nodes in lines_by_factor.items()
            ),
            None,
        )
        selections: dict[str, TraceSelection] = {}
        for factor_id, nodes in lines_by_factor.items():
            node_ids = [node.node_id for node in nodes]
            if price_source is not None and price_source[0] == factor_id:
                node_ids.append(price_source[1])
            selections[factor_id] = TraceSelection(
                node_ids=tuple(node_ids),
                security_ids=(request.security_id,),
                max_rows=len(node_ids) * MAX_SERIES_SESSIONS,
            )
        try:
            pipeline = self._portfolio_design.run_pipeline(
                PortfolioPreviewRequest(
                    spec, environment=environment, parameter_values=request.parameter_values
                ),
                options=PortfolioPipelineOptions(
                    series_selections=selections, require_engine_compatible=True
                ),
                cancelled=cancelled,
            )
        except InvalidPortfolioTraceSelectionError as error:
            raise InvalidStrategyTraceRequestError(str(error)) from error
        except TraceObservationCapabilityError as error:
            raise StrategyTraceCapabilityError(error.capability, str(error)) from error
        except PortfolioPipelineCancelledError as error:
            raise StrategyTraceCancelledError(str(error)) from error
        _raise_if_cancelled(cancelled)
        tape = pipeline.preview.tape
        provenance = _executed_provenance(
            request.strategy_source, spec, provenance, tape.strategy_hash
        )
        lines: list[SecuritySeriesLine] = []
        prices: tuple[SecuritySeriesPoint, ...] = ()
        for record in pipeline.factor_evaluations:
            nodes = lines_by_factor.get(record.factor_id)
            if not nodes:
                continue
            if record.trace is None:  # pragma: no cover - options above require this invariant
                raise RuntimeError("truthful pipeline omitted its requested series trace")
            if record.trace.truncated:
                raise InvalidStrategyTraceRequestError(
                    "series range is too long — "
                    f"range={environment.start}..{environment.end} "
                    f"max_sessions={MAX_SERIES_SESSIONS} (warm-up included)"
                )
            traced = {item.node_id: item for item in record.trace.nodes}
            if price_source is not None and price_source[0] == record.factor_id:
                prices = _series_points(traced[price_source[1]], environment.start)
            for node in nodes:
                _raise_if_cancelled(cancelled)
                lines.append(
                    SecuritySeriesLine(
                        factor_id=record.factor_id,
                        node_id=node.node_id,
                        operator=node.operator.value,
                        window=node.window,
                        lag=node.lag,
                        field_id=node.field_id,
                        signature=node.signature,
                        points=_series_points(traced[node.node_id], environment.start),
                    )
                )
        return SecuritySeriesResponse(
            security=security,
            strategy=provenance,
            data_snapshot_id=pipeline.data_snapshot_id,
            target_tape_hash=tape.tape_hash,
            parameter_values=pipeline.preview.parameter_values,
            price_field_id=None if price_source is None else price_source[2],
            prices=prices,
            lines=tuple(lines),
            decisions=_security_decisions(tape.frames, request.security_id, cancelled=cancelled),
        )

    def selection_funnel(
        self,
        request: SelectionFunnelRequest,
        *,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> SelectionFunnelResponse:
        """단계 · 조건을 지날 때마다 남는 종목 수의 하루 평균을 표본 프레임에서 읽는다.

        단계별 수는 실행 계획 프레임의 후보 사유에서, 조건별 수는 팩터 평가기의 판정 노드 값에서
        읽는다. 프레임이 많으면 기간에 고르게 뽑은 표본만 평균한다.

        Raises:
            InvalidPortfolioRequestError: 전략 문서가 검증을 통과하지 못할 때.
            StrategyTraceCancelledError: 호출자가 취소했을 때.
        """
        spec, provenance = self._resolve_source(request.strategy_source)
        _raise_if_cancelled(cancelled)
        validation = validate_strategy(spec)
        if not validation.valid:
            raise InvalidPortfolioRequestError(validation)
        environment = require_environment(
            request.environment, requested_by=f"strategy.selection_funnel({spec.title!r})"
        )
        composites = composite_factors(spec)
        condition_factor = composites[0] if len(composites) == 1 else None
        condition_ids = (
            () if condition_factor is None else product_condition_node_ids(condition_factor.graph)
        )
        selections = (
            {
                condition_factor.factor_id: TraceSelection(
                    node_ids=condition_ids, max_rows=request.MAX_CONDITION_ROWS
                )
            }
            if condition_factor is not None and condition_ids
            else {}
        )
        try:
            pipeline = self._portfolio_design.run_pipeline(
                PortfolioPreviewRequest(
                    spec, environment=environment, parameter_values=request.parameter_values
                ),
                options=PortfolioPipelineOptions(
                    series_selections=selections,
                    series_signal_sample=request.CONDITION_FRAME_SAMPLE,
                    require_engine_compatible=True,
                ),
                cancelled=cancelled,
            )
        except InvalidPortfolioTraceSelectionError as error:
            raise InvalidStrategyTraceRequestError(str(error)) from error
        except TraceObservationCapabilityError as error:
            raise StrategyTraceCapabilityError(error.capability, str(error)) from error
        except PortfolioPipelineCancelledError as error:
            raise StrategyTraceCancelledError(str(error)) from error
        _raise_if_cancelled(cancelled)
        tape = pipeline.preview.tape
        provenance = _executed_provenance(
            request.strategy_source, spec, provenance, tape.strategy_hash
        )
        sampled = evenly_spaced(tape.frames, request.FRAME_SAMPLE)
        funnels = []
        for frame in sampled:
            _raise_if_cancelled(cancelled)
            funnels.append(selection_funnel(frame.candidates))
        trace = next(
            (record.trace for record in pipeline.factor_evaluations if record.trace is not None),
            None,
        )
        # 행 상한에 걸린 계열은 일부 종목만 담겨 통과 수가 틀린다 — 조건별 수를 싣지 않는다.
        conditions, condition_frames, condition_base = (
            ((), 0, None)
            if trace is None or trace.truncated
            else _condition_passes(tape.frames, trace, condition_ids, cancelled=cancelled)
        )
        return SelectionFunnelResponse(
            strategy=provenance,
            data_snapshot_id=pipeline.data_snapshot_id,
            target_tape_hash=tape.tape_hash,
            frame_count=len(tape.frames),
            sampled_frames=len(sampled),
            holds_positions=exit_rules_enabled(spec),
            stages=None
            if not funnels
            else SelectionFunnelAverage(
                universe=fmean(item.universe for item in funnels),
                filtered=fmean(item.filtered for item in funnels),
                scored=fmean(item.scored for item in funnels),
                above_threshold=fmean(item.above_threshold for item in funnels),
                selected=fmean(item.selected for item in funnels),
            ),
            condition_factor_id=(
                condition_factor.factor_id if condition_factor is not None and conditions else None
            ),
            condition_sampled_frames=condition_frames,
            condition_base=condition_base if conditions else None,
            conditions=conditions,
        )

    def _resolve_source(
        self, source: StrategySource
    ) -> tuple[StrategySpec, StrategyProvenance | None]:
        if isinstance(source, SavedRevisionReference):
            try:
                record = self._strategy_repository.get(source.strategy_id, source.revision)
            except StrategyNotFoundError as error:
                raise StrategyTraceSourceNotFoundError(
                    "saved strategy revision not found for trace — "
                    f"strategy_id={source.strategy_id} revision={source.revision}"
                ) from error
            if record.requires_upgrade:
                raise StrategyTraceSourceRequiresUpgradeError(
                    "saved strategy revision is frozen under a retired schema version and must "
                    "be upgraded and saved again before it can be traced — "
                    f"strategy_id={source.strategy_id} revision={source.revision} "
                    f"schema_version={record.spec.identity.schema_version}"
                )
            if record.spec_hash != source.expected_spec_hash:
                raise StaleStrategyTraceSourceError(
                    "saved strategy revision hash mismatch for trace — "
                    f"strategy_id={source.strategy_id} revision={source.revision} "
                    f"expected={source.expected_spec_hash} actual={record.spec_hash}"
                )
            return record.spec, StrategyProvenance(
                kind=StrategySourceKind.SAVED_REVISION,
                spec_hash=record.spec_hash,
                schema_version=record.spec.identity.schema_version,
                strategy_id=record.strategy_id,
                revision=record.revision,
                source_hash=record.source.source_hash if record.source else None,
            )
        if not isinstance(source, InlineDraft):  # pragma: no cover - union invariant
            raise TypeError(f"unsupported trace source — type={type(source).__name__}")
        # Hash only after the truthful pipeline's validation succeeds. Its TargetTape owns the
        # canonical strategy hash, preventing non-finite user values from escaping as a 500 here.
        return source.spec, None


def _executed_provenance(
    source: StrategySource,
    spec: StrategySpec,
    provenance: StrategyProvenance | None,
    executed_hash: str,
) -> StrategyProvenance:
    """실행한 문서의 출처를 확정한다. 초안의 해시는 파이프라인이 만든 실행 계획의 값이다."""
    if provenance is None:
        if not isinstance(source, InlineDraft):  # pragma: no cover - resolver invariant
            raise RuntimeError("inline trace lost its resolved source")
        return StrategyProvenance(
            kind=StrategySourceKind.INLINE_DRAFT,
            spec_hash=executed_hash,
            schema_version=spec.identity.schema_version,
            source_hash=source.source_hash,
        )
    if provenance.spec_hash != executed_hash:
        raise RuntimeError(
            "saved strategy repository hash differs from the executed StrategySpec — "
            f"stored={provenance.spec_hash!r} executed={executed_hash!r}"
        )
    return provenance


def _condition_passes(
    frames: tuple[TargetFrame, ...],
    trace: FactorTrace,
    condition_ids: tuple[str, ...],
    *,
    cancelled: Callable[[], bool],
) -> tuple[tuple[ConditionPassAverage, ...], int, float | None]:
    """조건을 차례로 지날 때마다 남는 종목 수의 프레임 평균 · 읽은 프레임 수 · 출발 수.

    출발 수는 같은 프레임에서 거르기를 지난 종목의 평균이다(조건을 보기 전).

    조건 값은 평가기가 낸 판정 노드 값이다. 참이 아닌 값(거짓 · 결측)은 통과가 아니다.
    """
    passed_by_node: dict[str, dict[date, set[str]]] = {node_id: {} for node_id in condition_ids}
    for node in trace.nodes:
        _raise_if_cancelled(cancelled)
        by_date = passed_by_node.get(node.node_id)
        if by_date is None:
            continue
        for value in node.values:
            if value.value is True:
                by_date.setdefault(value.as_of, set()).add(value.security_id)
    traced_dates = {value.as_of for node in trace.nodes for value in node.values}
    totals = [0] * len(condition_ids)
    base_total = 0
    frame_count = 0
    for frame in frames:
        if frame.signal_as_of not in traced_dates:
            continue
        _raise_if_cancelled(cancelled)
        frame_count += 1
        alive = {item.security_id for item in frame.candidates if passed_filters(item)}
        base_total += len(alive)
        for index, node_id in enumerate(condition_ids):
            alive &= passed_by_node[node_id].get(frame.signal_as_of, set())
            totals[index] += len(alive)
    if frame_count == 0:
        return (), 0, None
    return (
        tuple(
            ConditionPassAverage(node_id, total / frame_count)
            for node_id, total in zip(condition_ids, totals, strict=True)
        ),
        frame_count,
        base_total / frame_count,
    )


def _series_points(node: NodeTrace, start: date) -> tuple[SecuritySeriesPoint, ...]:
    """한 노드의 날짜별 값. 측정 구간 앞의 워밍업 세션은 계산 입력일 뿐 보여 줄 날이 아니다."""
    return tuple(
        # 필드 · 수준 시계열 노드의 값은 숫자다. 불리언은 나올 수 없다.
        SecuritySeriesPoint(value.as_of, None if value.value is None else float(value.value))
        for value in node.values
        if value.as_of >= start
    )


def _security_decisions(
    frames: tuple[TargetFrame, ...],
    security_id: str,
    *,
    cancelled: Callable[[], bool],
) -> tuple[SecuritySeriesDecision, ...]:
    """프레임마다 이 종목의 판정을 읽는다. 진입 · 청산은 목표에 있고 없음이 바뀐 프레임이다."""
    decisions: list[SecuritySeriesDecision] = []
    was_held = False
    for frame in frames:
        _raise_if_cancelled(cancelled)
        held = any(target.security_id == security_id for target in frame.targets)
        candidate = next(
            (item for item in frame.candidates if item.security_id == security_id), None
        )
        change = None
        if held and not was_held:
            change = SecuritySeriesChange.ENTRY
        elif was_held and not held:
            change = SecuritySeriesChange.EXIT
        decisions.append(
            SecuritySeriesDecision(
                signal_as_of=frame.signal_as_of,
                execution_on=frame.execution_on,
                held=held,
                change=change,
                eligible=None if candidate is None else candidate.eligible,
                selected=None if candidate is None else candidate.selected,
                rank=None if candidate is None else candidate.rank,
                exclusion_reasons=() if candidate is None else candidate.exclusion_reasons,
            )
        )
        was_held = held
    return tuple(decisions)


def _raw_projection(
    observations: tuple[RawObservation, ...],
    request: StrategyTraceRequest,
    *,
    as_of: date,
    cancelled: Callable[[], bool] = lambda: False,
) -> tuple[tuple[RawStrategyTraceRow, ...], bool]:
    if not request.include_raw:
        return (), False
    security_ids = set(request.security_ids)
    rows: list[RawStrategyTraceRow] = []
    for observation_index, observation in enumerate(observations):
        if observation_index % 128 == 0:
            _raise_if_cancelled(cancelled)
        if observation.as_of != as_of or observation.security_id not in security_ids:
            continue
        for field_index, field in enumerate(
            sorted(observation.fields, key=lambda item: item.field_id)
        ):
            if field_index % 128 == 0:
                _raise_if_cancelled(cancelled)
            if len(rows) > MAX_RAW_ROWS:
                break
            rows.append(
                RawStrategyTraceRow(
                    as_of=observation.as_of,
                    security_id=observation.security_id,
                    field_id=field.field_id,
                    value=field.value,
                    available_date=field.available_date,
                    kind=field.kind,
                )
            )
        if len(rows) > MAX_RAW_ROWS:
            break
    return tuple(rows[:MAX_RAW_ROWS]), len(rows) > MAX_RAW_ROWS


def _target_projection(
    frames: tuple[TargetFrame, ...],
    as_of: date,
    security_ids: set[str],
    construction_trace: PortfolioConstructionTrace | None,
    securities: Callable[[], tuple[SecurityRef, ...]],
    *,
    cancelled: Callable[[], bool] = lambda: False,
) -> tuple[StrategyTargetTrace | None, StrategyTraceSummary | None]:
    """요청 종목의 대상 추적과 프레임 요약. 이름은 선정 종목이 있을 때만 `securities` 로 찾는다."""
    _raise_if_cancelled(cancelled)
    frame = next((item for item in frames if item.signal_as_of == as_of), None)
    if frame is None:
        return None, None
    if construction_trace is None or construction_trace.signal_as_of != as_of:
        raise RuntimeError(
            f"portfolio compiler omitted the requested construction trace — as_of={as_of}"
        )
    targets = []
    for index, item in enumerate(frame.targets):
        if index % 128 == 0:
            _raise_if_cancelled(cancelled)
        if item.security_id in security_ids:
            targets.append(item)
    candidates = []
    for index, item in enumerate(frame.candidates):
        if index % 128 == 0:
            _raise_if_cancelled(cancelled)
        if item.security_id in security_ids:
            candidates.append(item)
    names = {ref.security_id: ref for ref in securities()} if frame.targets else {}
    return StrategyTargetTrace(
        signal_as_of=frame.signal_as_of,
        execution_on=frame.execution_on,
        targets=tuple(targets),
        candidates=tuple(candidates),
        construction=tuple(
            item for item in construction_trace.candidates if item.security_id in security_ids
        ),
    ), StrategyTraceSummary(
        signal_as_of=frame.signal_as_of,
        execution_on=frame.execution_on,
        counts=construction_trace.summary,
        targets=tuple(
            StrategyTraceSummaryTarget(position=item, security=names.get(item.security_id))
            for item in sorted(frame.targets, key=_summary_order)
        ),
    )


def _summary_order(target: TargetPosition) -> tuple[bool, int, str]:
    """선정 종목 표의 순서: 순위 순, 이 프레임에 순위가 없는 보유 종목은 뒤."""
    return target.rank is None, target.rank or 0, target.security_id


def _raise_if_cancelled(cancelled: Callable[[], bool]) -> None:
    if cancelled():
        raise StrategyTraceCancelledError("strategy trace was cancelled")
