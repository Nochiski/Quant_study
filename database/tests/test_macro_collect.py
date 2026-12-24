"""macro.collect — 매크로 원장 수집 실행기(`python -m macro.collect`, N-78).

원천 셋의 수집 코드는 진짜가 돌고 맨 아래 전송 계층(KRX HTTP 세션 · ECOS HTTP 한 번 · `api.kis`)만 `macro_fake` 대역이다 —
이 파일은 네트워크를 쓰지 않고 토큰을 받지 않는다.
"""
from __future__ import annotations

import datetime as dt
import importlib
import sqlite3
from pathlib import Path
from typing import NamedTuple

import pytest
from daily import kis_daily
from macro import collect, ecos, store
from macro.tally import window
from macro_fake import EcosServer, KisServer, KrxSession, clock, idx_rows, make_krx_ledger, weekdays

DAY = "20261119"
ONLY = "722Y001/D/*,200Y102/Q/*,drv/fut*,idx/*,N/SPX,X/FX@KRW"     # ECOS 2항목 · KRX 2종 · KIS 2코드
KEY = "FAKEECOSKEY0123456789"


class World(NamedTuple):
    db: Path
    krx_db: Path
    krx: KrxSession
    ecos: EcosServer
    kis: KisServer

    def args(self, *extra: str) -> list[str]:
        return ["--db", str(self.db), "--krx-db", str(self.krx_db), *extra]

    def n_calls(self) -> int:
        return len(self.krx.seen) + len(self.ecos.seen) + len(self.kis.seen)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    env = tmp_path / "fake.env"
    env.write_text("KRX_API_KEY=krx\nKRX_ID=id\nKRX_PW=pw\nKIS_APP_KEY=appkey\nKIS_APP_SECRET=secret\n",
                   encoding="utf-8")
    monkeypatch.setenv("QL_ENV", str(env))
    api = importlib.import_module("api")
    bk = importlib.import_module("backfill_krx")
    monkeypatch.setitem(api._K, "ECOS_API_KEY", KEY)
    monkeypatch.setattr(api, "_KIS_CACHE", str(tmp_path / "kis_token.json"))
    monkeypatch.setattr(kis_daily.time, "sleep", lambda _s: None)   # 같은 `time` 모듈 — 원천 셋의 대기가 모두 없어진다
    krx = KrxSession()
    eco = EcosServer({"722Y001/D/0101000": {DAY: "2.50"}, "200Y102/Q/10111": {"2026Q3": "0.4"}})
    kis = KisServer({s: dict.fromkeys(weekdays("20261109", DAY), "100.00") for s in ("N/SPX", "X/FX@KRW")})
    monkeypatch.setattr(bk, "SESS", krx)
    monkeypatch.setattr(ecos, "_http_get", eco)
    monkeypatch.setattr(api, "kis", kis)
    return World(tmp_path / "raw" / "macro.db", make_krx_ledger(tmp_path / "krx.db", ok=[DAY]), krx, eco, kis)


def _main(world: World, *extra: str) -> int:
    return collect.main(world.args(*extra), clock=clock())


# ── 실행 ───────────────────────────────────────────────────────────────────────

def test_run_collects_the_three_sources_into_one_file_and_ends_with_a_summary_line(
        world: World, capsys: pytest.CaptureFixture[str]) -> None:
    rc = _main(world, "--only", ONLY)

    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert rc == 0
    assert last == ("[macro] run=1 mode=live | ecos ok=2 failed=0 pending=0 skipped=0 new=2 calls=2 | "
                    "krx_drv ok=2 failed=0 pending=0 skipped=0 new=8 calls=2 | "
                    "kis_ovs ok=2 failed=0 pending=0 skipped=0 new=18 calls=4")     # 코드마다 끝 확인 콜 1회
    con = sqlite3.connect(world.db)
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"run_log", "ingest_log", "ecos_statistic_search", "krx_drv_fut_bydd_trd", "krx_drv_drvprod_dd_trd",
                "kis_ovs_daily_chartprice"} <= tables
        assert "krx_drv_opt_bydd_trd" not in tables                 # --only 밖
        run = con.execute("SELECT mode, args, summary, ended_utc IS NOT NULL FROM run_log").fetchall()
        assert run == [("live", " ".join(world.args("--only", ONLY)), last, 1)]
        # 모든 행에 받은 시각 · 실행 번호 · 백필 표시가 있다(첫 실시간 실행이라 소급분)
        for t in ("ecos_statistic_search", "krx_drv_fut_bydd_trd", "kis_ovs_daily_chartprice"):
            meta = con.execute(f"SELECT DISTINCT run_id, is_backfill, fetched_at_utc LIKE '2026-11-20T%Z' "
                               f"FROM {t}").fetchall()
            assert meta == [(1, 1, 1)], t
    finally:
        con.close()


def test_source_narrows_what_runs(world: World) -> None:
    assert _main(world, "--source", "krx", "--only", "idx/*") == 0
    assert (len(world.krx.seen), len(world.ecos.seen), len(world.kis.seen)) == (1, 0, 0)


