"""N-108: 원장의 폐지 기록이 실행 어댑터를 지나 계좌·경고·보유 화면에 닿는 경로."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal

import pytest

from strategy_workbench.application.backtest_run.facade.ports import (
    CorporateActionRecord,
    DelistingRecord,
    MarketBarRecord,
    UniverseMembershipRecord,
)
from strategy_workbench.domain.backtest.facade.holdings import (
    HoldingChange,
    project_security_trades,
    project_session_holdings,
)
from strategy_workbench.domain.backtest.facade.runs import (
    BacktestRunResult,
    DataWarning,
    ExecutionCore,
)
from strategy_workbench.domain.experiment.facade.statistics import execution_costs
from tests.s04_account_fixture import (
    CORES,
    SyntheticAccountScenario,
    account_bar,
    account_observations,
    run_account_scenario,
)

A, B = "synthetic-a", "synthetic-b"


def _sessions(count: int) -> tuple[date, ...]:
    return tuple(date(2020, 1, 1) + timedelta(days=index) for index in range(count))


def _run(
    core: ExecutionCore,
    *,
    sessions: tuple[date, ...],
    a_bars: Sequence[int],
    listed_until: int,
    delisted: bool,
    fee_bps: float = 0.0,
    corporate_actions: tuple[CorporateActionRecord, ...] = (),
    volume: int = 10_000,
) -> BacktestRunResult:
    """A 만 사는 계좌. `a_bars` 는 A 의 bar 가 있는 세션 번호, `listed_until` 은 상장 마지막 날."""
    bars: list[MarketBarRecord] = []
    for index, session in enumerate(sessions):
        if index in a_bars:
            bars.append(account_bar(session, A, 100, 100, volume))
        bars.append(account_bar(session, B, 100, 100))
    return run_account_scenario(
        SyntheticAccountScenario(
            sessions=sessions,
            bars=tuple(bars),
            observations=account_observations(sessions, (((A, 1.0),),) * len(sessions)),
            memberships=(
                UniverseMembershipRecord(A, sessions[0], sessions[listed_until]),
                UniverseMembershipRecord(B, sessions[0], sessions[-1]),
            ),
            corporate_actions=corporate_actions,
            delistings=(DelistingRecord(A, sessions[listed_until]),) if delisted else (),
            fee_bps=fee_bps,
        ),
        core,
    ).result


def _settled(result: BacktestRunResult) -> list[tuple[date, str, float]]:
    return [
        (fill.session, fill.quantity, fill.price)
        for fill in result.artifacts.fills
        if fill.delisting
    ]


def _warning(result: BacktestRunResult, code: str) -> DataWarning | None:
    return next((item for item in result.manifest.warnings if item.code == code), None)


@pytest.mark.parametrize("core", CORES)
def test_a_halt_before_the_delisting_settles_only_after_the_last_listed_day(
    core: ExecutionCore,
) -> None:
    sessions = _sessions(9)
    result = _run(core, sessions=sessions, a_bars=range(4), listed_until=6, delisted=True)

    assert _settled(result) == [(sessions[7], "10", 100.0)]
    # 정지 중에는 마지막 종가로 평가한 채 들고 있다.
    held = [item.session for item in result.artifacts.positions if item.security_id == A]
    assert held == list(sessions[2:7])


@pytest.mark.parametrize("core", CORES)
@pytest.mark.parametrize("delisted", [False, True], ids=["coverage-gap", "ends-with-the-window"])
def test_a_coverage_gap_and_a_delisting_on_the_last_day_are_not_settled(
    core: ExecutionCore, delisted: bool
) -> None:
    sessions = _sessions(7)
    listed_until = 6 if delisted else 4
    result = _run(
        core, sessions=sessions, a_bars=range(4), listed_until=listed_until, delisted=delisted
    )

    assert _settled(result) == []
    assert result.artifacts.positions[-1].session == sessions[-1]
    warning = _warning(result, "positions.unpriced_at_end")
    assert warning is not None
    assert "positions=1" in warning.message and "weight=1.0000" in warning.message
    assert A in warning.message


@pytest.mark.parametrize("core", CORES)
def test_a_halt_that_resumes_is_not_a_settlement(core: ExecutionCore) -> None:
    sessions = _sessions(8)
    result = _run(core, sessions=sessions, a_bars=(0, 1, 2, 6, 7), listed_until=7, delisted=False)

    assert _settled(result) == []
    assert _warning(result, "positions.unpriced_at_end") is None
    assert _warning(result, "delisting.settled") is None


@pytest.mark.parametrize("core", CORES)
@pytest.mark.parametrize(("halted", "price"), [(250, 100.0), (251, 0.0)])
def test_only_a_halt_longer_than_250_sessions_is_worth_nothing(
    core: ExecutionCore, halted: int, price: float
) -> None:
    """마지막 거래일은 3번 세션이고, 상장 마지막 날까지 `halted` 거래일이 지났다."""
    sessions = _sessions(3 + halted + 3)
    result = _run(
        core,
        sessions=sessions,
        a_bars=range(4),
        listed_until=3 + halted,
        delisted=True,
        fee_bps=100.0,
    )

    quantity = _settled(result)[0][1]
    assert _settled(result) == [(sessions[4 + halted], quantity, price)]
    warning = _warning(result, "delisting.settled")
    worthless = _warning(result, "delisting.settled_at_zero")
    assert warning is not None and "securities=1" in warning.message
    if price:
        assert worthless is None
        assert "amount=900" in warning.message
        return
    assert "amount=0" in warning.message
    assert worthless is not None
    assert f"{A}(halted_sessions=251)" in worthless.message
    last = result.artifacts.fills[-1]
    assert (last.fee, last.sell_tax, last.slippage_per_share) == (0.0, 0.0, 0.0)
    assert result.artifacts.trades[-1].exit_price == 0.0


@pytest.mark.parametrize("core", CORES)
def test_holdings_name_the_settlement_instead_of_an_ordinary_sale(core: ExecutionCore) -> None:
    sessions = _sessions(7)
    result = _run(core, sessions=sessions, a_bars=range(4), listed_until=3, delisted=True)

    report = project_session_holdings(result, sessions[4], {})
    assert report.holdings is not None
    assert [
        (item.security.security_id, item.change, item.settled_amount)
        for item in report.holdings.closed
    ] == [(A, HoldingChange.DELISTED, 1_000.0)]
    trades = project_security_trades(result, A, {})
    assert [item.change for item in trades.sessions] == [
        HoldingChange.OPENED,
        HoldingChange.DELISTED,
    ]


@pytest.mark.parametrize("core", CORES)
def test_settlement_is_outside_the_execution_capacity_measures(core: ExecutionCore) -> None:
    """정산은 시장에 낸 주문이 아니라 참여율·미체결 비율에 들지 않는다(거래량 한도도 없다)."""
    sessions = _sessions(7)
    # 세션 거래량 100주의 10%인 10주까지만 산다. 정산 10주에는 한도를 재지 않는다.
    result = _run(
        core, sessions=sessions, a_bars=range(4), listed_until=3, delisted=True, volume=100
    )

    bought = sum(Decimal(fill.quantity) for fill in result.artifacts.fills if not fill.delisting)
    costs = execution_costs(result.artifacts)
    ordered = sum(Decimal(order.quantity) for order in result.artifacts.orders)
    assert _settled(result) == [(sessions[4], str(bought), 100.0)]
    assert costs.participation_rate == pytest.approx(0.1)
    assert costs.session_unfilled_ratio == pytest.approx(float(1 - bought / ordered))
