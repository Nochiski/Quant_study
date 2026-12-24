"""daily.kis_daily — KIS 신용잔고 일일 증분.

플랜 `docs/plans/2026-09-09-daily-incremental.md` Task 1.4 / R6.
근거 `docs/reviews/2026-09-09-daily-findings-A-krx-kiwoom-kis.md` §1-4(DEFECT-A-03) · §2-3 · §6-3.

콜은 전부 `api.kis` monkeypatch 다 — 이 파일은 네트워크를 쓰지 않는다.
"""
import datetime as dt
import importlib
import json
import os
import sqlite3
from pathlib import Path

import pytest

from daily import kis_daily, runlog
from shared_kis import kis_token

# api.py 는 import 시점에 KRX 키를 요구한다(api.py:35). 실제 자격증명 대신 가짜 .env 를 물린다.
_FAKE_ENV = ("KRX_API_KEY=krx\nKRX_ID=id\nKRX_PW=pw\n"
             "KIS_APP_KEY=appkey\nKIS_APP_SECRET=secret\n")


@pytest.fixture
def api_mod(tmp_path, monkeypatch):
    """`api` 모듈. 토큰 캐시 경로도 tmp 로 돌려 실제 캐시를 지우지 않게 한다."""
    env = tmp_path / "fake.env"
    env.write_text(_FAKE_ENV, encoding="utf-8")
    monkeypatch.setenv("QL_ENV", str(env))
    api = importlib.import_module("api")
    monkeypatch.setattr(api, "_KIS_CACHE", str(tmp_path / "kis_token.json"))
    monkeypatch.setattr(kis_daily.time, "sleep", lambda _s: None)   # 재시도 백오프 제거
    return api


def _fact(deal_date: str, rmnd: str = "1000") -> dict[str, str]:
    """신용잔고 응답 1행(실제 26컬럼 중 판정에 쓰는 것만)."""
    return {"deal_date": deal_date, "stlm_date": "20260909", "stck_prpr": "10000",
            "whol_loan_rmnd_stcn": rmnd, "whol_loan_new_stcn": "10"}


def _ok(rows: list[dict[str, str]]) -> dict[str, object]:
    return {"rt_cd": "0", "msg_cd": "MCA00000", "output": rows}


def _fake_kis(by_ticker: dict[str, list[dict[str, str]]], seen: list[dict[str, str]] | None = None):
    """`api.kis(url, tr_id, params)` 대역. 종목별로 정해진 행을 돌려준다."""
    def kis(url: str, tr_id: str, params: dict[str, str]) -> dict[str, object]:
        if seen is not None:
            seen.append(dict(params))
        return _ok(by_ticker.get(params["FID_INPUT_ISCD"], []))
    return kis


