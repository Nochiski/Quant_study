from __future__ import annotations

import importlib
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time
from decimal import Decimal

from backtest_engine import BacktestEngine, RunConfig
from backtest_engine.data.feed import DataFeed
from backtest_engine.engine.portfolio import scale_quantity
from backtest_engine.engine.slippage import FixedBpsSlippage, SqrtImpactSlippage
from backtest_engine.engine.tape import evaluate_tape
from backtest_engine.errors import EquityWipedOut
from backtest_engine.ports.market_data import LoadStatus
from backtest_engine.ports.universe import Membership, UniverseResult
from backtest_engine.types.decision import StrategyDecision
from backtest_engine.types.events import (
    CorporateActionApplied,
    CorporateActionEvent,
    CorporateActionType,
    DelistingEvent,
    OrderUpdateEvent,
    StrategyEvent,
)
from backtest_engine.types.instruments import AssetClass, InstrumentId
from backtest_engine.types.requirements import StrategyRequirements
from backtest_engine.types.result_tables import ResultTables
from backtest_engine.types.strategy import StrategyContext
from backtest_engine.types.tape import DeclarativeTapeStrategy, TapeFrame
from strategy_workbench.adapters.outbound.engine_portfolio.facade.bridge import (
    BacktestEnginePortfolioAdapter,
)
from strategy_workbench.application.backtest_run.facade.ports import (
    BacktestDataset,
    BacktestExecutionRequest,
    CancellationCheck,
    EquityWipedOutError,
    MarketBarRecord,
    ProgressCallback,
    RunCancelledError,
)
from strategy_workbench.domain.analytics.facade.metrics import (
    BASE_RATE_CONFIRMED_ON,
    AnalysisPoint,
    MetricRegistry,
    MetricUnavailableReason,
    TradeOutcome,
    build_default_metric_registry,
    compute_analytics,
    unavailable_metric_values,
)
from strategy_workbench.domain.backtest.facade.delisting import (
    DelistingSettlement,
    delisting_settlements,
    delisting_warnings,
    unpriced_position_warnings,
)
from strategy_workbench.domain.backtest.facade.environment import (
    MAX_IMPACT_FRACTION,
    PRICE_ADJUSTING_ACTIONS,
    CostInputs,
    ImpactModel,
    ParticipationBasis,
    RunEnvironment,
    cost_history_sessions,
    cost_inputs,
    environment_hash,
    impact_input_warnings,
    sell_tax_schedule,
    settlement_multipliers,
)
from strategy_workbench.domain.backtest.facade.runs import (
    ENGINE_RULES_VERSION,
    BacktestRunResult,
    BacktestSeries,
    DataWarning,
    RawArtifactBundle,
    RawCorporateAction,
    RawCost,
    RawFill,
    RawOrder,
    RawOrderUpdate,
    RawPosition,
    RawRounding,
    RawSnapshot,
    RunCostKind,
    RunManifest,
    backtest_run_fingerprint,
)
from strategy_workbench.domain.backtest.facade.trade_analytics import (
    analytics_input,
    closed_trades,
    slice_analytics,
)
from strategy_workbench.domain.portfolio.facade.construction import TargetTape
from strategy_workbench.domain.strategy.facade.specification import StrategySpec


