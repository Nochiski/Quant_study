#!/usr/bin/env bash
# 잠정·확정 빌드 공통 체인 — 플랜 v2 §4 Task B.1. 저녁(잠정)·아침(확정)이 같은 순서를 돈다.
#   사용: scripts/build_chain.sh <evening|morning> --date YYYYMMDD [--dry-run]
#   호출: scripts/build_evening.sh (21:20 KST 크론, 결정 11) · scripts/build_morning.sh (daily_build.sh 안)
#   순서: 빌드 락 → 원장 스냅샷 5 DB → 문서 프리패스(있을 때) → stage 전량(basis) → stage 건전성 C1~C6
#         → equity 전량(basis) → 매크로 계열(기록형, N-101) → equity catalog → equity contract(기록형) → 인계 JSON
#         → _READY.json 완료 신호 → 스냅샷·_pinned GC → 알림
#   저녁·아침의 차이는 basis(빌드 id 접두어 e_/m_)·대상일·로그 디렉토리뿐이라 한 파일에 둔다.
#   두 체인이 갈라지면 잠정판과 확정판이 조용히 다른 규칙으로 지어진다.
#   로그: logs/<basis>/build_<D>.log (단계별 상세는 기존 위치 logs/stage_all/·logs/equity/ 그대로)
#   알림: 성공 info "잠정판 준비 hh:mm (stage n분·equity n분)" · 실패 단계에서 crit (결정 V2-7)
set -uo pipefail
cd $HOME/quant-ledger || { echo "quant-ledger 홈으로 이동 실패 — 잘못된 디렉토리에서 빌드하지 않는다" >&2; exit 4; }
export QL_HOME="$HOME/quant-ledger" PYTHONPATH="$HOME/quant-ledger/src"
PY=.venv/bin/python

BASIS="${1:?usage: build_chain.sh <evening|morning> --date YYYYMMDD [--dry-run]}"; shift
case "$BASIS" in
  evening) LABEL="잠정판" ;;
  morning) LABEL="확정판" ;;
  *) echo "unknown basis: $BASIS (allowed: evening, morning)" >&2; exit 2 ;;
esac
D=""; DRY=""
while [ $# -gt 0 ]; do
  case "$1" in
    --date) D="$2"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    *) echo "unknown arg: $1" >&2; exit 2 ;;
  esac
done
D="${D:-$(TZ=Asia/Seoul date +%Y%m%d)}"
kst() { TZ=Asia/Seoul date '+%m-%d %H:%M:%S KST'; }
# 아직 오지 않은 D(오타)로 판이 서면 'D 가 앞설 때만 갱신'(N-24 3.8) 때문에 최신판 포인터·완료 신호가 그 날짜에
# 묶인다. 인자 오류라 rc 2(알 수 없는 basis·인자와 같다). 저녁 잠정판은 D = 오늘, 아침 확정판은 D = 전 거래일이다.
TODAY_KST=$(TZ=Asia/Seoul date +%Y%m%d)
if [[ "$D" > "$TODAY_KST" ]]; then
  echo "D=$D 가 오늘(KST $TODAY_KST)보다 뒤다 — 아직 오지 않은 날의 판은 짓지 않는다(--date 오타?)" >&2
  exit 2
fi

