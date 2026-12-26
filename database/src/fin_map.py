"""계정 → 지표 매핑 규칙. 스테이지(long) → 통합층(wide) 변환의 사전(辭典)이다.

규칙은 실측으로 정해졌다. 파일럿 8사 × FY2015~2025 에서 핵심 11항목 330/330 이
잡혔고 회계 항등식 오차가 0원이었다.

지켜야 할 것 넷:
  1. 완전일치만 쓴다. 부분일치는 오탐 48종을 끌어들인다 —
     '영업이익' 으로 찾으면 '중단영업이익', '유형자산' 으로 찾으면 '유형자산처분이익'.
     특히 '자본총계' 부분일치는 '부채와자본총계'(=자산총계)를 잡아 장부가가 1.3~2.2배가 된다.
  2. sj_div 를 항목마다 명시한다. 없으면 330칸 중 54칸이 값 모호가 된다.
  3. 손익은 IS 가 없으면 CIS 로 간다. 파일럿 9사 중 4사가 IS 0행이다.
  4. account_nm 폴백은 표준태그가 없을 때만. 지배주주순이익에는 쓰지 않는다 —
     '지배기업소유주지분' 이 순이익과 총포괄손익 양쪽 이름이라 부호가 뒤집힌다(57건 실측).

이름에 기간을 싣는다 (DEFECT-C02):
  분기 보고서에서 손익(IS·CIS)은 당분기 3개월인데 현금흐름(CF)은 연초누계다.
  10사 FY2025 전건에서 성립했다 — 분기 IS·CIS 1,090행 중 1,088행에 누계 필드
  (thstrm_add_amount)가 따로 오고, CF 1,410행은 전건 그 필드가 오지 않는다.
  같은 행에 기간이 다른 값이 섞이므로 CF 항목은 `_ytd` 접미어로, 손익 기간은
  financials.is_months 컬럼으로 명시한다. 3개월 환산은 두 보고서를 결합해야
  나오는 파생이라 사실 층이 아니라 팩터 계산 층에서 한다.
"""

# concept = account_id 에서 ifrs-full_ / ifrs_ / dart_ 접두어를 벗긴 것
# nm      = account_nm 완전일치 폴백 (표준태그 미사용 행 대비). 대조는 **공백을 뗀 판**으로
#           한다 — 계정명 공백이 회사마다 임의라서다(F-A2). 목록은 읽기 좋은 원문으로 두고
#           정규화는 `rules_s12.acct_rows()`(토큰)와 `.sql`(account_nm) 이 같은 규칙으로 한다
# sj      = 허용 재무제표. 앞에서부터 찾는다 (IS → CIS 순)
# agg     = pick(하나 고름) | sum(합산)
# concept_alt = concept 가 한 건도 안 잡힐 때만 쓰는 2차 태그 목록 (합산 이중계상 방지)

# 순이익 이름 폴백 (N-124). 표준 태그를 안 단 회사는 순이익 줄을 기간 · 연결 · 꼴 · 번호를 바꿔 적는다 -
# 현대차 연결 `연결분기순이익`, LG화학 `분기순이익`, `반기연결순이익(손실)`, `XI.당기순이익(손실)`, `당(분)기순이익.`.
# 앞의 세 이름만 보던 때는 이런 줄만 있는 보고서의 순이익이 비었다. 곱집합을 **펼쳐 놓는 것**이지
# 부분일치가 아니다(규칙 1, CAPEX_FALLBACK 과 같은 방식). 지배 · 비지배 몫, 계속영업, 포괄손익 이름은 꼴에 없다.
# 손익표에 여러 줄이 걸려 값이 갈리면 `pick` 이 비워 두고, '순손실' 로 끝나는 이름(끝 점 꼴 포함)의 양수는 `.sql` 의 `hit` 가 받지 않는다.
# 번호(`XI.`)는 흔한 꼴(앞 세 기간 · 앞 네 꼬리)에만 붙인다 - 목록이 수천 개가 되면 `hit` 의 이름 대조가 빌드를 늦춘다.
_NI_PERIODS = ("당기", "분기", "반기")
_NI_PERIODS_RARE = ("당(분)기", "당(반)기", "분기(당기)", "반기(당기)")
_NI_TAILS = ("이익", "이익(손실)", "손실", "손익")
_NI_TAILS_RARE = ("이익(순손실)", "이익[손실]")
_NI_ROMAN = ("I.", "II.", "III.", "IV.", "V.", "VI.", "VII.", "VIII.", "IX.", "X.",
             "XI.", "XII.", "XIII.", "XIV.", "XV.")


