#!/usr/bin/env bash
# 매크로 원장 수집 래퍼(N-78) — 대상 고르기 · 수집 · 저장은 `python -m macro.collect` 한 곳이고 인자를 그대로 넘긴다.
#   사용: scripts/macro_collect.sh [--source ecos,krx,kis] [--only 무늬] [--from YYYYMMDD] [--to YYYYMMDD]
#                                  [--backfill] [--refetch] [--plan] [--db 경로] [--krx-db 경로]
#   크론은 아직 없다 — 등록 시각은 도착 시각 관측 뒤에 정한다(계획 docs/plans/2026-11-20-macro-stage1.md 관문 G6).
#   자기 락만 비대기로 잡는다(쥐고 있으면 rc 3). 원장 락(scripts/raw_lock.sh)은 잡지도 기다리지도 않는다 — macro.db 는
#   원장 체인이 쓰지 않는 파일이고, 매크로 수집이 equity 체인의 성패 · 시각에 영향을 주지 않게 한다.
#   rc → 알림: 0 · 3 은 남기지 않는다. 그 밖은 전부 warn(logs/notify.log 기록) — 5 = 못 받은 단위가 있거나 중간에 멈춤,
#   나머지 = 예상 밖 종료. crit 을 쓰지 않는다 — 점수 경로 밖 수집이라 텔레그램(crit, N-73)으로 보내지 않는다.
#   QL_MACRO_LOCK 은 테스트 전용(락 파일 경로 덮어쓰기)이다.
set -uo pipefail
cd "$HOME/quant-ledger"
export QL_HOME="$HOME/quant-ledger" PYTHONPATH="$HOME/quant-ledger/src"
export QL_ENV="$HOME/quant-ledger/.env"   # 비밀 파일 고정(RG-C7-4) — 배포 rsync --delete 밖, 바깥 값·옛 시스템 파일을 쓰지 않는다
# 진행 줄과 traceback 의 순서를 지킨다 — 파이프의 stdout 은 블록 버퍼라 종료 때 traceback 뒤에 비워져, 알림 본문(마지막 줄)이
# 예외가 아니라 정상 진행 줄이 된다
export PYTHONUNBUFFERED=1
LOCK="${QL_MACRO_LOCK:-/tmp/quant_ledger_macro.lock}"
exec 9>"$LOCK"
if ! flock -n 9; then
  echo "[$(TZ=Asia/Seoul date '+%m-%d %H:%M:%S KST')] macro_collect 앞 실행이 $LOCK 을 쥐고 있다 — 이번 실행 건너뜀"
  exit 3
fi
# 출력은 바로 흘린다 — 백필은 몇 시간을 돌고, 사람이 진행 줄을 본다. 마지막 줄만 알림 본문으로 쓴다
OUT=$(mktemp)
.venv/bin/python -m macro.collect "$@" 2>&1 | tee "$OUT"
RC=${PIPESTATUS[0]}
LAST=$(tail -1 "$OUT")
rm -f "$OUT"
case "$RC" in
  0|3) ;;
  5) scripts/notify.sh warn "macro 수집 일부 못 받음" "$LAST | 기록 data/raw/macro.db ingest_log" ;;
  *) scripts/notify.sh warn "macro 수집 예상 밖 종료 rc=$RC" "$LAST" ;;
esac
exit "$RC"
