"""stage 건전성 C1~C6 (v1 플랜 P4 Task 4.3 / v2 Task B.1 / C6 = 09-19 감사 B01).

판정은 MANIFEST 와 `_failed/` 만 읽는다 — 원장·스냅샷·parquet 를 열지 않으므로 비용이 0이고
빌드 직후 어느 시점에 돌려도 같은 답이 나온다. C4 의 "재현성" 도 재빌드가 아니라 **직전 판 대비
소스 계수(Σn_src·n_dedup·n_reject)가 그대로인 표는 content_hash 도 그대로여야 한다** 는 술어다.

`--basis` 접두어 규약(e_/m_/b_)은 C1 의 판정 근거라 여기서 함께 검증한다.
"""
import datetime as dt
import json
from pathlib import Path

import pytest
from stage import freshness, health, manifest, model

DATE = "20260911"
# KST 2026-09-11 08:10 — 아침 확정판(UTC 로는 전날 23:10 이다)
PREV_BID = "m_20260910T231000_000000Z"
# KST 2026-09-11 18:15 — 저녁 잠정판
CUR_BID = "e_20260911T091500_000000Z"
CUR_BUILT_AT = "2026-09-11T09:35:00+00:00"
TABLES = {"stg_a": "append_only", "stg_b": "upsert"}


def _commit(table_root: Path, build_id: str, *, n_rows: int, content_hash: str, n_src: int,
            built_at_utc: str, n_dedup: int = 0, n_reject: int = 0,
            max_available_date: str | None = None, max_observed_date: str | None = None,
            partitions: list[dict[str, object]] | None = None, rules_version: str = "2.2.3") -> None:
    manifest.commit(table_root, manifest.BuildRecord(
        build_id=build_id, snapshot_id="snap_t", rules_version=rules_version,
        built_at_utc=built_at_utc, n_rows=n_rows, content_hash=content_hash,
        partitions=partitions or [],
        gates=[{"name": "G1", "status": "pass", "detail": "",
                "metrics": {"n_src": n_src, "fanout": 1, "n_dedup": n_dedup,
                            "n_reject": n_reject, "n_stage": n_rows}}],
        max_available_date=max_available_date, max_observed_date=max_observed_date))


def _tree(tmp_path: Path, make_stage_tree, table: str) -> Path:
    """표 하나에 아침 판 → 저녁 판 순으로 두 판을 쌓는다. 계수·해시는 기본값이 통과하게."""
    t = make_stage_tree(tmp_path, table, [{"k": "1"}], build_id="b_seed")
    _commit(t.table_root, PREV_BID, n_rows=10, content_hash="10:aa", n_src=10,
            built_at_utc="2026-09-10T23:30:00+00:00")
    _commit(t.table_root, CUR_BID, n_rows=12, content_hash="12:bb", n_src=12,
            built_at_utc=CUR_BUILT_AT)
    return t.stage_root


def _run(stage_root: Path, *, tables: dict[str, str] | None = None,
         skip: tuple[str, ...] = (), started_at: str | None = None,
         budget_s: int = health.BUDGET_S_DEFAULT) -> health.StageHealth:
    return health.check_stage(stage_root, basis="evening", date_kst=DATE,
                              tables=tables or TABLES, skip=skip, started_at=started_at,
                              budget_s=budget_s)


def _check(r: health.StageHealth, name: str) -> health.Check:
    return next(c for c in r.checks if c.name == name)


def _all(tmp_path: Path, make_stage_tree) -> Path:
    roots = [_tree(tmp_path, make_stage_tree, t) for t in TABLES]
    return roots[0]


# ── C1 오늘 판·basis 일치 ───────────────────────────────────────────────────


def test_every_check_passes_on_a_clean_two_build_tree(tmp_path: Path, make_stage_tree) -> None:
    r = _run(_all(tmp_path, make_stage_tree))
    assert r.ok, [(c.name, c.detail) for c in r.checks if c.status is health.Status.FAIL]
    assert [c.name for c in r.checks] == ["C1", "C2", "C3", "C4", "C5", "C6"]
    # stg_a·stg_b 는 freshness 미선언 표라 C6 는 사유를 남기고 SKIP 한다
    assert "pass 5/6" in r.summary() and r.basis == "evening" and r.date == DATE


def test_c1_flags_a_table_left_on_yesterdays_build(tmp_path: Path, make_stage_tree) -> None:
    root = _all(tmp_path, make_stage_tree)
    _commit(root / "stg_b", "e_20260910T091500_000000Z", n_rows=12, content_hash="12:bb",
            n_src=12, built_at_utc="2026-09-10T09:35:00+00:00")     # 어제 저녁 판이 현재 판
    c1 = _check(_run(root), "C1")
    assert c1.status is health.Status.FAIL
    assert c1.metrics["stale"] == ["stg_b"] and "stg_b" in c1.detail


def test_c1_flags_a_table_built_on_another_basis(tmp_path: Path, make_stage_tree) -> None:
    """아침 판 위에 저녁 판정을 돌리면 basis 불일치로 걸린다 — 판이 안 바뀐 것을 못 보면 안 된다."""
    root = _all(tmp_path, make_stage_tree)
    _commit(root / "stg_b", "m_20260910T231500_000000Z", n_rows=12, content_hash="12:bb",
            n_src=12, built_at_utc=CUR_BUILT_AT)
    c1 = _check(_run(root), "C1")
    assert c1.status is health.Status.FAIL
    assert c1.metrics["basis_mismatch"] == ["stg_b"]


