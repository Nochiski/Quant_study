"""kis_extra.collect — 과거를 다시 받을 수 없는 KIS 자료의 매일 받기(N-90).

호출은 실제 `kis_daily.call`(판정 · 재시도)가 하고 그 아래 `api.kis` 만 대역이다 — 네트워크를 쓰지 않고 토큰을 받지
않는다. 종목 마스터 파일은 `requests.get` 만 대역이다(키를 쓰지 않는 공개 파일). 응답 값은 모두 지어낸 것이다.
"""
from __future__ import annotations

import datetime as dt
import importlib
import json
import sqlite3
from collections.abc import Callable, Mapping
from pathlib import Path
from unittest.mock import ANY

import pytest
import requests
from daily import kis_daily
from kis_extra import collect, master
from kis_master_fake import line, lines, pack
from macro.store import KST

DAY = dt.date(2026, 12, 28)                       # 월요일
FUT, CALL, STOCK_FUT = "K2I/F001", "K2I/OC01", "999/S001"
N_UNITS = len(collect.UNITS)
DERIV = [u.series for u in collect.UNITS]
MASTER_TIME = "Mon, 28 Dec 2026 01:55:00 GMT"


def deriv_row(value: str = "10", **extra: object) -> dict[str, object]:
    return dict.fromkeys(collect.DERIV_COLUMNS, value) | extra


class Server:
    """`api.kis` 와 마스터 파일 서버(`requests.get`)의 대역."""

    def __init__(self) -> None:
        self.rows: dict[str, object] = {}
        self.error: dict[str, str] = {}
        self.crash: set[str] = set()
        self.seen: list[str] = []
        self.files = {m: pack(m, lines(m)) for m in ("kospi", "kosdaq")}
        self.down: set[str] = set()
        self.downloaded: list[str] = []

    def get(self, url: str, **_kw: object) -> requests.Response:
        market = next(m for m in self.files if url.endswith(f"/{m}_code.mst.zip"))
        self.downloaded.append(market)
        if market in self.down:
            raise requests.ConnectionError("가짜 끊김")
        r = requests.Response()
        r.status_code, r._content = 200, self.files[market]
        r.headers["Last-Modified"] = MASTER_TIME
        return r

    def __call__(self, url: str, tr_id: str, params: Mapping[str, str]) -> dict[str, object]:
        unit = next(u for u in collect.UNITS if u.params == params)
        self.seen.append(unit.series)
        if unit.series in self.crash:
            return {"rt_cd": "0", "msg_cd": "MCA00000", "output": [deriv_row(**{"bad name;": "1"})]}
        if unit.series in self.error:
            return {"rt_cd": "1", "msg_cd": self.error[unit.series], "msg1": "가짜 오류"}
        return {"rt_cd": "0", "msg_cd": "MCA00000", "output": self.rows.get(unit.series, [deriv_row()])}


class World:
    def __init__(self, home: Path, server: Server) -> None:
        self.home, self.server = home, server
        self.db = home / "data" / "raw" / "kis_extra.db"

    def run(self, hhmm: str, *args: str, day: dt.date = DAY) -> int:
        start = dt.datetime.combine(day, dt.time.fromisoformat(hhmm), tzinfo=KST).astimezone(dt.UTC)
        ticks = iter(range(10_000))
        self.server.seen.clear()
        self.server.downloaded.clear()
        return collect.main(list(args), clock=lambda: start + dt.timedelta(milliseconds=next(ticks)))

    def sql(self, query: str) -> list[tuple[object, ...]]:
        con = sqlite3.connect(self.db)
        try:
            return con.execute(query).fetchall()
        finally:
            con.close()


