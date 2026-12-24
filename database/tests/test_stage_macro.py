"""stage 매크로 6표 — 별도 원장 `macro.db`(N-78)를 받은 그대로 옮긴다(N-100).

원장은 수집기 실물 함수(`macro.store`)로 만든다 — 스키마를 손으로 베끼지 않는다. 값 · 상품 이름은 지어낸 것이다
(`macro_fake` 머리말). 코스닥150 위클리 · 미국달러 옵션 이름만 실제다 — 이름 끝에 세션 표시가 없는 상품을 규칙이 이름으로 알아본다.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from collections.abc import Mapping, Sequence
from pathlib import Path

import duckdb
import macro_fake as fake
import pytest
from macro import ecos, kis_ovs, krx_drv, store
from stage import build, freshness, gates, rules, rules_macro, snapshot

FUT, OPT, IDX = "stg_macro_fut_daily", "stg_macro_opt_daily", "stg_macro_drv_index_daily"
ECOS, KIS, INGEST = "stg_macro_ecos", "stg_macro_kis_ovs", "stg_macro_ingest"
SIX = {FUT, OPT, IDX, ECOS, KIS, INGEST}
DAY = "20261119"
KTB3 = "817Y002/D/010200000"
Row = dict[str, object]


class Ledger:
    """`macro.db` 하나를 수집기 저장 함수로 채운다. `at` 은 받은 시각(UTC)이다."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.con = store.connect(path)
        self.ctx = store.start_run(self.con, backfill=False, args="test", clock=fake.clock())

    def krx(self, table: store.SnapshotTable, rows: Sequence[Row], at: str = "2026-11-20T00:10:00Z",
            day: str = DAY) -> store.SnapshotCount:
        with self.con:
            return store.store_snapshot(self.con, table, day, rows, ctx=self.ctx, fetched_at=at, backfill=False)

    def series(self, table: store.SeriesTable, series: str, rows: Sequence[Mapping[str, object]],
               at: str = "2026-11-20T00:20:00Z") -> None:
        with self.con:
            store.store_versions(self.con, table, series, rows, ctx=self.ctx, req_from="20261101",
                                 req_to="20261120", fetched_at=at, backfill=True)

    def log(self, status: str, note: str = "", req: str = DAY) -> None:
        with self.con:
            store.log(self.con, self.ctx, source="krx_drv", series="drv/fut_bydd_trd", req_from=req, req_to=req,
                      n_calls=1, n_rows=6, n_new=0, status=status, backfill=False, note=note)

    def build(self, table: str, tmp: Path) -> build.BuildResult:
        self.con.commit()
        n = len(list((tmp / "snapshots").glob("*"))) if (tmp / "snapshots").exists() else 0
        snap = snapshot.make_snapshot({"macro": self.path}, tmp / "snapshots", snapshot_id=f"snap_{n}")
        return build.build_table(rules.RULES[table], snap, tmp / "stage")


@pytest.fixture
def ledger(tmp_path: Path) -> Ledger:
    return Ledger(tmp_path / "macro.db")


def _failed(r: build.BuildResult) -> dict[str, str]:
    return {g.name: g.detail for g in r.gates if g.status is gates.GateStatus.FAIL}


def _rows(r: build.BuildResult, sql: str) -> list[tuple[object, ...]]:
    """커밋된 판의 parquet 를 뷰 `t` 로 읽는다. 격리 폴더(`_reject/`)는 섞지 않는다."""
    assert r.out_dir is not None, _failed(r)
    glob = "year=*/*.parquet" if rules.RULES[r.table].partition_class != "whole" else "*.parquet"
    con = duckdb.connect()
    con.execute(f"CREATE VIEW t AS SELECT * FROM read_parquet('{r.out_dir}/{glob}', hive_partitioning=true)")
    return con.execute(sql).fetchall()


def _weekly(row: Row) -> Row:
    return {**row, "PROD_NM": "코스닥150 위클리(목) 옵션"}


def _opt_rows() -> list[Row]:
    """뒤 네 행(이름으로 세션을 못 가린다)을 실제로 그런 상품으로 바꾼 응답."""
    rows = fake.opt_rows(DAY)
    return [*rows[:4], *(_weekly(r) for r in rows[4:])]


# ── 등록 — 아침 체인과 떨어져 있다 ─────────────────────────────────────────────
def test_macro_ledger_stays_out_of_the_research_snapshot_set() -> None:
    assert {t.name for t in rules_macro.TABLES} == SIX
    assert "macro" not in rules.LEDGER_FILES              # 있으면 macro.db 가 없는 날 연구 스냅샷이 멈춘다
    assert rules.SOLO_LEDGER_FILES["macro"] == "macro.db"