def _columnar_feed(
    rows: Sequence[MarketBarRecord],
    liquidity: Mapping[tuple[date, str], int] | None = None,
    impact: Mapping[tuple[date, str], float] | None = None,
    *,
    session_calendar: Sequence[date],
) -> DataFeed:
    """dataset 행을 열로 펴 DataFeed를 만든다 — 중간에 `Bar` 객체를 만들지 않는다.

    세션은 오름차순, 한 세션 안 종목은 dataset 입력 순서다. 같은 행 묶음을 `Bar`로 만들어
    `DataFeed(bars)`에 넣었을 때와 같은 스냅샷 순서다. 가격·거래량 불변식과 세션 단조는
    `DataFeed.from_columns`가 검사한다 — 어댑터는 모양만 바꾼다.

    Args:
        rows: dataset이 답한 시장 bar 행. 순서는 세션 기준으로만 쓰인다.
        session_calendar: 거래일 정본. bar 없는 세션도 유지한다.
        liquidity: `(세션, 종목)` → 유동성 캡 기준 거래량(`participation_volumes`). 없으면 엔진이
            세션 거래량을 쓴다.
        impact: `(세션, 종목)` → √ 충격 척도(`impact_scales`). 없으면 충격 0 이다.

    Returns:
        열을 그대로 보관하는 DataFeed. persistent Rust 경로는 이 열을 바로 FFI로 넘긴다.
    """
    rows_by_session: dict[date, list[MarketBarRecord]] = {}
    for row in rows:
        rows_by_session.setdefault(row.session, []).append(row)

    calendar = session_calendar
    outside_calendar = sorted(set(rows_by_session) - set(calendar))
    if outside_calendar:
        raise ValueError(
            "market bars must belong to the session calendar — "
            f"outside_sessions={outside_calendar} calendar_sessions={len(calendar)} "
            f"rows={len(rows)}"
        )
    sessions: list[datetime] = []
    instruments: list[InstrumentId] = []
    instrument_index: dict[str, int] = {}
    offsets = [0]
    instrument_ids: list[int] = []
    opens: list[float] = []
    highs: list[float] = []
    lows: list[float] = []
    closes: list[float] = []
    volumes: list[int] = []
    liquidity_volumes: list[int] = []
    impact_scales: list[float] = []
    for session in calendar:
        sessions.append(datetime.combine(session, time(15, 30)))
        for row in rows_by_session.get(session, ()):
            index = instrument_index.get(row.security_id)
            if index is None:
                # `_instrument`는 종목당 한 번만 부른다 — 행마다 부르면 유니버스 크기가
                # 아니라 행 수만큼 InstrumentId를 만든다.
                index = len(instruments)
                instrument_index[row.security_id] = index
                instruments.append(_instrument(row.security_id))
            instrument_ids.append(index)
            opens.append(row.open)
            highs.append(row.high)
            lows.append(row.low)
            closes.append(row.close)
            volumes.append(row.volume)
            if liquidity is not None:
                liquidity_volumes.append(liquidity[(row.session, row.security_id)])
            if impact is not None:
                impact_scales.append(impact[(row.session, row.security_id)])
        offsets.append(len(instrument_ids))
    return DataFeed.from_columns(
        sessions=sessions,
        instruments=instruments,
        offsets=offsets,
        instrument_ids=instrument_ids,
        opens=opens,
        highs=highs,
        lows=lows,
        closes=closes,
        volumes=volumes,
        liquidity_volumes=None if liquidity is None else liquidity_volumes,
        impact_scales=None if impact is None else impact_scales,
    )


def _instrument(security_id: str) -> InstrumentId:
    return InstrumentId("XKRX", security_id, AssetClass.EQUITY, "KRW")


class TargetTapeStrategy(DeclarativeTapeStrategy):
    """컴파일된 TargetTape를 엔진 전략으로 노출한다.

    선언형 tape(`DeclarativeTapeStrategy`)를 상속하므로 persistent Rust 경로는
    `tape_frames()`를 적재해 콜백 없이 실행하고, Python 경로는 `on_event()`가 같은
    규칙(`evaluate_tape`)을 적용한다.
    bar 없는 종목 처리(거래정지·기준가 세션은 equity 피드에 행이 없다)는 `evaluate_tape`가
    단일 정본이다.
    """

    @property
    def idle_reason(self) -> str:
        return "target_tape_idle"

    def __init__(
        self,
        spec: StrategySpec,
        tape: TargetTape,
        portfolio_bridge: BacktestEnginePortfolioAdapter,
        *,
        environment: RunEnvironment,
    ) -> None:
        self._spec = spec
        self._environment = environment
        self._bridge = portfolio_bridge
        self._frames: dict[date, TapeFrame] = {
            frame.signal_as_of: TapeFrame(
                action=portfolio_bridge.to_target_action(
                    frame, max_participation=environment.participation_rate
                ),
                reason=f"target_tape:{frame.signal_as_of.isoformat()}",
            )
            for frame in tape.frames
        }

    def requirements(self) -> StrategyRequirements:
        return self._bridge.requirements(self._spec, self._environment)

    def tape_frames(self) -> Mapping[date, TapeFrame]:
        return self._frames

    def on_event(self, ctx: StrategyContext, event: StrategyEvent) -> StrategyDecision:
        return evaluate_tape(self._frames, self.idle_reason, ctx, event)


