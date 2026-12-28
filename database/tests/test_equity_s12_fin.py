"""S12 `fin_std` — 절단본 위 실제 `build_table` 왕복(`corp` → `disclosure_version` → `fin_std`)
+ 손 트리 부정 픽스처.

절단본 실측(`stg_fin` 41,740행 · 법인 9개):
  모집단 = (corp_code, bsns_year, reprt_code, fs_div) 중 표준계정 행이 있는 그룹 **226**
  → 산출 **220** · 격리 **6**(전부 `non_krw` = 중국원양자원 00722500, HKD 848행).
  `period_end_basis` 산출 220 전부 document. 격리된 00722500 2016 반기는 판(정정)에 문서가 없어
  e1.24.0 까지 inferred 였고 e1.25.0 부터 같은 정정 사슬의 원본 문서로 document 다(같은 말일).
  `report_code` 11011 57 · 11012 56 · 11013 56 · 11014 51 — `doc_acode` 는 1·3분기를 둘 다
  11013 으로 적으므로 개월 수(3 vs 9)가 11014 51 건을 갈라낸다.
  접수 지연 p50 45일 · p99 216일 · **max 445일**(`api_restated` 축의 증거).

손계산(삼성전자 2018 사업보고서 20190401004781, 단위 원):
  매출 243,771,415,000,000 · 영업이익 58,886,669,000,000 · 매출총이익 111,377,004,000,000 ·
  순이익 44,344,857,000,000 · 자산총계 339,357,244,000,000.
  4분기 파생 영업이익 = 58,886,669 − 3분기 9개월 누계 48,086,070(= 15,642,170 + 14,869,035 + 17,574,865)
  = 10,800,599(백만원).
"""
from __future__ import annotations

import functools
import json
import re
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest
from conftest import allow_skips
from equity import build, inputs, rules_s01, rules_s11, rules_s12
from equity.baseline import Baseline, load
from equity.gates import EquityGateContext, GateStatus
from fin_map import FIN_MAP
from stage import manifest as stage_manifest
from stage.gates import GateResult


@pytest.fixture(scope="module", autouse=True)
def _k17a_fixture_skips() -> Iterator[None]:
    """K1-7a — 이 모듈의 픽스처가 표본이 작아 못 재는 게이트의 SKIP 만 테스트에서 허용한다
    (운영 허용표 `src/stage/skip_allow.py` 는 그대로다)."""
    with allow_skips(
            ("equity", "EG6_disclosure_version", "no_coverage",
             "합성·절단본 접수에 정정 모집단이 없어 정정 링크 성립률을 못 잰다"),
            ("equity", "EG8_disclosure_version", "no_coverage",
             "합성·절단본에 나중에 정정된 사업보고서가 없어 정정 도달률을 못 잰다"),
            ("equity", "EG6_fin_std", "no_coverage",
             "절단본에 12월·비12월 결산 법인이 함께 있지 않아 결산월별 무매칭률 차이를 못 잰다")):
        yield


STAGE_SLICE = Path(__file__).parent / "fixtures" / "stage_slice"
FIN_STD = rules_s12.FIN_STD

N_SRC = 226
N_OUT = 220
N_REJECT = 6
N_PREV_FILLED = 178                    # 직전 회계연도 같은 보고서를 찾은 행 (나머지 42 는 첫 해)
N_ORIG_FILING = 0                      # 원본 공시일을 승계한 정정본 행 — 절단본은 백필 표본이라 원본 판
                                       # 줄이 없다(e1.31.0 낱말 규칙에서는 8, e1.32.0 S1-b 에서 0)
REPORT_CODES = {"11011": 57, "11012": 56, "11013": 56, "11014": 51}
SEC = "20190401004781"                 # 삼성전자 2018 사업보고서
SEC_2Q = "20180814001113"
SEC_1Q = "20180515001699"
SEC_3Q = "20181114001530"


def _seed() -> Baseline:
    merged: dict[str, object] = {}
    for p in (rules_s01.BASELINE_SEED, rules_s11.BASELINE_SEED, rules_s12.BASELINE_SEED):
        merged.update({k: v for k, v in load(p).data.items()
                       if not k.startswith("_") and k != "measured_at"})
    return Baseline(merged)


def _with(bl: Baseline, **kw: object) -> Baseline:
    return Baseline({**bl.data, FIN_STD.name: {**bl.table(FIN_STD.name), **kw}})


def _rows(out_dir: Path) -> list[dict[str, object]]:
    con = duckdb.connect()
    try:
        rel = con.execute("SELECT * EXCLUDE (v) FROM "
                          f"read_parquet('{out_dir / 'year=*' / '*.parquet'}', "
                          "hive_partitioning=true) ORDER BY rcept_no")
        cols = [d[0] for d in rel.description]
        return [dict(zip(cols, r, strict=True)) for r in rel.fetchall()]
    finally:
        con.close()


def _rejects(out_dir: Path) -> list[dict[str, object]]:
    con = duckdb.connect()
    try:
        rel = con.execute("SELECT corp_code, bsns_year, report_code, period_end, "
                          "period_end_basis, reject_reason FROM "
                          f"read_parquet('{out_dir / '_reject' / '*' / '*.parquet'}', "
                          "hive_partitioning=true) ORDER BY 1, 2, 3")
        cols = [d[0] for d in rel.description]
        return [dict(zip(cols, r, strict=True)) for r in rel.fetchall()]
    finally:
        con.close()


def _gate(r: build.BuildResult, name: str):
    return next(g for g in r.gates if g.name == name)


def _num(v: object) -> Decimal:
    return Decimal(str(v))


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> build.BuildResult:
    root = tmp_path_factory.mktemp("s12") / "equity"
    bl = _seed()
    for rule in (rules_s01.CORP, rules_s11.DISCLOSURE_VERSION):
        r = build.build_table(rule, STAGE_SLICE, root, bl, build_id=f"b_{rule.name}")
        assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    return build.build_table(FIN_STD, STAGE_SLICE, root, bl, build_id="b_s12_fin")


@pytest.fixture(scope="module")
def rows(built: build.BuildResult) -> dict[str, dict[str, object]]:
    assert built.ok and built.out_dir is not None
    return {str(r["rcept_no"]): r for r in _rows(built.out_dir)}


# ── 정상 왕복 ────────────────────────────────────────────────────────────────

def test_절단본_빌드가_전_게이트를_통과한다(built: build.BuildResult) -> None:
    assert built.ok, [(g.name, g.status.value, g.detail) for g in built.gates]
    assert [g.name for g in built.gates] == ["EG0", "EG7", "EG1", "EG2", "EG13", "EG3",
                                             "EG3_fin_std", "EG8_fin_std", "EG6_fin_std", "EG4",
                                             "EG5a"]
    assert {g.name: g.status.value for g in built.gates if g.name != "EG5a"} == {
        "EG0": "pass", "EG7": "pass", "EG1": "pass", "EG2": "pass", "EG13": "pass", "EG3": "pass",
        "EG3_fin_std": "pass", "EG8_fin_std": "pass", "EG6_fin_std": "skip", "EG4": "pass"}
    assert (built.n_rows, built.n_reject) == (N_OUT, N_REJECT)


def test_EG1_은_표준계정_있는_보고서_그룹_수와_같다(built: build.BuildResult) -> None:
    m = _gate(built, "EG1").metrics
    assert (m["lhs"], m["rhs"], m["n_reject"], m["delta"]) == (N_OUT, N_SRC, N_REJECT, 0)


def test_비KRW_그룹은_격리된다(built: build.BuildResult) -> None:
    assert built.out_dir is not None
    rej = _rejects(built.out_dir)
    assert len(rej) == N_REJECT
    assert {r["reject_reason"] for r in rej} == {"non_krw"}
    assert {r["corp_code"] for r in rej} == {"00722500"}
    # 2016 반기 그룹의 판(정정 20160830000761)은 문서가 없다. e1.25.0 부터는 같은 정정 사슬의
    # 원본 20160829000543 문서(2016-01-01~06-30)로 기간을 잇는다(`chain_doc`) — 예전 후보
    # 규칙(inferred)과 같은 말일이다. 후보 규칙 자체는 손 트리 시험
    # (`test_결산월이_있으면_…`)이 본다.
    half = [r for r in rej if (r["bsns_year"], r["report_code"]) == ("2016", "11012")]
    assert len(half) == 1
    assert (half[0]["period_end_basis"], half[0]["period_end"]) == ("document", date(2016, 6, 30))


def test_보고서_종류_분포와_1Q_3Q_판정(built: build.BuildResult,
                                      rows: dict[str, dict[str, object]]) -> None:
    m = _gate(built, "EG3_fin_std").metrics
    assert m["n_by_report_code"] == REPORT_CODES
    assert m["n_report_code_month_mismatch"] == 0
    # 문서 doc_acode 는 1분기·3분기 둘 다 11013 — 개월 수가 가른다
    assert rows[SEC_1Q]["report_code"] == "11013"
    assert rows[SEC_1Q]["period_end"] == date(2018, 3, 31)
    assert rows[SEC_3Q]["report_code"] == "11014"
    assert rows[SEC_3Q]["period_end"] == date(2018, 9, 30)
    assert rows[SEC_3Q]["period_start"] == date(2018, 1, 1)


def test_삼성전자_2018_사업보고서_손검산(rows: dict[str, dict[str, object]]) -> None:
    r = rows[SEC]
    assert _num(r["revenue"]) == Decimal("243771415000000")
    assert _num(r["op_profit"]) == Decimal("58886669000000")
    assert _num(r["gross_profit"]) == Decimal("111377004000000")
    assert _num(r["net_income"]) == Decimal("44344857000000")
    assert _num(r["total_asset"]) == Decimal("339357244000000")
    assert _num(r["total_equity"]) == Decimal("247753177000000")
    assert _num(r["eps_basic"]) == Decimal("6461")
    # 매출총이익 = 매출 − 매출원가 (원 단위 항등)
    assert _num(r["gross_profit"]) == _num(r["revenue"]) - _num(r["cost_of_sales"])
    assert r["revenue_basis"] == "standard"
    assert r["period_end_basis"] == "document"
    assert r["vintage_kind"] == "api_restated"
    assert r["restated_unknown"] is True
    assert r["currency"] == "KRW"


def test_손익은_분기_3개월_사업보고서_12개월(rows: dict[str, dict[str, object]]) -> None:
    """반기보고서의 `thstrm_amount` 는 2분기 3개월 값이다(DEFECT-C02)."""
    q1 = _num(rows[SEC_1Q]["op_profit"])
    q2 = _num(rows[SEC_2Q]["op_profit"])
    q3 = _num(rows[SEC_3Q]["op_profit"])
    assert (q1, q2, q3) == (Decimal("15642170000000"), Decimal("14869035000000"),
                            Decimal("17574865000000"))
    # 원장의 반기 누계(thstrm_add_amount) 30,511,205 = 1Q + 2Q — 3개월 해석의 증거
    assert q1 + q2 == Decimal("30511205000000")


def test_4분기_파생은_연간에서_3분기_누계를_뺀다(rows: dict[str, dict[str, object]]) -> None:
    """4분기 = 연간 − 3분기 보고서 9개월 누계(e1.32.0 연구 DB S1-d). 삼성전자 2018 은 재분류가 없어 3분기 누계
    (원장 `thstrm_add_amount` 48,086,070 · 184,506,365 백만원)가 1~3분기 3개월 값 합과 같다 — 옛 식과 값이 같다."""
    r = rows[SEC]
    q_sum = (_num(rows[SEC_1Q]["op_profit"]) + _num(rows[SEC_2Q]["op_profit"])
             + _num(rows[SEC_3Q]["op_profit"]))
    assert _num(r["op_profit_q4_derived"]) == _num(r["op_profit"]) - q_sum
    assert _num(r["op_profit_q4_derived"]) == Decimal("10800599000000")
    assert _num(r["revenue_q4_derived"]) == Decimal("59265050000000")
    assert r["q4_derived_n_rows"] == 4
    assert r["q4_derived_available_date"] == date(2019, 4, 1)
    assert r["q4_derived_basis"] == "ytd_9m"
    # 분기 행에는 q4 파생이 붙지 않는다
    assert rows[SEC_2Q]["op_profit_q4_derived"] is None
    assert rows[SEC_2Q]["q4_derived_n_rows"] is None
    assert rows[SEC_2Q]["q4_derived_basis"] is None
    assert rows[SEC_2Q]["flow_3m_is_ytd"] is False


def test_구성_분기가_모자라면_부분합을_만들지_않는다(rows: dict[str, dict[str, object]]) -> None:
    """절단본에 삼성전자 2015 분기 보고서가 없다 — 부분합 금지로 q4 는 전부 NULL."""
    r = rows["20160330003536"]
    assert r["bsns_year"] == "2015" and r["report_code"] == "11011"
    assert r["q4_derived_n_rows"] == 1
    assert all(r[c] is None for c in rules_s12.Q4_COLUMNS)


def test_현금흐름은_누계이고_분기_파생이_따로_붙는다(rows: dict[str, dict[str, object]]) -> None:
    ytd = {k: _num(rows[k]["cf_operating_ytd"]) for k in (SEC_1Q, SEC_2Q, SEC_3Q, SEC)}
    assert ytd[SEC_1Q] < ytd[SEC_2Q] < ytd[SEC_3Q] < ytd[SEC]
    # 1분기는 누계 자체가 분기값
    assert _num(rows[SEC_1Q]["cf_operating_q"]) == ytd[SEC_1Q]
    assert rows[SEC_1Q]["cf_q_n_rows"] == 1
    assert _num(rows[SEC_2Q]["cf_operating_q"]) == ytd[SEC_2Q] - ytd[SEC_1Q]
    assert _num(rows[SEC_3Q]["cf_operating_q"]) == ytd[SEC_3Q] - ytd[SEC_2Q]
    assert _num(rows[SEC]["cf_operating_q"]) == ytd[SEC] - ytd[SEC_3Q]
    assert rows[SEC_3Q]["cf_q_n_rows"] == 2
    assert rows[SEC_3Q]["cf_q_available_date"] == rows[SEC_3Q]["rcept_dt"]


def test_PIT_축은_접수일이고_값_증거가_있는_정정만_원본일을_잇는다(
        rows: dict[str, dict[str, object]]) -> None:
    # 절단본의 정정 판 그룹은 전부 그 판 줄만 있다(백필 구간 — API 가 최신 정정본 하나만 줬다).
    # 값 증거가 없으므로 e1.31.0 이 낱말로 당기던 8행이 e1.32.0(S1-b)에서 정정일로 돌아간다
    moved = [r for r in rows.values() if r["available_date"] != r["rcept_dt"]]
    assert len(moved) == N_ORIG_FILING
    for r in rows.values():
        assert r["available_basis"] == "derived"
        assert r["period_end"] <= r["available_date"] <= r["rcept_dt"]


def test_계정_커버율이_기록된다(built: build.BuildResult) -> None:
    m = _gate(built, "EG3_fin_std").metrics
    cov = m["coverage_by_account"]
    assert isinstance(cov, dict)
    assert set(cov) == set(rules_s12.ACCOUNTS)
    assert cov["revenue"] == cov["total_asset"] == cov["cf_operating_ytd"] == 1.0
    # DESIGN §4-4 추가 3계정은 완전일치만 쓰므로 커버율이 낮다 — 사실을 기록하고 넘어간다
    assert 0.0 < float(str(cov["borrowings"])) < 0.1
    assert 0.0 < float(str(cov["depreciation"])) < 0.1
    assert 0.0 < float(str(cov["interest_expense"])) < 0.1
    # e1.45.0(N-116) 에 33 계정을 더했다
    assert m["n_accounts_declared"] == 24 + 34
    assert m["n_group_without_account_std"] == 0


def test_접수_지연은_api_restated_축을_드러낸다(built: build.BuildResult) -> None:
    m = _gate(built, "EG3_fin_std").metrics
    assert m["rcept_lag_p50"] == 45.0
    assert m["rcept_lag_max"] == 445.0      # 정정본의 접수번호를 API 가 돌려준다


def test_EG6_은_비12월_결산_표본이_없어_skip(built: build.BuildResult) -> None:
    g = _gate(built, "EG6_fin_std")
    assert g.status is GateStatus.SKIP and g.detail == "no_coverage"
    assert (g.metrics["n_dec_fy"], g.metrics["n_dec_fy_nonmatch"]) == (N_OUT, 0)
    assert g.metrics["n_nondec_fy"] == 0


def test_절단본_직전_기준은_전부_증언되고_끊긴_구간이_없다(built: build.BuildResult,
                                                        rows: dict[str, dict[str, object]]
                                                        ) -> None:
    """절단본 9법인은 전부 `standard` 라 **전환 사례가 없다** — 그래서 전환은 합성으로 짓는다.

    여기서 보는 것은 조회 축이 실제로 붙느냐다: 220행 중 178행이 직전 회계연도를 찾았고
    (첫 해 42행은 직전이 없어 NULL), 게이트의 두 방향 검산이 모두 0이다.
    """
    m = _gate(built, "EG3_fin_std").metrics
    assert m["n_by_revenue_basis"] == {"standard": N_OUT}
    assert m["n_by_revenue_basis_prev"] == {"None": N_OUT - N_PREV_FILLED,
                                            "standard": N_PREV_FILLED}
    for k in ("n_revenue_basis_prev_outside_vocab", "n_revenue_basis_prev_unwitnessed",
              "n_revenue_basis_prev_missing", "n_revenue_basis_changed",
              "n_corp_revenue_basis_changed"):
        assert m[k] == 0, k
    # 삼성전자 2018 사업보고서의 직전은 2017 사업보고서다
    assert rows[SEC]["revenue_basis"] == "standard"
    assert rows[SEC]["revenue_basis_prev"] == "standard"


# ── 선언 ↔ SQL ↔ fin_map 대조 ─────────────────────────────────────────────────

def test_계정_대응표는_fin_map_에서_유도된다() -> None:
    assert len(rules_s12.ACCOUNTS) == 24 + 34          # e1.45.0(N-116) 34 계정
    assert set(FIN_MAP) | set(rules_s12.EXTRA_ACCOUNTS) == set(rules_s12.ACCOUNTS)
    assert set(FIN_MAP) & set(rules_s12.EXTRA_ACCOUNTS) == set()
    assert "gross_profit" in FIN_MAP        # 추가 계정이 아니라 FIELD_MAP 판정만 바뀐다
    metrics = {r[0] for r in rules_s12.acct_rows()}
    assert metrics == set(rules_s12.ACCOUNTS)


def test_기간_문서_자격은_sql_doc_CTE_와_같다() -> None:
    """EG3 기간 증인(`DOC_QUALIFIED_PRED`)과 `.sql` `doc` CTE 가 같은 자격을 써야 '자기 문서
    우선'이 맞물린다. 조건 집합 등식 — 어느 쪽에 조건이 더해지거나 빠져도 걸린다."""
    sql = rules_s12.SQL_PATH.read_text(encoding="utf-8")
    doc = sql.split("\ndoc AS (", 1)[1].split("),", 1)[0]
    where = " ".join(doc.split("WHERE", 1)[1].split("QUALIFY", 1)[0].split())
    pred = rules_s12.DOC_QUALIFIED_PRED.format(a="m").replace("m.", "")
    assert set(where.split(" AND ")) == set(pred.split(" AND "))


def test_sql_의_acct_블록은_생성기_문자열과_같다() -> None:
    sql = rules_s12.SQL_PATH.read_text(encoding="utf-8")
    assert rules_s12.acct_values_sql() in sql


def test_cf_분기_직전_보고서_대응표가_sql_과_같다() -> None:
    """`CF_PRIOR_REPORT` 가 정본이고 `.sql` 의 CASE 가 그것을 그대로 옮긴다(S05 대응표 규약)."""
    sql = rules_s12.SQL_PATH.read_text(encoding="utf-8")
    assert rules_s12.CF_PRIOR_REPORT == {"11012": "11013", "11014": "11012", "11011": "11014"}
    for cur, prior in rules_s12.CF_PRIOR_REPORT.items():
        assert f"WHEN '{cur}' THEN '{prior}'" in sql, (cur, prior)
    # 1분기(11013)는 누계 자체가 분기값이라 대응표에 없다
    assert "11013" not in rules_s12.CF_PRIOR_REPORT


def test_판본_어휘는_4C_확장분까지_선언한다() -> None:
    assert rules_s12.VINTAGE_KIND_VOCAB[0] == rules_s12.VINTAGE_KIND == "api_restated"
    assert set(rules_s12.VINTAGE_KIND_VOCAB) == {"api_restated", "original", "corrected"}


def test_파생_컬럼_이름_규약() -> None:
    assert rules_s12.Q4_COLUMNS[0] == "revenue_q4_derived"
    assert rules_s12.CF_Q_COLUMNS[:4] == ("cf_operating_q", "cf_investing_q", "cf_financing_q",
                                          "capex_q")
    # 현금흐름 새 칸(N-116)도 `<칸 앞부분>_q` 를 단다
    assert len(rules_s12.CF_Q_COLUMNS) == 4 + 15
    assert {"cf_depreciation_q", "interest_paid_q", "st_borrow_repaid_q", "bonds_repaid_q"} <= set(
        rules_s12.CF_Q_COLUMNS)
    declared = list(FIN_STD.columns)
    for c in (*rules_s12.ACCOUNTS, *rules_s12.Q4_COLUMNS, *rules_s12.CF_Q_COLUMNS):
        assert c in declared, c
    assert declared[:5] == ["corp_code", "period_end", "report_code", "fs_div", "vintage_kind"]
    assert FIN_STD.grain == ("corp_code", "period_end", "report_code", "fs_div", "vintage_kind")


def test_매출_기준_두_축이_필드로_나간다() -> None:
    """`financial.revenue` 의 소비 규약이 읽으라고 말하는 라벨은 **선언되어 있어야** 한다.

    값만 내보내고 근거를 안 내보내면 "standard 끼리만 비교하라"는 규약이 소비자가 지킬 수
    없는 약속이 된다. 두 라벨은 `dataset_profile`(S19) 행으로 나가고 어휘가 닫혀 있다.
    """
    fields = {f.field_id: f for f in rules_s12.FIELDS_FIN}
    revenue = fields["financial.revenue"]
    # 금융업 매출 규칙이 확정돼 V03·Q03·G01 의 partial_support 가 풀린다
    assert revenue.requires_confirmation is False
    assert "revenue_basis_prev" in revenue.evidence
    for field_id, column in (("financial.revenue_basis", "revenue_basis"),
                             ("financial.revenue_basis_prev", "revenue_basis_prev")):
        f = fields[field_id]
        assert f.columns == (column,)
        assert f.value_type == "category" and f.unit == ""
        assert f.scope == "internal"
        assert f.requires_confirmation is False
        assert f.point_in_time is True
        assert column in FIN_STD.columns
    assert rules_s12.REVENUE_BASIS_VOCAB == ("standard", "banking_gross", "insurance_gross",
                                             "consensus", "no_is_statement", "unmapped")
    assert rules_s12.REVENUE_BASIS_NULL_REASONS == ("no_is_statement", "unmapped")


def test_직전_회계연도_술어는_sql_과_같은_축이다() -> None:
    """게이트는 `.sql` 의 `basis_prev` 를 베끼지 않고 **되풀이 계산**한다 — 축은 하나여야 한다."""
    sql = rules_s12.SQL_PATH.read_text(encoding="utf-8")
    assert "basis_prev AS (" in sql
    # `.sql` 도 게이트도 (법인 · 해소된 report_code · fs_div · bsns_year − 1) 로 잇는다
    assert "bp.fy = TRY_CAST(j.bsns_year AS INTEGER) - 1" in sql
    assert "TRY_CAST(o.bsns_year AS INTEGER) - 1" in rules_s12.PREV_FY_PREDICATE
    for token in ("p.corp_code = o.corp_code", "p.report_code = o.report_code",
                  "p.fs_div = o.fs_div"):
        assert token in rules_s12.PREV_FY_PREDICATE, token


def test_격리_어휘와_상수_선언() -> None:
    assert FIN_STD.reject_reasons == ("non_krw", "period_unresolved",
                                      "rcept_lag_out_of_range", "total_asset_nonpositive",
                                      "unit_scale_suspect", "duplicate_vintage")
    assert FIN_STD.consts == ("period_end_lag_max_days", "rcept_lag_p99_days",
                              "quarter_months", "half_months",
                              "three_quarter_months", "unit_scale_log10_min",
                              "unit_scale_min_rows", "borrow_interest_liab_ratio_min",
                              "borrow_lease_interest_ratio_max", "borrow_zero_residual_ratio_max")
    assert FIN_STD.inputs == ("stg_fin", "stg_doc_meta", "stg_disclosure",
                              "disclosure_version", "corp")


def test_픽스처는_전부_positive_이고_키가_유일하다(built: build.BuildResult) -> None:
    fx = json.loads((Path(rules_s12.__file__).parent / "fixtures"
                     / "fin_std.json").read_text(encoding="utf-8"))
    assert len(fx) >= 20
    assert {f["fixture_class"] for f in fx} == {"positive"}
    assert all(set(f["key"]) == {"rcept_no"} for f in fx)
    assert _gate(built, "EG4").metrics["n_fixtures"] == len(fx)


# ── 손 트리 부정 픽스처 ───────────────────────────────────────────────────────

OBSERVED = date(2026, 9, 1)          # 손 트리의 재수집 관측일(판본 선택 축)
# 손 트리 stage 판의 원장 스냅샷 — 시나리오의 가장 늦은 관측(G-21 정정 09-28) 뒤.
# EG13 이 이 id 의 KST 날짜를 공개일 상한으로 읽는다.
HAND_SNAPSHOT = "snap_20260930T000000Z"