def test_macro_tables_leave_the_available_date_to_equity() -> None:
    """월 통계의 기간 끝이나 거래일을 공개일로 적으면 아직 안 나온 값을 쓰게 된다 — stage 는 비워 둔다."""
    for t in rules_macro.TABLES:
        assert t.available.kind == "none"
        assert freshness.judgement(t.name) == (None, freshness.NO_AVAILABLE_REASON)


# ── 선물 ──────────────────────────────────────────────────────────────────────
def test_futures_split_day_and_night_rows_that_share_a_contract_code(ledger: Ledger, tmp_path: Path) -> None:
    ledger.krx(krx_drv.FUT, fake.fut_rows(DAY))
    r = ledger.build(FUT, tmp_path)
    assert r.ok, _failed(r)
    assert (r.n_src, r.n_rows, r.n_dedup, r.n_reject) == (6, 6, 0, 0)
    assert _rows(r, "SELECT session, CAST(close AS DOUBLE), CAST(settle AS DOUBLE) FROM t "
                    "WHERE contract_code='T101C000' ORDER BY 1") == [("day", 100.5, 100.5), ("night", 100.1, None)]


def test_futures_keep_real_zeros_and_blank_out_values_the_exchange_did_not_give(
        ledger: Ledger, tmp_path: Path) -> None:
    """현물가 · 정산가 0 은 '안 줌'이고, 스프레드의 음수 · 0 종가와 거래량 0 은 값이다."""
    row = fake.fut_rows(DAY)[4]
    spread: Row = {**row, "ISU_CD": "S1", "TDD_CLSPRC": "-10.00", "TDD_OPNPRC": "0.00", "SPOT_PRC": "0",
                   "SETL_PRC": "0.00", "ACC_TRDVOL": "0", "ACC_OPNINT_QTY": "0"}
    idle: Row = {**row, "ISU_CD": "S2", "TDD_CLSPRC": "", "TDD_OPNPRC": "", "TDD_HGPRC": "", "TDD_LWPRC": ""}
    ledger.krx(krx_drv.FUT, [spread, idle])
    r = ledger.build(FUT, tmp_path)
    assert r.ok, _failed(r)
    assert _rows(r, "SELECT CAST(close AS DOUBLE), CAST(open AS DOUBLE), spot, settle, CAST(volume AS INT), "
                    "CAST(open_interest AS INT) FROM t WHERE contract_code='S1'") == [(-10.0, 0.0, None, None, 0, 0)]
    assert _rows(r, "SELECT close, open, high, low, miss_kind.close FROM t WHERE contract_code='S2'") == [
        (None, None, None, None, "ledger_blank")]


def _ohlc(r: build.BuildResult, where: str = "TRUE") -> list[tuple[object, ...]]:
    return _rows(r, "SELECT CAST(open AS DOUBLE), CAST(high AS DOUBLE), CAST(low AS DOUBLE), CAST(close AS DOUBLE) "
                    f"FROM t WHERE {where}")


def test_prices_land_in_their_own_columns(ledger: Ledger, tmp_path: Path) -> None:
    ledger.krx(krx_drv.FUT, fake.fut_rows(DAY))
    ledger.krx(krx_drv.IDX, fake.idx_rows(DAY))
    ledger.series(kis_ovs.TABLE, "N/FAKE", [fake.kis_row(DAY, "10.5")])
    priced = {**_opt_rows()[1], "TDD_OPNPRC": "2.10", "TDD_HGPRC": "2.40", "TDD_LWPRC": "1.90", "TDD_CLSPRC": "2.00",
              "RGHT_TP_NM": "PUT", "NXTDD_BAS_PRC": "1.75"}
    ledger.krx(krx_drv.OPT, [priced])
    assert _ohlc(ledger.build(FUT, tmp_path), "contract_code='T205C000'") == [(201.0, 203.0, 198.0, 200.0)]
    assert _ohlc(ledger.build(IDX, tmp_path), "index_class='옵션지수'") == [(51.0, 53.0, 48.0, 50.0)]
    assert _ohlc(ledger.build(KIS, tmp_path)) == [(11.5, 13.5, 8.5, 10.5)]
    opt = ledger.build(OPT, tmp_path)
    assert _ohlc(opt) == [(2.1, 2.4, 1.9, 2.0)]
    assert _rows(opt, "SELECT option_type, CAST(next_base_price AS DOUBLE), CAST(implied_vol AS DOUBLE) FROM t") == [
        ("PUT", 1.75, 47.06)]


