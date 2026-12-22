"""공매도 금지 기간이 롱숏 목표 비중에 미치는 영향. 점수와 비중은 지어낸 값이다."""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import date, timedelta

import pytest

from strategy_workbench.domain.backtest.facade.environment import RunEnvironment
from strategy_workbench.domain.experiment.facade.design import WalkForwardWindow
from strategy_workbench.domain.experiment.facade.selection_schedule import (
    SelectionSchedule,
    WindowSelection,
)
from strategy_workbench.domain.factor.facade.expression import FactorGraph, FieldNode
from strategy_workbench.domain.factor.facade.planning import compile_factor_plan
from strategy_workbench.domain.portfolio._krx_short_sale import (
    KRX_SHORT_SALE_PERIODS,
    ShortSaleRule,
    short_sale_rule,
)
from strategy_workbench.domain.portfolio.facade.construction import (
    CandidateSide,
    ExclusionReason,
    PortfolioFactorValue,
    PortfolioObservation,
    PortfolioWarningCode,
    TargetFrame,
    TargetTape,
    compile_target_tape,
)
from strategy_workbench.domain.portfolio.facade.scheduled_construction import (
    ScheduledCandidate,
    compile_scheduled_target_tape,
)
from strategy_workbench.domain.strategy.facade.specification import (
    FactorDirection,
    FactorSignal,
    PortfolioSide,
    PortfolioStep,
    RebalanceFrequency,
    RiskStep,
    SelectionMethod,
    StrategyIdentity,
    StrategySpec,
    WeightingMethod,
)

# 2020-03-16(월)이 전 종목 금지 첫날이다.
LAST_OPEN = date(2020, 3, 13)
FIRST_BANNED = date(2020, 3, 16)
KB_FINANCIAL = "105560:1"


def _spec(
    *,
    side: PortfolioSide = PortfolioSide.LONG_SHORT,
    gross: float = 2.0,
    net: float = 0.0,
    buffer: int = 0,
    minimum_trade: float = 0.0,
    weighting: WeightingMethod = WeightingMethod.EQUAL,
    selection: SelectionMethod = SelectionMethod.TOP_N,
    max_sector: float = 10.0,
    count: int = 2,
) -> StrategySpec:
    return StrategySpec(
        identity=StrategyIdentity("short-ban-fixture", 1),
        title="합성 롱숏",
        factors=(
            FactorSignal(
                factor_id="alpha",
                label="알파",
                direction=FactorDirection.HIGH,
                graph=FactorGraph(
                    nodes=(FieldNode("f", "price.close", "field"),), output_node_id="f"
                ),
            ),
        ),
        portfolio=PortfolioStep(
            side=side,
            selection_method=selection,
            selection_percentile=0.2,
            selection_count=count,
            short_selection_count=count,
            weighting=weighting,
            rebalance=RebalanceFrequency.EVERY_N_SESSIONS,
            rebalance_every_n_sessions=1,
            turnover_buffer_count=buffer,
            minimum_trade_weight=minimum_trade,
        ),
        risk=RiskStep(
            gross_exposure=gross,
            net_exposure=net,
            max_name_weight=1.0,
            max_sector_weight=max_sector,
        ),
    )


def _observation(day: date, security_id: str, score: float) -> PortfolioObservation:
    return PortfolioObservation(
        as_of=day,
        security_id=security_id,
        universe_member=True,
        factor_values=(PortfolioFactorValue("alpha", score, day),),
        sector_id="sector",
    )


def _compile(
    spec: StrategySpec, sessions: tuple[date, ...], scores: dict[str, float]
) -> TargetTape:
    """같은 점수를 모든 세션에 준다. 체결일은 신호일 다음 세션이다."""
    return _compile_rows(
        spec,
        sessions,
        tuple(_observation(day, name, score) for day in sessions for name, score in scores.items()),
    )


def _compile_rows(
    spec: StrategySpec, sessions: tuple[date, ...], rows: tuple[PortfolioObservation, ...]
) -> TargetTape:
    return compile_target_tape(
        spec,
        environment=RunEnvironment(
            start=sessions[0], end=sessions[-1], universe_id="krx.common-stock"
        ),
        data_snapshot_id="snapshot",
        sessions=sessions,
        observations=rows,
    )


