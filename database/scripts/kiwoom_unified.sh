#!/usr/bin/env bash
# KRX + 넥스트레이드 합친 투자자별 수급 매일 받기 래퍼(N-130) - 대상 · 시각 규칙 · 저장 · 검사는 `python -m kiwoom_unified.collect` 한 곳이다.
#   사용: scripts/kiwoom_unified.sh [--init]
#   크론은 아직 없다(권하는 줄: 평일 21:30 KST - README "합친 수급" 절). 저녁 키움 받기가 아직 돌거나 끝나지 않았으면 수집기가 1분 간격으로 최대
#   20분 기다리고, 부르기는 6분 뒤 새 콜을 시작하지 않는다(마지막 콜의 재시도는 최대 2분 남짓). 그래서 30분을 넘기면 끊는다(rc 124).
#   자기 락만 비대기로 잡는다(쥐고 있으면 rc 3). 원장 락(scripts/raw_lock.sh)은 쓰지 않는다 - kiwoom_unified.db 는 원장 체인이
#   쓰지 않는 파일이고 kiwoom.db 는 읽기만 한다.
#   rc → 알림: 0 · 3 은 남기지 않는다. 그 밖은 모두 warn 이다 - 이 자료는 다음 날 100거래일이 함께 오고 점수에 쓰지 않는다.
#   QL_KIWOOM_UNIFIED_LOCK 은 테스트 전용(락 파일 경로 덮어쓰기)이다.
set -uo pipefail
cd "$HOME/quant-ledger" || exit 1
export QL_HOME="$HOME/quant-ledger" PYTHONPATH="$HOME/quant-ledger/src"
export QL_ENV="$HOME/quant-ledger/.env"   # 비밀 파일 고정(RG-C7-4)
export PYTHONUNBUFFERED=1                 # 마지막 줄(알림 본문)이 traceback 보다 늦게 비워지지 않게 한다
LOCK="${QL_KIWOOM_UNIFIED_LOCK:-/tmp/quant_ledger_kiwoom_unified.lock}"
exec 9>"$LOCK"
if ! flock -n 9; then
  echo "[$(TZ=Asia/Seoul date '+%m-%d %H:%M:%S KST')] kiwoom_unified 앞 실행이 $LOCK 을 쥐고 있다 - 이번 실행 건너뜀"
  exit 3
fi
OUT=$(mktemp)
timeout -k 10 30m .venv/bin/python -m kiwoom_unified.collect "$@" 2>&1 | tee "$OUT"
RC=${PIPESTATUS[0]}
LAST=$(tail -1 "$OUT")
rm -f "$OUT"
case "$RC" in
  0) ;;
  4) scripts/notify.sh warn "kiwoom_unified 21:05 앞이라 부르지 않음" "$LAST" ;;
  5) scripts/notify.sh warn "kiwoom_unified 확인할 것" "$LAST | 기록 data/raw/kiwoom_unified.db unified_run" ;;
  124 | 137) scripts/notify.sh warn "kiwoom_unified 시간 제한에 걸려 멈춤" "30분 안에 끝나지 않았다 | $LAST" ;;
  *) scripts/notify.sh warn "kiwoom_unified 실패 rc=$RC" "$LAST" ;;
esac
exit "$RC"
