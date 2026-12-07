"""CLI — `PYTHONPATH=src python -m stage --table stg_price_daily [--snapshot-id ID]`.

스냅샷이 없으면 rules 가 필요로 하는 DB 만 VACUUM INTO 로 새로 뜬다.
`--basis evening|morning` 은 빌드 id 접두어(`e_`/`m_`)와 MANIFEST 의 `basis` 를 정한다 —
하루 2판(저녁 잠정·아침 확정) 규약, 플랜 v2 Task B.1.

아침(m_) 빌드에서 `morning_reuse` 표(stg_fin_wise·_q)는 먼저 저녁 판 재사용을 시도한다(`reuse.py`, 묶음 7-3).
재사용이면 결과 줄에 `reused_from=<e_ id>` 가 붙고(끝은 그대로 `<초>s` — `run_stage_all.sh` 해석 불변),
아니면 `reuse_declined reason=…` 한 줄 뒤 일반 빌드다. 끄기: `<stage-root>/REUSE_OFF` 파일.

조각 대상 표(`TableRule.sliced` — WISE blob 8표, 플랜 2026-12-07-stage-wise-slices.md)는 그다음에 조각 길
(`slice_build.py`)을 탄다: 원장이 그대로인 지난 수집일은 앞 판 파일을 잇고 바뀐 수집일만 짓는다. 결과 줄에
`slice=<built|declined|gate_failed|integrity> slices=<이음>/<지음>/<재검증>` 이 붙는다(끝은 그대로 `<초>s`).
조각 길이 못 서면 사유 한 줄(`slice_declined reason=…` · `slice_gate_failed …` · `slice_integrity detail=…`) 뒤
일반 빌드다 — 최종 판정은 일반 빌드가 낸다(P1). 지난 수집일을 다시 지었거나(`slice_rebuilt fetched_date=… reason=…`)
전 수집일을 지었으면(`slice_all_dates reason=…`) 그 까닭도 한 줄씩 찍는다. 그 줄들은 `scripts/stage_slice_notify.sh` 가
알림으로 올린다.
끄기: `<stage-root>/SLICE_OFF` 파일.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import build, model, reuse, rules, slice_build, snapshot


def main(argv: list[str] | None = None) -> int:
    base = Path(os.environ.get("QL_HOME") or Path(__file__).resolve().parents[2])
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--table", required=True, choices=sorted(rules.RULES))
    ap.add_argument("--raw-dir", type=Path, default=base / "data" / "raw")
    ap.add_argument("--stage-root", type=Path, default=base / "data" / "stage")
    ap.add_argument("--snapshot-root", type=Path, default=base / "data" / "snapshots")
    ap.add_argument("--snapshot-id", help="기존 스냅샷 재사용 (재현성 검증용)")
    ap.add_argument("--baseline", type=Path, default=None,
                    help="게이트 임계·빌드 입력 baseline.json(기본 <stage-root>/baseline.json) — 저녁 DART 판"
                         "(D13 · N-62)은 모델 DB stage 루트에 짓고 연구 stage 루트의 파일을 쓴다(사본을 두면 갈린다)")
    ap.add_argument("--build-id")
    ap.add_argument("--basis", choices=sorted(model.BASIS_PREFIX), default=model.BASIS_MANUAL,
                    help="빌드 판 구분 — evening=e_ · morning=m_ · manual=b_ (기본)")
    ap.add_argument("--memory-limit", default="6GB")
    ap.add_argument("--threads", type=int, default=3)
    ap.add_argument("--g2", type=float, help="G2 임계 override")
    ap.add_argument("--g7", type=float, help="G7 임계 override")
    a = ap.parse_args(argv)

    rule = rules.RULES[a.table]
    if a.snapshot_id:
        snap = snapshot.load_snapshot(a.snapshot_root / a.snapshot_id)
    else:
        dbs = {s.db for s in rule.sources} | ({rule.cross_check.db} if rule.cross_check else set())
        files = {**rules.LEDGER_FILES, **rules.SOLO_LEDGER_FILES}   # 연구 세트 밖 원장도 단독 빌드는 뜬다
        raw = {db: a.raw_dir / files[db] for db in sorted(dbs)}
        print(f"snapshot: VACUUM INTO {sorted(dbs)} → {a.snapshot_root}", flush=True)
        snap = snapshot.make_snapshot(raw, a.snapshot_root)
    print(f"snapshot={snap.snapshot_id} " + " ".join(
        f"{k}={v.bytes / 1e9:.2f}GB" for k, v in snap.files.items()), flush=True)
    thr = {k: v for k, v in (("G2", a.g2), ("G7", a.g7)) if v is not None}
    fx = Path(__file__).parent / "fixtures" / f"{a.table}.json"   # 골든 픽스처는 코드와 함께 산다
    bid = a.build_id or model.make_build_id(a.basis)   # --build-id 를 주면 그 접두어가 basis 다
    code_rev = reuse.deployed_rev()                     # 코드 루트 배포 rev — 기록·아침 재사용 판정 ④
    r: build.BuildResult | None = None
    if rule.morning_reuse and model.basis_of_build_id(bid) == "morning":
        try:
            r = reuse.try_reuse(rule, snap, a.stage_root, bid, code_rev=code_rev,
                                fixtures_path=fx if fx.exists() else None, gate_thresholds=thr)
        except reuse.Declined as e:
            print(f"reuse_declined reason={e.reason}", flush=True)
        except Exception as e:  # noqa: BLE001  # reason: 재사용 실패는 사유만 남기고 일반 빌드로 간다(P1)
            print(f"reuse_declined reason=error {type(e).__name__}: {e}", flush=True)
    sliced = ""
    if r is None and rule.sliced:
        status = slice_build.SliceStatus
        try:
            out = slice_build.build_sliced(
                rule, snap, a.stage_root, build_id=bid, gate_thresholds=thr,
                fixtures_path=fx if fx.exists() else None, baseline_path=a.baseline,
                memory_limit=a.memory_limit, threads=a.threads, code_rev=code_rev)
        except Exception as e:  # noqa: BLE001  # reason: 조각 길 실패는 사유만 남기고 일반 빌드로 간다(P1)
            out = slice_build.SliceOutcome(status.DECLINED, f"error {type(e).__name__}: {e}")
        for note in out.notes:
            print(note, flush=True)
        if out.integrity is not None:
            print(f"slice_integrity detail={out.integrity}", flush=True)
        if out.status is status.BUILT:
            r = out.result
            sliced = f" slice=built slices={out.n_reused}/{out.n_built}/{out.n_verified}"
        elif out.status is status.DECLINED:
            print(f"slice_declined reason={out.reason}", flush=True)
            sliced = " slice=declined"
        elif out.status is status.GATE_FAILED:
            print(f"slice_gate_failed {out.reason}", flush=True)
            sliced = " slice=gate_failed"
        else:
            sliced = " slice=integrity"
    if r is None:
        r = build.build_table(rule, snap, a.stage_root, build_id=bid, gate_thresholds=thr,
                              fixtures_path=fx if fx.exists() else None, baseline_path=a.baseline,
                              memory_limit=a.memory_limit, threads=a.threads, code_rev=code_rev)
    reused = f" reused_from={r.reused_from}" if r.reused_from else ""
    print(f"{r.status.value} table={r.table} build={r.build_id} "
          f"basis={model.basis_of_build_id(r.build_id)} rows={r.n_rows:,} src={r.n_src:,} "
          f"dedup={r.n_dedup:,} reject={r.n_reject:,} hash={r.content_hash}{reused}{sliced} "
          f"{r.elapsed_s}s")
    for g in r.gates:
        print(f"  {g.name} {g.status.value:5s} {g.detail}  {g.metrics}")
    if r.failed_report:
        print(f"  failed report: {r.failed_report}")
    return 0 if r.ok else 1


if __name__ == "__main__":
    sys.exit(main())
