"""scripts/kis_extra.sh — 종료코드 → 알림 등급 · 자기 락 · 인자 전달(N-90).

HOME 을 임시 폴더로 바꿔 진짜 스크립트를 돌린다. `.venv/bin/python` · `scripts/notify.sh` · `flock` · `timeout`(맥에 없다)은 대역이다.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from kis_extra.collect import RC_LOST

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "kis_extra.sh"


def _run(home: Path, rc: int, *, lock_free: bool = True) -> tuple[int, str, list[str]]:
    root = home / "quant-ledger"
    stubs = {".venv/bin/python": f'echo "인자 $*"\necho "마지막 줄"\nexit {rc}\n',
             "scripts/notify.sh": 'echo "$1|$2|$3" >> notify.txt\n',
             "bin/timeout": 'echo "제한 $*"\nwhile [ "$1" != 4m ]; do shift; done\nshift\nexec "$@"\n',
             "bin/flock": f"exit {0 if lock_free else 1}\n"}
    for rel, body in stubs.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
        p.chmod(0o755)
    shutil.copy(SCRIPT, root / "scripts" / SCRIPT.name)
    env = dict(os.environ, HOME=str(home), PATH=f"{root / 'bin'}:{os.environ['PATH']}",
               QL_KIS_EXTRA_LOCK=str(home / "lock"))
    p = subprocess.run(["bash", str(root / "scripts" / SCRIPT.name), "--observe"], cwd=home, env=env,
                       capture_output=True, text=True, timeout=60, check=False)
    note = root / "notify.txt"
    return p.returncode, p.stdout, note.read_text(encoding="utf-8").splitlines() if note.exists() else []


@pytest.mark.parametrize(("rc", "title"), [(0, None), (5, "kis_extra 일부 못 받음"), (1, "kis_extra 실패 rc=1"),
                                           (124, "kis_extra 시간 제한에 걸려 멈춤")])
def test_the_evening_failures_are_warned_with_the_last_line(tmp_path: Path, rc: int, title: str | None) -> None:
    got, out, notes = _run(tmp_path, rc)
    assert got == rc
    assert "제한 -k" in out                                # 매크로 시작 전에 반드시 끝난다
    assert "인자 -m kis_extra.collect --observe" in out
    assert [n.split("|")[:2] for n in notes] == ([["warn", title]] if title else [])
    assert all("마지막 줄" in n for n in notes)


def test_a_lost_previous_day_is_the_only_crit(tmp_path: Path) -> None:
    got, _, notes = _run(tmp_path, RC_LOST)
    assert (got, notes) == (RC_LOST, ["crit|kis_extra 직전 거래일 자료 빠짐|마지막 줄"])


def test_a_run_already_in_progress_is_not_doubled(tmp_path: Path) -> None:
    got, out, notes = _run(tmp_path, 0, lock_free=False)
    assert (got, notes) == (3, [])
    assert "인자" not in out