def _stage_available(rcept: str, rcept_dt: date) -> date:
    """가짜 stage `stg_disclosure.available_date` — stage E08 규칙(원천 rcept_dt 와 접수번호 앞
    8자리 중 늦은 쪽)을 그대로 흉내 낸다. 정상 접수는 rcept_dt 와 같다."""
    return max(rcept_dt, date(int(rcept[:4]), int(rcept[4:6]), int(rcept[6:8])))


def _fin_row(corp: str, year: str, reprt: str, rcept: str, *, sj: str, account_id: str,
             account_nm: str, amount: float | None, is_krw: bool = True, currency: str = "KRW",
             ord_: int = 1, observed: date = OBSERVED,
             account_std: bool = True, add_amount: float | None = None) -> dict[str, object]:
    # `account_std` = stage 의 `account_id <> '-표준계정코드 미사용-'`(rules_dart). 비표준 이름
    # 폴백(capex 자산별 합)을 시험하려면 이 축을 손으로 내려야 한다.
    # `account_nm_norm` 도 stage 파생 컬럼(T-E)이라 같은 규칙(공백 제거)으로 여기서 만든다.
    # `add_amount` = 원천 누계 칸 `thstrm_add_amount`(분기 손익의 연초 누계 — 4분기 파생의 9개월 누계 축,
    # e1.32.0 연구 DB S1-d). 사업보고서·재무상태표·현금흐름표 줄은 원천에서도 비어 있다.
    return {"corp_code": corp, "bsns_year": year, "reprt_code": reprt, "fs_div": "CFS",
            "sj_div": sj, "account_id": account_id, "account_detail": "",
            "ord": ord_, "account_nm": account_nm,
            "account_nm_norm": re.sub(r"\s+", "", account_nm),
            "thstrm_amount": amount, "thstrm_add_amount": add_amount,
            "account_std": account_std, "is_krw": is_krw,
            "currency": currency, "rcept_no": rcept, "observed_date": observed}


def _fixture_file(tmp_path: Path, name: str, key: str, column: str, expect: object) -> Path:
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(
        [{"case": "hand", "key": {"rcept_no": key}, "column": column, "expect": expect,
          "source": "hand — 손 트리 부정 픽스처의 EG4 자리를 채운다"}], ensure_ascii=False),
        encoding="utf-8")
    return path


def _hand_build(make_stage_tree, tmp_path: Path, corps: list[tuple[str, str | None]],
                reports: list[tuple[str, str, str, str, date, date | None, str | None]],
                fin: list[dict[str, object]], fixture: tuple[str, str, object],
                duplicate_disclosure: bool = False,
                report_names: dict[str, str] | None = None,
                extra_disclosures: list[tuple[str, str, str, date]] | None = None,
                corrections: list[dict[str, object]] | None = None,
                period_from: dict[str, date] | None = None,
                **bl: object) -> build.BuildResult:
    """corps = [(corp_code, acc_mt)] · reports = [(rcept, corp, year, reprt, rcept_dt,
    period_to, doc_acode)] — period_to 가 None 이면 문서가 없는 그룹이다.
    `duplicate_disclosure` 는 첫 접수의 재수집 판본을 `stg_disclosure` 에 하나 더 실는다.
    정정 판본 시험용: `report_names` 는 접수번호별 공시명(기본 '사업보고서 (YYYY.12)'),
    `extra_disclosures` = [(rcept, corp, report_nm, rcept_dt)] 는 재무 행이 없는 공시(원본·중간 정정),
    `corrections` 는 `stg_doc_correction` 행(기본 = 첫 접수 한 행).
    `period_from` 은 접수번호별 문서 기간 시작일이다 — 없으면 period_to 해의 1월 1일(12월 결산)."""
    names = report_names or {}
    make_stage_tree = functools.partial(make_stage_tree, snapshot_id=HAND_SNAPSHOT)   # EG13 기준일
    tree = make_stage_tree(tmp_path, "stg_corp_map",
                           [{"corp_code": c, "ticker": f"{i:06d}", "corp_name_current": c}
                            for i, (c, _) in enumerate(corps)])
    make_stage_tree(tmp_path, "stg_company",
                    [{"corp_code": c, "acc_mt": m, "induty_code_current": "26",
                      "observed_date": date(2026, 1, 1)} for c, m in corps])
    listed = [(r, c, names.get(r, f"사업보고서 ({y}.12)"), dt)
              for r, c, y, _rc, dt, _pt, _ac in reports] + list(extra_disclosures or [])
    disclosures = [{"rcept_no": r, "rcept_dt": dt, "corp_code": c, "report_nm": nm,
                    "is_correction": nm.startswith(("[기재정정]", "[첨부정정]")),
                    "rm_corrected_later": False, "available_date": _stage_available(r, dt),
                    "observed_date": OBSERVED}
                   for r, c, nm, dt in listed]
    if duplicate_disclosure:
        disclosures.append({**disclosures[0], "observed_date": date(2026, 9, 3)})
    make_stage_tree(tmp_path, "stg_disclosure", disclosures,
                    partition_class="receipt_axis")
    make_stage_tree(tmp_path, "stg_doc_correction",
                    corrections if corrections is not None else
                    [{"rcept_no": reports[0][0], "page_found": True,
                      "filed_date": reports[0][4], "filed_date_status": "parsed",
                      "reason_raw": "", "items": ""}], partition_class="receipt_axis")
    make_stage_tree(tmp_path, "stg_doc_index",
                    [{"rcept_no": r, "zip_ok": True, "observed_date": OBSERVED}
                     for r, *_ in reports], partition_class="receipt_axis")
    make_stage_tree(tmp_path, "stg_doc_meta",
                    [{"rcept_no": r, "member_role": "main", "doc_acode": ac,
                      "period_from": (None if pt is None
                                      else (period_from or {}).get(r, date(pt.year, 1, 1))),
                      "period_to": pt}
                     for r, _c, _y, _rc, _dt, pt, ac in reports],
                    partition_class="receipt_axis")
    # 누계 칸은 대부분의 손 트리에서 전부 비어 있다 — 값으로 추론하면 VARCHAR 라 `thstrm_amount`(float)와
    # 같은 수치 타입으로 못박는다
    make_stage_tree(tmp_path, "stg_fin", fin, partition_class="receipt_axis",
                    types={"thstrm_add_amount": "DOUBLE"})

    equity_root = tmp_path / "equity"
    base = _with(_seed(), **bl)
    for rule, fx in ((rules_s01.CORP, ("corp", "corp_code", corps[0][0])),
                     (rules_s11.DISCLOSURE_VERSION,
                      ("dv", "available_basis", "derived"))):
        path = tmp_path / f"fx_{rule.name}.json"
        key_col, col, expect = fx[0], fx[1], fx[2]
        payload = ([{"case": "hand", "key": {"corp_code": corps[0][0]}, "column": col,
                     "expect": expect, "source": "hand"}] if key_col == "corp"
                   else [{"case": "hand", "key": {"rcept_no": reports[0][0]}, "column": col,
                          "expect": expect, "source": "hand"}])
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        r = build.build_table(rule, tree.stage_root, equity_root, base,
                              build_id=f"b_hand_{rule.name}", fixtures_path=path,
                              gate_thresholds={"EG7": 1.0})
        assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    key, column, expect = fixture
    return build.build_table(
        FIN_STD, tree.stage_root, equity_root, base, build_id="b_hand_fin",
        fixtures_path=_fixture_file(tmp_path, "fx_fin_std", key, column, expect),
        gate_thresholds={"EG7": 1.0})


def test_부정_결산월도_문서도_없으면_period_unresolved(make_stage_tree, tmp_path: Path) -> None:
    corps = [("00000001", "12"), ("00000002", None)]
    reports = [
        ("20210330000001", "00000001", "2020", "11011", date(2021, 3, 30),
         date(2020, 12, 31), "11011"),
        ("20210330000002", "00000002", "2020", "11011", date(2021, 3, 30), None, None),
    ]
    fin = [
        _fin_row("00000001", "2020", "11011", "20210330000001", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=100.0),
        _fin_row("00000002", "2020", "11011", "20210330000002", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=200.0),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20210330000001", "period_end_basis", "document"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    assert (r.n_rows, r.n_reject) == (1, 1)
    assert r.out_dir is not None
    rej = _rejects(r.out_dir)
    assert [x["reject_reason"] for x in rej] == ["period_unresolved"]
    assert rej[0]["corp_code"] == "00000002"
    assert rej[0]["period_end"] is None and rej[0]["period_end_basis"] is None


def test_결산월이_있으면_문서_없이도_후보_규칙이_기간을_찾는다(make_stage_tree,
                                                             tmp_path: Path) -> None:
    corps = [("00000001", "12"), ("00000002", "12")]
    reports = [
        ("20210330000001", "00000001", "2020", "11011", date(2021, 3, 30),
         date(2020, 12, 31), "11011"),
        ("20210330000002", "00000002", "2020", "11011", date(2021, 3, 30), None, None),
    ]
    fin = [
        _fin_row("00000001", "2020", "11011", "20210330000001", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=100.0),
        _fin_row("00000002", "2020", "11011", "20210330000002", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=200.0),
    ]
    # 이 손 트리는 2행 중 1행이 `inferred` 라 seed 임계(0.2)를 구조적으로 넘는다 — 여기서 보는
    # 것은 후보 규칙이지 최근 구간 비율이 아니므로 임계를 등재 해제한다(DEFECT-F01 게이트).
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20210330000002", "period_end_basis", "inferred"),
                    fin_std_inferred_recent_ratio_max=None)
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    assert (r.n_rows, r.n_reject) == (2, 0)
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    inferred = rows["20210330000002"]
    assert inferred["period_end"] == date(2020, 12, 31)
    assert inferred["period_end_basis"] == "inferred"
    assert inferred["report_code"] == "11011"     # 문서가 없으면 API 축을 쓴다
    assert inferred["period_start"] is None


def test_부정_비KRW_그룹은_격리된다(make_stage_tree, tmp_path: Path) -> None:
    corps = [("00000001", "12"), ("00000002", "12")]
    reports = [
        ("20210330000001", "00000001", "2020", "11011", date(2021, 3, 30),
         date(2020, 12, 31), "11011"),
        ("20210330000002", "00000002", "2020", "11011", date(2021, 3, 30),
         date(2020, 12, 31), "11011"),
    ]
    fin = [
        _fin_row("00000001", "2020", "11011", "20210330000001", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=100.0),
        _fin_row("00000002", "2020", "11011", "20210330000002", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=200.0,
                 is_krw=False, currency="HKD"),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20210330000001", "currency", "KRW"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    assert (r.n_rows, r.n_reject) == (1, 1)
    assert r.out_dir is not None
    rej = _rejects(r.out_dir)
    assert [(x["corp_code"], x["reject_reason"]) for x in rej] == [("00000002", "non_krw")]


def test_부정_같은_grain_으로_접히면_둘_다_격리된다(make_stage_tree, tmp_path: Path) -> None:
    """서로 다른 (bsns_year, reprt_code) 가 같은 period_end·report_code 로 풀리는 경우.

    어느 쪽이 옳은지 규칙이 못 고르므로 둘 다 격리한다 — 하나를 고르면 EG3-P01(키 유일)은
    통과하지만 어떤 판본이 남았는지가 비결정이 된다.
    """
    corps = [("00000001", "12"), ("00000002", "12")]
    reports = [
        ("20210330000003", "00000002", "2020", "11011", date(2021, 3, 30),
         date(2020, 12, 31), "11011"),        # 충돌 없는 대조군
        ("20210330000001", "00000001", "2020", "11011", date(2021, 3, 30),
         date(2020, 12, 31), "11011"),
        ("20220330000002", "00000001", "2021", "11011", date(2022, 3, 30),
         date(2020, 12, 31), "11011"),        # 문서가 같은 기간을 가리킨다
    ]
    fin = [
        _fin_row("00000002", "2020", "11011", "20210330000003", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=300.0),
        _fin_row("00000001", "2020", "11011", "20210330000001", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=100.0),
        _fin_row("00000001", "2021", "11011", "20220330000002", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=200.0),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20210330000003", "period_end", "2020-12-31"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    assert (r.n_rows, r.n_reject) == (1, 2)
    assert r.out_dir is not None
    rej = _rejects(r.out_dir)
    assert {x["corp_code"] for x in rej} == {"00000001"}
    assert {x["reject_reason"] for x in rej} == {"duplicate_vintage"}
    assert dict(_gate(r, "EG7").metrics["reject_by_reason"]) == {"duplicate_vintage": 2}


@pytest.mark.parametrize(("years", "kept", "rejected"), [
    (("2024", "2025"), ["2025"], ["2024"]),
    (("2023", "2024"), [], ["2023", "2024"]),         # 기말일 연도와 맞는 행이 없으면 지금처럼 둘 다 격리
], ids=["one_matches_period_end_year", "none_matches"])
def test_같은_접수가_두_사업연도로_오면_기말일_연도_행만_남긴다(make_stage_tree, tmp_path: Path,
                                                   years: tuple[str, str], kept: list[str],
                                                   rejected: list[str]) -> None:
    """082660(00442455) 꼴 — 2024 사업보고서가 없어 2024 연간 조회 응답에 2025 사업보고서(같은 접수)가 실려 왔다.
    문서 기말일(2025-12-31)로 두 그룹이 같은 grain 이 되어 옛 규칙은 둘 다 격리했고, 진짜 2025 연간 행까지 산출에서
    빠졌다(10-31 서버 e1.33.0 — duplicate_vintage 격리는 이 1묶음 2행이 전부). 같은 접수면 같은 보고서라 bsns_year =
    기말일 연도인 행 하나를 남기고 나머지만 격리한다. 접수가 다른 grain 충돌은 위 시험대로 둘 다 격리."""
    corps = [("00000001", "12"), ("00000002", "12")]
    rcept = "20260324000091"
    reports = [
        ("20260324000003", "00000002", "2025", "11011", date(2026, 3, 24),
         date(2025, 12, 31), "11011"),        # 충돌 없는 대조군
        (rcept, "00000001", "2025", "11011", date(2026, 3, 24), date(2025, 12, 31), "11011"),
    ]
    fin = [_fin_row("00000002", "2025", "11011", "20260324000003", sj="IS",
                    account_id="ifrs-full_Revenue", account_nm="매출액", amount=300.0)]
    fin += [_fin_row("00000001", y, "11011", rcept, sj="IS", account_id="ifrs-full_Revenue",
                     account_nm="매출액", amount=100.0) for y in years]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260324000003", "period_end", "2025-12-31"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    assert r.out_dir is not None
    got = sorted(str(x["bsns_year"]) for x in _rows(r.out_dir) if x["corp_code"] == "00000001")
    assert got == kept
    rej = _rejects(r.out_dir)
    assert sorted((str(x["bsns_year"]), x["reject_reason"]) for x in rej) == [
        (y, "duplicate_vintage") for y in rejected]


# ── 정정본의 원본 공시일 승계 — 값으로 판정 (e1.32.0 연구 DB S1-b) ──────────────────────────────
# 공개일 = 그 값이 처음 공개된 날. 그룹의 판(최신 접수)이 정정이고 링크된 원본의 첫 장 제출일이
# 확인되면, 원장(stg_fin)에 남은 원본 판 줄과 정정 판 줄이 fin_std 가 읽는 네 표(BS·IS·CIS·CF)에서
# 다중집합으로 같을 때만 원본 공시일을 잇는다. 원본 줄이 없거나(백필 구간 — API 가 최신 정정본 하나만
# 줬다) 값이 다르면 정정일이다. 정정 첫 장 항목 낱말(`corr_has_fin_item`)은 판단에 쓰지 않는다
# (09-30 e1.22.0 의 낱말 규칙을 대체 — 낱말이 놓친 정정이 정정일보다 최대 1,765일 일찍 보였다).
def _three_stmt(corp: str, year: str, reprt: str, rcept: str, scale: float,
                observed: date = OBSERVED) -> list[dict[str, object]]:
    """한 보고서의 손익 · 재무상태 · 현금흐름 한 줄씩 — 값은 `scale` 배라 보고서끼리 섞이면 드러난다."""
    return [
        _fin_row(corp, year, reprt, rcept, sj="IS", account_id="ifrs-full_Revenue",
                 account_nm="매출액", amount=100.0 * scale, observed=observed),
        _fin_row(corp, year, reprt, rcept, sj="BS", account_id="ifrs-full_Assets",
                 account_nm="자산총계", amount=1000.0 * scale, observed=observed),
        _fin_row(corp, year, reprt, rcept, sj="CF",
                 account_id="ifrs-full_CashFlowsFromUsedInOperatingActivities",
                 account_nm="영업활동현금흐름", amount=10.0 * scale, observed=observed),
    ]


def test_같은_해_같은_종류의_보고서를_두_번_내면_앞_보고서_행도_남는다(make_stage_tree,
                                                                tmp_path: Path) -> None:
    """재현(11-13~11-19 조용한 손실 미설명 · 리츠 등 23사, N-74): 결산 주기가 6개월 · 3개월인 법인은 한 해에 같은
    종류의 정기보고서를 두 번 이상 낸다 — DART 재무 API 의 요청 키(법인 · 사업연도 · 보고서 종류)가 같아 한 묶음에
    기간이 다른 보고서가 겹친다. 옛 식은 묶음마다 최신 접수 하나만 골라 뒤 보고서가 들어온 날 앞 보고서 행이 사라졌다.

    법인 1 = 반기보고서 2025.03 · 2025.09(6개월 결산 리츠 꼴) · 법인 2 = 사업보고서 2025.05 · 2025.08(3개월 결산 꼴 —
    4분기 파생 묶음의 키가 겹친다) · 법인 3 = 대조군. 값은 보고서마다 배수가 달라 섞이면 드러난다."""
    corps = [("00000001", "12"), ("00000002", "12"), ("00000003", "12")]
    reports = [
        ("20250514000001", "00000001", "2025", "11012", date(2025, 5, 14), date(2025, 3, 31), "11012"),
        ("20251113000002", "00000001", "2025", "11012", date(2025, 11, 13), date(2025, 9, 30), "11012"),
        ("20250814000003", "00000002", "2025", "11011", date(2025, 8, 14), date(2025, 5, 31), "11011"),
        ("20251116000004", "00000002", "2025", "11011", date(2025, 11, 16), date(2025, 8, 31), "11011"),
        ("20250330000005", "00000003", "2024", "11011", date(2025, 3, 30), date(2024, 12, 31), "11011"),
    ]
    names = {"20250514000001": "반기보고서 (2025.03)", "20251113000002": "반기보고서 (2025.09)",
             "20250814000003": "사업보고서 (2025.05)", "20251116000004": "사업보고서 (2025.08)"}
    starts = {"20250514000001": date(2025, 1, 1), "20251113000002": date(2025, 7, 1),
              "20250814000003": date(2025, 3, 1), "20251116000004": date(2025, 6, 1)}
    fin = [row for (rc, corp, year, reprt, *_), k in zip(reports, (1.0, 2.0, 3.0, 4.0, 5.0), strict=True)
           for row in _three_stmt(corp, year, reprt, rc, k)]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20250330000005", "period_end", "2024-12-31"),
                    report_names=names, period_from=starts)
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    assert (r.n_rows, r.n_reject) == (5, 0)            # 옛 식 (3, 0) — 앞 보고서 두 행이 없다
    assert r.out_dir is not None
    got = {(x["corp_code"], str(x["period_end"])): x for x in _rows(r.out_dir)}
    expect = {("00000001", "2025-03-31"): ("20250514000001", 1), ("00000001", "2025-09-30"): ("20251113000002", 2),
              ("00000002", "2025-05-31"): ("20250814000003", 3), ("00000002", "2025-08-31"): ("20251116000004", 4),
              ("00000003", "2024-12-31"): ("20250330000005", 5)}
    assert set(got) == set(expect)
    for key, (rcept, k) in expect.items():
        row = got[key]
        assert row["rcept_no"] == rcept and row["bsns_year"] == ("2024" if k == 5 else "2025"), key
        assert (_num(row["revenue"]), _num(row["total_asset"]), _num(row["cf_operating_ytd"])) == (
            Decimal(100 * k), Decimal(1000 * k), Decimal(10 * k)), key      # 그 보고서 자신의 값
        assert row["available_date"] == next(dt for rc, *_x, dt, _pt, _ac in reports if rc == rcept), key
    for key in (("00000002", "2025-05-31"), ("00000002", "2025-08-31")):     # 4분기 파생 묶음도 보고서마다 따로
        assert got[key]["q4_derived_n_rows"] == 1 and got[key]["revenue_q4_derived"] is None, key


_ORIG = ("20210330000001", date(2021, 3, 30))
_NONFIN = "VIII. 임원 및 직원 등에 관한 사항 1. 임원 및 직원의 현황"


def _correction_row(make_stage_tree, tmp_path: Path,
                    chain: list[tuple[str, date, str, date]]) -> dict[str, object]:
    """chain = [(정정 접수번호, 접수일, 정정 항목, 첫 장의 원본 제출일)] — 마지막이 API 가 돌려준
    판(재무 행의 접수번호)이다. 원본은 `_ORIG` 이고 **원본 판의 재무 행은 없다**(백필 구간 모양)."""
    corps = [("00000001", "12")]
    last, last_dt = chain[-1][0], chain[-1][1]
    reports = [(last, "00000001", "2020", "11011", last_dt, date(2020, 12, 31), "11011")]
    fin = [_fin_row("00000001", "2020", "11011", last, sj="IS",
                    account_id="ifrs-full_Revenue", account_nm="매출액", amount=100.0)]
    corr_nm = "[기재정정]사업보고서 (2020.12)"
    extra = [(_ORIG[0], "00000001", "사업보고서 (2020.12)", _ORIG[1])] + [
        (r, "00000001", corr_nm, dt) for r, dt, _it, _fd in chain[:-1]]
    corrections = [{"rcept_no": r, "page_found": True, "filed_date": fd,
                    "filed_date_status": "parsed", "reason_raw": "기재정정",
                    "items": json.dumps([{"항목": it}], ensure_ascii=False)}
                   for r, _dt, it, fd in chain]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin, (last, "rcept_no", last),
                    report_names={r: corr_nm for r, *_ in chain}, extra_disclosures=extra,
                    corrections=corrections)
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    assert r.out_dir is not None
    out = _rows(r.out_dir)
    assert len(out) == 1
    return out[0]


def test_원본_판_줄이_없으면_재무_무관_정정도_정정일을_지킨다(make_stage_tree,
                                                         tmp_path: Path) -> None:
    """백필 구간 모양 — 원장에 원본 값이 없어 정정본 값이 원본과 같다는 증거가 없다. 정정 첫 장
    항목이 비재무여도 정정일이다(e1.22.0 은 낱말만 보고 원본 공시일을 이었다 — 대원화성 FY2018
    정정본 순이익 10.8억(원본 26.6억)이 2019-04-01 부터 보였다)."""
    row = _correction_row(make_stage_tree, tmp_path,
                          [("20210615000002", date(2021, 6, 15), _NONFIN, _ORIG[1])])
    assert row["rcept_no"] == "20210615000002"
    assert row["rcept_dt"] == date(2021, 6, 15)
    assert row["available_date"] == date(2021, 6, 15)
    assert row["available_basis"] == "derived"


def test_재제출본은_접수번호_날짜부터_보인다(make_stage_tree, tmp_path: Path) -> None:
    """J-41(N-26 4.2) — 박셀바이오 재제출본. 목록 API 가 2025-08-28 접수번호에 원래 제출일
    rcept_dt(2024-03-19)를 붙인다. 공개일은 stage 가 보정한 `stg_disclosure.available_date`
    (접수번호 날짜)다 — 원천 rcept_dt 를 쓰면 527일 look-ahead. 판의 `rcept_dt` 는 원천 그대로
    기간 판정·접수 지연 격리 축으로 남는다."""
    rcept = "20250828000446"
    corps = [("01335851", "12")]
    reports = [(rcept, "01335851", "2023", "11011", date(2024, 3, 19), date(2023, 12, 31),
                "11011")]
    fin = [_fin_row("01335851", "2023", "11011", rcept, sj="IS",
                    account_id="ifrs-full_Revenue", account_nm="매출액", amount=100.0)]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin, (rcept, "rcept_no", rcept))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    out = _rows(r.out_dir)                             # type: ignore[arg-type]
    assert len(out) == 1
    assert out[0]["rcept_dt"] == date(2024, 3, 19)
    assert out[0]["available_date"] == date(2025, 8, 28)


# ── 일일 재수집으로 원본·정정이 쌓인 재무 그룹 (G-21, N-25 Q2 — B-41 결정 A 와 같은 정책) ──────
# 백필 구간은 API 가 정정본만 줘서 '정정 값 + 정정일'인데, 일일 수집은 같은 그룹에 원본 뒤에 정정을
# 덧붙인다. 그룹의 **최신 판본(max rcept_no)** 값과 그 판의 공개일을 싣는다(오브젠 01472930 FY2025).
_G21_ORIG = ("20260319001177", date(2026, 3, 19))      # 원본 — 백필이 08-26 에 관측
_G21_CORR = ("20260928000253", date(2026, 9, 28))      # [기재정정] — 일일 수집이 09-28 에 덧붙였다
_G21_SEEN = (date(2026, 8, 26), date(2026, 9, 28))
_FY2025 = (date(2025, 12, 31), "11011")                  # 사업보고서 문서의 (period_to, doc_acode)
# 그 접수의 기간 문서가 없다 — 손 트리는 stg_doc_meta 행을 period_to·doc_acode NULL 로 깔고
# (stg_doc_index.zip_ok 는 TRUE) fin_std `doc` CTE 의 자격(기간 NULL 아님)에서 빠지게 만든다.
# 실물의 ZIP 014(문서 자체 없음)와 fin_std 쪽 결과가 같다.
_NO_DOC = (None, None)


