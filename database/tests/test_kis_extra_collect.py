"""kis_extra.collect — 과거를 다시 받을 수 없는 KIS 자료의 매일 받기(N-90).

호출은 실제 `kis_daily.call_body`(판정 · 재시도)가 하고 그 아래 `api.kis` 만 대역이다 — 네트워크를 쓰지 않고 토큰을 받지
않는다. 응답 값은 지어낸 것이고, 칸 이름은 저장 방식이 칸 목록에 기대지 않음을 보이려고 일부러 가짜를 쓴다.
"""
from __future__ import annotations

import datetime as dt
import importlib
import json
import sqlite3
from collections.abc import Mapping
from pathlib import Path

import pytest
from daily import kis_daily
from kis_extra import collect
from macro.store import KST

DAY = dt.date(2026, 12, 28)                       # 월요일
FUT, CALL, STOCK_FUT = "K2I/F001", "K2I/OC01", "999/S001"
N_UNITS = len(collect.UNITS)
DERIV = [u.series for u in collect.UNITS if u.source == "deriv"]


class Server:
    """`api.kis` 대역. `rows[계열]` 을 그 조회의 모든 출력에 돌려준다."""

    def __init__(self) -> None:
        self.rows: dict[str, object] = {}
        self.error: dict[str, str] = {}
        self.crash: set[str] = set()
        self.seen: list[str] = []

    def __call__(self, url: str, tr_id: str, params: Mapping[str, str]) -> dict[str, object]:
        unit = next(u for u in collect.UNITS if (u.url, u.tr, u.params) == (url, tr_id, params))
        self.seen.append(unit.series)
        if unit.series in self.crash:
            return {"rt_cd": "0", "msg_cd": "MCA00000", **dict.fromkeys(unit.tables, [{"bad name;": "1"}])}
        if unit.series in self.error:
            return {"rt_cd": "1", "msg_cd": self.error[unit.series], "msg1": "가짜 오류"}
        rows = self.rows.get(unit.series, [{"code": "A1", "qty": "10"}, {"code": "A2", "qty": "20"}])
        return {"rt_cd": "0", "msg_cd": "MCA00000", **dict.fromkeys(unit.tables, rows)}


class World:
    def __init__(self, home: Path, server: Server) -> None:
        self.home, self.server = home, server
        self.db = home / "data" / "raw" / "kis_extra.db"

    def run(self, hhmm: str, *args: str, day: dt.date = DAY) -> int:
        start = dt.datetime.combine(day, dt.time.fromisoformat(hhmm), tzinfo=KST).astimezone(dt.UTC)
        ticks = iter(range(10_000))
        self.server.seen.clear()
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
    before = world.sql("SELECT count(*) FROM kis_lendable")
    assert world.run("17:40", "--init") == 1
    assert world.sql("SELECT count(*) FROM kis_lendable") == before
    assert world.server.seen == []


# ── 무엇을 언제 부르나 ────────────────────────────────────────────────────────

def test_derivative_products_are_the_seven_decided_ones() -> None:
    assert DERIV == ["K2I/F001", "K2I/OC01", "K2I/OP01", "MKI/F004", "MKI/OC02", "MKI/OP02", "999/S001"]


@pytest.mark.parametrize("day", [dt.date(2026, 12, 25), dt.date(2026, 12, 26)])
def test_holiday_and_weekend_call_nothing(world: World, day: dt.date) -> None:
    assert world.run("17:30", day=day) == 0
    assert world.server.seen == []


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
    assert dict(world.sql("SELECT series, status FROM ingest_log WHERE status<>'ok'")) == {
        STOCK_FUT: "error", CALL: "no_data"}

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


# ── 판본 ───────────────────────────────────────────────────────────────────────

def test_rows_are_stored_as_received_with_when_and_what_was_asked(world: World) -> None:
    world.server.rows[FUT] = [{"code": "0007", "qty": "", "memo": None}]
    world.run("17:30")
    unit = next(u for u in collect.UNITS if u.series == FUT)
    got = world.sql("SELECT trade_date, code, qty, memo, row_no, fetched_at_utc, is_backfill, is_day_value, "
                    f"req_params FROM kis_deriv_investor WHERE series='{FUT}'")
    assert [r[:-1] for r in got] == [("20261228", "0007", "", None, 0, "2026-12-28T08:30:00Z", 0, 1)]
    assert json.loads(str(got[0][-1])) == unit.params


