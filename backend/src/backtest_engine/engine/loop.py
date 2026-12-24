"""BacktestEngine: 이벤트 큐를 드레인하며 컴포넌트를 조립하는 메인 루프.

컴포넌트는 서로를 직접 부르지 않는다 — 이벤트 큐가 유일한 통로이며,
그 덕에 Run → Decision → Action → Order → Fill → Snapshot 추적 순서가
EventStore에 자동으로 남는다.

한 세션(ts)의 처리 순서는 EventPriority가 고정한다:
  MARKET(대기 주문을 체결 시도) → FILL(포트폴리오 반영)
  → NOTIFY(전략이 선언한 Fill/OrderUpdate 알림) → SESSION_CLOSE(종가 평가, 스냅샷, 전략 호출)
  → ORDER(주문 등록)
따라서 T 세션 종가에 내린 판단은 T+1 세션부터 체결되고(look-ahead 차단),
전략이 T에 읽는 포트폴리오는 T 세션 체결분까지 반영된 상태다.
"""

from __future__ import annotations

import importlib
import warnings
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol

from backtest_engine.capability import (
    EngineCapabilities,
    prepare_strategy,
    reference_engine_capabilities,
)
from backtest_engine.data.feed import DataFeed
from backtest_engine.engine import calendar
from backtest_engine.engine.broker import BrokerSim, ExecutionStatus, Quote, participation_of
from backtest_engine.engine.context import (
    EngineStrategyContext,
    HistoryStore,
    PersistentHistoryStore,
    RustStrategyContext,
)
from backtest_engine.engine.core import (
    PERSISTENT_RUST_CORES,
    RUST_CORES,
    BuyingPowerTracker,
    PortfolioLedger,
    RustBuyingPower,
    instrument_key,
    make_buying_power,
    make_persistent_runtime,
    make_portfolio,
    make_pricing,
    make_quote_core,
    route_error_exception,
    slippage_config,
)
from backtest_engine.engine.costs import sell_tax, sell_tax_amount, session_costs
from backtest_engine.engine.orders import BasketGroup, OpenOrder, OrderManager
from backtest_engine.engine.queue import (
    EventPriority,
    EventQueue,
    FillOccurred,
    MarketArrived,
    OrderPlaced,
    SessionClose,
    StrategyNotify,
)
from backtest_engine.engine.router import DecisionRouter
from backtest_engine.engine.slippage import NoSlippage
from backtest_engine.engine.store import (
    DecisionRecord,
    EventStore,
    PersistentEventStore,
    RecordKind,
)
from backtest_engine.engine.wire import (
    decision_to_wire,
    execution_wire,
    route_error_from,
    supports_basic_decision,
    target_wire,
)
from backtest_engine.errors import (
    CoreUnavailable,
    CorporateActionsNotProvided,
    CorporateActionWithoutBar,
    EquityWipedOut,
    NegativeCashError,
    NegativePositionError,
    RustCorePanic,
    UndeclaredFeatureUsed,
)
from backtest_engine.ports.execution import SlippageModel
from backtest_engine.ports.universe import UniverseResult
from backtest_engine.types.actions import GroupPolicy, NoAction
from backtest_engine.types.events import (
    PRICE_ADJUSTING_ACTION_TYPES,
    CorporateActionEvent,
    DelistingEvent,
    FillEvent,
    OrderEvent,
    OrderStatus,
    OrderUpdateEvent,
    StrategyEvent,
)
from backtest_engine.types.instruments import InstrumentId
from backtest_engine.types.market import Bar, MarketSnapshot
from backtest_engine.types.orders import OrderType, Side, TimeInForce
from backtest_engine.types.portfolio import PortfolioSnapshot
from backtest_engine.types.requirements import (
    EngineFeature,
    EventKind,
    EverySession,
    HistoryRequest,
    MonthEndSession,
    StrategyRequirements,
)
from backtest_engine.types.results import BacktestResult, RunConfig
from backtest_engine.types.strategy import Strategy
from backtest_engine.types.tape import DeclarativeTapeStrategy, TapeFrame


def _instrument_text(instrument: InstrumentId) -> str:
    """오류 메시지용 InstrumentId 표기. 어느 필드가 부딪혔는지 보이도록 네 필드를 다 적는다."""
    return (
        f"(venue={instrument.venue!r}, symbol={instrument.symbol!r}, "
        f"asset_class={instrument.asset_class.value!r}, currency={instrument.currency!r})"
    )


class _UpdateRecorder(Protocol):
    def __call__(
        self,
        order_id: str,
        status: OrderStatus,
        detail: str | None,
        reason_code: str | None = None,
        cap_volume: int | None = None,
    ) -> None: ...


class _Run:
    """한 번의 run() 동안만 사는 컴포넌트 묶음. 엔진 인스턴스에 상태를 남기지 않는다."""

    def __init__(
        self,
        config: RunConfig,
        strategy: Strategy,
        requirements: StrategyRequirements,
        slippage: SlippageModel | None,
        max_participation: float | None,
        core: str,
    ) -> None:
        self.strategy = strategy
        self.requirements = requirements
        self.warmup_sessions = max(
            (request.lookback for request in requirements.histories), default=0
        )
        self.declared: frozenset[HistoryRequest] = frozenset(requirements.histories)
        self.history_store = HistoryStore()
        self.config = config
        allow_short = EngineFeature.SHORT_SELLING in requirements.features
        allow_margin = EngineFeature.MARGIN in requirements.features
        self.persistent_runtime: Any | None = None
        if core in PERSISTENT_RUST_CORES:
            # Rust runtime이 포트폴리오·주문·큐·레코드·자본변동 일정을 모두 소유한다.
            # Python 쪽 짝은 만들지 않는다 — 두 곳에서 같은 상태를 갱신하면 안 된다.
            persistent_runtime = make_persistent_runtime(
                config.initial_cash,
                allow_short=allow_short,
                allow_margin=allow_margin,
                leverage=config.max_gross_leverage,
            )
            persistent_runtime.configure_router(
                [action.value for action in requirements.actions],
                [feature.value for feature in requirements.features],
            )
            self.persistent_runtime = persistent_runtime
            self.history_store = PersistentHistoryStore(persistent_runtime)
            self.portfolio: PortfolioLedger | None = None
            self.order_manager: OrderManager | None = None
            self.queue: EventQueue | None = None
            self.corporate_actions: dict[datetime, list[CorporateActionEvent]] | None = None
        else:
            self.portfolio = make_portfolio(
                core,
                config.initial_cash,
                allow_short=allow_short,
                allow_margin=allow_margin,
            )
            self.order_manager = OrderManager()
            self.queue = EventQueue()
            self.corporate_actions = defaultdict(list)
        self.core = core
        self.slippage_model = slippage if slippage is not None else NoSlippage()
        self.max_participation = max_participation
        # Rust 코어는 내장 슬리피지만 지원한다 — 첫 세션이 아니라 run 시작에 거절한다.
        self.rust_slippage = slippage_config(self.slippage_model) if core in RUST_CORES else None
        self.broker = BrokerSim(
            config.fee_bps,
            slippage,
            max_participation,
            pricing=make_pricing(core),
            quote_core=make_quote_core(core),
        )
        self.router = (
            None
            if self.order_manager is None
            else DecisionRouter(requirements.actions, self.order_manager, requirements.features)
        )
        self.store: EventStore = (
            PersistentEventStore(self.persistent_runtime)
            if self.persistent_runtime is not None
            else EventStore()
        )
        self.universe: UniverseResult | None = None
        self.delistings: tuple[DelistingEvent, ...] = ()

    def wants(self, kind: EventKind) -> bool:
        return kind in self.requirements.events

    def wants_feature(self, feature: EngineFeature) -> bool:
        return feature in self.requirements.features