def test_a_close_of_zero_is_a_value(ledger: Ledger, tmp_path: Path) -> None:
    """스프레드 종목의 종가 0 은 두 만기 값이 같다는 뜻이다 — 빈 값으로 바꾸면 그 행이 사라진 것처럼 읽힌다."""
    ledger.krx(krx_drv.FUT, [{**fake.fut_rows(DAY)[4], "TDD_CLSPRC": "0.00"}])
    ledger.krx(krx_drv.IDX, [{**fake.idx_rows(DAY)[0], "CLSPRC_IDX": "0.00"}])
    for table in (FUT, IDX):
        assert _rows(ledger.build(table, tmp_path), "SELECT CAST(close AS DOUBLE) FROM t") == [(0.0,)]


def test_futures_stop_on_a_market_name_that_is_neither_day_nor_night(ledger: Ledger, tmp_path: Path) -> None:
    rows = fake.fut_rows(DAY)
    ledger.krx(krx_drv.FUT, [*rows[:5], {**rows[5], "MKT_NM": "새벽"}])
    assert "session_unknown_violations" in _failed(ledger.build(FUT, tmp_path))["G3"]


def test_futures_stop_when_one_session_has_the_same_contract_twice(ledger: Ledger, tmp_path: Path) -> None:
    """똑같은 행이 두 번 온 응답 — 한 행으로 접으면 원장과 행 수가 조용히 달라진다."""
    rows = fake.fut_rows(DAY)
    ledger.krx(krx_drv.FUT, [*rows, rows[1]])
    assert "key_uniqueness_violations" in _failed(ledger.build(FUT, tmp_path))["G3"]


# ── 옵션 ──────────────────────────────────────────────────────────────────────
def test_options_take_the_session_from_the_name_and_never_guess(ledger: Ledger, tmp_path: Path) -> None:
    ledger.krx(krx_drv.OPT, _opt_rows())
    r = ledger.build(OPT, tmp_path)
    assert r.ok, _failed(r)
    assert (r.n_src, r.n_rows) == (8, 8)
    assert _rows(r, "SELECT session, count(*) FROM t GROUP BY 1 ORDER BY 1") == [
        ("day", 2), ("night", 2), ("unknown", 4)]
    # 야간은 내재변동성을 0 으로 준다 — 0 이 아니라 '안 줌'이다
    assert _rows(r, "SELECT session, CAST(implied_vol AS DOUBLE), miss_kind.implied_vol FROM t "
                    "WHERE contract_code='U056C650' ORDER BY 1") == [
        ("day", 47.06, None), ("night", None, "ledger_zero")]


@pytest.mark.parametrize("product", ["가짜지수 옵션", "가짜지수 위클리(목) 옵션"])     # 위클리라고 다 봐주지 않는다
def test_options_stop_when_a_name_loses_its_session_mark(ledger: Ledger, tmp_path: Path, product: str) -> None:
    rows = _opt_rows()
    ledger.krx(krx_drv.OPT, [{**rows[0], "PROD_NM": product, "ISU_NM": "가짜지수 C 202612   650.0"}, *rows[1:]])
    assert "session_unknown_violations" in _failed(ledger.build(OPT, tmp_path))["G3"]


def _dollar(row: Row, day: str) -> Row:
    return {**row, "BAS_DD": day, "PROD_NM": "미국달러 옵션", "ISU_NM": "미국달러 C 202107 1,234.5"}


def test_dollar_options_from_before_the_night_market_are_day_rows(ledger: Ledger, tmp_path: Path) -> None:
    """2021-06 까지 있던 상품이라 야간 옵션이 없던 때다 — 표시가 없어도 짐작이 아니다. 못 가린다고 하면 과거 전체가 서지 않는다."""
    ledger.krx(krx_drv.OPT, [_dollar(_opt_rows()[0], "20210618")], day="20210618")
    assert _rows(ledger.build(OPT, tmp_path), "SELECT session FROM t") == [("day",)]


def test_dollar_options_listed_again_with_a_night_market_are_not_guessed(ledger: Ledger, tmp_path: Path) -> None:
    ledger.krx(krx_drv.OPT, [_dollar(_opt_rows()[0], "20250610")], day="20250610")
    assert "session_unknown_violations" in _failed(ledger.build(OPT, tmp_path))["G3"]


def test_options_stop_when_a_marked_session_has_the_same_contract_twice(ledger: Ledger, tmp_path: Path) -> None:
    """자연키에 row_no 가 들어 키 유일성만으로는 못 잡는다 — 그대로 두면 풋콜 비율이 두 번 센다."""
    rows = _opt_rows()
    ledger.krx(krx_drv.OPT, [*rows, {**rows[1], "ACC_TRDVOL": "7"}])
    assert "session_duplicate_violations" in _failed(ledger.build(OPT, tmp_path))["G3"]


