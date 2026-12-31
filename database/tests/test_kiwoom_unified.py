"""kiwoom_unified.collect - KRX + 넥스트레이드 합친 투자자별 수급의 매일 받기(N-130).

호출은 실제 `kw_daily.call_tr`(판정 · 재시도)가 하고 그 아래 `api.kiwoom` 만 대역이다 - 네트워크 · 토큰을 쓰지 않는다.
시세 · 수급 값과 종목코드는 모두 지어낸 것이다.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
import sys
import types
from collections.abc import Mapping
from pathlib import Path

import pytest
from daily import kw_daily
from kiwoom_unified import collect
from macro.store import KST

DAY = dt.date(2026, 12, 30)                       # 수요일
D = "20261230"
A, B, C = "000010", "0001A0", "000020"            # 영문이 섞인 코드 하나


def flow_row(d: str, value: str = "5", volume: str = "1000", **extra: str) -> dict[str, str]:
    return {"dt": d, "cur_prc": "+100", "pred_pre": "+1", "acc_trde_prica": "1", "acc_trde_qty": volume,
            **dict.fromkeys(kw_daily.FLOW_KEYS, value), **extra}


class FakeApi(types.ModuleType):
    """`api` 모듈 대역 - 수집기는 `kiwoom` 과 비공개 토큰 `_kw_tok` 만 본다."""

    _kw_tok: str | None = None


class Server:
    """`api.kiwoom` 대역. 종목마다 최신부터 날짜 줄 셋을 준다."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.rows: dict[str, list[dict[str, str]]] = {}
        self.token_after: int | None = None          # 이만큼 부른 뒤로는 8005
        self.module: FakeApi | None = None           # `api` 대역 - 토큰(`_kw_tok`)을 바꾼다
        self.renew_at: set[int] = set()              # 이 번째 콜에서 토큰이 새로 바뀐다(다시 받기)
        self.broken: set[str] = set()                # 이 종목은 JSON 이 아닌 응답(재시도 뒤 error)

    def kiwoom(self, api_id: str, url: str, body: Mapping[str, str], cont: object = None,
               next_key: object = None) -> tuple[dict[str, object], dict[str, str]]:
        assert (api_id, url) == ("ka10060", "/api/dostk/chart")
        self.asked.append(body["stk_cd"])
        if self.module is not None:
            if self.module._kw_tok is None:          # 첫 콜의 처음 받기는 다시 받기가 아니다
                self.module._kw_tok = "t0"
            if len(self.asked) in self.renew_at:
                self.module._kw_tok = f"t{len(self.asked)}"
        if body["stk_cd"].removesuffix("_AL") in self.broken:
            raise ValueError("가짜 점검 화면")
        if self.token_after is not None and len(self.asked) > self.token_after:
            return {"return_code": 3, "return_msg": "[8005:토큰이 유효하지 않습니다]"}, {}
        code = body["stk_cd"].removesuffix("_AL")
        rows = self.rows.get(code, [flow_row(body["dt"]), flow_row("20261229"), flow_row("20261228")])
        return {"return_code": 0, "return_msg": "정상", "stk_invsr_orgn_chart": rows}, {}


