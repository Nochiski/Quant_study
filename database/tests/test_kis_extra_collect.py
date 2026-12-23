"""kis_extra.collect — 과거를 다시 받을 수 없는 KIS 자료의 매일 받기(N-90).

호출은 실제 `kis_daily.call`(판정 · 재시도)가 하고 그 아래 `api.kis` 만 대역이다 — 네트워크를 쓰지 않고 토큰을 받지
않는다. 종목 마스터 파일은 `requests.get` 만 대역이다(키를 쓰지 않는 공개 파일). 응답 값은 모두 지어낸 것이다.
"""
from __future__ import annotations

import datetime as dt
import importlib
import json
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from unittest.mock import ANY

import pytest
import requests
from daily import kis_daily
from kis_extra import collect, master, store
from kis_master_fake import line, lines, pack
from macro.store import KST

DAY = dt.date(2026, 12, 28)                       # 월요일
FUT, CALL, STOCK_FUT = "K2I/F001", "K2I/OC01", "999/S001"
N_UNITS = len(collect.UNITS)
DERIV = [u.series for u in collect.UNITS]
MASTER_TIME = "Mon, 28 Dec 2026 01:55:00 GMT"


def ok_body(output: object) -> dict[str, object]:
    return {"rt_cd": "0", "msg_cd": "MCA00000", "output": output}


def deriv_row(value: str = "10", **extra: object) -> dict[str, object]:
    return dict.fromkeys(collect.DERIV_COLUMNS, value) | extra


class Server:
    """`api.kis` 와 마스터 파일 서버(`requests.get`)의 대역."""

    def __init__(self) -> None:
        self.day = "10"                                    # 기본 응답의 값 — 날마다 다르다
        self.rows: dict[str, object] = {}
        self.body: dict[str, dict[str, object]] = {}
        self.error: dict[str, str] = {}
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
        if unit.series in self.body:
            return self.body[unit.series]
        if unit.series in self.error:
            return {"rt_cd": "1", "msg_cd": self.error[unit.series], "msg1": "가짜 오류"}
        return ok_body(self.rows.get(unit.series, [deriv_row(self.day)]))


class World:
    def __init__(self, home: Path, server: Server, real_kis: Callable[..., object]) -> None:
        self.home, self.server, self.real_kis = home, server, real_kis
        self.db = home / "data" / "raw" / "kis_extra.db"

    def run(self, hhmm: str, *args: str, day: dt.date = DAY) -> int:
        start = dt.datetime.combine(day, dt.time.fromisoformat(hhmm), tzinfo=KST).astimezone(dt.UTC)
        ticks = iter(range(10_000))
        self.server.day = f"{day:%d}"
        self.server.seen.clear()
        self.server.downloaded.clear()
        return collect.main(list(args), clock=lambda: start + dt.timedelta(milliseconds=next(ticks)))

    def log(self, series: str) -> list[tuple[object, ...]]:
        """끝난 시도의 (상태, 비고). 시작 표시(`started`)는 뺀다."""
        return self.sql(f"SELECT status, note FROM ingest_log WHERE series='{series}' AND status<>'started' ORDER BY id")

    def bodies(self, series: str) -> list[object]:
        """남아 있는 응답 본문."""
        return [json.loads(str(b)) for (b,) in
                self.sql(f"SELECT body FROM kis_deriv_response WHERE series='{series}' ORDER BY response_id")]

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
    (cal / "kis_holidays_2027.json").write_text(json.dumps({"year": 2027, "holidays": ["20270101"]}), encoding="utf-8")
    (cal / "kis_holidays_2026.json").write_text(json.dumps({"year": 2026, "holidays": ["20261225", "20261231"]}),
                                                encoding="utf-8")
    api = importlib.import_module("api")
    monkeypatch.setattr(api, "_KIS_CACHE", str(tmp_path / "kis_token.json"))
    monkeypatch.setattr(kis_daily.time, "sleep", lambda _s: None)
    server = Server()
    real_kis = api.kis
    monkeypatch.setattr(api, "kis", server)
    monkeypatch.setattr(master.requests, "get", server.get)
    return World(tmp_path, server, real_kis)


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
    assert world.sql("SELECT series, status FROM ingest_log WHERE status NOT IN ('ok', 'started') ORDER BY id") == [
        (CALL, "no_data"), (STOCK_FUT, "error")]

    world.server.error.clear()
    world.server.rows.clear()
    assert world.run("17:50") == 0
    assert world.server.seen == [CALL, STOCK_FUT]
    assert world.run("17:55") == 0
    assert world.server.seen == []