if [ -n "$DRY" ]; then
  # 계획만 출력한다 — 락·스냅샷·빌드·알림 전부 없음 (결정 V2-7 의 유일한 예외)
  echo "════ dry-run build_chain basis=$BASIS D=$D $(kst) ════"
  echo "  1. 빌드 락 /tmp/quant_ledger_build.lock flock -n (자식은 QL_BUILD_LOCK_HELD=1)"
  echo "  2. 스냅샷: stage.snapshot.make_snapshot(data/raw 5 DB → data/snapshots/snap_<ts>)"
  echo "  3. 문서:   scripts/doc_prepass_daily.sh <snap>   (스크립트가 있을 때만·기록형)"
  echo "  4. stage:  scripts/run_stage_all.sh <snap> --basis $BASIS   (62표 — doc 4표는 skipped.txt, 실측 43~66분)"
  echo "  5. 건전성: $PY -m stage.health --basis $BASIS --date $D --built-on $(TZ=Asia/Seoul date +%Y%m%d) --out logs/health/stage_${D}_${BASIS}.json"
  echo "  6. equity: scripts/equity_rebuild_all.sh $BASIS --basis $BASIS   (29표, 실측 9~11분)"
  echo "  7. 카탈로그: 매크로 계열 1표(macro_step, 기록형 · 120초 상한) → $PY -m equity catalog"
  echo "  8. 계약:   $PY -m equity contract --engine-src \$QL_HOME/_engine   (기록형 — 판정에 넣지 않는다)"
  echo "  9. 인계:   data/deliver/latest_${BASIS}.json + data/deliver/history/${D}_${BASIS}.json"
  echo " 10. 완료신호: data/stage/_READY.json · data/equity/_READY.json   (stage·equity 둘 다 ok 일 때만)"
  echo " 11. GC:     stage.snapshot.gc(keep=3 = snapshot.KEEP_DEFAULT, protect=현재 판이 선 snapshot_id) + equity.inputs.gc_pinned(이력 30일·월말 보호)"
  echo " 12. 알림:   info \"$LABEL 준비 hh:mm\" (실패 단계에서 crit)"
  echo "════ dry-run 종료 (원장·스냅샷·판 무변경, 알림 없음) ════"
  exit 0
fi

LOCK=/tmp/quant_ledger_build.lock
if [ -z "${QL_BUILD_LOCK_HELD:-}" ]; then
  exec 9>"$LOCK"
  if ! flock -n 9; then
    scripts/notify.sh warn "$LABEL 빌드 락 실패" "다른 빌드가 $LOCK 을 쥐고 있다 — basis=$BASIS D=$D 이번 실행 건너뜀"
    exit 3
  fi
  export QL_BUILD_LOCK_HELD=1
fi

