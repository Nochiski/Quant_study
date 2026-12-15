"""stage WISE 조각 빌드(플랜 2026-12-07-stage-wise-slices.md).

WISE blob 표 8개는 원장 수집일(`fetched_date`) 하나가 조각(파일) 하나다. 원장이 그대로인 지난 수집일은 앞 판
파일을 잇고 바뀐 수집일만 다시 짓는다. 이 파일은 W-1(원장 훑기 · 조각 기록 · 재사용 계획)부터 싣는다.
"""
import dataclasses
import datetime as dt
import hashlib
import json
import shutil
import sqlite3
import subprocess
from collections.abc import Iterable
from pathlib import Path

import duckdb
import pytest
from stage import __main__ as stage_main
from stage import (
    build,
    fold,
    gates,
    health,
    manifest,
    model,
    parsers,
    rules,
    slice_build,
    slices,
    snapshot,
)
from test_stage_consensus import L1, UNCOVERED_5001, c5001, c5002
from test_stage_consensus import _blob as cons_blob
from test_stage_fold import UNFOLDED, _body, _r, snap_of
from test_stage_reuse import _hash_of, _stage_all_parse

WISE_8 = {"stg_consensus_monthly", "stg_consensus_annual", "stg_consensus_quarterly",
          "stg_consensus_matrix", "stg_fin_wise", "stg_fin_wise_q", "stg_analyst_summary",
          "stg_analyst_broker"}
D1, D2, D3, D4, D5 = "2026-10-01", "2026-10-02", "2026-10-05", "2026-10-06", "2026-10-07"
A, B = _body(2, "A"), _body(2, "B")


def _scan(tmp_path: Path, rows: list[tuple], table: str, sid: str = "s") -> slices.LedgerScan:
    snap = snap_of(tmp_path, rows, sid=sid)
    return slices.scan_table(slices.scan_cache(snap, tmp_path / "stage"),
                             _bs(table))


def _bs(table: str) -> model.BlobSource:
    bs = rules.RULES[table].blob_source
    assert bs is not None
    return bs


def _keys_of(snap: snapshot.Snapshot, rowids: Iterable[int]) -> set[tuple[str, str, str, str]]:
    """훑기가 고른 rowid → 원장 키(스냅샷에서 직접 읽는다)."""
    con = sqlite3.connect(snap.files["wise"].path)
    ids = [int(i) for i in rowids]
    got = con.execute("SELECT cmp_cd, ep, pkey, fetched_date FROM ws_raw WHERE rowid IN "
                      f"({','.join('?' * len(ids))})", ids).fetchall()
    con.close()
    return {(str(a), str(b), str(c), str(d)) for a, b, c, d in got}


def _header(**kw: object) -> slices.SliceHeader:
    base = dataclasses.asdict(slices.current_header())
    base.update(kw)
    return slices.SliceHeader(**base)  # pyright: ignore[reportArgumentType]  # reason: 테스트가 필드를 이름으로 덮는다


def _rec(sl: slices.LedgerSlice, **kw: object) -> slices.SliceRecord:
    """지문이 원장과 같은(=이을 수 있는) 조각 기록. 행 1개짜리 파일이 있다고 적는다."""
    base: dict[str, object] = {
        "key": sl.key, "fingerprint": sl.fingerprint, "file": f"year={sl.key[:4]}/s_{sl.key}.parquet",
        "file_bytes": 3, "reject_file": None, "n_rows": 1, "row_xor": 7, "n_src": 1, "n_dedup": 0,
        "n_dedup_same_day": 0, "n_reject": 0, "n_partial": 0, "n_oor_rows": 0, "n_oor_cells": 0,
        "parse_metrics": {}, "max_observed_date": sl.key, "year_utc": 2026,
        "built_by": "m_20261001T000000_000000Z", "verified_by": "m_20261001T000000_000000Z"}
    base.update(kw)
    return slices.SliceRecord(**base)  # pyright: ignore[reportArgumentType]  # reason: 테스트가 필드를 이름으로 덮는다


def _prev(tmp_path: Path, scan: slices.LedgerScan, header: slices.SliceHeader | None = None,
          **per_key: dict[str, object]) -> tuple[slices.RecordLoad, Path]:
    """앞 판 폴더(조각 파일 3바이트씩)와 그 기록. per_key 로 수집일별 기록 필드를 덮는다."""
    prev_dir = tmp_path / "prev"
    records: dict[str, slices.SliceRecord] = {}
    for key, sl in scan.slices.items():
        rec = _rec(sl, **per_key.get(key, {}))
        if rec.file is not None:
            f = prev_dir / rec.file
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"pq!")
        records[key] = rec
    return (slices.RecordLoad(slices.RecordStatus.OK, header or slices.current_header(), records,
                              None), prev_dir)


# ── 대상 선언 ──────────────────────────────────────────────────────────────────────────────────
def test_WISE_blob_8표만_조각_대상이다() -> None:
    assert {n for n, r in rules.RULES.items() if r.sliced} == WISE_8


def test_전제가_어긋난_표에_조각을_선언하면_ValueError() -> None:
    """자연키에 fetched_date 가 없으면 접기 · 중복 판정 창이 수집일을 넘는다 — 조각으로 나눌 수 없다."""
    rule = rules.RULES["stg_consensus_monthly"]
    with pytest.raises(ValueError, match="fetched_date"):
        dataclasses.replace(rule, natural_key=("ticker", "target_period", "metric", "obs_label"))


def test_날짜를_넘어_접는_표에_조각을_선언하면_ValueError() -> None:
    """N-82 `key_conflict_keep_max` 는 자연키마다 수집일을 넘어 한 판을 고른다 — 조각마다 따로 접으면 다른 날 판이
    남고, 갈린 키 기록형 지표도 조각 길(`_recorded_metrics`)에서 빠진다."""
    rule = rules.RULES["stg_consensus_monthly"]
    with pytest.raises(ValueError, match="key_conflict_keep_max"):
        dataclasses.replace(rule, key_conflict_keep_max="fetched_date")


# ── 원장 훑기 ──────────────────────────────────────────────────────────────────────────────────
FOLD_ROWS = [
    _r("005930", "cF3002", "Y", A, D1), _r("005930", "cF3002", "Y", A, D2),      # 둘째 날 접힘
    _r("005930", "cF3002", "Y", B, D3), _r("005930", "cF3002", "Y", A, D4),      # A→B→A 는 남는다
    _r("005930", "cF4002", "Y", A, D1), _r("005930", "cF4002", "Y", A, D4),      # 수집 공백 — 접힘
    _r("000020", "cF3002", "Y", B, D3), _r("000020", "cF3002", "Y", B, D5),      # 중간에 들어온 종목
]


def test_훑기의_남김_판정은_fold_consecutive_와_같다(tmp_path: Path) -> None:
    snap = snap_of(tmp_path, FOLD_ROWS)
    scan = slices.scan_table(slices.scan_cache(snap, tmp_path / "stage"), _bs("stg_fin_wise"))
    want = fold.fold_consecutive(parsers.RawBlob(*r[:4], r[4], r[7], r[5]) for r in FOLD_ROWS)
    kept = {(b.cmp_cd, b.ep, b.pkey, b.fetched_date) for b in want.kept}
    got: set[tuple[str, str, str, str]] = set()
    folded: dict[str, int] = {}
    for sl in scan.slices.values():
        got |= _keys_of(snap, sl.rowids)
        for label, n in sl.n_folded.items():
            folded[label] = folded.get(label, 0) + n
    assert got == kept
    assert folded == want.n_folded and scan.last_date == want.last_date
    assert sum(s.n_ledger_blobs for s in scan.slices.values()) == len(FOLD_ROWS)
    assert scan.companies == ("000020", "005930") and scan.bad_dates == ()


def test_접는_표의_표_지문은_input_fingerprint_와_같은_값이다(tmp_path: Path) -> None:
    snap = snap_of(tmp_path, FOLD_ROWS)
    scan = slices.scan_table(slices.scan_cache(snap, tmp_path / "stage"), _bs("stg_fin_wise"))
    lite = sqlite3.connect(snap.files["wise"].path)
    try:
        assert scan.table_fingerprint == fold.input_fingerprint(lite, _bs("stg_fin_wise"))
    finally:
        lite.close()


def test_접지_않는_표는_수집일의_모든_blob_을_읽을_대상으로_낸다(tmp_path: Path) -> None:
    rows = [_r("005930", "cF5001", "202612", A, D1), _r("005930", "cF5001", "202612", A, D2),
            _r("005930", "cF5002", "202612", A, D2), _r("005930", "cF3002", "Y", A, D2)]
    snap = snap_of(tmp_path, rows)
    scan = slices.scan_table(slices.scan_cache(snap, tmp_path / "stage"),
                             _bs("stg_consensus_monthly"))
    assert sorted(scan.slices) == [D1, D2]
    assert _keys_of(snap, scan.slices[D2].rowids) == {("005930", "cF5001", "202612", D2),
                                                     ("005930", "cF5002", "202612", D2)}
    assert scan.slices[D2].n_folded == {} and scan.table_fingerprint is None      # 다른 ep 는 안 든다


MONTHLY_ROWS = [_r(c, "cF5001", "202612", A, d) for c in ("000020", "005930") for d in (D1, D2, D3)]