def test_backfill_flag_marks_the_run(world: World) -> None:
    assert _main(world, "--source", "krx", "--only", "idx/*", "--backfill", "--from", DAY, "--to", DAY) == 0
    con = sqlite3.connect(world.db)
    try:
        assert con.execute("SELECT mode FROM run_log").fetchall() == [("backfill",)]
    finally:
        con.close()


def test_a_unit_that_could_not_be_received_ends_with_rc_5(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    del world.ecos.values["200Y102/Q/10111"]
    rc = _main(world, "--only", ONLY)
    assert rc == 5
    assert "ecos ok=1 failed=1" in capsys.readouterr().out.strip().splitlines()[-1]


def test_a_source_that_crashes_does_not_stop_the_others_and_ends_with_rc_1(
        world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("disk full")
    monkeypatch.setattr(ecos, "run", boom)
    rc = _main(world, "--only", ONLY)

    printed = capsys.readouterr()
    last = printed.out.strip().splitlines()[-1]
    assert rc == 1
    assert "ecos 예외 RuntimeError" in last and "krx_drv ok=2" in last and "kis_ovs ok=2" in last
    assert "RuntimeError: disk full" in printed.err                  # traceback 은 남는다


# ── --plan ─────────────────────────────────────────────────────────────────────

def test_plan_calls_nothing_and_creates_no_file(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    rc = _main(world, "--plan", "--backfill")

    lines = capsys.readouterr().out.strip().splitlines()
    assert rc == 0 and world.n_calls() == 0
    assert not world.db.exists() and not world.db.parent.exists()
    assert [ln.split()[2] for ln in lines] == ["ecos", "krx_drv", "kis_ovs"]
    assert "항목 32" in lines[0] and "콜 3 " in lines[1] and "코드 25" in lines[2]


def test_plan_leaves_out_what_an_existing_file_already_has(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    _main(world, "--source", "krx")
    n = world.n_calls()
    capsys.readouterr()
    _main(world, "--source", "krx", "--plan")
    assert "콜 0 " in capsys.readouterr().out and world.n_calls() == n


# ── 인자 ───────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("extra", [
    ("--source", "ecos,fred"),                       # 모르는 원천
    ("--source", ","),
    ("--from", "2026-11-19"),                        # 날짜 형식
    ("--from", "20261120", "--to", "20261119"),      # 뒤집힌 구간
    ("--from", "20270101"),                          # 오늘보다 뒤
    ("--only", "N/SPX,817Y002/D/01020000"),          # 오타 — 맞는 계열이 없는 무늬
    ("--source", "krx", "--only", "N/SPX"),          # 고른 원천에 없는 계열
    ("--from", "20261104"),                          # 실시간 실행인데 실시간 창(11-05~)보다 이르다 — --backfill 이 필요하다
    ("--to", "20261001"),
])
def test_bad_arguments_end_with_rc_2_before_anything_is_called(world: World, extra: tuple[str, ...]) -> None:
    with pytest.raises(SystemExit) as e:
        _main(world, *extra)
    assert e.value.code == 2
    assert world.n_calls() == 0 and not world.db.exists()


# ── 조회 구간 ───────────────────────────────────────────────────────────────────

def test_window_uses_the_kst_date_not_the_utc_date() -> None:
    late = dt.datetime(2026, 11, 19, 15, 30, tzinfo=dt.UTC)          # 11-20 00:30 KST
    assert window(late, None, None, backfill=False, backfill_from="20100104") == ("20261105", "20261120")
    assert window(late, None, None, backfill=True, backfill_from="20100104") == ("20100104", "20261120")
    assert window(late, "20261101", "20261110", backfill=True, backfill_from="20100104") == ("20261101", "20261110")
    with pytest.raises(ValueError, match="from=20261121 to=20261120"):
        window(late, "20261121", None, backfill=False, backfill_from="20100104")


def test_a_live_run_cannot_reach_back_past_the_live_window() -> None:
    """실시간 실행이 옛 구간을 받으면 소급분이 백필 표시 0(받은 시각이 공개 시각의 상한)으로 들어간다."""
    now = dt.datetime(2026, 11, 20, 0, 0, tzinfo=dt.UTC)             # 실시간 창은 11-05~11-20
    assert window(now, "20261105", "20261110", backfill=False, backfill_from="20100104") == ("20261105", "20261110")
    for frm, to in (("20261104", None), ("20260601", None), (None, "20261001"), ("20261001", "20261002")):
        with pytest.raises(ValueError, match="--backfill"):
            window(now, frm, to, backfill=False, backfill_from="20100104")
    assert window(now, "20260601", None, backfill=True, backfill_from="20100104") == ("20260601", "20261120")


def test_default_paths_follow_ql_home(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    (home / "data" / "raw").mkdir(parents=True)
    make_krx_ledger(home / "data" / "raw" / "krx.db", ok=[DAY])
    monkeypatch.setenv("QL_HOME", str(home))
    assert collect.main(["--source", "krx", "--only", "idx/*", "--backfill", "--from", DAY], clock=clock()) == 0
    con = store.open_for_plan(home / "data" / "raw" / "macro.db")
    try:
        assert con.execute("SELECT count(*) FROM krx_drv_drvprod_dd_trd").fetchone()[0] == len(idx_rows())
    finally:
        con.close()
