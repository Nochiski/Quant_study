"""주간 리밸런싱(S07) 명령줄. 입력 해석과 사람이 읽을 출력만 맡는다.

    prepare  --workdir <폴더> --model-root <모델 루트> --signal-date YYYY-MM-DD
             [--basis evening|supplement] [--accept-anomalies]
             [--refill]   # 같은 신호로 빈 자리만 채우는 보충 주문안(weekly-YYYY-MM-DD.r1…)
    show     --workdir <폴더> --plan weekly-YYYY-MM-DD
    approve  --workdir <폴더> --plan weekly-YYYY-MM-DD --approver <이름> [--note <메모>]
             [--no-trade <종목> ...]   # 이번 주 매매에서 뺄 종목
    execute  --workdir <폴더> --plan weekly-YYYY-MM-DD --phase open|chase [--send]
             [--without-approval]
    close    --workdir <폴더> [--plan weekly-YYYY-MM-DD]
    report   --workdir <폴더>
    export   --workdir <폴더>   # <작업 폴더>/exports 에 분석·복기용 CSV 4개
    record-fills --workdir <폴더> --until HH:MM   # 장중 실시간 체결 알림·장운영 기록(한 곳에서만)
             # 정규장 마감 신호 5분 뒤 끝나고, 신호가 없으면 --until 에 끝난다
    session-status --workdir <폴더> [--wait-seconds <초>]   # 지금 정규장 상태(키움 접속 없음)
             # unknown | before_open | open | closed 한 낱말. 예약 스크립트가 읽는다.
             # --wait-seconds 면 열림·끝남이 될 때까지 0.5초마다 다시 읽는다
             # (그 초가 지나면 그때 상태)
    notify-plan --workdir <폴더> --plan weekly-YYYY-MM-DD --execute-on YYYY-MM-DD [--print]
    signal-status --workdir <폴더> --model-root <모델 루트> --signal-date YYYY-MM-DD
             [--basis evening|supplement]
             # 그 빌드가 준비됐나. 0 = 준비, 3 = 아직(기다린다), 1 = 다른 이유로 못 쓴다
    ledger-status --workdir <폴더>   # 정지 래치·실행 정지·응답을 잃은 주문과 후보 주문번호
    ledger-bind --workdir <폴더> --intent <의도> --order-no <주문번호> --operator <이름> [--note]
    ledger-reject --workdir <폴더> --intent <의도> --operator <이름> [--note]
    ledger-clear-latch --workdir <폴더> --operator <이름> [--note]
    ledger-resume --workdir <폴더> --operator <이름> [--note]   # 다시 대사하고 일치하면 정지를 푼다
    risk-status --workdir <폴더>   # 낙폭 단계·고점·한도 판
    risk-reset --workdir <폴더> --operator <이름> [--note]    # 고점을 마지막 장 마감 총자산으로
    risk-resume --workdir <폴더> --operator <이름> [--note]   # 신규 매수 정지를 풀어 축소 단계로
    risk-report --workdir <폴더> --equity-root <원장 equity 루트> [--day YYYY-MM-DD]
             # 일일 위험 보고를 만들어 risk/report-<날짜>.json 에 남긴다(판단에 쓰지 않는다)
    risk-show --workdir <폴더> --day YYYY-MM-DD [--telegram]   # 남긴 보고 글(--telegram 은 HTML)

리스크 명령(risk-*)은 주문을 보내지 않는다. 사람의 명령은 리스크 기록에 남고, 낙폭 단계는 장 마감
기록과 그 명령으로 다시 낸다(2026-10-26 리스크 가드). 위험 보고(risk-report·risk-show)는 글만 만들고
보내지 않는다 — 어디로 보낼지는 서버 전용 설정이 정한다(2026-10-27 사용자 결정).

원장 고치기(ledger-*)는 원장 파일을 손으로 고치지 않게 하는 명령이다(2026-10-22 리뷰 #593).
고친 일은 실행 사건 기록에 남고, 고친 뒤 다시 대사해 일치하면 신규 주문 정지가 풀린다.

`--basis`는 읽을 모델 빌드다. 기본은 장 마감 빌드(`evening`)이고, 서버 예약 실행은 휴장 첫날
신호일 분 추정치까지 넣은 주말 보강판(`supplement`)을 쓴다.

`prepare --notify --execute-on <실행일>`은 만든 주문지를 텔레그램으로 보낸다. 만들지 못했으면
보류·실패 알림을 보낸다(주문지 흐름의 알림만 보내고 로그성 알림은 보내지 않는다).

`execute`는 `--send`가 있어야 주문을 보낸다. 없으면 무엇을 보낼지만 보인다. 승인한 주문안만
보낸다(매주 승인). 주문안은 신호 날짜마다 한 번만 쓰인다. 예외는 `prepare --refill`의 보충
주문안(`weekly-YYYY-MM-DD.r1`)이다 — 앞 주문안을 낸 뒤 주문 직전에 막힌 매수의 빈 자리를 같은 빌드
신호로 채운다. 예약 실행은 보충 주문안을 내지 않는다(`execute --plan`으로 사람이 낸다).
"""

from __future__ import annotations

import argparse
import csv
import html
import os
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import date, time
from pathlib import Path
from time import monotonic, sleep

from strategy_workbench.application.weekly_rebalance.facade.rebalance import (
    Approval,
    ApproveStatus,
    CloseStatus,
    DayRecord,
    ExecuteResult,
    ExecuteStatus,
    ExecutionEvent,
    LedgerRepairService,
    MarketPhase,
    NoticeError,
    NoticeSender,
    Phase,
    PlanRecord,
    PrepareStatus,
    RepairError,
    RepairStatus,
    RiskCommandStatus,
    RiskDay,
    RiskGuardService,
    RiskReportResult,
    RiskReportService,
    RiskStatusResult,
    RiskUnavailableError,
    RiskVerdict,
    SignalBasis,
    SignalReadStatus,
    WeeklyExecutionService,
    WeeklyRebalanceService,
)
from strategy_workbench.domain.rebalance.facade.rebalance import (
    LineCause,
    RebalanceAction,
    RebalanceLine,
)
from strategy_workbench.domain.risk.facade.risk import (
    CIRCUIT_SCENARIO,
    GAP_SCENARIO,
    GuardReason,
    RiskLevel,
    RiskReport,
    ScenarioResult,
    annualized,
)

ServiceFactory = Callable[[Path, Path | None], WeeklyRebalanceService]
# (작업 폴더, 보내는가, 승인이 필요한가) → 실행기. 끝나면 원장·연결을 닫는다.
ExecutionFactory = Callable[[Path, bool, bool], AbstractContextManager[WeeklyExecutionService]]