@pytest.mark.parametrize("change", ["sha256", "fetched_at", "one_company"])
def test_같은_날_다시_받으면_그_날짜_지문만_바뀐다(tmp_path: Path, change: str) -> None:
    before = _scan(tmp_path, MONTHLY_ROWS, "stg_consensus_monthly", sid="s1")
    again = {"sha256": _r("005930", "cF5001", "202612", B, D2),
             "fetched_at": _r("005930", "cF5001", "202612", A, D2, at=f"{D2}T09:00:00"),
             "one_company": _r("000020", "cF5001", "202612", B, D2)}[change]
    rows = [again if (r[0], r[3]) == (again[0], again[3]) else r for r in MONTHLY_ROWS]
    after = _scan(tmp_path, rows, "stg_consensus_monthly", sid="s2")
    changed = {d for d in (D1, D2, D3) if before.slices[d].fingerprint != after.slices[d].fingerprint}
    assert changed == {D2}


def test_앞_날짜에_blob_이_끼어들어_접기가_바뀌면_뒤_날짜_지문이_바뀐다(tmp_path: Path) -> None:
    """A(D1) · A(D3) 이면 D3 은 접힌다. D2 에 B 가 끼어들면 D3 의 A 는 남아야 한다 — D3 원장 행은 그대로다."""
    base = [_r("005930", "cF3002", "Y", A, D1), _r("005930", "cF3002", "Y", A, D3)]
    before = _scan(tmp_path, base, "stg_fin_wise", sid="s1")
    after = _scan(tmp_path, [*base, _r("005930", "cF3002", "Y", B, D2)], "stg_fin_wise", sid="s2")
    assert len(before.slices[D3].rowids) == 0 and len(after.slices[D3].rowids) == 1
    assert before.slices[D3].fingerprint != after.slices[D3].fingerprint
    assert before.slices[D1].fingerprint == after.slices[D1].fingerprint


def test_날짜가_통째로_지워지면_뒤_날짜의_접기가_다시_판정된다(tmp_path: Path) -> None:
    full = [_r("005930", "cF3002", "Y", A, D1), _r("005930", "cF3002", "Y", B, D2),
            _r("005930", "cF3002", "Y", A, D3)]
    before = _scan(tmp_path, full, "stg_fin_wise", sid="s1")
    after = _scan(tmp_path, [full[0], full[2]], "stg_fin_wise", sid="s2")
    assert sorted(after.slices) == [D1, D3]
    assert len(before.slices[D3].rowids) == 1 and len(after.slices[D3].rowids) == 0


def test_날짜_꼴이_아닌_fetched_date_는_bad_dates_에_실린다(tmp_path: Path) -> None:
    """캐스팅하면 다른 수집일과 같은 날짜가 되거나(같은 날 접기 창이 조각을 넘는다) 날짜가 아닌 값 — 달력에 없는
    날짜 · 꼬리 개행 · 전각 숫자도 걸러야 한다."""
    bad = ["", "2026-12-5", "2026-02-30", "2026-10-01\n", "２０２６-10-01"]
    rows = [_r("005930", "cF5001", "202612", A, D1)]
    rows += [_r(f"{i:06d}", "cF5001", "202612", A, d) for i, d in enumerate(bad)]
    assert _scan(tmp_path, rows, "stg_consensus_monthly").bad_dates == tuple(sorted(bad))


def test_훑기_캐시는_같은_스냅샷에서_한_번만_만든다(tmp_path: Path) -> None:
    snap = snap_of(tmp_path, MONTHLY_ROWS)
    cache = slices.scan_cache(snap, tmp_path / "stage")
    made = (cache.stat().st_ino, cache.stat().st_mtime_ns)
    again = slices.scan_cache(snap, tmp_path / "stage")           # 두 번째 표는 원장을 다시 읽지 않는다
    assert again == cache and (again.stat().st_ino, again.stat().st_mtime_ns) == made


def test_같은_id_의_다른_스냅샷이면_훑기_캐시를_다시_만든다(tmp_path: Path) -> None:
    """캐시는 어느 원장 파일에서 나왔는지 적어 두고 대조한다 — id 만 믿으면 최신 수집일이 빠진 판이 게이트를
    전부 통과해 커밋된다(재연 · 손 빌드에서 같은 id 의 다른 스냅샷을 쓸 때)."""
    stage = tmp_path / "sl" / "stage"
    old_rows, new_rows = _ledger(MONTHLY, (D1, D2)), _ledger(MONTHLY, (D1, D2, D3))
    rule = rules.RULES[MONTHLY]
    first = slice_build.build_sliced(rule, snap_of(tmp_path / "a", old_rows, sid="same"), stage)
    assert first.status is BUILT
    out = slice_build.build_sliced(rule, snap_of(tmp_path / "b", new_rows, sid="same"), stage)
    assert _ok(out).content_hash == _full(tmp_path, MONTHLY, new_rows).content_hash


def test_훑기_캐시가_원장과_행_수가_다르면_거절하고_캐시를_지운다(tmp_path: Path) -> None:
    """훑기와 독립으로 원장 행 수를 센다 — 접지 않는 표에는 G8 의 원장 보존 등식이 없다."""
    snap = snap_of(tmp_path / "sl", _ledger(MONTHLY, (D1, D2, D3)), sid="s")
    cache = slices.scan_cache(snap, tmp_path / "sl" / "stage")
    con = sqlite3.connect(cache)
    con.execute("DELETE FROM ws_raw WHERE fetched_date = ?", (D3,))      # 캐시에서 최신 수집일이 빠졌다
    con.commit()
    con.close()
    out = slice_build.build_sliced(rules.RULES[MONTHLY], snap, tmp_path / "sl" / "stage")
    assert out.status is slice_build.SliceStatus.DECLINED and "scan_mismatch" in str(out.reason)
    assert not cache.exists()


def test_사라진_스냅샷의_훑기_캐시는_새_캐시를_만들_때_지운다(tmp_path: Path) -> None:
    old = snap_of(tmp_path, MONTHLY_ROWS, sid="s_old")
    old_cache = slices.scan_cache(old, tmp_path / "stage")
    shutil.rmtree(old.dir)
    new_cache = slices.scan_cache(snap_of(tmp_path, MONTHLY_ROWS, sid="s_new"), tmp_path / "stage")
    assert new_cache.exists() and not old_cache.exists()


# ── 조각 기록 ──────────────────────────────────────────────────────────────────────────────────
def test_조각_기록은_쓰고_읽으면_같다(tmp_path: Path) -> None:
    scan = _scan(tmp_path, MONTHLY_ROWS, "stg_consensus_monthly")
    recs = [_rec(scan.slices[D1], row_xor=2**64 - 1, parse_metrics={"n_blobs": {"cF5001": 2}, "pkey": "T2Y"}),
            _rec(scan.slices[D2], file=None, file_bytes=None, n_rows=0, row_xor=0)]
    build_dir = tmp_path / "v=b_x"
    build_dir.mkdir()
    slices.write_record(build_dir, slices.current_header(), recs)
    got = slices.load_record(build_dir)
    assert got.status is slices.RecordStatus.OK and got.header == slices.current_header()
    assert got.records == {D1: recs[0], D2: recs[1]}


def test_조각_기록이_없거나_깨졌으면_상태로_알린다(tmp_path: Path) -> None:
    assert slices.load_record(tmp_path).status is slices.RecordStatus.MISSING
    (tmp_path / slices.RECORD_FILE).write_text("{not json", encoding="utf-8")
    bad = slices.load_record(tmp_path)
    assert bad.status is slices.RecordStatus.UNREADABLE and bad.detail


# ── 재사용 계획 ────────────────────────────────────────────────────────────────────────────────
def test_원장이_그대로면_전부_잇고_가장_오래_검증_안_된_조각_하나만_다시_짓는다(tmp_path: Path) -> None:
    scan = _scan(tmp_path, MONTHLY_ROWS, "stg_consensus_monthly")
    prev, prev_dir = _prev(tmp_path, scan, **{D2: {"verified_by": "m_20260901T000000_000000Z"}})
    p = slices.plan(scan, prev, slices.current_header(), prev_dir, 2026, "stg_consensus_monthly")
    assert not p.all_dates and p.verify == (D2,) and p.rebuild == (D2,)
    assert [r.key for r in p.reuse] == [D1, D3]


def test_코드_해시가_바뀐_첫_빌드는_재검증_표본이_10개다(tmp_path: Path) -> None:
    days = [f"2026-10-{d:02d}" for d in range(1, 13)]
    scan = _scan(tmp_path, [_r("005930", "cF5001", "202612", A, d) for d in days],
                 "stg_consensus_monthly")
    prev, prev_dir = _prev(tmp_path, scan, header=_header(code_hash="old"))
    p = slices.plan(scan, prev, slices.current_header(), prev_dir, 2026, "stg_consensus_monthly")
    assert not p.all_dates and len(p.verify) == 10 and len(p.reuse) == 2


def test_새_수집일과_지문이_바뀐_수집일만_다시_짓는다(tmp_path: Path) -> None:
    scan = _scan(tmp_path, MONTHLY_ROWS, "stg_consensus_monthly")
    prev, prev_dir = _prev(tmp_path, scan, **{D2: {"fingerprint": "stale"}})
    del prev.records[D3]                                             # D3 은 새 수집일
    prev.records["2026-09-30"] = _rec(scan.slices[D1], key="2026-09-30")   # 원장에서 사라진 날짜
    p = slices.plan(scan, prev, slices.current_header(), prev_dir, 2026, "stg_consensus_monthly")
    assert not p.all_dates
    assert set(p.rebuild) - set(p.verify) == {D2, D3}
    assert "2026-09-30" not in {r.key for r in p.reuse} | set(p.rebuild)


