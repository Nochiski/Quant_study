"""주간 리밸런싱 주문안(S07). 신호를 읽고 목표를 계산해 주문 전에 남긴다.

주문안은 신호 날짜마다 하나이고(아래 보충 주문안만 예외), 한 번 쓰면 바꾸지 않는다. 그래서 결과보다
신호가 먼저 기록된다.
주문안과 함께 리스크 판정(낙폭 단계와 한도로 줄인 목표)을 한 번 남긴다. 판정을 못 하면 주문안도
남기지 않는다(2026-10-26 리스크 가드). 주문 전송은 이 서비스의 범위가 아니다(S07 실행기).

새로 살 종목에 매수를 막는 거래소 표시(투자경고 등 — 리스크 한도 파일의 `blocked_buy_flags`)가
붙었으면 건너뛰고 다음 순위로 채운다(2026-12-07 사용자 결정). 표시는 주문안을 만들 때 키움에서
읽고, 주문 직전 판정(실행기)은 그대로 둔다 — 그 사이에 새로 지정된 종목은 그때 막히고 자리는
현금으로 남는다. 모르는 표시(`unknown`)는 여기서 막지 않는다 — 장 밖(토요일) 응답이 비어 모든 후보가
모르는 표시가 되면 한 주 내내 빈 자리가 된다. 모르는 표시는 주문 직전 판정이 막는다.

그렇게 막혀 빈 자리는 같은 신호(같은 빌드)로 만드는 보충 주문안(`<주문안>.r1`, `.r2`…)으로 채운다
(2026-12-07 사용자 결정 — "저번주 토요일 기준 순위로 다음 종목"). 그래서 한 신호일에 주문안이 하나
더 생길 수 있다. 보충 주문안은 빈 자리 매수만 한다 — 주문안 줄이나 리스크 판정 목표에 매도·조정이
나오면 만들지 않는다. 앞 주문안 승인에서 이번 주 매매에서 뺀 종목은 보충 주문안에서도 매매하지
않고, 앞 주문안들에서 주문 직전에 막힌 매수 종목도 다시 고르지 않는다. 앞 주문안(또는 마지막
보충)으로 주문 판정을 실제로 남기기 전에는 만들지 않고, 아직 돌리지 않은 보충 주문안이 있으면
그것을 돌려준다. 실행기는 보충 주문안의 새 매수 줄만 사고 팔지 않는다(`_execution._deltas`).
ID 형식은 `_plan_ids`가 소유한다.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import StrEnum

from strategy_workbench.application.weekly_rebalance._execution import ORDER_DECISIONS
from strategy_workbench.application.weekly_rebalance._plan_ids import (
    MAX_REFILLS,
    plan_id_for,
    refill_id,
    refill_ids,
)
from strategy_workbench.application.weekly_rebalance._risk import current_state
from strategy_workbench.application.weekly_rebalance.ports.outgoing.account import (
    AccountSource,
    AccountUnavailableError,
)
from strategy_workbench.application.weekly_rebalance.ports.outgoing.exclusions import (
    ExclusionSource,
    ExclusionsUnavailableError,
)
from strategy_workbench.application.weekly_rebalance.ports.outgoing.market import (
    MarketError,
    SecurityFlagSource,
)
from strategy_workbench.application.weekly_rebalance.ports.outgoing.plans import (
    Approval,
    PlanExistsError,
    PlanRecord,
    PlanStore,
    SignalRecord,
)
from strategy_workbench.application.weekly_rebalance.ports.outgoing.records import (
    ExecutionLog,
)
from strategy_workbench.application.weekly_rebalance.ports.outgoing.risk import (
    RiskStore,
    RiskUnavailableError,
    RiskVerdict,
)
from strategy_workbench.application.weekly_rebalance.ports.outgoing.signal import (
    SignalBasis,
    SignalRead,
    SignalSnapshot,
    SignalSource,
)
from strategy_workbench.domain.rebalance.facade.rebalance import (
    RebalanceAction,
    RebalancePlan,
    RebalancePolicy,
    plan_rebalance,
    scaled_targets,
    signal_anomalies,
    week_targets,
)
from strategy_workbench.domain.risk.facade.risk import SecurityFlag, exposure_bp, guard_targets

UNTRADED_REASON = "신호일 거래량 0(거래정지 가능)"
EARLIER_CLOSE_REASON = "신호일 종가 없음(거래정지 등) — {day} 종가로 평가"
NO_TRADE_REASON = "앞 주문안 승인에서 이번 주 매매에서 뺌"
BLOCKED_BEFORE_REASON = "앞 주문안에서 주문 직전에 막힌 매수"
FLAGGED_REASON = "{flags} 종목(매수를 막는 거래소 표시)"


class PrepareStatus(StrEnum):
    OK = "ok"
    EXISTS = "exists"
    SIGNAL_UNAVAILABLE = "signal_unavailable"
    SIGNAL_SUSPECT = "signal_suspect"  # 직전 빌드와 견줘 데이터 누락이 의심된다. 사람이 확인한다
    ACCOUNT_UNAVAILABLE = "account_unavailable"
    NOT_RECONCILED = "not_reconciled"
    INVALID_INPUT = "invalid_input"
    RISK_UNAVAILABLE = "risk_unavailable"  # 한도·기록을 읽지 못해 리스크 판정을 못 했다
    MARKET_UNAVAILABLE = "market_unavailable"  # 새로 살 종목의 거래소 표시를 읽지 못했다


@dataclass(frozen=True)
class PrepareResult:
    status: PrepareStatus
    record: PlanRecord | None = None
    detail: str = ""
    verdict: RiskVerdict | None = None


class ApproveStatus(StrEnum):
    OK = "ok"
    NOT_FOUND = "not_found"
    ALREADY_APPROVED = "already_approved"
    INVALID = "invalid"


@dataclass(frozen=True)
class ApproveResult:
    """`dropped_buys`는 뺀 보유 종목이 자리를 차지해 이번 주 함께 하지 않는 새 매수다."""

    status: ApproveStatus
    approval: Approval | None = None
    detail: str = ""
    dropped_buys: tuple[str, ...] = ()


class WeeklyRebalanceService:
    def __init__(
        self,
        signals: SignalSource,
        account: AccountSource,
        plans: PlanStore,
        *,
        risk: RiskStore,
        log: ExecutionLog,
        now: Callable[[], datetime],
        policy: RebalancePolicy | None = None,
        exclusions: ExclusionSource | None = None,
        flags: SecurityFlagSource | None = None,
    ) -> None:
        self._signals = signals
        self._exclusions = exclusions
        self._flags = flags
        self._account = account
        self._plans = plans
        self._risk = risk
        self._log = log
        self._now = now
        self._policy = policy or RebalancePolicy()

    def prepare(
        self,
        signal_date: date,
        *,
        basis: SignalBasis = SignalBasis.EVENING,
        accept_anomalies: bool = False,
        refill: bool = False,
    ) -> PrepareResult:
        """그 날짜 `basis` 빌드 신호로 주문안을 만들어 남긴다. 이미 있으면 그대로 돌려준다.

        직전 빌드와 견줘 데이터 누락이 의심되면 만들지 않는다. 사람이 확인하고
        `accept_anomalies`로 다시 부를 때만 사유를 함께 남기고 만든다.

        `refill`이면 그 날짜 주문안을 실행한 뒤의 계좌로 같은 빌드 신호를 다시 계산해 빈 자리만
        채우는 보충 주문안을 새로 남긴다. 빌드 종류는 앞 주문안이 쓴 것을 따른다(`basis`는 무시).
        """
        plan_id = plan_id_for(signal_date)
        base = None
        if refill:
            base = self._plans.load(plan_id)
            if base is None:
                return PrepareResult(
                    PrepareStatus.INVALID_INPUT, detail=f"no plan to refill — plan_id={plan_id}"
                )
            chain = [plan_id, *refill_ids(plan_id, self._plans.plan_ids())]
            events = [event for event in self._log.events() if not event.preview]
            # 주문 판정을 실제로 남겼으면(장 시작이든 추적이든) 냈다고 본다 — 매수가 모두 주문
            # 직전에 막혀 보낸 주문이 없어도 그 자리를 채우는 것이 보충이다. 정지·오류로 끝난 실행은
            # 아니다
            ran = {event.plan_id for event in events if event.kind in ORDER_DECISIONS}
            if chain[-1] not in ran:
                last = self._plans.load(chain[-1])
                if len(chain) > 1 and last is not None:
                    # 아직 내지 않은 보충 주문안이 있다 — 새로 만들지 않고 그것을 돌려준다
                    return self._existing(last, signal_date, base.signal.basis, "refill not sent")
                return PrepareResult(
                    PrepareStatus.INVALID_INPUT,
                    detail=f"run the plan before refilling it — plan_id={chain[-1]}",
                )
            if len(chain) > MAX_REFILLS:
                return PrepareResult(
                    PrepareStatus.INVALID_INPUT,
                    detail=f"too many refills — plan_id={plan_id} refills={len(chain) - 1}",
                )
            refused = {
                event.symbol
                for event in events
                if event.plan_id in chain and event.kind == "risk_blocked" and event.side == "buy"
            }
            plan_id = refill_id(plan_id, len(chain))
            basis = base.signal.basis
            # 앞 주문안이 받아들인 누락 의심은 같은 빌드라 그대로다
            accept_anomalies = accept_anomalies or bool(base.signal.anomalies)
        else:
            existing = self._plans.load(plan_id)
            if existing is not None:
                return self._existing(existing, signal_date, basis, "plan already recorded")
        read = self._signals.read(signal_date, basis)
        if not read.ok or read.snapshot is None:
            return PrepareResult(PrepareStatus.SIGNAL_UNAVAILABLE, detail=read.detail)
        signal = read.snapshot
        if base is not None and signal.build_id != base.signal.build_id:
            return PrepareResult(
                PrepareStatus.INVALID_INPUT,
                detail=f"refill needs the same build — plan={base.signal.build_id} "
                f"signal={signal.build_id} plan_id={plan_id}",
            )
        anomalies = (
            ()
            if signal.previous_ranks is None
            else signal_anomalies(signal.ranks, signal.previous_ranks, top=self._policy.keep_rank)
        )
        if anomalies and not accept_anomalies:
            return PrepareResult(
                PrepareStatus.SIGNAL_SUSPECT,
                detail=f"{'; '.join(anomalies)} — build_id={signal.build_id} "
                f"previous={signal.previous_build_id}",
            )
        try:
            account = self._account.current()
        except AccountUnavailableError as error:
            return PrepareResult(PrepareStatus.ACCOUNT_UNAVAILABLE, detail=str(error))
        if account.reconciled is False:
            return PrepareResult(PrepareStatus.NOT_RECONCILED, detail=account.detail)
        prices = dict(signal.closes_krw)
        blocked = dict.fromkeys(signal.untraded, UNTRADED_REASON)
        # 신호일 가격 행이 없는 보유 종목은 그 전 마지막 종가로 평가하고 매매하지 않는다(확인 표시).
        earlier = {
            symbol: close
            for symbol, close in (signal.earlier_closes or {}).items()
            if symbol in account.holdings and symbol not in prices
        }
        for symbol, close in earlier.items():
            prices[symbol] = close.close_krw
            blocked[symbol] = EARLIER_CLOSE_REASON.format(day=close.day.isoformat())
        if refill:
            for earlier_id in chain:
                approval = self._plans.approval(earlier_id)
                for symbol in approval.no_trade if approval is not None else ():
                    blocked.setdefault(symbol, NO_TRADE_REASON)
            for symbol in refused:
                blocked.setdefault(symbol, BLOCKED_BEFORE_REASON)
        try:
            excluded = {} if self._exclusions is None else self._exclusions.active(signal_date)
        except ExclusionsUnavailableError as error:
            return PrepareResult(
                PrepareStatus.INVALID_INPUT,
                detail=f"cannot read the exclusion list — {error} plan_id={plan_id}",
            )

        def build(blocked: dict[str, str]) -> RebalancePlan:
            return plan_rebalance(
                self._policy,
                ranks=signal.ranks,
                holdings=account.holdings,
                prices=prices,
                cash_krw=account.cash_krw,
                blocked=blocked,
                previous_ranks=signal.previous_ranks,
                missing_reasons=signal.exclusion_reasons,
                stale_prices=frozenset(earlier),
                excluded=excluded,
            )

        try:
            plan, unknown = self._skip_flagged(build, blocked)
        except ValueError as error:
            return PrepareResult(
                PrepareStatus.INVALID_INPUT,
                detail=f"{error} — plan_id={plan_id} build_id={signal.build_id}",
            )
        except MarketError as error:
            return PrepareResult(
                PrepareStatus.MARKET_UNAVAILABLE,
                detail=f"cannot read security flags — {error} plan_id={plan_id}",
            )
        except RiskUnavailableError as error:
            return PrepareResult(
                PrepareStatus.RISK_UNAVAILABLE, detail=f"{error} — plan_id={plan_id}"
            )
        if refill:
            trades = [line for line in plan.lines if line.delta_shares]
            others = [
                f"{line.symbol}:{line.action.value}"
                for line in trades
                if line.action is not RebalanceAction.BUY
            ]
            if others or not trades:
                why = (
                    f"would also trade {others}"
                    if others
                    else "has no candidate to buy (all skipped or none left)"
                )
                return PrepareResult(
                    PrepareStatus.INVALID_INPUT,
                    detail=f"refill must only buy into empty slots — {why} plan_id={plan_id}",
                )
        skipped = (
            None
            if signal.previous_ranks is not None
            else "직전 빌드 없음"
            if signal.previous_build_id is None
            else f"직전 빌드 {signal.previous_build_id} 순위를 쓸 수 없음(읽기 실패)"
        )
        record = PlanRecord(
            plan_id,
            self._now(),
            SignalRecord(
                signal.model_id,
                signal.build_id,
                signal.signal_date.isoformat(),
                signal.scores_sha256,
                signal.prices_build_id,
                tuple(sorted(signal.ranks.items(), key=lambda item: item[1])),
                signal.previous_build_id,
                anomalies,
                tuple(
                    (line.symbol, signal.names[line.symbol])
                    for line in plan.lines
                    if signal.names is not None and line.symbol in signal.names
                ),
                skipped,
                basis,
            ),
            account,
            plan,
        )
        try:
            verdict = self._verdict(record, signal)
        except (RiskUnavailableError, ValueError) as error:
            return PrepareResult(
                PrepareStatus.RISK_UNAVAILABLE, detail=f"{error} — plan_id={plan_id}"
            )
        reduced = [
            line.symbol for line in verdict.guarded.lines if line.target < line.current_shares
        ]
        if refill and reduced:
            # 낙폭 단계가 보유를 줄이면(축소·정지) 보충 주문안이 매도를 낸다 — 정기 주문안에 맡긴다
            return PrepareResult(
                PrepareStatus.INVALID_INPUT,
                detail=f"refill must only buy — risk {verdict.guarded.level.value} reduces "
                f"{reduced} plan_id={plan_id}",
            )
        try:
            self._plans.save(record)
        except PlanExistsError:
            # 다른 실행이 먼저 남겼다. 먼저 남은 것이 정본이다.
            stored = self._plans.load(plan_id)
            if stored is None:
                raise
            return self._existing(stored, signal_date, basis, "plan recorded concurrently")
        result = self._save_verdict(PrepareStatus.OK, record, verdict)
        if unknown and not result.detail:
            # 모르는 표시는 막지 않았다 — 주문 직전 판정이 막는다. 장 밖 빈 응답인지 기록으로 남긴다
            result = replace(result, detail=f"security flags unknown — symbols={list(unknown)}")
        return result

    def _skip_flagged(
        self, build: Callable[[dict[str, str]], RebalancePlan], blocked: dict[str, str]
    ) -> tuple[RebalancePlan, tuple[str, ...]]:
        """새로 살 종목에 매수를 막는 표시가 있으면 매매가 막힌 종목으로 두고 다시 계산한다. 다음
        순위로 채운 종목도 같은 방식으로 본다 — 새 매수가 모두 표시 없는 종목일 때 끝난다. 모르는
        표시가 붙은 새 매수 종목도 함께 돌려준다."""
        blocked = dict(blocked)
        plan = build(blocked)
        unknown: list[str] = []
        if self._flags is None:
            return plan, ()
        stop = self._risk.limits().blocked_buy_flags - {SecurityFlag.UNKNOWN}
        seen: set[str] = set()
        while True:
            new = [
                line.symbol
                for line in plan.lines
                if line.action is RebalanceAction.BUY and line.symbol not in seen
            ]
            if not new:
                return plan, tuple(unknown)
            seen.update(new)
            found = self._flags.flags(new)
            missing = [symbol for symbol in new if symbol not in found]
            if missing:
                raise MarketError(f"flags missing — symbols={missing}")
            unknown += [
                symbol
                for symbol in new
                if SecurityFlag.UNKNOWN in found[symbol] and not found[symbol] & stop
            ]
            flagged = {symbol: found[symbol] & stop for symbol in new if found[symbol] & stop}
            if not flagged:
                return plan, tuple(unknown)
            for symbol, flags in flagged.items():
                labels = "·".join(sorted(flag.label for flag in flags))
                blocked[symbol] = FLAGGED_REASON.format(flags=labels)
            plan = build(blocked)

    def _existing(
        self, record: PlanRecord, signal_date: date, basis: SignalBasis, detail: str
    ) -> PrepareResult:
        """이미 남은 주문안. 판정이 없으면(판정 저장 전에 멈춤) 같은 빌드일 때만 다시 판정한다
        (리뷰 P2-2). 판정을 못 하면 주문안이 있어도 만들지 못한 것으로 알린다."""
        try:
            stored = self._risk.verdict(record.plan_id)
        except RiskUnavailableError as error:
            return PrepareResult(PrepareStatus.RISK_UNAVAILABLE, record, str(error))
        if stored is not None:
            return self._bound(PrepareStatus.EXISTS, record, stored, detail)
        read = self._signals.read(signal_date, basis)
        if not read.ok or read.snapshot is None:
            return PrepareResult(
                PrepareStatus.RISK_UNAVAILABLE,
                record,
                f"plan has no risk verdict and the signal is unreadable — {read.detail}",
            )
        if read.snapshot.build_id != record.signal.build_id:
            return PrepareResult(
                PrepareStatus.RISK_UNAVAILABLE,
                record,
                f"plan has no risk verdict and the build moved — plan={record.signal.build_id} "
                f"signal={read.snapshot.build_id}",
            )
        try:
            verdict = self._verdict(record, read.snapshot)
        except (RiskUnavailableError, ValueError) as error:
            return PrepareResult(PrepareStatus.RISK_UNAVAILABLE, record, str(error))
        return self._save_verdict(PrepareStatus.EXISTS, record, verdict)

    def _save_verdict(
        self, status: PrepareStatus, record: PlanRecord, verdict: RiskVerdict
    ) -> PrepareResult:
        try:
            self._risk.save_verdict(verdict)
        except RiskUnavailableError as error:
            # 주문안은 남았다. 다시 부르면 같은 빌드로 판정을 다시 만든다
            return PrepareResult(PrepareStatus.RISK_UNAVAILABLE, record, str(error))
        except PlanExistsError:
            stored = self._risk.verdict(record.plan_id)
            if stored is None:
                raise
            return self._bound(status, record, stored, "verdict recorded concurrently")
        return PrepareResult(status, record, verdict=verdict)

    @staticmethod
    def _bound(
        status: PrepareStatus, record: PlanRecord, verdict: RiskVerdict, detail: str
    ) -> PrepareResult:
        """판정이 이 주문안의 것인가. 주문안을 지우고 다시 만들면 남은 옛 판정과 갈린다
        (리뷰 P3-2)."""
        if verdict.plan_created_at != record.created_at:
            return PrepareResult(
                PrepareStatus.RISK_UNAVAILABLE,
                record,
                f"risk verdict belongs to another plan — plan_id={record.plan_id} "
                f"plan_created_at={record.created_at.isoformat()} "
                f"verdict_plan_created_at={verdict.plan_created_at}",
            )
        return PrepareResult(status, record, detail, verdict)

    def _verdict(self, record: PlanRecord, signal: SignalSnapshot) -> RiskVerdict:
        """지금 낙폭 단계와 신호일 자료로 주문안 목표를 줄인다. 앞 주문안 뒤 찾은 위반을 싣는다.

        신호일 장 마감 기록이 없으면(close 실패·대사 불일치) 주문안 총자산(신호일 종가 평가)을
        그날 장 마감으로 접는다(리뷰 P1-1).
        """
        plan = record.plan
        signal_day = date.fromisoformat(record.signal.signal_date)
        limits = self._risk.limits()
        judged = current_state(
            self._risk,
            self._log,
            limits,
            close_on=(signal_day, plan.equity_krw, record.created_at.tzinfo),
        )
        level = judged.state.level
        guarded = guard_targets(
            targets=plan.target_shares(),
            # 노출을 줄이는 단계면 주문안을 그 비율의 자본으로 다시 잰다
            # (밴드·막힌 보유는 주문안 규칙)
            exposed=scaled_targets(plan, exposure_bp(level, limits.drawdown)),
            holdings=record.account.holdings,
            prices={
                line.symbol: line.reference_price_krw
                for line in plan.lines
                if line.reference_price_krw is not None
            },
            facts=signal.facts,
            equity_krw=plan.equity_krw,
            level=level,
            limits=limits,
        )
        earlier = [item for item in self._plans.plan_ids() if item < record.plan_id]
        previous = self._plans.load(earlier[-1]) if earlier else None
        since = None if previous is None else previous.created_at
        violations = tuple(
            violation
            for day in self._risk.days()
            if day.review is not None and (since is None or day.recorded_at > since)
            for violation in day.review.violations
        )
        return RiskVerdict(
            record.plan_id,
            self._now(),
            limits.version,
            limits.sha256,
            judged.state,
            guarded,
            violations,
            plan_created_at=record.created_at,
            close_from_plan=judged.from_plan,
        )

    def approve(
        self, plan_id: str, approver: str, note: str = "", no_trade: tuple[str, ...] = ()
    ) -> ApproveResult:
        """승인을 한 번만 남긴다. `no_trade` 종목은 이번 주 매매에서 뺀다(주문안 종목만)."""
        record = self._plans.load(plan_id)
        if record is None:
            return ApproveResult(ApproveStatus.NOT_FOUND)
        existing = self._plans.approval(plan_id)
        if existing is not None:
            return ApproveResult(ApproveStatus.ALREADY_APPROVED, existing)
        planned = {line.symbol for line in record.plan.lines}
        unknown = sorted(set(no_trade) - planned)
        if unknown:
            return ApproveResult(
                ApproveStatus.INVALID,
                detail=f"not in the plan — plan_id={plan_id} symbols={unknown}",
            )
        approval = Approval(self._now(), approver, note, tuple(sorted(set(no_trade))))
        try:
            self._plans.save_approval(plan_id, approval)
        except PlanExistsError:
            return ApproveResult(ApproveStatus.ALREADY_APPROVED, self._plans.approval(plan_id))
        dropped = week_targets(record.plan, approval.no_trade).dropped_buys
        return ApproveResult(ApproveStatus.OK, approval, dropped_buys=dropped)

    def signal_status(
        self, signal_date: date, basis: SignalBasis = SignalBasis.EVENING
    ) -> SignalRead:
        """예약 실행이 모델 빌드를 기다릴 때 묻는다. 준비 판정은 신호 어댑터 한 곳이 한다."""
        return self._signals.read(signal_date, basis)

    def plan(self, plan_id: str) -> tuple[PlanRecord | None, Approval | None]:
        return self._plans.load(plan_id), self._plans.approval(plan_id)

    def risk_verdict(self, plan_id: str) -> RiskVerdict | None:
        """주문안의 리스크 판정. 없으면 None, 읽지 못하면 `RiskUnavailableError`(실행기는 두
        경우 모두 주문하지 않는다)."""
        return self._risk.verdict(plan_id)
