"""조각 빌드 — 원장 훑기 · 조각 기록 · 재사용 계획 (플랜 2026-12-07-stage-wise-slices.md).

`TableRule.sliced` 표(WISE blob 8표)는 원장 `fetched_date` 값 하나가 산출 조각(파일) 하나다. 원장 `ws_raw` 가
수집일마다 원문을 전부 쌓아 소요가 원장 크기에 비례했다 — 원장이 그대로인 지난 수집일은 앞 판 파일을 잇고
새로 받았거나 원장이 바뀐 수집일만 다시 짓는다.

- 훑기 캐시: 스냅샷의 `ws_raw` 를 rowid 순서로 한 번 읽어(PK 순서로 읽으면 행마다 본 표를 되찾아 식은
  캐시에서 13배 느리다 — sha256 이 본문 뒤 열이다) 키 · sha256 · 수집 시각 · rowid 만 작은 sqlite 로 옮긴다.
  스냅샷마다 하나이고 8표가 같이 쓴다. rowid 는 같은 스냅샷 안에서 본문을 찾는 데만 쓴다.
- 조각 지문: 그 수집일 행의 (cmp_cd, ep, pkey, sha256, fetched_at, 남김 여부)를 PK 순서로 넣은 sha256.
  접는 표의 남김 여부는 `fold.fold_consecutive` 를 본문 없는 blob 으로 불러 얻는다(판정 식은 그 함수 한 곳).
  앞 날짜에 blob 이 끼어들어 뒤 날짜의 접기가 바뀌면 뒤 날짜의 지문이 바뀐다.
- 재사용 계획(`plan`): 앞 판의 조각 기록(`_slices.json`)과 지금 원장을 견줘 이을 조각 · 다시 지을 수집일 ·
  재검증 표본을 정한다. 판정 불가 · 환경 변화는 전 수집일을 짓는다(= 지금의 전체 빌드와 같은 비용).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
from array import array
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from enum import Enum
from itertools import groupby
from pathlib import Path

import duckdb

from . import fold, model
from .model import RULES_VERSION, BlobSource
from .parsers import RawBlob
from .snapshot import Snapshot

OFF_FILE = "SLICE_OFF"          # `<stage_root>/SLICE_OFF` 가 있으면 조각 길을 타지 않는다(코드 · 크론 변경 없음)
RECORD_FILE = "_slices.json"    # `v=<build_id>/_slices.json`
SLICE_FORMAT = 1                # 조각 기록 · 파일 배치의 형식 판 — 바꾸면 전 수집일을 다시 짓는다.
#                                 파서가 지표 키를 더하는 변경도 올린다(이은 조각 기록에 그 키가 없어 표 합이 덜 세어진다)
SCAN_DIR = "wise_scan"          # `<stage_root>/_tmp/wise_scan/<snapshot_id>.sqlite`
VERIFY_NORMAL = 1               # 매 빌드 다시 지어 대조하는 지난 조각 수
VERIFY_AFTER_CODE_CHANGE = 10   # stage 코드가 바뀐 뒤 첫 빌드
ALL = "*"                       # `SlicePlan.reasons` 에서 전 수집일을 짓는 사유의 키
RECORD_UNREADABLE = "record_unreadable"    # 전 수집일 사유 — 앞 판 조각 기록이 깨졌다(무결성으로 알린다)
FILE_MISSING = "file_missing"   # 수집일 사유 — 앞 판 조각 파일이 없거나 크기가 기록과 다르다(무결성으로 알린다)
_ISO_DATE = re.compile(r"\A[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")      # ASCII 숫자만 · 꼬리 개행 불가
# 캐시 표는 원장 표와 같은 이름 · 같은 열 이름이다(본문만 없다) — `fold.input_fingerprint` 를 그대로 캐시에 돌린다
_SCAN_DDL = ('CREATE TABLE "{table}" (cmp_cd TEXT NOT NULL, ep TEXT NOT NULL, pkey TEXT NOT NULL, '
             "fetched_date TEXT NOT NULL, sha256 TEXT NOT NULL, fetched_at TEXT NOT NULL, "
             "src_rowid INTEGER NOT NULL, PRIMARY KEY (cmp_cd, ep, pkey, fetched_date)) WITHOUT ROWID")


# ── 원장 훑기 ──────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True, eq=False)
class LedgerSlice:
    """원장의 수집일 하나."""
    key: str                    # fetched_date 원문
    fingerprint: str
    n_ledger_blobs: int         # 그 수집일의 원장 blob 수(접힌 것 포함)
    rowids: Sequence[int]       # 읽을 blob 의 원장 rowid — 접는 표는 남긴 것만
    n_folded: dict[str, int]    # 'ep:pkey' → 접힌 수(접는 표만, 0 인 라벨 포함)


@dataclass(frozen=True, eq=False)
class LedgerScan:
    slices: dict[str, LedgerSlice]              # 수집일 오름차순
    companies: tuple[str, ...]
    last_date: dict[fold.Unit, str]             # 단위 → 원장 마지막 수집일(접는 표만 — n_keys_stale 입력)
    table_fingerprint: str | None               # 접는 표만 — `fold.input_fingerprint` 와 같은 값
    bad_dates: tuple[str, ...]                  # `YYYY-MM-DD` 꼴이 아닌 fetched_date 값


def scan_cache(snap: Snapshot, stage_root: Path, db: str = "wise", table: str = "ws_raw") -> Path:
    """그 스냅샷의 훑기 캐시 경로. 없으면 원장을 rowid 순서로 한 번 읽어 만든다."""
    root = stage_root / "_tmp" / SCAN_DIR
    path = root / f"{snap.snapshot_id}.sqlite"
    src = snap.files[db].path.absolute()
    origin = (str(src), src.stat().st_size, src.stat().st_mtime_ns)
    if path.exists():
        if _cache_origin(path) == origin:
            return path
        path.unlink()           # 같은 id 의 다른 스냅샷(재연 · 손 빌드) — id 만 믿으면 다른 원장의 훑기를 쓴다
    root.mkdir(parents=True, exist_ok=True)
    for old in root.glob("*.sqlite*"):          # 스냅샷이 사라진 캐시 · 죽은 실행의 임시 파일
        if not (snap.dir.parent / old.name.split(".sqlite")[0]).is_dir():
            old.unlink(missing_ok=True)
    tmp = root / f"{snap.snapshot_id}.sqlite.tmp{os.getpid()}"
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp.absolute().as_uri(), uri=True)
    try:
        con.execute(_SCAN_DDL.format(table=table))
        con.execute("CREATE TABLE _scan_origin (src_path TEXT, src_bytes INTEGER, src_mtime_ns INTEGER)")
        con.execute("INSERT INTO _scan_origin VALUES (?, ?, ?)", origin)
        con.execute("ATTACH DATABASE ? AS src", (src.as_uri() + "?mode=ro",))
        # NOT INDEXED = rowid 순서 순차 읽기. ORDER BY 는 캐시 표(PK 순서)에 차례로 넣기 위한 정렬이다
        con.execute(f'INSERT INTO main."{table}" '
                    "SELECT cmp_cd, ep, pkey, fetched_date, sha256, fetched_at, rowid "
                    f'FROM src."{table}" NOT INDEXED ORDER BY cmp_cd, ep, pkey, fetched_date')
        con.commit()
        con.execute("DETACH DATABASE src")
    finally:
        con.close()
    os.replace(tmp, path)
    return path


def _cache_origin(cache: Path) -> tuple[str, int, int] | None:
    """캐시가 적어 둔 출처(원장 파일 경로 · 크기 · mtime). 못 읽으면 None — 다시 만든다."""
    try:
        con = sqlite3.connect(cache.absolute().as_uri() + "?mode=ro", uri=True)
        try:
            row = con.execute("SELECT src_path, src_bytes, src_mtime_ns FROM _scan_origin").fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    return None if row is None else (str(row[0]), int(row[1]), int(row[2]))


@dataclass
class _Acc:
    h: hashlib._Hash = field(default_factory=hashlib.sha256)
    n: int = 0
    rowids: array[int] = field(default_factory=lambda: array("q"))
    folded: dict[str, int] = field(default_factory=dict)


def scan_table(cache: Path, bs: BlobSource) -> LedgerScan:
    """훑기 캐시에서 그 표(`bs.eps`)의 수집일별 지문 · 읽을 rowid · 접기 계수를 낸다."""
    eps = list(bs.eps)
    accs: dict[str, _Acc] = {}
    companies: list[str] = []
    last_date: dict[fold.Unit, str] = {}
    con = sqlite3.connect(cache.absolute().as_uri() + "?mode=ro", uri=True)
    try:
        # 접는 표의 표 지문(아침 재사용 7-3 판정 ⑤ 의 기록) — 식은 fold.input_fingerprint 한 곳이다
        table_fingerprint = fold.input_fingerprint(con, bs) if bs.fold_consecutive else None
        cur = con.execute(
            f'SELECT cmp_cd, ep, pkey, fetched_date, sha256, fetched_at, src_rowid FROM "{bs.table}" '
            f"WHERE ep IN ({', '.join('?' * len(eps))}) ORDER BY cmp_cd, ep, pkey, fetched_date", eps)
        for cmp_cd, rows in groupby(cur, key=lambda r: r[0]):
            chunk = [tuple(str(v) for v in r[:6]) + (int(r[6]),) for r in rows]
            companies.append(str(cmp_cd))
            kept: set[tuple[str, str, str]] | None = None
            if bs.fold_consecutive:
                folded = fold.fold_consecutive(
                    RawBlob(r[0], r[1], r[2], r[3], b"", r[5], r[4]) for r in chunk)
                kept = {(b.ep, b.pkey, b.fetched_date) for b in folded.kept}
                last_date.update(folded.last_date)
            for cmp, ep, pkey, day, sha, at, rowid in chunk:
                keep = kept is None or (ep, pkey, day) in kept
                acc = accs.setdefault(day, _Acc())
                acc.h.update(f"{cmp}\t{ep}\t{pkey}\t{sha}\t{at}\t{'1' if keep else '0'}\n".encode())
                acc.n += 1
                if keep:
                    acc.rowids.append(rowid)
                if kept is not None:
                    label = fold.unit_label(ep, pkey)
                    acc.folded[label] = acc.folded.get(label, 0) + (0 if keep else 1)
    finally:
        con.close()
    return LedgerScan(
        slices={d: LedgerSlice(d, a.h.hexdigest(), a.n, a.rowids, dict(sorted(a.folded.items())))
                for d, a in sorted(accs.items())},
        companies=tuple(companies), last_date=last_date,
        table_fingerprint=table_fingerprint,
        bad_dates=tuple(sorted(d for d in accs if not is_iso_date(d))))


def is_iso_date(value: str) -> bool:
    """원문이 `YYYY-MM-DD` 꼴의 **실재하는 날짜**인가. 아니면 캐스팅 결과가 다른 수집일과 겹치거나 NULL 이 되어
    같은 날 접기 창(자연키 + observed_date)이 조각을 넘는다 — 그런 원장은 조각으로 나누지 않는다."""
    if not _ISO_DATE.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


# ── 조각 기록 ──────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class SliceHeader:
    """조각 전체가 기대는 환경 — 하나라도 다르면 전 수집일을 다시 짓는다(코드 해시만 재검증 표본을 늘린다)."""
    format: int
    duckdb: str                 # `hash()` · 캐스팅 표기가 판에 묶인다
    python: str                 # major.minor — 문자열 정규화(unicodedata)가 판에 묶인다
    code_hash: str              # `stage_code_hash()`
    rules_version: str


@dataclass(frozen=True)
class SliceRecord:
    """커밋된 조각 하나 — 이을 때 다시 재지 않는 값을 전부 싣는다."""
    key: str                    # fetched_date
    fingerprint: str            # 지을 때의 원장 지문
    file: str | None            # 판 폴더 기준 상대 경로 `year=YYYY/s_<key>.parquet` — 산출 0행이면 None
    file_bytes: int | None
    reject_file: str | None     # `_reject/s_<key>.parquet` — 격리 행이 없으면 None
    n_rows: int
    row_xor: int                # 행 해시의 XOR(build._content_hash 와 같은 식) — 0행이면 0
    n_src: int
    n_dedup: int                # 같은 날 접기를 포함한 값(build_table 의 n_dedup 정의 그대로)
    n_dedup_same_day: int
    n_reject: int
    n_partial: int              # G2 — 캐스팅 실패 열이 있는 산출 행
    n_oor_rows: int             # G7 — 범위 밖으로 격리된 행
    n_oor_cells: int            # G7 — 범위 밖이라 NULL 이 된 칸
    parse_metrics: dict[str, object]
    max_observed_date: str | None
    year_utc: int               # 지은 UTC 연도 — G7 범위 상한이 여기 묶인다
    built_by: str               # 이 조각을 실제로 지은 build_id
    verified_by: str            # 마지막으로 다시 지어 대조한 build_id


class RecordStatus(Enum):
    OK = "ok"
    MISSING = "missing"             # 앞 판이 조각 판이 아니다(첫 실행 · 일반 빌드 다음)
    UNREADABLE = "unreadable"


@dataclass(frozen=True)
class RecordLoad:
    status: RecordStatus
    header: SliceHeader | None
    records: dict[str, SliceRecord]
    detail: str | None

    @property
    def ok(self) -> bool:
        return self.status is RecordStatus.OK


def stage_code_hash() -> str:
    """`src/stage/` 바로 아래 `*.py` 를 이름순으로, 파일 바이트 그대로 넣은 sha256."""
    h = hashlib.sha256()
    for f in sorted(Path(__file__).parent.glob("*.py"), key=lambda p: p.name):
        h.update(f.name.encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def current_header() -> SliceHeader:
    return SliceHeader(format=SLICE_FORMAT, duckdb=duckdb.__version__,
                       python=f"{sys.version_info.major}.{sys.version_info.minor}",
                       code_hash=stage_code_hash(), rules_version=RULES_VERSION)


def write_record(build_dir: Path, header: SliceHeader, records: Sequence[SliceRecord]) -> None:
    body = {"header": asdict(header), "slices": [asdict(r) for r in sorted(records, key=lambda r: r.key)]}
    (build_dir / RECORD_FILE).write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")


def load_record(build_dir: Path) -> RecordLoad:
    path = build_dir / RECORD_FILE
    if not path.exists():
        return RecordLoad(RecordStatus.MISSING, None, {}, None)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        header = SliceHeader(**raw["header"])
        records = {str(r["key"]): SliceRecord(**r) for r in raw["slices"]}
    except (OSError, ValueError, KeyError, TypeError) as e:
        return RecordLoad(RecordStatus.UNREADABLE, None, {},
                          f"slice record unreadable — path={path} error={type(e).__name__}: {e}")
    return RecordLoad(RecordStatus.OK, header, records, None)


# ── 재사용 계획 ────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class SlicePlan:
    reuse: tuple[SliceRecord, ...]      # 앞 판 파일을 이을 조각
    rebuild: tuple[str, ...]            # 다시 지을 수집일(재검증 표본 포함)
    verify: tuple[str, ...]             # rebuild 중 결과가 기록과 같아야 하는 수집일
    all_dates: bool                     # 전 수집일을 짓는다(재사용 0)
    reasons: dict[str, str]             # 수집일 → 다시 짓는 사유. 전 수집일이면 `ALL` 키


def _all_dates_reason(prev: RecordLoad, header: SliceHeader, year_utc: int, table: str) -> str | None:
    if not prev.ok or prev.header is None:
        return ("no_record" if prev.status is RecordStatus.MISSING
                else f"{RECORD_UNREADABLE} {prev.detail or ''}".rstrip())
    h = prev.header
    for name, was, now in (("format", h.format, header.format), ("duckdb", h.duckdb, header.duckdb),
                           ("python", h.python, header.python)):
        if was != now:
            return f"{name} {was}->{now}"
    scope = model.changed_between(h.rules_version, header.rules_version)
    if scope is None or table in scope:
        return f"rules {h.rules_version}->{header.rules_version}"
    back = [r.key for r in prev.records.values() if r.year_utc > year_utc]
    if back:
        return f"clock_back year_utc={year_utc} built={back[0]}"
    return None


def _file_ok(prev_dir: Path | None, rec: SliceRecord) -> bool:
    """행이 있는 조각은 기록된 파일이 앞 판에 같은 크기로 있어야 잇는다. 0행 조각은 파일 없음이 정상이다."""
    if prev_dir is None:
        return rec.file is None and rec.reject_file is None and rec.n_rows == 0
    if (rec.file is None) != (rec.n_rows == 0):
        return False
    if rec.file is not None:
        f = prev_dir / rec.file
        if not f.is_file() or f.stat().st_size != rec.file_bytes:
            return False
    return rec.reject_file is None or (prev_dir / rec.reject_file).is_file()


def plan(scan: LedgerScan, prev: RecordLoad, header: SliceHeader, prev_dir: Path | None,
         year_utc: int, table: str) -> SlicePlan:
    """지금 원장(`scan`)과 앞 판 조각 기록(`prev`)으로 이을 조각 · 다시 지을 수집일 · 재검증 표본을 정한다."""
    days = tuple(scan.slices)
    whole = _all_dates_reason(prev, header, year_utc, table)
    if whole is not None or prev.header is None:
        return SlicePlan((), days, (), True, {ALL: whole or "no_record"})
    reasons: dict[str, str] = {}
    keep: list[SliceRecord] = []
    for day, sl in scan.slices.items():
        rec = prev.records.get(day)
        if rec is None:
            reasons[day] = "new"
        elif rec.fingerprint != sl.fingerprint:
            reasons[day] = "ledger_changed"
        elif year_utc > rec.year_utc and rec.n_oor_rows + rec.n_oor_cells > 0:
            reasons[day] = "year_range"         # 범위 상한이 늘어 격리됐던 행 · 칸이 풀릴 수 있다
        elif not _file_ok(prev_dir, rec):
            reasons[day] = FILE_MISSING
        else:
            keep.append(rec)
    k = VERIFY_AFTER_CODE_CHANGE if prev.header.code_hash != header.code_hash else VERIFY_NORMAL
    epoch = datetime.min.replace(tzinfo=UTC)
    oldest = sorted(keep, key=lambda r: (model.build_id_time(r.verified_by) or epoch, r.key))[:k]
    verify = tuple(sorted(r.key for r in oldest))
    for day in verify:
        reasons[day] = "verify"
    return SlicePlan(reuse=tuple(r for r in keep if r.key not in verify),
                     rebuild=tuple(d for d in days if d in reasons), verify=verify, all_dates=False,
                     reasons=reasons)

