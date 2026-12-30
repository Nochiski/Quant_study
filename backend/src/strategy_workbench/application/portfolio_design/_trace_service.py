"""Saved/draft strategy resolution and bounded projection over the truthful portfolio pipeline."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

from strategy_workbench.application.strategy_design.facade.ports import (
    StrategyNotFoundError,
    StrategyRepositoryPort,
)
from strategy_workbench.domain.backtest.facade.environment import require_environment
from strategy_workbench.domain.equity.facade.research_data import SecurityRef
from strategy_workbench.domain.factor.facade.trace import TraceSelection
from strategy_workbench.domain.portfolio.facade.construction import (
    PortfolioConstructionTrace,
    PortfolioTraceSelection,
    TargetFrame,
    TargetPosition,
)
from strategy_workbench.domain.strategy.facade.provenance import (
    InlineDraft,
    SavedRevisionReference,
    StrategyProvenance,
    StrategySourceKind,
)
from strategy_workbench.domain.strategy.facade.specification import (
    FactorDirection,
    StrategySpec,
)
from strategy_workbench.domain.strategy.facade.validation import validate_strategy

from ._models import PortfolioPipelineOptions, PortfolioPreviewRequest
from ._service import (
    InvalidPortfolioRequestError,
    InvalidPortfolioTraceSelectionError,
    PortfolioDesignService,
    PortfolioPipelineCancelledError,
    TraceObservationCapabilityError,
)
from ._trace_models import (
    RawStrategyTraceRow,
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
        spec, provenance = self._resolve(request)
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
        if provenance is None:
            source = request.strategy_source
            if not isinstance(source, InlineDraft):  # pragma: no cover - resolver invariant
                raise RuntimeError("inline trace lost its resolved source")
            provenance = StrategyProvenance(
                kind=StrategySourceKind.INLINE_DRAFT,
                spec_hash=pipeline.preview.tape.strategy_hash,
                schema_version=spec.identity.schema_version,
                source_hash=source.source_hash,
            )
        elif provenance.spec_hash != pipeline.preview.tape.strategy_hash:
            raise RuntimeError(
                "saved strategy repository hash differs from the executed StrategySpec — "
                f"stored={provenance.spec_hash!r} executed={pipeline.preview.tape.strategy_hash!r}"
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

    def _resolve(
        self, request: StrategyTraceRequest
    ) -> tuple[StrategySpec, StrategyProvenance | None]:
        source = request.strategy_source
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
