"""daily.kw_daily — 키움 일일 증분(fetch/merge)과 두 게이트. 플랜 P1 Task 1.3.

콜은 전부 `api.kiwoom` 스텁으로 대체하고 원장은 tmp_path 소형 sqlite 로 만든다(서버 접근 없음).
날짜는 20260908(화) 기준 — 직전 거래일 20260907(월). 판정 달력은 주말만 휴장인 2026 연도 파일을
임시 루트에 둔다(달력이 없으면 main 이 멈춘다 — K1-9 ⑦, 예전 '주말만 거름' 폴백 폐지).
"""
import datetime as dt
import json
import sqlite3
import sys
import types
from pathlib import Path

import pytest
from daily import kw_daily

D = "20260908"
D_PREV = "20260907"
D_NEXT = "20260909"          # 당일 개장 전 행(dt > D) — 머지에서 버려져야 한다
D_OLD = "20260904"
TICKERS = ("005930", "000660")
CLOSE = {"005930": "-70000", "000660": "+250000"}     # 키움 가격의 +/- 는 방향 표시자
VOL = {"005930": "1000", "000660": "2000"}
KRX_CLOSE = {"005930": "70000", "000660": "250000"}
ROWS_KEY = {"ka10008": "stk_frgnr", "ka10014": "shrts_trnsn",
            "ka20068": "slb_rmnd", "ka10060": "invsr_trde"}

CLEAN_POSS = {D_NEXT: {"005930": "40", "000660": "50"},
              D: {"005930": "30", "000660": "31"},
              D_PREV: {"005930": "20", "000660": "21"},
              D_OLD: {"005930": "10", "000660": "11"}}
# 오염: dt=D 가 dt=D-1 의 복사본(실측 2026-08-24 오염일 99.0%)
STALE_POSS = {D_NEXT: {"005930": "40", "000660": "50"},
              D: {"005930": "20", "000660": "21"},
              D_PREV: {"005930": "20", "000660": "21"},
              D_OLD: {"005930": "10", "000660": "11"}}


# ── 픽스처 ────────────────────────────────────────────────────────────────────
def _kiwoom_db(tmp_path, ledger_rows=()):
    """ka10099 마스터 + ka10008 원장(일부 컬럼만 — 머지가 나머지를 ALTER 로 붙인다)."""
    path = tmp_path / "data" / "raw" / "kiwoom.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE ka10099_stock_master (snap_date TEXT, code TEXT, upSizeName TEXT, "
                "marketName TEXT DEFAULT '거래소')")
    con.executemany("INSERT INTO ka10099_stock_master (snap_date, code, upSizeName) VALUES (?,?,?)",
                    [(D, t, "대형주") for t in TICKERS])
    con.execute('CREATE TABLE ka10008_foreign_holdings ('
                '"ticker" TEXT NOT NULL, "dt" TEXT, "close_pric" TEXT, "trde_qty" TEXT,'
                '"poss_stkcnt" TEXT, "src_api" TEXT, "collected_at" TEXT,'
                'PRIMARY KEY ("ticker", "dt"))')
    con.executemany('INSERT INTO ka10008_foreign_holdings VALUES (?,?,?,?,?,?,?)', ledger_rows)
    con.commit()
    con.close()
    return path


def _krx_db(tmp_path, date=D, close=None, volume=None):
    path = tmp_path / "data" / "raw" / "krx.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    for tbl in ("krx_stk_bydd_trd", "krx_ksq_bydd_trd"):
        con.execute(f"CREATE TABLE {tbl} (bas_dd_req TEXT, ISU_CD TEXT, TDD_CLSPRC TEXT, "
                    "ACC_TRDVOL TEXT)")
    prices = dict(KRX_CLOSE if close is None else close)
    vols = dict(VOL if volume is None else volume)
    con.executemany("INSERT INTO krx_stk_bydd_trd VALUES (?,?,?,?)",
                    [(date, t, prices[t], vols[t]) for t in TICKERS])
    con.commit()
    con.close()
    return path


def _response_rows(api_id, ticker, poss):
    dates = (D_NEXT, D, D_PREV, D_OLD)
    if api_id == "ka10008":
        return [{"dt": d, "close_pric": CLOSE[ticker], "trde_qty": VOL[ticker], "chg_qty": "0",
                 "poss_stkcnt": poss[d][ticker], "wght": "50"} for d in dates]
    if api_id == "ka10014":
        return [{"dt": d, "close_pric": CLOSE[ticker], "shrts_qty": "10", "ovr_shrts_qty": str(100 + i)}
                for i, d in enumerate(dates)]
    if api_id == "ka20068":
        return [{"dt": d, "rmnd": "5"} for d in dates]
    return [{"dt": d, "ind_invsr": "1", "frgnr_invsr": "2"} for d in dates]   # ka10060: 컬럼 추론


def _stub_api(monkeypatch, calls, poss=None):
    """`api.kiwoom` 캔드 응답. `_kiwoom_module()` 이 import 하는 모듈을 통째로 갈아끼운다."""
    table = CLEAN_POSS if poss is None else poss

    def kiwoom(api_id, url, body, cont=None, next_key=None):
        ticker = body["stk_cd"]
        calls.append((api_id, ticker))
        return {"return_code": 0, "return_msg": "정상적으로 처리되었습니다",
                ROWS_KEY[api_id]: _response_rows(api_id, ticker, table)}, {}

    module = types.ModuleType("api")
    module.kiwoom = kiwoom
    monkeypatch.setitem(sys.modules, "api", module)


def _write_calendar(home) -> None:
    """주말만 휴장인 2026 판정 연도 파일(`data/calendar/kis_holidays_2026.json`)."""
    d = home / "data" / "calendar"
    d.mkdir(parents=True, exist_ok=True)
    days = (dt.date(2026, 1, 1) + dt.timedelta(days=i) for i in range(365))
    (d / "kis_holidays_2026.json").write_text(
        json.dumps({"year": 2026, "holidays": [x.strftime("%Y%m%d") for x in days if x.weekday() >= 5]}),
        encoding="utf-8")


def _prepare(tmp_path, monkeypatch, calls, poss=None, ledger_rows=()):
    monkeypatch.setenv("QL_HOME", str(tmp_path))
    _write_calendar(tmp_path)
    monkeypatch.setattr(kw_daily, "RATE_PER_SEC", 10_000.0)      # 테스트에서 스로틀 대기 제거
    _stub_api(monkeypatch, calls, poss)
    return _kiwoom_db(tmp_path, ledger_rows)


def _seed_prev(poss=None):
    table = CLEAN_POSS if poss is None else poss
    return [(t, D_PREV, "1", "1", table[D_PREV][t], "ka10008", "old") for t in TICKERS]


def _ledger(tmp_path, where="1=1", args=()):
    con = sqlite3.connect(tmp_path / "data" / "raw" / "kiwoom.db")
    try:
        return con.execute("SELECT ticker, dt, poss_stkcnt FROM ka10008_foreign_holdings "
                           f"WHERE {where} ORDER BY ticker, dt", args).fetchall()
    finally:
        con.close()


def _tables(tmp_path):
    con = sqlite3.connect(tmp_path / "data" / "raw" / "kiwoom.db")
    try:
        return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        con.close()


# ── (a) fetch — 종목당 TR 당 1콜 · incoming 적재 ──────────────────────────────
def test_fetch_calls_each_tr_once_per_ticker_and_stages_incoming(tmp_path, monkeypatch):
    calls = []
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=_seed_prev())
    rc = kw_daily.main(["--fetch", "--date", D])
    assert rc == 0
    assert len(calls) == len(TICKERS) * len(kw_daily.TRS)          # 4 TR × 2종목 = 8콜
    assert sorted({c for c in calls}) == sorted(
        {(api, t) for api in kw_daily.TRS for t in TICKERS})       # 종목·TR 당 정확히 1콜
    con = sqlite3.connect(tmp_path / "data" / "raw" / "kiwoom.db")
    try:
        for api_id in kw_daily.TRS:
            n = con.execute(f'SELECT COUNT(*) FROM "_kw_incoming_{api_id}"').fetchone()[0]
            assert n == len(TICKERS) * 4, api_id                   # 응답 4행 × 2종목
        # ka10060 은 cols=None — 첫 응답에서 컬럼을 추론한다
        cols = {r[1] for r in con.execute('PRAGMA table_info("_kw_incoming_ka10060")')}
        assert {"ticker", "dt", "ind_invsr", "frgnr_invsr", "fetched_at"} <= cols
    finally:
        con.close()
    assert _ledger(tmp_path) == [(t, D_PREV, CLEAN_POSS[D_PREV][t]) for t in sorted(TICKERS)]