def test_same_content_adds_no_version_and_a_change_keeps_the_old_one(world: World) -> None:
    a, b = {"code": "A1", "qty": "10"}, {"code": "A2", "qty": "20"}
    versions = f"SELECT count(DISTINCT fetched_at_utc), count(*) FROM kis_deriv_investor WHERE series='{FUT}'"
    world.server.rows[FUT] = [a, b]
    world.run("17:30")
    world.server.rows[FUT] = [b, a]                       # 순서만 다르다
    world.run("17:35", "--observe")
    assert world.sql(versions) == [(1, 2)]
    assert world.sql(f"SELECT n_rows, n_new FROM ingest_log WHERE series='{FUT}'") == [(2, 2), (2, 0)]

    world.server.rows[FUT] = [a, {"code": "A2", "qty": "21"}]
    world.run("17:40", "--observe")
    assert world.sql(versions) == [(2, 4)]


def test_a_repeated_row_inside_one_response_is_kept(world: World) -> None:
    world.server.rows[FUT] = [{"code": "A1", "qty": "10"}] * 2
    world.run("17:30")
    assert world.sql(f"SELECT count(*) FROM kis_deriv_investor WHERE series='{FUT}'") == [(2,)]


def test_a_new_response_field_is_added_not_dropped(world: World) -> None:
    world.run("17:30")
    world.server.rows[FUT] = [{"code": "A1", "qty": "10", "open_interest": "7"}]
    assert world.run("17:30", day=dt.date(2026, 12, 29)) == 0
    assert world.sql("SELECT trade_date, open_interest FROM kis_deriv_investor "
                     f"WHERE series='{FUT}' ORDER BY trade_date, row_no") == [
        ("20261228", None), ("20261228", None), ("20261229", "7")]


# ── 그날 값으로 볼 수 있는 시각 ───────────────────────────────────────────────

def _day_flags(world: World, table: str, series: str) -> list[tuple[object, ...]]:
    return world.sql(f"SELECT DISTINCT fetched_at_utc, is_day_value FROM {table} WHERE series='{series}' ORDER BY 1")


@pytest.mark.parametrize(("hhmm", "deriv_ok", "list_ok"), [
    ("16:59", False, False),                              # 장이 덜 끝났을 수 있다
    ("17:00", True, True),
    ("17:59", True, True),
    ("18:00", False, True),                               # 야간장이 열린다
])
def test_derivative_value_counts_for_the_day_only_before_the_night_session(
        world: World, hhmm: str, deriv_ok: bool, list_ok: bool) -> None:
    assert world.run(hhmm) == (0 if deriv_ok and list_ok else 5)
    assert _day_flags(world, "kis_deriv_investor", FUT)[0][1] == int(deriv_ok)      # 저장은 한다 — 다시 못 받는다
    assert _day_flags(world, "kis_lendable", "all")[0][1] == int(list_ok)


def test_an_early_run_does_not_stand_in_for_the_evening_one(world: World) -> None:
    """이른 실행과 값이 같아도 그날 값으로 볼 수 있는 판본을 따로 남긴다 — 안 그러면 그날 값이 없는 날이 된다."""
    assert world.run("16:15") == 5
    assert world.run("17:30") == 0
    assert len(world.server.seen) == N_UNITS
    assert [f for _, f in _day_flags(world, "kis_deriv_investor", FUT)] == [0, 1]


def test_observation_calls_derivatives_again_and_is_not_a_failure(world: World) -> None:
    world.run("17:30")
    world.server.rows[FUT] = [{"code": "A1", "qty": "999"}]
    assert world.run("20:30", "--observe") == 0
    assert world.server.seen == DERIV
    assert [f for _, f in _day_flags(world, "kis_deriv_investor", FUT)] == [1, 0]
