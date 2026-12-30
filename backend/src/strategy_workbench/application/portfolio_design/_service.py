"""Portfolio design use case: the truthful preview pipeline (WORKFLOW P1.5-04).

    raw PIT observations (adapter)  ─▶  FactorGraph evaluation per factor (domain.factor)
                                   ─▶  PortfolioObservation with *evaluated* factor values
                                   ─▶  compile_target_tape (domain.portfolio)

Factor values in every CandidateDecision are FactorGraph outputs; the composite score is the
weighted, direction-signed sum the portfolio compiler derives from them. Backtest runs consume the
same TargetTape, so preview and backtest cannot diverge. No adapter is allowed to invent factor
values.

PIT enforcement is owned here, and it covers *dated* values only: a raw field published after its
`as_of` is an adapter contract violation and raises `LookAheadViolationError` (fail-closed, loud).
Each factor value carries the latest publication date among the fields its plan reads, so the
portfolio compiler's FUTURE_DATA guard stays meaningful. `universe_member` and `sector_id` have no
publication date, so no guard here or downstream can catch a retroactive membership or sector
change; the observation adapter owns their as_of vintage (D-006).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping, Sized
from dataclasses import dataclass, replace
from datetime import date
from typing import TypeVar

from strategy_workbench.application.factor_research.facade.ports import (
    FactorMetadataPort,
    FactorMetadataSnapshot,
)
from strategy_workbench.domain.backtest.facade.environment import (
    RunEnvironment,
    require_environment,
)
from strategy_workbench.domain.equity.facade.research_data import CellKind, DataLoadStatus
from strategy_workbench.domain.factor.facade.evaluation import (
    FactorFieldValue,
    FactorObservation,
    FactorValue,
    NonFiniteFactorCalculationError,
    evaluate_factor_graph,
)
from strategy_workbench.domain.factor.facade.expression import (
    FILLING_MISSING_POLICIES,
    MissingPolicy,
    NodeValueType,
)
from strategy_workbench.domain.factor.facade.planning import (
    FactorExecutionPlan,
    InvalidFactorGraphError,
    ResolvedFactorParameter,
    compile_factor_plan,
)
from strategy_workbench.domain.factor.facade.trace import (
    FactorTrace,
    evaluate_factor_graph_with_trace,
)
from strategy_workbench.domain.factor.facade.validation import (
    FactorValidationSeverity,
)
from strategy_workbench.domain.factor.facade.validation import (
    required_field_ids as factor_required_field_ids,
)
from strategy_workbench.domain.portfolio.facade.construction import (
    ExitPriceNotPositiveError,
    NonFinitePortfolioCalculationError,
    PortfolioConstructionTrace,
    PortfolioFactorValue,
    PortfolioFieldValue,
    PortfolioObservation,
    PortfolioRebalanceSchedule,
    compile_rebalance_schedule,
    compile_target_tape,
    compile_target_tape_with_trace,
)
from strategy_workbench.domain.strategy.facade.constraints import expression_code
from strategy_workbench.domain.strategy.facade.specification import (
    InvalidParameterValueError,
    ParameterValue,
    StrategySpec,
    exit_rules_enabled,
    resolve_parameter_values,
)
from strategy_workbench.domain.strategy.facade.validation import (
    StrategyValidation,
    ValidationSeverity,
    exit_missing_policy_issue,
    exit_price_issue,
    semantic_issue,
    validate_strategy,
)

from ._models import (
    EngineCompatibility,
    PortfolioPipelineOptions,
    PortfolioPreview,
    PortfolioPreviewRequest,
    PortfolioStartingHolding,
    evenly_spaced,
)
from .ports.outgoing.engine_portfolio import EnginePortfolioPort
from .ports.outgoing.raw_observations import (
    CancellableRawObservationPort,
    ProgressReportingRawObservationPort,
    RawFieldValue,
    RawObservation,
    RawObservationContractViolation,
    RawObservationPort,
    RawObservationQuery,
    RawObservationSet,
)

_T = TypeVar("_T")
_CHECKPOINT_BATCH = 256

PipelineProgress = Callable[[float, str], None]
"""파이프라인 안의 완료 비율(0~1, 단조 증가)과 사람이 읽는 현재 작업 설명을 받는 콜백."""

# 파이프라인 진행 구간 경계. 실데이터(4년, 팩터 1개) 실측 시간 비율을 따른다(이슈 #162).
# 화면은 정수 % 만 바뀌므로 구간 폭이 실제 시간에 비례해야 긴 구간에서도 막대가 고르게 오른다.
# 실측 비율: 원시 로딩 약 17%, 재검증 약 2.5%, 팩터 입력 변환 약 8%, 팩터 평가 약 59%,
# 포트폴리오 관측 약 10%, TargetTape 컴파일 약 3.5%.
_PROGRESS_RAW_LOADED = 0.171
_PROGRESS_VALIDATED = 0.196
_PROGRESS_FACTOR_INPUTS = 0.197
_PROGRESS_FACTORS_START = 0.279
_PROGRESS_FACTORS_END = 0.87
_PROGRESS_COMPILE = 0.966


def _resolve_pipeline_parameters(
    spec: StrategySpec,
    requested: Mapping[str, ParameterValue],
    options: Mapping[str, ParameterValue],
) -> dict[str, ParameterValue]:
    """공개 요청과 기존 내부 옵션을 한 관문에서 해소한다. 모순된 두 입력은 덮어쓰지 않는다."""
    resolved = resolve_parameter_values(spec.parameters, requested)
    if not options:
        return resolved
    legacy = resolve_parameter_values(spec.parameters, options)
    if requested and resolved != legacy:
        parameter_id = next(key for key in resolved if resolved[key] != legacy[key])
        raise InvalidParameterValueError(
            parameter_id,
            "공개 요청과 내부 옵션의 파라미터 값이 다릅니다 — "
            f"parameter_id={parameter_id} request={resolved[parameter_id]!r} "
            f"options={legacy[parameter_id]!r}",
        )
    return legacy


def _no_progress(fraction: float, message: str) -> None:
    return None


class InvalidPortfolioRequestError(ValueError):
    def __init__(self, validation: StrategyValidation) -> None:
        super().__init__("portfolio preview requires a valid StrategySpec")
        self.validation = validation


def _non_finite_rejection(
    path: str, error: Exception, node_id: str | None = None
) -> InvalidPortfolioRequestError:
    # 계산 예외의 원문(영문)은 문장 뒤 기계 디테일로만 싣는다(error-messages.md, #357 C-P3-17).
    issue = semantic_issue(
        "strategy.expression.calculation_non_finite",
        path,
        "계산 중에 NaN·무한대가 나와 결과를 만들 수 없습니다. 값이 넘칠 만큼 큰 곱셈·나눗셈이 "
        f"없는지 확인하세요 — {error}",
        node_id=node_id,
    )
    return InvalidPortfolioRequestError(StrategyValidation(valid=False, issues=(issue,)))


class RawObservationUnavailableError(RuntimeError):
    """The observation source could not serve the query (unknown universe/field, no data)."""

    def __init__(self, status: DataLoadStatus, detail: str | None) -> None:
        super().__init__(f"raw observations unavailable — status={status.value} detail={detail}")
        self.status = status
        self.detail = detail


class RawObservationContractError(RuntimeError):
    """The observation adapter answered outside its declared contract.

    Fail-loud on purpose and deliberately not mapped to an HTTP status: a contract violation is an
    adapter bug, not a user input error, and answering 4xx would let a wrong tape look accepted.
    """


class LookAheadViolationError(RawObservationContractError):
    """An adapter returned a field published after the observation date (contract bug)."""


class PortfolioSnapshotMismatchError(RawObservationContractError):
    """Factor contracts and raw values came from different dataset snapshots."""

    def __init__(self, *, expected: str, actual: str) -> None:
        super().__init__(
            "portfolio metadata/raw observation snapshot mismatch ??"
            f"expected_data_snapshot_id={expected!r} actual_data_snapshot_id={actual!r}"
        )
        self.expected = expected
        self.actual = actual


class IncompatiblePortfolioRequestError(ValueError):
    """The selected execution engine cannot implement this strategy."""

    def __init__(self, compatibility: EngineCompatibility) -> None:
        super().__init__("strategy exceeds engine capabilities")
        self.compatibility = compatibility


class PortfolioPipelineCancelledError(RuntimeError):
    """Cooperative cancellation observed between bounded pipeline stages."""


class InvalidPortfolioTraceSelectionError(ValueError):
    """The requested factor/node projection is not in the compiled execution plan."""


class TraceObservationCapabilityError(RuntimeError):
    """The configured raw source cannot provide a cooperatively cancellable trace."""

    capability = "raw_observation.cancellation"

    def __init__(self, adapter_type: str) -> None:
        super().__init__(
            "raw observation adapter lacks the cancellable trace capability — "
            f"capability={self.capability!r} adapter_type={adapter_type!r}"
        )
        self.adapter_type = adapter_type


@dataclass(frozen=True)
class FactorEvaluationRecord:
    """One factor's plan and evaluated values, kept for parity checks and the debug trace."""

    factor_id: str
    plan: FactorExecutionPlan
    values: tuple[FactorValue, ...]
    trace: FactorTrace | None = None