def test_c1_uses_chain_start_instead_of_kst_date_when_started_at_is_given(
        tmp_path: Path, make_stage_tree) -> None:
    """자정을 넘긴 체인: 23:40 KST 에 커밋된 판은 KST 날짜가 어제지만 체인 시작(23:36) 뒤라 오늘 판이다.
    반대로 KST 날짜가 오늘이어도 체인 시작 전에 커밋된 판은 오늘 판이 아니다."""
    root = _all(tmp_path, make_stage_tree)
    _commit(root / "stg_a", "e_20260910T144000_000000Z", n_rows=12, content_hash="12:bb",
            n_src=12, built_at_utc="2026-09-10T14:40:00+00:00")     # KST 09-10 23:40
    c1 = _check(_run(root, started_at="2026-09-10T14:36:00+00:00"), "C1")   # 체인 시작 23:36 KST
    assert c1.status is health.Status.PASS and c1.metrics["stale"] == []
    assert "체인 시작(23:36 KST) 이후" in c1.detail
    c1 = _check(_run(root), "C1")                                     # started_at 없으면 종전대로 날짜
    assert c1.status is health.Status.FAIL and c1.metrics["stale"] == ["stg_a"]
    c1 = _check(_run(root, started_at="2026-09-11T10:00:00+00:00"), "C1")   # 둘 다 시작 전 판
    assert c1.status is health.Status.FAIL and c1.metrics["stale"] == ["stg_a", "stg_b"]


def test_c1_reports_a_table_with_no_manifest_as_missing(tmp_path: Path, make_stage_tree) -> None:
    root = _all(tmp_path, make_stage_tree)
    c1 = _check(_run(root, tables={**TABLES, "stg_never": "append_only"}), "C1")
    assert c1.status is health.Status.FAIL and c1.metrics["missing"] == ["stg_never"]


def test_skipped_tables_are_excluded_from_c1(tmp_path: Path, make_stage_tree) -> None:
    """문서층 4표는 프리패스 캐시가 없으면 run_stage_all 이 건너뛴다 — 의도된 동결이라 FAIL 이 아니다."""
    root = _all(tmp_path, make_stage_tree)
    r = _run(root, tables={**TABLES, "stg_doc_meta": "append_only"}, skip=("stg_doc_meta",))
    c1 = _check(r, "C1")
    assert c1.status is health.Status.PASS and c1.metrics["skipped"] == ["stg_doc_meta"]
    assert r.ok


# ── C2 오늘 `_failed` 0 ─────────────────────────────────────────────────────


def test_c2_counts_only_failed_reports_from_today(tmp_path: Path, make_stage_tree) -> None:
    root = _all(tmp_path, make_stage_tree)
    failed = root / "_failed"
    failed.mkdir()
    (failed / "e_20260901T091500_000000Z.json").write_text("{}", encoding="utf-8")  # 지난달
    assert _check(_run(root), "C2").status is health.Status.PASS
    (failed / "e_20260911T092000_000000Z.json").write_text("{}", encoding="utf-8")
    c2 = _check(_run(root), "C2")
    assert c2.status is health.Status.FAIL
    assert c2.metrics["today"] == ["e_20260911T092000_000000Z"]


def test_c2_with_started_at_ignores_failures_from_an_earlier_run_the_same_day(
        tmp_path: Path, make_stage_tree) -> None:
    """09-12 12:49 실측: 10:11 실행이 남긴 폐기 파일이 12:00 재실행의 C2 를 깨뜨렸다. 체인 시작 시각을 주면
    그 이후의 폐기만 센다 — 같은 날 앞선 실행의 폐기는 고쳐서 다시 지은 것이라 이번 판의 문제가 아니다."""
    root = _all(tmp_path, make_stage_tree)
    failed = root / "_failed"
    failed.mkdir()
    (failed / "e_20260911T012000_000000Z.json").write_text("{}", encoding="utf-8")   # 오늘 10:20 KST, 이전 실행
    c2 = _check(_run(root, started_at="2026-09-11T02:00:00+00:00"), "C2")             # 체인 시작 11:00 KST
    assert c2.status is health.Status.PASS and c2.metrics["today"] == []
    (failed / "e_20260911T092000_000000Z.json").write_text("{}", encoding="utf-8")   # 18:20 KST, 이번 체인
    c2 = _check(_run(root, started_at="2026-09-11T02:00:00+00:00"), "C2")
    assert c2.status is health.Status.FAIL and c2.metrics["today"] == ["e_20260911T092000_000000Z"]
    assert "체인 시작" in c2.detail


# ── C3 append_only 행수 비감소 ──────────────────────────────────────────────


def test_c3_flags_an_append_only_table_that_lost_rows(tmp_path: Path, make_stage_tree) -> None:
    root = _all(tmp_path, make_stage_tree)
    _commit(root / "stg_a", CUR_BID, n_rows=9, content_hash="9:cc", n_src=9,
            built_at_utc=CUR_BUILT_AT)          # 직전 10행 → 9행
    c3 = _check(_run(root), "C3")
    assert c3.status is health.Status.FAIL
    assert c3.metrics["decreased"] == [{"table": "stg_a", "previous": 10, "current": 9}]