def _con(tmp_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(tmp_path / "kis.db")


def _n_rows(con: sqlite3.Connection) -> int:
    return int(con.execute("SELECT COUNT(*) FROM kis_credit_balance").fetchone()[0])


def _seed_by_backfill(con: sqlite3.Connection, ticker: str, d1: str, d2: str,
                      rows: list[dict[str, str]]) -> None:
    """기존 백필 경로(`backfill_kis` → `backfill_dart.store`)가 만든 행을 그대로 재현한다."""
    from backfill_dart import store
    from backfill_kis import _spec_shim
    store(con, _spec_shim("credit"), rows,
          {"ticker": ticker, "d1": d1, "d2": d2, "name": "credit"})


# ── 사실 중복 차단 (DEFECT-A-03) ─────────────────────────────────────────────

def test_same_fact_with_a_moved_window_is_not_inserted_twice(api_mod, tmp_path):
    """같은 (종목, deal_date) 사실을 창만 바꿔 두 번 받아도 원장은 늘지 않는다."""
    con = _con(tmp_path)
    rows = [_fact("20260904"), _fact("20260903", "900")]
    first = kis_daily.store_new_facts(con, "005930", "20260726", "20260905", rows)
    second = kis_daily.store_new_facts(con, "005930", "20260730", "20260909", rows)
    assert (first.n_new, first.n_dup_skipped) == (2, 0)
    assert (second.n_new, second.n_dup_skipped) == (0, 2)
    assert _n_rows(con) == 2


def test_row_written_by_the_backfill_path_is_recognized_as_the_same_fact(api_mod, tmp_path):
    """백필이 넣은 행(다른 req_d1/req_d2)도 같은 사실로 본다 — 컬럼·해시 규약 호환."""
    con = _con(tmp_path)
    _seed_by_backfill(con, "005930", "20100104", "20260828", [_fact("20260904")])
    out = kis_daily.store_new_facts(con, "005930", "20260730", "20260909", [_fact("20260904")])
    assert (out.n_new, out.n_dup_skipped) == (0, 1)
    assert _n_rows(con) == 1
    cols = {r[1] for r in con.execute("PRAGMA table_info(kis_credit_balance)")}
    assert {"row_hash", "req_ticker", "req_d1", "req_d2", "req_name", "dup_seq",
            "collected_at"} <= cols


def test_corrected_balance_is_kept_as_a_new_row(api_mod, tmp_path):
    """값이 달라지면(정정) 새 행으로 남긴다 — 덮어쓰지 않는다."""
    con = _con(tmp_path)
    kis_daily.store_new_facts(con, "005930", "20260726", "20260905", [_fact("20260904", "1000")])
    out = kis_daily.store_new_facts(con, "005930", "20260730", "20260909",
                                    [_fact("20260904", "1200")])
    assert (out.n_new, out.n_dup_skipped) == (1, 0)
    got = con.execute("SELECT whol_loan_rmnd_stcn FROM kis_credit_balance "
                      "WHERE req_ticker='005930' AND deal_date='20260904' ORDER BY 1").fetchall()
    assert [r[0] for r in got] == ["1000", "1200"]


def test_new_response_field_is_added_as_a_column(api_mod, tmp_path):
    """응답에 없던 필드가 나타나면 ALTER TABLE 로 붙인다(백필 store 와 같은 규약)."""
    con = _con(tmp_path)
    kis_daily.store_new_facts(con, "005930", "20260726", "20260905", [_fact("20260904")])
    kis_daily.store_new_facts(con, "005930", "20260730", "20260909",
                              [{**_fact("20260905"), "new_fld": "7"}])
    cols = {r[1] for r in con.execute("PRAGMA table_info(kis_credit_balance)")}
    assert "new_fld" in cols
    assert _n_rows(con) == 2


# ── 완료 판정 · 중복 감시 (A §6-3) ───────────────────────────────────────────

def test_gate_passes_and_run_records_the_day(api_mod, monkeypatch, tmp_path):
    tickers = ("000660", "005930", "035420", "051910")
    monkeypatch.setattr(api_mod, "kis", _fake_kis({t: [_fact("20260907")] for t in tickers}))
    con = _con(tmp_path)
    run_db = tmp_path / "daily_run.db"
    res = kis_daily.run(con, date="20260908", gate_date="20260907", d1="20260730", d2="20260909",
                        tickers=tickers, run_db=run_db)
    assert res.status is kis_daily.Status.OK
    assert res.rc == 0
    assert (res.n_calls, res.n_new_rows, res.n_tickers) == (4, 4, 4)
    assert runlog.recent(run_db, source="kis_credit")[0].status == "ok"


def test_gate_fails_with_rc2_but_keeps_what_was_collected(api_mod, monkeypatch, tmp_path):
    """행수/요청 유니버스 < 0.95 면 rc 2. 받은 행은 그대로 남긴다."""
    tickers = ("000660", "005930", "035420", "051910")
    monkeypatch.setattr(api_mod, "kis", _fake_kis({"000660": [_fact("20260907")],
                                                   "005930": [_fact("20260907")]}))
    con = _con(tmp_path)
    res = kis_daily.run(con, date="20260908", gate_date="20260907", d1="20260730", d2="20260909",
                        tickers=tickers, run_db=tmp_path / "daily_run.db")
    assert res.status is kis_daily.Status.GATE_FAILED
    assert res.rc == 2
    assert "ratio=0.5000" in res.detail
    assert _n_rows(con) == 2


def test_gate_rejects_a_ticker_with_two_rows_on_the_target_date(api_mod, tmp_path):
    """`COUNT(DISTINCT req_ticker) = COUNT(*)` 위반은 비율이 충분해도 실패다."""
    con = _con(tmp_path)
    kis_daily.store_new_facts(con, "005930", "20260726", "20260905", [_fact("20260907", "1000")])
    kis_daily.store_new_facts(con, "005930", "20260730", "20260909", [_fact("20260907", "1200")])
    kis_daily.store_new_facts(con, "000660", "20260730", "20260909", [_fact("20260907")])
    g = kis_daily.gate(con, "20260907", 2)
    assert not g.ok
    assert (g.n_rows, g.n_distinct_tickers) == (3, 2)
    assert "종목당 1행 위반" in g.detail


def test_correction_is_not_duplicate_growth(api_mod, monkeypatch, tmp_path):
    """값이 바뀐 정정은 새 행으로 남지만(사실 보존) DUP_GROWTH 가 아니다 — payload 가 다르기 때문."""
    con = _con(tmp_path)
    kis_daily.store_new_facts(con, "005930", "20260726", "20260905", [_fact("20260907", "1000")])
    monkeypatch.setattr(api_mod, "kis", _fake_kis({"005930": [_fact("20260907", "1200")]}))
    res = kis_daily.run(con, date="20260908", gate_date="20260907", d1="20260730", d2="20260909",
                        tickers=("005930",), run_db=tmp_path / "daily_run.db")
    assert res.status is not kis_daily.Status.DUP_GROWTH
    assert _n_rows(con) == 2 and kis_daily.dup_pairs(con, "20260101") == 0


def test_duplicate_growth_stops_the_run(api_mod, monkeypatch, tmp_path):
    """payload 까지 같은 행이 창만 달리해 다시 쌓이면(DEFECT-A-03 재발) rc 2.

    `store_new_facts` 가 정상이면 도달할 수 없는 경로라, 백필 경로(`backfill_dart.store`, 중복 차단 없음)로
    같은 사실을 다른 `req_d2` 로 한 번 더 넣는 회귀를 흉내 낸다.
    """
    con = _con(tmp_path)
    kis_daily.store_new_facts(con, "005930", "20260726", "20260905", [_fact("20260907", "1000")])

    def leaky_store(con_, ticker, d1, d2, rows):          # 중복 차단이 빠진 저장 경로
        _seed_by_backfill(con_, ticker, d1, d2, rows)
        return kis_daily.StoreOutcome(len(rows), 0)

    monkeypatch.setattr(kis_daily, "store_new_facts", leaky_store)
    monkeypatch.setattr(api_mod, "kis", _fake_kis({"005930": [_fact("20260907", "1000")]}))
    res = kis_daily.run(con, date="20260908", gate_date="20260907", d1="20260730", d2="20260909",
                        tickers=("005930",), run_db=tmp_path / "daily_run.db")
    assert res.status is kis_daily.Status.DUP_GROWTH
    assert res.rc == 2
    assert "dup_pairs 0->1" in res.detail


# ── 토큰 만료는 조용히 넘어가지 않는다 ───────────────────────────────────────

def test_token_expiry_fails_loudly_after_one_reissue(api_mod, monkeypatch, tmp_path):
    calls: list[dict[str, str]] = []

    def kis(url: str, tr_id: str, params: dict[str, str]) -> dict[str, object]:
        calls.append(dict(params))
        return {"rt_cd": "1", "msg_cd": "EGW00121", "msg1": "기간이 만료된 token"}

    monkeypatch.setattr(api_mod, "kis", kis)
    run_db = tmp_path / "daily_run.db"
    res = kis_daily.run(_con(tmp_path), date="20260908", gate_date="20260907", d1="20260730",
                        d2="20260909", tickers=("005930", "000660"), run_db=run_db)
    assert res.status is kis_daily.Status.TOKEN_FAILED
    assert res.rc == 2
    assert len(calls) == 2                       # 최초 콜 + 재발급 후 1회, 그리고 중단
    assert runlog.recent(run_db, source="kis_credit")[0].status == "token_failed"


# ── dry-run (CLI 전체 경로) ──────────────────────────────────────────────────

def _ql_home(tmp_path: Path, tickers: tuple[str, ...]) -> Path:
    home = tmp_path / "ql"
    (home / "data" / "raw").mkdir(parents=True)
    kw = sqlite3.connect(home / "data" / "raw" / "kiwoom.db")
    kw.execute("CREATE TABLE ka10099_stock_master (snap_date TEXT, code TEXT, upSizeName TEXT, "
               "marketName TEXT DEFAULT '거래소')")
    kw.executemany("INSERT INTO ka10099_stock_master (snap_date, code, upSizeName) VALUES ('20260909',?,'대형주')",
                   [(t,) for t in tickers])
    kw.execute("CREATE TABLE ka10008_foreign_holdings (ticker TEXT, dt TEXT)")
    kw.commit()
    kw.close()
    # 판정 달력 — 없으면 main 이 멈춘다(K1-9 ⑦, '영업일 가정' 폴백 폐지). 이 테스트들은 주말만 휴장인 2026 이면 된다.
    cal_dir = home / "data" / "calendar"
    cal_dir.mkdir(parents=True)
    weekends = [(dt.date(2026, 1, 1) + dt.timedelta(days=i)).strftime("%Y%m%d") for i in range(365)
                if (dt.date(2026, 1, 1) + dt.timedelta(days=i)).weekday() >= 5]
    (cal_dir / "kis_holidays_2026.json").write_text(
        json.dumps({"year": 2026, "holidays": weekends}), encoding="utf-8")
    return home


def test_dry_run_calls_the_api_but_writes_nothing(api_mod, monkeypatch, tmp_path):
    tickers = ("000660", "005930", "035420")
    home = _ql_home(tmp_path, tickers)
    monkeypatch.setenv("QL_HOME", str(home))
    seen: list[dict[str, str]] = []
    monkeypatch.setattr(api_mod, "kis",
                        _fake_kis({t: [_fact("20260907")] for t in tickers}, seen))

    rc = kis_daily.main(["--date", "2026-09-08", "--dry-run", "--limit", "2"])

    assert rc == 0
    assert len(seen) == 2                                     # --limit 만큼 실제 콜
    assert seen[0]["FID_INPUT_DATE_1"] == kis_daily.window(
        kis_daily.dt.datetime.now(kis_daily.KST).date())[1]   # d2 = 오늘(T) — R6
    con = sqlite3.connect(home / "data" / "raw" / "kis.db")
    assert con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND "
                       "name='kis_credit_balance'").fetchone()[0] == 0
    assert not (home / "data" / "raw" / "daily_run.db").exists()
    assert not (home / "data" / "daily" / "universe_kw.json").exists()   # 유예 상태도 무변경


