"""macro.ecos — 한국은행 ECOS 32항목 수집(N-78).

HTTP 한 번(`ecos._http_get`)만 `macro_fake.EcosServer` 대역이다 — 이 파일은 네트워크를 쓰지 않는다. 키는 가짜 값이고,
그 값이 출력 · 기록 어디에도 남지 않는지를 본다(ECOS 는 키가 URL 경로에 들어간다).
"""
from __future__ import annotations

import datetime as dt
import importlib
import sqlite3
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
import requests
from macro import ecos, store
from macro.tally import Tally
from macro_fake import EcosServer, clock, ecos_row

KEY = "FAKEECOSKEY0123456789"
RATE_3Y = "817Y002/D/010200000"          # 일
EXPORT = "901Y118/M/T002"                # 월
UNEMP = "901Y027/M/I61BC/I28A"           # 월, 항목 코드 2단계
GDP = "200Y102/Q/10111"                  # 분기
THREE = [RATE_3Y, UNEMP, GDP]


def _values() -> dict[str, dict[str, str | None]]:
    return {
        RATE_3Y: {"20261104": "2.90", "20261118": "2.95", "20261119": "2.97", "20261120": "2.96"},
        EXPORT: {"202608": "580", "202609": "590", "202610": "600"},
        UNEMP: {"202609": "2.5", "202610": "2.6"},
        GDP: {"2026Q2": "0.6", "2026Q3": "0.4"},
    }


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> EcosServer:
    env = tmp_path / "fake.env"
    env.write_text("KRX_API_KEY=krx\nKRX_ID=id\nKRX_PW=pw\n", encoding="utf-8")
    monkeypatch.setenv("QL_ENV", str(env))
    api = importlib.import_module("api")
    monkeypatch.setitem(api._K, "ECOS_API_KEY", KEY)
    fake = EcosServer(_values())
    monkeypatch.setattr(ecos, "_http_get", fake)
    monkeypatch.setattr(ecos.time, "sleep", lambda _s: None)        # 재시도 대기 제거
    return fake


@pytest.fixture
def con(tmp_path: Path):
    c = store.connect(tmp_path / "macro.db")
    yield c
    c.close()


@pytest.fixture
def now() -> Callable[[], dt.datetime]:
    return clock()                       # 2026-11-20 09:00 KST 부터


def _run(con: sqlite3.Connection, now: Callable[[], dt.datetime], only: Sequence[str], *, backfill: bool = False,
         frm: str | None = None, to: str | None = None) -> Tally:
    ctx = store.start_run(con, backfill=backfill, args="test", clock=now)
    return ecos.run(con, ctx, frm=frm, to=to, only=only)


def _log(con: sqlite3.Connection) -> list[tuple[object, ...]]:
    return con.execute("SELECT series, req_from, req_to, status, n_calls, n_rows, n_new, note FROM ingest_log "
                       "ORDER BY id").fetchall()


def _stored(con: sqlite3.Connection, series: str) -> list[tuple[object, ...]]:
    if con.execute("SELECT 1 FROM sqlite_master WHERE name='ecos_statistic_search'").fetchone() is None:
        return []
    return con.execute('SELECT "TIME", DATA_VALUE, is_backfill FROM ecos_statistic_search WHERE series=? '
                       'ORDER BY "TIME", fetched_at_utc', (series,)).fetchall()


def _everything_written(con: sqlite3.Connection) -> str:
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    return repr([con.execute(f"SELECT * FROM {t}").fetchall() for t in tables])


# ── 항목 · 구간 ─────────────────────────────────────────────────────────────────

def test_items_are_32_split_by_cycle_with_unique_series_names() -> None:
    assert Counter(it.cycle for it in ecos.ITEMS) == {"D": 18, "M": 13, "Q": 1}
    assert len({it.series for it in ecos.ITEMS}) == len(ecos.ITEMS) == 32