def test_c3_ignores_whole_table_row_loss_on_tables_that_are_not_append_only(
        tmp_path: Path, make_stage_tree) -> None:
    """upsert 표는 표 전체 행수로는 판정하지 않는다 — 파티션 축이 판정 단위다(아래 C3 파티션 절)."""
    root = _all(tmp_path, make_stage_tree)
    _commit(root / "stg_b", CUR_BID, n_rows=9, content_hash="9:cc", n_src=9,
            built_at_utc=CUR_BUILT_AT)
    assert _check(_run(root), "C3").status is health.Status.PASS


# ── C3 파티션 축 — upsert·first_write_wins 표의 조용한 행 손실 (DEFECT-B03) ──────
# 09-19 감사: C3 이 append_only 46표만 봐서 stg_price_daily(9,259,578행)·키움 수급 5표·
# v3 4표 등 16표의 과거 구간 손실이 어떤 게이트에도 안 걸렸다. G1·G5 는 등식이라 Δsrc=Δstage
# 인 감소를 정상 처리하고, C4 는 계수가 움직였다며 대조를 건너뛴다.

THIS_YEAR = dt.datetime.now(health.KST).year


def _part(rows: dict[str, int]) -> list[dict[str, object]]:
    return [{"path": f"v=x/{label}", "n_rows": n} for label, n in rows.items()]


def _c3_tree(tmp_path: Path, make_stage_tree, table: str, mode: str,
             prev: dict[str, int], cur: dict[str, int]) -> Path:
    tree = make_stage_tree(tmp_path, table, [{"k": "1"}], build_id=f"b_seed_{table}")
    _commit(tree.table_root, PREV_BID, n_rows=sum(prev.values()), content_hash="10:aa",
            n_src=10, built_at_utc="2026-09-10T23:30:00+00:00", partitions=_part(prev))
    _commit(tree.table_root, CUR_BID, n_rows=sum(cur.values()), content_hash="12:bb",
            n_src=12, built_at_utc=CUR_BUILT_AT, partitions=_part(cur))
    return tree.stage_root


def test_c3_는_upsert_표의_닫힌_연도_파티션_손실을_잡는다(tmp_path: Path,
                                                        make_stage_tree) -> None:
    root = _c3_tree(tmp_path, make_stage_tree, "stg_price_daily", "upsert",
                    {"year=2018": 100, f"year={THIS_YEAR}": 50},
                    {"year=2018": 88, f"year={THIS_YEAR}": 60})
    c3 = _check(_run(root, tables={"stg_price_daily": "upsert"}), "C3")
    assert c3.status is health.Status.FAIL
    assert c3.metrics["decreased"] == [{"table": "stg_price_daily", "partition": "year=2018",
                                        "previous": 100, "current": 88}]


def test_c3_는_upsert_표의_올해_파티션_감소는_넘어간다(tmp_path: Path,
                                                     make_stage_tree) -> None:
    """올해 파티션은 원장이 아직 쓰고 있다 — 닫힌 연도만 '줄면 손실' 이 성립한다."""
    root = _c3_tree(tmp_path, make_stage_tree, "stg_price_daily", "upsert",
                    {"year=2018": 100, f"year={THIS_YEAR}": 50},
                    {"year=2018": 100, f"year={THIS_YEAR}": 40})
    assert _check(_run(root, tables={"stg_price_daily": "upsert"}), "C3").status \
        is health.Status.PASS


def test_c3_는_first_write_wins_표를_전_파티션에서_본다(tmp_path: Path,
                                                      make_stage_tree) -> None:
    """first_write_wins 는 기존 행을 덮지 않으므로 올해 파티션도 줄면 안 된다."""
    root = _c3_tree(tmp_path, make_stage_tree, "stg_master_daily", "first_write_wins",
                    {f"year={THIS_YEAR}": 50}, {f"year={THIS_YEAR}": 40})
    c3 = _check(_run(root, tables={"stg_master_daily": "first_write_wins"}), "C3")
    assert c3.status is health.Status.FAIL
    assert c3.metrics["decreased"][0]["partition"] == f"year={THIS_YEAR}"


def test_c3_는_사라진_닫힌_연도_파티션도_손실로_센다(tmp_path: Path,
                                                   make_stage_tree) -> None:
    root = _c3_tree(tmp_path, make_stage_tree, "stg_price_daily", "upsert",
                    {"year=2018": 100, "year=2019": 7}, {"year=2018": 100})
    c3 = _check(_run(root, tables={"stg_price_daily": "upsert"}), "C3")
    assert c3.status is health.Status.FAIL
    assert c3.metrics["decreased"] == [{"table": "stg_price_daily", "partition": "year=2019",
                                        "previous": 7, "current": 0}]


def test_c3_는_year_라벨이_없는_파티션을_비교하지_않는다(tmp_path: Path,
                                                      make_stage_tree) -> None:
    """문서층·whole 표는 라벨이 `v=<build>` 뿐이라 연도 축이 없다 — 비교 대상 밖이다."""
    root = _c3_tree(tmp_path, make_stage_tree, "stg_wise_coverage", "upsert",
                    {"whole": 2614}, {"whole": 2000})
    c3 = _check(_run(root, tables={"stg_wise_coverage": "upsert"}), "C3")
    assert c3.status is health.Status.PASS and c3.metrics["n_partition_tables"] == 0


