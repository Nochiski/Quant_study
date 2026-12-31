#!/usr/bin/env bash
# 원장 온라인 백업 — `data/raw` 의 11개 SQLite(아래 DBS)를 `sqlite3 .backup` 으로 `~/backups/quant-ledger/<YYYYMMDD>/` 에 뜬다.
#   크론 토요일 03:30 KST(`30 18 * * 5` UTC — 금요일 장마감분, v3 자기 DB 백업 03:00 뒤). 플랜 v1 §9 Task 6.2 / v2 §2-2 "백업" 행 · 페이즈 B B.3 ④.
#   · 원장 18 GB(09-11 실측) 라 rsync·하드링크·cp 금지 — 반드시 `.backup`(온라인). 쓰는 중에도 일관된 사본이 나온다.
#     단, 외부 쓰기가 계속되면 `.backup` 은 처음부터 재시작해 끝나지 않는다(검수 R4-04) — DB 마다 `timeout` 을 건다.
#   · 원장 락(`/tmp/quant_ledger_raw.lock`)은 잡지 않는다. 백업 API 는 동시 쓰기에 안전하고, 락을 잡으면
#     18 GB 를 뜨는 동안 수집 체인이 통째로 막힌다. 03:30 은 어느 체인과도 겹치지 않는다.
#   · **DB 별 격리**: 하나가 실패해도 나머지는 끝까지 간다. 실패 목록을 모아 한 번에 crit.
#   · 사본마다 `PRAGMA integrity_check` 가 `ok` 여야 하고, WAL 잔재(`-wal`·`-shm`)는 지운다.
#   · 보관(사용자 결정 09-14): **주 1회(토요일 03:30, 금요일 장마감분), 최신 1세트만**. 이번 백업이 성공하면 그 밖의
#     세트를 전부 지운다 — 다음 주 백업이 이전 주를 덮어쓰는 셈. 실패한 날은 이전 세트를 남긴다. 최대 2세트(≈38 GB).
#   · 디스크 여유가 60 GB 미만이면 뜨기 전에 crit 후 중단(사본 18 GB × 여유 3배).
#   사용: backup_raw.sh [--date YYYYMMDD] [--dry-run]
#   환경: QL_BACKUP_ROOT (기본 $HOME/backups/quant-ledger)
set -uo pipefail
cd "${QL_HOME:-$HOME/quant-ledger}"
export QL_ENV="$HOME/quant-ledger/.env"   # 비밀 파일 고정(RG-C7-4) — 배포 rsync --delete 밖, 바깥 값·옛 시스템 파일을 쓰지 않는다
BACKUP_ROOT="${QL_BACKUP_ROOT:-$HOME/backups/quant-ledger}"
MIN_FREE_GB=60
KEEP_SETS=1     # 성공 뒤 남길 세트 수(사용자 결정 09-14: 최신 1세트)
BACKUP_TIMEOUT="${QL_BACKUP_TIMEOUT:-25m}"   # DB 하나당. 큰 원장 6개 최악 150분 = 03:30→06:00 창(daily_run·postclose 는 MB 단위, 맨 뒤 macro · kis_extra · kiwoom_unified 는 06:00 체인이 쓰지 않는다)
DBS="krx kiwoom kis dart wisereport wiseindex daily_run postclose macro kis_extra kiwoom_unified"   # wiseindex = WICS 주간 스냅샷(09-20)
# postclose = 15:41 장 마감 수집 원장(컷오버 PR-1) — 그날 16:00 창이 지나면 다시 받을 수 없다
# macro = 매크로 원장(N-78), kis_extra = 다시 받을 수 없는 KIS 자료(N-90), kiwoom_unified = KRX + 넥스트레이드 합친 수급(N-130)
#         - 점수 경로 밖이라 맨 뒤에 뜬다. 아직 한 번도 없던 곳에서는 건너뛰고, 이전 세트에 있는데 원본이
#         사라졌으면 다른 원장처럼 실패다(그 세트가 마지막 사본이라 지우면 안 된다)
optional() { [ "$1" = macro ] || [ "$1" = kis_extra ] || [ "$1" = kiwoom_unified ]; }
DATE_ARG=""; DRY=""
while [ $# -gt 0 ]; do
  case "$1" in
    --date) DATE_ARG="$2"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    *) echo "usage: backup_raw.sh [--date YYYYMMDD] [--dry-run]" >&2; exit 2 ;;
  esac