def _g21_build(make_stage_tree, tmp_path: Path, fin: list[dict[str, object]],
               corrections: list[dict[str, object]] | None = None,
               docs: tuple[tuple[date | None, str | None], ...] = (_FY2025, _FY2025)
               ) -> tuple[build.BuildResult, dict[str, object]]:
    """`docs` = (원본, 정정) 각 접수의 문서 (period_to, doc_acode). (빌드 결과, 산출 1행)."""
    reports = [(rc, "01472930", "2025", "11011", dt, pt, ac)
               for (rc, dt), (pt, ac) in zip((_G21_ORIG, _G21_CORR), docs, strict=True)]
    r = _hand_build(make_stage_tree, tmp_path, [("01472930", "12")], reports, fin,
                    (_G21_CORR[0], "rcept_no", _G21_CORR[0]),
                    report_names={_G21_CORR[0]: "[기재정정]사업보고서 (2025.12)"},
                    corrections=corrections)
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    out = _rows(r.out_dir)                             # type: ignore[arg-type]
    assert len(out) == 1
    return r, out[0]


def _g21_row(make_stage_tree, tmp_path: Path, fin: list[dict[str, object]],
             corrections: list[dict[str, object]] | None = None,
             docs: tuple[tuple[date | None, str | None], ...] = (_FY2025, _FY2025)
             ) -> dict[str, object]:
    return _g21_build(make_stage_tree, tmp_path, fin, corrections, docs)[1]


def _g21_fin(sj: str, account_id: str, account_nm: str,
             amounts: tuple[float | None, float | None],
             ords: tuple[int, int] = (1, 1)) -> list[dict[str, object]]:
    return [_fin_row("01472930", "2025", "11011", rc, sj=sj, account_id=account_id,
                     account_nm=account_nm, amount=amt, ord_=o, observed=seen)
            for (rc, _dt), amt, o, seen in zip((_G21_ORIG, _G21_CORR), amounts, ords, _G21_SEEN,
                                               strict=True)]


def test_원본과_정정이_쌓이면_최신_판본_값과_정정일을_싣는다(make_stage_tree,
                                                          tmp_path: Path) -> None:
    row = _g21_row(make_stage_tree, tmp_path,
                   _g21_fin("IS", "ifrs-full_Revenue", "매출액", (100.0, 90.0)))
    assert row["rcept_no"] == _G21_CORR[0]
    assert _num(row["revenue"]) == Decimal("90")
    assert row["rcept_dt"] == _G21_CORR[1]
    assert row["available_date"] == _G21_CORR[1]       # 정정 첫 장 정보가 없다 → 정정일


def test_정정이_줄_순서를_바꿔도_값이_모호해지지_않는다(make_stage_tree, tmp_path: Path) -> None:
    """이오플로우 01274310 FY2024 — 정정이 `ifrs-full_Equity` 의 ord 를 24 → 26 으로 옮겼다.
    자연키에 ord 가 들어 있어 두 판의 줄이 다 살아남으면 `pick` 이 갈려 total_equity 가 NULL 이
    된다."""
    row = _g21_row(make_stage_tree, tmp_path,
                   _g21_fin("BS", "ifrs-full_Equity", "자본총계", (576.0, 457.0), ords=(24, 26)))
    assert row["rcept_no"] == _G21_CORR[0]
    assert row["total_equity"] is not None and _num(row["total_equity"]) == Decimal("457")


def test_재무_무관_정정이_쌓이면_값은_정정본이고_공개일은_원본이다(make_stage_tree,
                                                                tmp_path: Path) -> None:
    """G-21 과 원본 공시일 승계(e1.22.0 · C-11)가 같은 판을 본다 — 최신 판본이 재무 무관 정정이고
    첫 장 원본 제출일이 확인되면 공개일은 원본 접수일이다(백필 구간과 같은 정책)."""
    corrections = [{"rcept_no": _G21_CORR[0], "page_found": True, "filed_date": _G21_ORIG[1],
                    "filed_date_status": "parsed", "reason_raw": "기재정정",
                    "items": json.dumps([{"항목": _NONFIN}], ensure_ascii=False)}]
    row = _g21_row(make_stage_tree, tmp_path,
                   _g21_fin("IS", "ifrs-full_Revenue", "매출액", (100.0, 100.0)), corrections)
    assert row["rcept_no"] == _G21_CORR[0]
    assert row["rcept_dt"] == _G21_CORR[1]
    assert row["available_date"] == _G21_ORIG[1]


def _g21_correction(reason: str = "기재정정", filed: date = _G21_ORIG[1]
                    ) -> list[dict[str, object]]:
    """오브젠 정정의 첫 장 — 항목은 비재무(`_NONFIN`)이고, 원본 제출일이 원본 접수일과 같으면
    링크·날짜 확인(`date_check` exact)이 선다."""
    return [{"rcept_no": _G21_CORR[0], "page_found": True, "filed_date": filed,
             "filed_date_status": "parsed", "reason_raw": reason,
             "items": json.dumps([{"항목": _NONFIN}], ensure_ascii=False)}]


def test_값이_바뀐_정정은_재무_무관_낱말이어도_정정일을_지킨다(make_stage_tree,
                                                            tmp_path: Path) -> None:
    """디와이에이 00149804 2026 반기형 — 정정 첫 장 항목은 비재무인데 API 값이 전 계정 ×1000 이다.
    원본 판 줄이 원장에 있고 값이 다르므로 원본 공시일(08-14)을 잇지 않는다(look-ahead)."""
    row = _g21_row(make_stage_tree, tmp_path,
                   _g21_fin("IS", "ifrs-full_Revenue", "매출액", (100.0, 100000.0)),
                   _g21_correction())
    assert _num(row["revenue"]) == Decimal("100000")
    assert row["available_date"] == _G21_CORR[1]


def test_값이_같으면_재작성_사유여도_원본_공시일을_잇는다(make_stage_tree, tmp_path: Path) -> None:
    """삼부토건 FY2025형(재감사, 값 같음) — 그 값은 원본 접수일에 이미 공개돼 있었으므로 정정 사유
    낱말과 무관하게 원본 공시일이다(S1-b 원칙 안 결정)."""
    row = _g21_row(make_stage_tree, tmp_path,
                   _g21_fin("IS", "ifrs-full_Revenue", "매출액", (100.0, 100.0)),
                   _g21_correction(reason="연결재무제표 재작성 및 감사보고서 재발행"))
    assert row["rcept_dt"] == _G21_CORR[1]
    assert row["available_date"] == _G21_ORIG[1]


def test_원본이_NULL_이고_정정이_값이면_다르다(make_stage_tree, tmp_path: Path) -> None:
    """NULL 은 NULL 끼리만 같다 — 원본에서 빈 칸이던 계정에 정정이 값을 채웠으면 새 값이다."""
    row = _g21_row(make_stage_tree, tmp_path,
                   _g21_fin("IS", "ifrs-full_Revenue", "매출액", (None, 100.0)),
                   _g21_correction())
    assert _num(row["revenue"]) == Decimal("100")
    assert row["available_date"] == _G21_CORR[1]


def test_자본변동표_표기만_바뀐_정정은_원본_공시일을_잇는다(make_stage_tree, tmp_path: Path) -> None:
    """fin_std 는 BS·IS·CIS·CF 만 읽는다 — 자본변동표 구성요소 이름 표기만 바뀐 정정(일일 구간 3행)은
    fin_std 값이 같은 정정이다."""
    sce = [{**r, "account_detail": d}
           for r, d in zip(_g21_fin("SCE", "ifrs-full_Equity", "자본", (500.0, 500.0)),
                           ("자본 [구성요소]|이익잉여금 [구성요소]", "이익잉여금 [member]"),
                           strict=True)]
    row = _g21_row(make_stage_tree, tmp_path,
                   _g21_fin("IS", "ifrs-full_Revenue", "매출액", (100.0, 100.0)) + sce,
                   _g21_correction())
    assert row["available_date"] == _G21_ORIG[1]


def test_값이_같아도_원본_제출일이_어긋나면_정정일을_지킨다(make_stage_tree, tmp_path: Path) -> None:
    """링크 방어 — 정정 첫 장의 원본 제출일이 연결된 원본 접수일과 어긋나면(`date_check` mismatch)
    값이 같아도 잇지 않는다. 한 그룹에 다른 보고서가 묶일 수 있다(한화리츠 01669226)."""
    row = _g21_row(make_stage_tree, tmp_path,
                   _g21_fin("IS", "ifrs-full_Revenue", "매출액", (100.0, 100.0)),
                   _g21_correction(filed=date(2026, 2, 1)))
    assert row["available_date"] == _G21_CORR[1]


def _eg3_on(tmp_path: Path, r: build.BuildResult, replace: str) -> GateResult:
    """`fin_std` 산출을 `REPLACE (<replace>)` 로 바꾼 판에 `EG3_fin_std` 만 돌린다(입력은 빌드가
    고정한 판 그대로) — `.sql` 회귀를 심는 부정 픽스처."""
    if r.out_dir is None:
        raise AssertionError([(g.name, g.status.value, g.detail) for g in r.gates])
    root = tmp_path / "equity"
    m = stage_manifest.load(root / FIN_STD.name / "MANIFEST.json")
    rec = next(b for b in m.builds if b.build_id == m.current_build)
    pinned = {t: inputs.load_pinned(root, t, b) for t, b in rec.inputs.items()}
    con = duckdb.connect()
    try:
        inputs.create_views(con, pinned,
                            {t: list(FIN_STD.declared_columns(t)) for t in FIN_STD.inputs})
        glob = r.out_dir / "year=*" / "*.parquet"
        con.execute(f"CREATE VIEW planted AS SELECT * EXCLUDE (v) REPLACE ({replace}) "
                    f"FROM read_parquet('{glob}', hive_partitioning=true)")
        ctx = EquityGateContext(con=con, rule=FIN_STD, out_view="planted", reject_view=None,
                                pinned=pinned, n_out=1, n_reject=0, reject_by_reason={},
                                inputs=dict(rec.inputs), partition_hashes={}, baseline=_seed())
        return rules_s12.eg3_fin_std(ctx)
    finally:
        con.close()


@pytest.mark.parametrize("fin, filed", [
    # 값이 다르다 — 정정 줄 EXCEPT ALL 원본 줄이 남는다
    (_g21_fin("IS", "ifrs-full_Revenue", "매출액", (100.0, 100000.0)), _G21_ORIG[1]),
    # 값은 같은데 첫 장 원본 제출일이 어긋난다 — 링크 증언 없음
    (_g21_fin("IS", "ifrs-full_Revenue", "매출액", (100.0, 100.0)), date(2026, 2, 1)),
    # 두 판 모두 네 표 줄이 없다(자본변동표뿐) — 양쪽 EXCEPT ALL 은 비지만 대조할 원본 값이 없다
    (_g21_fin("SCE", "ifrs-full_Equity", "자본", (500.0, 500.0)), _G21_ORIG[1]),
], ids=["value_changed", "link_unwitnessed", "no_orig_lines"])
def test_부정_값_증거_없이_승계하면_EG3_가_잡는다(make_stage_tree, tmp_path: Path,
                                            fin: list[dict[str, object]], filed: date) -> None:
    """`.sql` 이 값 대조(또는 날짜 확인)를 빼고 원본 공시일을 이은 회귀를 심는다 — 정정일로 지은
    산출의 공개일을 원본 접수일로 바꾸면 `n_orig_filing_unwitnessed` 가 잡아 폐기한다."""
    r, row = _g21_build(make_stage_tree, tmp_path, fin, _g21_correction(filed=filed))
    assert row["available_date"] == _G21_CORR[1]
    g = _eg3_on(tmp_path, r, f"DATE '{_G21_ORIG[1].isoformat()}' AS available_date")
    assert g.status is GateStatus.FAIL
    assert g.metrics["n_orig_filing_unwitnessed"] == 1


def test_최신_판본에_문서가_없으면_같은_정정_사슬의_문서로_기간을_잇는다(make_stage_tree,
                                                                    tmp_path: Path) -> None:
    """G-21 후속(명세 검토) — 정정 ZIP 이 없어(014) 최신 판본에 기간 문서가 없고 정정 접수일이 기간
    말일에서 271일이라 추정 창(0~period_end_lag_max_days 200일) 밖이다. 사슬 보충이 없으면
    `period_unresolved` 로 그룹이 통째로 격리된다(원본 고정 때는 보이던 재무가 사라진다)."""
    r, row = _g21_build(make_stage_tree, tmp_path,
                        _g21_fin("IS", "ifrs-full_Revenue", "매출액", (100.0, 90.0)),
                        docs=(_FY2025, _NO_DOC))
    assert _gate(r, "EG3_fin_std").metrics["n_period_end_chain_doc"] == 1   # 보충 규모(기록형)
    assert row["rcept_no"] == _G21_CORR[0]
    assert _num(row["revenue"]) == Decimal("90")                 # 값은 정정본
    assert (row["period_end"], row["period_start"]) == (date(2025, 12, 31), date(2025, 1, 1))
    assert (row["period_end_basis"], row["report_code"]) == ("document", "11011")
    assert row["available_date"] == _G21_CORR[1]                # 첫 장 정보 없음 → 정정일


def test_정정_문서가_있으면_그_문서의_기간을_쓴다(make_stage_tree, tmp_path: Path) -> None:
    """사슬 보충은 최신 판본에 문서가 **없을 때만**이다 — 원본 문서가 달라도 정정 문서가 이긴다."""
    row = _g21_row(make_stage_tree, tmp_path,
                   _g21_fin("IS", "ifrs-full_Revenue", "매출액", (100.0, 90.0)),
                   docs=((date(2025, 6, 30), "11012"), _FY2025))
    assert (row["period_end"], row["report_code"]) == (date(2025, 12, 31), "11011")


def test_부정_자기_문서가_있는데_사슬_문서_기간을_실으면_EG3_가_잡는다(make_stage_tree,
                                                                  tmp_path: Path) -> None:
    """품질 검토 — 판(정정)에 자기 문서(2025-12-31)가 있는데 산출이 사슬 원본 문서(2025-11-30)의
    기간을 실은 회귀를 심는다. 증인을 '판 자신 ∪ 사슬 전체'로 받으면 원본 문서가 증언해 통과한다
    — 자기 문서가 있으면 자기 문서만 증인이어야 한다."""
    reports = [(rc, "01472930", "2025", "11011", dt, pt, "11011")
               for (rc, dt), pt in zip((_G21_ORIG, _G21_CORR),
                                       (date(2025, 11, 30), date(2025, 12, 31)), strict=True)]
    r = _hand_build(make_stage_tree, tmp_path, [("01472930", "12")], reports,
                    _g21_fin("IS", "ifrs-full_Revenue", "매출액", (100.0, 90.0)),
                    (_G21_CORR[0], "rcept_no", _G21_CORR[0]),
                    report_names={_G21_CORR[0]: "[기재정정]사업보고서 (2025.12)"})
    assert r.ok and r.out_dir is not None, [(g.name, g.status.value, g.detail) for g in r.gates]
    root = tmp_path / "equity"
    m = stage_manifest.load(root / FIN_STD.name / "MANIFEST.json")
    rec = next(b for b in m.builds if b.build_id == m.current_build)
    pinned = {t: inputs.load_pinned(root, t, b) for t, b in rec.inputs.items()}
    con = duckdb.connect()
    try:
        inputs.create_views(con, pinned,
                            {t: list(FIN_STD.declared_columns(t)) for t in FIN_STD.inputs})
        glob = r.out_dir / "year=*" / "*.parquet"
        con.execute("CREATE VIEW planted AS SELECT * EXCLUDE (v) REPLACE "
                    "(DATE '2025-11-30' AS period_end) "
                    f"FROM read_parquet('{glob}', hive_partitioning=true)")
        ctx = EquityGateContext(con=con, rule=FIN_STD, out_view="planted", reject_view=None,
                                pinned=pinned, n_out=1, n_reject=0, reject_by_reason={},
                                inputs=dict(rec.inputs), partition_hashes={}, baseline=_seed())
        g = rules_s12.eg3_fin_std(ctx)
    finally:
        con.close()
    assert g.status is GateStatus.FAIL
    assert (g.metrics["n_period_end_not_document"],
            g.metrics["n_report_code_month_mismatch"]) == (1, 1)


def test_부정_사슬이_아닌_다른_보고서의_문서는_빌리지_않는다(make_stage_tree,
                                                         tmp_path: Path) -> None:
    """한화리츠 01669226 — 반기 결산 리츠라 한 (bsns_year, 11012) 그룹에 서로 다른 반기보고서
    (2026.01 · 2026.07)가 묶인다. 최신 접수에 문서가 없어도 남의 기간(2026-01-31)을 빌리면 틀린
    기간이 되므로 종전대로 추정한다(결산월 12 → 2026-06-30, inferred). 앞 보고서는 보고서 기간이 달라
    따로 한 행으로 남는다 — 자기 문서 기간 · 자기 값(e1.36.0 · N-74. 옛 식은 최신 접수 하나만 남겼다)."""
    old, new = ("20260320000101", date(2026, 3, 20)), ("20260914000202", date(2026, 9, 14))
    reports = [(old[0], "01669226", "2026", "11012", old[1], date(2026, 1, 31), "11012"),
               (new[0], "01669226", "2026", "11012", new[1], None, None)]
    fin = [_fin_row("01669226", "2026", "11012", rc, sj="IS", account_id="ifrs-full_Revenue",
                    account_nm="매출액", amount=amt)
           for rc, amt in ((old[0], 10.0), (new[0], 20.0))]
    r = _hand_build(make_stage_tree, tmp_path, [("01669226", "12")], reports, fin,
                    (new[0], "rcept_no", new[0]),
                    report_names={old[0]: "반기보고서 (2026.01)", new[0]: "반기보고서 (2026.07)"},
                    fin_std_inferred_recent_ratio_max=None)
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    out = _rows(r.out_dir)                                       # type: ignore[arg-type]
    assert {x["rcept_no"]: (x["period_end"], x["period_end_basis"], _num(x["revenue"])) for x in out} == {
        new[0]: (date(2026, 6, 30), "inferred", Decimal("20")),
        old[0]: (date(2026, 1, 31), "document", Decimal("10"))}


def test_부정_접수지연_상한_밖은_격리된다(make_stage_tree, tmp_path: Path) -> None:
    corps = [("00000001", "12"), ("00000002", "12")]
    reports = [
        ("20210330000001", "00000001", "2020", "11011", date(2021, 3, 30),
         date(2020, 12, 31), "11011"),
        ("20260330000002", "00000002", "2020", "11011", date(2026, 3, 30),
         date(2020, 12, 31), "11011"),        # 1,915일 지연 → 상한 1,826 밖
    ]
    fin = [
        _fin_row("00000001", "2020", "11011", "20210330000001", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=100.0),
        _fin_row("00000002", "2020", "11011", "20260330000002", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=200.0),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20210330000001", "revenue_basis", "standard"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    assert (r.n_rows, r.n_reject) == (1, 1)
    assert r.out_dir is not None
    assert [(x["corp_code"], x["reject_reason"]) for x in _rejects(r.out_dir)] == [
        ("00000002", "rcept_lag_out_of_range")]


def test_부정_재수집_판본이_있어도_grain_과_합계가_흔들리지_않는다(make_stage_tree,
                                                                    tmp_path: Path) -> None:
    """`stg_fin`·`stg_disclosure` 는 append_only·key_unique=False 라 같은 자연키가 여러 번 실린다.

    ① `stg_disclosure` 중복을 안 접으면 `head` 조인이 grp 행을 늘려 grain 이 깨지고
    ② `stg_fin` 중복을 안 접으면 `sum` 집계(lease_liab)가 이중계상된다.
    """
    corps = [("00000001", "12")]
    reports = [("20210330000001", "00000001", "2020", "11011", date(2021, 3, 30),
                date(2020, 12, 31), "11011")]
    row = dict(_fin_row("00000001", "2020", "11011", "20210330000001", sj="BS",
                        account_id="ifrs-full_CurrentLeaseLiabilities", account_nm="리스부채",
                        amount=40.0))
    fin = [
        _fin_row("00000001", "2020", "11011", "20210330000001", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=100.0),
        row,
        {**row, "observed_date": date(2026, 9, 3)},     # 같은 자연키의 재수집 판본
        _fin_row("00000001", "2020", "11011", "20210330000001", sj="BS",
                 account_id="ifrs-full_NoncurrentLeaseLiabilities", account_nm="리스부채",
                 amount=60.0, ord_=2),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20210330000001", "lease_liab", "100.0"), duplicate_disclosure=True)
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    assert (r.n_rows, r.n_reject) == (1, 0)            # 접수 중복이 grain 을 늘리지 않는다
    rows = _rows(r.out_dir)                            # type: ignore[arg-type]
    # 유동 40 + 비유동 60 = 100. 판본을 안 접으면 140 이 된다(이중계상).
    assert _num(rows[0]["lease_liab"]) == Decimal("100")
    m = _gate(r, "EG3_fin_std").metrics
    assert m["n_stg_fin_dup_natural_key"] == 1
    assert m["n_disclosure_dup_rcept"] == 1
    eg1 = _gate(r, "EG1").metrics
    assert (eg1["lhs"], eg1["rhs"], eg1["delta"]) == (1, 1, 0)


def test_부정_pick_이_갈리면_값을_만들지_않는다(make_stage_tree, tmp_path: Path) -> None:
    """같은 우선순위에 서로 다른 값이 둘이면 모호(ambiguous) — 합치거나 고르지 않는다."""
    corps = [("00000001", "12")]
    reports = [("20210330000001", "00000001", "2020", "11011", date(2021, 3, 30),
                date(2020, 12, 31), "11011")]
    fin = [
        _fin_row("00000001", "2020", "11011", "20210330000001", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=100.0),
        _fin_row("00000001", "2020", "11011", "20210330000001", sj="IS",
                 account_id="ifrs_Revenue", account_nm="수익(매출액)", amount=999.0),
        _fin_row("00000001", "2020", "11011", "20210330000001", sj="BS",
                 account_id="ifrs-full_Assets", account_nm="자산총계", amount=500.0),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20210330000001", "revenue", None))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    row = rows["20210330000001"]
    assert row["revenue"] is None
    assert row["revenue_basis"] == "unmapped"
    assert _num(row["total_asset"]) == Decimal("500")


def test_금융업_매출_대체는_요구_태그가_있을_때만_발동한다(make_stage_tree,
                                                        tmp_path: Path) -> None:
    corps = [("00000001", "12")]
    reports = [("20210330000001", "00000001", "2020", "11011", date(2021, 3, 30),
                date(2020, 12, 31), "11011")]
    fin = [
        # Revenue 태그가 없고 이자수익이 있다 → banking_gross 합산
        _fin_row("00000001", "2020", "11011", "20210330000001", sj="IS",
                 account_id="ifrs-full_RevenueFromInterest", account_nm="이자수익",
                 amount=700.0),
        _fin_row("00000001", "2020", "11011", "20210330000001", sj="IS",
                 account_id="ifrs-full_FeeAndCommissionIncome", account_nm="수수료수익",
                 amount=300.0),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20210330000001", "revenue_basis", "banking_gross"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    assert _num(rows["20210330000001"]["revenue"]) == Decimal("1000")
    assert rows["20210330000001"]["revenue_basis"] == "banking_gross"


# 삼성카드(00126292) 서버 실측 — 2023·2024 는 `standard`, 2025 부터 `banking_gross` 다.
# 세 값을 그대로 써서 「가짜 −12%」가 어떤 숫자에서 나오는지 시험이 직접 보이게 한다.
SC_2023 = Decimal("4004222629932")
SC_2024 = Decimal("4383209688411")
SC_2025_INTEREST = Decimal("2842720000000")
SC_2025_FEE = Decimal("1000000000000")
SC_2025 = SC_2025_INTEREST + SC_2025_FEE          # banking_gross 합산 = 3,842,720,000,000


def test_기준이_바뀌면_직전_기준이_남아_가짜_성장률을_막는다(make_stage_tree,
                                                        tmp_path: Path) -> None:
    """한 법인 안에서 `revenue_basis` 가 바뀌면 매출 시계열이 끊긴다(BLOCKED_FACTORS §5-1).

    절단본 9법인은 전부 `standard` 라 전환 사례가 없어 손 트리로 짓는다. 법인 1 은 삼성카드
    실측을 그대로 옮긴 2023·2024 `standard` → 2025 `banking_gross` 이고, 법인 2 는 2021 이
    비어 직전 회계연도가 없는 경우다. equity 는 **버리지 않는다** — 두 라벨을 싣고 성장률을
    결측 처리할지는 팩터층이 정한다(WORKFLOW §0-2).
    """
    corps = [("00000001", "12"), ("00000002", "12")]
    reports = [
        ("20240330000001", "00000001", "2023", "11011", date(2024, 3, 30),
         date(2023, 12, 31), "11011"),
        ("20250330000001", "00000001", "2024", "11011", date(2025, 3, 30),
         date(2024, 12, 31), "11011"),
        ("20260330000001", "00000001", "2025", "11011", date(2026, 3, 30),
         date(2025, 12, 31), "11011"),
        ("20210330000002", "00000002", "2020", "11011", date(2021, 3, 30),
         date(2020, 12, 31), "11011"),
        ("20230330000002", "00000002", "2022", "11011", date(2023, 3, 30),
         date(2022, 12, 31), "11011"),
    ]
    fin = [
        _fin_row("00000001", "2023", "11011", "20240330000001", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=float(SC_2023)),
        _fin_row("00000001", "2024", "11011", "20250330000001", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=float(SC_2024)),
        # 2025 는 표준 태그가 사라지고 이자·수수료 수익만 남는다 → banking_gross 합산
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="IS",
                 account_id="ifrs-full_RevenueFromInterest", account_nm="이자수익",
                 amount=float(SC_2025_INTEREST)),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="IS",
                 account_id="ifrs-full_FeeAndCommissionIncome", account_nm="수수료수익",
                 amount=float(SC_2025_FEE)),
        _fin_row("00000002", "2020", "11011", "20210330000002", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=100.0),
        _fin_row("00000002", "2022", "11011", "20230330000002", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=120.0),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "revenue_basis_prev", "standard"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]

    # ① 첫 해는 직전이 없다
    assert rows["20240330000001"]["revenue_basis_prev"] is None
    # ② 기준이 같은 해 — 성장률을 쓸 수 있다
    assert rows["20250330000001"]["revenue_basis"] == "standard"
    assert rows["20250330000001"]["revenue_basis_prev"] == "standard"
    # ③ 기준이 바뀐 해 — 두 라벨이 갈리고, 갈린 사실이 행에 실려 나간다
    flip = rows["20260330000001"]
    assert flip["revenue_basis"] == "banking_gross"
    assert flip["revenue_basis_prev"] == "standard"
    assert _num(flip["revenue"]) == SC_2025
    # 그대로 나눴다면 나왔을 「가짜 −12%」 — 이 계산을 막는 재료가 위 두 라벨이다
    naive = SC_2025 / SC_2024 - 1
    assert Decimal("-0.13") < naive < Decimal("-0.12")
    # ④ 회계연도가 빈 해는 직전을 찾지 않는다(2021 이 없다)
    assert rows["20210330000002"]["revenue_basis_prev"] is None
    assert rows["20230330000002"]["revenue_basis_prev"] is None

    m = _gate(r, "EG3_fin_std").metrics
    assert m["n_revenue_basis_changed"] == 1
    assert m["n_corp_revenue_basis_changed"] == 1
    for k in ("n_revenue_basis_prev_outside_vocab", "n_revenue_basis_prev_unwitnessed",
              "n_revenue_basis_prev_missing"):
        assert m[k] == 0, k


# ── DEFECT-F01: period_end 추정 폴백 가시화 (감사 09-19) ──────────────────────


def _recent_reports(inferred_dt: date = date(2026, 3, 27)) -> tuple[list[tuple[str, str | None]],
                               list[tuple[str, str, str, str, date, date | None, str | None]],
                               list[dict[str, object]]]:
    """최근 구간의 그룹 둘 — 하나는 문서 정본, 하나는 문서가 없어 추정 폴백.

    추정 그룹의 접수일 기본값은 가장 최근 접수일(03-30)보다 앞이다 — 가장 최근 접수일의 추정 행은
    '본문 대기'로 임계 판정에서 빠진다."""
    inferred_rcept = f"{inferred_dt:%Y%m%d}000002"
    corps = [("00000001", "12"), ("00000002", "12")]
    reports = [
        ("20260330000001", "00000001", "2025", "11011", date(2026, 3, 30),
         date(2025, 12, 31), "11011"),
        # 문서 짝이 없다 — `corp.fiscal_month` 추정으로 폴백한다(period_end_basis='inferred')
        (inferred_rcept, "00000002", "2025", "11011", inferred_dt, None, None),
    ]
    fin = [
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=100.0),
        _fin_row("00000002", "2025", "11011", inferred_rcept, sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=200.0),
    ]
    return corps, reports, fin


def test_최근_구간_추정_폴백_비율이_기록된다(make_stage_tree, tmp_path: Path) -> None:
    """DEFECT-F01 — 문서층이 뒤처지면 신규 그룹이 `period_end` 정본을 잃고 `corp.fiscal_month`
    추정으로 폴백한다. 결산월이 어긋나거나 없는 법인은 후보가 0개가 되어 행째로 사라지는데
    (09-19 실측 8/31 이후 그룹 14 → 10) 기존 게이트는 전부 못 잡는다: EG7 격리 비율 1.28% <
    임계 3% · `n_by_period_end_basis` 는 임계 없음 · `n_period_end_not_document` 는 정의상 0.
    상수가 없으면 **기록만** 하고 판정하지 않는다(GATES §0-3).
    """
    corps, reports, fin = _recent_reports()
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "period_end_basis", "document"),
                    fin_std_inferred_recent_ratio_max=None)
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    m = _gate(r, "EG3_fin_std").metrics
    assert m["n_recent_rows"] == 2
    assert m["n_period_end_inferred_recent"] == 1
    assert m["ratio_period_end_inferred_recent"] == 0.5
    assert m["recent_from"] == "2026-02-28"          # max(available_date) − 30일
    assert m["fin_std_inferred_recent_ratio_max"] is None
    assert m["n_period_end_inferred_recent_over_max"] == 0


