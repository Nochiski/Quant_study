"""scripts/reboot_alert.sh - 판정 rc → 알림 등급, 켜진 직후 인터넷이 없을 때 기다렸다 한 통만 보내기.

HOME 을 임시 폴더로 바꿔 진짜 스크립트와 진짜 notify.sh 를 돌린다. `.venv/bin/python`(판정) · `journalctl` · `crontab` ·
`curl` 은 대역이다 - 실제 텔레그램은 부르지 않는다. 가짜 curl 은 sendMessage 를 기록하고 ok 를 답하며, 인터넷 확인은
처음 FAKE_NET_DOWN 번 실패한다. 쿨다운 파일은 QL_NOTIFY_STAMP_DIR 로 임시 폴더에 둔다.
판정 자체는 test_reboot_alert.py 가 본다.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"

_PY = """\
printf '%s\\n' "$*" > "$QL_HOME/py_args.txt"
while [ $# -gt 0 ]; do
  case "$1" in --boots) cp "$2" "$QL_HOME/py_boots.txt" ;; --crontab) cp "$2" "$QL_HOME/py_crontab.txt" ;; esac
  shift
done
echo "${FAKE_TITLE-서버가 꺼졌다 켜짐 - 시험}"
echo "끊긴 작업:"
echo " · 저녁 공시와 엑셀 - 18:05 시작"
exit "$FAKE_RC"
"""
_CURL = """\
case "$*" in
  *sendMessage*) echo send >> "$CURL_LOG"; printf '{"ok":true}' ;;
  *) n=$(cat "$NET_COUNT" 2>/dev/null || echo 0); echo $((n + 1)) > "$NET_COUNT"; echo probe >> "$CURL_LOG"
     [ "$n" -ge "$FAKE_NET_DOWN" ] || exit 7 ;;
esac
"""


def _run(tmp: Path, *, rc: int, net_down: int = 0, title: str | None = None) -> tuple[subprocess.CompletedProcess[str], Path]:
    home = tmp / "home"
    root = home / "quant-ledger"
    stubs = {".venv/bin/python": _PY, "bin/curl": _CURL,
             "bin/journalctl": 'echo " -1 abc Mon 2026-12-28 00:00:00 UTC Mon 2026-12-28 09:12:30 UTC TZ=$TZ"\n',
             "bin/crontab": 'echo "5 9 * * 1-5 /bin/bash scripts/daily_evening.sh"\n'}
    for rel, body in stubs.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
        p.chmod(0o755)
    (root / "scripts").mkdir()
    for name in ("reboot_alert.sh", "notify.sh"):
        shutil.copy(SCRIPTS / name, root / "scripts" / name)
    (root / "local").mkdir()
    (root / "local/notify.env").write_text("QL_NOTIFY_TELEGRAM_LEVELS=crit\nQL_NOTIFY_CHAT_VAR=CHAT_ID_TEST\n",
                                           encoding="utf-8")
    (root / ".env").write_text("BOT_TOKEN=fake-token\nCHAT_ID_TEST=1\n", encoding="utf-8")
    (tmp / "stamp").mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("QL_NOTIFY_TELEGRAM", "QL_ENV", "TZ")}
    env.update(HOME=str(home), PATH=f"{root / 'bin'}{os.pathsep}{env['PATH']}", FAKE_RC=str(rc),
               FAKE_NET_DOWN=str(net_down), CURL_LOG=str(tmp / "curl.txt"), NET_COUNT=str(tmp / "net.txt"),
               QL_NOTIFY_STAMP_DIR=str(tmp / "stamp"), QL_REBOOT_NET_TRIES="5", QL_REBOOT_NET_GAP="0")
    if title is not None:
        env["FAKE_TITLE"] = title
    p = subprocess.run(["bash", str(root / "scripts/reboot_alert.sh")], cwd=home, env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=60, check=False)
    return p, root


def _log(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def test_inputs_reach_the_judge(tmp_path: Path) -> None:
    p, root = _run(tmp_path, rc=1)
    assert p.returncode == 0, p.stderr
    assert "TZ=UTC" in (root / "py_boots.txt").read_text(encoding="utf-8")      # 부팅 목록은 UTC 로 읽는다
    assert "daily_evening.sh" in (root / "py_crontab.txt").read_text(encoding="utf-8")
    assert "home/quant-ledger --boots " in (root / "py_args.txt").read_text(encoding="utf-8")


def test_nothing_affected_logs_one_info_and_sends_nothing(tmp_path: Path) -> None:
    p, root = _run(tmp_path, rc=0)
    assert p.returncode == 0, p.stderr
    notes = _log(root / "logs/notify.log")
    assert len(notes) == 1 and " info 서버가 꺼졌다 켜짐 - 시험 | 끊긴 작업:" in notes[0]
    assert _log(tmp_path / "curl.txt") == []


def test_offline_at_boot_waits_then_sends_exactly_one(tmp_path: Path) -> None:
    """⑥ 켜지자마자 인터넷이 없다가 나중에 붙음 → 한 통만 간다."""
    p, root = _run(tmp_path, rc=1, net_down=3)
    assert p.returncode == 0, p.stderr
    assert _log(tmp_path / "curl.txt") == ["probe"] * 4 + ["send"]
    notes = _log(root / "logs/notify.log")
    assert len(notes) == 1 and " crit 서버가 꺼졌다 켜짐 - 시험 | 끊긴 작업:" in notes[0]


def test_still_offline_tries_once_and_leaves_the_failure_record(tmp_path: Path) -> None:
    _, root = _run(tmp_path, rc=1, net_down=99)
    assert _log(tmp_path / "curl.txt") == ["probe"] * 5 + ["send"]
    assert len(_log(root / "logs/notify.log")) == 1


def test_judge_crash_is_a_crit(tmp_path: Path) -> None:
    _, root = _run(tmp_path, rc=2)
    notes = _log(root / "logs/notify.log")
    assert len(notes) == 1 and " crit 재부팅 알림 판정 실패(rc=2)" in notes[0]
    assert _log(tmp_path / "curl.txt")[-1] == "send"


def test_empty_title_is_treated_as_a_judge_failure(tmp_path: Path) -> None:
    """판정 모듈이 import 에서 죽으면 파이썬도 rc 1 이다 - 빈 제목 알림 대신 판정 실패 crit 을 낸다."""
    _, root = _run(tmp_path, rc=1, title="")
    notes = _log(root / "logs/notify.log")
    assert len(notes) == 1 and " crit 재부팅 알림 판정 실패(rc=" in notes[0]


def test_network_wait_defaults_to_twelve_hours_of_one_minute_tries() -> None:
    text = (SCRIPTS / "reboot_alert.sh").read_text(encoding="utf-8")
    assert 'TRIES="${QL_REBOOT_NET_TRIES:-720}"' in text and 'GAP="${QL_REBOOT_NET_GAP:-60}"' in text