def test_full_run_writes_the_ledger_and_the_universe_state(  # 판정일 D-2 = 20260904
        api_mod, monkeypatch, tmp_path):
    tickers = ("000660", "005930", "035420")
    home = _ql_home(tmp_path, tickers)
    monkeypatch.setenv("QL_HOME", str(home))
    monkeypatch.setattr(api_mod, "kis", _fake_kis({t: [_fact("20260904")] for t in tickers}))

    rc = kis_daily.main(["--date", "2026-09-08"])

    assert rc == 0
    con = sqlite3.connect(home / "data" / "raw" / "kis.db")
    assert _n_rows(con) == 3
    assert (home / "data" / "raw" / "daily_run.db").exists()
    assert (home / "data" / "daily" / "universe_kw.json").exists()


# ── 완료 게이트는 "이번 런이 넣은 행" 을 본다 (DEFECT-A06) ───────────────────

def _err(_rows: list[dict[str, str]]) -> dict[str, object]:
    return {"rt_cd": "1", "msg_cd": "OPSQ9999", "msg1": "조회 실패"}


def test_gate_counts_only_rows_inserted_by_this_run(api_mod, monkeypatch, tmp_path):
    """오늘 콜이 전멸해도 어제 넣어 둔 행으로 통과하던 경로 — 무음 정지(A06)."""
    tickers = ("000660", "005930", "035420", "051910")
    con = _con(tmp_path)
    for t in tickers:
        kis_daily.store_new_facts(con, t, "20260726", "20260905", [_fact("20260907")])
    con.execute("UPDATE kis_credit_balance SET collected_at='2026-09-07T21:00:00'")
    con.commit()
    monkeypatch.setattr(api_mod, "kis", lambda url, tr_id, params: _err([]))
    res = kis_daily.run(con, date="20260908", gate_date="20260907", d1="20260730", d2="20260909",
                        tickers=tickers, run_db=tmp_path / "daily_run.db")
    assert res.status is kis_daily.Status.GATE_FAILED and res.rc == 2
    assert "n_rows(this run)=0" in res.detail and "ledger_rows=4" in res.detail