class BacktestEngineExecutorAdapter:
    def __init__(self, registry: MetricRegistry | None = None) -> None:
        self._registry = registry or build_default_metric_registry()
        self._portfolio_bridge = BacktestEnginePortfolioAdapter()

    def load_kernel(self) -> None:
        """Rust 엔진 확장(`backtest_core`)을 지금 올린다. 이미 올렸으면 아무것도 하지 않는다.

        엔진은 확장을 run 안에서 처음 import 한다(`backtest_engine.engine`). 예비 worker 는 부팅 뒤
        오래 기다릴 수 있어, 코드 지문을 재기 전에 올려 두지 않으면 기다리는 동안 바뀐 확장 파일을
        대조 없이 쓴다(run-worker spec D6·D7, #591 리뷰 P2-1). 확장을 import 하는 노드는 이
        adapter 라(`backend/docs/development/package-boundary.md` 커널 경계) 조립 쪽이 직접
        import 하지 않는다.

        Raises:
            RuntimeError: 확장 파일이 없다(빌드하지 않은 checkout). 조치를 함께 싣는다.
        """
        try:
            importlib.import_module("backtest_core")
        except ModuleNotFoundError as error:
            # 확장을 빌드하지 않으면 패키지 안의 확장 모듈이 없다. 다른 모듈이 없으면 그대로 올린다.
            if error.name is None or error.name.partition(".")[0] != "backtest_core":
                raise
            raise RuntimeError(
                "backtest_core extension file not found — run `maturin develop` "
                f"missing={error.name}"
            ) from error

    def execute(
        self,
        request: BacktestExecutionRequest,
        *,
        progress: ProgressCallback,
        cancelled: CancellationCheck,
    ) -> BacktestRunResult:
        if request.dataset.data_snapshot_id != request.target_tape.data_snapshot_id:
            raise ValueError("dataset snapshot does not match the compiled target tape")
        strategy = request.spec.strategy
        environment = request.spec.environment
        self._check_cancelled(cancelled)
        started_at = datetime.now(UTC)
        # 진행 값은 이 실행기 작업 안의 완료 비율(0~1)이다(`ProgressCallback` 계약). 준비 0.35,
        # 엔진 루프가 끝난 뒤 지표 계산 0.78, 산출물 고정 0.88 이다. run 진행 막대의 engine 구간
        # 배치(84~92%)는 유스케이스가 정한다(이슈 #162).
        progress(0.35, "Preparing market feed and strategy")
        kernel = _run_kernel(
            dataset=request.dataset,
            environment=environment,
            run_id=request.run_id,
            initial_cash=request.spec.initial_cash,
            annualization_days=request.spec.annualization_days,
            gross_exposure=strategy.risk.gross_exposure,
            core=request.spec.core.value,
            tape_strategy=TargetTapeStrategy(
                strategy, request.target_tape, self._portfolio_bridge, environment=environment
            ),
            cancelled=cancelled,
        )
        engine, costs, settlements = kernel
        self._check_cancelled(cancelled)
        progress(0.78, "Calculating professional metrics")
        # 대량 시세·체결은 columnar 테이블로 받고 주문 상태는 원본 이벤트 조회로 보존한다.
        # 상태 사유는 adapter에서 문구를 해석하거나 다시 판정하지 않는다.
        tables = engine.event_store.result_tables()
        artifacts, outcomes = _artifacts(
            tables,
            engine.event_store.order_updates(),
            actions=engine.event_store.corporate_actions_applied(),
        )
        run_sessions = tuple(item.session for item in artifacts.snapshots)
        benchmark, carried = _benchmark_series(
            request.dataset, request.spec.initial_cash, run_sessions
        )
        # net exposure 공식은 `_artifacts`가 단일 정본이다 — 여기서 다시 계산하지 않는다.
        points = tuple(
            AnalysisPoint(
                session=item.session,
                equity=item.equity,
                gross_exposure=item.gross_exposure,
                net_exposure=item.net_exposure,
                benchmark_equity=benchmark.get(item.session),
            )
            for item in artifacts.snapshots
        )
        full_input = analytics_input(points, artifacts.fills, artifacts.costs, outcomes)
        full = compute_analytics(
            full_input,
            self._registry,
            annualization_days=request.spec.annualization_days,
        )
        metrics = list(full.metrics)
        for window in request.spec.metric_windows:
            window_input = slice_analytics(full_input, artifacts, window.start, window.end)
            if window_input.points:
                metrics.extend(
                    compute_analytics(
                        window_input,
                        self._registry,
                        annualization_days=request.spec.annualization_days,
                        scope=window.scope,
                        scope_label=window.label,
                    ).metrics
                )
            else:
                metrics.extend(
                    unavailable_metric_values(
                        self._registry,
                        scope=window.scope,
                        scope_label=window.label,
                        reason=MetricUnavailableReason.NO_OBSERVATIONS_IN_SCOPE,
                    )
                )
        progress(0.88, "Freezing raw run artifacts")
        return BacktestRunResult(
            manifest=RunManifest(
                run_id=request.run_id,
                created_at=started_at,
                completed_at=datetime.now(UTC),
                engine_version=ENGINE_RULES_VERSION,
                run_fingerprint=backtest_run_fingerprint(
                    request.spec,
                    data_snapshot_id=request.dataset.data_snapshot_id,
                    target_tape_hash=request.target_tape.tape_hash,
                    engine_version=ENGINE_RULES_VERSION,
                    metric_registry_version=self._registry.version,
                    factor_evaluation_version=request.target_tape.factor_evaluation_version,
                ),
                run_spec=request.spec.to_wire(
                    strategy_source=request.strategy_source,
                    lineage_strategy_id=request.lineage_strategy_id,
                ),
                strategy_hash=request.target_tape.strategy_hash,
                data_snapshot_id=request.dataset.data_snapshot_id,
                target_tape_hash=request.target_tape.tape_hash,
                metric_registry_version=self._registry.version,
                factor_evaluation_version=request.target_tape.factor_evaluation_version,
                environment=environment,
                environment_hash=environment_hash(environment),
                strategy_provenance=request.strategy_provenance,
                warnings=(
                    # 보유 종목의 정산은 원장 행 경고 수십 줄에 묻히지 않게 맨 앞에 둔다.
                    *_holding_end_warnings(request.dataset, settlements, artifacts),
                    *request.dataset.warnings,
                    *_benchmark_warnings(request.dataset, run_sessions, benchmark, carried),
                    *_base_rate_warnings(full.base_rate_carried_sessions),
                    *_participation_warnings(environment),
                    *impact_input_warnings(costs, artifacts.fills),
                ),
            ),
            metric_definitions=self._registry.definitions(),
            metrics=tuple(metrics),
            series=BacktestSeries(
                equity=full.equity_curve,
                drawdown=full.drawdown_curve,
                monthly_returns=full.monthly_returns,
                rolling_sharpe=full.rolling_sharpe,
                rolling_sharpe_window_sessions=full.rolling_sharpe_window_sessions,
            ),
            artifacts=artifacts,
        )

    @staticmethod
    def _check_cancelled(cancelled: CancellationCheck) -> None:
        if cancelled():
            raise RunCancelledError("run cancelled")


