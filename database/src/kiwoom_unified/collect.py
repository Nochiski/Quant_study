"""KRX + 넥스트레이드 합친 투자자별 수급의 매일 받기 - `python -m kiwoom_unified.collect`(N-130).

  받기       `ka10060` 을 종목마다 한 번, 종목코드 뒤에 `_AL` 을 붙여 부른다. 요청 인자 · 재시도 · 유량 물러섬 · 토큰 규칙은
             `daily.kw_daily` 의 `TRS["ka10060"]` · `call_tr` 그대로다(8005 는 `api.kiwoom` 이 한 번 다시 받는다). 한 콜이
             최신부터 최대 100거래일을 주므로 하루를 놓쳐도 다음 날 함께 온다 - 그날 다시 부르는 길은 없다.
  대상       그날(없으면 그 앞 가장 최근) 키움 마스터 스냅샷(`kiwoom.db` `ka10099_stock_master`)의 `nxtEnable='Y'` ∪ 최근
             `KEEP_DAYS` 거래일 안에 받은 적이 있는(`ok`) 종목. 빠진 종목의 마지막 날 값이 뒤에 고쳐질 수 있어서다. 스냅샷이
             없거나 `Y` 가 0종목이면 부르지 않는다(`no_snapshot`). 한 실행에 `MAX_CALLS` 종목까지만 부른다.
  순서       거래일에만, `NOT_BEFORE` 뒤에만 부른다. 그날 저녁 키움 받기(`daily_run.db` 의 `kiwoom_fetch`)가 아직 돌면 1분
             간격으로 `WAIT_MAX` 까지 기다리고(그날 끝난 줄이 아직 없어도 기다린다), 그래도 안 끝나면 부르지 않는다(`evening_busy`) - 초당 상한이 키 하나에 묶여 있다.
             부르기 시작한 뒤 `RUN_LIMIT` 를 넘기면 남은 종목은 부르지 않는다(`deadline`). 토큰 실패(`api.kiwoom` 이 다시
             받은 뒤에도 8005 · 8001)는 그 자리에서 멈춘다(`stopped`). 받은 것은 종목마다 바로 저장돼 남는다.
             `api.kiwoom` 은 8005 마다 토큰을 강제로 다시 받고 상한 · 기록이 없다 - 같은 키를 쓰는 다른 프로그램의 토큰이
             그때마다 무효가 된다. 그래서 콜 앞뒤로 `api._kw_tok` 이 바뀌면 그 종목 기록과 실행 기록에 적고, 한 실행에서
             `MAX_TOKEN_CHANGES` 번째로 바뀌면 그 종목까지 저장하고 멈춘다(`stopped`). 첫 콜에서 캐시 토큰이 이미 무효라 다시 받은
             한 번은 세지 않는다(콜 앞 토큰이 비어 있다). 그래서 한 실행의 다시 받기는 최대 3번이다. 토큰 받기가 계속 실패하면 종목마다
             error 가 되므로 error 가 `MAX_ERROR_STREAK` 종목 이어져도 멈춘다(사이에 다른 결과가 있으면 다시 센다).
  저장       표 `ka10060_al_investor_flows` - 칸은 응답 칸 이름 그대로, 값은 받은 문자열 그대로. 판본 규칙은
             `macro.store.store_versions`(키 = 종목 · 날짜 · 받은 시각, 직전 판본과 같으면 넣지 않고 다르면 새 판본을 더하며
             옛 판본은 둔다). 종목을 처음 받은 실행이 넣은 줄은 `is_backfill=1` 이다. `is_backfill` 은 종목을 처음 받은
             실행의 표시일 뿐이고, 그날 알 수 있던 값은 `fetched_at_utc` 로 자른다((종목, 날짜)마다 그 시각 이하의 가장 늦은 판본).
             `FIELDS` 밖의 칸이 오면 칸을 더해 함께 저장한다. 판본은 18칸 + 그 응답에 온 칸으로 견주므로 새 칸이 처음 온
             날(사라진 날)은 그 칸이 오는(사라진) 종목의 100거래일만 새 판본이 된다. 대소문자만 다른 칸은 그 종목 error 다.
             날짜(8자리 숫자) 꼴이 아닌 `dt` 줄은 저장하지도 세지도 않는다(N-109 의 합계 줄과 같은 실수를 막는다).
  기록       `unified_run`(실행 한 줄: 시작 · 끝 · 대상 수 · 부른 수 · 상태, detail 에 쓴 마스터 스냅샷 날짜 · 토큰 바뀐 수) ·
             `unified_call`(종목 한 줄: ok · empty ·
             nodata · error, 고른 까닭 nxt · keep, 줄 수, 새 판본 줄 수, 첫 날짜, 끝 날짜). `macro.store` 의 `run_log` 는
             부른 수 · 상태 칸이 없고 `ingest_log` 는 요청 구간만 적어 받은 첫 날 · 끝 날을 둘 곳이 없어 기록에는 쓰지 않는다
             (`--init` 이 만든 때만 `run_log` 에 남는다). 종목 한 줄은 `kw_daily_call`(N-109) 꼴이다.
  검사       기록하고 warn 까지만(종료코드 5). 아침 · 저녁 체인의 판정에 들어가지 않고 `daily_run.db` 에 쓰지 않는다.
             다음 날 아침 건전성 검사가 `unified_run` 을 읽어 그날 끝난 실행이 없으면 warn 으로 싣는다(`kiwoom_unified.run`).
             ① 그날 줄이 온 종목 ≥ 대상의 `MIN_RATIO` ② 그날 거래량이 KRX 원장(`kiwoom.db` `ka10060`, 칸은
             `kw_daily.FIELD_MOVES`)보다 작은 종목 0 ③ 투자자 13칸(`kw_daily.FLOW_KEYS`)이 모두 KRX 원장과 같은 종목이 견준
             종목의 절반 이하 - 넘으면 원천이 합치지 않은 값을 준 것일 수 있다 ④ 받은 칸 이름 = `FIELDS`.
  파일       `--init` 으로 처음 한 번만 만든다. 매일 실행은 파일이 없거나 0바이트면 새로 만들지 않고 실패한다(`kis_extra.store`
             의 `create` · `open_ledger` 그대로, N-90 - 만든 때가 `run_log` 에 남는다).
             `kiwoom.db` · `daily_run.db` 는 읽기 전용으로만 연다.

마지막 줄이 실행 요약이다(래퍼가 알림 본문으로 쓴다).
종료코드: 0 받음 · 휴장일 · 1 파일 · 달력을 쓸 수 없음 · 예상 밖 예외 · 2 인자 오류 · 4 `NOT_BEFORE` 앞 · 5 warn(검사에 걸림 ·
멈춤 · 기다림 끝 · 스냅샷 없음 · 실패한 종목).
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import signal
import sqlite3
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

from daily import calendar as trading_calendar
from daily import kw_daily
from daily.runlog import TS_FORMAT
from kis_extra import store as kis_store
from macro import store as ledger

KST = ledger.KST
SUFFIX = "_AL"                                   # KRX + 넥스트레이드. `_NX` 는 합친 값에서 KRX 를 빼면 나와 받지 않는다
SPEC = kw_daily.TRS["ka10060"]
FIELDS = kw_daily.KA10060_COLS
TABLE = "ka10060_al_investor_flows"
NOT_BEFORE = dt.time(21, 5)                      # 저녁 키움 받기 시각 - daily_evening.sh 의 QL_KW_EVENING_HHMM 기본값과 짝
WAIT_STEP = dt.timedelta(minutes=1)
WAIT_MAX = dt.timedelta(minutes=20)
RUN_LIMIT = dt.timedelta(minutes=6)              # 기다림을 뺀 부르기 상한
MAX_CALLS = 800
MAX_TOKEN_CHANGES = 2                            # 한 실행에서 토큰이 이만큼 바뀌면 멈춘다(한 번은 만료 갱신일 수 있다)
MAX_ERROR_STREAK = 5
KEEP_DAYS = 10
MIN_RATIO = 0.98
RUN_TABLE = "unified_run"                        # 아침 건전성 검사(`daily.ledger_health`)가 읽는다
FINISHED = ("ok", "warn")                        # 다 부르고 끝난 실행의 상태
RC_EARLY = 4
RC_WARN = 5
_DATE = re.compile(r"\d{8}")
_COLUMN = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_META = {"series", "req_from", "req_to", "fetched_at_utc", "run_id", "is_backfill", "row_hash"}   # store_versions 의 칸
_VOLUME, _VOLUME_OLD = kw_daily.FIELD_MOVES["ka10060"]

_DDL = (
    """CREATE TABLE IF NOT EXISTS unified_run (
  run_id INTEGER PRIMARY KEY AUTOINCREMENT, trade_date TEXT NOT NULL, started_utc TEXT NOT NULL, ended_utc TEXT,
  n_requested INTEGER, n_calls INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL, detail TEXT)""",
    """CREATE TABLE IF NOT EXISTS unified_call (
  run_id INTEGER NOT NULL, trade_date TEXT NOT NULL, ticker TEXT NOT NULL, fetched_at_utc TEXT NOT NULL,
  target TEXT NOT NULL, status TEXT NOT NULL, n_rows INTEGER NOT NULL, n_new INTEGER NOT NULL, first_dt TEXT,
  last_dt TEXT, code TEXT, note TEXT, PRIMARY KEY (run_id, ticker))""",
)


@dataclass
class Tally:
    """한 실행의 집계와 검사 재료."""

    n_calls: int = 0
    n_new: int = 0
    status: dict[str, int] = field(default_factory=dict)          # 종목 결과 → 수
    got_day: dict[str, Mapping[str, object]] = field(default_factory=dict)   # 그날 줄이 온 종목 → 그 줄
    unknown: set[str] = field(default_factory=set)                # 응답 줄에 있던 `FIELDS` 밖 칸
    missing: set[str] = field(default_factory=set)                # 응답 줄에 없던 `FIELDS` 칸(줄마다 본다)
    stopped: str = ""
    token_changes: int = 0
    error_streak: int = 0


def open_ledger(path: Path) -> sqlite3.Connection:
    """파일 규칙(없거나 0바이트면 `LedgerMissing`)은 `kis_extra.store` 그대로이고, 기록 표만 더한다."""
    con = kis_store.open_ledger(path)
    for ddl in _DDL:
        con.execute(ddl)
    con.commit()
    return con


def _read_only(path: Path) -> sqlite3.Connection | None:
    if not path.exists():
        return None
    return sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)


def evening_busy(run_db: Path, day: str) -> bool:
    """그날 저녁 키움 받기(`kw_daily` 의 런 source)의 마지막 줄이 `running` 이거나 그날 줄이 아직 없는가.

    마지막 줄만 본다 - 예외로 끊겨 `running` 이 남은 줄 뒤에 손으로 다시 돌려 끝났으면 부른다.
    줄이 없는 것도 기다린다 - 저녁 받기는 21:05 뒤 요청 종목을 고른 다음에야 `running` 줄을 남기므로, 늦게 시작한
    날에 그 줄이 생기기 전이면 같은 키의 초당 상한을 함께 쓰게 된다.
    """
    con = _read_only(run_db)
    if con is None:
        return True
    try:
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='run'").fetchone() is None:
            return True
        last = con.execute("SELECT status FROM run WHERE source=? AND date=? ORDER BY run_id DESC LIMIT 1",
                           (kw_daily.FETCH_SOURCE, day)).fetchone()
    finally:
        con.close()
    return last is None or last[0] == "running"


def targets(kiwoom_db: Path, con: sqlite3.Connection, day: str,
            keep_from: str) -> tuple[dict[str, str], str, str | None]:
    """(부를 종목 → 고른 까닭 `nxt` · `keep`, 못 고른 이유, 쓴 마스터 스냅샷 날짜). 넥스트레이드 종목을 앞에, 최근에 받았던 종목을 뒤에 둔다.

    `keep` 은 넥스트레이드 종목으로 받은(`target='nxt'` · `ok`) 날만 센다 - `keep` 으로 받은 날까지 세면 한 번 빠진 종목을
    끝없이 부른다.
    """
    kw = _read_only(kiwoom_db)
    if kw is None:
        return {}, "kiwoom.db 없음", None
    try:
        snap = kw.execute("SELECT MAX(snap_date) FROM ka10099_stock_master WHERE snap_date<=?", (day,)).fetchone()[0]
        nxt = sorted(str(r[0]) for r in kw.execute(
            "SELECT code FROM ka10099_stock_master WHERE snap_date=? AND nxtEnable='Y'", (snap,)))
    except sqlite3.OperationalError as e:             # 표 · 칸이 없다
        return {}, f"마스터 스냅샷을 읽을 수 없다: {e}", None
    finally:
        kw.close()
    if not nxt:
        return {}, f"마스터 스냅샷 {snap or '없음'} 의 nxtEnable='Y' 0종목", snap
    recent = {str(r[0]) for r in con.execute(
        "SELECT DISTINCT ticker FROM unified_call WHERE target='nxt' AND status='ok' AND trade_date>=? "
        "AND trade_date<?", (keep_from, day))}
    return dict.fromkeys(nxt, "nxt") | dict.fromkeys(sorted(recent - set(nxt)), "keep"), "", snap


def _stored_columns(con: sqlite3.Connection) -> list[str]:
    return [str(r[1]) for r in con.execute(f"PRAGMA table_info({TABLE})") if str(r[1]) not in _META]


def store(con: sqlite3.Connection, ctx: ledger.RunContext, ticker: str, day: str,
          rows: Sequence[Mapping[str, object]], fetched_at: str) -> int:
    """날짜 줄을 판본 규칙대로 넣고 새 판본 줄 수를 돌려준다. 커밋은 호출부가 한다."""
    names = list(dict.fromkeys(k for r in rows for k in r))
    bad = [c for c in names if not _COLUMN.fullmatch(c) or c.lower() in _META]
    if bad:
        raise ledger.ShapeError(f"칸 이름을 표에 쓸 수 없다: ticker={ticker} {bad[:3]}")
    have = _stored_columns(con)
    known = {c.lower(): c for c in (*have, *FIELDS)}     # SQLite 는 칸 이름의 대소문자를 가리지 않는다
    if len({c.lower() for c in names}) != len(names) or any(known.get(c.lower(), c) != c for c in names):
        raise ledger.ShapeError(f"칸 이름이 대소문자만 다르다: ticker={ticker} {names}")
    for c in names:
        if have and c not in have:
            con.execute(f'ALTER TABLE {TABLE} ADD COLUMN "{c}" TEXT')
    # 판본 해시는 18칸 + 이 응답에 온 칸으로만 잰다 - 표에 칸이 늘어도 그 칸이 없는 종목의 판본은 그대로다
    columns = [*FIELDS, *(c for c in names if c not in FIELDS)]
    backfill = not have or con.execute(f"SELECT 1 FROM {TABLE} WHERE series=? LIMIT 1", (ticker,)).fetchone() is None
    got = ledger.store_versions(con, ledger.SeriesTable(TABLE, tuple(columns), "dt"), ticker,
                                [{c: r.get(c) for c in columns} for r in rows], ctx=ctx, req_from=day, req_to=day,
                                fetched_at=fetched_at, backfill=backfill)
    return got.n_new


def fetch_one(con: sqlite3.Connection, ctx: ledger.RunContext, client: ModuleType, ticker: str, target: str,
              day: str, tally: Tally) -> bool:
    """종목 하나를 받아 저장하고 기록 한 줄을 남긴다. 멈춰야 하면 False(토큰 실패 · 토큰이 두 번 바뀜 · error 연속)."""
    fetched_at = ctx.now()
    token = getattr(client, "_kw_tok", None)         # `api.py` 는 다시 받은 횟수를 내주지 않는다 - 비공개 이름에 기댄다
    out = kw_daily.call_tr(client, SPEC, ticker + SUFFIX, day)
    changed = token is not None and getattr(client, "_kw_tok", None) != token
    tally.token_changes += changed
    tally.n_calls += 1
    rows = [r for r in out.rows if _DATE.fullmatch(str(r.get("dt", "")))]
    odd = len(out.rows) - len(rows)
    note = f"날짜 꼴 아닌 줄 {odd}" if odd else ""
    n_new = 0
    if out.status is kw_daily.CallStatus.OK:
        status = "ok" if rows else "empty"
        for r in rows:
            tally.unknown.update(set(r) - set(FIELDS))
            tally.missing.update(set(FIELDS) - set(r))
        try:
            with con:
                n_new = store(con, ctx, ticker, day, rows, fetched_at)
        except ledger.ShapeError as e:
            status, note = "error", str(e)[:200]
    else:
        status, note = ("nodata" if out.status is kw_daily.CallStatus.NODATA else "error"), out.detail[:200]
    if status == "ok":
        tally.got_day.update((ticker, r) for r in rows if str(r["dt"]) == day)
    dts = sorted(str(r["dt"]) for r in rows) if status == "ok" else []
    with con:
        con.execute("INSERT INTO unified_call VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (ctx.run_id, day, ticker, fetched_at, target, status, len(rows) if status == "ok" else 0, n_new,
                     dts[0] if dts else None, dts[-1] if dts else None, out.code,
                     " | ".join(filter(None, (f"토큰 바뀜 {tally.token_changes}번째" if changed else "", note)))))
    tally.status[status] = tally.status.get(status, 0) + 1
    tally.n_new += n_new
    tally.error_streak = tally.error_streak + 1 if status == "error" else 0
    if out.status is kw_daily.CallStatus.TOKEN:
        tally.stopped = f"token {out.code}"
    elif tally.token_changes >= MAX_TOKEN_CHANGES:
        tally.stopped = f"토큰 {tally.token_changes}번 바뀜"
    elif tally.error_streak >= MAX_ERROR_STREAK:
        tally.stopped = f"error {tally.error_streak}종목 연속"
    return not tally.stopped


def krx_day(kiwoom_db: Path, day: str, tickers: Sequence[str]) -> dict[str, dict[str, object]]:
    """KRX 원장(`kiwoom.db` ka10060)의 그날 줄 - 거래량(`volume`)과 투자자 13칸."""
    kw = _read_only(kiwoom_db)
    if kw is None:
        return {}
    try:
        cols = {str(r[1]) for r in kw.execute(f'PRAGMA table_info("{SPEC.table}")')}
        if not cols:
            return {}
        volume = (f'COALESCE("{_VOLUME}", "{_VOLUME_OLD}")' if _VOLUME in cols else f'"{_VOLUME_OLD}"')
        flows = ", ".join(f'"{c}"' if c in cols else "NULL" for c in kw_daily.FLOW_KEYS)
        want = set(tickers)
        return {str(r[0]): {"volume": r[1], **dict(zip(kw_daily.FLOW_KEYS, r[2:], strict=True))}
                for r in kw.execute(f'SELECT ticker, {volume}, {flows} FROM "{SPEC.table}" WHERE dt=?', (day,))
                if str(r[0]) in want}
    finally:
        kw.close()


def checks(tally: Tally, n_targets: int, krx: Mapping[str, Mapping[str, object]]) -> list[str]:
    """검사 넷에 걸린 것. 빈 목록이면 걸린 것이 없다."""
    warn: list[str] = []
    got = len(tally.got_day)
    if n_targets and got < MIN_RATIO * n_targets:
        warn.append(f"그날 줄 {got}/{n_targets}<{MIN_RATIO}")
    smaller: list[str] = []
    same = compared = 0
    for ticker, row in sorted(tally.got_day.items()):
        k = krx.get(ticker)
        if k is None:
            continue
        mine, theirs = kw_daily._to_int(row.get(_VOLUME)), kw_daily._to_int(k["volume"])
        if mine is not None and theirs is not None and mine < theirs:
            smaller.append(ticker)
        a = [kw_daily._to_int(row.get(c)) for c in kw_daily.FLOW_KEYS]
        b = [kw_daily._to_int(k[c]) for c in kw_daily.FLOW_KEYS]
        if None in a or None in b:
            continue
        compared += 1
        same += a == b
    if smaller:
        warn.append(f"거래량이 KRX 보다 작다 {len(smaller)}종목({' '.join(smaller[:5])})")
    if compared and same * 2 > compared:
        warn.append(f"투자자 13칸이 KRX 와 같다 {same}/{compared}종목")
    if tally.unknown or tally.missing:
        warn.append(f"칸이 다르다 새 칸={sorted(tally.unknown)} 없는 칸={sorted(tally.missing)}")
    return warn


def _finish(con: sqlite3.Connection, run_id: int, clock: Callable[[], dt.datetime], *, status: str,
            n_requested: int | None, n_calls: int, detail: str) -> None:
    with con:
        con.execute("UPDATE unified_run SET ended_utc=?, status=?, n_requested=?, n_calls=?, detail=? WHERE run_id=?",
                    (clock().strftime(TS_FORMAT), status, n_requested, n_calls, detail, run_id))


def _client() -> ModuleType:
    """`api` 는 import 시점에 비밀 파일(QL_ENV)을 읽는다 - 부를 때만 불러온다."""
    import api
    return api


def run(con: sqlite3.Connection, *, base: Path, calendar: trading_calendar.Calendar,
        clock: Callable[[], dt.datetime], sleep: Callable[[float], None]) -> tuple[int, str]:
    """(종료코드, 요약). 거래일에만 부른다(호출부가 거른다)."""
    now = clock().astimezone(KST)
    day = f"{now:%Y%m%d}"
    with con:
        run_id = int(con.execute("INSERT INTO unified_run (trade_date, started_utc, status) VALUES (?, ?, 'running')",
                                 (day, clock().strftime(TS_FORMAT))).lastrowid or 0)
    head = f"[kiwoom_unified] run={run_id} {day}"
    tally = Tally()
    try:
        return _run(con, run_id, head, tally, base=base, calendar=calendar, now=now, clock=clock, sleep=sleep)
    except BaseException as e:                       # 끊겨도 실행 줄이 running 으로 남지 않게 닫고 다시 올린다
        _finish(con, run_id, clock, status="error", n_requested=None, n_calls=tally.n_calls,
                detail=f"{type(e).__name__}: {str(e)[:200]}")
        raise


def _run(con: sqlite3.Connection, run_id: int, head: str, tally: Tally, *, base: Path,
         calendar: trading_calendar.Calendar, now: dt.datetime, clock: Callable[[], dt.datetime],
         sleep: Callable[[float], None]) -> tuple[int, str]:
    trade_date = now.date()
    day = f"{trade_date:%Y%m%d}"

    def skip(status: str, why: str, rc: int = RC_WARN) -> tuple[int, str]:
        _finish(con, run_id, clock, status=status, n_requested=None, n_calls=0, detail=why)
        return rc, f"{head} {status} - 부르지 않았다: {why}"

    if now.time() < NOT_BEFORE:
        return skip("too_early", f"{now:%H:%M} < {NOT_BEFORE:%H:%M}", RC_EARLY)
    waited = dt.timedelta()
    while evening_busy(base / "data" / "raw" / "daily_run.db", day):
        if waited >= WAIT_MAX:
            return skip("evening_busy", f"저녁 키움 받기({kw_daily.FETCH_SOURCE})가 {waited} 기다려도 끝나지 않았다")
        sleep(WAIT_STEP.total_seconds())
        waited += WAIT_STEP
    kiwoom_db = base / "data" / "raw" / "kiwoom.db"
    notes: list[str] = []
    try:
        keep_from = f"{calendar.prev_trading_day(trade_date, KEEP_DAYS):%Y%m%d}"
    except KeyError:                                 # 달력이 앞 해를 덮지 않는다 - 최근 받은 종목은 이번에 더하지 못한다
        keep_from = day
        notes.append(f"달력이 {KEEP_DAYS}거래일 앞을 덮지 않아 넥스트레이드 종목만 부름")
    chosen, why, snap = targets(kiwoom_db, con, day, keep_from)
    if not chosen:
        return skip("no_snapshot", why)
    tickers = list(chosen)
    if len(tickers) > MAX_CALLS:
        notes.append(f"대상 {len(tickers)} > 상한 {MAX_CALLS}")
        tickers = tickers[:MAX_CALLS]
    ctx = ledger.RunContext(run_id, False, clock)
    client = _client()
    deadline = clock() + RUN_LIMIT
    gap = 1.0 / kw_daily.RATE_PER_SEC
    for i, ticker in enumerate(tickers):
        if clock() >= deadline:
            tally.stopped = f"deadline {RUN_LIMIT} 남은 {len(tickers) - i}종목"
            break
        started = time.monotonic()
        if not fetch_one(con, ctx, client, ticker, chosen[ticker], day, tally):
            tally.stopped += f" 남은 {len(tickers) - i - 1}종목"
            break
        sleep(max(0.0, gap - (time.monotonic() - started)))
    krx = krx_day(kiwoom_db, day, list(tally.got_day))
    warn = checks(tally, len(tickers), krx)
    failed = sum(n for s, n in tally.status.items() if s in ("error", "nodata"))
    status = "stopped" if tally.stopped else "warn" if (warn or notes or failed) else "ok"
    counts = " ".join(f"{s}={n}" for s, n in sorted(tally.status.items()))
    detail = (f"대상={len(tickers)} 스냅샷={snap} calls={tally.n_calls} new={tally.n_new} {counts} KRX대조={len(krx)} "
              f"토큰바뀜={tally.token_changes} 기다림={waited}"
              + (f" 멈춤={tally.stopped.strip()}" if tally.stopped else "")
              + (" | 검사: " + ", ".join(warn) if warn else "") + (" | " + ", ".join(notes) if notes else ""))
    _finish(con, run_id, clock, status=status, n_requested=len(tickers), n_calls=tally.n_calls, detail=detail)
    return (0 if status == "ok" else RC_WARN), f"{head} {status} {detail}"


def main(argv: Sequence[str] | None = None, clock: Callable[[], dt.datetime] | None = None,
         sleep: Callable[[float], None] | None = None) -> int:
    p = argparse.ArgumentParser(prog="kiwoom_unified.collect",
                                description="KRX + 넥스트레이드 합친 투자자별 수급 매일 받기 (N-130)")
    p.add_argument("--init", action="store_true", help="원장 파일을 처음 한 번 만든다(외부 호출 없음)")
    a = p.parse_args(argv)
    clock = clock or (lambda: dt.datetime.now(dt.UTC))
    sleep = sleep or time.sleep
    base = Path(os.environ.get("QL_HOME") or Path(__file__).resolve().parents[2])
    db = base / "data" / "raw" / "kiwoom_unified.db"
    if a.init:
        try:
            kis_store.create(db, clock)
        except FileExistsError as e:
            print(f"[kiwoom_unified] {e}")
            return 1
        print(f"[kiwoom_unified] 원장을 만들었다: data/raw/{db.name}")
        return 0
    try:
        con = open_ledger(db)
    except kis_store.LedgerMissing as e:
        print(f"[kiwoom_unified] {e}")
        return 1
    # 래퍼의 시간 제한(SIGTERM)도 예외로 받아 실행 줄을 닫는다
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(124))
    try:
        trade_date = clock().astimezone(KST).date()
        try:
            calendar = trading_calendar.load(base / "data" / "calendar")
            trading = calendar.is_trading_day(trade_date)
        except (trading_calendar.CalendarUnavailable, KeyError) as e:
            print(f"[kiwoom_unified] 달력을 쓸 수 없어 멈춘다: date={trade_date} {type(e).__name__}: {e}")
            return 1
        if not trading:
            print(f"[kiwoom_unified] {trade_date} 휴장일 - 부르지 않는다")
            return 0
        rc, summary = run(con, base=base, calendar=calendar, clock=clock, sleep=sleep)
    finally:
        con.close()
    print(summary)
    return rc


if __name__ == "__main__":
    sys.exit(main())