@dataclass(frozen=True, eq=False)
class _PreparedPipeline:
    """관측 데이터를 읽기 전에 확정되는 파이프라인 입력(엔진 판정·필드 메타데이터·실행 플랜).

    `plans` 가 dict 라 frozen 이 만드는 `__hash__` 가 깨지므로 `eq=False`(비교·해시 용도 없음).
    """

    engine: EngineCompatibility
    metadata: FactorMetadataSnapshot
    plans: dict[str, FactorExecutionPlan]
    # 문서 검증 뒤에 해소한 실행 설정. 호출자가 브리지를 다시 부르지 않게 같이 돌려준다.
    environment: RunEnvironment
    parameter_values: dict[str, ParameterValue]

    @property
    def history_sessions(self) -> int:
        """원시 관측 질의가 시작일 앞에서 읽는 워밍업 세션 수.

        플랜은 as_of 를 세고 포트는 시작일 앞의 세션만 센다.
        """
        return max((plan.minimum_history_sessions - 1 for plan in self.plans.values()), default=0)


@dataclass(frozen=True)
class PortfolioPreflight:
    """데이터를 읽지 않는 사전 검사(`preflight`)의 답."""

    engine: EngineCompatibility
    # 아래 셋은 run 메모리 예약치의 입력이다(run-worker spec D8). 원시 관측 질의가 시작일 앞에서
    # 읽을 워밍업 세션 수, 그 질의가 읽을 원천 필드 수, 팩터 실행 계획의 단계(노드) 수 합.
    history_sessions: int
    field_count: int
    factor_steps: int


@dataclass(frozen=True)
class PortfolioPipelineResult:
    data_snapshot_id: str
    factor_evaluations: tuple[FactorEvaluationRecord, ...]
    raw_observations: tuple[RawObservation, ...]
    observations: tuple[PortfolioObservation, ...]
    construction_trace: PortfolioConstructionTrace | None
    preview: PortfolioPreview
    # 원시 관측을 읽은 세션 수(측정 구간 + 워밍업)와 필드 수. run 메모리 로그용이다(spec D8).
    raw_sessions: int
    raw_fields: int