# ── C4 무비용 재현성 ────────────────────────────────────────────────────────


def test_c4_requires_an_unchanged_hash_when_source_counters_did_not_move(
        tmp_path: Path, make_stage_tree) -> None:
    root = _all(tmp_path, make_stage_tree)
    _commit(root / "stg_a", CUR_BID, n_rows=10, content_hash="10:zz", n_src=10,
            built_at_utc=CUR_BUILT_AT)          # 계수는 직전과 같은데 해시만 달라졌다
    c4 = _check(_run(root), "C4")
    assert c4.status is health.Status.FAIL
    assert c4.metrics["mismatched"] == [{"table": "stg_a", "previous": "10:aa",
                                         "current": "10:zz"}]


def test_c4_passes_when_the_frozen_table_reproduces_the_same_hash(tmp_path: Path,
                                                                  make_stage_tree) -> None:
    root = _all(tmp_path, make_stage_tree)
    _commit(root / "stg_a", CUR_BID, n_rows=10, content_hash="10:aa", n_src=10,
            built_at_utc=CUR_BUILT_AT)
    c4 = _check(_run(root), "C4")
    assert c4.status is health.Status.PASS and c4.metrics["n_frozen"] == 1


def test_c4_ignores_the_daily_overwritten_wise_coverage_table(tmp_path: Path,
                                                             make_stage_tree) -> None:
    """ws_coverage 는 종목당 한 행을 매일 덮어쓴다 — 계수는 그대로, 해시는 매일 다르다. C4 대상이 아니다."""
    root = _all(tmp_path, make_stage_tree)
    _tree(tmp_path, make_stage_tree, "stg_wise_coverage")
    _commit(root / "stg_wise_coverage", CUR_BID, n_rows=10, content_hash="10:zz", n_src=10,
            built_at_utc=CUR_BUILT_AT)
    c4 = _check(_run(root, tables={**TABLES, "stg_wise_coverage": "upsert"}), "C4")
    assert c4.status is health.Status.PASS and c4.metrics["mismatched"] == []


def test_c4_ignores_the_doc_index_whose_rows_are_refetched_in_place(tmp_path: Path,
                                                                   make_stage_tree) -> None:
    """doc_store 는 본문을 다시 받으면 같은 접수번호 행을 제자리에서 바꾼다(014 → 000) — 계수는 그대로, 해시는 다르다.
    11-14 실측: 014 재수집 334건 뒤 같은 D 확정판을 다시 짓자 C4 가 판을 버렸다(177089 → 177089 · 해시 불일치).
    접수 7일 안의 014 를 매번 다시 부르면(#719) 새 본문 대상이 없는 날에도 같은 일이 난다. C4 대상이 아니다."""
    root = _all(tmp_path, make_stage_tree)
    _tree(tmp_path, make_stage_tree, "stg_doc_index")
    _commit(root / "stg_doc_index", CUR_BID, n_rows=10, content_hash="10:zz", n_src=10,
            built_at_utc=CUR_BUILT_AT)
    c4 = _check(_run(root, tables={**TABLES, "stg_doc_index": "append_only"}), "C4")
    assert c4.status is health.Status.PASS and c4.metrics["mismatched"] == []


def test_c4_skips_tables_whose_source_grew(tmp_path: Path, make_stage_tree) -> None:
    """계수가 움직인 표는 해시가 달라야 정상이라 판정 대상이 아니다."""
    c4 = _check(_run(_all(tmp_path, make_stage_tree)), "C4")
    assert c4.metrics["n_frozen"] == 0 and c4.status is health.Status.PASS


# ── C5 소요 예산 ────────────────────────────────────────────────────────────


def test_c5_measures_from_the_first_build_id_to_the_last_commit(tmp_path: Path,
                                                                make_stage_tree) -> None:
    c5 = _check(_run(_all(tmp_path, make_stage_tree)), "C5")
    assert c5.status is health.Status.PASS
    assert c5.metrics["elapsed_s"] == 1200.0      # 09:15:00 빌드 id → 09:35:00 커밋


def test_c5_records_over_budget_without_failing(tmp_path: Path, make_stage_tree) -> None:
    c5 = _check(_run(_all(tmp_path, make_stage_tree), budget_s=600), "C5")
    # 2026-09-12 계약 변경: 예산 초과는 기록형(over_budget) — 느린 판을 버리지 않는다
    assert c5.status is health.Status.PASS and c5.metrics["budget_s"] == 600
    assert c5.metrics["over_budget"] is True and "초과" in c5.detail


def test_c5_uses_started_at_when_the_chain_reports_the_snapshot_start(tmp_path: Path,
                                                                     make_stage_tree) -> None:
    """스냅샷(≈4분)은 빌드 id 보다 앞선다 — 체인이 실제 시작 시각을 주면 그걸 쓴다."""
    c5 = _check(_run(_all(tmp_path, make_stage_tree),
                     started_at="2026-09-11T09:11:00+00:00"), "C5")
    assert c5.metrics["elapsed_s"] == 1440.0


# ── 보고 파일 ───────────────────────────────────────────────────────────────