def _ladder(count: int = 8) -> dict[str, float]:
    """`90000n:1` 의 점수가 n 이다. 숫자가 클수록 롱, 작을수록 숏이다."""
    return {f"90000{index}:1": float(index) for index in range(1, count + 1)}


def _shorts(frame: TargetFrame) -> dict[str, float]:
    return {item.security_id: item.weight for item in frame.targets if item.weight < 0}


def _longs(frame: TargetFrame) -> dict[str, float]:
    return {item.security_id: item.weight for item in frame.targets if item.weight > 0}


def _banned_ids(frame: TargetFrame) -> set[str]:
    return {
        item.security_id
        for item in frame.candidates
        if ExclusionReason.SHORT_SALE_BANNED in item.exclusion_reasons
    }


ACROSS_BAN_START = (date(2020, 3, 12), LAST_OPEN, FIRST_BANNED, date(2020, 3, 17))


def test_short_book_closes_on_the_first_banned_execution_day_not_the_signal_day() -> None:
    tape = _compile(_spec(), ACROSS_BAN_START, _ladder())

    before, first_banned, later = tape.frames
    assert before.execution_on == LAST_OPEN
    assert _shorts(before) == pytest.approx({"900001:1": -0.5, "900002:1": -0.5})
    # 신호일은 아직 허용(3-13)이지만 체결일이 금지 첫날이다.
    assert (first_banned.signal_as_of, first_banned.execution_on) == (LAST_OPEN, FIRST_BANNED)
    assert _shorts(first_banned) == {}
    assert _shorts(later) == {}


@pytest.mark.parametrize("weighting", [WeightingMethod.EQUAL, WeightingMethod.RANK])
def test_turnover_buffer_does_not_keep_a_banned_short(weighting: WeightingMethod) -> None:
    tape = _compile(_spec(buffer=2, weighting=weighting), ACROSS_BAN_START, _ladder())

    assert _shorts(tape.frames[0])
    assert _shorts(tape.frames[1]) == {}


def test_minimum_trade_does_not_keep_a_banned_short() -> None:
    # 숏 비중 변화(-0.9 → -1.0)가 최소 거래 비중보다 작아 허용일이면 이전 비중이 남는다.
    rows = tuple(
        replace(_observation(LAST_OPEN, name, score), previous_weight=weight)
        for name, score, weight in (("900001:1", 1.0, -0.9), ("900002:1", 2.0, 0.9))
    )

    tape = _compile_rows(_spec(count=1, minimum_trade=0.4), (LAST_OPEN, FIRST_BANNED), rows)

    assert _shorts(tape.frames[0]) == {}


@pytest.mark.parametrize(
    ("gross", "net", "long_total"),
    [(1.5, 0.5, 0.5), (2.0, 0.0, 0.0), (1.5, -0.5, 0.0)],
)
def test_total_ban_shrinks_longs_to_the_net_exposure(
    gross: float, net: float, long_total: float
) -> None:
    tape = _compile(_spec(gross=gross, net=net), ACROSS_BAN_START, _ladder())

    before, banned, _ = tape.frames
    assert sum(item.weight for item in before.targets) == pytest.approx(net)
    assert sum(_longs(banned).values()) == pytest.approx(long_total)
    assert len(_longs(banned)) == (2 if long_total else 0)


def test_minimum_trade_does_not_keep_longs_above_the_net_exposure() -> None:
    # 롱을 0.5 → 0.25 로 줄이는 변화가 최소 거래 비중보다 작아 이전 비중이 남는 경우다.
    spec = _spec(gross=1.5, net=0.5, minimum_trade=0.4)

    tape = _compile(spec, ACROSS_BAN_START, _ladder())

    assert sum(_longs(tape.frames[1]).values()) == pytest.approx(0.5)


def test_emptied_long_is_not_reported_as_keeping_its_previous_weight() -> None:
    row = replace(_observation(LAST_OPEN, "900001:1", 1.0), previous_weight=0.3)

    tape = _compile_rows(_spec(count=1, minimum_trade=0.4), (LAST_OPEN, FIRST_BANNED), (row,))

    (decision,) = tape.frames[0].candidates
    assert tape.frames[0].targets == ()
    assert ExclusionReason.MINIMUM_TRADE not in decision.exclusion_reasons