class PortfolioDesignService:
    def __init__(
        self,
        observation_source: RawObservationPort,
        engine_portfolio: EnginePortfolioPort,
        *,
        factor_metadata: FactorMetadataPort,
        factor_registry_version: str,
    ) -> None:
        self._observation_source = observation_source
        self._engine_portfolio = engine_portfolio
        self._factor_metadata = factor_metadata
        self._factor_registry_version = factor_registry_version

    def preview(self, request: PortfolioPreviewRequest) -> PortfolioPreview:
        return self.run_pipeline(request).preview

    def preflight(self, request: PortfolioPreviewRequest) -> PortfolioPreflight:
        """관측 데이터를 읽지 않고 끝나는 검사만 돌려 엔진 호환성과 워밍업 세션 수를 답한다.

        `run_pipeline` 의 앞부분(스펙 검증·엔진 판정·팩터 메타데이터·실행 플랜·출력 타입/저장 참조
        거부)과 같은 `_prepare` 를 타므로, 여기서 예외 없이 끝난 스펙이 그 앞부분에서 예외로
        거부되는 일은 없다. 엔진 호환성만은 예외가 아니라 반환값으로 답하므로 호출자가
        `.compatible` 을 검사해야 한다. 원시 관측 로딩과 TargetTape 컴파일은 하지 않으므로 응답
        시간이 데이터 구간·유니버스 크기에 비례하지 않는다 — 백테스트 시작 요청이 즉시 202 를
        돌려주기 위한 사전 검사다(이슈 #158). 데이터에 의존하는 실패(관측 부재·계약 위반·스냅샷
        불일치·비유한 계산)는 여기서 잡히지 않는다.

        **`request.environment` 를 읽는다.** 1.2 부터 참여율(엔진 능력)과 결측 정책(플랜)이
        실행 설정의 값이라 문서만으로는 같은 판정을 낼 수 없다. 그래서 실행 설정이 없으면 여기서도
        코드화된 진단으로 거절한다 — 해소 단계가 사라져(문서 브리지 없음) `start()` 와 `_run` 이
        서로 다른 값을 넘길 여지 자체가 없다(P2-03 결정 항목 종결).
        """

        # 엔진 호환성만은 값으로 돌려주는 계약이므로 기본값이 바뀌어도 예외 경로로 새지 않게
        # 명시한다. 문서·실행 설정 오류는 위 docstring 대로 예외다.
        options = PortfolioPipelineOptions(require_engine_compatible=False)
        prepared = self._prepare(
            request.spec,
            options,
            request.environment,
            requested_parameters=request.parameter_values,
        )
        return PortfolioPreflight(
            engine=prepared.engine,
            history_sessions=prepared.history_sessions,
            field_count=len(_required_field_ids(request.spec, prepared.plans)),
            factor_steps=sum(len(plan.steps) for plan in prepared.plans.values()),
        )

    def run_pipeline(
        self,
        request: PortfolioPreviewRequest,
        *,
        options: PortfolioPipelineOptions | None = None,
        cancelled: Callable[[], bool] = lambda: False,
        progress: PipelineProgress = _no_progress,
    ) -> PortfolioPipelineResult:
        """스펙을 검증하고 원시 관측에서 TargetTape 까지 만든다.

        `progress` 는 원시 로딩 시작(0)부터 컴파일 완료(1)까지 단조 증가하는 비율을 받는다.
        팩터 평가 구간은 팩터마다 같은 몫으로 나누고 그 안에서는 평가기의 노드·종목 단위 진행을
        따른다. 보고 빈도는 조절하지 않는다 — 이벤트로 남길지는 호출자가 정한다.
        """
        pipeline_options = options or PortfolioPipelineOptions()

        def checkpoint() -> None:
            _raise_if_cancelled(cancelled)

        spec = request.spec
        # 브리지는 `_prepare` 안에서 `validate_strategy` 뒤에 돈다 — 잘못된 문서는 코드화된
        # 진단으로 거절되어야 하고, 그 판정의 owner 는 validator 다. 플랜이 결측 정책을
        # 인자로 받으므로(P2-02) 해소한 실행 설정을 `_prepare` 가 돌려준다.
        prepared = self._prepare(
            spec,
            pipeline_options,
            request.environment,
            requested_parameters=request.parameter_values,
            checkpoint=checkpoint,
        )
        environment = prepared.environment
        engine = prepared.engine
        metadata = prepared.metadata
        plans = prepared.plans
        raw_query = RawObservationQuery(
            market=environment.market.value,
            universe_id=environment.universe_id,
            start=environment.start,
            end=environment.end,
            field_ids=_required_field_ids(spec, plans),
            history_sessions_before_start=prepared.history_sessions,
        )
        progress(0.0, "Loading raw observations")
        try:
            if isinstance(self._observation_source, ProgressReportingRawObservationPort):
                raw = self._observation_source.load_raw_observations_reporting(
                    raw_query,
                    checkpoint=checkpoint,
                    progress=lambda fraction: progress(
                        fraction * _PROGRESS_RAW_LOADED, "Loading raw observations"
                    ),
                )
            elif isinstance(self._observation_source, CancellableRawObservationPort):
                raw = self._observation_source.load_raw_observations_cancellable(
                    raw_query, checkpoint=checkpoint
                )
            else:
                raw = self._observation_source.load_raw_observations(raw_query)
            progress(_PROGRESS_RAW_LOADED, "Validating raw observations")
            # Normal construction already validates the immutable value. Recheck at the consumer
            # boundary so a foreign/stale adapter cannot bypass the current port contract.
            raw.validate_contract(
                checkpoint=checkpoint,
                progress=lambda fraction: progress(
                    _between(_PROGRESS_RAW_LOADED, _PROGRESS_VALIDATED, fraction),
                    "Validating raw observations",
                ),
            )
        except RawObservationContractViolation as error:
            raise RawObservationContractError(str(error)) from error
        checkpoint()
        if not raw.ok:
            raise RawObservationUnavailableError(raw.status, raw.detail)
        if raw.data_snapshot_id != metadata.data_snapshot_id:
            raise PortfolioSnapshotMismatchError(
                expected=metadata.data_snapshot_id,
                actual=raw.data_snapshot_id,
            )
        _reject_sessions_outside_run_range(raw, environment, checkpoint=checkpoint)
        schedule = compile_rebalance_schedule(spec, raw.sessions, checkpoint=checkpoint)
        pipeline_options = _resolve_default_trace_date(pipeline_options, schedule)
        pipeline_options = _resolve_series_signal_sample(pipeline_options, schedule)
        _validate_loaded_trace_scope(
            pipeline_options,
            raw,
            first_signal_as_of=schedule.first_signal_as_of,
            checkpoint=checkpoint,
        )
        checkpoint()
        progress(_PROGRESS_FACTOR_INPUTS, "Preparing factor inputs")
        factor_cells: _SharedCells[FactorFieldValue] = {}
        factor_observations = tuple(
            _to_factor_observation(item, cells=factor_cells)
            for item in _reported(
                raw.observations,
                checkpoint,
                lambda fraction: progress(
                    _between(_PROGRESS_FACTOR_INPUTS, _PROGRESS_FACTORS_START, fraction),
                    "Preparing factor inputs",
                ),
            )
        )
        del factor_cells
        parameters = tuple(
            ResolvedFactorParameter(parameter_id, value)
            for parameter_id, value in prepared.parameter_values.items()
        )
        evaluations: list[FactorEvaluationRecord] = []
        factor_count = max(len(spec.factors), 1)
        for factor_index, factor in enumerate(spec.factors):
            checkpoint()
            factor_message = (
                f"Evaluating factor {factor.factor_id} ({factor_index + 1}/{len(spec.factors)})"
            )
            progress(
                _between(
                    _PROGRESS_FACTORS_START, _PROGRESS_FACTORS_END, factor_index / factor_count
                ),
                factor_message,
            )

            def report_factor(
                fraction: float, index: int = factor_index, message: str = factor_message
            ) -> None:
                # 팩터 경계를 (index + fraction) / count 한 식으로 계산해 다음 팩터 시작값과 같은
                # float 가 되게 한다. 누적 덧셈은 팩터 3·6개에서 1ulp 역행했다(리뷰 P3-2).
                progress(
                    _between(
                        _PROGRESS_FACTORS_START,
                        _PROGRESS_FACTORS_END,
                        (index + fraction) / factor_count,
                    ),
                    message,
                )

            trace = None
            # 기준일 추적이면 그 범위, 기간 계열이면 그 팩터의 범위. 둘 다 아니면 값만 낸다.
            selection = (
                pipeline_options.trace_selection
                if factor.factor_id == pipeline_options.trace_factor_id
                else pipeline_options.series_selections.get(factor.factor_id)
            )
            try:
                if selection is not None:
                    evaluation, trace = evaluate_factor_graph_with_trace(
                        factor.graph,
                        observations=factor_observations,
                        missing=environment.missing,
                        parameters=parameters,
                        selection=selection,
                        checkpoint=checkpoint,
                        progress=report_factor,
                    )
                else:
                    evaluation = evaluate_factor_graph(
                        factor.graph,
                        observations=factor_observations,
                        missing=environment.missing,
                        parameters=parameters,
                        checkpoint=checkpoint,
                        progress=report_factor,
                    )
            except NonFiniteFactorCalculationError as error:
                node_index = next(
                    index
                    for index, node in enumerate(factor.graph.nodes)
                    if node.node_id == error.node_id
                )
                raise _non_finite_rejection(
                    f"factors.{factor_index}.graph.nodes.{node_index}", error, error.node_id
                ) from error
            evaluations.append(
                FactorEvaluationRecord(
                    factor_id=factor.factor_id,
                    plan=plans[factor.factor_id],
                    values=evaluation.values,
                    trace=trace,
                )
            )
        evaluation_records = tuple(evaluations)
        # 팩터 입력은 평가에만 쓴다. 쥐고 있으면 포트폴리오 관측·컴파일 동안 관측 행마다 한 벌이
        # 더 살아 최대 메모리가 커진다(5년 실데이터 run 메모리 부족).
        del factor_observations
        checkpoint()
        progress(_PROGRESS_FACTORS_END, "Building portfolio observations")
        observations = _to_portfolio_observations(
            raw,
            evaluation_records,
            pipeline_options.starting_holdings,
            checkpoint=checkpoint,
            progress=lambda fraction: progress(
                _between(_PROGRESS_FACTORS_END, _PROGRESS_COMPILE, fraction),
                "Building portfolio observations",
            ),
        )
        checkpoint()
        progress(_PROGRESS_COMPILE, "Compiling target tape")

        def report_compile(fraction: float) -> None:
            progress(_between(_PROGRESS_COMPILE, 1.0, fraction), "Compiling target tape")

        try:
            if pipeline_options.construction_trace_selection is None:
                tape = compile_target_tape(
                    spec,
                    environment=environment,
                    data_snapshot_id=raw.data_snapshot_id,
                    sessions=raw.sessions,
                    observations=observations,
                    schedule=schedule,
                    checkpoint=checkpoint,
                    progress=report_compile,
                )
                construction_trace = None
            else:
                compiled = compile_target_tape_with_trace(
                    spec,
                    environment=environment,
                    data_snapshot_id=raw.data_snapshot_id,
                    sessions=raw.sessions,
                    observations=observations,
                    schedule=schedule,
                    trace_selection=pipeline_options.construction_trace_selection,
                    checkpoint=checkpoint,
                    progress=report_compile,
                )
                tape = compiled.tape
                construction_trace = compiled.trace
        except NonFinitePortfolioCalculationError as error:
            raise _non_finite_rejection("portfolio", error) from error
        except ExitPriceNotPositiveError as error:
            raise InvalidPortfolioRequestError(
                StrategyValidation(
                    valid=False, issues=(exit_price_issue(error.field_name, str(error)),)
                )
            ) from error
        # 현재 프로세스에서 실제 평가한 계획들의 판본이다. 평가 규칙 판본은 한 프로세스에 하나라
        # 모든 계획이 같아야 한다 — 다르거나 평가한 팩터가 없으면 출처를 지어내지 않고 실패한다.
        versions = {record.plan.evaluation_version for record in evaluation_records}
        if len(versions) != 1:
            raise RuntimeError(
                f"factor evaluation version must be unique per run — versions={sorted(versions)}"
            )
        tape = replace(tape, factor_evaluation_version=versions.pop())
        preview = PortfolioPreview(
            tape=tape,
            engine=engine,
            warnings=raw.warnings,
            parameter_values=prepared.parameter_values,
        )
        progress(1.0, "Target tape compiled")
        return PortfolioPipelineResult(
            data_snapshot_id=raw.data_snapshot_id,
            factor_evaluations=evaluation_records,
            raw_observations=raw.observations,
            observations=observations,
            construction_trace=construction_trace,
            preview=preview,
            raw_sessions=len(raw.history_sessions) + len(raw.sessions),
            raw_fields=len(raw_query.field_ids),
        )

    def _prepare(
        self,
        spec: StrategySpec,
        pipeline_options: PortfolioPipelineOptions,
        environment: RunEnvironment | None,
        *,
        checkpoint: Callable[[], None] = lambda: None,
        requested_parameters: Mapping[str, ParameterValue] | None = None,
    ) -> _PreparedPipeline:
        """파이프라인의 데이터 무관 앞부분. `preflight` 와 `run_pipeline` 이 같은 판정을 쓴다.

        실행 설정 확정도 여기서 한다: 문서 검증이 먼저고(코드화된 진단의 owner 는 validator),
        엔진 능력 판정은 `environment.participation_rate` 를, 플랜 컴파일은 `environment.missing`
        을 인자로 받아야 한다(P2-02·P2-03). 실행 설정이 없으면 domain 오류를 그대로
        올린다 — 백테스트 시작과 같은 접수 거절 코드로 나간다(#351).
        """

        _require_valid_strategy(spec)
        checkpoint()
        resolved = require_environment(
            environment, requested_by=f"portfolio.preview({spec.title!r})"
        )

        _reject_filling_missing_policy_with_exit_rules(spec, resolved.missing)
        parameter_values = _resolve_pipeline_parameters(
            spec, requested_parameters or {}, pipeline_options.parameter_values
        )
        engine = self._engine_portfolio.assess(spec, resolved)
        if pipeline_options.require_engine_compatible and not engine.compatible:
            raise IncompatiblePortfolioRequestError(engine)
        trace_requested = (
            pipeline_options.trace_selection is not None
            or pipeline_options.construction_trace_selection is not None
            or bool(pipeline_options.series_selections)
        )
        if trace_requested and not isinstance(
            self._observation_source, CancellableRawObservationPort
        ):
            raise TraceObservationCapabilityError(type(self._observation_source).__name__)

        metadata, plans = self._numeric_factor_plans(spec, resolved.missing)
        _validate_trace_selection(pipeline_options, plans)
        _reject_starting_holdings_with_exit_rules(spec, pipeline_options)
        checkpoint()
        return _PreparedPipeline(
            engine=engine,
            metadata=metadata,
            plans=plans,
            environment=resolved,
            parameter_values=parameter_values,
        )

    def _numeric_factor_plans(
        self, spec: StrategySpec, missing: MissingPolicy
    ) -> tuple[FactorMetadataSnapshot, dict[str, FactorExecutionPlan]]:
        """팩터 계획을 컴파일하고 숫자가 아닌 출력을 거절한다."""
        metadata = self._strategy_metadata(spec)
        plans = self._plans(spec, metadata, missing)
        _reject_non_numeric_factor_outputs(spec, plans)
        return metadata, plans

    def _strategy_metadata(self, spec: StrategySpec) -> FactorMetadataSnapshot:
        return self._factor_metadata.resolve_factor_fields(
            tuple(
                sorted(
                    {
                        field_id
                        for factor in spec.factors
                        for field_id in factor_required_field_ids(factor.graph)
                    }
                )
            )
        )

    def _plans(
        self,
        spec: StrategySpec,
        metadata: FactorMetadataSnapshot,
        missing: MissingPolicy,
    ) -> dict[str, FactorExecutionPlan]:
        parameter_ids = tuple(parameter.parameter_id for parameter in spec.parameters)
        plans: dict[str, FactorExecutionPlan] = {}
        issues = []
        for factor_index, factor in enumerate(spec.factors):
            try:
                plans[factor.factor_id] = compile_factor_plan(
                    factor.graph,
                    registry_version=self._factor_registry_version,
                    missing=missing,
                    fields=metadata.fields,
                    parameter_ids=parameter_ids,
                    require_field_metadata=True,
                )
            except InvalidFactorGraphError as error:
                issues.extend(
                    semantic_issue(
                        expression_code(factor_issue.code),
                        f"factors.{factor_index}.graph.{factor_issue.path}",
                        factor_issue.message,
                        severity=(
                            ValidationSeverity.ERROR
                            if factor_issue.severity is FactorValidationSeverity.ERROR
                            else ValidationSeverity.WARNING
                        ),
                        node_id=factor_issue.node_id,
                    )
                    for factor_issue in error.validation.issues
                )
        if issues:
            raise InvalidPortfolioRequestError(
                StrategyValidation(valid=False, issues=tuple(issues))
            )
        return plans


