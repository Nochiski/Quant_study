"""scripts/backup_raw.sh — 점수 경로 밖 원장(`macro.db` · `kis_extra.db` · `kiwoom_unified.db`)이 없거나 쓰는 중이거나 깨져도 기존 원장 백업이 끝까지 가는가(N-78 G6 · N-90 · N-130).

HOME 을 임시 폴더로 바꿔 진짜 스크립트와 진짜 `sqlite3 .backup` 을 돌린다. `scripts/notify.sh` 는 "등급|제목" 을 적는 대역이고,
`df`(여유 공간은 실행 기계에 따라 다르다)와 맥에 없을 수 있는 `timeout` 은 PATH 대역이다.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest
from macro import collect
from macro_fake import clock, make_krx_ledger

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "backup_raw.sh"
LEDGERS = {"krx", "kiwoom", "kis", "dart", "wisereport", "wiseindex", "daily_run", "postclose"}
OLD, NEW = "20261212", "20261219"


class Run(NamedTuple):
    rc: int
    notify: list[str]
    copied: set[str]        # 이번 세트에 뜬 원장
    sets: set[str]          # 남은 세트 날짜


def _make_db(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE t(x)")
    con.execute("INSERT INTO t VALUES (1)")
    con.commit()
    con.close()


@pytest.fixture
def home(tmp_path: Path) -> Path:
    root = tmp_path / "quant-ledger"
    (root / "scripts").mkdir(parents=True)
    (root / "bin").mkdir()
    shutil.copy(SCRIPT, root / "scripts" / SCRIPT.name)
    stubs = {"scripts/notify.sh": 'echo "$1|$2" >> notify.txt\n',
             "bin/df": 'printf "head\\nfs 0 0 104857600 0%% /\\n"\n',
             "bin/timeout": 'shift\nexec "$@"\n'}
    for rel, body in stubs.items():
        p = root / rel
        p.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
        p.chmod(0o755)
    for name in LEDGERS:
        _make_db(root / "data" / "raw" / f"{name}.db")
    _make_db(tmp_path / "backups" / "quant-ledger" / OLD / "krx.db")
    return tmp_path


def _run(home: Path) -> Run:
    root, backups = home / "quant-ledger", home / "backups" / "quant-ledger"
    env = {k: v for k, v in os.environ.items() if not k.startswith("QL_")}
    env |= {"HOME": str(home), "PATH": f"{root / 'bin'}:{os.environ['PATH']}"}
    p = subprocess.run(["bash", str(root / "scripts" / SCRIPT.name), "--date", NEW], env=env, capture_output=True,
                       text=True, timeout=60, check=False)
    return Run(p.returncode, (root / "notify.txt").read_text(encoding="utf-8").splitlines(),
               {f.stem for f in (backups / NEW).glob("*.db")}, {d.name for d in backups.iterdir()})


def test_macro_is_copied_even_while_a_collection_is_writing(home: Path) -> None:
    macro = home / "quant-ledger" / "data" / "raw" / "macro.db"
    _make_db(macro)
    writer = sqlite3.connect(macro)
    writer.execute("INSERT INTO t VALUES (2)")                     # 커밋 전 — 쓰기 잠금을 쥐고 있다
    try:
        r = _run(home)
    finally:
        writer.close()
    assert (r.rc, r.copied, r.sets) == (0, LEDGERS | {"macro"}, {NEW}), r.notify


def test_a_ledger_without_macro_yet_is_a_clean_backup(home: Path) -> None:
    r = _run(home)
    assert (r.rc, r.copied, r.sets) == (0, LEDGERS, {NEW}), r.notify


def test_a_macro_file_that_disappeared_fails_and_keeps_the_set_that_still_has_it(home: Path) -> None:
    _make_db(home / "backups" / "quant-ledger" / OLD / "macro.db")
    r = _run(home)
    assert (r.rc, r.copied, r.sets) == (2, LEDGERS, {OLD, NEW})
    assert r.notify == ["crit|backup_raw 실패: macro(원본없음)"]


@pytest.mark.parametrize(("emptied", "reason"), [(False, "원본없음"), (True, "0바이트")])
def test_a_live_run_after_macro_was_lost_does_not_let_the_backup_drop_the_last_good_set(
        home: Path, monkeypatch: pytest.MonkeyPatch, emptied: bool, reason: str) -> None:
    """온전한 백업 → 원본이 사라짐(또는 0바이트) → 실시간 실행 → 토요일 백업. 실시간 실행이 새 파일을 만들면 백업이 성공으로
    끝나 마지막 온전한 세트를 지운다(#759 리뷰 중-1)."""
    raw = home / "quant-ledger" / "data" / "raw"
    _make_db(home / "backups" / "quant-ledger" / OLD / "macro.db")
    if emptied:
        (raw / "macro.db").touch()
    make_krx_ledger(raw / "krx.db", ok=[])                         # 거래일이 없어 외부 호출도 없다
    secrets = home / "fake.env"
    secrets.write_text("KRX_API_KEY=krx\nKRX_ID=id\nKRX_PW=pw\n", encoding="utf-8")
    monkeypatch.setenv("QL_ENV", str(secrets))
    monkeypatch.setenv("QL_HOME", str(home / "quant-ledger"))
    live_rc = collect.main(["--source", "krx"], clock=clock())

    r = _run(home)
    assert (r.rc, r.copied, r.sets) == (2, LEDGERS, {OLD, NEW})
    assert r.notify == [f"crit|backup_raw 실패: macro({reason})"]
    assert live_rc == 1                                            # 래퍼가 warn 으로 알린다


@pytest.mark.parametrize("name", ["kis_extra", "kiwoom_unified"])
@pytest.mark.parametrize(("emptied", "reason"), [(False, "원본없음"), (True, "0바이트")])
def test_optional_ledgers_are_skipped_until_they_once_existed(home: Path, name: str, emptied: bool,
                                                              reason: str) -> None:
    raw = home / "quant-ledger" / "data" / "raw" / f"{name}.db"
    _make_db(raw)
    first = _run(home)
    assert (first.rc, first.copied, first.sets) == (0, LEDGERS | {name}, {NEW}), first.notify

    raw.unlink()
    if emptied:
        raw.touch()
    (home / "backups" / "quant-ledger" / NEW).rename(home / "backups" / "quant-ledger" / OLD)
    r = _run(home)
    assert (r.rc, r.copied, r.sets) == (2, LEDGERS, {OLD, NEW})
    assert r.notify[-1] == f"crit|backup_raw 실패: {name}({reason})"


def test_a_broken_macro_file_does_not_stop_the_other_ledgers(home: Path) -> None:
    (home / "quant-ledger" / "data" / "raw" / "macro.db").write_bytes(b"not a database" * 100)
    r = _run(home)
    assert (r.rc, r.copied, r.sets) == (2, LEDGERS, {OLD, NEW})
    assert r.notify == ["crit|backup_raw 실패: macro(backup)"]
