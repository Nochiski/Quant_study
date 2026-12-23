"""Python 코어 vs Rust 코어 동일성 (6a).

Rust 확장(`backtest_core`)이 설치돼 있지 않으면 rust 파라미터는 skip한다 — CI 기본은 Python.
설치: `uv run maturin develop --manifest-path rust/backtest_core/Cargo.toml --release`
"""

from __future__ import annotations

import importlib
import random
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from backtest_engine import BacktestEngine, BacktestResult, RunConfig
from backtest_engine.data.feed import DataFeed
from backtest_engine.engine.core import (
    PortfolioLedger,
    make_persistent_runtime,
    make_portfolio,
    make_pricing,
)
from backtest_engine.engine.router import DecisionRouter
from backtest_engine.engine.slippage import FixedBpsSlippage, SqrtImpactSlippage
from backtest_engine.errors import (
    CapabilityNotImplemented,
    CoreUnavailable,
    NegativeCashError,
    NegativePositionError,
    RustCorePanic,
    SchemaVersionMismatch,
    UndeclaredActionReturned,
    UnknownOrderId,
    UnsupportedActionValue,
)
from backtest_engine.ports.execution import SlippageModel
from backtest_engine.sizing import floor_delta_shares
from backtest_engine.types.actions import (
    ActionKind,
    AdjustPosition,
    BasketAction,
    CancelOrder,
    ExecutionPolicy,
    GroupPolicy,
    LiquidatePosition,
    LiquidationPersistence,
    NotionalDelta,
    QuantityDelta,
    QuantityTarget,
    ReplaceOrder,
    SetPortfolioTarget,
    SetPositionTarget,
    StrategyAction,
    SubmitOrder,
    TargetScope,
    WeightTarget,
)
from backtest_engine.types.decision import StrategyDecision
from backtest_engine.types.events import (
    CorporateActionEvent,
    CorporateActionType,
    CostAccrued,
    CostKind,
    FillEvent,
    OrderEvent,
    OrderStatus,
    StrategyEvent,
    TargetRounding,
)
from backtest_engine.types.instruments import InstrumentId, Money
from backtest_engine.types.market import Bar, MarketSnapshot, PriceField
from backtest_engine.types.orders import (
    LimitOrderRequest,
    MarketOrderRequest,
    OrderCore,
    Side,
    StopLimitOrderRequest,
    TimeInForce,
)
from backtest_engine.types.requirements import (
    EngineFeature,
    EventKind,
    EverySession,
    HistoryRequest,
    MonthEndSession,
    StrategyRequirements,
)
from backtest_engine.types.strategy import Strategy, StrategyContext
from tests import test_basket, test_corporate_action_engine, test_margin, test_short_selling
from tests.conftest import day, make_bar, make_instrument, make_ohlc, make_snapshot
from tests.rust_core_guard import RUST_CORE
from tests.test_broker import RULE_TABLE
from tests.test_engine_golden import (
    GOLDEN_BARS,
    ScriptedStrategy,
    adjust_by,
    liquidate,
    target_70pct,
)

INSTRUMENT = make_instrument()
# rust_legacy(= backtest_core.Portfolio 단독 어댑터)를 직접 쓰는 테스트용.
# deprecation 경고는 의도된 것이라 무시한다.
LEGACY_DEPRECATION = pytest.mark.filterwarnings("ignore:.*deprecated.*:DeprecationWarning")
RUST_ENGINE_CORES = [
    pytest.param("rust", marks=RUST_CORE, id="rust"),
    pytest.param("rust_persistent", marks=RUST_CORE, id="rust_persistent"),
    pytest.param(
        "rust_legacy",
        marks=[RUST_CORE, LEGACY_DEPRECATION],
        id="rust_legacy",
    ),
]
CORES = ["python", *RUST_ENGINE_CORES]
# make_portfolio가 단독 원장을 돌려주는 코어. persistent 코어는 PersistentEngine이 원장을 소유한다.
STANDALONE_PORTFOLIO_CORES = [
    "python",
    pytest.param(
        "rust_legacy",
        marks=[RUST_CORE, LEGACY_DEPRECATION],
        id="rust_legacy",
    ),
]


@pytest.fixture(params=CORES)
def core(request: pytest.FixtureRequest) -> str:
    return request.param


# --- execution_price ------------------------------------------------------------


@RUST_CORE
def test_rule_table_identical_across_cores() -> None:
    python, rust = make_pricing("python"), make_pricing("rust")
    bar = make_ohlc(day(2), INSTRUMENT, 100.0, 110.0, 90.0, 105.0)
    for _name, open_order, _expected in RULE_TABLE:
        assert python.execution_price(open_order.order, bar, open_order.triggered) == (
            rust.execution_price(open_order.order, bar, open_order.triggered)
        ), _name


@RUST_CORE
def test_floor_delta_shares_identical() -> None:
    import backtest_core

    for notional, price in ((70_000.0, 9_999.0), (-450.0, 100.0), (0.0, 1.0), (1e12, 3.0)):
        assert int(floor_delta_shares(notional, price)) == backtest_core.floor_delta_shares(
            notional, price
        )


@RUST_CORE
def test_record_kind_codes_match_python_store() -> None:
    """레코드 kind 코드의 정본은 Python `RecordKind`가 멤버마다 박아 둔 리터럴이다.
    Rust 상수가 어긋나면 payload가 엉뚱한 kind로 materialize돼 결과가 조용히 틀어진다."""
    import backtest_core

    from backtest_engine.engine.store import RecordKind

    assert backtest_core.RECORD_KIND_CODES == {kind.value: kind.code for kind in RecordKind}


@RUST_CORE
def test_event_priorities_match_python_queue() -> None:
    """같은 세션 안의 처리 순서를 정하는 우선순위 값의 정본은 Python `EventPriority`다.
    Rust 상수가 어긋나면 이벤트 드레인 순서가 python core와 달라진다."""
    import backtest_core

    from backtest_engine.engine.queue import EventPriority

    assert backtest_core.EVENT_PRIORITIES == {
        priority.name.lower(): int(priority) for priority in EventPriority
    }


@RUST_CORE
def test_row_index_bytes_match_bench_fallback() -> None:
    """행 조회표 표현 선택(Dense / Sparse)에 쓰는 바이트 상수의 정본은 Rust `feed.rs`다.
    벤치는 확장이 없는 환경을 위해 같은 리터럴을 폴백으로 들고 있으므로 둘이 어긋나면
    `workload.row_index_expected`가 실제로 고른 표현과 다른 값을 기록한다."""
    import backtest_core

    # `scripts/`는 패키지가 아니라 실행 스크립트 디렉터리라 sys.path에 없다. 벤치 스크립트가
    # 서로를 import할 때와 같은 방식으로 이 테스트에서만 잠깐 올린다.
    scripts = str(Path(__file__).resolve().parents[1] / "scripts")
    sys.path.insert(0, scripts)
    try:
        bench = importlib.import_module("bench_universe")
    finally:
        sys.path.remove(scripts)

    assert backtest_core.ROW_INDEX_BYTES == dict(bench.ROW_INDEX_BYTES_FALLBACK)


# --- Portfolio -------------------------------------------------------------------


def fill(side: Side, quantity: int, price: float, fee: float = 0.0, seq: int = 1) -> FillEvent:
    return FillEvent(
        fill_id=f"F-{seq:06d}",
        order_id="O-000001",
        ts=day(1),
        instrument=INSTRUMENT,
        quantity=Decimal(quantity),
        side=side,
        price=price,
        fee=fee,
        slippage_per_share=0.0,
        cap_volume=1_000,
    )


def scenario(portfolio: PortfolioLedger) -> list[tuple[object, ...]]:
    """롱 → 추가 → 부분 매도 → 숏 전환 → 비용 → 분할 → 마크. 각 단계의 스냅샷 튜플을 모은다."""
    trace: list[tuple[object, ...]] = []

    def record() -> None:
        s = portfolio.snapshot(day(1))
        trace.append(
            (
                s.cash,
                tuple(
                    (
                        p.instrument.symbol,
                        p.quantity,
                        p.average_price,
                        p.market_price,
                        p.market_value,
                        p.unrealized_pnl,
                    )
                    for p in s.positions
                ),
                s.equity,
                s.gross_exposure,
            )
        )

    portfolio.apply(fill(Side.BUY, 10, 100.0, fee=1.5))
    record()
    portfolio.apply(fill(Side.BUY, 5, 130.0, seq=2))
    record()
    portfolio.mark(make_snapshot(day(2), make_bar(day(2), INSTRUMENT, 120.0, 125.0)))
    record()
    portfolio.apply(fill(Side.SELL, 8, 110.0, seq=3))
    record()
    portfolio.apply(fill(Side.SELL, 12, 115.0, fee=0.3, seq=4))  # 7 → −5 방향 전환
    record()
    portfolio.charge(
        CostAccrued(ts=day(2), kind=CostKind.SHORT_BORROW, instrument=INSTRUMENT, amount=0.07)
    )
    record()
    portfolio.apply(fill(Side.BUY, 5, 90.0, seq=5))  # 환매 → flat
    record()
    portfolio.apply(fill(Side.BUY, 7, 100.0, seq=6))
    action = CorporateActionEvent(
        ts=day(3),
        instrument=INSTRUMENT,
        action_type=CorporateActionType.SPLIT,
        ratio=Decimal("1.5"),
        detail="t",
    )
    applied = portfolio.apply_corporate_action(action, 60.0)
    assert applied is not None
    trace.append(
        (
            applied.old_quantity,
            applied.new_quantity,
            applied.old_average_price,
            applied.new_average_price,
            applied.cash_paid,
        )
    )
    record()
    return trace


@RUST_CORE
@LEGACY_DEPRECATION
def test_portfolio_scenario_identical_across_cores() -> None:
    """포트폴리오 단독 회계의 parity oracle. 엔진 코어 parity는 trace 비교 테스트가 덮는다."""
    python = scenario(make_portfolio("python", 100_000.0, allow_short=True, allow_margin=False))
    rust = scenario(make_portfolio("rust_legacy", 100_000.0, allow_short=True, allow_margin=False))
    assert python == rust


@pytest.mark.parametrize("core_name", STANDALONE_PORTFOLIO_CORES)
def test_portfolio_errors_map_to_domain_exceptions(core_name: str) -> None:
    portfolio = make_portfolio(core_name, 500.0)
    with pytest.raises(NegativeCashError, match="cash"):
        portfolio.apply(fill(Side.BUY, 10, 100.0))
    with pytest.raises(NegativePositionError, match="sell"):
        portfolio.apply(fill(Side.SELL, 1, 100.0))


def test_unavailable_core_is_an_error_not_a_fallback() -> None:
    with pytest.raises(CoreUnavailable, match="nope"):
        make_portfolio("nope", 1.0)


@RUST_CORE
@pytest.mark.parametrize("core_name", ["rust", "rust_persistent"])
def test_persistent_core_has_no_standalone_portfolio(core_name: str) -> None:
    """persistent 코어는 PersistentEngine이 원장을 소유한다 — 단독 어댑터를 주면 안 된다."""
    with pytest.raises(CoreUnavailable, match="owns its portfolio inside PersistentEngine"):
        make_portfolio(core_name, 1_000.0)


# --- Engine result diff ---------------------------------------------------------


def _engine_scenario(
    core: str,
    config: RunConfig,
    strategy: Strategy,
    feed: DataFeed,
    *,
    max_participation: float | None = None,
    corporate_actions: tuple[CorporateActionEvent, ...] | None = None,
    slippage: SlippageModel | None = None,
) -> tuple[BacktestEngine, BacktestResult]:
    engine = BacktestEngine(
        config, core=core, max_participation=max_participation, slippage=slippage
    )
    result = (
        engine.run(strategy, feed)
        if corporate_actions is None
        else engine.run(strategy, feed, corporate_actions=corporate_actions)
    )
    return engine, result