def _required_field_ids(
    spec: StrategySpec, plans: dict[str, FactorExecutionPlan]
) -> tuple[str, ...]:
    fields: set[str] = {rule.field_id for rule in spec.eligibility.rules}
    fields.update(
        field_id
        for field_id in (
            spec.portfolio.liquidity_field_id,
            spec.signal.regime_field_id,
            spec.risk.risk_field_id,
        )
        if field_id is not None
    )
    for plan in plans.values():
        fields.update(plan.required_field_ids)
    return tuple(sorted(fields))


def _validate_trace_selection(
    options: PortfolioPipelineOptions, plans: dict[str, FactorExecutionPlan]
) -> None:
    selections = dict(options.series_selections)
    if options.trace_factor_id is not None and options.trace_selection is not None:
        selections[options.trace_factor_id] = options.trace_selection
    for factor_id, selection in selections.items():
        plan = plans.get(factor_id)
        if plan is None:
            raise InvalidPortfolioTraceSelectionError(
                "trace references an unknown factor before observation loading — "
                f"factor_id={factor_id!r} available={sorted(plans)!r}"
            )
        reachable = {step.node_id for step in plan.steps}
        unknown = set(selection.node_ids or ()) - reachable
        if unknown:
            raise InvalidPortfolioTraceSelectionError(
                "trace references unknown or unreachable nodes before observation loading — "
                f"factor_id={factor_id!r} node_ids={sorted(unknown)!r}"
            )


