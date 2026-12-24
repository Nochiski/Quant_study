#!/usr/bin/env bash
# 과거를 다시 받을 수 없는 KIS 자료 매일 받기 래퍼(N-90) — 대상 · 시각 규칙 · 저장은 `python -m kis_extra.collect` 한 곳이다.
#   사용: scripts/kis_extra.sh [--init | --master | --observe | --rebuild-master]
#   같은 명령을 한 번 더 돌리면 그날 못 받은 것만 다시 부른다. 크론은 아직 없다(계획 docs/plans/2026-12-22-kis-extra-daily.md).
#   자기 락만 비대기로 잡는다(쥐고 있으면 rc 3). 원장 락(scripts/raw_lock.sh)은 쓰지 않는다 — kis_extra.db 는 원장 체인이
#   쓰지 않는 파일이다.
#   4분을 넘기면 끊는다(rc 124) — 17:30 실행이 매크로 매일 받기(17:35)와, 17:55 실행이 야간장(18:00) · 저녁 체인(18:05)과
#   겹치지 않게 한다. 받은 것은 조회마다 저장돼 있고 다음 실행이 못 받은 것만 부른다.
#   rc → 알림: 0 · 3 은 남기지 않는다. 6(아침 실행이 본 직전 거래일이 비었거나 원장 · 달력을 쓸 수 없다)만 crit 으로 텔레그램에 간다(N-73) — 다시 받을 수
#   없는 자료라 며칠이 조용히 빠지면 안 된다(N-90). 그 밖은 warn 이다.
#   QL_KIS_EXTRA_LOCK 은 테스트 전용(락 파일 경로 덮어쓰기)이다.
set -uo pipefail
cd "$HOME/quant-ledger" || exit 1
export QL_HOME="$HOME/quant-ledger" PYTHONPATH="$HOME/quant-ledger/src"
export QL_ENV="$HOME/quant-ledger/.env"   # 비밀 파일 고정(RG-C7-4)
export PYTHONUNBUFFERED=1                 # 마지막 줄(알림 본문)이 traceback 보다 늦게 비워지지 않게 한다
LOCK="${QL_KIS_EXTRA_LOCK:-/tmp/quant_ledger_kis_extra.lock}"
exec 9>"$LOCK"
if ! flock -n 9; then
  echo "[$(TZ=Asia/Seoul date '+%m-%d %H:%M:%S KST')] kis_extra 앞 실행이 $LOCK 을 쥐고 있다 — 이번 실행 건너뜀"
  exit 3
fi
OUT=$(mktemp)
timeout -k 10 4m .venv/bin/python -m kis_extra.collect "$@" 2>&1 | tee "$OUT"
RC=${PIPESTATUS[0]}
LAST=$(tail -1 "$OUT")
rm -f "$OUT"
case "$RC" in
  0) ;;
  5) scripts/notify.sh warn "kis_extra 일부 못 받음" "$LAST | 기록 data/raw/kis_extra.db ingest_log" ;;
  6) scripts/notify.sh crit "kis_extra 직전 거래일 자료 빠짐" "$LAST" ;;
  124 | 137) scripts/notify.sh warn "kis_extra 시간 제한에 걸려 멈춤" "4분 안에 끝나지 않았다 | $LAST" ;;
  *) scripts/notify.sh warn "kis_extra 실패 rc=$RC" "$LAST" ;;
esac
exit "$RC"