mkdir -p "logs/$BASIS" logs/health data/deliver/history
LOG="logs/$BASIS/build_${D}.log"
RUN=$(mktemp)
FAILED=""
FAILED_SOFT=""     # 기록형 단계(문서 프리패스·소비자 계약) — warn 만 내고 판정·rc 는 건드리지 않는다
MACRO_WHY=""
SNAP=""; STARTED_ISO=""; STAGE_S=0; EQUITY_S=0; H_STAGE="fail"; H_EQUITY="fail"
step() {
  local name="$1"; shift
  echo "──── $name 시작 $(kst) ────"
  "$@"; local rc=$?
  echo "──── $name 종료 rc=$rc $(kst) ────"
  if [ "$rc" -ne 0 ]; then FAILED="$FAILED $name(rc=$rc)"; return 1; fi
  return 0
}
step_soft() {
  # 판이 서는지와 무관한 단계. 실패해도 H_* 도 rc 도 안 바꾸고 FAILED_SOFT 에만 남긴다 —
  # 문서 프리패스가 없어서, 또는 엔진 사본이 낡아서 확정판을 못 내보내는 일은 없어야 한다.
  local name="$1"; shift
  echo "──── $name 시작 $(kst) ────"
  "$@"; local rc=$?
  echo "──── $name 종료 rc=$rc $(kst) ────"
  if [ "$rc" -ne 0 ]; then FAILED_SOFT="$FAILED_SOFT $name(rc=$rc)"; fi
  return 0
}
snapshot_step() {
  # 5 DB 전부 뜬다. stg_price_daily 의 G9 가 kiwoom 원장을 직접 조인하므로 부분 스냅샷은 금지
  # (STAGE_DESIGN §2). 저녁 체인은 키움이 끝나면 바로 호출되고 dart.db 는 아직 쓰는 중일 수 있다 —
  # 그날 DART 분은 아침 확정판에 들어온다.
  local out; out=$(mktemp)
  # raw 락은 잡지 않는다. 스냅샷은 읽기 전용 연결의 VACUUM INTO 라 트랜잭션 일관 사본이고, 저녁에는 DART 갈래가
  # 설계상 아직 쓰는 중일 수 있다(플랜 §2 — DART 는 저녁 스코어링 경로 밖). 락을 잡으면 DART 가 끝날 때까지
  # 잠정 빌드가 밀린다(검수 R4-01).
  $PY - "$out" <<'PY'
import sys
from pathlib import Path

from stage import rules, snapshot

raw = {db: Path("data/raw") / name for db, name in rules.LEDGER_FILES.items()}
snap = snapshot.make_snapshot(raw, Path("data/snapshots"))
sizes = " ".join(f"{k}={v.bytes / 1e9:.2f}GB" for k, v in snap.files.items())
print(f"  스냅샷 {snap.snapshot_id} {sizes}")
Path(sys.argv[1]).write_text(snap.snapshot_id, encoding="utf-8")
PY
  local rc=$?
  SNAP=$(cat "$out" 2>/dev/null)
  rm -f "$out"
  [ "$rc" -eq 0 ] && [ -n "$SNAP" ]
}
stage_step() {
  # run_stage_all 은 표가 폐기돼도 rc 0 으로 끝까지 간다 — 판정은 다음 단계(stage.health)가 한다.
  scripts/run_stage_all.sh "$SNAP" --basis "$BASIS" || return 1
  tail -n 3 logs/stage_all/summary.tsv
}
health_step() {
  local skip; skip=$(cat logs/stage_all/skipped.txt 2>/dev/null)
  # --date 는 대상 거래일(아침 확정판은 T-1), --built-on 은 판이 커밋된 오늘(KST). C1·C2·C5 는 후자로 본다.
  $PY -m stage.health --stage-root data/stage --basis "$BASIS" --date "$D" \
     --built-on "$(TZ=Asia/Seoul date +%Y%m%d)" \
     --out "logs/health/stage_${D}_${BASIS}.json" --skip "${skip:-}" --started-at "$STARTED_ISO"
}
equity_step() { scripts/equity_rebuild_all.sh "${BASIS}_${D}" --basis "$BASIS"; }   # 로그 logs/equity/rebuild_<basis>_<D>/
# `macro_series` 의 MANIFEST 를 못 읽으면 카탈로그와 인계 파일이 함께 멈춘다 — 표를 `_failed/` 로 옮겨 두고 이 표 없이 간다.
# 지우지 않는다. 읽어 보는 일 자체가 안 되면(파이썬 · import 실패) 건드리지 않는다 — 'unreadable' 이 찍힐 때만 옮긴다.
macro_set_aside() {
  local table=data/equity/macro_series away why
  [ -e "$table/MANIFEST.json" ] || return 0
  why=$($PY - "$table/MANIFEST.json" <<'PY'
import sys
from pathlib import Path

from stage import manifest

try:
    manifest.load(Path(sys.argv[1]))
except Exception as e:  # noqa: BLE001  # reason: 까닭이 무엇이든 못 읽으면 카탈로그가 멈춘다
    print("unreadable", type(e).__name__)
PY
  )
  [[ "$why" == unreadable* ]] || return 0
  away="data/equity/_failed/macro_series_$(date -u +%Y%m%dT%H%M%SZ)"
  mkdir -p data/equity/_failed && mv "$table" "$away" || return 0
  MACRO_WHY="매크로 표를 $away 로 옮겼다 | "
  scripts/notify.sh warn "매크로 표를 옆으로 옮겼다" "D=$D MANIFEST.json 을 못 읽는다(${why#unreadable }) — $away. 다음 실행이 새로 짓는다"
}
# 매크로 계열(N-101) — 연구 stage 와 따로 저녁에 지어 둔 매크로 stage(scripts/macro_stage.sh)로 `macro_series` 1표를 짓는다.
# 실패해도 앞 판본을 쓰면 되는 표라 `equity_order.txt`(한 표 실패 = 전부 되돌림)에 넣지 않는다. 카탈로그 앞이어야 한다 —
# 뒤에 지으면 화면이 카탈로그를 낡은 것으로 본다. stage 도 표도 없는 서버에서는 아무것도 하지 않는다.
macro_step() {
  if [ ! -e data/macro_db/stage ] && [ ! -e data/equity/macro_series ]; then
    echo "  매크로 stage 없음 — 짓지 않는다"; return 0
  fi
  local out rc alert
  out=$(timeout -k 10 120 $PY -m equity --stage-root data/macro_db/stage build macro_series \
    --basis "$BASIS" --memory-limit 4GB 2>&1); rc=$?
  echo "$out"
  alert=$(sed -n 's/^  EG_macro_alert pass  *\(warn: .*\)  {.*/\1/p' <<< "$out")
  [ -z "$alert" ] || scripts/notify.sh warn "매크로 값 확인" "D=$D 새 판본은 섰다 — ${alert#warn: }"
  # 실패한 까닭 — 처음 걸린 게이트의 설명, 게이트까지 못 갔으면 마지막 줄. 끝의 warn 본문에 싣는다
  if [ "$rc" -ne 0 ]; then
    MACRO_WHY=$(sed -n 's/^  \(EG[^ ]*\)  *fail  *\(.*\)  {.*/\1 \2/p' <<< "$out" | head -1)
    MACRO_WHY="매크로 앞 판본 유지: ${MACRO_WHY:-$(tail -1 <<< "$out")} | "
  fi
  macro_set_aside
  return "$rc"
}
catalog_step() { $PY -m equity catalog; }
# 카탈로그가 뺀 뷰(`catalog.BROKEN`)가 있으면 그 줄을 찍고 실패로 끝난다 — 카탈로그 자체는 섰다
broken_view_step() { ! grep '": "broken: ' data/equity/_catalog_meta.json; }
# EGC 소비자 계약 — 제품 백테스트가 쓰는 워크벤치 어댑터(`_engine/strategy_workbench`)가 이 판을
# 읽을 수 있는지 본다(DEFECT-C05·#372). `_engine` 은 deploy.sh 가 저장소 backend/src/strategy_workbench/
# 에서 민다. 사건은 카탈로그 뷰를 함께 읽어 catalog 단계 뒤에 돈다.
contract_step() { $PY -m equity contract --engine-src "$QL_HOME/_engine"; }
deliver_step() {
  # Kael-alpha·워치독이 읽는 인계 파일. latest_* 는 D 가 앞서거나 같은 성공 판으로만 덮어쓰고
  # history/ 는 영구 보관한다(B.3 ①층, N-24 3.8).
  $PY - "$D" "$BASIS" "$SNAP" "$STAGE_S" "$EQUITY_S" "$H_STAGE" "$H_EQUITY" <<'PY'
import datetime as dt
import json
import os
import sys
from pathlib import Path

date, basis, snap, stage_s, equity_s, h_stage, h_equity = sys.argv[1:8]


def current_builds(root: Path) -> dict[str, str]:
    """표 → 현재 판 build_id. MANIFEST 포인터가 정본이다(맨 glob 금지 계약)."""
    out: dict[str, str] = {}
    for path in sorted(root.glob("*/MANIFEST.json")):
        cur = json.loads(path.read_text(encoding="utf-8")).get("current_build")
        if cur:
            out[path.parent.name] = cur
    return out


home = os.environ.get("QL_HOME", ".")
payload = {
    "date": date,
    "basis": basis,
    "generated_at": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "stage_snapshot_id": snap,
    "stage_builds": current_builds(Path("data/stage")),
    "equity_builds": current_builds(Path("data/equity")),
    "equity_root": os.path.join(home, "data", "equity"),
    "elapsed_s": {"stage": int(stage_s), "equity": int(equity_s)},
    "health": {"stage": h_stage, "equity": h_equity},
}
text = json.dumps(payload, ensure_ascii=False, indent=1)
Path("data/deliver/history").mkdir(parents=True, exist_ok=True)
Path(f"data/deliver/history/{date}_{basis}.json").write_text(text, encoding="utf-8")
latest = Path(f"data/deliver/latest_{basis}.json")
try:
    cur = str(json.loads(latest.read_text(encoding="utf-8"))["date"])
except (OSError, ValueError, KeyError, TypeError):
    cur = ""
# 다음 D 를 지은 뒤 놓친 옛 D 를 손으로 다시 지어도 최신판 포인터가 뒤로 가지 않게 한다(N-24 3.8).
# 포인터가 없거나 그 D 를 읽을 수 없으면 지금처럼 쓴다. D 는 YYYYMMDD 라 문자열 순서가 날짜 순서다.
older = cur.isdigit() and date < cur      # ready_step 과 같은 판정(같은 모양)
if h_stage == "ok" and h_equity == "ok" and not older:
    # latest_* 는 소비자(Kael-alpha)가 읽는 포인터 — 실패 판으로 덮으면 health 를 안 읽는 소비자에게
    # 어제 판이 오늘 판처럼 보인다. 실패는 history 에만 남기고 latest_* 는 마지막 성공 판을 유지한다.
    latest.write_text(text, encoding="utf-8")
    print(f"  인계 latest_{basis}.json stage {len(payload['stage_builds'])}표 "
          f"equity {len(payload['equity_builds'])}표 snapshot={snap}")
elif h_stage == "ok" and h_equity == "ok":
    print(f"  인계 history/{date}_{basis}.json 만 기록 (latest_{basis}.json 은 더 새 D={cur} 유지 — "
          f"옛 D 재빌드는 최신판 포인터를 되돌리지 않는다)")
else:
    print(f"  인계 history/{date}_{basis}.json 만 기록 (stage={h_stage} equity={h_equity} — "
          f"latest_{basis}.json 은 마지막 성공 판 유지)")
PY
}
ready_step() {
  # 공유 소비자(상목 SFTP)는 `data/deliver` 를 볼 수 없다 — 바인드된 것은 raw·stage·equity 3개뿐이라
  # 표별 MANIFEST.json 을 직접 읽을 수밖에 없고, 빌드가 도는 중인지 끝났는지 알 방법이 없었다(DEFECT-B04).
  # 두 루트에 완료 신호를 원자 기록한다. 실패 판에서는 부르지 않으므로 마지막 성공 판 신호가 남는다.
  # 옛 D 재빌드도 더 새 D 의 신호를 덮지 않는다(인계 포인터와 같은 규칙, N-24 3.8).
  $PY - "$D" "$BASIS" <<'PY'
import datetime as dt
import json
import os
import sys
from pathlib import Path

date, basis = sys.argv[1], sys.argv[2]
stamp = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def current_builds(root: Path) -> dict[str, str]:
    """표 → 현재 판 build_id. deliver_step 과 같은 규약(MANIFEST 포인터가 정본)."""
    out: dict[str, str] = {}
    for path in sorted(root.glob("*/MANIFEST.json")):
        cur = json.loads(path.read_text(encoding="utf-8")).get("current_build")
        if cur:
            out[path.parent.name] = cur
    return out


for root in (Path("data/stage"), Path("data/equity")):
    ready = root / "_READY.json"
    try:
        cur = str(json.loads(ready.read_text(encoding="utf-8"))["date"])
    except (OSError, ValueError, KeyError, TypeError):
        cur = ""
    # basis 공용 파일이라 D 만 본다. 파일이 없거나 D 를 읽을 수 없으면(date 없는 옛 형식 포함) 지금처럼 쓴다.
    older = cur.isdigit() and date < cur      # deliver_step 과 같은 판정(같은 모양)
    if older:
        print(f"  완료 신호 유지 {ready} (더 새 D={cur} — 옛 D={date} 재빌드는 완료 신호를 되돌리지 않는다)")
        continue
    payload = {"date": date, "basis": basis, "generated_at_utc": stamp,
               "builds": current_builds(root)}
    tmp = root / "_READY.json.tmp"
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, root / "_READY.json")       # 부분 기록을 읽히지 않는다
    print(f"  완료 신호 {root}/_READY.json {len(payload['builds'])}표 basis={basis} {stamp}")