def _reject_filling_missing_policy_with_exit_rules(
    spec: StrategySpec, missing: MissingPolicy
) -> None:
    """청산 규칙 구역이 활성이면 빈 팩터 값을 채우는 결측 처리를 받지 않는다.

    결측 처리는 문서의 모든 팩터 계획에 걸려, 청산 규칙이 값의 유무로 읽는 팩터(거래 판정 · 유지
    조건)까지 채운다. 미리보기 · 추적 · 백테스트 접수 · 실험이 모두 이 준비 단계를 지난다.
    """
    if exit_rules_enabled(spec) and missing in FILLING_MISSING_POLICIES:
        raise InvalidPortfolioRequestError(
            StrategyValidation(valid=False, issues=(exit_missing_policy_issue(missing.value),))
        )


def _reject_starting_holdings_with_exit_rules(
    spec: StrategySpec, options: PortfolioPipelineOptions
) -> None:
    """청산 규칙 구역이 활성이면 시작 보유를 받지 않는다 — 장부가 그 종목의 진입 기준가를 모른다."""
    held = [item.security_id for item in options.starting_holdings or () if item.weight != 0]
    if held and exit_rules_enabled(spec):
        raise InvalidPortfolioTraceSelectionError(
            "청산 규칙이 있는 전략은 시작 보유를 받지 않습니다. 보유 장부가 빈 상태에서 시작해 그 "
            "종목의 진입 기준가를 알 수 없습니다. 시작 보유를 비우세요: "
            f"security_ids={sorted(held)[:5]!r} count={len(held)}"
        )


