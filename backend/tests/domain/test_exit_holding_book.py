"""청산 규칙 구역(`exit`)의 보유 유지 모드 — 프레임마다 낸 변경분과 사유를 손계산으로 고정한다.

공통 무대: 종목 a · b · c, 자리 2개(`selection_count: 2`), 총 익스포저 1 → 진입 비중 0.5, 세션 8개
(s0~s7, 프레임은 s0~s6). 알파는 a(3) > b(2) > c(1) 이라 s0 에 a · b 진입 주문이 나가고, s1 에 가격이
관측되어 체결로 본다(보유 1세션째). 적지 않은 자리의 가격 팩터 `mark` 는 100, 유지 조건 `keep` 은
1, 체결 기준가 팩터 `execution` 은 100 이다(문서가 가리킬 때만 읽힌다). 청산 주문이 나간 자리는 같은
프레임에 다음 순위 후보(보통 c)가 채운다. 장부에서 지운 종목에는 지운 프레임부터 잔량 정리로 비중
0 이 실린다(20 프레임이라 이 무대에서는 끝까지). 손계산은 단언 메시지에 적는다.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest

from strategy_workbench.adapters.outbound.strategy_memory.facade.repository import (
    InMemoryStrategyRepository,
)
from strategy_workbench.application.strategy_design.facade.design import StrategyDesignService
from strategy_workbench.domain.backtest.facade.environment import RunEnvironment
from strategy_workbench.domain.factor.facade.expression import FactorGraph, FieldNode
from strategy_workbench.domain.portfolio._compiler import _canonical_payload, _compile_frame
from strategy_workbench.domain.portfolio.facade.construction import (
    ExclusionReason,
    ExitPriceNotPositiveError,
    PortfolioConstraintEffect,
    PortfolioFactorValue,
    PortfolioObservation,
    PortfolioTraceSelection,
    PortfolioWarningCode,
    TargetTape,
    compile_target_tape,
    compile_target_tape_with_trace,
)
from strategy_workbench.domain.strategy.facade.specification import (
    ExitStep,
    FactorDirection,
    FactorSignal,
    RebalanceFrequency,
    SignalNormalization,
    StrategySpec,
)

SESSIONS = tuple(date(2026, 1, day) for day in (5, 6, 7, 8, 9, 12, 13, 14))
SECURITIES = ("a", "b", "c")
ALPHA = {"a": 3.0, "b": 2.0, "c": 1.0}
Column = Mapping[str, Sequence[float | None]]
ENTER_A_B = {"a": 0.5, "b": 0.5}
EXIT_A_ENTER_C = {"a": 0.0, "c": 0.5}
NO_ALPHA = (None,) * 8
SUSPENDED = None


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


def _spec(
    exit_step: ExitStep | None = None,
    *,
    max_name_weight: float = 1.0,
    max_sector_weight: float = 1.0,
    **rules: float | str,
) -> StrategySpec:
    """`mark` 를 가격 팩터로 쓰는 전략. 규칙은 키워드로 주거나 `exit_step` 으로 통째로 준다.

    문서의 팩터는 알파와 구역이 가리키는 팩터뿐이다 — 가리키지 않는 팩터는 알파로 합성된다.
    """
    template = StrategyDesignService(InMemoryStrategyRepository(), new_id=lambda: "u").template()
    if exit_step is None:
        exit_step = replace(ExitStep(price_factor_id="mark"), **rules)
    referenced = (
        exit_step.price_factor_id,
        exit_step.execution_price_factor_id,
        exit_step.hold_factor_id,
    )
    return replace(
        template,
        factors=tuple(_factor(name) for name in ("alpha", *filter(None, referenced))),
        signal=replace(template.signal, normalization=SignalNormalization.NONE),
        portfolio=replace(
            template.portfolio,
            selection_count=2,
            rebalance=RebalanceFrequency.EVERY_N_SESSIONS,
            rebalance_every_n_sessions=1,
        ),
        risk=replace(
            template.risk, max_name_weight=max_name_weight, max_sector_weight=max_sector_weight
        ),
        exit=exit_step,
    )


def _value(column: Column, security_id: str, index: int, default: float | None) -> float | None:
    values = column.get(security_id)
    if values is None or index >= len(values):
        return default
    return values[index]


def _rows(
    *,
    mark: Column | None = None,
    alpha: Column | None = None,
    execution: Column | None = None,
    keep: Column | None = None,
    absent: Collection[tuple[int, str]] = (),
    outside: Collection[tuple[int, str]] = (),
    late: Collection[tuple[int, str, str]] = (),
    sectors: Mapping[str, str | None] | None = None,
    sessions: tuple[date, ...] = SESSIONS,
) -> tuple[PortfolioObservation, ...]:
    """세션 × 종목 관측. 열마다 적은 세션까지만 그 값이고 뒤는 기본값이다.

    기본값은 가격 100 · 체결 기준가 100 · 유지 조건 1 이다. 거래정지는 가격은 두고(기준가가 실린다)
    체결 기준가만 비워 적는다.

    `absent` 는 행이 없는 (세션 번호, 종목), `outside` 는 유니버스 밖, `late` 는 그 세션에 아직
    공개되지 않은 (세션 번호, 종목, 팩터) 값이다.
    """
    columns: dict[str, tuple[Column, float | None]] = {
        "mark": (mark or {}, 100.0),
        "execution": (execution or {}, 100.0),
        "keep": (keep or {}, 1.0),
    }
    rows = []
    for index, session in enumerate(sessions):
        for security_id in SECURITIES:
            if (index, security_id) in absent:
                continue
            values = {
                "alpha": _value(alpha or {}, security_id, index, ALPHA[security_id]),
                **{
                    name: _value(column, security_id, index, default)
                    for name, (column, default) in columns.items()
                },
            }
            rows.append(
                PortfolioObservation(
                    as_of=session,
                    security_id=security_id,
                    universe_member=(index, security_id) not in outside,
                    factor_values=tuple(
                        PortfolioFactorValue(
                            factor_id=name,
                            value=value,
                            available_date=session
                            + timedelta(days=1 if (index, security_id, name) in late else 0),
                        )
                        for name, value in values.items()
                    ),
                    sector_id=(sectors or {}).get(security_id, f"sector-{security_id}"),
                )
            )
    return tuple(rows)


def _tape(
    spec: StrategySpec,
    rows: tuple[PortfolioObservation, ...],
    sessions: tuple[date, ...] = SESSIONS,
) -> TargetTape:
    return compile_target_tape(
        spec,
        environment=RunEnvironment(start=sessions[0], end=sessions[-1], universe_id="krx.x"),
        data_snapshot_id="snapshot-1",
        sessions=sessions,
        observations=rows,
    )


def _changes(tape: TargetTape) -> list[dict[str, float]]:
    return [
        {change.security_id: change.weight for change in frame.changes or ()}
        for frame in tape.frames
    ]


def _book(tape: TargetTape) -> list[dict[str, float]]:
    return [
        {target.security_id: target.weight for target in frame.targets} for frame in tape.frames
    ]


def _reasons(tape: TargetTape, frame: int, security_id: str) -> tuple[ExclusionReason, ...]:
    return next(
        item.exclusion_reasons
        for item in tape.frames[frame].candidates
        if item.security_id == security_id
    )


def test_stop_loss_exits_on_the_close_that_is_exactly_ten_percent_below_entry() -> None:
    tape = _tape(_spec(stop_loss=0.1), _rows(mark={"a": (100, 100, 95, 90)}))

    assert _changes(tape)[:4] == [ENTER_A_B, {}, {}, EXIT_A_ENTER_C], (
        "진입 기준가 100(s0 의 가격): s2 95 는 −5%, s3 90 이 정확히 −10% 라 s3 에 청산 주문"
    )
    assert _reasons(tape, 3, "a") == (ExclusionReason.EXIT_STOP_LOSS,)


def test_take_profit_exits_on_the_close_that_is_exactly_twenty_percent_above_entry() -> None:
    tape = _tape(_spec(take_profit=0.2), _rows(mark={"a": (100, 100, 119, 120)}))

    assert _changes(tape)[:4] == [ENTER_A_B, {}, {}, EXIT_A_ENTER_C], (
        "진입 기준가 100: s2 119 는 +19%, s3 120 이 정확히 +20%"
    )
    assert _reasons(tape, 3, "a") == (ExclusionReason.EXIT_TAKE_PROFIT,)


def test_trailing_stop_measures_from_the_highest_close_since_the_fill() -> None:
    tape = _tape(_spec(trailing_stop=0.1), _rows(mark={"a": (100, 100, 120, 110, 108)}))

    assert _changes(tape)[:5] == [ENTER_A_B, {}, {}, {}, EXIT_A_ENTER_C], (
        "고점은 s2 의 120 → 청산선 120 × 0.9 = 108: s3 110 은 위, s4 108 이 정확히 −10%"
        "(진입 기준가 100 대비로는 +8% 라 손절이 아니다)"
    )
    assert _reasons(tape, 4, "a") == (ExclusionReason.EXIT_TRAILING_STOP,)


def test_holding_period_counts_the_fill_session_as_the_first_session() -> None:
    tape = _tape(_spec(max_holding_sessions=3), _rows())

    assert _changes(tape)[:4] == [ENTER_A_B, {}, {}, {"a": 0.0, "b": 0.0, "c": 0.5}], (
        "체결 세션 s1 이 1세션째 → s3 이 3세션째라 s3 에 a · b 청산 주문(s4 시가에 판다). "
        "빈 두 자리 가운데 하나는 남은 후보 c 가 채운다"
    )
    assert _reasons(tape, 3, "b") == (ExclusionReason.EXIT_HOLDING_PERIOD,)


@pytest.mark.parametrize(
    ("keep", "exit_frame"),
    [
        pytest.param((0.0, 1.0, 1.0, 0.5), 3, id="s3 의 0.5 가 기준값 1 미달"),
        pytest.param((0.0, 1.0, None), 2, id="s2 에 값 없음"),
    ],
)
def test_hold_condition_exits_when_the_factor_is_below_minimum_or_missing(
    keep: tuple[float | None, ...], exit_frame: int
) -> None:
    tape = _tape(_spec(hold_factor_id="keep", hold_minimum=1.0), _rows(keep={"a": keep}))

    changes = _changes(tape)
    assert changes[0] == ENTER_A_B, "s0 의 keep 0 은 진입을 막지 않는다 — 보유 종목에만 본다"
    assert changes[exit_frame] == EXIT_A_ENTER_C
    assert all(change == {} for change in changes[1:exit_frame])
    assert _reasons(tape, exit_frame, "a") == (ExclusionReason.EXIT_HOLD_CONDITION,)


def test_a_holding_that_leaves_the_universe_is_exited() -> None:
    tape = _tape(_spec(stop_loss=0.5), _rows(outside={(3, "a")}))

    assert _changes(tape)[:4] == [ENTER_A_B, {}, {}, EXIT_A_ENTER_C], "a 는 s3 에 유니버스 밖"
    assert _reasons(tape, 3, "a") == (ExclusionReason.NOT_IN_UNIVERSE,)


@pytest.mark.parametrize(
    ("execution_price_factor_id", "mark", "exit_frame", "calculation"),
    [
        pytest.param(
            "execution",
            (100, 105, 94, 93),
            3,
            "진입 기준가 = 체결 세션 s1 의 체결 기준가 104 → 손절선 93.6: s2 94 위, s3 93 아래",
            id="체결 세션의 체결 기준가 팩터 값",
        ),
        pytest.param(
            None,
            (100, 105, 94, 93, 90),
            4,
            "체결 기준가 팩터가 없어 진입 신호 s0 의 가격 100 → 손절선 90: s4 의 90 에 걸린다",
            id="팩터가 없으면 신호 세션의 가격",
        ),
    ],
)
def test_entry_price_is_the_execution_factor_value_on_the_fill_session(
    execution_price_factor_id: str | None,
    mark: tuple[float, ...],
    exit_frame: int,
    calculation: str,
) -> None:
    tape = _tape(
        _spec(
            ExitStep(
                price_factor_id="mark",
                execution_price_factor_id=execution_price_factor_id,
                stop_loss=0.1,
            )
        ),
        _rows(mark={"a": mark}, execution={"a": (100, 104)}),
    )

    changes = _changes(tape)
    assert changes[exit_frame] == EXIT_A_ENTER_C, calculation
    assert all(change == {} for change in changes[1:exit_frame]), calculation


@pytest.mark.parametrize(
    ("rules", "mark", "keep", "frame", "expected"),
    [
        pytest.param(
            ExitStep(price_factor_id="mark", stop_loss=0.1, trailing_stop=0.1),
            (100, 100, 90),
            (),
            2,
            ExclusionReason.EXIT_STOP_LOSS,
            id="손절이 고점 대비보다 먼저",
        ),
        pytest.param(
            ExitStep(
                price_factor_id="mark", trailing_stop=0.1, hold_factor_id="keep", hold_minimum=1.0
            ),
            (100, 100, 120, 108),
            (1.0, 1.0, 1.0, 0.0),
            3,
            ExclusionReason.EXIT_TRAILING_STOP,
            id="고점 대비가 유지 조건보다 먼저",
        ),
        pytest.param(
            ExitStep(
                price_factor_id="mark", take_profit=0.2, hold_factor_id="keep", hold_minimum=1.0
            ),
            (100, 100, 120),
            (1.0, 1.0, 0.0),
            2,
            ExclusionReason.EXIT_TAKE_PROFIT,
            id="익절이 유지 조건보다 먼저",
        ),
        pytest.param(
            ExitStep(
                price_factor_id="mark",
                max_holding_sessions=2,
                hold_factor_id="keep",
                hold_minimum=1.0,
            ),
            (),
            (1.0, 1.0, 0.0),
            2,
            ExclusionReason.EXIT_HOLD_CONDITION,
            id="유지 조건이 보유 기간보다 먼저",
        ),
    ],
)
def test_one_reason_is_recorded_when_several_rules_trigger_together(
    rules: ExitStep,
    mark: tuple[float, ...],
    keep: tuple[float, ...],
    frame: int,
    expected: ExclusionReason,
) -> None:
    tape = _tape(_spec(rules), _rows(mark={"a": mark}, keep={"a": keep}))

    assert _changes(tape)[frame]["a"] == 0.0
    assert _reasons(tape, frame, "a") == (expected,)


def test_an_entry_without_a_price_on_the_next_frame_is_reverted_until_confirmed() -> None:
    tape = _tape(
        _spec(stop_loss=0.5),
        _rows(mark={"b": (100, None, 100, 100)}, alpha={"b": (2.0, *NO_ALPHA[1:])}),
    )

    assert _changes(tape)[:4] == [ENTER_A_B, {"b": 0.0, "c": 0.5}, {"b": 0.0}, {"b": 0.0}], (
        "b 는 s1 에 가격이 없어 체결 미확인 — 엔진이 버리는 0 주문을 내고, 그 자리는 바로 c 가 "
        "채운다 → s2 가격이 보여 다시 낸다 → s3 에도 가격이 있어 장부에서 지운다"
        "(이후의 0 은 잔량 정리)"
    )
    assert ExclusionReason.EXIT_UNCONFIRMED_ENTRY in _reasons(tape, 1, "b")
    assert ExclusionReason.EXIT_UNCONFIRMED_ENTRY in _reasons(tape, 2, "b"), "s2 는 재발행이다"
    assert ExclusionReason.EXIT_UNCONFIRMED_ENTRY not in _reasons(tape, 3, "b"), (
        "s3 에는 장부에 없다"
    )
    assert _book(tape)[1:4] == [{"a": 0.5, "c": 0.5}] * 3


def test_a_pending_exit_is_reissued_every_frame_until_two_priced_frames_in_a_row() -> None:
    tape = _tape(
        _spec(stop_loss=0.1),
        _rows(mark={"a": (100, 100, 90, None, 90, 90)}, alpha={"a": (3.0, 3.0, *NO_ALPHA[2:])}),
    )

    assert _changes(tape)[:6] == [
        ENTER_A_B,
        {},
        EXIT_A_ENTER_C,
        {"a": 0.0},
        {"a": 0.0},
        {"a": 0.0},
    ], (
        "s2 손절(가격 있음) → s3 가격 없음: 미확인이라 다시 낸다 → s4 가격 있음: 직전 주문이 "
        "가격 없는 프레임이라 또 낸다 → s5 가격 있음: 장부에서 지우고 잔량 정리로 넘어간다"
    )
    assert [
        ExclusionReason.EXIT_STOP_LOSS in _reasons(tape, frame, "a") for frame in (3, 4, 5)
    ] == [
        True,
        True,
        False,
    ], "s3 · s4 의 0 은 청산 대기의 재발행이라 사유가 남고, s5 의 0 은 잔량 정리다"


def test_holdings_stay_when_entry_conditions_lapse_and_full_slots_block_better_candidates() -> None:
    tape = _tape(
        _spec(stop_loss=0.5),
        _rows(alpha={"a": (3.0, *NO_ALPHA[1:]), "c": (1.0, *(10.0,) * 7)}),
    )

    assert _changes(tape) == [ENTER_A_B, {}, {}, {}, {}, {}, {}], (
        "s1 부터 a 는 알파가 없어 후보가 아니고 c 는 알파 10 으로 1위지만 자리 2개가 차 있다"
    )
    assert all(book == ENTER_A_B for book in _book(tape))
    held, blocked = (
        next(item for item in tape.frames[2].candidates if item.security_id == security_id)
        for security_id in ("a", "c")
    )
    assert (held.eligible, held.selected, held.target_weight) == (False, True, 0.5)
    assert (blocked.eligible, blocked.selected, blocked.rank) == (True, False, 1)
    assert blocked.exclusion_reasons == (ExclusionReason.OUTSIDE_SELECTION,)
    assert [
        (target.security_id, target.rank, target.composite_score)
        for target in tape.frames[2].targets
    ] == [("a", None, None), ("b", 2, 2.0)], (
        "후보가 아닌 보유 종목 a 의 목표에는 순위 · 점수를 지어내지 않는다. b 는 c 다음 2위다"
    )


def test_a_candidate_without_a_price_on_the_signal_frame_is_skipped() -> None:
    tape = _tape(_spec(stop_loss=0.5), _rows(mark={"a": (None, 100)}))

    assert _changes(tape)[:2] == [{"b": 0.5, "c": 0.5}, {}], (
        "1위 a 는 s0 에 가격이 없어 건너뛰고, s1 에 가격이 생겨도 자리가 없다"
    )
    assert (_reasons(tape, 0, "a"), _reasons(tape, 1, "a")) == (
        (ExclusionReason.ENTRY_NOT_TRADED,),
        (ExclusionReason.OUTSIDE_SELECTION,),
    ), "빈 자리가 있던 s0 은 거래 없음, 자리가 찬 s1 은 선정 순위 밖이다"


def test_a_suspended_candidate_is_not_entered_even_though_its_price_carries_a_reference() -> None:
    rows = _rows(execution={"a": (SUSPENDED, SUSPENDED)})

    tape = _tape(_spec(stop_loss=0.5, execution_price_factor_id="execution"), rows)
    assert _changes(tape)[:2] == [{"b": 0.5, "c": 0.5}, {}], (
        "1위 a 는 s0 · s1 에 거래정지다: 가격 팩터는 기준가 100 이 실려 값이 있지만 체결 기준가가 "
        "없어 진입 주문을 내지 않는다"
    )
    assert _reasons(tape, 0, "a") == (ExclusionReason.ENTRY_NOT_TRADED,)

    without_execution_factor = _tape(_spec(stop_loss=0.5), rows)
    assert _changes(without_execution_factor)[:2] == [ENTER_A_B, {}], (
        "체결 기준가 팩터를 적지 않으면 기준가가 실린 정지일을 거래가 있던 날로 보고, 엔진이 버릴 "
        "진입 주문을 낸 뒤 s1 에 체결로 확인한다"
    )


def test_an_entry_whose_next_frame_is_suspended_is_reverted_until_trading_resumes() -> None:
    tape = _tape(
        _spec(stop_loss=0.5, execution_price_factor_id="execution"),
        _rows(
            execution={"b": (100, SUSPENDED, SUSPENDED, 100, 100)},
            alpha={"b": (2.0, *NO_ALPHA[1:]), "c": NO_ALPHA},
        ),
    )

    assert _changes(tape)[:5] == [ENTER_A_B, {"b": 0.0}, {"b": 0.0}, {"b": 0.0}, {"b": 0.0}], (
        "b 는 체결일 s1 에 거래정지(가격은 기준가 100)라 진입 미확인 → 정지 중인 s2 와 재개한 "
        "s3 에 0 을 다시 내고 → s4 에 확인해 지운다(s4 의 0 은 잔량 정리)"
    )
    assert [
        ExclusionReason.EXIT_UNCONFIRMED_ENTRY in _reasons(tape, frame, "b")
        for frame in (1, 2, 3, 4)
    ] == [True, True, True, False]
    assert all(book == {"a": 0.5} for book in _book(tape)[1:]), "계좌에 없는 b 는 장부에도 없다"


@pytest.mark.parametrize(
    ("execution", "resumes_on"),
    [
        pytest.param((100, 100, SUSPENDED, 100), 3, id="s2 하루 정지"),
        pytest.param((100, 100, SUSPENDED, SUSPENDED, 100), 4, id="s2 · s3 이틀 정지"),
    ],
)
def test_an_exit_ordered_while_suspended_is_reissued_until_trading_resumes(
    execution: tuple[float | None, ...], resumes_on: int
) -> None:
    tape = _tape(
        _spec(max_holding_sessions=2, execution_price_factor_id="execution"),
        _rows(
            execution={"a": execution},
            alpha={"a": (3.0, *NO_ALPHA[1:]), "b": NO_ALPHA, "c": NO_ALPHA},
        ),
    )

    changes = _changes(tape)
    assert changes[:2] == [{"a": 0.5}, {}]
    assert all(change == {"a": 0.0} for change in changes[2:]), (
        "s2 가 2세션째라 청산 주문이 나간 뒤로는 재발행이든 잔량 정리든 매 프레임 0 이 실린다"
    )
    assert [
        frame
        for frame in range(2, 7)
        if ExclusionReason.EXIT_HOLDING_PERIOD in _reasons(tape, frame, "a")
    ] == list(range(2, resumes_on + 1)), (
        "정지 중에 낸 주문은 유효하지 않아 거래가 재개된 프레임까지 청산 주문을 다시 내고, 그다음 "
        "프레임에 확인해 장부에서 지운다(가격 팩터에는 정지 중에도 기준가 100 이 실려 있다)"
    )


def test_the_slot_of_an_exit_is_refilled_in_the_same_frame_by_the_next_ranked_candidate() -> None:
    tape = _tape(_spec(stop_loss=0.1), _rows(mark={"a": (100, 100, 95, 90)}))

    assert _changes(tape)[3] == EXIT_A_ENTER_C, (
        "s3 에 a 의 청산 주문이 나가면 그 자리는 같은 프레임에 다음 순위 c 가 채운다"
        "(s4 시가에 a 를 팔고 c 를 산다)"
    )
    assert _book(tape)[3] == {"b": 0.5, "c": 0.5}, "청산 주문을 낸 a 는 장부에서 빠진다"
    assert _reasons(tape, 3, "a") == (ExclusionReason.EXIT_STOP_LOSS,), (
        "a 는 여전히 1위 후보지만 청산이 나간 프레임에는 다시 들지 않는다"
    )


def test_without_a_cooldown_the_exited_security_can_enter_again_on_the_next_frame() -> None:
    tape = _tape(
        _spec(stop_loss=0.1),
        _rows(mark={"a": (100, 100, 90, 90, 90, 81)}, alpha={"c": NO_ALPHA}),
    )

    assert _changes(tape)[:6] == [ENTER_A_B, {}, {"a": 0.0}, {"a": 0.5}, {}, {"a": 0.0}], (
        "s2 손절(다른 후보가 없어 자리는 빈다) → s3 에 정리로 보고 1위인 a 가 가격 90 에 다시 "
        "든다 → s4 체결 확인 → 두 번째 진입 기준가 90 의 손절선 81 에 s5 가 걸린다"
    )


def test_reentry_cooldown_keeps_the_exited_security_out_for_n_frames() -> None:
    tape = _tape(
        _spec(stop_loss=0.1, reentry_cooldown_sessions=2),
        _rows(mark={"a": (100, 100, 90)}, alpha={"c": NO_ALPHA}),
    )

    assert _changes(tape)[:6] == [ENTER_A_B, {}, {"a": 0.0}, {"a": 0.0}, {"a": 0.0}, {"a": 0.5}], (
        "s2 에 손절 주문(x = 2), 대기 2세션 → s3 · s4 는 후보에서 빠지고(그동안의 0 은 잔량 "
        "정리다) s5 에 다시 든다. a 는 내내 1위 후보이고 c 는 알파가 없어 빈 자리를 채우지 않는다"
    )
    assert (
        _reasons(tape, 3, "a") == _reasons(tape, 4, "a") == (ExclusionReason.EXIT_REENTRY_COOLDOWN,)
    )
    assert _book(tape)[3:6] == [{"b": 0.5}, {"b": 0.5}, ENTER_A_B], "s3 부터 a 는 장부에 없다"


def test_a_cooling_security_does_not_hold_its_slot() -> None:
    tape = _tape(
        _spec(stop_loss=0.1, reentry_cooldown_sessions=2),
        _rows(mark={"a": (100, 100, 90)}, alpha={"c": (None, None, None)}),
    )

    assert _changes(tape)[:4] == [ENTER_A_B, {}, {"a": 0.0}, EXIT_A_ENTER_C], (
        "c 는 s3 부터 후보다. s2 에 손절한 a 가 대기하는 s3 에 빈 자리로 c 가 든다"
        "(s3 의 a 0 은 잔량 정리다)"
    )
    assert all(book == {"b": 0.5, "c": 0.5} for book in _book(tape)[3:]), (
        "대기가 끝난 s5 에는 자리가 없어 a 가 못 든다"
    )
    assert _reasons(tape, 4, "a") == (ExclusionReason.EXIT_REENTRY_COOLDOWN,)
    assert _reasons(tape, 5, "a") == (ExclusionReason.OUTSIDE_SELECTION,)


def test_reentry_cooldown_starts_at_the_first_exit_order_not_at_a_reissue() -> None:
    tape = _tape(
        _spec(stop_loss=0.1, reentry_cooldown_sessions=2),
        _rows(mark={"a": (100, 100, 90, None, 90, 90)}, alpha={"c": NO_ALPHA}),
    )

    assert _changes(tape)[:6] == [ENTER_A_B, {}, {"a": 0.0}, {"a": 0.0}, {"a": 0.0}, {"a": 0.5}], (
        "s2 손절(x = 2) → s3 · s4 재발행 → s5 정리. 대기 2세션은 s3 · s4 라 s5 에 다시 든다"
        "(재발행한 s4 부터 다시 세면 s6 까지 못 든다)"
    )


def test_an_unconfirmed_entry_also_starts_the_cooldown() -> None:
    tape = _tape(
        _spec(stop_loss=0.5, reentry_cooldown_sessions=3),
        _rows(mark={"b": (100, None, 100)}, alpha={"c": NO_ALPHA}),
    )

    assert _changes(tape)[:6] == [
        ENTER_A_B,
        {"b": 0.0},
        {"b": 0.0},
        {"b": 0.0},
        {"b": 0.0},
        {"b": 0.5},
    ], (
        "b 는 s1 에 진입 미확인(x = 1), 대기 3세션 → s2 · s3 · s4. 장부에서는 s3 에 빠지고"
        "(s3 · s4 의 0 은 잔량 정리다) s5 에 다시 든다"
    )
    assert _reasons(tape, 4, "b") == (ExclusionReason.EXIT_REENTRY_COOLDOWN,)


def test_a_holding_whose_rows_stop_is_exited_and_frees_its_slot() -> None:
    gone = {(index, "a") for index in range(2, 8)}
    tape = _tape(_spec(stop_loss=0.1), _rows(absent=gone))

    assert _changes(tape)[:5] == [ENTER_A_B, {}, EXIT_A_ENTER_C, {"a": 0.0}, {"a": 0.0}], (
        "s2 부터 a 의 관측 행이 없다(보유 기간 상한도 없다) → s2 에 유니버스 이탈로 청산 주문을 "
        "내고 그 자리에 c 가 든다 → s3 에도 행이 없어 확인을 기다리지 않고 지운다"
        "(이후의 0 은 잔량 정리)"
    )
    assert _book(tape)[2:4] == [{"b": 0.5, "c": 0.5}] * 2
    (audit,) = [item for item in tape.frames[2].candidates if item.security_id == "a"]
    assert (audit.eligible, audit.selected, audit.composite_score, audit.rank) == (
        False,
        False,
        None,
        None,
    ), (
        "관측 행이 없어도 청산 주문을 낸 프레임에는 감사 기록이 남는다"
        "(점수 · 순위는 지어내지 않는다)"
    )
    assert audit.exclusion_reasons == (ExclusionReason.NOT_IN_UNIVERSE,)
    assert all(item.security_id != "a" for item in tape.frames[3].candidates), (
        "장부에서 지운 뒤(잔량 정리)에는 기록할 판정이 없다"
    )


def test_an_entry_whose_row_is_missing_on_the_fill_session_is_recorded_as_reverted() -> None:
    tape = _tape(_spec(stop_loss=0.5), _rows(absent={(1, "b")}, alpha={"c": NO_ALPHA}))

    assert _changes(tape)[:2] == [ENTER_A_B, {"b": 0.0}]
    assert _reasons(tape, 1, "b") == (
        ExclusionReason.NOT_IN_UNIVERSE,
        ExclusionReason.EXIT_UNCONFIRMED_ENTRY,
    ), "체결일 s1 에 b 의 관측 행이 없다: 그날 그리드에 없고, 진입은 미확인으로 되돌린다"


def test_trace_reports_the_exit_of_a_holding_without_an_observation_row() -> None:
    spec, rows = _spec(stop_loss=0.1), _rows(absent={(index, "a") for index in range(2, 8)})
    traced = compile_target_tape_with_trace(
        spec,
        environment=RunEnvironment(start=SESSIONS[0], end=SESSIONS[-1], universe_id="krx.x"),
        data_snapshot_id="snapshot-1",
        sessions=SESSIONS,
        observations=rows,
        trace_selection=PortfolioTraceSelection(
            as_of=SESSIONS[2], security_ids=("a",), include_order_delta=True
        ),
    )

    assert traced.trace is not None
    (exited,) = traced.trace.candidates
    assert (exited.selected, exited.previous_weight, exited.estimated_order_delta) == (
        False,
        0.5,
        -0.5,
    ), "s2 에 행이 없어 청산한 a: 구성 추적에도 같은 판정이 실린다"
    assert exited.factor_contributions == ()
    assert exited.exclusion_reasons == (ExclusionReason.NOT_IN_UNIVERSE,)


def test_a_holding_whose_row_is_missing_for_one_frame_is_exited_for_leaving_the_universe() -> None:
    tape = _tape(_spec(stop_loss=0.5), _rows(absent={(2, "a")}, alpha={"c": NO_ALPHA}))

    assert _changes(tape)[:5] == [ENTER_A_B, {}, {"a": 0.0}, {"a": 0.0}, {"a": 0.5}], (
        "s2 에 a 의 행이 없어 청산 주문(가격 없는 프레임) → s3 행이 돌아와 가격 있는 프레임에 다시 "
        "낸다 → s4 에 정리로 보고, 재진입 대기가 없어 1위인 a 가 다시 든다"
    )
    assert _reasons(tape, 3, "a") == (ExclusionReason.NOT_IN_UNIVERSE,)


THIRTY_SESSIONS = tuple(date(2026, 3, 1) + timedelta(days=offset) for offset in range(30))


@pytest.mark.parametrize(
    ("rows", "calculation"),
    [
        pytest.param(
            {"mark": {"a": (100, 100, 90)}},
            "s2 손절 주문 → s3 에 체결로 보고 장부에서 지운다",
            id="체결을 확인하고 지운 종목",
        ),
        pytest.param(
            {"absent": {(index, "a") for index in range(2, 30)}},
            "s2 부터 관측 행이 없다: s2 유니버스 이탈 주문 → s3 에 확인을 기다리지 않고 지운다",
            id="관측이 끊겨 지운 종목",
        ),
    ],
)
def test_a_removed_security_is_swept_with_zero_weight_for_twenty_frames(
    rows: dict[str, Any], calculation: str
) -> None:
    tape = _tape(
        _spec(stop_loss=0.1),
        _rows(
            alpha={"a": (3.0, 3.0, *(None,) * 28), "c": (None,) * 30},
            sessions=THIRTY_SESSIONS,
            **rows,
        ),
        THIRTY_SESSIONS,
    )

    changes = _changes(tape)
    assert [index for index, change in enumerate(changes) if "a" in change] == [
        0,
        2,
        *range(3, 23),
    ], f"{calculation}. 지운 s3 부터 s22 까지 20 프레임 동안 0 을 싣고 s23 부터는 싣지 않는다"
    assert all(change["a"] == 0.0 for change in changes[2:23])
    assert all(book == {"b": 0.5} for book in _book(tape)[2:]), (
        "청산 대기 · 잔량 정리 중인 a 는 장부에 없다"
    )


def test_the_sweep_stops_when_the_security_enters_again() -> None:
    tape = _tape(
        _spec(stop_loss=0.1, reentry_cooldown_sessions=1),
        _rows(mark={"a": (100, 100, 90)}, alpha={"c": NO_ALPHA}),
    )

    assert _changes(tape)[:7] == [ENTER_A_B, {}, {"a": 0.0}, {"a": 0.0}, {"a": 0.5}, {}, {}], (
        "s2 손절 → s3 은 대기라 못 들고 잔량 정리의 0 이 실린다 → s4 에 다시 들면 정리를 멈춰 "
        "s5 · s6 에는 0 이 없다(지운 지 20 프레임이 안 됐어도)"
    )


def test_a_value_published_after_the_signal_date_is_not_read() -> None:
    late_price = _tape(
        _spec(stop_loss=0.1),
        _rows(mark={"a": (100, 100, 90, 90)}, late={(2, "a", "mark")}),
    )
    assert _changes(late_price)[:4] == [ENTER_A_B, {}, {}, EXIT_A_ENTER_C], (
        "s2 의 90 은 그날 아직 공개되지 않아 가격 규칙을 판정하지 않고, 공개된 s3 의 90 에 걸린다"
    )

    late_hold = _tape(
        _spec(hold_factor_id="keep", hold_minimum=1.0), _rows(late={(2, "a", "keep")})
    )
    assert _changes(late_hold)[:3] == [ENTER_A_B, {}, EXIT_A_ENTER_C], (
        "유지 조건 값이 공개 전이면 값이 없는 것과 같아 청산한다"
    )


def test_sector_cap_is_checked_only_when_entering() -> None:
    tape = _tape(
        _spec(stop_loss=0.5, max_sector_weight=0.5),
        _rows(sectors={"a": "x", "b": "x", "c": "y"}),
    )

    assert _changes(tape)[0] == {"a": 0.5, "c": 0.5}, (
        "상한 0.5: a(섹터 x 0.5)가 들어가면 b 는 x 가 1.0 이 되어 건너뛰고 c(섹터 y)가 든다"
    )
    assert _reasons(tape, 0, "b") == (ExclusionReason.ENTRY_SECTOR_CAP,), (
        "빈 자리가 있는데 섹터 상한 때문에 못 든 후보는 「선정 순위 밖」과 사유가 다르다"
    )
    assert tape.warnings == ()


def test_unknown_sector_is_left_out_of_the_cap_and_reported() -> None:
    tape = _tape(
        _spec(stop_loss=0.5, max_sector_weight=0.5),
        _rows(sectors={"a": None, "b": "x", "c": "x"}),
    )

    assert _changes(tape)[0] == ENTER_A_B, "섹터를 모르는 a 는 상한 계산에서 빠져 b(x 0.5)도 든다"
    assert [warning.code for warning in tape.warnings] == [
        PortfolioWarningCode.SECTOR_UNKNOWN_EXCLUDED
    ], "장부 합 1.0 이 상한 0.5 를 넘어 상한이 걸릴 수 있는 프레임이라 알린다"


def test_entry_weight_is_the_slot_share_capped_by_the_name_limit() -> None:
    tape = _tape(_spec(stop_loss=0.5, max_name_weight=0.3), _rows())

    assert _changes(tape)[0] == {"a": 0.3, "b": 0.3}, (
        "자리 몫 1 ÷ 2 = 0.5 를 종목 상한 0.3 이 누른다"
    )


def test_trace_reports_the_holding_and_the_exit_from_the_same_compile() -> None:
    spec, rows = _spec(stop_loss=0.1), _rows(mark={"a": (100, 100, 95, 90)})
    traced = compile_target_tape_with_trace(
        spec,
        environment=RunEnvironment(start=SESSIONS[0], end=SESSIONS[-1], universe_id="krx.x"),
        data_snapshot_id="snapshot-1",
        sessions=SESSIONS,
        observations=rows,
        trace_selection=PortfolioTraceSelection(
            as_of=SESSIONS[3], security_ids=("a", "b"), include_order_delta=True
        ),
    )

    assert traced.tape == _tape(spec, rows)
    assert traced.trace is not None
    exited, held = traced.trace.candidates
    assert (exited.selected, exited.previous_weight, exited.estimated_order_delta) == (
        False,
        0.5,
        -0.5,
    ), "s3 에 손절한 a: 보유 0.5 를 전부 판다"
    assert ExclusionReason.EXIT_STOP_LOSS in exited.exclusion_reasons
    assert (held.selected, held.constrained_target_weight, held.estimated_order_delta) == (
        True,
        0.5,
        0.0,
    ), "보유 중인 b: 주문이 없다"
    assert held.constraint_effect is PortfolioConstraintEffect.UNCHANGED


def test_without_exit_rules_frames_carry_no_changes() -> None:
    spec = replace(_spec(), exit=ExitStep())
    tape = _tape(spec, _rows())

    assert all(frame.changes is None for frame in tape.frames)
    assert _tape(_spec(stop_loss=0.5), _rows()).tape_hash != tape.tape_hash


def test_changes_enter_the_tape_hash_payload_only_when_the_frame_has_them() -> None:
    frame = _tape(_spec(stop_loss=0.5), _rows()).frames[0]

    with_changes = _canonical_payload(frame, checkpoint=lambda: None)
    without = _canonical_payload(replace(frame, changes=None), checkpoint=lambda: None)

    assert isinstance(with_changes, dict) and isinstance(without, dict)
    assert with_changes["changes"] == [
        {"security_id": "a", "weight": 0.5},
        {"security_id": "b", "weight": 0.5},
    ]
    assert without == {key: value for key, value in with_changes.items() if key != "changes"}


@pytest.mark.parametrize(
    ("rules", "rows", "field_name"),
    [
        pytest.param(
            ExitStep(price_factor_id="mark", stop_loss=0.1),
            {"mark": {"a": (100, 100, -1)}},
            "price_factor_id",
            id="가격 팩터",
        ),
        pytest.param(
            ExitStep(price_factor_id="mark", execution_price_factor_id="execution", stop_loss=0.1),
            {"execution": {"a": (100, 0)}},
            "execution_price_factor_id",
            id="체결 기준가 팩터",
        ),
    ],
)
def test_a_non_positive_value_read_as_a_price_stops_the_compile(
    rules: ExitStep, rows: dict[str, Any], field_name: str
) -> None:
    with pytest.raises(ExitPriceNotPositiveError, match="security_id='a'") as raised:
        _tape(_spec(rules), _rows(**rows))

    assert raised.value.field_name == field_name


def test_single_frame_compilation_rejects_exit_rules_instead_of_ignoring_them() -> None:
    with pytest.raises(ValueError, match="holding book"):
        _compile_frame(_spec(stop_loss=0.1), SESSIONS[0], SESSIONS[1], _rows()[:3], {})


def test_opening_weights_are_rejected_because_their_entry_price_is_unknown() -> None:
    rows = _rows()
    seeded = (replace(rows[0], previous_weight=0.5), *rows[1:])

    with pytest.raises(ValueError, match="opening weights"):
        _tape(_spec(stop_loss=0.1), seeded)


def test_a_spec_that_skipped_validation_is_rejected_for_unsupported_settings() -> None:
    spec = _spec(stop_loss=0.1)
    monthly = replace(spec, portfolio=replace(spec.portfolio, rebalance=RebalanceFrequency.MONTHLY))

    with pytest.raises(ValueError, match=r"portfolio\.rebalance=monthly"):
        _tape(monthly, _rows())
