"""보충 주문안(S07, 2026-12-07 사용자 결정)을 주문안 서비스와 실행기에 함께 돌린다. 키움은 대역이다.

앞 주문안의 매수가 주문 직전에 막혀 빈 자리를, 같은 신호(지난 토요일 순위)의 다음 종목으로 채운다.
"""

from __future__ import annotations

from datetime import date, datetime

from strategy_workbench.application.weekly_rebalance.facade.rebalance import (
    AccountState,
    Approval,
    Phase,
    PrepareStatus,
    SignalBasis,
    SignalRead,
    SignalReadStatus,
    Waits,
    WeeklyExecutionService,
    WeeklyRebalanceService,
)
from strategy_workbench.domain.rebalance.facade.rebalance import RebalanceAction, RebalancePolicy
from strategy_workbench.domain.risk.facade.risk import SecurityFlag, SignalFacts, TradeStatus
from tests.application.test_weekly_execution import KST, Gateway, Market
from tests.application.test_weekly_rebalance import Account, Log, Plans, Risk, snapshot

SYMBOLS = ("00000A", "00000B", "00000C", "00000D", "00000E")
DAY = date(2026, 10, 23)
SATURDAY = datetime(2026, 10, 24, 10, 0, tzinfo=KST)
OPEN = datetime(2026, 10, 26, 9, 5, tzinfo=KST)
NOON = datetime(2026, 10, 26, 11, 45, tzinfo=KST)
WARNING = TradeStatus("00000B", frozenset({SecurityFlag.INVESTMENT_WARNING}), 13_000, 7_000)


class Signals:
    def read(self, signal_date: date, basis: SignalBasis) -> SignalRead:
        ranks = {"00000A": 1, "00000B": 2, "00000C": 3, "00000D": 4, "00000E": 7}
        facts = dict.fromkeys(SYMBOLS, SignalFacts(10_000_000_000, admin=False, halted=False))
        values = snapshot(ranks=ranks, closes_krw=dict.fromkeys(SYMBOLS, 10_000), facts=facts)
        return SignalRead(SignalReadStatus.OK, values)


class Rig:
    def __init__(self, holdings: dict[str, int]) -> None:
        self.plans, self.risk, self.log = Plans(), Risk(), Log()
        self.gateway, self.market = Gateway(holdings=dict(holdings)), Market()
        self.now = OPEN
        self.executor = WeeklyExecutionService(
            self.plans,
            self.gateway,
            self.market,
            self.log,
            risk=self.risk,
            now=lambda: self.now,
            sleep=lambda _: None,
            waits=Waits(0, 8, 0, 0, 3),
        )

    def planning(self, now: datetime) -> WeeklyRebalanceService:
        held = {symbol: shares for symbol, shares in self.gateway.holdings.items() if shares}
        return WeeklyRebalanceService(
            Signals(),
            Account(AccountState(self.gateway.cash, held, None)),
            self.plans,
            risk=self.risk,
            log=self.log,
            now=lambda: now,
            policy=RebalancePolicy(slots=3, keep_rank=5),
        )

    def run(self, plan_id: str, at: datetime) -> list[tuple[str, str, int]]:
        self.plans.save_approval(plan_id, Approval(at, "동민"))
        self.now = at
        before = len(self.gateway.submitted)
        self.executor.execute(plan_id, Phase.OPEN, send=True)
        return [(o.symbol, o.side, o.quantity) for o in self.gateway.submitted[before:]]


def test_refill_buys_the_empty_slot_and_never_sells_a_partly_filled_buy() -> None:
    rig = Rig({"00000D": 100, "00000E": 100})
    base = rig.planning(SATURDAY).prepare(DAY).record
    assert base is not None
    rig.market.statuses["00000B"] = WARNING  # 2위 매수는 주문 직전 투자경고로 막힌다
    rig.run(base.plan_id, OPEN)
    # 1위는 130주 중 110주만 체결되고 20주는 장 마감까지 걸려 있다
    rig.gateway.fill(f"{base.plan_id}-00000A-buy", 110, 10_020)
    refill = rig.planning(NOON).prepare(DAY, refill=True)
    assert refill.status is PrepareStatus.OK and refill.record is not None
    lines = {line.symbol: line.action for line in refill.record.plan.lines}
    assert lines["00000B"] is RebalanceAction.SKIP  # 앞 주문안에서 막힌 매수는 다시 고르지 않는다
    assert lines["00000C"] is RebalanceAction.BUY
    # 1위의 그대로 둔 목표(110주)와 살아 있는 매수 20주를 견줘 팔지 않는다 — 새 매수 줄만 산다
    assert rig.run(refill.record.plan_id, NOON) == [("00000C", "buy", 130)]


def test_refill_runs_after_a_plan_whose_only_buy_was_blocked_before_sending() -> None:
    # 보낸 주문이 없어도 장 시작 주문을 돌렸으면 냈다고 본다 — 그 빈 자리를 채우는 것이 보충이다
    rig = Rig({"00000A": 130, "00000D": 130})
    base = rig.planning(SATURDAY).prepare(DAY).record
    assert base is not None
    trades = {line.symbol: line.action for line in base.plan.lines if line.delta_shares}
    assert trades == {"00000B": RebalanceAction.BUY}
    rig.market.statuses["00000B"] = WARNING
    assert rig.run(base.plan_id, OPEN) == []
    refill = rig.planning(NOON).prepare(DAY, refill=True)
    assert refill.status is PrepareStatus.OK and refill.record is not None
    assert refill.record.plan_id == f"{base.plan_id}.r1"
    sent = rig.run(refill.record.plan_id, NOON)
    assert [(symbol, side) for symbol, side, _ in sent] == [("00000C", "buy")]


def test_a_plan_run_only_by_chase_counts_as_run_and_a_halted_open_does_not() -> None:
    rig = Rig({"00000D": 100, "00000E": 100})
    base = rig.planning(SATURDAY).prepare(DAY).record
    assert base is not None
    # 장 시작 주문이 대사 불일치로 멈췄다 — 주문 판정이 없으니 아직 낸 것이 아니다
    rig.gateway.matched = False
    rig.run(base.plan_id, OPEN)
    unsent = rig.planning(NOON).prepare(DAY, refill=True)
    assert unsent.status is PrepareStatus.INVALID_INPUT
    assert "run the plan before refilling" in unsent.detail
    # 대사가 돌아온 뒤 예약 추적만으로 냈다 — 이제 보충할 수 있다
    rig.gateway.matched = True
    rig.market.statuses["00000B"] = WARNING
    rig.now = NOON
    rig.executor.execute(base.plan_id, Phase.CHASE, send=True)
    refill = rig.planning(NOON).prepare(DAY, refill=True)
    assert refill.status is PrepareStatus.OK and refill.record is not None
