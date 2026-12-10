"""macro.krx_drv — KRX 파생 3종 수집(N-78).

호출은 실제 `backfill_krx.call`(상태코드 판정 · 재시도)이 하고, 그 아래 HTTP 세션만 `macro_fake.KrxSession` 대역이다 —
이 파일은 네트워크를 쓰지 않는다. 원장 `krx.db` 는 수집 기록 표만 흉내 낸 실물 sqlite 파일이다.
"""
from __future__ import annotations

import datetime as dt
import importlib
import sqlite3
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from macro import krx_drv, store
from macro.tally import Tally
from macro_fake import KRX_ROWS, KrxSession, clock, fut_rows, idx_rows, make_krx_ledger, opt_rows

D1, D2 = "20261118", "20261119"
PATHS = ("drv/fut_bydd_trd", "drv/opt_bydd_trd", "idx/drvprod_dd_trd")
N_ROWS = {"drv/fut_bydd_trd": len(fut_rows()), "drv/opt_bydd_trd": len(opt_rows()),
          "idx/drvprod_dd_trd": len(idx_rows())}


@pytest.fixture
def sess(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> KrxSession:
    """`backfill_krx` 의 HTTP 세션을 대역으로 바꾼다. 대기는 없앤다."""
    env = tmp_path / "fake.env"
    env.write_text("KRX_API_KEY=krx\nKRX_ID=id\nKRX_PW=pw\n", encoding="utf-8")
    monkeypatch.setenv("QL_ENV", str(env))
    bk = importlib.import_module("backfill_krx")
    fake = KrxSession()
    monkeypatch.setattr(bk, "SESS", fake)
    monkeypatch.setattr(krx_drv.time, "sleep", lambda _s: None)      # 같은 `time` 모듈 — 재시도 대기 · 콜 간격 둘 다
    return fake


@pytest.fixture
def con(tmp_path: Path):
    c = store.connect(tmp_path / "macro.db")
    yield c
    c.close()


@pytest.fixture
def krx_db(tmp_path: Path) -> Path:
    # 11-17 은 주식 가격이 holiday 다(다른 엔드포인트만 ok) — 거래일이 아니다
    return make_krx_ledger(tmp_path / "krx.db", ok=[D1, D2], holiday=("20261117",))


@pytest.fixture
def now() -> Callable[[], dt.datetime]:
    return clock()                       # 2026-11-20 09:00 KST 부터 — 실시간 창은 11-05~11-20


def _run(con: sqlite3.Connection, krx_db: Path, now: Callable[[], dt.datetime], *, backfill: bool = False,
         frm: str | None = None, to: str | None = None, only: Sequence[str] = (),
         refetch: bool = False) -> Tally:
    ctx = store.start_run(con, backfill=backfill, args="test", clock=now)
    return krx_drv.run(con, ctx, krx_db=krx_db, frm=frm, to=to, only=only, refetch=refetch)


def _log(con: sqlite3.Connection) -> list[tuple[object, ...]]:
    return con.execute("SELECT series, req_from, status, n_calls, n_rows, n_new FROM ingest_log ORDER BY id").fetchall()


def _count(con: sqlite3.Connection, table: str, where: str = "1=1", args: tuple[object, ...] = ()) -> int:
    return int(con.execute(f"SELECT count(*) FROM {table} WHERE {where}", args).fetchone()[0])


# ── 대상: 원장 KRX 가 끝낸 거래일 × 3종 ─────────────────────────────────────────

def test_trading_days_are_read_from_the_endpoint_the_ledger_judges_business_days_by(sess: KrxSession) -> None:
    assert importlib.import_module("backfill_krx").EPS[0][0] == krx_drv.LEDGER_PRICE_ENDPOINT


def test_run_calls_each_endpoint_once_per_ledger_trading_day_and_keeps_every_row(
        con: sqlite3.Connection, krx_db: Path, sess: KrxSession, now) -> None:
    tally = _run(con, krx_db, now)

    assert sess.seen == [(p, d) for d in (D1, D2) for p in PATHS]      # 11-17(주식 가격 holiday)은 부르지 않는다
    assert (tally.ok, tally.failed, tally.pending, tally.n_calls, tally.clean) == (6, 0, 0, 6, True)
    assert _log(con) == [(p, d, "ok", 1, N_ROWS[p], N_ROWS[p]) for d in (D1, D2) for p in PATHS]
    for ep in krx_drv.ENDPOINTS:
        # 응답 행 수 = 원장 행 수 — 같은 종목코드의 주간 · 야간 행이 둘 다 남는다(DEFECT-M1)
        assert _count(con, ep.table.name, "bas_dd_req=?", (D2,)) == N_ROWS[ep.path]
    assert _count(con, "krx_drv_opt_bydd_trd", "ISU_CD='UAJ42058'") == 2 * 2


def test_rerun_calls_nothing_for_days_already_received(con: sqlite3.Connection, krx_db: Path, sess: KrxSession,
                                                      now) -> None:
    _run(con, krx_db, now)
    n_seen = len(sess.seen)
    again = _run(con, krx_db, now)
    assert len(sess.seen) == n_seen
    assert (again.ok, again.n_calls, again.n_new, again.clean) == (0, 0, 0, True)


def test_a_new_ledger_trading_day_is_the_only_thing_the_next_run_calls(con: sqlite3.Connection, krx_db: Path,
                                                                      sess: KrxSession, now) -> None:
    _run(con, krx_db, now)
    sess.seen.clear()
    make_krx_ledger(krx_db, ok=["20261120"])                             # 원장 KRX 수집이 하루 더 끝났다
    tally = _run(con, krx_db, now)
    assert sess.seen == [(p, "20261120") for p in PATHS]
    assert tally.ok == 3


def test_only_narrows_the_endpoints(con: sqlite3.Connection, krx_db: Path, sess: KrxSession, now) -> None:
    _run(con, krx_db, now, only=["drv/fut*"])
    assert sess.seen == [("drv/fut_bydd_trd", D1), ("drv/fut_bydd_trd", D2)]


def test_explicit_range_overrides_the_live_window(con: sqlite3.Connection, krx_db: Path, sess: KrxSession,
                                                  now) -> None:
    _run(con, krx_db, now, frm=D2, to=D2)
    assert {d for _, d in sess.seen} == {D2}


# ── 빈 응답 = 아직 공표 전 ──────────────────────────────────────────────────────

def test_empty_response_on_a_ledger_trading_day_is_pending_and_called_again(
        con: sqlite3.Connection, krx_db: Path, sess: KrxSession, now) -> None:
    published = {"on": False}
    sess.book = lambda path, d: (200, KRX_ROWS[path](d) if published["on"] or path != "drv/opt_bydd_trd" else [])
    first = _run(con, krx_db, now)
    assert (first.ok, first.pending, first.failed, first.clean) == (4, 2, 0, True)   # 실패가 아니다 — 알림 없음
    assert _count(con, "ingest_log", "status='pending' AND series='drv/opt_bydd_trd'") == 2

    published["on"] = True
    sess.seen.clear()
    second = _run(con, krx_db, now)
    assert sess.seen == [("drv/opt_bydd_trd", D1), ("drv/opt_bydd_trd", D2)]         # 못 받은 것만 다시 부른다
    assert (second.ok, second.pending) == (2, 0)
    assert _count(con, "krx_drv_opt_bydd_trd") == 2 * N_ROWS["drv/opt_bydd_trd"]


def test_empty_response_long_after_publication_is_a_failure_not_pending(
        con: sqlite3.Connection, krx_db: Path, sess: KrxSession, now) -> None:
    """끝내 안 온 날이 pending 으로 남은 채 실시간 창(15일) 밖으로 밀려나면 아무도 모르게 빈다."""
    old = ["20261109", "20261110"]
    make_krx_ledger(krx_db, ok=old)
    sess.book = lambda path, d: (200, [] if d in old else KRX_ROWS[path](d))
    tally = _run(con, krx_db, now)

    assert (tally.ok, tally.pending, tally.failed, tally.clean) == (6, 0, 6, False)
    assert tally.stopped == ""                                           # 빈 날 몇 개로는 멈추지 않는다 — 뒤 날짜를 계속 받는다
    assert {(r[1], r[2]) for r in _log(con) if r[1] in old} == {(d, "empty") for d in old}


def test_many_empty_responses_in_a_row_stop_the_run(con: sqlite3.Connection, krx_db: Path, sess: KrxSession, now,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    """KRX 가 빈 본문만 주는 동안 남은 날짜를 전부 두드리면 하루 예산을 다 쓴다."""
    monkeypatch.setattr(krx_drv, "EMPTY_STREAK", 4)
    old = ["20261109", "20261110", "20261111"]
    make_krx_ledger(krx_db, ok=old)
    sess.book = lambda _path, _d: (200, [])
    tally = _run(con, krx_db, now)

    assert len(sess.seen) == 4 and "빈 응답" in tally.stopped and not tally.clean
    assert (tally.failed, tally.skipped) == (4, 5 * len(PATHS) - 4)


def test_an_endpoint_that_stays_empty_does_not_stop_the_others(con: sqlite3.Connection, krx_db: Path,
                                                               sess: KrxSession, now,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(krx_drv, "EMPTY_STREAK", 3)
    old = ["20261109", "20261110", "20261111", "20261112"]
    make_krx_ledger(krx_db, ok=old)
    sess.book = lambda path, d: (200, [] if path == "drv/opt_bydd_trd" and d in old else KRX_ROWS[path](d))
    tally = _run(con, krx_db, now)

    # 빈 응답 4건 사이마다 받은 날이 끼어 있다 — 한 종류가 오래 비어도 나머지는 끝까지 받는다
    assert (tally.ok, tally.failed, tally.stopped) == (6 * len(PATHS) - 4, 4, "")


# ── 다시 받기(--refetch) ────────────────────────────────────────────────────────

def test_refetch_with_the_same_content_adds_no_version(con: sqlite3.Connection, krx_db: Path, sess: KrxSession,
                                                       now) -> None:
    _run(con, krx_db, now)
    again = _run(con, krx_db, now, refetch=True)
    assert (again.ok, again.n_calls, again.n_new) == (6, 6, 0)
    assert _count(con, "krx_drv_fut_bydd_trd") == 2 * N_ROWS["drv/fut_bydd_trd"]


def test_refetch_with_changed_content_adds_a_version_and_keeps_the_old_one(
        con: sqlite3.Connection, krx_db: Path, sess: KrxSession, now) -> None:
    _run(con, krx_db, now)

    def revised(path: str, d: str) -> tuple[int, object]:
        rows = KRX_ROWS[path](d)
        if (path, d) == ("drv/fut_bydd_trd", D2):
            rows[1]["SETL_PRC"] = "100.55"                               # 정산가가 고쳐졌다
        return 200, rows
    sess.book = revised
    again = _run(con, krx_db, now, refetch=True)

    assert again.n_new == N_ROWS["drv/fut_bydd_trd"]
    versions = con.execute("SELECT SETL_PRC, is_backfill FROM krx_drv_fut_bydd_trd WHERE bas_dd_req=? AND row_no=1 "
                           "ORDER BY fetched_at_utc", (D2,)).fetchall()
    # 옛 판본이 남고, 앞선 실시간 실행이 본 뒤에 바뀐 판본이라 백필 표시가 0 이다
    assert versions == [("100.50", 1), ("100.55", 0)]


def test_refetch_that_returns_fewer_rows_is_kept_but_reported_as_a_failure(
        con: sqlite3.Connection, krx_db: Path, sess: KrxSession, now) -> None:
    """일부만 온 응답이 ok 로 가장 늦은 판본이 되면, 그날 종목 일부가 빠진 것을 아무도 모른다."""
    _run(con, krx_db, now)
    n = N_ROWS["drv/fut_bydd_trd"]
    partial = {"on": True}

    def book(path: str, d: str) -> tuple[int, object]:
        rows = KRX_ROWS[path](d)
        return 200, rows[:4] if partial["on"] and (path, d) == ("drv/fut_bydd_trd", D2) else rows
    sess.book = book
    again = _run(con, krx_db, now, refetch=True)

    assert (again.ok, again.failed, again.clean) == (5, 1, False)
    status, note = con.execute("SELECT status, note FROM ingest_log WHERE series='drv/fut_bydd_trd' AND req_from=? "
                               "ORDER BY id DESC LIMIT 1", (D2,)).fetchone()
    assert status == "shrunk" and "rows=4" in note and f"previous={n}" in note
    # 받은 것은 버리지 않는다 — 줄어든 판본과 옛 판본이 둘 다 남는다
    assert _count(con, "krx_drv_fut_bydd_trd", "bas_dd_req=?", (D2,)) == n + 4

    partial["on"] = False
    whole = _run(con, krx_db, now, refetch=True)                          # 다시 전부 오면 그 판본이 지금 값이 된다
    assert (whole.failed, whole.n_new, whole.clean) == (0, n, True)


def test_backfill_run_marks_rows_even_after_a_live_run_has_watched(con: sqlite3.Connection, krx_db: Path,
                                                                  sess: KrxSession, now) -> None:
    _run(con, krx_db, now, only=["idx/*"], frm=D2, to=D2)
    _run(con, krx_db, now, only=["idx/*"], frm=D1, to=D1, backfill=True)
    marks = dict(con.execute("SELECT bas_dd_req, max(is_backfill) FROM krx_drv_drvprod_dd_trd GROUP BY 1").fetchall())
    assert marks == {D2: 1, D1: 1}                                       # 첫 실시간 실행 · --backfill 실행 둘 다 소급분

    make_krx_ledger(krx_db, ok=["20261120"])
    _run(con, krx_db, now, only=["idx/*"])
    live = con.execute("SELECT DISTINCT is_backfill FROM krx_drv_drvprod_dd_trd WHERE bas_dd_req='20261120'").fetchall()
    assert live == [(0,)]                                                # 앞선 실시간 실행 뒤에 새로 보인 날


# ── 실패: 조용히 넘기지 않는다 ──────────────────────────────────────────────────

def test_unexpected_response_shape_stores_nothing_for_that_day_and_is_retried(
        con: sqlite3.Connection, krx_db: Path, sess: KrxSession, now, capsys: pytest.CaptureFixture[str]) -> None:
    def odd(path: str, d: str) -> tuple[int, object]:
        rows = KRX_ROWS[path](d)
        if (path, d) == ("drv/fut_bydd_trd", D2):
            rows[0]["SESSION_TP"] = "N"                                  # 모르는 칸이 생겼다
        return 200, rows
    sess.book = odd
    tally = _run(con, krx_db, now)

    assert (tally.ok, tally.failed, tally.clean) == (5, 1, False)
    assert _count(con, "krx_drv_fut_bydd_trd", "bas_dd_req=?", (D2,)) == 0
    assert _count(con, "krx_drv_fut_bydd_trd", "bas_dd_req=?", (D1,)) == N_ROWS["drv/fut_bydd_trd"]
    note = con.execute("SELECT note FROM ingest_log WHERE status='shape'").fetchone()[0]
    assert "SESSION_TP" in note and "SESSION_TP" in capsys.readouterr().out

    sess.book = lambda path, d: (200, KRX_ROWS[path](d))
    sess.seen.clear()
    _run(con, krx_db, now)
    assert sess.seen == [("drv/fut_bydd_trd", D2)]


def test_401_stops_that_endpoint_only(con: sqlite3.Connection, krx_db: Path, sess: KrxSession, now) -> None:
    sess.book = lambda path, d: (401, None) if path == "drv/opt_bydd_trd" else (200, KRX_ROWS[path](d))
    tally = _run(con, krx_db, now)

    assert ("drv/opt_bydd_trd", D2) not in sess.seen                     # 첫 401 뒤로 그 엔드포인트를 두드리지 않는다
    assert (tally.ok, tally.failed, tally.skipped, tally.clean) == (4, 1, 1, False)
    assert ("drv/opt_bydd_trd", D1, "fatal", 1, 0, 0) in _log(con)


def test_repeated_failures_stop_the_run_and_count_every_attempt(con: sqlite3.Connection, krx_db: Path,
                                                                sess: KrxSession, now) -> None:
    sess.book = lambda _path, _d: (429, None)
    tally = _run(con, krx_db, now)

    assert (tally.ok, tally.failed, tally.skipped) == (0, krx_drv.ABORT_STREAK, 6 - krx_drv.ABORT_STREAK)
    assert "연속 실패" in tally.stopped and not tally.clean
    # 콜 하나가 유량 응답에 쓴 시도 수까지 하루 예산에 센다
    assert tally.n_calls == len(sess.seen) == krx_drv.ABORT_STREAK * importlib.import_module("backfill_krx").MAX_RETRY


def _fails_first() -> Callable[[str, str], tuple[int, object]]:
    """(엔드포인트, 날짜)마다 첫 시도는 503, 다음 시도는 정상 응답."""
    tried: set[tuple[str, str]] = set()

    def book(path: str, d: str) -> tuple[int, object]:
        first = (path, d) not in tried
        tried.add((path, d))
        return (503, None) if first else (200, KRX_ROWS[path](d))
    return book


def test_a_call_that_succeeds_after_a_retry_counts_both_attempts(con: sqlite3.Connection, krx_db: Path,
                                                                 sess: KrxSession, now) -> None:
    """`backfill_krx.call` 은 안에서 다시 부르고 ok 만 돌려준다 — 1콜로 세면 하루 예산이 실제보다 적게 찬다."""
    sess.book = _fails_first()
    tally = _run(con, krx_db, now)

    assert (tally.ok, tally.clean) == (6, True)
    assert tally.n_calls == len(sess.seen) == 12
    assert {r[3] for r in _log(con)} == {2}
    assert store.calls_today(con, krx_drv.SOURCE, now()) == 12
    assert importlib.import_module("backfill_krx").SESS is sess         # 세려고 바꿔 끼운 세션은 끝나면 되돌린다


def test_a_call_that_does_not_go_through_the_session_still_counts_one(
        con: sqlite3.Connection, krx_db: Path, sess: KrxSession, now, monkeypatch: pytest.MonkeyPatch) -> None:
    """요청 수는 `backfill_krx.SESS` 로 센다 — 정본이 그 세션을 안 쓰게 바뀌면 0콜로 세어 하루 예산이 꺼진다."""
    monkeypatch.setattr(importlib.import_module("backfill_krx"), "call", lambda path, d: (KRX_ROWS[path](d), "ok"))
    tally = _run(con, krx_db, now)

    assert (tally.ok, tally.n_calls, sess.seen) == (6, 6, [])
    assert store.calls_today(con, krx_drv.SOURCE, now()) == 6


def test_day_budget_is_not_exceeded_when_calls_retry(con: sqlite3.Connection, krx_db: Path, sess: KrxSession, now,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(krx_drv, "DAY_BUDGET", 5)
    sess.book = _fails_first()
    tally = _run(con, krx_db, now)
    assert len(sess.seen) <= 5 and "하루 예산" in tally.stopped


def test_day_budget_stops_the_run_and_carries_over_the_kst_day(con: sqlite3.Connection, krx_db: Path,
                                                               sess: KrxSession,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    # 4콜까지 — 한 콜이 재시도로 쓸 수 있는 몫(`MAX_RETRY`)이 남아 있을 때만 부른다
    monkeypatch.setattr(krx_drv, "DAY_BUDGET", 3 + importlib.import_module("backfill_krx").MAX_RETRY)
    today = clock(dt.datetime(2026, 11, 20, 1, 0, tzinfo=dt.UTC))        # 11-20 10:00 KST
    first = _run(con, krx_db, today)
    assert (first.ok, first.n_calls, first.skipped, first.clean) == (4, 4, 2, False)
    assert "하루 예산" in first.stopped

    same_day = _run(con, krx_db, today)                                   # 같은 날엔 앞 실행이 쓴 콜까지 센다
    assert (same_day.n_calls, same_day.skipped) == (0, 2)

    next_day = clock(dt.datetime(2026, 11, 20, 15, 30, tzinfo=dt.UTC))   # 11-21 00:30 KST
    rest = _run(con, krx_db, next_day)
    assert (rest.ok, rest.n_calls, rest.skipped, rest.clean) == (2, 2, 0, True)
    assert len(sess.seen) == 6


def test_missing_ledger_krx_db_fails_without_calling(con: sqlite3.Connection, tmp_path: Path, sess: KrxSession,
                                                     now) -> None:
    tally = _run(con, tmp_path / "nowhere" / "krx.db", now)
    assert sess.seen == []
    assert (tally.failed, tally.clean) == (1, False) and "krx.db" in tally.stopped


# ── --plan ─────────────────────────────────────────────────────────────────────

def test_plan_counts_calls_without_calling(con: sqlite3.Connection, krx_db: Path, sess: KrxSession, now) -> None:
    line = krx_drv.plan(con, now(), krx_db=krx_db, frm=None, to=None, only=(), refetch=False, backfill=False)
    assert "콜 6" in line and "20261105~20261120" in line
    assert sess.seen == [] and _log(con) == []
