"""S12 재무 PIT 슬라이스 — `fin_std` (DESIGN v1.2 §4-4 · GATES v1.0 §3-⑫ · WORKFLOW §3-4).

grain (`corp_code`, `period_end`, `report_code`, `fs_div`, `vintage_kind`) · receipt_axis ·
원천 `stg_fin`(long) + `stg_doc_meta`(기간 정본) + `stg_disclosure`(접수일) + S11
`disclosure_version`(무매칭 비대칭 게이트) + `corp`(`fiscal_month` 검산·후보 규칙).

**계정 대응표는 `src/fin_map.py` 가 정본**이다 — 여기서 import 해서 쓰고 베끼지 않는다. `.sql` 의
`_acct` VALUES 블록은 `acct_values_sql()` 이 만든 문자열을 **그대로** 담고 tests 가 대조한다
(S05 종류 어휘 대응표와 같은 규약). fin_map 21 계정에 DESIGN §4-4 의 추가 3
(`depreciation`·`borrowings`·`interest_expense`)을 더해 **24 계정**이고, `gross_profit` 은
fin_map 에 이미 있으므로 새 계정이 아니라 FIELD_MAP §3 의 판정(미지원 → 지원)만 바뀐다.

**기간 정본**: `period_end` = `stg_doc_meta.period_to`(main 멤버), `report_code` = `doc_acode`.
`doc_acode` 는 1분기와 3분기를 **둘 다 11013** 으로 적으므로 `period_from → period_to` 개월 수로
가른다(3개월 → 11013 · 9개월 → 11014). 그 판에 문서가 없으면 같은 정정 사슬(`disclosure_version`
링크)의 최신 문서로 잇고(e1.25.0), 사슬에도 없으면 후보 규칙(`corp.fiscal_month` 말일을
보고서 종류만큼 당긴 두 후보 × `bsns_year`·`bsns_year+1`, 접수일까지 0~`period_end_lag_max_days`
일)으로 채우고 `period_end_basis='inferred'`; 후보가 0 개거나 2 개면 `period_unresolved` 격리.

**기간 어휘**: 손익(IS·CIS)의 `thstrm_amount` 는 분기 보고서에서 **당분기 3개월**, 사업보고서에서
12개월이다(DEFECT-C02, STAGE_SPEC §2-7). 4분기 값은 원장에 없으므로 `<계정>_q4_derived` =
사업보고서 − 같은 회계연도 3분기 보고서의 9개월 누계(`thstrm_add_amount`, 3개월 값을 고른 그 줄들 — e1.32.0
연구 DB S1-d)로 만들고 1Q·2Q·3Q **셋 중 하나라도 없으면 NULL**(부분합 금지). 1~3분기 '3개월' 칸을 더하던 옛 식은
3분기가 재분류로 다시 적은 9개월과 기준이 섞였다. 연간과 3분기의 매출 기준이 다르면 매출 4분기만, 같은데 매출
4분기 < 0 이면 손익 4분기 전부를 비우고 `q4_derived_basis`(`Q4_DERIVED_BASIS_VOCAB`)가 사유를 남긴다. 반기·3분기
'3개월' 칸이 누계인 분기 행은 `flow_3m_is_ytd` 가 표시한다(값은 고치지 않는다 — `v_fin_latest` 가 그 분기를 품은
TTM 을 비운다). 현금흐름은
연초누계라 `_ytd` 를 그대로 싣고 `_q` = 자기 누계 − 직전 보고서 누계(1분기는 누계 = 분기).
두 파생 블록은 각각 `q4_derived_available_date`·`q4_derived_n_rows`,
`cf_q_available_date`·`cf_q_n_rows` 를 동반한다(DESIGN §3 파생 컬럼 규약).

**판본**: 4A 는 DART API 가 주는 최신 판본만 있으므로 `vintage_kind='api_restated'` 한 종류이고
`restated_unknown=true` 다. 원본·정정 판본은 4C(S14, 문서층 P2 `stg_fin_asreported`) 몫이다.
API 는 정정이 있으면 정정본의 `rcept_no` 를 돌려주므로 `available_date` = 그 접수일이고
`rcept_dt − period_end` 가 1년을 넘는 행이 실제로 있다(절단본 최대 445일). 단 그 판이 정정이고 원장
(`stg_fin`)에 남은 원본 판의 네 표(BS·IS·CIS·CF) 줄이 정정 판 줄과 다중집합으로 같으면 그 값은 원본
접수일에 이미 공개됐으므로 공개일은 원본 접수일이다(e1.32.0 연구 DB S1-b — 그 행은
`available_date < rcept_dt`. 링크·첫 장 원본 제출일 확인은 그대로). 원본 줄이 없으면(백필 구간 —
API 가 최신 정정본 하나만 줬다) 증거가 없으므로 정정일이다. 09-30 e1.22.0 은 정정 첫 장 항목 낱말
(`disclosure_version.corr_has_fin_item`)로 판정했는데, 낱말이 놓친 정정이 정정일보다 최대 1,765일
일찍 보였다(디와이에이 2026 반기 ×1000). 낱말은 이제 fin_std 가 읽지 않는다.
일일 수집은 같은 (corp, bsns_year, reprt_code, fs_div) 에 원본 뒤에 정정을 덧붙이므로 그룹의
판본은 **최신 접수(max `rcept_no`)** 하나다(G-21, N-25 Q2 — 백필 구간과 같은 '최신 판본 값 +
그 판의 공개일'). 그룹은 그 요청 키에 **보고서 기간**(`disclosure_version.period_label` — 공시 보고서명 끝
'(YYYY.MM)')을 더한 것이다(e1.36.0 · N-74): 결산 주기가 6개월 · 3개월인 법인(리츠)과 결산기를 바꾼 법인은 한 해에
같은 종류의 정기보고서를 두 번 이상 내 요청 키가 겹치고, 기간 축이 없으면 뒤 보고서가 들어온 날 앞 보고서 행이
사라진다. 원본과 정정은 기간 표기가 같아 한 그룹이다. 공개일의 날짜 원천은 stage 공개일 `stg_disclosure.available_date`(원천 rcept_dt
와 접수번호 날짜 중 늦은 쪽 — J-41 재제출본은 `available_date > rcept_dt`)이고 `rcept_dt` 는
원천 그대로 기간 판정 축이다.

**매출 기준 두 축**: `revenue_basis` 는 그 행의 매출이 어느 규칙에서 나왔는지를,
`revenue_basis_prev` 는 **직전 회계연도 같은 보고서**(`bsns_year` − 1 · 같은 `report_code`·
`fs_div`)가 어느 규칙이었는지를 남긴다.
한 법인 안에서 기준이 바뀌면 매출 시계열이 끊겨 가짜 성장률이 난다 — 삼성카드 2024
`standard` 4.38조 → 2025 `banking_gross` 3.84조(−12%) · 메리츠금융지주 46.6조 → 14.1조(−70%).
equity 는 **두 라벨을 싣기만 한다**. 무엇을 버릴지는 팩터층이 정한다(WORKFLOW §0-2).

**capex 기준 한 축**(DQ-8, 2026-09-26): 유형자산 취득을 집계 한 줄로 적지 않고 자산별로 나눠 적는
회사가 있어(FY2025 연간 결측 311사 중 211사) tier `d_ppe_parts` 가 그 합을 만들고 `capex_basis` 가
출처를 남긴다. 같은 회사가 둘 다 적는 경우는 0건이고 집계 줄이 있으면 `min(tier)` 가 a/b/c 에서
끝내므로 이중계상이 구조적으로 불가능하다. `capex_basis_prev` 는 두지 않는다.
후속 F-A1·F-A3 로 두 축이 더 붙었다: tier `e_ppe_combined`(유형자산+투자부동산 **합산 줄** 7사 →
`ppe_incl_invprop`, 정의가 달라 섞어 쓰면 안 된다는 표시)와 **0 규칙**(현금흐름표가 있는데 유형자산
취득 줄이 아예 없으면 `capex_ytd = 0` · `none_in_cf` — 현금흐름표는 현금흐름을 다 적으므로 줄이
없다는 것은 안 샀다는 뜻이다). 어휘는 `CAPEX_BASIS_VOCAB` 5종이다.
F-A4 로 자산별 합은 `agg='sum_abs'`(크기의 합 — 한 표 안에서 부호가 섞인다)이고 이름 목록은 자산
종류 × 접미어 48종으로 펼쳤으며, `pick` 은 공백 없는 원문을 먼저 본다.

**값이 없는 사유**(T-H, 2026-09-28): 두 basis 어휘의 `unavailable` 을 각각 둘로 갈랐다 —
`capex_basis` 는 `no_cf_statement`(현금흐름표를 읽은 적이 없다 = F-A3 0 규칙의 분모 밖)와
`unmapped`(표는 있는데 대응표가 못 잡았다), `revenue_basis` 는 `no_is_statement`(IS·CIS 행 없음)와
`unmapped` 다. 고칠 대상이 원천인지 대응표인지를 행이 스스로 말한다. 같은 사정으로
**EG8_fin_std** 가 그룹(`fs_div` × 템플릿 × `report_code`)마다 **예상 대상 대비** 유효 비율을
기록하고 직전 판과 견준다 — DQ-6·DQ-8 이 전 게이트를 통과한 이유는 분모가 「만들어진 행」이었기
때문이다.

격리 6종(EG7): `non_krw`(`is_krw` 아님 — 원 단위 축 밖) · `period_unresolved` ·
`rcept_lag_out_of_range`(기간 말일 → 정정 사슬의 **원본** 접수일이 0~`rcept_lag_p99_days` 밖, e1.32.0 연구 DB
S1-c — 원본을 제때 낸 보고서의 늦은 정정은 통과. 원본 접수일은 링크가 확인된 정정(`date_check` exact·off_1d,
S1-b 승계와 같은 조건)에만 쓰고 그 밖은 자기 접수일) · `total_asset_nonpositive`(자산총계 ≤ 0) ·
`unit_scale_suspect`(같은 (법인, fs_div) 자산총계 양수 시계열의 앞뒤 4칸 이동중앙값 대비
|log10| ≥ `unit_scale_log10_min` · 창 행 수 ≥ `unit_scale_min_rows` — XBRL 단위 오류, 되돌리지 않고 격리) ·
`duplicate_vintage`(서로 다른 (bsns_year, reprt_code) 가 같은 grain 으로 접힘 — 어느 쪽이 옳은지 규칙이 못
고르므로 둘 다 격리한다). 가운데 둘(값 품질)은 S1-c 에서 더했고, 격리 행은 파생의 구성에서도 빠진다.
"""
from __future__ import annotations

import re
from pathlib import Path

import duckdb

from fin_map import CAPEX_COMBINED, CAPEX_FALLBACK, FIN_MAP, REVENUE_FALLBACK
from stage.gates import GateResult, GateStatus

from .gates import EquityGateContext, require_const
from .model import EquityTable, FieldProfile, register
from .views import FISCAL_YEAR_MAX_DAYS, FISCAL_YEAR_MIN_DAYS

SQL_DIR = Path(__file__).parent / "sql"
SQL_PATH = SQL_DIR / "fin_std.sql"

VINTAGE_KIND = "api_restated"
VINTAGE_KIND_VOCAB: tuple[str, ...] = ("api_restated", "original", "corrected")   # 4C 확장분 포함
PERIOD_END_BASIS_VOCAB: tuple[str, ...] = ("document", "inferred")
# **값이 없는 사유**(T-H, 2026-09-28). 예전에는 둘 다 `unavailable` 한 낱말이라 「볼 표가
# 없었다」 와 「표는 있는데 대응표가 못 잡았다」 가 구별되지 않았다 — DQ-6(금융 템플릿 순이익
# 전건 NULL)·DQ-8(capex 311사 NULL)이 게이트를 다 통과한 통로가 그 자리다. 고칠 대상이
# 원천(표가 없다)인지 대응표(못 잡았다)인지를 행이 스스로 말해야 한다.
REVENUE_BASIS_NULL_REASONS: tuple[str, ...] = ("no_is_statement", "unmapped")
CAPEX_BASIS_NULL_REASONS: tuple[str, ...] = ("no_cf_statement", "unmapped")
REVENUE_BASIS_VOCAB: tuple[str, ...] = ("standard", "banking_gross", "insurance_gross",
                                        "consensus", *REVENUE_BASIS_NULL_REASONS)
# capex 산출 기준(DQ-8 · 2026-09-26 F-A1·F-A3 · 2026-09-28 T-H) — `standard` = 집계 한 줄 ·
# `ppe_parts` = 자산별 줄의 합 · `ppe_incl_invprop` = 유형자산+투자부동산 합산 줄(정의가 다르다) ·
# `none_in_cf` = 현금흐름표는 있는데 유형자산 취득 줄이 없어 0 으로 읽은 것 ·
# `no_cf_statement` = 현금흐름표를 읽은 적이 없다(영업·투자 소계 둘 다 없음 = 0 규칙의 분모 밖) ·
# `unmapped` = 표는 있는데 대응표가 못 잡았다(값이 모호해 NULL 이 된 것 포함).
CAPEX_BASIS_VOCAB: tuple[str, ...] = ("standard", "ppe_parts", "ppe_incl_invprop",
                                      "none_in_cf", *CAPEX_BASIS_NULL_REASONS)
REPORT_CODE_VOCAB: tuple[str, ...] = ("11011", "11012", "11013", "11014")
FS_DIV_VOCAB: tuple[str, ...] = ("CFS", "OFS")
REJECT_REASONS: tuple[str, ...] = ("non_krw", "period_unresolved", "rcept_lag_out_of_range",
                                   "total_asset_nonpositive", "unit_scale_suspect",
                                   "duplicate_vintage")
# 성립한 4분기(구성 넷)의 손익 4분기 묶음 라벨(e1.32.0 연구 DB S1-d) — `ytd_9m` = 연간 − 9개월 누계 그대로 ·
# `revenue_basis_mismatch` = 연간·3분기 매출 기준이 달라 매출 4분기만 비웠다 · `negative_revenue` = 기준이 같은데
# 매출 4분기 < 0 이라 손익 4분기를 전부 비웠다. 구성이 모자란 행은 라벨이 없다(`q4_derived_n_rows` 가 말한다).
Q4_DERIVED_BASIS_VOCAB: tuple[str, ...] = ("ytd_9m", "revenue_basis_mismatch", "negative_revenue")

# ── 계정 (fin_map 21 + DESIGN §4-4 추가 3 = 24) ────────────────────────────────
# `family` 가 기간 어휘를 정한다: flow = 손익(3개월/12개월, q4 파생 대상) · stock = 재무상태표
# 시점값 · cf = 현금흐름 연초누계(`_ytd`, `_q` 파생 대상).
FLOW_ACCOUNTS: tuple[str, ...] = ("revenue", "cost_of_sales", "gross_profit", "op_profit",
                                  "pretax_income", "net_income", "net_income_owners",
                                  "eps_basic", "depreciation", "interest_expense",
                                  "income_tax_expense", "finance_costs", "sga", "eps_diluted")
STOCK_ACCOUNTS: tuple[str, ...] = ("total_asset", "total_liab", "total_equity", "equity_owners",
                                   "cash", "inventories", "current_assets", "current_liab",
                                   "lease_liab", "borrowings",
                                   "ppe", "intangible_assets", "retained_earnings", "nci_equity",
                                   "borrowings_st", "borrowings_lt", "borrowings_lt_current",
                                   "bonds", "convertible_bonds", "short_term_instruments",
                                   "investments_associates", "receivables", "receivables_trade",
                                   "payables", "payables_trade")
CF_ACCOUNTS: tuple[str, ...] = ("cf_operating_ytd", "cf_investing_ytd", "cf_financing_ytd",
                                "capex_ytd",
                                "cf_depreciation_ytd", "cf_amortisation_ytd",
                                "cf_interest_expense_ytd", "interest_paid_ytd",
                                "income_tax_paid_ytd", "capex_intangible_ytd", "ppe_disposal_ytd",
                                "lease_paid_ytd", "st_borrow_proceeds_ytd", "st_borrow_repaid_ytd",
                                "lt_borrow_proceeds_ytd", "lt_borrow_repaid_ytd",
                                "bonds_proceeds_ytd", "bonds_repaid_ytd", "lt_current_repaid_ytd")
ACCOUNTS: tuple[str, ...] = FLOW_ACCOUNTS + STOCK_ACCOUNTS + CF_ACCOUNTS
# N-116(e1.45.0)에 더한 34 계정. 표 선언은 기존 열 자리를 그대로 두고 이 계정들을 그 뒤에 붙인다.
ADDED_ACCOUNTS_N116: tuple[str, ...] = (FLOW_ACCOUNTS[10:] + STOCK_ACCOUNTS[10:] + CF_ACCOUNTS[4:])

# DESIGN §4-4 추가 3 — `account_id` 실재를 절단본에서 확인하고 넣었다(§10 P30).
#   depreciation      CIS `ifrs-full_DepreciationAndAmortisationExpense` 9행 ·
#                     `dart_DepreciationExpense` 6행(2차 태그). 현금흐름표의
#                     `AdjustmentsForDepreciation*` 는 **쓰지 않는다** — 기간 어휘가 누계라
#                     손익 3개월 값과 섞으면 안 된다.
#   borrowings        BS `ifrs-full_Borrowings` 9행. 단기·장기·유동성장기를 합산하지 않는다 —
#                     `CurrentPortionOfLongtermBorrowings` 가 `LongtermBorrowings` 와 겹쳐
#                     이중계상된다(fin_map 규칙 1: 완전일치만). 커버율이 낮은 것은 사실이고
#                     EG3_fin_std 의 계정 커버율이 그 값을 남긴다.
#   interest_expense  CIS `ifrs-full_InterestExpense` 12행. `FinanceCosts`(금융비용 137행)는
#                     이자비용보다 넓은 개념이라 대체 태그로 쓰지 않는다.

# 유동성장기차입금 · 유동성장기부채 상환 줄 이름(N-116, 원장 CF 줄 이름 전수에서 골랐다 - 띄어쓰기를 뗀 판). '유동성장기부채'
# 는 유동성사채를 품을 수 있지만 이름으로 가를 수 없다. 유동성사채 · 리스 · 전환사채 상환은 넣지 않는다.
LT_CURRENT_REPAID_NMS: tuple[str, ...] = (
    "유동성장기차입금의상환", "유동성장기차입금의감소", "유동성장기차입금상환", "유동성장기차입금감소",
    "유동성장기부채의상환", "유동성장기부채의감소", "유동성장기부채상환", "유동성장기부채감소",
    "(유동성)장기부채의상환", "유동성장기차입부채의상환", "유동성장기차입부채의감소", "유동성장차입금의상환",
    "유동성장기채무의상환", "유동성장기채무의감소", "유동성차입금의상환", "유동성차입금의감소")

# 차입금 구성 칸이 ID tier 에서 받는 줄 이름의 빚 낱말(N-116). 오타('단기차임금') · 잘린 이름('유동성장기부') · 뜻이 분명한
# 이름('유동장기부채' · '전환증권' · '전환조건부부채' · '컨버터블노트')은 받는다.
BORROW_PART_NEED_RE = "차입|차임|사채|장기부채|단기부채|장기채무|유동성장기부$|전환증권|전환조건부|컨버터블"