def test_sector_cap_still_applies_to_the_net_long_book() -> None:
    tape = _compile(_spec(gross=1.5, net=0.5, max_sector=0.3), ACROSS_BAN_START, _ladder())

    assert sum(_longs(tape.frames[1]).values()) == pytest.approx(0.3)


def test_shorts_return_on_the_first_rebalance_after_the_ban() -> None:
    sessions = (date(2025, 3, 27), date(2025, 3, 28), date(2025, 3, 31))

    banned, reopened = _compile(_spec(), sessions, _ladder()).frames

    assert (banned.execution_on, _shorts(banned)) == (date(2025, 3, 28), {})
    assert reopened.execution_on == date(2025, 3, 31)
    assert _shorts(reopened) == pytest.approx({"900001:1": -0.5, "900002:1": -0.5})
    assert sum(_longs(reopened).values()) == pytest.approx(1.0)


def test_index_member_only_period_is_treated_as_a_total_ban() -> None:
    sessions = (date(2021, 5, 3), date(2021, 5, 4))

    tape = _compile(_spec(), sessions, _ladder())

    assert tape.frames[0].targets == ()
    assert "코스피200" in tape.warnings[0].message


FINANCIAL_SESSIONS = (date(2012, 5, 2), date(2012, 5, 3))


@pytest.mark.parametrize(
    ("weighting", "expected"),
    [
        (WeightingMethod.EQUAL, {"900001:1": -0.5, "900002:1": -0.5}),
        # 비중 순위에서도 금융주가 빠져야 1위 자리가 비지 않는다.
        (WeightingMethod.RANK, {"900001:1": -2 / 3, "900002:1": -1 / 3}),
    ],
)
def test_financial_ban_skips_financials_and_fills_with_the_next_rank(
    weighting: WeightingMethod, expected: dict[str, float]
) -> None:
    scores = {KB_FINANCIAL: 0.5, **_ladder()}

    frame = _compile(_spec(weighting=weighting), FINANCIAL_SESSIONS, scores).frames[0]

    assert _shorts(frame) == pytest.approx(expected)
    assert sum(_longs(frame).values()) == pytest.approx(1.0)
    assert _banned_ids(frame) == {KB_FINANCIAL}


def test_financial_ban_leaves_financial_longs_alone() -> None:
    frame = _compile(_spec(), FINANCIAL_SESSIONS, {KB_FINANCIAL: 99.0, **_ladder()}).frames[0]

    assert _longs(frame) == pytest.approx({KB_FINANCIAL: 0.5, "900008:1": 0.5})
    assert _banned_ids(frame) == set()


def test_financial_ban_does_not_mark_a_held_short_that_turns_long() -> None:
    day, execution = FINANCIAL_SESSIONS
    rows = (
        replace(_observation(day, KB_FINANCIAL, 9.0), previous_weight=-1.0),
        _observation(day, "900001:1", 1.0),
    )

    frame = _compile_rows(_spec(count=1), (day, execution), rows).frames[0]

    assert _longs(frame) == pytest.approx({KB_FINANCIAL: 1.0})
    assert _banned_ids(frame) == set()


@pytest.mark.parametrize(
    "ticker",
    [
        "000610",  # 제일화재. 2010년 1월에 폐지됐다.
        "003545",  # 대신증권우. 명단 회사의 우선주
        "071057",  # 한국금융지주2우B. 명단 회사의 신형 우선주
    ],
)
def test_financial_ban_covers_delisted_insurer_and_preferred_shares(ticker: str) -> None:
    scores = {f"{ticker}:1": 0.5, **_ladder()}

    frame = _compile(_spec(), FINANCIAL_SESSIONS, scores).frames[0]

    assert _shorts(frame) == pytest.approx({"900001:1": -0.5, "900002:1": -0.5})


def test_buffer_does_not_keep_a_held_financial_short_when_the_short_pool_is_small() -> None:
    day, execution = FINANCIAL_SESSIONS
    rows = (
        replace(_observation(day, KB_FINANCIAL, 1.0), previous_weight=-1.0),
        _observation(day, "900001:1", 2.0),
    )

    frame = _compile_rows(_spec(count=1, buffer=3), (day, execution), rows).frames[0]

    assert KB_FINANCIAL not in _shorts(frame)


