"""조각 빌드 — 다시 지을 수집일만 파싱 · 변환하고 지난 수집일은 앞 판 파일을 잇는다
(플랜 2026-12-07-stage-wise-slices.md, 결정 N-77).

`TableRule.sliced` 표(WISE blob 8표)는 자연키와 페이로드에 `fetched_date` 가 있어 접기 · 중복 판정 창이
수집일을 넘지 않는다. 그래서 표 = 수집일 조각의 합이고, 원장 지문(`slices.py`)이 그대로인 지난 수집일은
다시 계산하지 않아도 일반 빌드(`build.build_table`)와 같은 행이 나온다.

흐름: 원장 훑기 → 재사용 계획 → 다시 지을 수집일의 blob 만 읽어 (회사, 수집일)마다 파싱 → 한 `src_all` 로
모아 **변환 SQL 은 한 번**(`build._create_stage_views`) → 수집일마다 파켓 한 파일 → 이을 조각은 하드링크 →
재검증 표본 대조 → 표 단위 합산 · 게이트(`gates.run_all` 한 번, 판정은 그 한 곳) → `_meta.json` ·
`_slices.json` → `v=<build_id>` 로 이동 → MANIFEST 커밋(마지막 동작).

- 게이트가 보는 범위는 이번에 지은 수집일이다. 0 이어야 통과하는 검사는 이은 조각이 커밋될 때 0 이었고,
  비율 검사(G2 · G7)는 이은 조각의 기록 계수를 더해 표 전체로 판정한다. 골든 픽스처는 합친 폴더 전체에서 찾는다.
- 새 조각은 늘 새 파일로 쓴다(하드링크한 경로에 쓰지 않는다). `_meta.json` 은 연도 폴더마다 새로 쓴다.
- 조각 길은 실패를 확정하지 않는다 — 거절 · 게이트 실패 · 무결성 실패를 `SliceOutcome` 으로 돌려주고, 호출자
  (`__main__`)가 일반 빌드로 넘긴다(P1). 무결성 실패는 여기서 한 번 재사용 없이 다시 짓는다.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import time
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path

import duckdb

from . import build, fold, gates, manifest, parsers, slices
from .build import BuildResult, BuildStatus
from .model import RULES_VERSION, BlobSource, TableRule
from .snapshot import Snapshot

SQL_DAY_FILTER_MAX = 500     # 다시 지을 수집일이 이보다 많으면 SQL 조건 없이 읽고 파이썬에서 거른다


class SliceStatus(Enum):
    BUILT = "built"
    DECLINED = "declined"                   # 조각 길을 타지 않았다(끄기 파일 · 날짜 꼴 아님)
    GATE_FAILED = "gate_failed"             # 조각 길 게이트 실패 — 최종 판정은 일반 빌드가 낸다
    INTEGRITY_FAILED = "integrity"          # 재사용 없이 다시 지어도 어긋났다


@dataclass(frozen=True)
class SliceOutcome:
    status: SliceStatus
    reason: str | None = None               # DECLINED · GATE_FAILED · INTEGRITY_FAILED 의 사유
    result: BuildResult | None = None       # BUILT(커밋된 판) · GATE_FAILED(게이트 결과)
    n_reused: int = 0
    n_built: int = 0                        # 새로 받았거나 원장 · 환경이 바뀌어 지은 수집일(재검증 표본은 빼고)
    n_verified: int = 0                     # 다시 지어 기록과 대조한 재검증 표본
    integrity: str | None = None            # 무결성 실패를 봤으면 그 내용(다시 지어 통과했어도 싣는다)
    notes: tuple[str, ...] = ()             # 결과 줄 앞에 찍을 사유 줄(slice_all_dates · slice_rebuilt · …)


@dataclass(frozen=True)
class _Args:
    rule: TableRule
    bs: BlobSource
    snap: Snapshot
    stage_root: Path
    build_id: str
    extra_ledgers: dict[str, Path] | None
    fixtures_path: Path | None
    baseline_path: Path | None
    gate_thresholds: dict[str, float] | None
    memory_limit: str
    threads: int
    code_rev: str | None
    t0: float


def build_sliced(rule: TableRule, snap: Snapshot, stage_root: Path, build_id: str | None = None,
                 extra_ledgers: dict[str, Path] | None = None, fixtures_path: Path | None = None,
                 baseline_path: Path | None = None, gate_thresholds: dict[str, float] | None = None,
                 memory_limit: str = "6GB", threads: int = 3, code_rev: str | None = None,
                 reuse: bool = True) -> SliceOutcome:
    """조각 대상 표 1개를 스냅샷에서 짓는다. 인자는 `build.build_table` 과 같고 `reuse=False` 는 전 수집일이다."""
    bs = rule.blob_source
    if not rule.sliced or bs is None:
        raise ValueError(f"build_sliced called for a table that is not sliced: table={rule.name}")
    if (stage_root / slices.OFF_FILE).exists():
        return SliceOutcome(SliceStatus.DECLINED, f"off_file={stage_root / slices.OFF_FILE}")
    cache = slices.scan_cache(snap, stage_root, bs.db, bs.table)
    scan = slices.scan_table(cache, bs)
    if scan.bad_dates:
        return SliceOutcome(SliceStatus.DECLINED,
                            f"bad_fetched_date n={len(scan.bad_dates)} first={scan.bad_dates[0]!r}")
    # 훑기와 독립으로 원장 행 수를 센다 — 접지 않는 표에는 G8 의 원장 보존 등식이 없어, 훑기가 원장과 어긋나면
    # (캐시 손상 · 다른 원장의 캐시) 수집일이 빠진 판이 게이트를 전부 통과한다
    n_ledger = _ledger_blob_count(snap.files[bs.db].path, bs)
    n_scan = sum(s.n_ledger_blobs for s in scan.slices.values())
    if n_ledger != n_scan:
        cache.unlink(missing_ok=True)
        return SliceOutcome(SliceStatus.DECLINED,
                            f"scan_mismatch ledger={n_ledger} scan={n_scan} table={rule.name} cache={cache.name}")
    a = _Args(rule, bs, snap, stage_root,
              build_id or datetime.now(UTC).strftime("b_%Y%m%dT%H%M%S_%fZ"), extra_ledgers,
              fixtures_path, baseline_path, gate_thresholds, memory_limit, threads, code_rev,
              time.time())
    out = _attempt(a, scan, reuse)
    if out.status is not SliceStatus.INTEGRITY_FAILED:
        return out
    if not reuse or out.n_reused + out.n_verified == 0:
        return replace(out, integrity=out.reason)       # 이미 전 수집일을 지은 시도다 — 같은 일을 다시 하지 않는다
    again = _attempt(a, scan, False)            # 이은 조각을 믿을 수 없다 — 전 수집일을 다시 짓는다
    both = out.reason if again.status is not SliceStatus.INTEGRITY_FAILED else f"{out.reason}; retry: {again.reason}"
    return replace(again, integrity=f"{both}; {again.integrity}" if again.integrity else both)


def _ledger_blob_count(path: Path, bs: BlobSource) -> int:
    eps = list(bs.eps)
    lite = build._sqlite_ro(path)
    try:
        row = lite.execute(f'SELECT count(*) FROM "{bs.table}" '
                           f"WHERE ep IN ({', '.join('?' * len(eps))})", eps).fetchone()
    finally:
        lite.close()
    return int(row[0]) if row else 0


NOTE_DAYS_MAX = 20           # 사유 줄에 수집일을 하나씩 적는 한도 — 넘으면 수만 적는다


def _plan_notes(plan: slices.SlicePlan) -> tuple[tuple[str, ...], str | None]:
    """(결과 줄 앞에 찍을 사유 줄, 무결성으로 알릴 내용). 새 수집일 · 재검증 표본은 사유 줄에 넣지 않는다 —
    지난 수집일을 다시 짓는 까닭(원장 변경 · 앞 판 파일 없음 · 해 바뀜)과 전 수집일을 짓는 까닭만 남긴다."""
    if plan.all_dates:
        why = plan.reasons.get(slices.ALL, "")
        return ((f"slice_all_dates reason={why}",),
                f"slice record {why}" if why.startswith(slices.RECORD_UNREADABLE) else None)
    past = [(d, r) for d, r in sorted(plan.reasons.items()) if r not in ("new", "verify")]
    notes = [f"slice_rebuilt fetched_date={d} reason={r}" for d, r in past[:NOTE_DAYS_MAX]]
    if len(past) > NOTE_DAYS_MAX:
        notes.append(f"slice_rebuilt more={len(past) - NOTE_DAYS_MAX}")
    missing = [d for d, r in past if r == slices.FILE_MISSING]
    return tuple(notes), (f"slice file missing or resized in previous build — fetched_date="
                          f"{','.join(missing[:NOTE_DAYS_MAX])} n={len(missing)}" if missing else None)


def _fresh(metrics: dict[str, object]) -> dict[str, object]:
    return {k: dict(v) if isinstance(v, dict) else v for k, v in metrics.items()}


def _company_days(lite: sqlite3.Connection, bs: BlobSource, cmp_cd: str, days: tuple[str, ...] | None
                  ) -> Iterator[tuple[str, list[tuple[int, parsers.RawBlob]]]]:
    """회사 하나의 blob 을 원장 적재 순서(rowid)로 읽어 수집일별로 묶는다. `days` 가 있으면 그 수집일만 읽는다."""
    eps = list(bs.eps)
    # rowid 순서로 읽는다 — 일반 빌드가 원장을 rowid 순서로 훑고, 파서에는 '같은 좌표는 먼저 본 blob 이 남는다'
    # (월간 unit · 애널리스트 요약)가 있다. 같은 순서로 읽어야 같은 행이 나온다
    sql = (f'SELECT rowid, {build._blob_columns(bs)} FROM "{bs.table}" '
           f"WHERE cmp_cd = ? AND ep IN ({', '.join('?' * len(eps))})")
    params: list[object] = [cmp_cd, *eps]
    if days is not None:
        sql += f" AND fetched_date IN ({', '.join('?' * len(days))})"
        params += list(days)
    by_day: dict[str, list[tuple[int, parsers.RawBlob]]] = {}
    for r in lite.execute(sql + " ORDER BY rowid", params):
        blob = build._raw_blob(r[1:])
        by_day.setdefault(blob.fetched_date, []).append((int(r[0]), blob))
    yield from by_day.items()


def _hash_file(con: duckdb.DuckDBPyConnection, path: Path) -> tuple[int, int]:
    """파일 하나의 (행 수, 행 해시 XOR). `year=` 경로에서 hive 열까지 넣어 잰다 — `build._content_hash` 와 같은 식."""
    row = con.execute("SELECT count(*), bit_xor(hash(CAST(t AS VARCHAR))) "
                      f"FROM read_parquet('{path}', hive_partitioning=true) t").fetchone()
    n, h = (0, None) if row is None else row
    return int(str(n)), 0 if h is None else int(str(h))


def _attempt(a: _Args, scan: slices.LedgerScan, reuse: bool) -> SliceOutcome:
    rule, bs, snap, stage_root, bid = a.rule, a.bs, a.snap, a.stage_root, a.build_id
    table_root = stage_root / rule.name
    tmp_root = stage_root / "_tmp" / bid
    tmp_table = tmp_root / rule.name
    if tmp_root.exists():
        shutil.rmtree(tmp_root)
    tmp_table.mkdir(parents=True)
    spill = stage_root / "_tmp" / "spill"
    spill.mkdir(parents=True, exist_ok=True)
    baseline = build._baseline_entry(rule, stage_root, a.baseline_path)
    base_thr = baseline.get("thresholds", {}) if isinstance(baseline, dict) else {}
    thresholds = {**gates.DEFAULT_THRESHOLDS, **base_thr, **(a.gate_thresholds or {})}
    now_year = datetime.now(UTC).year
    year_lo, year_hi = gates.YEAR_RANGE_OBSERVED[0], now_year + gates.YEAR_RANGE_OBSERVED[1]
    content_lo, content_hi = gates.YEAR_RANGE_CONTENT[0], now_year + gates.YEAR_RANGE_CONTENT[1]
    header = slices.current_header()
    man = manifest.load(table_root / "MANIFEST.json")
    prev_dir = table_root / f"v={man.current_build}" if man.current_build else None
    prev = (slices.load_record(prev_dir) if reuse and prev_dir is not None
            else slices.RecordLoad(slices.RecordStatus.MISSING, None, {}, None))
    plan = slices.plan(scan, prev, header, prev_dir, now_year, rule.name)
    notes, damaged = _plan_notes(plan)
    counts = (len(plan.reuse), len(plan.rebuild) - len(plan.verify), len(plan.verify))

    def fail(status: SliceStatus, reason: str, result: BuildResult | None = None) -> SliceOutcome:
        shutil.rmtree(tmp_root, ignore_errors=True)
        return SliceOutcome(status, reason, result, *counts, integrity=damaged, notes=notes)

    # ── 다시 지을 수집일의 blob 을 (회사, 수집일)마다 파싱 ──
    parser = parsers.PARSERS[bs.parser]
    empty = parser([])
    cols = list(empty.columns)
    rebuild = set(plan.rebuild)
    metrics_by_day = {d: _fresh(empty.metrics) for d in plan.rebuild}
    sha_bad = dict.fromkeys(plan.rebuild, 0)
    kept = ({d: set(scan.slices[d].rowids) for d in plan.rebuild} if bs.fold_consecutive else None)
    days_sql = (None if plan.all_dates or len(plan.rebuild) > SQL_DAY_FILTER_MAX else plan.rebuild)
    jsonl = tmp_root / "src_all.jsonl"
    lite = build._sqlite_ro(snap.files[bs.db].path)
    con = duckdb.connect()
    try:
        with open(jsonl, "w", encoding="utf-8") as f:
            for cmp_cd in (scan.companies if rebuild else ()):
                for day, pairs in _company_days(lite, bs, cmp_cd, days_sql):
                    if day not in rebuild:
                        continue
                    blobs = [b for rid, b in pairs if kept is None or rid in kept[day]]
                    if kept is not None:        # 남긴 blob 의 원장 sha256 을 원문과 대조(G8 — fold.Tally 와 같은 계상)
                        sha_bad[day] += sum(1 for b in blobs if fold.sha_mismatch(b))
                    if not blobs:
                        continue
                    res = parser(blobs)         # ep 로 더 쪼개지 않는다 — monthly 는 두 ep 를 한 좌표에서 병합한다
                    for row in res.rows:
                        f.write(json.dumps({c: row[c] for c in cols}, ensure_ascii=False))
                        f.write("\n")
                    build.sum_metrics(metrics_by_day[day], res.metrics,
                                      f"parser={bs.parser} cmp_cd={cmp_cd} fetched_date={day}")

        # ── 변환은 한 번 — 창이 수집일을 넘지 않아 날짜를 섞어 돌려도 날짜별로 돌린 것과 같다 ──
        con.execute("LOAD sqlite")
        con.execute(f"SET memory_limit = '{a.memory_limit}'")
        con.execute(f"SET threads = {int(a.threads)}")
        con.execute(f"SET temp_directory = '{spill}'")
        build._attach(con, rule, snap, a.extra_ledgers or {})          # G0 가 원장 열 실재를 본다
        avail_sel, avail_join = build._available_sql(rule, con, stage_root)
        schema = ", ".join(f"{build._q(c)}: 'VARCHAR'" for c in cols)
        con.execute(f"CREATE OR REPLACE TEMP TABLE src_all AS SELECT *, '{bs.table}' AS _src "
                    f"FROM read_json('{jsonl}', format='newline_delimited', columns={{{schema}}})")
        build._create_stage_views(con, rule, cols, tmp_root, avail_sel, avail_join,
                                  year_lo, year_hi, content_lo, content_hi)

        # ── 수집일별 계수(일반 빌드의 n_src · n_reject · n_dedup 정의 그대로) ──
        per = {d: dict.fromkeys(("n_src", "n_ok", "n_reject", "n_same_day", "n_rn", "n_oor_rows"), 0)
               for d in plan.rebuild}
        for d, n in con.execute('SELECT "fetched_date", count(*) FROM src_all GROUP BY 1').fetchall():
            per[str(d)]["n_src"] = int(n)
        live = "rn = 1 AND rn_day <= 1"
        for d, n_ok, n_rej, n_same, n_rn, n_oor in con.execute(f"""
                SELECT "raw__fetched_date",
                       count(*) FILTER (WHERE {live} AND reject_reason IS NULL),
                       count(*) FILTER (WHERE {live} AND reject_reason IS NOT NULL),
                       count(*) FILTER (WHERE rn = 1 AND rn_day > 1),
                       count(*) FILTER (WHERE rn > 1),
                       count(*) FILTER (WHERE {live} AND reject_reason = 'out_of_range')
                FROM stage_all GROUP BY 1""").fetchall():
            per[str(d)].update(n_ok=int(n_ok), n_reject=int(n_rej), n_same_day=int(n_same),
                               n_rn=int(n_rn), n_oor_rows=int(n_oor))

        # ── 수집일마다 파켓 한 파일(늘 새 파일) ──
        nk = ", ".join(build._q(k) for k in rule.natural_key)
        new_files: dict[str, Path] = {}
        for d in plan.rebuild:
            if per[d]["n_ok"]:
                ydir = tmp_table / f"year={d[:4]}"
                ydir.mkdir(exist_ok=True)
                new_files[d] = ydir / f"s_{d}.parquet"
                con.execute(f"COPY (SELECT * EXCLUDE (year) FROM stage_ok WHERE fetched_date = DATE '{d}' "
                            f"ORDER BY {nk}) TO '{new_files[d]}' (FORMAT PARQUET)")
            if per[d]["n_reject"]:
                (tmp_table / "_reject").mkdir(exist_ok=True)
                con.execute(f"COPY (SELECT * FROM stage_rej WHERE \"fetched_date\" = '{d}') "
                            f"TO '{tmp_table / '_reject' / f's_{d}.parquet'}' (FORMAT PARQUET)")
        new_list = ", ".join(f"'{p}'" for p in new_files.values())
        stats: dict[str, tuple[int, int, int, int, str | None]] = {}
        if new_files:           # 쓴 파일에서 다시 읽어 잰다 — 게이트 · 해시가 보는 것과 같은 것
            for d, n, h, n_partial, n_cells, obs in con.execute(
                    "SELECT CAST(fetched_date AS VARCHAR), count(*), bit_xor(hash(CAST(t AS VARCHAR))), "
                    f"count(*) FILTER (WHERE {gates.PARTIAL_PREDICATE}), "
                    f"{gates.oor_cells_terms(rule) or '0'}, CAST(max(observed_date) AS VARCHAR) "
                    f"FROM read_parquet([{new_list}], hive_partitioning=true) t GROUP BY 1").fetchall():
                stats[str(d)] = (int(n), 0 if h is None else int(str(h)), int(n_partial),
                                 int(n_cells), None if obs is None else str(obs))

        new_records: dict[str, slices.SliceRecord] = {}
        for d in plan.rebuild:
            c, sl = per[d], scan.slices[d]
            n_rows, row_xor, n_partial, n_cells, obs = stats.get(d, (0, 0, 0, 0, None))
            if n_rows != c["n_ok"]:
                raise RuntimeError(f"slice file row count differs from stage_ok — table={rule.name} "
                                   f"fetched_date={d} file={n_rows} stage_ok={c['n_ok']} build={bid}")
            pm = metrics_by_day[d]
            if bs.fold_consecutive:
                pm = {**pm, "n_folded": dict(sl.n_folded), "n_sha_mismatch": sha_bad[d]}
            rel = f"year={d[:4]}/s_{d}.parquet" if n_rows else None
            new_records[d] = slices.SliceRecord(
                key=d, fingerprint=sl.fingerprint, file=rel,
                file_bytes=new_files[d].stat().st_size if n_rows else None,
                reject_file=f"_reject/s_{d}.parquet" if c["n_reject"] else None,
                n_rows=n_rows, row_xor=row_xor, n_src=c["n_src"], n_dedup=c["n_rn"] + c["n_same_day"],
                n_dedup_same_day=c["n_same_day"], n_reject=c["n_reject"], n_partial=n_partial,
                n_oor_rows=c["n_oor_rows"], n_oor_cells=n_cells, parse_metrics=pm,
                max_observed_date=obs, year_utc=now_year, built_by=bid, verified_by=bid)

        # ── 재검증 표본: 다시 지은 값 = 기록 = 앞 판 파일 ──
        for d in plan.verify:
            old, new = prev.records[d], new_records[d]
            if (new.n_rows, new.row_xor) != (old.n_rows, old.row_xor):
                return fail(SliceStatus.INTEGRITY_FAILED,
                            f"verify fetched_date={d} recorded={old.n_rows}:{old.row_xor:x} "
                            f"rebuilt={new.n_rows}:{new.row_xor:x} built_by={old.built_by}")
            if old.file is not None and prev_dir is not None:
                probe = tmp_root / "verify" / old.file       # `v=` 가 없는 경로로 이어 붙여 잰다
                probe.parent.mkdir(parents=True, exist_ok=True)
                os.link(prev_dir / old.file, probe)
                try:
                    got = _hash_file(con, probe)
                except duckdb.Error as e:
                    return fail(SliceStatus.INTEGRITY_FAILED,
                                f"verify fetched_date={d} file unreadable {prev_dir / old.file}: "
                                f"{type(e).__name__}: {str(e)[:200]}")
                if got != (old.n_rows, old.row_xor):
                    return fail(SliceStatus.INTEGRITY_FAILED,
                                f"verify fetched_date={d} recorded={old.n_rows}:{old.row_xor:x} "
                                f"file={got[0]}:{got[1]:x} path={prev_dir / old.file}")

        # ── 지난 조각 잇기 ──
        for rec in plan.reuse:
            for rel in (rec.file, rec.reject_file):
                if rel is not None and prev_dir is not None:
                    dst = tmp_table / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    os.link(prev_dir / rel, dst)
        records = dict(sorted({**{r.key: r for r in plan.reuse}, **new_records}.items()))

        # ── 표 단위 합산 ──
        n_src = sum(r.n_src for r in records.values())
        n_dedup = sum(r.n_dedup for r in records.values())
        n_same_day = sum(r.n_dedup_same_day for r in records.values())
        n_reject = sum(r.n_reject for r in records.values())
        n_stage = sum(r.n_rows for r in records.values())
        xor = 0
        for r in records.values():
            xor ^= r.row_xor
        content_hash = f"{n_stage}:{format(xor, 'x')}" if n_stage else "0:empty"
        pm_total = _fresh(empty.metrics)
        if bs.fold_consecutive:
            pm_total.update(n_folded={}, n_sha_mismatch=0)
        for r in records.values():
            build.sum_metrics(pm_total, r.parse_metrics, f"table={rule.name} fetched_date={r.key}")
        if bs.fold_consecutive:
            # n_ledger_blobs 는 훑기가 아니라 sqlite 에서 따로 센다 — 같은 원천으로 세면 G8 등식이 항진명제가 된다
            eps = list(bs.eps)
            row = lite.execute(f'SELECT count(*) FROM "{bs.table}" '
                               f"WHERE ep IN ({', '.join('?' * len(eps))})", eps).fetchone()
            folded = pm_total["n_folded"]
            pm_total.update(n_ledger_blobs=int(row[0]) if row else 0,
                            n_folded=dict(sorted(folded.items())) if isinstance(folded, dict) else {},
                            n_keys_stale=fold.keys_stale(scan.last_date))
        if rule.morning_reuse:
            pm_total["input_fingerprint"] = scan.table_fingerprint

        # ── 게이트: 이번에 지은 행 + 이은 조각의 기록 계수 ──
        all_glob = str(tmp_table / "year=*" / "*.parquet")
        if new_files:
            con.execute("CREATE OR REPLACE TEMP VIEW stage_pq AS "
                        f"SELECT * FROM read_parquet([{new_list}], hive_partitioning=true)")
        else:
            con.execute("CREATE OR REPLACE TEMP VIEW stage_pq AS SELECT * FROM stage_ok")
        fixture_view = None
        if n_stage:
            con.execute("CREATE OR REPLACE TEMP VIEW stage_pq_all AS "
                        f"SELECT * FROM read_parquet('{all_glob}', hive_partitioning=true)")
            fixture_view = "stage_pq_all"
        fpath = build._fixtures_file(rule, stage_root, a.fixtures_path)
        fixtures = json.loads(fpath.read_text(encoding="utf-8")) if fpath.exists() else None
        ctx = gates.GateContext(
            con=con, rule=rule, src_view="src_all", stage_view="stage_pq", reject_view="stage_rej",
            n_src=n_src, n_dedup=n_dedup, n_dedup_same_day=n_same_day, n_reject=n_reject,
            n_stage=n_stage, thresholds=thresholds, fixtures=fixtures, baseline=baseline,
            previous_g1=build._previous_g1(table_root), cross_alias=None, current_year=now_year,
            lookup_miss=None, parse_metrics=pm_total,
            recorded_metrics=build._recorded_metrics(con, rule, "stage_pq"),
            carried_partial=sum(r.n_partial for r in plan.reuse),
            carried_oor_rows=sum(r.n_oor_rows for r in plan.reuse),
            carried_oor_cells=sum(r.n_oor_cells for r in plan.reuse), fixture_view=fixture_view)
        results = gates.run_all(ctx)
        gate_dicts = [g.as_dict() for g in results]
        failed = [g for g in results if g.status is gates.GateStatus.FAIL]
        elapsed = round(time.time() - a.t0, 1)
        if failed:
            return fail(SliceStatus.GATE_FAILED, "; ".join(f"{g.name}: {g.detail}" for g in failed),
                        BuildResult(BuildStatus.GATE_FAILED, rule.name, bid, snap.snapshot_id, n_stage,
                                    n_src, n_dedup, n_reject, content_hash, results, elapsed, None, None))
        if plan.all_dates and n_stage:      # 전부 읽는 날에는 합친 폴더 전체를 일반 빌드의 식으로 한 번 더 잰다
            whole = build._content_hash(con, all_glob)
            if whole != content_hash:
                return fail(SliceStatus.INTEGRITY_FAILED,
                            f"composed content_hash {content_hash} != recomputed {whole} "
                            f"table={rule.name} build={bid}")

        # ── 메타 · 조각 기록 ──
        by_year: dict[str, int] = {}
        for r in records.values():
            if r.n_rows:
                by_year[r.key[:4]] = by_year.get(r.key[:4], 0) + r.n_rows
        inputs = build.build_inputs(rule, stage_root, a.fixtures_path, a.baseline_path, now_year,
                                    a.gate_thresholds)
        g7 = next(g for g in results if g.name == "G7")
        partitions: list[dict[str, object]] = []
        for year, n in sorted(by_year.items()):
            meta = build.partition_meta(
                rule, bid, f"year={year}", n, snap, n_src=n_src, n_dedup=n_dedup,
                n_dedup_same_day=n_same_day, n_reject=n_reject,
                n_out_of_range=g7.metrics.get("n_out_of_range"), lookup_miss=None,
                content_hash=content_hash, parse_metrics=pm_total, inputs=inputs, gate_dicts=gate_dicts)
            build._write_json(tmp_table / f"year={year}" / "_meta.json", meta)     # 새 파일 — 링크하지 않는다
            partitions.append({"path": f"v={bid}/year={year}", "n_rows": n})
        slices.write_record(tmp_table, header, list(records.values()))
        max_available = max((r.key for r in records.values() if r.n_rows), default=None)
        max_observed = max((r.max_observed_date for r in records.values() if r.max_observed_date),
                           default=None)
    finally:
        con.close()
        lite.close()

    # 결과 객체는 커밋 전에 만든다 — MANIFEST 커밋 뒤에 예외가 나면 호출자가 같은 id 로 일반 빌드를 하며 이미
    # 현재 판이 된 v=<id> 를 지운다(reuse.py 와 같은 규칙). 커밋이 마지막 동작이다
    final_dir = table_root / f"v={bid}"
    outcome = SliceOutcome(
        SliceStatus.BUILT, None,
        BuildResult(BuildStatus.OK, rule.name, bid, snap.snapshot_id, n_stage, n_src, n_dedup, n_reject,
                    content_hash, results, elapsed, final_dir, None),
        *counts, integrity=damaged, notes=notes)
    record = manifest.BuildRecord(
        build_id=bid, snapshot_id=snap.snapshot_id, rules_version=RULES_VERSION,
        built_at_utc=datetime.now(UTC).isoformat(timespec="seconds"), n_rows=n_stage,
        content_hash=content_hash, partitions=partitions, gates=gate_dicts,
        max_available_date=max_available, max_observed_date=max_observed,
        input_fingerprint=scan.table_fingerprint if rule.morning_reuse else None,
        code_rev=a.code_rev)
    table_root.mkdir(parents=True, exist_ok=True)
    if final_dir.exists():
        shutil.rmtree(final_dir)
    shutil.move(str(tmp_table), str(final_dir))
    shutil.rmtree(tmp_root, ignore_errors=True)
    try:
        manifest.commit(table_root, record)
    except Exception as e:  # 포인터가 이미 바뀌었으면 옛 판 청소 실패로 새 판을 무르지 않는다(아니면 다시 올린다)
        # commit 은 MANIFEST 를 바꾼 뒤 keep 밖 옛 판 폴더를 지운다. 그 청소가 실패해 예외가 올라가면 호출자가 같은
        # id 로 일반 빌드를 하며 방금 현재 판이 된 v=<id> 를 지운다 — 새 판이 현재 판이면 사유만 남기고 끝낸다
        if manifest.load(table_root / "MANIFEST.json").current_build != bid:
            raise
        outcome = replace(outcome, notes=(*outcome.notes,
                                          f"slice_commit_cleanup_failed {type(e).__name__}: {e}"))
    return outcome