@pytest.fixture
def fresh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    """원장 파일이 아직 없는 집."""
    env = tmp_path / "fake.env"
    env.write_text("KRX_API_KEY=krx\nKRX_ID=id\nKRX_PW=pw\nKIS_APP_KEY=appkey\nKIS_APP_SECRET=secret\n",
                   encoding="utf-8")
    monkeypatch.setenv("QL_ENV", str(env))
    monkeypatch.setenv("QL_HOME", str(tmp_path))
    cal = tmp_path / "data" / "calendar"
    cal.mkdir(parents=True)
    (cal / "kis_holidays_2026.json").write_text(json.dumps({"year": 2026, "holidays": ["20261225", "20261231"]}),
                                                encoding="utf-8")
    api = importlib.import_module("api")
    monkeypatch.setattr(api, "_KIS_CACHE", str(tmp_path / "kis_token.json"))
    monkeypatch.setattr(kis_daily.time, "sleep", lambda _s: None)
    server = Server()
    monkeypatch.setattr(api, "kis", server)
    monkeypatch.setattr(master.requests, "get", server.get)
    return World(tmp_path, server)


@pytest.fixture
def world(fresh: World) -> World:
    assert fresh.run("11:00", "--init") == 0
    return fresh


# ── 원장 파일 ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("emptied", [False, True])
def test_daily_run_never_creates_a_lost_ledger(fresh: World, emptied: bool, capsys: pytest.CaptureFixture[str]) -> None:
    if emptied:
        fresh.db.parent.mkdir(parents=True)
        fresh.db.touch()
    assert fresh.run("17:30") == 1
    assert (fresh.db.exists(), fresh.server.seen) == (emptied, [])
    assert "kis_extra.db" in capsys.readouterr().out.splitlines()[-1]      # 래퍼가 마지막 줄을 알림 본문으로 쓴다
    assert not emptied or fresh.db.stat().st_size == 0


def test_init_creates_once_and_refuses_an_existing_file(world: World) -> None:
    assert world.run("17:30") == 0
    before = world.sql("SELECT count(*) FROM kis_deriv_investor")
    assert world.run("17:40", "--init") == 1
    assert world.sql("SELECT count(*) FROM kis_deriv_investor") == before
    assert world.server.seen == []


# ── 무엇을 언제 부르나 ────────────────────────────────────────────────────────

def test_derivative_products_are_the_seven_decided_ones() -> None:
    assert DERIV == ["K2I/F001", "K2I/OC01", "K2I/OP01", "MKI/F004", "MKI/OC02", "MKI/OP02", "999/S001"]


@pytest.mark.parametrize("day", [dt.date(2026, 12, 25), dt.date(2026, 12, 26)])
def test_holiday_and_weekend_call_nothing(world: World, day: dt.date) -> None:
    assert world.run("17:30", day=day) == 0
    assert world.server.seen == world.server.downloaded == []


def test_unreadable_calendar_stops_instead_of_assuming_a_trading_day(world: World) -> None:
    (world.home / "data" / "calendar" / "kis_holidays_2026.json").unlink()
    assert world.run("17:30") == 1
    assert world.server.seen == []