def test_report_serializes_status_and_metrics_as_json(tmp_path: Path, make_stage_tree) -> None:
    r = _run(_all(tmp_path, make_stage_tree))
    d = json.loads(json.dumps(r.as_dict(), ensure_ascii=False))
    assert d["date"] == DATE and d["basis"] == "evening" and d["ok"] is True
    assert [c["name"] for c in d["checks"]] == ["C1", "C2", "C3", "C4", "C5", "C6"]
    assert d["checks"][0]["status"] == "pass"


# ── basis ↔ 빌드 id 접두어 (C1 의 판정 근거) ────────────────────────────────


def test_make_build_id_uses_the_basis_prefix() -> None:
    assert model.make_build_id("evening").startswith("e_")
    assert model.make_build_id("morning").startswith("m_")
    assert model.make_build_id("manual").startswith("b_")


def test_basis_of_build_id_defaults_to_manual_for_legacy_ids() -> None:
    assert model.basis_of_build_id(CUR_BID) == "evening"
    assert model.basis_of_build_id(PREV_BID) == "morning"
    assert model.basis_of_build_id("b_20260905T105922_786120Z") == "manual"
    assert model.basis_of_build_id("b_stage_0001") == "manual"


def test_build_record_derives_basis_from_the_build_id(tmp_path: Path) -> None:
    """MANIFEST 에 basis 를 남긴다 — 구 레코드(필드 없음)는 접두어로 되살린다."""
    root = tmp_path / "stg_x"
    root.mkdir()
    _commit(root, CUR_BID, n_rows=1, content_hash="1:a", n_src=1, built_at_utc=CUR_BUILT_AT)
    m = manifest.load(root / "MANIFEST.json")
    assert m.builds[-1].basis == "evening"
    assert json.loads((root / "MANIFEST.json").read_text(encoding="utf-8")
                      )["builds"][-1]["basis"] == "evening"
    old = {"table": "stg_x", "current_build": "b_0", "keep": 3, "builds": [
        {"build_id": "b_0", "snapshot_id": "s0", "rules_version": "2.2.3",
         "built_at_utc": "2026-09-01T00:00:00+00:00", "n_rows": 1, "content_hash": "1:0"}]}
    (root / "MANIFEST.json").write_text(json.dumps(old), encoding="utf-8")
    assert manifest.load(root / "MANIFEST.json").builds[0].basis == "manual"


# ── built_on: 아침 확정판은 대상일(T-1)과 빌드일(T)이 다르다 ──────────────────────
def test_C1_아침_확정판은_대상일이_전_거래일이어도_빌드일_기준으로_PASS(tmp_path: Path,
                                                                    make_stage_tree) -> None:
    """08:10 체인은 D=T-1(전 거래일) 로 판정을 부르지만 판은 T 아침에 커밋된다. C1·C2·C5 는
    빌드일(`built_on`)로 보고, 리포트의 `date` 만 D 로 남아야 한다."""
    for t in TABLES:
        tree = make_stage_tree(tmp_path, t, [{"k": "1"}], build_id="b_seed")
        _commit(tree.table_root, PREV_BID, n_rows=10, content_hash="10:aa", n_src=10,
                built_at_utc="2026-09-10T23:30:00+00:00")   # KST 09-11 08:30 아침 판
    root = tree.stage_root
    r = health.check_stage(root, basis="morning", date_kst="20260910", built_on="20260911",
                           tables=TABLES, started_at="2026-09-10T23:10:00+00:00")
    assert _check(r, "C1").status is health.Status.PASS, _check(r, "C1").detail
    assert _check(r, "C5").status is health.Status.PASS, _check(r, "C5").detail
    assert r.date == "20260910" and r.built_on == "20260911"
    assert r.as_dict()["built_on"] == "20260911"


def test_built_on_생략이면_대상일과_같다(tmp_path: Path, make_stage_tree) -> None:
    root = _all(tmp_path, make_stage_tree)
    r = _run(root)
    assert r.built_on == DATE
    assert _check(r, "C1").status is health.Status.PASS


# ── C6 데이터 축 신선도 (DEFECT-B01) ─────────────────────────────────────────
# C1~C5 는 판이 언제 **커밋**됐나만 본다 — 원장이 5주 멈춰도 표는 매일 새 판으로 지어지고
# 계수도 안 움직여 5/5 OK 가 나갔다(09-19 감사: KIS 3표 2026-08-14 · v3 4표 2026-09-02 정지).
# C6 는 판이 담은 **최신 사실의 날짜**(BuildRecord.max_available_date)를 D 와 대조한다.

C6_TABLES = {"stg_price_daily": "upsert", "stg_credit_daily": "append_only",
             "stg_short_daily_kis": "append_only"}


def _c6_tree(tmp_path: Path, make_stage_tree, avail: dict[str, str | None]) -> Path:
    root = Path()
    for t, a in avail.items():
        tree = make_stage_tree(tmp_path, t, [{"k": "1"}], build_id=f"b_seed_{t}")
        for bid, when in ((PREV_BID, "2026-09-10T23:30:00+00:00"), (CUR_BID, CUR_BUILT_AT)):
            _commit(tree.table_root, bid, n_rows=10, content_hash="10:aa", n_src=10,
                    built_at_utc=when, max_available_date=a, max_observed_date=a)
        root = tree.stage_root
    return root