# ── 다시 받은 판 ───────────────────────────────────────────────────────────────
def test_refetched_versions_are_all_kept_even_on_the_same_day_and_when_shrunk(
        ledger: Ledger, tmp_path: Path) -> None:
    """같은 날 두 번 받은 판을 '그날의 마지막'으로 접지 않는다. 행이 준 판도 남고, 줄었다는 사실은 수집 기록에 있다."""
    rows = fake.fut_rows(DAY)
    ledger.krx(krx_drv.FUT, rows, at="2026-11-20T00:10:00Z")
    ledger.log("ok")
    assert ledger.krx(krx_drv.FUT, rows[:4], at="2026-11-20T08:20:00Z").shrunk
    ledger.log("shrunk", "rows=4 previous=6")
    fut, log = ledger.build(FUT, tmp_path), ledger.build(INGEST, tmp_path)
    assert fut.ok and log.ok, (_failed(fut), _failed(log))
    assert _rows(fut, "SELECT fetched_at_utc, count(*) FROM t GROUP BY 1 ORDER BY 1") == [
        ("2026-11-20T00:10:00Z", 6), ("2026-11-20T08:20:00Z", 4)]
    assert _rows(log, "SELECT status, note FROM t ORDER BY log_id") == [("ok", ""), ("shrunk", "rows=4 previous=6")]


# ── 파생 지수 ──────────────────────────────────────────────────────────────────
def test_index_rows_without_intraday_prices_keep_the_close(ledger: Ledger, tmp_path: Path) -> None:
    rows = fake.idx_rows(DAY)
    ledger.krx(krx_drv.IDX, [rows[0], {**rows[1], "OPNPRC_IDX": "", "HGPRC_IDX": "", "LWPRC_IDX": ""}])
    r = ledger.build(IDX, tmp_path)
    assert r.ok, _failed(r)
    assert _rows(r, "SELECT index_class, CAST(close AS DOUBLE), CAST(open AS DOUBLE), is_backfill FROM t ORDER BY 1") == [
        ("선물지수", 1500.0, None, False), ("옵션지수", 50.0, 51.0, False)]


# ── 숫자 칸의 낯선 표기 ─────────────────────────────────────────────────────────
@pytest.mark.parametrize(("raw", "gate"), [("-", "dash_violations"), ("n/a", "cast_failed rows=1")])
def test_a_number_cell_that_is_not_a_number_stops_the_table(ledger: Ledger, tmp_path: Path, raw: str,
                                                            gate: str) -> None:
    rows = fake.fut_rows(DAY)
    ledger.krx(krx_drv.FUT, [{**rows[0], "ACC_OPNINT_QTY": raw}, *rows[1:]])
    assert gate in " ".join(_failed(ledger.build(FUT, tmp_path)).values())


def test_thousands_commas_are_read_as_the_same_number(ledger: Ledger, tmp_path: Path) -> None:
    rows = fake.fut_rows(DAY)
    ledger.krx(krx_drv.FUT, [{**rows[0], "ACC_TRDVAL": "1,234,567"}, *rows[1:]])
    r = ledger.build(FUT, tmp_path)
    assert r.ok, _failed(r)
    assert _rows(r, "SELECT CAST(value_krw AS BIGINT) FROM t WHERE contract_code='T101C000' AND session='night'") == [
        (1234567,)]


# ── 한국은행 ──────────────────────────────────────────────────────────────────
def _ecos(series: str, time: str, value: str | None, unit: str | None) -> Row:
    stat, _cycle, *codes = series.split("/")
    return {**fake.ecos_row(stat, tuple(codes), time, value), "UNIT_NAME": unit}


def test_ecos_periods_end_on_the_last_day_of_the_day_month_or_quarter(ledger: Ledger, tmp_path: Path) -> None:
    for series, time, unit in ((KTB3, "20261119", "연%"), ("901Y009/M/0", "202402", "2020=100"),
                               ("200Y102/Q/10111", "2026Q3", "%")):
        ledger.series(ecos.TABLE, series, [_ecos(series, time, "1.5", unit)])
    r = ledger.build(ECOS, tmp_path)
    assert r.ok, _failed(r)
    assert _rows(r, "SELECT cycle, period, period_end, CAST(value AS DOUBLE), unit_name, is_backfill FROM t "
                    "ORDER BY cycle") == [
        ("D", "20261119", dt.date(2026, 11, 19), 1.5, "연%", True),
        ("M", "202402", dt.date(2024, 2, 29), 1.5, "2020=100", True),
        ("Q", "2026Q3", dt.date(2026, 9, 30), 1.5, "%", True)]