done
kst() { TZ=Asia/Seoul date '+%m-%d %H:%M:%S KST'; }
D="${DATE_ARG:-$(TZ=Asia/Seoul date +%Y%m%d)}"
LOG="logs/backup_raw_$(TZ=Asia/Seoul date +%Y%m%d).log"
mkdir -p logs
RUN=$(mktemp)
FAILED=""
OK_LIST=""
KEPT=0; PURGED=0
DEST="$BACKUP_ROOT/$D"
SHORT="${DEST/#$HOME/~}"   # 알림에 절대 경로를 싣지 않는다(docs/development/error-messages.md)
{
echo "════ [$(kst)] backup_raw 시작 D=$D dry=${DRY:-no} → $SHORT ════"
mkdir -p "$BACKUP_ROOT" || { echo "  백업 루트를 만들 수 없다: ${BACKUP_ROOT/#$HOME/~}"; FAILED="백업루트생성실패"; }
if [ -z "$FAILED" ]; then
  FREE_GB=$(df -Pk "$BACKUP_ROOT" | awk 'NR==2 {printf "%d", $4/1024/1024}')
  echo "  디스크 여유 ${FREE_GB} GB (하한 ${MIN_FREE_GB} GB)"
  if [ "${FREE_GB:-0}" -lt "$MIN_FREE_GB" ]; then
    echo "  ! 여유 부족 — 백업을 시작하지 않는다(중간에 채우면 원장까지 위험하다)"
    FAILED="디스크 여유 ${FREE_GB} GB < ${MIN_FREE_GB} GB"
  fi
fi
if [ -z "$FAILED" ]; then
  [ -z "$DRY" ] && mkdir -p "$DEST"
  for name in $DBS; do
    SRC="data/raw/$name.db"
    DST="$DEST/$name.db"
    if optional "$name" && [ ! -f "$SRC" ] && ! ls "$BACKUP_ROOT"/*/"$name.db" >/dev/null 2>&1; then
      echo "  $name: 아직 없음 ($SRC) — 건너뜀"
      continue
    fi
    if [ ! -f "$SRC" ]; then
      echo "  $name: 원본 없음 ($SRC)"
      FAILED="$FAILED $name(원본없음)"
      continue
    fi
    if optional "$name" && [ ! -s "$SRC" ]; then   # 빈 파일도 integrity_check 는 ok 다
      echo "  $name: 0바이트 ($SRC)"
      FAILED="$FAILED $name(0바이트)"
      continue
    fi
    if [ -n "$DRY" ]; then
      echo "  DRY: sqlite3 $SRC \".backup '$DST'\" ($(du -m "$SRC" | cut -f1) MB)"
      OK_LIST="$OK_LIST $name"
      continue
    fi
    echo "──── $name 시작 $(kst) ────"
    timeout "$BACKUP_TIMEOUT" sqlite3 "$SRC" ".backup '$DST'"; BRC=$?
    if [ "$BRC" -ne 0 ]; then
      [ "$BRC" -eq 124 ] && echo "  ! $name .backup 이 $BACKUP_TIMEOUT 안에 끝나지 않았다(외부 쓰기로 재시작 반복 의심)"
      echo "  ! $name .backup 실패(rc=$BRC) — 부분 사본을 지운다"
      rm -f "$DST" "$DST-wal" "$DST-shm"
      FAILED="$FAILED $name(backup)"
      continue
    fi
    CHK=$(sqlite3 "$DST" "PRAGMA integrity_check;" 2>&1 | head -1)
    if [ "$CHK" != "ok" ]; then
      echo "  ! $name integrity_check=$CHK — 사본을 지운다"
      rm -f "$DST" "$DST-wal" "$DST-shm"
      FAILED="$FAILED $name(integrity=$CHK)"
      continue
    fi
    # WAL 잔재 정리 — 사본을 DELETE 저널로 바꿔 -wal·-shm 없이 파일 하나로 남긴다(복원 시 혼선 제거)
    sqlite3 "$DST" "PRAGMA wal_checkpoint(TRUNCATE); PRAGMA journal_mode=DELETE;" >/dev/null 2>&1
    rm -f "$DST-wal" "$DST-shm"
    echo "  $name ok $(du -m "$DST" | cut -f1) MB $(kst)"
    OK_LIST="$OK_LIST $name"
  done
fi
# 보관 정리 — 이번 백업이 성공했을 때만, 최신 KEEP_SETS 세트를 남기고 나머지 YYYYMMDD 세트를 지운다.
if [ -n "$FAILED" ]; then
  echo "──── 보관 정리 건너뜀 — 이번 백업 실패($FAILED), 이전 세트를 남긴다 ────"
else
  echo "──── 보관 정리: 최신 ${KEEP_SETS}세트만 유지 ────"
  n=0
  for dir in $(ls -d "$BACKUP_ROOT"/20[0-9][0-9][01][0-9][0-3][0-9]/ 2>/dev/null | sort -r); do
    base=$(basename "$dir"); n=$((n + 1))
    if [ "$n" -le "$KEEP_SETS" ]; then KEPT=$((KEPT + 1)); continue; fi
    echo "  이전 세트 삭제 $base ($(du -sh "$dir" 2>/dev/null | cut -f1))"
    [ -z "$DRY" ] && rm -rf "$dir"
    PURGED=$((PURGED + 1))
  done
fi
TOTAL=$([ -d "$DEST" ] && du -sh "$DEST" 2>/dev/null | cut -f1 || echo "-")
echo "════ 종료 $(kst) 성공[${OK_LIST:- 없음}] 실패[${FAILED:- 없음}] 사본 $TOTAL · 보관 $KEPT 유지 / $PURGED 삭제 ════"
} > "$RUN" 2>&1
cat "$RUN" >> "$LOG"
SUMMARY=$(grep -E "^  |^════ 종료" "$RUN" | tail -10 | tr '\n' ' ' | cut -c1-900 | iconv -c -f UTF-8 -t UTF-8 2>/dev/null)
if [ -n "$FAILED" ]; then
  [ -z "$DRY" ] && scripts/notify.sh crit "backup_raw 실패:$FAILED" "$SUMMARY | 로그 $LOG"
  rm -f "$RUN"; exit 2
fi
[ -z "$DRY" ] && scripts/notify.sh info "backup_raw 완료 $D" "$SUMMARY"
rm -f "$RUN"
