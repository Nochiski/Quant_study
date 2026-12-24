"""N-108: 상장이 끝난 보유는 상장 마지막 날의 다음 세션에 마지막 종가로 정산한다(커널, 두 코어).

세션 순서는 자본변동 → 상장폐지 정산 → 주문 체결이다. 그래서 돌아온 현금을 그날 매수가 쓴다.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from decimal import Decimal

import pytest

from backtest_engine import BacktestEngine, BacktestResult, RunConfig
from backtest_engine.data.feed import DataFeed
from backtest_engine.engine.slippage import FixedBpsSlippage, SqrtImpactSlippage
from backtest_engine.ports.execution import SlippageModel
from backtest_engine.types.actions import (
    ActionKind,
    ExecutionPolicy,
    QuantityTarget,
    SetPortfolioTarget,
    TargetScope,
)
from backtest_engine.types.decision import StrategyDecision
from backtest_engine.types.events import DelistingEvent, FillEvent, OrderStatus, StrategyEvent
from backtest_engine.types.market import Bar
from backtest_engine.types.orders import Side, TimeInForce
from backtest_engine.types.requirements import (
    EngineFeature,
    EventKind,
    EverySession,
    StrategyRequirements,
)
from backtest_engine.types.strategy import StrategyContext
from tests.conftest import day, make_instrument, make_ohlc
from tests.test_core_parity import _SELL_TAX_SCHEDULE, CORES, RUST_ENGINE_CORES

LONG, SHORT, KEPT = make_instrument("A"), make_instrument("B"), make_instrument("C")


class _Targets:
    """세션마다 REPLACE 수량 목표를 내는 전략. None 이면 아무것도 하지 않는다."""

    def __init__(self, script: Sequence[dict[str, int] | None]) -> None:
        self._script = script
        self._calls = 0

    def requirements(self) -> StrategyRequirements:
        return StrategyRequirements(
            histories=(),
            schedule=EverySession(),
            events=frozenset({EventKind.MARKET, EventKind.FILL}),
            actions=frozenset({ActionKind.NO_ACTION, ActionKind.SET_PORTFOLIO_TARGET}),
            features=frozenset({EngineFeature.SHORT_SELLING, EngineFeature.PARTIAL_FILL}),
        )

    def on_event(self, ctx: StrategyContext, event: StrategyEvent) -> StrategyDecision:
        if isinstance(event, FillEvent):
            return StrategyDecision.no_action(ctx.now, f"fill:{event.delisting}")
        index = self._calls
        self._calls += 1
        targets = self._script[index] if index < len(self._script) else None
        if targets is None:
            return StrategyDecision.no_action(ctx.now, "idle")
        return StrategyDecision.of(
            ctx.now,
            SetPortfolioTarget(
                targets=tuple(
                    QuantityTarget(make_instrument(symbol), Decimal(quantity))
                    for symbol, quantity in targets.items()
                ),
                scope=TargetScope.REPLACE,
                execution=replace(
                    ExecutionPolicy.market_next_open(), time_in_force=TimeInForce.GTC
                ),
            ),
            "scripted",
        )


def _bars(last: dict[str, int], closes: dict[str, float], sessions: int = 6) -> tuple[Bar, ...]:
    """종목마다 `last` 날까지 bar 가 있다. 마지막 bar 의 종가만 `closes` 이고 나머지는 100 이다."""
    return tuple(
        make_ohlc(
            day(session),
            make_instrument(symbol),
            100.0,
            max(100.0, close),
            min(100.0, close),
            close,
            volume=100_000,
        )
        for session in range(1, sessions + 1)
        for symbol in ("A", "B", "C")
        if session <= last.get(symbol, sessions)
        for close in (closes[symbol] if session == last.get(symbol) else 100.0,)
    )


def _scenario(
    core: str,
    *,
    script: Sequence[dict[str, int] | None],
    delistings: tuple[DelistingEvent, ...],
    bars: tuple[Bar, ...],
    slippage: SlippageModel | None = None,
    initial_cash: float = 10_000.0,
) -> tuple[BacktestEngine, BacktestResult]:
    engine = BacktestEngine(
        RunConfig(
            run_id="delisting",
            initial_cash=initial_cash,
            fee_bps=10.0,
            sell_tax_schedule=_SELL_TAX_SCHEDULE,
        ),
        core=core,
        slippage=slippage,
        max_participation=0.01,
    )
    return engine, engine.run(_Targets(script), DataFeed(bars), delistings=delistings)


def _long_and_short(
    core: str, slippage: SlippageModel | None = None
) -> tuple[BacktestEngine, BacktestResult]:
    """D3 이 둘의 마지막 bar. D3 종가에 낸 청산 주문(GTC)이 남은 채 D4 에 정산한다."""
    return _scenario(
        core,
        script=({"A": 10, "B": -5}, None, {"C": 3}),
        delistings=(DelistingEvent(day(4), LONG), DelistingEvent(day(4), SHORT)),
        bars=tuple(
            replace(bar, impact_scale=0.002)
            for bar in _bars({"A": 3, "B": 3}, {"A": 120.0, "B": 80.0})
        ),
        slippage=slippage if slippage is not None else FixedBpsSlippage(100.0),
    )


def _worthless(core: str) -> tuple[BacktestEngine, BacktestResult]:
    return _scenario(
        core,
        script=({"A": 10, "B": -5},),
        delistings=(
            DelistingEvent(day(5), LONG, worthless=True),
            DelistingEvent(day(5), SHORT, worthless=True),
        ),
        bars=_bars({"A": 3, "B": 3}, {"A": 120.0, "B": 80.0}),
        slippage=FixedBpsSlippage(100.0),
    )


@pytest.mark.parametrize("core", CORES)
def test_long_and_short_settle_at_the_last_close_with_ordinary_costs(core: str) -> None:
    engine, result = _long_and_short(core)

    settled = [fill for fill in result.fills if fill.delisting]
    # 슬리피지 1%: 롱 120 → 118.8 에 팔고, 숏 80 → 80.8 에 갚는다. D4 거래세는 25bp 다.
    assert [(f.ts, f.instrument, f.side, int(f.quantity)) for f in settled] == [
        (day(4), LONG, Side.SELL, 10),
        (day(4), SHORT, Side.BUY, 5),
    ]
    assert [f.price for f in settled] == pytest.approx([118.8, 80.8])
    assert [f.fee for f in settled] == pytest.approx([1.188, 0.404])
    assert [f.sell_tax for f in settled] == pytest.approx([2.97, 0.0])
    assert [f.cap_volume for f in settled] == [0, 0]
    # D2: 10000 + 495(숏 5×99) − 0.495 − 0.99(세 20bp) − 1010 − 1.01 = 9482.505
    # D4: + 1188 − 1.188 − 2.97 − 404 − 0.404, C 3주 매수 303 + 0.303 → 9958.64
    assert result.snapshots[2].cash == pytest.approx(9_482.505)
    assert result.snapshots[3].cash == pytest.approx(9_958.64)
    assert [p.instrument for p in result.snapshots[3].positions] == [KEPT]
    assert [p.instrument for p in result.snapshots[-1].positions] == [KEPT]


@pytest.mark.parametrize("core", CORES)
def test_an_order_already_out_is_cancelled_not_sold_twice(core: str) -> None:
    engine, result = _long_and_short(core)

    stale = {
        order.order_id: order.instrument
        for order in result.orders
        if order.ts == day(3) and order.instrument in (LONG, SHORT)
    }
    assert set(stale.values()) == {LONG, SHORT}
    updates = [u for u in engine.event_store.order_updates() if u.order_id in stale]
    assert [(u.ts, u.status) for u in updates] == [(day(4), OrderStatus.CANCELLED)] * 2
    assert all((u.detail or "").startswith("cancelled by delisting settlement") for u in updates)
    # 정산은 한 번뿐이고 그 뒤로 끝난 종목의 주문이 다시 나오지 않는다.
    assert sum(f.instrument == LONG and f.side is Side.SELL for f in result.fills) == 1
    assert not [o for o in result.orders if o.ts > day(3) and o.instrument in (LONG, SHORT)]


@pytest.mark.parametrize("core", CORES)
def test_worthless_delisting_returns_nothing_and_costs_nothing(core: str) -> None:
    engine, result = _worthless(core)

    settled = [fill for fill in result.fills if fill.delisting]
    assert [(f.price, f.fee, f.sell_tax, f.slippage_per_share) for f in settled] == [
        (0.0, 0.0, 0.0, 0.0)
    ] * 2
    before, after = result.snapshots[3], result.snapshots[4]
    # 롱 1,200 이 사라지고, 숏은 0 에 갚아 갚을 돈 400 이 사라진다.
    assert after.cash == before.cash
    assert after.equity == pytest.approx(before.equity - 1_200.0 + 400.0)
    assert after.positions == ()


@pytest.mark.parametrize("core", CORES)
def test_a_halt_without_a_delisting_keeps_the_last_close(core: str) -> None:
    _engine, result = _scenario(
        core,
        script=({"A": 10},),
        delistings=(),
        bars=_bars({"A": 3}, {"A": 120.0}),
    )

    assert not [fill for fill in result.fills if fill.delisting]
    assert [p.market_price for p in result.snapshots[-1].positions] == [120.0]


@pytest.mark.parametrize("core", CORES)
def test_buying_back_a_delisted_short_never_stops_the_run_for_cash(core: str) -> None:
    """강제 상환은 여력을 묻지 않는다. 모자란 현금은 음수로 남고 다음 매수가 막힌다."""
    _engine, result = _scenario(
        core,
        # 숏 대금으로 롱을 더 산 뒤 숏이 2.5배로 뛴 채 끝난다.
        script=({"B": -40}, {"A": 90, "B": -40}),
        delistings=(DelistingEvent(day(5), SHORT),),
        bars=_bars({"B": 4}, {"B": 250.0}),
        initial_cash=8_000.0,
    )

    assert [(f.side, int(f.quantity)) for f in result.fills if f.delisting] == [(Side.BUY, 40)]
    assert result.snapshots[4].cash < 0 < result.snapshots[4].equity


SCENARIOS: dict[str, Callable[[str], tuple[BacktestEngine, BacktestResult]]] = {
    "long_and_short": _long_and_short,
    "sqrt_impact": lambda core: _long_and_short(core, SqrtImpactSlippage(0.99)),
    "worthless": _worthless,
}


@pytest.mark.parametrize("rust_core", RUST_ENGINE_CORES)
@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_settlement_records_are_identical_across_cores(name: str, rust_core: str) -> None:
    python_engine, python = SCENARIOS[name]("python")
    rust_engine, rust = SCENARIOS[name](rust_core)

    assert python_engine.event_store.result_tables().fills == (
        rust_engine.event_store.result_tables().fills
    )
    assert python == rust
    assert python_engine.event_store.trace_bytes() == rust_engine.event_store.trace_bytes()


@pytest.mark.parametrize("core", CORES)
def test_a_settlement_outside_the_feed_calendar_is_rejected(core: str) -> None:
    with pytest.raises(ValueError, match="delisting settlement session is not in the feed"):
        _scenario(
            core,
            script=({"A": 10},),
            delistings=(DelistingEvent(day(9), LONG),),
            bars=_bars({"A": 3}, {"A": 120.0}),
        )