def test_an_exception_while_unpacking_keeps_the_body_and_the_other_units(
        world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """본문은 칸으로 풀기 전에 확정돼 있다 — 푸는 코드가 죽어도 나중에 다시 풀 수 있다."""
    real = store.store_snapshot

    def broken(con: sqlite3.Connection, table: str, rows: Sequence[Mapping[str, object]], **kw: Any) -> int:
        n = real(con, table, rows, **kw)
        if kw["series"] == FUT:
            raise RuntimeError("가짜 결함")
        return n

    monkeypatch.setattr(store, "store_snapshot", broken)
    assert world.run("17:30") == 5
    assert world.log(FUT) == [("exception", "RuntimeError")]
    assert {r[0] for r in world.sql("SELECT DISTINCT series FROM kis_deriv_investor")} == set(DERIV) - {FUT}
    assert world.bodies(FUT) == [ok_body([deriv_row("28")])]


@pytest.mark.parametrize("changed", [FUT, STOCK_FUT])      # 맨 먼저 · 맨 나중 — 표의 칸을 누가 만드는지가 다르다
@pytest.mark.parametrize(("body", "note"), [
    ({"rt_cd": "0", "msg_cd": "MCA00000", "output1": [{"frgn_seln_vol": "1"}]}, "output 없음 — 받은 이름 output1"),
    ("bad-name", "칸 이름을 표에 쓸 수 없다"),
    ("upper", "칸 없음"),
    ("twice", "칸 이름이 대소문자만 다르다"),
])
def test_a_changed_response_keeps_its_body_and_does_not_break_the_others(
        world: World, body: dict[str, object] | str, note: str, changed: str) -> None:
    row = deriv_row("28")
    bodies = {"bad-name": ok_body([row | {"new-col": "1"}]), "twice": ok_body([row | {"FRGN_SELN_VOL": "1"}]),
              "upper": ok_body([{k.upper(): v for k, v in row.items()}])}
    sent = bodies[body] if isinstance(body, str) else body
    world.server.body[changed] = sent
    assert world.run("17:30") == 5
    [(status, got)] = world.log(changed)
    assert status == "shape" and note in str(got)
    assert world.bodies(changed) == [sent]
    assert {s: world.log(s)[0][0] for s in DERIV if s != changed} == dict.fromkeys(set(DERIV) - {changed}, "ok")
    assert world.sql("SELECT count(*) FROM kis_deriv_investor WHERE is_day_value=1") == [(N_UNITS - 1,)]


def test_an_error_response_body_is_kept_too(world: World) -> None:
    world.server.error[FUT] = "OPSQ2001"
    world.run("17:30")
    assert world.bodies(FUT) == [{"rt_cd": "1", "msg_cd": "OPSQ2001", "msg1": "가짜 오류"}]


def test_no_token_or_key_reaches_the_ledger_or_the_output(
        world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """진짜 `api.kis` 로 요청 머리글에 비밀을 실어 보낸다 — 대역은 그 아래 HTTP 다."""
    api = importlib.import_module("api")
    secrets = {"authorization": "Bearer TOKEN-7f3a", "appkey": "KEY-91bc", "appsecret": "SECRET-e02d"}
    sent: list[Mapping[str, str]] = []

    def get(url: str, headers: Mapping[str, str] | None = None, params: Mapping[str, str] | None = None,
            **kw: object) -> requests.Response:
        if headers is None:
            return world.server.get(url, **kw)
        sent.append(headers)
        r = requests.Response()
        r.status_code, r._content = 200, json.dumps(world.server(url, "", params or {})).encode()
        return r

    monkeypatch.setattr(api, "kis", world.real_kis)
    monkeypatch.setattr(api, "_kis_token", lambda: "TOKEN-7f3a")
    monkeypatch.setitem(api._K, "KIS_APP_KEY", secrets["appkey"])
    monkeypatch.setitem(api._K, "KIS_APP_SECRET", secrets["appsecret"])
    monkeypatch.setattr(master.requests, "get", get)
    assert world.run("17:30") == 0
    assert len(sent) == N_UNITS and all(sent[0][k] == v for k, v in secrets.items())
    con = sqlite3.connect(world.db)
    dump = "\n".join(con.iterdump()) + capsys.readouterr().out
    con.close()
    assert not [s for s in ("TOKEN-7f3a", "KEY-91bc", "SECRET-e02d") if s in dump]


@pytest.mark.parametrize("empty", [[], [{}], {}])
def test_an_empty_output_is_no_data(world: World, empty: object) -> None:
    world.server.rows[FUT] = empty
    assert world.run("17:30") == 5
    assert world.log(FUT) == [("no_data", "")]


def test_an_output_that_is_not_rows_is_a_failure_not_an_empty_day(world: World) -> None:
    world.server.rows[FUT] = "점검 중"
    assert world.run("17:30") == 5
    assert world.log(FUT) == [("shape", "output out_is_str")]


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
    world.server.rows[FUT] = [deriv_row("0", bsop_date="20261228")]     # 72칸 밖의 숫자는 값이 아니다
    assert world.run("17:30") == 5
    assert world.log(FUT) == [("all_zero", "")]
    world.server.rows.clear()
    assert world.run("17:55") == 0
    assert world.server.seen == [FUT]
    assert _flags(world) == [(0,), (1,)]


@pytest.mark.parametrize(("rows", "note"), [
    ([{k: v for k, v in deriv_row().items() if k != "frgn_ntby_qty"}], "칸 없음 frgn_ntby_qty"),
    ([deriv_row("1"), deriv_row("2")], "행 2"),
    ([deriv_row("", frgn_seln_vol="5")], "숫자 아님 frgn_shnu_vol frgn_ntby_qty frgn_seln_tr_pbmn"),
    ([deriv_row("5", etc_corp_ntby_tr_pbmn="-")], "숫자 아님 etc_corp_ntby_tr_pbmn"),
])
def test_an_unexpected_shape_is_kept_but_reported(world: World, rows: list[object], note: str) -> None:
    world.server.rows[FUT] = rows
    assert world.run("17:30") == 5
    assert world.log(FUT) == [("shape", note)]
    assert _flags(world) == [(0,)] * len(rows)


def test_rows_are_stored_as_received_with_when_and_what_was_asked(world: World) -> None:
    world.server.rows[FUT] = [deriv_row("0007", frgn_seln_vol="-12.50", open_interest="")]
    world.run("17:30")
    unit = next(u for u in collect.UNITS if u.series == FUT)
    got = world.sql("SELECT trade_date, prsn_seln_vol, frgn_seln_vol, open_interest, row_no, fetched_at_utc, "
                    f"is_backfill, is_day_value, req_params FROM kis_deriv_investor WHERE series='{FUT}'")
    assert [r[:-1] for r in got] == [("20261228", "0007", "-12.50", "", 0, "2026-12-28T08:30:00Z", 0, 1)]
    assert json.loads(str(got[0][-1])) == unit.params


def test_same_content_adds_no_version_and_a_change_keeps_the_old_one(world: World) -> None:
    world.run("17:30")
    world.run("17:35", "--observe")
    assert _flags(world) == [(1,)]
    assert world.log(FUT) == [("ok", ""), ("ok", "")]                  # 같은 날의 앞 판본과 같은 것은 `stale` 이 아니다
    world.server.rows[FUT] = [deriv_row("11")]
    world.run("17:40", "--observe")
    assert _flags(world) == [(1,), (1,)]


def test_yesterdays_value_again_is_not_todays_value_and_is_asked_again(world: World) -> None:
    next_day = dt.date(2026, 12, 29)
    world.run("17:30")
    world.server.rows[FUT] = [deriv_row("28", new_col="9")]            # 72칸이 전날과 같다
    assert world.run("17:30", day=next_day) == 5
    assert world.log(FUT)[-1] == ("stale", "20261228 값과 같다")
    assert _flags(world) == [(1,), (0,)]
    world.server.rows[FUT] = [deriv_row("28", etc_corp_ntby_tr_pbmn="29")]
    assert world.run("17:55", day=next_day) == 0
    assert world.server.seen == [FUT]
    assert _flags(world) == [(1,), (0,), (1,)]


def test_a_value_seen_only_outside_the_window_on_an_earlier_day_is_stale_too(world: World) -> None:
    """하루를 놓치고 늦은 관측만 남았는데 다음 날 KIS 갱신이 멈춰 그 값이 다시 온다."""
    world.run("17:30")
    world.server.rows[FUT] = [deriv_row("77")]
    assert world.run("20:30", "--observe", day=dt.date(2026, 12, 29)) == 0
    assert world.run("17:30", day=dt.date(2026, 12, 30)) == 5
    assert world.log(FUT)[-1] == ("stale", "20261229 값과 같다")
    assert _flags(world) == [(1,), (0,), (0,)]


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


# ── 부르는 순서 ───────────────────────────────────────────────────────────────

def test_the_retry_starts_with_what_was_not_tried_yet(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """17:30 실행이 두 번째 조회에서 멈춘 채 시간 제한에 끊기면 17:55 은 세 번째부터 부른다."""
    first, second, *rest = DERIV
    world.server.error[first] = "OPSQ2001"
    real = kis_daily.call_body

    def killed(url: str, tr: str, params: Mapping[str, str], label: str) -> kis_daily.BodyOutcome:
        if label.endswith(second):
            raise KeyboardInterrupt
        return real(url, tr, params, label)

    monkeypatch.setattr(kis_daily, "call_body", killed)
    with pytest.raises(KeyboardInterrupt):
        world.run("17:30")
    monkeypatch.setattr(kis_daily, "call_body", real)
    world.server.error.clear()
    assert world.run("17:55") == 0
    assert world.server.seen == [*rest, first, second]


# ── 직전 거래일 확인(아침 실행) ───────────────────────────────────────────────

NEXT = dt.date(2026, 12, 29)


def _morning(world: World, capsys: pytest.CaptureFixture[str], day: dt.date = NEXT) -> tuple[int, str]:
    capsys.readouterr()
    rc = world.run("08:30", "--master", day=day)
    return rc, capsys.readouterr().out.splitlines()[-1]


def test_a_complete_previous_day_is_silent_and_the_check_skips_holidays(
        world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert world.run("17:30", day=dt.date(2026, 12, 30)) == 0
    rc, _ = _morning(world, capsys, dt.date(2027, 1, 4))                                       # 31일 · 1일 휴장 · 주말
    assert rc == 0


def test_a_day_with_no_run_at_all_is_reported_the_next_morning(
        world: World, capsys: pytest.CaptureFixture[str]) -> None:
    rc, last = _morning(world, capsys)
    assert rc == collect.RC_LOST
    assert "2026-12-28 빠짐" in last
    assert f"deriv {' · '.join(DERIV)}(실행 기록 없음)" in last
    assert "master kospi · kosdaq(실행 기록 없음)" in last


def test_the_reason_recorded_that_day_is_reported(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.server.error[STOCK_FUT] = "OPSQ2001"
    world.server.rows[CALL] = [deriv_row("0")]
    world.run("17:30")
    world.run("17:55")
    world.server.error.clear()
    world.server.rows.clear()
    world.run("20:30", "--observe")                                   # 늦게 받은 값은 그날 값이 아니다
    rc, last = _morning(world, capsys)
    assert rc == collect.RC_LOST
    assert f"deriv {CALL}(all_zero → outside_window 20:30)" in last
    assert f"deriv {STOCK_FUT}(error OPSQ2001 → outside_window 20:30)" in last
    assert "master" not in last.split("빠짐")[1] and FUT not in last


def test_an_unreadable_master_download_counts_as_not_received(
        world: World, capsys: pytest.CaptureFixture[str]) -> None:
    good = world.server.files["kospi"]
    world.server.files["kospi"] = b"<html>maintenance</html>"
    world.run("17:30")
    world.server.files["kospi"] = good
    rc, last = _morning(world, capsys)
    assert rc == collect.RC_LOST and "master kospi(shape BadZipFile" in last

    world.server.files["kospi"] = pack("kospi", lines("kospi", k200=194))
    world.run("17:30", day=NEXT)                                      # 원본이 온전하면 기준을 고쳐 다시 풀 수 있다
    world.server.files["kospi"] = good
    assert _morning(world, capsys, dt.date(2026, 12, 30))[0] == 0


def test_days_before_the_ledger_was_made_are_not_checked(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert _morning(world, capsys, DAY)[0] == 0                       # 원장은 28일에 만들었다. 24일은 보지 않는다


def test_a_lost_ledger_is_an_alarm_in_the_morning_run(fresh: World, capsys: pytest.CaptureFixture[str]) -> None:
    rc, last = _morning(fresh, capsys)
    assert rc == collect.RC_LOST and str(fresh.home) not in last      # 텔레그램으로 나가는 줄이다
    assert not fresh.db.exists()


def test_a_broken_ledger_is_an_alarm_in_the_morning_run(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.db.write_bytes(b"not a database" * 100)
    rc, last = _morning(world, capsys)
    assert rc == collect.RC_LOST and "원장을 쓸 수 없다" in last
    assert str(world.home) not in last
    with pytest.raises(sqlite3.DatabaseError):                        # 저녁 실행은 전처럼 rc 1 → warn
        world.run("17:30")


def test_an_unreadable_calendar_is_an_alarm_only_in_the_morning_run(
        world: World, capsys: pytest.CaptureFixture[str]) -> None:
    for f in (world.home / "data" / "calendar").iterdir():
        f.write_text("{", encoding="utf-8")
    rc, last = _morning(world, capsys)
    assert rc == collect.RC_LOST and "달력을 쓸 수 없어" in last
    assert str(world.home) not in last
    assert world.run("17:30") == 1


def test_the_last_complete_day_is_named_when_several_days_are_lost(
        world: World, capsys: pytest.CaptureFixture[str]) -> None:
    assert "2026-12-28 빠짐(온전한 날 없음)" in _morning(world, capsys)[1]
    world.run("17:30")                                                # 28일만 온전하고 29 · 30일이 빠졌다
    _, last = _morning(world, capsys, dt.date(2027, 1, 4))
    assert "2026-12-30 빠짐(마지막으로 온전한 날 2026-12-28)" in last


# ── 종목 마스터 파일 ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────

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
    (lambda: pack("kospi", lines("kospi", k200=194)), "kospi200_sector 194"),
    (lambda: pack("kospi", lines("kospi", k200=206)), "kospi200_sector 206"),
    (lambda: pack("kospi", lines("kospi", k100=94)), "kospi100 94"),
    (lambda: pack("kospi", lines("kospi", k100=106)), "kospi100 106"),
    (lambda: pack("kospi", lines("kospi", k50=47)), "kospi50 47"),
    (lambda: pack("kospi", lines("kospi", k50=53)), "kospi50 53"),
    (lambda: pack("kospi", lines("kospi", krx300=0)), "krx300 0"),
    (lambda: pack("kospi", lines("kospi", krx100=0)), "krx100 0"),
    (lambda: pack("kospi", lines("kospi", credit=0)), "credit_ok 0"),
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


@pytest.mark.parametrize("members", [{"kq150": 144}, {"kq150": 156}, {"krx300": 0}, {"krx100": 0}, {"credit": 0}])
def test_kosdaq_membership_has_its_own_bounds(world: World, members: dict[str, int]) -> None:
    _put(world, "kosdaq", lines("kosdaq", **members))
    assert world.run("08:30", "--master") == 5
    assert _parsed(world) == [("kospi", 1000)]


def test_no_lendable_stock_is_noted_but_not_a_failure(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    """공매도가 전면 금지된 기간에는 대주 가능이 0종목일 수 있다."""
    _put(world, "kospi", lines("kospi", lend=0))
    assert world.run("17:30") == 0
    assert "master kospi(대주 가능 0종목)" in capsys.readouterr().out.splitlines()[-1]
    assert _parsed(world) == [("kospi", 1000), ("kosdaq", 1000)]


def test_an_exception_while_parsing_a_file_keeps_the_raw_file(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_a: object) -> int:
        raise RuntimeError("가짜 결함")

    monkeypatch.setattr(master, "build_rows", broken)
    assert world.run("08:30", "--master") == 5
    assert world.sql("SELECT market, body FROM kis_master_file ORDER BY file_id") == list(world.server.files.items())
    assert world.sql("SELECT count(*) FROM kis_master_fetch") == [(2,)]


def test_a_failed_download_keeps_the_rest_and_the_next_run_gets_it(world: World) -> None:
    world.server.down.add("kospi")
    assert world.run("17:30") == 5
    assert _parsed(world) == [("kosdaq", 1000)]
    assert world.log("kospi") == [("error", "ConnectionError")]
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