class World:
    def __init__(self, home: Path, server: Server) -> None:
        self.home, self.server = home, server
        self.raw = home / "data" / "raw"
        self.db = self.raw / "kiwoom_unified.db"
        self.kiwoom = self.raw / "kiwoom.db"
        self.slept = 0.0
        self.runs = 0
        self.auto_evening = True                     # 실행 전에 그날 저녁 키움 받기가 끝난 줄을 둔다

    def master(self, day: str, codes: Mapping[str, str]) -> None:
        con = sqlite3.connect(self.kiwoom)
        con.execute("CREATE TABLE IF NOT EXISTS ka10099_stock_master (snap_date TEXT, mrkt_tp TEXT, code TEXT, "
                    "nxtEnable TEXT, collected_at TEXT, PRIMARY KEY (snap_date, code))")
        con.executemany("INSERT OR REPLACE INTO ka10099_stock_master VALUES (?, '0', ?, ?, 'x')",
                        [(day, c, y) for c, y in codes.items()])
        con.commit()
        con.close()

    def krx(self, day: str, rows: Mapping[str, Mapping[str, str | None]]) -> None:
        """KRX 원장(ka10060 종목코드 그대로)의 그날 줄."""
        con = sqlite3.connect(self.kiwoom)
        cols = ("dt", "acc_trde_prica", "acc_trde_qty", *kw_daily.FLOW_KEYS)
        con.execute(f"CREATE TABLE IF NOT EXISTS ka10060_investor_flows (ticker TEXT, {', '.join(cols)}, "
                    "src_api TEXT, collected_at TEXT, PRIMARY KEY (ticker, dt))")
        for t, r in rows.items():
            con.execute(f"INSERT INTO ka10060_investor_flows (ticker, {', '.join(cols)}) VALUES "
                        f"({', '.join('?' * (len(cols) + 1))})", (t, *(r.get(c) for c in cols)))
        con.commit()
        con.close()

    def evening(self, status: str, day: str = D) -> None:
        con = sqlite3.connect(self.raw / "daily_run.db")
        con.execute("CREATE TABLE IF NOT EXISTS run (run_id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL, "
                    "source TEXT NOT NULL, started TEXT NOT NULL, ended TEXT, n_calls INTEGER, n_rows INTEGER, "
                    "status TEXT NOT NULL, detail TEXT)")
        con.execute("INSERT INTO run (date, source, started, status) VALUES (?, 'kiwoom_fetch', 'x', ?)", (day, status))
        con.commit()
        con.close()

    def run(self, hhmm: str = "21:30", day: dt.date = DAY, on_sleep=None) -> int:
        if self.auto_evening:
            self.evening("ok", day=f"{day:%Y%m%d}")
        self.runs += 1                               # 같은 시각의 실행끼리 받은 시각이 겹치지 않게 1초씩 민다
        self.now = (dt.datetime.combine(day, dt.time.fromisoformat(hhmm), tzinfo=KST).astimezone(dt.UTC)
                    + dt.timedelta(seconds=self.runs))
        self.slept = 0.0
        self.server.asked.clear()

        def clock() -> dt.datetime:
            self.now += dt.timedelta(milliseconds=1)
            return self.now

        def sleep(s: float) -> None:
            self.slept += s
            self.now += dt.timedelta(seconds=s)
            if on_sleep:
                on_sleep(self)

        return collect.main([], clock=clock, sleep=sleep)

    def sql(self, query: str, *args: object) -> list[tuple[object, ...]]:
        con = sqlite3.connect(self.db)
        try:
            return con.execute(query, args).fetchall()
        finally:
            con.close()

    def last_run(self) -> tuple[object, ...]:
        return self.sql("SELECT status, n_requested, n_calls, detail FROM unified_run ORDER BY run_id DESC LIMIT 1")[0]


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    monkeypatch.setenv("QL_HOME", str(tmp_path))
    cal = tmp_path / "data" / "calendar"
    cal.mkdir(parents=True)
    for year in (2026, 2027):
        days = (dt.date(year, 1, 1) + dt.timedelta(days=i) for i in range(365))
        holidays = [x.strftime("%Y%m%d") for x in days if x.weekday() >= 5 or x == dt.date(2026, 12, 31)]
        (cal / f"kis_holidays_{year}.json").write_text(json.dumps({"year": year, "holidays": holidays}),
                                                       encoding="utf-8")
    server = Server()
    module = FakeApi("api")
    monkeypatch.setattr(module, "kiwoom", server.kiwoom, raising=False)
    server.module = module
    monkeypatch.setitem(sys.modules, "api", module)
    monkeypatch.setattr(kw_daily, "BACKOFF_SEC", 0)
    monkeypatch.setattr(collect.signal, "signal", lambda *_a: None)   # pytest 프로세스의 SIGTERM 처리를 바꾸지 않는다
    w = World(tmp_path, server)
    w.raw.mkdir(parents=True)
    assert collect.main(["--init"]) == 0
    w.master(D, {A: "Y", B: "Y", C: "N"})
    return w