def test_ban_reason_is_limited_to_would_be_and_held_shorts() -> None:
    day = LAST_OPEN
    rows = tuple(
        # 900005 는 순위로는 숏이 아니지만 이미 숏으로 들고 있다.
        replace(_observation(day, name, score), previous_weight=-0.5 if name == "900005:1" else 0.0)
        for name, score in _ladder().items()
    )

    frame = _compile_rows(_spec(gross=1.5, net=0.5), (day, FIRST_BANNED), rows).frames[0]

    assert _banned_ids(frame) == {"900001:1", "900002:1", "900005:1"}
    decisions = {item.security_id: item for item in frame.candidates}
    # 순위 밖이라 빠진 것이 아니다.
    assert decisions["900001:1"].exclusion_reasons == (ExclusionReason.SHORT_SALE_BANNED,)
    assert decisions["900001:1"].side is None
    assert decisions["900003:1"].exclusion_reasons == (ExclusionReason.OUTSIDE_SELECTION,)
    assert decisions["900008:1"].side is CandidateSide.LONG


def test_warning_counts_banned_rebalances_and_all_cash_ones() -> None:
    (warning,) = _compile(_spec(), ACROSS_BAN_START, _ladder()).warnings
    (net_long,) = _compile(_spec(gross=1.5, net=0.5), ACROSS_BAN_START, _ladder()).warnings

    assert warning.code is PortfolioWarningCode.SHORT_SALE_BANNED
    assert "2/3회" in warning.message
    assert "2회는 전부 현금" in warning.message
    assert "전부 현금" not in net_long.message


@pytest.mark.parametrize(
    ("spec", "sessions"),
    [
        (_spec(), (date(2020, 3, 12), LAST_OPEN)),
        (_spec(side=PortfolioSide.LONG_ONLY, gross=1.0, net=1.0), ACROSS_BAN_START),
    ],
)
def test_no_warning_without_a_ban_or_without_a_short_side(
    spec: StrategySpec, sessions: tuple[date, ...]
) -> None:
    assert _compile(spec, sessions, _ladder()).warnings == ()


def test_scheduled_tape_applies_the_ban_and_reports_it_once() -> None:
    spec = _spec(gross=1.5, net=0.5, buffer=2)
    sessions = ACROSS_BAN_START
    environment = RunEnvironment(
        start=sessions[0], end=sessions[-1], universe_id="krx.common-stock"
    )
    candidate = ScheduledCandidate(
        spec=spec,
        parameter_values=(),
        source="source",
        factor_plans=(
            (
                "alpha",
                compile_factor_plan(
                    spec.factors[0].graph,
                    registry_version="fixture",
                    missing=environment.missing,
                    parameter_ids=(),
                ),
            ),
        ),
        data_snapshot_id="snapshot",
        observations=tuple(
            _observation(day, name, score) for day in sessions for name, score in _ladder().items()
        ),
    )
    schedule = SelectionSchedule(
        selections=(
            WindowSelection(
                window_index=0,
                window=WalkForwardWindow(
                    date(2020, 1, 2), date(2020, 3, 11), sessions[0], sessions[-1]
                ),
                candidate_id=candidate.candidate_id,
                known_as_of=date(2020, 3, 11),
            ),
        ),
        sessions=sessions,
    )

    scheduled = compile_scheduled_target_tape(
        schedule=schedule, candidates=(candidate,), environment=environment
    )
    ordinary = _compile(spec, sessions, _ladder())

    assert scheduled.frames == ordinary.frames
    assert scheduled.warnings == ordinary.warnings
    assert [item.code for item in scheduled.warnings] == [PortfolioWarningCode.SHORT_SALE_BANNED]


def _random_rows(sessions: tuple[date, ...]) -> tuple[PortfolioObservation, ...]:
    rng = random.Random(20201222)
    names = (KB_FINANCIAL, *(f"9100{index:02d}:1" for index in range(24)))
    return tuple(
        replace(
            _observation(day, name, rng.uniform(-3, 3)),
            sector_id=f"sector-{index % 4}",
            previous_weight=rng.choice((-0.04, 0.0, 0.04)) if day == sessions[0] else 0.0,
        )
        for day in sessions
        for index, name in enumerate(names)
    )


