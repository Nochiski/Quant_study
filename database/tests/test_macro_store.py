"""macro.store — 매크로 원장(`macro.db`) 저장 규칙(N-78).

실물 sqlite 파일에 쓴다. 응답은 `macro_fake` 의 합성 값이다(구조만 실제와 같다).
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path

import pytest
from macro import krx_drv, store
from macro_fake import BAS_DD, fut_rows, opt_rows
from macro_fake import clock as _clock


@pytest.fixture
def con(tmp_path: Path):
    c = store.connect(tmp_path / "macro.db")
    yield c
    c.close()


def _old_key_count(tmp_path: Path, rows: list[dict[str, object]]) -> int:
    """기존 KRX 수집기의 저장 방식 그대로(`src/backfill_krx.py` 의 표 정의 · INSERT — 키 = 요청 날짜 + ISU_CD)."""
    old = sqlite3.connect(tmp_path / "old_key.db")
    try:
        cols = list(rows[0].keys())
        ddl = ", ".join(f'"{c}" TEXT' for c in cols)
        old.execute(f'CREATE TABLE t ({ddl}, bas_dd_req TEXT, collected_at TEXT, PRIMARY KEY ("bas_dd_req", "ISU_CD"))')
        old.executemany(f'INSERT OR REPLACE INTO t VALUES ({",".join("?" * (len(cols) + 2))})',
                        [[r.get(c) for c in cols] + [BAS_DD, "2026-11-20T09:00:00"] for r in rows])
        return int(old.execute("SELECT count(*) FROM t").fetchone()[0])
    finally:
        old.close()


def _ctx(con: sqlite3.Connection, *, backfill: bool = False, clock=None) -> store.RunContext:
    return store.start_run(con, backfill=backfill, args="test", clock=clock or _clock())


def _has(con: sqlite3.Connection, table: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def _n(con: sqlite3.Connection, table: str, where: str = "1=1", args: tuple[object, ...] = ()) -> int:
    """행 수 — 표가 아직 없으면 0."""
    if not _has(con, table):
        return 0
    return int(con.execute(f"SELECT count(*) FROM {table} WHERE {where}", args).fetchone()[0])


# ── DEFECT-M1: 주간 · 야간 행이 같은 종목코드를 쓴다 ─────────────────────────────

@pytest.mark.parametrize(("table", "rows", "n_old"), [
    (krx_drv.FUT, fut_rows(), 4),      # 6행 중 야간 쌍 2개의 한쪽이 덮인다
    (krx_drv.OPT, opt_rows(), 4),      # 8행이 전부 쌍이라 절반이 사라진다
])
def test_snapshot_keeps_every_response_row_where_the_old_key_drops_them(
        con: sqlite3.Connection, tmp_path: Path, table: store.SnapshotTable, rows: list[dict[str, object]],
        n_old: int) -> None:
    # 옛 방식이면 응답 행 수보다 적게 남는다 — 그런데 ingest_log 에는 응답 행 수가 적혀 숫자로는 안 보인다
    assert _old_key_count(tmp_path, rows) == n_old < len(rows)

    ctx = _ctx(con)
    stored = store.store_snapshot(con, table, BAS_DD, rows, ctx=ctx, fetched_at=ctx.now(), backfill=False)

    assert stored.n_new == len(rows)
    assert _n(con, table.name, "bas_dd_req=?", (BAS_DD,)) == len(rows)
    # 같은 종목코드의 두 행이 둘 다 남는다 — 세션을 가릴 칸이 없는 쌍도
    per_code = dict(con.execute(f"SELECT ISU_CD, count(*) FROM {table.name} GROUP BY 1").fetchall())
    expected: dict[object, int] = {}
    for r in rows:
        expected[r["ISU_CD"]] = expected.get(r["ISU_CD"], 0) + 1
    assert per_code == expected


def test_snapshot_rows_are_stored_as_received_with_fetch_metadata(con: sqlite3.Connection) -> None:
    ctx = _ctx(con)
    at = ctx.now()
    store.store_snapshot(con, krx_drv.OPT, BAS_DD, opt_rows(), ctx=ctx, fetched_at=at, backfill=True)
    got = con.execute("SELECT row_no, ISU_CD, ISU_NM, IMP_VOLT, bas_dd_req, fetched_at_utc, run_id, is_backfill "
                      "FROM krx_drv_opt_bydd_trd ORDER BY row_no").fetchall()
    assert [g[:4] for g in got] == [(i, r["ISU_CD"], r["ISU_NM"], r["IMP_VOLT"]) for i, r in enumerate(opt_rows())]
    assert {g[4:] for g in got} == {(BAS_DD, at, ctx.run_id, 1)}


# ── 내용이 같으면 새 판본을 만들지 않는다 ────────────────────────────────────────

def test_snapshot_with_the_same_content_adds_no_version_even_when_reordered(con: sqlite3.Connection) -> None:
    ctx = _ctx(con)
    store.store_snapshot(con, krx_drv.FUT, BAS_DD, fut_rows(), ctx=ctx, fetched_at=ctx.now(), backfill=False)
    again = store.store_snapshot(con, krx_drv.FUT, BAS_DD, list(reversed(fut_rows())), ctx=ctx,
                                 fetched_at=ctx.now(), backfill=False)
    assert (again.n_new, again.shrunk) == (0, False)
    assert _n(con, "krx_drv_fut_bydd_trd") == len(fut_rows())


def test_snapshot_with_changed_content_is_a_new_version_and_keeps_the_old_one(con: sqlite3.Connection) -> None:
    ctx = _ctx(con)
    first_at = ctx.now()
    store.store_snapshot(con, krx_drv.FUT, BAS_DD, fut_rows(), ctx=ctx, fetched_at=first_at, backfill=False)
    revised = fut_rows()
    revised[1]["SETL_PRC"] = "100.55"
    second_at = ctx.now()
    stored = store.store_snapshot(con, krx_drv.FUT, BAS_DD, revised, ctx=ctx, fetched_at=second_at, backfill=False)

    assert (stored.n_new, stored.shrunk) == (len(revised), False)
    by_version = dict(con.execute("SELECT fetched_at_utc, count(*) FROM krx_drv_fut_bydd_trd GROUP BY 1").fetchall())
    assert by_version == {first_at: len(revised), second_at: len(revised)}
    setl = con.execute("SELECT fetched_at_utc, SETL_PRC FROM krx_drv_fut_bydd_trd WHERE row_no=1 "
                       "ORDER BY fetched_at_utc").fetchall()
    assert setl == [(first_at, "100.50"), (second_at, "100.55")]


def test_snapshot_with_fewer_rows_than_the_latest_version_is_stored_and_flagged(con: sqlite3.Connection) -> None:
    ctx = _ctx(con)
    full = fut_rows()
    first = store.store_snapshot(con, krx_drv.FUT, BAS_DD, full, ctx=ctx, fetched_at=ctx.now(), backfill=False)
    part_at = ctx.now()
    part = store.store_snapshot(con, krx_drv.FUT, BAS_DD, full[:4], ctx=ctx, fetched_at=part_at, backfill=False)

    assert (first.n_new, first.n_before, first.shrunk) == (6, 0, False)
    assert (part.n_new, part.n_before, part.shrunk) == (4, 6, True)
    assert _n(con, "krx_drv_fut_bydd_trd", "fetched_at_utc=?", (part_at,)) == 4      # 받은 것은 버리지 않는다
    back = store.store_snapshot(con, krx_drv.FUT, BAS_DD, full, ctx=ctx, fetched_at=ctx.now(), backfill=False)
    assert (back.n_new, back.n_before, back.shrunk) == (6, 4, False)                # 늘어난 것은 표시하지 않는다


@pytest.mark.parametrize("mutate", [
    lambda rows: rows[0].update(NEW_COL="x"),            # 모르는 칸
    lambda rows: rows[0].pop("SETL_PRC"),                # 빠진 칸
    lambda rows: rows[2].update(BAS_DD="20261118"),      # 요청한 날짜가 아닌 행
    lambda rows: rows[0].update(ISU_NM={"a": 1}),        # 값이 객체
])
def test_snapshot_with_an_unexpected_shape_is_rejected_whole(con: sqlite3.Connection, mutate) -> None:
    rows = fut_rows()
    mutate(rows)
    ctx = _ctx(con)
    with pytest.raises(store.ShapeError):
        store.store_snapshot(con, krx_drv.FUT, BAS_DD, rows, ctx=ctx, fetched_at=ctx.now(), backfill=False)
    assert _n(con, "krx_drv_fut_bydd_trd") == 0


# ── 계열 · 날짜마다 한 행인 표(ECOS · KIS) ───────────────────────────────────────

TS = store.SeriesTable("t_series", ("D", "V", "U"), "D")


def _srow(d: str, v: str | None) -> dict[str, object]:
    return {"D": d, "V": v, "U": "연%"}


def _versions(con: sqlite3.Connection, series: str = "s1") -> list[tuple[object, ...]]:
    if not _has(con, "t_series"):
        return []
    return con.execute("SELECT D, V, fetched_at_utc FROM t_series WHERE series=? ORDER BY D, fetched_at_utc",
                       (series,)).fetchall()


def _put(con: sqlite3.Connection, ctx: store.RunContext, rows: list[dict[str, object]], series: str = "s1",
         backfill: bool = False) -> tuple[store.VersionCount, str]:
    at = ctx.now()
    got = store.store_versions(con, TS, series, rows, ctx=ctx, req_from="20261101", req_to="20261120",
                               fetched_at=at, backfill=backfill)
    return got, at


def test_versions_only_changed_rows_become_new_versions(con: sqlite3.Connection) -> None:
    ctx = _ctx(con)
    first, t1 = _put(con, ctx, [_srow("20261118", "3.70"), _srow("20261119", "3.71")])
    same, _ = _put(con, ctx, [_srow("20261118", "3.70"), _srow("20261119", "3.71")])
    # 하루가 더 붙고 11-19 값이 고쳐졌다(장중 값 → 확정 값)
    moved, t3 = _put(con, ctx, [_srow("20261118", "3.70"), _srow("20261119", "3.72"), _srow("20261120", "3.75")])

    assert (first, same, moved) == (store.VersionCount(2, 0), store.VersionCount(0, 2), store.VersionCount(2, 1))
    assert _versions(con) == [("20261118", "3.70", t1), ("20261119", "3.71", t1), ("20261119", "3.72", t3),
                              ("20261120", "3.75", t3)]


def test_versions_a_value_that_goes_back_is_recorded_again(con: sqlite3.Connection) -> None:
    ctx = _ctx(con)
    _, t1 = _put(con, ctx, [_srow("20261119", "5.04")])
    _, t2 = _put(con, ctx, [_srow("20261119", "5.05")])
    back, t3 = _put(con, ctx, [_srow("20261119", "5.04")])
    assert back == store.VersionCount(1, 0)
    # 가장 늦은 판본이 지금 값이다 — 첫 판본과 내용이 같다고 건너뛰면 5.05 가 지금 값으로 남는다
    assert _versions(con) == [("20261119", "5.04", t1), ("20261119", "5.05", t2), ("20261119", "5.04", t3)]


def test_versions_are_kept_apart_by_series_and_null_is_a_value(con: sqlite3.Connection) -> None:
    ctx = _ctx(con)
    _put(con, ctx, [_srow("20261119", None)], series="s1")
    other, _ = _put(con, ctx, [_srow("20261119", None)], series="s2")
    filled, _ = _put(con, ctx, [_srow("20261119", "1.0")], series="s1")
    assert (other, filled) == (store.VersionCount(1, 0), store.VersionCount(1, 0))
    assert [v[1] for v in _versions(con, "s1")] == [None, "1.0"]


def test_version_rows_carry_request_range_fetch_time_run_and_backfill_mark(con: sqlite3.Connection) -> None:
    ctx = _ctx(con)
    _, at = _put(con, ctx, [_srow("20261119", "3.71")], backfill=True)
    got = con.execute("SELECT req_from, req_to, fetched_at_utc, run_id, is_backfill FROM t_series").fetchall()
    assert got == [("20261101", "20261120", at, ctx.run_id, 1)]


@pytest.mark.parametrize("rows", [
    [_srow("20261119", "1"), _srow("20261119", "2")],            # 한 응답에 같은 날짜가 두 번
    [{"D": "20261119", "V": "1", "U": "연%", "X": "?"}],          # 모르는 칸
    [{"D": "20261119", "V": "1"}],                               # 빠진 칸
    [_srow("", "1")],                                            # 날짜 없는 행
])
def test_versions_with_an_unexpected_shape_are_rejected_whole(con: sqlite3.Connection,
                                                             rows: list[dict[str, object]]) -> None:
    ctx = _ctx(con)
    with pytest.raises(store.ShapeError):
        _put(con, ctx, [_srow("20261118", "9"), *rows])
    assert _versions(con) == []


# ── 백필 표시 · 수집 기록 ────────────────────────────────────────────────────────

def _log_ok(con: sqlite3.Connection, ctx: store.RunContext, series: str = "s1") -> None:
    store.log(con, ctx, source="ecos", series=series, req_from="20261101", req_to="20261120", n_calls=1, n_rows=1,
              n_new=1, status="ok", backfill=store.is_backfill(con, ctx, "ecos", series))
    con.commit()


def test_rows_are_backfill_until_a_live_run_has_looked_at_the_series_before(con: sqlite3.Connection) -> None:
    """받은 시각이 '그때 처음 공개됐다'는 근거가 되려면 앞서 같은 계열을 들여다본 적이 있어야 한다."""
    clock = _clock()
    bf = _ctx(con, backfill=True, clock=clock)
    assert store.is_backfill(con, bf, "ecos", "s1")              # --backfill 실행은 언제나 백필
    _log_ok(con, bf)

    live1 = _ctx(con, clock=clock)
    assert store.is_backfill(con, live1, "ecos", "s1")           # 백필만 있었다 — 첫 실시간 실행은 아직 소급분
    _log_ok(con, live1)
    assert store.is_backfill(con, live1, "ecos", "s1")           # 같은 실행 안에서는 그대로

    live2 = _ctx(con, clock=clock)
    assert not store.is_backfill(con, live2, "ecos", "s1")       # 앞선 실시간 실행이 봤다 — 새 판본은 그 사이에 생긴 것
    assert store.is_backfill(con, live2, "ecos", "s2")           # 다른 계열은 별개
    assert store.is_backfill(con, _ctx(con, backfill=True, clock=clock), "ecos", "s1")


def test_calls_today_counts_this_kst_day_only(con: sqlite3.Connection) -> None:
    # 12-08 23:30 KST(= 14:30 UTC) 와 12-09 00:30 KST(= 12-08 15:30 UTC)
    late = _ctx(con, clock=_clock(dt.datetime(2026, 12, 8, 14, 30, tzinfo=dt.UTC)))
    store.log(con, late, source="ecos", series="s1", req_from="a", req_to="b", n_calls=40, n_rows=0, n_new=0,
              status="ok", backfill=True)
    early = _ctx(con, clock=_clock(dt.datetime(2026, 12, 8, 15, 30, tzinfo=dt.UTC)))
    store.log(con, early, source="ecos", series="s1", req_from="a", req_to="b", n_calls=7, n_rows=0, n_new=0,
              status="error", backfill=True)
    store.log(con, early, source="krx_drv", series="e", req_from="a", req_to="a", n_calls=3, n_rows=0, n_new=0,
              status="ok", backfill=True)
    assert store.calls_today(con, "ecos", early.clock()) == 7    # 실패한 콜도 센다, 어제 것 · 다른 원천은 안 센다


def test_run_log_records_start_end_and_summary(con: sqlite3.Connection) -> None:
    ctx = _ctx(con, backfill=True)
    store.finish_run(con, ctx, "ecos ok=1")
    row = con.execute("SELECT run_id, mode, args, summary, started_utc < ended_utc FROM run_log").fetchall()
    assert row == [(ctx.run_id, "backfill", "test", "ecos ok=1", 1)]