class _TwoNameReplaceStrategy:
    """두 종목 REPLACE 목표를 순서대로 내는 전략.

    정지·상폐로 바가 끊긴 보유 종목의 청산 시나리오에 쓴다.
    """

    def __init__(self, script: tuple[StrategyAction | None, ...]) -> None:
        self._script = script
        self._calls = 0

    def requirements(self) -> StrategyRequirements:
        return StrategyRequirements(
            histories=(
                HistoryRequest(
                    instruments=(_DELIST_A, _DELIST_B), field=PriceField.CLOSE, lookback=1
                ),
            ),
            schedule=EverySession(),
            events=frozenset({EventKind.MARKET}),
            actions=frozenset({ActionKind.NO_ACTION, ActionKind.SET_PORTFOLIO_TARGET}),
            features=frozenset(),
        )

    def on_event(self, ctx: StrategyContext, event: StrategyEvent) -> StrategyDecision:
        index = self._calls
        self._calls += 1
        action = self._script[index] if index < len(self._script) else None
        if action is None:
            return StrategyDecision.no_action(ctx.now, "scripted_idle")
        return StrategyDecision.of(ctx.now, action, f"scripted_{index}")


_DELIST_A, _DELIST_B = make_instrument("005930"), make_instrument("000660")


def _delisted_replace_scenario(core: str) -> tuple[BacktestEngine, BacktestResult]:
    """D1 A·B 40% 씩 → D2 시가 체결. B 는 D2 가 마지막 바(상폐). D3 REPLACE 목표에 A 만 남기면
    B 청산 주문이 나오는데 그날 B 바가 없다 — 주문은 바가 올 때까지 대기해야지 run 이 죽으면 안
    된다(실데이터 028150 GS홈쇼핑 2021-07 상폐에서 Rust 코어만 실패)."""
    bars = (
        make_ohlc(day(1), _DELIST_A, 100.0, 100.0, 100.0, 100.0, volume=1_000),
        make_ohlc(day(1), _DELIST_B, 50.0, 50.0, 50.0, 50.0, volume=1_000),
        make_ohlc(day(2), _DELIST_A, 100.0, 100.0, 100.0, 100.0, volume=1_000),
        make_ohlc(day(2), _DELIST_B, 50.0, 50.0, 50.0, 50.0, volume=1_000),
        make_ohlc(day(3), _DELIST_A, 110.0, 110.0, 110.0, 110.0, volume=1_000),
        make_ohlc(day(4), _DELIST_A, 105.0, 105.0, 105.0, 105.0, volume=1_000),
    )
    both = SetPortfolioTarget(
        targets=(WeightTarget(_DELIST_A, 0.4), WeightTarget(_DELIST_B, 0.4)),
        scope=TargetScope.REPLACE,
        execution=ExecutionPolicy.market_next_open(),
    )
    only_a = SetPortfolioTarget(
        targets=(WeightTarget(_DELIST_A, 0.4),),
        scope=TargetScope.REPLACE,
        execution=ExecutionPolicy.market_next_open(),
    )
    return _engine_scenario(
        core,
        RunConfig(run_id="d", initial_cash=100_000.0, fee_bps=0.0),
        _TwoNameReplaceStrategy((both, None, only_a, None)),
        DataFeed(bars),
    )


# 매도 거래세 일정: 8/1 부터 20bp, 8/4 부터 25bp. 체결 세션마다 다른 세율이 붙는 경계를 덮는다.
_SELL_TAX_SCHEDULE = ((date(2026, 8, 1), 20.0), (date(2026, 8, 4), 25.0))

# 유동성 캡 기준 거래량(V2-02): 세션 거래량(1,000주)과 따로 싣는다. 8/2 는 0주라 체결 없이 넘어간다.
LIQUIDITY_BARS = tuple(
    replace(make_bar(day(session), INSTRUMENT, price, price), liquidity_volume=liquidity)
    for session, price, liquidity in (
        (1, 100.0, 3_000),
        (2, 110.0, 0),
        (3, 130.0, 3_000),
        (4, 90.0, 3_000),
        (5, 95.0, 3_000),
    )
)
# √ 시장충격 척도(V2-03): 세션마다 다르고 8/3 은 척도가 없다(충격 0). 8/5 청산 매도(300주)는
# 0.06 × √300 ≈ 1.04 라 상한 0.99 에서 잘린다.
IMPACT_BARS = tuple(
    replace(bar, impact_scale=scale)
    for bar, scale in zip(LIQUIDITY_BARS, (0.002, 0.001, None, 0.0005, 0.06), strict=True)
)
# 잔량이 다음 세션으로 넘어가는 GTC 70% 목표.
GTC_TARGET_70PCT = SetPortfolioTarget(
    targets=(WeightTarget(INSTRUMENT, 0.7),),
    scope=TargetScope.PATCH,
    execution=replace(ExecutionPolicy.market_next_open(), time_in_force=TimeInForce.GTC),
)

ENGINE_SCENARIOS = {
    "golden": lambda core: _engine_scenario(
        core,
        RunConfig(run_id="g", initial_cash=100_000.0, fee_bps=10.0),
        ScriptedStrategy(script=(target_70pct(), None, liquidate(), None)),
        DataFeed(GOLDEN_BARS),
    ),
    "short": lambda core: _engine_scenario(
        core,
        RunConfig(run_id="s", initial_cash=10_000.0, fee_bps=0.0, short_borrow_bps_annual=252.0),
        test_short_selling.ShortStrategy(
            (test_short_selling.target(-10), test_short_selling.target(0))
        ),
        DataFeed(test_short_selling.BARS),
    ),
    # 롱 보유에서 한 번의 체결로 숏으로 넘어간다(평단 리셋). 포트폴리오 단독 시나리오만
    # 덮던 방향 전환을 엔진 레벨 trace로도 고정한다.
    "flip": lambda core: _engine_scenario(
        core,
        RunConfig(run_id="f", initial_cash=10_000.0, fee_bps=0.0, short_borrow_bps_annual=252.0),
        test_short_selling.ShortStrategy(
            (test_short_selling.target(5), test_short_selling.target(-8))
        ),
        DataFeed(test_short_selling.BARS),
    ),
    "margin": lambda core: _engine_scenario(
        core,
        test_margin.config(),
        test_margin.MarginStrategy((test_margin.target(150), test_margin.target(0))),
        DataFeed(test_margin.BARS),
    ),
    "basket": lambda core: _engine_scenario(
        core,
        RunConfig(run_id="b", initial_cash=100_000.0, fee_bps=0.0),
        test_basket.BasketStrategy(
            (test_basket.hold_b(10), test_basket.pair(test_basket.GroupPolicy.PROPORTIONAL))
        ),
        DataFeed(test_basket.BARS),
        max_participation=0.1,
    ),
    "delisted_replace": _delisted_replace_scenario,
    # 매도 거래세(V2-01): 롱 청산 매도, 숏 진입·청산, 같은 세션 매도 대금으로 매수하는 바스켓.
    "golden_sell_tax": lambda core: _engine_scenario(
        core,
        RunConfig(
            run_id="gt", initial_cash=100_000.0, fee_bps=10.0, sell_tax_schedule=_SELL_TAX_SCHEDULE
        ),
        ScriptedStrategy(script=(target_70pct(), None, liquidate(), None)),
        DataFeed(GOLDEN_BARS),
    ),
    "leveraged_short_tax_budget": lambda core: _leveraged_tax_scenario(core),
    "short_tax_budget": lambda core: _engine_scenario(
        core,
        RunConfig(
            run_id="tax-budget",
            initial_cash=1000.0,
            fee_bps=0.0,
            sell_tax_schedule=((date(2026, 8, 1), 1000.0),),
        ),
        test_short_selling.ShortStrategy((test_short_selling.target(-100),)),
        DataFeed(test_short_selling.BARS),
    ),
    "short_sell_tax": lambda core: _engine_scenario(
        core,
        RunConfig(
            run_id="st",
            initial_cash=10_000.0,
            short_borrow_bps_annual=252.0,
            sell_tax_schedule=_SELL_TAX_SCHEDULE,
        ),
        test_short_selling.ShortStrategy(
            (test_short_selling.target(-10), test_short_selling.target(0))
        ),
        DataFeed(test_short_selling.BARS),
    ),
    "basket_sell_tax": lambda core: _engine_scenario(
        core,
        RunConfig(run_id="bt", initial_cash=100_000.0, sell_tax_schedule=_SELL_TAX_SCHEDULE),
        test_basket.BasketStrategy(
            (test_basket.hold_b(10), test_basket.pair(test_basket.GroupPolicy.PROPORTIONAL))
        ),
        DataFeed(test_basket.BARS),
        max_participation=0.1,
    ),
    # 참여 기준(V2-02): 캡은 기준 거래량 × 참여율, 0주 세션은 체결 없이 잔량 이월.
    "liquidity_volume": lambda core: _engine_scenario(
        core,
        RunConfig(run_id="lv", initial_cash=100_000.0),
        ScriptedStrategy(script=(GTC_TARGET_70PCT,)),
        DataFeed(LIQUIDITY_BARS),
        max_participation=0.1,
    ),
    # √ 충격(V2-03): 캡으로 체결 수량이 세션마다 달라 √수량이 갈리고, 청산 매도는 아래로 밀되
    # 상한에서 잘린다.
    "sqrt_impact": lambda core: _engine_scenario(
        core,
        RunConfig(run_id="si", initial_cash=100_000.0, fee_bps=10.0),
        ScriptedStrategy(script=(GTC_TARGET_70PCT, None, None, liquidate())),
        DataFeed(IMPACT_BARS),
        max_participation=0.1,
        slippage=SqrtImpactSlippage(0.99),
    ),
    "combined_costs": lambda core: _engine_scenario(
        core,
        RunConfig(
            run_id="combined",
            initial_cash=100_000.0,
            fee_bps=10.0,
            sell_tax_schedule=_SELL_TAX_SCHEDULE,
        ),
        ScriptedStrategy(script=(GTC_TARGET_70PCT, None, None, liquidate())),
        DataFeed(IMPACT_BARS),
        max_participation=0.1,
        slippage=SqrtImpactSlippage(0.99),
    ),
    "basket_sqrt": lambda core: _engine_scenario(
        core,
        RunConfig(
            run_id="basket-sqrt", initial_cash=100_000.0, sell_tax_schedule=_SELL_TAX_SCHEDULE
        ),
        test_basket.BasketStrategy(
            (test_basket.hold_b(10), test_basket.pair(test_basket.GroupPolicy.PROPORTIONAL))
        ),
        DataFeed(
            tuple(
                replace(bar, impact_scale=0.002, liquidity_volume=bar.volume)
                for bar in test_basket.BARS
            )
        ),
        max_participation=0.1,
        slippage=SqrtImpactSlippage(0.99),
    ),
    "split": lambda core: _engine_scenario(
        core,
        RunConfig(run_id="c", initial_cash=10_000.0, fee_bps=0.0),
        test_corporate_action_engine.Strategy((test_corporate_action_engine.buy(7),)),
        DataFeed(test_corporate_action_engine.bars_with_split(60.0, 70.0)),
        corporate_actions=(test_corporate_action_engine.split("1.5"),),
    ),
}