# ── (b) 오염 게이트 — dt=D 가 D-1 의 복사본이면 rc 2 ─────────────────────────
def test_fetch_stale_holdings_fails_gate(tmp_path, monkeypatch):
    calls = []
    _prepare(tmp_path, monkeypatch, calls, poss=STALE_POSS, ledger_rows=_seed_prev(STALE_POSS))
    rc = kw_daily.main(["--fetch", "--date", D])
    assert rc == 2
    con = sqlite3.connect(tmp_path / "data" / "raw" / "daily_run.db")
    try:
        row = con.execute("SELECT source, status, detail FROM run ORDER BY run_id DESC "
                          "LIMIT 1").fetchone()
    finally:
        con.close()
    assert row[0] == "kiwoom_fetch" and row[1] == "gate_failed"
    assert "stale=2/2" in row[2] and "basis=ledger" in row[2]
    # 게이트 실패여도 fetch 자체는 저장한다(머지만 막힌다)
    assert "_kw_incoming_ka10008" in _tables(tmp_path)


def test_stale_gate_ratio_and_threshold():
    now = {f"{i:06d}": "100" for i in range(10)}
    prev = dict(now)
    prev["000009"] = "999"                                   # 1종목만 변했다 → 90% stale
    gate = kw_daily.StaleGate(n_compared=10, n_stale=9, basis="ledger")
    assert gate.pct == 90.0 and not gate.passed
    assert kw_daily.StaleGate(10, 3, "ledger").passed        # 30% 는 경계 안쪽(실측 정상일 9.7%)
    assert kw_daily.StaleGate(0, 0, "none").pct is None      # 비교 대상이 없으면 판정 불가


# ── (c) merge — KRX 전건 일치면 dt <= D 만 머지, dt > D 는 버린다 ─────────────
def test_merge_writes_only_dates_up_to_d_and_keeps_existing_rows(tmp_path, monkeypatch):
    calls = []
    # 원장 D-1 에 이미 있는 행("999")은 incoming 이 달라도 덮어쓰지 않는다 — 원장은 "처음 본 값"을 지키고
    # 정정 여부는 changed 건수로만 드러낸다(사용자 결정 09-10: 키움은 과거를 고치지 않는다고 가정,
    # 검수 B F-5: 매일 155만 행 재기록 + collected_at 소실). 새 (ticker, dt) 만 들어온다.
    stale_ledger = [(t, D_PREV, "1", "1", "999", "ka10008", "old") for t in TICKERS]
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=stale_ledger)
    _krx_db(tmp_path)
    assert kw_daily.main(["--fetch", "--date", D]) == 0
    assert kw_daily.main(["--merge", "--date", D]) == 0

    rows = _ledger(tmp_path)
    assert [r[1] for r in rows] == [D_OLD, D_PREV, D] * 2          # dt > D 는 들어오지 않았다
    assert D_NEXT not in {r[1] for r in rows}
    by_key = {(t, d): p for t, d, p in rows}
    assert by_key[("005930", D_PREV)] == "999"                     # 기존 행 보존
    assert by_key[("005930", D)] == CLEAN_POSS[D]["005930"]        # 새 날짜는 들어왔다
    con = sqlite3.connect(tmp_path / "data" / "raw" / "kiwoom.db")
    try:
        kept = con.execute('SELECT collected_at FROM ka10008_foreign_holdings WHERE ticker=? AND dt=?',
                           ("005930", D_PREV)).fetchone()
        assert kept[0] == "old"                                      # 최초 관측 시각 유지
        for api_id, spec in kw_daily.TRS.items():
            n = con.execute(f'SELECT COUNT(*) FROM "{spec.table}" WHERE dt > ?', (D,)).fetchone()
            assert n[0] == 0, api_id
            n = con.execute(f'SELECT COUNT(*) FROM "{spec.table}"').fetchone()
            assert n[0] == len(TICKERS) * 3, api_id                # D_OLD·D_PREV·D
    finally:
        con.close()
    run = sqlite3.connect(tmp_path / "data" / "raw" / "daily_run.db")
    try:
        row = run.execute("SELECT source, status, n_rows, detail FROM run WHERE source=? "
                          "ORDER BY run_id DESC LIMIT 1", ("kiwoom_merge",)).fetchone()
    finally:
        run.close()
    assert row[1] == "ok" and row[2] == len(TICKERS) * 3 * len(kw_daily.TRS)
    assert "matched=2 same_close=2 same_vol=2" in row[3]
    # ka10008: 기존 D-1 행 2건이 값이 달라 changed=2, 나머지 4건(D_OLD·D) 신규. 다른 TR 은 전부 신규
    assert "changed=2" in row[3] and f"new={len(TICKERS) * 3 * len(kw_daily.TRS) - 2}" in row[3]


# ── (d) 거래량 불일치 1행이면 머지하지 않는다 (종가 불일치는 기록만 — 결정 11, 09-14 애프터마켓) ──
def test_merge_refuses_when_krx_volume_differs(tmp_path, monkeypatch):
    calls = []
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=_seed_prev())
    _krx_db(tmp_path, volume={"005930": VOL["005930"], "000660": "1"})
    assert kw_daily.main(["--fetch", "--date", D]) == 0
    before = _ledger(tmp_path)
    assert kw_daily.main(["--merge", "--date", D]) == 2
    assert _ledger(tmp_path) == before                             # 원장 무변경
    con = sqlite3.connect(tmp_path / "data" / "raw" / "daily_run.db")
    try:
        row = con.execute("SELECT status, detail FROM run WHERE source=? ORDER BY run_id DESC "
                          "LIMIT 1", ("kiwoom_merge",)).fetchone()
    finally:
        con.close()
    assert row[0] == "cross_source_failed" and "000660" in row[1]


def test_merge_proceeds_when_only_krx_close_differs(tmp_path, monkeypatch):
    # 09-14 이후 키움 종가는 장후 체결가라 KRX 종가와 다르다 — 거래량이 전건 같으면 머지한다(결정 11)
    calls = []
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=_seed_prev())
    _krx_db(tmp_path, close={"005930": "70000", "000660": "999999"})
    assert kw_daily.main(["--fetch", "--date", D]) == 0
    assert kw_daily.main(["--merge", "--date", D]) == 0
    con = sqlite3.connect(tmp_path / "data" / "raw" / "daily_run.db")
    try:
        row = con.execute("SELECT status, detail FROM run WHERE source=? ORDER BY run_id DESC "
                          "LIMIT 1", ("kiwoom_merge",)).fetchone()
    finally:
        con.close()
    assert row[0] == "ok" and "same_close=1 same_vol=2" in row[1]


# ── (e) KRX 에 D 가 아직 없으면 대기(rc 3) ───────────────────────────────────
def test_merge_waits_when_krx_has_no_rows_for_date(tmp_path, monkeypatch):
    calls = []
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=_seed_prev())
    _krx_db(tmp_path, date=D_PREV)                                 # D 는 아직 미공표
    assert kw_daily.main(["--fetch", "--date", D]) == 0
    before = _ledger(tmp_path)
    assert kw_daily.main(["--merge", "--date", D]) == 3
    assert _ledger(tmp_path) == before


# ── (f) dry-run 은 원장·incoming·runlog·유니버스 상태에 쓰지 않는다 ──────────
def test_dry_run_calls_but_writes_only_incoming_scratch(tmp_path, monkeypatch):
    """dry-run: 콜은 하고 incoming(스크래치)은 쓰되 원장·runlog·유니버스 상태는 안 쓴다 — merge dry-run 의 대조 대상."""
    calls = []
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=_seed_prev())
    before = _ledger(tmp_path)
    rc = kw_daily.main(["--fetch", "--date", D, "--dry-run", "--limit", "1"])
    assert rc == 0
    assert len(calls) == len(kw_daily.TRS)                         # --limit 1 → TR 당 1콜
    assert any(t.startswith("_kw_incoming_") for t in _tables(tmp_path))
    assert _ledger(tmp_path) == before
    assert not (tmp_path / "data" / "raw" / "daily_run.db").exists()
    assert not (tmp_path / "data" / "daily" / "universe_kw.json").exists()


def test_dry_run_merge_reports_gate_without_writing(tmp_path, monkeypatch):
    calls = []
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=_seed_prev())
    _krx_db(tmp_path)
    assert kw_daily.main(["--fetch", "--date", D]) == 0
    before = _ledger(tmp_path)
    assert kw_daily.main(["--merge", "--date", D, "--dry-run"]) == 0
    assert _ledger(tmp_path) == before
    con = sqlite3.connect(tmp_path / "data" / "raw" / "daily_run.db")
    try:
        sources = [r[0] for r in con.execute("SELECT source FROM run")]
    finally:
        con.close()
    assert sources == ["kiwoom_fetch"]                             # merge dry-run 은 기록하지 않는다


