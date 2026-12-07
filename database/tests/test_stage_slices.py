"""stage WISE 조각 빌드(플랜 2026-12-07-stage-wise-slices.md).

WISE blob 표 8개는 원장 수집일(`fetched_date`) 하나가 조각(파일) 하나다. 원장이 그대로인 지난 수집일은 앞 판
파일을 잇고 바뀐 수집일만 다시 짓는다. 이 파일은 W-1(원장 훑기 · 조각 기록 · 재사용 계획)부터 싣는다.
"""
import dataclasses
import sqlite3
from collections.abc import Iterable
from pathlib import Path

import pytest
from stage import fold, model, parsers, rules, slices, snapshot
from test_stage_fold import _body, _r, snap_of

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
    rows = [_r("005930", "cF5001", "202612", A, D1), _r("005930", "cF5001", "202612", A, "2026-12-5"),
            _r("000020", "cF5001", "202612", A, "")]
    assert _scan(tmp_path, rows, "stg_consensus_monthly").bad_dates == ("", "2026-12-5")


def test_훑기_캐시는_같은_스냅샷에서_한_번만_만든다(tmp_path: Path) -> None:
    snap = snap_of(tmp_path, MONTHLY_ROWS)
    cache = slices.scan_cache(snap, tmp_path / "stage")
    first = slices.scan_table(cache, _bs("stg_consensus_monthly"))
    snap.files["wise"].path.unlink()                    # 두 번째 표는 원장을 다시 읽지 않는다
    again = slices.scan_cache(snap, tmp_path / "stage")
    second = slices.scan_table(again, _bs("stg_consensus_monthly"))
    assert again == cache
    assert {k: s.fingerprint for k, s in first.slices.items()} == {
        k: s.fingerprint for k, s in second.slices.items()}


def test_사라진_스냅샷의_훑기_캐시는_새_캐시를_만들_때_지운다(tmp_path: Path) -> None:
    import shutil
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