def test_c6_통과_동결표는_사유와_함께_건너뛴다(tmp_path: Path, make_stage_tree) -> None:
    root = _c6_tree(tmp_path, make_stage_tree,
                    {"stg_price_daily": "2026-09-10", "stg_credit_daily": "2026-09-08",
                     "stg_short_daily_kis": "2026-08-14"})
    r = health.check_stage(root, basis="evening", date_kst=DATE, tables=C6_TABLES)
    c6 = _check(r, "C6")
    assert c6.status is health.Status.PASS, c6.detail
    assert c6.metrics["n_checked"] == 2 and c6.metrics["stale"] == []
    skipped = c6.metrics["skipped"]
    assert isinstance(skipped, dict) and "stg_short_daily_kis" in skipped
    assert "일일 체인 범위 밖" in str(skipped["stg_short_daily_kis"])


def test_c6_는_원장이_멈춘_표를_FAIL_한다(tmp_path: Path, make_stage_tree) -> None:
    root = _c6_tree(tmp_path, make_stage_tree,
                    {"stg_price_daily": "2026-08-14", "stg_credit_daily": "2026-09-08",
                     "stg_short_daily_kis": "2026-08-14"})
    c6 = _check(health.check_stage(root, basis="evening", date_kst=DATE, tables=C6_TABLES), "C6")
    assert c6.status is health.Status.FAIL
    assert [s["table"] for s in c6.metrics["stale"]] == ["stg_price_daily"]
    assert c6.metrics["stale"][0]["max_available_date"] == "2026-08-14"
    assert "stg_price_daily" in c6.detail


def test_c6_는_신선도_기록이_없는_옛_판을_건너뛴다(tmp_path: Path, make_stage_tree) -> None:
    """max_available_date 필드가 없던 판(옛 MANIFEST)은 판정 불가 — 조용히 통과가 아니라 SKIP 이다."""
    root = _c6_tree(tmp_path, make_stage_tree,
                    {"stg_price_daily": None, "stg_credit_daily": "2026-09-08",
                     "stg_short_daily_kis": None})
    c6 = _check(health.check_stage(root, basis="evening", date_kst=DATE, tables=C6_TABLES), "C6")
    assert c6.status is health.Status.PASS
    assert c6.metrics["n_checked"] == 1
    assert "기록 없음" in str(c6.metrics["skipped"]["stg_price_daily"])


def test_c6_는_대상일_D_기준이다(tmp_path: Path, make_stage_tree) -> None:
    """아침 확정판은 D=T-1 이라 같은 데이터가 저녁 판보다 하루 더 여유롭다."""
    root = _c6_tree(tmp_path, make_stage_tree, {"stg_price_daily": "2026-09-01"})
    tables = {"stg_price_daily": "upsert"}
    fail = health.check_stage(root, basis="evening", date_kst="20260912", tables=tables)
    assert _check(fail, "C6").status is health.Status.FAIL     # D−10 = 09-02 > 09-01
    ok = health.check_stage(root, basis="evening", date_kst="20260911", tables=tables)
    assert _check(ok, "C6").status is health.Status.PASS       # D−10 = 09-01


def test_freshness_는_stage_66표를_빠짐없이_선언한다() -> None:
    from stage import rules
    undeclared = [t for t in rules.RULES if freshness.judgement(t)[1] == freshness.UNDECLARED]
    assert undeclared == []
    # available 비부여 표(kind=none)는 정확히 NO_AVAILABLE 집합과 같아야 한다
    none_kind = {t for t, r in rules.RULES.items() if r.available.kind == "none"}
    assert none_kind - set(freshness.FROZEN) == freshness.NO_AVAILABLE - set(freshness.FROZEN)
    assert len(freshness.FROZEN) == 8


def test_freshness_동결표는_사유_문자열이_필수다() -> None:
    for table, why in freshness.FROZEN.items():
        assert why.strip(), table
        assert freshness.judgement(table) == (None, why)


def test_manifest_load_는_모르는_키를_버린다(tmp_path: Path) -> None:
    """새 코드가 쓴 MANIFEST(max_available_date 등)를 옛 코드로 읽어도 죽지 않아야 코드 롤백이
    복구 수단이 된다(리뷰 REC-4). 반대로 아직 모르는 미래 키도 같은 규칙으로 버린다."""
    path = tmp_path / "MANIFEST.json"
    path.write_text(json.dumps({
        "table": "stg_x", "current_build": "m_1", "keep": 3,
        "builds": [{"build_id": "m_1", "snapshot_id": "s", "rules_version": "2.2.3",
                    "built_at_utc": "2026-09-19T00:00:00+00:00", "n_rows": 1,
                    "content_hash": "1:x", "future_key_from_v9": {"a": 1}}]}), encoding="utf-8")
    m = manifest.load(path)
    assert m.builds[0].build_id == "m_1"
    assert not hasattr(m.builds[0], "future_key_from_v9")