@pytest.mark.parametrize(("cycle", "day", "expected"), [
    ("D", "20261120", "20261120"), ("M", "20261120", "202611"),
    ("Q", "20260331", "2026Q1"), ("Q", "20260401", "2026Q2"), ("Q", "20261231", "2026Q4"),
])
def test_period_formats_the_request_date_per_cycle(cycle: str, day: str, expected: str) -> None:
    assert ecos.period(cycle, day) == expected


def test_period_rejects_an_unknown_cycle() -> None:
    with pytest.raises(ValueError, match="cycle=A"):
        ecos.period("A", "20261120")


def test_live_run_asks_15_days_for_daily_items_and_the_full_range_for_monthly_and_quarterly(
        con: sqlite3.Connection, server: EcosServer, now) -> None:
    tally = _run(con, now, THREE)

    asked = {s["series"]: (s["p1"], s["p2"], s["first"], s["last"], s["key"]) for s in server.seen}
    assert asked == {
        RATE_3Y: ("20261105", "20261120", 1, ecos.PAGE, KEY),
        UNEMP: ("196001", "202611", 1, ecos.PAGE, KEY),           # 개정 감지 — 매번 전 구간
        GDP: ("1960Q1", "2026Q4", 1, ecos.PAGE, KEY),
    }
    assert (tally.ok, tally.failed, tally.n_calls, tally.n_new, tally.clean) == (3, 0, 3, 3 + 2 + 2, True)
    assert [t for t, _, _ in _stored(con, RATE_3Y)] == ["20261118", "20261119", "20261120"]   # 11-04 는 창 밖
    assert _stored(con, UNEMP) == [("202609", "2.5", 1), ("202610", "2.6", 1)]
    code2 = con.execute("SELECT DISTINCT ITEM_CODE1, ITEM_CODE2 FROM ecos_statistic_search WHERE series=?",
                        (UNEMP,)).fetchall()
    assert code2 == [("I61BC", "I28A")]


def test_backfill_run_asks_daily_items_from_the_start(con: sqlite3.Connection, server: EcosServer, now) -> None:
    _run(con, now, [RATE_3Y], backfill=True)
    assert (server.seen[0]["p1"], server.seen[0]["p2"]) == (ecos.FULL_FROM, "20261120")
    assert [t for t, _, _ in _stored(con, RATE_3Y)] == ["20261104", "20261118", "20261119", "20261120"]


# ── 쪽 이어받기 ─────────────────────────────────────────────────────────────────

def test_pages_are_followed_until_the_total_even_when_the_server_cuts_them_short(
        con: sqlite3.Connection, server: EcosServer, now) -> None:
    server.cap = 2                                                # 요청한 것보다 적게 잘라 준다
    tally = _run(con, now, [RATE_3Y], backfill=True)

    assert [(s["first"], s["last"]) for s in server.seen] == [(1, ecos.PAGE), (3, ecos.PAGE + 2)]
    assert (tally.ok, tally.n_calls, tally.n_new) == (1, 2, 4)
    assert _log(con) == [(RATE_3Y, ecos.FULL_FROM, "20261120", "ok", 2, 4, 4, "")]