# ── 받기 · 저장 ──────────────────────────────────────────────────────────────
def test_codes_are_asked_with_al_and_stored_as_six_characters(world: World) -> None:
    assert world.run() == 0
    assert world.server.asked == [A + "_AL", B + "_AL"]               # nxtEnable='N' 은 부르지 않는다
    assert world.sql("SELECT DISTINCT series FROM ka10060_al_investor_flows ORDER BY 1") == [(A,), (B,)]
    assert world.sql("SELECT ticker, status, n_rows, n_new, first_dt, last_dt FROM unified_call ORDER BY ticker") == [
        (A, "ok", 3, 3, "20261228", D), (B, "ok", 3, 3, "20261228", D)]
    assert world.last_run()[:3] == ("ok", 2, 2)
    # 처음 받은 종목의 줄은 받은 시각이 공개 시각이 아니다
    assert world.sql("SELECT DISTINCT is_backfill, req_from FROM ka10060_al_investor_flows") == [(1, D)]


def test_same_content_adds_no_version_and_a_changed_cell_adds_only_that_row(world: World) -> None:
    world.run()
    assert world.run() == 0
    assert world.sql("SELECT count(*), sum(n_new) FROM unified_call WHERE run_id=2") == [(2, 0)]
    world.server.rows[A] = [flow_row(D), flow_row("20261229", orgn="-7"), flow_row("20261228")]
    world.run()
    rows = world.sql("SELECT dt, orgn, is_backfill FROM ka10060_al_investor_flows WHERE series=? ORDER BY dt, "
                     "fetched_at_utc", A)
    assert rows == [("20261228", "5", 1), ("20261229", "5", 1), ("20261229", "-7", 0), (D, "5", 1)]
    assert world.sql("SELECT count(*) FROM ka10060_al_investor_flows") == [(7,)]


def test_non_date_rows_are_neither_stored_nor_counted(world: World) -> None:
    world.server.rows[A] = [flow_row(D), {"dt": "A000010", "sum_col": "1"}, flow_row("20261229")]
    assert world.run() == 0                                            # 합계 줄의 칸은 칸 검사에도 들지 않는다
    assert world.sql("SELECT status, n_rows, first_dt, last_dt, note FROM unified_call WHERE ticker=?", A) == [
        ("ok", 2, "20261229", D, "날짜 꼴 아닌 줄 1")]
    assert world.sql("SELECT count(*) FROM ka10060_al_investor_flows WHERE series=?", A) == [(2,)]


def test_a_new_field_on_one_ticker_does_not_re_version_the_others(world: World) -> None:
    world.run()
    world.server.rows[A] = [flow_row(D, new_col="9")]
    world.run()
    assert world.sql("SELECT ticker, n_new FROM unified_call WHERE run_id=2 ORDER BY ticker") == [(A, 1), (B, 0)]
    world.server.rows.pop(A)
    world.run()
    assert world.sql("SELECT ticker, n_new FROM unified_call WHERE run_id=3 ORDER BY ticker") == [(A, 1), (B, 0)]


def test_a_field_differing_only_in_case_fails_that_ticker_only(world: World) -> None:
    world.run()
    world.server.rows[A] = [flow_row(D, ORGN="9")]
    assert world.run() == collect.RC_WARN
    assert world.sql("SELECT ticker, status FROM unified_call WHERE run_id=2 ORDER BY ticker") == [
        (A, "error"), (B, "ok")]


def test_an_error_after_calling_closes_the_run_line(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_a: object) -> None:
        raise sqlite3.OperationalError("가짜 잠김")

    monkeypatch.setattr(collect, "krx_day", broken)
    with pytest.raises(sqlite3.OperationalError):
        world.run()
    assert world.last_run()[:3] == ("error", None, 2)


