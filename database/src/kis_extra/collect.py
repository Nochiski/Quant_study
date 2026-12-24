"""과거를 다시 받을 수 없는 KIS 자료의 매일 받기 — `python -m kis_extra.collect`(N-90).

  자료       선물 · 콜 · 풋 투자자별 매매 7개(키를 쓰는 조회)와 종목 마스터 파일 2개(키 없는 공개 파일, `kis_extra.master`).
             모두 '지금 값'만 주고 날짜를 고를 수 없다. 거래일(KST)에만 받고, 받은 날을 거래일로 적는다.
  다시 받기  그날 이미 받은 조회는 부르지 않는다. 같은 명령을 한 번 더 돌리면 못 받은 것만 다시 부른다. 마스터 파일은 돌릴
             때마다 받는다 — 하루에 여러 번 바뀌고, 같은 파일이면 받은 시각만 남는다.
  격리       하나가 실패해도 나머지는 받는다. 토큰을 못 받거나 유량 초과가 이어지면 같은 키라 남은 조회를 부르지 않는다
             (마스터 파일은 키가 없어 그대로 받는다).
  그날 값    `DAY_FROM` 부터 `NIGHT_SESSION` 전까지 받은 것만 그날 값(`is_day_value=1`)이다 — 18:00 에 야간장이 열린다. 그
             밖의 시각에 받은 것도 저장은 하지만 실패(`outside_window`)로 남긴다. `DAY_FROM` 이 17:00 인 것은 정규장이 한
             시간 늦게 끝나는 날(수능일)에도 파생 정규장이 끝난 뒤여야 해서다. 모양이 다르거나 72칸(`DERIV_COLUMNS`)에 숫자가
             아닌 값이 있거나(`shape`), 72칸이 전부 0 이거나(`all_zero`), 앞 거래일에 받은 값과 72칸이 같은 응답(`stale`)도 저장은
             하되 그날 값이 아니고, 다음 실행이 다시 부른다.
  순서       그날 덜 불러 본 조회부터 부른다 — 앞 조회가 응답 없이 시간을 다 써도 다음 실행은 뒤 조회에서 시작한다. 부르기 전에
             `started` 를 적어 두므로 중간에 끊긴 조회도 불러 본 것으로 센다.
  `--init`     원장 파일을 처음 한 번 만든다. 이미 있으면 실패다. 외부 호출은 없다.
  `--master`   마스터 파일만 받는다(장 열리기 전 실행). 이어서 직전 거래일을 확인한다: 그날 값이 없는 조회나 받지 못한 마스터
               파일이 있으면 `RC_LOST` 다. 이 자료는 놓치면 다시 받을 수 없어서 실행이 아예 없던 날도 여기서 드러나야 한다.
               원장을 만든 날(`--init`)보다 앞은 보지 않는다. 원장이나 달력을 쓸 수 없을 때도 `RC_LOST` 다.
  `--observe`  선물 · 옵션을 이미 받았어도 다시 부른다(마스터 파일도 받는다). 값이 바뀌는 시각을 재는 용도라 아무 시각에나
               돌리고, 시각이 벗어났거나 전부 0 이거나 직전 값과 같은 것을 실패로 세지 않는다.
  `--rebuild-master`  남아 있는 원본 파일로 마스터 표를 다시 만든다. 외부 호출은 없다.

호출 · 재시도 · 유량 물러섬은 `kis_daily.call_body`(신용잔고와 같은 규칙)이다. KIS 고객 이용약관 제5조 ③ 때문에 이 값은
발송물 · 공유물에 싣지 않는다. 마지막 줄이 실행 요약이다(래퍼가 알림 본문으로 쓴다).
종료코드: 0 전부 받음 · 휴장일 · 6(`RC_LOST`) `--master` 실행만 — 직전 거래일 자료가 빠졌거나 원장 · 달력을 쓸 수 없다 · 5 못 받은 조회가 있다 · 1 원장 파일이나 달력을 쓸 수 없음 · 예상 밖 예외 · 2 인자 오류.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sqlite3
import sys
import traceback
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import requests
from daily import calendar as trading_calendar
from daily import kis_daily
from daily.runlog import TS_FORMAT
from macro import store as ledger
from macro.tally import Tally

from kis_extra import master, store

DAY_FROM = dt.time(17, 0)
NIGHT_SESSION = dt.time(18, 0)
MARKET_OPEN = dt.time(9, 0)
_URL = "/uapi/domestic-stock/v1/quotations/inquire-investor-time-by-market"
_TR = "FHPTJ04030000"
_TABLE = "kis_deriv_investor"
RC_LOST = 6
_NUMBER = re.compile(r"[+-]?\d+(\.\d+)?")
_VOL_NET = {"pe_fund", "etc_orgt", "etc_corp"}      # 순매수 수량 칸 이름이 이 셋만 `ntby_vol` 이다
DERIV_COLUMNS = tuple(
    f"{who}_{what}" for who in ("frgn", "prsn", "orgn", "scrt", "ivtr", "pe_fund", "bank", "insu", "mrbn", "fund",
                                "etc_orgt", "etc_corp")
    for what in ("seln_vol", "shnu_vol", "ntby_vol" if who in _VOL_NET else "ntby_qty", "seln_tr_pbmn", "shnu_tr_pbmn",
                 "ntby_tr_pbmn"))


@dataclass(frozen=True)
class Unit:
    """선물 · 옵션 조회 하나."""

    market: str
    product: str

    @property
    def series(self) -> str:
        return f"{self.market}/{self.product}"

    @property
    def params(self) -> dict[str, str]:
        return {"FID_INPUT_ISCD": self.market, "FID_INPUT_ISCD_2": self.product}


UNITS: tuple[Unit, ...] = (
    Unit("K2I", "F001"), Unit("K2I", "OC01"), Unit("K2I", "OP01"),              # 코스피200 선물 · 콜 · 풋
    Unit("MKI", "F004"), Unit("MKI", "OC02"), Unit("MKI", "OP02"),              # 미니
    Unit("999", "S001"),                                                        # 주식선물
)


@dataclass(frozen=True)
class Outcome:
    status: str                          # ok · no_data · shape · all_zero · stale · outside_window · token · quota · retry · error
    note: str = ""
    n_calls: int = 0
    n_rows: int = 0
    n_new: int = 0


@dataclass(frozen=True)
class RunResult:
    tally: Tally
    failed: list[str]                    # 못 받은 것과 이유
    notes: list[str]                     # 받았지만 눈여겨볼 것


def _shape_note(rows: Sequence[Mapping[str, object]], odd: str | None) -> str:
    if odd and odd != "out_is_object":       # 행 하나를 배열이 아니라 객체로 줘도 같은 값이다
        return f"output {odd}"
    if len(rows) != 1:
        return f"행 {len(rows)}"
    missing = [c for c in DERIV_COLUMNS if c not in rows[0]]
    if missing:
        return "칸 없음 " + " ".join(missing[:3])
    unreadable = [c for c in DERIV_COLUMNS if not _NUMBER.fullmatch(str(rows[0][c]).strip())]
    return "숫자 아님 " + " ".join(unreadable[:3]) if unreadable else ""


def _judge(con: sqlite3.Connection, unit: Unit, trade_date: str, kst: dt.datetime,
           rows: Sequence[Mapping[str, object]], odd: str | None) -> tuple[str, str]:
    """(상태, 비고). `ok` 만 그날 값이다."""
    if note := _shape_note(rows, odd):
        return "shape", note
    values = {c: str(rows[0][c]) for c in DERIV_COLUMNS}
    if not any(ch in "123456789" for v in values.values() for ch in v):
        return "all_zero", ""
    if same := store.seen_before(con, _TABLE, series=unit.series, before=trade_date, values=values):
        return "stale", f"{same} 값과 같다"
    if not DAY_FROM <= kst.time() < NIGHT_SESSION:       # 자정을 넘기면 DAY_FROM 앞이라 저절로 벗어난다
        return "outside_window", f"{kst:%H:%M}"
    return "ok", ""


def _fetch_deriv(con: sqlite3.Connection, ctx: ledger.RunContext, unit: Unit, trade_date: str) -> Outcome:
    res = kis_daily.call_body(_URL, _TR, unit.params, f"deriv {unit.series}")
    at = ctx.clock()
    fetched_at = at.strftime(TS_FORMAT)
    if res.body is not None:
        with con:                        # 칸으로 풀지 못해도 본문은 남는다
            store.store_response(con, res.body, trade_date=trade_date, series=unit.series, params=unit.params, ctx=ctx,
                                 fetched_at=fetched_at)
    if res.verdict != "ok" or not isinstance(res.body, dict):
        return Outcome(res.verdict, res.code, res.n_calls)
    if "output" not in res.body:
        names = [k for k in res.body if k not in ("rt_cd", "msg_cd", "msg1")]
        return Outcome("shape", f"output 없음 — 받은 이름 {' '.join(names[:5]) or '없음'}", res.n_calls)
    from backfill_kis import (
        normalize,  # 지연 import — api 가 import 시점에 비밀 파일(QL_ENV)을 요구한다
    )

    rows, odd = normalize(res.body, "output")
    if not any(rows):
        shape = odd and odd != "out_is_object"
        return Outcome("shape" if shape else "no_data", f"output {odd}" if shape else "", res.n_calls)
    status, note = _judge(con, unit, trade_date, at.astimezone(ledger.KST), rows, odd)
    try:
        n_new = store.store_snapshot(con, _TABLE, rows, trade_date=trade_date, series=unit.series, params=unit.params,
                                     ctx=ctx, fetched_at=fetched_at, is_day_value=status == "ok")
    except store.BadColumns as e:
        return Outcome("shape", str(e), res.n_calls)
    return Outcome(status, note, res.n_calls, len(rows), n_new)


def _fetch_master(con: sqlite3.Connection, ctx: ledger.RunContext, market: master.Market, trade_date: str) -> Outcome:
    try:
        body, last_modified = master.download(market)
    except requests.RequestException as e:
        return Outcome("error", type(e).__name__, 1)
    at = ctx.clock()
    with con:                            # 표로 풀지 못해도 원본은 남는다
        file_id = master.store_file(con, market, body, trade_date=trade_date, fetched_at=at.strftime(TS_FORMAT),
                                    last_modified=last_modified, run_id=ctx.run_id,
                                    is_before_open=at.astimezone(ledger.KST).time() < MARKET_OPEN)
    try:
        n_new = master.build_rows(con, market, file_id)
    except master.BadFile as e:
        return Outcome("shape", f"{e} file_id={file_id}", 1)
    note = "" if master.count_lendable(con, file_id) else "대주 가능 0종목"
    return Outcome("ok", note, 1, n_new, n_new)


def run(con: sqlite3.Connection, ctx: ledger.RunContext, trade_date: dt.date, *, observe: bool,
        master_only: bool) -> RunResult:
    """그날 못 받은 조회와 마스터 파일을 받는다."""
    day = trade_date.strftime("%Y%m%d")
    units = [] if master_only else [u for u in UNITS if observe or day not in ledger.ok_dates(con, "deriv", u.series)]
    tried = dict(con.execute("SELECT series, count(*) FROM ingest_log WHERE source='deriv' AND req_from=? "
                             "AND status='started' GROUP BY series", (day,)).fetchall())
    units.sort(key=lambda u: tried.get(u.series, 0))
    tally = Tally("kis_extra")
    failed: list[str] = []
    notes: list[str] = []

    def log(source: str, series: str, out: Outcome) -> None:
        with con:
            ledger.log(con, ctx, source=source, series=series, req_from=day, req_to=day, n_calls=out.n_calls,
                       n_rows=out.n_rows, n_new=out.n_new, status=out.status, note=out.note, backfill=ctx.backfill)

    def one(source: str, series: str, fetch: Callable[[], Outcome]) -> str:
        log(source, series, Outcome("started"))
        try:
            with con:
                out = fetch()
        except Exception as e:  # noqa: BLE001  # reason: 서로 격리 — 하나가 죽어도 다시 못 받는 나머지는 끝까지 받는다
            traceback.print_exc()
            out = Outcome("exception", type(e).__name__)
        log(source, series, out)
        tally.n_calls += out.n_calls
        tally.n_new += out.n_new
        if out.status == "ok" or (observe and out.status in ("outside_window", "all_zero", "stale")):
            tally.ok += 1
            if out.status == "ok" and out.note:
                notes.append(f"{source} {series}({out.note})")
        else:
            tally.failed += 1
            failed.append(f"{source} {series}({f'{out.status} {out.note}'.strip()})")
        return out.status

    # 시각에 매인 선물 · 옵션을 먼저 받는다
    for i, unit in enumerate(units):
        status = one("deriv", unit.series, lambda unit=unit: _fetch_deriv(con, ctx, unit, day))
        if status in ("token", "quota"):
            tally.stopped = status
            tally.skipped = len(units) - i - 1
            break
    for market in master.MARKETS:
        one("master", market.name, lambda market=market: _fetch_master(con, ctx, market, day))
    return RunResult(tally, failed, notes)


def _reason(con: sqlite3.Connection, source: str, series: str, day: str) -> str:
    """그날 기록된 상태를 일어난 순서로 잇는다. 시작만 하고 끊긴 시도는 '끝나지 않음'이다."""
    seen: list[str] = []
    for status, note in con.execute("SELECT status, note FROM ingest_log WHERE source=? AND series=? AND req_from=? "
                                    "ORDER BY id", (source, series, day)):
        if seen and seen[-1] == "끝나지 않음":
            seen.pop()
        seen.append("끝나지 않음" if status == "started" else f"{status} {note}".strip())
    return " → ".join(dict.fromkeys(seen)) or "실행 기록 없음"


def _made_on(con: sqlite3.Connection) -> dt.date:
    """원장을 만든 날(KST). 기록이 없으면 `date.min`."""
    made = con.execute("SELECT started_utc FROM run_log WHERE args='--init' ORDER BY run_id LIMIT 1").fetchone()
    if not made:
        return dt.date.min
    return dt.datetime.strptime(made[0], TS_FORMAT).replace(tzinfo=dt.UTC).astimezone(ledger.KST).date()


def lost_on(con: sqlite3.Connection, trade_date: dt.date) -> list[str]:
    """그날 빠진 것과 이유. 같은 이유끼리 묶는다."""
    day = trade_date.strftime("%Y%m%d")
    lost = [("deriv", u.series) for u in UNITS if not store.has_day_value(con, _TABLE, trade_date=day, series=u.series)]
    lost += [("master", m.name) for m in master.MARKETS if not master.received(con, m, day)]
    groups: dict[tuple[str, str], list[str]] = {}
    for source, series in lost:
        groups.setdefault((source, _reason(con, source, series, day)), []).append(series)
    return [f"{source} {' · '.join(names)}({why})" for (source, why), names in groups.items()]


def lost_summary(con: sqlite3.Connection, calendar: trading_calendar.Calendar, previous: dt.date) -> str:
    """직전 거래일에 빠진 것이 있으면 알림 한 줄. 없거나 원장을 만든 날보다 앞이면 빈 글자다."""
    made = _made_on(con)
    lost = lost_on(con, previous) if previous >= made else []
    if not lost:
        return ""
    whole = "온전한 날 없음"
    day = previous
    try:
        while (day := calendar.prev_trading_day(day)) >= made:
            if not lost_on(con, day):
                whole = f"마지막으로 온전한 날 {day}"
                break
    except KeyError:                     # 달력이 덮지 않는 해까지 거슬러 갔다
        pass
    return f"직전 거래일 {previous} 빠짐({whole}): " + ", ".join(lost)


def main(argv: Sequence[str] | None = None, clock: Callable[[], dt.datetime] | None = None) -> int:
    p = argparse.ArgumentParser(prog="kis_extra.collect", description="과거를 다시 받을 수 없는 KIS 자료 매일 받기 (N-90)")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--init", action="store_true", help="원장 파일을 처음 한 번 만든다")
    mode.add_argument("--observe", action="store_true", help="이미 받았어도 다시 받는다(값이 바뀌는 시각 관측)")
    mode.add_argument("--master", action="store_true", help="종목 마스터 파일만 받는다")
    mode.add_argument("--rebuild-master", action="store_true", help="남아 있는 원본으로 마스터 표를 다시 만든다")
    a = p.parse_args(argv)
    clock = clock or (lambda: dt.datetime.now(dt.UTC))
    base = Path(os.environ.get("QL_HOME") or Path(__file__).resolve().parents[2])
    db = base / "data" / "raw" / "kis_extra.db"
    if a.init:
        try:
            store.create(db, clock)
        except FileExistsError as e:
            print(f"[kis_extra] {e}")
            return 1
        print(f"[kis_extra] 원장을 만들었다: data/raw/{db.name}")
        return 0

    try:
        return _collect(a, " ".join(argv if argv is not None else sys.argv[1:]), clock, base, db)
    except sqlite3.DatabaseError as e:
        if not a.master:
            raise
        traceback.print_exc()
        print(f"[kis_extra] 원장을 쓸 수 없다: data/raw/{db.name} {type(e).__name__}: {e}")
        return RC_LOST


def _collect(a: argparse.Namespace, args: str, clock: Callable[[], dt.datetime], base: Path, db: Path) -> int:
    trade_date = clock().astimezone(ledger.KST).date()
    try:
        con = store.open_ledger(db)
    except store.LedgerMissing as e:
        print(f"[kis_extra] {e}")
        return RC_LOST if a.master else 1
    try:
        if a.rebuild_master:
            con.execute("BEGIN")
            with con:
                n, bad = master.rebuild(con)
            print(f"[kis_extra] 마스터 표를 다시 만들었다: {n}행" + (" | 못 푼 파일: " + ", ".join(bad) if bad else ""))
            return 5 if bad else 0
        try:
            calendar = trading_calendar.load(base / "data" / "calendar")
            trading = calendar.is_trading_day(trade_date)
            previous = calendar.prev_trading_day(trade_date) if a.master and trading else None
        except (trading_calendar.CalendarUnavailable, KeyError) as e:
            traceback.print_exc()            # 경로가 든 자세한 이유는 로그에만 — 마지막 줄은 텔레그램으로 나간다
            print(f"[kis_extra] 달력을 쓸 수 없어 멈춘다: date={trade_date} {type(e).__name__}")
            return RC_LOST if a.master else 1
        if not trading:
            print(f"[kis_extra] {trade_date} 휴장일 — 부르지 않는다")
            return 0
        ctx = ledger.start_run(con, backfill=False, args=args, clock=clock)
        got = run(con, ctx, trade_date, observe=a.observe, master_only=a.master)
        lost = lost_summary(con, calendar, previous) if previous else ""
        summary = f"[kis_extra] run={ctx.run_id} {trade_date} {got.tally.line()}"
        if lost:
            summary += f" | {lost}"
        if got.failed:
            summary += " | 못 받음: " + ", ".join(got.failed)
        if got.notes:
            summary += " | 참고: " + ", ".join(got.notes)
        ledger.finish_run(con, ctx, summary)
    finally:
        con.close()
    print(summary)
    if lost:
        return RC_LOST
    return 0 if got.tally.clean else 5


if __name__ == "__main__":
    sys.exit(main())