def test_gate_passes_when_this_run_brought_the_rows(api_mod, monkeypatch, tmp_path):
    tickers = ("000660", "005930", "035420", "051910")
    con = _con(tmp_path)
    monkeypatch.setattr(api_mod, "kis", _fake_kis({t: [_fact("20260907")] for t in tickers}))
    res = kis_daily.run(con, date="20260908", gate_date="20260907", d1="20260730", d2="20260909",
                        tickers=tickers, run_db=tmp_path / "daily_run.db")
    assert res.status is kis_daily.Status.OK
    assert "n_rows(this run)=4" in res.detail


def _many(api_mod, monkeypatch, n_bad: int):
    tickers = tuple(f"{i:06d}" for i in range(100))
    bad = set(tickers[:n_bad])

    def kis(url: str, tr_id: str, params: dict[str, str]) -> dict[str, object]:
        tk = params["FID_INPUT_ISCD"]
        return _err([]) if tk in bad else _ok([_fact("20260907")])

    monkeypatch.setattr(api_mod, "kis", kis)
    return tickers


def test_failure_rate_above_two_percent_is_gate_failed_not_partial(api_mod, monkeypatch, tmp_path):
    # 97/100 행이면 비율 게이트(0.95)는 통과한다 — 그래도 3% 실패는 rc 0 으로 넘기지 않는다.
    tickers = _many(api_mod, monkeypatch, 3)
    res = kis_daily.run(_con(tmp_path), date="20260908", gate_date="20260907", d1="20260730",
                        d2="20260909", tickers=tickers, run_db=tmp_path / "daily_run.db")
    assert res.status is kis_daily.Status.GATE_FAILED and res.rc == 2
    assert "failures=3" in res.detail


