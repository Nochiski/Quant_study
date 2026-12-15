"""MANIFEST.json — 테이블당 1개. 포인터 1회 원자 교체 + 구버전 GC (§2).

os.replace 는 파일에만 원자적이므로 디렉토리가 아니라 MANIFEST.json 을 바꾼다.

equity 층이 이 모듈의 `BuildRecord`·`load`·`commit`(그리고 `gates.GateResult`·`GateStatus`,
`baseline.write`)을 import 한다 — 시그니처를 바꾸면 equity 세션에 통지한다 (2026-09-05 합의).
"""
from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .model import basis_of_build_id

KEEP_DEFAULT = 3


@dataclass(frozen=True)
class BuildRecord:
    build_id: str
    snapshot_id: str
    rules_version: str
    built_at_utc: str
    n_rows: int
    content_hash: str
    partitions: list[dict[str, object]] = field(default_factory=list)
    gates: list[dict[str, object]] = field(default_factory=list)
    # equity 층 전용: 입력 stage 테이블 → 고정한 build_id. stage 빌드는 빈 dict (EQUITY_WORKFLOW §1)
    inputs: dict[str, str] = field(default_factory=dict)
    # 저녁 잠정판 evening · 아침 확정판 morning · 그 밖 manual (플랜 v2 Task B.1).
    # 비워 두면 빌드 id 접두어에서 채운다 — 필드가 없는 구 레코드도 같은 규칙으로 읽힌다.
    basis: str = ""
    # 이 판이 담은 **최신 사실·최신 관측**의 날짜(ISO). 건전성 C6 의 판정 입력이다 (DEFECT-B01).
    # 기본값 None = 안 싣던 옛 판 또는 축이 없는 표 → C6 는 판정하지 않고 사유를 남긴다.
    max_available_date: str | None = None
    max_observed_date: str | None = None
    # 묶음 7-3 아침 재사용(stage/reuse.py) — 선택 필드, 기본 None(equity·옛 판은 비워 둔다).
    # reused_from = 하드링크로 다시 커밋한 저녁 판 build_id · input_fingerprint = 원장 내용 지문(재사용 표만)
    # · code_rev = 빌드한 코드의 배포 rev(코드 루트 `DEPLOYED.json` — `reuse.deployed_rev`, 없으면 None)
    reused_from: str | None = None
    input_fingerprint: str | None = None
    code_rev: str | None = None

    def __post_init__(self) -> None:
        if not self.basis:
            # frozen dataclass 의 표준 관용구 — 파생 필드를 생성 시점에 한 번만 채운다
            object.__setattr__(self, "basis", basis_of_build_id(self.build_id))


@dataclass
class Manifest:
    table: str
    current_build: str | None = None
    keep: int = KEEP_DEFAULT
    builds: list[BuildRecord] = field(default_factory=list)


_RECORD_FIELDS = frozenset(f.name for f in fields(BuildRecord))


def load(path: Path) -> Manifest:
    if not path.exists():
        return Manifest(table=path.parent.name)
    raw = json.loads(path.read_text(encoding="utf-8"))
    # 모르는 키는 버린다 — 새 코드가 쓴 MANIFEST(max_available_date 등)를 옛 코드로 되돌려 읽어도
    # TypeError 로 전 경로가 죽지 않게(리뷰 REC-4). 필드 추가가 양방향으로 안전해진다.
    return Manifest(table=raw["table"], current_build=raw.get("current_build"),
                    keep=int(raw.get("keep", KEEP_DEFAULT)),
                    builds=[BuildRecord(**{k: v for k, v in b.items() if k in _RECORD_FIELDS})
                            for b in raw.get("builds", [])])


def current_parquet_sql(table_root: Path) -> str:
    """현재 판의 채택 parquet 를 `read_parquet` 인자(SQL 리스트)로 — `partitions[].path` 마다 `*.parquet`
    (STAGE_HANDOFF §1 읽기 계약). 판 폴더를 `**` 로 읽으면 `_reject/`(격리 행, 원문 TEXT)가 섞인다(TECH_DEBT B-82).
    커밋한 판이 없거나 채택 행이 없으면 FileNotFoundError — whole 표는 빈 판도 partitions 한 줄(n_rows 0)을 남긴다
    (n_rows 가 없는 옛 기록은 행이 있는 것으로 본다)."""
    m = load(table_root / "MANIFEST.json")
    rec = next((b for b in m.builds if b.build_id == m.current_build), None)
    parts = [p for p in (rec.partitions if rec else []) if int(str(p.get("n_rows", 1))) > 0]
    if not parts:
        raise FileNotFoundError(f"no committed build with accepted rows — build it first: table={m.table} "
                                f"(root={table_root})")
    paths = (str(table_root / str(p["path"]) / "*.parquet").replace("'", "''") for p in parts)
    return "[" + ", ".join(f"'{x}'" for x in paths) + "]"


def _write_atomic(path: Path, m: Manifest) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(asdict(m), ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)   # 파일 교체 — 여기가 유일한 포인터 전환 지점


def commit(table_root: Path, record: BuildRecord, keep: int = KEEP_DEFAULT) -> Manifest:
    """`v=<build_id>` 디렉토리가 완성된 뒤 호출. 포인터 전환 후 keep 개 밖의 구버전을 지운다."""
    path = table_root / "MANIFEST.json"
    m = load(path)
    m.table = table_root.name
    m.keep = keep
    m.builds = [b for b in m.builds if b.build_id != record.build_id] + [record]
    m.current_build = record.build_id
    stale = m.builds[:-keep] if len(m.builds) > keep else []
    m.builds = m.builds[-keep:]
    _write_atomic(path, m)
    for b in stale:
        d = table_root / f"v={b.build_id}"
        if d.exists():
            shutil.rmtree(d)
    return m