EXTRA_ACCOUNTS: dict[str, dict[str, object]] = {
    "depreciation": {"concept": ["DepreciationAndAmortisationExpense"],
                     "concept_alt": ["DepreciationExpense"],
                     "nm": ["감가상각비 및 상각비", "감가상각비"], "sj": ["IS", "CIS"],
                     "agg": "pick"},
    "borrowings": {"concept": ["Borrowings"], "nm": ["차입부채"], "sj": ["BS"], "agg": "pick"},
    "interest_expense": {"concept": ["InterestExpense"], "nm": ["이자비용"], "sj": ["IS", "CIS"],
                         "agg": "pick"},
    **{m: {**spec, "agg": "pick"} for m, spec in {
        # ── 칸 34개(N-116, e1.45.0) - 이미 받아 둔 DART 줄에서 더 꺼낸다. 값은 원본 부호 그대로다.
        # 계정 ID 는 원장에 실제로 적힌 대소문자 그대로 둘 다 적는다(`list_contains` 는 대소문자를 가린다).
        # `ban_nm` = 계정 ID 가 맞아도 받지 않는 줄 이름(`_MISTAGGED_WITH` 와 같은 자리, ID tier 에만 건다).
        # 손익(3개월 · 사업보고서 12개월) - `<칸>_q4_derived` 가 따라온다.
        # 법인세비용: 수익을 앞에 둔 이름('법인세수익(비용)' 등)은 ID 가 붙어도 받지 않는다. 전체 원장에서 그 줄의 부호가
        # (세전이익 - 순이익)과 같은 비율이 75~80% 로 '법인세비용' 줄(93%)보다 낮다 - 수익을 + 로 적는 회사가 섞여 있다.
        "income_tax_expense": {"concept": ["IncomeTaxExpenseContinuingOperations"],
                               "nm": ["법인세비용", "법인세비용(수익)"], "sj": ["IS", "CIS"],
                               "ban_nm": ["법인세수익(비용)", "법인세수익", "법인세이익(비용)",
                                          "법인세효익", "법인세이익"]},
        # 금융원가는 이자비용보다 넓다 - 기존 `interest_expense` 의 대체 태그로 쓰지 않는 규칙은 그대로다.
        # ID 가 붙어도 이름이 다른 개념(영업외비용 · 영업비용처럼 더 넓은 합계)이면 받지 않는다(아래 칸들도 같다)
        "finance_costs": {"concept": ["FinanceCosts"], "nm": ["금융원가", "금융비용"],
                          "sj": ["IS", "CIS"], "ban_nm": ["영업외비용"]},
        # 판관비를 두 줄(판매비 · 관리비)로 나눠 적은 회사의 한 줄, 판관비보다 좁거나 넓은 줄은 받지 않는다 - 두 줄이면 빈칸이다
        "sga": {"concept": ["TotalSellingGeneralAdministrativeExpenses"],
                "nm": ["판매비와관리비", "판매관리비", "판매비와일반관리비", "판매비및관리비", "관리비및판매비"],
                "sj": ["IS", "CIS"], "ban_nm": ["영업비용", "II.영업비용", "기타비용", "경상연구개발비",
                                                "판매비", "관리비", "일반관리비", "판매원가", "판매및물류비",
                                                "일반영업비용", "기타판매비와관리비", "기타일반판매비와관리비",
                                                "기타손실"]},
        # 우선주 · 중단영업 · 계속영업 하나만의 주당이익과 '희석' 없는 기본 주당이익은 ID 가 붙어도 받지 않는다. 한 줄이
        # 계속영업과 중단영업을 함께 말하거나('계속영업및중단영업') '기본및희석' 이면 받는다(RE2 라 '하나만' 을 글자 클래스로 쓴다).
        # 계속영업 쪽은 '계속사업' · '계속희석' · '희석주당계속…' 표기까지, 중단영업 쪽은 '증단' 오타까지 본다(N-116 5차).
        # '기본및의석주당손실' 은 희석의 오타라 이름 tier 로 받는다(법인 00977650 2017 1분기)
        "eps_diluted": {"concept": ["DilutedEarningsLossPerShare"],
                        "nm": ["희석주당이익(손실)", "희석주당이익", "희석주당순이익", "기본및의석주당손실"],
                        "sj": ["IS", "CIS"],
                        "ban_re": "우선주|^[^계]*(중단|증단)[^계]*$|^[^중증]*계속[^중증]*$|^[^희]*기본[^희]*$"},
        # 재무상태표 잔액
        "ppe": {"concept": ["PropertyPlantAndEquipment"], "nm": ["유형자산"], "sj": ["BS"]},
        # 2023 년부터 영업권을 묶은 ID 로 적는 회사가 있다 - 1차 ID 줄이 없을 때만 받는다(b tier)
        "intangible_assets": {"concept": ["IntangibleAssetsOtherThanGoodwill"],
                              "concept_alt": ["IntangibleAssetsAndGoodwill"],
                              "nm": ["무형자산", "영업권이외의무형자산", "무형자산및영업권"],
                              "sj": ["BS"]},
        # 이름 '결손금' 단독 줄은 결손을 양수로 적었을 수 있어 이름으로는 받지 않는다(ID 줄은 받는다)
        "retained_earnings": {"concept": ["RetainedEarnings"],
                              "nm": ["이익잉여금(결손금)", "이익잉여금"], "sj": ["BS"],
                              "ban_nm": ["자본잉여금", "기타포괄손익누계액"]},
        "nci_equity": {"concept": ["NoncontrollingInterests"], "nm": ["비지배지분"], "sj": ["BS"]},
        # 차입금 구성 다섯 - 장기와 유동성장기를 한 칸에 합치지 않는다(위 `borrowings` 주석의 이중계상).
        # `ban_nm` 은 다른 구성 칸의 이름인데 이 칸의 ID 가 붙은 줄이다 - 받으면 한 줄이 두 칸에 들어가 합계가 부푼다.
        # `need_re` = ID tier 에서 줄 이름에 있어야 하는 빚 낱말(`BORROW_PART_NEED_RE`) - 차입 ID 가 붙은 초과청구공사 ·
        # 미지급금 · 충당부채 · 리스 · 상환우선주 줄은 구성 칸이 아니다
        "borrowings_st": {"concept": ["ShorttermBorrowings", "ShortTermBorrowings"],
                          "nm": ["단기차입금"], "sj": ["BS"], "need_re": BORROW_PART_NEED_RE,
                          "ban_nm": ["유동성장기차입금", "기타지급채무", "유동성장기부채", "유동성장기채무"]},
        "borrowings_lt": {"concept": ["LongTermBorrowingsGross", "LongtermBorrowings"],
                          "nm": ["장기차입금"], "sj": ["BS"], "need_re": BORROW_PART_NEED_RE,
                          "ban_nm": ["단기차입금", "전환사채", "비유동부채", "유동성장기부채", "유동성장기채무"]},
        # '유동성장기부채' · '유동성장기채무'(1년 안에 갚을 장기 빚)도 받는다 - 상환 칸 `lt_current_repaid_ytd` 와 같은 뜻이다.
        # 유동성사채를 품을 수 있지만 이름으로 가를 수 없다. '유동성장기차입금' 줄과 함께 있으면 값이 갈려 합을 비운다.
        "borrowings_lt_current": {"concept": ["CurrentPortionOfLongtermBorrowings"],
                                  "nm": ["유동성장기차입금", "유동성장기부채", "유동성장기채무"], "sj": ["BS"],
                                  "need_re": BORROW_PART_NEED_RE,
                                  "ban_nm": ["단기차입금", "전환사채", "사채", "기타유동부채"]},
        "bonds": {"concept": ["BondsIssued"], "nm": ["사채"], "sj": ["BS"], "need_re": BORROW_PART_NEED_RE,
                  "ban_nm": ["전환사채", "유동성전환사채"]},
        "convertible_bonds": {"concept": ["ConvertibleBonds", "CurrentPortionOfConvertibleBonds"],
                              "nm": ["전환사채", "유동성전환사채"], "sj": ["BS"], "need_re": BORROW_PART_NEED_RE,
                              "ban_nm": ["사채", "유동성사채", "유동성장기사채", "유동성장기부채",
                                         "유동성리스부채"]},
        # 2023 년에 대소문자만 다른 ID 로 바뀌었다 - 같은 개념이다
        "short_term_instruments": {"concept": ["ShortTermDepositsNotClassifiedAsCashEquivalents",
                                               "ShorttermDepositsNotClassifiedAsCashEquivalents"],
                                   "nm": ["단기금융상품"], "sj": ["BS"]},
        # 종속기업까지 묶는 ID(InvestmentsInSubsidiariesJointVenturesAndAssociates)는 받지 않는다
        "investments_associates": {"concept": ["InvestmentsInAssociates"],
                                   "nm": ["관계기업투자", "관계기업및공동기업투자"], "sj": ["BS"]},
        # 매출채권 · 매입채무는 **줄 이름으로** 정의를 가른다 - 같은 줄에 붙는 ID 가 2017 년에 바뀌었다.
        # '및기타' ID 가 붙었어도 이름이 순수 정의면 받지 않고(그 줄은 순수 칸의 이름 tier 가 받는다),
        # 순수 ID 가 붙었어도 이름이 '및기타' 정의면 받지 않는다. 매출채권을 뺀 기타 채권 · 채무만 적은 줄('기타채권' 등)도
        # 두 정의 어느 쪽도 아니라 받지 않는다 - 전체 원장에서 20행 넘게 쓰인 이름만 적었다.
        "receivables": {"concept": ["TradeAndOtherCurrentReceivables"],
                        "nm": ["매출채권및기타유동채권", "매출채권및기타채권"], "sj": ["BS"],
                        "ban_nm": ["매출채권", "3.매출채권", "기타수취채권", "기타채권", "기타유동채권",
                                   "단기기타채권", "기타유동수취채권", "기타금융자산",
                                   "미수금및기타수취채권", "미수금및기타채권", "기타수채권",
                                   "매출채권외수취채권", "유동성기타채권", "미수금및수취채권",
                                   "기타단기수취채권", "기타수취채권(유동)", "단기기타수취채권",
                                   "유동기타수취채권", "대여금및수취채권", "대여금및수취채권(유동)",
                                   "단기대여금및수취채권", "미수금", "리스채권", "유동계약자산"]},
        "receivables_trade": {"concept": ["ShortTermTradeReceivable", "CurrentTradeReceivables"],
                              "nm": ["매출채권"], "sj": ["BS"],
                              "ban_nm": ["매출채권및기타유동채권", "매출채권및기타채권"]},
        "payables": {"concept": ["TradeAndOtherCurrentPayables"],
                     "nm": ["매입채무및기타유동채무", "매입채무및기타채무"], "sj": ["BS"],
                     "ban_nm": ["매입채무", "단기매입채무", "기타지급채무", "기타채무", "기타유동채무",
                                "단기기타채무", "미지급금", "미지급금및기타채무", "단기기타금융부채",
                                "기타금융채무", "매입채무외기타채무", "유동성기타채무", "차입금",
                                "차입금및사채(유동)", "기타유동지급채무", "기타부채", "기타금융부채",
                                "미지급금및기타지급채무", "미지급금및기타부채", "유동성장기부채", "유동화채무",
                                "기타채무(유동)", "기타유동부채"]},
        "payables_trade": {"concept": ["ShortTermTradePayables",
                                       "TradeAndOtherCurrentPayablesToTradeSuppliers"],
                           "nm": ["매입채무"], "sj": ["BS"],
                           "ban_nm": ["매입채무및기타유동채무", "매입채무및기타채무", "기타채무",
                                      "기타지급채무", "단기기타채무", "단기차입금", "대행미지급금"]},
        # 현금흐름 연초누계 - `<앞부분>_q` 가 따라온다. 손익의 감가상각 · 이자 칸과 기간 뜻이 달라 새 칸이다.
        "cf_depreciation_ytd": {"concept": ["AdjustmentsForDepreciationExpense"],
                                "nm": ["감가상각비", "감가상각비에대한조정"], "sj": ["CF"]},
        "cf_amortisation_ytd": {"concept": ["AdjustmentsForAmortisationExpense"],
                                "nm": ["무형자산상각비", "무형자산상각비에대한조정"], "sj": ["CF"]},
        "cf_interest_expense_ytd": {"concept": ["AdjustmentsForInterestExpenses"],
                                    "nm": ["이자비용", "이자비용조정"], "sj": ["CF"],
                                    "ban_nm": ["이자의지급", "이자지급"]},
        "interest_paid_ytd": {"concept": ["InterestPaidClassifiedAsOperatingActivities",
                                          "InterestPaidClassifiedAsFinancingActivities"],
                              "nm": ["이자지급", "이자의지급", "이자지급(영업)", "이자지급(재무)",
                                     "이자지급액"], "sj": ["CF"]},
        # 이름 '법인세환급(납부)' 줄도 ID 가 붙으면 받는다. 계획은 부호가 거꾸로일 수 있다며 뺐지만, 전체 원장에서 그 줄의
        # 부호가 법인세비용과 같은 비율이 69% 로 '법인세납부(환급)' 줄(75%)과 같은 관례다. 빼면 2025 채움이 95% 에서 53% 로 준다.
        "income_tax_paid_ytd": {"concept": ["IncomeTaxesPaidRefundClassifiedAsOperatingActivities"],
                                "nm": ["법인세납부(환급)", "법인세납부", "법인세의납부"], "sj": ["CF"]},
        "capex_intangible_ytd": {"concept": ["PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities"],
                                 "nm": ["무형자산의취득"], "sj": ["CF"]},
        "ppe_disposal_ytd": {"concept": [
            "ProceedsFromSalesOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"],
            "nm": ["유형자산의처분"], "sj": ["CF"]},
        "lease_paid_ytd": {"concept": ["PaymentsOfLeaseLiabilitiesClassifiedAsFinancingActivities",
                                       "PaymentsOfFinanceLeaseLiabilitiesClassifiedAsFinancingActivities"],
                           "nm": ["리스부채의상환", "금융리스부채의지급", "리스부채의감소", "리스부채의지급"],
                           "sj": ["CF"]},
        # 차입 유입 · 상환 - 단기 · 장기 구분이 없는 '차입금의 차입 · 상환' 일반 줄과 전환사채 줄은 받지 않는다
        # 유동성장기차입금 · 유동성장기부채 상환(이름 기준) - 단기 · 장기 · 사채 상환 칸은 이 이름의 줄을 받지 않는다
        "lt_current_repaid_ytd": {"nm": list(LT_CURRENT_REPAID_NMS), "sj": ["CF"]},
        "st_borrow_proceeds_ytd": {"concept": ["ProceedsFromShortTermBorrowings"],
                                   "nm": ["단기차입금의증가", "단기차입금의차입"], "sj": ["CF"]},
        "st_borrow_repaid_ytd": {"concept": ["RepaymentsOfShortTermBorrowings"],
                                 "nm": ["단기차입금의상환", "단기차입금의감소"], "sj": ["CF"],
                                 "ban_nm": [*LT_CURRENT_REPAID_NMS,
                                            "재무활동으로인한현금유출액", "기타금융부채의감소"]},
        "lt_borrow_proceeds_ytd": {"concept": ["ProceedsFromLongTermBorrowings"],
                                   "nm": ["장기차입금의증가", "장기차입금의차입"], "sj": ["CF"]},
        # 유동성장기 상환 줄은 `lt_current_repaid_ytd` 몫이다 - 같은 ID 가 두 줄에 붙어 값이 갈리지도, 한 줄이 두 칸에
        # 들어가지도 않게 한다
        "lt_borrow_repaid_ytd": {"concept": ["RepaymentsOfLongTermBorrowings"],
                                 "nm": ["장기차입금의상환"], "sj": ["CF"],
                                 "ban_nm": list(LT_CURRENT_REPAID_NMS)},
        # 전환사채 발행 금액의 정본은 사건 표 `corp_event` `cb_issue`(공시일 축)다
        "bonds_proceeds_ytd": {"concept": ["ProceedsFromBonds"], "nm": ["사채의발행", "사채의증가"],
                               "sj": ["CF"], "ban_nm": ["전환사채의발행"]},
        "bonds_repaid_ytd": {"concept": ["RepaymentsOfBonds"], "nm": ["사채의상환"], "sj": ["CF"],
                             "ban_nm": ["전환사채의상환", *LT_CURRENT_REPAID_NMS]},
    }.items()},
}

# 차입금 합계(N-116) - 구성 다섯 칸의 합. 잔액 칸이라 `ACCOUNTS` 밖의 파생 열이고 `borrowings_parts_basis` 가 근거를 싣는다.
BORROWINGS_PARTS: tuple[str, ...] = ("borrowings_st", "borrowings_lt", "borrowings_lt_current",
                                     "bonds", "convertible_bonds")
# `parts` = 구성 줄의 합 · `none_in_bs` = 재무상태표에 차입 · 사채 줄이 아예 없어 0 으로 읽은 것(capex `none_in_cf` 선례) ·
# 값이 없는 사유 둘: `no_bs_statement` = 재무상태표 줄이 없다 · `unmapped` = 목록 밖 차입 줄이 있거나 구성 칸이 모호해 합을 못 믿는다.
BORROWINGS_PARTS_NULL_REASONS: tuple[str, ...] = ("no_bs_statement", "unmapped")
BORROWINGS_PARTS_BASIS_VOCAB: tuple[str, ...] = ("parts", "none_in_bs",
                                                 *BORROWINGS_PARTS_NULL_REASONS)

_FAMILY: dict[str, str] = ({m: "flow" for m in FLOW_ACCOUNTS}
                           | {m: "stock" for m in STOCK_ACCOUNTS}
                           | {m: "cf" for m in CF_ACCOUNTS})

# 파생 컬럼 이름 — 손익은 `<계정>_q4_derived`, 현금흐름은 `_ytd` → `_q`
Q4_COLUMNS: tuple[str, ...] = tuple(f"{m}_q4_derived" for m in FLOW_ACCOUNTS)
CF_Q_COLUMNS: tuple[str, ...] = tuple(m.removesuffix("_ytd") + "_q" for m in CF_ACCOUNTS)
# 분기 현금흐름 차분을 믿지 않고 비우는 칸(N-116 4차) - 새 15칸만이고 기존 4칸(영업 · 투자 · 재무 · 유형자산 취득)은
# 그대로다. 앞 누계와 이번 누계의 부호가 다르면 차가 두 값의 합으로 부풀어 비운다(`CF_Q_SIGN_GUARDED`). 한 방향으로만
# 쌓이는 칸은 누계 크기가 앞보다 줄면 분기 값이 뜻을 잃어 비운다(`CF_Q_ONE_WAY`). 법인세 납부는 환급이 있어 뒤에서 뺀다.
CF_Q_SIGN_GUARDED: tuple[str, ...] = CF_ACCOUNTS[4:]
CF_Q_ONE_WAY: tuple[str, ...] = tuple(m for m in CF_Q_SIGN_GUARDED if m != "income_tax_paid_ytd")
# 새 15칸은 앞 · 이번 보고서가 고른 줄 이름의 뜻 낱말 집합이 다르면 `_q` 를 비운다(N-116 5차) - '단기차입금의증가' 다음에
# 구분 없는 '차입금의증가' 를 고르면 차가 4분기 값이 아니다. '유동성' · '및' 은 넣지 않는다 - '사채의상환' 과 '유동성사채의상환',
# '리스부채의상환' 과 '유동성리스부채의상환', '법인세의납부' 와 '법인세의납부및환급' 은 같은 흐름을 달리 적은 것이다(e1.45.0 실측
# 333행 · 38행). '증가 · 차입', '감소 · 상환' 같은 표기 차이도 보지 않는다.
CF_Q_MEANING_WORDS: tuple[str, ...] = ("단기", "장기", "사채", "투자부동산", "무형")
# 현금흐름 `_q` 의 직전 보고서 (1분기는 누계 자체가 분기값이라 직전이 없다)
CF_PRIOR_REPORT: dict[str, str] = {"11012": "11013", "11014": "11012", "11011": "11014"}


def _spec(metric: str) -> dict[str, object]:
    return dict(EXTRA_ACCOUNTS[metric] if metric in EXTRA_ACCOUNTS else FIN_MAP[metric])