def test_isolated_failures_stay_partial(api_mod, monkeypatch, tmp_path):
    tickers = _many(api_mod, monkeypatch, 1)
    res = kis_daily.run(_con(tmp_path), date="20260908", gate_date="20260907", d1="20260730",
                        d2="20260909", tickers=tickers, run_db=tmp_path / "daily_run.db")
    assert res.status is kis_daily.Status.PARTIAL and res.rc == 0


# ── KIS 일시 오류 재시도 (N-71) ───────────────────────────────────────────────
def _kis_error(code: str) -> dict[str, object]:
    return {"rt_cd": "1", "msg_cd": code, "msg1": "조회 처리 중 오류 발생하였습니다. 재 조회 수행 부탁드립니다."}


def _scripted_kis(script: dict[str, list[dict[str, object]]], calls: list[str]):
    """`api.kis` 대역. 대본에 있는 종목은 응답을 앞에서부터 하나씩 주고 마지막 응답을 되풀이한다. 그 밖은 정상 1행."""
    def kis(url: str, tr_id: str, params: dict[str, str]) -> dict[str, object]:
        tk = params["FID_INPUT_ISCD"]
        calls.append(tk)
        seq = script.get(tk)
        if seq is None:
            return _ok([_fact("20260907")])
        return seq.pop(0) if len(seq) > 1 else seq[0]
    return kis


