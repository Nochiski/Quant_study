"""청산 규칙 구역(`exit`)의 tape 를 두 실행 코어가 그대로 집행한다.

합성 무대: 초기 현금 100,000, 비용 0, 세션마다 시가 = 전 세션 종가. 가격 팩터 `mark` 는 종가이고
(거래정지일에는 기준가가 실린다), 체결 기준가 팩터 `execution` 은 그 세션에 bar 가 있을 때만 시가다.

기본 무대는 종목 A · B · C, 자리 2개다.

- A: 종가 100, 100, 104, 89 … — 진입 기준가 100, 손절 폭 0.1. s3 종가 89 가 손절선 90 아래라 s3 에
  청산 주문이 나가고 s4 시가(89)에 500주를 판다. s3 부터 알파가 없어 다시 들지 않는다.
- B: 매 세션 10% 오른다 — 한 번도 팔지 않는다. 리밸런싱 전략이면 비중 50% 를 넘는 만큼 매 세션 판다.
- C: 종가 50 고정 — A 의 청산 주문이 나간 s3 에 그 자리로 진입 주문이 나가 같은 s4 시가에 산다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date

import pytest

from strategy_workbench.adapters.outbound.backtest_engine.facade.executor import (
    BacktestEngineExecutorAdapter,
)
from strategy_workbench.adapters.outbound.strategy_memory.facade.repository import (
    InMemoryStrategyRepository,
)
from strategy_workbench.application.backtest_run._entry_fills import entry_fill_warnings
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
    PortfolioWarningCode,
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


@dataclass(frozen=True)
class _Stage:
    """세션 × 종목의 종가 · 알파와 실행 조건. `halted` 는 bar 가 없는 (종목, 세션 번호)다."""

    closes: Mapping[str, tuple[float, ...]]
    alphas: Mapping[str, tuple[float | None, ...]]
    selection_count: int = 2
    participation_rate: float = 1.0
    volumes: Mapping[str, tuple[int, ...]] = field(default_factory=dict)
    halted: frozenset[tuple[str, int]] = frozenset()


THREE_NAMES = _Stage(
    closes={
        A: (100.0, 100.0, 104.0, 89.0, 89.0, 89.0, 89.0, 89.0),
        B: (100.0, 110.0, 121.0, 133.0, 146.0, 160.0, 176.0, 193.0),
        C: (50.0,) * 8,
    },
    alphas={A: (3.0, 3.0, 3.0, *(None,) * 5), B: (2.0,) * 8, C: (1.0,) * 8},
)
STOP_LOSS = ExitStep(price_factor_id="mark", execution_price_factor_id="execution", stop_loss=0.1)
PARTIALLY_FILLED = PortfolioWarningCode.ENTRY_PARTIALLY_FILLED.value
UNFILLED = PortfolioWarningCode.ENTRY_UNFILLED.value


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


def _spec(exit_step: ExitStep, selection_count: int) -> StrategySpec:
    """알파와 구역이 가리키는 팩터만 가진 문서. 구역이 없는 대조 문서에는 알파만 남는다."""
    template = StrategyDesignService(InMemoryStrategyRepository(), new_id=lambda: "u").template()
    referenced = (exit_step.price_factor_id, exit_step.execution_price_factor_id)
    return replace(
        template,
        factors=tuple(_factor(name) for name in ("alpha", *filter(None, referenced))),
        signal=replace(template.signal, normalization=SignalNormalization.NONE),
        portfolio=replace(
            template.portfolio,
            selection_count=selection_count,
            rebalance=RebalanceFrequency.EVERY_N_SESSIONS,
            rebalance_every_n_sessions=1,
        ),
        risk=replace(template.risk, max_name_weight=1.0, max_sector_weight=1.0),
        exit=exit_step,
    )


def _run(
    core: ExecutionCore, exit_step: ExitStep, stage: _Stage = THREE_NAMES
) -> tuple[TargetTape, BacktestRunResult]:
    spec = _spec(exit_step, stage.selection_count)
    environment = RunEnvironment(
        start=SESSIONS[0],
        end=SESSIONS[-1],
        universe_id="synthetic-only",
        fee_bps=0.0,
        slippage_bps=0.0,
        sell_tax=SellTax.CUSTOM,
        sell_tax_bps=0.0,
        participation_rate=stage.participation_rate,
        participation_basis=ParticipationBasis.SESSION_VOLUME,
    )

    def session_open(security_id: str, index: int) -> float:
        return stage.closes[security_id][max(index - 1, 0)]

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
                    PortfolioFactorValue("alpha", stage.alphas[security_id][index], session),
                    PortfolioFactorValue("mark", closes[index], session),
                    PortfolioFactorValue(
                        "execution",
                        None
                        if (security_id, index) in stage.halted
                        else session_open(security_id, index),
                        session,
                    ),
                ),
                sector_id=f"sector-{security_id}",
            )
            for index, session in enumerate(SESSIONS)
            for security_id, closes in stage.closes.items()
        ),
    )
    bars = tuple(
        MarketBarRecord(
            session,
            security_id,
            open=session_open(security_id, index),
            high=max(session_open(security_id, index), closes[index]),
            low=min(session_open(security_id, index), closes[index]),
            close=closes[index],
            volume=stage.volumes.get(security_id, (1_000_000,) * len(SESSIONS))[index],
        )
        for security_id, closes in stage.closes.items()
        for index, session in enumerate(SESSIONS)
        if (security_id, index) not in stage.halted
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
                    for security_id in stage.closes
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


def _changes(tape: TargetTape) -> list[dict[str, float]]:
    return [
        {change.security_id: change.weight for change in frame.changes or ()}
        for frame in tape.frames
    ]


def _fills(result: BacktestRunResult) -> list[tuple[date, str, str, str]]:
    return [
        (fill.session, fill.security_id, fill.side, fill.quantity)
        for fill in result.artifacts.fills
    ]


def _held_at_the_end(result: BacktestRunResult) -> set[str]:
    return {
        position.security_id
        for position in result.artifacts.positions
        if position.session == SESSIONS[-1]
    }


def _book_at_the_end(tape: TargetTape) -> set[str]:
    return {target.security_id for target in tape.frames[-1].targets}


def _entry_warnings(tape: TargetTape, result: BacktestRunResult) -> list[tuple[str, str]]:
    """진입 체결 경고의 (코드, 문장의 재현 컨텍스트)."""
    return [
        (warning.code, warning.message.split(" — ")[-1])
        for warning in entry_fill_warnings(tape, result.artifacts)
    ]


@pytest.mark.parametrize("core", CORES)
def test_an_exit_and_the_entry_that_takes_its_slot_fill_on_the_same_session(
    core: ExecutionCore,
) -> None:
    tape, result = _run(core, STOP_LOSS)

    assert _changes(tape) == [
        {A: 0.5, B: 0.5},
        {},
        {},
        {A: 0.0, C: 0.5},
        {A: 0.0},
        {A: 0.0},
        {A: 0.0},
    ], "s3 종가 89 ≤ 100 × 0.9 → A 청산과 C 진입이 같은 프레임에 나간다. 이후의 A 0 은 잔량 정리다"
    assert _fills(result) == [
        (SESSIONS[1], A, "buy", "500"),
        (SESSIONS[1], B, "buy", "500"),
        (SESSIONS[4], A, "sell", "500"),
        (SESSIONS[4], C, "buy", "890"),
    ], (
        "진입: 0.5 × 100,000 ÷ 100 = 500주. s4: A 500주를 시가 89 에 팔아 44,500 이 생기고, C 는 "
        "0.5 × 평가액 111,000 ÷ 50 = 1,110주를 주문하지만 그 44,500 으로 살 수 있는 890주만 "
        "체결된다. 보유 중인 B 와 이미 0 인 A 의 잔량 정리에는 체결이 없다"
    )
    assert len(result.artifacts.orders) == 4, "잔량 정리의 0 은 팔 것이 없으면 주문을 만들지 않는다"
    assert _held_at_the_end(result) == _book_at_the_end(tape) == {B, C}
    assert _entry_warnings(tape, result) == [
        (
            PARTIALLY_FILLED,
            "entries=3 partially_filled=1 examples=[exit-c@2024-01-11 filled=890/1110]",
        )
    ], "진입 셋(A · B · C) 가운데 현금이 모자라 덜 체결된 C 하나를 실행 경고로 알린다"


@pytest.mark.parametrize("core", CORES)
def test_a_partially_filled_exit_is_sold_down_over_the_following_sessions(
    core: ExecutionCore,
) -> None:
    thin_after_the_entry = _Stage(
        closes={A: THREE_NAMES.closes[A]},
        alphas={A: THREE_NAMES.alphas[A]},
        selection_count=1,
        participation_rate=0.1,
        volumes={A: (*(1_000_000,) * 4, *(3_000,) * 4)},
    )

    tape, result = _run(core, STOP_LOSS, thin_after_the_entry)

    assert _changes(tape) == [{A: 1.0}, {}, {}, {A: 0.0}, {A: 0.0}, {A: 0.0}, {A: 0.0}]
    assert _fills(result) == [
        (SESSIONS[1], A, "buy", "1000"),
        (SESSIONS[4], A, "sell", "300"),
        (SESSIONS[5], A, "sell", "300"),
        (SESSIONS[6], A, "sell", "300"),
        (SESSIONS[7], A, "sell", "100"),
    ], (
        "1,000주를 사고 s3 에 손절 주문을 낸다. s4 부터 거래량 3,000 × 참여율 10% = 300주만 "
        "팔려 700주가 남고, 장부에서 지운 뒤의 잔량 정리가 300 · 300 · 100주를 마저 판다"
    )
    assert _held_at_the_end(result) == set()


@pytest.mark.parametrize("core", CORES)
def test_an_entry_cut_by_the_participation_limit_is_reported_as_partially_filled(
    core: ExecutionCore,
) -> None:
    thin_on_the_fill_session = _Stage(
        closes={A: THREE_NAMES.closes[A]},
        alphas={A: THREE_NAMES.alphas[A]},
        selection_count=1,
        participation_rate=0.1,
        volumes={A: (1_000_000, 3_000, *(1_000_000,) * 6)},
    )
    hold = ExitStep(
        price_factor_id="mark", execution_price_factor_id="execution", max_holding_sessions=40
    )

    tape, result = _run(core, hold, thin_on_the_fill_session)

    assert _fills(result) == [(SESSIONS[1], A, "buy", "300")], (
        "1,000주를 주문하지만 체결일 거래량 3,000 × 참여율 10% = 300주만 사고, 진입은 다시 "
        "주문되지 않아 700주가 끝까지 모자란다"
    )
    assert _entry_warnings(tape, result) == [
        (
            PARTIALLY_FILLED,
            "entries=1 partially_filled=1 examples=[exit-a@2024-01-08 filled=300/1000]",
        )
    ]


@pytest.mark.parametrize("core", CORES)
def test_a_reentry_that_only_trims_leftover_shares_is_not_reported_as_unfilled(
    core: ExecutionCore,
) -> None:
    leftover_then_reentry = _Stage(
        closes={A: (100.0, 100.0, 100.0, *(200.0,) * 5), C: (50.0,) * 8},
        alphas={A: (3.0, None, None, 3.0, *(None,) * 4), C: (1.0, *(None,) * 7)},
        participation_rate=0.1,
        volumes={A: (*(1_000_000,) * 3, *(1_000,) * 5)},
    )
    rotate = ExitStep(
        price_factor_id="mark", execution_price_factor_id="execution", max_holding_sessions=2
    )

    tape, result = _run(core, rotate, leftover_then_reentry)

    assert _changes(tape)[:4] == [{A: 0.5, C: 0.5}, {}, {A: 0.0, C: 0.0}, {A: 0.5, C: 0.0}], (
        "s2 가 2세션째라 둘 다 청산하고, s3 에 장부에서 지운 A 는 알파가 있어 바로 다시 든다"
    )
    assert [fill for fill in _fills(result) if fill[1] == A][:3] == [
        (SESSIONS[1], A, "buy", "500"),
        (SESSIONS[3], A, "sell", "100"),
        (SESSIONS[4], A, "sell", "50"),
    ], (
        "s3 에는 거래량 1,000 × 10% = 100주만 팔려 400주가 남는다. 다시 든 A 의 목표는 "
        "0.5 × 평가액 140,000(현금 60,000 + 400주 × 200) ÷ 200 = 350주라, s4 에는 매수가 아니라 "
        "50주 매도가 나간다"
    )
    assert _entry_warnings(tape, result) == [], (
        "매수 주문이 없었어도 계좌에 350주가 있다 — 「한 주도 체결되지 않은 진입」이 아니다"
    )


@pytest.mark.parametrize("core", CORES)
def test_a_reentry_whose_top_up_buy_went_unfilled_is_reported_with_the_leftover_it_holds(
    core: ExecutionCore,
) -> None:
    leftover_below_the_new_target = _Stage(
        closes={A: (100.0, 100.0, 100.0, *(200.0,) * 5), C: (50.0,) * 8},
        alphas={A: (3.0, None, None, 3.0, *(None,) * 4), C: (1.0, *(None,) * 7)},
        participation_rate=0.1,
        volumes={A: (*(1_000_000,) * 3, 4_000, 1, *(1_000,) * 3)},
    )
    rotate = ExitStep(
        price_factor_id="mark", execution_price_factor_id="execution", max_holding_sessions=2
    )

    tape, result = _run(core, rotate, leftover_below_the_new_target)

    assert [fill for fill in _fills(result) if fill[1] == A][:2] == [
        (SESSIONS[1], A, "buy", "500"),
        (SESSIONS[3], A, "sell", "400"),
    ], "s3 에 거래량 4,000 × 10% = 400주가 팔려 100주가 남는다"
    assert not any(fill[:3] == (SESSIONS[4], A, "buy") for fill in _fills(result)), (
        "다시 든 A 의 목표는 0.5 × 평가액 110,000(현금 90,000 + 100주 × 200) ÷ 200 = 275주라 "
        "175주를 더 사야 하지만, s4 거래량 1 로는 한 주도 체결되지 않는다"
    )
    assert _entry_warnings(tape, result) == [
        (UNFILLED, "entries=3 unfilled=1 examples=[exit-a@2024-01-11 held=100]")
    ], "계좌에 잔량 100주가 있어도 그 진입 주문은 0주 체결이다 — 잔량을 held 로 함께 알린다"


@pytest.mark.parametrize("core", CORES)
def test_unfilled_entries_that_an_exit_rule_drops_next_frame_are_still_reported(
    core: ExecutionCore,
) -> None:
    no_volume = _Stage(
        closes={A: (100.0,) * 8},
        alphas={A: (3.0,) * 8},
        selection_count=1,
        volumes={A: (0,) * 8},
    )
    one_session = ExitStep(
        price_factor_id="mark", execution_price_factor_id="execution", max_holding_sessions=1
    )

    tape, result = _run(core, one_session, no_volume)

    assert _fills(result) == [], "거래량이 0 이라 어떤 주문도 체결되지 않는다"
    assert [index for index, change in enumerate(_changes(tape)) if change.get(A) == 1.0] == [
        0,
        2,
        4,
        6,
    ], "체결 세션이 1세션째라 바로 청산하고, 장부에서 지운 프레임마다 다시 든다"
    assert _entry_warnings(tape, result) == [
        (
            UNFILLED,
            "entries=4 unfilled=3 examples=[exit-a@2024-01-08 held=0, "
            "exit-a@2024-01-10 held=0, exit-a@2024-01-12 held=0]",
        )
    ], (
        "다음 프레임에 보유 기간 규칙으로 장부에서 빠져도 장부가 되돌린 진입이 아니다. 마지막 "
        "프레임(s6)의 진입은 다음 프레임이 없어 판정하지 않는다"
    )


@pytest.mark.parametrize("core", CORES)
def test_a_candidate_halted_on_its_fill_session_is_dropped_so_book_and_account_agree(
    core: ExecutionCore,
) -> None:
    halted_on_the_fill_session = replace(THREE_NAMES, halted=frozenset({(A, 1)}))
    hold = {"price_factor_id": "mark", "max_holding_sessions": 40}

    tape, result = _run(
        core, ExitStep(execution_price_factor_id="execution", **hold), halted_on_the_fill_session
    )

    assert _changes(tape)[:3] == [{A: 0.5, B: 0.5}, {A: 0.0, C: 0.5}, {A: 0.0}], (
        "A 는 체결일 s1 에 bar 가 없다(가격 팩터에는 기준가 100 이 실린다). 체결 기준가가 없어 "
        "진입을 되돌리고 그 자리에 C 가 든다"
    )
    assert _fills(result) == [(SESSIONS[1], B, "buy", "500"), (SESSIONS[2], C, "buy", "1000")], (
        "C 는 0.5 × 평가액 105,000 ÷ 50 = 1,050주를 주문하고 남은 현금 50,000 으로 1,000주를 산다"
    )
    assert _held_at_the_end(result) == _book_at_the_end(tape) == {B, C}
    assert _entry_warnings(tape, result) == [
        (
            PARTIALLY_FILLED,
            "entries=3 partially_filled=1 examples=[exit-c@2024-01-09 filled=1000/1050]",
        )
    ], "장부가 스스로 되돌린 A 의 진입은 「한 주도 체결되지 않은 진입」으로 세지 않는다"

    reference_price_only, unfilled = _run(core, ExitStep(**hold), halted_on_the_fill_session)
    assert (_book_at_the_end(reference_price_only), _held_at_the_end(unfilled)) == ({A, B}, {B}), (
        "체결 기준가 팩터가 없으면 거래소 기준가가 실린 s1 을 체결로 봐, 계좌에 없는 A 가 장부 "
        "자리를 차지한다"
    )
    assert _entry_warnings(reference_price_only, unfilled) == [
        (UNFILLED, "entries=2 unfilled=1 examples=[exit-a@2024-01-08 held=0]")
    ], "그 갈림은 실행 경고로 드러난다(매수 주문은 있었고 체결이 0주다)"

    halted_on_the_signal_session = replace(THREE_NAMES, halted=frozenset({(A, 0)}))
    never_ordered_tape, never_ordered = _run(core, ExitStep(**hold), halted_on_the_signal_session)
    assert [order.security_id for order in never_ordered.artifacts.orders] == [B], (
        "신호일 s0 에 bar 가 없는 A 는 엔진이 주문을 만들지 않는다"
    )
    assert _entry_warnings(never_ordered_tape, never_ordered) == [
        (UNFILLED, "entries=2 unfilled=1 examples=[exit-a@2024-01-08 held=0]")
    ], "주문조차 없고 계좌에도 없는 진입도 한 주도 체결되지 않은 진입이다"


@pytest.mark.parametrize("core", CORES)
def test_known_limit_an_entry_left_unfilled_by_an_unsold_exit_stays_in_the_book(
    core: ExecutionCore,
) -> None:
    """알려진 한계: 살 돈이 없어 체결되지 않은 진입을 장부는 모른다(tape 는 실행 전에 만든다)."""
    exit_halted_on_its_sale_session = replace(THREE_NAMES, halted=frozenset({(A, 4)}))

    tape, result = _run(core, STOP_LOSS, exit_halted_on_its_sale_session)

    assert _changes(tape)[3:7] == [{A: 0.0, C: 0.5}, {A: 0.0}, {A: 0.0}, {A: 0.0}]
    assert _fills(result) == [
        (SESSIONS[1], A, "buy", "500"),
        (SESSIONS[1], B, "buy", "500"),
        (SESSIONS[6], A, "sell", "500"),
    ], (
        "s4 에 A 는 bar 가 없어 팔리지 않고, 같은 세션에 나간 C 매수 1,110주는 현금이 0 이라 한 "
        "주도 체결되지 않은 채 그날 만료된다. A 는 거래가 재개된 s5 에 다시 낸 주문으로 s6 에 "
        "팔린다"
    )
    assert (_book_at_the_end(tape), _held_at_the_end(result)) == ({B, C}, {B}), (
        "C 는 s4 에 거래가 있어 장부에서는 체결로 확인되지만 계좌에는 없다. A 를 판 44,500 은 "
        "현금으로 남는다"
    )
    assert result.artifacts.snapshots[-1].cash == 44_500.0
    assert _entry_warnings(tape, result) == [
        (UNFILLED, "entries=3 unfilled=1 examples=[exit-c@2024-01-11 held=0]")
    ], "고치지는 않되 조용히 두지 않는다: 한 주도 체결되지 않은 진입을 실행 경고로 알린다"


@pytest.mark.parametrize("core", CORES)
def test_the_same_market_without_exit_rules_rebalances_the_winner_every_session(
    core: ExecutionCore,
) -> None:
    """대조: 구역이 없으면 목표 전체를 다시 내므로, 오르는 B 를 50% 로 되돌리는 매도가 이어진다."""
    tape, result = _run(core, ExitStep())

    assert all(frame.changes is None for frame in tape.frames)
    assert sum(security_id == B for _session, security_id, _side, _quantity in _fills(result)) > 1