def _ni_forms(periods: tuple[str, ...]) -> list[str]:
    return [f for p in periods for f in (f"{p}순", f"연결{p}순", f"{p}연결순")]


_NI_NAMES = ["당기순이익", "당기순이익(손실)", "연결당기순이익"]
_NI_NAMES += [n for n in (
    [f + t + d for f in _ni_forms(_NI_PERIODS + _NI_PERIODS_RARE)
     for t in _NI_TAILS + _NI_TAILS_RARE for d in ("", ".")]
    + [r + f + t for r in _NI_ROMAN for f in _ni_forms(_NI_PERIODS) for t in _NI_TAILS])
    if n not in _NI_NAMES]

FIN_MAP = {
    # ── 손익계산서 ────────────────────────────────────────────
    "revenue": dict(
        # 여기서 못 찾으면 REVENUE_FALLBACK 으로 넘어간다 (은행·보험)
        concept=["Revenue"], nm=["매출액", "수익(매출액)", "영업수익"],
        sj=["IS", "CIS"], agg="pick"),
    "cost_of_sales": dict(
        concept=["CostOfSales"], nm=["매출원가"], sj=["IS", "CIS"], agg="pick"),
    "gross_profit": dict(
        concept=["GrossProfit"], nm=["매출총이익", "매출총이익(손실)"],
        sj=["IS", "CIS"], agg="pick"),
    "op_profit": dict(
        concept=["OperatingIncomeLoss", "ProfitLossFromOperatingActivities"],
        nm=["영업이익", "영업이익(손실)"], sj=["IS", "CIS"], agg="pick"),
    "pretax_income": dict(
        concept=["ProfitLossBeforeTax"], nm=["법인세비용차감전순이익"],
        sj=["IS", "CIS"], agg="pick"),
    "net_income": dict(
        # CF 를 넣으면 안 된다. 분기에서 CF 의 순이익은 3개월인데 흐름은 누계다
        concept=["ProfitLoss"], nm=_NI_NAMES,
        sj=["IS", "CIS"], agg="pick"),
    "net_income_owners": dict(
        # nm 폴백 금지 — 총포괄손익과 한글명이 같다
        concept=["ProfitLossAttributableToOwnersOfParent"], nm=[],
        sj=["IS", "CIS"], agg="pick"),
    "eps_basic": dict(
        concept=["BasicEarningsLossPerShare"],
        nm=["기본주당이익", "기본주당순이익", "보통주 기본주당이익", "보통주기본주당순손실"],
        sj=["IS", "CIS"], agg="pick"),

    # ── 재무상태표 ────────────────────────────────────────────
    "total_asset": dict(
        concept=["Assets"], nm=["자산총계"], sj=["BS"], agg="pick"),
    "total_liab": dict(
        concept=["Liabilities"], nm=["부채총계"], sj=["BS"], agg="pick"),
    "total_equity": dict(
        # 'Equity' 완전일치. EquityAndLiabilities 는 자산총계라 절대 섞으면 안 된다
        concept=["Equity"], nm=["자본총계"], sj=["BS"], agg="pick"),
    "equity_owners": dict(
        concept=["EquityAttributableToOwnersOfParent"], nm=[], sj=["BS"], agg="pick"),
    "cash": dict(
        concept=["CashAndCashEquivalents"],
        # 은행 BS 의 현금 계정은 '현금 및 예치금' = CashAndDuefromBanks 다.
        # KB금융 4보고서 전건이 이 태그이고 CashAndCashEquivalents 는 0행이라
        # 여기가 없으면 은행의 현금이 통째로 NULL 이 된다(실측 252,708~347,769억).
        # 같은 목록에 나란히 두지 않고 concept_alt 로 미루는 이유: 둘 다 가진 회사가
        # 나오면 pick 이 모호(ambiguous)로 떨어져 기존에 차 있던 칸이 NULL 이 된다.
        # 예치금을 포함하는 넓은 정의보다 현금성자산이 업종 간 비교에 맞으므로
        # 표준 태그를 먼저 보고, 그게 없을 때만 은행 태그를 쓴다.
        concept_alt=["CashAndDuefromBanks"],
        nm=["현금및현금성자산"], sj=["BS"], agg="pick"),
    "inventories": dict(
        concept=["Inventories"], nm=["재고자산"], sj=["BS"], agg="pick"),
    "current_assets": dict(
        concept=["CurrentAssets"], nm=["유동자산"], sj=["BS"], agg="pick"),
    "current_liab": dict(
        concept=["CurrentLiabilities"], nm=["유동부채"], sj=["BS"], agg="pick"),
    "lease_liab": dict(
        # 유동·비유동이 한글명이 같아서 하나만 집으면 절반이 된다. 합산해야 한다
        concept=["CurrentLeaseLiabilities", "NoncurrentLeaseLiabilities"],
        # 보험사는 유동·비유동을 나누지 않고 LeaseLiabilities 한 행으로 온다
        # (삼성생명 4보고서 전건 3,339~3,664억). 위 합산 목록에 그냥 넣으면
        # 총계와 내역이 함께 오는 회사에서 이중계상되므로, 분할 표기가 한 건도
        # 없을 때만 총계를 쓴다.
        concept_alt=["LeaseLiabilities"],
        nm=[], sj=["BS"], agg="sum"),

    # ── 현금흐름표 ────────────────────────────────────────────
    # `_ytd` = 연초누계. 분기에서 11013 3개월 · 11012 6개월 · 11014 9개월 ·
    # 11011 12개월이다. 손익 컬럼(3개월)과 기간이 다르다 — DEFECT-C02.
    "cf_operating_ytd": dict(
        # 이름 대조는 **공백을 뗀 판**으로 한다(F-A2) — 목록은 읽기 좋게 두고
        # `rules_s12.acct_rows()` 가 토큰을, `.sql` 이 `account_nm` 을 같은 규칙으로 정규화한다.
        # CF 90,456행에 공백이 있고 '영업활동으로 인한 순현금흐름' 처럼 위치가 회사마다 다르다.
        # '영업활동으로부터 창출된 현금흐름' 은 **넣지 않는다** — 이자·법인세 차감 전 소계다.
        concept=["CashFlowsFromUsedInOperatingActivities"],
        nm=["영업활동현금흐름", "영업활동으로인한현금흐름", "영업활동순현금흐름",
            "영업활동으로인한순현금흐름"],
        sj=["CF"], agg="pick"),
    "cf_investing_ytd": dict(
        concept=["CashFlowsFromUsedInInvestingActivities"],
        nm=["투자활동현금흐름", "투자활동으로인한현금흐름", "투자활동순현금흐름"],
        sj=["CF"], agg="pick"),
    "cf_financing_ytd": dict(
        concept=["CashFlowsFromUsedInFinancingActivities"],
        nm=["재무활동현금흐름", "재무활동으로인한현금흐름", "재무활동순현금흐름"],
        sj=["CF"], agg="pick"),
    "capex_ytd": dict(
        # 부호는 회사마다 다르다(에코프로비엠 2020~22 음수 실측). 소비 측에서 abs()
        concept=["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"],
        nm=["유형자산의 취득", "유형자산의취득", "유형자산 취득"],
        sj=["CF"], agg="pick"),
}