def test_row_count_short_of_the_total_stores_nothing(con: sqlite3.Connection, server: EcosServer, now,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    def lying(url: str) -> tuple[int, object]:
        status, body = server(url)
        assert isinstance(body, dict)
        body["StatisticSearch"]["list_total_count"] += 3
        return status, body
    monkeypatch.setattr(ecos, "_http_get", lying)
    tally = _run(con, now, [EXPORT])

    assert (tally.ok, tally.failed) == (0, 1)
    assert _stored(con, EXPORT) == []
    assert _log(con)[0][3:] == ("short", 2, 3, 0, "rows=3 list_total_count=6")


# ── 판본 ───────────────────────────────────────────────────────────────────────

def test_original_and_seasonally_adjusted_industry_output_are_stored_as_two_series(
        con: sqlite3.Connection, server: EcosServer, now) -> None:
    """구분 코드 없이 `901Y033/M/A00` 만 부르면 원계열 · 계절조정이 한 응답에 와 같은 달이 두 번 온다(12-23 `shape` 실패)."""
    server.values["901Y033/M/A00/1"] = {"202609": "101.1", "202610": "102.2"}     # 지어낸 값
    server.values["901Y033/M/A00/2"] = {"202609": "103.3", "202610": "104.4"}
    tally = _run(con, now, ["901Y033/*"])

    assert [(r[0], r[3]) for r in _log(con)] == [("901Y033/M/A00/1", "ok"), ("901Y033/M/A00/2", "ok")]
    assert (tally.ok, tally.failed, tally.n_calls, tally.clean) == (2, 0, 2, True)
    assert _stored(con, "901Y033/M/A00/1") == [("202609", "101.1", 1), ("202610", "102.2", 1)]
    assert _stored(con, "901Y033/M/A00/2") == [("202609", "103.3", 1), ("202610", "104.4", 1)]


def test_refetching_the_same_values_adds_nothing_and_a_revised_value_adds_one_version(
        con: sqlite3.Connection, server: EcosServer, now) -> None:
    _run(con, now, [EXPORT])
    same = _run(con, now, [EXPORT])
    assert (same.ok, same.n_new) == (1, 0)

    server.values[EXPORT]["202609"] = "592"                       # 잠정치가 고쳐졌다
    server.values[EXPORT]["202611"] = "610"                       # 새 달이 나왔다
    moved = _run(con, now, [EXPORT])
    assert moved.n_new == 2
    # 개정 전 값이 남고, 앞선 실시간 실행이 본 뒤에 생긴 판본만 백필 표시가 0 이다
    assert _stored(con, EXPORT) == [("202608", "580", 1), ("202609", "590", 1), ("202609", "592", 0),
                                    ("202610", "600", 1), ("202611", "610", 0)]


# ── 실패: 조용히 넘기지 않는다 ──────────────────────────────────────────────────

def test_an_item_without_data_is_called_once_more_at_the_end_and_then_fails(
        con: sqlite3.Connection, server: EcosServer, now, capsys: pytest.CaptureFixture[str]) -> None:
    del server.values[UNEMP]                                      # 코드가 바뀌었거나 통계표가 사라졌다
    tally = _run(con, now, THREE)
    assert (tally.ok, tally.failed, tally.stopped, tally.n_calls) == (2, 1, "", 4)
    assert [(r[0], r[3], r[7]) for r in _log(con)] == [(RATE_3Y, "ok", ""), (UNEMP, "no_data", "INFO-200"),
                                                       (GDP, "ok", ""), (UNEMP, "no_data", "INFO-200")]
    assert "실업률" in capsys.readouterr().out


def _empty_first(server: EcosServer, monkeypatch: pytest.MonkeyPatch, *series: str) -> None:
    """`series` 의 첫 응답만 INFO-200 으로 준다 — 12-14 · 12-17 실측: 자료가 있는 항목이 빈 응답을 한 번 줬다."""
    left = set(series)

    def get(url: str) -> tuple[int, object]:
        status, body = server(url)
        asked = str(server.seen[-1]["series"])
        if asked in left:
            left.remove(asked)
            return 200, {"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}}
        return status, body
    monkeypatch.setattr(ecos, "_http_get", get)


def test_an_empty_answer_that_fills_on_the_second_call_is_not_a_failure(
        con: sqlite3.Connection, server: EcosServer, now, monkeypatch: pytest.MonkeyPatch) -> None:
    _empty_first(server, monkeypatch, *THREE)                     # 연속 3건이어도 다시 부르기는 막히지 않는다
    tally = _run(con, now, THREE)
    assert (tally.ok, tally.failed, tally.skipped, tally.n_calls, tally.clean) == (3, 0, 0, 6, True)
    assert [t for t, _, _ in _stored(con, RATE_3Y)] == ["20261118", "20261119", "20261120"]


def test_the_second_call_stays_inside_the_day_budget(con: sqlite3.Connection, server: EcosServer, now,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    _empty_first(server, monkeypatch, RATE_3Y)
    monkeypatch.setattr(ecos, "DAY_BUDGET", 5)                    # 3콜 뒤 남은 2콜은 재시도 몫(3콜)보다 적다
    tally = _run(con, now, THREE)
    assert len(server.seen) == 3
    assert (tally.ok, tally.failed, tally.skipped) == (2, 1, 0)
    assert "하루 예산 5콜" in tally.stopped


def test_a_daily_item_that_stopped_before_the_live_window_is_a_failure(con: sqlite3.Connection, server: EcosServer,
                                                                       now) -> None:
    server.values[RATE_3Y] = {"20261103": "2.90", "20261104": "2.90"}         # 실시간 창은 11-05~11-20
    assert _run(con, now, [RATE_3Y]).failed == 1


@pytest.mark.parametrize(("code", "verdict"), [("INFO-100", "key"), ("ERROR-602", "quota")])
def test_key_error_or_rate_limit_stops_the_remaining_items(con: sqlite3.Connection, server: EcosServer, now,
                                                           code: str, verdict: str) -> None:
    server.result[RATE_3Y] = code
    tally = _run(con, now, THREE)
    assert [s["series"] for s in server.seen] == [RATE_3Y]         # 같은 키를 더 두드리지 않는다
    assert (tally.failed, tally.skipped, tally.stopped) == (1, 2, f"{verdict} {code}")


def test_an_unknown_result_code_is_a_failure(con: sqlite3.Connection, server: EcosServer, now) -> None:
    server.result[GDP] = "ERROR-999"
    tally = _run(con, now, [GDP])
    assert (tally.failed, tally.stopped) == (1, "")
    assert _log(con)[0][3:] == ("error", 1, 0, 0, "ERROR-999")


def test_a_network_error_never_leaks_the_key_and_stops_after_repeated_failures(
        con: sqlite3.Connection, server: EcosServer, now, capsys: pytest.CaptureFixture[str]) -> None:
    server.fail = lambda url: requests.ConnectionError(f"Max retries exceeded with url: {url}")
    tally = _run(con, now, ["817Y002/D/*"])                        # 15항목

    assert (tally.failed, tally.skipped) == (ecos.ABORT_STREAK, 15 - ecos.ABORT_STREAK)
    assert tally.n_calls == len(server.seen) == ecos.ABORT_STREAK * ecos.RETRY       # 콜마다 재시도까지 센다
    assert {r[7] for r in _log(con)} == {"ConnectionError"}        # 예외는 종류 이름만 남긴다
    printed = capsys.readouterr()
    for text in (printed.out, printed.err, tally.line(), _everything_written(con)):
        assert KEY not in text


@pytest.mark.parametrize(("status", "n_calls"), [(404, 1), (500, ecos.RETRY), (429, ecos.RETRY)])
def test_http_errors_are_retried_only_when_transient(con: sqlite3.Connection, server: EcosServer, now,
                                                     monkeypatch: pytest.MonkeyPatch, status: int,
                                                     n_calls: int) -> None:
    monkeypatch.setattr(ecos, "_http_get", lambda _url: (status, None))
    tally = _run(con, now, [GDP])
    assert (tally.failed, tally.n_calls) == (1, n_calls)
    assert _log(con)[0][3:] == ("error", n_calls, 0, 0, f"http{status}")


@pytest.mark.parametrize("body", [
    {"StatisticSearch": {"list_total_count": 1, "row": {"TIME": "2026Q3"}}},          # 행이 목록이 아니다
    {"StatisticSearch": {"list_total_count": "1", "row": []}},                        # 전체 수가 숫자가 아니다
    {"unexpected": True},
])
def test_an_unreadable_body_is_a_failure(con: sqlite3.Connection, server: EcosServer, now,
                                         monkeypatch: pytest.MonkeyPatch, body: dict[str, object]) -> None:
    monkeypatch.setattr(ecos, "_http_get", lambda _url: (200, body))
    tally = _run(con, now, [GDP])
    assert (tally.ok, tally.failed) == (0, 1)
    assert _stored(con, GDP) == []


def test_a_row_with_an_unknown_column_stores_nothing_for_that_item(con: sqlite3.Connection, server: EcosServer, now,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [ecos_row("200Y102", ("10111",), "2026Q3", "0.4") | {"REVISED_AT": "20261201"}]
    monkeypatch.setattr(ecos, "_http_get", lambda _url: (200, {"StatisticSearch": {"list_total_count": 1,
                                                                                    "row": rows}}))
    tally = _run(con, now, [GDP])
    assert tally.failed == 1 and _stored(con, GDP) == []
    assert _log(con)[0][3] == "shape" and "REVISED_AT" in str(_log(con)[0][7])


# ── 하루 예산 · 키 ──────────────────────────────────────────────────────────────

def test_day_budget_stops_before_the_next_item(con: sqlite3.Connection, server: EcosServer, now,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ecos, "DAY_BUDGET", 1 + ecos.RETRY)        # 2콜까지 — 한 콜의 재시도 몫이 남아 있을 때만 부른다
    first = _run(con, now, THREE)
    assert (first.ok, first.n_calls, first.skipped, first.clean) == (2, 2, 1, False)
    assert "하루 예산" in first.stopped

    again = _run(con, now, THREE)                                  # 같은 날엔 앞 실행이 쓴 콜까지 센다
    assert (again.n_calls, again.skipped) == (0, 3)
    assert len(server.seen) == 2


def test_day_budget_reached_mid_item_discards_the_pages_received_so_far(
        con: sqlite3.Connection, server: EcosServer, now, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ecos, "DAY_BUDGET", 1 + ecos.RETRY)
    server.cap = 1                                                 # 4행 = 4콜이 필요하다
    tally = _run(con, now, [RATE_3Y], backfill=True)
    assert (tally.ok, tally.failed, tally.n_calls) == (0, 1, 2)
    assert _stored(con, RATE_3Y) == [] and _log(con)[0][3] == "budget"


def test_day_budget_leaves_room_for_the_retries_of_one_call(con: sqlite3.Connection, server: EcosServer,
                                                            now) -> None:
    """쪽 하나가 재시도로 `RETRY` 콜까지 쓴다 — 남은 예산이 그보다 적은데 부르면 하루 예산을 넘는다."""
    seed = store.start_run(con, backfill=False, args="seed", clock=now)
    with con:
        store.log(con, seed, source=ecos.SOURCE, series="seed", req_from="x", req_to="x",
                  n_calls=ecos.DAY_BUDGET - 2, n_rows=0, n_new=0, status="ok", backfill=True)
    server.fail = lambda _url: requests.ConnectionError("down")
    tally = _run(con, now, [RATE_3Y])

    assert server.seen == [] and "하루 예산" in tally.stopped
    assert store.calls_today(con, ecos.SOURCE, now()) <= ecos.DAY_BUDGET


def test_the_key_is_read_from_the_ledger_secret_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = tmp_path / "ql.env"
    env.write_text(f"KRX_API_KEY=krx\nKRX_ID=id\nKRX_PW=pw\nECOS_API_KEY={KEY}\n", encoding="utf-8")
    monkeypatch.setenv("QL_ENV", str(env))
    monkeypatch.delitem(sys.modules, "api", raising=False)          # `api` 는 import 시점에 비밀 파일을 읽는다
    assert ecos._api_key() == KEY


def test_missing_key_fails_without_calling(con: sqlite3.Connection, server: EcosServer, now,
                                           monkeypatch: pytest.MonkeyPatch) -> None:
    api = importlib.import_module("api")
    monkeypatch.delitem(api._K, "ECOS_API_KEY")
    tally = _run(con, now, THREE)
    assert server.seen == []
    assert (tally.failed, tally.skipped, tally.stopped, tally.clean) == (1, 3, "ECOS_API_KEY 없음", False)


# ── --plan ─────────────────────────────────────────────────────────────────────

def test_plan_counts_items_without_calling(server: EcosServer, now) -> None:
    line = ecos.plan(now(), frm=None, to=None, only=(), backfill=False)
    assert "항목 32" in line and "D 20261105~20261120" in line and "Q 1960Q1~2026Q4" in line
    assert server.seen == []