def _run_100(tmp_path):
    tickers = tuple(f"{i:06d}" for i in range(100))
    res = kis_daily.run(_con(tmp_path), date="20260908", gate_date="20260907", d1="20260730",
                        d2="20260909", tickers=tickers, run_db=tmp_path / "daily_run.db")
    return res


# 서버에서 실제로 본 세 코드(11-24 런 장부 · 로그 전수) — 줄마다 그 사고의 재현이다:
# EGW00316 · OPSQ1002 는 하루 한 종목씩 빠졌고, OPSQ0008 은 11-19 아침 441건이 빠져 게이트가 떨어졌다.
@pytest.mark.parametrize("code", ["EGW00316", "OPSQ1002", "OPSQ0008"])
def test_transient_kis_error_is_retried_and_the_ticker_is_collected(api_mod, monkeypatch, tmp_path, code):
    calls: list[str] = []
    monkeypatch.setattr(api_mod, "kis", _scripted_kis(
        {"000007": [_kis_error(code), _ok([_fact("20260907")])]}, calls))
    res = _run_100(tmp_path)
    assert res.status is kis_daily.Status.OK
    assert "failures=0" in res.detail
    assert calls.count("000007") == 2


def test_error_that_is_not_transient_is_not_retried(api_mod, monkeypatch, tmp_path):
    # EGW00206(API 사용 권한 없음)은 다시 물어도 같은 답이다 — 재시도 대상에 섞이면 시간만 쓴다.
    calls: list[str] = []
    monkeypatch.setattr(api_mod, "kis", _scripted_kis({"000007": [_kis_error("EGW00206")]}, calls))
    res = _run_100(tmp_path)
    assert res.status is kis_daily.Status.PARTIAL
    assert calls.count("000007") == 1
    assert "first_failures=['000007:EGW00206']" in res.detail


def test_transient_error_that_persists_is_given_up_and_counted_as_a_failure(api_mod, monkeypatch, tmp_path):
    calls: list[str] = []
    monkeypatch.setattr(api_mod, "kis", _scripted_kis({"000007": [_kis_error("OPSQ0008")]}, calls))
    res = _run_100(tmp_path)
    assert res.status is kis_daily.Status.PARTIAL
    assert calls.count("000007") == 1 + len(kis_daily.TRANSIENT_WAITS)
    assert "first_failures=['000007:OPSQ0008']" in res.detail


def test_run_stops_retrying_once_the_transient_wait_budget_is_spent(api_mod, monkeypatch, tmp_path):
    # KIS 장애가 길면 재시도 대기가 쌓여 08:10 확정 빌드를 민다 — 한 실행이 쓰는 대기 시간에 상한을 둔다.
    # 상한을 '한 종목이 두 번 재시도하는 시간'으로 줄이면: 첫 실패 종목이 다 쓰고, 둘째 종목은 재시도하지 않는다.
    monkeypatch.setattr(kis_daily, "TRANSIENT_BUDGET_S", sum(kis_daily.TRANSIENT_WAITS))
    calls: list[str] = []
    monkeypatch.setattr(api_mod, "kis", _scripted_kis(
        {"000007": [_kis_error("OPSQ0008")], "000008": [_kis_error("OPSQ0008")]}, calls))
    res = _run_100(tmp_path)
    assert calls.count("000007") == 1 + len(kis_daily.TRANSIENT_WAITS)
    assert calls.count("000008") == 1
    assert "failures=2" in res.detail


# ── 완료 판정 재정의 (플랜 2026-09-30 T-K1 · DEFECT-K1·K3) ─────────────────────
_HISTORY = ("20260831", "20260901", "20260902", "20260903", "20260904")   # 판정일 직전 5세션