# ── --not-before: 실행 하한 미달이면 rc 3 ────────────────────────────────────
@pytest.mark.parametrize(
    ("clock_hour", "clock_minute", "not_before", "expected_rc"),
    [(0, 0, "00:00", 0), (0, 0, "23:59", 3),
     (12, 0, "00:00", 0), (23, 58, "23:59", 3),
     (23, 59, "23:59", 0), (23, 59, "00:00", 0)],
)
def test_not_before_obeys_kst_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    clock_hour: int, clock_minute: int, not_before: str, expected_rc: int,
) -> None:
    class FixedDatetime(dt.datetime):
        @classmethod
        def now(cls, tz: dt.tzinfo | None = None) -> dt.datetime:
            value = cls(2026, 9, 8, clock_hour, clock_minute, tzinfo=kw_daily.KST)
            return value.astimezone(tz) if tz else value.replace(tzinfo=None)

    # 실제 자정 직전 CI에서도 같은 KST 경계를 검증하며 공용 datetime 모듈은 바꾸지 않는다.
    monkeypatch.setattr(
        kw_daily, "dt", types.SimpleNamespace(**(vars(dt) | {"datetime": FixedDatetime})),
    )
    calls = []
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=_seed_prev())
    assert kw_daily.main(["--fetch", "--date", D, "--not-before", not_before]) == expected_rc
    assert len(calls) == (0 if expected_rc == 3 else len(TICKERS) * len(kw_daily.TRS))


# ── 콜 분류: 8005 는 조용히 건너뛰지 않고 rc 2 ───────────────────────────────
def test_token_failure_after_reissue_is_rc2(tmp_path, monkeypatch):
    calls = []
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=_seed_prev())

    def dead(api_id, url, body, cont=None, next_key=None):
        calls.append((api_id, body["stk_cd"]))
        return {"return_code": 3, "return_msg": "[8005:유효하지 않은 토큰입니다]"}, {}

    module = types.ModuleType("api")
    module.kiwoom = dead
    monkeypatch.setitem(sys.modules, "api", module)
    assert kw_daily.main(["--fetch", "--date", D]) == 2
    con = sqlite3.connect(tmp_path / "data" / "raw" / "daily_run.db")
    try:
        row = con.execute("SELECT status, detail FROM run ORDER BY run_id DESC LIMIT 1").fetchone()
    finally:
        con.close()
    assert row[0] == "token_failed" and "8005" in row[1]


def test_nodata_code_is_not_an_error(tmp_path, monkeypatch):
    calls = []
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=_seed_prev())

    def gone(api_id, url, body, cont=None, next_key=None):
        calls.append((api_id, body["stk_cd"]))
        return {"return_code": 3, "return_msg": "[1901:종목정보가 없습니다]"}, {}

    module = types.ModuleType("api")
    module.kiwoom = gone
    monkeypatch.setitem(sys.modules, "api", module)
    assert kw_daily.main(["--fetch", "--date", D]) == 0            # 폐지종목 등 — 실패가 아니다
    assert len(calls) == len(TICKERS) * len(kw_daily.TRS)          # 재시도 없이 1콜씩


# ── 순수 함수 ────────────────────────────────────────────────────────────────
def test_cross_source_requires_full_match_and_nonzero_overlap():
    krx = {"005930": kw_daily.Quote(70000, 1000), "000660": kw_daily.Quote(250000, 2000)}
    same = {"005930": kw_daily.Quote(70000, 1000), "000660": kw_daily.Quote(250000, 2000)}
    assert kw_daily.cross_source(krx, same).passed
    off = {"005930": kw_daily.Quote(70000, 1000), "000660": kw_daily.Quote(250000, 1)}
    check = kw_daily.cross_source(krx, off)
    assert not check.passed and check.n_same_close == 2 and check.n_same_vol == 1
    assert check.samples == ("000660(krx 250000/2000 vs kw 250000/1)",)   # 표본은 거래량 불일치만
    close_off = {"005930": kw_daily.Quote(70001, 1000), "000660": kw_daily.Quote(250000, 2000)}
    check = kw_daily.cross_source(krx, close_off)
    assert check.passed and check.n_same_close == 1 and check.samples == ()   # 종가만 다르면 통과(결정 11)
    assert kw_daily.cross_source(krx, {}).passed is False          # 겹치는 종목이 0이면 실패


# ── (e) --tr: 외국인 보유(ka10008)만 08:10 체인에서 따로 받는다 (프로브 실측 09-10: T-1 행이 07시 전후 정정) ──
def test_fetch_tr_filter_stages_only_selected_and_keeps_other_incoming(tmp_path, monkeypatch):
    calls = []
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=_seed_prev())
    # 06:00 체인: ka10008 을 뺀 세 TR. 오염 게이트는 ka10008 대상이라 판정하지 않는다(skipped).
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10014,ka20068,ka10060"]) == 0
    assert len(calls) == len(TICKERS) * 3 and not [c for c in calls if c[0] == "ka10008"]
    con = sqlite3.connect(tmp_path / "data" / "raw" / "kiwoom.db")
    try:
        assert not con.execute("SELECT 1 FROM sqlite_master WHERE name='_kw_incoming_ka10008'").fetchone()
        for api_id in ("ka10014", "ka20068", "ka10060"):
            assert con.execute(f'SELECT COUNT(*) FROM "_kw_incoming_{api_id}"').fetchone()[0] == len(TICKERS) * 4
    finally:
        con.close()
    run = sqlite3.connect(tmp_path / "data" / "raw" / "daily_run.db")
    detail = run.execute("SELECT detail FROM run WHERE source='kiwoom_fetch' ORDER BY run_id DESC LIMIT 1").fetchone()[0]
    run.close()
    assert "trs=ka10014,ka20068,ka10060" in detail and "basis=skipped" in detail
    # 08:10 체인: ka10008 만. 앞서 세운 세 incoming 은 비우지 않는다.
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10008"]) == 0
    assert len(calls) == len(TICKERS) * 4
    con = sqlite3.connect(tmp_path / "data" / "raw" / "kiwoom.db")
    try:
        for api_id in kw_daily.TRS:
            assert con.execute(f'SELECT COUNT(*) FROM "_kw_incoming_{api_id}"').fetchone()[0] == len(TICKERS) * 4, api_id
    finally:
        con.close()
    # 머지는 네 incoming 을 모두 본 테이블로 옮긴다
    _krx_db(tmp_path)
    assert kw_daily.main(["--merge", "--date", D]) == 0
    con = sqlite3.connect(tmp_path / "data" / "raw" / "kiwoom.db")
    try:
        for api_id, spec in kw_daily.TRS.items():
            assert con.execute(f'SELECT COUNT(*) FROM "{spec.table}"').fetchone()[0] == len(TICKERS) * 3, api_id
    finally:
        con.close()


def test_merge_ignores_window_relative_columns_when_counting_changes(tmp_path, monkeypatch):
    # ka10014.ovr_shrts_qty 는 요청 창 안의 누적값이라 같은 dt 라도 매일 달라진다(09-11 실측 changed=685,979).
    # 원천 정정이 아니므로 changed 에 세지 않는다. 다른 컬럼이 다르면 여전히 센다.
    calls = []
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=_seed_prev())
    con = sqlite3.connect(tmp_path / "data" / "raw" / "kiwoom.db")
    con.execute('CREATE TABLE ka10014_short_selling ("ticker" TEXT NOT NULL, "dt" TEXT, "close_pric" TEXT, '
                '"shrts_qty" TEXT, "ovr_shrts_qty" TEXT, "src_api" TEXT, "collected_at" TEXT, PRIMARY KEY ("ticker", "dt"))')
    con.executemany("INSERT INTO ka10014_short_selling VALUES (?,?,?,?,?,?,?)",
                    [(t, D_PREV, CLOSE[t], "10", "999", "ka10014", "old") for t in TICKERS])   # ovr 만 다르다
    con.commit(); con.close()
    _krx_db(tmp_path)
    assert kw_daily.main(["--fetch", "--date", D]) == 0
    assert kw_daily.main(["--merge", "--date", D]) == 0
    run = sqlite3.connect(tmp_path / "data" / "raw" / "daily_run.db")
    detail = run.execute("SELECT detail FROM run WHERE source='kiwoom_merge' ORDER BY run_id DESC LIMIT 1").fetchone()[0]
    run.close()
    assert "('ka10014', 6, 4, 0)" in detail                       # dt<=D 6행 중 기존 2행: ovr 차이는 무시 → changed 0
    assert "('ka10008', 6, 4, 2)" in detail                       # ka10008 은 poss 가 달라 여전히 2


def test_fetch_tr_rejects_unknown_id():
    import pytest
    with pytest.raises(SystemExit):
        kw_daily.main(["--fetch", "--date", D, "--tr", "ka99999"])


# ── (g) --commit: 저녁 슬롯(18:05)은 KRX 대조 없이 원장 직행 (결정 V2-1) ──────────
def _run_detail(tmp_path, source):
    con = sqlite3.connect(tmp_path / "data" / "raw" / "daily_run.db")
    try:
        return con.execute("SELECT detail FROM run WHERE source=? ORDER BY run_id DESC LIMIT 1",
                           (source,)).fetchone()[0]
    finally:
        con.close()