def test_a_new_field_is_warned_and_stored(world: World) -> None:
    world.run()
    world.server.rows[A] = [flow_row(D, new_col="9")]
    assert world.run() == collect.RC_WARN
    assert "새 칸=['new_col']" in str(world.last_run()[3])
    assert world.sql("SELECT new_col FROM ka10060_al_investor_flows WHERE series=? AND new_col IS NOT NULL", A) == [
        ("9",)]


# ── 대상 ────────────────────────────────────────────────────────────────────
def test_a_ticker_leaving_nextrade_is_asked_for_ten_more_trading_days(world: World) -> None:
    day = dt.date(2026, 12, 1)
    world.master("20261201", {A: "Y", B: "Y"})
    world.run(day=day)
    asked_days = []
    for i in range(1, 14):
        day += dt.timedelta(days=1)
        while day.weekday() >= 5:
            day += dt.timedelta(days=1)
        world.master(f"{day:%Y%m%d}", {A: "Y", B: "N"})
        world.server.rows.pop(B, None)
        world.run(day=day)
        if B + "_AL" in world.server.asked:
            asked_days.append(i)
    assert asked_days == list(range(1, 11))


@pytest.mark.parametrize("codes", [{}, {A: "N"}])
def test_no_snapshot_or_no_nextrade_ticker_calls_nothing(world: World, codes: dict[str, str]) -> None:
    world.kiwoom.unlink()
    if codes:
        world.master(D, codes)
    assert world.run() == collect.RC_WARN
    assert world.server.asked == []
    assert world.last_run()[0] == "no_snapshot"


def test_the_latest_snapshot_is_used_when_today_has_none(world: World) -> None:
    world.master("20261229", {C: "Y"})
    world.run(day=dt.date(2027, 1, 4))
    assert world.server.asked == [A + "_AL", B + "_AL"]                 # 12-30 이 그 앞 가장 최근
    assert "스냅샷=20261230" in str(world.last_run()[3])               # 며칠 묵은 목록인지 나중에 본다


