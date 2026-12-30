from __future__ import annotations

from dataclasses import replace
from datetime import date

from backtest_engine.types.actions import ExecutionTiming, TargetScope, WeightTarget
from backtest_engine.types.requirements import EngineFeature
from strategy_workbench.adapters.outbound.engine_portfolio.facade.bridge import (
    BacktestEnginePortfolioAdapter,
)
from strategy_workbench.adapters.outbound.strategy_memory.facade.repository import (
    InMemoryStrategyRepository,
)
from strategy_workbench.application.strategy_design.facade.design import StrategyDesignService
from strategy_workbench.domain.backtest.facade.environment import RunEnvironment
from strategy_workbench.domain.portfolio.facade.construction import (
    CandidateSide,
    TargetChange,
    TargetFrame,
    TargetPosition,
)
from strategy_workbench.domain.strategy.facade.specification import PortfolioSide


def _spec():
    return StrategyDesignService(
        InMemoryStrategyRepository(),
        new_id=lambda: "unused",
    ).template()


def _environment() -> RunEnvironment:
    """참여율의 owner 는 1.2 부터 실행 설정이다(P2-03)."""
    return RunEnvironment(
        start=date(2026, 1, 2), end=date(2026, 12, 31), universe_id="krx.common-stock"
    )


def test_requirements_are_negotiated_before_engine_execution() -> None:
    adapter = BacktestEnginePortfolioAdapter()
    spec = _spec()
    leveraged_long_short = replace(
        spec,
        portfolio=replace(spec.portfolio, side=PortfolioSide.LONG_SHORT),
        risk=replace(spec.risk, gross_exposure=1.5, net_exposure=0.0),
    )

    requirements = adapter.requirements(leveraged_long_short, _environment())
    compatibility = adapter.assess(leveraged_long_short, _environment())

    assert requirements.features == frozenset(
        (
            EngineFeature.SHORT_SELLING,
            EngineFeature.MARGIN,
            EngineFeature.PARTIAL_FILL,
        )
    )
    assert compatibility.compatible
    assert compatibility.issues == ()
    assert compatibility.requirements.schedule == "EverySession"
    assert compatibility.requirements.actions == ("no_action", "set_portfolio_target")


def test_target_frame_maps_to_replace_action_at_next_open() -> None:
    frame = TargetFrame(
        signal_as_of=date(2026, 1, 2),
        execution_on=date(2026, 1, 5),
        targets=(
            TargetPosition(
                security_id="005930",
                weight=0.4,
                composite_score=1.5,
                rank=1,
                side=CandidateSide.LONG,
            ),
        ),
        candidates=(),
    )

    action = BacktestEnginePortfolioAdapter().to_target_action(
        frame,
        max_participation=0.07,
    )

    assert action.scope is TargetScope.REPLACE
    assert action.execution.timing is ExecutionTiming.NEXT_OPEN
    assert action.execution.max_participation == 0.07
    assert action.targets == (WeightTarget(action.targets[0].instrument, 0.4),)
    assert action.targets[0].instrument.symbol == "005930"


def test_a_frame_with_changes_maps_to_a_patch_of_those_names_only() -> None:
    """보유 유지 모드: 장부(`targets`)가 아니라 변경분만 주문이 된다. 보유 000660 은 그대로 둔다."""
    held = TargetPosition("000660", 0.5, composite_score=0.0, rank=0, side=CandidateSide.LONG)
    entered = TargetPosition("005930", 0.5, composite_score=1.5, rank=1, side=CandidateSide.LONG)
    frame = TargetFrame(
        signal_as_of=date(2026, 1, 2),
        execution_on=date(2026, 1, 5),
        targets=(held, entered),
        candidates=(),
        changes=(TargetChange("005930", 0.5), TargetChange("035420", 0.0)),
    )

    action = BacktestEnginePortfolioAdapter().to_target_action(frame)

    assert action.scope is TargetScope.PATCH
    assert [(target.instrument.symbol, target) for target in action.targets] == [
        ("005930", WeightTarget(action.targets[0].instrument, 0.5)),
        ("035420", WeightTarget(action.targets[1].instrument, 0.0)),
    ]


def test_an_empty_frame_replaces_every_holding_with_cash() -> None:
    """국면 · 유니버스 조건에 모두 걸린 회차(N-111)는 목표가 빈 프레임이다. REPLACE 는 목록에 없는
    보유를 0으로 보므로 그 회차에 모두 판다."""
    frame = TargetFrame(
        signal_as_of=date(2026, 1, 5),
        execution_on=date(2026, 1, 6),
        targets=(),
        candidates=(),
    )

    action = BacktestEnginePortfolioAdapter().to_target_action(frame)

    assert (action.scope, action.targets) == (TargetScope.REPLACE, ())