def _count(tmp_path, table, where="1=1", args=()):
    con = sqlite3.connect(tmp_path / "data" / "raw" / "kiwoom.db")
    try:
        return con.execute(f'SELECT COUNT(*) FROM "{table}" WHERE {where}', args).fetchone()[0]
    finally:
        con.close()


def test_fetch_commit_writes_ledger_directly_and_clears_incoming(tmp_path, monkeypatch, capsys):
    calls = []
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=_seed_prev())
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060,ka10014", "--commit"]) == 0
    for api_id in ("ka10060", "ka10014"):
        table = kw_daily.TRS[api_id].table
        assert _count(tmp_path, table) == len(TICKERS) * 3, api_id        # D_OLD·D_PREV·D
        assert _count(tmp_path, table, "dt > ?", (D,)) == 0, api_id       # 당일 개장 전 행은 버린다
        assert _count(tmp_path, f"_kw_incoming_{api_id}") == 0, api_id    # 08:10 이 다시 보지 않게 비운다
    detail = _run_detail(tmp_path, "kiwoom_fetch")
    assert "commit=1" in detail and "new=12" in detail and "changed=0" in detail
    assert "('ka10060', 6, 6, 0)" in detail and "('ka10014', 6, 6, 0)" in detail
    assert "[kw_daily] commit" in capsys.readouterr().out


def test_merge_after_evening_commit_leaves_committed_trs_empty(tmp_path, monkeypatch):
    calls = []
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=_seed_prev())
    _krx_db(tmp_path)
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060,ka10014", "--commit"]) == 0
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10008,ka20068"]) == 0
    assert kw_daily.main(["--merge", "--date", D]) == 0
    detail = _run_detail(tmp_path, "kiwoom_merge")
    assert "('ka10060', 0, 0, 0)" in detail and "('ka10014', 0, 0, 0)" in detail  # 저녁에 이미 갔다
    assert "('ka20068', 6, 6, 0)" in detail and "('ka10008', 6, 4, 2)" in detail  # 아침 TR 은 종전대로
    for api_id in ("ka10060", "ka10014"):
        assert _count(tmp_path, kw_daily.TRS[api_id].table) == len(TICKERS) * 3, api_id


def test_commit_dry_run_writes_nothing_to_ledger(tmp_path, monkeypatch, capsys):
    calls = []
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=_seed_prev())
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060,ka10014", "--commit",
                          "--dry-run", "--limit", "1"]) == 0
    tables = _tables(tmp_path)
    assert "ka10060_investor_flows" not in tables and "ka10014_short_selling" not in tables
    assert "_kw_incoming_ka10060" in tables                  # incoming 스크래치는 종전대로 쓴다
    assert not (tmp_path / "data" / "raw" / "daily_run.db").exists()
    assert "dry-run: commit 생략" in capsys.readouterr().out


def test_commit_skipped_when_stale_gate_fails(tmp_path, monkeypatch):
    calls = []
    _prepare(tmp_path, monkeypatch, calls, poss=STALE_POSS, ledger_rows=_seed_prev(STALE_POSS))
    before = _ledger(tmp_path)
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10008,ka10060", "--commit"]) == 2
    assert _ledger(tmp_path) == before                       # 오염 게이트가 막으면 원장 무변경
    assert "ka10060_investor_flows" not in _tables(tmp_path)
    assert "commit=1" not in _run_detail(tmp_path, "kiwoom_fetch")


def test_commit_with_merge_is_rejected():
    import pytest
    with pytest.raises(SystemExit):
        kw_daily.main(["--merge", "--date", D, "--commit"])


# ── (h) 저녁 직행 커버리지·오류 게이트 (DEFECT-A01) ──────────────────────────
def _many_db(tmp_path, n):
    """n종목 마스터만 있는 원장(저녁 직행 게이트용). 원장 본 테이블은 커밋이 만든다."""
    path = tmp_path / "data" / "raw" / "kiwoom.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE ka10099_stock_master (snap_date TEXT, code TEXT, upSizeName TEXT, "
                "marketName TEXT DEFAULT '거래소')")
    con.executemany("INSERT INTO ka10099_stock_master (snap_date, code, upSizeName) VALUES (?,?,?)",
                    [(D, f"{i:06d}", "대형주") for i in range(n)])
    con.commit()
    con.close()
    return tuple(f"{i:06d}" for i in range(n))


def _prepare_many(tmp_path, monkeypatch, n, *, nodata=(), error=()):
    """n종목 유니버스 · 지정 종목만 무응답(1901)·오류(9999) 로 돌려주는 ka10060 스텁."""
    monkeypatch.setenv("QL_HOME", str(tmp_path))
    _write_calendar(tmp_path)
    monkeypatch.setattr(kw_daily, "RATE_PER_SEC", 10_000.0)
    tickers = _many_db(tmp_path, n)
    bad_nodata, bad_error = set(nodata), set(error)

    rows = {"ka10014": ("shrts_trnsn", {"dt": D, "close_pric": "-1", "shrts_qty": "1",
                                        "ovr_shrts_qty": "1"})}

    def kiwoom(api_id, url, body, cont=None, next_key=None):
        tk = body["stk_cd"]
        if tk in bad_nodata:
            return {"return_code": 3, "return_msg": "[1901:종목정보가 없습니다]"}, {}
        if tk in bad_error:
            return {"return_code": 3, "return_msg": "[9999:서버 오류]"}, {}
        key, row = rows.get(api_id, ("invsr_trde", {"dt": D, "ind_invsr": "1", "frgnr_invsr": "2"}))
        return {"return_code": 0, "return_msg": "정상", key: [row]}, {}

    module = types.ModuleType("api")
    module.kiwoom = kiwoom
    monkeypatch.setitem(sys.modules, "api", module)
    return tickers


def test_commit_fails_when_coverage_below_threshold(tmp_path, monkeypatch):
    # 2,651종목 중 일부가 유량·HTTP 로 빠져도 status=ok 로 원장 직행하던 경로(A01).
    tickers = _prepare_many(tmp_path, monkeypatch, 100, nodata=("000001", "000002", "000003"))
    assert len(tickers) == 100
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060", "--commit"]) == 2
    detail = _run_detail(tmp_path, "kiwoom_fetch")
    assert "coverage=97/100" in detail and "commit=1" not in detail
    con = sqlite3.connect(tmp_path / "data" / "raw" / "daily_run.db")
    try:
        status = con.execute("SELECT status FROM run ORDER BY run_id DESC LIMIT 1").fetchone()[0]
    finally:
        con.close()
    assert status == "coverage_failed"
    assert "ka10060_investor_flows" not in _tables(tmp_path)      # 결손판은 원장에 넣지 않는다


def test_commit_passes_at_98_percent_coverage_and_reports_it(tmp_path, monkeypatch):
    _prepare_many(tmp_path, monkeypatch, 100, nodata=("000001",))
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060", "--commit"]) == 0
    detail = _run_detail(tmp_path, "kiwoom_fetch")
    assert "coverage=99/100" in detail and "errors=0" in detail   # 통과해도 항상 싣는다
    assert _count(tmp_path, "ka10060_investor_flows") == 99


def test_commit_fails_when_errors_exceed_budget(tmp_path, monkeypatch):
    # 300콜 → ERROR_MAX = max(5, ceil(0.005×300)) = 5. 오류 6건은 커버리지(294/300 = 0.98)를
    # 통과해도 실패다 — 오류가 쌓이는 날은 결손이 다음 TR·다음 슬롯으로 번진다.
    _prepare_many(tmp_path, monkeypatch, 300, error=tuple(f"{i:06d}" for i in range(6)))
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060", "--commit"]) == 2
    detail = _run_detail(tmp_path, "kiwoom_fetch")
    assert "coverage=294/300" in detail and "errors=6" in detail
    assert "ka10060_investor_flows" not in _tables(tmp_path)


def test_morning_fetch_path_is_untouched_by_coverage_gate(tmp_path, monkeypatch):
    # 아침 경로(--commit 없음)는 결손이 있어도 종전대로 rc 0 — 08:10 은 KRX 대조가 판정한다.
    _prepare_many(tmp_path, monkeypatch, 100, nodata=("000001", "000002", "000003"))
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060"]) == 0
    assert "coverage=97/100" in _run_detail(tmp_path, "kiwoom_fetch")


# ── (i) 정정 카운터 잡음 (DEFECT-A02) ────────────────────────────────────────
def test_merge_ignores_number_formatting_and_newly_added_columns(tmp_path, monkeypatch):
    # 9/17~9/19 머지가 사흘 연속 changed=4 를 냈는데 그 중 3건은 "+0.00" vs "0" 표기차였고,
    # 9/11 의 changed=685,981 은 ensure_table 이 그날 붙인 새 컬럼(기존 행 전부 NULL)이었다.
    calls = []
    ledger = [("005930", D_PREV, "-70000.00", "1,000", CLEAN_POSS[D_PREV]["005930"], "ka10008", "old"),
              ("000660", D_PREV, "250000", "2000", CLEAN_POSS[D_PREV]["000660"], "ka10008", "old")]
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=ledger)   # chg_qty·wght 는 머지가 새로 붙인다
    _krx_db(tmp_path)
    assert kw_daily.main(["--fetch", "--date", D]) == 0
    assert kw_daily.main(["--merge", "--date", D]) == 0
    assert "('ka10008', 6, 4, 0)" in _run_detail(tmp_path, "kiwoom_merge")