def test_추정_폴백이_임계를_넘으면_EG3_fin_std가_폐기한다(make_stage_tree,
                                                        tmp_path: Path) -> None:
    corps, reports, fin = _recent_reports()
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "period_end_basis", "document"),
                    fin_std_inferred_recent_ratio_max=0.2, inferred_recent_days=30)
    assert r.status is build.BuildStatus.GATE_FAILED
    g = _gate(r, "EG3_fin_std")
    assert g.status is GateStatus.FAIL
    assert g.metrics["n_period_end_inferred_recent_over_max"] == 1
    assert "n_period_end_inferred_recent_over_max" in g.detail


def test_추정_폴백이_임계_아래면_통과한다(make_stage_tree, tmp_path: Path) -> None:
    corps, reports, fin = _recent_reports()
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "period_end_basis", "document"),
                    fin_std_inferred_recent_ratio_max=0.6, inferred_recent_days=30)
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    assert _gate(r, "EG3_fin_std").metrics["n_period_end_inferred_recent_over_max"] == 0


def test_가장_최근_접수일의_추정_행은_본문_대기로_보고_임계_판정에서_뺀다(make_stage_tree,
                                                                    tmp_path: Path) -> None:
    """본문 파일은 접수 뒤 1~3시간 지나 열려 접수 당일 저녁에는 정상적으로 없다. 분기보고서가 몰린 11-13 저녁
    (247/1,098 = 22.5%)에 그날 접수분만으로 임계 20% 를 넘어 저녁 판이 통째로 전 거래일 공시로 나갔다.
    가장 최근 접수일의 추정 행은 '본문 대기'로 세어 기록만 하고 분자에서 뺀다 — 하루 지난 추정 행은 그대로 센다."""
    corps, reports, fin = _recent_reports(inferred_dt=date(2026, 3, 30))
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "period_end_basis", "document"),
                    fin_std_inferred_recent_ratio_max=0.2, inferred_recent_days=30)
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    m = _gate(r, "EG3_fin_std").metrics
    assert m["n_recent_rows"] == 2
    assert m["n_period_end_inferred_recent"] == 0
    assert m["n_period_end_inferred_pending"] == 1
    assert m["n_period_end_inferred_recent_over_max"] == 0


# ── DQ-8: 유형자산 취득을 자산별로 나눠 적는 회사 (2026-09-26 실측) ─────────────

# DART 현금흐름표는 유형자산 취득을 집계 한 줄(2,218사) 또는 자산별 줄(`dart_PurchaseOf*` 9종 +
# 비표준 이름)로 적고 **같은 회사가 둘 다 적는 경우는 0건**이다. FY2025 연간 2,631사 중 capex
# 결측 311사이고 그중 211사가 자산별 합으로 살아난다.
CAPEX_AGG_ID = "ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"
NONSTD_ID = "-표준계정코드 미사용-"          # stage 가 account_std=false 로 적는 자리


def _capex_corp() -> tuple[list[tuple[str, str | None]],
                           list[tuple[str, str, str, str, date, date | None, str | None]]]:
    """capex 시험용 1법인 1사업보고서(2025 연간)."""
    return ([("00000001", "12")],
            [("20260330000001", "00000001", "2025", "11011", date(2026, 3, 30),
              date(2025, 12, 31), "11011")])


def test_capex_자산별_줄만_있으면_합이_capex가_된다(make_stage_tree, tmp_path: Path) -> None:
    """집계 줄이 없는 회사 — 자산별 줄(표준 4 + 비표준 이름 1)을 더해 capex 를 만든다.

    `건설중인자산의 취득` 은 표준 태그(`dart_PurchaseOfConstructionInProgress`)의 계정명이자
    비표준 이름 목록에도 있는 이름이라, 같은 tier 안에서 이름 쪽에 한 번 더 걸리면 50 이 두 번
    더해진다. kind `nm_nonstd` 가 표준계정코드 미사용 행만 보게 해서 그것을 막는다.
    """
    corps, reports = _capex_corp()
    fin = [
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id="dart_PurchaseOfLand", account_nm="토지의 취득",
                 amount=100.0, ord_=1),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id="dart_PurchaseOfMachinery", account_nm="기계장치의 취득",
                 amount=200.0, ord_=2),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id="dart_PurchaseOfConstructionInProgress",
                 account_nm="건설중인자산의 취득", amount=50.0, ord_=3),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id="dart_PurchaseOfVehicles", account_nm="차량운반구의 취득",
                 amount=0.0, ord_=4),
        # 표준계정코드 미사용 행 — 이름으로만 잡힌다
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id=NONSTD_ID, account_nm="공구와기구의 취득", amount=30.0,
                 ord_=5, account_std=False),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "capex_basis", "ppe_parts"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    row = rows["20260330000001"]
    assert _num(row["capex_ytd"]) == Decimal("380")
    assert row["capex_basis"] == "ppe_parts"
    m = _gate(r, "EG3_fin_std").metrics
    assert m["n_capex_basis_outside_vocab"] == 0
    assert m["n_by_capex_basis"] == {"ppe_parts": 1}


def test_capex_집계_줄이_있으면_자산별_줄을_더하지_않는다(make_stage_tree,
                                                        tmp_path: Path) -> None:
    """집계 줄(a tier)이 하나라도 있으면 `min(tier)` 이 거기서 끝난다 — 이중계상 불가."""
    corps, reports = _capex_corp()
    fin = [
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id=CAPEX_AGG_ID, account_nm="유형자산의 취득",
                 amount=1000.0, ord_=1),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id="dart_PurchaseOfLand", account_nm="토지의 취득",
                 amount=400.0, ord_=2),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id="dart_PurchaseOfMachinery", account_nm="기계장치의 취득",
                 amount=600.0, ord_=3),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "capex_basis", "standard"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    row = rows["20260330000001"]
    assert _num(row["capex_ytd"]) == Decimal("1000")
    assert row["capex_basis"] == "standard"


def test_capex_사용권자산은_유형자산_취득이_아니다(make_stage_tree, tmp_path: Path) -> None:
    """리스(사용권자산)·무형자산은 집계 줄의 정의(PPE) 밖이라 합에 넣지 않는다.

    0 규칙(F-A3)은 여기서 서지 않는다 — 이 픽스처엔 영업·투자 소계가 없어 「현금흐름표가 있다」
    는 판정 자체가 안 선다. 소계가 있으면 같은 구성이 0 · `none_in_cf` 가 된다
    (test_capex_현금흐름표에_유형자산_취득_줄이_없으면_0이다).
    """
    corps, reports = _capex_corp()
    fin = [
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id="dart_AdditionsToRightofuseAssets",
                 account_nm="사용권자산의 취득", amount=700.0, ord_=1),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "capex_basis", "no_cf_statement"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    row = rows["20260330000001"]
    assert row["capex_ytd"] is None
    assert row["capex_basis"] == "no_cf_statement"


def test_capex_기준_어휘가_닫혀_있다(built: build.BuildResult,
                                    rows: dict[str, dict[str, object]]) -> None:
    """`capex_basis` 는 `revenue_basis` 와 같은 자리·같은 규약의 라벨이다(어휘 폐쇄)."""
    assert rules_s12.CAPEX_BASIS_VOCAB == ("standard", "ppe_parts", "ppe_incl_invprop",
                                          "none_in_cf", "no_cf_statement", "unmapped")
    assert rules_s12.CAPEX_BASIS_NULL_REASONS == ("no_cf_statement", "unmapped")
    m = _gate(built, "EG3_fin_std").metrics
    assert m["n_capex_basis_outside_vocab"] == 0
    assert set(m["n_by_capex_basis"]) <= set(rules_s12.CAPEX_BASIS_VOCAB)
    # 절단본 9법인은 집계 줄을 쓴다
    assert rows[SEC]["capex_basis"] == "standard"
    fields = {f.field_id: f for f in rules_s12.FIELDS_FIN}
    f = fields["financial.capex_basis"]
    assert f.columns == ("capex_basis",)
    assert f.value_type == "category" and f.unit == "" and f.scope == "internal"
    assert "capex_basis" in FIN_STD.columns


# ── F-A1·F-A2·F-A3: 합산 줄 · 이름 공백 정규화 · 취득 줄 부재 (2026-09-26 실측) ──

# F-A1 7사는 유형자산과 투자부동산을 **한 줄로** 적는다(정규화 이름 `유형자산및투자부동산의취득`·
# `투자부동산및유형자산의취득`, 유니버스 024110·030200 KT·000370·046890). 정의가 집계 줄(PPE)과
# 달라 basis 를 따로 둔다. F-A2 계정명 공백은 회사마다 임의라(CF 90,456행에 공백) 양쪽을 공백
# 제거 판으로 맞춘다. F-A3 현금흐름표는 있는데 유형자산 취득 줄이 아예 없는 92사 + 집계 줄이
# 값 공란인 9사는 "안 샀다" 는 뜻이므로 0 이다.

def test_capex_유형자산과_투자부동산을_한_줄로_적으면_기준이_다르다(make_stage_tree,
                                                                  tmp_path: Path) -> None:
    """합산 줄(F-A1) — 값은 채우고 `ppe_incl_invprop` 로 정의 차이를 표시한다.

    이름에 공백이 섞여 있어도 잡힌다(F-A2) — `유형자산 및 투자부동산의 취득`.
    """
    corps, reports = _capex_corp()
    fin = [
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id="ifrs-full_CashFlowsFromUsedInOperatingActivities",
                 account_nm="영업활동현금흐름", amount=9000.0, ord_=1),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id=NONSTD_ID, account_nm="유형자산 및 투자부동산의 취득",
                 amount=500.0, ord_=2, account_std=False),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "capex_basis", "ppe_incl_invprop"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    row = rows["20260330000001"]
    assert _num(row["capex_ytd"]) == Decimal("500")
    assert row["capex_basis"] == "ppe_incl_invprop"
    m = _gate(r, "EG3_fin_std").metrics
    assert m["n_capex_basis_outside_vocab"] == 0
    assert m["n_by_capex_basis"] == {"ppe_incl_invprop": 1}


def test_capex_자산별_줄이_합산_줄보다_앞선다(make_stage_tree, tmp_path: Path) -> None:
    """tier d(자산별) < tier e(합산) — 투자부동산이 섞인 줄은 PPE 만 있는 합에 진다."""
    corps, reports = _capex_corp()
    fin = [
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id="dart_PurchaseOfLand", account_nm="토지의 취득",
                 amount=100.0, ord_=1),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id="dart_PurchaseOfMachinery", account_nm="기계장치의 취득",
                 amount=200.0, ord_=2),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id=NONSTD_ID, account_nm="투자부동산 및 유형자산의 취득",
                 amount=500.0, ord_=3, account_std=False),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "capex_basis", "ppe_parts"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    row = rows["20260330000001"]
    assert _num(row["capex_ytd"]) == Decimal("300")
    assert row["capex_basis"] == "ppe_parts"


def test_영업활동_현금흐름_이름은_공백을_무시한다(make_stage_tree, tmp_path: Path) -> None:
    """F-A2 — `영업활동으로 인한 순현금흐름`(146320 실측)이 공백 때문에 결측이었다."""
    corps, reports = _capex_corp()
    fin = [
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=1000.0, ord_=1),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id=NONSTD_ID, account_nm="영업활동으로 인한 순현금흐름",
                 amount=900.0, ord_=2, account_std=False),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "period_end_basis", "document"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    assert _num(rows["20260330000001"]["cf_operating_ytd"]) == Decimal("900")


def test_영업활동으로부터_창출된_현금흐름은_영업현금흐름이_아니다(make_stage_tree,
                                                              tmp_path: Path) -> None:
    """이자·법인세 **차감 전** 소계다 — 공백을 떼도 이 이름은 목록에 없다(F-A2 경계)."""
    corps, reports = _capex_corp()
    fin = [
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=1000.0, ord_=1),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id=NONSTD_ID, account_nm="영업활동으로부터 창출된 현금흐름",
                 amount=700.0, ord_=2, account_std=False),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "capex_basis", "no_cf_statement"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    row = rows["20260330000001"]
    assert row["cf_operating_ytd"] is None
    # 현금흐름표 소계가 하나도 안 잡혔으므로 「표가 있다」 판정이 서지 않는다 → 0 규칙 밖
    assert row["capex_ytd"] is None
    assert row["capex_basis"] == "no_cf_statement"


def test_capex_현금흐름표에_유형자산_취득_줄이_없으면_0이다(make_stage_tree,
                                                          tmp_path: Path) -> None:
    """F-A3 — 리스·무형만 사고 유형자산은 안 산 회사(92사). 결측이 아니라 0 이다."""
    corps, reports = _capex_corp()
    fin = [
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id="ifrs-full_CashFlowsFromUsedInOperatingActivities",
                 account_nm="영업활동현금흐름", amount=900.0, ord_=1),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id="dart_AdditionsToRightofuseAssets",
                 account_nm="사용권자산의 취득", amount=300.0, ord_=2),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id=NONSTD_ID, account_nm="무형자산의 취득", amount=200.0,
                 ord_=3, account_std=False),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "capex_basis", "none_in_cf"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    row = rows["20260330000001"]
    assert _num(row["capex_ytd"]) == Decimal("0")
    assert row["capex_basis"] == "none_in_cf"
    m = _gate(r, "EG3_fin_std").metrics
    assert m["n_capex_basis_outside_vocab"] == 0
    assert m["n_by_capex_basis"] == {"none_in_cf": 1}


def test_capex_집계_줄이_값_공란이어도_0이다(make_stage_tree, tmp_path: Path) -> None:
    """F-A3 — 줄은 있는데 금액이 비었다(9사). 값 없는 줄은 「샀다」 는 증거가 아니다."""
    corps, reports = _capex_corp()
    fin = [
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id="ifrs-full_CashFlowsFromUsedInOperatingActivities",
                 account_nm="영업활동현금흐름", amount=900.0, ord_=1),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id=CAPEX_AGG_ID, account_nm="유형자산의 취득",
                 amount=None, ord_=2),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "capex_basis", "none_in_cf"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    row = rows["20260330000001"]
    assert _num(row["capex_ytd"]) == Decimal("0")
    assert row["capex_basis"] == "none_in_cf"


def test_capex_현금흐름표가_없으면_결측이다(make_stage_tree, tmp_path: Path) -> None:
    """0 규칙은 **현금흐름표가 있는** 그룹에만 선다 — 표가 없으면 안 샀다는 증거도 없다."""
    corps, reports = _capex_corp()
    fin = [
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=1000.0, ord_=1),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "capex_basis", "no_cf_statement"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    row = rows["20260330000001"]
    assert row["capex_ytd"] is None
    assert row["capex_basis"] == "no_cf_statement"


# ── F-A4: 부호 혼재 · 평이한 이름 전부 · 공백 정규화가 만든 pick 모호 (서버 재빌드 실측) ──

# m_20260926T130415 재빌드에서 나온 세 가지다.
# ① 같은 회사 한 표 안에서 표준 태그 줄은 +, 비표준 줄은 − 로 적힌다(00402989 FY2016: 건물 +34.79억
#    · 기계장치 +20.42 …)은 양수인데 비표준 줄(공구와 기구 −12.59 · 시설물 −9.11)은 음수다.
#    그래서 자산별 합은 **크기의 합**이다.
# ② 표준계정코드를 하나도 안 단 회사는 모든 자산 종류를 평이한 이름으로 적는다(00159971 FY2015:
#    기계장치의취득 −123.97 · 건설중자산의취득 −121.41 · 구축물의취득 −26.26 …).
# ③ 공백을 떼자 `영업활동으로인한 현금흐름` 과 `영업활동순현금흐름` 이 함께 걸려 pick 이 갈렸다
#    (00364795 FY2018 · 00926522 2019 2행이 값에서 NULL 로 퇴행). 공백 없는 원문이 이긴다.

def test_capex_자산별_줄은_부호가_섞여도_크기의_합이다(make_stage_tree, tmp_path: Path) -> None:
    """표준 태그 줄 +100 · 비표준 줄 −30 → 130. 부호가 아니라 **취득 규모**를 더한다."""
    corps, reports = _capex_corp()
    fin = [
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id="dart_PurchaseOfLand", account_nm="토지의 취득",
                 amount=100.0, ord_=1),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id=NONSTD_ID, account_nm="공구와 기구의 취득", amount=-30.0,
                 ord_=2, account_std=False),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "capex_basis", "ppe_parts"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    row = rows["20260330000001"]
    assert _num(row["capex_ytd"]) == Decimal("130")
    assert row["capex_basis"] == "ppe_parts"


def test_capex_표준태그_없는_회사의_평이한_이름도_전부_센다(make_stage_tree,
                                                          tmp_path: Path) -> None:
    """`기계장치의취득`·`토지의취득`·`건물의취득` — 자산 종류 × 접미어를 펼친 목록이 잡는다."""
    corps, reports = _capex_corp()
    fin = [
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=1000.0, ord_=1),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id=NONSTD_ID, account_nm="기계장치의취득", amount=-123.0,
                 ord_=2, account_std=False),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id=NONSTD_ID, account_nm="토지의취득", amount=-24.0,
                 ord_=3, account_std=False),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id=NONSTD_ID, account_nm="건물의취득", amount=-13.0,
                 ord_=4, account_std=False),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "capex_basis", "ppe_parts"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    row = rows["20260330000001"]
    assert _num(row["capex_ytd"]) == Decimal("160")
    assert row["capex_basis"] == "ppe_parts"


def test_pick_은_공백_없는_원문을_먼저_고른다(make_stage_tree, tmp_path: Path) -> None:
    """공백 정규화 전에 쓰이던 값을 그대로 지킨다 — 공백 변형은 동점자일 때만 본다(F-A4)."""
    corps, reports = _capex_corp()
    fin = [
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="IS",
                 account_id="ifrs-full_Revenue", account_nm="매출액", amount=1000.0, ord_=1),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id=NONSTD_ID, account_nm="영업활동으로인한현금흐름", amount=83.0,
                 ord_=2, account_std=False),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id=NONSTD_ID, account_nm="영업활동으로 인한 현금흐름", amount=-1230.0,
                 ord_=3, account_std=False),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "period_end_basis", "document"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    assert _num(rows["20260330000001"]["cf_operating_ytd"]) == Decimal("83")


# ── T-H 1단계: NULL 사유 어휘 · 예상 대상 기준 그룹별 커버리지 (2026-09-28) ────

# DQ-6(금융 템플릿 순이익 전건 NULL)·DQ-8(capex 311사 NULL)이 전 게이트를 통과한 이유는 분모가
# 「만들어진 행」이었기 때문이다. 여기서 보는 것은 둘이다: ① `unavailable` 한 라벨이 「표가 없다」
# 와 「표는 있는데 못 잡았다」 를 구별하는가 ② 그룹별 유효 비율이 기록되고 직전 판보다 무너지면
# 폐기되는가.

def test_capex_현금흐름표가_있는데_못_잡으면_unmapped_이다(make_stage_tree,
                                                          tmp_path: Path) -> None:
    """0 규칙의 분모 밖 — 값 있는 유형자산 취득 줄이 있는데 대응표가 못 잡은 그룹.

    `유형자산취득에 따른 현금유출` 은 목록에 없는 이름이지만 '유형자산'·'취득' 을 함께 갖고
    금액이 있어 `capex_zero` 가 그룹을 제외한다(안 산 것이 아니다). 그래서 값은 NULL 이고
    사유는 `no_cf_statement` 가 아니라 `unmapped` 다 — 고칠 대상이 대응표라는 뜻이다.
    """
    corps, reports = _capex_corp()
    fin = [
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id="ifrs-full_CashFlowsFromUsedInOperatingActivities",
                 account_nm="영업활동현금흐름", amount=900.0, ord_=1),
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="CF",
                 account_id=NONSTD_ID, account_nm="유형자산취득에 따른 현금유출",
                 amount=300.0, ord_=2, account_std=False),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "capex_basis", "unmapped"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    row = rows["20260330000001"]
    assert row["capex_ytd"] is None
    assert row["capex_basis"] == "unmapped"
    m = _gate(r, "EG3_fin_std").metrics
    assert m["n_capex_basis_outside_vocab"] == 0
    assert m["n_by_capex_basis"] == {"unmapped": 1}


def test_손익계산서가_없으면_매출_사유는_no_is_statement_이다(make_stage_tree,
                                                            tmp_path: Path) -> None:
    """재무상태표만 실린 그룹 — 매출 규칙이 못 잡은 것이 아니라 **볼 표가 없었다**."""
    corps, reports = _capex_corp()
    fin = [
        _fin_row("00000001", "2025", "11011", "20260330000001", sj="BS",
                 account_id="ifrs-full_Assets", account_nm="자산총계", amount=500.0, ord_=1),
    ]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20260330000001", "revenue_basis", "no_is_statement"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    row = rows["20260330000001"]
    assert row["revenue"] is None
    assert row["revenue_basis"] == "no_is_statement"
    assert row["capex_basis"] == "no_cf_statement"
    m = _gate(r, "EG3_fin_std").metrics
    assert m["n_revenue_basis_outside_vocab"] == 0
    assert m["n_revenue_basis_conflict"] == 0


