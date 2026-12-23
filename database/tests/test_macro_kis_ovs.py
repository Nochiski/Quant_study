"""macro.kis_ovs — KIS 해외 지수 · 금리 · 원자재 · 환율 25코드 수집(N-78).

호출은 실제 `kis_daily.call`(판정 · 재시도)이 하고, 그 아래 `api.kis` 만 `macro_fake.KisServer` 대역이다 — 이 파일은
네트워크를 쓰지 않고 토큰을 받지 않는다.
"""
from __future__ import annotations

import datetime as dt
import importlib
import sqlite3
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from daily import kis_daily
from macro import kis_ovs, store
from macro.tally import Tally
from macro_fake import KisServer, clock, weekdays

SPX, US10Y, USDKRW = "N/SPX", "I/Y0202", "X/FX@KRW"
THREE = [SPX, US10Y, USDKRW]


def _values(d1: str = "20261102", d2: str = "20261119") -> dict[str, dict[str, str]]:
    days = weekdays(d1, d2)
    return {s: {d: f"{base + i}.00" for i, d in enumerate(days)}
            for s, base in ((SPX, 6000), (US10Y, 4), (USDKRW, 1400))}


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> KisServer:
    env = tmp_path / "fake.env"
    env.write_text("KRX_API_KEY=krx\nKRX_ID=id\nKRX_PW=pw\nKIS_APP_KEY=appkey\nKIS_APP_SECRET=secret\n",
                   encoding="utf-8")
    monkeypatch.setenv("QL_ENV", str(env))
    api = importlib.import_module("api")
    # 토큰 오류 분기가 캐시 파일을 지운다 — 실제 캐시를 건드리지 않게 임시 경로로 돌린다
    monkeypatch.setattr(api, "_KIS_CACHE", str(tmp_path / "kis_token.json"))
    monkeypatch.setattr(kis_daily.time, "sleep", lambda _s: None)
    fake = KisServer(_values())
    monkeypatch.setattr(api, "kis", fake)
    return fake


@pytest.fixture
def con(tmp_path: Path):
    c = store.connect(tmp_path / "macro.db")
    yield c
    c.close()


@pytest.fixture
def now() -> Callable[[], dt.datetime]:
    return clock()                       # 2026-11-20 09:00 KST 부터 — 실시간 창은 11-05~11-20


def _run(con: sqlite3.Connection, now: Callable[[], dt.datetime], only: Sequence[str], *, backfill: bool = False,
         frm: str | None = None, to: str | None = None) -> Tally:
    ctx = store.start_run(con, backfill=backfill, args="test", clock=now)
    return kis_ovs.run(con, ctx, frm=frm, to=to, only=only)


def _log(con: sqlite3.Connection) -> list[tuple[object, ...]]:
    return con.execute("SELECT series, req_from, req_to, status, n_rows, n_new, note FROM ingest_log "
                       "ORDER BY id").fetchall()


def _stored(con: sqlite3.Connection, series: str) -> list[tuple[object, ...]]:
    if con.execute("SELECT 1 FROM sqlite_master WHERE name='kis_ovs_daily_chartprice'").fetchone() is None:
        return []
    return con.execute("SELECT stck_bsop_date, ovrs_nmix_prpr, is_backfill FROM kis_ovs_daily_chartprice "
                       "WHERE series=? ORDER BY stck_bsop_date, fetched_at_utc", (series,)).fetchall()


# ── 코드 ───────────────────────────────────────────────────────────────────────

def test_codes_are_25_with_the_market_division_in_the_series_name() -> None:
    assert Counter(c.div for c in kis_ovs.CODES) == {"N": 16, "I": 5, "X": 4}
    assert len({c.series for c in kis_ovs.CODES}) == len(kis_ovs.CODES) == 25


# ── 쪽: 끝 날짜를 당기며 거꾸로 ─────────────────────────────────────────────────

def test_live_run_walks_back_until_an_empty_page(con: sqlite3.Connection, server: KisServer, now) -> None:
    tally = _run(con, now, [SPX])

    in_window = weekdays("20261105", "20261119")
    # 받은 가장 이른 날의 전날이 창 시작보다 앞이라 한 콜로 끝난다
    assert server.seen == [(SPX, "20261105", "20261120")]
    assert (tally.ok, tally.failed, tally.n_calls, tally.n_new, tally.clean) == (1, 0, 1, len(in_window), True)
    assert [d for d, _, _ in _stored(con, SPX)] == in_window