def _seed_history(con: sqlite3.Connection, tickers: tuple[str, ...]) -> None:
    """판정일(20260907) 직전 5세션 신용잔고 — 기대 집합의 근거가 되는 옛 수집분."""
    for t in tickers:
        kis_daily.store_new_facts(con, t, "20260726", "20260905", [_fact(d) for d in _HISTORY])
    con.execute("UPDATE kis_credit_balance SET collected_at='2026-09-05T21:00:00'")
    con.commit()


def test_rerun_of_an_already_collected_day_passes(api_mod, monkeypatch, tmp_path):
    """연휴 뒤 같은 D 재실행 — 응답은 전부 이미 원장에 있는 사실이라 새로 적재되는 행이 0 이다.
    콜이 살아서 판정일 행을 돌려줬으므로 통과여야 한다(09-25~28 거짓 실패 재현)."""
    tickers = ("000660", "005930", "035420", "051910")
    con = _con(tmp_path)
    for t in tickers:
        kis_daily.store_new_facts(con, t, "20260726", "20260905", [_fact("20260907")])
    con.execute("UPDATE kis_credit_balance SET collected_at='2026-09-07T21:00:00'")
    con.commit()
    monkeypatch.setattr(api_mod, "kis", _fake_kis({t: [_fact("20260907")] for t in tickers}))
    res = kis_daily.run(con, date="20260908", gate_date="20260907", d1="20260730", d2="20260909",
                        tickers=tickers, run_db=tmp_path / "daily_run.db")
    assert res.n_new_rows == 0 and res.n_dup_skipped == 4
    assert res.status is kis_daily.Status.OK, res.detail


def test_tickers_without_any_credit_history_do_not_count_against_the_gate(api_mod, monkeypatch,
                                                                           tmp_path):
    """신용잔고가 원래 없는 종목(신규 상장 등)은 빈 응답이다 — 분모에 넣으면 비율이 구조적으로 내려간다."""
    tickers = tuple(f"{i:06d}" for i in range(100))
    with_credit = tickers[:90]
    con = _con(tmp_path)
    _seed_history(con, with_credit)
    monkeypatch.setattr(api_mod, "kis", _fake_kis({t: [_fact("20260907")] for t in with_credit}))
    res = kis_daily.run(con, date="20260908", gate_date="20260907", d1="20260730", d2="20260909",
                        tickers=tickers, run_db=tmp_path / "daily_run.db")
    assert res.status is kis_daily.Status.OK, res.detail
    assert "expected=90" in res.detail and "hit=90" in res.detail and "ratio=1.0000" in res.detail


def test_missing_target_day_for_three_percent_of_expected_fails(api_mod, monkeypatch, tmp_path):
    """이력 있는 100종목 중 3종목이 판정일 행 없이 옛 행만 돌려준다 → 0.97 < 0.98."""
    tickers = tuple(f"{i:06d}" for i in range(100))
    con = _con(tmp_path)
    _seed_history(con, tickers)
    rows = {t: [_fact("20260907")] for t in tickers[3:]} | {t: [_fact("20260904")] for t in tickers[:3]}
    monkeypatch.setattr(api_mod, "kis", _fake_kis(rows))
    res = kis_daily.run(con, date="20260908", gate_date="20260907", d1="20260730", d2="20260909",
                        tickers=tickers, run_db=tmp_path / "daily_run.db")
    assert res.status is kis_daily.Status.GATE_FAILED and res.rc == 2
    assert "ratio=0.9700" in res.detail and "000000" in res.detail


def test_expected_set_is_tickers_seen_in_the_last_five_sessions(api_mod, tmp_path):
    con = _con(tmp_path)
    kis_daily.store_new_facts(con, "000001", "20260701", "20260905", [_fact("20260828")])  # 6세션 전
    _seed_history(con, ("000002",))
    kis_daily.store_new_facts(con, "000003", "20260701", "20260910", [_fact("20260907")])  # 판정일 당일만
    assert kis_daily.expected_tickers(con, "20260907") == {"000002"}
    assert kis_daily.expected_tickers(con, "20260907", n_sessions=6) == {"000001", "000002"}


