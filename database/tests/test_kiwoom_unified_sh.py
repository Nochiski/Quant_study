"""scripts/kiwoom_unified.sh - 종료코드 → 알림 등급 · 자기 락 · 인자 전달 · 시간 제한(N-130).

HOME 을 임시 폴더로 바꿔 진짜 스크립트를 돌린다. `.venv/bin/python` · `scripts/notify.sh` · `flock` · `timeout`(맥에 없다)은 대역이다.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from kiwoom_unified.collect import RC_EARLY, RC_WARN

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "kiwoom_unified.sh"


def _run(home: Path, rc: int, *, lock_free: bool = True) -> tuple[int, str, list[str]]:
    root = home / "quant-ledger"
    stubs = {".venv/bin/python": f'echo "인자 $*"\necho "마지막 줄"\nexit {rc}\n',
             "scripts/notify.sh": 'echo "$1|$2|$3" >> notify.txt\n',
             "bin/timeout": 'echo "제한 $*"\nwhile [ "$1" != 30m ]; do shift; done\nshift\nexec "$@"\n',
             "bin/flock": f"exit {0 if lock_free else 1}\n"}
    for rel, body in stubs.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
        p.chmod(0o755)
    shutil.copy(SCRIPT, root / "scripts" / SCRIPT.name)
    env = dict(os.environ, HOME=str(home), PATH=f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}",
               QL_KIWOOM_UNIFIED_LOCK=str(home / "lock"))
    p = subprocess.run(["bash", str(root / "scripts" / SCRIPT.name), "--init"], cwd=home, env=env,
                       capture_output=True, text=True, timeout=60, check=False)
    note = root / "notify.txt"
    return p.returncode, p.stdout, note.read_text(encoding="utf-8").splitlines() if note.exists() else []


@pytest.mark.parametrize(("rc", "title"), [(0, None), (RC_WARN, "kiwoom_unified 확인할 것"),
                                           (RC_EARLY, "kiwoom_unified 21:05 앞이라 부르지 않음"),
                                           (1, "kiwoom_unified 실패 rc=1"),
                                           (124, "kiwoom_unified 시간 제한에 걸려 멈춤")])
def test_failures_are_only_warned_with_the_last_line(tmp_path: Path, rc: int, title: str | None) -> None:
    got, out, notes = _run(tmp_path, rc)
    assert got == rc
    assert "제한 -k 10 30m" in out                          # 기다림 20분 + 부르기 6분 + 마지막 콜 재시도 여유
    assert "인자 -m kiwoom_unified.collect --init" in out
    assert [n.split("|")[:2] for n in notes] == ([["warn", title]] if title else [])
    assert all("마지막 줄" in n for n in notes)


def test_a_run_already_in_progress_is_not_doubled(tmp_path: Path) -> None:
    got, out, notes = _run(tmp_path, 0, lock_free=False)
    assert (got, notes) == (3, [])
    assert "인자" not in out