def test_backfill_follows_100_row_pages_and_ends_on_the_empty_one(con: sqlite3.Connection, server: KisServer,
                                                                 now) -> None:
    days = weekdays("20260105", "20261119")                         # 229일 — 100 · 100 · 29 · 빈 응답
    server.values = {SPX: {d: "6000.00" for d in days}}
    tally = _run(con, now, [SPX], backfill=True, frm="20260101")

    ends = [d2 for _, _, d2 in server.seen]
    assert len(days) == 229 and ends[0] == "20261120" and len(ends) == 4
    assert ends == sorted(ends, reverse=True)                        # 끝 날짜가 매번 앞으로 당겨진다
    assert (tally.ok, tally.n_calls, tally.n_new) == (1, 4, 229)
    assert [d for d, _, _ in _stored(con, SPX)] == days              # 쪽 경계에서 빠지거나 겹친 날이 없다
    assert [r[3:6] for r in _log(con)] == [("ok", 100, 100), ("ok", 100, 100), ("ok", 29, 29), ("ok", 0, 0)]


def test_a_page_shorter_than_100_rows_does_not_end_the_walk(con: sqlite3.Connection, server: KisServer,
                                                           now) -> None:
    # 서버가 100행보다 적게 잘라 줘도(실제 한도는 문서에 없다) 그 앞을 더 본다 — 행 수로 끝을 판정하면 10-06 이 빠진다
    server.values = {SPX: {"20261117": "1", "20261118": "2", "20261119": "3", "20261006": "0"}}
    server.cap = 3
    _run(con, now, [SPX], backfill=True, frm="20261001")
    assert [(d1, d2) for _, d1, d2 in server.seen] == [("20261001", "20261120"), ("20261001", "20261116"),
                                                      ("20261001", "20261005")]
    assert [d for d, _, _ in _stored(con, SPX)] == ["20261006", "20261117", "20261118", "20261119"]


# ── 판본 ───────────────────────────────────────────────────────────────────────

def test_rerun_adds_nothing_and_an_intraday_value_that_settles_adds_one_version(
        con: sqlite3.Connection, server: KisServer, now) -> None:
    _run(con, now, [SPX])
    same = _run(con, now, [SPX])
    assert (same.ok, same.n_new) == (1, 0)

    intraday = server.values[SPX]["20261119"]
    server.values[SPX]["20261119"] = "6999.99"                       # 장중 값이 확정 값으로 바뀌었다
    settled = _run(con, now, [SPX])
    assert settled.n_new == 1
    last = [r for r in _stored(con, SPX) if r[0] == "20261119"]
    assert [(v, b) for _, v, b in last] == [(intraday, 1), ("6999.99", 0)]    # 옛 판본이 남고 새 판본만 백필 표시 0


def test_series_are_kept_apart_by_division_and_code(con: sqlite3.Connection, server: KisServer, now) -> None:
    tally = _run(con, now, THREE)
    assert tally.ok == 3
    got = dict(con.execute("SELECT series, count(*) FROM kis_ovs_daily_chartprice GROUP BY 1").fetchall())
    assert got == dict.fromkeys(THREE, len(weekdays("20261105", "20261119")))


# ── 실패: 조용히 넘기지 않는다 ──────────────────────────────────────────────────

def test_a_code_with_no_rows_at_all_is_a_failure(con: sqlite3.Connection, server: KisServer, now,
                                                 capsys: pytest.CaptureFixture[str]) -> None:
    del server.values[US10Y]                                         # 코드 · 시장 구분이 틀렸거나 계열이 끊겼다
    tally = _run(con, now, THREE)
    assert (tally.ok, tally.failed, tally.stopped, tally.clean) == (2, 1, "", False)
    assert "I/Y0202 (미국 10년) no_data" in capsys.readouterr().out


@pytest.mark.parametrize(("series", "last", "failed"), [
    (SPX, "20261110", 0),                # 10일 전 — 기준과 같으면 아직 멈춘 것이 아니다
    (SPX, "20261109", 1),
    ("N/TW#WT", "20261106", 0),          # 설 연휴 휴장(실측 최장 13일)은 멈춘 것이 아니다
])
def test_a_code_whose_last_date_stands_still_is_a_failure(
        con: sqlite3.Connection, server: KisServer, now, capsys: pytest.CaptureFixture[str], series: str, last: str,
        failed: int) -> None:
    server.values = {series: {d: "1.00" for d in weekdays("20261105", last)}}
    tally = _run(con, now, [series])
    assert (tally.ok, tally.failed) == (1 - failed, failed)
    assert (f"stale 마지막 날짜 {last}" in capsys.readouterr().out) == bool(failed)
    assert [d for d, _, _ in _stored(con, series)] == weekdays("20261105", last)      # 받은 행은 남긴다