@dataclass(frozen=True)
class FillRecording:
    """받은 체결·접수 알림 건수. `refused`가 있으면 로그인이 거절돼 그날 기록을 멈췄다."""

    received: int
    refused: str | None = None


# (작업 폴더, 끝낼 시각) → 받은 알림 건수와 로그인 거절 사유
FillRecorder = Callable[[Path, time], FillRecording]
# 주문지 알림을 보낼 곳. 보낼 때만 만든다(설정이 없으면 `NoticeError`).
NoticeFactory = Callable[[], NoticeSender]
# 작업 폴더 → 원장 고치기. 끝나면 원장·연결을 닫는다.
RepairFactory = Callable[[Path], AbstractContextManager[LedgerRepairService]]
# 작업 폴더 → 리스크 단계 보기·고치기(주문·키움 접속 없음)
RiskFactory = Callable[[Path], RiskGuardService]
# (작업 폴더, 원장 equity 루트) → 위험 보고. 보고 보기(risk-show)는 원장을 읽지 않아 루트가 None.
RiskReportFactory = Callable[[Path, Path | None], RiskReportService]
# 작업 폴더 → 지금 정규장 상태(체결 기록기가 남긴 장운영 기록, 키움 접속 없음).
# 읽지 못하면 `OSError`·`ValueError`.
SessionFactory = Callable[[Path], MarketPhase]
# `session-status --wait-seconds`가 다시 읽는 간격. 기록 파일 하나를 읽을 뿐이라 짧게 둔다.
# 장이 열린 뒤 이만큼 안에 open 이 주문을 낸다(2026-11-11 사용자 결정 "장 시작과 동시에").
SESSION_POLL_SECONDS = 0.5
# `signal-status`가 "아직 빌드가 없다(기다린다)"를 알리는 종료 코드. 예약 스크립트가 읽는다.
SIGNAL_NOT_READY_EXIT = 3


@dataclass(frozen=True)
class CliFactories:
    planning: ServiceFactory
    execution: ExecutionFactory
    recorder: FillRecorder
    notifier: NoticeFactory
    repair: RepairFactory | None = None
    risk: RiskFactory | None = None
    risk_report: RiskReportFactory | None = None
    session: SessionFactory | None = None


_ACTION_LABELS = {
    RebalanceAction.SELL: "매도",
    RebalanceAction.RESIZE: "조정",
    RebalanceAction.BUY: "매수",
    RebalanceAction.HOLD: "유지",
    RebalanceAction.SKIP: "건너뜀",
}
_SIDE_LABELS = {"buy": "매수", "sell": "매도"}
# 주문지 머리의 "… 신호" 앞말
_BASIS_LABELS = {SignalBasis.EVENING: "장 마감", SignalBasis.SUPPLEMENT: "주말 보강"}
_LEVEL_LABELS = {
    RiskLevel.NORMAL: "정상",
    RiskLevel.WARN: "경고",
    RiskLevel.REDUCE: "축소",
    RiskLevel.HALT: "정지",
}
# 주문지 리스크 줄: 매수를 줄인 사유와 사지 않은 사유
_CAPPED = frozenset({GuardReason.WEIGHT, GuardReason.ADV})
_REFUSED = frozenset({GuardReason.BLOCKED, GuardReason.NO_FACTS})


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="주간 리밸런싱(S07) 주문안·실행·기록")
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="모델 신호로 주문안을 만들어 남긴다")
    prepare.add_argument(
        "--model-root",
        type=Path,
        required=True,
        help="모델 빌드 루트(장 마감 빌드는 quant-ledger data/model_db, 주말 보강판은 data)",
    )
    prepare.add_argument("--signal-date", type=date.fromisoformat, required=True)
    prepare.add_argument(
        "--basis", type=SignalBasis, choices=list(SignalBasis), default=SignalBasis.EVENING
    )
    prepare.add_argument(
        "--accept-anomalies",
        action="store_true",
        help="직전 빌드와 견준 데이터 누락 의심을 사람이 확인했을 때만",
    )
    prepare.add_argument(
        "--refill",
        action="store_true",
        help="그 날짜 주문안을 낸 뒤 같은 신호로 빈 자리만 채우는 보충 주문안을 만든다",
    )
    prepare.add_argument(
        "--notify", action="store_true", help="주문지(또는 보류·실패)를 텔레그램으로 보낸다"
    )
    prepare.add_argument("--execute-on", type=date.fromisoformat, help="주문지에 적을 실행일")
    signal = commands.add_parser("signal-status", help="그 날짜 모델 빌드가 준비됐나 본다")
    signal.add_argument("--model-root", type=Path, required=True)
    signal.add_argument("--signal-date", type=date.fromisoformat, required=True)
    signal.add_argument(
        "--basis", type=SignalBasis, choices=list(SignalBasis), default=SignalBasis.EVENING
    )
    show = commands.add_parser("show", help="남긴 주문안과 승인 여부를 보인다")
    show.add_argument("--plan", required=True)
    approve = commands.add_parser("approve", help="주문안을 승인한다(한 번만)")
    approve.add_argument("--plan", required=True)
    approve.add_argument("--approver", required=True)
    approve.add_argument("--note", default="")
    approve.add_argument("--no-trade", action="append", default=[], help="이번 주 매매에서 뺄 종목")
    execute = commands.add_parser("execute", help="주문안을 낸다(--send가 있어야 보낸다)")
    execute.add_argument("--plan", required=True)
    execute.add_argument("--phase", choices=[phase.value for phase in Phase], required=True)
    execute.add_argument("--send", action="store_true")
    execute.add_argument("--without-approval", action="store_true")
    close = commands.add_parser("close", help="장 마감 대사와 하루 기록")
    close.add_argument("--plan", default=None, help="생략하면 가장 최근 주문안")
    report = commands.add_parser("report", help="하루 기록을 모아 보인다")
    export = commands.add_parser("export", help="분석·복기용 CSV를 <작업 폴더>/exports에 쓴다")
    fills = commands.add_parser("record-fills", help="장중 실시간 체결 알림을 기록한다")
    fills.add_argument(
        "--until", type=time.fromisoformat, required=True, help="끝 상한 HH:MM(마감 신호가 없을 때)"
    )
    session = commands.add_parser("session-status", help="오늘 정규장 상태를 한 낱말로 보인다")
    session.add_argument(
        "--wait-seconds",
        type=float,
        default=0.0,
        help="열림·끝남이 될 때까지 다시 읽는 최대 초(0이면 한 번만 읽는다)",
    )
    notify = commands.add_parser("notify-plan", help="남긴 주문지를 텔레그램으로 보낸다")
    notify.add_argument("--plan", required=True)
    notify.add_argument("--execute-on", type=date.fromisoformat, required=True)
    notify.add_argument("--print", action="store_true", help="보내지 않고 보낼 글만 보인다")
    status = commands.add_parser("ledger-status", help="래치·정지·응답을 잃은 주문을 보인다")
    bind = commands.add_parser("ledger-bind", help="응답을 잃은 주문을 키움 주문번호에 묶는다")
    bind.add_argument("--intent", required=True)
    bind.add_argument("--order-no", required=True)
    reject = commands.add_parser("ledger-reject", help="키움에 없는 주문을 거부로 확정한다")
    reject.add_argument("--intent", required=True)
    clear = commands.add_parser("ledger-clear-latch", help="정지 래치를 풀고 다시 대사한다")
    resume = commands.add_parser("ledger-resume", help="다시 대사하고 일치하면 정지를 푼다")
    risk_status = commands.add_parser("risk-status", help="리스크 낙폭 단계·고점·한도 판을 보인다")
    risk_reset = commands.add_parser(
        "risk-reset", help="고점을 마지막 장 마감 총자산으로 바꾸고 정상 단계로(입출금 반영 등)"
    )
    risk_resume = commands.add_parser("risk-resume", help="신규 매수 정지를 풀어 축소 단계로")
    risk_report = commands.add_parser(
        "risk-report", help="일일 위험 보고를 만들어 남긴다(판단에 쓰지 않는다)"
    )
    risk_report.add_argument(
        "--equity-root", type=Path, required=True, help="원장 equity 루트(quant-ledger data/equity)"
    )
    risk_report.add_argument("--day", type=date.fromisoformat, help="생략하면 마지막 장 마감 기록")
    risk_show = commands.add_parser("risk-show", help="남긴 위험 보고 글을 보인다")
    risk_show.add_argument("--day", type=date.fromisoformat, required=True)
    risk_show.add_argument("--telegram", action="store_true", help="텔레그램 HTML 글로")
    for command in (bind, reject, clear, resume, risk_reset, risk_resume):
        command.add_argument("--operator", required=True, help="고친 사람(기록에 남는다)")
        command.add_argument("--note", default="")
    planning = (prepare, signal, show, approve, notify)
    running = (execute, close, report, export, fills, session)
    risks = (risk_status, risk_reset, risk_resume, risk_report, risk_show)
    for command in (*planning, *running, status, bind, reject, clear, resume, *risks):
        command.add_argument(
            "--workdir", type=Path, required=True, help="원장·주문안 폴더(저장소 밖)"
        )
    return parser