def test_템플릿_요구_태그는_fin_map_과_sql_에서_유도된다() -> None:
    """템플릿 축(`banking`·`insurance`)의 태그는 `.sql` `req` CTE 와 같은 것이어야 한다."""
    sql = rules_s12.SQL_PATH.read_text(encoding="utf-8")
    assert rules_s12.TEMPLATE_TAGS == (("banking", "RevenueFromInterest"),
                                       ("insurance", "InvestmentIncome"))
    assert rules_s12.TEMPLATE_VOCAB == ("banking", "insurance", "standard")
    for _name, tag in rules_s12.TEMPLATE_TAGS:
        assert f"concept = '{tag}'" in sql, tag
    # 게이트가 stg_fin 에서 되풀이 계산할 때 쓰는 태그 접두어 정규화도 `.sql` 과 같은 판이다
    assert rules_s12.CONCEPT_PREFIX_PATTERN == "^(ifrs-full_|ifrs_|dart_)"
    assert f"'{rules_s12.CONCEPT_PREFIX_PATTERN}'" in sql


def test_커버리지가_예상_대상_기준으로_그룹별로_기록된다(built: build.BuildResult) -> None:
    """분모는 **그룹의 예상 대상**(채택 + 격리)이다 — 「만들어진 행」이 아니다."""
    g = _gate(built, "EG8_fin_std")
    assert g.status is GateStatus.PASS
    m = g.metrics
    total = m["coverage_total"]
    assert (total["n_expected"], total["n_adopted"]) == (N_SRC, N_OUT)
    assert set(total["metrics"]) == set(rules_s12.COVERAGE_METRICS)
    cov = m["coverage_by_group"]
    assert isinstance(cov, dict) and cov
    for key, entry in cov.items():
        fs_div, template, report_code = key.split("|")
        assert fs_div in rules_s12.FS_DIV_VOCAB
        assert template in rules_s12.TEMPLATE_VOCAB
        assert report_code in rules_s12.REPORT_CODE_VOCAB
        assert entry["n_expected"] >= m["coverage_min_expected"]
        assert set(entry["metrics"]) == set(rules_s12.COVERAGE_METRICS)
        for metric, cell in entry["metrics"].items():
            assert 0 <= cell["n_valid"] <= entry["n_adopted"], (key, metric)
            assert cell["ratio"] == round(cell["n_valid"] / entry["n_expected"], 6)
    # 절단본 실측 그룹 12 — CFS·OFS × 보고서 종류 넷 8 개에 **은행 템플릿 1법인**(이자수익
    # 태그, CFS 4 종류 × 3행)이 더해진다. 그중 예상 대상 20 이상은 CFS·제조업 넷뿐이고
    # 나머지 8(OFS 28행 · banking 12행)은 표본이 작아 기록하지 않는다.
    assert (m["n_groups"], m["n_groups_recorded"]) == (12, 4)
    assert {k: v["n_expected"] for k, v in cov.items()} == {
        "CFS|standard|11011": 48, "CFS|standard|11012": 47,
        "CFS|standard|11013": 49, "CFS|standard|11014": 42}
    # 격리 6(non_krw)은 전부 예상 대상 분모에 들어 있다 — 값이 나와야 했던 대상이 사라진 것도
    # 커버리지 손실이기 때문이다
    assert sum(v["n_expected"] - v["n_adopted"] for v in cov.values()) == N_REJECT
    # 직전 판이 없으므로 기록만 한다
    assert m["coverage_compared"] is False
    assert m["coverage_fail"] == [] and m["coverage_warn"] == []


def _banking_tree(n: int) -> tuple[list[tuple[str, str | None]],
                                   list[tuple[str, str, str, str, date, date | None,
                                              str | None]],
                                   list[dict[str, object]]]:
    """은행 템플릿(이자수익 태그) 법인 n 개 — 순이익 계정은 **하나도 없다**(DQ-6 재현)."""
    corps = [(f"{i + 1:08d}", "12") for i in range(n)]
    reports = [(f"202603300{i + 1:05d}", c, "2025", "11011", date(2026, 3, 30),
                date(2025, 12, 31), "11011") for i, (c, _) in enumerate(corps)]
    fin = [_fin_row(c, "2025", "11011", f"202603300{i + 1:05d}", sj="IS",
                    account_id="ifrs-full_RevenueFromInterest", account_nm="이자수익",
                    amount=700.0 + i)
           for i, (c, _) in enumerate(corps)]
    return corps, reports, fin


_BANKING_GROUP = "CFS|banking|11011"
_BANKING_N = 21                      # 기록·판정 하한 20 을 넘기는 최소 크기


def _previous_coverage(equity_root: Path, coverage: dict[str, object]) -> None:
    """직전 커밋 빌드를 손으로 심는다 — 게이트가 판 사이를 견주는 유일한 통로다."""
    root = equity_root / FIN_STD.name
    root.mkdir(parents=True, exist_ok=True)
    stage_manifest.commit(root, stage_manifest.BuildRecord(
        build_id="b_hand_fin_prev", snapshot_id="", rules_version="e0.0.0-prev",
        built_at_utc="2026-09-27T00:00:00+00:00", n_rows=_BANKING_N, content_hash="0:prev",
        partitions=[], gates=[{"name": "EG8_fin_std", "status": "pass", "detail": "",
                               "metrics": {"coverage_by_group": coverage}}]))


def test_직전_판보다_순이익_커버리지가_무너지면_폐기한다(make_stage_tree,
                                                      tmp_path: Path) -> None:
    """DQ-6 재현 — 은행 템플릿의 순이익이 전건 NULL 이 되는 판은 통과하면 안 된다.

    직전 판에서 0.9 이던 그룹이 0.0 이 되면 낙폭 0.9 ≥ 0.5 이고 0 이기도 하다. 경보에는
    영향 건수와 대표 사례 3건이 같이 실린다(플랜 §11 공통 원칙).
    """
    corps, reports, fin = _banking_tree(_BANKING_N)
    _previous_coverage(tmp_path / "equity", {
        _BANKING_GROUP: {"n_expected": _BANKING_N, "n_adopted": _BANKING_N,
                         "metrics": {"net_income": {"n_valid": 19, "ratio": 0.9},
                                     "revenue": {"n_valid": _BANKING_N, "ratio": 1.0}}}})
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    (reports[0][0], "revenue_basis", "banking_gross"))
    assert r.status is build.BuildStatus.GATE_FAILED
    g = _gate(r, "EG8_fin_std")
    assert g.status is GateStatus.FAIL
    assert g.metrics["coverage_compared"] is True
    assert g.metrics["previous_build"] == "b_hand_fin_prev"
    fails = g.metrics["coverage_fail"]
    assert [(e["group"], e["metric"]) for e in fails] == [(_BANKING_GROUP, "net_income")]
    e = fails[0]
    assert (e["ratio_before"], e["ratio_after"]) == (0.9, 0.0)
    assert (e["n_expected"], e["n_valid"]) == (_BANKING_N, 0)
    assert e["n_affected_est"] == 19
    assert len(e["examples"]) == 3
    for key in e["examples"]:
        assert key.endswith("|2025-12-31|11011|CFS")
    # 매출은 그대로라 경보도 안 난다
    assert g.metrics["coverage_warn"] == []
    # 뒤 게이트는 돌지 않는다(첫 FAIL 이후 skip 규약)
    assert {x.name: x.status.value for x in r.gates if x.name in ("EG6_fin_std", "EG4")} == {
        "EG6_fin_std": "skip", "EG4": "skip"}


def test_직전_판이_없으면_같은_판이_기록만_하고_통과한다(make_stage_tree,
                                                      tmp_path: Path) -> None:
    """같은 데이터라도 견줄 판이 없으면 판정하지 않는다 — 첫 빌드를 폐기하면 못 짓는다."""
    corps, reports, fin = _banking_tree(_BANKING_N)
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    (reports[0][0], "revenue_basis", "banking_gross"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    g = _gate(r, "EG8_fin_std")
    assert g.status is GateStatus.PASS
    assert g.metrics["coverage_compared"] is False
    assert g.metrics["coverage_fail"] == []
    entry = g.metrics["coverage_by_group"][_BANKING_GROUP]
    assert entry["n_expected"] == _BANKING_N
    assert entry["metrics"]["net_income"] == {"n_valid": 0, "ratio": 0.0}
    assert entry["metrics"]["revenue"] == {"n_valid": _BANKING_N, "ratio": 1.0}


def _march_fy(rcept_dt: dict[str, date] | None = None,
              ) -> tuple[list[tuple[str, str | None]],
                         list[tuple[str, str, str, str, date, date | None, str | None]],
                         list[dict[str, object]], dict[str, date]]:
    """3월 결산 법인 — 2020-04 ~ 2021-03 회계연도와 다음 회계연도의 1~3분기.

    DART `bsns_year` 는 기간 말일의 연도라, 2021-03 사업보고서와 2021-06·09·12 분기 보고서가 둘 다
    2021 이다(실원장 비12월 결산 전부 같은 규칙). 같은 회계연도의 분기는 2020-06·09·12 다.
    """
    corp = "00000009"
    # (rcept, 연도, API 보고서, 접수일, 기간 말일, 문서 종류, 기간 시작, 영업이익, 영업이익 누계,
    #  영업현금 누계). 영업이익 누계는 분기 보고서의 원천 누계 칸(`thstrm_add_amount`) — 사업보고서는 비어 있다.
    spec = [
        ("20200814000901", "2020", "11013", date(2020, 8, 14), date(2020, 6, 30), "11013",
         date(2020, 4, 1), 10.0, 10.0, 5.0),
        ("20201113000901", "2020", "11012", date(2020, 11, 13), date(2020, 9, 30), "11012",
         date(2020, 4, 1), 11.0, 21.0, 11.0),
        ("20210215000901", "2020", "11014", date(2021, 2, 15), date(2020, 12, 31), "11013",
         date(2020, 4, 1), 12.0, 33.0, 18.0),
        ("20210621000901", "2021", "11011", date(2021, 6, 21), date(2021, 3, 31), "11011",
         date(2020, 4, 1), 46.0, None, 30.0),
        ("20210813000901", "2021", "11013", date(2021, 8, 13), date(2021, 6, 30), "11013",
         date(2021, 4, 1), 20.0, 20.0, 7.0),
        ("20211115000901", "2021", "11012", date(2021, 11, 15), date(2021, 9, 30), "11012",
         date(2021, 4, 1), 21.0, 41.0, 15.0),
        ("20220214000901", "2021", "11014", date(2022, 2, 14), date(2021, 12, 31), "11013",
         date(2021, 4, 1), 22.0, 63.0, 24.0),
    ]
    reports = [(r, corp, y, rc, (rcept_dt or {}).get(r, dt), pt, ac)
               for r, y, rc, dt, pt, ac, _f, _o, _y, _c in spec]
    fin = [row for r, y, rc, _dt, _pt, _ac, _f, op, op_ytd, cf in spec for row in (
        _fin_row(corp, y, rc, r, sj="IS", account_id="ifrs-full_OperatingIncomeLoss",
                 account_nm="영업이익", amount=op, add_amount=op_ytd),
        _fin_row(corp, y, rc, r, sj="CF",
                 account_id="ifrs-full_CashFlowsFromUsedInOperatingActivities",
                 account_nm="영업활동현금흐름", amount=cf, ord_=2))]
    return [(corp, "03")], reports, fin, {r: f for r, *_x, f, _o, _y, _c in spec}


def test_비12월_결산은_같은_회계연도_분기로_4분기와_현금흐름_분기값을_만든다(make_stage_tree,
                                                                          tmp_path: Path) -> None:
    """#236 — 예전 파생은 `bsns_year` 로 묶여 2021-03 사업보고서에서 **다음** 회계연도 분기를 뺐다.

    4분기 영업이익은 46 − (10 + 11 + 12) = 13 이어야 하고(예전 46 − (20 + 21 + 22) = −17), 공개일은
    같은 회계연도 보고서의 접수일 max = 2021-06-21 이다(예전 2022-02-14 = 미래 보고서). 사업보고서의
    현금흐름 분기값은 30 − 18(2020-12 누계) = 12 다(예전 30 − 24).
    """
    corps, reports, fin, starts = _march_fy()
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20210621000901", "period_end_basis", "document"), period_from=starts)
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}   # type: ignore[arg-type]
    assert [rows[k]["report_code"] for k in sorted(rows)] == [
        "11013", "11012", "11014", "11011", "11013", "11012", "11014"]
    annual = rows["20210621000901"]
    assert _num(annual["op_profit_q4_derived"]) == Decimal(13)
    assert annual["q4_derived_n_rows"] == 4
    assert annual["q4_derived_available_date"] == date(2021, 6, 21)
    assert _num(annual["cf_operating_q"]) == Decimal(12)
    assert annual["cf_q_n_rows"] == 2
    assert annual["cf_q_available_date"] == date(2021, 6, 21)
    # 분기 행의 현금흐름 분기값은 같은 회계연도 직전 분기 누계를 뺀다
    assert _num(rows["20210813000901"]["cf_operating_q"]) == Decimal(7)
    assert _num(rows["20211115000901"]["cf_operating_q"]) == Decimal(8)
    assert _num(rows["20220214000901"]["cf_operating_q"]) == Decimal(9)


def test_파생_공개일은_구성_분기가_늦게_접수되면_그_접수일이다(make_stage_tree,
                                                             tmp_path: Path) -> None:
    """#248 리뷰 P2-1 — 3분기(2020-12) 보고서가 사업보고서(2021-06-21)보다 늦은 2021-07-01 에 접수됐다.

    4분기 파생·사업보고서 현금흐름 분기값은 그 3분기 값을 빼므로 2021-07-01 전에는 알 수 없다.
    파생 공개일이 사업보고서 접수일에 머물면 구성 행 공개 전에 파생이 보인다(look-ahead).
    """
    late = date(2021, 7, 1)
    corps, reports, fin, starts = _march_fy({"20210215000901": late})
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20210621000901", "period_end_basis", "document"), period_from=starts)
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    annual = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}["20210621000901"]  # type: ignore[arg-type]
    assert _num(annual["op_profit_q4_derived"]) == Decimal(13)
    assert annual["q4_derived_available_date"] == late
    assert _num(annual["cf_operating_q"]) == Decimal(12)
    assert annual["cf_q_available_date"] == late
    assert annual["available_date"] == date(2021, 6, 21)


def test_격리된_분기는_파생의_구성_행이_되지_않는다(make_stage_tree, tmp_path: Path) -> None:
    """#248 리뷰 P3-2 — 3분기 보고서가 접수지연 상한 밖이라 격리됐다(`rcept_lag_out_of_range`).

    소비자가 볼 수 없는 행으로 파생을 만들면 검증할 수 없는 값이 나간다(예전 12월 결산 117행).
    4분기 파생은 NULL(부분합 금지), 구성 수는 사업보고서 + 1·2분기 = 3, 사업보고서의 현금흐름
    분기값도 직전 분기가 없어 NULL 이다.
    """
    corps, reports, fin, starts = _march_fy({"20210215000901": date(2026, 1, 15)})
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20210621000901", "period_end_basis", "document"), period_from=starts)
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    assert [x["reject_reason"] for x in _rejects(r.out_dir)] == [   # type: ignore[arg-type]
        "rcept_lag_out_of_range"]
    annual = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}["20210621000901"]  # type: ignore[arg-type]
    assert annual["op_profit_q4_derived"] is None
    assert annual["q4_derived_n_rows"] == 3
    assert annual["cf_operating_q"] is None
    assert annual["cf_q_n_rows"] == 1


# ── 값 품질 격리 · 접수 지연을 원본 접수일로 (e1.32.0 연구 DB S1-c) ─────────────────────────────
# 단위 오류(XBRL 전체 단위를 잘못 적은 보고서 — ×10³·×10⁶·÷10⁶)와 자산총계 0 은 행째 격리한다. 단위 의심은
# 같은 (법인, fs_div) 자산총계 양수 시계열의 앞뒤 4칸(자기 포함 최대 9칸) 이동중앙값 대비
# |log10(자산 ÷ 중앙값)| ≥ `unit_scale_log10_min`(2.0) 이고 창 행 수 ≥ `unit_scale_min_rows`(3) 일 때다.
# 접수 지연 상한(`rcept_lag_p99_days` 5년)은 정정 사슬의 **원본 접수일**로 잰다 — 원본을 제때 낸 보고서의
# 늦은 정정은 통과시킨다(GATES §9 S12 정정의 원래 의도).
_SERIES_CORP = "00000001"
_TA = 1e10                                # 자산총계 100억(원)


def _annual_series(assets: list[float]
                   ) -> tuple[list[tuple[str, str, str, str, date, date | None, str | None]],
                              list[dict[str, object]]]:
    """한 법인의 연간 보고서 시계열 — FY2016 부터 해마다 자산총계 `assets[i]`(BS 한 줄)."""
    reports: list[tuple[str, str, str, str, date, date | None, str | None]] = []
    fin: list[dict[str, object]] = []
    for i, ta in enumerate(assets):
        y = 2016 + i
        rc = f"{y + 1}0330{i + 1:06d}"
        reports.append((rc, _SERIES_CORP, str(y), "11011", date(y + 1, 3, 30), date(y, 12, 31),
                        "11011"))
        fin.append(_fin_row(_SERIES_CORP, str(y), "11011", rc, sj="BS",
                            account_id="ifrs-full_Assets", account_nm="자산총계", amount=ta))
    return reports, fin


def _series_rejects(make_stage_tree, tmp_path: Path, assets: list[float], *, keep: int = 0,
                    fin_extra: list[dict[str, object]] | None = None
                    ) -> tuple[build.BuildResult, list[tuple[object, object]]]:
    """(빌드 결과, 격리 행의 (기간 말일, 사유)). `keep` 은 EG4 픽스처를 걸 산출 행(격리되지 않는 행)."""
    reports, fin = _annual_series(assets)
    r = _hand_build(make_stage_tree, tmp_path, [(_SERIES_CORP, "12")], reports,
                    fin + (fin_extra or []), (reports[keep][0], "period_end_basis", "document"))
    assert r.ok and r.out_dir is not None, [(g.name, g.status.value, g.detail) for g in r.gates]
    rej = _rejects(r.out_dir) if r.n_reject else []
    return r, [(x["period_end"], x["reject_reason"]) for x in rej]


def test_부정_자산이_천배_튄_보고서는_unit_scale_suspect_로_격리된다(make_stage_tree,
                                                                  tmp_path: Path) -> None:
    """가운데 한 해만 전 계정 ×1000(JW생명과학 2021 반기형 +2.99자리). 앞뒤 넷은 남는다."""
    r, rej = _series_rejects(make_stage_tree, tmp_path,
                             [_TA, 1.1 * _TA, 1.2e3 * _TA, 1.3 * _TA, 1.4 * _TA])
    assert rej == [(date(2018, 12, 31), "unit_scale_suspect")]
    assert r.n_rows == 4
    assert dict(_gate(r, "EG7").metrics["reject_by_reason"]) == {"unit_scale_suspect": 1}


def test_부정_최신_보고서가_백만배면_다음_기간_없이도_격리된다(make_stage_tree,
                                                             tmp_path: Path) -> None:
    """하나34호스팩 2025 1Q형(×10⁶, 뒤 분기 없음) — 앞뒤 **모두** 대비로 보던 조사 규칙(G-25)은 최신 행을 못
    봤다. 이동중앙값은 앞 행만으로도 잡는다."""
    _r, rej = _series_rejects(make_stage_tree, tmp_path,
                              [_TA, 1.1 * _TA, 1.2 * _TA, 1.3 * _TA, 1.4e6 * _TA])
    assert rej == [(date(2020, 12, 31), "unit_scale_suspect")]


def test_부정_첫_보고서가_천배면_격리되고_둘째는_남는다(make_stage_tree, tmp_path: Path) -> None:
    """신영스팩11호 FY2025형 — 시계열 첫 행이 틀리면 뒤 행으로 판정한다(사후 정리: 틀린 값을 지울 뿐 새 값을
    만들지 않는다). 둘째 행의 창 중앙값은 정상 수준이라 둘째는 남는다."""
    _r, rej = _series_rejects(make_stage_tree, tmp_path,
                              [1e3 * _TA, _TA, 1.1 * _TA, 1.2 * _TA], keep=1)
    assert rej == [(date(2016, 12, 31), "unit_scale_suspect")]


def test_합병형_100배_계단은_격리하지_않는다(make_stage_tree, tmp_path: Path) -> None:
    """오탐 방지 — 네 해 100억 뒤 네 해 1조(100배 계단). 계단 양쪽 행의 창은 두 수준이 반씩이라 중앙값이
    가운데(5,050억)로 가고 편차는 2자리에 못 미친다. 창의 과반이 새 수준이 되면 중앙값이 따라간다."""
    r, rej = _series_rejects(make_stage_tree, tmp_path, [_TA] * 4 + [100 * _TA] * 4)
    assert rej == []
    assert r.n_rows == 8


def test_시계열이_2행이면_판정하지_않는다(make_stage_tree, tmp_path: Path) -> None:
    """사각지대를 못박는다 — 창 행 수 < `unit_scale_min_rows`(3)면 천 배가 튀어도 어느 쪽이 틀렸는지 모른다."""
    r, rej = _series_rejects(make_stage_tree, tmp_path, [_TA, 1e3 * _TA])
    assert rej == []
    assert r.n_rows == 2


def test_부정_자산총계_0_보고서는_total_asset_nonpositive_로_격리된다(make_stage_tree,
                                                                    tmp_path: Path) -> None:
    """코스나인 2026 1Q형 — BS 줄이 전부 0 인 빈 XBRL. 로그 비율은 0 을 못 보므로 따로 격리한다(자산을
    분모로 쓰는 비율이 무한대·NULL 이 되고 손익 0 이 TTM 에 섞인다)."""
    zero_rc = "20190330000003"
    bs_zero = [_fin_row(_SERIES_CORP, "2018", "11011", zero_rc, sj="BS", account_id=acc,
                        account_nm=nm, amount=0.0, ord_=o)
               for acc, nm, o in (("ifrs-full_Liabilities", "부채총계", 2),
                                  ("ifrs-full_Equity", "자본총계", 3))]
    r, rej = _series_rejects(make_stage_tree, tmp_path, [_TA, 1.1 * _TA, 0.0, 1.2 * _TA],
                             fin_extra=bs_zero)
    assert rej == [(date(2018, 12, 31), "total_asset_nonpositive")]
    assert r.n_rows == 3


_LATE_CORP = "00147772"                   # 정원엔시스형 — FY2015 사업보고서를 2023-01-18 에 정정
_LATE_FY = date(2015, 12, 31)
_LATE_CORR = ("20230118000147", date(2023, 1, 18))     # 기간 말일에서 2,575일 — 5년 상한 밖


def _late_correction(make_stage_tree, tmp_path: Path, orig: tuple[str, date],
                     amounts: tuple[float, float], filed: date | None = None) -> build.BuildResult:
    """FY2015 사업보고서 원본 `orig` 뒤 `_LATE_CORR` 정정(첫 장 항목 비재무). 첫 장의 원본 제출일 `filed` 는
    기본이 원본 접수일(`date_check` exact). 두 판 줄이 원장에 있고 매출은 (원본, 정정) = `amounts`.
    대조군 법인(00000001, 제때 낸 원본)이 EG4 픽스처를 맡는다."""
    corps = [(_LATE_CORP, "12"), ("00000001", "12")]
    ctl = ("20160330000001", date(2016, 3, 30))
    reports = [(rc, _LATE_CORP, "2015", "11011", dt, _LATE_FY, "11011")
               for rc, dt in (orig, _LATE_CORR)]
    reports.append((ctl[0], "00000001", "2015", "11011", ctl[1], _LATE_FY, "11011"))
    fin = [_fin_row(_LATE_CORP, "2015", "11011", rc, sj="IS", account_id="ifrs-full_Revenue",
                    account_nm="매출액", amount=amt)
           for (rc, _dt), amt in zip((orig, _LATE_CORR), amounts, strict=True)]
    fin.append(_fin_row("00000001", "2015", "11011", ctl[0], sj="IS",
                        account_id="ifrs-full_Revenue", account_nm="매출액", amount=50.0))
    corrections = [{"rcept_no": _LATE_CORR[0], "page_found": True,
                    "filed_date": orig[1] if filed is None else filed,
                    "filed_date_status": "parsed", "reason_raw": "기재정정",
                    "items": json.dumps([{"항목": _NONFIN}], ensure_ascii=False)}]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin, (ctl[0], "rcept_no", ctl[0]),
                    report_names={_LATE_CORR[0]: "[기재정정]사업보고서 (2015.12)"},
                    corrections=corrections)
    assert r.ok and r.out_dir is not None, [(g.name, g.status.value, g.detail) for g in r.gates]
    return r


def _late_row(r: build.BuildResult) -> dict[str, object] | None:
    if r.out_dir is None:
        raise AssertionError([(g.name, g.status.value, g.detail) for g in r.gates])
    return {str(x["corp_code"]): x for x in _rows(r.out_dir)}.get(_LATE_CORP)


def test_5년_넘게_늦은_재무무관_정정도_원본이_제때면_원본일로_남는다(make_stage_tree,
                                                                tmp_path: Path) -> None:
    """정원엔시스 00147772 FY2015 — 원본(2016-03-30, 90일)을 제때 냈고 2023-01-18 에 지분표만 고친 정정. API 는
    정정본 하나를 줘서 판의 접수일이 정정일이다. 옛 규칙은 지연을 정정일로 재 2,575일 → 격리했다(홀드아웃
    공개 18행 손실). 값이 같으므로 공개일은 원본 접수일(S1-b)이다."""
    r = _late_correction(make_stage_tree, tmp_path, ("20160330000147", date(2016, 3, 30)),
                         (100.0, 100.0))
    assert r.n_reject == 0, _rejects(r.out_dir)                # type: ignore[arg-type]
    row = _late_row(r)
    assert row is not None
    assert (row["rcept_no"], row["rcept_dt"]) == _LATE_CORR
    assert row["available_date"] == date(2016, 3, 30)