def test_a_standing_still_or_empty_code_is_logged_without_touching_budget_or_backfill_marks(
        con: sqlite3.Connection, server: KisServer, now) -> None:
    server.values = {SPX: {"20261106": "1.00"}}                   # 14일 전에 멈춤, US10Y 는 행이 없다
    tally = _run(con, now, [SPX, US10Y])
    why = con.execute("SELECT series, status, n_calls, n_rows, n_new, note FROM ingest_log WHERE status<>'ok' "
                      "ORDER BY series").fetchall()
    assert [r[:5] for r in why] == [(US10Y, "no_data", 0, 0, 0), (SPX, "stale", 0, 0, 0)]
    assert "20261106" in why[1][5]
    assert store.calls_today(con, "kis_ovs", now()) == tally.n_calls == len(server.seen)

    server.values = {s: {"20261119": "2.00"} for s in (SPX, US10Y)}
    assert _run(con, now, [SPX, US10Y]).clean                      # 앞 실행의 실패 기록이 다음 판정을 바꾸지 않는다
    assert _stored(con, SPX) == [("20261106", "1.00", 1), ("20261119", "2.00", 0)]
    assert _stored(con, US10Y) == [("20261119", "2.00", 0)]


def test_a_backfill_of_an_old_range_is_not_judged_as_standing_still(con: sqlite3.Connection, server: KisServer,
                                                                    now) -> None:
    server.values = {SPX: {d: "1.00" for d in weekdays("20260105", "20260116")}}
    assert _run(con, now, [SPX], backfill=True, frm="20260101", to="20260131").clean


def test_token_error_stops_the_remaining_codes(con: sqlite3.Connection, server: KisServer, now) -> None:
    server.error[SPX] = "EGW00123"
    tally = _run(con, now, THREE)

    assert {s for s, _, _ in server.seen} == {SPX}                   # 같은 키로 남은 코드를 두드리지 않는다
    assert (tally.ok, tally.failed, tally.skipped) == (0, 1, 2)
    assert tally.stopped == "token EGW00123" and tally.n_calls == len(server.seen) == 2   # 재발급 뒤 한 번 더
    assert [(r[0], r[3], r[6]) for r in _log(con)] == [(SPX, "token", "EGW00123")]


def test_an_error_code_fails_that_code_and_the_rest_continue(con: sqlite3.Connection, server: KisServer,
                                                            now) -> None:
    server.error[SPX] = "OPSQ2001"
    tally = _run(con, now, THREE)
    assert (tally.ok, tally.failed, tally.stopped) == (2, 1, "")
    assert _stored(con, SPX) == []


def test_blank_rows_are_dropped_and_noted(con: sqlite3.Connection, server: KisServer, now) -> None:
    server.blank_tail = 2
    tally = _run(con, now, [SPX])
    assert tally.ok == 1
    assert _log(con)[0][4:] == (len(weekdays("20261105", "20261119")), len(weekdays("20261105", "20261119")),
                               "blank_rows=2")


def test_a_row_with_an_unknown_column_stores_nothing_for_that_code(con: sqlite3.Connection, server: KisServer,
                                                                  now, monkeypatch: pytest.MonkeyPatch) -> None:
    api = importlib.import_module("api")

    def odd(url: str, tr_id: str, params: dict[str, str]) -> dict[str, object]:
        body = server(url, tr_id, params)
        rows = body["output2"]
        assert isinstance(rows, list)
        for r in rows:
            r["ovrs_nmix_prdy_vrss"] = "1.00"
        return body
    monkeypatch.setattr(api, "kis", odd)
    tally = _run(con, now, [SPX, US10Y])
    assert tally.failed == 2 and _stored(con, SPX) == []
    assert _log(con)[0][3] == "shape" and "ovrs_nmix_prdy_vrss" in str(_log(con)[0][6])


# ── --plan ─────────────────────────────────────────────────────────────────────

def test_plan_estimates_calls_without_calling(server: KisServer, now) -> None:
    line = kis_ovs.plan(now(), frm=None, to=None, only=(), backfill=False)
    assert "코드 25" in line and "20261105~20261120" in line
    assert server.seen == []