def test_merge_reports_real_corrections_with_values(tmp_path, monkeypatch, capsys):
    # 진짜 정정(000660 poss_stkcnt +11,745주 류)은 세고, 무엇이 바뀌었는지 로그에 남긴다.
    calls = []
    ledger = [(t, D_PREV, CLOSE[t], VOL[t], "999", "ka10008", "old") for t in TICKERS]
    _prepare(tmp_path, monkeypatch, calls, ledger_rows=ledger)
    _krx_db(tmp_path)
    assert kw_daily.main(["--fetch", "--date", D]) == 0
    assert kw_daily.main(["--merge", "--date", D]) == 0
    assert "('ka10008', 6, 4, 2)" in _run_detail(tmp_path, "kiwoom_merge")
    out = capsys.readouterr().out
    assert "poss_stkcnt" in out and "'999' → '20'" in out


def _ka10060_merge(ledger_has_qty: bool, ledger: list[tuple], incoming: list[tuple]) -> kw_daily.TrMerge:
    """ka10060 원장 · incoming 을 직접 세우고 `merge_tr` 를 부른다. 행 = (ticker, dt, cur_prc, acc_trde_prica, acc_trde_qty)."""
    spec = kw_daily.TRS["ka10060"]
    con = sqlite3.connect(":memory:")
    cols = ["dt", "cur_prc", "acc_trde_prica", *(["acc_trde_qty"] if ledger_has_qty else [])]
    kw_daily.ensure_table(con, spec.table, cols)
    con.executemany(f'INSERT INTO "{spec.table}" (ticker, {", ".join(cols)}, src_api, collected_at) '
                    f'VALUES ({",".join("?" * (len(cols) + 3))})',
                    [r[:len(cols) + 1] + ("ka10060", "old") for r in ledger])
    inc = kw_daily.INCOMING_PREFIX + "ka10060"
    con.execute(f'CREATE TABLE "{inc}" (ticker TEXT, dt TEXT, cur_prc TEXT, acc_trde_prica TEXT, '
                'acc_trde_qty TEXT, src_api TEXT, collected_at TEXT)')
    con.executemany(f'INSERT INTO "{inc}" VALUES (?,?,?,?,?,?,?)',
                    [r + ("ka10060", "new") for r in incoming])
    return kw_daily.merge_tr(con, spec, D, dry_run=False)


def test_merge_does_not_count_the_ka10060_field_move_as_a_correction(capsys):
    # 10-22 저녁 키움 응답 변경 — 거래량이 acc_trde_prica 에서 새 acc_trde_qty 로 옮기고 acc_trde_prica 는 거래대금(백만원).
    # 옛 행(acc_trde_qty NULL)은 첫 관측대로 남고, 다시 받은 같은 날 행의 두 열은 뜻이 달라 정정이 아니다(매일 약 25만 건이었다).
    old = [("005930", D_PREV, "-70000", "1000", None), ("000660", D_PREV, "250000", "2000", None)]
    new = [("005930", D_PREV, "-70000", "70", "1000"), ("000660", D_PREV, "250500", "500", "2000")]
    r = _ka10060_merge(True, old, new)
    assert r.n_changed == 1                                   # 000660 종가 정정만 — 다른 열은 그대로 본다
    out = capsys.readouterr().out
    assert "cur_prc" in out and "acc_trde" not in out
    # 열이 붙기 전 원장(전환 날)도 같다 — 옛 자리 열은 견주지 않는다
    assert _ka10060_merge(False, [r[:4] for r in old], new).n_changed == 1
    # 새 모양끼리는 그대로 센다 — 거래대금 · 거래량 원천 정정
    assert _ka10060_merge(True, [("005930", D_PREV, "-70000", "70", "1000")],
                          [("005930", D_PREV, "-70000", "71", "1001")]).n_changed == 1


def _ledger_history(tmp_path, table, sessions, tickers):
    """원장에 과거 세션별 행을 심는다 — 종목축이 유니버스가 아닌 TR 의 추세 기준선."""
    con = sqlite3.connect(tmp_path / "data" / "raw" / "kiwoom.db")
    con.execute(f'CREATE TABLE IF NOT EXISTS "{table}" ("ticker" TEXT NOT NULL, "dt" TEXT, '
                '"close_pric" TEXT, "shrts_qty" TEXT, "ovr_shrts_qty" TEXT, "src_api" TEXT, '
                '"collected_at" TEXT, PRIMARY KEY ("ticker", "dt"))')
    con.executemany(f'INSERT INTO "{table}" VALUES (?,?,?,?,?,?,?)',
                    [(t, d, "1", "1", "1", "ka10014", "old") for d in sessions for t in tickers])
    con.commit()
    con.close()


def test_commit_judges_short_selling_against_its_own_history(tmp_path, monkeypatch):
    # ka10014 의 종목축은 요청 유니버스가 아니다 — 09-16~09-18 서버 실측 2,129~2,273 / 2,651(80~86%).
    # 유니버스 비율 0.98 을 그대로 물리면 저녁 체인이 매일 실패한다. 자기 최근 이력과 견준다.
    tickers = _prepare_many(tmp_path, monkeypatch, 100, nodata=tuple(f"{i:06d}" for i in range(30)))
    assert len(tickers) == 100
    _ledger_history(tmp_path, "ka10014_short_selling",
                    [f"202609{d:02d}" for d in range(1, 6)], [f"{i:06d}" for i in range(80)])
    # 오늘 70종목(= 최근 평균 80 의 0.875) → 유니버스로 보면 0.70 이지만 추세로는 통과
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10014", "--commit"]) == 0
    detail = _run_detail(tmp_path, "kiwoom_fetch")
    assert "('ka10014', 70)" in detail


def test_commit_fails_when_short_selling_coverage_collapses(tmp_path, monkeypatch):
    _prepare_many(tmp_path, monkeypatch, 100, nodata=tuple(f"{i:06d}" for i in range(60)))
    _ledger_history(tmp_path, "ka10014_short_selling",
                    [f"202609{d:02d}" for d in range(1, 6)], [f"{i:06d}" for i in range(80)])
    # 오늘 40종목 = 평균 80 의 0.50 → 실패
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10014", "--commit"]) == 2
    assert "ka10014_short_selling" not in _tables(tmp_path) or _count(tmp_path, "ka10014_short_selling",
                                                                     "dt=?", (D,)) == 0


def test_commit_records_but_does_not_fail_without_history(tmp_path, monkeypatch):
    _prepare_many(tmp_path, monkeypatch, 100, nodata=tuple(f"{i:06d}" for i in range(60)))
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10014", "--commit"]) == 0
    # 기준선이 없으면 판정하지 않는다 — 왜 판정을 못 했는지는 남긴다
    assert "coverage_basis=ka10014:none" in _run_detail(tmp_path, "kiwoom_fetch")


# ── (i) 06:00 저녁 키움 보강 `--cover` (T-13 · H1-5) ─────────────────────────────
# 21:05 저녁 직행(ka10060·ka10014)이 실패하면 다음 날 08:10 필수 검사 `kiwoom.ka10060.rows` 가 FAIL 이라
# 확정판이 막힌다(R-5, 09-23 실발생 2,167/2,654). 06:00 체인이 원장에서 D 커버리지를 재고, 미달인 TR 만
# 기존 저녁 직행 경로(`--fetch --commit`)로 다시 받은 뒤 다시 잰다. 판정 술어는 저녁 직행 게이트와 같다.
COVER_TRS = "ka10060,ka10014"
_HIST = ("20260901", "20260902", "20260903", "20260904", D_PREV)   # D 앞 세션 — ka10014 추세 기준선


