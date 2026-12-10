"""주간 리밸런싱 실행기(S07). 남긴 주문안을 키움 모의계좌에 낸다.

주문은 실행일 오전에 모두 낸다. 미루지 않고 시장가로 호가를 긁지도 않는다(2026-10-21 사용자 결정).

- 주문안이 있어야 하고, 매주 승인이 있어야 한다(10-21 사용자 결정). 신호일 뒤 며칠 안에만 낸다.
- 여는 단계(09:05): 매도를 먼저 내고 체결을 잠깐 기다린 뒤, 그때 현금으로 살 수 있는 만큼 매수한다.
- 추적 단계(09:15~11:30, 10분마다): 살아 있는 잔량을 취소하고, 취소가 확정되면 남은 목표를 그때
  호가로 다시 낸다. 마지막 추적에서 낸 주문은 장 마감까지 걸어 둔다.
- 가격은 매수 매도 2호가, 매도 매수 2호가 지정가다. 호가 사이가 넓어도 미루지 않는다. 호가가 아예
  없는(거래정지 등) 종목만 그 회차를 건너뛰고 기록한다.
- 한 종목·방향에는 주문을 하나만 둔다. 의도 ID는 `<주문안>-<종목>-<방향>`, 다시 낸 주문은
  `-c<회차>`이고, 살아 있는 주문을 목표에서 빼고 내므로 다시 돌려도 같은 수량을 두 번 내지 않는다.
- 승인에서 이번 주 매매에서 뺀 종목(`no_trade`)은 사지도 팔지도 않는다. 팔려던 보유 종목을 빼면 그
  종목이 자리를 차지하므로 순위가 낮은 새 매수도 그만큼 하지 않는다(`week_targets`).
- 살 수량은 S05가 현금을 검사하는 비용 상한(`ExecutionPolicy.buy_fee_budget_bp`)으로 정한다.
- 리스크 가드(2026-10-26): 주문안 목표가 아니라 주문안과 함께 남긴 리스크 판정의 목표로 낸다. 판정이
  없거나 읽지 못하면 아무것도 내지 않는다. 주문 하나하나는 내기 직전에 그 순간의 종목 상태(표시·
  상하한가·VI)로 한 번 더 판정해 막거나 그 회차만 보류한다. 상태를 읽지 못한 주문은 그 회차를
  건너뛴다.
- 장 마감 기록은 신호 기준가 대비 체결 차이와 미체결 기회비용, 그날 총자산을 남긴다. 주문 줄과
  거래 금액은 그날 낸 주문만 센다. 주문은 당일만 유효하므로(잔량은 장 마감에 사라진다) 그날 체결도
  그날 낸 주문에서만 생긴다. 실행일이 아닌 날은 보유·현금·총자산만 남는다. 계획 수량은 리스크
  판정 뒤 수량이다. 하루 기록을 남긴 뒤 낙폭 단계와 체결 후 점검을 리스크 기록에 남긴다.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from strategy_workbench.application.weekly_rebalance._plan_ids import is_refill
from strategy_workbench.application.weekly_rebalance._risk import close_at, current_state
from strategy_workbench.application.weekly_rebalance.ports.outgoing.market import (
    MarketError,
    MarketSource,
)
from strategy_workbench.application.weekly_rebalance.ports.outgoing.orders import (
    GatewayError,
    GatewayState,
    OrderGateway,
    OrderRequest,
    SubmitStatus,
)
from strategy_workbench.application.weekly_rebalance.ports.outgoing.plans import (
    PlanRecord,
    PlanStore,
)
from strategy_workbench.application.weekly_rebalance.ports.outgoing.records import (
    DayOrder,
    DayRecord,
    ExecutionEvent,
    ExecutionLog,
)
from strategy_workbench.application.weekly_rebalance.ports.outgoing.risk import (
    RiskDay,
    RiskStore,
    RiskUnavailableError,
    RiskVerdict,
)
from strategy_workbench.domain.rebalance.facade.rebalance import (
    ExecutionPolicy,
    RebalanceAction,
    affordable_shares,
    limit_price,
    missed_krw,
    shortfall_bp,
    week_targets,
)
from strategy_workbench.domain.risk.facade.risk import (
    OrderVerdict,
    ReviewOrder,
    RiskLimits,
    check_order,
    review_day,
)

# 주문 한 줄을 판정하고 남기는 사건 종류(`_order`). 이 가운데 하나라도 있으면 그 주문안을 실제로
# 돌린 것이다 — 정지·오류·기준 잔고·이번 주 뺀 종목 기록은 주문 판정이 아니다
ORDER_DECISIONS = frozenset(
    {"submit", "waiting", "skipped", "limit", "no_quote", "no_status", "risk_blocked", "risk_hold"}
)


class Phase(StrEnum):
    OPEN = "open"
    CHASE = "chase"


class ExecuteStatus(StrEnum):
    OK = "ok"
    PREVIEW = "preview"
    NOT_FOUND = "not_found"
    NOT_APPROVED = "not_approved"
    STALE = "stale"
    HALTED = "halted"
    UNAVAILABLE = "unavailable"
    RISK_UNAVAILABLE = "risk_unavailable"  # 리스크 판정이 없거나 한도를 읽지 못했다


@dataclass(frozen=True)
class OrderLine:
    symbol: str
    side: str
    quantity: int
    limit_price_krw: int
    intent_id: str
    outcome: str
    detail: str = ""


@dataclass(frozen=True)
class ExecuteResult:
    status: ExecuteStatus
    lines: tuple[OrderLine, ...] = ()
    detail: str = ""


class CloseStatus(StrEnum):
    OK = "ok"
    NOT_FOUND = "not_found"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class CloseResult:
    """`risk`는 낙폭 단계와 체결 후 점검이다. 리스크 기록을 남기지 못하면 None이고 사유는
    `risk_detail`에 있다(하루 기록은 그래도 남는다)."""

    status: CloseStatus
    record: DayRecord | None = None
    detail: str = ""
    risk: RiskDay | None = None
    risk_detail: str = ""


@dataclass(frozen=True)
class Waits:
    """실제 시간 간격. 테스트는 모두 0으로 둔다."""

    retry_seconds: float = 15.0
    retry_attempts: int = 8
    poll_seconds: float = 20.0
    sell_wait_seconds: float = 120.0
    cancel_polls: int = 12


class WeeklyExecutionService:
    def __init__(
        self,
        plans: PlanStore,
        gateway: OrderGateway,
        market: MarketSource,
        log: ExecutionLog,
        *,
        risk: RiskStore,
        now: Callable[[], datetime],
        sleep: Callable[[float], None],
        policy: ExecutionPolicy | None = None,
        require_approval: bool = True,
        # 신호일 뒤 며칠까지 낼 수 있나(달력 일수). 예약 스크립트는 직전 거래일 주문안만 내므로
        # 이 값은 옛 주문안을 손으로 내는 실수를 막는 상한이다. 설·추석 연휴(다음 거래일이
        # 8일 뒤)를 넘긴다.
        max_stale_days: int = 9,
        waits: Waits | None = None,
    ) -> None:
        self._plans = plans
        self._gateway = gateway
        self._market = market
        self._log = log
        self._risk = risk
        self._now = now
        self._sleep = sleep
        self._policy = policy or ExecutionPolicy()
        self._require_approval = require_approval
        self._max_stale_days = max_stale_days
        self._waits = waits or Waits()
        self._previewing = False

    # --- 주문 ---------------------------------------------------------------------------------

    def execute(self, plan_id: str, phase: Phase, *, send: bool) -> ExecuteResult:
        self._previewing = not send
        try:
            return self._execute(plan_id, phase, send=send)
        finally:
            self._previewing = False

    def _execute(self, plan_id: str, phase: Phase, *, send: bool) -> ExecuteResult:
        record = self._plans.load(plan_id)
        if record is None:
            return ExecuteResult(ExecuteStatus.NOT_FOUND, detail=f"no plan — plan_id={plan_id}")
        approval = self._plans.approval(plan_id)
        if self._require_approval and approval is None:
            return ExecuteResult(ExecuteStatus.NOT_APPROVED, detail=f"plan_id={plan_id}")
        excluded = frozenset(approval.no_trade if approval is not None else ())
        age = (self._now().date() - date.fromisoformat(record.signal.signal_date)).days
        if not 0 < age <= self._max_stale_days:
            return ExecuteResult(
                ExecuteStatus.STALE,
                detail=f"plan is not for this week — plan_id={plan_id} age_days={age} "
                f"max={self._max_stale_days}",
            )
        try:
            verdict = self._risk.verdict(plan_id)
            limits = self._risk.limits()
        except RiskUnavailableError as error:
            return ExecuteResult(ExecuteStatus.RISK_UNAVAILABLE, detail=str(error))
        if verdict is None or verdict.plan_created_at != record.created_at:
            return ExecuteResult(ExecuteStatus.RISK_UNAVAILABLE, detail=_unbound(record, verdict))
        try:
            if send and not self._gateway.initialized():
                self._gateway.initialize()
                self._event(plan_id, phase, "initialized", detail="기준 잔고를 잡았다")
            state = self._gateway.state()
            if not state.matched:
                self._event(plan_id, phase, "halted", detail=state.detail)
                return ExecuteResult(ExecuteStatus.HALTED, detail=state.detail)
            lines: list[OrderLine] = []
            if phase is Phase.OPEN and excluded:
                dropped = week_targets(record.plan, excluded).dropped_buys
                self._event(
                    plan_id,
                    phase,
                    "no_trade",
                    detail=f"이번 주 매매에서 뺌 {sorted(excluded)} · "
                    f"함께 뺀 새 매수 {list(dropped)}",
                )
            if phase is Phase.CHASE:
                lines += self._cancel_open(record, state, send=send)
                state = self._gateway.state()
            lines += self._place(record, verdict, limits, phase, state, excluded, send=send)
        except GatewayError as error:
            self._event(plan_id, phase, "error", detail=str(error))
            return ExecuteResult(ExecuteStatus.UNAVAILABLE, tuple(), str(error))
        return ExecuteResult(ExecuteStatus.OK if send else ExecuteStatus.PREVIEW, tuple(lines))

    def _cancel_open(
        self, record: PlanRecord, state: GatewayState, *, send: bool
    ) -> list[OrderLine]:
        lines: list[OrderLine] = []
        prefix = f"{record.plan_id}-"
        for order in state.orders:
            if not order.intent_id.startswith(prefix) or order.open_quantity <= 0:
                continue
            if order.state in ("unknown", "ready"):
                # 결과를 모르는 주문은 S05가 취소하지 않는다. 남겨 두면 다시 내는 것도 막는다.
                continue
            line = OrderLine(
                order.symbol,
                order.side,
                order.open_quantity,
                order.limit_price_krw,
                order.intent_id,
                "cancel",
            )
            if not send:
                lines.append(line)
                continue
            outcome = self._gateway.cancel(order.intent_id)
            # 접수된 취소는 S05가 조회로 확정한 것이다. 결과를 모를 때만 조회로 기다린다.
            confirmed = outcome.status is SubmitStatus.SENT or self._await_terminal(order.intent_id)
            self._event(
                record.plan_id,
                Phase.CHASE,
                "cancel",
                symbol=order.symbol,
                intent_id=order.intent_id,
                side=order.side,
                quantity=order.open_quantity,
                status=outcome.status.value,
                detail=f"{outcome.detail} confirmed={confirmed}",
            )
            lines.append(
                OrderLine(
                    line.symbol,
                    line.side,
                    line.quantity,
                    line.limit_price_krw,
                    line.intent_id,
                    "cancelled" if confirmed else "cancel_unconfirmed",
                    outcome.detail,
                )
            )
        return lines

    def _await_terminal(self, intent_id: str) -> bool:
        for _ in range(self._waits.cancel_polls):
            state = self._gateway.state()
            order = next((o for o in state.orders if o.intent_id == intent_id), None)
            if order is not None and order.terminal:
                return True
            self._sleep(self._waits.poll_seconds)
        return False

    def _place(
        self,
        record: PlanRecord,
        verdict: RiskVerdict,
        limits: RiskLimits,
        phase: Phase,
        state: GatewayState,
        excluded: frozenset[str],
        *,
        send: bool,
    ) -> list[OrderLine]:
        existing = {order.intent_id for order in state.orders}
        # 다시 낼 주문이 남은 종목만 낸다. 취소가 확정되지 않은 주문이 살아 있으면 건드리지 않는다.
        blocked = {
            (order.symbol, order.side)
            for order in state.orders
            if order.intent_id.startswith(f"{record.plan_id}-") and not order.terminal
        }
        deltas = _deltas(record, verdict, state, excluded)
        ranks = {line.symbol: line.rank or 0 for line in record.plan.lines}
        budget = [
            self._policy.max_orders_per_day
            - sum(order.intent_id.startswith(f"{record.plan_id}-") for order in state.orders)
        ]
        lines: list[OrderLine] = []
        sells = [(symbol, -delta) for symbol, delta in deltas.items() if delta < 0]
        for symbol, quantity in sorted(sells):
            quantity = min(quantity, state.holdings.get(symbol, 0))
            lines.append(
                self._order(
                    record, limits, phase, symbol, "sell", quantity, existing, blocked, budget, send
                )
            )
        if send and any(line.outcome == SubmitStatus.SENT.value for line in lines):
            self._await_sells(record.plan_id)
        state = self._gateway.state() if send else state
        # 목표 금액이 남긴 현금 비율을 실행에서도 지킨다. 남긴 종목이 밴드 안에서 목표를 넘으면
        # 마지막 매수가 남은 현금을 다 쓴다(2026-11-02 매매 뒤 7,788원).
        floor = record.plan.cash_floor_krw
        available = state.cash_krw - state.reserved_cash_krw - floor
        if not send:
            # 미리보기에서는 매도 대금이 아직 들어오지 않았다. 지정가 대금에서 비용 상한을
            # 뺀 값을 더해 본다.
            available += sum(
                line.quantity * line.limit_price_krw
                - self._policy.fee_budget("sell", line.quantity, line.limit_price_krw)
                for line in lines
                if line.outcome == "preview"
            )
        buys = [(symbol, delta) for symbol, delta in deltas.items() if delta > 0]
        for symbol, quantity in sorted(buys, key=lambda item: (ranks.get(item[0], 0), item[0])):
            line = self._order(
                record,
                limits,
                phase,
                symbol,
                "buy",
                quantity,
                existing,
                blocked,
                budget,
                send,
                available=available,
                cash_floor=floor,
            )
            if line.outcome in (SubmitStatus.SENT.value, "preview"):
                fee = self._policy.fee_budget("buy", line.quantity, line.limit_price_krw)
                available -= line.quantity * line.limit_price_krw + fee
            lines.append(line)
        return lines

    def _order(
        self,
        record: PlanRecord,
        limits: RiskLimits,
        phase: Phase,
        symbol: str,
        side: str,
        quantity: int,
        existing: set[str],
        blocked: set[tuple[str, str]],
        budget: list[int],
        send: bool,
        *,
        available: int | None = None,
        cash_floor: int = 0,
    ) -> OrderLine:
        base = f"{record.plan_id}-{symbol}-{side}"
        sent_before = sum(item == base or item.startswith(f"{base}-c") for item in existing)
        intent_id = base if sent_before == 0 else f"{base}-c{sent_before}"
        reference = next(
            (line.reference_price_krw or 0 for line in record.plan.lines if line.symbol == symbol),
            0,
        )

        def skipped(outcome: str, detail: str, limit: int = 0) -> OrderLine:
            self._event(
                record.plan_id,
                phase,
                outcome,
                symbol=symbol,
                intent_id=intent_id,
                side=side,
                quantity=quantity,
                limit_price_krw=limit,
                reference_price_krw=reference,
                detail=detail,
            )
            return OrderLine(symbol, side, quantity, limit, intent_id, outcome, detail)

        if (symbol, side) in blocked:
            return skipped("waiting", "앞 주문의 취소가 아직 확정되지 않았다")
        if quantity <= 0:
            return skipped("skipped", "팔 보유 수량이 없다")
        if budget[0] <= 0:
            return skipped("limit", f"주문 수 상한 {self._policy.max_orders_per_day}건")
        try:
            quote = self._market.quote(symbol)
        except MarketError as error:
            return skipped("no_quote", f"호가를 읽지 못했다 — {error}")
        limit = limit_price(side, quote, self._policy.limit_level)
        if limit is None:
            return skipped("no_quote", "호가가 없다(거래정지·VI 가능) — 다음 회차에 다시 본다")
        try:
            status = self._market.trade_status(symbol)
        except MarketError as error:
            return skipped("no_status", f"종목 상태를 읽지 못했다 — {error}", limit)
        check = check_order(side, limit, status, self._now().time(), limits)
        if check.verdict is OrderVerdict.BLOCK:
            return skipped("risk_blocked", check.message, limit)
        if check.verdict is OrderVerdict.HOLD:
            return skipped("risk_hold", f"{check.message} — 다음 회차에 다시 본다", limit)
        if available is not None:
            affordable = affordable_shares(available, limit, self._policy.buy_fee_budget_bp)
            quantity = min(quantity, affordable)
            if quantity <= 0:
                return skipped(
                    "skipped",
                    f"살 현금이 없다 — 현금 하한 {cash_floor:,}원을 뺀 available={available}",
                    limit,
                )
        request = OrderRequest(
            intent_id,
            symbol,
            side,
            quantity,
            limit,
            self._policy.fee_budget(side, quantity, limit),
        )
        budget[0] -= 1
        if not send:
            return OrderLine(symbol, side, quantity, limit, intent_id, "preview")
        outcome = self._gateway.submit(request)
        for _ in range(self._waits.retry_attempts):
            if outcome.status is not SubmitStatus.RETRY:
                break
            self._sleep(self._waits.retry_seconds)
            outcome = self._gateway.submit(request)
        self._event(
            record.plan_id,
            phase,
            "submit",
            symbol=symbol,
            intent_id=intent_id,
            side=side,
            quantity=quantity,
            limit_price_krw=limit,
            reference_price_krw=reference,
            asks=quote.asks[:3],
            bids=quote.bids[:3],
            status=outcome.status.value,
            detail=" · ".join((outcome.detail, *check.notes)).strip(" ·"),
        )
        return OrderLine(
            symbol, side, quantity, limit, intent_id, outcome.status.value, outcome.detail
        )

    def _await_sells(self, plan_id: str) -> None:
        waited = 0.0
        while waited < self._waits.sell_wait_seconds:
            state = self._gateway.state()
            if all(
                order.terminal
                for order in state.orders
                if order.intent_id.startswith(f"{plan_id}-") and order.side == "sell"
            ):
                return
            self._sleep(self._waits.poll_seconds)
            waited += max(self._waits.poll_seconds, 1.0)

    # --- 장 마감 기록 ---------------------------------------------------------------------------

    def close(self, plan_id: str | None = None) -> CloseResult:
        """장 마감 뒤 대사하고 하루 기록을 남긴다. 주문안을 주지 않으면 가장 최근 것을 쓴다."""
        plan_id = plan_id or next(reversed(self._plans.plan_ids()), None)
        record = None if plan_id is None else self._plans.load(plan_id)
        if plan_id is None or record is None:
            return CloseResult(CloseStatus.NOT_FOUND, detail=f"no plan — plan_id={plan_id}")
        today = self._now().date()
        sent_today = {
            event.intent_id
            for event in self._log.events()
            if event.plan_id == plan_id and event.kind == "submit" and event.at.date() == today
        }
        # 판정을 읽지 못하면(또는 다른 주문안의 판정이면) 하루 기록은 주문안 수량으로 남기되
        # 리스크 점검은 남기지 않는다 — 가드 전 주문안처럼 보이게 하지 않는다(리뷰 P3-1)
        risk_error = ""
        try:
            verdict = self._risk.verdict(plan_id)
        except RiskUnavailableError as error:
            verdict, risk_error = None, str(error)
        if verdict is not None and verdict.plan_created_at != record.created_at:
            verdict, risk_error = None, _unbound(record, verdict)
        try:
            state = self._gateway.state()
            plan_orders = [o for o in state.orders if o.intent_id in sent_today]
            plan_deltas = _sides(
                (line.symbol, line.delta_shares) for line in record.plan.lines if plan_orders
            )
            # 리스크 판정이 있으면 그 목표가 그날의 계획이다(가드 전 주문안만 주문안 목표를 쓴다)
            day_deltas = (
                plan_deltas
                if verdict is None
                else _sides(
                    (line.symbol, line.target - line.current_shares)
                    for line in verdict.guarded.lines
                    if plan_orders
                )
            )
            symbols = sorted(
                set(state.holdings)
                | {o.symbol for o in plan_orders}
                | {symbol for symbol, _ in (*plan_deltas, *day_deltas)}
            )
            prices = {symbol: self._market.price(symbol) for symbol in symbols}
            evidence = self._gateway.evidence()
        except (GatewayError, MarketError) as error:
            return CloseResult(CloseStatus.UNAVAILABLE, detail=str(error))
        holdings = tuple(
            (symbol, shares, prices[symbol].last_price_krw)
            for symbol, shares in sorted(state.holdings.items())
        )
        approval = self._plans.approval(plan_id)
        excluded = frozenset(approval.no_trade if approval is not None else ())
        skipped = excluded | set(week_targets(record.plan, excluded).dropped_buys)
        planned = {key: quantity for key, quantity in day_deltas.items() if key[0] not in skipped}
        references = {line.symbol: line.reference_price_krw or 0 for line in record.plan.lines}
        orders: list[DayOrder] = []
        for (symbol, side), quantity in sorted(planned.items()):
            group = [o for o in plan_orders if o.symbol == symbol and o.side == side]
            filled = sum(o.filled_quantity for o in group)
            value = sum(o.filled_value_krw for o in group)
            reference, close = references[symbol], prices[symbol].last_price_krw
            orders.append(
                DayOrder(
                    ",".join(o.intent_id for o in group),
                    symbol,
                    prices[symbol].name,
                    side,
                    quantity,
                    filled,
                    value,
                    sum(o.fees_krw for o in group),
                    group[-1].state if group else "not_sent",
                    reference,
                    close,
                    shortfall_bp(side, filled, value, reference) if filled and reference else None,
                    missed_krw(side, max(quantity - filled, 0), reference, close)
                    if reference and close
                    else 0,
                )
            )
        day_record = DayRecord(
            today,
            self._now(),
            plan_id,
            state.matched,
            state.detail,
            state.cash_krw,
            holdings,
            state.cash_krw + sum(shares * price for _, shares, price in holdings),
            sum(o.filled_value_krw for o in plan_orders),
            tuple(orders),
        )
        self._log.save_raw(day_record.day, evidence)
        self._log.save_day(day_record)
        if risk_error:
            return CloseResult(CloseStatus.OK, day_record, risk_detail=risk_error)
        try:
            risk = self._risk_day(day_record, plan_id, plan_deltas, planned)
        except (RiskUnavailableError, OSError, ValueError) as error:
            return CloseResult(CloseStatus.OK, day_record, risk_detail=str(error))
        return CloseResult(CloseStatus.OK, day_record, risk=risk)

    def _risk_day(
        self,
        day_record: DayRecord,
        plan_id: str,
        plan_deltas: dict[tuple[str, str], int],
        planned: dict[tuple[str, str], int],
    ) -> RiskDay:
        """그날 낙폭 단계와 체결 후 점검을 남긴다. 주문 직전 판정이 막은 매수는 사건 기록에서
        읽는다."""
        limits = self._risk.limits()
        state = current_state(self._risk, self._log, limits).state
        today_close = close_at(day_record.day, day_record.recorded_at.tzinfo)
        before = current_state(self._risk, self._log, limits, before=today_close).state
        review = None
        if day_record.orders:
            blocked = {
                event.symbol
                for event in self._log.events()
                if event.plan_id == plan_id
                and event.kind == "risk_blocked"
                and event.side == "buy"
                and not event.preview
                and event.at.date() == day_record.day
            }
            review = review_day(
                [
                    ReviewOrder(
                        order.symbol,
                        order.side,
                        plan_deltas.get((order.symbol, order.side), 0),
                        planned.get((order.symbol, order.side), 0),
                        order.filled_quantity,
                        order.shortfall_bp,
                    )
                    for order in day_record.orders
                ],
                blocked_buys=blocked,
                holdings=day_record.holdings,
                equity_krw=day_record.equity_krw,
                limits=limits,
            )
        risk = RiskDay(
            day_record.day,
            self._now(),
            limits.version,
            limits.sha256,
            before.level,
            state,
            review,
        )
        self._risk.save_day(risk)
        return risk

    def days(self) -> tuple[DayRecord, ...]:
        return self._log.days()

    def events(self) -> tuple[ExecutionEvent, ...]:
        return self._log.events()

    def _event(
        self,
        plan_id: str,
        phase: Phase,
        kind: str,
        *,
        symbol: str = "",
        intent_id: str = "",
        side: str = "",
        quantity: int = 0,
        limit_price_krw: int = 0,
        reference_price_krw: int = 0,
        asks: tuple[int, ...] = (),
        bids: tuple[int, ...] = (),
        status: str = "",
        detail: str = "",
    ) -> None:
        self._log.append(
            ExecutionEvent(
                self._now(),
                plan_id,
                phase.value,
                kind,
                symbol,
                intent_id,
                side,
                quantity,
                limit_price_krw,
                reference_price_krw,
                asks,
                bids,
                status,
                detail,
                self._previewing,
            )
        )


def _unbound(record: PlanRecord, verdict: RiskVerdict | None) -> str:
    if verdict is None:
        return f"no risk verdict for the plan — plan_id={record.plan_id}"
    return (
        f"risk verdict belongs to another plan — plan_id={record.plan_id} "
        f"plan_created_at={record.created_at.isoformat()} "
        f"verdict_plan_created_at={verdict.plan_created_at}"
    )


def _sides(deltas: Iterable[tuple[str, int]]) -> dict[tuple[str, str], int]:
    """(종목, 주식 수 변화) → {(종목, 방향): 수량}. 변화가 없는 종목은 뺀다."""
    return {
        (symbol, "buy" if delta > 0 else "sell"): abs(delta) for symbol, delta in deltas if delta
    }


def _deltas(
    record: PlanRecord, verdict: RiskVerdict, state: GatewayState, excluded: frozenset[str]
) -> dict[str, int]:
    """주문안 종목만 본다(이번 주 뺀 종목과 함께 빠진 새 매수 제외). 목표는 리스크 판정의 목표다.
    지금 보유와 살아 있는 주문을 목표에서 뺀다."""
    guarded = verdict.guarded.targets()
    targets = {
        symbol: guarded[symbol]
        for symbol in week_targets(record.plan, excluded).targets
        if symbol in guarded
    }
    projected: dict[str, int] = dict(state.holdings)
    for order in state.orders:
        sign = 1 if order.side == "buy" else -1
        projected[order.symbol] = projected.get(order.symbol, 0) + sign * order.open_quantity
    deltas = {
        symbol: target - projected.get(symbol, 0)
        for symbol, target in targets.items()
        if target != projected.get(symbol, 0)
    }
    if is_refill(record.plan_id):
        # 보충 주문안은 빈 자리 매수만 한다 — 새 매수 줄만 사고 팔지 않는다. 그대로 둔 줄의 목표는
        # 만들 때 보유의 사본이라, 앞 주문안의 살아 있는 매수나 그 뒤 체결된 수량을 팔게 된다
        buys = {line.symbol for line in record.plan.lines if line.action is RebalanceAction.BUY}
        return {symbol: delta for symbol, delta in deltas.items() if symbol in buys and delta > 0}
    return deltas