# 탐색 순서(tier). **정렬 가능한 라벨**이라 `min(tier)` 이 우선순위를 고른다 — 숫자로 두면
# `.sql` 이 조정 상수처럼 보이는 리터럴을 갖게 된다(tests/test_equity_build.py 규약).
TIER_CONCEPT = "a_concept"
TIER_CONCEPT_ALT = "b_concept_alt"
TIER_NM = "c_nm"
TIER_REVENUE_FALLBACK: tuple[str, ...] = ("d_insurance_gross", "e_banking_gross")
TIER_CAPEX_PARTS = "d_ppe_parts"
TIER_CAPEX_COMBINED = "e_ppe_combined"

# `basis` 를 싣는 계정 — 산출 뒤 출처를 알 수 없어 라벨 컬럼이 따로 나가는 둘이다
# (`revenue_basis`·`capex_basis`). 나머지 계정은 tier a/b/c 에서 basis 가 NULL 이다.
_BASIS_METRICS: tuple[str, ...] = ("revenue", "capex_ytd")


# 비지배지분에 귀속되는 순이익 — 지배순이익 판정에만 쓰고 열로 내지 않는다(N-85, `.sql` 의 `owners_unproven`)
NCI_CONCEPT = "ProfitLossAttributableToNoncontrollingInterests"
# 재무제표 표시 단위(원 · 천원 · 백만원) — 그 식의 허용 차이가 공통 표시 단위 하나다
DISPLAY_UNITS: tuple[int, ...] = (1, 1_000, 1_000_000)

# 회사가 줄에 상대 계정의 ID 를 붙인 원본 오류가 있는 짝(N-85). 계정 ID 로 찾는 tier 는 줄 이름이 상대 계정의
# 이름이면 받지 않고, 그러면 다음 tier 가 고른다.
_MISTAGGED_WITH: dict[str, str] = {"op_profit": "revenue", "revenue": "op_profit"}

_WS = re.compile(r"\s+")


def norm_nm(tokens: list[str]) -> list[str]:
    """계정명 토큰을 **공백 뗀 판**으로 바꾼다(F-A2, 중복은 접는다).

    DART 계정명의 공백은 회사마다 임의다(2026-09-26 실측: CF 90,456행에 공백이 있고
    `영업활동으로 인한 순현금흐름`·`유형자산 및 투자부동산의 취득` 처럼 위치가 갈린다).
    `.sql` 이 `account_nm` 을 같은 규칙으로 정규화해 대조하므로 토큰도 여기서 한 번만
    정규화한다 — fin_map 목록은 읽을 수 있는 원문으로 남는다. 완전일치 규칙(fin_map 규칙 1)은
    그대로다: 공백만 무시하고 부분일치는 여전히 안 쓴다.
    """
    out: list[str] = []
    for t in tokens:
        n = _WS.sub("", t)
        if n not in out:
            out.append(n)
    return out


def acct_rows() -> tuple[tuple[object, ...], ...]:
    """`_acct` 행 - (metric, tier, kind, tokens, sjs, agg, require, basis, family, ban_nms, need_re, ban_re).

    tier 는 fin_map 의 탐색 순서다: `a_concept` → `b_concept_alt`(1차 태그가 한 건도 없을 때만)
    → `c_nm`(표준태그 미사용 행 폴백). 매출은 `d_insurance_gross` · `e_banking_gross` 가 더
    붙고 `require` 태그가 있어야 발동한다(fin_map.REVENUE_FALLBACK, 보험이 먼저).
    capex 는 `d_ppe_parts`(fin_map.CAPEX_FALLBACK — 같은 tier 라벨에 kind 두 줄) 와
    `e_ppe_combined`(fin_map.CAPEX_COMBINED — 유형자산+투자부동산 합산 줄)가 더 붙고 둘 다
    `require` 가 없다. 이름(`nm`·`nm_nonstd`) 토큰은 `norm_nm()` 으로 공백을 뗀 판이다.
    `agg` 어휘는 `pick`·`sum`·`sum_abs` 셋이고 `sum_abs`(크기의 합)는 자산별 합 전용이다.
    `ban_nms` 는 계정 ID 가 맞아도 받지 않는 줄 이름이다(`_MISTAGGED_WITH` 또는 계정의 `ban_nm`, 없으면 None).
    `need_re` · `ban_re` 는 계정 ID tier 에서 줄 이름이 맞아야 하는 · 맞으면 안 되는 정규식이다(없으면 None).
    """
    rows: list[tuple[object, ...]] = []
    for metric in ACCOUNTS:
        spec = _spec(metric)
        sjs = list(spec["sj"])                      # type: ignore[arg-type]
        agg = str(spec["agg"])
        fam = _FAMILY[metric]
        basis = "standard" if metric in _BASIS_METRICS else None
        own_ban = spec.get("ban_nm")
        ban_nms = (norm_nm(list(FIN_MAP[_MISTAGGED_WITH[metric]]["nm"]))
                   if metric in _MISTAGGED_WITH
                   else norm_nm([str(t) for t in own_ban]) if isinstance(own_ban, list)
                   else None)
        for tier, key, kind in ((TIER_CONCEPT, "concept", "concept"),
                                (TIER_CONCEPT_ALT, "concept_alt", "concept"),
                                (TIER_NM, "nm", "nm")):
            tokens = list(spec.get(key) or [])      # type: ignore[arg-type]
            if tokens:
                concept = kind == "concept"
                rows.append((metric, tier, kind,
                             tokens if concept else norm_nm(tokens),
                             sjs, agg, None, basis, fam, ban_nms if concept else None,
                             spec.get("need_re") if concept else None,
                             spec.get("ban_re") if concept else None))
    for i, fb in enumerate(REVENUE_FALLBACK):
        rows.append(("revenue", TIER_REVENUE_FALLBACK[i], "concept", list(fb["concept"]),
                     list(fb["sj"]), "sum", str(fb["require"][0]), str(fb["basis"]), "flow", None, None, None))
    # capex 자산별 합(DQ-8) — 두 줄이 **같은 tier 라벨**이라야 표준 태그 줄과 비표준 이름 줄이
    # 함께 더해진다. 집계 줄(tier a/b/c)이 하나라도 있으면 `best_tier` 의 min(tier) 이 거기서
    # 끝내므로 이중계상이 나지 않는다. `nm_nonstd` 는 표준계정코드 미사용 행만 보는 kind 다 —
    # 표준 태그 줄을 이름으로 한 번 더 세지 않기 위한 것이다(fin_map.CAPEX_FALLBACK 주석).
    # `agg` 는 `sum_abs` 다(F-A4) — 같은 표 안에서 표준 태그 줄은 +, 비표준 줄은 − 로 적는 회사가
    # 있어 그냥 더하면 취득이 상계된다(fin_map.CAPEX_FALLBACK 주석, 00402989 FY2016).
    for key, kind in (("concept", "concept"), ("nm", "nm_nonstd")):
        tokens = list(CAPEX_FALLBACK[key])
        rows.append(("capex_ytd", TIER_CAPEX_PARTS, kind,
                     tokens if kind == "concept" else norm_nm(tokens),
                     list(CAPEX_FALLBACK["sj"]), str(CAPEX_FALLBACK["agg"]), None,
                     str(CAPEX_FALLBACK["basis"]), _FAMILY["capex_ytd"], None, None, None))
    # 유형자산+투자부동산 합산 줄(F-A1) — 자산별 합보다 **뒤**(tier e)다. 자산별 줄이 있으면
    # 그 합이 PPE 정의에 정확히 맞으므로 먼저 쓰고, 합산 줄은 정의가 다르다는 표시
    # (`ppe_incl_invprop`)를 달고 마지막에 받는다. 한 줄이라 `pick` 이다.
    rows.append(("capex_ytd", TIER_CAPEX_COMBINED, "nm_nonstd",
                 norm_nm(list(CAPEX_COMBINED["nm"])), list(CAPEX_COMBINED["sj"]), "pick", None,
                 str(CAPEX_COMBINED["basis"]), _FAMILY["capex_ytd"], None, None, None))
    return tuple(rows)


def _list_sql(values: list[str]) -> str:
    return "[" + ", ".join("'" + v.replace("'", "''") + "'" for v in values) + "]"


def _lit(v: object) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, int):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def acct_values_sql() -> str:
    """`.sql` 의 `_acct` VALUES 블록. 이 문자열이 `sql/fin_std.sql` 에 그대로 들어간다."""
    return ",\n".join(
        "        (" + ", ".join((
            _lit(m), _lit(tier), _lit(kind),
            _list_sql(tokens),          # type: ignore[arg-type]
            _list_sql(sjs),             # type: ignore[arg-type]
            _lit(agg), _lit(req), _lit(basis), _lit(fam),
            _list_sql(ban) if isinstance(ban, list) else _lit(None), _lit(need), _lit(ban_re))) + ")"
        for m, tier, kind, tokens, sjs, agg, req, basis, fam, ban, need, ban_re in acct_rows())


# `revenue_basis_prev` 의 조회 축 — 같은 법인·같은 보고서·같은 연결범위의 **직전 회계연도**.
# `.sql` 의 `basis_prev` 를 베끼지 않고 게이트가 되풀이 계산하는 자리라 술어를 한 곳에 둔다
# (`o` = 판정 대상 행 · `p` = 직전 회계연도 후보 행).
PREV_FY_PREDICATE = ("p.corp_code = o.corp_code AND p.report_code = o.report_code "
                     "AND p.fs_div = o.fs_div AND TRY_CAST(p.bsns_year AS INTEGER) "
                     "= TRY_CAST(o.bsns_year AS INTEGER) - 1")


def _n(ctx: EquityGateContext, sql: str) -> int:
    row = ctx.con.execute(sql).fetchone()
    if row is None:
        raise RuntimeError(f"gate query returned no row — table={ctx.rule.name} sql={sql[:200]}")
    return int(str(row[0]))


def _f(ctx: EquityGateContext, sql: str) -> float | None:
    row = ctx.con.execute(sql).fetchone()
    if row is None or row[0] is None:
        return None
    return float(str(row[0]))


# 산출 행(`o`) 접수번호의 stage 공개일. 재수집 판본이 쌓여도(append_only) 상한으로 읽는다.
_RCEPT_STAGE_AVAIL_MAX = ("(SELECT max(d.available_date) FROM stg_disclosure d "
                          "WHERE d.rcept_no = o.rcept_no)")


def _orig_filing_unwitnessed_sql(v: str) -> str:
    """원본 공시일을 이은 산출 행 중 증언이 없는 행 수(e1.32.0 연구 DB S1-b).

    `.sql` 의 `ver`·`same_val`(부호 합)을 베끼지 않고 다른 식으로 다시 증언받는다. 승계 행 = 공개일이
    자기 접수의 stage 공개일(재수집 판본 중 하한)보다 이른 행. 증언 = ① 이 판이 정정이고 첫 장 원본
    제출일이 확인됐고(`date_check` exact·off_1d) 연결된 원본의 stage 공개일이 그 공개일과 같다 ② 원장에
    원본 판의 네 표(BS·IS·CIS·CF) 줄이 있다 ③ (정정 줄 EXCEPT ALL 원본 줄)과 (원본 줄 EXCEPT ALL 정정
    줄)이 둘 다 비었다. 같은 접수의 재수집 줄은 자연키마다 처음 관측 하나로 접는다(fin_std 와 같은 뜻).
    원천 rcept_dt 로 되돌아간 재제출본(J-41 회귀)도 증언이 없어 여기서 걸린다.

    두 판의 줄은 산출 행의 (corp_code, bsns_year, fs_div) 와 접수번호로 찾는다 — 산출에는 API 보고서
    코드(`reprt_code`)가 없고, 접수번호 하나는 보고서 하나다. 상관 서브쿼리 없이 파생 표 조인만 쓴다
    (8bbf971b — 상관 NOT EXISTS 가 서버 규모에서 중간 결과를 수억 행으로 키웠다).
    """
    cols = ("corp_code, bsns_year, fs_div, rcept_no, sj_div, account_id, account_detail, "
            "account_nm, thstrm_amount, currency")
    return (
        "WITH avail AS (SELECT rcept_no, min(available_date) AS a FROM stg_disclosure "
        "GROUP BY rcept_no), "
        "s AS (SELECT o.corp_code, o.bsns_year, o.fs_div, o.rcept_no, o.available_date "
        f'FROM "{v}" o JOIN avail d ON d.rcept_no = o.rcept_no WHERE o.available_date < d.a), '
        # ① 링크·날짜 증언
        "w AS (SELECT DISTINCT s.corp_code, s.bsns_year, s.fs_div, s.rcept_no, c.orig_rcept_no "
        "FROM s JOIN disclosure_version c ON c.rcept_no = s.rcept_no "
        "JOIN stg_disclosure g ON g.rcept_no = c.orig_rcept_no "
        "WHERE c.is_correction AND c.date_check IN ('exact', 'off_1d') "
        "AND g.available_date = s.available_date), "
        # 대조할 두 판 — 산출 행의 판(정정)과 원본. `rcept_no` 는 산출 행의 접수번호(키)다
        "pair AS (SELECT corp_code, bsns_year, fs_div, rcept_no, rcept_no AS line_rcept, "
        "TRUE AS is_corr FROM w UNION ALL SELECT corp_code, bsns_year, fs_div, rcept_no, "
        "orig_rcept_no, FALSE FROM w), "
        "ln AS (SELECT DISTINCT ON (p.corp_code, p.bsns_year, p.fs_div, p.rcept_no, f.rcept_no, "
        "f.reprt_code, f.sj_div, f.account_id, f.account_detail, f.ord) "
        "p.corp_code, p.bsns_year, p.fs_div, p.rcept_no, p.is_corr, f.sj_div, f.account_id, "
        "f.account_detail, f.account_nm, f.thstrm_amount, f.currency "
        "FROM stg_fin f JOIN pair p ON p.corp_code = f.corp_code AND p.bsns_year = f.bsns_year "
        "AND p.fs_div = f.fs_div AND p.line_rcept = f.rcept_no "
        "WHERE f.sj_div IN ('BS', 'IS', 'CIS', 'CF') "
        "ORDER BY p.corp_code, p.bsns_year, p.fs_div, p.rcept_no, f.rcept_no, f.reprt_code, "
        "f.sj_div, f.account_id, f.account_detail, f.ord, "
        "f.observed_date NULLS LAST, f.thstrm_amount NULLS LAST), "
        # ② 원본 판 줄이 있는 행
        "has_orig AS (SELECT DISTINCT corp_code, bsns_year, fs_div, rcept_no FROM ln "
        "WHERE NOT is_corr), "
        # ③ 어느 쪽에든 짝 없는 줄이 남는 행 — 다중집합이 다르다
        f"diff AS (SELECT DISTINCT corp_code, bsns_year, fs_div, rcept_no FROM ("
        f"(SELECT {cols} FROM ln WHERE is_corr EXCEPT ALL SELECT {cols} FROM ln WHERE NOT is_corr) "
        "UNION ALL "
        f"(SELECT {cols} FROM ln WHERE NOT is_corr EXCEPT ALL SELECT {cols} FROM ln WHERE is_corr)"
        ")) "
        "SELECT count(*) FROM s "
        "LEFT JOIN has_orig h ON h.corp_code = s.corp_code AND h.bsns_year = s.bsns_year "
        "AND h.fs_div = s.fs_div AND h.rcept_no = s.rcept_no "
        "LEFT JOIN diff x ON x.corp_code = s.corp_code AND x.bsns_year = s.bsns_year "
        "AND x.fs_div = s.fs_div AND x.rcept_no = s.rcept_no "
        "WHERE h.rcept_no IS NULL OR x.rcept_no IS NOT NULL")


# 기간 정본으로 쓰는 main 문서의 자격 — `.sql` `doc` CTE 의 WHERE 와 같다(tests 가 대조).
DOC_QUALIFIED_PRED = ("{a}.member_role = 'main' AND {a}.period_to IS NOT NULL "
                      "AND {a}.period_from IS NOT NULL "
                      "AND {a}.doc_acode IN ('11011', '11012', '11013')")
# 산출 행의 판(o.rcept_no)에 자격 있는 자기 문서가 있는가.
_OWN_DOC = ("EXISTS (SELECT 1 FROM stg_doc_meta m0 WHERE m0.rcept_no = o.rcept_no AND "
            + DOC_QUALIFIED_PRED.format(a="m0") + ")")
# 기간 문서의 증인 접수(rcept_no → w_rcept) — 산출 행의 판 자신, 그리고 그 판에 자격 있는 자기
# 문서가 **없을 때만** `.sql` 이 기간을 빌려 오는 같은 정정 사슬(disclosure_version 링크)의 판
# (`chain_doc`, G-21 후속). 사슬은 disclosure_version 이 정정 체인을 평평하게 접는다는 전제(정정의
# orig_rcept_no 는 언제나 원본)에 기대고, 그 전제는 S11 EG3 의 `n_link_orig_invalid`·
# `n_is_correction_prefix_mismatch` 가 지킨다.
_DOC_WITNESS = ("(SELECT rcept_no, rcept_no AS w_rcept FROM \"{v}\" UNION "
                "SELECT s.rcept_no, x.rcept_no FROM disclosure_version s JOIN disclosure_version x "
                "ON coalesce(x.orig_rcept_no, x.rcept_no) = coalesce(s.orig_rcept_no, s.rcept_no))")
# 증인 문서(rcept_no → 기간) — 자격 있는 main 문서만, 그리고 '자기 문서 우선': 판에 자격 있는 자기
# 문서가 있으면 자기 문서만 증인이다. 사슬 전체를 늘 증인으로 받으면 `.sql` 이 사슬 문서를 앞세우는
# 회귀(자기 문서 12-31 인데 산출 11-30)가 통과한다(품질 검토 재현).
# **상관 없는 파생 표로 먼저 만든다** — 두 검사의 NOT EXISTS 에는 rcept_no 를 포함한 등호만 남긴다.
# 증인 조건을 상관 NOT EXISTS 안에 두면 DuckDB 1.5.5 가 stg_doc_meta 와 바깥 행을 기간 열로만 조인해
# 서버 규모에서 중간 결과가 수억 행이 된다(합성 벤치 1.0배 메모리 부족 → 이 형태 0.06초·0.33GB).
_WITNESS_DOCS = ("(SELECT c.rcept_no, m.period_to, m.period_from, m.doc_acode FROM {wit} c "
                 "JOIN stg_doc_meta m ON m.rcept_no = c.w_rcept WHERE "
                 + DOC_QUALIFIED_PRED.format(a="m")
                 + " AND (c.w_rcept = c.rcept_no OR NOT EXISTS (SELECT 1 FROM stg_doc_meta m0 "
                 "WHERE m0.rcept_no = c.rcept_no AND " + DOC_QUALIFIED_PRED.format(a="m0") + ")))")