PY
}
gc_step() {
  # ① 원장 스냅샷 GC(keep=3 = snapshot.KEEP_DEFAULT, 현재 stage 판이 선 스냅샷 보호 — 결정 9)
  # ② equity `_pinned/` GC(플랜 v2 §4 B.3 ③) — 인계 이력 `data/deliver/history/*.json` 이 가리키는
  #    stage 판을 30일간, 월말 확정판(그 달의 마지막 morning 판)은 영구 보호한다. 참조된 stage 판이
  #    남아 있으면 equity 판이 keep 밖으로 지워진 뒤에도 같은 입력으로 재빌드(EG5a)해 스코어를 되짚을 수 있다.
  $PY - <<'PY'
import datetime as dt
import json
from pathlib import Path

from equity import inputs
from stage import snapshot

failed = False
try:
    protect = snapshot.current_snapshot_ids(Path("data/stage"))
    r = snapshot.gc(Path("data/snapshots"), keep=snapshot.KEEP_DEFAULT, protect=protect)
    print(f"  {r.summary()} (보호 {len(protect)}판)")
except OSError as e:
    # 스냅샷 하나를 못 지웠다고 _pinned GC 까지 건너뛰면 두 축이 같이 쌓인다 — 기록하고 계속 간다.
    failed = True
    print(f"  snapshot gc 실패 ({type(e).__name__}: {e}) — _pinned gc 는 계속 진행")

KEEP_DAYS = 30
today = dt.date.today()
by_month: dict[str, tuple[str, Path]] = {}      # 월 → 그 달의 마지막 morning 인계(월말 확정판)
recent: list[Path] = []
for path in sorted(Path("data/deliver/history").glob("*.json")):
    stem = path.stem                             # <YYYYMMDD>_<basis>
    date_s, _, basis = stem.partition("_")
    if len(date_s) != 8 or not date_s.isdigit():
        continue
    d = dt.date(int(date_s[:4]), int(date_s[4:6]), int(date_s[6:8]))
    if (today - d).days <= KEEP_DAYS:
        recent.append(path)
    if basis == "morning":
        month = date_s[:6]
        if month not in by_month or by_month[month][0] < date_s:
            by_month[month] = (date_s, path)
month_end = [p for m, (_, p) in by_month.items() if m < today.strftime("%Y%m")]
ids: set[str] = set()
for path in recent + month_end:
    try:
        rep = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        print(f"  경고: 인계 이력 {path} 을 읽지 못해 보호 목록에서 뺐다")
        continue
    ids.update(str(v) for v in (rep.get("stage_builds") or {}).values())
g = inputs.gc_pinned(Path("data/equity"), protect=ids)
print(f"  _pinned gc: 삭제 {g.n_removed} · 참조 유지 {len(g.kept_referenced)} · 보호 유지 {len(g.kept_protected)}"
      f" · 최신 유지 {len(g.kept_recent)} · 확보 {g.freed_bytes / 1e9:.2f}GB"
      f" (이력 최근 {len(recent)}건 + 월말 {len(month_end)}건 → 보호 id {len(ids)})")
for e in g.errors:
    print(f"  _pinned gc 오류: {e}")
if failed or g.errors:
    raise SystemExit(1)
PY
}
{
echo "════ [$(kst)] build_chain basis=$BASIS D=$D 시작 ════"
T0=$(date +%s)
STARTED_ISO=$(date -u +%FT%TZ)
if step "스냅샷" snapshot_step; then
  # 문서층 증분 프리패스(갈래 5). 스크립트가 없거나 실패하면 stg_doc_* 4표가 종전대로
  # skipped.txt 로 빠질 뿐이라 체인은 계속 간다 — 기록형이다.
  [ -x scripts/doc_prepass_daily.sh ] && step_soft "doc prepass" bash scripts/doc_prepass_daily.sh "$SNAP"
  if step "stage 전량" stage_step; then
    STAGE_S=$(( $(date +%s) - T0 ))
    if step "stage 건전성" health_step; then H_STAGE="ok"; fi
  fi
fi
if [ "$H_STAGE" = "ok" ]; then
  T1=$(date +%s)
  if step "equity 전량" equity_step; then
    step_soft "매크로 계열" macro_step
    if step "equity catalog" catalog_step; then
      H_EQUITY="ok"
      step_soft "카탈로그에서 빠진 뷰" broken_view_step
    fi
  fi
  EQUITY_S=$(( $(date +%s) - T1 ))
  # 계약은 판이 선 뒤에만 의미가 있다. 실패해도 판은 쓸 수 있으므로 elapsed·판정에서 뺀다.
  [ "$H_EQUITY" = "ok" ] && step_soft "equity contract" contract_step
else
  echo "  stage 건전성 실패 — equity 는 어제 판을 유지한다(잘못된 stage 위에 짓지 않는다)"
fi
step "인계 파일" deliver_step
# 인계 파일이 실패한 판은 crit 이다(아래 판정) — 그 판에 완료 신호를 쓰면 latest_* 는 어제 판인데
# _READY.json 만 오늘 판을 선언한다(리뷰 BLK-1). 세 조건이 다 맞을 때만 쓴다.
if [ "$H_STAGE" = "ok" ] && [ "$H_EQUITY" = "ok" ] && [[ "$FAILED" != *"인계 파일"* ]]; then
  step "완료 신호" ready_step
else
  echo "  _READY.json 갱신 안 함 (stage=$H_STAGE equity=$H_EQUITY failed=${FAILED:-없음}) — 소비자는 마지막 성공 판 신호를 계속 본다"
fi
step "스냅샷 GC" gc_step
echo "════ 종료 stage=$H_STAGE equity=$H_EQUITY ${STAGE_S}s+${EQUITY_S}s $(kst) ════"
} > "$RUN" 2>&1
cat "$RUN" >> "$LOG"
SUMMARY=$(printf 'D=%s snapshot=%s stage %s(%d분) equity %s(%d분) | %s' \
  "$D" "${SNAP:-없음}" "$H_STAGE" "$((STAGE_S / 60))" "$H_EQUITY" "$((EQUITY_S / 60))" \
  "$(grep -E '^stage 건전성|^  스냅샷|^  인계|^  snapshot gc' "$RUN" | tail -4 | tr '\n' ' ')" \
  | cut -c1-900 | iconv -c -f UTF-8 -t UTF-8 2>/dev/null)
