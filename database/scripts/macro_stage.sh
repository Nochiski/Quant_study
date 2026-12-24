#!/usr/bin/env bash
# 매크로 stage 6표 빌드(N-100) — 저녁 매크로 수집(scripts/macro_collect.sh) 뒤에 혼자 돈다. 표 규칙은 `stage.rules_macro`.
#   사용: scripts/macro_stage.sh      인자 없음. 크론 · 매일 체인 어디에도 아직 없다(등록은 따로 승인받는다)
#   산출은 data/macro_db/{stage,snapshots} 아래만 — 연구 루트(data/stage)에 지으면 연구 인계 stage_builds 에 섞이고
#   (T-29 와 같은 까닭), 스냅샷을 한 폴더에 두면 연구 스냅샷이 '최근 3판' 보관에서 일찍 밀린다. 스냅샷은 한 판만 남긴다.
#   아침 · 장 마감 · 저녁 체인을 막지 않는다: 17:00~17:50 KST 에만 돌고, 17:50 이 되면 도는 단계를 끊는다. 빌드 락은
#   비대기로 잡는다(쥐고 있으면 이번 실행 건너뜀 — build_chain.sh 는 이 락이 잡혀 있으면 그날 빌드를 건너뛴다).
#   한 표가 실패하면 그 표만 앞 판본이 남고 나머지는 짓는다.
#   원장은 덧붙이기만 하므로 행이 앞 판본보다 적거나 0 이면 그 표의 새 판본을 버린다(게이트 G5, warn 에 앞 → 뒤 행 수). 원장을 일부러
#   줄였으면 data/macro_db/stage/<표> 폴더를 다른 곳으로 옮겨 두고 다시 돌린다 — 앞 판본이 없으니 처음 짓는 날로 읽는다.
#   크론에 붙일 때는 수집이 끝난 뒤 이어 부른다 — 수집 중에 스냅샷을 뜨면 값은 있고 수집 기록이 없는 날이 생긴다.
#   rc: 0 = 6표 모두 지음 · 1 = 못 지은 표가 있음(원장 없음 · 게이트 · 시간) · 3 = 건너뜀. 0 이 아니거나 버린 행이 있으면
#   warn 한 건이다 — crit 을 쓰지 않는다(점수 경로 밖이라 텔레그램으로 보내지 않는다, N-73).
#   QL_BUILD_LOCK_FILE 은 테스트 전용(락 파일 경로 덮어쓰기)이다.
set -uo pipefail
cd "$HOME/quant-ledger"
export QL_HOME="$HOME/quant-ledger" PYTHONPATH="$HOME/quant-ledger/src"
export QL_ENV="$HOME/quant-ledger/.env"
export PYTHONUNBUFFERED=1
RAW=data/raw/macro.db
ROOT=data/macro_db
# 큰 표(옵션)가 마지막 — 시간이 모자라면 큰 표만 앞 판본으로 남는다
TABLES="stg_macro_ingest stg_macro_ecos stg_macro_kis_ovs stg_macro_drv_index_daily stg_macro_fut_daily stg_macro_opt_daily"

# 17:50 KST 까지 남은 초
left() {
  local h m s
  read -r h m s <<< "$(TZ=Asia/Seoul date '+%H %M %S')"
  echo $(( (17 * 60 + 50) * 60 - (10#$h * 3600 + 10#$m * 60 + 10#$s) ))
}
finish() {   # rc, 제목, 본문
  echo "[macro_stage] $2 — $3"
  scripts/notify.sh warn "$2" "$3"
  exit "$1"
}

L=$(left)
if [ "$L" -le 0 ] || [ "$L" -gt 3000 ]; then
  finish 3 "macro stage 건너뜀" "17:00~17:50 KST 밖이다 — 아무 표도 짓지 않았다(앞 판본 유지)"
fi
# 사라진 원장을 빈 파일로 새로 만들지 않는다 — 없으면 실패다
[ -s "$RAW" ] || finish 1 "macro stage 실패" "$RAW 이 없거나 0바이트다 — 아무 표도 짓지 않았다(앞 판본 유지)"
LOCK="${QL_BUILD_LOCK_FILE:-/tmp/quant_ledger_build.lock}"
exec 9>"$LOCK"
flock -n 9 || finish 3 "macro stage 건너뜀" "다른 빌드가 $LOCK 을 쥐고 있다 — 아무 표도 짓지 않았다(앞 판본 유지)"

rm -rf "$ROOT/stage/_tmp"          # 앞 실행이 시간에 끊겨 남긴 임시 파일 — 이 루트는 이 스크립트만 쓰고 지금 락을 쥐고 있다
OUT=$(timeout -k 10 "$L" .venv/bin/python - "$RAW" "$ROOT/snapshots" <<'PY' 2>&1
import sys
from pathlib import Path

from stage import snapshot

root = Path(sys.argv[2])
snap = snapshot.make_snapshot({"macro": Path(sys.argv[1])}, root)
print(snapshot.gc(root, keep=1).summary())
print(f"snapshot={snap.snapshot_id}")
PY
)
RC=$?
echo "$OUT"
[ "$RC" -eq 0 ] || finish 1 "macro stage 실패" "스냅샷 rc=$RC (124 = 17:50 에 끊음) | $(tail -1 <<< "$OUT")"
SNAP=$(sed -n 's/^snapshot=//p' <<< "$OUT")

FAILED=""; REJECTED=""
for t in $TABLES; do
  L=$(left)
  if [ "$L" -le 0 ]; then FAILED="$FAILED $t(시간)"; continue; fi
  MEM=4GB
  [ "$t" != stg_macro_opt_daily ] || MEM=2GB   # 985만 행 — 4GB 상한이면 실제로 4.6GB, 2GB 면 2.9GB 를 쓰고 값은 같다
  OUT=$(timeout -k 10 "$L" .venv/bin/python -m stage --table "$t" --snapshot-id "$SNAP" --basis evening --memory-limit "$MEM" \
    --stage-root "$ROOT/stage" --snapshot-root "$ROOT/snapshots" 2>&1)
  RC=$?
  echo "$OUT"
  rm -rf "$ROOT/stage/_tmp"        # 끊긴 빌드가 디스크로 넘긴 임시 파일(옵션 표는 수 GB)
  ROWS=$(sed -n 's/^  G5 fail  *\(행 [^ ]* → [0-9]*\) .*/ · \1/p' <<< "$OUT")
  if [ "$RC" -ne 0 ]; then FAILED="$FAILED $t(rc=$RC$ROWS)"
  elif ! grep -q '^ok .* reject=0 ' <<< "$OUT"; then REJECTED="$REJECTED $t"
  fi
done
[ -z "$FAILED" ] || finish 1 "macro stage 일부 못 지음" "앞 판본 유지:$FAILED | 버린 행 있음:${REJECTED:- 없음} | snapshot=$SNAP (rc 124 = 17:50 에 끊음)"
[ -z "$REJECTED" ] || finish 0 "macro stage 버린 행 있음" "새 판본은 섰다 — 날짜 · 키를 못 읽은 행은 _reject/ 에 있다:$REJECTED | snapshot=$SNAP"