# 가격 배수를 적용할 사건 집합은 domain `PRICE_ADJUSTING_ACTIONS`가 소유한다. 알림 전용
# 사건(주식 수 변화만 확인)은 가격 반비례가 확인되지 않아 곡선도 조정하지 않는다.


def _check_kernel_cancelled(cancelled: CancellationCheck) -> None:
    if cancelled():
        raise RunCancelledError("run cancelled")


def _run_kernel(
    *,
    dataset: BacktestDataset,
    environment: RunEnvironment,
    run_id: str,
    initial_cash: float,
    annualization_days: int,
    gross_exposure: float,
    core: str,
    tape_strategy: DeclarativeTapeStrategy,
    cancelled: CancellationCheck,
) -> tuple[BacktestEngine, CostInputs, tuple[DelistingSettlement, ...]]:
    """두 실행 신원이 동일한 피드·비용·기업행동·커널 배관을 재사용한다."""
    universe = UniverseResult(
        memberships=tuple(
            Membership(
                _instrument(item.security_id),
                item.first_session,
                item.last_session,
            )
            for item in dataset.memberships
        ),
        status=LoadStatus.OK,
    )
    corporate_actions = tuple(
        CorporateActionEvent(
            ts=datetime.combine(item.session, time(15, 30)),
            instrument=_instrument(item.security_id),
            action_type=CorporateActionType(item.action_type),
            ratio=Decimal(item.ratio),
            detail=item.detail,
        )
        for item in dataset.corporate_actions
    )
    settlements = delisting_settlements(
        dataset.sessions,
        _last_traded(dataset),
        ((item.security_id, item.last_session) for item in dataset.delistings),
    )
    # 비용 계산(참여 기준 ADV·충격 σ)은 워밍업 행까지 판단일 순서로 읽는다.
    cost_rows = (
        [
            (item.session, item.security_id, item.close, item.trading_value)
            for item in (*dataset.history_bars, *dataset.bars)
        ]
        if cost_history_sessions(environment)
        else []
    )
    # 자본변동은 엔진처럼 사건 세션 이후 그 종목의 첫 행에서 정산된다(#339). 가격이 반비례로
    # 확인된 사건만 판단일 종가를 정산 뒤 주식 단위로 바꾼다.
    settled = settlement_multipliers(
        cost_rows,
        (
            (
                item.session,
                item.security_id,
                float(item.ratio) if item.action_type in PRICE_ADJUSTING_ACTIONS else 1.0,
            )
            for item in (
                *dataset.history_corporate_actions,
                *dataset.corporate_actions,
            )
        ),
    )
    costs = cost_inputs(
        environment, cost_rows, settled, checkpoint=lambda: _check_kernel_cancelled(cancelled)
    )
    engine = BacktestEngine(
        RunConfig(
            run_id=run_id,
            initial_cash=initial_cash,
            fee_bps=environment.fee_bps,
            annualization_days=annualization_days,
            max_gross_leverage=max(1.0, gross_exposure),
            sell_tax_schedule=sell_tax_schedule(environment),
        ),
        slippage=(
            SqrtImpactSlippage(MAX_IMPACT_FRACTION)
            if environment.impact_model is ImpactModel.SQRT
            else FixedBpsSlippage(environment.slippage_bps)
        ),
        core=core,
    )
    try:
        engine.run(
            tape_strategy,
            _columnar_feed(
                dataset.bars,
                costs.participation_volumes,
                costs.impact_scales,
                session_calendar=dataset.sessions,
            ),
            corporate_actions=corporate_actions,
            delistings=tuple(
                DelistingEvent(
                    ts=datetime.combine(item.session, time(15, 30)),
                    instrument=_instrument(item.security_id),
                    worthless=item.worthless,
                )
                for item in settlements
            ),
            universe=universe,
        )
    except EquityWipedOut as error:
        # 커널 예외를 포트 어휘로 옮긴다 — application 은 커널을 import 하지 않는다(#285).
        raise EquityWipedOutError(str(error)) from error
    return engine, costs, settlements