def _cover_setup(tmp_path, monkeypatch, n, *, d_10060, d_10014, hist_10014, source_d_n=None):
    """n종목 유니버스 원장 + 가짜 `api.kiwoom`. 돌려주는 리스트에 (api_id, ticker) 콜이 쌓인다.

    원장 ka10060 = 과거 세션 전 종목 + dt=D 앞 `d_10060` 종목. ka10014 = 과거 세션마다 앞 `hist_10014`
    종목 + dt=D 앞 `d_10014` 종목. 원천은 앞 `source_d_n` 종목에만 D 행을 준다(None = 전 종목,
    0 = 원천도 빈 상황). D-1 행은 늘 준다.
    """
    monkeypatch.setenv("QL_HOME", str(tmp_path))
    _write_calendar(tmp_path)
    monkeypatch.setattr(kw_daily, "RATE_PER_SEC", 10_000.0)
    tickers = _many_db(tmp_path, n)
    con = sqlite3.connect(tmp_path / "data" / "raw" / "kiwoom.db")
    con.execute('CREATE TABLE ka10060_investor_flows ("ticker" TEXT NOT NULL, "dt" TEXT, "ind_invsr" TEXT, '
                '"frgnr_invsr" TEXT, "src_api" TEXT, "collected_at" TEXT, PRIMARY KEY ("ticker", "dt"))')
    con.executemany("INSERT INTO ka10060_investor_flows VALUES (?,?,?,?,?,?)",
                    [(t, d, "1", "2", "ka10060", "old") for d in _HIST for t in tickers]
                    + [(t, D, "1", "2", "ka10060", "old") for t in tickers[:d_10060]])
    con.commit()
    con.close()
    _ledger_history(tmp_path, "ka10014_short_selling", _HIST, tickers[:hist_10014])
    _ledger_history(tmp_path, "ka10014_short_selling", (D,), tickers[:d_10014])
    calls: list[tuple[str, str]] = []
    with_d = set(tickers if source_d_n is None else tickers[:source_d_n])

    def kiwoom(api_id, url, body, cont=None, next_key=None):
        calls.append((api_id, body["stk_cd"]))
        dates = (D, D_PREV) if body["stk_cd"] in with_d else (D_PREV,)
        if api_id == "ka10014":
            rows = [{"dt": d, "close_pric": "1", "shrts_qty": "1", "ovr_shrts_qty": "1"} for d in dates]
            return {"return_code": 0, "return_msg": "정상", "shrts_trnsn": rows}, {}
        rows = [{"dt": d, "ind_invsr": "1", "frgnr_invsr": "2"} for d in dates]
        return {"return_code": 0, "return_msg": "정상", "invsr_trde": rows}, {}

    module = types.ModuleType("api")
    module.kiwoom = kiwoom
    monkeypatch.setitem(sys.modules, "api", module)
    return calls


def _cover_run(tmp_path):
    """가장 최근 `kiwoom_cover` 런의 (status, detail). 런 로그나 그 행이 없으면 None."""
    db = tmp_path / "data" / "raw" / "daily_run.db"
    if not db.exists():
        return None
    con = sqlite3.connect(db)
    try:
        return con.execute("SELECT status, detail FROM run WHERE source='kiwoom_cover' "
                           "ORDER BY run_id DESC LIMIT 1").fetchone()
    finally:
        con.close()


def test_cover_enough_does_nothing_and_only_reads(tmp_path, monkeypatch):
    # ka10060 99/100(≥ 0.98) · ka10014 80/평균 80 → 콜 0, 원장·유니버스 상태 무변경, 판정만 런 로그에
    calls = _cover_setup(tmp_path, monkeypatch, 100, d_10060=99, d_10014=80, hist_10014=80)
    ledger = tmp_path / "data" / "raw" / "kiwoom.db"
    before = ledger.read_bytes()
    assert kw_daily.main(["--cover", "--date", D, "--tr", COVER_TRS]) == 0
    assert calls == []
    assert ledger.read_bytes() == before
    assert not (tmp_path / "data" / "daily" / "universe_kw.json").exists()
    status, detail = _cover_run(tmp_path)
    assert status == "ok" and "보강 없음" in detail and "ka10060 99/100" in detail


def test_cover_short_backfills_only_the_short_tr_then_passes(tmp_path, monkeypatch, capsys):
    # 저녁 직행 결손(R-5) — ka10060 D 가 90/100 뿐. ka10014 는 충분하니 다시 받지 않는다.
    calls = _cover_setup(tmp_path, monkeypatch, 100, d_10060=90, d_10014=80, hist_10014=80)
    assert kw_daily.main(["--cover", "--date", D, "--tr", COVER_TRS]) == 0
    assert {a for a, _ in calls} == {"ka10060"} and len(calls) == 100
    assert _count(tmp_path, "ka10060_investor_flows", "dt=?", (D,)) == 100
    status, detail = _cover_run(tmp_path)
    assert status == "ok" and "보강 뒤 충족" in detail
    assert "전 ka10060 90/100" in detail and "후 ka10060 100/100" in detail
    assert "commit=1" in _run_detail(tmp_path, "kiwoom_fetch")        # 기존 저녁 직행 경로로 넣었다
    assert "[kw_daily] cover 판정" in capsys.readouterr().out


def test_cover_still_short_after_backfill_is_rc2(tmp_path, monkeypatch):
    # 원천도 D 를 주지 않는 날(GH1-d '원천도 빈 상황') — 다시 받아도 미달이면 rc 2(체인이 crit 으로 올린다)
    calls = _cover_setup(tmp_path, monkeypatch, 100, d_10060=0, d_10014=0, hist_10014=80,
                         source_d_n=0)
    assert kw_daily.main(["--cover", "--date", D, "--tr", COVER_TRS]) == 2
    assert {a for a, _ in calls} == {"ka10060", "ka10014"}
    assert _count(tmp_path, "ka10060_investor_flows", "dt=?", (D,)) == 0
    status, detail = _cover_run(tmp_path)
    assert status == "coverage_failed" and "보강 뒤에도 미달 ka10060,ka10014" in detail


def _table_rows(tmp_path, table):
    con = sqlite3.connect(tmp_path / "data" / "raw" / "kiwoom.db")
    try:
        return con.execute(f'SELECT * FROM "{table}" ORDER BY ticker, dt').fetchall()
    finally:
        con.close()


def test_cover_partial_source_commits_nothing_and_is_rc2(tmp_path, monkeypatch):
    # 원천이 D 행을 90/100 만 주는 날 — 다시 받아도 0.98 미만이라 결손판을 원장에 넣지 않는다(저녁 게이트와
    # 같은 규칙). 원장 본 표는 행 하나 바뀌지 않고 rc 2. (incoming 은 같은 kiwoom.db 에 있어 파일 바이트가
    # 아니라 본 표 내용으로 본다.) 원천 D 0 건만 다루면 커밋 게이트를 없애는 변이가 살아남는다.
    calls = _cover_setup(tmp_path, monkeypatch, 100, d_10060=0, d_10014=80, hist_10014=80, source_d_n=90)
    before = {t: _table_rows(tmp_path, t) for t in ("ka10060_investor_flows", "ka10014_short_selling")}
    assert kw_daily.main(["--cover", "--date", D, "--tr", COVER_TRS]) == 2
    assert {a for a, _ in calls} == {"ka10060"} and len(calls) == 100
    assert {t: _table_rows(tmp_path, t) for t in before} == before            # 원장 본 표는 그대로
    assert _count(tmp_path, "_kw_incoming_ka10060", "dt=?", (D,)) == 90       # 받긴 받았다(08:10 몫)
    status, detail = _cover_run(tmp_path)
    assert status == "coverage_failed" and "후 ka10060 0/100" in detail and "fetch rc=2" in detail
    assert "commit=1" not in _run_detail(tmp_path, "kiwoom_fetch")


def test_cover_skips_non_trading_day(tmp_path, monkeypatch, capsys):
    calls = _cover_setup(tmp_path, monkeypatch, 100, d_10060=0, d_10014=0, hist_10014=80)
    assert kw_daily.main(["--cover", "--date", "20260912", "--tr", COVER_TRS]) == 0   # 토요일
    assert calls == [] and _cover_run(tmp_path) is None
    assert "휴장" in capsys.readouterr().out


def test_cover_judges_short_selling_against_its_own_history(tmp_path, monkeypatch):
    # ka10014 의 종목축은 요청 유니버스가 아니다(서버 실측 80~86%) — 유니버스 대비 0.70 이어도
    # 자기 최근 평균 80 의 0.875 면 충분하다. 유니버스 0.98 을 물리면 매일 다시 받고 매일 crit 이다.
    calls = _cover_setup(tmp_path, monkeypatch, 100, d_10060=100, d_10014=70, hist_10014=80)
    assert kw_daily.main(["--cover", "--date", D, "--tr", COVER_TRS]) == 0
    assert calls == []
    assert "ka10014 70/80(avg20)" in _cover_run(tmp_path)[1]


def test_cover_backfills_short_selling_when_it_collapses(tmp_path, monkeypatch):
    calls = _cover_setup(tmp_path, monkeypatch, 100, d_10060=100, d_10014=40, hist_10014=80)
    assert kw_daily.main(["--cover", "--date", D, "--tr", COVER_TRS]) == 0
    assert {a for a, _ in calls} == {"ka10014"}
    assert _count(tmp_path, "ka10014_short_selling", "dt=?", (D,)) == 100


def test_cover_dry_run_measures_without_calls_or_writes(tmp_path, monkeypatch, capsys):
    calls = _cover_setup(tmp_path, monkeypatch, 100, d_10060=0, d_10014=80, hist_10014=80)
    assert kw_daily.main(["--cover", "--date", D, "--tr", COVER_TRS, "--dry-run"]) == 0
    assert calls == [] and not (tmp_path / "data" / "raw" / "daily_run.db").exists()
    out = capsys.readouterr().out
    assert "dry-run" in out and "ka10060 0/100" in out