def test_c4_skips_tables_whose_rules_version_changed(tmp_path: Path, make_stage_tree) -> None:
    """규칙 판본이 바뀐 판은 같은 소스여도 산출이 달라지는 것이 정상이다(EG5a 와 같은 규약).
    09-20 00:35 실측: E08 available 규칙이 stg_disclosure 값을 바꿨는데 판본을 안 올려 C4 가 확정 빌드를
    세웠다 — 판본을 올린 판은 대조에서 빠지고 `rules_changed` 로 기록된다."""
    root = _all(tmp_path, make_stage_tree)
    manifest.commit(root / "stg_a", manifest.BuildRecord(
        build_id=CUR_BID, snapshot_id="snap_t", rules_version="2.3.0",
        built_at_utc=CUR_BUILT_AT, n_rows=10, content_hash="10:zz",
        gates=[{"name": "G1", "status": "pass", "detail": "",
                "metrics": {"n_src": 10, "fanout": 1, "n_dedup": 0, "n_reject": 0, "n_stage": 10}}]))
    c4 = _check(_run(root), "C4")
    assert c4.status is health.Status.PASS
    assert c4.metrics["rules_changed"] == ["stg_a"] and c4.metrics["mismatched"] == []


def _versioned(tmp_path: Path, make_stage_tree, table: str, prev_v: str, cur_v: str,
               cur_hash: str) -> Path:
    """표 하나에 판본 prev_v 판 → cur_v 판. 소스 계수는 그대로(동결)이고 현재 판 해시만 cur_hash."""
    t = make_stage_tree(tmp_path, table, [{"k": "1"}], build_id="b_seed")
    _commit(t.table_root, PREV_BID, n_rows=10, content_hash="10:aa", n_src=10,
            built_at_utc="2026-09-10T23:30:00+00:00", rules_version=prev_v)
    _commit(t.table_root, CUR_BID, n_rows=10, content_hash=cur_hash, n_src=10,
            built_at_utc=CUR_BUILT_AT, rules_version=cur_v)
    return t.stage_root


def test_c4_판본이_바뀌어도_선언_밖_표는_대조하고_해시가_다르면_경고다(tmp_path: Path,
                                                         make_stage_tree) -> None:
    """10-28 꼴(2.9.0 → 2.10.0, 바뀐 표는 WISE 7개 — 실제 선언). 선언 밖 표는 판본을 넘어 대조한다(연구 DB S1-a).
    계수가 그대로인데 해시가 다르면 의도 밖 규칙 효과다 — 첫 적용은 warn 이라 판(ok)·체인(rc 0)을 막지 않는다."""
    root = _tree(tmp_path, make_stage_tree, "stg_a")
    _versioned(tmp_path, make_stage_tree, "stg_b", "2.9.0", "2.10.0", "10:zz")
    r = _run(root)
    c4 = _check(r, "C4")
    assert c4.status is health.Status.WARN
    assert c4.metrics["rules_changed"] == [] and c4.metrics["cross_version"] == ["stg_b"]
    assert c4.metrics["cross_version_mismatched"] == [{"table": "stg_b", "previous": "10:aa",
                                                       "current": "10:zz"}]
    assert c4.metrics["mismatched"] == []
    assert r.ok and "경고: C4" in r.summary()


def test_c4_선언에_든_표는_판본이_바뀌면_대조에서_뺀다(tmp_path: Path, make_stage_tree) -> None:
    """2.10.0 이 바꾼 WISE 표(`model.RULES_CHANGED`)는 지금처럼 `rules_changed` 로 빠진다. 선언 밖 표는 판본을
    넘어 대조하고, 해시가 그대로면 통과하며 `cross_version` 에 이름이 남는다."""
    root = _versioned(tmp_path, make_stage_tree, "stg_fin_wise", "2.9.0", "2.10.0", "10:zz")
    _versioned(tmp_path, make_stage_tree, "stg_b", "2.9.0", "2.10.0", "10:aa")
    c4 = _check(_run(root, tables={"stg_fin_wise": "append_only", "stg_b": "upsert"}), "C4")
    assert c4.status is health.Status.PASS
    assert c4.metrics["rules_changed"] == ["stg_fin_wise"] and c4.metrics["cross_version"] == ["stg_b"]
    assert c4.metrics["n_frozen"] == 1


def test_c4_선언_시작_전_판본에서_넘어오면_지금처럼_전부_뺀다(tmp_path: Path, make_stage_tree) -> None:
    """2.8.0 은 선언 시작(2.9.0) 앞이다 — 그 사이 판본의 선언이 없으니 전부 바뀐 것으로 본다(fail-safe)."""
    root = _versioned(tmp_path, make_stage_tree, "stg_b", "2.8.0", "2.10.0", "10:zz")
    c4 = _check(_run(root, tables={"stg_b": "upsert"}), "C4")
    assert c4.status is health.Status.PASS
    assert c4.metrics["rules_changed"] == ["stg_b"] and c4.metrics["cross_version"] == []