def test_targets_above_the_cap_are_cut(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(collect, "MAX_CALLS", 1)
    assert world.run() == collect.RC_WARN
    assert world.server.asked == [A + "_AL"]
    assert "상한 1" in str(world.last_run()[3])


# ── 순서 ────────────────────────────────────────────────────────────────────
def test_holiday_calls_nothing(world: World) -> None:
    assert world.run(day=dt.date(2026, 12, 31)) == 0
    assert world.server.asked == []
    assert world.sql("SELECT count(*) FROM unified_run") == [(0,)]


def test_before_2105_calls_nothing(world: World) -> None:
    assert world.run("21:04") == collect.RC_EARLY
    assert world.server.asked == []
    assert world.last_run()[0] == "too_early"


@pytest.mark.parametrize("size", [None, 0])
def test_a_missing_or_empty_file_is_not_created_and_nothing_is_called(world: World, size: int | None) -> None:
    for p in world.raw.glob("kiwoom_unified.db*"):
        p.unlink()
    if size == 0:
        world.db.touch()
    assert world.run() == 1
    assert world.server.asked == []
    assert world.db.exists() == (size == 0) and (not world.db.exists() or world.db.stat().st_size == 0)


def test_init_refuses_an_existing_file(world: World) -> None:
    assert collect.main(["--init"]) == 1


def test_it_waits_for_the_evening_fetch_and_then_calls(world: World) -> None:
    world.auto_evening = False
    world.evening("running")

    def finish_after_three(w: World) -> None:
        if w.slept >= 180:
            con = sqlite3.connect(w.raw / "daily_run.db")
            con.execute("UPDATE run SET status='ok'")
            con.commit()
            con.close()

    assert world.run(on_sleep=finish_after_three) == 0
    assert world.server.asked == [A + "_AL", B + "_AL"]
    assert "기다림=0:03:00" in str(world.last_run()[3])


def test_it_gives_up_after_twenty_minutes_of_evening_fetch(world: World) -> None:
    world.auto_evening = False
    world.evening("ok", day="20261229")
    world.evening("running")
    assert world.run() == collect.RC_WARN
    assert world.server.asked == []
    assert world.slept == 20 * 60
    assert world.last_run()[0] == "evening_busy"


@pytest.mark.parametrize(("states", "waits"), [(("running", "ok"), False), (("ok", "running"), True)])
def test_only_the_last_evening_fetch_line_of_the_day_counts(world: World, states: tuple[str, ...],
                                                             waits: bool) -> None:
    # 끊겨 running 이 남은 줄 뒤에 손으로 다시 돌려 ok 가 났으면 부른다. 마지막 줄이 도는 중이면 기다린다
    world.auto_evening = False
    for s in states:
        world.evening(s)
    assert world.run() == (collect.RC_WARN if waits else 0)
    assert (world.last_run()[0] == "evening_busy") == waits
    assert (world.slept == 20 * 60) == waits


def test_a_finished_or_other_day_evening_fetch_does_not_block(world: World) -> None:
    world.auto_evening = False
    world.evening("running", day="20261229")
    world.evening("ok")
    assert world.run() == 0
    assert world.slept < 60


@pytest.mark.parametrize("make_db", [False, True])
def test_it_also_waits_while_the_evening_fetch_has_not_started(world: World, make_db: bool) -> None:
    world.auto_evening = False
    if make_db:
        world.evening("ok", day="20261229")                # 다른 날 줄만 있다

    def start_and_finish_after_two(w: World) -> None:
        if w.slept >= 120:
            w.evening("ok")

    assert world.run(on_sleep=start_and_finish_after_two) == 0
    assert "기다림=0:02:00" in str(world.last_run()[3])


def test_the_run_limit_stops_the_rest(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(collect, "RUN_LIMIT", dt.timedelta(milliseconds=5))
    assert world.run() == collect.RC_WARN
    assert world.server.asked == [A + "_AL"]
    assert world.last_run()[0] == "stopped"


def test_token_failure_stops_there_and_keeps_what_was_received(world: World) -> None:
    world.master(D, {C: "Y"})
    world.server.token_after = 1
    assert world.run() == collect.RC_WARN
    assert world.server.asked == [A + "_AL", C + "_AL"]                  # 토큰 실패는 다시 부르지 않는다
    assert world.last_run()[:3] == ("stopped", 3, 2)
    assert world.sql("SELECT ticker, status FROM unified_call ORDER BY ticker") == [(A, "ok"), (C, "error")]
    assert world.sql("SELECT DISTINCT series FROM ka10060_al_investor_flows") == [(A,)]


# 다른 프로그램과 번갈아 토큰을 다시 받으면 서로의 토큰을 죽인다 - `api.py` 는 상한이 없어 수집기에서 막는다
NINE = [f"0001{i:02d}" for i in range(1, 10)]


def _only(world: World, codes: list[str]) -> None:
    world.master(D, {A: "N", B: "N", **dict.fromkeys(codes, "Y")})


def test_one_token_change_is_recorded_and_the_run_goes_on(world: World) -> None:
    _only(world, NINE[:4])
    world.server.renew_at = {2}
    assert world.run() == 0
    assert world.server.asked == [c + "_AL" for c in NINE[:4]]
    assert world.sql("SELECT ticker, note FROM unified_call WHERE note!='' ORDER BY ticker") == [
        (NINE[1], "토큰 바뀜 1번째")]
    assert world.last_run()[0] == "ok" and "토큰바뀜=1" in str(world.last_run()[3])


def test_a_second_token_change_stores_that_ticker_and_stops(world: World) -> None:
    _only(world, NINE[:4])
    world.server.renew_at = {2, 3}
    assert world.run() == collect.RC_WARN
    assert world.server.asked == [c + "_AL" for c in NINE[:3]]
    assert world.sql("SELECT DISTINCT series FROM ka10060_al_investor_flows ORDER BY 1") == [(c,) for c in NINE[:3]]
    status, _, calls, detail = world.last_run()
    assert (status, calls) == ("stopped", 3)
    assert "토큰바뀜=2" in str(detail) and "멈춤=토큰 2번 바뀜 남은 1종목" in str(detail)


def test_five_errors_in_a_row_stop_the_run(world: World) -> None:
    _only(world, NINE[:7])
    world.server.broken = set(NINE[:5])
    assert world.run() == collect.RC_WARN
    assert sorted(set(world.server.asked)) == [c + "_AL" for c in NINE[:5]]
    status, _, calls, detail = world.last_run()
    assert (status, calls) == ("stopped", 5)
    assert "멈춤=error 5종목 연속 남은 2종목" in str(detail)


def test_an_ok_between_errors_resets_the_streak(world: World) -> None:
    _only(world, NINE)
    world.server.broken = set(NINE) - {NINE[4]}
    assert world.run() == collect.RC_WARN
    assert sorted(set(world.server.asked)) == [c + "_AL" for c in NINE]
    assert world.last_run()[:3] == ("warn", 9, 9)


# ── 검사 ────────────────────────────────────────────────────────────────────
def _krx(volume: str = "900", value: str = "4") -> dict[str, str]:
    return {"dt": D, "acc_trde_qty": volume, **dict.fromkeys(kw_daily.FLOW_KEYS, value)}


def test_checks_pass_when_unified_is_at_least_krx(world: World) -> None:
    world.krx(D, {A: _krx(), B: _krx(volume="1000")})
    assert world.run() == 0
    assert "검사" not in str(world.last_run()[3]) and "KRX대조=2" in str(world.last_run()[3])


def test_too_few_tickers_with_the_day_row_warns(world: World) -> None:
    world.server.rows[B] = [flow_row("20261229")]
    assert world.run() == collect.RC_WARN
    assert "그날 줄 1/2" in str(world.last_run()[3])


def test_volume_smaller_than_krx_warns(world: World) -> None:
    world.krx(D, {A: _krx(volume="1001"), B: _krx()})
    assert world.run() == collect.RC_WARN
    assert f"거래량이 KRX 보다 작다 1종목({A})" in str(world.last_run()[3])


def test_krx_volume_falls_back_to_the_old_field(world: World) -> None:
    world.krx(D, {A: {**_krx(), "acc_trde_qty": None, "acc_trde_prica": "2000"}})
    assert world.run() == collect.RC_WARN
    assert "거래량이 KRX 보다 작다 1종목" in str(world.last_run()[3])


@pytest.mark.parametrize(("same", "warned"), [(1, False), (2, True)])
def test_more_than_half_equal_to_krx_warns(world: World, same: int, warned: bool) -> None:
    world.krx(D, {A: _krx(value="5"), B: _krx(value="5" if same == 2 else "4")})
    assert world.run() == (collect.RC_WARN if warned else 0)
    assert ("투자자 13칸이 KRX 와 같다" in str(world.last_run()[3])) == warned


def test_a_missing_field_warns(world: World) -> None:
    row = flow_row(D)
    del row["natfor"]
    world.server.rows[A] = [row]
    assert world.run() == collect.RC_WARN
    assert "없는 칸=['natfor']" in str(world.last_run()[3])


# ── 원장은 읽기만 ───────────────────────────────────────────────────────────
def test_kiwoom_db_is_not_changed_by_a_single_byte(world: World) -> None:
    world.krx(D, {A: _krx()})
    world.evening("ok")
    before = hashlib.sha256(world.kiwoom.read_bytes()).hexdigest()
    world.run()
    world.run()
    assert hashlib.sha256(world.kiwoom.read_bytes()).hexdigest() == before