@pytest.mark.parametrize("why", ["no_record", "unreadable", "format", "duckdb", "python",
                                 "rules_declared", "rules_unknown", "clock_back"])
def test_전_수집일을_짓는_조건(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, why: str) -> None:
    scan = _scan(tmp_path, MONTHLY_ROWS, "stg_consensus_monthly")
    prev, prev_dir = _prev(tmp_path, scan)
    header = slices.current_header()
    year = 2026
    if why == "no_record":
        prev = slices.RecordLoad(slices.RecordStatus.MISSING, None, {}, None)
    elif why == "unreadable":
        prev = slices.RecordLoad(slices.RecordStatus.UNREADABLE, None, {}, "bad json")
    elif why == "format":
        prev = dataclasses.replace(prev, header=_header(format=0))
    elif why == "duckdb":
        prev = dataclasses.replace(prev, header=_header(duckdb="0.0.1"))
    elif why == "python":
        prev = dataclasses.replace(prev, header=_header(python="2.7"))
    elif why == "rules_declared":      # 앞 판 뒤에 이 표의 산출을 바꾸는 판본이 선언됐다
        monkeypatch.setattr(model, "RULES_CHANGED", {
            **model.RULES_CHANGED, "9.9.0": frozenset({"stg_consensus_monthly"})})
        header = _header(rules_version="9.9.0")
    elif why == "rules_unknown":       # 선언에 없는 판본 — 전부 바뀐 것으로 본다
        prev = dataclasses.replace(prev, header=_header(rules_version="0.0.1"))
    else:                              # 시계가 뒤로 갔다 — 범위 상한이 줄 수 있다
        year = 2025
    p = slices.plan(scan, prev, header, prev_dir, year, "stg_consensus_monthly")
    assert p.all_dates and p.reuse == () and p.verify == ()
    assert p.rebuild == (D1, D2, D3) and p.reasons["*"]