def test_c4_공개일_참조표가_바뀌면_그_표를_쓰는_표도_뺀다(tmp_path: Path, make_stage_tree,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    """stg_fin 의 공개일은 stg_rcept_dt_map 룩업이다 — 참조표만 바뀌었다고 선언해도 stg_fin 산출이 따라 바뀐다."""
    # fake 선언: 판본 2.10.0 → 2.11.0 사이에 참조표를 바꿨다고 잠시 둔다(실제 선언은 2.12.0 — N-82)
    monkeypatch.setitem(model.RULES_CHANGED, "2.11.0", frozenset({"stg_rcept_dt_map"}))
    root = _versioned(tmp_path, make_stage_tree, "stg_fin", "2.10.0", "2.11.0", "10:zz")
    _versioned(tmp_path, make_stage_tree, "stg_b", "2.10.0", "2.11.0", "10:aa")
    c4 = _check(_run(root, tables={"stg_fin": "append_only", "stg_b": "upsert"}), "C4")
    assert c4.metrics["rules_changed"] == ["stg_fin"] and c4.metrics["cross_version"] == ["stg_b"]


def _rcept_map_pair(tmp_path: Path, make_stage_tree, prev_conflicts: int, cur_conflicts: int) -> Path:
    """참조표 두 판(같은 판본) — 접수번호가 늘고, G3 기록형 갈린 키 수가 prev → cur."""
    t = make_stage_tree(tmp_path, "stg_rcept_dt_map", [{"k": "1"}], build_id="b_seed")
    for bid, at, n, k in ((PREV_BID, "2026-09-10T23:30:00+00:00", 10, prev_conflicts),
                          (CUR_BID, CUR_BUILT_AT, 12, cur_conflicts)):
        manifest.commit(t.table_root, manifest.BuildRecord(
            build_id=bid, snapshot_id="snap_t", rules_version=model.RULES_VERSION, built_at_utc=at,
            n_rows=n, content_hash=f"{n}:m{k}",
            gates=[{"name": "G1", "status": "pass", "detail": "",
                    "metrics": {"n_src": n, "fanout": 1, "n_dedup": 0, "n_reject": 0, "n_stage": n}},
                   {"name": "G3", "status": "pass", "detail": "",
                    "metrics": {"n_key_conflict_kept_max": k, "key_uniqueness_violations": 0}}]))
    return t.stage_root


def test_c4_참조표에서_접수일이_새로_갈린_날은_그_표를_쓰는_동결_표를_뺀다(tmp_path: Path, make_stage_tree) -> None:
    """N-82 최종 리뷰: DART 가 이른 접수일을 먼저 · 늦은 접수일을 다음 수집에 주면 참조표가 기존 접수번호의 값을 늦은
    날짜로 바꾼다. 그 접수번호를 가진 조회표(stg_dividend)는 원장이 그대로여도 공개일이 바뀌어 해시가 바뀐다 — 08:10
    확정판이면 그날 장 마감 판 · 저녁 엑셀까지 멈췄다. 갈린 키 수가 늘어난 판은 그 참조표로 공개일을 찾는 표를 뺀다."""
    root = _rcept_map_pair(tmp_path, make_stage_tree, 0, 1)
    _versioned(tmp_path, make_stage_tree, "stg_dividend", model.RULES_VERSION, model.RULES_VERSION, "10:zz")
    c4 = _check(_run(root, tables={"stg_rcept_dt_map": "append_only", "stg_dividend": "append_only"}), "C4")
    assert c4.status is health.Status.PASS
    assert c4.metrics["mismatched"] == [] and c4.metrics["lookup_ref_changed"] == ["stg_dividend"]


def test_c4_참조표의_갈린_키가_그대로면_동결_표의_해시_변경은_멈춘다(tmp_path: Path, make_stage_tree) -> None:
    """대조군 — 참조표에 새 갈림이 없는 날 조회표 해시만 바뀌면 지금처럼 FAIL(빼는 것은 갈린 키가 늘어난 날뿐)."""
    root = _rcept_map_pair(tmp_path, make_stage_tree, 1, 1)
    _versioned(tmp_path, make_stage_tree, "stg_dividend", model.RULES_VERSION, model.RULES_VERSION, "10:zz")
    c4 = _check(_run(root, tables={"stg_rcept_dt_map": "append_only", "stg_dividend": "append_only"}), "C4")
    assert c4.status is health.Status.FAIL
    assert [d["table"] for d in c4.metrics["mismatched"]] == ["stg_dividend"]


# ── CLI --tables — 장 마감 체인의 표 한 개 단독 판정(컷오버 PR-8) ──────────────────

POSTCLOSE = "stg_flow_postclose_kiwoom"


def test_cli_tables_judges_only_the_named_table(tmp_path: Path, make_stage_tree) -> None:
    """`--tables` 를 주면 그 표만 판정한다 — 장 마감 체인은 `data/model_db/stage` 에 표 하나만 짓는다(T-29).
    빼면 종전대로 stage 규칙 전수라 같은 루트가 '나머지 표 없음'으로 FAIL 한다. write_mode 는 규칙에서 온다."""
    root = _tree(tmp_path, make_stage_tree, POSTCLOSE)
    out = tmp_path / "h.json"
    args = ["--stage-root", str(root), "--basis", "evening", "--date", DATE, "--out", str(out)]
    assert health.main([*args, "--tables", POSTCLOSE]) == 0
    rep = json.loads(out.read_text(encoding="utf-8"))
    c1 = next(c for c in rep["checks"] if c["name"] == "C1")
    assert rep["ok"] is True and c1["metrics"]["n_tables"] == 1
    assert health.main(args) == 2                     # 전수 판정 — 나머지 표가 없다


def test_cli_tables_rejects_an_unknown_table(tmp_path: Path) -> None:
    """규칙에 없는 이름은 인자 오류다 — 오타로 판정할 표가 0개가 되어 통과하는 일이 없게."""
    with pytest.raises(SystemExit) as e:
        health.main(["--stage-root", str(tmp_path), "--basis", "evening", "--date", DATE,
                     "--tables", "stg_no_such_table", "--out", str(tmp_path / "h.json")])
    assert e.value.code == 2