@pytest.mark.parametrize(("series", "unit"), [
    (KTB3, "%p"),                                  # 선언과 다르다
    (KTB3, None),                                  # 단위 칸이 비었다
    ("999Y999/D/1", "연%"),                         # 선언이 없다 — 아는 단위여도 통과시키지 않는다
    ("999Y999/D/1", None),
    ("511Y002/M/FME/99988", "2020=100"),            # 단위 칸이 원래 빈 계열에 단위가 왔다
])
def test_ecos_stops_on_a_unit_that_is_not_the_declared_one(ledger: Ledger, tmp_path: Path, series: str,
                                                           unit: str | None) -> None:
    ledger.series(ecos.TABLE, series, [_ecos(series, "20261119", "3.1", unit)])
    assert "unit_violations" in _failed(ledger.build(ECOS, tmp_path))["G3"]


def test_ecos_takes_the_one_series_whose_unit_cell_is_blank(ledger: Ledger, tmp_path: Path) -> None:
    """소비자심리지수는 원천이 단위 칸을 비워 준다 — 빈 단위도 선언한 것이다."""
    ledger.series(ecos.TABLE, "511Y002/M/FME/99988", [_ecos("511Y002/M/FME/99988", "202611", "99.0", None)])
    assert _rows(ledger.build(ECOS, tmp_path), "SELECT unit_name FROM t") == [(None,)]


def test_ecos_stops_on_a_period_it_cannot_read(ledger: Ledger, tmp_path: Path) -> None:
    ledger.series(ecos.TABLE, KTB3, [_ecos(KTB3, "202611", "3.1", "연%")])
    assert "period_end_violations" in _failed(ledger.build(ECOS, tmp_path))["G3"]


def test_ecos_keeps_the_value_before_and_after_a_revision(ledger: Ledger, tmp_path: Path) -> None:
    for at, value in (("2026-11-20T00:20:00Z", "3.1"), ("2026-11-20T08:20:00Z", "3.2")):
        ledger.series(ecos.TABLE, KTB3, [_ecos(KTB3, "20261119", value, "연%")], at=at)
    r = ledger.build(ECOS, tmp_path)
    assert r.ok, _failed(r)
    assert _rows(r, "SELECT CAST(value AS DOUBLE) FROM t ORDER BY fetched_at_utc") == [(3.1,), (3.2,)]


def test_every_series_the_collector_fetches_has_a_declared_unit() -> None:
    """빠진 항목이 하나라도 있으면 서버에서 한국은행 표 전체가 서지 않는다."""
    assert set(rules_macro.ECOS_UNITS) == {i.series for i in ecos.ITEMS}


# ── 해외 ──────────────────────────────────────────────────────────────────────
def test_overseas_rows_keep_saturday_dates_and_read_a_blank_volume_as_missing(
        ledger: Ledger, tmp_path: Path) -> None:
    ledger.series(kis_ovs.TABLE, "X/FX@KRW", [fake.kis_row("20261114", "1234.5")])       # 토요일
    ledger.series(kis_ovs.TABLE, "I/Y0202", [{**fake.kis_row("20261113", "4.1234"), "acml_vol": ""}])
    r = ledger.build(KIS, tmp_path)
    assert r.ok, _failed(r)
    assert _rows(r, "SELECT series, date, CAST(close AS DOUBLE), CAST(volume AS INT) FROM t ORDER BY 1") == [
        ("I/Y0202", dt.date(2026, 11, 13), 4.1234, None), ("X/FX@KRW", dt.date(2026, 11, 14), 1234.5, 0)]


# ── 되풀이 ────────────────────────────────────────────────────────────────────
def test_the_same_ledger_builds_the_same_content_twice(ledger: Ledger, tmp_path: Path) -> None:
    ledger.krx(krx_drv.OPT, _opt_rows())
    a, b = ledger.build(OPT, tmp_path), ledger.build(OPT, tmp_path)
    assert a.ok and b.ok and a.build_id != b.build_id
    assert a.content_hash == b.content_hash


def test_a_ledger_without_the_source_table_fails_loudly(tmp_path: Path) -> None:
    sqlite3.connect(tmp_path / "macro.db").close()
    snap = snapshot.make_snapshot({"macro": tmp_path / "macro.db"}, tmp_path / "snapshots", snapshot_id="s")
    with pytest.raises(ValueError, match="ecos_statistic_search"):
        build.build_table(rules.RULES[ECOS], snap, tmp_path / "stage")