def test_cover_requires_explicit_trs():
    # 기본(4 TR 전부)으로 재면 06:00 에 아직 머지 전인 ka10008·ka20068 까지 미달로 읽힌다
    with pytest.raises(SystemExit):
        kw_daily.main(["--cover", "--date", D])


# ── call_tr: 비JSON 응답은 재시도 뒤 ERROR 로 센다 — 예외가 실행 전체를 죽이지 않는다(09-23 21:20 실측) ──
def test_call_tr_counts_non_json_response_as_error_instead_of_raising(monkeypatch) -> None:
    import types

    monkeypatch.setattr(kw_daily, "BACKOFF_SEC", 0)
    spec = kw_daily.TRS["ka10060"]
    calls = {"n": 0}

    def flaky(api_id, url, body):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("Expecting value: line 1 column 1 (char 0)")      # requests JSONDecodeError 는 ValueError
        return {"return_code": 0, "return_msg": "", spec.rows_key: [{"dt": "20260923", "cur_prc": "1"}]}, {}

    out = kw_daily.call_tr(types.SimpleNamespace(kiwoom=flaky), spec, "005930", "20260923")
    assert out.status is kw_daily.CallStatus.OK and calls["n"] == 2                 # 1회 재시도 뒤 성공

    def always_bad(api_id, url, body):
        raise ValueError("<html>점검중</html>")

    out = kw_daily.call_tr(types.SimpleNamespace(kiwoom=always_bad), spec, "005930", "20260923")
    assert out.status is kw_daily.CallStatus.ERROR and "non-json" in out.detail and "exhausted" in out.detail

    def timeout(api_id, url, body):
        raise TimeoutError("read timed out")

    out = kw_daily.call_tr(types.SimpleNamespace(kiwoom=timeout), spec, "005930", "20260923")
    assert out.status is kw_daily.CallStatus.ERROR and "transport" in out.detail



# ── (j) 공매도 매일 받기 기록 `kw_daily_call` (N-109) ─────────────────────────────
# 저녁 직행 · 06:00 보강이 공매도(ka10014) 줄을 원장에 넣은 **다음에** 종목마다 "물어봤고 무엇이 왔다"를 한 줄 남긴다.
# 나중에 0 과 빈칸을 가르는 근거라 실패한 종목도 남긴다. 줄이 들어가지 않은 실행(관문 · 토큰 · dry-run)은 남기지 않는다.
CALL_LOG = "kw_daily_call"
CALL_TICKERS = ("000000", "000001", "000002", "000003")     # 줄 있음 · 성공 0줄 · 종목 없음 · 오류


def _prepare_call_log(home, monkeypatch, *, token_ticker=None):
    """4종목 원장 + 가짜 `api.kiwoom`. 공매도는 종목마다 다른 답, 수급(ka10060)은 모두 정상이다.

    받은 시각은 실행마다 1초씩 늘려 같은 날 두 번 받기를 가를 수 있게 한다."""
    monkeypatch.setenv("QL_HOME", str(home))
    _write_calendar(home)
    monkeypatch.setattr(kw_daily, "RATE_PER_SEC", 10_000.0)
    seconds = iter(range(60))
    monkeypatch.setattr(kw_daily, "_now_utc", lambda: f"2026-09-08T09:00:{next(seconds):02d}")
    assert _many_db(home, len(CALL_TICKERS)) == CALL_TICKERS
    calls: list[tuple[str, str]] = []

    def kiwoom(api_id, url, body, cont=None, next_key=None):
        tk = body["stk_cd"]
        calls.append((api_id, tk))
        if tk == token_ticker:
            return {"return_code": 3, "return_msg": "[8005:토큰이 유효하지 않습니다]"}, {}
        if api_id == "ka10060":
            return {"return_code": 0, "return_msg": "정상",
                    "invsr_trde": [{"dt": D, "ind_invsr": "1", "frgnr_invsr": "2"}]}, {}
        if tk == "000001":
            return {"return_code": 0, "return_msg": "정상", "shrts_trnsn": []}, {}
        if tk == "000002":
            return {"return_code": 3, "return_msg": "[1901:종목정보가 없습니다]"}, {}
        if tk == "000003":
            return {"return_code": 3, "return_msg": "[9999:서버 오류]"}, {}
        rows = [{"dt": d, "close_pric": "-1", "shrts_qty": "7", "ovr_shrts_qty": "7"} for d in (D, D_PREV, D_OLD)]
        return {"return_code": 0, "return_msg": "정상", "shrts_trnsn": rows}, {}

    module = types.ModuleType("api")
    module.kiwoom = kiwoom
    monkeypatch.setitem(sys.modules, "api", module)
    return calls


def _call_log(home):
    """기록 줄(받은 시각 빼고). 표가 없으면 빈 리스트."""
    if CALL_LOG not in _tables(home):
        return []
    con = sqlite3.connect(home / "data" / "raw" / "kiwoom.db")
    try:
        return con.execute(f'SELECT src_api, ticker, req_end, status, n_rows, cap, first_dt, last_dt, code '
                           f'FROM "{CALL_LOG}" ORDER BY collected_at, ticker').fetchall()
    finally:
        con.close()


def _ledger_snapshot(home):
    """기록 표를 뺀 원장 본 표 전부(`_kw_incoming_*` · 기록 표 제외)."""
    con = sqlite3.connect(home / "data" / "raw" / "kiwoom.db")
    try:
        names = sorted(r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
                       if not r[0].startswith("_kw_incoming_") and r[0] != CALL_LOG)
        return {n: con.execute(f'SELECT * FROM "{n}" ORDER BY 1, 2').fetchall() for n in names}
    finally:
        con.close()


EXPECTED_CALL_LOG = [
    ("ka10014", "000000", D, "ok", 3, 372, D_OLD, D, None),
    ("ka10014", "000001", D, "empty", 0, 372, None, None, None),
    ("ka10014", "000002", D, "nodata", 0, 372, None, None, "1901"),
    ("ka10014", "000003", D, "error", 0, 372, None, None, "9999"),
]


def test_evening_commit_logs_every_short_selling_call_after_the_rows(tmp_path, monkeypatch):
    calls = _prepare_call_log(tmp_path, monkeypatch)
    con = sqlite3.connect(tmp_path / "data" / "raw" / "kiwoom.db")
    con.execute("CREATE TABLE ingest_shard (src_api TEXT, ticker TEXT, status TEXT)")   # 백필 재개 상태
    con.execute("INSERT INTO ingest_shard VALUES ('ka10014', '000000', 'done')")
    con.commit()
    con.close()
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060,ka10014", "--commit"]) == 0
    assert _call_log(tmp_path) == EXPECTED_CALL_LOG            # 수급(ka10060)은 적지 않는다
    assert len(calls) == 2 * len(CALL_TICKERS)                 # 부르는 횟수는 그대로
    con = sqlite3.connect(tmp_path / "data" / "raw" / "kiwoom.db")
    try:
        logged = con.execute(f'SELECT DISTINCT collected_at FROM "{CALL_LOG}"').fetchall()
        rows = con.execute("SELECT DISTINCT collected_at FROM ka10014_short_selling").fetchall()
        shard = con.execute("SELECT * FROM ingest_shard").fetchall()
    finally:
        con.close()
    assert logged == rows and len(logged) == 1                 # 그 응답으로 넣은 공매도 줄과 같은 시각
    assert shard == [("ka10014", "000000", "done")]            # ingest_shard 는 읽지도 쓰지도 않는다


def test_second_fetch_on_the_same_day_adds_another_set_of_rows(tmp_path, monkeypatch):
    _prepare_call_log(tmp_path, monkeypatch)
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10014", "--commit"]) == 0
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10014", "--commit"]) == 0
    assert _call_log(tmp_path) == EXPECTED_CALL_LOG * 2


# ka10014 는 창(372줄)이 꽉 찬 종목의 답 끝에 합계 줄을 하나 더 준다 - `dt` 가 날짜가 아니라 'A'+종목코드다
# (12-29 서버 첫 저녁: 1,218종목의 last_dt 가 그 값, n_rows 373). 기록은 날짜 줄만 센다
def _short_window(n):
    end = dt.date(2026, 9, 8)
    return [{"dt": (end - dt.timedelta(days=i)).strftime("%Y%m%d"), "close_pric": "-1", "shrts_qty": "7"}
            for i in range(n)]


TOTAL_ROW = {"dt": "A000020", "close_pric": "0", "shrts_qty": "2604"}


def test_call_record_skips_the_window_total_row():
    rows = _short_window(372)
    out = kw_daily.CallOutcome(kw_daily.CallStatus.OK, [*rows, TOTAL_ROW], None, "")
    rec = kw_daily.call_record(kw_daily.TRS["ka10014"], "000020", D, "2026-09-08T12:05:00", out)
    assert (rec.status, rec.n_rows, rec.first_dt, rec.last_dt) == ("ok", 372, rows[-1]["dt"], D)