# 판정: stage·equity 실패 또는 인계 파일 실패 = crit(rc 2). 인계가 실패하면 소비자 포인터가 어제 판이라
# "준비 완료" 를 보내면 안 된다. GC 실패만 남으면 판은 쓸 수 있으니 준비 info + warn 을 따로 보낸다(V2-7).
if [ "$H_STAGE" != "ok" ] || [ "$H_EQUITY" != "ok" ] || [[ "$FAILED" == *"인계 파일"* ]]; then
  scripts/notify.sh crit "$LABEL 빌드 실패${FAILED:+: $FAILED}" "$SUMMARY | 로그 $LOG"
  rm -f "$RUN"; exit 2
fi
scripts/notify.sh info "$LABEL 준비 $(TZ=Asia/Seoul date +%H:%M)" \
  "$LABEL D=$D 준비 완료 (stage $((STAGE_S / 60))분 · equity $((EQUITY_S / 60))분) | $SUMMARY"
if [ -n "$FAILED_SOFT" ]; then
  scripts/notify.sh warn "$LABEL 기록형 단계 실패:$FAILED_SOFT" \
    "판정에는 넣지 않는다(문서 프리패스·매크로 계열·소비자 계약) — $MACRO_WHY$SUMMARY | 로그 $LOG"
fi
if [ -n "$FAILED" ]; then
  scripts/notify.sh warn "$LABEL 빌드 부분 실패: $FAILED" "판은 준비됐으나 후처리가 실패했다 — $SUMMARY | 로그 $LOG"
  rm -f "$RUN"; exit 1
fi
rm -f "$RUN"