def _last_traded(dataset: BacktestDataset) -> dict[str, date]:
    """종목별 마지막 bar 세션. bar 의 순서에 기대지 않는다."""
    last: dict[str, date] = {}
    for bar in dataset.bars:
        known = last.get(bar.security_id)
        if known is None or known < bar.session:
            last[bar.security_id] = bar.session
    return last


def _holding_end_warnings(
    dataset: BacktestDataset,
    settlements: Sequence[DelistingSettlement],
    artifacts: RawArtifactBundle,
) -> tuple[DataWarning, ...]:
    return (
        *delisting_warnings(settlements, artifacts.fills),
        *unpriced_position_warnings(artifacts, _last_traded(dataset)),
    )


def _benchmark_values(dataset: BacktestDataset, initial_cash: float) -> dict[date, float]:
    """벤치마크 종목을 첫 세션에 `initial_cash`어치 사서 들고 있는 곡선.

    bar는 원주가라 분할·병합 날 끊긴다. 엔진이 전략 보유 수량에 적용하는 것과 같은 사건
    (`dataset.corporate_actions`의 split·reverse_split, `ratio` = 주식 수 배율)을 사건 세션부터
    누적해 곱하면 보유자가 실제로 가진 가치가 된다(이슈 #219). 사건 세션에 bar가 없으면 다음 bar부터
    반영된다. 첫 bar 이전·당일 사건은 기준값에도 곱해져 곡선을 움직이지 않는다.
    """
    benchmark_id = dataset.benchmark_security_id
    if benchmark_id is None:
        return {}
    bars = sorted(
        (item for item in dataset.bars if item.security_id == benchmark_id),
        key=lambda item: item.session,
    )
    if not bars:
        return {}
    settled = settlement_multipliers(
        ((bar.session, bar.security_id, bar.close, bar.trading_value) for bar in bars),
        (
            (item.session, item.security_id, float(item.ratio))
            for item in dataset.corporate_actions
            if item.security_id == benchmark_id and item.action_type in PRICE_ADJUSTING_ACTIONS
        ),
    )
    values: dict[date, float] = {}
    cumulative = 1.0
    base: float | None = None
    for bar in bars:
        cumulative *= settled.get((bar.session, benchmark_id), 1.0)
        adjusted = bar.close * cumulative
        if base is None:
            base = adjusted
        values[bar.session] = initial_cash * adjusted / base
    return values


def _benchmark_series(
    dataset: BacktestDataset, initial_cash: float, sessions: Sequence[date]
) -> tuple[dict[date, float], tuple[date, ...]]:
    """run 세션마다의 벤치마크 값과, bar가 없어 직전 값을 이어 쓴 세션들.

    벤치마크 종목이 거래정지·상장폐지로 bar가 없는 세션에는 직전 값(분할·병합 반영)을 이어 쓴다
    (이슈 #226). 엔진이 정지 종목을 평가하는 규칙과 같다 — `Portfolio.mark`(Python·Rust core)는
    bar가 있는 종목의 평가 가격만 갱신하므로 정지 종목은 직전 종가로 계속 평가된다. 정지 중 사건은
    엔진이 다음 bar 세션에 정산하듯 `_benchmark_values`가 다음 bar부터 반영한다. 첫 bar 이전 세션은
    이어 쓸 값이 없어(살 수 없었다) 비워 두고, 그 경우 벤치마크 지표는 전과 같이 사용 불가다.
    """
    by_bar = _benchmark_values(dataset, initial_cash)
    if not by_bar:
        return {}, ()
    values: dict[date, float] = {}
    carried: list[date] = []
    last: float | None = None
    for session in sorted(sessions):
        value = by_bar.get(session)
        if value is not None:
            last = value
        elif last is not None:
            value = last
            carried.append(session)
        else:
            continue
        values[session] = value
    return values, tuple(carried)