def _await_session(read: SessionFactory, workdir: Path, wait_seconds: float) -> MarketPhase:
    """정규장이 열리거나 끝날 때까지 장 상태를 다시 읽는다.

    `wait_seconds`가 지나면 그때 상태를 답한다. 한 프로세스 안에서 기록 파일만 다시 읽는다 —
    예약 스크립트가 명령을 거듭 띄우면 한 번에 약 3초가 들어 장 시작을 늦게 알아챈다
    (2026-11-11 서버 실측 2.8초). 읽지 못하면 `OSError`·`ValueError`를 그대로 낸다.
    """
    deadline = monotonic() + max(wait_seconds, 0.0)
    while True:
        phase = read(workdir)
        if phase in (MarketPhase.OPEN, MarketPhase.CLOSED) or monotonic() >= deadline:
            return phase
        sleep(SESSION_POLL_SECONDS)


def run_cli(factories: CliFactories, argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    # 따옴표로 감싼 '~' 도 같은 폴더로 푼다. 조립(저장소 밖 검사)과 내보내기가 같은 경로를 쓴다.
    args.workdir = args.workdir.expanduser()
    if args.command == "prepare" and args.notify and args.execute_on is None:
        parser.error("--notify에는 --execute-on이 필요합니다")
    if args.command == "record-fills":
        recording = factories.recorder(args.workdir, args.until)
        if recording.refused is not None:
            print(f"[login_refused] received={recording.received} {recording.refused}".rstrip())
            return 1
        print(f"[ok] received={recording.received}")
        return 0
    if args.command == "session-status":
        if factories.session is None:
            print("[unavailable] 장 상태 읽기를 이 명령줄에 연결하지 않았다")
            return 1
        try:
            phase = _await_session(factories.session, args.workdir, args.wait_seconds)
        except (OSError, ValueError) as error:
            print(f"[unreadable] {error}")
            return 1
        print(phase.value)
        return 0
    if args.command in ("risk-report", "risk-show"):
        if factories.risk_report is None:
            print("[unavailable] 위험 보고를 이 명령줄에 연결하지 않았다")
            return 1
        return _run_risk_report(factories.risk_report, args)
    if args.command.startswith("risk-"):
        if factories.risk is None:
            print("[unavailable] 리스크 명령을 이 명령줄에 연결하지 않았다")
            return 1
        return _run_risk(factories.risk(args.workdir), args)
    if args.command.startswith("ledger-"):
        if factories.repair is None:
            print("[unavailable] 원장 고치기를 이 명령줄에 연결하지 않았다")
            return 1
        with factories.repair(args.workdir) as repairs:
            return _run_repair(repairs, args)
    if args.command in ("execute", "close", "report", "export"):
        send = bool(getattr(args, "send", False))
        require_approval = not getattr(args, "without_approval", False)
        with factories.execution(args.workdir, send, require_approval) as service:
            return _run_execution(service, args)
    planning = factories.planning(args.workdir, getattr(args, "model_root", None))
    if args.command == "prepare":
        result = planning.prepare(
            args.signal_date,
            basis=args.basis,
            accept_anomalies=args.accept_anomalies,
            refill=args.refill,
        )
        if result.record is not None:
            print(render(result.record, planning.plan(result.record.plan_id)[1]))
        if result.verdict is not None:
            print(render_verdict(result.verdict))
        print(f"[{result.status.value}] {result.detail}".rstrip())
        # 판정이 없는 주문안은 실행기가 내지 않으므로 만든 것으로 치지 않는다(리뷰 P2-2)
        made = (
            result.status in (PrepareStatus.OK, PrepareStatus.EXISTS) and result.verdict is not None
        )
        if args.notify:
            text = (
                render_telegram(result.record, args.execute_on, result.verdict)
                if made and result.record is not None
                else render_telegram_notice(
                    result.status, args.signal_date, result.detail, args.basis
                )
            )
            if not _send(factories, text):
                return 1
        return 0 if made else 1
    if args.command == "signal-status":
        read = planning.signal_status(args.signal_date, args.basis)
        print(f"[{read.status.value}] {read.detail}".rstrip())
        if read.ok:
            return 0
        return SIGNAL_NOT_READY_EXIT if read.status is SignalReadStatus.NOT_READY else 1
    if args.command == "notify-plan":
        record, _ = planning.plan(args.plan)
        if record is None:
            print(f"[not_found] 주문안이 없습니다 — plan={args.plan}")
            return 1
        try:
            verdict = planning.risk_verdict(args.plan)
        except RiskUnavailableError as error:
            verdict, why = None, str(error)
        else:
            why = f"리스크 판정이 없다 — plan={args.plan}"
        if verdict is None:
            # 판정이 없는 주문안은 실행기가 내지 않는다. 평소 주문지로 보이게 보내지 않는다
            print(f"[risk_unavailable] {why}")
            return 1
        text = render_telegram(record, args.execute_on, verdict)
        if args.print:
            print(text)
            return 0
        return 0 if _send(factories, text) else 1
    if args.command == "show":
        record, approval = planning.plan(args.plan)
        if record is None:
            print(f"[not_found] 주문안이 없습니다 — plan={args.plan}")
            return 1
        print(render(record, approval))
        try:
            verdict = planning.risk_verdict(args.plan)
        except RiskUnavailableError as error:
            print(f"리스크 판정을 읽지 못함(주문하지 않는다) — {error}")
            return 0
        print(
            render_verdict(verdict) if verdict is not None else "리스크 판정 없음(주문하지 않는다)"
        )
        return 0
    result = planning.approve(args.plan, args.approver, args.note, tuple(args.no_trade))
    print(f"[{result.status.value}] plan={args.plan} {result.detail}".rstrip())
    if result.dropped_buys:
        print(f"함께 뺀 새 매수(자리를 그대로 차지): {', '.join(result.dropped_buys)}")
    return 0 if result.status is ApproveStatus.OK else 1


def _run_repair(repairs: LedgerRepairService, args: argparse.Namespace) -> int:
    if args.command == "ledger-status":
        try:
            state = repairs.state()
        except RepairError as error:
            print(f"[unavailable] {error}")
            return 1
        halted = {None: "원장 없음", True: "정지", False: "정상"}[state.halted]
        print(f"정지 래치: {state.latch or '없음'}")
        print(f"실행 원장 신규 주문: {halted}")
        if not state.unresolved:
            print("응답을 잃은 주문: 없음")
        for order in state.unresolved:
            candidates = ", ".join(order.candidates) or "없음(키움에 같은 내용 주문 없음)"
            print(
                f"응답을 잃은 주문 {order.intent_id} — {order.symbol} {order.side} "
                f"{order.quantity:,}주 {order.limit_price_krw:,}원 · {order.order_date} "
                f"{order.sent_at} · {order.status} {order.note}".rstrip()
            )
            print(f"  후보 주문번호: {candidates}")
        return 0
    if args.command == "ledger-bind":
        result = repairs.bind(args.intent, args.order_no, args.operator, args.note)
    elif args.command == "ledger-reject":
        result = repairs.reject(args.intent, args.operator, args.note)
    elif args.command == "ledger-clear-latch":
        result = repairs.clear_latch(args.operator, args.note)
    else:
        result = repairs.resume(args.operator, args.note)
    print(f"[{result.status.value}] {result.detail}")
    return 0 if result.status is RepairStatus.OK else 1


def _run_risk(guard: RiskGuardService, args: argparse.Namespace) -> int:
    if args.command == "risk-status":
        result = guard.status()
    elif args.command == "risk-reset":
        result = guard.reset(args.operator, args.note)
    else:
        result = guard.resume(args.operator, args.note)
    if result.state is not None and result.limits is not None:
        print(render_risk_status(result))
    print(f"[{result.status.value}] {result.detail}".rstrip())
    return 0 if result.status is RiskCommandStatus.OK else 1


def _run_risk_report(factory: RiskReportFactory, args: argparse.Namespace) -> int:
    if args.command == "risk-report":
        result: RiskReportResult = factory(args.workdir, args.equity_root.expanduser()).build(
            args.day
        )
        if result.report is not None:
            print(render_risk_report(result.report))
    else:
        result = factory(args.workdir, None).saved(args.day)
        if result.report is not None:
            text = (
                render_risk_report_telegram(result.report)
                if args.telegram
                else render_risk_report(result.report)
            )
            print(text)
            # 후속 명령이 글만 받게 상태 줄을 붙이지 않는다
            return 0
    print(f"[{result.status.value}] {result.detail}".rstrip())
    return 0 if result.ok else 1


def _send(factories: CliFactories, text: str) -> bool:
    try:
        factories.notifier().send(text)
    except NoticeError as error:
        print(f"[notice_failed] {error}")
        return False
    print("[notice] 텔레그램으로 보냄")
    return True


def _run_execution(service: WeeklyExecutionService, args: argparse.Namespace) -> int:
    if args.command == "execute":
        result = service.execute(args.plan, Phase(args.phase), send=args.send)
        print(render_execution(args.plan, args.phase, result))
        return 0 if result.status in (ExecuteStatus.OK, ExecuteStatus.PREVIEW) else 1
    if args.command == "close":
        closed = service.close(args.plan)
        if closed.record is not None:
            print(render_day(closed.record))
        if closed.risk is not None:
            print(render_risk_day(closed.risk))
        elif closed.risk_detail:
            print(f"[risk_unavailable] 리스크 기록을 남기지 못했다 — {closed.risk_detail}")
        print(f"[{closed.status.value}] {closed.detail}".rstrip())
        return 0 if closed.status is CloseStatus.OK and not closed.risk_detail else 1
    if args.command == "export":
        for path in export_csv(args.workdir / "exports", service.days(), service.events()):
            print(f"[export] {path}")
        return 0
    print(render_report(service.days()))
    return 0


def export_csv(
    folder: Path, days: Sequence[DayRecord], events: Sequence[ExecutionEvent]
) -> list[Path]:
    """엑셀에서 바로 열리게 UTF-8(BOM)로 쓴다. 계좌 사실이 담겨 600이다."""
    tables: dict[str, tuple[list[str], list[list[object]]]] = {
        "days.csv": (
            [
                "date",
                "plan_id",
                "matched",
                "cash_krw",
                "holdings_value_krw",
                "equity_krw",
                "traded_krw",
                "n_holdings",
            ],
            [
                [
                    d.day.isoformat(),
                    d.plan_id,
                    d.matched,
                    d.cash_krw,
                    d.equity_krw - d.cash_krw,
                    d.equity_krw,
                    d.traded_krw,
                    len(d.holdings),
                ]
                for d in days
            ],
        ),
        "orders.csv": (
            [
                "date",
                "plan_id",
                "symbol",
                "name",
                "side",
                "planned_qty",
                "filled_qty",
                "filled_value_krw",
                "avg_price_krw",
                "fees_krw",
                "reference_price_krw",
                "close_price_krw",
                "shortfall_bp",
                "missed_krw",
                "state",
                "intent_ids",
            ],
            [
                [
                    d.day.isoformat(),
                    d.plan_id,
                    o.symbol,
                    o.name,
                    o.side,
                    o.quantity,
                    o.filled_quantity,
                    o.filled_value_krw,
                    round(o.filled_value_krw / o.filled_quantity, 2) if o.filled_quantity else "",
                    o.fees_krw,
                    o.reference_price_krw,
                    o.close_price_krw,
                    "" if o.shortfall_bp is None else o.shortfall_bp,
                    o.missed_krw,
                    o.state,
                    o.intent_id,
                ]
                for d in days
                for o in d.orders
            ],
        ),
        "holdings.csv": (
            ["date", "symbol", "shares", "close_price_krw", "value_krw"],
            [
                [d.day.isoformat(), symbol, shares, price, shares * price]
                for d in days
                for symbol, shares, price in d.holdings
            ],
        ),
        "events.csv": (
            [
                "at",
                "plan_id",
                "phase",
                "kind",
                "symbol",
                "intent_id",
                "side",
                "quantity",
                "limit_price_krw",
                "reference_price_krw",
                "asks",
                "bids",
                "status",
                "detail",
                "preview",
            ],
            [
                [
                    e.at.isoformat(),
                    e.plan_id,
                    e.phase,
                    e.kind,
                    e.symbol,
                    e.intent_id,
                    e.side,
                    e.quantity,
                    e.limit_price_krw,
                    e.reference_price_krw,
                    " ".join(map(str, e.asks)),
                    " ".join(map(str, e.bids)),
                    e.status,
                    e.detail,
                    e.preview,
                ]
                for e in events
            ],
        ),
    }
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    paths: list[Path] = []
    for name, (header, rows) in tables.items():
        path = folder / name
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(header)
            writer.writerows(rows)
        paths.append(path)
    return paths


def render_execution(plan_id: str, phase: str, result: ExecuteResult) -> str:
    sent = "보냄" if result.status is ExecuteStatus.OK else "보내지 않음"
    lines = [
        f"실행 {plan_id} 단계 {phase} ({sent})",
        f"{'방향':<4} {'종목':<6} {'수량':>7} {'지정가':>9}  결과  내용",
    ]
    for line in result.lines:
        lines.append(
            f"{_SIDE_LABELS.get(line.side, line.side):<4} {line.symbol:<6} {line.quantity:>7,} "
            f"{line.limit_price_krw:>9,}  {line.outcome}  {line.detail}".rstrip()
        )
    lines.append(f"[{result.status.value}] {result.detail}".rstrip())
    return "\n".join(lines)


def render_day(record: DayRecord) -> str:
    held = sum(shares * price for _, shares, price in record.holdings)
    lines = [
        f"장 마감 기록 {record.day.isoformat()} · 주문안 {record.plan_id} · 대사 "
        f"{'일치' if record.matched else '불일치'}",
        f"현금 {record.cash_krw:,}원 · 보유 평가 {held:,}원 · 총자산 {record.equity_krw:,}원 · "
        f"주문안 체결 금액 {record.traded_krw:,}원",
        "",
        f"{'방향':<4} {'종목':<6} {'계획':>7} {'체결':>7} {'평균가':>9} {'기준가':>9} {'종가':>9} "
        f"{'차이bp':>7} {'기회비용':>11}  상태  이름",
    ]
    for order in record.orders:
        average = order.filled_value_krw // order.filled_quantity if order.filled_quantity else 0
        shortfall = "-" if order.shortfall_bp is None else f"{order.shortfall_bp:+d}"
        lines.append(
            f"{_SIDE_LABELS.get(order.side, order.side):<4} {order.symbol:<6} "
            f"{order.quantity:>7,} {order.filled_quantity:>7,} {average:>9,} "
            f"{order.reference_price_krw:>9,} {order.close_price_krw:>9,} {shortfall:>7} "
            f"{order.missed_krw:>+11,}  {order.state}  {order.name}"
        )
    return "\n".join(lines)


def render_report(days: Sequence[DayRecord]) -> str:
    lines = [
        f"{'날짜':<10} {'총자산':>14} {'현금':>13} {'보유':>4} {'체결 금액':>13}  대사  주문안"
    ]
    for record in days:
        lines.append(
            f"{record.day.isoformat():<10} {record.equity_krw:>14,} {record.cash_krw:>13,} "
            f"{len(record.holdings):>4} {record.traded_krw:>13,}  "
            f"{'일치' if record.matched else '불일치'}  {record.plan_id}"
        )
    return "\n".join(lines)


def render(record: PlanRecord, approval: Approval | None) -> str:
    plan, signal = record.plan, record.signal
    lines = [
        f"주문안 {record.plan_id} (만든 시각 {record.created_at.isoformat(timespec='seconds')})",
        f"신호 {signal.model_id} 빌드 {signal.build_id} 신호일 {signal.signal_date} "
        f"점수 지문 {signal.scores_sha256[:12]}",
        f"계좌 현금 {plan.cash_krw:,}원 · 총자산 {plan.equity_krw:,}원 · 종목당 목표 "
        f"{plan.target_value_krw:,}원 · 원장 대사 {_reconciled(record.account.reconciled)}",
        *(f"⚠ 데이터 누락 의심을 확인하고 만든 주문안: {reason}" for reason in signal.anomalies),
        *(
            [f"빌드 점검 건너뜀 — {signal.gap_check_skipped}"]
            if signal.gap_check_skipped is not None
            else []
        ),
        "",
        f"{'구분':<4} {'종목':<6} {'순위':>4} {'현재':>7} {'목표':>7} {'증감':>7} "
        f"{'기준가':>9} {'증감 금액':>13}  사유",
    ]
    buy_krw = sell_krw = 0
    for line in plan.lines:
        price = line.reference_price_krw or 0
        amount = line.delta_shares * price
        if line.action is not RebalanceAction.SKIP:
            buy_krw += max(amount, 0)
            sell_krw += max(-amount, 0)
        lines.append(
            f"{_ACTION_LABELS[line.action]:<4} {line.symbol:<6} "
            f"{'-' if line.rank is None else line.rank:>4} {line.current_shares:>7,} "
            f"{line.target_shares:>7,} {line.delta_shares:>+7,} {price:>9,} {amount:>+13,}  "
            f"{'⚠확인 ' if line.review else ''}{line.reason}"
        )
    lines += [
        "",
        f"기준가로 계산한 매수 {buy_krw:,}원 · 매도 {sell_krw:,}원 (수수료·세금·체결가 차이 제외)",
        "승인: "
        + (
            "없음"
            if approval is None
            else f"{approval.approver} {approval.approved_at.isoformat(timespec='seconds')} "
            f"{approval.note}".rstrip()
        ),
    ]
    if approval is not None and approval.no_trade:
        lines.append(f"이번 주 매매에서 뺀 종목: {', '.join(approval.no_trade)}")
    reviews = [line.symbol for line in plan.lines if _flagged_sale(line)]
    if reviews and approval is None:
        lines.append(
            f"⚠ 확인 필요 {len(reviews)}종목 {reviews} — 신호에서 빠졌다. 데이터 누락이면 "
            "승인할 때 --no-trade 로 이번 주 매매에서 뺀다(그만큼 순위 낮은 새 매수도 빠진다)"
        )
    unpriced = [line.symbol for line in plan.lines if _unpriced_hold(line)]
    if unpriced:
        lines.append(
            f"⚠ 가격 없음 {len(unpriced)}종목 {unpriced} — 신호일 종가가 없어 직전 종가로 평가하고 "
            "이번 주 매매 없이 둔다(거래정지 여부 확인)"
        )
    return "\n".join(lines)


def _flagged_sale(line: RebalanceLine) -> bool:
    """신호에서 빠져 파는 보유 종목(데이터 누락일 수 있어 사람이 확인한다)."""
    return line.review and line.action is not RebalanceAction.HOLD


def _unpriced_hold(line: RebalanceLine) -> bool:
    """신호일 가격이 없어 직전 종가로 평가하고 그대로 둔 보유 종목."""
    return line.review and line.action is RebalanceAction.HOLD


def _reconciled(value: bool | None) -> str:
    return "원장 없음" if value is None else ("일치" if value else "불일치")


_WEEKDAYS = "월화수목금토일"
_NOTICE_REASONS = {
    PrepareStatus.SIGNAL_UNAVAILABLE: "모델 신호를 읽지 못함",
    PrepareStatus.ACCOUNT_UNAVAILABLE: "키움 모의 계좌를 읽지 못함",
    PrepareStatus.NOT_RECONCILED: "실행 원장과 키움 계좌가 맞지 않음",
    PrepareStatus.INVALID_INPUT: "주문안 계산 입력이 맞지 않음",
    PrepareStatus.RISK_UNAVAILABLE: "리스크 판정을 못 함",
    PrepareStatus.MARKET_UNAVAILABLE: "새로 살 종목의 거래소 표시(투자경고 등)를 읽지 못함",
}


def render_telegram(
    record: PlanRecord, execute_on: date, verdict: RiskVerdict | None = None
) -> str:
    """텔레그램 주문지(HTML, 2026-10-21 사용자 확정 양식). 굵게·인용 상자만 쓴다.

    리스크 판정이 이번 주 무언가를 바꿨을 때만 맨 끝에 한 줄을 더한다(2026-10-26 사용자 결정 D3).
    매도·매수 상자는 주문안(전략) 그대로이고, 리스크가 줄인 것은 그 한 줄이 말한다.
    """
    plan, signal = record.plan, record.signal
    names = dict(signal.names)
    sells: list[str] = []
    buys: list[str] = []
    skips: list[str] = []
    holds: list[str] = []
    for line in plan.lines:
        name = _html(names.get(line.symbol, line.symbol))
        head = f"<b>{name}</b> {line.symbol}"
        if line.action is RebalanceAction.HOLD:
            holds.append(f"⚠️{name}" if line.review else name)
            continue
        if line.action is RebalanceAction.SKIP:
            skips.append(f"{head}\n{_html(line.reason)}")
            continue
        amount = abs(line.delta_shares) * (line.reference_price_krw or 0)
        item = f"{head} · {abs(line.delta_shares):,}주 · {_won(amount)}"
        note = _telegram_note(line)
        (sells if line.delta_shares < 0 else buys).append(f"{item}\n{note}" if note else item)
    parts = [
        f"<b>S07 주문지</b> · {_day(execute_on)} 실행\n"
        f"<i>{_html(signal.model_id.replace('@', '_v'))} · "
        f"{_day(date.fromisoformat(signal.signal_date))} {_BASIS_LABELS[signal.basis]} 신호</i>"
    ]
    parts += _section(f"▼ 매도 {len(sells)}", sells)
    parts += _section(f"▲ 매수 {len(buys)}", buys)
    parts += _section(f"건너뜀 {len(skips)}", skips)
    if holds:
        parts.append(f"<b>유지 {len(holds)}</b>\n<blockquote>{' · '.join(holds)}</blockquote>")
    if not sells and not buys:
        parts.append("이번 주 매매 없음")
    footer = [f"총자산 {_won(plan.equity_krw)} · 종목당 {_won(plan.target_value_krw)}"]
    if signal.anomalies:
        footer.append("<i>데이터 누락 의심을 확인하고 만든 주문지</i>")
    if signal.gap_check_skipped is not None:
        footer.append(f"<i>직전 빌드 점검 건너뜀 — {_html(signal.gap_check_skipped)}</i>")
    reviews = [names.get(line.symbol, line.symbol) for line in plan.lines if _flagged_sale(line)]
    if reviews:
        footer.append(
            f"<b>⚠️ 확인 {len(reviews)}건</b> — {_html(', '.join(reviews))}"
            f"{_object_particle(reviews[-1])} 이번 주 매매에서 뺄지 승인 때 알려 주세요."
        )
    unpriced = [names.get(line.symbol, line.symbol) for line in plan.lines if _unpriced_hold(line)]
    if unpriced:
        footer.append(
            f"<b>⚠️ 가격 없음 {len(unpriced)}건</b> — {_html(', '.join(unpriced))}"
            f"{_topic_particle(unpriced[-1])} 신호일 종가가 없어(거래정지 등) "
            "이번 주 매매 없이 둡니다."
        )
    risk = None if verdict is None else _telegram_risk(verdict, names)
    if risk:
        footer.append(f"<b>리스크</b> — {risk}")
    parts.append("\n".join(footer))
    return "\n\n".join(parts)


def _telegram_risk(verdict: RiskVerdict, names: dict[str, str]) -> str:
    """리스크가 바꾼 것을 한 줄로. 아무것도 바꾸지 않았으면 빈 문자열이다."""
    loss = f"고점 대비 −{verdict.state.loss_bp / 100:.1f}%"
    lines = verdict.guarded.lines
    # 매도·매수 상자는 주문안 그대로라, 리스크가 만든 매도는 이 줄이 센다
    sells = sum(
        GuardReason.EXPOSURE in line.reasons and line.target < line.current_shares for line in lines
    )
    reduced = f"(축소 매도 {sells}종목)" if sells else ""
    parts = {
        RiskLevel.NORMAL: [],
        RiskLevel.WARN: [f"{loss} 경고"],
        RiskLevel.REDUCE: [f"{loss}로 보유·매수 절반{reduced}"],
        RiskLevel.HALT: [f"{loss}로 신규 매수 정지·보유 절반{reduced}"],
    }[verdict.guarded.level]
    refused = [line.symbol for line in lines if _REFUSED & set(line.reasons)]
    capped = [
        line.symbol for line in lines if _CAPPED & set(line.reasons) and line.symbol not in refused
    ]
    for label, symbols in (("매수 줄임", capped), ("매수 안 함", refused)):
        if symbols:
            listed = ", ".join(names.get(symbol, symbol) for symbol in symbols)
            parts.append(f"{label} {len(symbols)}종목({_html(listed)})")
    if verdict.violations_since_last:
        parts.append(f"지난 주문 뒤 한도 위반 {len(verdict.violations_since_last)}건")
    return " · ".join(parts)


def render_verdict(verdict: RiskVerdict) -> str:
    state = verdict.state
    lines = [
        f"리스크 판정 · 단계 {_LEVEL_LABELS[state.level]} · 고점 대비 −{state.loss_bp / 100:.2f}% "
        f"· 고점 {state.peak_krw:,}원 · 노출 {verdict.guarded.exposure_bp / 100:g}% "
        f"· 한도 판 {verdict.limits_version} ({verdict.limits_sha256[:12]})"
    ]
    if verdict.close_from_plan:
        lines.append("  신호일 장 마감 기록이 없어 주문안 총자산으로 판정")
    changed = verdict.guarded.changed()
    lines += [
        f"  {line.symbol} 목표 {line.plan_target:,} → {line.target:,} "
        f"({', '.join(reason.value for reason in line.reasons)})"
        for line in changed
    ] or ["  리스크가 줄인 목표 없음"]
    lines += [
        f"  지난 주문 뒤 한도 위반: {violation}" for violation in verdict.violations_since_last
    ]
    return "\n".join(lines)


def render_risk_status(result: RiskStatusResult) -> str:
    state, limits = result.state, result.limits
    if state is None or limits is None:
        return ""
    last = (
        "없음"
        if state.last_day is None or state.last_equity_krw is None
        else f"{state.last_day.isoformat()} {state.last_equity_krw:,}원"
    )
    steps = limits.drawdown
    lines = [
        f"단계 {_LEVEL_LABELS[state.level]} · 고점 {state.peak_krw:,}원 · 마지막 장 마감 {last} · "
        f"고점 대비 −{state.loss_bp / 100:.2f}%",
        f"한도 판 {limits.version} ({limits.sha256[:12]}) · 경고 "
        f"{_floor_equity(state.peak_krw, steps.warn_bp):,}원 · 축소 "
        f"{_floor_equity(state.peak_krw, steps.reduce_bp):,}원 · 정지 "
        f"{_floor_equity(state.peak_krw, steps.halt_bp):,}원 이하",
    ]
    return "\n".join(lines)


def _floor_equity(peak_krw: int, loss_bp: int) -> int:
    """그 낙폭 단계가 시작되는 총자산(이 값 이하)."""
    return peak_krw * (10_000 - loss_bp) // 10_000


def render_risk_day(record: RiskDay) -> str:
    state = record.state
    lines = [
        f"리스크 점검 {record.day.isoformat()} · 단계 {_LEVEL_LABELS[state.level]}"
        f"(전날 {_LEVEL_LABELS[record.previous_level]}) · 고점 대비 −{state.loss_bp / 100:.2f}%"
    ]
    review = record.review
    if review is not None:
        lines += [
            f"  {_SIDE_LABELS.get(order.side, order.side)} {order.symbol} 계획 "
            f"{order.plan_quantity:,} → 리스크 뒤 {order.guarded_quantity:,} · 체결 "
            f"{order.filled_quantity:,} · 미체결 "
            f"{'-' if order.unfilled_bp is None else f'{order.unfilled_bp / 100:.1f}%'}"
            for order in review.orders
        ]
        lines += [f"  ⚠ 한도 위반: {violation}" for violation in review.violations] or [
            "  한도 위반 없음"
        ]
        lines += [f"  기록: {note}" for note in review.notes]
    return "\n".join(lines)


def render_telegram_notice(
    status: PrepareStatus, signal_date: date, detail: str, basis: SignalBasis
) -> str:
    """주문지를 만들지 않았을 때의 알림. 원문 진단은 서버 기록에만 둔다(경로가 담길 수 있다)."""
    when = f"{_day(signal_date)} {_BASIS_LABELS[basis]} 신호"
    if status is PrepareStatus.SIGNAL_SUSPECT:
        return (
            f"<b>S07 주문지 보류</b> · {when}\n"
            f"<blockquote>데이터 누락 의심 — {_html(detail)}</blockquote>\n"
            "확인 뒤 다시 만듭니다."
        )
    reason = _NOTICE_REASONS.get(status, status.value)
    return (
        f"<b>S07 주문지 못 만듦</b> · {when}\n"
        f"<blockquote>{reason} ({status.value})</blockquote>\n"
        "자세한 내용은 서버 기록에 있습니다."
    )


def _telegram_note(line: RebalanceLine) -> str:
    """주문지 줄 아래 한 줄. 도메인이 넘긴 원인 칸으로 고른다(사유 문장을 쪼개지 않는다,
    2026-10-22 리뷰 #607). 이 칸이 없는 옛 주문안은 사유 문장을 그대로 싣는다."""
    if line.cause is LineCause.SIGNAL_MISSING:
        return f"⚠️ 신호에서 빠짐 · {_html(line.missing_why)} ({_html(line.last_seen)})"
    if line.cause is LineCause.RESIZED:
        return "비중 조정"
    if line.cause is LineCause.OUTSIDE_BUFFER:
        return f"순위 {line.rank}위"
    if line.cause is LineCause.NEW_TOP:
        return ""
    return _html(line.reason)


def _section(title: str, items: list[str]) -> list[str]:
    if not items:
        return []
    joiner = "\n\n" if any("\n" in item for item in items) else "\n"
    return [f"<b>{title}</b>\n<blockquote>{joiner.join(items)}</blockquote>"]


def _won(amount_krw: int) -> str:
    """만 원 단위로 반올림해 `1억 96만`·`963만`처럼 쓴다."""
    man = (amount_krw + 5_000) // 10_000
    eok, rest = divmod(man, 10_000)
    if not eok:
        return f"{rest:,}만"
    return f"{eok:,}억 {rest:,}만" if rest else f"{eok:,}억"


def _day(day: date) -> str:
    return f"{day.month}/{day.day}({_WEEKDAYS[day.weekday()]})"


def _object_particle(word: str) -> str:
    """마지막 글자에 받침이 있으면 `을`, 없으면 `를`. 한글이 아니면 `을(를)`."""
    return _particle(word, "을", "를")


def _topic_particle(word: str) -> str:
    """마지막 글자에 받침이 있으면 `은`, 없으면 `는`. 한글이 아니면 `은(는)`."""
    return _particle(word, "은", "는")


def _particle(word: str, after_final: str, after_vowel: str) -> str:
    last = word[-1:]
    if not "가" <= last <= "힣":
        return f"{after_final}({after_vowel})"
    return after_final if (ord(last) - ord("가")) % 28 else after_vowel


def _html(text: str) -> str:
    return html.escape(text, quote=False)


# 위험 보고 시나리오 이름(2026-10-31 사용자 승인 B1~B5). 구간은 보고에 실린 날짜로 붙인다.
_SCENARIO_LABELS = {
    "2020-03": "2020년 3월 급락",
    "2024-08-05": "2024-08-05 폭락",
    "2026-07": "2026년 7월 급락",
    GAP_SCENARIO: "종목 하나 −30% 갭",
    CIRCUIT_SCENARIO: "서킷브레이커(코스피 −20%, 그날 매도 불가)",
}


def _signed(value: float) -> str:
    """수익률을 `−3.2%`·`+1.0%`로(음수는 리스크 단계 글과 같은 − 기호)."""
    return f"{'−' if value < 0 else '+'}{abs(value) * 100:.1f}%"


def _scenario_text(item: ScenarioResult, names: dict[str, str]) -> str:
    label = _SCENARIO_LABELS.get(item.key, item.key)
    if item.start is not None and item.end is not None:
        label += f" {item.start.isoformat()}→{item.end.isoformat()}"
    if not item.lines:
        return f"{label}: 가격이 없어 계산하지 못함"
    parts = [f"{label}: {_signed(item.portfolio_return)} ({_signed_won(item.loss_krw)})"]
    if item.key == GAP_SCENARIO:
        symbol = item.lines[0].symbol
        parts.append(names.get(symbol, symbol))
    if item.kospi_return is not None and item.key != CIRCUIT_SCENARIO:
        parts.append(f"코스피 {_signed(item.kospi_return)}")
    parts.append(f"낙폭 단계 {_LEVEL_LABELS[item.level_after]}")
    proxies = [names.get(line.symbol, line.symbol) for line in item.lines if line.proxy]
    if proxies:
        parts.append(f"대용 {', '.join(proxies)}(베타 × 코스피)")
    if item.missing:
        parts.append(f"뺀 종목 {', '.join(names.get(s, s) for s in item.missing)}")
    return " · ".join(parts)


def _signed_won(amount_krw: int) -> str:
    return f"{'−' if amount_krw < 0 else '+'}{_won(abs(amount_krw))}원"


def _risk_report_lines(report: RiskReport) -> tuple[list[str], list[str], list[str], list[str]]:
    """(머리, 변동성·손실, 시나리오, 알림) 줄. 글 모양만 다르고 숫자는 둘이 같다."""
    names = dict(report.names)
    state = report.state
    head = [
        f"총자산 {report.equity_krw:,}원 · 고점 대비 −{state.loss_bp / 100:.2f}% "
        f"(단계 {_LEVEL_LABELS[state.level]})"
    ]
    period = report.account_period
    if period is not None:
        head.append(
            f"계좌 {period.start.isoformat()}→{period.end.isoformat()} "
            f"{_signed(period.account_return)} · 같은 기간 코스피 {_signed(period.kospi_return)}"
        )
    for stat in report.account_volatility:
        if stat.value is not None:
            yearly = annualized(stat.value) * 100
            head.append(f"계좌 실적 변동성(연) {stat.sessions}일 {yearly:.0f}%")
    vol = " · ".join(
        f"{stat.sessions}일 {annualized(stat.value) * 100:.0f}%"
        if stat.value is not None
        else f"{stat.sessions}일 표본 부족({stat.used})"
        for stat in report.volatility
    )
    tail = report.tail
    if tail.expected_shortfall is not None:
        es = (
            f"하루 기대 손실(97.5% ES) {_signed(tail.expected_shortfall)} "
            f"({_signed_won(round(report.equity_krw * tail.expected_shortfall))}) · "
            f"{tail.used}일 중 나쁜 {tail.tail}일 평균"
        )
    else:
        es = f"하루 기대 손실(97.5% ES) 표본 부족({tail.used})"
    beta = " · ".join(
        f"{stat.sessions}일 {stat.value:.2f}"
        if stat.value is not None
        else f"{stat.sessions}일 표본 부족({stat.used})"
        for stat in report.beta
    )
    top = report.concentration
    risk = [
        f"변동성(연) {vol}",
        es,
        f"코스피 베타 {beta}",
        f"비중 1위 {top.top1 * 100:.1f}% · 상위 3 {top.top3 * 100:.1f}% · "
        f"상위 5 {top.top5 * 100:.1f}% · 현금 {top.cash * 100:.1f}% · {top.count}종목",
    ]
    scenarios = [_scenario_text(item, names) for item in report.scenarios]
    notes: list[str] = []
    if report.dropped:
        dropped = ", ".join(
            f"{names.get(d.symbol, d.symbol)} {d.day.isoformat()} {_signed(d.stock_return)}"
            for d in report.dropped
        )
        notes.append(f"가격제한 밖이라 뺀 하루 수익률: {dropped}")
    if report.missing_pairs:
        notes.append(f"최근 {tail.sessions}일 중 가격이 없어 뺀 날 {report.missing_pairs}일")
    return head, risk, scenarios, notes


def _history_note(report: RiskReport) -> str:
    end = "없음" if report.history_end is None else report.history_end.isoformat()
    return f"지금 보유를 과거 가격에 대입, 가격은 {end}까지"


def render_risk_report(report: RiskReport) -> str:
    """사람이 읽는 위험 보고(장 마감 로그용). 판단에 쓰지 않는다."""
    head, risk, scenarios, notes = _risk_report_lines(report)
    lines = [f"위험 보고 {report.day.isoformat()} 장 마감 · 판단에 쓰지 않음", *head]
    lines += [f"[{_history_note(report)}]", *risk, "스트레스:", *(f"  {s}" for s in scenarios)]
    return "\n".join([*lines, *notes])


def render_risk_report_telegram(report: RiskReport) -> str:
    """텔레그램 위험 보고(HTML, 주문지와 같은 굵게·인용 상자). 보내는 곳·때는 서버 설정이 정한다."""
    head, risk, scenarios, notes = _risk_report_lines(report)
    parts = [
        f"<b>S07 위험 보고</b> · {_day(report.day)} 장 마감",
        f"<blockquote>{_html(chr(10).join(head))}</blockquote>",
        f"<b>변동성·손실</b> ({_html(_history_note(report))})",
        f"<blockquote>{_html(chr(10).join(risk))}</blockquote>",
        "<b>스트레스</b> (손실 · 그때 코스피 · 그 손실이면 낙폭 단계)",
        f"<blockquote>{_html(chr(10).join(scenarios))}</blockquote>",
    ]
    parts += [_html(note) for note in notes]
    parts.append("판단에 쓰지 않는 보고입니다.")
    return "\n".join(parts)
