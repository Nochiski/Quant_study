"""scripts/macro_stage.sh — 저녁에 혼자 도는 매크로 stage 빌드(N-100).

HOME 을 임시 폴더로 바꿔 `~/quant-ledger` 에 진짜 스크립트를 두고, 원장은 `macro_fake` 로 채워 6표를 실제로 짓는다.
`date`(KST 시각) · `flock`(맥에 없다) · `notify.sh` 만 대역이라 운영 락 · 알림 기록 · 서버 경로를 건드리지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import macro_fake as fake
import pytest
from macro import ecos, kis_ovs, krx_drv, store
from stage import rules_macro

DB_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = DB_ROOT / "scripts" / "macro_stage.sh"
SIX = {t.name for t in rules_macro.TABLES}
LEDGER_TABLES = {t.sources[0].table for t in rules_macro.TABLES}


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


def _ledger(root: Path, *, unit: str = "연%", days: tuple[str, ...] = ("20261118", fake.BAS_DD)) -> None:
    """수집기 저장 함수로 채운 원장. 날마다 6표에 행이 는다."""
    con = store.connect(root / "data/raw/macro.db")
    ctx = store.start_run(con, backfill=False, args="test", clock=fake.clock())
    at = "2026-11-20T00:10:00Z"
    with con:
        for day in days:
            opt = [{**r, "PROD_NM": "코스닥150 위클리(목) 옵션"} if i >= 4 else r for i, r in enumerate(fake.opt_rows(day))]
            for table, rows in ((krx_drv.FUT, fake.fut_rows(day)), (krx_drv.OPT, opt), (krx_drv.IDX, fake.idx_rows(day))):
                store.store_snapshot(con, table, day, rows, ctx=ctx, fetched_at=at, backfill=False)
            store.log(con, ctx, source="krx_drv", series="drv/fut_bydd_trd", req_from=day, req_to=day,
                      n_calls=1, n_rows=6, n_new=6, status="ok", backfill=False)
        store.store_versions(con, ecos.TABLE, "817Y002/D/010200000",
                             [{**fake.ecos_row("817Y002", ("010200000",), d, "3.1"), "UNIT_NAME": unit} for d in days],
                             ctx=ctx, req_from="20261101", req_to="20261120", fetched_at=at, backfill=False)
        store.store_versions(con, kis_ovs.TABLE, "N/FAKE", [fake.kis_row(d, "10.5") for d in days],
                             ctx=ctx, req_from="20261101", req_to="20261120", fetched_at=at, backfill=False)
    con.close()


def _sql(root: Path, *statements: str) -> None:
    con = sqlite3.connect(root / "data/raw/macro.db")
    for s in statements:
        con.execute(s)
    con.commit()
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


def _n_rows(root: Path) -> dict[str, int]:
    out = {}
    for p in (root / "data/macro_db/stage").glob("*/MANIFEST.json"):
        m = json.loads(p.read_text(encoding="utf-8"))
        out[p.parent.name] = next(b["n_rows"] for b in m["builds"] if b["build_id"] == m["current_build"])
    return out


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


def test_only_the_option_table_is_built_with_a_lower_memory_limit(root: Path) -> None:
    """옵션 표는 4GB 상한이면 실제로 4.6GB 까지 쓴다 — 저녁에 다른 작업과 겹치면 서버 메모리가 모자란다."""
    _ledger(root)
    _exe(root / ".venv/bin/python", f'echo "$*" >> args.txt\nexec "{sys.executable}" "$@"\n')
    assert _run(root).rc == 0
    args = (root / "args.txt").read_text(encoding="utf-8")
    limit = dict(re.findall(r"--table (\S+) .*--memory-limit (\S+)", args))
    assert limit == {t: "2GB" if t == "stg_macro_opt_daily" else "4GB" for t in SIX}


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
    _sql(root, "UPDATE kis_ovs_daily_chartprice SET stck_bsop_date = '20261399' WHERE stck_bsop_date = '20261118'")
    r = _run(root)
    assert r.rc == 0, r.out
    assert [n.split("|")[:2] for n in r.notify] == [["warn", "macro stage 버린 행 있음"]]
    assert "stg_macro_kis_ovs" in r.notify[0] and "stg_macro_ecos" not in r.notify[0]


# ── 줄어든 원장 — 덧붙이기만 하는 원장의 행이 준 것은 원장이 잘못된 것이다 ──────────────
def _recreated(root: Path) -> None:
    (root / "data/raw/macro.db").unlink()
    _ledger(root, days=(fake.BAS_DD,))


def _older_backup(root: Path) -> None:
    (root / "data/raw/macro.db").unlink()
    _ledger(root, days=("20261118",))


def _emptied(root: Path) -> None:
    _sql(root, *(f"DELETE FROM {t}" for t in LEDGER_TABLES))


def _unreadable_dates(root: Path) -> None:
    _sql(root, "UPDATE kis_ovs_daily_chartprice SET stck_bsop_date = substr(stck_bsop_date, 7, 2) || '.11.2026'")


@pytest.mark.parametrize(("damage", "hit"), [
    (_recreated, SIX), (_older_backup, SIX), (_emptied, SIX), (_unreadable_dates, {"stg_macro_kis_ovs"})])
def test_a_shrunken_ledger_never_replaces_the_last_whole_build(
        root: Path, damage: Callable[[Path], None], hit: set[str]) -> None:
    """판본은 3개만 남는다 — 줄어든 판본이 서면 세 번 만에 온전한 판본이 모두 밀려난다."""
    _ledger(root)
    assert _run(root).rc == 0
    whole, n_whole = _current(root), _n_rows(root)
    damage(root)
    for _ in range(3):
        r = _run(root)
        assert r.rc == 1, r.out
        assert [n.split("|")[:2] for n in r.notify] == [["warn", "macro stage 일부 못 지음"]]
        now, n_now = _current(root), _n_rows(root)
        assert {t for t in SIX if now[t] == whole[t]} == hit
        assert {t: n_now[t] for t in hit} == {t: n_whole[t] for t in hit}
        for t in hit:
            assert re.search(rf"{t}\(rc=1 · 행 {n_whole[t]} → \d+\)", r.notify[0]), r.notify[0]


def test_the_first_build_only_refuses_an_empty_table(root: Path) -> None:
    _ledger(root)
    _sql(root, "DELETE FROM kis_ovs_daily_chartprice")
    r = _run(root)
    assert r.rc == 1
    assert "stg_macro_kis_ovs(rc=1 · 행 없음 → 0)" in r.notify[0]
    assert set(_current(root)) == SIX - {"stg_macro_kis_ovs"}


def test_moving_the_old_build_away_accepts_a_ledger_that_was_cut_on_purpose(root: Path) -> None:
    _ledger(root)
    assert _run(root).rc == 0
    _recreated(root)
    shutil.move(root / "data/macro_db/stage", root / "data/macro_db/stage_old")
    r = _run(root)
    assert (r.rc, r.notify) == (0, []), r.out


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


def test_a_table_cut_at_the_deadline_leaves_no_temporary_files(root: Path) -> None:
    """옵션 표가 돌다 끊기면 넘친 임시 파일이 남는다 — 다음 저녁까지 두지 않는다."""
    _ledger(root)
    _exe(root / ".venv/bin/python", f"""case "$*" in *stg_macro_opt_daily*)
  mkdir -p data/macro_db/stage/_tmp/spill && echo x > data/macro_db/stage/_tmp/spill/block; exec sleep 60 ;; esac
exec "{sys.executable}" "$@"
""")
    _exe(root / "bin/date", 'if [ -d data/macro_db/stage/stg_macro_fut_daily ]; then echo "17 49 58"; '
                            'else echo "17 30 00"; fi\n')
    r = _run(root)
    assert r.rc == 1
    assert "stg_macro_opt_daily(rc=124" in r.notify[0]
    assert set(_current(root)) == SIX - {"stg_macro_opt_daily"}
    assert not (root / "data/macro_db/stage/_tmp").exists()


def test_temporary_files_left_by_a_killed_run_are_cleared(root: Path) -> None:
    _ledger(root)
    left = root / "data/macro_db/stage/_tmp/old"
    left.mkdir(parents=True)
    _exe(root / ".venv/bin/python", f'[ ! -e data/macro_db/stage/_tmp/old ] || touch saw_old\nexec "{sys.executable}" "$@"\n')
    assert _run(root).rc == 0
    assert not (root / "saw_old").exists()                  # 짓기 전에 치웠다
    assert not (root / "data/macro_db/stage/_tmp").exists()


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