def _resolve_default_trace_date(
    options: PortfolioPipelineOptions,
    schedule: PortfolioRebalanceSchedule,
) -> PortfolioPipelineOptions:
    """Resolve an omitted trace date through the compiler-owned executable schedule."""
    construction = options.construction_trace_selection
    if construction is None or construction.as_of is not None:
        return options
    resolved = schedule.resolve_signal_as_of(None)
    if resolved is None:
        raise InvalidPortfolioTraceSelectionError(
            "trace default date requires an executable TargetTape signal frame"
        )
    factor = options.trace_selection
    if factor is None:
        raise InvalidPortfolioTraceSelectionError(
            "trace default date requires a factor trace selection"
        )
    return replace(
        options,
        trace_selection=replace(factor, as_of=(resolved,)),
        construction_trace_selection=replace(construction, as_of=resolved),
    )


def _resolve_series_signal_sample(
    options: PortfolioPipelineOptions,
    schedule: PortfolioRebalanceSchedule,
) -> PortfolioPipelineOptions:
    """기간 계열의 날짜를 컴파일러가 소유한 신호일 가운데 고르게 뽑은 표본으로 좁힌다."""
    if options.series_signal_sample is None or not options.series_selections:
        return options
    sample = evenly_spaced(
        [signal for signal, _ in schedule.pairs], options.series_signal_sample
    )
    return replace(
        options,
        series_selections={
            factor_id: replace(selection, as_of=sample)
            for factor_id, selection in options.series_selections.items()
        },
    )


def _validate_loaded_trace_scope(
    options: PortfolioPipelineOptions,
    raw: RawObservationSet,
    *,
    first_signal_as_of: date | None,
    checkpoint: Callable[[], None],
) -> None:
    """Reject an untraceable date/security scope before any FactorGraph calculation.

    A non-member row is still a valid point-in-time security observation and must not be confused
    with an unknown identifier. Absence of the row is an invalid scope, not a successful missing
    value: missing fields on a present row remain represented by the trace value status.
    """
    factor_selection = options.trace_selection
    construction_selection = options.construction_trace_selection
    if factor_selection is None and construction_selection is None:
        return
    scopes = []
    if factor_selection is not None:
        scopes.append(
            (
                "factor",
                tuple(_checkpointed(factor_selection.as_of or (), checkpoint)),
                tuple(_checkpointed(factor_selection.security_ids or (), checkpoint)),
            )
        )
    if construction_selection is not None:
        scopes.append(
            (
                "construction",
                (construction_selection.as_of,),
                tuple(_checkpointed(construction_selection.security_ids, checkpoint)),
            )
        )
    selected_dates = {selected_date for _, dates, _ in scopes for selected_date in dates}
    missing_sessions = selected_dates - set(_checkpointed(raw.sessions, checkpoint))
    if missing_sessions:
        raise InvalidPortfolioTraceSelectionError(
            "trace as_of dates are not trading sessions in the selected snapshot — "
            f"as_of={sorted(missing_sessions)!r} snapshot={raw.data_snapshot_id!r}"
        )

    if any(security_ids for _, _, security_ids in scopes):
        observed_pairs = {
            (item.as_of, item.security_id) for item in _checkpointed(raw.observations, checkpoint)
        }
        observed_ids = {security_id for _, security_id in observed_pairs}
        for scope_name, dates, security_ids in scopes:
            if not security_ids:
                continue
            missing_pairs = (
                {
                    (selected_date, security_id)
                    for selected_date in dates
                    for security_id in security_ids
                }
                - observed_pairs
                if dates
                else set()
            )
            unmatched = set(security_ids) - observed_ids if not dates else set()
            if not missing_pairs and not unmatched:
                continue
            raise InvalidPortfolioTraceSelectionError(
                "trace security ids have no observation rows at the selected as_of — "
                f"scope={scope_name!r} security_ids={sorted(unmatched)!r} "
                f"date_security_pairs={sorted(missing_pairs)!r} "
                f"snapshot={raw.data_snapshot_id!r}"
            )
    if options.starting_holdings:
        if first_signal_as_of is None:
            raise InvalidPortfolioTraceSelectionError(
                "trace starting holdings require a TargetTape signal frame — "
                f"snapshot={raw.data_snapshot_id!r}"
            )
        observed_ids = {
            item.security_id
            for item in _checkpointed(raw.observations, checkpoint)
            if item.as_of == first_signal_as_of
        }
        unmatched_holdings = {
            holding.security_id for holding in _checkpointed(options.starting_holdings, checkpoint)
        } - observed_ids
        if unmatched_holdings:
            raise InvalidPortfolioTraceSelectionError(
                "trace starting holdings are absent from the first TargetTape signal frame — "
                f"security_ids={sorted(unmatched_holdings)!r} "
                f"signal_as_of={first_signal_as_of} snapshot={raw.data_snapshot_id!r}"
            )