_WARNING_SESSION_LIST_LIMIT = 10


def _listed_sessions(sessions: Sequence[date]) -> str:
    """경고에 적을 세션 목록. 앞 10개만 쓰고 나머지는 개수로 적는다."""
    shown = ", ".join(session.isoformat() for session in sessions[:_WARNING_SESSION_LIST_LIMIT])
    rest = len(sessions) - _WARNING_SESSION_LIST_LIMIT
    return f"{shown} (+{rest})" if rest > 0 else shown


def _benchmark_warnings(
    dataset: BacktestDataset,
    sessions: Sequence[date],
    values: Mapping[date, float],
    carried: Sequence[date],
) -> tuple[DataWarning, ...]:
    """벤치마크 곡선이 bar 그대로가 아닌 세션을 원인별 manifest 경고로 알린다(이슈 #226·#229).

    - 첫 bar 전 세션(`benchmark.no_bar_at_start`): 값을 비워 전체 구간 벤치마크 지표가 사용 불가다.
      상장 전인지 거래정지인지는 멤버십 `first_session`으로, 무효 행인지는 `dataset.invalid_bars`로
      가른다.
    - 이어 쓴 세션 중 무효 OHLC 행(`benchmark.invalid_bar_sessions_carried`): 거래된 날인데 원장
      행이 GAP-14라 bar가 없다(이슈 #241).
    - 나머지 이어 쓴 세션 중 멤버십 `last_session` 이하(`benchmark.suspended_sessions_carried`):
      거래정지.
    - 이어 쓴 세션 중 `last_session` 뒤(`benchmark.delisted_sessions_frozen`): 상장이 끝난 뒤 동결.
      멤버십이 없으면 무효 행이 아닌 이어 쓴 세션을 모두 거래정지로 센다.

    화면과 AI 결과 설명은 code와 message를 그대로 쓴다. 코드가 달라 한 목록에서 서로 섞이지 않는다.
    """
    benchmark_id = dataset.benchmark_security_id
    if benchmark_id is None:
        return ()
    ordered = sorted(sessions)
    membership = next(
        (item for item in dataset.memberships if item.security_id == benchmark_id), None
    )
    invalid = {item.session for item in dataset.invalid_bars if item.security_id == benchmark_id}
    warnings: list[DataWarning] = []
    # 첫 bar 뒤로는 이어 쓰기로 값이 모두 차므로, 값이 없는 세션은 곧 첫 bar 전 세션이다.
    leading = [session for session in ordered if session not in values]
    if leading:
        first_bar = min(values) if values else None
        leading_invalid = sum(1 for session in leading if session in invalid)
        if membership is not None and ordered and membership.first_session > ordered[0]:
            cause = f"상장 전이다(first_session={membership.first_session.isoformat()})"
        elif first_bar is None:
            cause = "창 안에 벤치마크 종목의 bar가 하나도 없다"
        elif leading_invalid == len(leading):
            cause = "창 시작 세션의 원장 행이 무효(GAP-14)였다(거래는 있었다)"
        elif leading_invalid:
            cause = (
                f"창 시작부터 거래정지 중이었고 그중 {leading_invalid}세션은 원장 행이 "
                "무효(GAP-14)였다"
            )
        elif membership is not None:
            cause = "창 시작부터 거래정지 중이었다"
        else:
            cause = "상장 전이거나 거래정지 중이었다"
        invalid_note = f"invalid_sessions={leading_invalid} " if leading_invalid else ""
        warnings.append(
            DataWarning(
                code="benchmark.no_bar_at_start",
                message=(
                    "벤치마크 종목의 첫 bar보다 앞선 세션은 살 수 없어 벤치마크 값을 비웠다 — "
                    f"{cause}. 그래서 전체 구간의 benchmark_return·excess_return은 사용 불가다. "
                    "첫 bar 이후에 시작하는 측정 창은 영향을 받지 않는다. "
                    f"benchmark={benchmark_id} leading_sessions={len(leading)} {invalid_note}"
                    f"first_bar={first_bar.isoformat() if first_bar else '없음'} "
                    f"sessions={_listed_sessions(leading)}"
                ),
            )
        )
    last_listed = membership.last_session if membership is not None else None
    frozen = [s for s in carried if last_listed is not None and s > last_listed]
    listed = [s for s in carried if last_listed is None or s <= last_listed]
    invalid_carried = [s for s in listed if s in invalid]
    suspended = [s for s in listed if s not in invalid]
    if invalid_carried:
        warnings.append(
            DataWarning(
                code="benchmark.invalid_bar_sessions_carried",
                message=(
                    "벤치마크 종목의 원장 행이 무효(OHLC 결측·0 이하·불일치, GAP-14)라 bar로 내지 "
                    "않은 세션은 직전 종가(분할·병합 반영)를 이어 썼다 — 거래정지가 아니라 거래된 "
                    "날이다. 같은 실행의 equity.invalid_ohlc_rows_dropped 경고가 그 행을 센다. "
                    f"benchmark={benchmark_id} invalid_sessions={len(invalid_carried)} "
                    f"sessions={_listed_sessions(invalid_carried)}"
                ),
            )
        )
    if suspended:
        warnings.append(
            DataWarning(
                code="benchmark.suspended_sessions_carried",
                message=(
                    "벤치마크 종목이 거래정지돼 bar가 없는 세션은 직전 종가(분할·병합 반영)를 "
                    "이어 썼다 — 엔진이 정지 종목을 평가하는 규칙과 같다. "
                    f"benchmark={benchmark_id} carried_sessions={len(suspended)} "
                    f"sessions={_listed_sessions(suspended)}"
                ),
            )
        )
    if frozen and last_listed is not None:
        warnings.append(
            DataWarning(
                code="benchmark.delisted_sessions_frozen",
                message=(
                    "벤치마크 종목의 상장이 끝난 뒤(상장폐지 등) 세션은 마지막 값에 동결했다. "
                    "전략 보유는 상장폐지로 끝나면 현금으로 정산하지만 벤치마크는 정산하지 않는다. "
                    "benchmark_return·excess_return은 이 구간을 포함해 계산했지만 이 구간의 "
                    "벤치마크는 거래되지 않은 값이므로 초과수익을 실제 비교로 읽지 않는다. "
                    f"benchmark={benchmark_id} frozen_sessions={len(frozen)} "
                    f"last_session={last_listed.isoformat()} sessions={_listed_sessions(frozen)}"
                ),
            )
        )
    return tuple(warnings)