def test_gate_on_the_ledger_uses_the_expected_set(api_mod, tmp_path):
    """사후 점검(원장 건전성) 경로 — 이번 런 응답 없이 원장의 판정일 행으로 판정한다."""
    tickers = tuple(f"{i:06d}" for i in range(100))
    con = _con(tmp_path)
    _seed_history(con, tickers)
    for t in tickers[:98]:
        kis_daily.store_new_facts(con, t, "20260730", "20260909", [_fact("20260907")])
    g = kis_daily.gate(con, "20260907", 130)
    assert g.ok and (g.n_expected, g.n_hit) == (100, 98)
    assert "ratio=0.9800" in g.detail


# ── 토큰 캐시 권한 (DEFECT-A12·D11) ─────────────────────────────────────────
def test_token_cache_is_written_owner_only(api_mod, tmp_path):
    path = tmp_path / "tok.json"
    api_mod._write_token_cache(str(path), {"token": "t", "issued_at": 0})
    assert oct(os.stat(path).st_mode & 0o777) == "0o600"
    path.chmod(0o664)                                  # 옛 판이 남긴 664 파일도 좁힌다
    api_mod._write_token_cache(str(path), {"token": "t2", "issued_at": 1})
    assert oct(os.stat(path).st_mode & 0o777) == "0o600"
    assert path.read_text(encoding="utf-8").count("t2") == 1


# ── `call` 의 판정별 결과 계약 — `call_body` 를 나눈 뒤에도 신용잔고 수집이 보는 결과가 같아야 한다(N-90) ──

_ROW = {"a": "1"}
_BODY = {"rt_cd": "0", "msg_cd": "MCA00000"}


@pytest.mark.parametrize(("script", "want"), [
    ([_BODY | {"output": [_ROW]}], ("ok", "MCA00000", (_ROW,), 1, 0.0)),
    ([_BODY | {"output": _ROW}], ("ok", "MCA00000/out_is_object", (_ROW,), 1, 0.0)),
    ([_BODY | {"output": [_ROW, "x"]}], ("ok", "MCA00000/non_dict_rows_1", (_ROW,), 1, 0.0)),
    ([_BODY | {"output": []}], ("empty", "MCA00000", (), 1, 0.0)),
    ([_BODY | {"output1": [_ROW]}], ("empty", "MCA00000", (), 1, 0.0)),
    ([_BODY | {"output": "점검"}], ("empty", "MCA00000/out_is_str", (), 1, 0.0)),
    ([_kis_error("EGW00123")], ("token", "EGW00123", (), 2, 0.0)),
    ([_kis_error("EGW00123"), _BODY | {"output": [_ROW]}], ("ok", "MCA00000", (_ROW,), 2, 0.0)),
    ([_kis_error("OPSQ2001")], ("error", "OPSQ2001", (), 1, 0.0)),
    ([_kis_error("OPSQ0008")], ("error", "OPSQ0008", (), 3, 4.0)),
    ([_kis_error("OPSQ0008"), _BODY | {"output": [_ROW]}], ("ok", "MCA00000", (_ROW,), 2, 1.0)),
    ([_kis_error("EGW00201")], ("quota", "EGW00201", (), 3, 0.0)),
    ([["목록"]], ("error", "resp_list", (), 1, 0.0)),
    ([ConnectionError("끊김")], ("retry", "exc", (), 5, 0.0)),
    ([kis_token.TokenError("발급 실패")], ("token", "TokenError", (), 5, 0.0)),
])
def test_call_result_for_every_verdict(api_mod, monkeypatch, script, want):
    """대본의 마지막 응답은 되풀이된다."""
    left = list(script)

    def kis(_url, _tr, _params):
        got = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(got, Exception):
            raise got
        return got

    monkeypatch.setattr(api_mod, "kis", kis)
    out = kis_daily.call("/u", "TR", {}, "output", "시험")
    assert (out.verdict, out.code, out.rows, out.n_calls, out.transient_wait_s) == want