# 금융업 매출액 대체 — FIN_MAP["revenue"] 가 값을 못 준 행에만 태운다.
# §FACTORS.md 8 참조. 은행·보험은 매출액 개념이 없다(팔 물건이 없다).
#
# 트리거는 섹터가 아니라 태그 부재다. 10사 FY2025 × 4보고서 실측:
#   ifrs-full_Revenue 있음 — 8사 전건(4/4). 증권(미래에셋 292,830억)도 여기 든다
#   ifrs-full_Revenue 없음 — KB금융·삼성생명 전건(0/4)
# RevenueFromInterest 존재로는 안 갈린다 — 미래에셋도 62,836억을 갖는다.
# Revenue 부재가 정확히 은행·보험만 집어내므로 WICS 섹터 수집이 선행 조건이 아니다.
#
# 은행식이냐 보험식이냐는 InvestmentIncome(투자서비스수익) 존재로 가른다:
#   삼성생명 272,479억 = 이자수익 84,066 + 수수료수익 21,772 + 파생 30,587 + … 로
#            하위 13계정 합이 원 단위까지 일치한다 → 이자·수수료를 따로 더하면 이중계상
#   KB금융   InvestmentIncome 4보고서 전건 부재 → 이자·수수료·보험수익을 따로 합산
#   (KB금융도 보험 태그를 갖는다 — KB라이프 연결. 그래서 보험 태그로는 못 가른다)
#
# 한계: 표본이 은행 1사 · 보험 1사다. FACTORS.md §8 이 "은행 합산식은 아직 확정
# 못 한다"로 남긴 미결을 이 규칙이 푸는 것이 아니다. 결측을 값으로 바꾸고 그 근거를
# revenue_basis 에 남기는 데까지만 한다. 실측 합계(FY2025 사업보고서):
#   KB금융 473,061억 · 삼성생명 371,383억.
# 컨센서스 KB 812,307억과 일치하지 않는다 — 애널리스트는 자회사 영업수익을 총액
# 합산하고 연결 손익계산서는 내부거래 상계 후라 집계 층위가 다르다(FACTORS.md §8).
# 원장에 원문이 다 있으므로 규칙이 확정되면 재빌드만으로 바꿀 수 있다.
REVENUE_FALLBACK = [
    dict(basis="insurance_gross", sj=["IS", "CIS"],
         require=["InvestmentIncome"],
         concept=["OperatingIncomeInsurance", "InvestmentIncome"]),
    dict(basis="banking_gross", sj=["IS", "CIS"],
         require=["RevenueFromInterest"],
         concept=["RevenueFromInterest", "FeeAndCommissionIncome",
                  "OperatingIncomeInsurance"]),
]