def _participation_warnings(environment: RunEnvironment) -> tuple[DataWarning, ...]:
    """참여 기준이 체결일 거래량이면 체결 수량 한도가 낙관 쪽이라고 알린다(#342 DOMAIN-V2-02)."""
    if environment.participation_basis is not ParticipationBasis.SESSION_VOLUME:
        return ()
    return (
        DataWarning(
            code="participation.session_volume",
            message=(
                "참여 기준이 체결일 거래량이라 한 세션 체결 수량의 한도를 체결 시점에 모르는 "
                "그날 전체 거래량으로 정했다. 거래량이 몰린 날일수록 더 많이 체결되고 시가 체결 "
                "가능량보다 크게 잡혀 결과가 낙관 쪽으로 나온다. 기본값인 20일 평균 거래대금"
                "(adv20)과 견주어 본다. "
                f"participation_basis={environment.participation_basis.value} "
                f"participation_rate={environment.participation_rate}"
            ),
        ),
    )


def _base_rate_warnings(carried: Sequence[date]) -> tuple[DataWarning, ...]:
    """기준금리 이력 확인일 뒤 세션에 마지막 금리를 이어 썼다고 알린다(#274)."""
    if not carried:
        return ()
    return (
        DataWarning(
            code="analytics.base_rate_carried_forward",
            message=(
                "한국은행 기준금리 이력을 확인한 날 뒤의 세션은 마지막 기준금리를 이어 써서 "
                "샤프·소르티노·롤링 샤프의 무위험수익률을 계산했다. 그 뒤 금리가 바뀌었다면 이 "
                "지표들이 틀린다. "
                f"confirmed_on={BASE_RATE_CONFIRMED_ON.isoformat()} "
                f"carried_sessions={len(carried)} sessions={_listed_sessions(carried)}"
            ),
        ),
    )