def test_다른_표의_산출만_바꾼_판본은_잇는다(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scan = _scan(tmp_path, MONTHLY_ROWS, "stg_consensus_monthly")
    prev, prev_dir = _prev(tmp_path, scan)
    monkeypatch.setattr(model, "RULES_CHANGED", {**model.RULES_CHANGED,
                                                 "9.9.0": frozenset({"stg_fin"})})
    p = slices.plan(scan, prev, _header(rules_version="9.9.0"), prev_dir, 2026,
                    "stg_consensus_monthly")
    assert not p.all_dates and len(p.reuse) == 2


def test_해가_바뀌면_범위_밖_계수가_있던_조각만_다시_짓는다(tmp_path: Path) -> None:
    """범위 상한(관측 현재+1 · 내용 현재+40)은 늘기만 한다 — 격리된 행 · 칸이 없던 조각은 새 해에도 같다."""
    scan = _scan(tmp_path, MONTHLY_ROWS, "stg_consensus_monthly")
    prev, prev_dir = _prev(tmp_path, scan, **{D1: {"n_oor_cells": 2},
                                              D3: {"verified_by": "m_20260901T000000_000000Z"}})
    p = slices.plan(scan, prev, slices.current_header(), prev_dir, 2027, "stg_consensus_monthly")
    assert not p.all_dates and p.reasons[D1] == "year_range"
    assert set(p.rebuild) == {D1, D3} and p.verify == (D3,) and [r.key for r in p.reuse] == [D2]


def test_행이_0_인_조각은_파일_없이_잇고_행이_있는_조각은_파일이_없으면_다시_짓는다(
        tmp_path: Path) -> None:
    scan = _scan(tmp_path, MONTHLY_ROWS, "stg_consensus_monthly")
    prev, prev_dir = _prev(tmp_path, scan, **{
        D1: {"file": None, "file_bytes": None, "n_rows": 0, "row_xor": 0,
             "verified_by": "m_20261101T000000_000000Z"},
        D2: {"verified_by": "m_20261101T000000_000000Z"},
        D3: {"verified_by": "m_20260901T000000_000000Z"}})
    (prev_dir / str(prev.records[D2].file)).unlink()
    p = slices.plan(scan, prev, slices.current_header(), prev_dir, 2026, "stg_consensus_monthly")
    assert p.reasons[D2] == "file_missing" and D2 in p.rebuild
    assert [r.key for r in p.reuse] == [D1] and p.verify == (D3,)


def test_파일_크기가_기록과_다르면_다시_짓는다(tmp_path: Path) -> None:
    scan = _scan(tmp_path, MONTHLY_ROWS, "stg_consensus_monthly")
    prev, prev_dir = _prev(tmp_path, scan)
    (prev_dir / str(prev.records[D1].file)).write_bytes(b"truncated!")
    p = slices.plan(scan, prev, slices.current_header(), prev_dir, 2026, "stg_consensus_monthly")
    assert p.reasons[D1] == "file_missing" and D1 in p.rebuild


# ══ W-2: 조각 짓기 · 합치기 · 판정 ═══════════════════════════════════════════════════════════════
OLD_Y, NEW_Y, BAD_Y = "2025-12-31", "2026-01-02", "1990-01-02"      # BAD_Y 는 관측 범위(1999~) 밖 — 행 격리
BUILT = slice_build.SliceStatus.BUILT
THR = {"G7": 0.9}                                                    # 격리 행이 있는 작은 원장을 통과시키는 임계
MONTHLY = "stg_consensus_monthly"


def _raw(c: str, ep: str, pk: str, body: bytes, d: str) -> tuple:
    """접지 않는 표의 원장 행 — 픽스처 원문이 zlib 이 아닐 수 있어 sha 를 본문에서 바로 낸다."""
    return _r(c, ep, pk, body, d, sha=hashlib.sha256(body).hexdigest())


def _ledger(name: str, days: tuple[str, ...]) -> list[tuple]:
    """표 하나를 채우는 원장 — 접는 표는 A,A,B,A 꼴 · 수집 공백 · 중간에 들어온 종목을 섞는다."""
    if name in ("stg_fin_wise", "stg_fin_wise_q"):
        pat = [A, A, B, A, B, B]
        rows: list[tuple] = []
        for i, d in enumerate(days):
            rows += [_r("005930", "cF3002", "Y", pat[i % 6], d),
                     _r("005930", "cF3002", "Q:IS", pat[(i + 1) % 6], d)]
            if i % 2 == 0:
                rows.append(_r("005930", "cF4002", "Y", A, d))               # 수집 공백 + 전부 접힘
            if i >= 1:
                rows += [_r("000020", "cF3002", "Y", B, d),                   # 중간에 들어온 종목
                         _r("000020", "cF3002", "Q:IS", pat[i % 6], d)]
        return rows
    rows = [_raw(c, ep, pk, body, d) for c, ep, pk, body in UNFOLDED[name] for d in days]
    if name == MONTHLY:
        rows += [_raw("000020", "cF5001", "202612", UNCOVERED_5001, d) for d in days[1:]]
    return rows


def _full(tmp_path: Path, name: str, rows: list[tuple], root: str = "full", sid: str = "s",
          **kw: object) -> build.BuildResult:
    return build.build_table(rules.RULES[name], snap_of(tmp_path / root, rows, sid=sid),
                             tmp_path / root / "stage", **kw)  # pyright: ignore[reportArgumentType]  # reason: 테스트가 빌드 인자를 이름으로 넘긴다


def _sliced(tmp_path: Path, name: str, rows: list[tuple], sid: str, root: str = "sl",
            **kw: object) -> slice_build.SliceOutcome:
    return slice_build.build_sliced(rules.RULES[name], snap_of(tmp_path / root, rows, sid=sid),
                                    tmp_path / root / "stage", **kw)  # pyright: ignore[reportArgumentType]  # reason: 테스트가 빌드 인자를 이름으로 넘긴다


def _ok(out: slice_build.SliceOutcome) -> build.BuildResult:
    assert out.status is BUILT, (out.status, out.reason)
    assert out.result is not None and out.result.ok and out.result.out_dir is not None
    return out.result


def _gate(r: build.BuildResult, name: str) -> gates.GateResult:
    return next(g for g in r.gates if g.name == name)


def _gates_but(r: build.BuildResult, *skip: str) -> list[tuple[str, gates.GateStatus, dict]]:
    return [(g.name, g.status, g.metrics) for g in r.gates if g.name not in skip]


def _current(tmp_path: Path, root: str, name: str) -> manifest.BuildRecord:
    m = manifest.load(tmp_path / root / "stage" / name / "MANIFEST.json")
    return next(b for b in m.builds if b.build_id == m.current_build)


def test_파싱_지표_합산은_문자열이_같으면_두고_다르면_오류다() -> None:
    """연간 · 분기 컨센서스 파서는 지표에 문자열 `pkey` 를 싣는다 — 수집일마다 같은 값이어야 한다."""
    acc: dict[str, object] = {"pkey": "T2Y", "n": 1, "by": {"a": 1}}
    build.sum_metrics(acc, {"pkey": "T2Y", "n": 2, "by": {"a": 1, "b": 3}}, "where")
    assert acc == {"pkey": "T2Y", "n": 3, "by": {"a": 2, "b": 3}}
    with pytest.raises(TypeError, match="pkey"):
        build.sum_metrics(acc, {"pkey": "T2Q"}, "where")


@pytest.mark.parametrize("name", sorted(WISE_8))
def test_조각_빌드는_전체_빌드와_행_해시_게이트_결과가_같다(tmp_path: Path, name: str) -> None:
    """연도가 걸친 수집일 4개 + 범위 밖 수집일(전 행 격리) — 전 수집일을 조각으로 지은 판 = 일반 빌드 판."""
    rows = _ledger(name, (BAD_Y, OLD_Y, NEW_Y, D1, D2))
    full = _full(tmp_path, name, rows, gate_thresholds=THR)
    assert full.ok, [g for g in full.gates if g.status is gates.GateStatus.FAIL]
    out = _sliced(tmp_path, name, rows, "s", gate_thresholds=THR)
    r = _ok(out)
    assert (r.content_hash, r.n_rows, r.n_src, r.n_dedup, r.n_reject) == (
        full.content_hash, full.n_rows, full.n_src, full.n_dedup, full.n_reject)
    assert full.n_reject > 0 and full.n_rows > 0
    assert _gates_but(r) == _gates_but(full)
    assert (out.n_reused, out.n_built, out.n_verified) == (0, 5, 0)
    assert r.out_dir is not None and full.out_dir is not None
    assert _hash_of(r.out_dir, tmp_path / "work") == full.content_hash      # 합친 폴더를 독립으로 다시 잰다
    fm, sm = _current(tmp_path, "full", name), _current(tmp_path, "sl", name)
    assert (sm.n_rows, sm.max_available_date, sm.max_observed_date, sm.input_fingerprint) == (
        fm.n_rows, fm.max_available_date, fm.max_observed_date, fm.input_fingerprint)
    parts_f = {str(p["path"]).split("/", 1)[1]: p["n_rows"] for p in fm.partitions}
    assert {str(p["path"]).split("/", 1)[1]: p["n_rows"] for p in sm.partitions} == parts_f
    assert set(parts_f) == {"year=2025", "year=2026"}
    for year in parts_f:
        ms = json.loads((r.out_dir / year / "_meta.json").read_text(encoding="utf-8"))
        mf = json.loads((full.out_dir / year / "_meta.json").read_text(encoding="utf-8"))
        for k in ("partition", "n_rows", "n_src", "n_dedup", "n_dedup_same_day", "n_reject",
                  "n_out_of_range", "content_hash", "lag_known", "rules_version", "gates"):
            assert ms[k] == mf[k], (year, k)
        assert ms["build_id"] == r.build_id


def test_둘째_날은_새_수집일만_짓고_결과는_전체_빌드와_같다(tmp_path: Path) -> None:
    """지난 수집일(D2)의 원장 본문을 깨뜨려도 통과한다 — 지문(sha256 · fetched_at)이 같으면 본문을 읽지 않는다.
    D1 은 재검증 표본(가장 오래 검증 안 된 조각)이라 다시 읽으므로 그대로 둔다."""
    day2 = _ledger(MONTHLY, (D1, D2, D3))
    _ok(_sliced(tmp_path, MONTHLY, _ledger(MONTHLY, (D1, D2)), "s1"))
    broken = [(*r[:4], b"garbage", *r[5:]) if r[3] == D2 else r for r in day2]
    out = _sliced(tmp_path, MONTHLY, broken, "s2")
    r, full = _ok(out), _full(tmp_path, MONTHLY, day2)
    assert (out.n_reused, out.n_built, out.n_verified) == (1, 1, 1) and out.integrity is None
    assert (r.content_hash, r.n_rows, r.n_src) == (full.content_hash, full.n_rows, full.n_src)
    assert _gates_but(r, "G5") == _gates_but(full, "G5")
    g5 = _gate(r, "G5")                                   # 앞 판(첫날) 대비 등식 — 새 수집일 몫만 늘었다
    assert g5.status is gates.GateStatus.PASS and int(str(g5.metrics["d_src"])) > 0
    assert r.out_dir is not None
    assert _hash_of(r.out_dir, tmp_path / "work") == full.content_hash


def test_지난_날짜_원장이_바뀌면_그_조각만_다시_짓고_결과는_전체_빌드와_같다(tmp_path: Path) -> None:
    rows = _ledger(MONTHLY, (D1, D2, D3))
    _ok(_sliced(tmp_path, MONTHLY, rows, "s1"))
    samsung = UNFOLDED[MONTHLY][0][3]
    changed = [_raw("000020", "cF5001", "202612", samsung, D2)
               if (r[0], r[1], r[3]) == ("000020", "cF5001", D2) else r for r in rows]
    out = _sliced(tmp_path, MONTHLY, changed, "s2")
    r, full = _ok(out), _full(tmp_path, MONTHLY, changed)
    assert (out.n_reused, out.n_built, out.n_verified) == (1, 1, 1)      # 지음 D2 · 재검증 D1
    assert r.content_hash == full.content_hash and _gates_but(r, "G5") == _gates_but(full, "G5")


@pytest.mark.parametrize(("name", "pkey"), [("stg_fin_wise", "Y"), ("stg_fin_wise_q", "Q:IS")])
def test_접는_표는_앞_날짜_blob_이_끼어들어도_전체_빌드와_같다(tmp_path: Path, name: str,
                                                  pkey: str) -> None:
    """A(D1) · A(D3) 은 D3 이 접힌다. D2 에 B 가 끼어들면 D3 의 A 가 남아야 한다."""
    base = [_r("005930", "cF3002", pkey, A, D1), _r("005930", "cF3002", pkey, A, D3),
            _r("000020", "cF3002", pkey, B, D1)]
    first = _ok(_sliced(tmp_path, name, base, "s1"))
    assert first.out_dir is not None
    assert slices.load_record(first.out_dir).records[D3].file is None      # D3 은 접혀 산출 0행
    after = [*base, _r("005930", "cF3002", pkey, B, D2)]
    r, full = _ok(_sliced(tmp_path, name, after, "s2")), _full(tmp_path, name, after)
    assert (r.content_hash, r.n_rows) == (full.content_hash, full.n_rows)
    assert _gate(r, "G8").metrics == _gate(full, "G8").metrics


def test_산출_행이_0_인_조각은_파일_없이_계수만_남고_다음_빌드가_잇는다(tmp_path: Path) -> None:
    rows = [_r("005930", "cF3002", "Y", A, D1), _r("005930", "cF3002", "Y", A, D2)]   # D2 는 전부 접힘
    first = _ok(_sliced(tmp_path, "stg_fin_wise", rows, "s1"))
    assert first.out_dir is not None
    rec = slices.load_record(first.out_dir).records[D2]
    assert (rec.file, rec.n_rows, rec.n_src) == (None, 0, 0) and rec.parse_metrics["n_folded"] == {"cF3002:Y": 1}
    assert [p.name for p in first.out_dir.glob("year=*/*.parquet")] == [f"s_{D1}.parquet"]
    more = [*rows, _r("005930", "cF3002", "Y", B, D3)]
    out = _sliced(tmp_path, "stg_fin_wise", more, "s2")
    r, full = _ok(out), _full(tmp_path, "stg_fin_wise", more)
    assert (out.n_reused, out.n_built, out.n_verified) == (1, 1, 1)      # D2(0행)를 잇는다
    assert r.content_hash == full.content_hash and _gate(r, "G8").metrics == _gate(full, "G8").metrics


# ── 게이트: 판정은 한 곳, 지난 조각의 계수만 더한다 ──────────────────────────────────────────────
def _ctx(con: duckdb.DuckDBPyConnection, **kw: object) -> gates.GateContext:
    base: dict[str, object] = {
        "con": con, "rule": rules.RULES[MONTHLY], "src_view": "sv", "stage_view": "sv",
        "reject_view": "rv", "n_src": 100, "n_dedup": 0, "n_reject": 0, "n_stage": 100,
        "thresholds": {"G2": 0.05, "G7": 0.05}, "fixtures": None, "baseline": None,
        "previous_g1": None, "cross_alias": None, "current_year": 2026}
    base.update(kw)
    return gates.GateContext(**base)  # pyright: ignore[reportArgumentType]  # reason: 테스트가 필드를 이름으로 덮는다


def test_G2_는_지난_조각의_캐스팅_실패_수를_더해_표_전체_비율로_판정한다() -> None:
    con = duckdb.connect()
    con.execute("CREATE TABLE sv AS SELECT CASE WHEN i = 0 THEN 'partial' ELSE 'ok' END AS _src_flag "
                "FROM range(10) t(i)")
    g = gates.g2_cast_loss(_ctx(con, carried_partial=3))
    assert g.status is gates.GateStatus.PASS and g.metrics["n_partial"] == 4 and g.metrics["ratio"] == 0.04
    assert gates.g2_cast_loss(_ctx(con, carried_partial=5)).status is gates.GateStatus.FAIL
    assert gates.g2_cast_loss(_ctx(con)).metrics["n_partial"] == 1          # 기본값 — 지금 동작 그대로


def test_G7_은_지난_조각의_범위_밖_행과_칸을_더해_표_전체_비율로_판정한다() -> None:
    con = duckdb.connect()
    con.execute("CREATE TABLE sv AS SELECT {'obs_date': CASE WHEN i = 0 THEN 'out_of_range' ELSE NULL END} "
                "AS miss_kind FROM range(10) t(i)")
    con.execute("CREATE TABLE rv AS SELECT 'out_of_range' AS reject_reason")
    g = gates.g7_range(_ctx(con, carried_oor_rows=1, carried_oor_cells=2))
    assert g.status is gates.GateStatus.PASS
    assert (g.metrics["n_out_of_range_rows"], g.metrics["n_out_of_range_cells"],
            g.metrics["n_out_of_range"]) == (2, 3, 5)
    assert gates.g7_range(_ctx(con, carried_oor_rows=4)).status is gates.GateStatus.FAIL     # 6/100 > 0.05
    assert gates.g7_range(_ctx(con)).metrics["n_out_of_range"] == 2          # 기본값 — 지금 동작 그대로


def test_G4_골든_픽스처는_지난_조각에_있는_행도_찾는다() -> None:
    con = duckdb.connect()
    con.execute("CREATE TABLE sv AS SELECT '000020' AS ticker, 1.0 AS consensus")       # 이번에 지은 행
    con.execute("CREATE TABLE allv AS SELECT * FROM sv UNION ALL SELECT '005930', 2.5")   # 합친 폴더 전체
    fx = [{"key": {"ticker": "005930"}, "column": "consensus", "expect": "2.5"}]
    assert gates.g4_fixtures(_ctx(con, fixtures=fx, fixture_view="allv")).status is gates.GateStatus.PASS
    assert gates.g4_fixtures(_ctx(con, fixtures=fx)).status is gates.GateStatus.FAIL


def test_비율_게이트는_지난_조각의_격리_행을_더해_전체_빌드와_같은_판정을_낸다(tmp_path: Path) -> None:
    thr = {"G7": 0.5}
    day1 = _ledger(MONTHLY, (BAD_Y, D1, D2))
    _ok(_sliced(tmp_path, MONTHLY, day1, "s1", gate_thresholds=thr))
    day2 = [*day1, *_ledger(MONTHLY, (D3,))]
    r = _ok(_sliced(tmp_path, MONTHLY, day2, "s2", gate_thresholds=thr))
    full = _full(tmp_path, MONTHLY, day2, gate_thresholds=thr)
    g7 = _gate(r, "G7")
    assert g7.metrics == _gate(full, "G7").metrics and int(str(g7.metrics["n_out_of_range_rows"])) > 0
    # 임계를 낮추면 지난 조각(BAD_Y)의 격리 행 때문에 표 전체가 넘는다 — 이번에 지은 행만 보면 0 이다
    strict = _sliced(tmp_path, MONTHLY, day2, "s3", gate_thresholds={"G7": 0.001})
    assert strict.status is slice_build.SliceStatus.GATE_FAILED and strict.result is not None
    assert _gate(strict.result, "G7").status is gates.GateStatus.FAIL
    assert not list((tmp_path / "sl" / "stage" / "_failed").glob("*.json"))    # 최종 판정은 일반 빌드가 낸다
    assert _current(tmp_path, "sl", MONTHLY).build_id == r.build_id            # 현재 판은 그대로


# ── 무결성 · 실패 경로 ────────────────────────────────────────────────────────────────────────────
def test_재검증_표본이_기록과_다르면_무결성_실패를_알리고_전_수집일을_다시_지어_통과한다(
        tmp_path: Path) -> None:
    rows = _ledger(MONTHLY, (D1, D2, D3))
    first = _ok(_sliced(tmp_path, MONTHLY, rows, "s1"))
    assert first.out_dir is not None
    path = first.out_dir / slices.RECORD_FILE
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["slices"][0]["row_xor"] ^= 1                       # D1 = 다음 빌드의 재검증 표본
    path.write_text(json.dumps(raw), encoding="utf-8")
    out = _sliced(tmp_path, MONTHLY, rows, "s2")
    r, full = _ok(out), _full(tmp_path, MONTHLY, rows)
    assert out.integrity is not None and D1 in out.integrity
    assert (out.n_reused, out.n_built) == (0, 3) and r.content_hash == full.content_hash


def test_다시_지은_조각이_앞_판과_다르면_무결성_실패다(tmp_path: Path) -> None:
    """앞 판의 D1 조각이 지금 코드 · 원장으로 지은 것과 다른 내용이다(기록과 파일은 서로 맞는다) — 산출을 바꾸는
    코드 변경이 판본 선언 없이 들어온 경우다. 재검증 표본이 이것을 잡아야 한다."""
    rows = _ledger(MONTHLY, (D1, D2, D3))
    first = _ok(_sliced(tmp_path, MONTHLY, rows, "s1"))
    assert first.out_dir is not None
    d1, d2 = (first.out_dir / "year=2026" / f"s_{d}.parquet" for d in (D1, D2))
    d1.write_bytes(d2.read_bytes())                        # D1 자리에 다른 내용(D2 조각)이 있다
    path = first.out_dir / slices.RECORD_FILE
    raw = json.loads(path.read_text(encoding="utf-8"))
    by_key = {s["key"]: s for s in raw["slices"]}
    con = duckdb.connect()
    n, xor = slice_build._hash_file(con, d1)
    con.close()
    by_key[D1].update(n_rows=n, row_xor=xor, file_bytes=d1.stat().st_size)
    path.write_text(json.dumps(raw), encoding="utf-8")
    out = _sliced(tmp_path, MONTHLY, rows, "s2")
    r = _ok(out)
    assert out.integrity is not None and "rebuilt=" in out.integrity and D1 in out.integrity
    assert (out.n_reused, out.n_built) == (0, 3)
    assert r.content_hash == _full(tmp_path, MONTHLY, rows).content_hash


def test_재검증할_앞_판_파일이_손상돼_있으면_무결성_실패다(tmp_path: Path) -> None:
    rows = _ledger(MONTHLY, (D1, D2, D3))
    first = _ok(_sliced(tmp_path, MONTHLY, rows, "s1"))
    assert first.out_dir is not None
    f = first.out_dir / "year=2026" / f"s_{D1}.parquet"
    f.write_bytes(b"x" * f.stat().st_size)                 # 크기는 같고 내용만 깨졌다
    out = _sliced(tmp_path, MONTHLY, rows, "s2")
    assert out.integrity is not None and _ok(out).content_hash == _full(tmp_path, MONTHLY, rows).content_hash


def test_끄기_파일이_있거나_날짜_꼴이_아닌_수집일이_있으면_거절한다(tmp_path: Path) -> None:
    rows = _ledger(MONTHLY, (D1, D2))
    (tmp_path / "sl" / "stage").mkdir(parents=True)
    (tmp_path / "sl" / "stage" / slices.OFF_FILE).write_text("")
    off = _sliced(tmp_path, MONTHLY, rows, "s1")
    assert off.status is slice_build.SliceStatus.DECLINED and str(off.reason).startswith("off_file=")
    (tmp_path / "sl" / "stage" / slices.OFF_FILE).unlink()
    bad = _sliced(tmp_path, MONTHLY, [*rows, _raw("005930", "cF5001", "202612", UNFOLDED[MONTHLY][0][3],
                                                  "2026-10-5")], "s2")
    assert bad.status is slice_build.SliceStatus.DECLINED and "2026-10-5" in str(bad.reason)
    assert not (tmp_path / "sl" / "stage" / MONTHLY / "MANIFEST.json").exists()      # 아무것도 커밋하지 않았다


def test_커밋_직전에_죽으면_MANIFEST_와_앞_판은_그대로다(tmp_path: Path,
                                           monkeypatch: pytest.MonkeyPatch) -> None:
    rows = _ledger(MONTHLY, (D1, D2))
    first = _ok(_sliced(tmp_path, MONTHLY, rows, "s1"))
    assert first.out_dir is not None
    man = tmp_path / "sl" / "stage" / MONTHLY / "MANIFEST.json"
    before = (man.read_text(encoding="utf-8"),
              {p: p.read_bytes() for p in first.out_dir.rglob("*") if p.is_file()})

    def boom(*a: object, **kw: object) -> None:
        raise RuntimeError("commit died")

    monkeypatch.setattr(manifest, "commit", boom)
    with pytest.raises(RuntimeError, match="commit died"):
        _sliced(tmp_path, MONTHLY, [*rows, *_ledger(MONTHLY, (D3,))], "s2")
    assert man.read_text(encoding="utf-8") == before[0]
    assert {p: p.read_bytes() for p in first.out_dir.rglob("*") if p.is_file()} == before[1]


def test_연도_폴더마다_meta_를_새로_쓰고_앞_판_meta_는_바이트_그대로다(tmp_path: Path) -> None:
    """2025 폴더가 이은 조각뿐인 판에서도 그 폴더에 새 `_meta.json` 이 있어야 한다 — equity 가 첫 파티션의
    gates · lag_known 을 읽는다."""
    rows = _ledger(MONTHLY, (OLD_Y, D1, D2))
    _ok(_sliced(tmp_path, MONTHLY, rows, "s1"))
    second = _ok(_sliced(tmp_path, MONTHLY, rows, "s2"))             # 재검증 = OLD_Y
    assert second.out_dir is not None
    before = {p: p.read_bytes() for p in second.out_dir.glob("**/_meta.json")}
    out = _sliced(tmp_path, MONTHLY, [*rows, *_ledger(MONTHLY, (D3,))], "s3")   # 재검증 = D1, OLD_Y 는 잇는다
    third = _ok(out)
    assert third.out_dir is not None and out.n_reused == 2
    meta = json.loads((third.out_dir / "year=2025" / "_meta.json").read_text(encoding="utf-8"))
    kept = slices.load_record(third.out_dir).records[OLD_Y]
    assert kept.built_by != third.build_id                              # 2025 폴더는 이은 조각뿐이다
    assert (meta["build_id"], meta["n_rows"], meta["content_hash"]) == (
        third.build_id, kept.n_rows, third.content_hash)
    assert {p: p.read_bytes() for p in second.out_dir.glob("**/_meta.json")} == before
    link = third.out_dir / "year=2025" / f"s_{OLD_Y}.parquet"
    assert link.stat().st_ino == (second.out_dir / "year=2025" / f"s_{OLD_Y}.parquet").stat().st_ino


def test_조각_판은_건전성_C1_C3_C4_C6_을_통과하고_앞_판이_지워져도_읽힌다(tmp_path: Path) -> None:
    root = tmp_path / "sl" / "stage"
    days = (D1, D2, D3, D4, D5)
    started = ""
    first_dir: Path | None = None
    for i in range(2, 6):                                  # 판 4개 — keep 3 이 첫 판을 지운다
        if i == 5:
            started = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
        out = _sliced(tmp_path, MONTHLY, _ledger(MONTHLY, days[:i]), f"s{i}",
                      build_id=model.make_build_id("morning"))
        r = _ok(out)
        first_dir = first_dir or r.out_dir
    assert first_dir is not None and not first_dir.exists()
    assert r.out_dir is not None
    assert _hash_of(r.out_dir, tmp_path / "work") == _full(tmp_path, MONTHLY, _ledger(MONTHLY, days)).content_hash
    built_on = dt.datetime.now(health.KST).strftime("%Y%m%d")
    rep = health.check_stage(root, "morning", "20261007", built_on=built_on,
                             tables={MONTHLY: "append_only"}, started_at=started)
    status = {c.name: c for c in rep.checks}
    for name in ("C1", "C2", "C3", "C4", "C6"):
        assert status[name].status is health.Status.PASS, (name, status[name].detail)


# ══ W-3: CLI 연결 · 거절 알림 · 끄기 ═════════════════════════════════════════════════════════════
NOTIFY_SH = Path(__file__).resolve().parents[1] / "scripts" / "stage_slice_notify.sh"
CLI_TABLE = "stg_consensus_matrix"      # 골든 픽스처가 없는 표 — CLI 는 코드와 함께 사는 픽스처로 G4 를 돈다


def _cli(tmp_path: Path, rows: list[tuple], sid: str, *extra: str, table: str = CLI_TABLE) -> int:
    """`python -m stage --table … --snapshot-id …` 를 프로세스 안에서 — 스냅샷 · stage 루트는 tmp/cli 아래."""
    snap_of(tmp_path / "cli", rows, sid=sid)
    return stage_main.main(["--table", table, "--snapshot-root", str(tmp_path / "cli" / "snapshots"),
                            "--snapshot-id", sid, "--stage-root", str(tmp_path / "cli" / "stage"),
                            "--basis", "morning", *extra])


def _result_line(out: str) -> str:
    return next(ln for ln in reversed(out.splitlines()) if ln.startswith(("ok ", "gate_failed ")))


def test_CLI_는_조각_표를_조각_길로_짓고_결과_줄에_이음_지음_재검증_수를_싣는다(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _cli(tmp_path, _ledger(CLI_TABLE, (D1, D2)), "s1") == 0
    first = _result_line(capsys.readouterr().out)
    assert " slice=built slices=0/2/0 " in first
    assert _cli(tmp_path, _ledger(CLI_TABLE, (D1, D2, D3)), "s2") == 0
    out = capsys.readouterr().out
    line = _result_line(out)
    assert " slice=built slices=1/1/1 " in line and "slice_declined" not in out
    full = _full(tmp_path, CLI_TABLE, _ledger(CLI_TABLE, (D1, D2, D3)))
    assert f" hash={full.content_hash} " in line
    log = tmp_path / "stage_all.log"                       # run_stage_all.sh 의 결과 줄 해석이 그대로다
    log.write_text(out, encoding="utf-8")
    got = _stage_all_parse(log)
    assert got["status"] == "ok" and got["rows"] == f"{full.n_rows:,}" and float(got["elapsed"]) >= 0


@pytest.mark.parametrize("why", ["off_file", "bad_date", "error"])
def test_조각_길이_못_서면_사유_한_줄_뒤_일반_빌드이고_산출은_같다(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
        why: str) -> None:
    rows = _ledger(CLI_TABLE, (D1, D2))
    if why == "off_file":
        (tmp_path / "cli" / "stage").mkdir(parents=True)
        (tmp_path / "cli" / "stage" / slices.OFF_FILE).write_text("")
    elif why == "bad_date":
        rows = [*rows, _raw(*UNFOLDED[CLI_TABLE][0], "2026-10-5")]
    else:
        def boom(*a: object, **kw: object) -> slice_build.SliceOutcome:
            raise RuntimeError("slice path died")

        monkeypatch.setattr(slice_build, "build_sliced", boom)
    assert _cli(tmp_path, rows, "s1") == 0
    out = capsys.readouterr().out
    assert "slice_declined reason=" in out and " slice=declined " in _result_line(out)
    cur = _current(tmp_path, "cli", CLI_TABLE)
    assert cur.content_hash == _full(tmp_path, CLI_TABLE, rows).content_hash
    assert not (tmp_path / "cli" / "stage" / CLI_TABLE / f"v={cur.build_id}" / slices.RECORD_FILE).exists()


def test_전_수집일을_지으면_사유_줄이_찍히고_조각_기록_손상은_무결성으로_알린다(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """전 수집일을 짓는 아침은 느리다 — 왜 그랬는지가 로그에 있어야 한다."""
    rows = _ledger(CLI_TABLE, (D1, D2))
    assert _cli(tmp_path, rows, "s1") == 0
    assert "slice_all_dates reason=no_record" in capsys.readouterr().out      # 첫 실행
    cur = _current(tmp_path, "cli", CLI_TABLE)
    (tmp_path / "cli" / "stage" / CLI_TABLE / f"v={cur.build_id}" / slices.RECORD_FILE).write_text("{")
    assert _cli(tmp_path, rows, "s2") == 0
    out = capsys.readouterr().out
    assert " slice=built slices=0/2/0 " in _result_line(out)
    line = next(ln for ln in out.splitlines() if ln.startswith("slice_all_dates reason=record_unreadable"))
    assert slices.RECORD_FILE in line                                          # 어느 파일인지
    assert any(ln.startswith("slice_integrity detail=") for ln in out.splitlines())


def test_지난_수집일을_다시_지으면_수집일과_사유가_찍힌다(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rows = _ledger(CLI_TABLE, (D1, D2, D3))
    assert _cli(tmp_path, rows, "s1") == 0
    cur = _current(tmp_path, "cli", CLI_TABLE)
    (tmp_path / "cli" / "stage" / CLI_TABLE / f"v={cur.build_id}" / "year=2026" / f"s_{D2}.parquet").unlink()
    capsys.readouterr()
    assert _cli(tmp_path, rows, "s2") == 0                 # 앞 판 조각 파일이 없다 — 다시 짓고 무결성으로 알린다
    out = capsys.readouterr().out
    assert f"slice_rebuilt fetched_date={D2} reason=file_missing" in out
    assert any(ln.startswith("slice_integrity detail=") and D2 in ln for ln in out.splitlines())
    assert "slice_rebuilt fetched_date=" + D1 not in out   # 재검증 표본은 사유 줄에 넣지 않는다
    again = [(*r[:7], f"{D3}T09:00:00") if r[3] == D3 else r for r in rows]     # D3 을 같은 날 다시 받았다
    assert _cli(tmp_path, again, "s3") == 0
    out = capsys.readouterr().out
    assert f"slice_rebuilt fetched_date={D3} reason=ledger_changed" in out
    assert not any(ln.startswith("slice_integrity") for ln in out.splitlines())


def test_끈_다음_켜면_전_수집일을_짓고_그다음_날부터_잇는다(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    off = tmp_path / "cli" / "stage" / slices.OFF_FILE
    assert _cli(tmp_path, _ledger(CLI_TABLE, (D1, D2)), "s1") == 0
    off.write_text("")
    assert _cli(tmp_path, _ledger(CLI_TABLE, (D1, D2, D3)), "s2") == 0
    assert " slice=declined " in _result_line(capsys.readouterr().out)
    off.unlink()                                           # 켜기 — 사람이 손으로 지어 둘 것이 없다
    assert _cli(tmp_path, _ledger(CLI_TABLE, (D1, D2, D3)), "s3") == 0
    assert " slice=built slices=0/3/0 " in _result_line(capsys.readouterr().out)
    assert _cli(tmp_path, _ledger(CLI_TABLE, (D1, D2, D3, D4)), "s4") == 0
    assert " slice=built slices=2/1/1 " in _result_line(capsys.readouterr().out)


def test_무결성_실패는_사유_줄을_남기고_그_빌드는_통과한다(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rows = _ledger(CLI_TABLE, (D1, D2, D3))
    assert _cli(tmp_path, rows, "s1") == 0
    cur = _current(tmp_path, "cli", CLI_TABLE)
    path = tmp_path / "cli" / "stage" / CLI_TABLE / f"v={cur.build_id}" / slices.RECORD_FILE
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["slices"][0]["row_xor"] ^= 1
    path.write_text(json.dumps(raw), encoding="utf-8")
    capsys.readouterr()
    assert _cli(tmp_path, rows, "s2") == 0
    out = capsys.readouterr().out
    assert any(ln.startswith("slice_integrity detail=") for ln in out.splitlines())
    assert " slice=built slices=0/3/0 " in _result_line(out)


def test_조각_대상이_아닌_표는_조각_길을_타지_않는다(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: object, **kw: object) -> slice_build.SliceOutcome:
        raise AssertionError("build_sliced called for a table that is not sliced")

    monkeypatch.setattr(slice_build, "build_sliced", boom)
    monkeypatch.setitem(rules.RULES, CLI_TABLE, dataclasses.replace(rules.RULES[CLI_TABLE], sliced=False))
    assert _cli(tmp_path, _ledger(CLI_TABLE, (D1, D2)), "s1") == 0
    out = capsys.readouterr().out
    assert " slice=" not in _result_line(out) and "slice_declined" not in out


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash 필요")
def test_조각_알림_스크립트는_거절은_warn_무결성은_crit_으로_한_번씩_올린다(tmp_path: Path) -> None:
    """조각 길이 매일 거절돼 전체 빌드로 돌아가도 결과 줄은 `ok` 다 — 아무도 모르는 일이 없어야 한다."""
    root = tmp_path / "ql"
    (root / "scripts").mkdir(parents=True)
    logs = root / "logs" / "stage_all"
    logs.mkdir(parents=True)
    shutil.copy(NOTIFY_SH, root / "scripts" / "stage_slice_notify.sh")
    fake = root / "scripts" / "notify.sh"
    fake.write_text('#!/usr/bin/env bash\nprintf \'%s\\t%s\\t%s\\n\' "$1" "$2" "$3" >> "$(dirname "$0")/../sent.tsv"\n',
                    encoding="utf-8")
    fake.chmod(0o755)
    ok = "ok table=T build=m_x basis=morning rows=1 src=1 dedup=0 reject=0 hash=1:a"
    for name, body in {
            "t_declined": f"slice_declined reason=off_file\n{ok} slice=declined 1.0s\n",
            "t_integrity": f"slice_integrity detail=verify fetched_date=2026-10-01\n{ok} slice=built slices=0/3/0 1.0s\n",
            "t_gate_only_slice": f"slice_gate_failed G7: ratio\n{ok} slice=gate_failed 1.0s\n",
            "t_gate_both": "slice_gate_failed G7: ratio\ngate_failed table=T build=m_x rows=1 src=1 dedup=0 reject=0 hash=1:a slice=gate_failed 1.0s\n",
            "t_all_dates": f"slice_all_dates reason=duckdb 1.5.5->1.6.0\n{ok} slice=built slices=0/76/0 9.0s\n",
            "t_first_run": f"slice_all_dates reason=no_record\n{ok} slice=built slices=0/76/0 9.0s\n",
            "t_cleanup": f"slice_commit_cleanup_failed OSError: busy\n{ok} slice=built slices=3/1/1 1.0s\n",
            "t_fine": f"{ok} slice=built slices=3/1/1 1.0s\n",
            "t_plain": f"{ok} 1.0s\n"}.items():
        (logs / f"{name}.log").write_text(body, encoding="utf-8")
    tables = ["t_declined", "t_integrity", "t_gate_only_slice", "t_gate_both", "t_all_dates", "t_first_run",
              "t_cleanup", "t_fine", "t_plain", "t_no_log"]
    p = subprocess.run(["bash", str(root / "scripts" / "stage_slice_notify.sh"), "logs/stage_all", *tables],
                       capture_output=True, text=True, timeout=60, check=False)
    assert p.returncode == 0, p.stdout + p.stderr
    sent = [ln.split("\t") for ln in (root / "sent.tsv").read_text(encoding="utf-8").splitlines()]
    assert [s[0] for s in sent] == ["crit", "warn", "warn"]
    assert "t_integrity" in sent[0][2] and "t_gate_only_slice" in sent[0][2]
    assert "t_declined" in sent[1][2]
    assert "t_all_dates" in sent[2][2] and "t_cleanup" in sent[2][2]      # 느린 아침 · 옛 판 청소 실패
    everything = "".join(s[2] for s in sent)
    for quiet in ("t_gate_both", "t_first_run", "t_fine", "t_plain", "t_no_log"):
        assert quiet not in everything


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash 필요")
def test_조각_알림_스크립트는_아무_일_없으면_알림을_내지_않는다(tmp_path: Path) -> None:
    root = tmp_path / "ql"
    (root / "scripts").mkdir(parents=True)
    (root / "logs" / "stage_all").mkdir(parents=True)
    shutil.copy(NOTIFY_SH, root / "scripts" / "stage_slice_notify.sh")
    fake = root / "scripts" / "notify.sh"
    fake.write_text('#!/usr/bin/env bash\necho sent >> "$(dirname "$0")/../sent.tsv"\n', encoding="utf-8")
    fake.chmod(0o755)
    (root / "logs" / "stage_all" / "t.log").write_text(
        "ok table=T build=m_x rows=1 src=1 dedup=0 reject=0 hash=1:a slice=built slices=3/1/1 1.0s\n",
        encoding="utf-8")
    p = subprocess.run(["bash", str(root / "scripts" / "stage_slice_notify.sh"), "logs/stage_all", "t"],
                       capture_output=True, text=True, timeout=60, check=False)
    assert p.returncode == 0 and not (root / "sent.tsv").exists()


# ══ 독립 검토(12-07) 뒤 더한 것 ══════════════════════════════════════════════════════════════════
def test_월간_단위는_원장_적재_순서와_무관하게_일반_빌드와_같다(tmp_path: Path) -> None:
    """같은 좌표에 cF5002 가 먼저 적재되고(rowid) 두 원문의 단위 문자열이 다르면, 일반 빌드는 먼저 읽은 5002 의
    단위를 남긴다(rowid 순서로 읽는다). 조각 길도 같은 순서로 읽어야 같은 행이 나온다."""
    b5001 = cons_blob({"chart1": c5001("EPS", "원", [L1], [100.0], [5000.0], [6000.0])})
    b5002 = cons_blob({"chart1": c5002("EPS", "KRW", [L1], [100.0], [[90.0, 110.0]])})
    rows = [_raw("005930", "cF5002", "202612", b5002, D1), _raw("005930", "cF5001", "202612", b5001, D1)]
    full = _full(tmp_path, MONTHLY, rows)
    assert full.ok, [g for g in full.gates if g.status is gates.GateStatus.FAIL]
    assert _ok(_sliced(tmp_path, MONTHLY, rows, "s")).content_hash == full.content_hash


def test_골든_픽스처_행이_이은_조각에_있어도_조각_빌드가_G4_를_통과한다(tmp_path: Path) -> None:
    rows = _ledger(MONTHLY, (D1, D2, D3))
    first = _ok(_sliced(tmp_path, MONTHLY, rows, "s1"))
    con = duckdb.connect()
    key = con.execute(
        "SELECT ticker, CAST(fetched_date AS VARCHAR), target_period, metric, obs_label, "
        f"CAST(consensus AS VARCHAR) FROM read_parquet('{first.out_dir}/year=*/*.parquet') "
        f"WHERE fetched_date = DATE '{D3}' AND consensus IS NOT NULL ORDER BY ALL LIMIT 1").fetchone()
    con.close()
    assert key is not None
    fx = tmp_path / "fx.json"

    def write(expect: str) -> None:
        fx.write_text(json.dumps([{"key": dict(zip(("ticker", "fetched_date", "target_period", "metric",
                                                    "obs_label"), key[:5], strict=True)),
                                   "column": "consensus", "expect": expect}]), encoding="utf-8")

    write(str(key[5]))
    out = _sliced(tmp_path, MONTHLY, rows, "s2", fixtures_path=fx)      # 재검증 D1 — 픽스처 행(D3)은 이은 조각에 있다
    assert out.n_reused == 2 and _gate(_ok(out), "G4").status is gates.GateStatus.PASS
    write("-1")
    bad = _sliced(tmp_path, MONTHLY, rows, "s3", fixtures_path=fx)
    assert bad.status is slice_build.SliceStatus.GATE_FAILED and bad.result is not None
    assert _gate(bad.result, "G4").status is gates.GateStatus.FAIL


def test_접는_표의_sha_불일치는_조각_길에서도_G8_실패다(tmp_path: Path) -> None:
    """남긴 blob 의 원장 sha256 이 원문과 다르면(열 뜻 오류 방어 — D7-3) 조각 길도 같은 수로 센다."""
    rows = [_r("005930", "cF3002", "Y", A, D1), _r("005930", "cF3002", "Y", B, D2, sha="0" * 64)]
    full = _full(tmp_path, "stg_fin_wise", rows)
    assert not full.ok and _gate(full, "G8").metrics["n_sha_mismatch"] == 1
    out = _sliced(tmp_path, "stg_fin_wise", rows, "s")
    assert out.status is slice_build.SliceStatus.GATE_FAILED and out.result is not None
    assert _gate(out.result, "G8").metrics == _gate(full, "G8").metrics


def test_범위_밖_칸이_있던_조각을_이어도_G7_은_전체_빌드와_같다(tmp_path: Path) -> None:
    far = cons_blob({"chart1": c5001("EPS", "원", ["2190/06/30"], [100.0], [5000.0], [6000.0])})
    day1 = [*_ledger(MONTHLY, (D1, D2)), _raw("000020", "cF5001", "202712", far, D2)]
    first = _ok(_sliced(tmp_path, MONTHLY, day1, "s1", gate_thresholds=THR))
    assert first.out_dir is not None
    assert slices.load_record(first.out_dir).records[D2].n_oor_cells > 0     # 해가 바뀌면 다시 지을 조각
    day2 = [*day1, *_ledger(MONTHLY, (D3,))]
    out = _sliced(tmp_path, MONTHLY, day2, "s2", gate_thresholds=THR)        # 재검증 D1 — D2 는 잇는다
    full = _full(tmp_path, MONTHLY, day2, gate_thresholds=THR)
    g7 = _gate(_ok(out), "G7")
    assert out.n_reused == 1 and g7.metrics == _gate(full, "G7").metrics
    assert int(str(g7.metrics["n_out_of_range_cells"])) > 0


def test_최신_조각을_이은_빌드의_max_날짜는_일반_빌드와_같다(tmp_path: Path) -> None:
    rows = _ledger(MONTHLY, (D1, D2, D3))
    _ok(_sliced(tmp_path, MONTHLY, rows, "s1"))
    out = _sliced(tmp_path, MONTHLY, rows, "s2")                           # 재검증 D1 — D2 · D3 을 잇는다
    assert _ok(out) and out.n_reused == 2
    _full(tmp_path, MONTHLY, rows)
    fm, sm = _current(tmp_path, "full", MONTHLY), _current(tmp_path, "sl", MONTHLY)
    assert (sm.max_available_date, sm.max_observed_date) == (fm.max_available_date, fm.max_observed_date)
    assert sm.max_available_date == D3


def test_이은_조각의_격리_행은_합친_판에_그대로_있다(tmp_path: Path) -> None:
    rows = _ledger(MONTHLY, (BAD_Y, D1, D2))
    _ok(_sliced(tmp_path, MONTHLY, rows, "s1", gate_thresholds=THR))
    _ok(_sliced(tmp_path, MONTHLY, rows, "s2", gate_thresholds=THR))        # 재검증 = BAD_Y
    more = [*rows, *_ledger(MONTHLY, (D3,))]
    out = _sliced(tmp_path, MONTHLY, more, "s3", gate_thresholds=THR)        # 재검증 = D1, BAD_Y 는 잇는다
    r, full = _ok(out), _full(tmp_path, MONTHLY, more, gate_thresholds=THR)
    assert r.out_dir is not None and full.out_dir is not None
    assert slices.load_record(r.out_dir).records[BAD_Y].built_by != r.build_id
    con = duckdb.connect()
    got = con.execute(f"SELECT * FROM read_parquet('{r.out_dir}/_reject/*.parquet', "
                      "hive_partitioning=false) ORDER BY ALL").fetchall()
    want = con.execute(f"SELECT * FROM read_parquet('{full.out_dir}/_reject/*.parquet', "
                       "hive_partitioning=false) ORDER BY ALL").fetchall()
    con.close()
    assert got == want and len(got) == full.n_reject > 0


def test_커밋이_포인터를_바꾼_뒤_예외를_내도_새_판을_무르지_않는다(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`manifest.commit` 은 포인터를 바꾼 뒤 옛 판 폴더를 지운다 — 그 청소가 실패해 예외가 나도 새 판은 이미
    현재 판이다. 호출자가 같은 id 로 일반 빌드를 하면 현재 판 폴더를 지운다."""
    real = manifest.commit

    def commit_then_fail(table_root: Path, record: manifest.BuildRecord, keep: int = 3) -> manifest.Manifest:
        real(table_root, record, keep)
        raise OSError("stale build dir is busy")

    # mock: 옛 판 폴더 청소 실패(rmtree)를 실물로 낼 방법이 없다
    monkeypatch.setattr(manifest, "commit", commit_then_fail)
    out = _sliced(tmp_path, MONTHLY, _ledger(MONTHLY, (D1, D2)), "s1")
    r = _ok(out)
    assert any(n.startswith("slice_commit_cleanup_failed OSError") for n in out.notes)
    assert _current(tmp_path, "sl", MONTHLY).build_id == r.build_id
    assert r.out_dir is not None and (r.out_dir / slices.RECORD_FILE).exists()


def test_전_수집일을_지은_시도가_무결성_실패면_같은_일을_다시_하지_않는다(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def wrong(con: object, glob: str) -> str:
        calls.append(glob)
        return "1:dead"

    # mock: 합성 해시가 재계산과 어긋나는 입력을 실물로 만들 수 없다
    monkeypatch.setattr(build, "_content_hash", wrong)
    out = _sliced(tmp_path, MONTHLY, _ledger(MONTHLY, (D1, D2)), "s1")
    assert out.status is slice_build.SliceStatus.INTEGRITY_FAILED and len(calls) == 1
    assert out.integrity is not None and "composed content_hash" in out.integrity and MONTHLY in out.integrity
    assert not (tmp_path / "sl" / "stage" / MONTHLY / "MANIFEST.json").exists()


def test_무결성_실패가_두_번_이어지면_두_사유를_다_싣는다(tmp_path: Path,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    rows = _ledger(MONTHLY, (D1, D2, D3))
    first = _ok(_sliced(tmp_path, MONTHLY, rows, "s1"))
    assert first.out_dir is not None
    path = first.out_dir / slices.RECORD_FILE
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["slices"][0]["row_xor"] ^= 1                       # 첫 시도: 재검증 표본(D1) 불일치
    path.write_text(json.dumps(raw), encoding="utf-8")
    # mock: 합성 해시가 재계산과 어긋나는 입력을 실물로 만들 수 없다 — 둘째 시도(전 수집일)를 실패시킨다
    monkeypatch.setattr(build, "_content_hash", lambda con, glob: "1:dead")
    out = _sliced(tmp_path, MONTHLY, rows, "s2")
    assert out.status is slice_build.SliceStatus.INTEGRITY_FAILED and out.integrity is not None
    assert "verify fetched_date=" + D1 in out.integrity and "composed content_hash" in out.integrity
    assert _current(tmp_path, "sl", MONTHLY).build_id == first.build_id      # 현재 판은 그대로


def _notify_root(tmp_path: Path) -> Path:
    """알림 스크립트를 돌릴 가짜 루트 — notify.sh 는 받은 인자를 sent.tsv 에 적는다."""
    root = tmp_path / "ql"
    (root / "scripts").mkdir(parents=True)
    (root / "logs" / "stage_all").mkdir(parents=True)
    shutil.copy(NOTIFY_SH, root / "scripts" / "stage_slice_notify.sh")
    fake = root / "scripts" / "notify.sh"
    fake.write_text('#!/usr/bin/env bash\nprintf \'%s\\t%s\\t%s\\n\' "$1" "$2" "$3" >> "$(dirname "$0")/../sent.tsv"\n',
                    encoding="utf-8")
    fake.chmod(0o755)
    return root


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash 필요")
def test_CLI_가_찍은_조각_실패_줄을_알림_스크립트가_그대로_읽는다(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI 의 사유 줄 접두어와 알림 스크립트의 grep 이 어긋나면 두 쪽 테스트가 다 통과한 채 crit 경로가 끊긴다."""
    root = _notify_root(tmp_path)
    rows = _ledger(CLI_TABLE, (BAD_Y, D1, D2))
    # ① 조각 길과 일반 빌드가 같이 게이트에 걸린다(실물) — 확정 빌드 실패 경로가 알리므로 여기서는 조용하다
    assert _cli(tmp_path, rows, "s1", "--g7", "0.9") == 0
    capsys.readouterr()
    assert _cli(tmp_path, rows, "s2", "--g7", "0.0001") == 1
    both = capsys.readouterr().out
    assert "slice_gate_failed G7" in both and " slice=gate_failed " in _result_line(both)
    assert _result_line(both).startswith("gate_failed ")
    (root / "logs" / "stage_all" / "t_both.log").write_text(both, encoding="utf-8")

    # ② 조각 길만 무결성 실패 — mock: 다시 지어도 어긋나는 무결성 실패를 실물로 낼 방법이 없다
    def integrity(*a: object, **kw: object) -> slice_build.SliceOutcome:
        return slice_build.SliceOutcome(slice_build.SliceStatus.INTEGRITY_FAILED, "composed x != y",
                                        integrity="composed x != y")

    monkeypatch.setattr(slice_build, "build_sliced", integrity)
    assert _cli(tmp_path, rows, "s3", "--g7", "0.9") == 0
    only = capsys.readouterr().out
    assert " slice=integrity " in _result_line(only) and _result_line(only).startswith("ok ")
    (root / "logs" / "stage_all" / "t_integrity.log").write_text(only, encoding="utf-8")
    p = subprocess.run(["bash", str(root / "scripts" / "stage_slice_notify.sh"), "logs/stage_all", "t_both",
                        "t_integrity"], capture_output=True, text=True, timeout=60, check=False)
    assert p.returncode == 0, p.stdout + p.stderr
    sent = [ln.split("\t") for ln in (root / "sent.tsv").read_text(encoding="utf-8").splitlines()]
    assert [s[0] for s in sent] == ["crit"] and "t_integrity" in sent[0][2] and "t_both" not in sent[0][2]