def test_5년_넘게_늦은_재무정정은_정정일로_남는다(make_stage_tree, tmp_path: Path) -> None:
    """원본을 제때 낸 보고서를 5년 넘게 지나 재작성한 정정(값이 바뀜) — 지연은 원본 접수일로 재므로 격리하지
    않고, 값 증거가 없으니 공개일은 정정일이다(사용자 결정 A안: 재무 정정 70행이 정정일 공개로 돌아온다)."""
    r = _late_correction(make_stage_tree, tmp_path, ("20160330000147", date(2016, 3, 30)),
                         (100.0, 90.0))
    assert r.n_reject == 0, _rejects(r.out_dir)                # type: ignore[arg-type]
    row = _late_row(r)
    assert row is not None
    assert _num(row["revenue"]) == Decimal(90)
    assert row["available_date"] == _LATE_CORR[1]


def test_원본부터_5년_넘게_늦으면_여전히_격리된다(make_stage_tree, tmp_path: Path) -> None:
    """가드 유지 — 원본 자체가 기간 말일에서 1,916일 뒤에 접수됐다(기간 오판의 모양). 정정이 있어도 원본
    접수일로 재므로 상한 밖이다."""
    r = _late_correction(make_stage_tree, tmp_path, ("20210330000147", date(2021, 3, 30)),
                         (100.0, 100.0))
    assert _late_row(r) is None
    assert [(x["corp_code"], x["reject_reason"]) for x in _rejects(r.out_dir)] == [  # type: ignore[arg-type]
        (_LATE_CORP, "rcept_lag_out_of_range")]


def test_부정_원본_제출일이_확인되지_않은_링크는_자기_접수일로_잰다(make_stage_tree,
                                                                tmp_path: Path) -> None:
    """링크 방어 — 정정 첫 장의 원본 제출일(2016-02-01)이 링크된 원본 접수일(2016-03-30)과 어긋나면
    (`date_check` mismatch) 그 원본이 같은 보고서라는 확인이 없다(한 그룹에 다른 보고서가 묶이는 경우,
    한화리츠 01669226). S1-b 승계와 같은 조건으로 원본 접수일을 쓰지 않고 자기 접수일(2,575일)로 재므로
    상한 밖이다."""
    r = _late_correction(make_stage_tree, tmp_path, ("20160330000147", date(2016, 3, 30)),
                         (100.0, 100.0), filed=date(2016, 2, 1))
    assert _late_row(r) is None
    rej = _rejects(r.out_dir) if r.n_reject else []                 # type: ignore[arg-type]
    assert [(x["corp_code"], x["reject_reason"]) for x in rej] == [
        (_LATE_CORP, "rcept_lag_out_of_range")]


def test_결산_전_접수는_여전히_격리된다(make_stage_tree, tmp_path: Path) -> None:
    """가드 유지 — 음수 지연(기간 말일 전 접수)은 기간 오판이다. 정정이 아니라 원본 링크가 없으면 자기
    접수일로 잰다."""
    corps = [("00000001", "12"), ("00000002", "12")]
    reports = [("20210330000001", "00000001", "2020", "11011", date(2021, 3, 30),
                date(2020, 12, 31), "11011"),
               ("20201201000002", "00000002", "2020", "11011", date(2020, 12, 1),
                date(2020, 12, 31), "11011")]
    fin = [_fin_row(c, "2020", "11011", rc, sj="IS", account_id="ifrs-full_Revenue",
                    account_nm="매출액", amount=100.0)
           for rc, c, *_x in reports]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20210330000001", "rcept_no", "20210330000001"))
    assert r.ok and r.out_dir is not None, [(g.name, g.status.value, g.detail) for g in r.gates]
    assert [(x["corp_code"], x["reject_reason"]) for x in _rejects(r.out_dir)] == [
        ("00000002", "rcept_lag_out_of_range")]


def test_격리된_분기는_4분기_파생과_다음_분기_cf_q_에서_빠진다(make_stage_tree,
                                                              tmp_path: Path) -> None:
    """3월 결산 법인의 2020-09 반기 자산이 ×1000 이다. 그 행은 `kept` 밖이라 같은 회계연도 사업보고서
    (2021-03)의 4분기 파생이 NULL(부분합 금지 — 구성 3)이고, 다음 분기(2020-12, 3분기)의 현금흐름 분기값도
    직전 분기가 없어 NULL 이다. 옛 규칙은 그 행을 그대로 써 4분기 파생을 냈다."""
    corps, reports, fin, starts = _march_fy()
    scaled = "20201113000901"
    fin = fin + [_fin_row(c, y, rc, rcept, sj="BS", account_id="ifrs-full_Assets",
                          account_nm="자산총계", amount=1e3 * _TA if rcept == scaled else _TA,
                          ord_=3)
                 for rcept, c, y, rc, *_x in reports]
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    ("20210621000901", "period_end_basis", "document"), period_from=starts)
    assert r.ok and r.out_dir is not None, [(g.name, g.status.value, g.detail) for g in r.gates]
    rej = _rejects(r.out_dir) if r.n_reject else []
    assert [(x["period_end"], x["reject_reason"]) for x in rej] == [
        (date(2020, 9, 30), "unit_scale_suspect")]
    rows = {str(x["rcept_no"]): x for x in _rows(r.out_dir)}
    annual = rows["20210621000901"]
    assert annual["op_profit_q4_derived"] is None
    assert annual["q4_derived_n_rows"] == 3
    q3 = rows["20210215000901"]
    assert q3["report_code"] == "11014"
    assert q3["cf_operating_q"] is None
    assert q3["cf_q_n_rows"] == 1


def test_부정_자산총계_0_행이_산출에_남으면_EG3_가_잡는다(make_stage_tree, tmp_path: Path) -> None:
    """`.sql` 이 `total_asset_nonpositive` 격리를 빠뜨린 회귀를 심는다 — 산출 행의 자산을 0 으로 바꾸면
    `n_total_asset_nonpositive` 가 폐기한다."""
    r, _rej = _series_rejects(make_stage_tree, tmp_path, [_TA])
    g = _eg3_on(tmp_path, r, "0 AS total_asset")
    assert g.status is GateStatus.FAIL
    assert g.metrics["n_total_asset_nonpositive"] == 1


def test_대차_항등식이_1퍼센트_넘게_어긋나면_기록만_한다(make_stage_tree, tmp_path: Path) -> None:
    """기록형 — 자산 100 = 부채 50 + 자본 48 은 2% 어긋남이다. 격리·폐기하지 않고 세기만 한다(삼성생명 2025 3Q
    −3% 같은 대형사 TTM 을 네 분기 지우는 비용이 오차보다 크다)."""
    r, _rej = _series_rejects(make_stage_tree, tmp_path, [_TA])
    g = _eg3_on(tmp_path, r, "100 AS total_asset, 50 AS total_liab, 48 AS total_equity")
    assert g.status is GateStatus.PASS, g.detail
    assert g.metrics["n_bs_identity_gap_gt_1pct"] == 1


# ── 4분기 = 연간 − 3분기 9개월 누계 (e1.32.0 연구 DB S1-d) ─────────────────────────────────────────
# 사업보고서 행의 4분기 = 연간 − 같은 회계연도 3분기 보고서의 9개월 누계(그 행의 3개월 값을 고른 바로 그 줄들의
# `thstrm_add_amount`). 1분기·반기 '3개월' 칸을 더하던 옛 식은 3분기가 재분류로 다시 적은 9개월과 기준이 섞였다.
# 연간과 3분기의 매출 기준이 다르면 매출 4분기만, 기준이 같은데 매출 4분기 < 0 이면 그 행의 손익 4분기를 전부
# 비우고 `q4_derived_basis` 가 사유를 남긴다. 반기·3분기 '3개월' 칸이 누계인 분기 행은 `flow_3m_is_ytd` 표식.
_FY_CORP = "00000031"
_FY_ANNUAL = "20260310003101"
_FY_HALF = "20250814003101"
# 보고서 → (rcept, 접수일, 기간 말일, 문서 종류) — 12월 결산 2025 회계연도. 3분기 문서는 1분기와 같은 11013 이고
# 개월 수(9)가 11014 로 가른다.
_FY_REPORTS: dict[str, tuple[str, date, date, str]] = {
    "11013": ("20250515003101", date(2025, 5, 15), date(2025, 3, 31), "11013"),
    "11012": (_FY_HALF, date(2025, 8, 14), date(2025, 6, 30), "11012"),
    "11014": ("20251114003101", date(2025, 11, 14), date(2025, 9, 30), "11013"),
    "11011": (_FY_ANNUAL, date(2026, 3, 10), date(2025, 12, 31), "11011"),
}
_IS_LINE: dict[str, tuple[str, str]] = {
    "revenue": ("ifrs-full_Revenue", "매출액"),
    "op_profit": ("ifrs-full_OperatingIncomeLoss", "영업이익"),
    "net_income": ("ifrs-full_ProfitLoss", "당기순이익"),
    "owners": ("ifrs-full_ProfitLossAttributableToOwnersOfParent", "지배기업의 소유주에게 귀속되는 당기순이익"),
    "nci": ("ifrs-full_ProfitLossAttributableToNoncontrollingInterests", "비지배지분에 귀속되는 당기순이익"),
    "eps": ("ifrs-full_BasicEarningsLossPerShare", "기본주당이익"),
    "interest": ("ifrs-full_RevenueFromInterest", "이자수익"),      # 금융업 매출 대체(banking_gross)
    "fee": ("ifrs-full_FeeAndCommissionIncome", "수수료수익"),
}
_FyLines = dict[str, list[tuple[str, float | None, float | None]]]


def _fy_build(make_stage_tree, tmp_path: Path, lines: _FyLines
              ) -> tuple[build.BuildResult, dict[str, dict[str, object]]]:
    """한 법인의 2025 회계연도 — `lines` = {API 보고서: [(계정 키, 3개월(연간) 값, 누계 칸)]}. 키에 있는 보고서만
    싣는다. (빌드 결과, 접수번호 → 산출 행)."""
    reports = [(rc_no, _FY_CORP, "2025", reprt, filed, pt, ac)
               for reprt, (rc_no, filed, pt, ac) in _FY_REPORTS.items() if reprt in lines]
    fin = [_fin_row(_FY_CORP, "2025", reprt, _FY_REPORTS[reprt][0], sj="IS",
                    account_id=_IS_LINE[key][0], account_nm=_IS_LINE[key][1], amount=amount,
                    add_amount=ytd, ord_=i + 1)
           for reprt, items in lines.items() for i, (key, amount, ytd) in enumerate(items)]
    r = _hand_build(make_stage_tree, tmp_path, [(_FY_CORP, "12")], reports, fin,
                    (reports[0][0], "period_end_basis", "document"))
    assert r.ok and r.out_dir is not None, [(g.name, g.status.value, g.detail) for g in r.gates]
    return r, {str(x["rcept_no"]): x for x in _rows(r.out_dir)}


def test_4분기는_연간에서_3분기_누계를_뺀다(make_stage_tree, tmp_path: Path) -> None:
    """동진쎄미켐 FY2025 CFS 매출 모양(억원) — 3분기 보고서가 9개월을 새 기준으로 다시 적어 누계 8,849 가 1분기·반기·
    3분기 '3개월' 칸 합 10,448 과 다르다. 4분기 = 11,941 − 8,849 = 3,092(WISE 3,092)이지 옛 식 11,941 − 10,448
    = 1,493 이 아니다."""
    _r, rows = _fy_build(make_stage_tree, tmp_path, {
        "11013": [("revenue", 3681.0, 3681.0)],
        "11012": [("revenue", 3768.0, 7449.0)],
        "11014": [("revenue", 2999.0, 8849.0)],
        "11011": [("revenue", 11941.0, None)]})
    annual = rows[_FY_ANNUAL]
    assert _num(annual["revenue_q4_derived"]) == Decimal(3092)
    assert annual["q4_derived_basis"] == "ytd_9m"
    assert annual["q4_derived_n_rows"] == 4
    assert annual["q4_derived_available_date"] == date(2026, 3, 10)


def test_같은_기준에서_매출_4분기가_음수면_손익_4분기를_전부_비운다(make_stage_tree,
                                                                tmp_path: Path) -> None:
    """연간 매출 100 < 3분기 9개월 누계 130 — 3분기 뒤 사업보고서에서 사업을 중단영업으로 옮긴 회사(큐브엔터형).
    매출 음수는 기준 단절 신호이고 같은 신호가 영업이익·순이익 4분기도 흔드므로 손익 4분기를 전부 비운다.
    원 계정·구성 수는 그대로이고 비운 이유는 라벨이 말한다."""
    _r, rows = _fy_build(make_stage_tree, tmp_path, {
        "11013": [("revenue", 40.0, 40.0), ("op_profit", 4.0, 4.0), ("net_income", 3.0, 3.0)],
        "11012": [("revenue", 45.0, 85.0), ("op_profit", 5.0, 9.0), ("net_income", 4.0, 7.0)],
        "11014": [("revenue", 45.0, 130.0), ("op_profit", 6.0, 15.0), ("net_income", 5.0, 12.0)],
        "11011": [("revenue", 100.0, None), ("op_profit", 20.0, None), ("net_income", 16.0, None)]})
    annual = rows[_FY_ANNUAL]
    assert annual["revenue_q4_derived"] is None
    assert all(annual[c] is None for c in rules_s12.Q4_COLUMNS)
    assert annual["q4_derived_basis"] == "negative_revenue"
    assert annual["q4_derived_n_rows"] == 4
    assert _num(annual["revenue"]) == Decimal(100)


def test_영업손실_4분기는_그대로_둔다(make_stage_tree, tmp_path: Path) -> None:
    """과잉 방지(회귀) — 매출 4분기가 양수면 영업이익 4분기 음수는 실제 4분기 손실이다(실원장 영업이익 4분기의 36%).
    부호만 보고 지우지 않는다."""
    _r, rows = _fy_build(make_stage_tree, tmp_path, {
        "11013": [("revenue", 100.0, 100.0), ("op_profit", 8.0, 8.0)],
        "11012": [("revenue", 100.0, 200.0), ("op_profit", 8.0, 16.0)],
        "11014": [("revenue", 100.0, 300.0), ("op_profit", 9.0, 25.0)],
        "11011": [("revenue", 410.0, None), ("op_profit", 10.0, None)]})
    annual = rows[_FY_ANNUAL]
    assert _num(annual["op_profit_q4_derived"]) == Decimal(-15)
    assert _num(annual["revenue_q4_derived"]) == Decimal(110)


def test_연간과_3분기_매출_기준이_다르면_매출_4분기만_비운다(make_stage_tree,
                                                            tmp_path: Path) -> None:
    """메리츠금융지주형 — 연간은 `banking_gross`(이자수익 + 수수료수익), 3분기는 `standard`. 기준이 다른 두 매출의
    차는 4분기 매출이 아니다. 영업이익은 매출 기준과 무관해 그대로 선다."""
    _r, rows = _fy_build(make_stage_tree, tmp_path, {
        "11013": [("revenue", 100.0, 100.0), ("op_profit", 10.0, 10.0)],
        "11012": [("revenue", 100.0, 200.0), ("op_profit", 10.0, 20.0)],
        "11014": [("revenue", 100.0, 300.0), ("op_profit", 10.0, 30.0)],
        "11011": [("interest", 300.0, None), ("fee", 100.0, None), ("op_profit", 45.0, None)]})
    annual = rows[_FY_ANNUAL]
    assert annual["revenue_basis"] == "banking_gross"
    assert annual["revenue_q4_derived"] is None
    assert _num(annual["op_profit_q4_derived"]) == Decimal(15)
    assert annual["q4_derived_basis"] == "revenue_basis_mismatch"


@pytest.mark.parametrize("fee_ytd, expect", [(90.0, Decimal(130)), (None, None)],
                         ids=["누계_다_있음", "한_줄_누계_없음"])
def test_합산_기준_매출은_누계도_합산하고_한_줄이라도_비면_비운다(make_stage_tree, tmp_path: Path,
                                                                fee_ytd: float | None,
                                                                expect: Decimal | None) -> None:
    """금융업 대체(`banking_gross`)는 줄 합이다 — 9개월 누계도 같은 줄들의 누계를 더한다(이자 300 + 수수료 90).
    수수료수익 줄의 누계가 비었는데 이자 누계만 빼면 4분기가 수수료 9개월만큼 부푼다(부분합) — 비운다."""
    _r, rows = _fy_build(make_stage_tree, tmp_path, {
        "11013": [("interest", 100.0, 100.0), ("fee", 30.0, 30.0)],
        "11012": [("interest", 100.0, 200.0), ("fee", 30.0, 60.0)],
        "11014": [("interest", 100.0, 300.0), ("fee", 30.0, fee_ytd)],
        "11011": [("interest", 400.0, None), ("fee", 120.0, None)]})
    annual = rows[_FY_ANNUAL]
    assert annual["revenue_basis"] == "banking_gross"
    assert (None if annual["revenue_q4_derived"] is None
            else _num(annual["revenue_q4_derived"])) == expect
    assert annual["q4_derived_basis"] == "ytd_9m"


def test_반기_3개월_칸이_누계면_표식을_싣고_직전_보고서가_없으면_싣지_않는다(make_stage_tree,
                                                                     tmp_path: Path) -> None:
    """바이오비쥬 2026 반기형 — 반기 '3개월' 칸에 6개월 누계를 적었다(3개월 값 = 누계 ≠ 0, 같은 회계연도 1분기 있음).
    값은 고치지 않고 `flow_3m_is_ytd` 만 싣는다(4분기는 9개월 누계 식이라 이 칸의 영향을 받지 않는다). 리츠처럼
    반기만 내는 회사는 직전 보고서가 없어 3개월 = 누계가 정상이고 표식이 없다."""
    _r, rows = _fy_build(make_stage_tree, tmp_path / "ytd", {
        "11013": [("revenue", 50.0, 50.0)],
        "11012": [("revenue", 100.0, 100.0)],
        "11014": [("revenue", 60.0, 160.0)],
        "11011": [("revenue", 220.0, None)]})
    assert {k: rows[k]["flow_3m_is_ytd"] for k in rows} == {
        "20250515003101": False, _FY_HALF: True, "20251114003101": False, _FY_ANNUAL: False}
    assert _num(rows[_FY_ANNUAL]["revenue_q4_derived"]) == Decimal(60)
    _r, reit = _fy_build(make_stage_tree, tmp_path / "reit", {"11012": [("revenue", 100.0, 100.0)]})
    assert reit[_FY_HALF]["flow_3m_is_ytd"] is False


@pytest.mark.parametrize("replace, metric", [
    ("CASE WHEN report_code = '11011' THEN -1 END AS revenue_q4_derived",
     "n_q4_negative_revenue"),
    ("CASE WHEN report_code = '11011' THEN 'negative_revenue' END AS q4_derived_basis",
     "n_q4_basis_label_conflict"),
    ("CASE WHEN report_code = '11011' THEN 'revenue_basis_mismatch' END AS q4_derived_basis",
     "n_q4_basis_label_conflict"),
    ("CAST(NULL AS VARCHAR) AS q4_derived_basis", "n_q4_basis_label_conflict"),
], ids=["negative_revenue_kept", "negative_label_values_kept", "mismatch_label_revenue_kept",
        "label_missing"])
def test_부정_매출_4분기_음수와_라벨이_NULL_모양과_어긋나면_EG3_가_잡는다(make_stage_tree, tmp_path: Path,
                                                                      replace: str, metric: str) -> None:
    """`.sql` 회귀를 심는다 — 음수 매출 4분기를 남기거나, 라벨은 비웠다고 말하는데 값이 남았거나, 성립한 4분기에
    라벨이 없으면 EG3_fin_std 가 폐기한다."""
    r, rows = _fy_build(make_stage_tree, tmp_path, {
        "11013": [("revenue", 100.0, 100.0), ("op_profit", 10.0, 10.0)],
        "11012": [("revenue", 100.0, 200.0), ("op_profit", 10.0, 20.0)],
        "11014": [("revenue", 100.0, 300.0), ("op_profit", 10.0, 30.0)],
        "11011": [("revenue", 420.0, None), ("op_profit", 45.0, None)]})
    assert rows[_FY_ANNUAL]["q4_derived_basis"] == "ytd_9m"
    g = _eg3_on(tmp_path, r, replace)
    assert g.status is GateStatus.FAIL
    assert g.metrics[metric] == 1


# ── 원본 태그 · 부호 오류 (N-85) ─────────────────────────────────────────────
_TagLine = tuple[str, str, str, float, bool]      # (sj, account_id, 계정명, 값, 표준계정 여부)
_NONSTD = "-표준계정코드 미사용-"


def _tag_build(make_stage_tree, tmp_path: Path, lines: list[_TagLine]
               ) -> tuple[build.BuildResult, dict[str, object]]:
    """12월 결산 법인의 2023 사업보고서 하나를 `lines` 로 짓는다. (빌드 결과, 산출 행)."""
    rcept = "20240329000085"
    fin = [_fin_row("00000085", "2023", "11011", rcept, sj=sj, account_id=aid, account_nm=nm,
                    amount=amount, ord_=i + 1, account_std=std)
           for i, (sj, aid, nm, amount, std) in enumerate(lines)]
    r = _hand_build(make_stage_tree, tmp_path, [("00000085", "12")],
                    [(rcept, "00000085", "2023", "11011", date(2024, 3, 29), date(2023, 12, 31),
                      "11011")], fin, (rcept, "period_end_basis", "document"))
    assert r.ok and r.out_dir is not None, [(g.name, g.status.value, g.detail) for g in r.gates]
    return r, _rows(r.out_dir)[0]


def test_영업수익_줄에_붙은_영업이익_태그는_영업이익으로_받지_않는다(make_stage_tree,
                                                                 tmp_path: Path) -> None:
    """법인 00545716 의 2023 3분기 원천 줄 — 매출 줄에 영업이익 태그가 붙었고 바른 영업이익 줄은 태그가 없다."""
    _r, row = _tag_build(make_stage_tree, tmp_path, [
        ("IS", "dart_OperatingIncomeLoss", "영업수익", 687332823888.0, True),
        ("IS", _NONSTD, "영업이익", 81429921598.0, False)])
    assert _num(row["op_profit"]) == Decimal(81429921598)
    assert _num(row["revenue"]) == Decimal(687332823888)


def test_영업이익_줄에_붙은_매출_태그는_매출로_받지_않는다(make_stage_tree, tmp_path: Path) -> None:
    """법인 00137997 의 2025 반기 원천 모양 — 매출은 금융업 대체(이자수익 + 수수료수익)가 고른다."""
    _r, row = _tag_build(make_stage_tree, tmp_path, [
        ("CIS", "ifrs-full_Revenue", "영업이익", 27029000000.0, True),
        ("CIS", "ifrs-full_RevenueFromInterest", "이자수익", 89347000000.0, True),
        ("CIS", "ifrs-full_FeeAndCommissionIncome", "수수료수익", 10000000000.0, True)])
    assert _num(row["revenue"]) == Decimal(99347000000)
    assert row["revenue_basis"] == "banking_gross"
    assert _num(row["op_profit"]) == Decimal(27029000000)


def _owners_lines(net_income: float, owners: float, eps: float,
                  nci: float | None = None) -> list[_TagLine]:
    lines = [("CIS", "ifrs-full_ProfitLoss", "당기순이익(손실)", net_income, True),
            ("CIS", "ifrs-full_ProfitLossAttributableToOwnersOfParent",
             "지배기업의 소유주에게 귀속되는 당기순이익(손실)", owners, True),
            ("CIS", "ifrs-full_BasicEarningsLossPerShare", "기본주당이익(손실)", eps, True)]
    if nci is not None:
        lines.append(("CIS", "ifrs-full_ProfitLossAttributableToNoncontrollingInterests",
                      "비지배지분에 귀속되는 당기순이익(손실)", nci, True))
    return lines


def test_지배순이익이_순이익_EPS_와_부호가_반대이고_비지배_줄이_없으면_비운다(make_stage_tree, tmp_path: Path) -> None:
    """법인 00257149 의 2024 원천 줄."""
    _r, row = _tag_build(make_stage_tree, tmp_path,
                         _owners_lines(-13259816035.0, 12250245782.0, -140.0))
    assert row["net_income_owners"] is None
    assert _num(row["net_income"]) == Decimal(-13259816035)
    assert _num(row["eps_basic"]) == Decimal(-140)


@pytest.mark.parametrize("net_income, owners, nci, kept", [
    # 법인 00591441 의 2024 1분기 — 비지배 손실이 커서 부호가 갈린 정상 행
    (-2733185896.0, 1785737678.0, -4518923574.0, True),
    # 백만원 단위 공시의 반올림 1단위 차이
    (-2733000000.0, 1786000000.0, -4518000000.0, True),
    # 원 단위 공시에서 1천원 차이는 반올림이 아니다
    (-2733185896.0, 1785737678.0, -4518922574.0, False),
    # 비지배 줄이 있는데 식이 맞지 않는다
    (-2733185896.0, 1785737678.0, 0.0, False),
], ids=["식이_맞음", "백만원_반올림", "원_단위_차이", "식이_틀림"])
def test_부호가_갈린_지배순이익은_비지배_몫으로_설명될_때만_남긴다(
        make_stage_tree, tmp_path: Path, net_income: float, owners: float, nci: float,
        kept: bool) -> None:
    r, row = _tag_build(make_stage_tree, tmp_path, _owners_lines(net_income, owners, -166.0, nci))
    assert row["net_income_owners"] == (Decimal(int(owners)) if kept else None)
    m = _gate(r, "EG3_fin_std").metrics
    assert (m["n_net_income_owners_sign_kept_by_nci"], m["n_net_income_owners_sign_blanked_nci_mismatch"],
            m["n_net_income_owners_sign_blanked_no_nci"]) == ((1, 0, 0) if kept else (0, 1, 0))