def _artifacts(
    tables: ResultTables,
    updates: Sequence[OrderUpdateEvent] | None = None,
    *,
    actions: Sequence[CorporateActionApplied],
) -> tuple[RawArtifactBundle, tuple[TradeOutcome, ...]]:
    """엔진 결과 테이블을 워크벤치 raw artifact로 옮긴다.

    `actions` 는 엔진이 보유에 실제로 적용한 분할·병합이다. 청산 거래 재구성이 열린 거래를 같은
    비율로 맞추는 데 쓰고 결과에도 그대로 싣는다 — 빠뜨리면 분할 뒤 매도가 거짓 손익을 만든다.

    세션 날짜와 종목 코드는 행마다 다시 만들지 않는다 — position 행이 세션 × 보유 종목 수라
    행당 `.date()` 한 번이 그대로 유니버스 크기의 비용이 된다.
    """
    session_dates = tuple(ts.date() for ts in tables.sessions)
    security_ids = tuple(instrument.symbol for instrument in tables.instruments)
    snapshots = tuple(
        RawSnapshot(
            session=session_dates[session_index],
            cash=cash,
            equity=equity,
            gross_exposure=gross_exposure,
            net_exposure=positions_value / equity if equity != 0 else 0.0,
        )
        for session_index, cash, equity, gross_exposure, positions_value in tables.snapshots
    )
    positions = tuple(
        RawPosition(
            session=session_dates[session_index],
            security_id=security_ids[instrument_index],
            quantity=str(quantity),
            average_price=average_price,
            market_price=market_price,
            market_value=market_value,
            unrealized_pnl=unrealized_pnl,
        )
        for (
            session_index,
            instrument_index,
            quantity,
            average_price,
            market_price,
            market_value,
            unrealized_pnl,
        ) in tables.positions
    )
    orders = tuple(
        RawOrder(
            order_id=order_id,
            decision_id=decision_id,
            session=session_dates[session_index],
            security_id=security_ids[instrument_index],
            side=side,
            quantity=str(quantity),
            order_type=order_type,
            time_in_force=time_in_force,
        )
        for (
            order_id,
            decision_id,
            session_index,
            instrument_index,
            side,
            quantity,
            order_type,
            time_in_force,
        ) in tables.orders
    )
    fills = tuple(
        RawFill(
            fill_id=fill_id,
            order_id=order_id,
            session=session_dates[session_index],
            security_id=security_ids[instrument_index],
            side=side,
            quantity=str(quantity),
            price=price,
            fee=fee,
            slippage_per_share=slippage_per_share,
            cap_volume=cap_volume,
            sell_tax=fill_tax,
            delisting=delisting,
        )
        for (
            fill_id,
            order_id,
            session_index,
            instrument_index,
            side,
            quantity,
            price,
            fee,
            slippage_per_share,
            cap_volume,
            fill_tax,
            delisting,
        ) in tables.fills
    )
    raw_costs = tuple(
        RawCost(
            session=session_dates[session_index],
            # 엔진 비용 어휘를 결과 어휘로 옮긴다. 모르는 종류는 ValueError로 실패한다.
            kind=RunCostKind(kind),
            security_id=None if instrument_index is None else security_ids[instrument_index],
            amount=amount,
        )
        for session_index, kind, instrument_index, amount in tables.costs
    )
    roundings = tuple(
        RawRounding(
            session=session_dates[session_index],
            security_id=security_ids[instrument_index],
            target_notional=target_notional,
            rounded_notional=rounded_notional,
        )
        for session_index, instrument_index, target_notional, rounded_notional in tables.roundings
    )
    corporate_actions = tuple(
        RawCorporateAction(
            session=item.ts.date(),
            security_id=item.instrument.symbol,
            ratio=format(item.action.ratio.normalize(), "f"),
            old_quantity=format(item.old_quantity.normalize(), "f"),
            new_quantity=format(item.new_quantity.normalize(), "f"),
            # 단주는 엔진 수량 규칙(scale_quantity)으로 정한다. 소비자는 다시 곱하지 않는다.
            settled_quantity=format(
                (
                    scale_quantity(item.old_quantity, item.action.ratio) - item.new_quantity
                ).normalize(),
                "f",
            ),
            cash_paid=item.cash_paid,
        )
        for item in actions
    )
    trades = closed_trades(fills, raw_costs, actions=corporate_actions)
    outcomes = tuple(
        TradeOutcome(
            security_id=item.security_id,
            closed_on=item.closed_on,
            pnl=item.pnl,
            fees=item.fees,
            slippage_cost=item.slippage_cost,
        )
        for item in trades
    )
    return (
        RawArtifactBundle(
            snapshots,
            positions,
            orders,
            fills,
            raw_costs,
            trades,
            roundings,
            order_updates=None
            if updates is None
            else tuple(
                RawOrderUpdate(
                    item.ts.date(),
                    item.order_id,
                    item.status.value,
                    item.detail,
                    item.reason_code,
                    item.cap_volume,
                )
                for item in updates
            ),
            corporate_actions=corporate_actions,
        ),
        outcomes,
    )