class BacktestEngine:
    def __init__(
        self,
        config: RunConfig,
        capabilities: EngineCapabilities | None = None,
        *,
        slippage: SlippageModel | None = None,
        max_participation: float | None = None,
        core: str = "python",
    ) -> None:
        """
        Args:
            config: 재현에 필요한 실행 설정 (초기 현금, 수수료 등).
            capabilities: 엔진 구현 상태 표. 기본은 reference 엔진.
            slippage: 체결가 슬리피지 모델. 기본 NoSlippage.
            max_participation: 기준 거래량(`Bar.liquidity_volume`, 없으면 세션 거래량) 대비 체결
                상한 (0, 1]. None이면 무제한.
                Action의 ExecutionPolicy.max_participation이 있으면 그 값이 우선한다.
            core: "python"(기본) 또는 persistent 엔진인 "rust". 전환 호환 alias는
                "rust_persistent", 구 세션 코어는 deprecated "rust_legacy"다.
        """
        self._config = config
        self._capabilities = (
            capabilities if capabilities is not None else reference_engine_capabilities()
        )
        self._slippage = slippage
        self._max_participation = max_participation
        self._core = core
        self._event_store: EventStore | None = None

    @property
    def capabilities(self) -> EngineCapabilities:
        return self._capabilities

    @property
    def event_store(self) -> EventStore:
        """직전 run의 append-only 이벤트 로그. run() 전에 조회하면 오류."""
        if self._event_store is None:
            raise RuntimeError(
                f"event store is only available after run() — run_id={self._config.run_id}"
            )
        return self._event_store

    def run(
        self,
        strategy: Strategy,
        feed: DataFeed,
        *,
        corporate_actions: Iterable[CorporateActionEvent] | None = None,
        delistings: Iterable[DelistingEvent] = (),
        universe: UniverseResult | None = None,
    ) -> BacktestResult:
        """
        Args:
            strategy: 실행할 전략. requirements()가 먼저 Capability 검증을 통과해야 한다.
            feed: 세션순 MarketSnapshot 공급자.
            corporate_actions: 기간 안의 자본변동 사건. 확인된 분할·병합(SPLIT/REVERSE_SPLIT)은
                사건 세션 시작 시 보유 포지션에 적용되고, 모든 사건은 기록되며 선언한 전략에
                전달된다. 사건 세션에 해당 종목 Bar가 없으면 CorporateActionWithoutBar.
            delistings: 상장이 끝난 종목의 정산. 정산 세션의 자본변동 뒤·주문 체결 앞에 보유를
                마지막 종가로 현금화한다. 정산 세션이 feed에 없으면 ValueError.
            universe: 세션별 상장 종목 구간. 주면 ctx.universe()가 그 세션 구성을 돌려준다.
        """
        if self._core == "rust_legacy":
            warnings.warn(
                'core="rust_legacy" and backtest_core.process_market() are deprecated; '
                'use core="rust"',
                DeprecationWarning,
                stacklevel=2,
            )
        # 1. Capability 검증은 첫 Bar를 읽기 전, 전략 등록 직후 수행한다.
        validated = prepare_strategy(strategy, self._capabilities)
        try:
            run = _Run(
                self._config,
                validated.strategy,
                validated.requirements,
                self._slippage,
                self._max_participation,
                self._core,
            )
        except BaseException as error:
            self._raise_if_rust_panic(error, None)
            raise
        self._event_store = run.store
        try:
            return self._execute(run, feed, corporate_actions, tuple(delistings), universe)
        except BaseException as error:
            self._raise_if_rust_panic(error, run.persistent_runtime)
            raise

    @staticmethod
    def _raise_if_rust_panic(error: BaseException, runtime: Any | None) -> None:
        error_type = type(error)
        if error_type.__name__ != "PanicException" or error_type.__module__ != "pyo3_runtime":
            return
        detail = f"Rust core panic — {error}"
        if runtime is not None:
            try:
                runtime.poison(detail)
            except BaseException:
                # 원래 panic을 안정적인 엔진 예외로 바꾸는 것이 우선이다.
                pass
        raise RustCorePanic(detail) from error

    def _execute(
        self,
        run: _Run,
        feed: DataFeed,
        corporate_actions: Iterable[CorporateActionEvent] | None,
        delistings: tuple[DelistingEvent, ...],
        universe: UniverseResult | None,
    ) -> BacktestResult:
        run.universe = universe
        if self._config.max_gross_leverage > 1.0 and not run.wants_feature(EngineFeature.MARGIN):
            raise UndeclaredFeatureUsed(
                f"max_gross_leverage={self._config.max_gross_leverage} requires MARGIN feature "
                f"declared in requirements() — run_id={self._config.run_id} "
                f"declared={sorted(f.value for f in run.requirements.features)}"
            )
        if corporate_actions is None:
            if run.wants(EventKind.CORPORATE_ACTION):
                raise CorporateActionsNotProvided(
                    f"strategy declared EventKind.CORPORATE_ACTION but run() got no "
                    f"corporate_actions — run_id={self._config.run_id}; pass the port result "
                    f"(possibly an empty tuple) explicitly"
                )
            corporate_actions = ()
        session_index = {ts: index for index, ts in enumerate(feed.sessions)}
        for delisting in delistings:
            if delisting.ts not in session_index:
                raise ValueError(
                    f"delisting settlement session is not in the feed — "
                    f"instrument={delisting.instrument.symbol} ts={delisting.ts} "
                    f"feed_sessions={len(feed)}"
                )
        if run.persistent_runtime is not None:
            return self._execute_persistent(
                run,
                feed,
                tuple(corporate_actions),
                [
                    (
                        session_index[item.ts],
                        instrument_key(item.instrument),
                        item.instrument.symbol,
                        item.worthless,
                    )
                    for item in delistings
                ],
            )
        run.delistings = delistings

        queue = self._queue(run)
        order_manager = self._orders(run)
        pending_actions = self._pending_actions(run)
        # 사건은 해당 종목이 실제로 거래되는 첫 세션(사건 세션 이후)에 적용한다 — 원장의
        # 분할 세션이 거래정지 행이라 feed에서 빠지는 경우 다음 거래일 시가로 정산한다.
        for action in corporate_actions:
            settle_ts = self._settlement_session(feed, action)
            pending_actions[settle_ts].append(action)

        for snapshot in feed.snapshots():
            queue.push(snapshot.ts, EventPriority.MARKET, MarketArrived(snapshot))

        while queue:
            event = queue.pop()
            match event:
                case MarketArrived(snapshot=snapshot):
                    self._on_market(run, snapshot, feed)
                case FillOccurred(fill=fill, snapshot=snapshot):
                    self._ledger(run).apply(fill)
                    run.store.append(fill.ts, RecordKind.FILL, fill)
                    # 매도 거래세는 그 체결 바로 뒤에 청구·기록한다. 매수 여력은 체결을 계획할 때
                    # 이미 같은 금액을 뺐다(`_apply_quote`).
                    tax = sell_tax(fill)
                    if tax is not None:
                        self._ledger(run).charge(tax)
                        run.store.append(tax.ts, RecordKind.COST, tax)
                case StrategyNotify(event=strategy_event, snapshot=snapshot):
                    self._dispatch(run, strategy_event, snapshot)
                case SessionClose(snapshot=snapshot):
                    self._on_session_close(run, snapshot)
                case OrderPlaced(order=order):
                    order_manager.place(order)
                    run.store.append(order.ts, RecordKind.ORDER, order)

        # 남은 주문은 결과에서 조용히 사라지지 않도록 취소로 기록한다. 마지막 세션에 낸
        # DAY/IOC/FOK는 "당일 만료", GTC만 "run 종료"가 사유다.
        remaining_entries = order_manager.drain()
        if remaining_entries:
            last_ts = feed.sessions[-1]
        for entry in remaining_entries:
            tif = entry.order.time_in_force
            reason = (
                "run ended with GTC order still open — "
                if tif is TimeInForce.GTC
                else f"{tif.value} order expired at last session — "
            )
            run.store.append(
                last_ts,
                RecordKind.ORDER_UPDATE,
                OrderUpdateEvent(
                    ts=last_ts,
                    order_id=entry.order_id,
                    status=OrderStatus.CANCELLED,
                    detail=(
                        f"{reason}instrument={entry.order.instrument.symbol} "
                        f"remaining={entry.remaining}"
                    ),
                ),
            )

        return BacktestResult(
            run_id=self._config.run_id,
            snapshots=run.store.snapshots(),
            orders=run.store.orders(),
            fills=run.store.fills(),
        )

    @staticmethod
    def _ledger(run: _Run) -> PortfolioLedger:
        if run.portfolio is None:
            raise CoreUnavailable("python session loop requires a Python-side portfolio ledger")
        return run.portfolio

    @staticmethod
    def _orders(run: _Run) -> OrderManager:
        if run.order_manager is None:
            raise CoreUnavailable("python session loop requires a Python-side order manager")
        return run.order_manager

    @staticmethod
    def _queue(run: _Run) -> EventQueue:
        if run.queue is None:
            raise CoreUnavailable("python session loop requires a Python-side event queue")
        return run.queue

    @staticmethod
    def _pending_actions(run: _Run) -> dict[datetime, list[CorporateActionEvent]]:
        if run.corporate_actions is None:
            raise CoreUnavailable(
                "python session loop requires a Python-side corporate action calendar"
            )
        return run.corporate_actions

    # --- persistent Rust 경로 ---------------------------------------------------

    def _execute_persistent(
        self,
        run: _Run,
        feed: DataFeed,
        corporate_actions: tuple[CorporateActionEvent, ...],
        delistings: list[tuple[int, str, str, bool]],
    ) -> BacktestResult:
        """Rust runtime이 세션 루프를 돌리고 Python은 전략 콜백에서만 개입한다.

        `drive()`는 다음 전략 콜백까지 MARKET/FILL/NOTIFY/SESSION_CLOSE/ORDER를 내부에서
        처리하고 프레임을 돌려준다. 프레임이 없으면 큐가 비었다는 뜻이다.
        """
        runtime = run.persistent_runtime
        store = run.store
        if runtime is None or not isinstance(store, PersistentEventStore):
            raise CoreUnavailable("persistent Rust path requires its runtime and event store")
        # 확장 심볼은 드레인 전에 한 번만 해석한다 — except 절에서 해석하면 조회가 실패할 때
        # 원래 예외가 CoreUnavailable에 가려진다.
        route_error_type = route_error_exception()
        instruments = self._load_persistent_feed(run, feed)
        store.bind_feed(feed, instruments)
        self._configure_persistent_run(run, feed)

        # 사건은 해당 종목이 실제로 거래되는 첫 세션(사건 세션 이후)에 적용한다 — 원장의
        # 분할 세션이 거래정지 행이라 feed에서 빠지는 경우 다음 거래일 시가로 정산한다.
        rows: list[tuple[int, str, str, str, str, str, bool]] = []
        for action in corporate_actions:
            session_index = runtime.settlement_session_index(
                instrument_key(action.instrument), str(action.ts)
            )
            if session_index is None:
                raise CorporateActionWithoutBar(
                    f"no traded session for instrument at or after corporate action — "
                    f"instrument={action.instrument.symbol} ts={action.ts} "
                    f"action={action.action_type.value} ratio={action.ratio} "
                    f"feed_sessions={len(feed)} "
                    f"last_session={feed.sessions[-1] if len(feed) else None}"
                )
            rows.append(
                (
                    session_index,
                    instrument_key(action.instrument),
                    action.instrument.symbol,
                    action.action_type.value,
                    str(action.ratio),
                    str(action.ts),
                    action.action_type in PRICE_ADJUSTING_ACTION_TYPES,
                )
            )
        store.bind_corporate_actions(corporate_actions)
        runtime.load_corporate_actions(rows)
        runtime.load_delistings(delistings)
        if isinstance(run.strategy, DeclarativeTapeStrategy):
            # 결정 표를 Rust에 넘기면 drive()가 콜백 없이 완주한다 — 아래 루프는 프레임을
            # 받지 않는다.
            self._load_target_tape(run, feed, store)

        while (frame := self._drive(runtime, route_error_type)) is not None:
            event = store.frame_event(frame)
            context = RustStrategyContext(
                now=store.session_ts(frame.session_index),
                frame=frame,
                store=store,
                history_store=run.history_store,
                declared=run.declared,
                universe_source=run.universe,
            )
            try:
                decision = run.strategy.on_event(context, event)
            except BaseException as error:
                runtime.fail_callback(frame.token, f"{type(error).__name__}: {error}")
                raise
            if not supports_basic_decision(decision):
                runtime.fail_callback(
                    frame.token,
                    f"unsupported strategy decision — type={type(decision).__name__}",
                )
                raise RuntimeError(
                    "persistent Rust router does not support a returned strategy action"
                )
            store.stage_decision(decision)
            decision_id, error_wire = runtime.submit_decision(
                frame.token, decision_to_wire(decision)
            )
            store.record_callback(event, decision_id, decision)
            store.register_decision(decision_id, decision)
            if error_wire is not None:
                raise route_error_from(error_wire)

        store.finish()
        return BacktestResult.lazy(
            run_id=self._config.run_id,
            snapshots=store.snapshots,
            orders=store.orders,
            fills=store.fills,
        )

    @staticmethod
    def _load_target_tape(run: _Run, feed: DataFeed, store: PersistentEventStore) -> None:
        runtime = run.persistent_runtime
        strategy = run.strategy
        if runtime is None or not isinstance(strategy, DeclarativeTapeStrategy):
            raise CoreUnavailable(
                "declarative tape requires the persistent runtime and an explicit "
                f"DeclarativeTapeStrategy subclass — strategy={type(strategy).__name__} "
                f"runtime={'missing' if runtime is None else 'present'}"
            )
        # Python 경로는 `frames.get(event.ts.date())`이므로 같은 날짜의 세션(일중 다중 세션)이
        # 여럿이면 모두 같은 프레임을 받는다. 날짜당 index 목록으로 매핑해 Rust에도 같게 배정한다.
        sessions_by_date: dict[date, list[int]] = {}
        for index, ts in enumerate(feed.sessions):
            sessions_by_date.setdefault(ts.date(), []).append(index)
        frames_by_session: dict[int, TapeFrame] = {}
        rows = []
        for frame_date, frame in strategy.tape_frames().items():
            # 세션이 아닌 날짜의 프레임은 Python 경로에서도 dict 조회에 실패해 무시된다.
            for session_index in sessions_by_date.get(frame_date, ()):
                frames_by_session[session_index] = frame
                rows.append(
                    (
                        session_index,
                        [target_wire(target) for target in frame.action.targets],
                        frame.action.scope.value,
                        execution_wire(frame.action),
                        frame.reason,
                    )
                )
        store.bind_tape(frames_by_session)
        runtime.load_target_tape(rows, strategy.idle_reason)

    @staticmethod
    def _drive(
        runtime: Any,  # reason: pyo3 확장 모듈(backtest_core) stub 부재
        route_error_type: type[BaseException],
    ) -> Any | None:
        """Rust 드라이버를 한 번 전진시키고, 도메인 오류를 엔진 예외로 바꾼다.

        Args:
            runtime: persistent Rust runtime.
            route_error_type: 라우팅 오류 예외 타입. 호출 전에 해석해 넘긴다.
        """
        try:
            return runtime.drive()
        except route_error_type as error:
            code, detail = error.args
            raise route_error_from((code, detail)) from error
        except ValueError as error:
            message = str(error)
            if message.startswith("equity_wiped_out: "):
                raise EquityWipedOut(message.removeprefix("equity_wiped_out: ")) from error
            if message.startswith("negative_position: "):
                raise NegativePositionError(message.removeprefix("negative_position: ")) from error
            if message.startswith("negative_cash: "):
                raise NegativeCashError(message.removeprefix("negative_cash: ")) from error
            raise

    def _configure_persistent_run(self, run: _Run, feed: DataFeed) -> None:
        runtime = run.persistent_runtime
        if runtime is None:
            raise CoreUnavailable("persistent Rust path requires its runtime")
        schedule = run.requirements.schedule
        if isinstance(schedule, EverySession):
            schedule_wire = "every_session"
        elif isinstance(schedule, MonthEndSession):
            schedule_wire = "month_end"
        else:
            raise TypeError(f"unsupported persistent schedule — got {type(schedule).__name__}")
        runtime.configure_run(
            run.broker.fee_rate,
            None if run.max_participation is None else str(run.max_participation),
            run.rust_slippage,
            schedule_wire,
            self._config.short_borrow_bps_annual,
            self._config.margin_interest_bps_annual,
            self._config.annualization_days,
            run.warmup_sessions,
            run.wants(EventKind.FILL),
            run.wants(EventKind.ORDER_UPDATE),
            run.wants(EventKind.CORPORATE_ACTION),
            # 세션마다의 매도 거래세율. 날짜 → 세율 조회는 `RunConfig` 하나가 한다.
            [self._config.sell_tax_rate(ts.date()) for ts in feed.sessions],
        )

    # --- 세션 처리 -----------------------------------------------------------

    @staticmethod
    def _load_persistent_feed(run: _Run, feed: DataFeed) -> tuple[InstrumentId, ...]:
        """전체 feed를 columnar batch로 한 번 전송한다.

        instrument id 순서의 registry를 돌려준다 — 호출부가 EventStore에 같은 순서로 묶어
        결과 테이블의 종목 조회표로 쓴다.
        """
        runtime = run.persistent_runtime
        if runtime is None:
            raise CoreUnavailable("persistent Rust feed requires its runtime")
        # feed가 열을 그대로 준다 — bar 단위 Python 루프도, 열마다 도는 comprehension도 없다.
        # 열로 적재한 feed(워크벤치 어댑터 경로)는 여기서 `Bar` 객체를 한 개도 만들지 않는다.
        columns = feed.columns()
        instruments = columns.instruments
        keys = [instrument_key(instrument) for instrument in instruments]
        # `instrument_key`는 필드를 ':'로 이어 붙이므로 필드 안에 ':'가 있으면 서로 다른
        # InstrumentId가 같은 key를 낼 수 있다 (예: symbol="A:B"와 venue="KRX:A"). 그러면
        # 원장·마크·심볼 표가 두 종목을 한 종목으로 합쳐 조용히 섞인다. Rust 적재도 같은
        # 상황을 거부하지만(등록부 key 하나에 symbol 둘), 여기서 먼저 잡아야 어느 두 종목이
        # 부딪혔는지 알려줄 수 있다 — 메시지 정본은 이쪽이다.
        owner_by_key: dict[str, InstrumentId] = {}
        for instrument, key in zip(instruments, keys, strict=True):
            previous = owner_by_key.setdefault(key, instrument)
            if previous is not instrument:
                raise ValueError(
                    f"instrument key collision — key={key!r} instruments=["
                    f"{_instrument_text(previous)}, {_instrument_text(instrument)}] "
                    f"registry={len(instruments)} (a ':' inside venue/symbol/currency "
                    f"makes two instruments share one key)"
                )
        symbols = [instrument.symbol for instrument in instruments]
        sessions = [str(ts) for ts in feed.sessions]
        runtime.load_feed(
            keys,
            symbols,
            sessions,
            columns.offsets,
            columns.instrument_ids,
            columns.opens,
            columns.highs,
            columns.lows,
            columns.closes,
            columns.volumes,
            columns.liquidity_volumes,
            columns.impact_scales,
        )
        return instruments

    def _on_market(self, run: _Run, snapshot: MarketSnapshot, feed: DataFeed) -> None:
        run.history_store.append(snapshot)
        run.store.append(snapshot.ts, RecordKind.MARKET, snapshot)
        order_manager = self._orders(run)
        queue = self._queue(run)
        portfolio = self._ledger(run)

        def update(
            order_id: str,
            status: OrderStatus,
            detail: str | None,
            reason_code: str | None = None,
            cap_volume: int | None = None,
        ) -> None:
            self._record_update(
                run,
                OrderUpdateEvent(
                    ts=snapshot.ts,
                    order_id=order_id,
                    status=status,
                    detail=detail,
                    reason_code=reason_code,
                    cap_volume=cap_volume,
                ),
                snapshot,
            )

        # 자본변동은 이 세션의 어떤 체결보다 먼저 적용한다 — 분할 후 가격으로 체결되는
        # 주문이 분할 전 수량과 섞이면 안 된다.
        for action in self._pending_actions(run).get(snapshot.ts, ()):
            self._apply_corporate_action(run, action, snapshot, update)

        # 상장이 끝난 보유도 주문 체결보다 먼저 정산한다 — 돌아온 현금을 이 세션 매수가 쓴다.
        for delisting in run.delistings:
            if delisting.ts == snapshot.ts:
                self._settle_delisting(run, delisting, snapshot, feed, update)

        if run.core == "rust_legacy":
            self._on_market_rust(run, snapshot, update)
            queue.push(snapshot.ts, EventPriority.SESSION_CLOSE, SessionClose(snapshot))
            return

        # 매도 먼저 처리해 매수가 쓸 수 있는 현금을 확정한다 (결정론적 규칙).
        due = sorted(
            order_manager.due(snapshot),
            key=lambda entry: (entry.order.side is not Side.SELL, entry.order_id),
        )
        power = make_buying_power(
            run.core,
            portfolio.snapshot(snapshot.ts),
            run.config.max_gross_leverage,
            run.wants_feature(EngineFeature.MARGIN),
        )
        # 바스켓 그룹은 leg를 함께 견적해 정책을 판정한 뒤 체결한다 (단일 주문보다 먼저).
        for group in order_manager.open_groups():
            self._process_group(run, group, snapshot, power, update)
        for entry in due:
            order = entry.order
            quote = run.broker.quote(
                entry,
                snapshot.bar(order.instrument),
                power.available,
                held=power.quantity_of(order.instrument),
                leverage=power.leverage,
                held_mark=power.mark_of(order.instrument),
                valuation=power.valuation,
                execution_state=power.execution_state(order.instrument),
                sell_tax_rate=run.config.sell_tax_rate(snapshot.ts.date()),
            )
            if quote.quantity > 0:
                self._apply_quote(run, entry, quote, quote.quantity, snapshot, power, update)
            elif quote.status is ExecutionStatus.TRIGGERED_UNFILLED:
                order_manager.mark_triggered(order.order_id)
                update(
                    order.order_id,
                    OrderStatus.TRIGGERED,
                    f"stop triggered, limit not met — instrument={order.instrument.symbol} "
                    f"stop={order.stop_price} limit={order.limit_price} ts={snapshot.ts}",
                )
            elif (
                quote.status
                in (
                    ExecutionStatus.REJECTED_NO_CASH,
                    ExecutionStatus.NOT_FILLED,
                )
                and quote.detail is not None
            ):
                # 여력 0·유동성 0은 이 세션의 사정일 뿐이다 — 주문은 TIF대로 대기하고 사유만 남긴다.
                update(
                    order.order_id,
                    OrderStatus.OPEN,
                    quote.detail,
                    quote.reason_code,
                    quote.cap_volume,
                )
            elif quote.status is ExecutionStatus.FOK_REJECTED:
                order_manager.remove(order.order_id)
                update(order.order_id, OrderStatus.CANCELLED, quote.detail)

        # DAY/IOC/FOK 주문은 이 세션이 지나면 소멸한다 — bar가 없어 시도조차 못 한 경우 포함.
        for entry in order_manager.open_entries():
            order = entry.order
            if order.time_in_force is TimeInForce.GTC:
                continue
            order_manager.remove(order.order_id)
            if snapshot.has(order.instrument):
                reason = (
                    f"{order.time_in_force.value} order expired unfilled — "
                    f"instrument={order.instrument.symbol} remaining={entry.remaining} "
                    f"ts={snapshot.ts}"
                )
            else:
                reason = (
                    f"no bar for instrument in session — "
                    f"instrument={order.instrument.symbol} ts={snapshot.ts}"
                )
            update(order.order_id, OrderStatus.CANCELLED, reason)

        queue.push(snapshot.ts, EventPriority.SESSION_CLOSE, SessionClose(snapshot))

    def _on_market_rust(
        self,
        run: _Run,
        snapshot: MarketSnapshot,
        update: _UpdateRecorder,
    ) -> None:
        """세션 MARKET 처리를 Rust `process_market`에 맡기고 계획(ops)을 순서대로 적용한다."""
        core = importlib.import_module("backtest_core")
        order_manager = self._orders(run)
        queue = self._queue(run)
        power = make_buying_power(
            run.core,
            self._ledger(run).snapshot(snapshot.ts),
            run.config.max_gross_leverage,
            run.wants_feature(EngineFeature.MARGIN),
        )
        if not isinstance(power, RustBuyingPower):  # 코어가 rust면 항상 Rust 누산기다
            raise CoreUnavailable("rust session core requires the rust buying-power tracker")
        entries = []
        for entry in order_manager.open_entries():
            order = entry.order
            override = participation_of(order)
            entries.append(
                (
                    order.order_id,
                    instrument_key(order.instrument),
                    order.instrument.symbol,
                    order.side.value,
                    order.order_type.value,
                    (
                        None if order.limit_price is None else float(order.limit_price),
                        None if order.stop_price is None else float(order.stop_price),
                        None if order.limit_price is None else str(order.limit_price),
                        None if order.stop_price is None else str(order.stop_price),
                    ),
                    order.time_in_force.value,
                    int(entry.remaining),
                    entry.triggered,
                    order.group_id,
                    None if override is None else str(override),
                )
            )
        groups = [
            (g.group_id, g.policy.value, list(g.order_ids)) for g in order_manager.open_groups()
        ]
        bars = {
            instrument_key(bar.instrument): (
                bar.open,
                bar.high,
                bar.low,
                bar.volume,
                bar.cap_volume,
                bar.impact_scale or 0.0,
            )
            for bar in snapshot.bars
        }
        default = None if run.max_participation is None else str(run.max_participation)
        ops = core.process_market(
            str(snapshot.ts),
            entries,
            groups,
            bars,
            power.inner,
            run.broker.fee_rate,
            default,
            run.rust_slippage,
            run.config.sell_tax_rate(snapshot.ts.date()),
        )
        for op in ops:
            kind, order_id, quantity, price, slip, fee, payload, fill_tax = op[:8]
            reason_code, cap_volume = op[8:] if len(op) > 8 else (None, None)
            match kind:
                case "fill":
                    entry = order_manager.get(order_id)
                    if entry is None:
                        raise RuntimeError(
                            f"rust core filled an order that is not open — order_id={order_id}"
                        )
                    fill = FillEvent(
                        fill_id=order_manager.next_fill_id(),
                        order_id=order_id,
                        ts=snapshot.ts,
                        instrument=entry.order.instrument,
                        quantity=Decimal(quantity),
                        side=entry.order.side,
                        price=price,
                        fee=fee,
                        slippage_per_share=slip,
                        cap_volume=snapshot.bar(entry.order.instrument).cap_volume,
                        sell_tax=fill_tax,
                    )
                    queue.push(fill.ts, EventPriority.FILL, FillOccurred(fill, snapshot))
                    if run.wants(EventKind.FILL):
                        queue.push(fill.ts, EventPriority.NOTIFY, StrategyNotify(fill, snapshot))
                    order_manager.settle(order_id, fill.quantity)
                case "update":
                    status_text, _, detail = payload.partition("|")
                    update(
                        order_id, OrderStatus(status_text), detail or None, reason_code, cap_volume
                    )
                case "trigger":
                    order_manager.mark_triggered(order_id)
                case "remove":
                    order_manager.remove(order_id)
                case "drop_group":
                    order_manager.drop_group(order_id)
                case _:
                    raise RuntimeError(f"unknown op from rust core — kind={kind!r}")

    @staticmethod
    def _settlement_session(feed: DataFeed, action: CorporateActionEvent) -> datetime:
        for snapshot in feed.snapshots():
            if snapshot.ts >= action.ts and snapshot.has(action.instrument):
                return snapshot.ts
        raise CorporateActionWithoutBar(
            f"no traded session for instrument at or after corporate action — "
            f"instrument={action.instrument.symbol} ts={action.ts} "
            f"action={action.action_type.value} ratio={action.ratio} "
            f"feed_sessions={len(feed)} last_session={feed.sessions[-1] if len(feed) else None}"
        )

    def _apply_quote(
        self,
        run: _Run,
        entry: OpenOrder,
        quote: Quote,
        quantity: Decimal,
        snapshot: MarketSnapshot,
        power: BuyingPowerTracker,
        update: _UpdateRecorder,
    ) -> None:
        """견적을 실제 체결로 확정한다: Fill 큐 적재, 잔량 갱신, 상태 기록, 여력 소모."""
        order = entry.order
        order_manager = self._orders(run)
        queue = self._queue(run)
        fill = run.broker.fill(
            quote,
            entry,
            snapshot.bar(order.instrument),
            order_manager.next_fill_id(),
            quantity,
            sell_tax_rate=run.config.sell_tax_rate(snapshot.ts.date()),
        )
        power.consume_quantity(
            fill.instrument, fill.side, fill.quantity, fill.price, fill.fee, fill.sell_tax
        )
        queue.push(fill.ts, EventPriority.FILL, FillOccurred(fill, snapshot))
        if run.wants(EventKind.FILL):
            # FILL 알림은 그 체결이 만든 ORDER_UPDATE 알림보다 먼저 큐에 실린다 (인과 순서).
            # NOTIFY(25) > FILL(20)이라 알림 시점엔 포트폴리오에 이미 반영돼 있다.
            queue.push(fill.ts, EventPriority.NOTIFY, StrategyNotify(fill, snapshot))
        left = order_manager.settle(order.order_id, fill.quantity)
        if left == 0:
            update(order.order_id, OrderStatus.FILLED, None)
        else:
            # STOP/STOP_LIMIT이 발동해 일부만 체결됐으면 잔량은 발동 상태를 유지한다.
            if order.order_type in (OrderType.STOP, OrderType.STOP_LIMIT) and not entry.triggered:
                order_manager.mark_triggered(order.order_id)
            update(order.order_id, OrderStatus.PARTIALLY_FILLED, quote.detail)

    def _process_group(
        self,
        run: _Run,
        group: BasketGroup,
        snapshot: MarketSnapshot,
        power: BuyingPowerTracker,
        update: _UpdateRecorder,
    ) -> None:
        order_manager = self._orders(run)
        entries = order_manager.group_entries(group.group_id)
        policy = group.policy
        diagnostics: dict[str, Quote] = {}

        def cancel_all(reason: str) -> None:
            for entry in entries:
                order_manager.remove(entry.order_id)
                update(
                    entry.order_id,
                    OrderStatus.CANCELLED,
                    f"basket {policy.value} — {reason} group_id={group.group_id} "
                    f"remaining={entry.remaining} ts={snapshot.ts}",
                    diagnostics[entry.order_id].reason_code
                    if entry.order_id in diagnostics
                    else None,
                    diagnostics[entry.order_id].cap_volume
                    if entry.order_id in diagnostics
                    else None,
                )
            order_manager.drop_group(group.group_id)

        missing = [
            e.order.instrument.symbol for e in entries if not snapshot.has(e.order.instrument)
        ]
        if missing and policy is not GroupPolicy.BEST_EFFORT:
            cancel_all(f"leg without bar in session instruments={missing}")
            return
        if policy is not GroupPolicy.BEST_EFFORT and len(entries) < len(group.order_ids):
            # 라우팅 이후 leg가 취소·정정·자본변동으로 사라졌다 — 남은 leg만으로 판정하면
            # "한쪽만 체결" 사고가 된다.
            gone = sorted(set(group.order_ids) - {e.order_id for e in entries})
            cancel_all(f"leg(s) no longer open before group execution missing={gone}")
            return

        # 1) 견적 패스: 매도 leg 먼저, 매도 대금이 매수 leg 여력에 반영되도록 순차 소모.
        legs = sorted(
            (e for e in entries if snapshot.has(e.order.instrument)),
            key=lambda e: (e.order.side is not Side.SELL, e.order_id),
        )
        checkpoint = power.checkpoint()
        tax_rate = run.config.sell_tax_rate(snapshot.ts.date())
        quotes: list[tuple[OpenOrder, Quote]] = []
        for entry in legs:
            quote = run.broker.quote(
                entry,
                snapshot.bar(entry.order.instrument),
                power.available,
                held=power.quantity_of(entry.order.instrument),
                leverage=power.leverage,
                held_mark=power.mark_of(entry.order.instrument),
                valuation=power.valuation,
                execution_state=power.execution_state(entry.order.instrument),
                sell_tax_rate=tax_rate,
            )
            quotes.append((entry, quote))
            if quote.reason_code is not None:
                diagnostics[entry.order_id] = quote
            if quote.quantity > 0:
                order = entry.order
                notional = float(quote.quantity) * quote.price
                power.consume_quantity(
                    order.instrument,
                    order.side,
                    quote.quantity,
                    quote.price,
                    run.broker.fee_for(notional),
                    sell_tax_amount(order.side, quote.quantity, quote.price, tax_rate),
                )
        power.restore(checkpoint)

        # 2) 정책 판정 후 실제 체결 (여력은 실제 체결로 다시 소모).
        if policy is GroupPolicy.BEST_EFFORT:
            for entry, quote in quotes:
                if quote.quantity > 0:
                    self._apply_quote(run, entry, quote, quote.quantity, snapshot, power, update)
            # 잔량이 남은 leg(GTC)는 다음 세션에도 그룹 경로로 재시도한다 — 그룹을 버리면
            # due()에서도 open_groups()에서도 보이지 않아 영영 체결되지 않는다.
            if not order_manager.group_entries(group.group_id):
                order_manager.drop_group(group.group_id)
            return

        if policy is GroupPolicy.ALL_OR_NONE:
            short = [
                f"{e.order.instrument.symbol}:{q.quantity}/{e.remaining}"
                for e, q in quotes
                if q.quantity < e.remaining
            ]
            if short:
                cancel_all(f"not fillable in full legs={short}")
                return
            for entry, quote in quotes:
                self._apply_quote(run, entry, quote, quote.quantity, snapshot, power, update)
            order_manager.drop_group(group.group_id)
            return

        # PROPORTIONAL: 가장 낮은 체결 비율 leg(j)에 맞춰 전 leg 축소, 잔량은 취소.
        # 비율을 Decimal로 굴리면 1/3 같은 값이 제약 leg 자신을 0주로 만든다 — 정수 교차곱으로
        # floor(remaining_i × q_j / remaining_j)를 정확히 계산한다.
        tight_entry, tight_quote = min(
            quotes, key=lambda item: item[1].quantity / item[0].remaining
        )
        if tight_quote.quantity <= 0:
            cancel_all("no leg fillable")
            return
        scale = tight_quote.quantity / tight_entry.remaining
        tight_remaining = tight_entry.remaining
        # 체결이 remaining을 갱신하므로 수량은 전부 먼저 확정한다.
        planned = [
            (entry, quote, (entry.remaining * tight_quote.quantity) // tight_remaining)
            for entry, quote in quotes
        ]
        for entry, _quote, quantity in planned:
            if quantity > 0:
                # 정수 축소는 매도 대금·숏 청산 여력을 비례 보존하지 않는다.
                # 현재 장부로 최종 수량을 다시 견적한다.
                quote = run.broker.constrain_quote(
                    entry,
                    _quote,
                    quantity,
                    snapshot.bar(entry.order.instrument),
                    power.available,
                    held=power.quantity_of(entry.order.instrument),
                    leverage=power.leverage,
                    held_mark=power.mark_of(entry.order.instrument),
                    valuation=power.valuation,
                    execution_state=power.execution_state(entry.order.instrument),
                    sell_tax_rate=tax_rate,
                )
                if quote.quantity > 0:
                    self._apply_quote(run, entry, quote, quote.quantity, snapshot, power, update)
        for entry in order_manager.group_entries(group.group_id):
            order_manager.remove(entry.order_id)
            update(
                entry.order_id,
                OrderStatus.CANCELLED,
                f"basket proportional remainder cancelled — scale={scale:.6f} "
                f"group_id={group.group_id} remaining={entry.remaining} ts={snapshot.ts}",
            )
        order_manager.drop_group(group.group_id)

    def _apply_corporate_action(
        self,
        run: _Run,
        action: CorporateActionEvent,
        snapshot: MarketSnapshot,
        update: _UpdateRecorder,
    ) -> None:
        # _settlement_session이 bar 존재를 보장한다. 기록·적용 시각은 정산 세션이다.
        run.store.append(snapshot.ts, RecordKind.CORPORATE_ACTION, action)
        confirmed = action.action_type in PRICE_ADJUSTING_ACTION_TYPES
        order_manager = self._orders(run)
        remaining_by_id = {
            entry.order_id: entry.remaining for entry in order_manager.open_entries()
        }
        # 가격 수준이 무의미해지는 확인된 분할·병합만 대기 주문을 취소한다 (스펙 결정 3).
        stale_orders = order_manager.cancel_for_instrument(action.instrument) if confirmed else ()
        for stale in stale_orders:
            stale_remaining = remaining_by_id[stale.order_id]
            update(
                stale.order_id,
                OrderStatus.CANCELLED,
                f"cancelled by corporate action — instrument={action.instrument.symbol} "
                f"action={action.action_type.value} ratio={action.ratio} "
                f"event_ts={action.ts} settled_at={snapshot.ts} remaining={stale_remaining}",
            )
        if confirmed:
            applied = self._ledger(run).apply_corporate_action(
                action, snapshot.bar(action.instrument).open, settled_at=snapshot.ts
            )
            if applied is not None:
                run.store.append(snapshot.ts, RecordKind.CORPORATE_ACTION_APPLIED, applied)
        if run.wants(EventKind.CORPORATE_ACTION):
            self._queue(run).push(
                snapshot.ts, EventPriority.NOTIFY, StrategyNotify(action, snapshot)
            )

    def _settle_delisting(
        self,
        run: _Run,
        delisting: DelistingEvent,
        snapshot: MarketSnapshot,
        feed: DataFeed,
        update: _UpdateRecorder,
    ) -> None:
        """보유 전량을 마지막 종가로 현금화한다. 비용은 보통 체결과 같고 거래량 한도는 없다."""
        instrument = delisting.instrument
        portfolio = self._ledger(run)
        order_manager = self._orders(run)
        held = portfolio.held_qty(instrument)
        if held == 0:
            return
        remaining_by_id = {
            entry.order_id: entry.remaining for entry in order_manager.open_entries()
        }
        for stale in order_manager.cancel_for_instrument(instrument):
            update(
                stale.order_id,
                OrderStatus.CANCELLED,
                f"cancelled by delisting settlement — instrument={instrument.symbol} "
                f"settled_at={snapshot.ts} remaining={remaining_by_id[stale.order_id]}",
            )
        side = Side.SELL if held > 0 else Side.BUY
        quantity = abs(held)
        order_id = f"delisting:{instrument.symbol}"
        price = slip = 0.0
        if not delisting.worthless:
            last_bar = self._last_bar(feed, instrument, snapshot.ts)
            slip = run.slippage_model.slippage_per_share(
                # 모델 계약을 채우는 주문일 뿐 기록하지 않는다. 정산에는 전략 판단이 없다.
                OrderEvent(
                    order_id=order_id,
                    decision_id="",
                    ts=snapshot.ts,
                    instrument=instrument,
                    quantity=quantity,
                    side=side,
                    source_action=NoAction("delisting"),
                ),
                last_bar,
                last_bar.close,
                quantity,
            )
            price = last_bar.close - slip if side is Side.SELL else last_bar.close + slip
        fill = FillEvent(
            fill_id=order_manager.next_fill_id(),
            order_id=order_id,
            ts=snapshot.ts,
            instrument=instrument,
            quantity=quantity,
            side=side,
            price=price,
            fee=float(quantity) * price * run.broker.fee_rate,
            slippage_per_share=slip,
            cap_volume=0,
            sell_tax=sell_tax_amount(
                side, quantity, price, run.config.sell_tax_rate(snapshot.ts.date())
            ),
            delisting=True,
        )
        portfolio.settle_delisting(fill)
        run.store.append(fill.ts, RecordKind.FILL, fill)
        tax = sell_tax(fill)
        if tax is not None:
            portfolio.charge(tax)
            run.store.append(tax.ts, RecordKind.COST, tax)
        if run.wants(EventKind.FILL):
            self._queue(run).push(fill.ts, EventPriority.NOTIFY, StrategyNotify(fill, snapshot))

    @staticmethod
    def _last_bar(feed: DataFeed, instrument: InstrumentId, before: datetime) -> Bar:
        found: Bar | None = None
        for snapshot in feed.snapshots():
            if snapshot.ts >= before:
                break
            if snapshot.has(instrument):
                found = snapshot.bar(instrument)
        if found is None:
            raise ValueError(
                f"delisting settlement needs a bar before the settlement session — "
                f"instrument={instrument.symbol} settled_at={before}"
            )
        return found

    def _on_session_close(self, run: _Run, snapshot: MarketSnapshot) -> None:
        portfolio = self._ledger(run)
        portfolio.mark(snapshot)
        # 세션 종료 평가 상태에서 차입·이자 비용을 발생시킨 뒤 자본 잠식을 검사한다.
        costs = session_costs(portfolio.snapshot(snapshot.ts), run.config)
        for cost in costs:
            portfolio.charge(cost)
        marked = portfolio.snapshot(snapshot.ts)
        should_dispatch = calendar.matches(run.requirements.schedule, snapshot.ts)
        for cost in costs:
            run.store.append(cost.ts, RecordKind.COST, cost)
        # 자산 0도 파산이다. 0에서 이어지면 다음 세션 수익률이 0으로 나누기가 된다(#274).
        if marked.equity <= 0:
            raise EquityWipedOut(
                f"equity fell to zero or below at session close — ts={snapshot.ts} "
                f"equity={marked.equity} cash={marked.cash} "
                f"positions={[(p.instrument.symbol, str(p.quantity)) for p in marked.positions]}"
            )
        run.store.append(snapshot.ts, RecordKind.SNAPSHOT, marked)

        if not should_dispatch:
            return
        self._dispatch(run, snapshot, snapshot, portfolio_snapshot=marked)

    # --- 전략 호출 -----------------------------------------------------------

    def _dispatch(
        self,
        run: _Run,
        event: StrategyEvent,
        market: MarketSnapshot,
        *,
        portfolio_snapshot: PortfolioSnapshot | None = None,
    ) -> None:
        """전략을 한 번 호출하고 Decision을 라우팅해 주문·상태 변경을 큐에 싣는다."""
        if run.history_store.session_count < run.warmup_sessions:
            return
        ts = market.ts
        order_manager = self._orders(run)
        if portfolio_snapshot is None:
            portfolio_snapshot = self._ledger(run).snapshot(ts)
        context = EngineStrategyContext(
            now=ts,
            snapshot=portfolio_snapshot,
            history_store=run.history_store,
            declared=run.declared,
            open_orders_snapshot=order_manager.open_orders(),
            universe_source=run.universe,
        )
        decision = run.strategy.on_event(context, event)
        decision_id = order_manager.next_decision_id()
        run.store.record_callback(event, decision_id, decision)
        run.store.append(ts, RecordKind.DECISION, DecisionRecord(decision_id, decision))

        if run.router is None:
            raise RuntimeError("python session loop requires the Python DecisionRouter")
        routing = run.router.route(decision, decision_id, portfolio_snapshot, market)
        for rounding in routing.roundings:
            run.store.append(rounding.ts, RecordKind.ROUNDING, rounding)
        for update in routing.updates:
            self._record_update(run, update, market)
        for group in routing.groups:
            order_manager.register_group(group)
        queue = self._queue(run)
        for order in routing.orders:
            queue.push(order.ts, EventPriority.ORDER, OrderPlaced(order))

    def _record_update(self, run: _Run, update: OrderUpdateEvent, market: MarketSnapshot) -> None:
        run.store.append(update.ts, RecordKind.ORDER_UPDATE, update)
        if run.wants(EventKind.ORDER_UPDATE):
            self._queue(run).push(update.ts, EventPriority.NOTIFY, StrategyNotify(update, market))