@pytest.mark.parametrize("rust_core", RUST_ENGINE_CORES)
@pytest.mark.parametrize("name", sorted(ENGINE_SCENARIOS))
def test_engine_records_identical_across_cores(name: str, rust_core: str) -> None:
    python_engine, python = ENGINE_SCENARIOS[name]("python")
    rust_engine, rust = ENGINE_SCENARIOS[name](rust_core)
    assert python == rust
    assert python_engine.event_store.trace_bytes() == rust_engine.event_store.trace_bytes()
    assert (
        python_engine.event_store.decision_tape_bytes()
        == rust_engine.event_store.decision_tape_bytes()
    )


@pytest.mark.parametrize("core", [pytest.param("python", id="python"), *RUST_ENGINE_CORES])
def test_fills_record_the_cap_volume_the_liquidity_cap_used(core: str) -> None:
    """V4-04 2/2: 체결은 캡을 곱한 기준 거래량을 싣는다 — 세션 거래량 1,000주가 아니라 참여 기준
    3,000주다."""
    _engine, result = ENGINE_SCENARIOS["liquidity_volume"](core)

    assert [fill.cap_volume for fill in result.fills] == [3_000] * 3


@pytest.mark.parametrize("core", [pytest.param("python", id="python"), *RUST_ENGINE_CORES])
def test_target_roundings_record_each_notional_to_share_conversion(core: str) -> None:
    """V4-04 2/2: 라우터가 목표 금액 Δ 를 1주 단위로 내릴 때마다 ROUNDING 을 남긴다 — 두 코어가 같은
    값이다. 8/3 청산 쪽 목표 Δ −2,400 은 1주 단위로 −2,310 까지만 판다(반올림 오차 90)."""
    engine, _result = ENGINE_SCENARIOS["delisted_replace"](core)

    assert [
        (
            record.ts.date(),
            record.payload.instrument.symbol,
            record.payload.target_notional,
            record.payload.rounded_notional,
        )
        for record in engine.event_store.records
        if isinstance(record.payload, TargetRounding)
    ] == [
        (day(1).date(), "005930", 40_000.0, 40_000.0),
        (day(1).date(), "000660", 40_000.0, 40_000.0),
        (day(3).date(), "005930", -2_400.0, -2_310.0),
    ]


@RUST_CORE
def test_multi_instrument_equity_is_bit_identical_in_insertion_order() -> None:
    """DEFECT-601/602: 포지션 2개 이상에서 합산 결합 순서와 삽입 순서가 Python과 같아야 한다."""
    a, b, c = make_instrument("005930"), make_instrument("000660"), make_instrument("247540")

    def scenario(portfolio: PortfolioLedger) -> tuple[object, ...]:
        fills = (
            (c, 3, 0.1),
            (b, 3, 7.3),
            (a, 155, 395.4286729267503),
            (b, 841, 536.3461223023825),
        )
        for seq, (instrument, quantity, price) in enumerate(fills, start=1):
            portfolio.apply(
                FillEvent(
                    fill_id=f"F-{seq:06d}",
                    order_id="O-000001",
                    ts=day(1),
                    instrument=instrument,
                    quantity=Decimal(quantity),
                    side=Side.BUY,
                    price=price,
                    fee=0.0,
                    slippage_per_share=0.0,
                    cap_volume=1_000,
                )
            )
        portfolio.mark(
            make_snapshot(
                day(2),
                make_bar(day(2), a, 49.23813720318554, 49.23813720318554),
                make_bar(day(2), b, 366.32322799567294, 366.32322799567294),
                make_bar(day(2), c, 0.30000000000000004, 0.30000000000000004),
            )
        )
        s = portfolio.snapshot(day(2))
        return (s.cash, s.equity, s.gross_exposure, tuple(p.instrument.symbol for p in s.positions))

    python = scenario(make_portfolio("python", 3_305_944.3718483075, allow_short=True))
    rust = scenario(make_portfolio("rust_legacy", 3_305_944.3718483075, allow_short=True))
    assert python == rust


@RUST_CORE
def test_instruments_differing_only_in_currency_are_distinct_positions() -> None:
    """DEFECT-603: venue:symbol만으로 키를 만들면 통화가 다른 종목이 합쳐진다."""
    from backtest_engine.types.instruments import AssetClass, InstrumentId

    krw = InstrumentId(venue="XKRX", symbol="005930", asset_class=AssetClass.EQUITY, currency="KRW")
    usd = InstrumentId(venue="XKRX", symbol="005930", asset_class=AssetClass.EQUITY, currency="USD")
    results = []
    for core_name in ("python", "rust_legacy"):
        portfolio = make_portfolio(core_name, 1_000_000.0)
        for seq, instrument in enumerate((krw, usd), start=1):
            portfolio.apply(
                FillEvent(
                    fill_id=f"F-{seq:06d}",
                    order_id="O-000001",
                    ts=day(1),
                    instrument=instrument,
                    quantity=Decimal(10),
                    side=Side.BUY,
                    price=100.0,
                    fee=0.0,
                    slippage_per_share=0.0,
                    cap_volume=1_000,
                )
            )
        s = portfolio.snapshot(day(1))
        results.append((len(s.positions), s.equity))
    assert results[0] == results[1] == (2, 1_000_000.0)


# --- 6b: 견적 산술 · 매수 여력 -------------------------------------------------------


@RUST_CORE
@pytest.mark.parametrize("participation", [None, 0.7, 0.07, 0.29, 1.0])
@pytest.mark.parametrize("buying_power", [0.0, 500.0, 6_499.0, 1e9])
@pytest.mark.parametrize("held", [-30, 0, 5, 100])
def test_quote_numbers_identical_across_cores(
    participation: float | None, buying_power: float, held: int
) -> None:
    from backtest_engine.engine.core import make_quote_core

    python, rust = make_quote_core("python"), make_quote_core("rust")
    for side in Side:
        for limit in (None, Decimal(95), Decimal(105)):
            for fok in (False, True):
                args = (
                    side,
                    100.0,
                    Decimal(90),
                    90,
                    participation,
                    0.1,
                    limit,
                    buying_power,
                    Decimal(held),
                    0.001,
                    fok,
                )
                assert python.quote_numbers(*args) == rust.quote_numbers(*args), args


@RUST_CORE
def test_buying_power_identical_across_cores() -> None:
    from backtest_engine.engine.core import make_buying_power
    from backtest_engine.types.portfolio import PortfolioSnapshot, Position

    a, b = make_instrument("005930"), make_instrument("000660")
    positions = (
        Position(
            a, Decimal(155), 395.4286729267503, 49.23813720318554, 155 * 49.23813720318554, 0.0
        ),
        Position(
            b, Decimal(-841), 536.3461223023825, 366.32322799567294, -841 * 366.32322799567294, 0.0
        ),
    )
    snapshot = PortfolioSnapshot(
        ts=day(1), cash=3_305_944.3718483075, positions=positions, equity=1.0, gross_exposure=0.0
    )
    trace = []
    for core_name in ("python", "rust"):
        power = make_buying_power(core_name, snapshot, 2.0)
        state = power.checkpoint()
        steps = [
            (a, Side.SELL, Decimal(200), 51.1, 1.3),
            (b, Side.BUY, Decimal(900), 360.0, 0.0),
            (make_instrument("247540"), Side.BUY, Decimal(7), 3.3, 0.01),
        ]
        values = []
        for instrument, side, quantity, price, fee in steps:
            power.consume_quantity(instrument, side, quantity, price, fee)
            values.append((power.available, power.quantity_of(instrument)))
        power.restore(state)
        values.append(power.available)
        trace.append(values)
    assert trace[0] == trace[1]


# --- 6c: 세션 루프 — 주문 생명주기·바스켓·자본변동 시나리오를 두 코어로 실행 ---------------


def _lifecycle(
    core_name: str,
    script: tuple[StrategyAction | None, ...],
    bars: tuple[Bar, ...],
    max_participation: float | None = None,
) -> tuple[BacktestEngine, BacktestResult]:
    from tests import test_order_lifecycle as lc

    engine = BacktestEngine(
        RunConfig(run_id="lc", initial_cash=100_000.0, fee_bps=10.0),
        core=core_name,
        max_participation=max_participation,
        slippage=FixedBpsSlippage(bps=5.0),
    )
    return engine, engine.run(lc.OrderScript(script), DataFeed(bars))


def _stop_bars() -> tuple[Bar, ...]:
    return (
        make_ohlc(day(1), INSTRUMENT, 100.0, 100.0, 100.0, 100.0, volume=1_000),
        make_ohlc(day(2), INSTRUMENT, 110.0, 120.0, 105.0, 115.0, volume=1_000),
        make_ohlc(day(3), INSTRUMENT, 90.0, 95.0, 85.0, 88.0, volume=1_000),
        make_ohlc(day(4), INSTRUMENT, 90.0, 95.0, 85.0, 88.0, volume=1_000),
    )


def _stop_limit(quantity: int) -> StrategyAction:
    from tests import test_order_lifecycle as lc

    core = OrderCore(INSTRUMENT, Side.BUY, Decimal(quantity), TimeInForce.GTC)
    return lc.submit(
        StopLimitOrderRequest(core=core, stop_price=Decimal(105), limit_price=Decimal(120))
    )


def _basket(
    core_name: str, policy: GroupPolicy, gtc: bool
) -> tuple[BacktestEngine, BacktestResult]:
    from tests import test_basket as tb

    if gtc:
        basket = BasketAction(
            legs=(tb.gtc_leg(tb.A, Side.BUY, 10), tb.gtc_leg(tb.B, Side.SELL, 10)),
            group_policy=policy,
        )
    else:
        basket = tb.pair(policy)
    engine = BacktestEngine(
        RunConfig(run_id="bk", initial_cash=100_000.0, fee_bps=0.0),
        core=core_name,
        max_participation=0.1,
    )
    return engine, engine.run(tb.BasketStrategy((tb.hold_b(10), basket)), DataFeed(tb.BARS))


def _halted_split(core_name: str) -> tuple[BacktestEngine, BacktestResult]:
    from tests import test_corporate_action_engine as cae

    bars = (
        make_ohlc(day(1), INSTRUMENT, 100.0, 100.0, 100.0, 100.0),
        make_ohlc(day(2), INSTRUMENT, 100.0, 106.0, 99.0, 105.0),
        make_ohlc(day(4), INSTRUMENT, 20.0, 21.0, 20.0, 21.0),
    )
    engine = BacktestEngine(
        RunConfig(run_id="split", initial_cash=10_000.0, fee_bps=0.0), core=core_name
    )
    strategy = cae.Strategy((cae.buy(7), cae.gtc_limit_buy(50.0)))
    return engine, engine.run(strategy, DataFeed(bars), corporate_actions=(cae.split("5"),))


def _session_scenarios() -> dict[str, Callable[[str], tuple[BacktestEngine, BacktestResult]]]:
    from tests import test_order_lifecycle as lc

    return {
        "gtc_limit": lambda c: _lifecycle(c, (lc.limit_buy(95.0, TimeInForce.GTC),), lc.BARS),
        "day_limit_expires": lambda c: _lifecycle(
            c, (lc.limit_buy(95.0, TimeInForce.DAY),), lc.BARS
        ),
        "stop_limit_partial": lambda c: _lifecycle(c, (_stop_limit(250),), _stop_bars(), 0.1),
        "ioc": lambda c: _lifecycle(c, (lc.market_buy(250, TimeInForce.IOC),), lc.BARS, 0.1),
        "fok": lambda c: _lifecycle(c, (lc.market_buy(250, TimeInForce.FOK),), lc.BARS, 0.1),
        "gtc_partial": lambda c: _lifecycle(
            c, (lc.market_buy(250, TimeInForce.GTC),), lc.BARS, 0.1
        ),
        "no_cash_gtc": lambda c: _lifecycle(
            c,
            (lc.market_buy(2, TimeInForce.GTC),),
            (
                make_ohlc(day(1), INSTRUMENT, 100.0, 100.0, 100.0, 100.0),
                make_ohlc(day(2), INSTRUMENT, 500.0, 500.0, 500.0, 500.0, volume=0),
                make_ohlc(day(3), INSTRUMENT, 50.0, 50.0, 50.0, 50.0),
            ),
            0.1,
        ),
        "basket_best_effort_gtc": lambda c: _basket(c, GroupPolicy.BEST_EFFORT, True),
        "basket_all_or_none": lambda c: _basket(c, GroupPolicy.ALL_OR_NONE, False),
        "basket_proportional": lambda c: _basket(c, GroupPolicy.PROPORTIONAL, False),
        "halted_split_with_open_order": _halted_split,
    }