def test_call_record_with_only_the_total_row_is_empty():
    out = kw_daily.CallOutcome(kw_daily.CallStatus.OK, [TOTAL_ROW], None, "")
    rec = kw_daily.call_record(kw_daily.TRS["ka10014"], "000020", D, "2026-09-08T12:05:00", out)
    assert (rec.status, rec.n_rows, rec.first_dt, rec.last_dt) == ("empty", 0, None, None)


def test_no_call_log_when_the_short_selling_gate_blocks_the_rows(tmp_path, monkeypatch):
    # 먼저 적으면 관문에 걸려 줄이 안 들어간 날, 실제 공매도가 있던 종목까지 0 으로 읽힌다
    _prepare_call_log(tmp_path, monkeypatch)
    _ledger_history(tmp_path, "ka10014_short_selling", _HIST, CALL_TICKERS)   # 평균 4종목 → 오늘 1종목
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060,ka10014", "--commit"]) == 2
    assert _call_log(tmp_path) == []


def test_no_call_log_when_the_token_fails_midway(tmp_path, monkeypatch):
    _prepare_call_log(tmp_path, monkeypatch, token_ticker="000002")
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10014", "--commit"]) == 2
    assert _call_log(tmp_path) == []


def test_no_call_log_on_dry_run(tmp_path, monkeypatch):
    _prepare_call_log(tmp_path, monkeypatch)
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060,ka10014", "--commit", "--dry-run"]) == 0
    assert _call_log(tmp_path) == []


def test_call_log_write_failure_keeps_rows_and_exit_code(tmp_path, monkeypatch, capsys):
    # 같은 가짜 응답으로 한 번은 정상, 한 번은 기록 표가 망가진 원장에서 돌려 원장 본 표와 종료코드를 견준다
    good, bad = tmp_path / "good", tmp_path / "bad"
    _prepare_call_log(good, monkeypatch)
    rc_good = kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060,ka10014", "--commit"])
    _prepare_call_log(bad, monkeypatch)
    con = sqlite3.connect(bad / "data" / "raw" / "kiwoom.db")
    con.execute(f'CREATE TABLE "{CALL_LOG}" (x TEXT)')         # 열이 맞지 않아 INSERT 가 실패한다
    con.commit()
    con.close()
    capsys.readouterr()
    rc_bad = kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060,ka10014", "--commit"])
    assert rc_bad == rc_good == 0
    assert _ledger_snapshot(bad) == _ledger_snapshot(good)
    assert _count(bad, "ka10014_short_selling") == 3
    assert "commit=1" in _run_detail(bad, "kiwoom_fetch")
    assert "기록 쓰기 실패" in capsys.readouterr().err


def test_cover_refetch_logs_the_short_selling_calls(tmp_path, monkeypatch):
    calls = _cover_setup(tmp_path, monkeypatch, 100, d_10060=100, d_10014=40, hist_10014=80)
    assert kw_daily.main(["--cover", "--date", D, "--tr", COVER_TRS]) == 0
    assert len(calls) == 100
    rows = _call_log(tmp_path)
    assert sorted(r[1] for r in rows) == [f"{i:06d}" for i in range(100)]
    assert {(r[0], r[2], r[3], r[4], r[6], r[7]) for r in rows} == {("ka10014", D, "ok", 2, D_PREV, D)}


# ── (k) 건전성 검사가 실제 수집기가 남긴 실행 기록 · 기록 표를 읽는다 (N-109 계약) ──────────────────────
def _health_call_log(home, date=D):
    """`ledger_health` 의 공매도 기록 검사를 이 원장 · 실행 기록에 돌린다."""
    from daily import ledger_health as lh
    raw = home / "data" / "raw"
    kw = sqlite3.connect(f"file:{raw / 'kiwoom.db'}?mode=ro", uri=True)
    try:
        return lh.check_kiwoom_call_log(kw, str(raw / "daily_run.db"), date, True)[0]
    finally:
        kw.close()


def _seed_call_log_table(home):
    """앞 날의 기록으로 표를 미리 만든다 - 표가 없는 첫날(SKIP)과 가르기 위해서."""
    con = sqlite3.connect(home / "data" / "raw" / "kiwoom.db")
    kw_daily.write_call_log(con, [kw_daily.CallRecord("ka10014", "000000", D_PREV, "2026-09-07T09:00:00",
                                                      "ok", 1, D_PREV, D_PREV, None)])
    con.close()


def test_health_reads_the_asked_count_written_by_the_real_fetch(tmp_path, monkeypatch):
    _prepare_call_log(tmp_path, monkeypatch)
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060,ka10014", "--commit"]) == 0
    c = _health_call_log(tmp_path)
    assert c.status.value == "pass" and c.value == {"asked": [4], "logged": [4]}


def test_health_counts_a_second_fetch_with_a_bigger_universe(tmp_path, monkeypatch):
    # 저녁 직행 뒤 다음 날 아침 마스터가 한 종목 늘린 상태로 공매도를 다시 받은 날
    _prepare_call_log(tmp_path, monkeypatch)
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060,ka10014", "--commit"]) == 0
    con = sqlite3.connect(tmp_path / "data" / "raw" / "kiwoom.db")
    con.executemany("INSERT INTO ka10099_stock_master (snap_date, code, upSizeName) VALUES (?,?,'대형주')",
                    [(D_NEXT, t) for t in (*CALL_TICKERS, "000004")])
    con.commit()
    con.close()
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10014", "--commit"]) == 0
    c = _health_call_log(tmp_path)
    assert c.status.value == "pass" and c.value == {"asked": [4, 5], "logged": [4, 5]}


def test_health_warns_when_the_call_log_write_failed(tmp_path, monkeypatch):
    _prepare_call_log(tmp_path, monkeypatch)
    _seed_call_log_table(tmp_path)

    def locked(con, calls):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(kw_daily, "write_call_log", locked)
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060,ka10014", "--commit"]) == 0
    c = _health_call_log(tmp_path)
    assert c.status.value == "fail" and c.value == {"asked": [4], "logged": []}


def test_health_warns_when_evening_and_cover_both_failed_to_commit(tmp_path, monkeypatch):
    # 원천이 D 줄을 주지 않는 날 - 저녁 직행은 결손 관문에 걸리고 06:00 보강도 못 넣는다
    _cover_setup(tmp_path, monkeypatch, 100, d_10060=0, d_10014=0, hist_10014=80, source_d_n=0)
    _seed_call_log_table(tmp_path)
    assert kw_daily.main(["--fetch", "--date", D, "--tr", COVER_TRS, "--commit"]) == 2
    assert kw_daily.main(["--cover", "--date", D, "--tr", COVER_TRS]) == 2
    c = _health_call_log(tmp_path)
    assert c.status.value == "fail" and c.value == {"asked": [], "logged": []}


def test_health_passes_when_only_the_cover_committed(tmp_path, monkeypatch):
    # 저녁 직행이 결손 관문에 걸렸고 06:00 보강이 공매도를 넣었다
    _cover_setup(tmp_path, monkeypatch, 100, d_10060=100, d_10014=40, hist_10014=80, source_d_n=40)
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10014", "--commit"]) == 2

    def full(api_id, url, body, cont=None, next_key=None):       # 다음 날 아침에는 원천이 D 줄을 모두 준다
        rows = [{"dt": d, "close_pric": "1", "shrts_qty": "1", "ovr_shrts_qty": "1"} for d in (D, D_PREV)]
        return {"return_code": 0, "return_msg": "정상", "shrts_trnsn": rows}, {}

    monkeypatch.setattr(sys.modules["api"], "kiwoom", full)
    assert kw_daily.main(["--cover", "--date", D, "--tr", COVER_TRS]) == 0
    c = _health_call_log(tmp_path)
    assert c.status.value == "pass" and c.value == {"asked": [100], "logged": [100]}


def test_no_call_log_when_merging_the_rows_fails(tmp_path, monkeypatch):
    # 기록은 원장에 줄을 넣은 다음에 적는다 - 넣다가 죽으면 한 줄도 남지 않아야 그날이 0 으로 읽히지 않는다
    _prepare_call_log(tmp_path, monkeypatch)

    def broken(con, spec, date, dry_run):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(kw_daily, "merge_tr", broken)
    with pytest.raises(sqlite3.OperationalError):
        kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060,ka10014", "--commit"])
    assert _call_log(tmp_path) == []


def test_health_ignores_a_short_selling_fetch_without_commit(tmp_path, monkeypatch):
    # 저녁 직행 뒤 손으로 `--fetch --tr ka10014`(넣지 않고 받기만)를 돌린 날 - 그 런은 물어본 수에 넣지 않는다
    _prepare_call_log(tmp_path, monkeypatch)
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10060,ka10014", "--commit"]) == 0
    assert kw_daily.main(["--fetch", "--date", D, "--tr", "ka10014"]) == 0
    c = _health_call_log(tmp_path)
    assert c.status.value == "pass" and c.value == {"asked": [4], "logged": [4]}
