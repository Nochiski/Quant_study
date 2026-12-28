"""연속 계좌 평가의 접수 판정 — 연속 일정 fold 가 다루지 않는 전략을 실행 전에 거절한다."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from strategy_workbench.adapters.outbound.continuous_pipeline.facade.preparation import (
    ContinuousPortfolioPipelineAdapter,
)
from strategy_workbench.adapters.outbound.engine_portfolio.facade.bridge import (
    BacktestEnginePortfolioAdapter,
)
from strategy_workbench.adapters.outbound.equity_mock.facade.provider import (
    MockEquityDataAdapter,
)
from strategy_workbench.adapters.outbound.strategy_memory.facade.repository import (
    InMemoryStrategyRepository,
)
from strategy_workbench.application.continuous_account.facade.evaluation import (
    ContinuousAccountRejectedError,
    FrozenExperimentInput,
)
from strategy_workbench.application.portfolio_design.facade.design import PortfolioDesignService
from strategy_workbench.application.strategy_design.facade.design import StrategyDesignService
from strategy_workbench.domain.backtest.facade.environment import RunEnvironment
from strategy_workbench.domain.backtest.facade.runs import BacktestRunSpec
from strategy_workbench.domain.strategy.facade.specification import ExitStep, StrategySpec

ENVIRONMENT = RunEnvironment(
    start=date(2024, 1, 8), end=date(2024, 1, 12), universe_id="krx.common-stock"
)


def test_preflight_refuses_exit_rules_that_the_scheduled_fold_would_ignore() -> None:
    bridge = BacktestEnginePortfolioAdapter()
    equity = MockEquityDataAdapter.demo()
    adapter = ContinuousPortfolioPipelineAdapter(
        PortfolioDesignService(
            equity, bridge, factor_metadata=equity, factor_registry_version="test-registry"
        ),
        bridge,
    )
    plain = StrategyDesignService(InMemoryStrategyRepository(), new_id=lambda: "u").template()
    with_exit = replace(
        plain, exit=ExitStep(price_factor_id=plain.factors[0].factor_id, max_holding_sessions=5)
    )

    def frozen(strategy: StrategySpec) -> FrozenExperimentInput:
        return FrozenExperimentInput(
            "experiment",
            BacktestRunSpec(strategy=strategy, environment=ENVIRONMENT),
            strategy,
            "source",
            "fixture",
            1,
            (),
        )

    adapter.preflight(frozen(plain), ENVIRONMENT)
    with pytest.raises(ContinuousAccountRejectedError, match="청산 규칙") as raised:
        adapter.preflight(frozen(with_exit), ENVIRONMENT)
    assert raised.value.code == "continuous.unsupported"