def test_one_bad_code_does_not_stop_the_rest_and_the_retry_calls_only_it(
        world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.server.error[STOCK_FUT] = "OPSQ2001"
    world.server.rows[CALL] = []
    assert world.run("17:30") == 5
    assert len(world.server.seen) == N_UNITS
    last = capsys.readouterr().out.splitlines()[-1]
    assert f"{STOCK_FUT}(error OPSQ2001)" in last and f"{CALL}(no_data" in last
    assert world.sql("SELECT series, status FROM ingest_log WHERE status<>'ok' ORDER BY id") == [
        (CALL, "no_data"), (STOCK_FUT, "error")]

    world.server.error.clear()
    world.server.rows.clear()
    assert world.run("17:50") == 0
    assert world.server.seen == [CALL, STOCK_FUT]
    assert world.run("17:55") == 0
    assert world.server.seen == []


def test_an_exception_in_one_unit_keeps_the_others_and_leaves_no_half_unit(world: World) -> None:
    world.server.crash.add(FUT)
    assert world.run("17:30") == 5
    assert len(world.server.seen) == N_UNITS
    assert world.sql(f"SELECT status FROM ingest_log WHERE series='{FUT}'") == [("exception",)]
    assert {r[0] for r in world.sql("SELECT DISTINCT series FROM kis_deriv_investor")} == set(DERIV) - {FUT}


@pytest.mark.parametrize("empty", [[], [{}], {}])
def test_an_empty_output_is_no_data(world: World, empty: object) -> None:
    world.server.rows[FUT] = empty
    assert world.run("17:30") == 5
    assert world.sql(f"SELECT status FROM ingest_log WHERE series='{FUT}'") == [("no_data",)]


def test_an_output_that_is_not_rows_is_a_failure_not_an_empty_day(world: World) -> None:
    world.server.rows[FUT] = "점검 중"
    assert world.run("17:30") == 5
    assert world.sql(f"SELECT status, note FROM ingest_log WHERE series='{FUT}'") == [("shape", "output out_is_str")]


@pytest.mark.parametrize("code", ["EGW00123", "EGW00201"])
def test_token_or_rate_limit_failure_stops_the_remaining_calls(world: World, code: str,
                                                               capsys: pytest.CaptureFixture[str]) -> None:
    second = collect.UNITS[1].series
    world.server.error[second] = code
    assert world.run("17:30") == 5
    assert set(world.server.seen) == {collect.UNITS[0].series, second}
    assert f"skipped={N_UNITS - 2}" in capsys.readouterr().out.splitlines()[-1]


# ── 응답 가르기 · 판본 ─────────────────────────────────────────────────────────

def _flags(world: World, series: str = FUT) -> list[tuple[object, ...]]:
    return world.sql("SELECT is_day_value FROM kis_deriv_investor "
                     f"WHERE series='{series}' ORDER BY fetched_at_utc, row_no")


def test_a_response_of_only_zeros_is_not_the_day_value_and_is_asked_again(world: World) -> None:
    world.server.rows[FUT] = [deriv_row("0")]
    assert world.run("17:30") == 5
    assert world.sql(f"SELECT status FROM ingest_log WHERE series='{FUT}'") == [("all_zero",)]
    world.server.rows.clear()
    assert world.run("17:55") == 0
    assert world.server.seen == [FUT]
    assert _flags(world) == [(0,), (1,)]


@pytest.mark.parametrize(("rows", "note"), [
    ([{k: v for k, v in deriv_row().items() if k != "frgn_ntby_qty"}], "칸 없음 frgn_ntby_qty"),
    ([deriv_row("1"), deriv_row("2")], "행 2"),
])
def test_an_unexpected_shape_is_kept_but_reported(world: World, rows: list[object], note: str) -> None:
    world.server.rows[FUT] = rows
    assert world.run("17:30") == 5
    assert world.sql(f"SELECT status, note FROM ingest_log WHERE series='{FUT}'") == [("shape", note)]
    assert _flags(world) == [(0,)] * len(rows)


def test_rows_are_stored_as_received_with_when_and_what_was_asked(world: World) -> None:
    world.server.rows[FUT] = [deriv_row("0007", frgn_seln_vol="", open_interest="7")]
    world.run("17:30")
    unit = next(u for u in collect.UNITS if u.series == FUT)
    got = world.sql("SELECT trade_date, prsn_seln_vol, frgn_seln_vol, open_interest, row_no, fetched_at_utc, "
                    f"is_backfill, is_day_value, req_params FROM kis_deriv_investor WHERE series='{FUT}'")
    assert [r[:-1] for r in got] == [("20261228", "0007", "", "7", 0, "2026-12-28T08:30:00Z", 0, 1)]
    assert json.loads(str(got[0][-1])) == unit.params


def test_same_content_adds_no_version_and_a_change_keeps_the_old_one(world: World) -> None:
    world.run("17:30")
    world.run("17:35", "--observe")
    assert _flags(world) == [(1,)]
    world.server.rows[FUT] = [deriv_row("11")]
    world.run("17:40", "--observe")
    assert _flags(world) == [(1,), (1,)]


# ── 그날 값으로 볼 수 있는 시각 ───────────────────────────────────────────────

@pytest.mark.parametrize(("hhmm", "is_day"), [
    ("16:59", False),                                     # 장이 덜 끝났을 수 있다
    ("17:00", True),
    ("17:59", True),
    ("18:00", False),                                     # 야간장이 열린다
])
def test_a_value_counts_for_the_day_only_between_the_close_and_the_night_session(
        world: World, hhmm: str, is_day: bool) -> None:
    assert world.run(hhmm) == (0 if is_day else 5)
    assert _flags(world) == [(int(is_day),)]              # 저장은 한다 — 다시 못 받는다


def test_an_early_run_does_not_stand_in_for_the_evening_one(world: World) -> None:
    """이른 실행과 값이 같아도 그날 값으로 볼 수 있는 판본을 따로 남긴다 — 안 그러면 그날 값이 없는 날이 된다."""
    assert world.run("16:15") == 5
    assert world.run("17:30") == 0
    assert _flags(world) == [(0,), (1,)]


def test_observation_calls_derivatives_again_and_is_not_a_failure(world: World) -> None:
    world.run("17:30")
    world.server.rows[FUT] = [deriv_row("999")]
    assert world.run("20:30", "--observe") == 0
    assert world.server.seen == DERIV
    assert _flags(world) == [(1,), (0,)]
    world.server.rows[FUT] = [deriv_row("0")]             # 장 열리기 전에는 0 으로 비워져 있을 수 있다
    assert world.run("07:30", "--observe", day=dt.date(2026, 12, 29)) == 0


# ── 종목 마스터 파일 ──────────────────────────────────────────────────────────

def _put(world: World, market: str, rows: list[bytes]) -> None:
    world.server.files[market] = pack(market, rows)


def _parsed(world: World) -> list[tuple[object, ...]]:
    """표로 풀린 파일마다 (시장, 종목 수)."""
    return world.sql("SELECT f.market, count(*) FROM kis_stock_master s JOIN kis_master_file f USING (file_id) "
                     "GROUP BY file_id ORDER BY file_id")


def test_flags_are_read_from_their_own_columns(world: World) -> None:
    kospi = lines("kospi", 999) + [line("kospi", "0009A0", group="EF", k200="B", k100="Y", krx300="Y", margin=" 40",
                                        credit="Y", days="090", lend="Y")]
    kosdaq = lines("kosdaq", 999) + [line("kosdaq", "900000", kq150="Y", krx100="Y", margin=" 30", credit="Y",
                                          days="060")]
    _put(world, "kospi", kospi)
    _put(world, "kosdaq", kosdaq)
    assert world.run("08:30", "--master") == 0
    assert world.server.seen == []                        # 키를 쓰는 조회는 부르지 않는다
    assert world.sql("SELECT code, group_code, kospi200_sector, kospi100, kospi50, kosdaq150, krx300, krx100, "
                     "margin_rate, credit_ok, credit_days, lendable_ok FROM kis_stock_master "
                     "WHERE code IN ('0009A0', '900000') ORDER BY code") == [
        ("0009A0", "EF", "B", "Y", "N", None, "Y", "N", "40", "Y", "090", "Y"),
        ("900000", "ST", None, None, None, "Y", "N", "Y", "30", "Y", "060", "N")]


def test_the_same_file_is_stored_once_but_every_receipt_is_recorded(world: World) -> None:
    world.run("08:30", "--master")
    world.run("17:30")
    assert world.sql("SELECT market, body, first_fetched_at_utc FROM kis_master_file ORDER BY file_id") == [
        (m, world.server.files[m], ANY) for m in ("kospi", "kosdaq")]
    assert _parsed(world) == [("kospi", 1000), ("kosdaq", 1000)]
    assert world.sql("SELECT trade_date, last_modified, is_before_open FROM kis_master_fetch "
                     "WHERE market='kospi' ORDER BY fetched_at_utc") == [
        ("20261228", MASTER_TIME, 1), ("20261228", MASTER_TIME, 0)]


@pytest.mark.parametrize(("hhmm", "before"), [("08:59", 1), ("09:00", 0)])
def test_a_file_received_after_the_open_is_marked_for_the_next_day(world: World, hhmm: str, before: int) -> None:
    world.run(hhmm, "--master")
    assert world.sql("SELECT DISTINCT is_before_open FROM kis_master_fetch") == [(before,)]


@pytest.mark.parametrize(("bad", "why"), [
    (lambda: pack("kospi", [r[:-1] for r in lines("kospi")]), "줄 길이"),
    (lambda: pack("kospi", [r[:70] + r[69:-1] for r in lines("kospi")]), "Y/N"),    # 한 칸 밀리고 길이는 같다
    (lambda: pack("kospi", lines("kospi", members=194)), "kospi200_sector 194"),
    (lambda: pack("kospi", lines("kospi", members=206)), "kospi200_sector 206"),
    (lambda: pack("kospi", lines("kospi", n=949)), "종목 수 949"),
    (lambda: pack("kospi", [*lines("kospi"), lines("kospi")[0]]), "코드 중복"),
    (lambda: b"<html>maintenance</html>", "BadZipFile"),
])
def test_a_shifted_or_partial_file_is_kept_raw_but_not_turned_into_rows(
        world: World, bad: Callable[[], bytes], why: str, capsys: pytest.CaptureFixture[str]) -> None:
    world.run("08:30", "--master")
    before = _parsed(world)
    world.server.files["kospi"] = bad()
    for hhmm in ("17:30", "17:55"):                       # 같은 파일을 다시 받아도 정상이 되지 않는다
        assert world.run(hhmm) == 5
        last = capsys.readouterr().out.splitlines()[-1]
        assert "master kospi(shape" in last and why in last
    assert _parsed(world) == before
    assert world.sql("SELECT count(*) FROM kis_master_file WHERE market='kospi'") == [(2,)]


def test_kosdaq_membership_has_its_own_bounds(world: World) -> None:
    _put(world, "kosdaq", lines("kosdaq", members=144))
    assert world.run("08:30", "--master") == 5
    assert _parsed(world) == [("kospi", 1000)]


def test_a_failed_download_keeps_the_rest_and_the_next_run_gets_it(world: World) -> None:
    world.server.down.add("kospi")
    assert world.run("17:30") == 5
    assert _parsed(world) == [("kosdaq", 1000)]
    assert world.sql("SELECT status FROM ingest_log WHERE source='master' AND series='kospi'") == [("error",)]
    world.server.down.clear()
    assert world.run("17:55") == 0
    assert _parsed(world) == [("kosdaq", 1000), ("kospi", 1000)]


def test_token_failure_does_not_stop_the_public_files(world: World) -> None:
    world.server.error[FUT] = "EGW00123"
    assert world.run("17:30") == 5
    assert _parsed(world) == [("kospi", 1000), ("kosdaq", 1000)]


def test_rows_can_be_rebuilt_from_the_stored_files_without_any_request(world: World) -> None:
    world.run("08:30", "--master")
    everything = "SELECT * FROM kis_stock_master ORDER BY file_id, code"
    before = world.sql(everything)
    con = sqlite3.connect(world.db)
    con.execute("DROP TABLE kis_stock_master")
    con.commit()
    con.close()
    assert world.run("12:00", "--rebuild-master") == 0
    assert world.sql(everything) == before
    assert world.server.downloaded == []