# 유형자산 취득 자산별 합 — FIN_MAP["capex_ytd"](집계 한 줄)이 값을 못 준 행에만 태운다(DQ-8).
#
# DART 현금흐름표는 유형자산 취득을 (a) 집계 한 줄
# `PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities`(2,218사) 또는
# (b) 자산별 줄(토지·건물·구축물·기계장치·차량운반구·비품·집기·건설중인자산·기타유형자산)로
# 적는다. 2026-09-26 실측에서 **같은 회사가 둘 다 적는 경우는 0건**이라 (b) 의 합이 곧 (a) 다.
# FY2025 연간 2,631사 중 capex 결측 311사이고 그중 211사가 이 합으로 살아난다
# (09-23 유니버스 580 의 `qual_fcf_assets` 결측 34 중 32 가 이것).
#
# `nm` 은 **표준계정코드 미사용 행**(`account_id='-표준계정코드 미사용-'`)만 잡는다 — 표준 태그로
# 적힌 줄은 위 `concept` 가 이미 잡으므로 이름까지 같이 보면 같은 줄이 두 번 더해진다
# (`건설중인자산의 취득`·`기타유형자산의 취득`·`비품의 취득` 은 표준 태그의 계정명이기도 하다).
# 이 규약 덕분에 이름 목록을 아래처럼 넓게 펼쳐도 표준 태그 줄이 두 번 세어지지 않는다.
#
# **제외**: 사용권자산(리스 — `AdditionsToRightofuseAssets`·`PurchaseOfFinanceLeaseAssets`,
# 이름에 '사용권자산' 이 든 줄)·무형자산·투자부동산. 집계 줄의 정의가 유형자산(PPE) 뿐이므로
# 대체도 같은 범위여야 한다 — 넣으면 (a) 를 쓰는 회사와 정의가 달라져 횡단면이 깨진다.
# 투자부동산을 유형자산과 **한 줄로 합쳐** 적은 회사는 이 tier 가 아니라 CAPEX_COMBINED 가
# 뒤에서 받는다(basis 가 달라 소비 측이 가를 수 있다).
#
# **부호(F-A4, 서버 재빌드 실측 정정)**: 한 회사 한 표 안에서도 부호가 섞인다 — 00402989 FY2016 은
# 표준 태그 줄(`건물의 취득` +34.79억 · `기계장치의 취득` +20.42 …)은 양수인데 비표준 줄
# (`공구와 기구의 취득` −12.59 · `시설물의 취득` −9.11)은 음수다. 그대로 더하면 취득을 **상계**해
# 합이 줄어든다(361행 중 53행이 실제로 줄었다). 그래서 이 tier 의 `agg` 는 `sum_abs` 이고
# `ppe_parts` capex 는 **언제나 양의 크기**다 — 집계 줄(`standard`)의 부호는 그대로 두지만 소비 측은
# 어차피 abs() 한다(compat `mappings.py` · 팩터층 동일). 대체 tier 안에서만 크기로 맞춘다.
#
# 이름 목록은 **자산 종류 × 접미어의 곱집합을 펼친 것**이다(F-A4). 표준계정코드를 하나도 안 단
# 회사는 모든 자산 종류를 평이한 이름으로 적는다 — 00159971 FY2015 는 `기계장치의취득` −123.97억 ·
# `건설중자산의취득` −121.41 · `구축물의취득` −26.26 · `토지의취득` −24.25 … 전부 비표준이라
# 좁은 목록으로는 두 줄만 세어졌다. 곱집합을 **펼쳐 놓는 것**이지 부분일치가 아니다(규칙 1 유지).
# 제외는 그대로다: 사용권자산·리스자산(리스)·무형자산·투자부동산은 종류 목록에 없다.
_PPE_CLASSES = ("토지", "건물", "구축물", "기계장치", "차량운반구", "비품", "집기", "집기비품",
                "사무용비품", "공구", "공구와기구", "공구기구", "시설장치", "시설물", "금형",
                "건설중인자산", "건설중자산", "건설중인유형자산", "건설중인자산(유형자산)",
                "기타유형자산", "기타의유형자산", "건물부속설비", "임차자산개량", "리스개량자산")