def _raise_if_cancelled(cancelled: Callable[[], bool]) -> None:
    if cancelled():
        raise PortfolioPipelineCancelledError("portfolio pipeline trace was cancelled")


def _checkpointed(items: Iterable[_T], checkpoint: Callable[[], None]) -> Iterator[_T]:
    for index, item in enumerate(items):
        if index % _CHECKPOINT_BATCH == 0:
            checkpoint()
        yield item


def _reported(
    items: Iterable[_T], checkpoint: Callable[[], None], progress: Callable[[float], None]
) -> Iterator[_T]:
    """`_checkpointed` 와 같은 배치마다 완료 비율(0~1)도 보고한다. 끝나면 1.0 을 보고한다.

    길이를 모르는 입력(지연 생성 값)은 중간 비율 없이 체크포인트만 걸고 끝에서 1.0 을 보고한다.
    """
    total = len(items) if isinstance(items, Sized) else None
    for index, item in enumerate(items):
        if index % _CHECKPOINT_BATCH == 0:
            checkpoint()
            if total:
                progress(index / total)
        yield item
    progress(1.0)


def _between(start: float, end: float, fraction: float) -> float:
    """구간 [start, end] 안의 위치. 부동소수 오차로 end 를 넘지 않게 자른다."""
    return min(start + (end - start) * fraction, end)


def _require_valid_strategy(spec: StrategySpec) -> None:
    validation = validate_strategy(spec)
    if not validation.valid:
        raise InvalidPortfolioRequestError(validation)


def _reject_non_numeric_factor_outputs(
    spec: StrategySpec, plans: dict[str, FactorExecutionPlan]
) -> None:
    """A FactorSignal is a per-security score, not an arbitrary typed expression.

    Generic factor explain remains free to describe scalar, boolean, and group outputs. The
    executable portfolio boundary accepts only numeric series: group/boolean values are not
    scores, and a scalar cannot distinguish securities. This check must inspect the compiled plan
    so it consumes the same metadata-derived contract as execution.

    P2-07 부터 같은 판정을 compile 이 먼저 한다(`validate_strategy` 의
    `strategy.factor.output_type`, boolean 은 hydrate 가 0/1 로 승격). 이 검사는 방어선으로 남고,
    compile 을 통과한 문서에서 발화하면 결함이다 —
    `tests/integration/test_compile_gate_property.py` 가 그 불변식을 지킨다.
    """
    issues = tuple(
        semantic_issue(
            "strategy.factor.output_type",
            f"factors.{factor_index}.graph.output_node_id",
            "팩터 출력은 종목별 숫자 점수여야 합니다: "
            f"factor_id={factor.factor_id!r} actual={output.output_type!r} "
            "expected='numeric_series'",
            node_id=plan.output_node_id,
        )
        for factor_index, factor in enumerate(spec.factors)
        for plan in (plans[factor.factor_id],)
        for output in (next(step for step in plan.steps if step.node_id == plan.output_node_id),)
        if output.output_type != NodeValueType.NUMERIC_SERIES.value
    )
    if issues:
        raise InvalidPortfolioRequestError(StrategyValidation(valid=False, issues=issues))


def _reject_sessions_outside_run_range(
    raw: RawObservationSet,
    environment: RunEnvironment,
    *,
    checkpoint: Callable[[], None],
) -> None:
    """Sessions must stay inside `environment.start..end` (fail-closed, D-004).

    A wider answer is fail-open: `compile_target_tape` would emit frames whose execution date has
    no bar in the backtest dataset, which `application/backtest_run` queries for the run range
    alone.
    """
    outside = tuple(
        session
        for session in _checkpointed(raw.sessions, checkpoint)
        if not environment.start <= session <= environment.end
    )
    if not outside:
        return
    raise RawObservationContractError(
        "raw observation sessions fall outside the requested run range — "
        f"expected={environment.start}..{environment.end} "
        f"actual={raw.sessions[0]}..{raw.sessions[-1]} "
        f"outside={outside[:5]} outside_count={len(outside)} "
        f"universe_id={environment.universe_id!r} snapshot={raw.data_snapshot_id!r}"
    )


def _look_ahead_violation(
    *, field_id: str, security_id: str, as_of: date, available_date: date
) -> LookAheadViolationError:
    """look-ahead 위반 예외와 문장의 owner.

    객체 경로(아래 `_to_factor_observation`)와 열 경로(`RawPanel.first_look_ahead` 가 돌려준 위치)가
    같이 쓴다.
    """
    return LookAheadViolationError(
        "raw field published after its observation date — "
        f"field_id={field_id!r} security_id={security_id!r} "
        f"as_of={as_of} available_date={available_date}"
    )


_C = TypeVar("_C")
# (종목, 필드)마다 직전 원시 셀과 그 셀로 만든 변환 셀. 원시 셀이 같은 객체면 변환 셀도 다시 쓴다
_SharedCells = dict[tuple[str, str], tuple[RawFieldValue, _C]]