def test_지배순이익과_EPS_부호가_같으면_순이익과_달라도_둔다(make_stage_tree, tmp_path: Path) -> None:
    """비지배지분의 손실이 커서 순이익만 음수인 정상 사례."""
    _r, row = _tag_build(make_stage_tree, tmp_path, _owners_lines(-1e8, 2e8, 5.0))
    assert _num(row["net_income_owners"]) == Decimal(200000000)


@pytest.mark.parametrize("q3_owners, annual_owners, q3_nci, expect", [
    # 3개월 칸만 반대이고 누계 -34 는 맞다 → 4분기 -26 − (−34) = 8 은 그대로
    ((3.0, -34.0), -26.0, None, Decimal(8)),
    # 누계가 반대이고 비지배 줄이 없다 → 연간 −26 − 34 = −60 은 믿을 수 없다
    ((-3.0, 34.0), -26.0, None, None),
    # 연간이 반대이고 비지배 줄이 없다
    ((-3.0, -34.0), 26.0, None, None),
    # 누계가 반대이지만 비지배 누계 -68 로 설명된다(-34 = 34 − 68)
    ((-3.0, 34.0), -26.0, (0.0, -68.0), Decimal(-60)),
    # 비지배 누계가 있는데 식이 맞지 않는다 — 3개월 칸의 식(-3 = -3 + 0)이 맞아도 누계는 누계로 본다
    ((-3.0, 34.0), -26.0, (0.0, -5.0), None),
], ids=["3개월만_반대", "누계_반대", "연간_반대", "누계_식이_맞음", "누계_식이_틀림"])
def test_지배순이익_4분기는_연간이나_누계를_믿을_수_없을_때만_비운다(
        make_stage_tree, tmp_path: Path, q3_owners: tuple[float, float], annual_owners: float,
        q3_nci: tuple[float, float] | None, expect: Decimal | None) -> None:
    def quarter(net: tuple[float, float | None], owners: tuple[float, float | None],
                ) -> list[tuple[str, float | None, float | None]]:
        return [("net_income", *net), ("owners", *owners), ("eps", *net)]

    _r, rows = _fy_build(make_stage_tree, tmp_path, {
        "11013": quarter((-15.0, -15.0), (-15.0, -15.0)),
        "11012": quarter((-16.0, -31.0), (-16.0, -31.0)),
        "11014": [*quarter((-3.0, -34.0), q3_owners), *([("nci", *q3_nci)] if q3_nci else [])],
        "11011": quarter((-26.0, None), (annual_owners, None))})
    annual = rows[_FY_ANNUAL]
    assert annual["net_income_owners_q4_derived"] == expect
    assert _num(annual["net_income_q4_derived"]) == Decimal(8)


def test_EG3_가_지배순이익_부호_충돌과_영업이익_매출_같음과_이자비용_음수를_센다(make_stage_tree,
                                                                       tmp_path: Path) -> None:
    r, _row = _tag_build(make_stage_tree, tmp_path, [
        *_owners_lines(-13259816035.0, 12250245782.0, -140.0),
        ("CIS", "ifrs-full_Revenue", "매출액", -1772549000.0, True),
        ("CIS", "dart_OperatingIncomeLoss", "영업이익(손실)", -1772549000.0, True),
        ("CIS", "ifrs-full_InterestExpense", "이자비용", -500.0, True)])
    m = _gate(r, "EG3_fin_std").metrics
    assert m["n_net_income_owners_sign_blanked_no_nci"] == 1
    assert m["n_net_income_owners_q4_ytd_sign_blanked_no_nci"] == 0
    assert m["n_op_profit_eq_revenue"] == 1
    assert m["n_interest_expense_negative"] == 1
    assert (m["n_annual_not_12_months"], m["n_annual_period_start_missing"]) == (0, 0)


@pytest.mark.parametrize("nci, metric", [
    (None, "n_net_income_owners_q4_ytd_sign_blanked_no_nci"),
    ((0.0, -5.0), "n_net_income_owners_q4_ytd_sign_blanked_nci_mismatch"),
    ((0.0, -68.0), "n_net_income_owners_q4_ytd_sign_kept_by_nci"),
], ids=["비지배_줄_없음", "식이_틀림", "식이_맞음"])
def test_EG3_가_누계_부호가_갈린_지배순이익_4분기를_갈래로_센다(
        make_stage_tree, tmp_path: Path, nci: tuple[float, float] | None, metric: str) -> None:
    """3분기 3개월 값은 정상이고 9개월 누계만 부호가 갈린 해."""
    r, rows = _fy_build(make_stage_tree, tmp_path, {
        rc: [("net_income", *net), ("owners", *owners), ("eps", *net),
             *([("nci", *nci)] if nci and rc == "11014" else [])]
        for rc, net, owners in (("11013", (-15.0, -15.0), (-15.0, -15.0)),
                                ("11012", (-16.0, -31.0), (-16.0, -31.0)),
                                ("11014", (-3.0, -34.0), (-3.0, 34.0)),
                                ("11011", (-26.0, None), (-26.0, None)))})
    assert _num(rows["20251114003101"]["net_income_owners"]) == Decimal(-3)
    assert _num(rows[_FY_ANNUAL]["net_income_owners"]) == Decimal(-26)
    m = _gate(r, "EG3_fin_std").metrics
    assert {k: v for k, v in m.items() if "owners" in k and "sign" in k and v} == {metric: 1}


def test_EG3_가_짧은_회계연도_사업보고서와_시작일_없는_사업보고서를_센다(make_stage_tree,
                                                                  tmp_path: Path) -> None:
    r, _row = _tag_build(make_stage_tree, tmp_path, _owners_lines(1e8, 1e8, 5.0))
    short = _eg3_on(tmp_path, r, "DATE '2023-03-01' AS period_start").metrics
    assert (short["n_annual_not_12_months"], short["n_annual_period_start_missing"]) == (1, 0)
    missing = _eg3_on(tmp_path, r, "CAST(NULL AS DATE) AS period_start").metrics
    assert (missing["n_annual_not_12_months"], missing["n_annual_period_start_missing"]) == (0, 1)


# ── 재무 33칸 · 차입금 구성 합계 (N-116) ─────────────────────────────────────
def test_새_칸은_전부_내부_스코프_필드이고_내보내는_필드는_그대로다() -> None:
    """엑셀 · 모델이 읽는 `field_map` 스코프 필드는 늘지 않는다 - 새 칸 35개는 내부 스코프다."""
    by_col = {p.columns[0]: p for p in rules_s12.FIELDS_FIN}
    new = (*rules_s12.ADDED_ACCOUNTS_N116, "borrowings_parts_sum", "borrowings_parts_basis")
    assert len(rules_s12.ADDED_ACCOUNTS_N116) == 34
    assert {c: by_col[c].scope for c in new} == dict.fromkeys(new, "internal")
    assert sorted(p.field_id for p in rules_s12.FIELDS_FIN if p.scope != "internal") == [
        "financial.book_equity", "financial.gross_profit", "financial.net_income",
        "financial.operating_cash_flow", "financial.operating_income", "financial.revenue",
        "financial.total_assets", "financial.total_liabilities"]
    # 새 칸은 기존 칸 뒤에 붙는다 - 기존 열의 자리가 그대로다
    cols = list(FIN_STD.columns)
    assert cols.index("capex_ytd") < min(cols.index(c) for c in rules_s12.ADDED_ACCOUNTS_N116)


def _bs(aid: str, nm: str, amount: float, std: bool = True) -> _TagLine:
    return ("BS", aid, nm, amount, std)


def _cf(aid: str, nm: str, amount: float) -> _TagLine:
    return ("CF", aid, nm, amount, True)


def test_결손금_줄은_이익잉여금_칸에_음수로_들어간다(make_stage_tree, tmp_path: Path) -> None:
    _r, row = _tag_build(make_stage_tree, tmp_path, [
        _bs("ifrs-full_Assets", "자산총계", 1000.0),
        _bs("ifrs-full_RetainedEarnings", "결손금", -500.0)])
    assert _num(row["retained_earnings"]) == Decimal(-500)


def test_법인세수익_비용_이름_줄은_법인세비용으로_받지_않는다(make_stage_tree, tmp_path: Path) -> None:
    """같은 ID 라도 이름이 '수익(비용)' 이면 부호 뜻이 거꾸로일 수 있다."""
    _r, row = _tag_build(make_stage_tree, tmp_path, [
        ("IS", "ifrs-full_IncomeTaxExpenseContinuingOperations", "법인세수익(비용)", -30.0, True)])
    assert row["income_tax_expense"] is None
    _r, row = _tag_build(make_stage_tree, tmp_path / "plain", [
        ("IS", "ifrs-full_IncomeTaxExpenseContinuingOperations", "법인세비용", 30.0, True)])
    assert _num(row["income_tax_expense"]) == Decimal(30)


def test_현금흐름_감가상각은_손익_감가상각_칸을_채우지_않는다(make_stage_tree, tmp_path: Path) -> None:
    _r, row = _tag_build(make_stage_tree, tmp_path, [
        _cf("ifrs-full_AdjustmentsForDepreciationExpense", "감가상각비", 25.0)])
    assert _num(row["cf_depreciation_ytd"]) == Decimal(25)
    assert row["depreciation"] is None


@pytest.mark.parametrize("lines, other, trade", [
    # '및기타' ID 가 붙었어도 이름이 순수 정의면 순수 칸이다
    ([_bs("ifrs-full_TradeAndOtherCurrentReceivables", "매출채권", 150.0)], None, 150),
    # 순수 ID 가 붙었어도 이름이 '및기타' 정의면 및기타 칸이다
    ([_bs("dart_ShortTermTradeReceivable", "매출채권 및 기타채권", 120.0)], 120, None),
    # 둘 다 있으면 각자
    ([_bs("ifrs-full_TradeAndOtherCurrentReceivables", "매출채권 및 기타채권", 150.0),
      _bs("dart_ShortTermTradeReceivable", "매출채권", 100.0)], 150, 100),
    # 기타 채권만 적은 줄은 어느 쪽도 아니다
    ([_bs("ifrs-full_TradeAndOtherCurrentReceivables", "미수금", 40.0)], None, None),
], ids=["및기타_ID_순수_이름", "순수_ID_및기타_이름", "둘_다", "기타_채권만"])
def test_매출채권_두_정의는_줄_이름으로_가른다(make_stage_tree, tmp_path: Path,
                                            lines: list[_TagLine], other: int | None,
                                            trade: int | None) -> None:
    _r, row = _tag_build(make_stage_tree, tmp_path, [_bs("ifrs-full_Assets", "자산총계", 1000.0), *lines])
    assert row["receivables"] == (None if other is None else Decimal(other))
    assert row["receivables_trade"] == (None if trade is None else Decimal(trade))


_ASSETS = _bs("ifrs-full_Assets", "자산총계", 1000.0)


@pytest.mark.parametrize("lines, total, basis", [
    # 재무상태표에 차입 · 사채 줄이 아예 없다 - 빚이 없는 것이라 0
    ([_ASSETS, _bs("ifrs-full_CashAndCashEquivalents", "현금및현금성자산", 100.0)], 0, "none_in_bs"),
    # 금액이 0 인 차입 줄만 있어도 0
    ([_ASSETS, _bs("ifrs-full_ShortTermBorrowings", "단기차입금", 0.0)], 0, "parts"),
    ([_ASSETS, _bs("ifrs-full_ShortTermBorrowings", "단기차입금", 100.0),
      _bs("dart_LongTermBorrowingsGross", "장기차입금", 200.0)], 300, "parts"),
    # 다섯 칸 밖의 차입 줄(유동성사채)이 있으면 합이 닫히지 않는다
    ([_ASSETS, _bs("ifrs-full_ShortTermBorrowings", "단기차입금", 100.0),
      _bs("ifrs-full_CurrentPortionOfBonds", "유동성사채", 50.0)], None, "unmapped"),
    # 같은 tier 에 값이 갈린 구성 칸은 비고 합도 비운다
    ([_ASSETS, _bs("ifrs-full_ShortTermBorrowings", "단기차입금", 100.0),
      _bs("ifrs-full_ShortTermBorrowings", "단기차입금", 70.0)], None, "unmapped"),
    # 전환사채 액면과 전환권조정 - 구성 칸은 액면만 실어 합이 부푼다
    ([_ASSETS, _bs("ifrs-full_ConvertibleBonds", "전환사채", 1000.0),
      _bs(_NONSTD, "전환권조정", -200.0, False)], None, "unmapped"),
    # 한 줄이 두 구성 칸에 함께 들어가면(단기 ID 에 장기 이름) 합이 그 줄을 두 번 센다
    ([_ASSETS, _bs("ifrs-full_ShortTermBorrowings", "장기차입금", 500.0)], None, "unmapped"),
    # 차입금을 묶어 적는 금융부채 줄 - 빚이 그 안에 있을 수 있어 0 도 합도 내지 않는다(법인 00159193 의 원천 모양)
    ([_ASSETS, _bs(_NONSTD, "단기금융부채", 400.0, False)], None, "unmapped"),
    ([_ASSETS, _bs("ifrs-full_ShortTermBorrowings", "단기차입금", 100.0),
      _bs(_NONSTD, "비유동금융부채", 300.0, False)], None, "unmapped"),
    # 비금융부채 · 당기손익 측정 금융부채는 빚 묶음이 아니다
    ([_ASSETS, _bs(_NONSTD, "기타비유동비금융부채", 50.0, False),
      _bs(_NONSTD, "당기손익-공정가치측정금융부채", 20.0, False)], 0, "none_in_bs"),
    # 기타금융부채 줄 혼자서는 보증금 · 미지급금이라 보고 0 을 둔다
    ([_ASSETS, _bs(_NONSTD, "기타유동금융부채", 50.0, False)], 0, "none_in_bs"),
    # 기타금융부채 줄에 차입 현금흐름이 함께 있으면 그 줄에 빚이 있다고 본다
    ([_ASSETS, _bs(_NONSTD, "기타유동금융부채", 50.0, False),
      _cf("dart_RepaymentsOfShortTermBorrowings", "단기차입금의 상환", -30.0)], None, "unmapped"),
    # 빚 줄이 없는데 빌린 돈이 들어왔고 기초 잔액을 모른다 - 0 이라 할 근거가 없다
    ([_ASSETS, _cf("dart_ProceedsFromShortTermBorrowings", "단기차입금의 차입", 100.0)], None, "unmapped"),
], ids=["차입_줄_없음", "0원_줄", "구성_합", "목록_밖_줄", "구성_모호", "전환권조정", "한_줄_두_칸",
        "묶음_줄만", "묶음_줄과_구성", "비금융_당기손익", "기타금융부채만", "기타금융부채_차입흐름", "차입흐름_기초모름"])
def test_차입금_합계는_줄이_없을_때만_0_이고_닫히지_않으면_비운다(
        make_stage_tree, tmp_path: Path, lines: list[_TagLine], total: int | None, basis: str) -> None:
    r, row = _tag_build(make_stage_tree, tmp_path, lines)
    assert row["borrowings_parts_sum"] == (None if total is None else Decimal(total))
    assert row["borrowings_parts_basis"] == basis
    assert _gate(r, "EG3_fin_std").metrics["n_by_borrowings_parts_basis"] == {basis: 1}


def test_유동성장기차입금_이름에_단기차입금_ID_가_붙으면_유동성장기_칸만_받는다(make_stage_tree,
                                                                       tmp_path: Path) -> None:
    """법인 01180118 의 2024 사업보고서 원천 모양 - 옛 규칙은 한 줄을 단기 · 유동성장기 두 칸에 실어 합이 두 배였다."""
    _r, row = _tag_build(make_stage_tree, tmp_path, [
        _ASSETS, _bs("ifrs-full_ShorttermBorrowings", "유동성장기차입금", 292.0)])
    assert row["borrowings_st"] is None
    assert _num(row["borrowings_lt_current"]) == Decimal(292)
    assert _num(row["borrowings_parts_sum"]) == Decimal(292)


def test_차입금_상환은_원본_부호_그대로_싣는다(make_stage_tree, tmp_path: Path) -> None:
    _r, row = _tag_build(make_stage_tree, tmp_path, [
        _cf("dart_RepaymentsOfShortTermBorrowings", "단기차입금의 상환", -30.0)])
    assert _num(row["st_borrow_repaid_ytd"]) == Decimal(-30)


def _two_years(make_stage_tree, tmp_path: Path, prev: list[_TagLine], cur: list[_TagLine],
               prev_filed: date = date(2023, 3, 30)) -> dict[str, object]:
    """법인 00000085 의 2022 · 2023 사업보고서(2022 판 접수일 `prev_filed`). 2023 산출 행을 돌려준다."""
    rc22, rc23 = f"{prev_filed:%Y%m%d}000085", "20240329000085"
    fin = [_fin_row("00000085", y, "11011", rc, sj=sj, account_id=aid, account_nm=nm, amount=amount,
                    ord_=i + 1, account_std=std)
           for y, rc, lines in (("2022", rc22, prev), ("2023", rc23, cur))
           for i, (sj, aid, nm, amount, std) in enumerate(lines)]
    r = _hand_build(make_stage_tree, tmp_path, [("00000085", "12")],
                    [(rc22, "00000085", "2022", "11011", prev_filed, date(2022, 12, 31), "11011"),
                     (rc23, "00000085", "2023", "11011", date(2024, 3, 29), date(2023, 12, 31), "11011")],
                    fin, (rc23, "period_end_basis", "document"))
    assert r.ok and r.out_dir is not None, [(g.name, g.status.value, g.detail) for g in r.gates]
    return {str(x["rcept_no"]): x for x in _rows(r.out_dir)}[rc23]


@pytest.mark.parametrize("repaid, total, basis", [
    (-100.0, 0, "none_in_bs"),         # 기초 100 을 다 갚았다 - 0 이 맞다
    (-30.0, None, "unmapped"),         # 70 이 남아야 하는데 차입 이름 줄이 없다
    (-91.0, 0, "none_in_bs"),          # 9 가 남는다 - 기초 + 유입의 10% 안
    (-89.0, None, "unmapped"),         # 11 이 남는다 - 10% 밖
    (-109.0, 0, "none_in_bs"),         # 9 를 더 갚았다 - 10% 안(반올림 · 이자 섞임)
    (-111.0, None, "unmapped"),        # 11 을 더 갚았다 - 기초 잔액과 맞지 않는다
    (-90.0, 0, "none_in_bs"),          # 정확히 10 이 남는다 - 경계는 안쪽이다
    (-110.0, 0, "none_in_bs"),         # 정확히 10 을 더 갚았다 - 경계는 안쪽이다
], ids=["다_갚음", "남음", "남음_10%_안", "남음_10%_밖", "더_갚음_10%_안", "더_갚음_10%_밖",
        "남음_정확히_10%", "더_갚음_정확히_10%"])
def test_빚_줄_없이_상환만_있으면_기초_잔액과_견줘_0_을_정한다(make_stage_tree, tmp_path: Path, repaid: float,
                                                          total: int | None, basis: str) -> None:
    row = _two_years(make_stage_tree, tmp_path,
                     [_ASSETS, _bs("ifrs-full_ShortTermBorrowings", "단기차입금", 100.0)],
                     [_ASSETS, _cf("dart_RepaymentsOfShortTermBorrowings", "단기차입금의 상환", repaid)])
    assert row["borrowings_parts_sum"] == (None if total is None else Decimal(total))
    assert row["borrowings_parts_basis"] == basis


def test_기초_잔액이_0_인데_상환만_있으면_0_이라_할_수_없다(make_stage_tree, tmp_path: Path) -> None:
    """기초 + 유입이 0 인데 갚은 돈이 있다 - 갚을 빚이 어딘가 있었다는 뜻이라 기초 잔액을 모르는 것과 같다."""
    row = _two_years(make_stage_tree, tmp_path,
                     [_ASSETS, _bs("ifrs-full_CashAndCashEquivalents", "현금및현금성자산", 100.0)],
                     [_ASSETS, _cf("dart_RepaymentsOfShortTermBorrowings", "단기차입금의 상환", -30.0)])
    assert row["borrowings_parts_sum"] is None
    assert row["borrowings_parts_basis"] == "unmapped"


def test_기초_잔액은_이_행보다_늦게_공개된_판이면_쓰지_않는다(make_stage_tree, tmp_path: Path) -> None:
    """2022 사업보고서의 고른 판이 2023 사업보고서보다 늦게 나왔다 - 그 잔액으로 0 을 정하면 그때 몰랐던 자료를 쓴다."""
    row = _two_years(make_stage_tree, tmp_path,
                     [_ASSETS, _bs("ifrs-full_ShortTermBorrowings", "단기차입금", 100.0)],
                     [_ASSETS, _cf("dart_RepaymentsOfShortTermBorrowings", "단기차입금의 상환", -100.0)],
                     prev_filed=date(2024, 4, 15))
    assert row["borrowings_parts_sum"] is None
    assert row["borrowings_parts_basis"] == "unmapped"


_LIAB = _bs("ifrs-full_Liabilities", "부채총계", 1000.0)


@pytest.mark.parametrize("lines, total, basis", [
    # 이름에 '차입' 이 없는 유동성장기부채 줄(표준계정코드 미사용)도 유동성장기 칸이다
    ([_ASSETS, _bs("ifrs-full_ShortTermBorrowings", "단기차입금", 100.0),
      _bs(_NONSTD, "유동성장기부채", 80.0, False)], 180, "parts"),
    # 유동성장기차입금 줄과 함께 있으면 한쪽이 다른 쪽을 품는지 가를 수 없다
    ([_ASSETS, _bs("ifrs-full_CurrentPortionOfLongtermBorrowings", "유동성장기차입금", 100.0),
      _bs(_NONSTD, "유동성장기부채", 80.0, False)], None, "unmapped"),
    # 칸의 토큰에 걸린 줄을 어느 칸도 고르지 않았다(높은 tier 가 다른 전환사채 줄을 골랐다)
    ([_ASSETS, _bs("ifrs-full_ConvertibleBonds", "전환사채", 100.0),
      _bs(_NONSTD, "전환사채", 50.0, False)], None, "unmapped"),
    # 회생채무 · 금융상품부채는 차입 낱말이 없어도 빚을 묶은 줄이다
    ([_ASSETS, _bs(_NONSTD, "비유동성회생채무", 300.0, False)], None, "unmapped"),
    ([_ASSETS, _bs(_NONSTD, "당기금융상품부채", 300.0, False)], None, "unmapped"),
    # 빚 줄이 없는데 이자를 부채총계의 1% 넘게 냈고 리스로 설명되지 않는다
    ([_ASSETS, _LIAB, _cf("ifrs-full_InterestPaidClassifiedAsOperatingActivities", "이자의 지급", -50.0)],
     None, "unmapped"),
    # 같은 이자라도 리스부채가 크면(이자 / 리스 10% 이하) 리스 이자로 보고 0 이다
    ([_ASSETS, _LIAB, _bs("ifrs-full_NoncurrentLeaseLiabilities", "리스부채", 600.0),
      _cf("ifrs-full_InterestPaidClassifiedAsOperatingActivities", "이자의 지급", -50.0)], 0, "none_in_bs"),
], ids=["유동성장기부채", "유동성장기_두_줄", "고르지_않은_줄", "회생채무", "금융상품부채", "이자_큼", "리스_이자"])
def test_차입금_합계에서_조용히_빠지는_빚_줄은_없다(make_stage_tree, tmp_path: Path, lines: list[_TagLine],
                                              total: int | None, basis: str) -> None:
    _r, row = _tag_build(make_stage_tree, tmp_path, lines)
    assert row["borrowings_parts_sum"] == (None if total is None else Decimal(total))
    assert row["borrowings_parts_basis"] == basis


@pytest.mark.parametrize("aid, nm", [
    ("dart_RepaymentsOfLongTermBorrowings", "유동성장기차입금의 상환"),
    ("dart_RepaymentsOfShortTermBorrowings", "유동성장기부채의 상환"),
    ("dart_RepaymentsOfBonds", "유동성장기부채의 감소"),
    ("dart_RepaymentsOfLongTermBorrowings", "유동성장기부채의상환"),
])
def test_유동성장기_상환_줄은_새_칸에만_들어간다(make_stage_tree, tmp_path: Path, aid: str, nm: str) -> None:
    r, row = _tag_build(make_stage_tree, tmp_path, [
        _cf("dart_RepaymentsOfLongTermBorrowings", "장기차입금의 상환", -60.0),
        _cf("dart_RepaymentsOfShortTermBorrowings", "단기차입금의 상환", -10.0),
        _cf("dart_RepaymentsOfBonds", "사채의 상환", -5.0),
        _cf(aid, nm, -40.0)])
    assert _num(row["lt_current_repaid_ytd"]) == Decimal(-40)
    assert _num(row["lt_borrow_repaid_ytd"]) == Decimal(-60)
    assert _num(row["st_borrow_repaid_ytd"]) == Decimal(-10)
    assert _num(row["bonds_repaid_ytd"]) == Decimal(-5)
    assert _gate(r, "EG3_fin_std").metrics["n_lt_current_line_unpicked"] == 0