def _weekdays(start: date, count: int) -> tuple[date, ...]:
    days = (start + timedelta(days=offset) for offset in range(count * 2))
    return tuple(day for day in days if day.weekday() < 5)[:count]


# 해시는 금지 규칙이 없던 e520d3e3a 의 컴파일러로 계산했다.
UNCHANGED_TAPES = {
    "허용-동일비중": (
        _spec(count=5),
        date(2015, 6, 1),
        "402f7251b063c25ae0062a16c91e630ef02f9f6a911bd30f34a538ca0a04000f",
    ),
    "허용-완충-순위": (
        _spec(count=5, buffer=3, weighting=WeightingMethod.RANK, minimum_trade=0.03),
        date(2025, 4, 1),
        "27eadd9bdfcfdb737b949774cdef001cc9af7417e4d80ea0bcca6b9c2f9a9783",
    ),
    "허용-점수-비율-섹터": (
        _spec(
            gross=1.5,
            net=0.5,
            weighting=WeightingMethod.FACTOR_SCORE,
            selection=SelectionMethod.PERCENTILE,
            max_sector=0.4,
        ),
        date(2014, 1, 2),
        "6843c686de2cf94d9ebeee89bb84ec3142257236f2089fcbcc021bd30192811a",
    ),
    "롱전용-전부금지": (
        _spec(side=PortfolioSide.LONG_ONLY, gross=1.0, net=1.0, count=5, buffer=2),
        date(2020, 3, 9),
        "bec3f8dfb18777b6bc21817021fe0cbcf54df3c01b8a6bd6365ead9571993244",
    ),
    "롱전용-금융주금지": (
        _spec(side=PortfolioSide.LONG_ONLY, gross=1.0, net=1.0, count=5),
        date(2012, 5, 2),
        "10d952dd6a699b114ba8518693400bb802575d8a93d896ef34254ab417ecc3ad",
    ),
}


@pytest.mark.parametrize("name", UNCHANGED_TAPES)
def test_allowed_periods_and_long_only_keep_the_previous_tape_hash(name: str) -> None:
    spec, start, expected = UNCHANGED_TAPES[name]
    sessions = _weekdays(start, 12)

    assert _compile_rows(spec, sessions, _random_rows(sessions)).tape_hash == expected


@pytest.mark.parametrize(
    ("first_day", "previous_rule", "rule"),
    [
        (date(2008, 10, 1), ShortSaleRule.ALLOWED, ShortSaleRule.ALL_BANNED),
        (date(2009, 6, 1), ShortSaleRule.ALL_BANNED, ShortSaleRule.FINANCIALS_BANNED),
        (date(2011, 8, 10), ShortSaleRule.FINANCIALS_BANNED, ShortSaleRule.ALL_BANNED),
        (date(2011, 11, 10), ShortSaleRule.ALL_BANNED, ShortSaleRule.FINANCIALS_BANNED),
        (date(2013, 11, 14), ShortSaleRule.FINANCIALS_BANNED, ShortSaleRule.ALLOWED),
        (date(2020, 3, 16), ShortSaleRule.ALLOWED, ShortSaleRule.ALL_BANNED),
        (date(2021, 5, 3), ShortSaleRule.ALL_BANNED, ShortSaleRule.INDEX_MEMBERS_ONLY),
        (date(2023, 11, 6), ShortSaleRule.INDEX_MEMBERS_ONLY, ShortSaleRule.ALL_BANNED),
        (date(2025, 3, 31), ShortSaleRule.ALL_BANNED, ShortSaleRule.ALLOWED),
    ],
)
def test_rule_changes_exactly_on_the_official_first_day(
    first_day: date, previous_rule: ShortSaleRule, rule: ShortSaleRule
) -> None:
    assert short_sale_rule(first_day - timedelta(days=1)) is previous_rule
    assert short_sale_rule(first_day) is rule


def test_periods_cover_every_day_in_order_and_each_row_changes_the_rule() -> None:
    starts = [start for start, _ in KRX_SHORT_SALE_PERIODS]
    rules = [rule for _, rule in KRX_SHORT_SALE_PERIODS]

    assert starts[0] == date.min
    assert starts == sorted(set(starts))
    assert all(before is not after for before, after in zip(rules, rules[1:], strict=False))