def _shared_cell(
    cells: _SharedCells[_C],
    security_id: str,
    field: RawFieldValue,
    build: Callable[[RawFieldValue], _C],
) -> _C:
    """`field` 가 이 종목·필드의 직전 원시 셀과 같은 객체면 직전 변환 셀을, 아니면 새로 만든다.

    분기 재무처럼 세션마다 같은 원장 셀을 행마다 새로 감싸지 않는다. 객체 동일성으로만 가르므로
    값은 그대로다(5년 실데이터 run 메모리 부족).
    """
    key = (security_id, field.field_id)
    last = cells.get(key)
    if last is not None and last[0] is field:
        return last[1]
    built = build(field)
    cells[key] = (field, built)
    return built


def _factor_cell(field: RawFieldValue) -> FactorFieldValue:
    return FactorFieldValue(field.field_id, field.value, masked=field.kind is CellKind.MASKED)


def _portfolio_cell(field: RawFieldValue) -> PortfolioFieldValue:
    return PortfolioFieldValue(field.field_id, field.value, field.available_date)


def _to_factor_observation(
    item: RawObservation, *, cells: _SharedCells[FactorFieldValue] | None = None
) -> FactorObservation:
    """원시 관측 한 행을 팩터 입력으로. `cells` 를 주면 같은 원시 셀의 변환을 행끼리 나눠 쓴다.

    행 하나의 필드 몇 개는 취소 확인 없이 돈다 — 취소는 행을 도는 쪽이 `_CHECKPOINT_BATCH` 행마다
    본다.
    """
    shared: _SharedCells[FactorFieldValue] = {} if cells is None else cells
    for field in item.fields:
        if field.available_date > item.as_of:
            raise _look_ahead_violation(
                field_id=field.field_id,
                security_id=item.security_id,
                as_of=item.as_of,
                available_date=field.available_date,
            )
    return FactorObservation(
        as_of=item.as_of,
        security_id=item.security_id,
        fields=tuple(
            _shared_cell(shared, item.security_id, field, _factor_cell) for field in item.fields
        ),
        # Membership travels with the row so cross-sectional operators score members against
        # members only (D-001); dropping non-members here would truncate time-series lookbacks.
        universe_member=item.universe_member,
    )


def _to_portfolio_observations(
    raw: RawObservationSet,
    evaluations: tuple[FactorEvaluationRecord, ...],
    starting_holdings: tuple[PortfolioStartingHolding, ...] | None = None,
    *,
    checkpoint: Callable[[], None] = lambda: None,
    progress: Callable[[float], None] = lambda fraction: None,
) -> tuple[PortfolioObservation, ...]:
    """`progress` 는 관측 조립 진행(0~1)을 받는다.

    팩터 값은 원시 관측과 위치로 짝짓는다 — 팩터 입력은 원시 관측 행마다 하나이고 평가기는 입력
    순서대로 값을 낸다(`zip(strict=True)`). (팩터, 날짜, 종목) 색인을 따로 만들면 행 수 × 팩터
    수만큼 키가 생겨 관측·팩터 값이 모두 살아 있는 이 단계의 최대 메모리가 커진다. 짝이 어긋나면
    멈춘다.

    취소는 관측 행을 도는 바깥 반복이 `_CHECKPOINT_BATCH` 행마다 본다. 행 안의 팩터·필드 몇 개는
    확인 없이 돈다.
    """
    in_range = set(_checkpointed(raw.sessions, checkpoint))
    for record in evaluations:
        if len(record.values) != len(raw.observations):
            raise RuntimeError(
                "factor values are not aligned with the raw observations — "
                f"factor_id={record.factor_id} values={len(record.values)} "
                f"observations={len(raw.observations)}"
            )
    # 팩터 값의 공개일은 plan 이 읽는 필드로 정한다 — 그 집합은 행마다가 아니라 팩터마다 한 번
    # 만든다.
    publications = tuple(
        (record, frozenset(record.plan.required_field_ids)) for record in evaluations
    )
    portfolio_cells: _SharedCells[PortfolioFieldValue] = {}
    opening_weights = (
        None
        if starting_holdings is None
        else {
            holding.security_id: holding.weight
            for holding in _checkpointed(starting_holdings, checkpoint)
        }
    )
    return tuple(
        PortfolioObservation(
            as_of=item.as_of,
            security_id=item.security_id,
            universe_member=item.universe_member,
            factor_values=tuple(
                PortfolioFactorValue(
                    factor_id=record.factor_id,
                    value=_aligned_value(record, index, item),
                    available_date=_latest_input_publication(item, required),
                )
                for record, required in publications
            ),
            fields=tuple(
                _shared_cell(portfolio_cells, item.security_id, field, _portfolio_cell)
                for field in item.fields
            ),
            sector_id=item.sector_id,
            previous_weight=(
                item.previous_weight
                if opening_weights is None
                else opening_weights.get(item.security_id, 0.0)
            ),
        )
        for index, item in enumerate(_reported(raw.observations, checkpoint, progress))
        if item.as_of in in_range
    )


def _aligned_value(
    record: FactorEvaluationRecord, index: int, item: RawObservation
) -> float | None:
    """원시 관측 `index` 행의 팩터 값. 위치의 값이 그 행(날짜·종목)의 것이 아니면 멈춘다."""
    value = record.values[index]
    if value.as_of != item.as_of or value.security_id != item.security_id:
        raise RuntimeError(
            "factor value is not aligned with its raw observation — "
            f"factor_id={record.factor_id} index={index} "
            f"value=({value.as_of}, {value.security_id}) "
            f"observation=({item.as_of}, {item.security_id})"
        )
    return value.value


def _latest_input_publication(item: RawObservation, required: frozenset[str]) -> date:
    """Publication date of the factor value: the latest among the fields its plan reads."""
    return max(
        (field.available_date for field in item.fields if field.field_id in required),
        default=item.as_of,
    )
