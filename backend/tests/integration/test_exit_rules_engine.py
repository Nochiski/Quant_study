"""청산 규칙 구역(`exit`)의 tape 를 두 실행 코어가 그대로 집행한다.

합성 무대: 종목 A · B · C, 자리 2개, 초기 현금 100,000, 비용 0. 세션마다 시가 = 전 세션 종가다.

- A: 종가 100, 100, 104, 89 … — 진입 기준가 100, 손절 폭 0.1. s3 종가 89 가 손절선 90 아래라 s3 에
  청산 주문이 나가고 s4 시가(89)에 500주를 판다. s3 부터 알파가 없어 다시 들지 않는다.
- B: 매 세션 10% 오른다 — 한 번도 팔지 않는다. 리밸런싱 전략이면 비중 50% 를 넘는 만큼 매 세션 판다.
- C: 종가 50 고정 — A 가 정리된 s4 에 빈 자리로 진입 주문이 나가 s5 시가에 산다.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from strategy_workbench.adapters.outbound.backtest_engine.facade.executor import (
    BacktestEngineExecutorAdapter,
)
from strategy_workbench.adapters.outbound.strategy_memory.facade.repository import (
    InMemoryStrategyRepository,
)
from strategy_workbench.application.backtest_run.facade.ports import (
    BacktestDataset,
    BacktestExecutionRequest,
    MarketBarRecord,
    UniverseMembershipRecord,
)
from strategy_workbench.application.strategy_design.facade.design import StrategyDesignService
from strategy_workbench.domain.backtest.facade.environment import (
    ParticipationBasis,
    RunEnvironment,
    SellTax,
)
from strategy_workbench.domain.backtest.facade.runs import (
    BacktestRunResult,
    ExecutionCore,
    ResolvedBacktestRunSpec,
    StrategyProvenance,
    StrategySourceKind,
)
from strategy_workbench.domain.factor.facade.expression import FactorGraph, FieldNode
from strategy_workbench.domain.portfolio.facade.construction import (
    PortfolioFactorValue,
    PortfolioObservation,
    TargetTape,
    compile_target_tape,
)
from strategy_workbench.domain.strategy.facade.specification import (
    ExitStep,
    FactorDirection,
    FactorSignal,
    RebalanceFrequency,
    SignalNormalization,
    StrategySpec,
)
from tests.integration.test_s02_accounting import CORES

SESSIONS = tuple(date(2024, 1, day) for day in (5, 8, 9, 10, 11, 12, 15, 16))
A, B, C = "exit-a", "exit-b", "exit-c"
SNAPSHOT = "exit-rules-synthetic"
CLOSES: dict[str, tuple[float, ...]] = {
    A: (100.0, 100.0, 104.0, 89.0, 89.0, 89.0, 89.0, 89.0),
    B: (100.0, 110.0, 121.0, 133.0, 146.0, 160.0, 176.0, 193.0),
    C: (50.0,) * 8,
}
ALPHAS: dict[str, tuple[float | None, ...]] = {
    A: (3.0, 3.0, 3.0, *(None,) * 5),
    B: (2.0,) * 8,
    C: (1.0,) * 8,
}


def _factor(factor_id: str) -> FactorSignal:
    return FactorSignal(
        factor_id=factor_id,
        label=factor_id,
        direction=FactorDirection.HIGH,
        graph=FactorGraph(
            nodes=(FieldNode(node_id="source", field_id=f"f.{factor_id}", kind="field"),),
            output_node_id="source",
        ),
    )


def _spec(exit_step: ExitStep) -> StrategySpec:
    """알파와 구역이 가리키는 가격 팩터만 가진 문서. 구역이 없는 대조 문서에는 알파만 남는다."""
    template = StrategyDesignService(InMemoryStrategyRepository(), new_id=lambda: "u").template()
    return replace(
        template,
        factors=tuple(
            _factor(name) for name in ("alpha", *filter(None, (exit_step.price_factor_id,)))
        ),
        signal=replace(template.signal, normalization=SignalNormalization.NONE),
        portfolio=replace(
            template.portfolio,
            selection_count=2,
            rebalance=RebalanceFrequency.EVERY_N_SESSIONS,
            rebalance_every_n_sessions=1,
        ),
        risk=replace(template.risk, max_name_weight=1.0, max_sector_weight=1.0),
        exit=exit_step,
    )


def _run(core: ExecutionCore, exit_step: ExitStep) -> tuple[TargetTape, BacktestRunResult]:
    spec = _spec(exit_step)
    environment = RunEnvironment(
        start=SESSIONS[0],
        end=SESSIONS[-1],
        universe_id="synthetic-only",
        fee_bps=0.0,
        slippage_bps=0.0,
        sell_tax=SellTax.CUSTOM,
        sell_tax_bps=0.0,
        participation_rate=1.0,
        participation_basis=ParticipationBasis.SESSION_VOLUME,
    )
    tape = compile_target_tape(
        spec,
        environment=environment,
        data_snapshot_id=SNAPSHOT,
        sessions=SESSIONS,
        observations=tuple(
            PortfolioObservation(
                as_of=session,
                security_id=security_id,
                universe_member=True,
                factor_values=(
                    PortfolioFactorValue("alpha", ALPHAS[security_id][index], session),
                    PortfolioFactorValue("mark", CLOSES[security_id][index], session),
                ),
                sector_id=f"sector-{security_id}",
            )
            for index, session in enumerate(SESSIONS)
            for security_id in (A, B, C)
        ),
    )
    bars = tuple(
        MarketBarRecord(
            session,
            security_id,
            open=closes[max(index - 1, 0)],
            high=max(closes[max(index - 1, 0)], closes[index]),
            low=min(closes[max(index - 1, 0)], closes[index]),
            close=closes[index],
            volume=1_000_000,
        )
        for security_id, closes in CLOSES.items()
        for index, session in enumerate(SESSIONS)
    )
    result = BacktestEngineExecutorAdapter().execute(
        BacktestExecutionRequest(
            f"exit-rules-{core.value}",
            ResolvedBacktestRunSpec(
                strategy=spec, environment=environment, core=core, initial_cash=100_000.0
            ),
            tape,
            BacktestDataset(
                SNAPSHOT,
                bars,
                tuple(
                    UniverseMembershipRecord(security_id, SESSIONS[0], SESSIONS[-1])
                    for security_id in (A, B, C)
                ),
                (),
                None,
                sessions=SESSIONS,
            ),
            StrategyProvenance(StrategySourceKind.INLINE_DRAFT, tape.strategy_hash, "1.2"),
            None,
            None,
        ),
        progress=lambda _fraction, _message: None,
        cancelled=lambda: False,
    )
    return tape, result


def _fills(result: BacktestRunResult) -> list[tuple[date, str, str]]:
    return [(fill.session, fill.security_id, fill.side) for fill in result.artifacts.fills]


@pytest.mark.parametrize("core", CORES)
def test_holdings_trade_only_on_their_entry_and_exit_sessions(core: ExecutionCore) -> None:
    tape, result = _run(core, ExitStep(price_factor_id="mark", stop_loss=0.1))

    assert [
        {change.security_id: change.weight for change in frame.changes or ()}
        for frame in tape.frames
    ] == [{A: 0.5, B: 0.5}, {}, {}, {A: 0.0}, {C: 0.5}, {}, {}]
    assert _fills(result) == [
        (SESSIONS[1], A, "buy"),
        (SESSIONS[1], B, "buy"),
        (SESSIONS[4], A, "sell"),  # s3 종가 89 ≤ 100 × 0.9 → 다음 세션 시가에 판다
        (SESSIONS[5], C, "buy"),
    ]
    quantities = {(fill.security_id, fill.side): fill.quantity for fill in result.artifacts.fills}
    assert (quantities[A, "buy"], quantities[B, "buy"], quantities[A, "sell"]) == (
        "500",
        "500",
        "500",
    ), "0.5 × 100,000 ÷ s0 종가 100 = 500주. 판 수량도 그대로다"
    ordered = {
        (frame.execution_on, change.security_id)
        for frame in tape.frames
        for change in frame.changes or ()
    }
    assert {(session, security_id) for session, security_id, _side in _fills(result)} <= ordered, (
        "체결은 모두 그 종목의 변경분이 나간 프레임의 체결일에만 있다"
    )


@pytest.mark.parametrize("core", CORES)
def test_the_same_market_without_exit_rules_rebalances_the_winner_every_session(
    core: ExecutionCore,
) -> None:
    """대조: 구역이 없으면 목표 전체를 다시 내므로, 오르는 B 를 50% 로 되돌리는 매도가 이어진다."""
    tape, result = _run(core, ExitStep())

    assert all(frame.changes is None for frame in tape.frames)
    assert sum(security_id == B for _session, security_id, _side in _fills(result)) > 1