def _records(engine: BacktestEngine) -> list[tuple[str, object]]:
    return [(r.kind.value, r.payload) for r in engine.event_store.records]


@pytest.mark.parametrize("rust_core", RUST_ENGINE_CORES)
@pytest.mark.parametrize("name", sorted(_session_scenarios()))
def test_session_loop_records_identical_across_cores(name: str, rust_core: str) -> None:
    scenario = _session_scenarios()[name]
    python_engine, python_result = scenario("python")
    rust_engine, rust_result = scenario(rust_core)
    assert python_result == rust_result
    assert _records(python_engine) == _records(rust_engine)
    assert python_engine.event_store.trace_bytes() == rust_engine.event_store.trace_bytes()
    assert (
        python_engine.event_store.decision_tape_bytes()
        == rust_engine.event_store.decision_tape_bytes()
    )
    assert python_engine.event_store.trace_bytes() == rust_engine.event_store.trace_bytes()
    assert (
        python_engine.event_store.decision_tape_bytes()
        == rust_engine.event_store.decision_tape_bytes()
    )


@pytest.mark.parametrize("core_name", CORES)
def test_trace_serialization_is_byte_stable(core_name: str) -> None:
    scenario = _session_scenarios()["gtc_partial"]
    first_engine, first_result = scenario(core_name)
    second_engine, second_result = scenario(core_name)
    assert first_result == second_result
    assert first_engine.event_store.trace_bytes() == second_engine.event_store.trace_bytes()
    assert (
        first_engine.event_store.decision_tape_bytes()
        == second_engine.event_store.decision_tape_bytes()
    )


