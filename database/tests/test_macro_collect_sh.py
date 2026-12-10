"""scripts/macro_collect.sh — 매크로 수집 래퍼의 종료코드 → 알림 등급 · 자기 락 · 인자 전달(N-78).

HOME 을 임시 폴더로 바꿔 `~/quant-ledger` 에 진짜 스크립트를 두고 돌린다. `scripts/notify.sh` 는 "등급|제목|본문" 을
notify.txt 에 적는 대역이다 — 운영 notify.log · 원장 · 서버 경로를 건드리지 않는다. `.venv/bin/python` 은 정해진 rc 와
마지막 줄만 내는 대역이고(수집 로직은 test_macro_collect 몫), 맥에 없는 flock 은 PATH 대역이다.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "macro_collect.sh"


class Run(NamedTuple):
    rc: int
    out: str
    notify: list[str]   # 줄마다 "등급|제목|본문"


def _root(home: Path, python: str) -> Path:
    root = home / "quant-ledger"
    for sub in ("scripts", ".venv/bin", "bin"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    shutil.copy(SCRIPT, root / "scripts" / SCRIPT.name)
    stubs = {".venv/bin/python": python,
             "scripts/notify.sh": '#!/usr/bin/env bash\necho "$1|$2|$3" >> notify.txt\n',
             "bin/flock": '#!/usr/bin/env bash\nexit "${FLOCK_RC:-0}"\n'}
    for rel, body in stubs.items():
        p = root / rel
        p.write_text(body, encoding="utf-8")
        p.chmod(0o755)
    return root


def _run(home: Path, args: list[str], flock_rc: int = 0) -> Run:
    root = home / "quant-ledger"
    path = f"{root / 'bin'}:{os.environ['PATH']}" if shutil.which("flock") is None or flock_rc else os.environ["PATH"]
    env = dict(os.environ, HOME=str(home), PATH=path, FLOCK_RC=str(flock_rc),
               QL_MACRO_LOCK=str(home / "macro.lock"))
    p = subprocess.run(["bash", str(root / "scripts" / SCRIPT.name), *args], cwd=home, env=env, capture_output=True,
                       text=True, timeout=60, check=False)
    note = root / "notify.txt"
    lines = note.read_text(encoding="utf-8").splitlines() if note.exists() else []
    return Run(p.returncode, p.stdout + p.stderr, lines)


def _fake_collector(rc: int) -> str:
    return f'#!/usr/bin/env bash\necho "[macro] 앞 줄"\necho "[macro] run=1 mode=live | 마지막 줄 rc={rc}"\nexit {rc}\n'


@pytest.mark.parametrize(("rc", "title"), [
    (0, None),                                         # 전부 받음 — 실행마다 info 를 남기지 않는다
    (5, "macro 수집 일부 못 받음"),                       # 못 받은 단위 · 하루 예산 · 키 · 토큰
    (1, "macro 수집 예상 밖 종료 rc=1"),                  # 파이썬 예외
    (2, "macro 수집 예상 밖 종료 rc=2"),                  # 인자 오류
])
def test_wrapper_maps_the_collector_rc_to_a_warn_and_never_a_crit(tmp_path: Path, rc: int,
                                                                 title: str | None) -> None:
    _root(tmp_path, _fake_collector(rc))
    r = _run(tmp_path, [])
    assert r.rc == rc
    # crit 은 텔레그램으로 간다(N-73) — 점수 경로 밖 수집은 warn 까지만 쓴다
    assert [n.split("|")[:2] for n in r.notify] == ([["warn", title]] if title else []), (r.notify, r.out)
    if title:
        assert f"마지막 줄 rc={rc}" in r.notify[0]


def test_wrapper_alert_body_carries_the_python_exception(tmp_path: Path) -> None:
    """진행 줄을 찍은 뒤 예외로 죽으면 알림 본문은 예외여야 한다 — 파이프의 stdout 버퍼가 traceback 뒤에 비워지면
    마지막 줄이 정상 진행 줄이 되어 알림이 정상 수집처럼 보인다."""
    code = "print('[macro] krx_drv 300/900 ok=300'); raise RuntimeError('disk full')"
    _root(tmp_path, f'#!/usr/bin/env bash\nexec "{sys.executable}" -c "{code}"\n')
    r = _run(tmp_path, [])
    assert r.rc == 1
    assert [n.split("|", 1)[0] for n in r.notify] == ["warn"], (r.notify, r.out)
    assert "RuntimeError: disk full" in r.notify[0]


def test_wrapper_skips_when_the_previous_run_holds_the_lock(tmp_path: Path) -> None:
    root = _root(tmp_path, _fake_collector(0))
    marker = root / "ran.txt"
    (root / ".venv/bin/python").write_text(f'#!/usr/bin/env bash\ntouch "{marker}"\n', encoding="utf-8")
    r = _run(tmp_path, [], flock_rc=1)
    assert r.rc == 3
    assert not marker.exists()                         # 수집기를 부르지 않는다 — 같은 콜을 두 번 쓰지 않는다
    assert r.notify == []


def test_wrapper_passes_arguments_through_and_runs_the_module_from_the_ledger_root(tmp_path: Path) -> None:
    root = _root(tmp_path, '#!/usr/bin/env bash\necho "cwd=$PWD"\necho "env=$QL_HOME|$PYTHONPATH|$QL_ENV"\n'
                           'printf "arg=%s\\n" "$@"\n')
    r = _run(tmp_path, ["--source", "ecos", "--only", "817Y002/D/*", "--plan"])
    real = root.resolve()
    assert r.rc == 0 and r.notify == []
    assert f"cwd={real}" in r.out or f"cwd={root}" in r.out
    assert f"env={root}|{root}/src|{root}/.env" in r.out
    assert [ln[4:] for ln in r.out.splitlines() if ln.startswith("arg=")] == [
        "-m", "macro.collect", "--source", "ecos", "--only", "817Y002/D/*", "--plan"]
