#!/usr/bin/env bash
# stage 조각 빌드(플랜 2026-12-07-stage-wise-slices.md §6)가 못 선 표를 알린다 — 조각 길이 거절되면 그 표는
# 전체 빌드로 지어져 결과 줄이 `ok` 라, 이 알림이 없으면 매일 느린 빌드로 돌아가도 아무도 모른다(P1).
#   사용: scripts/stage_slice_notify.sh <표별 로그 폴더> <table ...>      (run_stage_all.sh 가 끝에 부른다)
#   · `slice_integrity` 줄이 있다                     → crit — 이은 조각이 다시 지은 값 · 앞 판 파일과 달랐다
#   · `slice_gate_failed` 줄이 있는데 최종 결과가 ok   → crit — 조각 길만 게이트에 걸렸다(조각 길 결함 의심)
#   · `slice_declined` 줄이 있다                       → warn — 끄기 파일 · 날짜 꼴이 아닌 수집일 · 조각 길 예외
#   · `slice_all_dates` 줄이 있다(사유가 no_record 가 아님) · `slice_commit_cleanup_failed` 줄이 있다
#                                                     → warn — 전 수집일을 지어 느렸다 · 옛 판 폴더 청소 실패
#     (no_record = 첫 실행 · 일반 빌드 다음 날 — 그 전날 거절 warn 이 이미 갔다)
#   조각 길과 일반 빌드가 같이 게이트에 걸린 표는 여기서 알리지 않는다(확정 빌드 실패 경로가 crit 을 낸다).
#   알림은 notify.sh 로만 낸다. 이 스크립트는 빌드 결과를 바꾸지 않는다(rc 0).
set -u
cd "$(dirname "$0")/.."
DIR="${1:?usage: stage_slice_notify.sh <log dir> <table ...>}"; shift
WARN=""; CRIT=""; SLOW=""
for T in "$@"; do
  LOG="$DIR/$T.log"
  [ -f "$LOG" ] || continue
  STATUS=$(grep -E '^(ok|gate_failed|error)' "$LOG" | tail -1 | awk '{print $1}')
  if grep -q '^slice_integrity' "$LOG"; then
    CRIT="$CRIT $T(무결성)"
  elif grep -q '^slice_gate_failed' "$LOG" && [ "$STATUS" = "ok" ]; then
    CRIT="$CRIT $T(조각 길만 게이트 실패)"
  elif grep -q '^slice_declined' "$LOG"; then
    WARN="$WARN $T"
  fi
  if grep '^slice_all_dates' "$LOG" | grep -qv '^slice_all_dates reason=no_record'; then
    SLOW="$SLOW $T(전 수집일)"
  fi
  if grep -q '^slice_commit_cleanup_failed' "$LOG"; then
    SLOW="$SLOW $T(옛 판 청소 실패)"
  fi
done
if [ -n "$CRIT" ]; then
  scripts/notify.sh crit "stage 조각 빌드 무결성 실패" \
    "표:$CRIT | 그 표는 다시 지어 통과했다 — 사유는 $DIR/<표>.log 의 slice_integrity · slice_gate_failed 줄. 되풀이되면 <stage-root>/SLICE_OFF 로 끄고 원인을 본다" || true
fi
if [ -n "$WARN" ]; then
  scripts/notify.sh warn "stage 조각 빌드 거절" \
    "표:$WARN | 전체 빌드로 지었다(느림) — 사유는 $DIR/<표>.log 의 slice_declined 줄" || true
fi
if [ -n "$SLOW" ]; then
  scripts/notify.sh warn "stage 조각 빌드 전 수집일 재빌드" \
    "표:$SLOW | 사유는 $DIR/<표>.log 의 slice_all_dates · slice_commit_cleanup_failed 줄" || true
fi
exit 0