@RUST_CORE
def test_persistent_basic_targets_bypass_python_router(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_python_route(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("persistent basic target unexpectedly used Python DecisionRouter")

    monkeypatch.setattr(DecisionRouter, "route", unexpected_python_route)
    engine = BacktestEngine(
        RunConfig(run_id="persistent-router", initial_cash=100_000.0, fee_bps=10.0),
        core="rust_persistent",
    )
    result = engine.run(
        ScriptedStrategy(script=(target_70pct(), None, liquidate(), None)),
        DataFeed(GOLDEN_BARS),
    )
    assert len(result.orders) == 2
    assert len(result.fills) == 2

    adjust_engine = BacktestEngine(
        RunConfig(run_id="persistent-adjust", initial_cash=100_000.0, fee_bps=10.0),
        core="rust_persistent",
    )
    adjust_result = adjust_engine.run(
        ScriptedStrategy(
            script=(adjust_by(10), None, adjust_by(-4), None),
            declared_actions=frozenset({ActionKind.NO_ACTION, ActionKind.ADJUST_POSITION}),
        ),
        DataFeed(GOLDEN_BARS),
    )
    assert [int(fill.quantity) for fill in adjust_result.fills] == [10, 4]

    _, lifecycle_result = _session_scenarios()["gtc_limit"]("rust_persistent")
    assert lifecycle_result.orders[0].order_type.value == "limit"

    replace_engine, replace_result = _cancel_replace("rust_persistent")
    assert len(replace_result.orders) == 2
    statuses = [update.status for update in replace_engine.event_store.order_updates()]
    assert OrderStatus.REPLACED in statuses

    _, basket_result = _basket("rust_persistent", GroupPolicy.PROPORTIONAL, False)
    assert {order.group_id for order in basket_result.orders if order.group_id is not None} == {
        "G-000001"
    }


class _RandomActionStrategy:
    """All public action variants with deterministic randomized values."""

    def __init__(self, seed: int, first: InstrumentId, second: InstrumentId) -> None:
        self._rng = random.Random(seed)
        self._first = first
        self._second = second
        self._calls = 0

    def requirements(self) -> StrategyRequirements:
        return StrategyRequirements(
            histories=(),
            schedule=EverySession(),
            events=frozenset({EventKind.MARKET}),
            actions=frozenset(ActionKind),
            features=frozenset({EngineFeature.LIMIT_ORDER, EngineFeature.PROPORTIONAL_BASKET}),
        )

    @staticmethod
    def _request(
        instrument: InstrumentId,
        quantity: int,
        *,
        limit: int | None = None,
    ) -> MarketOrderRequest | LimitOrderRequest:
        core = OrderCore(instrument, Side.BUY, Decimal(quantity), TimeInForce.GTC)
        if limit is None:
            return MarketOrderRequest(core)
        return LimitOrderRequest(core, Decimal(limit))

    def on_event(self, ctx: StrategyContext, event: StrategyEvent) -> StrategyDecision:
        del event
        phase = self._calls % 10
        self._calls += 1
        open_orders = ctx.open_orders()
        if phase == 0:
            action: StrategyAction = SubmitOrder(self._request(self._first, 2, limit=1))
        elif phase == 1 and open_orders:
            action = ReplaceOrder(
                open_orders[0].order_id,
                self._request(open_orders[0].instrument, 3, limit=2),
            )
        elif phase == 2 and open_orders:
            action = CancelOrder(open_orders[0].order_id)
        elif phase == 3:
            action = SetPortfolioTarget(
                targets=(WeightTarget(self._first, self._rng.choice((0.1, 0.25, 0.4))),),
                scope=TargetScope.PATCH,
                execution=ExecutionPolicy.market_next_open(),
            )
        elif phase == 4:
            action = SetPositionTarget(
                QuantityTarget(self._first, Decimal(self._rng.randrange(0, 12))),
                ExecutionPolicy.market_next_open(),
            )
        elif phase == 5:
            action = AdjustPosition(
                self._first,
                QuantityDelta(Decimal(self._rng.randrange(1, 4))),
                ExecutionPolicy.market_next_open(),
            )
        elif phase == 6:
            action = LiquidatePosition(
                self._first,
                ExecutionPolicy.market_next_available(),
                True,
                LiquidationPersistence.UNTIL_FLAT,
            )
        elif phase == 7:
            action = BasketAction(
                legs=(
                    SubmitOrder(self._request(self._first, self._rng.randrange(1, 4))),
                    SubmitOrder(self._request(self._second, self._rng.randrange(1, 4))),
                ),
                group_policy=self._rng.choice(tuple(GroupPolicy)),
            )
        elif phase == 9:
            action = SubmitOrder(self._request(self._second, self._rng.randrange(1, 4)))
        else:
            return StrategyDecision.no_action(ctx.now, f"random_phase_{phase}")
        return StrategyDecision.of(ctx.now, action, f"random_phase_{phase}")


@RUST_CORE
@pytest.mark.parametrize("seed", range(10))
def test_all_actions_randomized_trace_matches_persistent_rust(seed: int) -> None:
    first, second = make_instrument("RND-A"), make_instrument("RND-B")
    bars = tuple(
        bar
        for session in range(1, 21)
        for bar in (
            make_bar(day(session), first, 100.0 + session, 100.5 + session, volume=10_000),
            make_bar(day(session), second, 80.0 + session, 80.5 + session, volume=10_000),
        )
    )

    def run(core_name: str) -> tuple[BacktestEngine, BacktestResult]:
        engine = BacktestEngine(
            RunConfig(run_id=f"random-{seed}", initial_cash=1_000_000.0, fee_bps=10.0),
            core=core_name,
        )
        result = engine.run(_RandomActionStrategy(seed, first, second), DataFeed(bars))
        return engine, result

    python_engine, python_result = run("python")
    rust_engine, rust_result = run("rust_persistent")
    assert python_result == rust_result
    assert python_engine.event_store.trace_bytes() == rust_engine.event_store.trace_bytes()
    assert (
        python_engine.event_store.decision_tape_bytes()
        == rust_engine.event_store.decision_tape_bytes()
    )


@RUST_CORE
def test_promoted_rust_makes_no_per_session_ffi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """세션 루프는 Rust가 돌린다 — Python↔Rust 왕복은 전략 콜백과 적재·종료에서만 일어난다."""
    from collections import Counter

    from backtest_engine.engine import loop as loop_module
    from backtest_engine.engine.store import RecordKind

    real_factory = loop_module.make_persistent_runtime
    proxies: list[Any] = []

    class CountingRuntime:
        def __init__(self, inner: Any) -> None:
            self.inner = inner
            self.calls: Counter[str] = Counter()

        def __getattr__(self, name: str) -> Any:
            attribute = getattr(self.inner, name)
            if not callable(attribute):
                return attribute

            def counted(*args: object, **kwargs: object) -> object:
                self.calls[name] += 1
                return attribute(*args, **kwargs)

            return counted

    def counting_factory(*args: Any, **kwargs: Any) -> CountingRuntime:
        proxy = CountingRuntime(real_factory(*args, **kwargs))
        proxies.append(proxy)
        return proxy

    monkeypatch.setattr(loop_module, "make_persistent_runtime", counting_factory)
    engine = BacktestEngine(RunConfig(run_id="ffi-count", initial_cash=100_000.0), core="rust")
    result = engine.run(
        ScriptedStrategy(script=(target_70pct(), None, liquidate(), None)),
        DataFeed(GOLDEN_BARS),
    )
    assert len(proxies) == 1
    calls = proxies[0].calls
    callbacks = len(engine.event_store.decision_tape)
    assert callbacks == len(GOLDEN_BARS)
    assert calls["submit_decision"] == callbacks
    assert calls["drive"] == callbacks + 1
    assert calls["load_feed"] == 1
    assert calls["configure_router"] == 1
    assert calls["configure_run"] == 1
    assert calls["load_corporate_actions"] == 1
    assert calls["load_delistings"] == 1
    assert calls["finish"] == 1
    # Rust가 세션 루프를 소유하므로 공개 메서드는 적재·콜백·종료·조회뿐이다. 블랙리스트가
    # 아니라 전체 집합을 고정한다 — 사라진 메서드의 재노출과 새 메서드 추가를 함께 잡는다.
    assert {name for name in dir(proxies[0].inner) if not name.startswith("_")} == {
        "configure_router",
        "configure_run",
        "current_session_count",
        "drain_payloads",
        "drive",
        "fail_callback",
        "failure_detail",
        "finish",
        "history_window",
        "lifecycle_state",
        "load_corporate_actions",
        "load_delistings",
        "load_feed",
        "load_target_tape",
        "poison",
        "record_batch",
        "record_payloads",
        "result_tables",
        "settlement_session_index",
        "submit_decision",
    }
    # 결과 조회는 종료 배치만 쓴다.
    assert len(result.fills) == 2
    assert calls["record_batch"] == 0
    # fills 조회는 FILL kind 하나만 청크로 넘겨받는다 (레코드 2건 < 청크).
    # 해제하지 않는 `record_payloads`는 종료 전 partial trace 전용이라 여기서는 안 쓰인다.
    assert calls["drain_payloads"] == 1
    assert calls["record_payloads"] == 0
    # orders 조회는 결정 복원을 위해 DECISION을 먼저 읽는다 — 주문 수와 무관하게 kind당 한 번.
    assert len(result.orders) == 2
    assert calls["drain_payloads"] == 3
    # 넘긴 kind를 다시 읽으면 어느 조회가 어느 레코드에서 막혔는지 알린다.
    with pytest.raises(RuntimeError, match=r"already released — operation=record_payloads seq="):
        proxies[0].inner.record_payloads(RecordKind.FILL.code)
    with pytest.raises(RuntimeError, match=r"already released — operation=result_tables seq="):
        proxies[0].inner.result_tables()
    assert proxies[0].inner.lifecycle_state() == "finished"


@RUST_CORE
def test_failed_materialization_poisons_the_kind_instead_of_shortening_the_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DEFECT-601: 변환이 청크 중간에 실패하면 이미 해제된 레코드가 조용히 사라진다.

    `drain_payloads`는 넘긴 청크를 그 자리에서 해제하므로, 변환기가 중간에 예외를 던지면
    Rust 커서는 전진했는데 Python은 그 kind를 캐시하지 못한다. 재조회가 남은 레코드만
    다시 읽으면 예외 없이 짧은 결과가 나온다.
    """
    from backtest_engine.engine.store import PersistentEventStore

    engine = BacktestEngine(RunConfig(run_id="drain-fail", initial_cash=100_000.0), core="rust")
    result = engine.run(
        ScriptedStrategy(script=(target_70pct(), None, liquidate(), None)), DataFeed(GOLDEN_BARS)
    )
    store = engine.event_store
    assert isinstance(store, PersistentEventStore)

    real_snapshot_from_wire = PersistentEventStore.snapshot_from_wire
    conversions = 0

    def failing(self: PersistentEventStore, ts: Any, wire: Any) -> Any:
        nonlocal conversions
        conversions += 1
        if conversions == 2:
            raise ValueError("forced materialization failure")
        return real_snapshot_from_wire(self, ts, wire)

    monkeypatch.setattr(PersistentEventStore, "snapshot_from_wire", failing)
    with pytest.raises(ValueError, match="forced materialization failure"):
        _ = result.snapshots

    # 변환기를 되돌려도 해제된 레코드는 돌아오지 않는다 — 재조회는 짧은 튜플이 아니라 오류다.
    monkeypatch.setattr(PersistentEventStore, "snapshot_from_wire", real_snapshot_from_wire)
    with pytest.raises(RuntimeError, match=r"partially released — kind=snapshot handed_over=4"):
        _ = result.snapshots
    with pytest.raises(RuntimeError, match=r"kind=snapshot handed_over=4"):
        store.snapshots()
    # 같은 이유로 전체 trace 조립도 막힌다.
    with pytest.raises(RuntimeError, match=r"kind=snapshot handed_over=4"):
        _ = store.records
    # 다른 kind는 멀쩡하다 — poison은 해제된 kind 하나에만 걸린다.
    assert len(result.fills) == 2


@RUST_CORE
def test_rust_panic_becomes_engine_error_and_poisons_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backtest_engine.engine import loop as loop_module
    from backtest_engine.engine.store import RecordKind

    real_factory = loop_module.make_persistent_runtime
    runtimes: list[Any] = []

    class PanicRuntime:
        def __init__(self, inner: Any) -> None:
            self.inner = inner

        def drive(self) -> object:
            # 첫 세션 MARKET 레코드를 남긴 직후 Rust 내부에서 panic이 나게 한다.
            self.inner._debug_force_panic_on_market()
            return self.inner.drive()

        def __getattr__(self, name: str) -> Any:
            return getattr(self.inner, name)

    def panic_factory(*args: Any, **kwargs: Any) -> PanicRuntime:
        runtime = PanicRuntime(real_factory(*args, **kwargs))
        runtimes.append(runtime)
        return runtime

    monkeypatch.setattr(loop_module, "make_persistent_runtime", panic_factory)
    engine = BacktestEngine(RunConfig(run_id="rust-panic", initial_cash=100_000.0), core="rust")
    with pytest.raises(RustCorePanic, match="forced persistent runtime panic"):
        engine.run(ScriptedStrategy(script=(None,)), DataFeed(GOLDEN_BARS))

    assert runtimes[0].inner.lifecycle_state() == "failed"
    assert "Rust core panic" in runtimes[0].inner.failure_detail
    assert [record.kind for record in engine.event_store.records] == [RecordKind.MARKET]


@RUST_CORE
def test_legacy_rust_core_is_explicitly_deprecated() -> None:
    engine = BacktestEngine(
        RunConfig(run_id="legacy-rust", initial_cash=100_000.0), core="rust_legacy"
    )
    with pytest.warns(DeprecationWarning) as warnings_seen:
        result = engine.run(ScriptedStrategy(script=(None,)), DataFeed(GOLDEN_BARS))
    messages = {str(warning.message) for warning in warnings_seen}
    assert any('use core="rust"' in message for message in messages)
    assert any("process_market() is deprecated" in message for message in messages)
    assert len(result.snapshots) == len(DataFeed(GOLDEN_BARS))


@pytest.mark.parametrize("core_name", ["python", pytest.param("rust", marks=RUST_CORE)])
def test_empty_feed_finishes_identically_with_an_empty_result(core_name: str) -> None:
    engine = BacktestEngine(RunConfig(run_id="empty-feed", initial_cash=100_000.0), core=core_name)
    result = engine.run(ScriptedStrategy(script=()), DataFeed(()))
    assert (result.snapshots, result.orders, result.fills) == ((), (), ())
    assert engine.event_store.records == ()


@RUST_CORE
def test_persistent_callback_tokens_reject_stale_and_double_submit() -> None:
    from backtest_engine.engine.wire import decision_to_wire

    runtime = make_persistent_runtime(
        100_000.0, allow_short=False, allow_margin=False, leverage=1.0
    )
    runtime.configure_router([ActionKind.NO_ACTION.value], [])
    runtime.load_feed(
        ["XKRX:005930:equity:KRW"],
        ["005930"],
        [str(day(1))],
        [0, 1],
        [0],
        [100.0],
        [100.0],
        [100.0],
        [100.0],
        [1_000],
    )
    runtime.configure_run(
        0.0, None, ("none", 0.0, 0.0), "every_session", 0.0, 0.0, 252, 0, False, False, False
    )
    frame = runtime.drive()
    assert frame.token == 1
    assert frame.event_kind == "market"
    assert frame.session_index == 0
    assert frame.event is None
    assert frame.snapshot == (100_000.0, [], 100_000.0, 0.0)
    assert frame.open_orders == []
    with pytest.raises(ValueError, match="callback already awaiting"):
        runtime.drive()
    decision = decision_to_wire(StrategyDecision.no_action(day(1), "token"))
    with pytest.raises(ValueError, match="stale callback token"):
        runtime.submit_decision(frame.token + 1, decision)
    decision_id, error = runtime.submit_decision(frame.token, decision)
    assert (decision_id, error) == ("D-000001", None)
    with pytest.raises(ValueError, match="no callback is awaiting"):
        runtime.submit_decision(frame.token, decision)
    assert runtime.drive() is None
    kinds = [kind for _seq, _session, kind in runtime.finish()]
    assert kinds == [0, 5, 1]  # MARKET, SNAPSHOT, DECISION


@RUST_CORE
def test_persistent_strategy_exception_poison_runtime_and_preserves_partial_trace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backtest_engine.engine import loop as loop_module
    from backtest_engine.engine.store import RecordKind

    real_factory = loop_module.make_persistent_runtime
    runtimes: list[Any] = []

    def capturing_factory(*args: Any, **kwargs: Any) -> Any:
        runtime = real_factory(*args, **kwargs)
        runtimes.append(runtime)
        return runtime

    class ExplodingStrategy:
        def requirements(self) -> StrategyRequirements:
            return StrategyRequirements(
                histories=(),
                schedule=EverySession(),
                events=frozenset({EventKind.MARKET}),
                actions=frozenset({ActionKind.NO_ACTION}),
                features=frozenset(),
            )

        def on_event(self, ctx: StrategyContext, event: StrategyEvent) -> StrategyDecision:
            from backtest_engine.engine.context import RustStrategyContext

            assert isinstance(ctx, RustStrategyContext)
            del event
            raise RuntimeError("strategy exploded")

    monkeypatch.setattr(loop_module, "make_persistent_runtime", capturing_factory)
    engine = BacktestEngine(
        RunConfig(run_id="callback-failure", initial_cash=100_000.0),
        core="rust_persistent",
    )
    with pytest.raises(RuntimeError, match="strategy exploded"):
        engine.run(ExplodingStrategy(), DataFeed(GOLDEN_BARS))
    assert runtimes[0].lifecycle_state() == "failed"
    assert runtimes[0].failure_detail == "RuntimeError: strategy exploded"
    assert [record.kind for record in engine.event_store.records] == [
        RecordKind.MARKET,
        RecordKind.SNAPSHOT,
    ]


@RUST_CORE
def test_persistent_finish_keeps_order_fill_results_lazy_and_compact_traceable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backtest_engine.engine.store import PersistentEventStore, RecordKind

    finished = False
    materialized = {"order": 0, "fill": 0}
    real_finish = PersistentEventStore.finish
    real_order_materialize = PersistentEventStore.order_from_wire
    real_fill_materialize = PersistentEventStore.fill_from_wire

    def tracked_finish(store: PersistentEventStore) -> None:
        nonlocal finished
        real_finish(store)
        finished = True

    def tracked_order(store: PersistentEventStore, ts: Any, wire: Any) -> OrderEvent:
        assert finished, "public OrderEvent was allocated before finish()"
        materialized["order"] += 1
        return real_order_materialize(store, ts, wire)

    def tracked_fill(store: PersistentEventStore, ts: Any, wire: Any) -> FillEvent:
        assert finished, "public FillEvent was allocated before finish()"
        materialized["fill"] += 1
        return real_fill_materialize(store, ts, wire)

    monkeypatch.setattr(PersistentEventStore, "finish", tracked_finish)
    monkeypatch.setattr(PersistentEventStore, "order_from_wire", tracked_order)
    monkeypatch.setattr(PersistentEventStore, "fill_from_wire", tracked_fill)

    engine = BacktestEngine(
        RunConfig(run_id="lazy-result", initial_cash=100_000.0, fee_bps=10.0),
        core="rust_persistent",
    )
    result = engine.run(
        ScriptedStrategy(script=(target_70pct(), None, liquidate(), None)),
        DataFeed(GOLDEN_BARS),
    )
    assert materialized == {"order": 0, "fill": 0}

    store = engine.event_store
    assert isinstance(store, PersistentEventStore)
    compact_trace = store.compact_trace()
    assert [row[0] for row in compact_trace] == list(range(len(compact_trace)))
    assert {
        RecordKind.MARKET.value,
        RecordKind.DECISION.value,
        RecordKind.ORDER.value,
        RecordKind.ORDER_UPDATE.value,
        RecordKind.FILL.value,
        RecordKind.SNAPSHOT.value,
    }.issubset({row[2] for row in compact_trace})
    assert materialized == {"order": 0, "fill": 0}

    assert isinstance(result.orders, tuple)
    assert materialized == {"order": 2, "fill": 0}
    assert isinstance(result.fills, tuple)
    assert materialized == {"order": 2, "fill": 2}
    assert tuple(record.kind.value for record in store.records) == tuple(
        row[2] for row in compact_trace
    )


class _FaultStrategy:
    def __init__(
        self,
        decision: StrategyDecision,
        declared_actions: frozenset[ActionKind],
    ) -> None:
        self._decision = decision
        self._declared_actions = declared_actions

    def requirements(self) -> StrategyRequirements:
        return StrategyRequirements(
            histories=(),
            schedule=EverySession(),
            events=frozenset({EventKind.MARKET}),
            actions=self._declared_actions,
            features=frozenset(),
        )

    def on_event(self, ctx: StrategyContext, event: StrategyEvent) -> StrategyDecision:
        del ctx, event
        return self._decision


@RUST_CORE
def test_persistent_router_error_type_order_and_trace_match_python() -> None:
    negative_target = SetPositionTarget(
        WeightTarget(INSTRUMENT, -0.25), ExecutionPolicy.market_next_open()
    )
    cases = (
        (
            StrategyDecision(schema_version=99, as_of=day(1), actions=()),
            frozenset({ActionKind.NO_ACTION}),
            SchemaVersionMismatch,
        ),
        (
            StrategyDecision.of(day(1), CancelOrder("O-999999")),
            frozenset({ActionKind.NO_ACTION}),
            UndeclaredActionReturned,
        ),
        (
            StrategyDecision.of(day(1), CancelOrder("O-999999")),
            frozenset({ActionKind.NO_ACTION, ActionKind.CANCEL_ORDER}),
            UnknownOrderId,
        ),
        (
            StrategyDecision.of(day(1), negative_target),
            frozenset({ActionKind.NO_ACTION, ActionKind.SET_POSITION_TARGET}),
            UnsupportedActionValue,
        ),
    )
    feed = DataFeed((make_bar(day(1), INSTRUMENT, 100.0, 100.0),))
    for decision, declared, expected_type in cases:
        failures: list[tuple[type[BaseException], str, bytes, bytes]] = []
        for core_name in ("python", "rust_persistent"):
            engine = BacktestEngine(
                RunConfig(run_id="router-error", initial_cash=100_000.0), core=core_name
            )
            with pytest.raises(expected_type) as caught:
                engine.run(_FaultStrategy(decision, declared), feed)
            failures.append(
                (
                    type(caught.value),
                    str(caught.value).partition(" — ")[0],
                    engine.event_store.trace_bytes(),
                    engine.event_store.decision_tape_bytes(),
                )
            )
        assert failures[0] == failures[1]


class _MonthEndStrategy:
    def requirements(self) -> StrategyRequirements:
        return StrategyRequirements(
            histories=(),
            schedule=MonthEndSession(),
            events=frozenset({EventKind.MARKET}),
            actions=frozenset({ActionKind.NO_ACTION}),
            features=frozenset(),
        )

    def on_event(self, ctx: StrategyContext, event: StrategyEvent) -> StrategyDecision:
        del event
        return StrategyDecision.no_action(ctx.now)


def test_month_end_schedule_is_rejected_before_any_core_runs(core: str) -> None:
    """GAP-2: MonthEndSession은 capability 게이트가 코어보다 먼저 거절한다.

    Rust 드라이버는 `configure_run("month_end")`와 `feed.schedule_matches`로 월말 일정을 이미
    구현했고 그 동작은 `driver.rs`의 month_end 단위 테스트가 고정한다. Python reference
    calendar가 없어 두 코어를 나란히 돌리는 parity 시나리오는 아직 만들 수 없다 — 이 테스트가
    깨지는 날(capability 승격) parity 시나리오를 함께 추가한다.
    """
    bars = tuple(make_bar(day(n), INSTRUMENT, 100.0, 100.0) for n in (1, 2, 3))
    engine = BacktestEngine(RunConfig(run_id="month-end", initial_cash=10_000.0), core=core)
    with pytest.raises(CapabilityNotImplemented, match="schedule=MonthEndSession"):
        engine.run(_MonthEndStrategy(), DataFeed(bars))


@RUST_CORE
def test_persistent_retained_context_history_keeps_end_and_nan_alignment() -> None:
    import numpy as np

    first, second = make_instrument("HIST-A"), make_instrument("HIST-B")
    request = HistoryRequest((first, second), PriceField.CLOSE, 2)

    class RetainsContexts:
        def __init__(self) -> None:
            self.contexts: list[StrategyContext] = []

        def requirements(self) -> StrategyRequirements:
            return StrategyRequirements(
                histories=(request,),
                schedule=EverySession(),
                events=frozenset({EventKind.MARKET}),
                actions=frozenset({ActionKind.NO_ACTION}),
                features=frozenset(),
            )

        def on_event(self, ctx: StrategyContext, event: StrategyEvent) -> StrategyDecision:
            del event
            self.contexts.append(ctx)
            return StrategyDecision.no_action(ctx.now)

    bars = (
        make_bar(day(1), first, 10.0, 11.0),
        make_bar(day(1), second, 20.0, 21.0),
        make_bar(day(2), first, 11.0, 12.0),
        make_bar(day(3), first, 12.0, 13.0),
        make_bar(day(3), second, 22.0, 23.0),
    )
    windows = []
    for core_name in ("python", "rust_persistent"):
        strategy = RetainsContexts()
        BacktestEngine(
            RunConfig(run_id="retained-history", initial_cash=10_000.0), core=core_name
        ).run(strategy, DataFeed(bars))
        assert len(strategy.contexts) == 2
        first_window = strategy.contexts[0].history(request)
        last_window = strategy.contexts[-1].history(request)
        windows.append((first_window.timestamps, first_window.values.copy()))
        assert first_window.timestamps == (day(1), day(2))
        assert first_window.values[0, 1] == 21.0
        assert np.isnan(first_window.values[1, 1])
        assert last_window.timestamps == (day(2), day(3))
    assert windows[0][0] == windows[1][0]
    np.testing.assert_equal(windows[0][1], windows[1][1])


@pytest.mark.parametrize("rust_core", RUST_ENGINE_CORES)
def test_custom_slippage_model_requires_python_core(rust_core: str) -> None:
    class Custom:
        def slippage_per_share(
            self, order: OrderEvent, bar: Bar, base_price: float, quantity: Decimal
        ) -> float:
            return 0.0

    from tests import test_order_lifecycle as lc

    engine = BacktestEngine(
        RunConfig(run_id="custom", initial_cash=1_000.0), core=rust_core, slippage=Custom()
    )
    with pytest.raises(CoreUnavailable, match="built-in slippage"):
        engine.run(lc.OrderScript((None,)), DataFeed(lc.BARS))


# --- 6c 리뷰 반영: 추가 세션 시나리오 -------------------------------------------------


def _short_basket(core_name: str) -> tuple[BacktestEngine, BacktestResult]:
    """보유 없이 매도 leg를 낸다 → 숏 진입 leg가 여력 캡을 받는 경로."""
    from tests import test_basket as tb

    class ShortBasketStrategy(tb.BasketStrategy):
        def requirements(self) -> StrategyRequirements:
            base = super().requirements()
            return StrategyRequirements(
                histories=base.histories,
                schedule=base.schedule,
                events=base.events,
                actions=base.actions,
                features=base.features | frozenset({EngineFeature.SHORT_SELLING}),
            )

    basket = BasketAction(
        legs=(tb.market_leg(tb.A, Side.BUY, 100), tb.market_leg(tb.B, Side.SELL, 1_500)),
        group_policy=GroupPolicy.BEST_EFFORT,
    )
    engine = BacktestEngine(
        RunConfig(run_id="short-bk", initial_cash=20_000.0, fee_bps=0.0), core=core_name
    )
    return engine, engine.run(ShortBasketStrategy((None, basket)), DataFeed(tb.BARS))


def _two_groups(core_name: str) -> tuple[BacktestEngine, BacktestResult]:
    """한 세션에 그룹 2개 — 여력을 순서대로 나눠 쓴다."""
    from tests import test_basket as tb

    class TwoGroups(tb.BasketStrategy):
        def on_event(self, ctx: StrategyContext, event: StrategyEvent) -> StrategyDecision:
            if ctx.now == day(2):
                return StrategyDecision(
                    schema_version=1,
                    as_of=ctx.now,
                    actions=(
                        BasketAction(
                            legs=(tb.market_leg(tb.A, Side.BUY, 600),),
                            group_policy=GroupPolicy.ALL_OR_NONE,
                        ),
                        BasketAction(
                            legs=(
                                tb.market_leg(tb.A, Side.BUY, 300),
                                tb.market_leg(tb.B, Side.BUY, 100),
                            ),
                            group_policy=GroupPolicy.PROPORTIONAL,
                        ),
                    ),
                )
            return StrategyDecision.no_action(ctx.now)

    engine = BacktestEngine(
        RunConfig(run_id="two-groups", initial_cash=70_000.0, fee_bps=5.0),
        core=core_name,
        max_participation=0.5,
    )
    return engine, engine.run(TwoGroups(()), DataFeed(tb.BARS))


def _split_with_group(core_name: str) -> tuple[BacktestEngine, BacktestResult]:
    """자본변동(B 분할)과 바스켓 그룹이 같은 세션에 — leg 소실 후 AON 판정."""
    from tests import test_basket as tb
    from tests import test_corporate_action_engine as cae

    split_b = CorporateActionEvent(
        ts=day(3),
        instrument=tb.B,
        action_type=CorporateActionType.SPLIT,
        ratio=Decimal(2),
        detail="t",
    )
    engine = BacktestEngine(
        RunConfig(run_id="split-bk", initial_cash=100_000.0, fee_bps=0.0),
        core=core_name,
        max_participation=0.1,
    )
    strategy = tb.BasketStrategy((tb.hold_b(10), tb.pair(GroupPolicy.ALL_OR_NONE)))
    result = engine.run(strategy, DataFeed(tb.BARS), corporate_actions=(split_b,))
    del cae  # 같은 픽스처 패턴(분할 이벤트)만 빌려 쓴다
    return engine, result


def _cancel_replace(core_name: str) -> tuple[BacktestEngine, BacktestResult]:
    from tests import test_order_lifecycle as lc

    def handler(ctx: StrategyContext, event: StrategyEvent) -> StrategyAction | None:
        if not isinstance(event, MarketSnapshot):
            return None
        if ctx.now == day(1):
            return lc.limit_buy(50.0, TimeInForce.GTC)
        if ctx.now == day(2) and ctx.open_orders():
            core = OrderCore(INSTRUMENT, Side.BUY, Decimal(10), TimeInForce.GTC)
            return ReplaceOrder(
                order_id=ctx.open_orders()[0].order_id,
                replacement=LimitOrderRequest(core=core, limit_price=Decimal(95)),
            )
        if ctx.now == day(3) and ctx.open_orders():
            return CancelOrder(order_id=ctx.open_orders()[0].order_id)
        return None

    engine = BacktestEngine(
        RunConfig(run_id="cancel-replace", initial_cash=100_000.0, fee_bps=0.0), core=core_name
    )
    strategy = lc.CallbackStrategy(
        handler, frozenset({EventKind.MARKET, EventKind.FILL, EventKind.ORDER_UPDATE})
    )
    return engine, engine.run(strategy, DataFeed(lc.BARS))


def _two_orders_notified(core_name: str) -> tuple[BacktestEngine, BacktestResult]:
    """같은 세션에 서로 다른 두 주문이 체결될 때 FILL/ORDER_UPDATE 알림 순서."""
    from tests import test_order_lifecycle as lc

    def handler(ctx: StrategyContext, event: StrategyEvent) -> StrategyAction | None:
        if ctx.now == day(1):
            return None
        return None

    class TwoOrders(lc.CallbackStrategy):
        def on_event(self, ctx: StrategyContext, event: StrategyEvent) -> StrategyDecision:
            self.received.append(event)
            if ctx.now == day(1) and isinstance(event, MarketSnapshot):
                return StrategyDecision(
                    schema_version=1,
                    as_of=ctx.now,
                    actions=(
                        lc.market_buy(5, TimeInForce.DAY),
                        lc.limit_buy(120.0, TimeInForce.DAY, quantity=7),
                    ),
                )
            return StrategyDecision.no_action(ctx.now)

    engine = BacktestEngine(
        RunConfig(run_id="two-orders", initial_cash=100_000.0, fee_bps=0.0), core=core_name
    )
    strategy = TwoOrders(
        handler, frozenset({EventKind.MARKET, EventKind.FILL, EventKind.ORDER_UPDATE})
    )
    result = engine.run(strategy, DataFeed(lc.BARS))
    return engine, result


_EXTRA_SCENARIOS: dict[str, Callable[[str], tuple[BacktestEngine, BacktestResult]]] = {
    "short_entry_via_basket": _short_basket,
    "two_groups_one_session": _two_groups,
    "split_and_group_same_session": _split_with_group,
    "cancel_replace_rust": _cancel_replace,
    "two_orders_notification_order": _two_orders_notified,
}


@pytest.mark.parametrize("rust_core", RUST_ENGINE_CORES)
@pytest.mark.parametrize("name", sorted(_EXTRA_SCENARIOS))
def test_extra_session_scenarios_identical_across_cores(name: str, rust_core: str) -> None:
    scenario = _EXTRA_SCENARIOS[name]
    python_engine, python_result = scenario("python")
    rust_engine, rust_result = scenario(rust_core)
    assert python_result == rust_result
    assert _records(python_engine) == _records(rust_engine)


def test_rejected_no_cash_gtc_waits_in_rust_session() -> None:
    """리뷰 DEFECT-901: 여력 0(1주도 못 삼)이 실제로 REJECTED_NO_CASH → OPEN 경로를 탄다."""
    from tests import test_order_lifecycle as lc

    bars = (
        make_ohlc(day(1), INSTRUMENT, 100.0, 100.0, 100.0, 100.0),
        make_ohlc(day(2), INSTRUMENT, 500.0, 500.0, 500.0, 500.0),
        make_ohlc(day(3), INSTRUMENT, 50.0, 50.0, 50.0, 50.0),
    )
    traces = []
    for core_name in ("python", "rust", "rust_persistent"):
        engine = BacktestEngine(
            RunConfig(run_id="nocash", initial_cash=300.0, fee_bps=0.0), core=core_name
        )
        result = engine.run(lc.OrderScript((lc.market_buy(2, TimeInForce.GTC),)), DataFeed(bars))
        updates = [(u.ts, u.status, u.detail) for u in engine.event_store.order_updates()]
        traces.append((updates, [(f.ts, int(f.quantity)) for f in result.fills]))
    assert traces[0] == traces[1] == traces[2]
    assert traces[0][0][0][1] is OrderStatus.OPEN
    assert "cannot afford" in (traces[0][0][0][2] or "")


# --- 6c 리뷰(Opus) 반영 시나리오 -----------------------------------------------------


def _best_effort_leg_missing_bar(core_name: str) -> tuple[BacktestEngine, BacktestResult]:
    """DEFECT-801: BEST_EFFORT 그룹의 bar 결측 leg는 다음 세션에 이어서 체결된다."""
    from tests import test_basket as tb

    bars = tuple(b for b in tb.BARS if not (b.instrument == tb.B and b.ts == day(3)))
    basket = BasketAction(
        legs=(tb.gtc_leg(tb.A, Side.BUY, 10), tb.gtc_leg(tb.B, Side.SELL, 10)),
        group_policy=GroupPolicy.BEST_EFFORT,
    )
    engine = BacktestEngine(
        RunConfig(run_id="be-missing", initial_cash=100_000.0, fee_bps=0.0),
        core=core_name,
        max_participation=0.1,
    )
    return engine, engine.run(tb.BasketStrategy((tb.hold_b(10), basket)), DataFeed(bars))


def _cash_limited_partial(core_name: str) -> tuple[BacktestEngine, BacktestResult]:
    """DEFECT-802: CASH_LIMITED 진단의 buying_power는 체결 전 값."""
    from tests import test_order_lifecycle as lc

    engine = BacktestEngine(
        RunConfig(run_id="cash-lim", initial_cash=1_000.0, fee_bps=10.0), core=core_name
    )
    return engine, engine.run(
        lc.OrderScript((lc.market_buy(250, TimeInForce.GTC),)), DataFeed(lc.BARS)
    )


def _triggered_unfilled(core_name: str) -> tuple[BacktestEngine, BacktestResult]:
    """DEFECT-803: TRIGGERED 진단의 stop/limit 표기 (Decimal 그대로)."""
    from tests import test_order_lifecycle as lc

    core = OrderCore(INSTRUMENT, Side.BUY, Decimal(10), TimeInForce.GTC)
    action = lc.submit(
        StopLimitOrderRequest(core=core, stop_price=Decimal("105.0"), limit_price=Decimal("106.50"))
    )
    engine = BacktestEngine(
        RunConfig(run_id="trig", initial_cash=100_000.0, fee_bps=0.0), core=core_name
    )
    return engine, engine.run(lc.OrderScript((action,)), DataFeed(_stop_bars()))


def _tiny_buying_power(core_name: str) -> tuple[BacktestEngine, BacktestResult]:
    """DEFECT-804: 진단의 float 표기가 지수 범위에서도 Python repr과 같다."""
    from tests import test_order_lifecycle as lc

    bars = (
        make_ohlc(day(1), INSTRUMENT, 100.0, 100.0, 100.0, 100.0),
        make_ohlc(day(2), INSTRUMENT, 3.0, 3.0, 3.0, 3.0),
        make_ohlc(day(3), INSTRUMENT, 1e6, 1e6, 1e6, 1e6),
    )
    engine = BacktestEngine(
        RunConfig(run_id="tiny", initial_cash=2.000_01, fee_bps=0.0), core=core_name
    )
    return engine, engine.run(lc.OrderScript((lc.market_buy(5, TimeInForce.GTC),)), DataFeed(bars))


_OPUS_SCENARIOS: dict[str, Callable[[str], tuple[BacktestEngine, BacktestResult]]] = {
    "best_effort_leg_missing_bar": _best_effort_leg_missing_bar,
    "cash_limited_partial": _cash_limited_partial,
    "triggered_unfilled_stop_limit": _triggered_unfilled,
    "tiny_buying_power_repr": _tiny_buying_power,
}


@pytest.mark.parametrize("rust_core", RUST_ENGINE_CORES)
@pytest.mark.parametrize("name", sorted(_OPUS_SCENARIOS))
def test_opus_review_scenarios_identical_across_cores(name: str, rust_core: str) -> None:
    scenario = _OPUS_SCENARIOS[name]
    python_engine, python_result = scenario("python")
    rust_engine, rust_result = scenario(rust_core)
    assert python_result == rust_result
    assert _records(python_engine) == _records(rust_engine)


def test_execution_policy_validates_participation() -> None:
    from backtest_engine.types.actions import ExecutionPolicy, ExecutionStyle, ExecutionTiming

    with pytest.raises(ValueError, match="max_participation"):
        ExecutionPolicy(
            ExecutionStyle.MARKET, ExecutionTiming.NEXT_OPEN, TimeInForce.DAY, max_participation=1.5
        )


def _all_scenarios() -> dict[str, Callable[[str], tuple[BacktestEngine, BacktestResult]]]:
    """이 파일이 코어 동등성을 거는 시나리오 전부. 키 충돌이 조용히 시나리오를 먹지 않게
    `ENGINE_SCENARIOS`만 접두사를 붙인다 (숏 차입·마진 이자가 COST 행을 만드는 유일한 묶음)."""
    scenarios: dict[str, Callable[[str], tuple[BacktestEngine, BacktestResult]]] = {
        f"engine:{name}": scenario for name, scenario in ENGINE_SCENARIOS.items()
    }
    scenarios.update(_session_scenarios())
    scenarios.update(_EXTRA_SCENARIOS)
    scenarios.update(_OPUS_SCENARIOS)
    expected = (
        len(ENGINE_SCENARIOS)
        + len(_session_scenarios())
        + len(_EXTRA_SCENARIOS)
        + len(_OPUS_SCENARIOS)
    )
    if len(scenarios) != expected:
        raise AssertionError(
            f"scenario name collision — merged={len(scenarios)} expected={expected}"
        )
    return scenarios


def _result_tables(engine: BacktestEngine) -> tuple[object, ...]:
    """`ResultTables`는 eq=False(세션×종목 규모 비교를 실수로 유발하지 않게)라 필드를 편다."""
    tables = engine.event_store.result_tables()
    return (
        tables.sessions,
        tables.instruments,
        tables.snapshots,
        tables.positions,
        tables.orders,
        tables.fills,
        tables.costs,
        (
            tables.fill_totals.traded_notional,
            tables.fill_totals.total_fees,
            tables.fill_totals.total_slippage_cost,
        ),
    )


@pytest.mark.parametrize("rust_core", RUST_ENGINE_CORES)
@pytest.mark.parametrize("name", sorted(_all_scenarios()))
def test_result_tables_identical_across_cores(name: str, rust_core: str) -> None:
    """결과 테이블은 두 코어가 값까지 같아야 한다 (float 포함 — 결합 순서가 계약이다)."""
    scenario = _all_scenarios()[name]
    python_engine, _ = scenario("python")
    rust_engine, _ = scenario(rust_core)
    assert _result_tables(python_engine) == _result_tables(rust_engine)


@RUST_CORE
def test_result_tables_are_a_non_destructive_query() -> None:
    """테이블 조회는 Rust payload를 해제하지 않는다 — 공개 객체 경로가 그대로 남는다."""
    engine = BacktestEngine(RunConfig(run_id="tables-live", initial_cash=100_000.0), core="rust")
    result = engine.run(
        ScriptedStrategy(script=(target_70pct(), None, liquidate(), None)), DataFeed(GOLDEN_BARS)
    )
    tables = engine.event_store.result_tables()

    assert [row[0] for row in tables.fills] == [fill.fill_id for fill in result.fills]
    assert [row[2] for row in tables.snapshots] == [
        snapshot.equity for snapshot in result.snapshots
    ]
    assert [row[0] for row in tables.orders] == [order.order_id for order in result.orders]
    # 캐시된 테이블은 다시 만들지 않는다.
    assert engine.event_store.result_tables() is tables


@RUST_CORE
def test_result_tables_refuse_kinds_that_were_already_materialized() -> None:
    """공개 객체로 먼저 넘겨 해제한 kind는 테이블에서 조용히 빠지는 대신 오류가 된다."""
    engine = BacktestEngine(RunConfig(run_id="tables-drained", initial_cash=100_000.0), core="rust")
    result = engine.run(
        ScriptedStrategy(script=(target_70pct(), None, liquidate(), None)), DataFeed(GOLDEN_BARS)
    )
    assert len(result.fills) == 2

    with pytest.raises(RuntimeError, match=r"already released — operation=result_tables seq="):
        engine.event_store.result_tables()


_PARTIAL_A = make_instrument("005930")
_PARTIAL_B = make_instrument("000660")
# B는 3번째 세션에 처음 등장한다 — 2번째 세션에서 멈춘 trace의 `instruments`에 B가 들어오면
# persistent store가 feed 등록부를 그대로 답했다는 뜻이다.
_PARTIAL_BARS: tuple[Bar, ...] = (
    make_bar(day(1), _PARTIAL_A, 100.0, 100.0),
    make_bar(day(2), _PARTIAL_A, 110.0, 120.0),
    make_bar(day(3), _PARTIAL_A, 130.0, 125.0),
    make_bar(day(3), _PARTIAL_B, 50.0, 50.0),
    make_bar(day(4), _PARTIAL_A, 90.0, 80.0),
    make_bar(day(4), _PARTIAL_B, 55.0, 55.0),
)


class _ExplodingOnSecondSession(ScriptedStrategy):
    """첫 세션에만 목표를 내고 두 번째 세션 콜백에서 터진다."""

    def on_event(self, ctx: StrategyContext, event: StrategyEvent) -> StrategyDecision:
        if ctx.now != day(1):
            raise RuntimeError("strategy exploded")
        return super().on_event(ctx, event)


@pytest.mark.parametrize("rust_core", RUST_ENGINE_CORES)
def test_result_tables_match_across_cores_on_a_partial_trace(rust_core: str) -> None:
    """DEFECT-701: 중단된 실행에서도 두 코어 테이블이 같아야 한다.

    persistent store는 feed 전체를 `bind_feed`로 들고 있어 자르지 않으면 MARKET 레코드에서
    조회표를 만드는 python 코어보다 긴 `sessions`와, 아직 bar가 오지 않은 종목까지 담은
    `instruments`를 답한다.
    """

    def run(core_name: str) -> BacktestEngine:
        engine = BacktestEngine(
            RunConfig(run_id="partial-tables", initial_cash=100_000.0, fee_bps=10.0),
            core=core_name,
        )
        strategy = _ExplodingOnSecondSession(script=(target_70pct(),))
        with pytest.raises(RuntimeError, match="strategy exploded"):
            engine.run(strategy, DataFeed(_PARTIAL_BARS))
        return engine

    python_engine = run("python")
    rust_engine = run(rust_core)

    tables = python_engine.event_store.result_tables()
    # feed는 4세션·2종목인데 2번째 세션에서 멈췄다.
    assert tables.sessions == (day(1), day(2))
    assert tables.instruments == (_PARTIAL_A,)
    assert _result_tables(python_engine) == _result_tables(rust_engine)


@pytest.mark.parametrize("core", [pytest.param("python", id="python"), *RUST_ENGINE_CORES])
@pytest.mark.parametrize("notional", ["450", "-450", "99", "-99"])
def test_notional_adjustments_floor_absolute_shares_before_applying_direction(
    core: str, notional: str
) -> None:
    """금액 조정도 목표 수량과 같은 내림 규칙을 쓴다. 음수는 floor(-4.5)가 아닌 -4주다(#417)."""
    instrument = make_instrument()
    actions: tuple[StrategyAction | None, ...] = (
        SetPositionTarget(
            QuantityTarget(instrument, Decimal(10)), ExecutionPolicy.market_next_open()
        ),
        AdjustPosition(
            instrument,
            NotionalDelta(Money(Decimal(notional), "KRW")),
            ExecutionPolicy.market_next_open(),
        ),
    )
    _engine, result = _engine_scenario(
        core,
        RunConfig(run_id="adjust-floor", initial_cash=10_000, fee_bps=0),
        ScriptedStrategy(
            actions,
            declared_actions=frozenset(
                {
                    ActionKind.NO_ACTION,
                    ActionKind.SET_POSITION_TARGET,
                    ActionKind.ADJUST_POSITION,
                }
            ),
        ),
        DataFeed(tuple(make_bar(day(i), instrument, 100, 100) for i in (1, 2, 3))),
    )
    expected = 4 if abs(Decimal(notional)) >= 100 else 0
    assert [fill.quantity for fill in result.fills] == (
        [Decimal(10), Decimal(expected)] if expected else [Decimal(10)]
    )
    if expected:
        assert result.fills[-1].side is (Side.BUY if Decimal(notional) > 0 else Side.SELL)


@pytest.mark.parametrize("core", [pytest.param("python", id="python"), *RUST_ENGINE_CORES])
@pytest.mark.parametrize("scenario", ["combined_costs", "basket_sqrt"])
def test_combined_cost_scenarios_exercise_tax_impact_and_explicit_volume(
    core: str, scenario: str
) -> None:
    """세금·충격·참여 기준과 바스켓이 실제 체결 경로에서 함께 켜진다(#341)."""
    engine, result = ENGINE_SCENARIOS[scenario](core)
    # Rust 지연 체결 배열은 첫 접근에 payload를 인계한다. 비파괴 조회표를 먼저 얻는다.
    tables = engine.event_store.result_tables()
    assert any(fill.slippage_per_share != 0 for fill in result.fills)
    assert any(fill.side is Side.SELL for fill in result.fills)
    assert all(fill.cap_volume in (60, 1000, 3_000) for fill in result.fills)
    assert any(row[1] == "sell_tax" and row[3] > 0 for row in tables.costs)


@pytest.mark.parametrize("core", [pytest.param("python", id="python"), *RUST_ENGINE_CORES])
def test_basket_rescaling_preserves_the_quoted_impact_quantity(core: str) -> None:
    """B의 캡6주가 A도6주로 줄이지만 A충격의 Q는 캡후견적10주다(#341)."""
    import math

    _engine, result = ENGINE_SCENARIOS["basket_sqrt"](core)
    fills = [fill for fill in result.fills if fill.ts == day(3)]
    assert [(fill.instrument.symbol, fill.quantity) for fill in fills] == [
        ("000660", Decimal(6)),
        ("005930", Decimal(6)),
    ]
    assert fills[0].slippage_per_share == pytest.approx(60 * 0.002 * math.sqrt(6))
    assert fills[1].slippage_per_share == pytest.approx(100 * 0.002 * math.sqrt(10))
    assert fills[1].slippage_per_share != pytest.approx(100 * 0.002 * math.sqrt(6))


@pytest.mark.parametrize("core", [pytest.param("python", id="python"), *RUST_ENGINE_CORES])
@pytest.mark.parametrize("held, expected", [(0, 9), (5, 18)])
def test_short_entry_affordability_includes_tax_and_closing_costs(
    core: str, held: int, expected: int
) -> None:
    """가격100·여력1000·세율10%: 신규숏9주, 보유5청산후여력1450에서신규숏13주다."""
    from backtest_engine.engine.broker import PythonQuoteCore
    from backtest_engine.engine.core import RustQuoteCore

    quote_core = PythonQuoteCore() if core == "python" else RustQuoteCore()
    quote = quote_core.quote_numbers(
        Side.SELL,
        100.0,
        Decimal(100),
        10000,
        None,
        0.0,
        None,
        1000.0,
        Decimal(held),
        0.0,
        False,
        0.1,
    )
    assert quote.quantity == Decimal(expected)


@pytest.mark.parametrize("core", [pytest.param("python", id="python"), *RUST_ENGINE_CORES])
def test_short_tax_budget_reaches_every_engine_path(core: str) -> None:
    """1000원 여력·100원 시가·10% 세금이면 10주가 아닌 9주만 열 수 있다."""
    _engine, result = ENGINE_SCENARIOS["short_tax_budget"](core)
    assert [fill.quantity for fill in result.fills] == [Decimal(9)]


@pytest.mark.parametrize("core", [pytest.param("python", id="python"), *RUST_ENGINE_CORES])
@pytest.mark.parametrize("side", [Side.BUY, Side.SELL])
@pytest.mark.parametrize("held", [-5, 0, 5])
@pytest.mark.parametrize("leverage", [1.0, 2.0, 3.0])
@pytest.mark.parametrize("mark", [80.0, 100.0, 120.0])
@pytest.mark.parametrize("fee_rate", [0.0, 0.05])
def test_quote_budget_matches_actual_equity_and_exposure_after_costs(
    core: str, side: Side, held: int, leverage: float, mark: float, fee_rate: float
) -> None:
    from backtest_engine.engine.broker import PythonQuoteCore
    from backtest_engine.engine.core import RustQuoteCore, make_buying_power
    from backtest_engine.types.portfolio import PortfolioSnapshot, Position

    instrument = make_instrument()
    snapshot = PortfolioSnapshot(
        day(1),
        1000.0 - held * mark,
        (Position(instrument, Decimal(held), mark, mark, held * mark, 0.0),),
        1000.0,
        abs(held * mark) / 1000,
    )
    power = make_buying_power(core, snapshot, leverage)
    quote_core = PythonQuoteCore() if core == "python" else RustQuoteCore()
    rate = fee_rate + (0.1 if side is Side.SELL else 0.0)
    sign = 1 if side is Side.BUY else -1

    # 견적 공식을 재구현하지 않고 현금+보유 평가와 총노출로 모든 정수 후보를 판정한다.
    def remaining_power(quantity: int) -> float:
        cash = snapshot.cash - sign * quantity * 100 - quantity * 100 * rate
        position = held + sign * quantity
        return leverage * (cash + position * 100) - abs(position * 100)

    expected = max(q for q in range(101) if remaining_power(q) >= 0)
    quote = quote_core.quote_numbers(
        side,
        100,
        Decimal(100),
        10000,
        None,
        0,
        None,
        power.available,
        Decimal(held),
        fee_rate,
        False,
        0.1,
        power.leverage,
        power.mark_of(instrument),
    )
    assert quote.quantity == Decimal(expected)
    power.consume_quantity(instrument, side, quote.quantity, quote.price, expected * 100 * rate)
    assert power.available >= 0
    assert remaining_power(expected + 1) < 0


class _LeveragedShortStrategy(test_short_selling.ShortStrategy):
    def requirements(self) -> StrategyRequirements:
        return replace(
            super().requirements(),
            features=frozenset(
                {EngineFeature.SHORT_SELLING, EngineFeature.MARGIN, EngineFeature.PARTIAL_FILL}
            ),
        )


class _LeveragedBasketStrategy(test_basket.BasketStrategy):
    def requirements(self) -> StrategyRequirements:
        return replace(
            super().requirements(),
            features=super().requirements().features
            | {EngineFeature.SHORT_SELLING, EngineFeature.MARGIN},
        )


def _leveraged_tax_scenario(core: str) -> tuple[BacktestEngine, BacktestResult]:
    instrument = make_instrument()
    return _engine_scenario(
        core,
        RunConfig(
            run_id="leveraged-tax",
            initial_cash=1000.0,
            fee_bps=0.0,
            max_gross_leverage=2.0,
            sell_tax_schedule=((date(2026, 8, 1), 1000.0),),
        ),
        _LeveragedShortStrategy((test_short_selling.target(-100), test_short_selling.target(100))),
        DataFeed(tuple(make_bar(day(i), instrument, 100.0, 100.0) for i in (1, 2, 3))),
    )


@pytest.mark.parametrize("core", [pytest.param("python", id="python"), *RUST_ENGINE_CORES])
def test_leveraged_short_and_cover_use_actual_budget_in_every_engine(core: str) -> None:
    _, result = _leveraged_tax_scenario(core)
    assert [(f.side, f.quantity) for f in result.fills] == [
        (Side.SELL, Decimal(16)),
        (Side.BUY, Decimal(32)),
    ]
    assert all(s.gross_exposure <= 2 for s in result.snapshots)


@pytest.mark.parametrize("core", [pytest.param("python", id="python"), *RUST_ENGINE_CORES])
def test_basket_quotes_consume_leveraged_cost_budget_in_order(core: str) -> None:
    from backtest_engine.types.actions import BasketAction, GroupPolicy

    _, result = _engine_scenario(
        core,
        RunConfig(
            run_id="leveraged-basket",
            initial_cash=1000.0,
            fee_bps=0.0,
            max_gross_leverage=2.0,
            sell_tax_schedule=((date(2026, 8, 1), 1000.0),),
        ),
        _LeveragedBasketStrategy(
            (
                BasketAction(
                    legs=(
                        test_basket.market_leg(test_basket.A, Side.SELL, 8),
                        test_basket.market_leg(test_basket.B, Side.SELL, 100),
                    ),
                    group_policy=GroupPolicy.BEST_EFFORT,
                ),
            )
        ),
        DataFeed(
            tuple(
                make_bar(day(i), instrument, 100.0, 100.0)
                for i in (1, 2)
                for instrument in (test_basket.A, test_basket.B)
            )
        ),
    )
    assert [f.quantity for f in result.fills] == [Decimal(8), Decimal(8)]
    assert all(s.gross_exposure <= 2 for s in result.snapshots)
