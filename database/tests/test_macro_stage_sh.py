"""scripts/macro_stage.sh — 저녁에 혼자 도는 매크로 stage 빌드(N-100).

HOME 을 임시 폴더로 바꿔 `~/quant-ledger` 에 진짜 스크립트를 두고, 원장은 `macro_fake` 로 채워 6표를 실제로 짓는다.
`date`(KST 시각) · `flock`(맥에 없다) · `notify.sh` 만 대역이라 운영 락 · 알림 기록 · 서버 경로를 건드리지 않는다.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import macro_fake as fake
import pytest
from macro import ecos, kis_ovs, krx_drv, store
from stage import rules_macro

DB_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = DB_ROOT / "scripts" / "macro_stage.sh"
SIX = {t.name for t in rules_macro.TABLES}


class Run(NamedTuple):
    rc: int
    out: str
    notify: list[str]   # 줄마다 "등급|제목|본문"


def _exe(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / "quant-ledger"
    (r / "scripts").mkdir(parents=True)
    (r / "data" / "raw").mkdir(parents=True)
    shutil.copy(SCRIPT, r / "scripts" / SCRIPT.name)
    (r / "src").symlink_to(DB_ROOT / "src")
    _exe(r / ".venv/bin/python", f'exec "{sys.executable}" "$@"\n')
    _exe(r / "scripts/notify.sh", 'echo "$1|$2|$3" >> notify.txt\n')
    _exe(r / "bin/flock", 'exit "${FLOCK_RC:-0}"\n')
    _exe(r / "bin/date", 'echo "$FAKE_KST"\n')
    return r


def _ledger(root: Path, *, unit: str = "연%") -> None:
    con = store.connect(root / "data/raw/macro.db")
    ctx = store.start_run(con, backfill=False, args="test", clock=fake.clock())
    at = "2026-11-20T00:10:00Z"
    opt = [{**r, "PROD_NM": "코스닥150 위클리(목) 옵션"} if i >= 4 else r for i, r in enumerate(fake.opt_rows())]
    with con:
        for table, rows in ((krx_drv.FUT, fake.fut_rows()), (krx_drv.OPT, opt), (krx_drv.IDX, fake.idx_rows())):
            store.store_snapshot(con, table, fake.BAS_DD, rows, ctx=ctx, fetched_at=at, backfill=False)
        store.store_versions(con, ecos.TABLE, "817Y002/D/010200000",
                             [{**fake.ecos_row("817Y002", ("010200000",), "20261119", "3.1"), "UNIT_NAME": unit}],
                             ctx=ctx, req_from="20261101", req_to="20261120", fetched_at=at, backfill=False)
        store.store_versions(con, kis_ovs.TABLE, "N/FAKE", [fake.kis_row("20261119", "10.5")],
                             ctx=ctx, req_from="20261101", req_to="20261120", fetched_at=at, backfill=False)
        store.log(con, ctx, source="krx_drv", series="drv/fut_bydd_trd", req_from="20261119", req_to="20261119",
                  n_calls=1, n_rows=6, n_new=6, status="ok", backfill=False)
    con.close()


def _run(root: Path, kst: str = "17 30 00", flock_rc: int = 0) -> Run:
    env = dict(os.environ, HOME=str(root.parent), PATH=f"{root / 'bin'}:{os.environ['PATH']}", FAKE_KST=kst,
               FLOCK_RC=str(flock_rc), QL_BUILD_LOCK_FILE=str(root / "build.lock"))
    note = root / "notify.txt"
    note.unlink(missing_ok=True)
    p = subprocess.run(["bash", str(root / "scripts" / SCRIPT.name)], env=env, capture_output=True, text=True,
                       timeout=120, check=False)
    return Run(p.returncode, p.stdout + p.stderr,
               note.read_text(encoding="utf-8").splitlines() if note.exists() else [])


def _current(root: Path) -> dict[str, str]:
    return {p.parent.name: json.loads(p.read_text(encoding="utf-8"))["current_build"]
            for p in (root / "data/macro_db/stage").glob("*/MANIFEST.json")}


def test_builds_the_six_tables_away_from_the_research_roots_and_keeps_one_snapshot(root: Path) -> None:
    _ledger(root)
    first = _run(root)
    assert (first.rc, first.notify) == (0, []), first.out
    before = _current(root)
    assert set(before) == SIX
    assert all(b.startswith("e_") for b in before.values())
    leftover = root / "data/macro_db/snapshots/snap_20260101T000000Z"     # 앞날 실행의 스냅샷
    leftover.mkdir()
    os.utime(leftover, (0, 0))
    second = _run(root)
    assert second.rc == 0, second.out
    assert all(_current(root)[t] != before[t] for t in SIX)
    assert not leftover.exists()
    assert len(list((root / "data/macro_db/snapshots").glob("snap_*"))) == 1
    assert sorted(p.name for p in (root / "data").iterdir()) == ["macro_db", "raw"]


def test_one_failing_table_keeps_its_old_build_and_the_others_move_on(root: Path) -> None:
    _ledger(root)
    assert _run(root).rc == 0
    before = _current(root)
    (root / "data/raw/macro.db").unlink()
    _ledger(root, unit="%p")
    r = _run(root)
    assert r.rc == 1
    after = _current(root)
    assert {t for t in SIX if after[t] == before[t]} == {"stg_macro_ecos"}
    assert [n.split("|")[:2] for n in r.notify] == [["warn", "macro stage 일부 못 지음"]]
    assert "stg_macro_ecos(rc=1)" in r.notify[0]


def test_a_row_set_aside_by_the_rules_is_reported_even_though_the_build_stands(root: Path) -> None:
    _ledger(root)
    con = sqlite3.connect(root / "data/raw/macro.db")
    con.execute("UPDATE kis_ovs_daily_chartprice SET stck_bsop_date = '20261399'")
    con.commit()
    con.close()
    r = _run(root)
    assert r.rc == 0, r.out
    assert [n.split("|")[:2] for n in r.notify] == [["warn", "macro stage 버린 행 있음"]]
    assert "stg_macro_kis_ovs" in r.notify[0] and "stg_macro_ecos" not in r.notify[0]


@pytest.mark.parametrize(("kst", "flock_rc"), [
    ("17 50 00", 0), ("18 05 00", 0), ("08 09 09", 0),     # 아침 · 저녁 체인 시간에는 빌드 락을 잡지 않는다
    ("17 30 00", 1),                                        # 다른 빌드가 락을 쥐고 있다
])
def test_skips_instead_of_getting_in_the_way_of_other_chains(root: Path, kst: str, flock_rc: int) -> None:
    _ledger(root)
    r = _run(root, kst, flock_rc)
    assert r.rc == 3, r.out
    assert [n.split("|")[:2] for n in r.notify] == [["warn", "macro stage 건너뜀"]]
    assert not (root / "data/macro_db").exists()


def test_a_step_still_running_at_the_deadline_is_cut(root: Path) -> None:
    _ledger(root)
    _exe(root / ".venv/bin/python", "exec sleep 60\n")
    r = _run(root, "17 49 59")
    assert r.rc == 1
    assert "rc=124" in r.notify[0]


@pytest.mark.parametrize("content", [None, b"", b"not a database"])
def test_a_missing_or_broken_ledger_is_a_failure_and_is_not_recreated(root: Path, content: bytes | None) -> None:
    db = root / "data/raw/macro.db"
    if content is not None:
        db.write_bytes(content)
    r = _run(root)
    assert r.rc == 1
    assert [n.split("|")[:2] for n in r.notify] == [["warn", "macro stage 실패"]]
    assert (db.read_bytes() if db.exists() else None) == content
    assert _current(root) == {}