def test_전환사채_발행_줄은_사채_발행_칸에_넣지_않는다(make_stage_tree, tmp_path: Path) -> None:
    r, row = _tag_build(make_stage_tree, tmp_path, [
        _cf("dart_ProceedsFromBonds", "전환사채의 발행", 500.0)])
    assert row["bonds_proceeds_ytd"] is None
    assert _gate(r, "EG3_fin_std").metrics["n_cf_cb_only"] == 1


def _cf_year(make_stage_tree, tmp_path: Path, q3: float, annual: float,
             annual_start: date = date(2025, 1, 1)) -> dict[str, object]:
    """2025 회계연도 3분기 보고서(9개월 누계 `q3`)와 사업보고서(누계 `annual`, 기간 시작 `annual_start`)의
    현금흐름 감가상각 · 영업현금 줄. 사업보고서 산출 행을 돌려준다."""
    reports = [(rc_no, _FY_CORP, "2025", reprt, filed, pt, ac)
               for reprt, (rc_no, filed, pt, ac) in _FY_REPORTS.items() if reprt in ("11014", "11011")]
    fin = [_fin_row(_FY_CORP, "2025", reprt, rcept, sj="CF", account_id=aid, account_nm=nm,
                    amount=amount, ord_=i + 1)
           for reprt, rcept, ytd in (("11014", reports[0][0], q3), ("11011", _FY_ANNUAL, annual))
           for i, (aid, nm, amount) in enumerate((
               ("ifrs-full_AdjustmentsForDepreciationExpense", "감가상각비", ytd),
               ("ifrs-full_CashFlowsFromUsedInOperatingActivities", "영업활동현금흐름", 4 * ytd)))]
    r = _hand_build(make_stage_tree, tmp_path, [(_FY_CORP, "12")], reports, fin,
                    (reports[0][0], "period_end_basis", "document"),
                    period_from={_FY_ANNUAL: annual_start})
    assert r.ok and r.out_dir is not None, [(g.name, g.status.value, g.detail) for g in r.gates]
    return {str(x["rcept_no"]): x for x in _rows(r.out_dir)}[_FY_ANNUAL]


def test_현금흐름_새_칸도_누계와_분기_차분을_함께_싣는다(make_stage_tree, tmp_path: Path) -> None:
    annual = _cf_year(make_stage_tree, tmp_path, 10.0, 25.0)
    assert _num(annual["cf_depreciation_ytd"]) == Decimal(25)
    assert _num(annual["cf_depreciation_q"]) == Decimal(15)
    assert _num(annual["cf_operating_q"]) == Decimal(60)


def test_직전_보고서_기간_말_뒤에_시작한_짧은_사업보고서는_현금흐름_분기_차분을_만들지_않는다(
        make_stage_tree, tmp_path: Path) -> None:
    """법인 00125150 의 2020 사업보고서 모양(11-01 ~ 12-31 두 달) - 옛 규칙은 앞 회계연도 3분기 누계를 빼
    두 달 누계 25 에서 9개월 누계 10 을 뺀 15 를 4분기 값으로 실었다."""
    annual = _cf_year(make_stage_tree, tmp_path, 10.0, 25.0, annual_start=date(2025, 11, 1))
    assert _num(annual["cf_depreciation_ytd"]) == Decimal(25)
    assert annual["cf_depreciation_q"] is None
    assert annual["cf_operating_q"] is None


def test_부정_차입금_합계가_근거와_어긋나면_EG3_가_잡는다(make_stage_tree, tmp_path: Path) -> None:
    r, _row = _tag_build(make_stage_tree, tmp_path, [
        _ASSETS, _bs("ifrs-full_ShortTermBorrowings", "단기차입금", 100.0)])
    assert _eg3_on(tmp_path, r, "CAST(NULL AS DECIMAL(38,4)) AS borrowings_parts_sum").metrics[
        "n_borrowings_parts_basis_conflict"] == 1
    assert _eg3_on(tmp_path, r, "'parts_x' AS borrowings_parts_basis").metrics[
        "n_borrowings_parts_basis_outside_vocab"] == 1


def test_직전_판에_없던_새_칸은_커버리지_낙폭_판정에서_빠진다(make_stage_tree, tmp_path: Path) -> None:
    """e1.45.0 첫 판 - 직전 판의 EG8 기록에는 새 칸이 없다. 새 칸이 다 비어도(이 은행 표본은 새 칸 줄이 없다)
    판정하지 않는다."""
    corps, reports, fin = _banking_tree(_BANKING_N)
    _previous_coverage(tmp_path / "equity", {
        _BANKING_GROUP: {"n_expected": _BANKING_N, "n_adopted": _BANKING_N,
                         "metrics": {"revenue": {"n_valid": _BANKING_N, "ratio": 1.0}}}})
    r = _hand_build(make_stage_tree, tmp_path, corps, reports, fin,
                    (reports[0][0], "revenue_basis", "banking_gross"))
    assert r.ok, [(g.name, g.status.value, g.detail) for g in r.gates]
    g = _gate(r, "EG8_fin_std")
    assert g.metrics["coverage_compared"] is True
    assert g.metrics["coverage_fail"] == [] and g.metrics["coverage_warn"] == []
    assert g.metrics["coverage_by_group"][_BANKING_GROUP]["metrics"]["ppe"] == {"n_valid": 0, "ratio": 0.0}


def test_차입금_구성_칸_목록은_sql_과_같다() -> None:
    """`.sql` 의 구성 칸 목록(`borrow_line` 토큰 대조 · 모호 표식)이 `BORROWINGS_PARTS` 와 어긋나면 합계 근거가 틀린다."""
    sql = rules_s12.SQL_PATH.read_text(encoding="utf-8")
    parts = ", ".join(f"'{m}'" for m in rules_s12.BORROWINGS_PARTS)
    assert f"a.metric IN ({parts})" in sql
    assert sql.count(parts) == 2


def _cf_pair(make_stage_tree, tmp_path: Path, lines: list[tuple[str, str | tuple[str, str], float, float]]
             ) -> tuple[build.BuildResult, dict[str, object]]:
    """2025 회계연도 3분기 보고서와 사업보고서의 현금흐름 줄 `(계정 ID, 이름, 9개월 누계, 연간 누계)`. 이름이 짝이면
    (3분기 이름, 사업보고서 이름)이다. (빌드 결과, 사업보고서 행)."""
    reports = [(rc_no, _FY_CORP, "2025", reprt, filed, pt, ac)
               for reprt, (rc_no, filed, pt, ac) in _FY_REPORTS.items() if reprt in ("11014", "11011")]
    fin = [_fin_row(_FY_CORP, "2025", reprt, rcept, sj="CF", account_id=aid,
                    account_nm=nm if isinstance(nm, str) else nm[reprt == "11011"],
                    amount=q3 if reprt == "11014" else annual, ord_=i + 1)
           for reprt, rcept in (("11014", reports[0][0]), ("11011", _FY_ANNUAL))
           for i, (aid, nm, q3, annual) in enumerate(lines)]
    r = _hand_build(make_stage_tree, tmp_path, [(_FY_CORP, "12")], reports, fin,
                    (reports[0][0], "period_end_basis", "document"))
    assert r.ok and r.out_dir is not None, [(g.name, g.status.value, g.detail) for g in r.gates]
    return r, {str(x["rcept_no"]): x for x in _rows(r.out_dir)}[_FY_ANNUAL]


def test_분기_현금흐름_새_칸은_부호가_바뀌거나_한_방향_누계가_줄면_비운다(make_stage_tree, tmp_path: Path) -> None:
    """법인 00138279 2025 사업보고서 모양 - 3분기 누계는 이자 지급을 음수, 사업보고서는 양수로 적어 4분기 이자가 두 값의 합으로
    부풀었다. 기존 4칸(영업현금 등)은 그대로 둔다."""
    r, row = _cf_pair(make_stage_tree, tmp_path, [
        ("ifrs-full_InterestPaidClassifiedAsOperatingActivities", "이자의 지급", -10.0, 25.0),
        ("ifrs-full_ProceedsFromSalesOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
         "유형자산의 처분", 50.0, 30.0),
        ("ifrs-full_IncomeTaxesPaidRefundClassifiedAsOperatingActivities", "법인세의 납부", -50.0, -30.0),
        ("ifrs-full_PaymentsOfLeaseLiabilitiesClassifiedAsFinancingActivities", "리스부채의 상환", -10.0, -25.0),
        ("ifrs-full_CashFlowsFromUsedInOperatingActivities", "영업활동현금흐름", -10.0, 30.0)])
    assert row["interest_paid_q"] is None
    assert row["ppe_disposal_q"] is None
    assert _num(row["income_tax_paid_q"]) == Decimal(20)    # 환급이 있어 누계가 줄어도 둔다
    assert _num(row["lease_paid_q"]) == Decimal(-15)
    assert _num(row["cf_operating_q"]) == Decimal(40)
    nulled = _gate(r, "EG3_fin_std").metrics["n_cf_q_guard_nulled"]
    assert {k: n for k, n in nulled.items() if n} == {"interest_paid_q": 1, "ppe_disposal_q": 1}
    assert set(nulled) == {m.removesuffix("_ytd") + "_q" for m in rules_s12.CF_Q_SIGN_GUARDED}


def test_분기_현금흐름_새_칸은_앞뒤_보고서가_뜻이_다른_줄을_고르면_비운다(make_stage_tree, tmp_path: Path) -> None:
    """법인 00176914 2018 사업보고서 모양 - 3분기는 '단기차입금의증가', 사업보고서는 구분 없는 '차입금의증가' 를 골라 4분기 단기
    차입이 연간 전체 차입으로 부풀었다. '사채의상환' 과 '유동성사채의상환', '법인세의납부' 와 '법인세의납부및환급' 은 같은 뜻이라 둔다."""
    r, row = _cf_pair(make_stage_tree, tmp_path, [
        ("dart_ProceedsFromShortTermBorrowings", ("단기차입금의증가", "차입금의증가"), 37.0, 5172.0),
        ("ifrs-full_RepaymentsOfBonds", ("사채의상환", "유동성사채의상환"), -10.0, -30.0),
        ("ifrs-full_IncomeTaxesPaidRefundClassifiedAsOperatingActivities", ("법인세의납부", "법인세의납부및환급"),
         -50.0, -80.0)])
    assert _num(row["st_borrow_proceeds_ytd"]) == Decimal(5172)
    assert row["st_borrow_proceeds_q"] is None
    assert _num(row["bonds_repaid_q"]) == Decimal(-20)
    assert _num(row["income_tax_paid_q"]) == Decimal(-30)
    g = _gate(r, "EG3_fin_std").metrics
    assert {k: n for k, n in g["n_cf_q_line_changed"].items() if n} == {"st_borrow_proceeds_q": 1}
    assert not any(g["n_cf_q_guard_nulled"].values())


def test_분기_현금흐름_가드_칸_목록은_sql_과_같다() -> None:
    """`.sql` 의 `cfq` 가 비우는 칸 목록이 `CF_Q_SIGN_GUARDED` · `CF_Q_ONE_WAY` 와 어긋나면 EG3 기록과 칸 설명이 틀린다."""
    sql = " ".join(rules_s12.SQL_PATH.read_text(encoding="utf-8").split())
    for cols in (rules_s12.CF_Q_SIGN_GUARDED, rules_s12.CF_Q_ONE_WAY):
        assert "s.metric IN (" + ", ".join(f"'{m}'" for m in cols) + ")" in sql
    assert rules_s12.CF_Q_SIGN_GUARDED == rules_s12.CF_ACCOUNTS[4:]
    assert "[" + ", ".join(f"'{w}'" for w in rules_s12.CF_Q_MEANING_WORDS) + "]" in sql


@pytest.mark.parametrize("lines, sga", [
    # '판매비' · '관리비' 를 두 줄로 적은 회사 - 판관비 ID 가 붙은 '판매비' 한 줄만 받으면 판관비가 작게 나온다(법인 00126937 2019)
    ([("IS", "dart_TotalSellingGeneralAdministrativeExpenses", "판매비", 642.0, True),
      ("IS", _NONSTD, "관리비", 212.0, False)], None),
    ([("IS", "dart_TotalSellingGeneralAdministrativeExpenses", "영업비용", 900.0, True)], None),
    # 뜻이 같은 이름은 ID 가 없어도 받는다
    ([("IS", _NONSTD, "판매관리비", 300.0, False)], 300),
    ([("IS", "dart_TotalSellingGeneralAdministrativeExpenses", "판매비와관리비", 854.0, True)], 854),
], ids=["판매비_한_줄", "영업비용", "판매관리비_이름", "판매비와관리비"])
def test_판관비_일부만_적은_줄은_판관비로_받지_않는다(make_stage_tree, tmp_path: Path, lines: list[_TagLine],
                                                  sga: int | None) -> None:
    _r, row = _tag_build(make_stage_tree, tmp_path, [_ASSETS, *lines])
    assert row["sga"] == (None if sga is None else Decimal(sga))


@pytest.mark.parametrize("nm, taken", [
    ("우선주기본및희석주당이익", False),
    ("중단영업기본및희석주당이익(손실)", False),
    ("희석주당계속영업이익", False),
    ("기본주당순이익", False),
    # 계속사업 · 계속희석 · 희석주당계속 표기와 '증단' 오타도 한쪽만의 주당이익이다
    ("계속사업주당이익(손실)", False),
    ("계속희석주당이익(손실)", False),
    ("희석주당계속사업순이익(손실)", False),
    ("기본및희석주당증단사업순이익(손실)", False),
    # '의석' 은 희석의 오타다(법인 00977650 2017 1분기)
    ("기본및의석주당손실", True),
    ("계속영업및중단영업희석주당이익", True),
    ("기본및희석주당이익", True),
    ("보통주희석주당이익(손실)", True),
])
def test_희석주당이익은_보통주_전체_희석_줄만_받는다(make_stage_tree, tmp_path: Path, nm: str, taken: bool) -> None:
    _r, row = _tag_build(make_stage_tree, tmp_path, [("IS", "ifrs-full_DilutedEarningsLossPerShare", nm, 120.0, True)])
    assert row["eps_diluted"] == (Decimal(120) if taken else None)


def test_결손금_이름_줄의_양수는_비운다(make_stage_tree, tmp_path: Path) -> None:
    """부호를 잘못 적었는지 이름이 틀렸는지 가를 수 없다 - 뒤집지 않는다."""
    _r, row = _tag_build(make_stage_tree, tmp_path, [
        _ASSETS, _bs("ifrs-full_RetainedEarnings", "결손금", 500.0)])
    assert row["retained_earnings"] is None


@pytest.mark.parametrize("lines, total, basis", [
    # 차입 ID 가 붙었어도 이름에 빚 낱말이 없는 줄은 구성 칸이 아니다
    ([_ASSETS, _bs("ifrs-full_CurrentPortionOfLongtermBorrowings", "초과청구공사", 300.0)], 0, "none_in_bs"),
    ([_ASSETS, _bs("ifrs-full_ShortTermBorrowings", "단기차입금", 100.0),
      _bs("dart_LongTermBorrowingsGross", "리스부채", 50.0)], 100, "parts"),
    # 오타는 받는다
    ([_ASSETS, _bs("ifrs-full_ShorttermBorrowings", "단기차임금", 100.0)], 100, "parts"),
    # '장기부채' · '단기부채' 낱말 줄을 구성 칸이 받지 않았으면 조용히 빠뜨리지 않는다
    ([_ASSETS, _bs("ifrs-full_ShortTermBorrowings", "단기차입금", 100.0),
      _bs(_NONSTD, "9.유동성장기부채", 80.0, False)], None, "unmapped"),
    ([_ASSETS, _bs(_NONSTD, "단기부채", 80.0, False)], None, "unmapped"),
    # '기타장기채무' 는 기타 지급채무다 - 빚 낱말 줄이 아니다
    ([_ASSETS, _bs("dart_LongTermTradeAndOtherNonCurrentPayables", "기타장기채무", 80.0)], 0, "none_in_bs"),
    # 음수 구성 칸(현재가치할인차금 ID, 법인 00146232 2023 모양)과 부채총계를 넘는 합(법인 00392691 2017 1분기 모양)
    ([_ASSETS, _LIAB, _bs("ifrs-full_CurrentPortionOfLongtermBorrowings", "유동성장기차입금", -79.0),
      _bs("dart_LongTermBorrowingsGross", "장기차입금", 100.0)], None, "unmapped"),
    ([_ASSETS, _LIAB, _bs("dart_BondsIssued", "사채", 600.0),
      _bs("ifrs-full_ConvertibleBonds", "전환사채", 600.0)], None, "unmapped"),
    # 은행 · 보험 - 예수부채 · 보험계약부채가 있으면 차입 이름 줄이 없어도 0 이 아니다
    ([_ASSETS, _bs(_NONSTD, "예수부채", 500.0, False)], None, "unmapped"),
    # 차입 ID 가 붙었는데 빚 낱말이 없어 빠진 줄도 '유동성' · '금융부채' 가 들면 빚일 수 있다(법인 01274329 2026 반기 · 00561866 2018 반기)
    ([_ASSETS, _bs("ifrs-full_ShortTermBorrowings", "단기차입금", 100.0),
      _bs("ifrs-full_CurrentPortionOfLongtermBorrowings", "유동성대체", 22.0)], None, "unmapped"),
    ([_ASSETS, _bs("ifrs-full_CurrentPortionOfLongtermBorrowings", "유동성장기기타금융부채", 55.0)], None, "unmapped"),
    ([_ASSETS, _bs("ifrs-full_ShortTermBorrowings", "단기차입금", 100.0),
      _bs("ifrs-full_CurrentPortionOfLongtermBorrowings", "유동성리스부채", 22.0)], 100, "parts"),
], ids=["빚_아닌_줄", "리스_ID_오기", "오타", "번호_붙은_유동성장기부채", "단기부채", "기타장기채무", "음수_칸", "부채총계_초과", "예수부채",
        "유동성대체", "유동성장기기타금융부채", "유동성리스부채"])
def test_차입금_합계는_빚_낱말과_크기로_구성_줄을_거른다(make_stage_tree, tmp_path: Path, lines: list[_TagLine],
                                                     total: int | None, basis: str) -> None:
    _r, row = _tag_build(make_stage_tree, tmp_path, lines)
    assert row["borrowings_parts_sum"] == (None if total is None else Decimal(total))
    assert row["borrowings_parts_basis"] == basis


def test_EG3_가_음수_구성_칸과_부채총계_초과_합을_센다(make_stage_tree, tmp_path: Path) -> None:
    r, _row = _tag_build(make_stage_tree, tmp_path, [
        _ASSETS, _LIAB, _bs("ifrs-full_CurrentPortionOfLongtermBorrowings", "유동성장기차입금", -79.0)])
    assert _gate(r, "EG3_fin_std").metrics["n_borrowings_parts_bad_sum"] == 1


def test_상환전환우선주_부채만_있으면_0_이고_EG3_가_센다(make_stage_tree, tmp_path: Path) -> None:
    """합계는 차입금 · 사채 · 전환사채다 - 상환전환우선주부채는 넣지 않고 그런 0 의 수를 남긴다."""
    r, row = _tag_build(make_stage_tree, tmp_path, [_ASSETS, _bs(_NONSTD, "상환전환우선주부채", 300.0, False)])
    assert row["borrowings_parts_sum"] == Decimal(0)
    assert row["borrowings_parts_basis"] == "none_in_bs"
    assert _gate(r, "EG3_fin_std").metrics["n_none_in_bs_preferred_liab_line"] == 1


def test_기타금융부채와_리스로_설명_안_되는_이자는_아니어도_부채총계_1퍼센트_넘는_이자면_비운다(
        make_stage_tree, tmp_path: Path) -> None:
    """리스부채가 커서 이자 / 리스 규칙은 0 을 허락하지만, 기타금융부채 줄이 있고 이자가 부채총계의 1% 를 넘으면 빚이 그 줄에
    있을 수 있다(`fin_std.sql` 의 기타금융부채 갈래)."""
    _r, row = _tag_build(make_stage_tree, tmp_path, [
        _ASSETS, _LIAB, _bs(_NONSTD, "기타유동금융부채", 50.0, False),
        _bs("ifrs-full_NoncurrentLeaseLiabilities", "리스부채", 600.0),
        _cf("ifrs-full_InterestPaidClassifiedAsOperatingActivities", "이자의 지급", -50.0)])
    assert row["borrowings_parts_sum"] is None
    assert row["borrowings_parts_basis"] == "unmapped"


def test_값이_갈려_비운_구성_칸이_있으면_다른_칸이_같은_금액이어도_합을_비운다(make_stage_tree, tmp_path: Path) -> None:
    """단기차입금 두 줄(100 · 70)이 갈려 단기 칸이 비었다. 같은 금액이 장기 · 사채 칸에 있어 '고르지 않은 줄' 검사로는
    걸리지 않는다 - 모호 표식만이 합(170)을 막는다."""
    _r, row = _tag_build(make_stage_tree, tmp_path, [
        _ASSETS, _bs("ifrs-full_ShortTermBorrowings", "단기차입금", 100.0),
        _bs("ifrs-full_ShortTermBorrowings", "단기차입금", 70.0),
        _bs("dart_LongTermBorrowingsGross", "장기차입금", 100.0), _bs("dart_BondsIssued", "사채", 70.0)])
    assert row["borrowings_st"] is None
    assert row["borrowings_parts_sum"] is None
    assert row["borrowings_parts_basis"] == "unmapped"


def test_차입_흐름이_있던_0_은_다음_해의_기초_잔액이_아니다(make_stage_tree, tmp_path: Path) -> None:
    """앞 해도 빚 줄 없이 빌리고 갚았다 - 그해 기말 잔액은 기초를 몰라 0 이라 할 수 없다. 그 0 을 기초로 쓰면 이번 해 0 이
    근거 없이 선다."""
    row = _two_years(make_stage_tree, tmp_path,
                     [_ASSETS, _cf("dart_ProceedsFromShortTermBorrowings", "단기차입금의 차입", 100.0),
                      _cf("dart_RepaymentsOfShortTermBorrowings", "단기차입금의 상환", -100.0)],
                     [_ASSETS, _cf("dart_ProceedsFromShortTermBorrowings", "단기차입금의 차입", 10.0),
                      _cf("dart_RepaymentsOfShortTermBorrowings", "단기차입금의 상환", -10.0)])
    assert row["borrowings_parts_sum"] is None
    assert row["borrowings_parts_basis"] == "unmapped"


# ── 순이익 이름 폴백 (N-124) ─────────────────────────────────────────────────
_NI_ASSETS = ("BS", "ifrs-full_Assets", "자산총계", 1000.0, True)


@pytest.mark.parametrize("lines, expect", [
    # 표준 태그 없이 기간 · 연결 · 꼴 · 번호를 바꿔 적은 순이익 줄(현대차 '연결분기순이익' 같은 꼴)
    ([("IS", _NONSTD, "연결당기순이익(손실)", 70.0, False)], 70),
    ([("CIS", _NONSTD, "XI. 당기순이익(손실)", 70.0, False)], 70),
    ([("IS", _NONSTD, "당기연결순손실", -70.0, False)], -70),
    ([("IS", "ifrs-full_ProfitLossFromContinuingOperations", "당기순손익", 70.0, True)], 70),
    # 이름이 '순손실' 로 끝나는 줄의 양수는 손실을 크기로 적은 것이다(법인 00753643 2015 모양) - 뒤집지 않고 비운다
    ([("IS", _NONSTD, "당기순손실", 70.0, False)], None),
    ([("IS", _NONSTD, "분기연결순손실.", 70.0, False)], None),       # 끝 점 꼴도 같다(리뷰)
    # 지배 몫 · 계속영업 · 포괄손익 이름은 순이익이 아니다
    ([("IS", _NONSTD, "지배기업소유주지분당기순이익", 70.0, False)], None),
    ([("IS", _NONSTD, "계속영업당기순이익", 70.0, False)], None),
    ([("CIS", _NONSTD, "당기총포괄이익", 70.0, False)], None),
    # 손익표에 걸린 줄의 값이 갈리면 고르지 않는다
    ([("IS", _NONSTD, "당기순이익(손실)", 70.0, False), ("IS", _NONSTD, "연결당기순이익", 60.0, False)], None),
    # 표준 태그 줄이 있으면 이름 줄은 보지 않는다
    ([("IS", "ifrs-full_ProfitLoss", "당기순이익", 80.0, True), ("IS", _NONSTD, "연결당기순손익", 70.0, False)], 80),
], ids=["연결_손실꼴", "번호", "연결이_가운데", "계속영업_태그", "양수_순손실", "양수_순손실_끝점", "지배_몫", "계속영업_이름", "포괄손익",
        "값이_갈림", "태그_우선"])
def test_순이익은_표준_태그가_없으면_펼친_이름_목록에서_한_값일_때만_받는다(
        make_stage_tree, tmp_path: Path, lines: list[_TagLine], expect: int | None) -> None:
    _r, row = _tag_build(make_stage_tree, tmp_path, [_NI_ASSETS, *lines])
    assert row["net_income"] == (None if expect is None else Decimal(expect))


def test_EG3_가_순이익이_빈_행에_남은_순이익_꼴_줄을_센다(make_stage_tree, tmp_path: Path) -> None:
    """목록에 없는 새 꼴(오타 '당시순이익')은 채우지 않고 기록형 지표가 센다. 지배 몫 줄은 세지 않는다."""
    r, row = _tag_build(make_stage_tree, tmp_path, [
        _NI_ASSETS, ("IS", _NONSTD, "당시순이익(손실)", 70.0, False),
        ("IS", _NONSTD, "지배기업소유주지분순이익", 70.0, False)])
    assert row["net_income"] is None
    assert _gate(r, "EG3_fin_std").metrics["n_net_income_null_named_line"] == 1
