#!/usr/bin/env bash
# 재부팅 알림 - 서버가 켜진 뒤 한 번 돌아, 꺼질 때 끊긴 작업 · 꺼진 사이에 시작 시각이 지나간 작업을 crit 한 통으로 알린다.
#   알리기만 한다(12-29 결정). 판정 · 문장은 `python -m daily.reboot_alert` 한 곳이고 이 셸은 입력을 모으고 보내기만 한다.
#   크론: @reboot sleep 120; cd ~/quant-ledger && /bin/bash scripts/reboot_alert.sh >> logs/reboot_alert.log 2>&1
#   · 입력: `TZ=UTC journalctl --list-boots`(꺼진 시각) · `crontab -l`(시작 시각) · /proc/stat btime(켜진 시각).
#     못 읽은 것은 빈 파일로 넘기고, 판정이 「확인 못 함」으로 적는다.
#   · 걸린 것이 없으면 info 한 줄(기록만). 있으면 인터넷이 붙을 때까지(1분마다, 12시간까지) 기다렸다 notify.sh crit 을
#     부른다 - notify.sh 는 보내기에 실패해도 다시 시도하지 않는다. 부팅마다 한 번만 도니 오래 기다려도 비용이 없다.
#     알림 줄(info 포함)은 이 부팅을 판정했다는 표시다 - 알리기 전에 다시 꺼지면 다음 부팅이 이 꺼짐까지 함께 본다.
#   · 판정이 죽으면(rc 2, 또는 제목이 비면 - import 에서 죽으면 파이썬은 rc 1 이다) 그 사실을 crit 으로 알린다.
#   QL_REBOOT_NET_TRIES · QL_REBOOT_NET_GAP 은 테스트 전용(인터넷 확인 횟수 · 간격 초)이다.
set -uo pipefail
cd "$HOME/quant-ledger" || exit 2
export QL_HOME="$HOME/quant-ledger" PYTHONPATH="$HOME/quant-ledger/src"
export QL_ENV="$HOME/quant-ledger/.env"   # 비밀 파일 고정(RG-C7-4)
PY=.venv/bin/python
TRIES="${QL_REBOOT_NET_TRIES:-720}"
GAP="${QL_REBOOT_NET_GAP:-60}"

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
TZ=UTC journalctl --list-boots --no-pager > "$TMP/boots.txt" 2>/dev/null || : > "$TMP/boots.txt"
crontab -l > "$TMP/crontab.txt" 2>/dev/null || : > "$TMP/crontab.txt"
BOOTED=$(awk '$1 == "btime" {print $2}' /proc/stat 2>/dev/null)

$PY -m daily.reboot_alert --home "$QL_HOME" --boots "$TMP/boots.txt" --crontab "$TMP/crontab.txt" \
  ${BOOTED:+--booted "$BOOTED"} > "$TMP/msg.txt"
RC=$?
TITLE=$(head -n 1 "$TMP/msg.txt")
BODY=$(tail -n +2 "$TMP/msg.txt")
[ -n "$TITLE" ] || RC=2
echo "reboot_alert rc=$RC $(date -u +%FT%TZ)"
cat "$TMP/msg.txt"

if [ "$RC" -eq 0 ]; then
  scripts/notify.sh info "$TITLE" "$(printf '%s' "$BODY" | tr '\n' ' ')"
  exit 0
fi

# 켜진 직후에는 인터넷이 없을 수 있다 - 응답이 오면(HTTP 코드와 상관없이) 붙은 것으로 본다
for _ in $(seq 1 "$TRIES"); do
  curl -s -o /dev/null -m 10 https://api.telegram.org && break
  sleep "$GAP"
done
# 제목 앞부분은 글자 그대로 적는다 - 연속 창 판정(window_judge)이 이 앞부분으로 crit 을 가른다(TITLE_PREFIX · TITLE_ERROR)
if [ "$RC" -eq 1 ]; then
  scripts/notify.sh crit "서버가 꺼졌다 켜짐 - ${TITLE#서버가 꺼졌다 켜짐 - }" "$BODY"
else
  scripts/notify.sh crit "재부팅 알림 판정 실패(rc=$RC)" \
    "서버가 다시 켜졌는데 끊긴 작업을 가리지 못했다 - 체인 로그를 직접 본다 | logs/reboot_alert.log"
fi