_PPE_SUFFIXES = ("의취득", "취득")
CAPEX_FALLBACK = dict(
    basis="ppe_parts", sj=["CF"], agg="sum_abs",
    concept=["PurchaseOfLand", "PurchaseOfBuildings", "PurchaseOfStructure",
             "PurchaseOfMachinery", "PurchaseOfVehicles", "PurchaseOfOfficeEquipment",
             "PurchaseOfConstructionInProgress", "PurchaseOfOtherPropertyPlantAndEquipment",
             "PurchaseOfFixturesAndFittings"],
    nm=[c + suf for c in _PPE_CLASSES for suf in _PPE_SUFFIXES])

# 유형자산과 투자부동산을 **한 줄로** 적는 회사 — CAPEX_FALLBACK 도 못 채운 행에만 태운다(F-A1).
#
# FY2025 실측 7사(유니버스 024110·030200 KT·000370·046890)가 정규화 이름
# `유형자산및투자부동산의취득`·`투자부동산및유형자산의취득` 로 적는다. 표준 태그
# (`PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities`)를 단 회사는 tier a 가
# 이미 `standard` 로 잡고, 나머지는 `account_id='-표준계정코드 미사용-'` 라 이름으로만 잡힌다 —
# 그래서 kind 는 `nm_nonstd` 다.
#
# **basis 를 따로 두는 이유**: 투자부동산이 섞여 있어 집계 줄(PPE)과 정의가 다르다. 값을 결측으로
# 두는 것보다 싣는 편이 낫지만(FCF 가 통째로 비었다), `standard`·`ppe_parts` 와 섞어 횡단면을
# 세우면 안 되므로 소비 측이 가를 수 있게 `ppe_incl_invprop` 로 표시한다.
#
# tier 는 `d_ppe_parts` **뒤**(`e_ppe_combined`)다 — 자산별 줄이 있으면 그 합이 PPE 정의에
# 정확히 맞으므로 먼저 쓴다. `agg` 는 `pick`: 한 줄이므로 더할 것이 없다.
CAPEX_COMBINED = dict(
    basis="ppe_incl_invprop", sj=["CF"],
    nm=["유형자산및투자부동산의취득", "투자부동산및유형자산의취득"])

# DEFECT-S01 탐지용. 통합층 컬럼이 아니라 검사에만 쓴다 —
# EquityAndLiabilities(자본과부채총계)는 회계상 Assets 와 원 단위로 같아야 한다.
# 10사 40행 실측에서 concept 이 40/40 잡히고 38행이 일치, 어긋난 2행이 정확히
# 삼성생명 반기·3분기(DART 원본 stale)다.
# nm 폴백 목록은 실측 7종 전부 — 표준태그가 없던 2018년 이전 행 대비다.
CHECK_EQ_LIAB = dict(
    concept=["EquityAndLiabilities"],
    nm=["자본과부채총계", "부채와자본총계", "자본및부채총계", "부채및자본총계",
        "부채 및 자본 총계", "부채와 자본 총계", "부채 및 자본총계"],
    sj=["BS"], agg="pick")

CORE = ["revenue", "gross_profit", "op_profit", "net_income",
        "total_asset", "total_liab", "total_equity",
        "cf_operating_ytd", "cf_investing_ytd", "cf_financing_ytd", "capex_ytd"]