def _vocab_sql(values: tuple[str, ...]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


def _outside_vocab(ctx: EquityGateContext, column: str, values: tuple[str, ...]) -> int:
    return _n(ctx, f'SELECT count(*) FROM "{ctx.out_view}" WHERE "{column}" IS NULL '
                   f'OR "{column}" NOT IN ({_vocab_sql(values)})')


def _counts(ctx: EquityGateContext, column: str) -> dict[str, int]:
    return {str(r[0]): int(str(r[1])) for r in ctx.con.execute(
        f'SELECT "{column}", count(*) FROM "{ctx.out_view}" GROUP BY 1 ORDER BY 1').fetchall()}


def _coverage(ctx: EquityGateContext, columns: tuple[str, ...]) -> dict[str, float]:
    """계정별 채움 비율(기록형). 커버율이 갑자기 떨어지면 대응표나 원천 서식이 바뀐 것이다."""
    if not ctx.n_out:
        return dict.fromkeys(columns, 0.0)
    sel = ", ".join(f'count("{c}")' for c in columns)
    row = ctx.con.execute(f'SELECT {sel} FROM "{ctx.out_view}"').fetchone()
    if row is None:
        return dict.fromkeys(columns, 0.0)
    return {c: round(int(str(v)) / ctx.n_out, 6) for c, v in zip(columns, row, strict=True)}


_INFERRED_RECENT_DAYS_DEFAULT = 30
# 대차 항등식 어긋남 기록(`n_bs_identity_gap_gt_1pct`)의 상대 폭 — 지표 이름이 못박은 값이고 판정에 쓰지 않는
# 기록형이라 baseline 에 등재하지 않는다(`_INFERRED_RECENT_DAYS_DEFAULT` 와 같은 취급).
_BS_IDENTITY_GAP_RATIO = 0.01
# `n_none_in_bs_other_fin_ge_10pct` 의 상대 크기 - 기록형이라 baseline 에 등재하지 않는다(위와 같은 취급).
_OTHER_FIN_LARGE_RATIO = 0.10
# 상환전환우선주 부채 줄 이름(N-116) - 차입금 합계에 넣지 않는 빚이라 합계 0 인 행에서 그 수를 남긴다
_PREFERRED_LIAB_RE = "상환전환우선주|상환우선주|전환우선주부채"
# 순이익 꼴 줄 이름(N-124) - 순이익이 빈 행에 이런 줄이 남아 있으면 이름 목록(`fin_map._NI_NAMES`)이 놓친 새 꼴이거나 값이 갈린 것이다.
# 지배 · 계속영업 · 포괄손익처럼 순이익이 아닌 줄과 손익표 밖 설명 줄은 뺀다
_NI_LIKE_RE = "순(이익|손실|손익)"
_NI_LIKE_BAN_RE = "지배|계속|중단|포괄|주당|법인세|차감전|귀속|배분|조정|비율|처분|이월|증가|감소|합계|누계|률|지분|분류|항목|관련|거래|투자|평가"


def _inferred_recent(ctx: EquityGateContext) -> dict[str, object]:
    """최근 접수 구간에서 `period_end_basis='inferred'` 인 채택 행의 비율 (DEFECT-F01).

    창의 상한은 이 표의 `max(available_date)`(= 최신 접수일)이고 하한은 거기서
    `inferred_recent_days`(기본 30일)를 뺀 날이다 — 날짜를 상수로 박으면 매일 사람이 올려야
    한다(규칙 e1.15.0 의 날짜 파생화와 같은 규약). 임계 `fin_std_inferred_recent_ratio_max` 가
    baseline 에 없으면 `over_max = 0` 으로 두어 **기록형**으로만 남는다 — 상수를 등재하는 순간
    폐기형이 된다. **배포 순서 주의**: 문서층이 뒤처진 상태에서 임계를 켜면 최근 구간이 100%
    `inferred` 라 `fin_std` 가 매일 폐기된다.

    가장 최근 접수일(`available_date = max`)의 추정 행은 **본문 대기**로 보고 분자에서 뺀다(`n_pending`,
    기록형). 본문 파일은 접수 뒤 1~3시간 지나 열려 접수 당일 저녁에는 정상적으로 없다 — 분기보고서가 몰린
    2026-11-13 저녁에 그날 접수분만으로 22.5% 가 되어 저녁 판이 전 거래일 공시로 나갔다. 수집기는 접수 7일
    안의 014 를 다시 부르므로(`backfill_docs.RETRY_014_DAYS`) 하루 지나서도 추정으로 남은 행은 그대로 센다.
    """
    v = ctx.out_view
    days = ctx.baseline.get(ctx.rule.name, "inferred_recent_days")
    n_days = int(str(days)) if days is not None else _INFERRED_RECENT_DAYS_DEFAULT
    ratio_max = ctx.baseline.get(ctx.rule.name, "fin_std_inferred_recent_ratio_max")
    row = ctx.con.execute(
        f'WITH w AS (SELECT max(available_date) - INTERVAL {n_days} DAY AS lo, '
        f'max(available_date) AS hi FROM "{v}") '
        'SELECT CAST((SELECT CAST(lo AS DATE) FROM w) AS VARCHAR), '
        'count(*) FILTER (WHERE o.available_date > (SELECT lo FROM w)), '
        'count(*) FILTER (WHERE o.available_date > (SELECT lo FROM w) '
        "AND o.available_date < (SELECT hi FROM w) AND o.period_end_basis = 'inferred'), "
        'count(*) FILTER (WHERE o.available_date = (SELECT hi FROM w) '
        "AND o.period_end_basis = 'inferred') "
        f'FROM "{v}" o').fetchone()
    if row is None:
        raise RuntimeError(f"gate query returned no row — table={ctx.rule.name} "
                           "metric=inferred_recent")
    recent_from, n_recent, n_inferred = str(row[0]), int(str(row[1])), int(str(row[2]))
    n_pending = int(str(row[3]))
    ratio = (n_inferred / n_recent) if n_recent else None
    over = int(ratio_max is not None and ratio is not None
               and ratio > float(str(ratio_max)))
    return {"recent_from": recent_from, "days": n_days, "n_recent": n_recent,
            "n_inferred": n_inferred, "n_pending": n_pending, "ratio": ratio,
            "ratio_max": None if ratio_max is None else float(str(ratio_max)),
            "over_max": over}


def install_declarations(con: duckdb.DuckDBPyConnection, rule: EquityTable) -> None:
    """`.sql` 이 읽는 표시 단위 어휘를 `_display_unit` 으로 올린다(`EquityTable.declarations`)."""
    con.execute("CREATE OR REPLACE TEMP TABLE _display_unit AS SELECT unnest(?::BIGINT[]) AS unit",
                [list(DISPLAY_UNITS)])


def _owners_sign_opposite_sql(owners: str, net_income: str, eps: str) -> str:
    """지배순이익의 부호가 순이익 · 기본EPS 와 둘 다 반대인가(셋 다 0 이 아님) — `.sql` 의 판정과 같은 뜻이다."""
    return (f"({owners} <> 0 AND sign({owners}) = -sign({net_income}) "
            f"AND sign({owners}) = -sign({eps}))")


def _owners_sign_split(ctx: EquityGateContext) -> dict[str, object]:
    """순이익 · 기본EPS 와 부호가 둘 다 반대인 지배순이익의 갈래별 수(N-85, 기록형).

    비운 값은 산출에 없으므로 원천 줄로 다시 센다. `_sign_kept_by_nci` 는 `순이익 = 지배 + 비지배` 가 맞아 남긴
    수, `_sign_blanked_nci_mismatch` 는 비지배 줄이 있는데 식이 맞지 않아 비운 수, `_sign_blanked_no_nci` 는
    비지배 줄이 없어 비운 수다. `q4_ytd` 셋은 지배순이익이 남은 사업보고서 행에서 뺄 3분기 9개월 누계의 갈래다.
    """
    v = ctx.out_view

    def lines(concepts: list[str], column: str) -> str:
        return (f"(SELECT corp_code, bsns_year, fs_div, rcept_no, {column} AS amount FROM stg_fin "
                f"WHERE sj_div IN ('IS', 'CIS') AND {column} IS NOT NULL AND list_contains("
                f"{_list_sql(concepts)}, regexp_replace(account_id, '{CONCEPT_PREFIX_PATTERN}', '')))")

    def split(prefix: str, source: str, report: str, column: str, kept_value: str,
              net_income: str, eps: str) -> dict[str, object]:
        same_report = " AND ".join(f"{{0}}.{c} = {report}.{c}"
                                   for c in ("corp_code", "bsns_year", "fs_div", "rcept_no"))
        owners = lines(list(FIN_MAP["net_income_owners"]["concept"]), column)
        rows = ctx.con.execute(f"""
            SELECT branch, count(*) FROM (
                SELECT DISTINCT o.rcept_no, o.fs_div,
                       CASE WHEN {kept_value} IS NOT NULL THEN 'kept_by_nci'
                            WHEN EXISTS (SELECT 1 FROM {lines([NCI_CONCEPT], column)} n
                                         WHERE {same_report.format("n")})
                            THEN 'blanked_nci_mismatch' ELSE 'blanked_no_nci' END AS branch
                FROM {source} JOIN {owners} l ON {same_report.format("l")}
                WHERE {_owners_sign_opposite_sql("l.amount", net_income, eps)}
                  AND ({kept_value} IS NULL OR {kept_value} = l.amount))
            GROUP BY branch""").fetchall()
        counts = {str(b): int(n) for b, n in rows}
        return {f"{prefix}_sign_{b}": counts.get(b, 0)
                for b in ("kept_by_nci", "blanked_nci_mismatch", "blanked_no_nci")}

    return {
        **split("n_net_income_owners", f'"{v}" o', "o", "thstrm_amount", "o.net_income_owners",
                "o.net_income", "o.eps_basic"),
        **split("n_net_income_owners_q4_ytd",
                f"(SELECT * FROM \"{v}\" WHERE report_code = '11011' "
                f'AND net_income_owners IS NOT NULL) o JOIN "{v}" q ON q.corp_code = o.corp_code '
                "AND q.fs_div = o.fs_div AND q.report_code = '11014' "
                "AND q.period_end = last_day(o.period_end - INTERVAL 3 MONTH)", "q",
                "thstrm_add_amount", "(o.net_income_owners - o.net_income_owners_q4_derived)",
                "(o.net_income - o.net_income_q4_derived)", "(o.eps_basic - o.eps_basic_q4_derived)"),
    }


def _net_income_null_named_line(ctx: EquityGateContext) -> int:
    """순이익이 빈 행 가운데 그 보고서 손익표에 순이익 꼴 이름 줄(`_NI_LIKE_RE`)이 값과 함께 있는 행(기록형, N-124).
    늘면 회사가 새 이름 꼴을 쓰기 시작한 것이다 - 이름 목록에 더할지 줄을 보고 정한다."""
    return _n(ctx, f"""SELECT count(*) FROM "{ctx.out_view}" o
        WHERE o.net_income IS NULL AND EXISTS (
            SELECT 1 FROM stg_fin l WHERE l.rcept_no = o.rcept_no AND l.corp_code = o.corp_code
              AND l.fs_div = o.fs_div AND l.sj_div IN ('IS', 'CIS') AND l.thstrm_amount IS NOT NULL
              AND regexp_matches(l.account_nm_norm, '{_NI_LIKE_RE}')
              AND NOT regexp_matches(l.account_nm_norm, '{_NI_LIKE_BAN_RE}'))""")


def _negatives(ctx: EquityGateContext, columns: tuple[str, ...]) -> dict[str, int]:
    """칸별 음수 행 수(기록형). 잔액 칸의 음수는 원본 오류 신호이고, 현금흐름 칸은 회사마다 부호 관례가 갈린다."""
    sel = ", ".join(f'count(*) FILTER (WHERE "{c}" < 0)' for c in columns)
    row = ctx.con.execute(f'SELECT {sel} FROM "{ctx.out_view}"').fetchone()
    if row is None:
        return dict.fromkeys(columns, 0)
    return {c: int(str(n)) for c, n in zip(columns, row, strict=True)}


# 차입 유입 · 상환 칸이 받지 않는 현금흐름표 줄(N-116) - 단기 · 장기 구분이 없는 일반 줄과 전환사채 줄
_GENERIC_BORROW_CONCEPTS = ("ProceedsFromBorrowingsClassifiedAsFinancingActivities",
                            "RepaymentsOfBorrowingsClassifiedAsFinancingActivities")
_GENERIC_BORROW_NMS = ("차입금의증가", "차입금의차입", "차입금의상환", "차입금의감소")
_CB_FLOW_CONCEPTS = ("ProceedsFromConvertibleBonds", "RepaymentsOfConvertibleBonds",
                     "ProceedsFromIssuingConvertibleBonds")
_CB_FLOW_NMS = ("전환사채의발행", "전환사채의상환", "전환사채의증가", "전환사채의감소")


def _borrow_flow_lines(ctx: EquityGateContext) -> dict[str, object]:
    """받지 않은 차입 줄의 크기(기록형, N-116).

    `n_cf_generic_borrow_only` = 단기 · 장기 유입 · 상환 네 칸이 다 비었는데 구분 없는 '차입금의 차입 · 상환' 줄이 있는 행,
    `n_cf_cb_only` = 사채 발행 · 상환 두 칸이 다 비었는데 전환사채 유입 · 상환 줄이 있는 행,
    `n_lt_current_line_unpicked` = 유동성장기 상환 이름 줄이 있는데 `lt_current_repaid_ytd` 가 빈 행(두 줄의 값이 갈린 모호),
    `n_none_in_bs_other_fin_ge_10pct` = 차입금 합계가 0(`none_in_bs`)인데 '기타금융부채' 줄 합이 부채총계의 10% 이상인 행
    (이자 · 차입 현금흐름 증거가 없어 0 으로 둔 것 - 빚이 숨었을 수 있다),
    `n_none_in_bs_preferred_liab_line` = 차입금 합계가 0 인데 상환전환우선주 부채 줄이 있는 행(합계는 그 빚을 넣지 않는다),
    `n_borrowings_parts_bad_sum` = 구성 칸이 음수이거나 합이 부채총계를 넘어 `unmapped` 로 둔 행.
    """
    v = ctx.out_view
    concept = f"regexp_replace(account_id, '{CONCEPT_PREFIX_PATTERN}', '')"
    gen = (f"({concept} IN ({_vocab_sql(_GENERIC_BORROW_CONCEPTS)}) "
           f"OR account_nm_norm IN ({_vocab_sql(_GENERIC_BORROW_NMS)}))")
    cb = (f"({concept} IN ({_vocab_sql(_CB_FLOW_CONCEPTS)}) "
          f"OR account_nm_norm IN ({_vocab_sql(_CB_FLOW_NMS)}))")
    cur = f"account_nm_norm IN ({_vocab_sql(LT_CURRENT_REPAID_NMS)})"
    other_fin = ("((account_nm_norm LIKE '%기타%금융부채%' OR account_nm_norm LIKE '%기타%금융채무%') "
                 "AND NOT regexp_matches(account_nm_norm, '비금융|매입채무|미지급'))")
    big = ctx.con.execute(f"""
        WITH f AS (
            SELECT corp_code, bsns_year, fs_div, rcept_no,
                   sum(abs(thstrm_amount)) FILTER (WHERE {other_fin}) AS oth,
                   bool_or(thstrm_amount <> 0 AND regexp_matches(account_nm_norm, '{_PREFERRED_LIAB_RE}')) AS pref
            FROM stg_fin
            WHERE sj_div = 'BS' AND thstrm_amount IS NOT NULL
              AND ({other_fin} OR regexp_matches(account_nm_norm, '{_PREFERRED_LIAB_RE}'))
            GROUP BY corp_code, bsns_year, fs_div, rcept_no)
        SELECT count(*) FILTER (WHERE f.oth >= {_OTHER_FIN_LARGE_RATIO} * abs(o.total_liab)),
               count(*) FILTER (WHERE f.pref)
        FROM "{ctx.out_view}" o
        JOIN f ON f.corp_code = o.corp_code AND f.bsns_year = o.bsns_year
              AND f.fs_div = o.fs_div AND f.rcept_no = o.rcept_no
        WHERE o.borrowings_parts_basis = 'none_in_bs'""").fetchone()
    parts = [f'"{m}"' for m in BORROWINGS_PARTS]
    bad = _n(ctx, f'SELECT count(*) FROM "{v}" WHERE least({", ".join(parts)}) < 0 OR '
                  + " + ".join(f"coalesce({c}, 0)" for c in parts) + " > total_liab")
    row = ctx.con.execute(f"""
        WITH g AS (
            SELECT corp_code, bsns_year, fs_div, rcept_no,
                   bool_or({gen}) AS has_gen, bool_or({cb}) AS has_cb,
                   bool_or({cur}) AS has_cur
            FROM stg_fin
            WHERE sj_div = 'CF' AND thstrm_amount IS NOT NULL AND ({gen} OR {cb}
                  OR {cur})
            GROUP BY corp_code, bsns_year, fs_div, rcept_no)
        SELECT count(*) FILTER (WHERE g.has_gen AND o.st_borrow_proceeds_ytd IS NULL
                                AND o.st_borrow_repaid_ytd IS NULL AND o.lt_borrow_proceeds_ytd IS NULL
                                AND o.lt_borrow_repaid_ytd IS NULL),
               count(*) FILTER (WHERE g.has_cb AND o.bonds_proceeds_ytd IS NULL
                                AND o.bonds_repaid_ytd IS NULL),
               count(*) FILTER (WHERE g.has_cur AND o.lt_current_repaid_ytd IS NULL)
        FROM "{v}" o
        JOIN g ON g.corp_code = o.corp_code AND g.bsns_year = o.bsns_year
              AND g.fs_div = o.fs_div AND g.rcept_no = o.rcept_no""").fetchone()
    if row is None:
        raise RuntimeError(f"gate query returned no row - table={ctx.rule.name} metric=borrow_flow_lines")
    return {"n_cf_generic_borrow_only": int(str(row[0])), "n_cf_cb_only": int(str(row[1])),
            "n_lt_current_line_unpicked": int(str(row[2])),
            "n_none_in_bs_other_fin_ge_10pct": int(str(big[0])) if big is not None else 0,
            "n_none_in_bs_preferred_liab_line": int(str(big[1])) if big is not None else 0,
            "n_borrowings_parts_bad_sum": bad}


def _cf_q_guard_nulled(ctx: EquityGateContext) -> dict[str, int]:
    """분기 현금흐름 새 15칸에서 앞 누계와 부호가 다르거나(`CF_Q_SIGN_GUARDED`) 한 방향 칸의 누계 크기가 줄어(`CF_Q_ONE_WAY`)
    `_q` 를 비운 행 수(기록형, N-116). 직전 보고서는 산출 행에서 `.sql` 의 `cfprev` 와 같은 대응표로 찾는다."""
    v = ctx.out_view
    q1 = int(str(ctx.baseline.require(ctx.rule.name, "quarter_months")))
    prior = " ".join(f"WHEN '{cur}' THEN '{pre}'" for cur, pre in CF_PRIOR_REPORT.items())
    sel = ", ".join(
        f'count(*) FILTER (WHERE sign(s."{m}") * sign(p."{m}") < 0'
        + (f' OR abs(s."{m}") < abs(p."{m}")' if m in CF_Q_ONE_WAY else "") + ")"
        for m in CF_Q_SIGN_GUARDED)
    row = ctx.con.execute(f"""
        SELECT {sel}
        FROM "{v}" s
        JOIN "{v}" p ON p.corp_code = s.corp_code AND p.fs_div = s.fs_div
         AND p.report_code = CASE s.report_code {prior} END
         AND p.period_end = last_day(s.period_end - INTERVAL {q1} MONTH)
        WHERE s.report_code <> '11013'
          AND NOT (s.report_code = '11011' AND s.period_start > p.period_end)""").fetchone()
    if row is None:
        raise RuntimeError(f"gate query returned no row - table={ctx.rule.name} metric=cf_q_guard_nulled")
    return {m.removesuffix("_ytd") + "_q": int(str(n)) for m, n in zip(CF_Q_SIGN_GUARDED, row, strict=True)}


def _cf_q_line_changed(ctx: EquityGateContext) -> dict[str, int]:
    """분기 현금흐름 새 15칸에서 앞 · 이번 보고서가 뜻 낱말(`CF_Q_MEANING_WORDS`)이 다른 줄을 골라 `_q` 를 비운 행 수(기록형,
    N-116 5차). 산출 행에는 줄 이름이 없어 남은 까닭으로 센다 - 두 누계가 다 있고 부호 · 한 방향 가드(`n_cf_q_guard_nulled`)와
    짧은 사업보고서에 걸리지 않았는데 `_q` 가 빈 행이다."""
    v = ctx.out_view
    q1 = int(str(ctx.baseline.require(ctx.rule.name, "quarter_months")))
    prior = " ".join(f"WHEN '{cur}' THEN '{pre}'" for cur, pre in CF_PRIOR_REPORT.items())
    sel = ", ".join(
        f'count(*) FILTER (WHERE s."{m}" IS NOT NULL AND p."{m}" IS NOT NULL AND s."{m.removesuffix("_ytd")}_q" IS NULL'
        f' AND NOT (sign(s."{m}") * sign(p."{m}") < 0'
        + (f' OR abs(s."{m}") < abs(p."{m}")' if m in CF_Q_ONE_WAY else "") + "))"
        for m in CF_Q_SIGN_GUARDED)
    row = ctx.con.execute(f"""
        SELECT {sel}
        FROM "{v}" s
        JOIN "{v}" p ON p.corp_code = s.corp_code AND p.fs_div = s.fs_div
         AND p.report_code = CASE s.report_code {prior} END
         AND p.period_end = last_day(s.period_end - INTERVAL {q1} MONTH)
        WHERE s.report_code <> '11013'
          AND NOT (s.report_code = '11011' AND s.period_start > p.period_end)""").fetchone()
    if row is None:
        raise RuntimeError(f"gate query returned no row - table={ctx.rule.name} metric=cf_q_line_changed")
    return {m.removesuffix("_ytd") + "_q": int(str(n)) for m, n in zip(CF_Q_SIGN_GUARDED, row, strict=True)}


def eg3_fin_std(ctx: EquityGateContext) -> GateResult:
    """EG3-P01 보강 — 어휘 폐쇄 · 기간 판정 재계산 · 파생 부분합 금지 · 계정 커버율(기록형).

    기간 판정 재계산은 `.sql` 의 tie-break 를 베끼지 않는다 — "증인 접수의 main 문서 중 **어느 한
    행**이 이 `period_end`(그리고 그 행의 개월 수가 이 `report_code`)를 준다"는 존재 명제로 본다.
    증인 접수는 그 판 자신이고, 판에 자격 있는 자기 문서가 없을 때만 같은 정정 사슬의 판이다
    (`_DOC_WITNESS`·`_WITNESS_DOCS`, e1.25.0). 사슬로 보충한 규모는 기록형
    `n_period_end_chain_doc`.
    `stg_doc_meta` 가 rcept_no 당 main 을 둘 이상 갖는지는 `n_doc_meta_multi_main` 이 기록한다.
    """
    v = ctx.out_view
    wd = _WITNESS_DOCS.format(wit=_DOC_WITNESS.format(v=v))
    q1 = int(str(ctx.baseline.require(ctx.rule.name, "quarter_months")))
    inferred = _inferred_recent(ctx)
    checks = {
        # DEFECT-F01(09-19 감사) — 문서층(`stg_doc_meta`)이 뒤처지면 신규 재무 그룹이
        # `period_end` 정본을 잃고 `corp.fiscal_month` 추정으로 폴백한다. 결산월이 어긋나거나
        # 없는 법인은 후보가 0개라 `period_unresolved` 로 격리 — **행째로 사라진다**(8/31 이후
        # 그룹 14 -> 10). 기존 게이트는 전부 못 잡는다: EG7 격리 비율 1.28% < 임계 3% ·
        # `n_by_period_end_basis` 는 임계 없음 · `n_period_end_not_document` 는
        # `period_end_basis='document'` 행만 보므로 정의상 0. 상수 미등재면 기록만 한다.
        "n_period_end_inferred_recent_over_max": inferred["over_max"],
        "n_vintage_outside_vocab": _outside_vocab(ctx, "vintage_kind", (VINTAGE_KIND,)),
        "n_report_code_outside_vocab": _outside_vocab(ctx, "report_code", REPORT_CODE_VOCAB),
        "n_fs_div_outside_vocab": _outside_vocab(ctx, "fs_div", FS_DIV_VOCAB),
        "n_period_basis_outside_vocab": _outside_vocab(ctx, "period_end_basis",
                                                       PERIOD_END_BASIS_VOCAB),
        "n_revenue_basis_outside_vocab": _outside_vocab(ctx, "revenue_basis",
                                                        REVENUE_BASIS_VOCAB),
        "n_capex_basis_outside_vocab": _outside_vocab(ctx, "capex_basis",
                                                      CAPEX_BASIS_VOCAB),
        "n_currency_not_krw": _n(ctx, f'SELECT count(*) FROM "{v}" WHERE currency <> \'KRW\''),
        "n_restated_unknown_false": _n(ctx, f'SELECT count(*) FROM "{v}" '
                                            "WHERE restated_unknown IS DISTINCT FROM TRUE"),
        # `period_end` = stg_doc_meta.period_to 정본 (document 근거 행 — 판 자신, 자기 문서가
        # 없을 때만 같은 사슬)
        "n_period_end_not_document": _n(
            ctx, f'SELECT count(*) FROM "{v}" o WHERE o.period_end_basis = \'document\' '
                 f"AND NOT EXISTS (SELECT 1 FROM {wd} w WHERE w.rcept_no = o.rcept_no "
                 "AND w.period_to = o.period_end "
                 "AND w.period_from IS NOT DISTINCT FROM o.period_start)"),
        # 1Q/3Q 판정 — doc_acode 11013 은 개월 수로만 갈린다
        "n_report_code_month_mismatch": _n(
            ctx, f'SELECT count(*) FROM "{v}" o WHERE o.period_end_basis = \'document\' '
                 f"AND NOT EXISTS (SELECT 1 FROM {wd} w WHERE w.rcept_no = o.rcept_no "
                 "AND w.period_to = o.period_end "
                 "AND w.period_from = o.period_start AND o.report_code = "
                 "(CASE WHEN w.doc_acode <> '11013' THEN w.doc_acode "
                 f"WHEN date_diff('month', w.period_from, w.period_to) + 1 <= {q1} "
                 "THEN '11013' ELSE '11014' END))"),
        "n_period_end_after_rcept": _n(ctx, f'SELECT count(*) FROM "{v}" '
                                            "WHERE period_end > rcept_dt"),
        # 자산총계 0 이하 행은 산출에 남지 않는다(e1.32.0 연구 DB S1-c `total_asset_nonpositive` 격리) —
        # 자산을 분모로 쓰는 비율이 무한대·NULL 이 되고 손익 0 이 TTM 에 섞인다.
        "n_total_asset_nonpositive": _n(ctx, f'SELECT count(*) FROM "{v}" '
                                             "WHERE total_asset <= 0"),
        # 공개일 = 판 접수번호의 stage 공개일(`stg_disclosure.available_date` — 원천 rcept_dt 와
        # 접수번호 날짜 중 늦은 쪽, E08·J-41). 예외는 원본 공시일을 승계한 정정본(09-30) 하나이고
        # 그 행은 공개일이 더 이르다 — 늦거나 NULL 이 갈리면 규칙이 어긋난 것이다.
        # 이름은 옛 정의(rcept_dt 와 비교)를 그대로 둔다(게이트 출력 계약). 비교 축은 e1.25.0 부터
        # stage 공개일이다 — J-41 재제출본은 `available_date > rcept_dt` 가 정상이다.
        "n_available_ne_rcept_dt": _n(ctx, f'SELECT count(*) FROM "{v}" o '
                                           "WHERE (o.available_date IS NULL) <> "
                                           "(o.rcept_dt IS NULL) "
                                           f"OR o.available_date > {_RCEPT_STAGE_AVAIL_MAX}"),
        # 접수번호의 stage 공개일보다 이른 행(= 승계 행)은 `.sql` 의 `redate` 를 베끼지 않고 링크·날짜와
        # **원장 값**으로 다시 증언받는다(e1.32.0 연구 DB S1-b — 값 증거 없는 승계는 look-ahead).
        "n_orig_filing_unwitnessed": _n(ctx, _orig_filing_unwitnessed_sql(v)),
        # 파생 블록 — 구성 보고서가 넷이 아니면 q4 값이 남아 있으면 안 된다(부분합 금지)
        "n_q4_partial_sum": _n(
            ctx, f'SELECT count(*) FROM "{v}" WHERE coalesce(q4_derived_n_rows, 0) < 4 AND ('
                 + " OR ".join(f'"{c}" IS NOT NULL' for c in Q4_COLUMNS) + ")"),
        "n_q4_on_non_annual": _n(ctx, f'SELECT count(*) FROM "{v}" '
                                      "WHERE report_code <> '11011' AND "
                                      "(q4_derived_n_rows IS NOT NULL OR "
                                      "q4_derived_available_date IS NOT NULL)"),
        # 4분기 매출은 음수가 될 수 없다(e1.32.0 연구 DB S1-d) — 같은 기준인데 음수면 `.sql` 이 손익 4분기를 비운다.
        "n_q4_negative_revenue": _n(ctx, f'SELECT count(*) FROM "{v}" '
                                         "WHERE revenue_q4_derived < 0"),
        # 라벨과 NULL 모양 — 라벨은 성립한 4분기(사업보고서 · 구성 넷)에만, 어휘 안에서 붙고, 비웠다고 말한 계정은
        # 비어 있어야 한다(기준 불일치 = 매출 · 음수 매출 = 손익 전부).
        "n_q4_basis_label_conflict": _n(
            ctx, f'SELECT count(*) FROM "{v}" WHERE '
                 "(q4_derived_basis IS NOT NULL) <> "
                 "coalesce(report_code = '11011' AND q4_derived_n_rows = 4, FALSE) "
                 f"OR q4_derived_basis NOT IN ({_vocab_sql(Q4_DERIVED_BASIS_VOCAB)}) "
                 "OR (q4_derived_basis = 'revenue_basis_mismatch' "
                 "AND revenue_q4_derived IS NOT NULL) "
                 "OR (q4_derived_basis = 'negative_revenue' AND ("
                 + " OR ".join(f'"{c}" IS NOT NULL' for c in Q4_COLUMNS) + "))"),
        # 짧은 사업보고서는 현금흐름 분기 차분을 만들지 않는다(N-116). `.sql` 은 직전 보고서 기간 말 뒤에 시작했는지로
        # 가르고, 이 검사는 그 부분집합(직전 분기 말 뒤에 시작한 3개월 미만 회계연도)을 다시 센다 - 0 이어야 한다
        "n_cf_q_short_annual": _n(
            ctx, f'SELECT count(*) FROM "{v}" WHERE report_code = \'11011\' '
                 f"AND period_start > last_day(period_end - INTERVAL {q1} MONTH) AND ("
                 + " OR ".join(f'"{c}" IS NOT NULL' for c in CF_Q_COLUMNS) + ")"),
        # 차입금 합계(N-116) - 근거 어휘가 닫혀 있고, 값이 없는 행은 사유가, 0 은 `none_in_bs` 가 말해야 한다.
        # 차입 흐름이 있는 `none_in_bs` 의 10% 규칙(`borrow_zero_residual_ratio_max`)은 여기서 다시 재지 않는다 -
        # 규칙이 쓰는 유입 · 유출은 현금흐름표의 차입 · 사채 이름 줄을 끝말로 모은 값(`fin_std.sql` `borrow_cf`)이라
        # 산출의 흐름 칸(`*_borrow_*_ytd` · `bonds_*_ytd`)과 같지 않고 표에 없다. 경계는 시험이 본다(재검토 12-28)
        "n_borrowings_parts_basis_outside_vocab": _outside_vocab(ctx, "borrowings_parts_basis",
                                                                 BORROWINGS_PARTS_BASIS_VOCAB),
        "n_borrowings_parts_basis_conflict": _n(
            ctx, f'SELECT count(*) FROM "{v}" WHERE (borrowings_parts_sum IS NULL) <> '
                 f"(borrowings_parts_basis IN ({_vocab_sql(BORROWINGS_PARTS_NULL_REASONS)})) "
                 "OR (borrowings_parts_basis = 'none_in_bs' AND borrowings_parts_sum <> 0)"),
        "n_cf_q_partial": _n(
            ctx, f'SELECT count(*) FROM "{v}" WHERE report_code <> \'11013\' '
                 "AND coalesce(cf_q_n_rows, 0) < 2 AND ("
                 + " OR ".join(f'"{c}" IS NOT NULL' for c in CF_Q_COLUMNS) + ")"),
        # 파생 available_date 는 구성 행의 max 라 자기 행보다 앞설 수 없다(DESIGN §3)
        "n_derived_available_before_row": _n(
            ctx, f'SELECT count(*) FROM "{v}" WHERE '
                 "q4_derived_available_date < available_date "
                 "OR cf_q_available_date < available_date"),
        # 매출 대체 근거는 표준 태그가 없을 때만 붙는다. 값이 없는 행은 **사유 어휘**여야
        # 한다(T-H) — 값이 있는데 사유가 붙거나 그 반대면 라벨이 거짓말을 한 것이다.
        "n_revenue_basis_conflict": _n(
            ctx, f'SELECT count(*) FROM "{v}" WHERE (revenue IS NULL) <> '
                 f"(revenue_basis IN ({_vocab_sql(REVENUE_BASIS_NULL_REASONS)}))"),
        # 직전 회계연도 기준 — 어휘는 같고, 직전 해가 없으면 NULL 이다
        "n_revenue_basis_prev_outside_vocab": _n(
            ctx, f'SELECT count(*) FROM "{v}" WHERE revenue_basis_prev IS NOT NULL '
                 f"AND revenue_basis_prev NOT IN ({_vocab_sql(REVENUE_BASIS_VOCAB)})"),
        # 채워진 값은 산출에 실제로 남은 직전 회계연도 행이 증언해야 한다
        "n_revenue_basis_prev_unwitnessed": _n(
            ctx, f'SELECT count(*) FROM "{v}" o WHERE o.revenue_basis_prev IS NOT NULL '
                 f'AND NOT EXISTS (SELECT 1 FROM "{v}" p WHERE {PREV_FY_PREDICATE} '
                 "AND p.revenue_basis = o.revenue_basis_prev)"),
        # 반대 방향 — 직전 회계연도 기준이 하나로 모이는데 비워 두면 조인이 끊긴 것이다
        "n_revenue_basis_prev_missing": _n(
            ctx, f'SELECT count(*) FROM "{v}" o WHERE o.revenue_basis_prev IS NULL AND ('
                 f'SELECT count(DISTINCT p.revenue_basis) FROM "{v}" p '
                 f"WHERE {PREV_FY_PREDICATE}) = 1"),
    }
    metrics: dict[str, object] = {
        # corp.fiscal_month 검산 — **기록형**이다. `corp.fiscal_month` 는 현재값 스냅샷이라
        # 결산월을 바꾼 법인의 과거 사업보고서는 정상적으로 어긋난다(DESIGN §11 "결산월 변경은
        # 문서 period_to 로 해소"). 폐기형으로 두면 그 법인 하나가 서버 빌드를 죽인다.
        # **기록형**. 원본 공시일을 승계한 정정본 수(09-30, e1.32.0 부터 값 증거가 있는 것만) —
        # 정정일 편향을 얼마나 되돌렸나.
        # 축은 원천 `rcept_dt` 그대로다(계산 불변). e1.25.0 의 J-41 행(`available_date >
        # rcept_dt`)은 세지 않고, 승계 행도 정정의 원천 rcept_dt 가 원본 공개일보다 이른 드문
        # 재제출본이면 빠진다 — 판정 축(stage 공개일)의 승계 검사는 `n_orig_filing_unwitnessed` 다.
        "n_available_orig_filing": _n(ctx, f'SELECT count(*) FROM "{v}" '
                                           "WHERE available_date < rcept_dt"),
        # **기록형**. 기간을 같은 정정 사슬의 문서로 보충한 행(자기 접수에 자격 있는 문서가 없는
        # document 행, G-21 후속) — 보충 규모가 빌드마다 보이게.
        "n_period_end_chain_doc": _n(ctx, f'SELECT count(*) FROM "{v}" o '
                                          "WHERE o.period_end_basis = 'document' "
                                          f"AND NOT {_OWN_DOC}"),
        "n_fiscal_month_mismatch": _n(
            ctx, f'SELECT count(*) FROM "{v}" o JOIN corp c USING (corp_code) '
                 "WHERE o.report_code = '11011' AND c.fiscal_month IS NOT NULL "
                 "AND month(o.period_end) <> c.fiscal_month"),
        # **기록형**. 자산 = 부채 + 자본 이 1% 넘게 어긋난 행(e1.32.0 연구 DB S1-c). 격리하지 않고 판정에도
        # 쓰지 않는다 — 삼성생명 2025 3Q −3% 같은 대형사의 TTM 을 네 분기 지우는 비용이 오차보다 크다.
        "n_bs_identity_gap_gt_1pct": _n(
            ctx, f'SELECT count(*) FROM "{v}" WHERE total_asset > 0 '
                 "AND total_liab IS NOT NULL AND total_equity IS NOT NULL "
                 "AND abs(CAST(total_asset AS DOUBLE) - CAST(total_liab AS DOUBLE) "
                 "- CAST(total_equity AS DOUBLE)) "
                 f"> {_BS_IDENTITY_GAP_RATIO} * CAST(total_asset AS DOUBLE)"),
        # **기록형**(N-85). 원본 태그 · 부호 오류와 짧은 회계연도의 크기.
        **_owners_sign_split(ctx),
        "n_op_profit_eq_revenue": _n(
            ctx, f'SELECT count(*) FROM "{v}" WHERE op_profit = revenue AND revenue <> 0'),
        "n_interest_expense_negative": _n(
            ctx, f'SELECT count(*) FROM "{v}" WHERE interest_expense < 0'),
        "n_annual_not_12_months": _n(
            ctx, f"SELECT count(*) FROM \"{v}\" WHERE report_code = '11011' "
                 "AND date_diff('day', period_start, period_end) + 1 "
                 f"NOT BETWEEN {FISCAL_YEAR_MIN_DAYS} AND {FISCAL_YEAR_MAX_DAYS}"),
        "n_annual_period_start_missing": _n(
            ctx, f"SELECT count(*) FROM \"{v}\" WHERE report_code = '11011' "
                 "AND period_start IS NULL"),
        # 재수집 판본 접힌 수(기록형) — 0 이 아니면 stage 가 같은 자연키를 여러 번 실었다.
        "n_stg_fin_dup_natural_key": _n(
            ctx, "SELECT coalesce(sum(c - 1), 0) FROM (SELECT count(*) AS c FROM stg_fin "
                 "GROUP BY corp_code, bsns_year, reprt_code, fs_div, sj_div, account_id, "
                 "account_detail, ord HAVING c > 1)"),
        "n_disclosure_dup_rcept": _n(
            ctx, "SELECT coalesce(sum(c - 1), 0) FROM (SELECT count(*) AS c "
                 "FROM stg_disclosure GROUP BY rcept_no HAVING c > 1)"),
        # rcept_no 당 main 문서가 둘 이상이면 `.sql` 의 tie-break 가 실제로 작동한 것이다
        "n_doc_meta_multi_main": _n(
            ctx, "SELECT count(*) FROM (SELECT rcept_no FROM stg_doc_meta "
                 "WHERE member_role = 'main' GROUP BY 1 HAVING count(*) > 1)"),
        "n_by_report_code": _counts(ctx, "report_code"),
        "n_by_fs_div": _counts(ctx, "fs_div"),
        "n_by_period_end_basis": _counts(ctx, "period_end_basis"),
        # 최근 접수 구간의 추정 폴백(DEFECT-F01). 창은 이 표의 `max(available_date)` 에서
        # 유도한다 — 날짜를 상수로 박으면 매일 사람이 올려야 한다(e1.15.0 날짜 파생화 규약).
        "recent_from": inferred["recent_from"],
        "inferred_recent_days": inferred["days"],
        "n_recent_rows": inferred["n_recent"],
        "n_period_end_inferred_recent": inferred["n_inferred"],
        "n_period_end_inferred_pending": inferred["n_pending"],
        "ratio_period_end_inferred_recent": inferred["ratio"],
        "fin_std_inferred_recent_ratio_max": inferred["ratio_max"],
        "n_by_revenue_basis": _counts(ctx, "revenue_basis"),
        "n_by_revenue_basis_prev": _counts(ctx, "revenue_basis_prev"),
        # **기록형**. `ppe_parts` 행 수가 자산별 합 규칙이 실제로 복구한 크기다(DQ-8 GA2).
        "n_by_capex_basis": _counts(ctx, "capex_basis"),
        # **기록형**. 매출 기준이 해를 넘기며 바뀐 행·법인 수 — 「가짜 성장률」이 날 수 있는
        # 구간의 크기다. 여기서 버리지 않는다(그 판정은 팩터층 몫, WORKFLOW §0-2).
        "n_revenue_basis_changed": _n(
            ctx, f'SELECT count(*) FROM "{v}" WHERE revenue_basis_prev IS NOT NULL '
                 "AND revenue_basis_prev <> revenue_basis"),
        "n_corp_revenue_basis_changed": _n(
            ctx, f'SELECT count(DISTINCT corp_code) FROM "{v}" '
                 "WHERE revenue_basis_prev IS NOT NULL "
                 "AND revenue_basis_prev <> revenue_basis"),
        "coverage_by_account": _coverage(ctx, ACCOUNTS),
        # **기록형**(N-116). 새 칸의 음수 행 수 · 차입금 합계 근거 분포 · 법인세 항등식 어긋남 · 받지 않은 차입 줄의 크기
        "n_negative_by_account": _negatives(ctx, ADDED_ACCOUNTS_N116),
        "n_by_borrowings_parts_basis": _counts(ctx, "borrowings_parts_basis"),
        "coverage_borrowings_parts_sum": _coverage(ctx, ("borrowings_parts_sum",)),
        # **기록형**(N-124). 순이익이 빈 행인데 손익표에 순이익 꼴 줄이 남은 행 - 이름 목록이 놓친 꼴을 드러낸다
        "n_net_income_null_named_line": _net_income_null_named_line(ctx),
        "n_income_tax_identity_gap_gt_1pct": _n(
            ctx, f'SELECT count(*) FROM "{v}" WHERE income_tax_expense IS NOT NULL '
                 "AND pretax_income IS NOT NULL AND net_income IS NOT NULL "
                 "AND abs(pretax_income - income_tax_expense - net_income) "
                 f"> {_BS_IDENTITY_GAP_RATIO} * greatest(abs(pretax_income), abs(net_income))"),
        **_borrow_flow_lines(ctx),
        "n_cf_q_guard_nulled": _cf_q_guard_nulled(ctx),
        "n_cf_q_line_changed": _cf_q_line_changed(ctx),
        "coverage_q4_derived": _coverage(ctx, Q4_COLUMNS),
        "coverage_cf_q": _coverage(ctx, CF_Q_COLUMNS),
        "n_q4_complete": _n(ctx, f'SELECT count(*) FROM "{v}" WHERE q4_derived_n_rows = 4'),
        # **기록형**(e1.32.0 연구 DB S1-d). 성립한 4분기의 라벨 분포 — 게이트가 비운 묶음의 크기다.
        "n_by_q4_derived_basis": _counts(ctx, "q4_derived_basis"),
        # **기록형**. 반기·3분기 '3개월' 칸이 누계인 분기 행 — `v_fin_latest` 가 그 분기를 품은 TTM 을 비운다.
        "n_flow_3m_is_ytd": _n(ctx, f'SELECT count(*) FROM "{v}" WHERE flow_3m_is_ytd'),
        "rcept_lag_p50": _f(ctx, "SELECT quantile_cont(date_diff('day', period_end, rcept_dt), "
                                 f'0.5) FROM "{v}"'),
        "rcept_lag_p99": _f(ctx, "SELECT quantile_cont(date_diff('day', period_end, rcept_dt), "
                                 f'0.99) FROM "{v}"'),
        "rcept_lag_max": _f(ctx, "SELECT max(date_diff('day', period_end, rcept_dt)) "
                                 f'FROM "{v}"'),
        # 모집단 밖으로 빠진 원천 그룹 — 표준계정 행이 하나도 없는 (corp, year, reprt, fs_div)
        "n_group_without_account_std": _n(
            ctx, "SELECT count(*) FROM (SELECT corp_code, bsns_year, reprt_code, fs_div "
                 "FROM stg_fin GROUP BY ALL HAVING NOT bool_or(account_std))"),
        "n_accounts_declared": len(ACCOUNTS),
        "vintage_kind_vocab": list(VINTAGE_KIND_VOCAB),   # 4A 는 첫 값 하나만 낸다
        "reject_by_reason": dict(ctx.reject_by_reason),
    }
    bad = {k: n for k, n in checks.items() if n}
    merged: dict[str, object] = {**checks, **metrics}
    if not bad:
        return GateResult("EG3_fin_std", GateStatus.PASS,
                          "어휘·기간 판정·파생 불변식 성립", merged)
    return GateResult("EG3_fin_std", GateStatus.FAIL,
                      "; ".join(f"{k}={n}" for k, n in sorted(bad.items())), merged)


eg3_fin_std.gate_name = "EG3_fin_std"       # type: ignore[attr-defined]


# ── EG8_fin_std — 예상 대상 기준 그룹별 커버리지 (T-H 1단계, 2026-09-28) ───────
# 분모가 「만들어진 행」이면 대응 실패가 보이지 않는다. DQ-6(은행·보험 템플릿의 순이익이 전건
# NULL — 계정 코드가 달랐다)도 DQ-8(capex 311사 NULL)도 EG7 격리 비율 3% 를 넘지 않았다:
# 그 행들은 **격리된 것이 아니라 값만 빈 채 채택**됐기 때문이다. 그래서 분모를 그룹의
# **예상 대상**(채택 행 + 격리 행)으로 두고 그룹마다 유효 비율을 기록한 뒤 직전 판과 견준다.
#
# 그룹 축 = `fs_div` × 템플릿 × `report_code`. 템플릿은 `.sql` 의 `req` CTE 와 **같은 술어**를
# 게이트가 `stg_fin` 위에서 되풀이 계산한 것이다(게이트는 `.sql` 을 베끼지 않는다는 규약 —
# EG3 의 기간 판정 재계산과 같다). 요구 태그는 `fin_map.REVENUE_FALLBACK` 의 `require` 가
# 정본이고, 둘 다 가진 법인은 **banking** 으로 센다(템플릿 축은 매출 tier 보다 거친 축이다 —
# tier 는 보험이 먼저지만 여기서 갈라 보려는 것은 계정 서식이고 은행 서식이 더 흔하다).
COVERAGE_METRICS: tuple[str, ...] = ("revenue", "op_profit", "net_income", "total_asset",
                                     "cf_operating_ytd", "capex_ytd",
                                     # N-116 의 새 칸 - 직전 판에 없는 칸은 판정 축이 없어 첫 판은 건너뛴다
                                     *ADDED_ACCOUNTS_N116, "borrowings_parts_sum")
TEMPLATE_STANDARD = "standard"
_TEMPLATE_BY_BASIS: dict[str, str] = {"banking_gross": "banking",
                                      "insurance_gross": "insurance"}
_TEMPLATE_ORDER: tuple[str, ...] = ("banking", "insurance")      # 앞에서 먼저 판정한다


def _template_tags() -> tuple[tuple[str, str], ...]:
    by_template = {_TEMPLATE_BY_BASIS[str(fb["basis"])]: str(fb["require"][0])
                   for fb in REVENUE_FALLBACK}
    return tuple((t, by_template[t]) for t in _TEMPLATE_ORDER)


TEMPLATE_TAGS: tuple[tuple[str, str], ...] = _template_tags()
TEMPLATE_VOCAB: tuple[str, ...] = (*_TEMPLATE_ORDER, TEMPLATE_STANDARD)
# `account_id` → concept. `.sql` 의 `fin` CTE 와 같은 판이어야 게이트가 같은 그룹을 본다.
CONCEPT_PREFIX_PATTERN = "^(ifrs-full_|ifrs_|dart_)"
_GROUP_SEP = "|"
_REPORT_CODE_UNKNOWN = "unknown"           # 기간 미해소로 격리된 행의 자리
_COV_VIEW = "_eg8_fin_std_coverage"
GATE_NAME_EG8 = "EG8_fin_std"

# 판정 규칙 자체이지 조정 상수가 아니라 baseline 에 등재하지 않는다(`_INFERRED_RECENT_DAYS_
# DEFAULT` 와 같은 취급). 플랜 §11 T-H 가 고정한 숫자다.
_COVERAGE_MIN_EXPECTED = 20      # 기록·판정 대상 그룹의 예상 대상 하한 (작은 그룹은 잡음이다)
_COVERAGE_FAIL_DROP = 0.5        # 폐기형 낙폭
_COVERAGE_WARN_DROP = 0.05       # 기록형 경보 낙폭
_COVERAGE_WARN_MIN_ROWS = 5      # 경보 최소 영향 건수(추정)
_COVERAGE_EXAMPLES = 3           # 경보마다 붙는 대표 사례 수
_COVERAGE_DETAIL_MAX = 5         # FAIL detail 한 줄에 펴는 항목 수(전량은 metrics 에 있다)


def _coverage_source_sql(ctx: EquityGateContext) -> str:
    """채택 행 ∪ 격리 행에 그룹 축 라벨을 붙인 뷰의 SQL."""
    concept = f"regexp_replace(account_id, '{CONCEPT_PREFIX_PATTERN}', '')"
    flags = ",\n           ".join(
        f"coalesce(bool_or({concept} = '{tag}') FILTER (WHERE sj_div IN ('IS', 'CIS')), FALSE)"
        f" AS has_{name}" for name, tag in TEMPLATE_TAGS)
    group_flags = ", ".join(f"bool_or(r.has_{name}) AS has_{name}" for name, _ in TEMPLATE_TAGS)
    case = " ".join(f"WHEN t.has_{name} THEN '{name}'" for name, _ in TEMPLATE_TAGS)
    cols = ", ".join(f'o."{m}"' for m in COVERAGE_METRICS)
    parts = [
        f"SELECT o.corp_code, o.bsns_year, o.period_end, o.fs_div,\n"
        f"       coalesce(o.report_code, '{_REPORT_CODE_UNKNOWN}') AS report_code,\n"
        f"       CASE {case} ELSE '{TEMPLATE_STANDARD}' END AS template,\n"
        f"       {adopted} AS adopted, {cols}\n"
        f'FROM "{view}" o\n'
        "LEFT JOIN tg t ON t.corp_code = o.corp_code AND t.bsns_year = o.bsns_year\n"
        " AND t.fs_div = o.fs_div AND t.rcept_no = o.rcept_no"
        for view, adopted in ((ctx.out_view, "TRUE"), (ctx.reject_view, "FALSE"))
        if view is not None]
    # `tg` 의 키는 `.sql` 의 `grp`(그룹당 최신 접수 max(rcept_no), G-21)과 같은 자리다 — 산출에는
    # `reprt_code` 가 없고(1Q·3Q 는 `doc_acode` 로 다시 갈린다) `rcept_no` 가 그 그룹의 이름표다.
    # 그룹 = 요청 키 + 보고서 기간(`disclosure_version.period_label`, e1.36.0 · N-74) — `grp` 처럼 접수마다 먼저 접는다.
    return ("WITH tr AS (\n"
            "    SELECT corp_code, bsns_year, reprt_code, fs_div, rcept_no,\n"
            f"           {flags}\n"
            "    FROM stg_fin\n"
            "    GROUP BY corp_code, bsns_year, reprt_code, fs_div, rcept_no\n"
            "), tg AS (\n"
            "    SELECT r.corp_code, r.bsns_year, r.fs_div, max(r.rcept_no) AS rcept_no,\n"
            f"           {group_flags}\n"
            "    FROM tr r\n"
            "    LEFT JOIN disclosure_version p ON p.rcept_no = r.rcept_no\n"
            "    GROUP BY r.corp_code, r.bsns_year, r.reprt_code, r.fs_div, coalesce(p.period_label, '')\n"
            ")\n" + "\nUNION ALL\n".join(parts))


def _coverage_measure(ctx: EquityGateContext) -> tuple[dict[str, dict[str, object]],
                                                       dict[str, object]]:
    """그룹별 (예상 대상, 채택, 계정별 유효 건수·비율) 과 전체 합계."""
    sel = ", ".join(f'count("{m}") FILTER (WHERE adopted)' for m in COVERAGE_METRICS)
    rows = ctx.con.execute(
        f'SELECT fs_div, template, report_code, count(*), count(*) FILTER (WHERE adopted), {sel} '
        f'FROM "{_COV_VIEW}" GROUP BY 1, 2, 3 ORDER BY 1, 2, 3').fetchall()
    by_group: dict[str, dict[str, object]] = {}
    t_expected = t_adopted = 0
    t_valid = dict.fromkeys(COVERAGE_METRICS, 0)
    for r in rows:
        key = _GROUP_SEP.join(str(x) for x in r[:3])
        n_expected, n_adopted = int(str(r[3])), int(str(r[4]))
        valid = {m: int(str(r[5 + i])) for i, m in enumerate(COVERAGE_METRICS)}
        by_group[key] = {
            "n_expected": n_expected, "n_adopted": n_adopted,
            "metrics": {m: {"n_valid": n, "ratio": round(n / n_expected, 6) if n_expected else 0.0}
                        for m, n in valid.items()}}
        t_expected += n_expected
        t_adopted += n_adopted
        for m, n in valid.items():
            t_valid[m] += n
    total: dict[str, object] = {
        "n_expected": t_expected, "n_adopted": t_adopted,
        "metrics": {m: {"n_valid": n, "ratio": round(n / t_expected, 6) if t_expected else 0.0}
                    for m, n in t_valid.items()}}
    return by_group, total


def _coverage_examples(ctx: EquityGateContext, group: str, metric: str) -> list[str]:
    """그 그룹에서 값이 비어 있는 채택 행의 grain 키 — 경보를 사람이 바로 좇을 수 있게."""
    fs_div, template, report_code = group.split(_GROUP_SEP)
    rows = ctx.con.execute(
        "SELECT corp_code || '|' || CAST(period_end AS VARCHAR) || '|' || report_code "
        f'|| \'|\' || fs_div FROM "{_COV_VIEW}" WHERE adopted AND "{metric}" IS NULL '
        "AND fs_div = ? AND template = ? AND report_code = ? "
        f"ORDER BY 1 LIMIT {_COVERAGE_EXAMPLES}", [fs_div, template, report_code]).fetchall()
    return [str(r[0]) for r in rows]


def _previous_gate_metric(ctx: EquityGateContext, gate: str, key: str) -> object | None:
    """직전 커밋 빌드가 남긴 게이트 metric(`BuildRecord.gates`). 없으면 None."""
    prev = ctx.previous
    if prev is None:
        return None
    for g in prev.gates:
        if isinstance(g, dict) and g.get("name") == gate:
            metrics = g.get("metrics")
            if isinstance(metrics, dict):
                return metrics.get(key)
    return None


def _coverage_drops(now: dict[str, dict[str, object]], prev: dict[str, object],
                    ) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """직전 판 대비 낙폭 — (폐기, 경보). 직전 판에 없던 그룹·계정은 판정 축이 없다."""
    fails: list[dict[str, object]] = []
    warns: list[dict[str, object]] = []
    for group, cur in now.items():
        old = prev.get(group)
        if not isinstance(old, dict):
            continue
        old_metrics = old.get("metrics")
        if not isinstance(old_metrics, dict):
            continue
        n_expected = int(str(cur["n_expected"]))
        cur_metrics = dict(cur["metrics"])          # type: ignore[arg-type]
        for metric in COVERAGE_METRICS:
            before_cell, after_cell = old_metrics.get(metric), cur_metrics.get(metric)
            if not isinstance(before_cell, dict) or before_cell.get("ratio") is None:
                continue
            if not isinstance(after_cell, dict):      # 계정 목록이 판 사이에 바뀐 경우
                continue
            before = float(str(before_cell["ratio"]))
            after = float(str(after_cell["ratio"]))
            drop = before - after
            if drop < _COVERAGE_WARN_DROP:
                continue
            n_affected = int(round(drop * n_expected))
            entry: dict[str, object] = {
                "group": group, "metric": metric,
                "ratio_before": before, "ratio_after": after, "drop": round(drop, 6),
                "n_expected": n_expected,
                "n_expected_before": int(str(old.get("n_expected", 0))),
                "n_valid": int(str(after_cell["n_valid"])),
                "n_affected_est": n_affected, "examples": []}
            if drop >= _COVERAGE_FAIL_DROP or (after == 0.0 and before >= _COVERAGE_FAIL_DROP):
                fails.append(entry)
            elif n_affected >= _COVERAGE_WARN_MIN_ROWS:
                warns.append(entry)
    return fails, warns


def eg8_fin_std_coverage(ctx: EquityGateContext) -> GateResult:
    """EG8_fin_std (T-H 1단계) — 그룹별 **예상 대상 대비 유효 비율**과 직전 판 대비 낙폭.

    분모는 그룹의 예상 대상(채택 + 격리)이고 분자는 채택 행 중 값이 있는 것이다. 격리 행을
    분모에 넣는 이유는 「값이 나와야 했던 대상」이 격리로 사라지는 것도 커버리지 손실이기
    때문이다(DQ-5·DEFECT-F01 이 그 유형). 격리 뷰가 없는 ctx(`reject_view is None`)에서는
    분모가 채택 행뿐이다 — 빌드 경로는 격리 0 건이어도 뷰를 만들므로 실제로는 늘 둘 다다.

    판정은 **직전 판이 있을 때만** 한다: 예상 대상 `_COVERAGE_MIN_EXPECTED` 이상인 그룹에서
    유효 비율이 `_COVERAGE_FAIL_DROP` 이상 떨어지거나, 직전이 그 값 이상이었는데 0 이 되면
    FAIL 이다. 그보다 작은 낙폭은 영향 건수가 `_COVERAGE_WARN_MIN_ROWS` 이상일 때 기록형
    경보다. 직전 판이 없으면(첫 빌드·규칙 판본 교체 직후) 기록만 한다 — 절대 수준에 임계를
    걸면 계정 서식이 원래 다른 그룹(금융 템플릿의 `gross_profit` 등)이 매번 걸린다.

    기록은 `coverage_by_group` 으로 `BuildRecord.gates` 에 실리고 **다음 빌드가 그것을 읽는다**
    (`_previous_gate_metric`). JSON 이 커지지 않게 예상 대상 하한을 넘는 그룹만 남긴다.
    """
    ctx.con.execute(f'CREATE OR REPLACE TEMP VIEW "{_COV_VIEW}" AS {_coverage_source_sql(ctx)}')
    by_group, total = _coverage_measure(ctx)
    recorded = {k: v for k, v in by_group.items()
                if int(str(v["n_expected"])) >= _COVERAGE_MIN_EXPECTED}
    prev = _previous_gate_metric(ctx, GATE_NAME_EG8, "coverage_by_group")
    fails: list[dict[str, object]] = []
    warns: list[dict[str, object]] = []
    if isinstance(prev, dict):
        fails, warns = _coverage_drops(recorded, prev)
        for e in (*fails, *warns):
            e["examples"] = _coverage_examples(ctx, str(e["group"]), str(e["metric"]))
    metrics: dict[str, object] = {
        "coverage_by_group": recorded,
        "coverage_total": total,
        "n_groups": len(by_group),
        "n_groups_recorded": len(recorded),
        "coverage_min_expected": _COVERAGE_MIN_EXPECTED,
        "coverage_fail_drop": _COVERAGE_FAIL_DROP,
        "coverage_warn_drop": _COVERAGE_WARN_DROP,
        "coverage_warn_min_rows": _COVERAGE_WARN_MIN_ROWS,
        "coverage_compared": isinstance(prev, dict),
        "previous_build": None if ctx.previous is None else ctx.previous.build_id,
        "coverage_fail": fails, "coverage_warn": warns,
        "n_coverage_fail": len(fails), "n_coverage_warn": len(warns)}
    if fails:
        # detail 은 사람이 읽는 한 줄이라 앞의 몇 건만 편다 — 전량은 metrics 에 있다.
        head = "; ".join(f"{e['group']}.{e['metric']} {e['ratio_before']} → "
                         f"{e['ratio_after']} (n_expected={e['n_expected']} "
                         f"examples={e['examples']})" for e in fails[:_COVERAGE_DETAIL_MAX])
        more = len(fails) - _COVERAGE_DETAIL_MAX
        return GateResult(GATE_NAME_EG8, GateStatus.FAIL,
                          head + (f" … +{more}" if more > 0 else ""), metrics)
    detail = ("직전 판 대비 커버리지 낙폭 없음" if isinstance(prev, dict)
              else "직전 판 기록 없음 — 커버리지 기록만")
    if warns:
        detail += f" (warn {len(warns)})"
    return GateResult(GATE_NAME_EG8, GateStatus.PASS, detail, metrics)


eg8_fin_std_coverage.gate_name = GATE_NAME_EG8      # type: ignore[attr-defined]


def eg6_fin_std(ctx: EquityGateContext) -> GateResult:
    """EG6-P08 — `fin_std` ⋈ `disclosure_version` 무매칭률의 12월 결산 / 비12월 결산 비대칭.

    비12월 결산 법인의 무매칭률이 12월 결산보다 크게 높으면 `period_end` 후보 규칙이 결산월을
    잘못 잡은 것이다. GATES 초안은 `disclosure_version.bsns_year`·`reprt_code` 로 조인했지만
    v1.2 의 `disclosure_version` 은 그 축을 갖지 않는다(grain 이 `rcept_no`) — **접수번호로**
    직접 조인한다(GATES §9 기록).
    """
    v = ctx.out_view
    sql = (f'SELECT (c.fiscal_month = 12) AS dec_fy, count(*) AS n, '
           "count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM disclosure_version d "
           f'WHERE d.rcept_no = o.rcept_no)) AS n_nonmatch FROM "{v}" o '
           "JOIN corp c USING (corp_code) WHERE c.fiscal_month IS NOT NULL GROUP BY 1")
    rows = {bool(r[0]): (int(str(r[1])), int(str(r[2])))
            for r in ctx.con.execute(sql).fetchall()}
    dec_n, dec_bad = rows.get(True, (0, 0))
    non_n, non_bad = rows.get(False, (0, 0))
    dec_rate = (dec_bad / dec_n) if dec_n else None
    non_rate = (non_bad / non_n) if non_n else None
    gap = abs(non_rate - dec_rate) if (dec_rate is not None and non_rate is not None) else None
    metrics: dict[str, object] = {
        "n_dec_fy": dec_n, "n_dec_fy_nonmatch": dec_bad, "dec_nonmatch_rate": dec_rate,
        "n_nondec_fy": non_n, "n_nondec_fy_nonmatch": non_bad, "nondec_nonmatch_rate": non_rate,
        "nonmatch_rate_gap": gap}
    cap = require_const(ctx, "nonmatch_rate_gap_max", metrics)
    metrics["nonmatch_rate_gap_max"] = cap
    if gap is None:
        return GateResult("EG6_fin_std", GateStatus.SKIP, "no_coverage", metrics)
    ok = gap <= cap
    return GateResult("EG6_fin_std", GateStatus.PASS if ok else GateStatus.FAIL,
                      "결산월별 무매칭률 비대칭 이내" if ok else
                      f"nonmatch rate gap {gap:.6f} > max {cap} "
                      f"(non-dec {non_bad}/{non_n} vs dec {dec_bad}/{dec_n})", metrics)


eg6_fin_std.gate_name = "EG6_fin_std"       # type: ignore[attr-defined]


_VALUE_COLUMNS: dict[str, str] = ({m: "DECIMAL(38,4)" for m in ACCOUNTS}
                                  | {c: "DECIMAL(38,4)" for c in Q4_COLUMNS}
                                  | {c: "DECIMAL(38,4)" for c in CF_Q_COLUMNS})

# ── S19 필드 선언 (DESIGN §4-7 · FIELD_MAP §2 `financial.*` + §3 내부 스코프) ──
# 랙 **1 세션**: `available_date = rcept_dt` 는 접수 *날짜* 이지 시각이 아니고(원천 `stg_fin`·
# `stg_doc_meta`·`stg_disclosure` 가 전부 stage `lag_known=false`), 장 마감 뒤 접수된 보고서를
# 그날 지식으로 쓰면 look-ahead 다. 단위는 전부 원(KRW) — stage 가 이미 환산했다(§4-4).
# `frequency='report'` 이고 기간 어휘는 `report_code` 가 정한다(11011 12개월 · 11012~14 3개월 손익,
# 현금흐름은 전부 연초누계 — DEFECT-C02).
FIN_LAG_SESSIONS = 1
_FIN_DISCLOSURE = "정기보고서 접수일(rcept_dt) — 접수 시각 미제공이라 1 세션 뒤부터 쓴다"


def _fin(field_id: str, column: str, label: str, unit: str, value_type: str, evidence: str,
         *, scope: str = "field_map", requires_confirmation: bool = False) -> FieldProfile:
    """`fin_std` 계정 한 줄. 랙·PIT·빈도·커버 축은 이 테이블 전체가 같다."""
    return FieldProfile(
        field_id=field_id, columns=(column,), label=label, unit=unit, value_type=value_type,
        frequency="report", recommended_lag_sessions=FIN_LAG_SESSIONS, recommended_lag_days=1,
        point_in_time=True, requires_confirmation=requires_confirmation,
        disclosure_basis=_FIN_DISCLOSURE, evidence=evidence, coverage_axis="table_rows",
        scope=scope)


# 분기 현금흐름 새 15칸의 `_q` 설명(N-116 4차) - `_ytd` 칸 설명 끝에 붙인다
_CF_Q_NOTE = (" 부호는 원본 그대로다(회사마다 유출을 음수 · 양수로 적는다). 분기 차분 `_q` 는 앞 누계와 부호가 다르면 "
              "비운다 - 차가 두 값의 합으로 부푼다. 앞 · 이번 보고서가 고른 줄 이름의 뜻 낱말(단기 · 장기 · 사채 · 투자부동산 · "
              "무형)이 다르면 차가 4분기 값이 아니라 비운다(EG3 n_cf_q_line_changed).")
_CF_Q_ONE_WAY_NOTE = " 한 방향으로만 쌓이는 칸이라 누계 크기가 앞보다 줄어도 `_q` 를 비운다(EG3 n_cf_q_guard_nulled)."


FIELDS_FIN: tuple[FieldProfile, ...] = (
    # FIELD_MAP §2 의 8 (레지스트리가 요구하는 것). 흐름 계정 5(매출·매출총이익·영업이익·순이익·
    # 영업현금)의 **값은 v_fin_latest 의 ttm_*(최근 4분기 합)** 이다(#212). 여기 columns 는 그 TTM 을
    # 만드는 원 계정이고 커버율 축으로만 쓴다 — TTM 커버율은 이 값보다 낮을 수 있다.
    _fin("financial.book_equity", "total_equity", "자본총계", "KRW", "amount",
         "fin_std.total_equity ← 표준계정 자본총계. 지배주주지분은 financial.equity_owners."),
    _fin("financial.net_income", "net_income", "당기순이익(TTM)", "KRW", "amount",
         "값은 v_fin_latest.ttm_net_income — 연속 4분기가 공시일 기준으로 다 보일 때만 서는 "
         "최근 4분기 합이다(#212). 원 계정은 분기 3개월·사업보고서 12개월이라(report_code 가 "
         "기간을 정한다) 그대로 내면 종목마다 기간이 섞인다. fin_std 에 ttm 컬럼은 없다(합성은 "
         "뷰가 한다). 4분기 파생은 net_income_q4_derived."),
    _fin("financial.revenue", "revenue", "매출액(TTM)", "KRW", "amount",
         "값은 v_fin_latest.ttm_revenue(최근 4분기 합, #212). 금융업은 ifrs-full_Revenue 가 성립하지 않아 행마다 financial.revenue_basis 가 산출 "
         "규칙을 남긴다. **소비 규약** — ① 횡단면은 revenue_basis='standard' 끼리만 견주고 "
         "은행·보험 합산분(banking_gross·insurance_gross)은 업종 안에서만 쓴다. "
         "② financial.revenue_basis_prev 와 다르면 성장률은 결측으로 버린다. 값은 그대로 "
         "내보내고 임계는 소비자가 정한다(WORKFLOW §0-2). 근거는 서버 현판 93,986행 실측 — "
         "기준 분포 standard 92,861행/2,951법인 · unavailable 718/173 · banking_gross 269/39 · "
         "insurance_gross 138/13 (T-H 이전 판의 실측 — 그 뒤로 unavailable 718 은 "
         "no_is_statement·unmapped 둘로 갈려 나간다). 오늘 상장 보통주 2,308 중 합산식으로 "
         "매출을 내는 27종목이 "
         "시총 330조(5.6%)이고(BLOCKED_FACTORS §5-1), standard 와 합산식을 섞어 쓴 법인이 20 · "
         "직전 회계연도 대비 기준이 바뀐 행이 367(136법인)이다. 그중 합산식이 끼어든 것은 "
         "18법인 46건 — 삼성카드 2024 standard 4.38조 → 2025 banking_gross 3.84조(가짜 −12%) · "
         "메리츠금융지주 46.6조 → 14.1조(−70%) · 한국금융지주 21.2조 → 5.9조(−72%) · "
         "한화생명 2023 standard 0 → 2024 insurance_gross 24.6조(0으로 나누기)."),
    _fin("financial.total_assets", "total_asset", "자산총계", "KRW", "amount",
         "fin_std.total_asset ← 표준계정 자산총계."),
    _fin("financial.operating_income", "op_profit", "영업이익(TTM)", "KRW", "amount",
         "값은 v_fin_latest.ttm_op_profit(최근 4분기 합, #212). 영업이익 아래로는 DART 와 "
         "컨센서스가 완전히 일치한다(FACTORS §8 실측)."),
    _fin("financial.operating_cash_flow", "cf_operating_ytd", "영업활동현금흐름(TTM)",
         "KRW", "amount",
         "값은 v_fin_latest.ttm_cf_operating — 분기 차분 축(cf_operating_q) 4행 합이다(#212). "
         "원장 현금흐름은 보고서 종류와 무관하게 연초누계라(DEFECT-C02) 3·6·9·12개월이 섞여 "
         "손익 TTM 과 짝이 맞지 않았다. 분기 차분은 직전 보고서가 없으면 NULL 이라 결측이 손익 "
         "TTM 보다 많을 수 있다. columns 의 cf_operating_ytd 는 커버율 축이고, 분기 차분 원값은 "
         "내부 스코프 필드 financial.cf_operating_q 다."),
    _fin("financial.total_liabilities", "total_liab", "부채총계", "KRW", "amount",
         "fin_std.total_liab ← 표준계정 부채총계."),
    _fin("financial.gross_profit", "gross_profit", "매출총이익(TTM)", "KRW", "amount",
         "값은 v_fin_latest.ttm_gross_profit(최근 4분기 합, #212). fin_map.FIN_MAP['gross_profit'](concept GrossProfit·nm 매출총이익) 실재 — 24계정에 "
         "실었다(DESIGN §10 P30). 금융업은 매출총이익 개념이 없어 결측이 정상이다."),
    # 매출 기준 두 축 — 계정이 아니라 **라벨**이다. `financial.revenue` 의 소비 규약이 이 둘을
    # 읽으라고 말하므로 선언하지 않으면 규약이 지킬 수 없는 약속이 된다(값만 내고 근거를 안 내는
    # 상태). 어휘는 REVENUE_BASIS_VOCAB 로 닫혀 있고 임계·판정은 넣지 않는다.
    _fin("financial.revenue_basis", "revenue_basis", "매출 산출 기준", "", "category",
         "fin_std.revenue_basis ∈ {standard, banking_gross, insurance_gross, consensus, "
         "no_is_statement, unmapped}. 매출이 NULL 인 행은 반드시 뒤의 두 **사유** 중 "
         "하나이고(EG3 n_revenue_basis_conflict), 합산식은 require 태그가 있을 때만 "
         "발동한다(보험 → 은행 순). no_is_statement = 손익계산서(IS·CIS) 행이 아예 없다 · "
         "unmapped = 표는 있는데 대응표가 못 잡았다(값이 갈려 모호한 것 포함) — 고칠 대상이 "
         "원천인지 대응표인지를 가르는 축이다(2026-09-28 T-H, 그 전에는 둘 다 unavailable). "
         "PSR·영업이익률을 한 순위표에 섞을 수 있는지는 이 라벨을 보고 소비자가 정한다.",
         scope="internal"),
    _fin("financial.revenue_basis_prev", "revenue_basis_prev", "직전 회계연도 매출 산출 기준",
         "", "category",
         "같은 법인·같은 report_code·같은 fs_div 의 bsns_year − 1 행이 쓴 기준. 직전 해가 "
         "없거나 그 해 기준이 갈리면 NULL 이다. revenue_basis 와 다르면 매출 시계열이 끊긴 "
         "것이므로 성장률(G01)을 결측 처리하라 — equity 는 판정하지 않고 두 라벨만 싣는다. "
         "EG3 의 n_revenue_basis_changed·n_corp_revenue_basis_changed 가 끊긴 구간의 크기를 "
         "기록한다.", scope="internal"),
    # capex 기준(DQ-8, 2026-09-26) — 같은 사정의 라벨이다. 자산별 줄을 합한 뒤에는 값만 보고는
    # 출처를 알 수 없으므로 산출 규칙을 행에 싣는다. 어휘는 CAPEX_BASIS_VOCAB 로 닫혀 있다.
    _fin("financial.capex_basis", "capex_basis", "유형자산 취득 산출 기준", "", "category",
         "fin_std.capex_basis ∈ {standard, ppe_parts, ppe_incl_invprop, none_in_cf, "
         "no_cf_statement, unmapped}. standard = 집계 한 줄"
         "(ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities 또는 "
         "'유형자산의 취득') · ppe_parts = 자산별 줄(dart_PurchaseOf* 9종 + 표준계정코드 미사용 "
         "이름 48종)의 **크기 합**(부호가 섞여 sum_abs, 언제나 양수). 09-26 실측에서 같은 회사가 "
         "둘 다 적는 경우는 0건이라 합이 곧 집계이고 "
         "(FY2025 결측 311사 중 211사 복구), 사용권자산·무형자산은 집계 줄 정의(PPE) "
         "밖이라 제외한다. ppe_incl_invprop = 유형자산과 투자부동산을 한 줄로 적은 회사(7사) — "
         "정의가 다르므로 standard·ppe_parts 와 **섞어 횡단면을 세우면 안 된다**. "
         "none_in_cf = 현금흐름표는 있는데 유형자산 취득 줄이 없어(리스·무형만 있거나 집계 줄이 "
         "값 공란) 0 으로 읽은 것 — 값은 0 이고 결측이 아니다. 값이 NULL 인 행의 **사유**는 "
         "둘로 갈린다(2026-09-28 T-H, 그 전에는 둘 다 unavailable): no_cf_statement = 영업·투자 "
         "소계가 둘 다 없어 현금흐름표를 읽은 적이 없다(0 규칙의 분모 밖이라 「안 샀다」 와 "
         "섞으면 안 된다) · unmapped = 표는 있는데 대응표가 못 잡았다 — 고칠 대상이 원천인지 "
         "대응표인지를 가른다. FCF(Q05) 를 시계열로 쓸 때 기준이 바뀌는 구간은 이 라벨로 "
         "가른다.",
         scope="internal"),
    # equity 내부 스코프 — FIELD_MAP §3 이 "dataset_profile(S19)이 노출 여부를 정한다" 한 16계정
    _fin("financial.cost_of_sales", "cost_of_sales", "매출원가", "KRW", "amount",
         "equity 내부 스코프. 매출총이익 = 매출 − 매출원가 검산 축.", scope="internal"),
    _fin("financial.pretax_income", "pretax_income", "법인세비용차감전순이익", "KRW", "amount",
         "equity 내부 스코프.", scope="internal"),
    _fin("financial.net_income_owners", "net_income_owners", "지배주주순이익", "KRW", "amount",
         "equity 내부 스코프. 연결 기준 ROE 분자를 지배주주로 볼 때 쓴다.", scope="internal"),
    _fin("financial.eps_basic", "eps_basic", "기본주당순이익", "KRW", "amount",
         "equity 내부 스코프. **주식분할 미조정**(원장 그대로 — 삼성전자 2018 1분기 85,435 vs "
         "사업보고서 6,461)이라 시계열로 쓰려면 adj_factor 가 필요하다(FIELD_MAP §3).",
         scope="internal", requires_confirmation=True),
    _fin("financial.equity_owners", "equity_owners", "지배주주지분", "KRW", "amount",
         "equity 내부 스코프.", scope="internal"),
    _fin("financial.cash", "cash", "현금및현금성자산", "KRW", "amount",
         "equity 내부 스코프. FACTORS 정본 V07(순현금비율)·Q08(NOA)의 재료.", scope="internal"),
    _fin("financial.inventories", "inventories", "재고자산", "KRW", "amount",
         "equity 내부 스코프.", scope="internal"),
    _fin("financial.current_assets", "current_assets", "유동자산", "KRW", "amount",
         "equity 내부 스코프.", scope="internal"),
    _fin("financial.current_liabilities", "current_liab", "유동부채", "KRW", "amount",
         "equity 내부 스코프.", scope="internal"),
    _fin("financial.lease_liabilities", "lease_liab", "리스부채", "KRW", "amount",
         "equity 내부 스코프.", scope="internal"),
    _fin("financial.borrowings", "borrowings", "차입금", "KRW", "amount",
         "equity 내부 스코프. GAP-02 의 3계정 중 하나 — V05(EV/EBITDA)·V07·Q08 이 여기에 매달려 "
         "있고 실재 여부는 S19 커버율이 판정한다(GATES §6 EG10).", scope="internal"),
    _fin("financial.depreciation", "depreciation", "감가상각비", "KRW", "amount",
         "equity 내부 스코프. GAP-02 3계정 중 하나 — V05(EBITDA 분모)의 재료.", scope="internal"),
    _fin("financial.interest_expense", "interest_expense", "이자비용", "KRW", "amount",
         "equity 내부 스코프. GAP-02 3계정 중 하나 — Q07(이자보상배율)의 재료.", scope="internal"),
    _fin("financial.cf_operating_q", "cf_operating_q", "영업활동현금흐름(분기 차분)", "KRW",
         "amount",
         "equity 내부 스코프. 직전 보고서 누계와의 차라 직전 판본이 없으면 NULL 이고 "
         "cf_q_n_rows 가 구성 수를 남긴다(FIELD_MAP §2).",
         scope="internal", requires_confirmation=True),
    _fin("financial.cf_investing", "cf_investing_ytd", "투자활동현금흐름(연초누계)", "KRW",
         "amount", "equity 내부 스코프.", scope="internal"),
    _fin("financial.cf_financing", "cf_financing_ytd", "재무활동현금흐름(연초누계)", "KRW",
         "amount", "equity 내부 스코프.", scope="internal"),
    _fin("financial.capex", "capex_ytd", "유형자산 취득(연초누계)", "KRW", "amount",
         "equity 내부 스코프. FACTORS 정본 Q05(FCF 수익률)의 재료.", scope="internal"),
    # N-116 재무 34칸 - 전부 equity 내부 스코프다. 엑셀 · 모델이 읽는 칸은 바뀌지 않는다
    _fin("financial.income_tax_expense", "income_tax_expense", "법인세비용", "KRW", "amount",
         "equity 내부 스코프(N-116). 법인세수익(비용) 같은 거꾸로 붙은 이름 줄은 부호 뜻이 갈려 받지 않는다.", scope="internal"),
    _fin("financial.finance_costs", "finance_costs", "금융비용", "KRW", "amount",
         "equity 내부 스코프(N-116). '영업외비용' 이름 줄은 받지 않는다.", scope="internal"),
    _fin("financial.sga", "sga", "판매비와관리비", "KRW", "amount",
         "equity 내부 스코프(N-116). '영업비용' 이름 줄은 판관비보다 넓어 받지 않는다. 이름이 판관비 일부('판매비' · '관리비' · "
         "'일반관리비' · '일반영업비용' 등)인 줄은 받지 않는다. 판관비 전체를 '관리비' 한 줄로 적은 회사(98행 · 약 5사)도 비어 있다.",
         scope="internal"),
    _fin("financial.eps_diluted", "eps_diluted", "희석주당순이익", "KRW", "amount",
         "equity 내부 스코프(N-116). **주식분할 미조정**(eps_basic 과 같다). 우선주 · 중단영업 · 계속영업 하나만의 주당이익('계속사업' · "
         "'증단' 표기 포함)과 '희석' 없는 기본 주당이익 줄은 받지 않는다. 희석 줄이 없고 '기본및희석' 한 줄이면 그 값이다.",
         scope="internal", requires_confirmation=True),
    _fin("financial.ppe", "ppe", "유형자산", "KRW", "amount",
         "equity 내부 스코프(N-116). 사용권자산을 함께 적은 회사의 값이 섞인다(e1.45.0 검토 144행 · 15사).", scope="internal"),
    _fin("financial.intangible_assets", "intangible_assets", "무형자산", "KRW", "amount",
         "equity 내부 스코프(N-116). 영업권을 묶은 ID 줄도 1차 ID 줄이 없을 때 받아 영업권이 섞인다(721행 · 150사).",
         scope="internal"),
    _fin("financial.retained_earnings", "retained_earnings", "이익잉여금(결손금)", "KRW", "amount",
         "equity 내부 스코프(N-116). 결손금 줄은 음수로 싣는다. 이름이 '결손금' 뿐인 줄의 양수는 부호를 잘못 적었는지 "
         "이름이 틀렸는지 가를 수 없어 비운다.", scope="internal"),
    _fin("financial.nci_equity", "nci_equity", "비지배지분", "KRW", "amount",
         "equity 내부 스코프(N-116).", scope="internal"),
    _fin("financial.borrowings_st", "borrowings_st", "단기차입금", "KRW", "amount",
         "equity 내부 스코프(N-116). 차입 ID 가 붙어도 이름에 빚 낱말이 없는 줄은 받지 않는다.", scope="internal"),
    _fin("financial.borrowings_lt", "borrowings_lt", "장기차입금", "KRW", "amount",
         "equity 내부 스코프(N-116). 차입 ID 가 붙어도 이름에 빚 낱말이 없는 줄은 받지 않는다.", scope="internal"),
    _fin("financial.borrowings_lt_current", "borrowings_lt_current", "유동성장기차입금 · 유동성장기부채", "KRW", "amount",
         "equity 내부 스코프(N-116). '유동성장기부채' 줄은 유동성사채를 품을 수 있다. 차입 ID 가 붙어도 이름에 빚 낱말이 "
         "없는 줄은 받지 않는다.", scope="internal"),
    _fin("financial.bonds", "bonds", "사채", "KRW", "amount",
         "equity 내부 스코프(N-116). 차입 ID 가 붙어도 이름에 빚 낱말이 없는 줄은 받지 않는다.", scope="internal"),
    _fin("financial.convertible_bonds", "convertible_bonds", "전환사채", "KRW", "amount",
         "equity 내부 스코프(N-116). 차입 ID 가 붙어도 이름에 빚 낱말이 없는 줄은 받지 않는다.", scope="internal"),
    _fin("financial.short_term_instruments", "short_term_instruments", "단기금융상품", "KRW", "amount",
         "equity 내부 스코프(N-116). 같은 ID 가 붙은 '단기금융자산' · '기타금융자산' · 공정가치 금융자산 묶음 줄도 받아 "
         "단기금융상품보다 넓은 값이 섞인다(칸의 약 11%).", scope="internal"),
    _fin("financial.investments_associates", "investments_associates", "관계기업투자", "KRW", "amount",
         "equity 내부 스코프(N-116).", scope="internal"),
    _fin("financial.receivables", "receivables", "매출채권및기타채권", "KRW", "amount",
         "equity 내부 스코프(N-116). '매출채권' 만 적은 줄은 receivables_trade 로 간다.", scope="internal"),
    _fin("financial.receivables_trade", "receivables_trade", "매출채권", "KRW", "amount",
         "equity 내부 스코프(N-116). '및기타' 이름 줄은 receivables 로 간다.", scope="internal"),
    _fin("financial.payables", "payables", "매입채무및기타채무", "KRW", "amount",
         "equity 내부 스코프(N-116). '매입채무' 만 적은 줄은 payables_trade 로 간다.", scope="internal"),
    _fin("financial.payables_trade", "payables_trade", "매입채무", "KRW", "amount",
         "equity 내부 스코프(N-116). '및기타' 이름 줄은 payables 로 간다.", scope="internal"),
    _fin("financial.cf_depreciation_ytd", "cf_depreciation_ytd", "현금흐름표 감가상각비(연초누계)", "KRW", "amount",
         "equity 내부 스코프(N-116). 손익 depreciation 칸을 채우지 않는다. 무형자산 상각을 함께 적은 줄이 섞인다(131행 · 9사)." + _CF_Q_NOTE + _CF_Q_ONE_WAY_NOTE,
         scope="internal"),
    _fin("financial.cf_amortisation_ytd", "cf_amortisation_ytd", "현금흐름표 무형자산상각비(연초누계)", "KRW", "amount",
         "equity 내부 스코프(N-116)." + _CF_Q_NOTE + _CF_Q_ONE_WAY_NOTE,
         scope="internal"),
    _fin("financial.cf_interest_expense_ytd", "cf_interest_expense_ytd", "현금흐름표 이자비용 가산(연초누계)", "KRW", "amount",
         "equity 내부 스코프(N-116). '이자의 지급' 줄은 interest_paid_ytd 다." + _CF_Q_NOTE + _CF_Q_ONE_WAY_NOTE,
         scope="internal"),
    _fin("financial.interest_paid_ytd", "interest_paid_ytd", "이자의 지급(연초누계)", "KRW", "amount",
         "equity 내부 스코프(N-116)." + _CF_Q_NOTE + _CF_Q_ONE_WAY_NOTE,
         scope="internal"),
    _fin("financial.income_tax_paid_ytd", "income_tax_paid_ytd", "법인세 납부(연초누계)", "KRW", "amount",
         "equity 내부 스코프(N-116)." + _CF_Q_NOTE
         + " 환급이 섞여 누계 크기가 줄어도 `_q` 는 둔다. 환급과 납부가 엇갈린 분기도 비운다. "
           "회사가 부호를 바꿔 적은 것과 가를 수 없어서다.",
         scope="internal"),
    _fin("financial.capex_intangible_ytd", "capex_intangible_ytd", "무형자산 취득(연초누계)", "KRW", "amount",
         "equity 내부 스코프(N-116)." + _CF_Q_NOTE + _CF_Q_ONE_WAY_NOTE,
         scope="internal"),
    _fin("financial.ppe_disposal_ytd", "ppe_disposal_ytd", "유형자산 처분(연초누계)", "KRW", "amount",
         "equity 내부 스코프(N-116)." + _CF_Q_NOTE + _CF_Q_ONE_WAY_NOTE,
         scope="internal"),
    _fin("financial.lease_paid_ytd", "lease_paid_ytd", "리스부채 상환(연초누계)", "KRW", "amount",
         "equity 내부 스코프(N-116)." + _CF_Q_NOTE + _CF_Q_ONE_WAY_NOTE,
         scope="internal"),
    _fin("financial.st_borrow_proceeds_ytd", "st_borrow_proceeds_ytd", "단기차입금 차입(연초누계)", "KRW", "amount",
         "equity 내부 스코프(N-116). 같은 ID 가 붙은 장기 · 구분 없는 차입 이름 줄이 섞인다(1,165행 · 181사)." + _CF_Q_NOTE + _CF_Q_ONE_WAY_NOTE,
         scope="internal"),
    _fin("financial.st_borrow_repaid_ytd", "st_borrow_repaid_ytd", "단기차입금 상환(연초누계)", "KRW", "amount",
         "equity 내부 스코프(N-116)." + _CF_Q_NOTE + _CF_Q_ONE_WAY_NOTE,
         scope="internal"),
    _fin("financial.lt_borrow_proceeds_ytd", "lt_borrow_proceeds_ytd", "장기차입금 차입(연초누계)", "KRW", "amount",
         "equity 내부 스코프(N-116). 같은 ID 가 붙은 단기 · 구분 없는 차입 이름 줄이 섞인다(528행 · 83사)." + _CF_Q_NOTE + _CF_Q_ONE_WAY_NOTE,
         scope="internal"),
    _fin("financial.lt_borrow_repaid_ytd", "lt_borrow_repaid_ytd", "장기차입금 상환(연초누계)", "KRW", "amount",
         "equity 내부 스코프(N-116). 유동성장기 상환 줄은 lt_current_repaid_ytd 몫이다. 같은 ID 가 붙은 사채 · 단기 · 유동성 이름 줄이 섞인다(423행 · 74사)." + _CF_Q_NOTE + _CF_Q_ONE_WAY_NOTE,
         scope="internal"),
    _fin("financial.bonds_proceeds_ytd", "bonds_proceeds_ytd", "사채 발행(연초누계)", "KRW", "amount",
         "equity 내부 스코프(N-116). 전환사채 발행 줄은 받지 않는다(EG3 n_cf_cb_only)." + _CF_Q_NOTE + _CF_Q_ONE_WAY_NOTE,
         scope="internal"),
    _fin("financial.lt_current_repaid_ytd", "lt_current_repaid_ytd", "유동성장기차입금 · 유동성장기부채 상환(연초누계)",
         "KRW", "amount",
         "equity 내부 스코프(N-116). 이름 기준이고 '유동성장기부채' 는 유동성사채를 품을 수 있다." + _CF_Q_NOTE + _CF_Q_ONE_WAY_NOTE,
         scope="internal"),
    _fin("financial.bonds_repaid_ytd", "bonds_repaid_ytd", "사채 상환(연초누계)", "KRW", "amount",
         "equity 내부 스코프(N-116). 전환사채 상환 줄은 받지 않는다." + _CF_Q_NOTE + _CF_Q_ONE_WAY_NOTE,
         scope="internal"),
    _fin("financial.borrowings_parts_sum", "borrowings_parts_sum", "차입금 구성 합계", "KRW",
         "amount",
         "equity 내부 스코프(N-116). 단기차입금 · 장기차입금 · 유동성장기차입금 · 사채 · 전환사채의 "
         "합. 상환전환우선주부채 · 신종자본증권 · 리스부채 · 기타금융부채는 넣지 않는다. 0 은 차입금 · 사채가 없다는 "
         "뜻이고 다른 빚이 없다는 뜻이 아니다(EG3 n_none_in_bs_preferred_liab_line). 재무상태표에 차입 줄이 하나도 "
         "없을 때만 0 이고, 못 읽은 차입 줄이 있으면 NULL 이다 - 근거는 borrowings_parts_basis.", scope="internal"),
    _fin("financial.borrowings_parts_basis", "borrowings_parts_basis", "차입금 구성 합계 근거", "",
         "category",
         "fin_std.borrowings_parts_basis ∈ {parts, none_in_bs, no_bs_statement, unmapped}. "
         "unmapped = 다섯 칸 밖의 차입 줄(유동성사채 · '장기부채' 이름 줄, 차입 ID 가 붙은 '유동성대체' · '기타금융부채' "
         "줄 등)이 있거나 값이 갈렸거나 구성 칸이 음수 · 합이 부채총계 초과이거나, 차입 줄은 없는데 빚을 묶은 줄 · 예수부채 · 보험계약부채 · 설명 안 되는 이자가 있다. "
         "none_in_bs(0)는 차입금 · 사채가 없다는 뜻이다 - 상환전환우선주부채 · 신종자본증권 · 리스부채 · 기타금융부채는 "
         "합계에 넣지 않는다.", scope="internal"),
)


FIN_STD = register(EquityTable(
    name="fin_std",
    grain=("corp_code", "period_end", "report_code", "fs_div", "vintage_kind"),
    columns={"corp_code": "VARCHAR", "period_end": "DATE", "report_code": "VARCHAR",
             "fs_div": "VARCHAR", "vintage_kind": "VARCHAR",
             "bsns_year": "VARCHAR", "rcept_no": "VARCHAR", "rcept_dt": "DATE",
             "period_start": "DATE", "period_end_basis": "VARCHAR", "currency": "VARCHAR",
             "revenue_basis": "VARCHAR", "revenue_basis_prev": "VARCHAR",
             "capex_basis": "VARCHAR", "borrowings_parts_basis": "VARCHAR",
             "restated_unknown": "BOOLEAN",
             **{m: _VALUE_COLUMNS[m] for m in ACCOUNTS if m not in ADDED_ACCOUNTS_N116},
             **{m: _VALUE_COLUMNS[m] for m in ADDED_ACCOUNTS_N116},
             "borrowings_parts_sum": "DECIMAL(38,4)",
             **{c: _VALUE_COLUMNS[c] for c in Q4_COLUMNS},
             "q4_derived_n_rows": "BIGINT", "q4_derived_available_date": "DATE",
             "q4_derived_basis": "VARCHAR", "flow_3m_is_ytd": "BOOLEAN",
             **{c: _VALUE_COLUMNS[c] for c in CF_Q_COLUMNS},
             "cf_q_n_rows": "BIGINT", "cf_q_available_date": "DATE",
             "available_date": "DATE", "available_basis": "VARCHAR"},
    inputs=("stg_fin", "stg_doc_meta", "stg_disclosure", "disclosure_version", "corp"),
    partition_class="receipt_axis",
    partition_key_expr="CAST(substr(rcept_no, 1, 4) AS INTEGER)",
    available_rule=("stg_disclosure.available_date — 판 접수번호의 stage 공개일(derived, 원천"
                    " rcept_dt 와 접수번호 날짜 중 늦은 쪽). 원장의 원본 판 줄과 값이 같은 정정본은"
                    " 원본 공개일(available_date < rcept_dt 로 드러난다). 파생 컬럼은 구성 행 max 를"
                    " 동반"),
    # GATES §3-⑫ — 표준계정 행이 하나라도 있는 (corp, bsns_year, reprt_code, fs_div, 보고서 기간) 그룹 수.
    # 보고서 기간 = 그 접수의 `disclosure_version.period_label`(없으면 빈 값) — `sql/fin_std.sql` `grp` 와 같은 축이다
    # (e1.36.0 · N-74: 한 해에 같은 종류의 정기보고서를 두 번 이상 내는 법인은 요청 키에 기간이 다른 보고서가 겹친다)
    eg1_lhs_sql='SELECT count(*) FROM "out_pq"',
    eg1_rhs_sql=("SELECT count(*) FROM (SELECT DISTINCT f.corp_code, f.bsns_year, f.reprt_code, f.fs_div, "
                 "coalesce(p.period_label, '') FROM stg_fin f "
                 "LEFT JOIN disclosure_version p ON p.rcept_no = f.rcept_no WHERE f.account_std)"),
    sql_path=SQL_PATH,
    input_columns={
        # `account_detail`·`ord`·`observed_date` 는 재수집 판본을 접는 축이다(자연키 8열 +
        # first_write_wins) — 산출 컬럼이 아니다. `account_nm_norm` 은 stage 가 적는 공백 제거
        # 계정명(T-E)이고 `nm_exact` 우선순위가 원문 `account_nm` 과의 동일성으로 갈린다.
        # `thstrm_add_amount`(연초 누계 칸)는 4분기 파생의 9개월 누계와 누계 칸 분기 표식의 축이다(S1-d).
        "stg_fin": ("corp_code", "bsns_year", "reprt_code", "fs_div", "sj_div", "account_id",
                    "account_detail", "ord", "account_nm", "account_nm_norm", "thstrm_amount",
                    "thstrm_add_amount", "account_std", "is_krw", "currency", "rcept_no",
                    "observed_date"),
        "stg_doc_meta": ("rcept_no", "member_role", "doc_acode", "period_from", "period_to"),
        # `available_date` = stage 보정 공개일(J-41) — 공개일 축. `rcept_dt` 는 기간 판정 축.
        "stg_disclosure": ("rcept_no", "rcept_dt", "available_date", "observed_date"),
        # 링크 판본을 같이 고정한다(EG6_fin_std 무매칭 비대칭이 읽는다). `stg_rcept_dt_map` 은
        # 실재하지 않아 접수일 원천은 `stg_disclosure.rcept_dt` 다(GATES §9).
        # 정정본의 원본 공시일 승계는 정정 여부·원본 링크·첫 장 날짜 확인을 읽고, 값 대조는 `stg_fin` 의
        # 두 판 줄로 한다(e1.32.0 연구 DB S1-b — 정정 첫 장 낱말 `corr_has_fin_item` 은 읽지 않는다).
        "disclosure_version": ("rcept_no", "corp_code", "kind", "period_label", "rcept_dt",
                               "is_correction", "orig_rcept_no", "date_check"),
        "corp": ("corp_code", "fiscal_month")},
    available_basis=("derived",),
    content_date_column="period_end",
    reject_reasons=REJECT_REASONS,
    consts=("period_end_lag_max_days", "rcept_lag_p99_days", "quarter_months",
            "half_months", "three_quarter_months", "unit_scale_log10_min", "unit_scale_min_rows",
            "borrow_interest_liab_ratio_min", "borrow_lease_interest_ratio_max",
            "borrow_zero_residual_ratio_max"),
    extra_gates=(eg3_fin_std, eg8_fin_std_coverage, eg6_fin_std),
    field_profiles=FIELDS_FIN,
    declarations=install_declarations,
))

TABLES: tuple[EquityTable, ...] = (FIN_STD,)

BASELINE_SEED = Path(__file__).parent / "baseline_seed_s12.json"
"""이 슬라이스가 요구하는 상수의 초기값(절단본 실측). 승인 뒤 `baseline.json` 에 병합한다."""

__all__ = ["ACCOUNTS", "ADDED_ACCOUNTS_N116", "BORROWINGS_PARTS",
           "BORROWINGS_PARTS_BASIS_VOCAB", "BORROWINGS_PARTS_NULL_REASONS", "LT_CURRENT_REPAID_NMS", "BASELINE_SEED", "CAPEX_BASIS_NULL_REASONS", "CAPEX_BASIS_VOCAB",
           "CF_ACCOUNTS", "CF_PRIOR_REPORT",
           "CF_Q_COLUMNS", "CONCEPT_PREFIX_PATTERN", "COVERAGE_METRICS", "DOC_QUALIFIED_PRED",
           "GATE_NAME_EG8",
           "TEMPLATE_STANDARD", "TEMPLATE_TAGS", "TEMPLATE_VOCAB",
           "TIER_CAPEX_COMBINED", "TIER_CAPEX_PARTS", "TIER_CONCEPT", "TIER_CONCEPT_ALT",
           "TIER_NM",
           "TIER_REVENUE_FALLBACK",
           "EXTRA_ACCOUNTS", "FIN_STD", "FLOW_ACCOUNTS", "PERIOD_END_BASIS_VOCAB",
           "PREV_FY_PREDICATE",
           "Q4_COLUMNS", "Q4_DERIVED_BASIS_VOCAB", "REJECT_REASONS", "REPORT_CODE_VOCAB", "REVENUE_BASIS_NULL_REASONS",
           "REVENUE_BASIS_VOCAB",
           "STOCK_ACCOUNTS", "TABLES", "VINTAGE_KIND", "VINTAGE_KIND_VOCAB", "acct_rows",
           "acct_values_sql", "norm_nm"]
