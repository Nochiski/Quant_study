-- fin_std (S12) — 재무 PIT 표준화. DESIGN v1.2 §4-4 · GATES v1.0 §3-⑫ · EG7-P04.
-- grain (corp_code, period_end, report_code, fs_div, vintage_kind) · receipt_axis.
-- 모집단 = `stg_fin` 의 (corp_code, bsns_year, reprt_code, fs_div, 보고서 기간 `rp`) 중 표준계정 행이 하나라도
-- 있는 그룹(= EG1 우변). 그룹의 판본은 **최신 접수(max `rcept_no`) 하나**다 — API 는 요청한 보고서의
-- 최신 정정본 하나를 돌려주지만, 일일 수집은 같은 그룹에 원본 뒤에 정정을 덧붙인다(G-21, `grp`).
-- 보고서 기간 `rp` = 그 접수의 `disclosure_version.period_label`(공시 보고서명 끝 '(YYYY.MM)' — 읽기는 S11 한 곳,
-- 표기가 없으면 빈 값). 결산 주기가 6개월 · 3개월인 법인(리츠)과 결산기를 바꾼 법인은 한 해에 같은 종류의 정기보고서를
-- 두 번 이상 내, API 요청 키(법인 · 사업연도 · 보고서 종류)에 기간이 다른 보고서가 겹친다. 기간 축 없이 최신 접수를
-- 고르면 뒤 보고서가 들어온 날 앞 보고서 행이 사라진다(e1.36.0 · N-74). 원본과 정정은 표기가 같아 한 그룹이다.
-- 그룹 축을 잇는 조인 · 집계는 모두 `rp` 까지 맞춘다 — 한 요청 키의 두 보고서 줄이 섞이지 않게.
--
-- 계정 대응표 `_acct` 는 `src/fin_map.py` 가 정본이고 `rules_s12.py:acct_values_sql()` 이 만든
-- 문자열을 그대로 옮겼다(tests 가 대조). 탐색 순서는 tier(a_concept → b_concept_alt → c_nm →
-- d 보험 대체 → e 은행 대체, 정렬 가능한 라벨이라 min() 이 고른다) 다음 sj 순서(IS → CIS)다. 같은 우선순위에서 `pick` 은 값이 하나로
-- 모일 때만 채우고 갈리면 NULL(모호), `sum` 은 합산하며 `sum_abs` 는 **크기**를 합산한다(F-A4 —
-- 자산별 취득 줄은 한 표 안에서도 부호가 섞인다). `pick` 은 공백 없는 원문을 먼저 본다(F-A4).
-- capex 는 `d_ppe_parts` tier 가 더 있고 그 안에 kind 두 줄(concept · nm_nonstd)이 함께
-- `sum_abs` 된다 — 자산별 줄을 나눠 적는 회사의 합이 집계 한 줄과 같기 때문이다(DQ-8). 집계 줄이
-- 하나라도 있으면 tier a/b/c 가 이겨 d 는 무시되므로 이중계상은 구조적으로 불가능하다.
-- 자산별 이름 목록은 자산 종류 × 접미어를 펼친 48종이고(F-A4, 표준계정코드를 하나도 안 단 회사가
-- 모든 종류를 평이한 이름으로 적는다) 합은 부호가 섞여도 **크기**로 더한다.
-- 그 뒤에 `e_ppe_combined`(유형자산+투자부동산 **합산 줄** 7사, F-A1)가 있고 basis 가
-- `ppe_incl_invprop` 라 정의 차이가 행에 남는다 — 자산별 합이 있으면 그것이 이긴다.
-- 이름 대조는 **공백을 뗀 판**으로 한다(F-A2) — stage 가 적는 `stg_fin.account_nm_norm`(T-E)과
-- `_acct` 토큰이 같은 규칙(rules_s12.norm_nm)으로 정규화돼 있다. 완전일치 규칙은 그대로다.
-- 취득 줄이 아예 없는 현금흐름표는 `capex_zero` 가 0 으로 읽는다(F-A3, basis `none_in_cf`).
-- 그 분모 밖(표가 없음 · 표는 있는데 못 잡음)은 basis 가 사유를 말한다(T-H, 아래).
--
-- 기간: `period_end` = `stg_doc_meta.period_to`(main), `report_code` = `doc_acode`. 그 판에 문서가
-- 없으면 같은 정정 사슬(disclosure_version 링크)의 최신 문서를 쓴다(`chain_doc`, G-21 후속).
-- `doc_acode` 는 1분기·3분기를 둘 다 11013 으로 적으므로 `period_from → period_to` 개월 수로
-- 가른다(≤ `quarter_months` → 11013 · 그 밖 → 11014).
-- 문서가 없으면 후보 규칙: `corp.fiscal_month` 말일(bsns_year · bsns_year+1)에서 보고서 종류만큼
-- 당긴 달의 말일 중, 접수일까지 0~`period_end_lag_max_days` 일인 것. 정확히 하나면
-- `period_end_basis='inferred'`, 아니면 `period_unresolved` 격리.
--
-- 기간 어휘(DEFECT-C02): 손익 `thstrm_amount` 는 분기 3개월 · 사업보고서 12개월. 4분기 값은
-- `<계정>_q4_derived` = 사업보고서 − 같은 회계연도 3분기 보고서의 9개월 누계(`thstrm_add_amount`,
-- e1.32.0 연구 DB S1-d)이고 같은 회계연도 1Q·2Q·3Q 의 3개월 값이 **하나라도 없으면 NULL**(부분합 금지).
-- 매출 기준이 연간과 3분기에서 다르면 매출 4분기만, 같은데 매출 4분기 < 0 이면 손익 4분기 전부 NULL 이고
-- `q4_derived_basis` 가 사유를 싣는다. 반기·3분기 '3개월' 칸이 누계인 분기 행은 `flow_3m_is_ytd` 표식.
-- 현금흐름은 연초누계 `_ytd` 를 그대로 싣고 `_q` = 자기 누계 − 같은 회계연도
-- 직전 분기 보고서 누계(11013 은 누계 자체가 분기값). "같은 회계연도" 는 `bsns_year` 가 아니라
-- 기간 말일로 찾는다(#236 — `bsns_year` 는 기간 말일의 연도라 비12월 결산에서 회계연도와 어긋난다).
-- 두 파생 블록은 `*_available_date`(구성 행 max)와 `*_n_rows` 를 동반한다.
--
-- **재수집 판본 dedup**: `stg_fin`·`stg_disclosure` 는 `write_mode='append_only'` ·
-- `key_unique=False` 라(rules_dart.py) 같은 자연키가 여러 번 실릴 수 있다. `grp` 는 GROUP BY 라
-- 안전하지만 ① `fin` 을 안 접으면 `sum` 집계(lease_liab · 금융업 매출 대체)가 이중계상되고
-- ② `stg_disclosure` 를 그대로 조인하면 grp 행이 판본 수만큼 늘어 grain 이 깨진다(S11 이 서버
-- 1차 빌드에서 같은 함정으로 EG1 delta −26). `stg_doc_meta` 는 key_unique=True 지만 접수당 main
-- 멤버가 여럿일 수 있어 `doc` 이 이미 접는다.
--
-- 매출 기준: `revenue_basis` 는 그 행의 매출이 어느 규칙에서 나왔는지, `revenue_basis_prev` 는
-- **직전 회계연도 같은 보고서**(`bsns_year` − 1, 같은 `report_code`·`fs_div`)가 어느 규칙이었는지를
-- 남긴다. 둘이 다르면 매출 시계열이 끊긴 것이고(삼성카드 2024 `standard` 4.38조 → 2025
-- `banking_gross` 3.84조), 그 구간의 성장률을 버릴지는 **팩터층이** 정한다.
-- capex 기준: `capex_basis ∈ {standard, ppe_parts, ppe_incl_invprop, none_in_cf,
-- no_cf_statement, unmapped}` — 같은 자리·같은 규약의 라벨이다. 합산 뒤에는 값만으로 출처를 알
-- 수 없으므로 산출 규칙을 행에 싣는다(`_prev` 축은 두지 않는다). `ppe_incl_invprop` 는
-- 투자부동산이 섞여 정의가 다르고, `none_in_cf` 는 0 을 읽은 근거라 소비 측이 둘을 가릴 수
-- 있어야 한다. 뒤의 둘은 **값이 없는 사유**다(T-H): `no_cf_statement` = 현금흐름표를 읽은 적이
-- 없다(영업·투자 소계 둘 다 없음 = 0 규칙의 분모 밖) · `unmapped` = 표는 있는데 대응표가 못
-- 잡았다. 매출도 같은 꼴로 `no_is_statement`(IS·CIS 행 없음) 와 `unmapped` 로 갈린다 — 한 낱말
-- (`unavailable`)로 묶여 있던 동안 DQ-6·DQ-8 같은 대응 실패가 게이트 숫자에 안 보였다.
--
-- PIT: `available_date` = 판 접수번호의 stage 공개일(`stg_disclosure.available_date`, derived — 원천
-- `rcept_dt` 와 접수번호 날짜 중 늦은 쪽. 재제출본은 원천 rcept_dt 가 접수번호보다 이르다, J-41) — 단
-- 값이 원본과 같다는 증거가 있는 정정본은 원본 공개일(`redate` CTE, e1.32.0 연구 DB S1-b — 원장에 남은
-- 원본 판 줄과 정정 판 줄이 네 표에서 같을 때만. 그 행만 `available_date < rcept_dt`, basis 는 둘 다
-- derived). `stg_rcept_dt_map` 은 stage 에 실재하지 않는다(GATES §9). 판본은 `api_restated` 하나 ·
-- `restated_unknown = true`(4A).
-- 격리 6종: non_krw · period_unresolved · rcept_lag_out_of_range · total_asset_nonpositive ·
-- unit_scale_suspect · duplicate_vintage. 가운데 둘은 값 품질 격리다(e1.32.0 연구 DB S1-c, `judged`).
WITH _acct(metric, tier, kind, tokens, sjs, agg, require_tag, basis, family, ban_nms, need_re, ban_re) AS (
    VALUES
        ('revenue', 'a_concept', 'concept', ['Revenue'], ['IS', 'CIS'], 'pick', NULL, 'standard', 'flow', ['영업이익', '영업이익(손실)'], NULL, NULL),
        ('revenue', 'c_nm', 'nm', ['매출액', '수익(매출액)', '영업수익'], ['IS', 'CIS'], 'pick', NULL, 'standard', 'flow', NULL, NULL, NULL),
        ('cost_of_sales', 'a_concept', 'concept', ['CostOfSales'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('cost_of_sales', 'c_nm', 'nm', ['매출원가'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('gross_profit', 'a_concept', 'concept', ['GrossProfit'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('gross_profit', 'c_nm', 'nm', ['매출총이익', '매출총이익(손실)'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('op_profit', 'a_concept', 'concept', ['OperatingIncomeLoss', 'ProfitLossFromOperatingActivities'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', ['매출액', '수익(매출액)', '영업수익'], NULL, NULL),
        ('op_profit', 'c_nm', 'nm', ['영업이익', '영업이익(손실)'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('pretax_income', 'a_concept', 'concept', ['ProfitLossBeforeTax'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('pretax_income', 'c_nm', 'nm', ['법인세비용차감전순이익'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('net_income', 'a_concept', 'concept', ['ProfitLoss'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('net_income', 'c_nm', 'nm', ['당기순이익', '당기순이익(손실)', '연결당기순이익', '당기순이익.', '당기순이익(손실).', '당기순손실', '당기순손실.', '당기순손익', '당기순손익.', '당기순이익(순손실)', '당기순이익(순손실).', '당기순이익[손실]', '당기순이익[손실].', '연결당기순이익.', '연결당기순이익(손실)', '연결당기순이익(손실).', '연결당기순손실', '연결당기순손실.', '연결당기순손익', '연결당기순손익.', '연결당기순이익(순손실)', '연결당기순이익(순손실).', '연결당기순이익[손실]', '연결당기순이익[손실].', '당기연결순이익', '당기연결순이익.', '당기연결순이익(손실)', '당기연결순이익(손실).', '당기연결순손실', '당기연결순손실.', '당기연결순손익', '당기연결순손익.', '당기연결순이익(순손실)', '당기연결순이익(순손실).', '당기연결순이익[손실]', '당기연결순이익[손실].', '분기순이익', '분기순이익.', '분기순이익(손실)', '분기순이익(손실).', '분기순손실', '분기순손실.', '분기순손익', '분기순손익.', '분기순이익(순손실)', '분기순이익(순손실).', '분기순이익[손실]', '분기순이익[손실].', '연결분기순이익', '연결분기순이익.', '연결분기순이익(손실)', '연결분기순이익(손실).', '연결분기순손실', '연결분기순손실.', '연결분기순손익', '연결분기순손익.', '연결분기순이익(순손실)', '연결분기순이익(순손실).', '연결분기순이익[손실]', '연결분기순이익[손실].', '분기연결순이익', '분기연결순이익.', '분기연결순이익(손실)', '분기연결순이익(손실).', '분기연결순손실', '분기연결순손실.', '분기연결순손익', '분기연결순손익.', '분기연결순이익(순손실)', '분기연결순이익(순손실).', '분기연결순이익[손실]', '분기연결순이익[손실].', '반기순이익', '반기순이익.', '반기순이익(손실)', '반기순이익(손실).', '반기순손실', '반기순손실.', '반기순손익', '반기순손익.', '반기순이익(순손실)', '반기순이익(순손실).', '반기순이익[손실]', '반기순이익[손실].', '연결반기순이익', '연결반기순이익.', '연결반기순이익(손실)', '연결반기순이익(손실).', '연결반기순손실', '연결반기순손실.', '연결반기순손익', '연결반기순손익.', '연결반기순이익(순손실)', '연결반기순이익(순손실).', '연결반기순이익[손실]', '연결반기순이익[손실].', '반기연결순이익', '반기연결순이익.', '반기연결순이익(손실)', '반기연결순이익(손실).', '반기연결순손실', '반기연결순손실.', '반기연결순손익', '반기연결순손익.', '반기연결순이익(순손실)', '반기연결순이익(순손실).', '반기연결순이익[손실]', '반기연결순이익[손실].', '당(분)기순이익', '당(분)기순이익.', '당(분)기순이익(손실)', '당(분)기순이익(손실).', '당(분)기순손실', '당(분)기순손실.', '당(분)기순손익', '당(분)기순손익.', '당(분)기순이익(순손실)', '당(분)기순이익(순손실).', '당(분)기순이익[손실]', '당(분)기순이익[손실].', '연결당(분)기순이익', '연결당(분)기순이익.', '연결당(분)기순이익(손실)', '연결당(분)기순이익(손실).', '연결당(분)기순손실', '연결당(분)기순손실.', '연결당(분)기순손익', '연결당(분)기순손익.', '연결당(분)기순이익(순손실)', '연결당(분)기순이익(순손실).', '연결당(분)기순이익[손실]', '연결당(분)기순이익[손실].', '당(분)기연결순이익', '당(분)기연결순이익.', '당(분)기연결순이익(손실)', '당(분)기연결순이익(손실).', '당(분)기연결순손실', '당(분)기연결순손실.', '당(분)기연결순손익', '당(분)기연결순손익.', '당(분)기연결순이익(순손실)', '당(분)기연결순이익(순손실).', '당(분)기연결순이익[손실]', '당(분)기연결순이익[손실].', '당(반)기순이익', '당(반)기순이익.', '당(반)기순이익(손실)', '당(반)기순이익(손실).', '당(반)기순손실', '당(반)기순손실.', '당(반)기순손익', '당(반)기순손익.', '당(반)기순이익(순손실)', '당(반)기순이익(순손실).', '당(반)기순이익[손실]', '당(반)기순이익[손실].', '연결당(반)기순이익', '연결당(반)기순이익.', '연결당(반)기순이익(손실)', '연결당(반)기순이익(손실).', '연결당(반)기순손실', '연결당(반)기순손실.', '연결당(반)기순손익', '연결당(반)기순손익.', '연결당(반)기순이익(순손실)', '연결당(반)기순이익(순손실).', '연결당(반)기순이익[손실]', '연결당(반)기순이익[손실].', '당(반)기연결순이익', '당(반)기연결순이익.', '당(반)기연결순이익(손실)', '당(반)기연결순이익(손실).', '당(반)기연결순손실', '당(반)기연결순손실.', '당(반)기연결순손익', '당(반)기연결순손익.', '당(반)기연결순이익(순손실)', '당(반)기연결순이익(순손실).', '당(반)기연결순이익[손실]', '당(반)기연결순이익[손실].', '분기(당기)순이익', '분기(당기)순이익.', '분기(당기)순이익(손실)', '분기(당기)순이익(손실).', '분기(당기)순손실', '분기(당기)순손실.', '분기(당기)순손익', '분기(당기)순손익.', '분기(당기)순이익(순손실)', '분기(당기)순이익(순손실).', '분기(당기)순이익[손실]', '분기(당기)순이익[손실].', '연결분기(당기)순이익', '연결분기(당기)순이익.', '연결분기(당기)순이익(손실)', '연결분기(당기)순이익(손실).', '연결분기(당기)순손실', '연결분기(당기)순손실.', '연결분기(당기)순손익', '연결분기(당기)순손익.', '연결분기(당기)순이익(순손실)', '연결분기(당기)순이익(순손실).', '연결분기(당기)순이익[손실]', '연결분기(당기)순이익[손실].', '분기(당기)연결순이익', '분기(당기)연결순이익.', '분기(당기)연결순이익(손실)', '분기(당기)연결순이익(손실).', '분기(당기)연결순손실', '분기(당기)연결순손실.', '분기(당기)연결순손익', '분기(당기)연결순손익.', '분기(당기)연결순이익(순손실)', '분기(당기)연결순이익(순손실).', '분기(당기)연결순이익[손실]', '분기(당기)연결순이익[손실].', '반기(당기)순이익', '반기(당기)순이익.', '반기(당기)순이익(손실)', '반기(당기)순이익(손실).', '반기(당기)순손실', '반기(당기)순손실.', '반기(당기)순손익', '반기(당기)순손익.', '반기(당기)순이익(순손실)', '반기(당기)순이익(순손실).', '반기(당기)순이익[손실]', '반기(당기)순이익[손실].', '연결반기(당기)순이익', '연결반기(당기)순이익.', '연결반기(당기)순이익(손실)', '연결반기(당기)순이익(손실).', '연결반기(당기)순손실', '연결반기(당기)순손실.', '연결반기(당기)순손익', '연결반기(당기)순손익.', '연결반기(당기)순이익(순손실)', '연결반기(당기)순이익(순손실).', '연결반기(당기)순이익[손실]', '연결반기(당기)순이익[손실].', '반기(당기)연결순이익', '반기(당기)연결순이익.', '반기(당기)연결순이익(손실)', '반기(당기)연결순이익(손실).', '반기(당기)연결순손실', '반기(당기)연결순손실.', '반기(당기)연결순손익', '반기(당기)연결순손익.', '반기(당기)연결순이익(순손실)', '반기(당기)연결순이익(순손실).', '반기(당기)연결순이익[손실]', '반기(당기)연결순이익[손실].', 'I.당기순이익', 'I.당기순이익(손실)', 'I.당기순손실', 'I.당기순손익', 'I.연결당기순이익', 'I.연결당기순이익(손실)', 'I.연결당기순손실', 'I.연결당기순손익', 'I.당기연결순이익', 'I.당기연결순이익(손실)', 'I.당기연결순손실', 'I.당기연결순손익', 'I.분기순이익', 'I.분기순이익(손실)', 'I.분기순손실', 'I.분기순손익', 'I.연결분기순이익', 'I.연결분기순이익(손실)', 'I.연결분기순손실', 'I.연결분기순손익', 'I.분기연결순이익', 'I.분기연결순이익(손실)', 'I.분기연결순손실', 'I.분기연결순손익', 'I.반기순이익', 'I.반기순이익(손실)', 'I.반기순손실', 'I.반기순손익', 'I.연결반기순이익', 'I.연결반기순이익(손실)', 'I.연결반기순손실', 'I.연결반기순손익', 'I.반기연결순이익', 'I.반기연결순이익(손실)', 'I.반기연결순손실', 'I.반기연결순손익', 'II.당기순이익', 'II.당기순이익(손실)', 'II.당기순손실', 'II.당기순손익', 'II.연결당기순이익', 'II.연결당기순이익(손실)', 'II.연결당기순손실', 'II.연결당기순손익', 'II.당기연결순이익', 'II.당기연결순이익(손실)', 'II.당기연결순손실', 'II.당기연결순손익', 'II.분기순이익', 'II.분기순이익(손실)', 'II.분기순손실', 'II.분기순손익', 'II.연결분기순이익', 'II.연결분기순이익(손실)', 'II.연결분기순손실', 'II.연결분기순손익', 'II.분기연결순이익', 'II.분기연결순이익(손실)', 'II.분기연결순손실', 'II.분기연결순손익', 'II.반기순이익', 'II.반기순이익(손실)', 'II.반기순손실', 'II.반기순손익', 'II.연결반기순이익', 'II.연결반기순이익(손실)', 'II.연결반기순손실', 'II.연결반기순손익', 'II.반기연결순이익', 'II.반기연결순이익(손실)', 'II.반기연결순손실', 'II.반기연결순손익', 'III.당기순이익', 'III.당기순이익(손실)', 'III.당기순손실', 'III.당기순손익', 'III.연결당기순이익', 'III.연결당기순이익(손실)', 'III.연결당기순손실', 'III.연결당기순손익', 'III.당기연결순이익', 'III.당기연결순이익(손실)', 'III.당기연결순손실', 'III.당기연결순손익', 'III.분기순이익', 'III.분기순이익(손실)', 'III.분기순손실', 'III.분기순손익', 'III.연결분기순이익', 'III.연결분기순이익(손실)', 'III.연결분기순손실', 'III.연결분기순손익', 'III.분기연결순이익', 'III.분기연결순이익(손실)', 'III.분기연결순손실', 'III.분기연결순손익', 'III.반기순이익', 'III.반기순이익(손실)', 'III.반기순손실', 'III.반기순손익', 'III.연결반기순이익', 'III.연결반기순이익(손실)', 'III.연결반기순손실', 'III.연결반기순손익', 'III.반기연결순이익', 'III.반기연결순이익(손실)', 'III.반기연결순손실', 'III.반기연결순손익', 'IV.당기순이익', 'IV.당기순이익(손실)', 'IV.당기순손실', 'IV.당기순손익', 'IV.연결당기순이익', 'IV.연결당기순이익(손실)', 'IV.연결당기순손실', 'IV.연결당기순손익', 'IV.당기연결순이익', 'IV.당기연결순이익(손실)', 'IV.당기연결순손실', 'IV.당기연결순손익', 'IV.분기순이익', 'IV.분기순이익(손실)', 'IV.분기순손실', 'IV.분기순손익', 'IV.연결분기순이익', 'IV.연결분기순이익(손실)', 'IV.연결분기순손실', 'IV.연결분기순손익', 'IV.분기연결순이익', 'IV.분기연결순이익(손실)', 'IV.분기연결순손실', 'IV.분기연결순손익', 'IV.반기순이익', 'IV.반기순이익(손실)', 'IV.반기순손실', 'IV.반기순손익', 'IV.연결반기순이익', 'IV.연결반기순이익(손실)', 'IV.연결반기순손실', 'IV.연결반기순손익', 'IV.반기연결순이익', 'IV.반기연결순이익(손실)', 'IV.반기연결순손실', 'IV.반기연결순손익', 'V.당기순이익', 'V.당기순이익(손실)', 'V.당기순손실', 'V.당기순손익', 'V.연결당기순이익', 'V.연결당기순이익(손실)', 'V.연결당기순손실', 'V.연결당기순손익', 'V.당기연결순이익', 'V.당기연결순이익(손실)', 'V.당기연결순손실', 'V.당기연결순손익', 'V.분기순이익', 'V.분기순이익(손실)', 'V.분기순손실', 'V.분기순손익', 'V.연결분기순이익', 'V.연결분기순이익(손실)', 'V.연결분기순손실', 'V.연결분기순손익', 'V.분기연결순이익', 'V.분기연결순이익(손실)', 'V.분기연결순손실', 'V.분기연결순손익', 'V.반기순이익', 'V.반기순이익(손실)', 'V.반기순손실', 'V.반기순손익', 'V.연결반기순이익', 'V.연결반기순이익(손실)', 'V.연결반기순손실', 'V.연결반기순손익', 'V.반기연결순이익', 'V.반기연결순이익(손실)', 'V.반기연결순손실', 'V.반기연결순손익', 'VI.당기순이익', 'VI.당기순이익(손실)', 'VI.당기순손실', 'VI.당기순손익', 'VI.연결당기순이익', 'VI.연결당기순이익(손실)', 'VI.연결당기순손실', 'VI.연결당기순손익', 'VI.당기연결순이익', 'VI.당기연결순이익(손실)', 'VI.당기연결순손실', 'VI.당기연결순손익', 'VI.분기순이익', 'VI.분기순이익(손실)', 'VI.분기순손실', 'VI.분기순손익', 'VI.연결분기순이익', 'VI.연결분기순이익(손실)', 'VI.연결분기순손실', 'VI.연결분기순손익', 'VI.분기연결순이익', 'VI.분기연결순이익(손실)', 'VI.분기연결순손실', 'VI.분기연결순손익', 'VI.반기순이익', 'VI.반기순이익(손실)', 'VI.반기순손실', 'VI.반기순손익', 'VI.연결반기순이익', 'VI.연결반기순이익(손실)', 'VI.연결반기순손실', 'VI.연결반기순손익', 'VI.반기연결순이익', 'VI.반기연결순이익(손실)', 'VI.반기연결순손실', 'VI.반기연결순손익', 'VII.당기순이익', 'VII.당기순이익(손실)', 'VII.당기순손실', 'VII.당기순손익', 'VII.연결당기순이익', 'VII.연결당기순이익(손실)', 'VII.연결당기순손실', 'VII.연결당기순손익', 'VII.당기연결순이익', 'VII.당기연결순이익(손실)', 'VII.당기연결순손실', 'VII.당기연결순손익', 'VII.분기순이익', 'VII.분기순이익(손실)', 'VII.분기순손실', 'VII.분기순손익', 'VII.연결분기순이익', 'VII.연결분기순이익(손실)', 'VII.연결분기순손실', 'VII.연결분기순손익', 'VII.분기연결순이익', 'VII.분기연결순이익(손실)', 'VII.분기연결순손실', 'VII.분기연결순손익', 'VII.반기순이익', 'VII.반기순이익(손실)', 'VII.반기순손실', 'VII.반기순손익', 'VII.연결반기순이익', 'VII.연결반기순이익(손실)', 'VII.연결반기순손실', 'VII.연결반기순손익', 'VII.반기연결순이익', 'VII.반기연결순이익(손실)', 'VII.반기연결순손실', 'VII.반기연결순손익', 'VIII.당기순이익', 'VIII.당기순이익(손실)', 'VIII.당기순손실', 'VIII.당기순손익', 'VIII.연결당기순이익', 'VIII.연결당기순이익(손실)', 'VIII.연결당기순손실', 'VIII.연결당기순손익', 'VIII.당기연결순이익', 'VIII.당기연결순이익(손실)', 'VIII.당기연결순손실', 'VIII.당기연결순손익', 'VIII.분기순이익', 'VIII.분기순이익(손실)', 'VIII.분기순손실', 'VIII.분기순손익', 'VIII.연결분기순이익', 'VIII.연결분기순이익(손실)', 'VIII.연결분기순손실', 'VIII.연결분기순손익', 'VIII.분기연결순이익', 'VIII.분기연결순이익(손실)', 'VIII.분기연결순손실', 'VIII.분기연결순손익', 'VIII.반기순이익', 'VIII.반기순이익(손실)', 'VIII.반기순손실', 'VIII.반기순손익', 'VIII.연결반기순이익', 'VIII.연결반기순이익(손실)', 'VIII.연결반기순손실', 'VIII.연결반기순손익', 'VIII.반기연결순이익', 'VIII.반기연결순이익(손실)', 'VIII.반기연결순손실', 'VIII.반기연결순손익', 'IX.당기순이익', 'IX.당기순이익(손실)', 'IX.당기순손실', 'IX.당기순손익', 'IX.연결당기순이익', 'IX.연결당기순이익(손실)', 'IX.연결당기순손실', 'IX.연결당기순손익', 'IX.당기연결순이익', 'IX.당기연결순이익(손실)', 'IX.당기연결순손실', 'IX.당기연결순손익', 'IX.분기순이익', 'IX.분기순이익(손실)', 'IX.분기순손실', 'IX.분기순손익', 'IX.연결분기순이익', 'IX.연결분기순이익(손실)', 'IX.연결분기순손실', 'IX.연결분기순손익', 'IX.분기연결순이익', 'IX.분기연결순이익(손실)', 'IX.분기연결순손실', 'IX.분기연결순손익', 'IX.반기순이익', 'IX.반기순이익(손실)', 'IX.반기순손실', 'IX.반기순손익', 'IX.연결반기순이익', 'IX.연결반기순이익(손실)', 'IX.연결반기순손실', 'IX.연결반기순손익', 'IX.반기연결순이익', 'IX.반기연결순이익(손실)', 'IX.반기연결순손실', 'IX.반기연결순손익', 'X.당기순이익', 'X.당기순이익(손실)', 'X.당기순손실', 'X.당기순손익', 'X.연결당기순이익', 'X.연결당기순이익(손실)', 'X.연결당기순손실', 'X.연결당기순손익', 'X.당기연결순이익', 'X.당기연결순이익(손실)', 'X.당기연결순손실', 'X.당기연결순손익', 'X.분기순이익', 'X.분기순이익(손실)', 'X.분기순손실', 'X.분기순손익', 'X.연결분기순이익', 'X.연결분기순이익(손실)', 'X.연결분기순손실', 'X.연결분기순손익', 'X.분기연결순이익', 'X.분기연결순이익(손실)', 'X.분기연결순손실', 'X.분기연결순손익', 'X.반기순이익', 'X.반기순이익(손실)', 'X.반기순손실', 'X.반기순손익', 'X.연결반기순이익', 'X.연결반기순이익(손실)', 'X.연결반기순손실', 'X.연결반기순손익', 'X.반기연결순이익', 'X.반기연결순이익(손실)', 'X.반기연결순손실', 'X.반기연결순손익', 'XI.당기순이익', 'XI.당기순이익(손실)', 'XI.당기순손실', 'XI.당기순손익', 'XI.연결당기순이익', 'XI.연결당기순이익(손실)', 'XI.연결당기순손실', 'XI.연결당기순손익', 'XI.당기연결순이익', 'XI.당기연결순이익(손실)', 'XI.당기연결순손실', 'XI.당기연결순손익', 'XI.분기순이익', 'XI.분기순이익(손실)', 'XI.분기순손실', 'XI.분기순손익', 'XI.연결분기순이익', 'XI.연결분기순이익(손실)', 'XI.연결분기순손실', 'XI.연결분기순손익', 'XI.분기연결순이익', 'XI.분기연결순이익(손실)', 'XI.분기연결순손실', 'XI.분기연결순손익', 'XI.반기순이익', 'XI.반기순이익(손실)', 'XI.반기순손실', 'XI.반기순손익', 'XI.연결반기순이익', 'XI.연결반기순이익(손실)', 'XI.연결반기순손실', 'XI.연결반기순손익', 'XI.반기연결순이익', 'XI.반기연결순이익(손실)', 'XI.반기연결순손실', 'XI.반기연결순손익', 'XII.당기순이익', 'XII.당기순이익(손실)', 'XII.당기순손실', 'XII.당기순손익', 'XII.연결당기순이익', 'XII.연결당기순이익(손실)', 'XII.연결당기순손실', 'XII.연결당기순손익', 'XII.당기연결순이익', 'XII.당기연결순이익(손실)', 'XII.당기연결순손실', 'XII.당기연결순손익', 'XII.분기순이익', 'XII.분기순이익(손실)', 'XII.분기순손실', 'XII.분기순손익', 'XII.연결분기순이익', 'XII.연결분기순이익(손실)', 'XII.연결분기순손실', 'XII.연결분기순손익', 'XII.분기연결순이익', 'XII.분기연결순이익(손실)', 'XII.분기연결순손실', 'XII.분기연결순손익', 'XII.반기순이익', 'XII.반기순이익(손실)', 'XII.반기순손실', 'XII.반기순손익', 'XII.연결반기순이익', 'XII.연결반기순이익(손실)', 'XII.연결반기순손실', 'XII.연결반기순손익', 'XII.반기연결순이익', 'XII.반기연결순이익(손실)', 'XII.반기연결순손실', 'XII.반기연결순손익', 'XIII.당기순이익', 'XIII.당기순이익(손실)', 'XIII.당기순손실', 'XIII.당기순손익', 'XIII.연결당기순이익', 'XIII.연결당기순이익(손실)', 'XIII.연결당기순손실', 'XIII.연결당기순손익', 'XIII.당기연결순이익', 'XIII.당기연결순이익(손실)', 'XIII.당기연결순손실', 'XIII.당기연결순손익', 'XIII.분기순이익', 'XIII.분기순이익(손실)', 'XIII.분기순손실', 'XIII.분기순손익', 'XIII.연결분기순이익', 'XIII.연결분기순이익(손실)', 'XIII.연결분기순손실', 'XIII.연결분기순손익', 'XIII.분기연결순이익', 'XIII.분기연결순이익(손실)', 'XIII.분기연결순손실', 'XIII.분기연결순손익', 'XIII.반기순이익', 'XIII.반기순이익(손실)', 'XIII.반기순손실', 'XIII.반기순손익', 'XIII.연결반기순이익', 'XIII.연결반기순이익(손실)', 'XIII.연결반기순손실', 'XIII.연결반기순손익', 'XIII.반기연결순이익', 'XIII.반기연결순이익(손실)', 'XIII.반기연결순손실', 'XIII.반기연결순손익', 'XIV.당기순이익', 'XIV.당기순이익(손실)', 'XIV.당기순손실', 'XIV.당기순손익', 'XIV.연결당기순이익', 'XIV.연결당기순이익(손실)', 'XIV.연결당기순손실', 'XIV.연결당기순손익', 'XIV.당기연결순이익', 'XIV.당기연결순이익(손실)', 'XIV.당기연결순손실', 'XIV.당기연결순손익', 'XIV.분기순이익', 'XIV.분기순이익(손실)', 'XIV.분기순손실', 'XIV.분기순손익', 'XIV.연결분기순이익', 'XIV.연결분기순이익(손실)', 'XIV.연결분기순손실', 'XIV.연결분기순손익', 'XIV.분기연결순이익', 'XIV.분기연결순이익(손실)', 'XIV.분기연결순손실', 'XIV.분기연결순손익', 'XIV.반기순이익', 'XIV.반기순이익(손실)', 'XIV.반기순손실', 'XIV.반기순손익', 'XIV.연결반기순이익', 'XIV.연결반기순이익(손실)', 'XIV.연결반기순손실', 'XIV.연결반기순손익', 'XIV.반기연결순이익', 'XIV.반기연결순이익(손실)', 'XIV.반기연결순손실', 'XIV.반기연결순손익', 'XV.당기순이익', 'XV.당기순이익(손실)', 'XV.당기순손실', 'XV.당기순손익', 'XV.연결당기순이익', 'XV.연결당기순이익(손실)', 'XV.연결당기순손실', 'XV.연결당기순손익', 'XV.당기연결순이익', 'XV.당기연결순이익(손실)', 'XV.당기연결순손실', 'XV.당기연결순손익', 'XV.분기순이익', 'XV.분기순이익(손실)', 'XV.분기순손실', 'XV.분기순손익', 'XV.연결분기순이익', 'XV.연결분기순이익(손실)', 'XV.연결분기순손실', 'XV.연결분기순손익', 'XV.분기연결순이익', 'XV.분기연결순이익(손실)', 'XV.분기연결순손실', 'XV.분기연결순손익', 'XV.반기순이익', 'XV.반기순이익(손실)', 'XV.반기순손실', 'XV.반기순손익', 'XV.연결반기순이익', 'XV.연결반기순이익(손실)', 'XV.연결반기순손실', 'XV.연결반기순손익', 'XV.반기연결순이익', 'XV.반기연결순이익(손실)', 'XV.반기연결순손실', 'XV.반기연결순손익'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('net_income_owners', 'a_concept', 'concept', ['ProfitLossAttributableToOwnersOfParent'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('eps_basic', 'a_concept', 'concept', ['BasicEarningsLossPerShare'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('eps_basic', 'c_nm', 'nm', ['기본주당이익', '기본주당순이익', '보통주기본주당이익', '보통주기본주당순손실'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('depreciation', 'a_concept', 'concept', ['DepreciationAndAmortisationExpense'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('depreciation', 'b_concept_alt', 'concept', ['DepreciationExpense'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('depreciation', 'c_nm', 'nm', ['감가상각비및상각비', '감가상각비'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('interest_expense', 'a_concept', 'concept', ['InterestExpense'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('interest_expense', 'c_nm', 'nm', ['이자비용'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('income_tax_expense', 'a_concept', 'concept', ['IncomeTaxExpenseContinuingOperations'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', ['법인세수익(비용)', '법인세수익', '법인세이익(비용)', '법인세효익', '법인세이익'], NULL, NULL),
        ('income_tax_expense', 'c_nm', 'nm', ['법인세비용', '법인세비용(수익)'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('finance_costs', 'a_concept', 'concept', ['FinanceCosts'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', ['영업외비용'], NULL, NULL),
        ('finance_costs', 'c_nm', 'nm', ['금융원가', '금융비용'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('sga', 'a_concept', 'concept', ['TotalSellingGeneralAdministrativeExpenses'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', ['영업비용', 'II.영업비용', '기타비용', '경상연구개발비', '판매비', '관리비', '일반관리비', '판매원가', '판매및물류비', '일반영업비용', '기타판매비와관리비', '기타일반판매비와관리비', '기타손실'], NULL, NULL),
        ('sga', 'c_nm', 'nm', ['판매비와관리비', '판매관리비', '판매비와일반관리비', '판매비및관리비', '관리비및판매비'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('eps_diluted', 'a_concept', 'concept', ['DilutedEarningsLossPerShare'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, '우선주|^[^계]*(중단|증단)[^계]*$|^[^중증]*계속[^중증]*$|^[^희]*기본[^희]*$'),
        ('eps_diluted', 'c_nm', 'nm', ['희석주당이익(손실)', '희석주당이익', '희석주당순이익', '기본및의석주당손실'], ['IS', 'CIS'], 'pick', NULL, NULL, 'flow', NULL, NULL, NULL),
        ('total_asset', 'a_concept', 'concept', ['Assets'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('total_asset', 'c_nm', 'nm', ['자산총계'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('total_liab', 'a_concept', 'concept', ['Liabilities'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('total_liab', 'c_nm', 'nm', ['부채총계'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('total_equity', 'a_concept', 'concept', ['Equity'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('total_equity', 'c_nm', 'nm', ['자본총계'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('equity_owners', 'a_concept', 'concept', ['EquityAttributableToOwnersOfParent'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('cash', 'a_concept', 'concept', ['CashAndCashEquivalents'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('cash', 'b_concept_alt', 'concept', ['CashAndDuefromBanks'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('cash', 'c_nm', 'nm', ['현금및현금성자산'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('inventories', 'a_concept', 'concept', ['Inventories'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('inventories', 'c_nm', 'nm', ['재고자산'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('current_assets', 'a_concept', 'concept', ['CurrentAssets'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('current_assets', 'c_nm', 'nm', ['유동자산'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('current_liab', 'a_concept', 'concept', ['CurrentLiabilities'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('current_liab', 'c_nm', 'nm', ['유동부채'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('lease_liab', 'a_concept', 'concept', ['CurrentLeaseLiabilities', 'NoncurrentLeaseLiabilities'], ['BS'], 'sum', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('lease_liab', 'b_concept_alt', 'concept', ['LeaseLiabilities'], ['BS'], 'sum', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('borrowings', 'a_concept', 'concept', ['Borrowings'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('borrowings', 'c_nm', 'nm', ['차입부채'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('ppe', 'a_concept', 'concept', ['PropertyPlantAndEquipment'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('ppe', 'c_nm', 'nm', ['유형자산'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('intangible_assets', 'a_concept', 'concept', ['IntangibleAssetsOtherThanGoodwill'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('intangible_assets', 'b_concept_alt', 'concept', ['IntangibleAssetsAndGoodwill'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('intangible_assets', 'c_nm', 'nm', ['무형자산', '영업권이외의무형자산', '무형자산및영업권'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('retained_earnings', 'a_concept', 'concept', ['RetainedEarnings'], ['BS'], 'pick', NULL, NULL, 'stock', ['자본잉여금', '기타포괄손익누계액'], NULL, NULL),
        ('retained_earnings', 'c_nm', 'nm', ['이익잉여금(결손금)', '이익잉여금'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('nci_equity', 'a_concept', 'concept', ['NoncontrollingInterests'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('nci_equity', 'c_nm', 'nm', ['비지배지분'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('borrowings_st', 'a_concept', 'concept', ['ShorttermBorrowings', 'ShortTermBorrowings'], ['BS'], 'pick', NULL, NULL, 'stock', ['유동성장기차입금', '기타지급채무', '유동성장기부채', '유동성장기채무'], '차입|차임|사채|장기부채|단기부채|장기채무|유동성장기부$|전환증권|전환조건부|컨버터블', NULL),
        ('borrowings_st', 'c_nm', 'nm', ['단기차입금'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('borrowings_lt', 'a_concept', 'concept', ['LongTermBorrowingsGross', 'LongtermBorrowings'], ['BS'], 'pick', NULL, NULL, 'stock', ['단기차입금', '전환사채', '비유동부채', '유동성장기부채', '유동성장기채무'], '차입|차임|사채|장기부채|단기부채|장기채무|유동성장기부$|전환증권|전환조건부|컨버터블', NULL),
        ('borrowings_lt', 'c_nm', 'nm', ['장기차입금'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('borrowings_lt_current', 'a_concept', 'concept', ['CurrentPortionOfLongtermBorrowings'], ['BS'], 'pick', NULL, NULL, 'stock', ['단기차입금', '전환사채', '사채', '기타유동부채'], '차입|차임|사채|장기부채|단기부채|장기채무|유동성장기부$|전환증권|전환조건부|컨버터블', NULL),
        ('borrowings_lt_current', 'c_nm', 'nm', ['유동성장기차입금', '유동성장기부채', '유동성장기채무'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('bonds', 'a_concept', 'concept', ['BondsIssued'], ['BS'], 'pick', NULL, NULL, 'stock', ['전환사채', '유동성전환사채'], '차입|차임|사채|장기부채|단기부채|장기채무|유동성장기부$|전환증권|전환조건부|컨버터블', NULL),
        ('bonds', 'c_nm', 'nm', ['사채'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('convertible_bonds', 'a_concept', 'concept', ['ConvertibleBonds', 'CurrentPortionOfConvertibleBonds'], ['BS'], 'pick', NULL, NULL, 'stock', ['사채', '유동성사채', '유동성장기사채', '유동성장기부채', '유동성리스부채'], '차입|차임|사채|장기부채|단기부채|장기채무|유동성장기부$|전환증권|전환조건부|컨버터블', NULL),
        ('convertible_bonds', 'c_nm', 'nm', ['전환사채', '유동성전환사채'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('short_term_instruments', 'a_concept', 'concept', ['ShortTermDepositsNotClassifiedAsCashEquivalents', 'ShorttermDepositsNotClassifiedAsCashEquivalents'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('short_term_instruments', 'c_nm', 'nm', ['단기금융상품'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('investments_associates', 'a_concept', 'concept', ['InvestmentsInAssociates'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('investments_associates', 'c_nm', 'nm', ['관계기업투자', '관계기업및공동기업투자'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('receivables', 'a_concept', 'concept', ['TradeAndOtherCurrentReceivables'], ['BS'], 'pick', NULL, NULL, 'stock', ['매출채권', '3.매출채권', '기타수취채권', '기타채권', '기타유동채권', '단기기타채권', '기타유동수취채권', '기타금융자산', '미수금및기타수취채권', '미수금및기타채권', '기타수채권', '매출채권외수취채권', '유동성기타채권', '미수금및수취채권', '기타단기수취채권', '기타수취채권(유동)', '단기기타수취채권', '유동기타수취채권', '대여금및수취채권', '대여금및수취채권(유동)', '단기대여금및수취채권', '미수금', '리스채권', '유동계약자산'], NULL, NULL),
        ('receivables', 'c_nm', 'nm', ['매출채권및기타유동채권', '매출채권및기타채권'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('receivables_trade', 'a_concept', 'concept', ['ShortTermTradeReceivable', 'CurrentTradeReceivables'], ['BS'], 'pick', NULL, NULL, 'stock', ['매출채권및기타유동채권', '매출채권및기타채권'], NULL, NULL),
        ('receivables_trade', 'c_nm', 'nm', ['매출채권'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('payables', 'a_concept', 'concept', ['TradeAndOtherCurrentPayables'], ['BS'], 'pick', NULL, NULL, 'stock', ['매입채무', '단기매입채무', '기타지급채무', '기타채무', '기타유동채무', '단기기타채무', '미지급금', '미지급금및기타채무', '단기기타금융부채', '기타금융채무', '매입채무외기타채무', '유동성기타채무', '차입금', '차입금및사채(유동)', '기타유동지급채무', '기타부채', '기타금융부채', '미지급금및기타지급채무', '미지급금및기타부채', '유동성장기부채', '유동화채무', '기타채무(유동)', '기타유동부채'], NULL, NULL),
        ('payables', 'c_nm', 'nm', ['매입채무및기타유동채무', '매입채무및기타채무'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('payables_trade', 'a_concept', 'concept', ['ShortTermTradePayables', 'TradeAndOtherCurrentPayablesToTradeSuppliers'], ['BS'], 'pick', NULL, NULL, 'stock', ['매입채무및기타유동채무', '매입채무및기타채무', '기타채무', '기타지급채무', '단기기타채무', '단기차입금', '대행미지급금'], NULL, NULL),
        ('payables_trade', 'c_nm', 'nm', ['매입채무'], ['BS'], 'pick', NULL, NULL, 'stock', NULL, NULL, NULL),
        ('cf_operating_ytd', 'a_concept', 'concept', ['CashFlowsFromUsedInOperatingActivities'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('cf_operating_ytd', 'c_nm', 'nm', ['영업활동현금흐름', '영업활동으로인한현금흐름', '영업활동순현금흐름', '영업활동으로인한순현금흐름'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('cf_investing_ytd', 'a_concept', 'concept', ['CashFlowsFromUsedInInvestingActivities'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('cf_investing_ytd', 'c_nm', 'nm', ['투자활동현금흐름', '투자활동으로인한현금흐름', '투자활동순현금흐름'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('cf_financing_ytd', 'a_concept', 'concept', ['CashFlowsFromUsedInFinancingActivities'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('cf_financing_ytd', 'c_nm', 'nm', ['재무활동현금흐름', '재무활동으로인한현금흐름', '재무활동순현금흐름'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('capex_ytd', 'a_concept', 'concept', ['PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities'], ['CF'], 'pick', NULL, 'standard', 'cf', NULL, NULL, NULL),
        ('capex_ytd', 'c_nm', 'nm', ['유형자산의취득', '유형자산취득'], ['CF'], 'pick', NULL, 'standard', 'cf', NULL, NULL, NULL),
        ('cf_depreciation_ytd', 'a_concept', 'concept', ['AdjustmentsForDepreciationExpense'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('cf_depreciation_ytd', 'c_nm', 'nm', ['감가상각비', '감가상각비에대한조정'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('cf_amortisation_ytd', 'a_concept', 'concept', ['AdjustmentsForAmortisationExpense'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('cf_amortisation_ytd', 'c_nm', 'nm', ['무형자산상각비', '무형자산상각비에대한조정'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('cf_interest_expense_ytd', 'a_concept', 'concept', ['AdjustmentsForInterestExpenses'], ['CF'], 'pick', NULL, NULL, 'cf', ['이자의지급', '이자지급'], NULL, NULL),
        ('cf_interest_expense_ytd', 'c_nm', 'nm', ['이자비용', '이자비용조정'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('interest_paid_ytd', 'a_concept', 'concept', ['InterestPaidClassifiedAsOperatingActivities', 'InterestPaidClassifiedAsFinancingActivities'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('interest_paid_ytd', 'c_nm', 'nm', ['이자지급', '이자의지급', '이자지급(영업)', '이자지급(재무)', '이자지급액'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('income_tax_paid_ytd', 'a_concept', 'concept', ['IncomeTaxesPaidRefundClassifiedAsOperatingActivities'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('income_tax_paid_ytd', 'c_nm', 'nm', ['법인세납부(환급)', '법인세납부', '법인세의납부'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('capex_intangible_ytd', 'a_concept', 'concept', ['PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('capex_intangible_ytd', 'c_nm', 'nm', ['무형자산의취득'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('ppe_disposal_ytd', 'a_concept', 'concept', ['ProceedsFromSalesOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('ppe_disposal_ytd', 'c_nm', 'nm', ['유형자산의처분'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('lease_paid_ytd', 'a_concept', 'concept', ['PaymentsOfLeaseLiabilitiesClassifiedAsFinancingActivities', 'PaymentsOfFinanceLeaseLiabilitiesClassifiedAsFinancingActivities'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('lease_paid_ytd', 'c_nm', 'nm', ['리스부채의상환', '금융리스부채의지급', '리스부채의감소', '리스부채의지급'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('st_borrow_proceeds_ytd', 'a_concept', 'concept', ['ProceedsFromShortTermBorrowings'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('st_borrow_proceeds_ytd', 'c_nm', 'nm', ['단기차입금의증가', '단기차입금의차입'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('st_borrow_repaid_ytd', 'a_concept', 'concept', ['RepaymentsOfShortTermBorrowings'], ['CF'], 'pick', NULL, NULL, 'cf', ['유동성장기차입금의상환', '유동성장기차입금의감소', '유동성장기차입금상환', '유동성장기차입금감소', '유동성장기부채의상환', '유동성장기부채의감소', '유동성장기부채상환', '유동성장기부채감소', '(유동성)장기부채의상환', '유동성장기차입부채의상환', '유동성장기차입부채의감소', '유동성장차입금의상환', '유동성장기채무의상환', '유동성장기채무의감소', '유동성차입금의상환', '유동성차입금의감소', '재무활동으로인한현금유출액', '기타금융부채의감소'], NULL, NULL),
        ('st_borrow_repaid_ytd', 'c_nm', 'nm', ['단기차입금의상환', '단기차입금의감소'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('lt_borrow_proceeds_ytd', 'a_concept', 'concept', ['ProceedsFromLongTermBorrowings'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('lt_borrow_proceeds_ytd', 'c_nm', 'nm', ['장기차입금의증가', '장기차입금의차입'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('lt_borrow_repaid_ytd', 'a_concept', 'concept', ['RepaymentsOfLongTermBorrowings'], ['CF'], 'pick', NULL, NULL, 'cf', ['유동성장기차입금의상환', '유동성장기차입금의감소', '유동성장기차입금상환', '유동성장기차입금감소', '유동성장기부채의상환', '유동성장기부채의감소', '유동성장기부채상환', '유동성장기부채감소', '(유동성)장기부채의상환', '유동성장기차입부채의상환', '유동성장기차입부채의감소', '유동성장차입금의상환', '유동성장기채무의상환', '유동성장기채무의감소', '유동성차입금의상환', '유동성차입금의감소'], NULL, NULL),
        ('lt_borrow_repaid_ytd', 'c_nm', 'nm', ['장기차입금의상환'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('bonds_proceeds_ytd', 'a_concept', 'concept', ['ProceedsFromBonds'], ['CF'], 'pick', NULL, NULL, 'cf', ['전환사채의발행'], NULL, NULL),
        ('bonds_proceeds_ytd', 'c_nm', 'nm', ['사채의발행', '사채의증가'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('bonds_repaid_ytd', 'a_concept', 'concept', ['RepaymentsOfBonds'], ['CF'], 'pick', NULL, NULL, 'cf', ['전환사채의상환', '유동성장기차입금의상환', '유동성장기차입금의감소', '유동성장기차입금상환', '유동성장기차입금감소', '유동성장기부채의상환', '유동성장기부채의감소', '유동성장기부채상환', '유동성장기부채감소', '(유동성)장기부채의상환', '유동성장기차입부채의상환', '유동성장기차입부채의감소', '유동성장차입금의상환', '유동성장기채무의상환', '유동성장기채무의감소', '유동성차입금의상환', '유동성차입금의감소'], NULL, NULL),
        ('bonds_repaid_ytd', 'c_nm', 'nm', ['사채의상환'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('lt_current_repaid_ytd', 'c_nm', 'nm', ['유동성장기차입금의상환', '유동성장기차입금의감소', '유동성장기차입금상환', '유동성장기차입금감소', '유동성장기부채의상환', '유동성장기부채의감소', '유동성장기부채상환', '유동성장기부채감소', '(유동성)장기부채의상환', '유동성장기차입부채의상환', '유동성장기차입부채의감소', '유동성장차입금의상환', '유동성장기채무의상환', '유동성장기채무의감소', '유동성차입금의상환', '유동성차입금의감소'], ['CF'], 'pick', NULL, NULL, 'cf', NULL, NULL, NULL),
        ('revenue', 'd_insurance_gross', 'concept', ['OperatingIncomeInsurance', 'InvestmentIncome'], ['IS', 'CIS'], 'sum', 'InvestmentIncome', 'insurance_gross', 'flow', NULL, NULL, NULL),
        ('revenue', 'e_banking_gross', 'concept', ['RevenueFromInterest', 'FeeAndCommissionIncome', 'OperatingIncomeInsurance'], ['IS', 'CIS'], 'sum', 'RevenueFromInterest', 'banking_gross', 'flow', NULL, NULL, NULL),
        ('capex_ytd', 'd_ppe_parts', 'concept', ['PurchaseOfLand', 'PurchaseOfBuildings', 'PurchaseOfStructure', 'PurchaseOfMachinery', 'PurchaseOfVehicles', 'PurchaseOfOfficeEquipment', 'PurchaseOfConstructionInProgress', 'PurchaseOfOtherPropertyPlantAndEquipment', 'PurchaseOfFixturesAndFittings'], ['CF'], 'sum_abs', NULL, 'ppe_parts', 'cf', NULL, NULL, NULL),
        ('capex_ytd', 'd_ppe_parts', 'nm_nonstd', ['토지의취득', '토지취득', '건물의취득', '건물취득', '구축물의취득', '구축물취득', '기계장치의취득', '기계장치취득', '차량운반구의취득', '차량운반구취득', '비품의취득', '비품취득', '집기의취득', '집기취득', '집기비품의취득', '집기비품취득', '사무용비품의취득', '사무용비품취득', '공구의취득', '공구취득', '공구와기구의취득', '공구와기구취득', '공구기구의취득', '공구기구취득', '시설장치의취득', '시설장치취득', '시설물의취득', '시설물취득', '금형의취득', '금형취득', '건설중인자산의취득', '건설중인자산취득', '건설중자산의취득', '건설중자산취득', '건설중인유형자산의취득', '건설중인유형자산취득', '건설중인자산(유형자산)의취득', '건설중인자산(유형자산)취득', '기타유형자산의취득', '기타유형자산취득', '기타의유형자산의취득', '기타의유형자산취득', '건물부속설비의취득', '건물부속설비취득', '임차자산개량의취득', '임차자산개량취득', '리스개량자산의취득', '리스개량자산취득'], ['CF'], 'sum_abs', NULL, 'ppe_parts', 'cf', NULL, NULL, NULL),
        ('capex_ytd', 'e_ppe_combined', 'nm_nonstd', ['유형자산및투자부동산의취득', '투자부동산및유형자산의취득'], ['CF'], 'pick', NULL, 'ppe_incl_invprop', 'cf', NULL, NULL, NULL)
),
_qcode(reprt_code) AS (
    -- 3개월 손익을 싣는 분기 판본. q4 파생은 이 셋이 다 있어야 선다(부분합 금지).
    VALUES ('11012'), ('11013'), ('11014')
),
_rcode(reprt_code) AS (
    -- 한 회계연도의 보고서 판본 전부 — q4_derived_n_rows 의 상한(넷)
    VALUES ('11011'), ('11012'), ('11013'), ('11014')
),
grp AS (
    -- 모집단. `WHERE account_std` 는 GATES §3-⑫ 우변과 같은 술어다.
    -- 판본 = 그룹의 **최신 접수**(G-21, N-25 Q2). 일일 수집이 원본 뒤에 정정을 덧붙인 그룹을 첫 접수에
    -- 고정하면 정정 값이 영영 안 들어오고, 줄 순서(ord)를 바꾼 계정은 두 판의 줄이 다 살아 `pick` 이
    -- 모호 NULL 이 된다(이오플로우 01274310 total_equity). 백필 구간(API = 최신 정정본 하나)과 같은
    -- 정책이다 — 정정 값 + 그 판의 공개일(B-41 결정 A). 원본 구간의 원본 값은 4C 몫이다.
    -- 그룹 = 요청 키 + 보고서 기간(`rp`, e1.36.0 · N-74 — 머리말). 접수마다 먼저 접고(원장 줄 수가 많다) 기간 표기를 붙인다.
    SELECT r.corp_code, r.bsns_year, r.reprt_code, r.fs_div,
           coalesce(p.period_label, '')                         AS rp,
           max(r.rcept_no)                                      AS rcept_no,
           min(r.currency)                                      AS currency,
           bool_and(r.is_krw_group)                             AS is_krw_group
    FROM (SELECT corp_code, bsns_year, reprt_code, fs_div, rcept_no,
                 min(currency)                                  AS currency,
                 bool_and(is_krw)                               AS is_krw_group,
                 bool_or(account_std)                           AS has_std
          FROM stg_fin
          GROUP BY corp_code, bsns_year, reprt_code, fs_div, rcept_no) r
    LEFT JOIN disclosure_version p ON p.rcept_no = r.rcept_no
    GROUP BY r.corp_code, r.bsns_year, r.reprt_code, r.fs_div, coalesce(p.period_label, '')
    HAVING bool_or(r.has_std)
),
fin AS (
    SELECT f.corp_code, f.bsns_year, f.reprt_code, f.fs_div, g.rp, f.sj_div,
           regexp_replace(f.account_id, '^(ifrs-full_|ifrs_|dart_)', '')  AS concept,
           -- 계정명은 **원문과 공백 뗀 판**을 함께 싣는다(F-A2). DART 계정명의 공백은 회사마다
           -- 임의라('영업활동으로 인한 순현금흐름' · '유형자산 및 투자부동산의 취득', CF
           -- 90,456행에 공백) 원문으로 완전일치하면 같은 계정이 결측이 된다. 토큰도 같은 규칙으로
           -- 정규화된 판이 `_acct` 에 들어 있다(rules_s12.norm_nm). 원문은 `pick` 의 우선순위
           -- (`nm_exact`)에 쓴다 — 공백 변형을 받아들이되 **원래 이기던 줄이 계속 이겨야** 한다.
           -- 공백 뗀 판은 **stage 가 적는다**(T-E, `rules_dart.STG_FIN.extras.account_nm_norm`).
           -- 같은 정규화를 소비층마다 되풀이하지 않는다 — 여기서는 읽기만 한다.
           f.account_nm,
           f.account_nm_norm,
           f.account_std,
           f.thstrm_amount,
           -- 연초 누계 칸 — 분기 손익의 4분기 파생(9개월 누계)과 누계 칸 분기 표식이 읽는다(e1.32.0 연구 DB S1-d).
           -- 사업보고서·재무상태표·현금흐름표 줄은 원천에서 비어 있다.
           f.thstrm_add_amount
    FROM stg_fin f
    -- (요청 키, 접수번호)는 `grp` 에서 유일하다(접수 하나의 보고서 기간은 하나) — 줄이 늘지 않는다
    JOIN grp g
      ON g.corp_code = f.corp_code AND g.bsns_year = f.bsns_year
     AND g.reprt_code = f.reprt_code AND g.fs_div = f.fs_div
     AND g.rcept_no = f.rcept_no                -- 그룹의 최신 판본 줄만(G-21) — 판끼리 섞지 않는다
    -- 자연키 8열(rules_dart.STG_FIN natural_key)당 1행 — 같은 접수의 재수집 판본을 접는다.
    -- first_write_wins(`observed_date` 최소).
    QUALIFY row_number() OVER (
        PARTITION BY f.corp_code, f.bsns_year, f.reprt_code, f.fs_div, g.rp, f.sj_div,
                     f.account_id, f.account_detail, f.ord
        ORDER BY f.observed_date NULLS LAST, f.thstrm_amount NULLS LAST,
                 f.thstrm_add_amount NULLS LAST) = 1
),
dt AS (
    -- 접수일·공개일 원천. 접수번호당 1행으로 접어야 `head` 조인이 grp 행을 늘리지 않는다.
    -- `available_date` 는 stage 가 보정한 공개일이다(원천 rcept_dt 와 접수번호 날짜 중 늦은 쪽 —
    -- E08·J-41, 보정 규칙은 stage 한 곳). `rcept_dt` 는 원천 그대로 기간 판정·접수 지연 격리 축이다.
    SELECT rcept_no, rcept_dt, available_date
    FROM stg_disclosure
    QUALIFY row_number() OVER (PARTITION BY rcept_no
                               ORDER BY observed_date NULLS LAST, rcept_dt NULLS LAST) = 1
),
ver AS (
    -- 정정본의 원본 공시일 승계 — **값으로 판정**(e1.32.0 연구 DB S1-b. 09-30 e1.22.0 의 낱말 판정 대체).
    -- 공개일 = 그 값이 처음 공개된 날이다. DART API 는 정정이 있으면 정정본만 돌려주므로 이 판의 값은
    -- 정정본이고, 원본과 값이 같다는 **증거가 있을 때만** 원본 공시일을 잇는다.
    -- 대상 = 그룹의 판(최신 접수)이 정정이고 링크된 원본이 있으며, 정정 첫 장의 원본 제출일이 원본 접수일과
    -- 1일 안(`date_check` exact·off_1d)이고 원본 공개일이 정정 공개일보다 이른 그룹. 링크·날짜 조건은
    -- e1.22.0 그대로다 — 한 그룹에 다른 보고서가 묶이는 경우(한화리츠 01669226)를 막는다. 날짜는 두 판
    -- 모두 stage 공개일(`dt`) — 원본이 재제출본이면 원천 rcept_dt 가 접수번호보다 이르다(J-41).
    -- 정정 첫 장 항목 낱말(`disclosure_version.corr_has_fin_item`)은 보지 않는다 — 값을 볼 수 있으면 낱말은
    -- 대리 지표이고, 볼 수 없으면 승계하지 않으므로 쓸 곳이 없다(낱말이 놓친 계정명 나열·오타·
    -- '회계오류수정' 정정이 정정일보다 최대 1,765일 일찍 보였다). 값이 같으면 사유가 재작성·재감사여도 잇는다.
    -- **값 대조는 이 그룹들로 먼저 좁힌 뒤 stg_fin 을 읽는다**(`vside` 등호 조인) — fin_std 빌드의 메모리
    -- 상한이 빠듯하다(서버 최대 RSS 7.2GB / 8GB).
    SELECT g.corp_code, g.bsns_year, g.reprt_code, g.fs_div, g.rp, g.rcept_no, c.orig_rcept_no,
           od.available_date                                    AS orig_avail_dt
    FROM grp g
    JOIN disclosure_version c ON c.rcept_no = g.rcept_no
    JOIN dt od ON od.rcept_no = c.orig_rcept_no
    JOIN dt cd ON cd.rcept_no = g.rcept_no
    WHERE c.is_correction
      AND c.date_check IN ('exact', 'off_1d')
      AND od.available_date < cd.available_date
),
vside AS (
    -- 대조할 두 판의 접수번호와 부호 — 정정 판(그룹의 판) +1 · 원본 판 −1
    SELECT corp_code, bsns_year, reprt_code, fs_div, rp, rcept_no, 1 AS side FROM ver
    UNION ALL
    SELECT corp_code, bsns_year, reprt_code, fs_div, rp, orig_rcept_no, -1 FROM ver
),
vline AS (
    -- 두 판의 줄. fin_std 가 읽는 네 표만(`_acct` 의 sjs) — 자본변동표 구성요소 표기 변경은 값과 무관하다.
    -- 같은 판 재수집 줄은 `fin` 과 같은 자연키 + first_write_wins 로 접는다. 원본 줄은 같은 그룹
    -- (corp_code · bsns_year · reprt_code · fs_div)에 있어야 한다.
    SELECT s.corp_code, s.bsns_year, s.reprt_code, s.fs_div, s.rp, s.side,
           f.sj_div, f.account_id, f.account_detail, f.account_nm, f.thstrm_amount, f.currency
    FROM stg_fin f
    JOIN vside s
      ON s.corp_code = f.corp_code AND s.bsns_year = f.bsns_year
     AND s.reprt_code = f.reprt_code AND s.fs_div = f.fs_div AND s.rcept_no = f.rcept_no
    WHERE f.sj_div IN ('BS', 'IS', 'CIS', 'CF')
    QUALIFY row_number() OVER (
        PARTITION BY f.corp_code, f.bsns_year, f.reprt_code, f.fs_div, f.rcept_no, f.sj_div,
                     f.account_id, f.account_detail, f.ord
        ORDER BY f.observed_date NULLS LAST, f.thstrm_amount NULLS LAST) = 1
),
same_val AS (
    -- 값이 같다 = 줄 (sj_div, account_id, account_detail, account_nm, thstrm_amount, currency) 의
    -- 다중집합이 두 판에서 같다: 줄마다 (정정 판 수 − 원본 판 수)가 전부 0. 오차 0(원 단위 DECIMAL),
    -- NULL 은 NULL 끼리만 같고(GROUP BY 가 한 묶음으로 본다), 단위는 보정하지 않으며(×1000 은 다름),
    -- 줄 순서(ord)는 보지 않는다. 원본 줄이 없으면(백필 구간) 정정 줄의 +1 이 남아 빠지고, 두 판 모두
    -- 네 표 줄이 없으면 그룹이 여기 없다 — 증거가 없으면 정정일이다.
    SELECT corp_code, bsns_year, reprt_code, fs_div, rp
    FROM (SELECT corp_code, bsns_year, reprt_code, fs_div, rp, sj_div, account_id, account_detail,
                 account_nm, thstrm_amount, currency, sum(side) AS d
          FROM vline
          GROUP BY corp_code, bsns_year, reprt_code, fs_div, rp, sj_div, account_id, account_detail,
                   account_nm, thstrm_amount, currency) x
    GROUP BY corp_code, bsns_year, reprt_code, fs_div, rp
    HAVING bool_and(d = 0)
),
redate AS (
    -- 승계 그룹과 원본 공개일. 그룹 축이다 — 같은 정정의 CFS 는 같고 OFS 는 다를 수 있다.
    SELECT v.corp_code, v.bsns_year, v.reprt_code, v.fs_div, v.rp, v.orig_avail_dt
    FROM ver v
    SEMI JOIN same_val s
      ON s.corp_code = v.corp_code AND s.bsns_year = v.bsns_year
     AND s.reprt_code = v.reprt_code AND s.fs_div = v.fs_div AND s.rp = v.rp
),
req AS (
    -- 대체 규칙의 발동 조건(fin_map.REVENUE_FALLBACK.require) — 태그 존재 여부
    SELECT corp_code, bsns_year, reprt_code, fs_div, rp,
           bool_or(concept = 'InvestmentIncome')                 AS has_investment_income,
           bool_or(concept = 'RevenueFromInterest')              AS has_interest_revenue
    FROM fin
    WHERE sj_div IN ('IS', 'CIS')
    GROUP BY corp_code, bsns_year, reprt_code, fs_div, rp
),
nm_res AS (
    -- 계정 ID tier 의 이름 조건(N-116, `rules_s12.acct_rows` 의 `need_re` · `ban_re`)에 걸리는 이름마다 맞은 정규식 목록.
    -- 그 ID 가 붙은 이름만 정규식마다 한 번 대조한다 - `hit` 의 줄 × 규칙 짝마다 돌리면 빌드 CPU 가 여러 배로 는다
    SELECT n.account_nm_norm, list(n.re) AS res
    FROM (SELECT DISTINCT f.account_nm_norm, r.re
          FROM fin f
          JOIN (SELECT DISTINCT unnest(tokens) AS concept, re
                FROM (SELECT tokens, need_re AS re FROM _acct WHERE need_re IS NOT NULL
                      UNION ALL SELECT tokens, ban_re FROM _acct WHERE ban_re IS NOT NULL)) r
            ON r.concept = f.concept) n
    WHERE regexp_matches(n.account_nm_norm, n.re)
    GROUP BY n.account_nm_norm
),
hit AS (
    SELECT f.corp_code, f.bsns_year, f.reprt_code, f.fs_div, f.rp,
           a.metric, a.tier, a.agg, a.basis, a.family,
           list_position(a.sjs, f.sj_div)                        AS sj_rank,
           -- 0 = 공백 정규화 없이도 걸리던 줄(태그 히트 포함) · 1 = 공백을 떼야 걸린 줄.
           -- `val` 의 `pick` 이 0 을 먼저 본다(F-A4) — 정규화가 없던 때 뽑히던 값을 지킨다.
           CASE WHEN a.kind = 'concept' OR f.account_nm = f.account_nm_norm
                THEN 0 ELSE 1 END                                 AS nm_exact,
           f.thstrm_amount                                       AS val,
           f.thstrm_add_amount                                   AS val_add,
           -- 현금흐름 칸만 - 줄 이름에 든 뜻 낱말(`rules_s12.CF_Q_MEANING_WORDS`)을 이어 붙인 문자열. `cfq` 가 새 15칸에서 앞뒤
           -- 보고서의 낱말을 견준다(N-116 5차). 다른 칸은 NULL 이다
           CASE WHEN a.family = 'cf'
                THEN array_to_string(list_filter(['단기', '장기', '사채', '투자부동산', '무형'],
                                                 lambda w: contains(f.account_nm_norm, w)), ',') END AS nm_words
    FROM fin f
    JOIN _acct a
      ON list_position(a.sjs, f.sj_div) IS NOT NULL
     AND ((a.kind = 'concept' AND list_contains(a.tokens, f.concept))
       OR (a.kind = 'nm' AND list_contains(a.tokens, f.account_nm_norm))
       -- `nm_nonstd` = 표준계정코드 미사용 행(account_std=false)만 보는 이름 폴백. capex 자산별
       -- 합은 concept 줄과 **같은 tier** 라 표준 태그 줄을 이름으로 또 세면 두 번 더해진다
       -- (`건설중인자산의 취득` 등은 표준 태그의 계정명이기도 하다 — fin_map.CAPEX_FALLBACK).
       -- 합산 줄(tier e_ppe_combined)도 표준 태그를 안 단 회사만 잡으면 되므로 같은 kind 다.
       OR (a.kind = 'nm_nonstd' AND NOT f.account_std
           AND list_contains(a.tokens, f.account_nm_norm)))
    LEFT JOIN req r
      ON r.corp_code = f.corp_code AND r.bsns_year = f.bsns_year
     AND r.reprt_code = f.reprt_code AND r.fs_div = f.fs_div AND r.rp = f.rp
    LEFT JOIN nm_res x
      ON x.account_nm_norm = f.account_nm_norm
    WHERE f.thstrm_amount IS NOT NULL
      -- 계정 ID 와 줄 이름이 다른 계정을 가리키는 줄은 이름을 믿는다(N-85, `rules_s12._MISTAGGED_WITH`)
      AND list_contains(a.ban_nms, f.account_nm_norm) IS NOT TRUE
      -- 계정 ID tier 의 이름 조건(N-116, `nm_res`)
      AND (a.need_re IS NULL OR coalesce(list_contains(x.res, a.need_re), FALSE))
      AND NOT coalesce(list_contains(x.res, a.ban_re), FALSE)
      -- 이름이 '결손금' 뿐인 이익잉여금 줄의 양수는 부호를 잘못 적었는지 이름이 틀렸는지 가를 수 없어 받지 않는다(N-116)
      AND NOT (a.metric = 'retained_earnings' AND f.account_nm_norm LIKE '%결손%'
               AND f.account_nm_norm NOT LIKE '%잉여금%' AND f.thstrm_amount > 0)
      -- 이름 폴백 순이익 줄 가운데 이름이 '순손실' 로 끝나는 줄(끝 점 꼴 포함)의 양수는 손실을 크기로 적은 것이라
      -- 받지 않는다(N-124, 00753643 2015 '당기순손실' 56억 - 자본변동표는 -56억)
      AND NOT (a.metric = 'net_income' AND a.kind = 'nm' AND regexp_matches(f.account_nm_norm, '순손실[.]?$')
               AND f.thstrm_amount > 0)
      AND (a.require_tag IS NULL
           OR (a.require_tag = 'InvestmentIncome' AND r.has_investment_income)
           OR (a.require_tag = 'RevenueFromInterest' AND r.has_interest_revenue))
),
best_tier AS (
    -- 우선순위 ① tier — 앞선 tier 가 한 건이라도 있으면 거기서 끝난다(fin_map concept_alt·nm 규칙)
    SELECT corp_code, bsns_year, reprt_code, fs_div, rp, metric, min(tier) AS tier
    FROM hit
    GROUP BY corp_code, bsns_year, reprt_code, fs_div, rp, metric
),
best AS (
    -- 우선순위 ② 같은 tier 안에서 sj 순서(IS → CIS)
    SELECT h.corp_code, h.bsns_year, h.reprt_code, h.fs_div, h.rp, h.metric, h.tier,
           min(h.sj_rank)                                        AS sj_rank
    FROM hit h
    JOIN best_tier b
      ON b.corp_code = h.corp_code AND b.bsns_year = h.bsns_year
     AND b.reprt_code = h.reprt_code AND b.fs_div = h.fs_div AND b.rp = h.rp AND b.metric = h.metric
     AND b.tier = h.tier
    GROUP BY h.corp_code, h.bsns_year, h.reprt_code, h.fs_div, h.rp, h.metric, h.tier
),
val AS (
    SELECT h.corp_code, h.bsns_year, h.reprt_code, h.fs_div, h.rp, h.metric,
           min(h.family)                                         AS family,
           min(h.basis)                                          AS basis,
           -- `sum_abs` 는 **크기의 합**이다(F-A4) — 자산별 취득 줄은 한 표 안에서도 부호가
           -- 섞여(표준 태그 +, 비표준 −) 그냥 더하면 취득이 상계된다. `sum` 은 종전대로 부호를
           -- 지킨다(금융업 매출 대체 · lease_liab).
           -- `pick` 은 공백 없는 원문(nm_exact=0)이 먼저다: 그런 줄이 있고 값이 하나로 모이면
           -- 그것을 쓰고, 없을 때만 공백 변형까지 보며(값이 하나면 채운다), 그래도 갈리면
           -- NULL(모호). 공백 정규화 전에 뽑히던 값이 정규화 때문에 모호로 떨어지지 않는다.
           CASE WHEN min(h.agg) = 'sum'     THEN sum(h.val)
                WHEN min(h.agg) = 'sum_abs' THEN sum(abs(h.val))
                WHEN count(DISTINCT h.val) FILTER (WHERE h.nm_exact = 0) = 1
                     THEN min(h.val) FILTER (WHERE h.nm_exact = 0)
                WHEN count(*) FILTER (WHERE h.nm_exact = 0) = 0
                     AND count(DISTINCT h.val) = 1 THEN min(h.val)
           END                                                   AS v,
           -- 연초 누계(e1.32.0 연구 DB S1-d) — 위 `v` 를 고른 **바로 그 줄들**의 `thstrm_add_amount`. 갈래를 `v` 와
           -- 같은 집계 안에 두어 같은 줄임을 구조로 지킨다(`hit` 를 다시 읽지 않는다 — 빌드 메모리가 빠듯하다).
           -- `sum`·`sum_abs` 는 같은 줄들의 누계를 같은 방식으로 더하되 한 줄이라도 비면 NULL(부분합 금지),
           -- `pick` 은 고른 줄 전부에 누계가 있고 하나로 모일 때만 그 값(갈리거나 비면 NULL). 모임은 min = max 로
           -- 본다 — 다 찬 줄에서 count(DISTINCT) = 1 과 같고 DISTINCT 집계의 해시 표를 더 만들지 않는다.
           CASE WHEN min(h.agg) = 'sum'
                     THEN CASE WHEN count(h.val_add) = count(*) THEN sum(h.val_add) END
                WHEN min(h.agg) = 'sum_abs'
                     THEN CASE WHEN count(h.val_add) = count(*) THEN sum(abs(h.val_add)) END
                WHEN count(DISTINCT h.val) FILTER (WHERE h.nm_exact = 0) = 1
                     THEN CASE WHEN count(h.val_add) FILTER (WHERE h.nm_exact = 0)
                                    = count(*) FILTER (WHERE h.nm_exact = 0)
                                    AND min(h.val_add) FILTER (WHERE h.nm_exact = 0)
                                        = max(h.val_add) FILTER (WHERE h.nm_exact = 0)
                               THEN min(h.val_add) FILTER (WHERE h.nm_exact = 0) END
                WHEN count(*) FILTER (WHERE h.nm_exact = 0) = 0
                     AND count(DISTINCT h.val) = 1
                     THEN CASE WHEN count(h.val_add) = count(*) AND min(h.val_add) = max(h.val_add)
                               THEN min(h.val_add) END
           END                                                   AS v_ytd,
           -- 고른 줄들의 뜻 낱말(`hit.nm_words`). 줄마다 다르면 가장 작은 것과 큰 것을 함께 싣는다 - 리스트 집계는 빌드를 늦춘다
           CASE WHEN min(h.nm_words) = max(h.nm_words) THEN min(h.nm_words)
                ELSE min(h.nm_words) || '|' || max(h.nm_words) END AS nm_words
    FROM hit h
    JOIN best b
      ON b.corp_code = h.corp_code AND b.bsns_year = h.bsns_year
     AND b.reprt_code = h.reprt_code AND b.fs_div = h.fs_div AND b.rp = h.rp AND b.metric = h.metric
     AND b.tier = h.tier AND b.sj_rank = h.sj_rank
    GROUP BY h.corp_code, h.bsns_year, h.reprt_code, h.fs_div, h.rp, h.metric
),
doc AS (
    SELECT rcept_no, period_from, period_to, doc_acode
    FROM stg_doc_meta
    WHERE member_role = 'main' AND period_to IS NOT NULL AND period_from IS NOT NULL
      AND doc_acode IN ('11011', '11012', '11013')
    QUALIFY row_number() OVER (PARTITION BY rcept_no
                               ORDER BY period_to, period_from, doc_acode) = 1
),
chain_doc AS (
    -- 그룹의 판(최신 접수)에 기간 문서가 없으면(정정 ZIP 미제공 014 등) **같은 정정 사슬**의 다른 판
    -- 문서로 기간을 잇는다 — 정정과 원본은 같은 보고서라 기간이 같다. 없으면 G-21 이 고른 정정의 접수일이
    -- 추정 창(0~period_end_lag_max_days) 밖일 때 그룹이 통째로 `period_unresolved` 가 된다.
    -- 사슬은 disclosure_version 링크(정정 → 원본, 링크가 성립한 것만)로만 묶는다. 그룹(API 요청 축)의
    -- 아무 접수나 쓰지 않는다 — 한 그룹에 서로 다른 보고서가 묶일 수 있다(한화리츠 01669226 반기
    -- 2026.01·2026.07). 사슬에 문서가 여럿이면 최신 판(가장 큰 rcept_no)의 문서다.
    -- 전제: disclosure_version 이 정정 체인을 평평하게 접는다(정정의 orig_rcept_no 는 언제나 원본) —
    -- S11 EG3 `n_link_orig_invalid`·`n_is_correction_prefix_mismatch` 가 지킨다.
    -- 사슬 문서가 판보다 늦은 접수일 수 있으나 기간은 보고서의 고정 속성이라 값이 새지 않는다.
    SELECT g.corp_code, g.bsns_year, g.reprt_code, g.fs_div, g.rp,
           m.period_from, m.period_to, m.doc_acode
    FROM grp g
    JOIN disclosure_version s ON s.rcept_no = g.rcept_no
    JOIN disclosure_version x
      ON coalesce(x.orig_rcept_no, x.rcept_no) = coalesce(s.orig_rcept_no, s.rcept_no)
    JOIN doc m ON m.rcept_no = x.rcept_no
    WHERE NOT EXISTS (SELECT 1 FROM doc o WHERE o.rcept_no = g.rcept_no)
    -- 유효한 사슬 안에서는 기간이 같아 어느 판을 골라도 결과가 같다 — 정렬은 결정성을 위한 것이다.
    QUALIFY row_number() OVER (PARTITION BY g.corp_code, g.bsns_year, g.reprt_code, g.fs_div, g.rp
                               ORDER BY x.rcept_no DESC) = 1
),
head AS (
    -- `rcept_dt` 는 이 판의 원천 접수일(기간 판정·접수 지연 격리는 이 축), `avail_dt` 는 공개일 축이다 —
    -- 원본 공시일을 승계한 정정본(`redate`)은 `available_date < rcept_dt`, 원천 rcept_dt 가 접수번호보다
    -- 이른 재제출본(J-41)은 `available_date > rcept_dt` 로 드러난다.
    SELECT g.*,
           d.rcept_dt,
           coalesce(rd.orig_avail_dt, d.available_date)          AS avail_dt,
           -- 기간 문서: 그 판 자신 → 없으면 같은 정정 사슬의 문서(`chain_doc`). `doc` 은 세 열이 다
           -- 차거나 다 비므로 열마다 coalesce 해도 한 문서의 값이 섞이지 않는다.
           coalesce(m.period_from, cd.period_from)               AS period_from,
           coalesce(m.period_to, cd.period_to)                   AS period_to,
           coalesce(m.doc_acode, cd.doc_acode)                   AS doc_acode,
           c.fiscal_month
    FROM grp g
    LEFT JOIN dt d ON d.rcept_no = g.rcept_no
    LEFT JOIN redate rd
      ON rd.corp_code = g.corp_code AND rd.bsns_year = g.bsns_year
     AND rd.reprt_code = g.reprt_code AND rd.fs_div = g.fs_div AND rd.rp = g.rp
    LEFT JOIN doc m ON m.rcept_no = g.rcept_no
    LEFT JOIN chain_doc cd
      ON cd.corp_code = g.corp_code AND cd.bsns_year = g.bsns_year
     AND cd.reprt_code = g.reprt_code AND cd.fs_div = g.fs_div AND cd.rp = g.rp
    LEFT JOIN corp c ON c.corp_code = g.corp_code
),
pe_cand AS (
    -- 문서 없는 그룹의 후보 기간 말일 — 결산월 말일(bsns_year · bsns_year+1)에서 보고서 종류만큼 당긴다
    SELECT h.corp_code, h.bsns_year, h.reprt_code, h.fs_div, h.rp,
           last_day(make_date(CAST(h.bsns_year AS INTEGER) + y.off, h.fiscal_month, 1)
                    - INTERVAL (CASE h.reprt_code WHEN '11011' THEN 0
                                                  WHEN '11012' THEN k.half_months
                                                  WHEN '11013' THEN k.three_quarter_months
                                                  ELSE k.quarter_months END) MONTH)  AS pe
    FROM head h
    CROSS JOIN _const k
    CROSS JOIN (SELECT unnest([0, 1]) AS off) y
    WHERE h.period_to IS NULL AND h.fiscal_month IS NOT NULL AND h.rcept_dt IS NOT NULL
),
pe_inf AS (
    SELECT c.corp_code, c.bsns_year, c.reprt_code, c.fs_div, c.rp,
           count(*)                                              AS n_cand,
           min(c.pe)                                             AS pe
    FROM pe_cand c
    JOIN head h
      ON h.corp_code = c.corp_code AND h.bsns_year = c.bsns_year
     AND h.reprt_code = c.reprt_code AND h.fs_div = c.fs_div AND h.rp = c.rp
    CROSS JOIN _const k
    WHERE date_diff('day', c.pe, h.rcept_dt) BETWEEN 0 AND CAST(k.period_end_lag_max_days AS BIGINT)
    GROUP BY c.corp_code, c.bsns_year, c.reprt_code, c.fs_div, c.rp
),
resolved AS (
    SELECT h.corp_code, h.bsns_year, h.reprt_code, h.fs_div, h.rp, h.rcept_no, h.rcept_dt,
           h.avail_dt,
           h.currency, h.is_krw_group,
           h.period_from                                         AS period_start,
           CASE WHEN h.period_to IS NOT NULL THEN h.period_to
                WHEN i.n_cand = 1 THEN i.pe END                  AS period_end,
           CASE WHEN h.period_to IS NOT NULL THEN 'document'
                WHEN i.n_cand = 1 THEN 'inferred' END            AS period_end_basis,
           CASE WHEN h.period_to IS NOT NULL THEN
                     CASE WHEN h.doc_acode <> '11013' THEN h.doc_acode
                          -- doc_acode 11013 은 1분기·3분기 공용. 3개월이면 1분기, 아니면 3분기.
                          WHEN date_diff('month', h.period_from, h.period_to) + 1
                               <= k.quarter_months THEN '11013'
                          ELSE '11014' END
                WHEN i.n_cand = 1 THEN h.reprt_code END          AS report_code
    FROM head h
    CROSS JOIN _const k
    LEFT JOIN pe_inf i
      ON i.corp_code = h.corp_code AND i.bsns_year = h.bsns_year
     AND i.reprt_code = h.reprt_code AND i.fs_div = h.fs_div AND i.rp = h.rp
),
judged0 AS (
    -- 격리 1차 — 원 단위 축 · 기간 · 접수 지연. 접수 지연은 **정정 사슬의 원본 접수일**로 잰다(e1.32.0 연구 DB
    -- S1-c). DART API 는 정정이 있으면 정정본 하나를 돌려줘 판의 `rcept_dt` 가 정정 접수일이므로, 정정일로
    -- 재면 원본을 제때 낸 보고서의 늦은 정정(정원엔시스 FY2015 원본 2016-03-30 · 2023-01-18 지분표 정정)이
    -- 버려진다. 이 상한이 잡을 것은 `period_end` 오판(1년 어긋나면 지연이 365일 넘게 튄다)과 음수 지연(결산 전
    -- 접수)이다 — 원본 자체가 상한 밖이거나 결산 전이면 여전히 격리한다. 원본 접수일은 **링크가 확인된
    -- 정정**에만 쓴다: `disclosure_version` 이 정정이고 첫 장의 원본 제출일이 링크된 원본 접수일과 1일 안
    -- (`date_check` exact·off_1d)일 때 `orig_rcept_no`(사슬을 평평하게 접어 언제나 원본)의 접수일. S1-b 승계
    -- (`ver`)와 같은 링크 조건이다 — 한 그룹에 다른 보고서가 묶이는 경우(한화리츠 01669226)를 막는다. 그 밖
    -- (정정 아님 · 링크 없음 · 날짜 확인 안 됨)은 자기 접수일이다. 날짜는 원천 `rcept_dt`(지연 축)이고, 공개일
    -- 승계(`redate` — 값 대조까지 요구)와는 따로 본다 — 값이 바뀐 정정은 정정일 공개로 남는다.
    SELECT r.*,
           CASE WHEN NOT coalesce(r.is_krw_group, FALSE)         THEN 'non_krw'
                WHEN r.period_end IS NULL                        THEN 'period_unresolved'
                WHEN r.rcept_dt IS NULL
                     OR date_diff('day', r.period_end, coalesce(od.rcept_dt, r.rcept_dt)) < 0
                     OR date_diff('day', r.period_end, coalesce(od.rcept_dt, r.rcept_dt))
                        > CAST(k.rcept_lag_p99_days AS BIGINT)   THEN 'rcept_lag_out_of_range'
           END                                                   AS pre_reject
    FROM resolved r
    CROSS JOIN _const k
    LEFT JOIN disclosure_version c
      ON c.rcept_no = r.rcept_no AND c.is_correction AND c.date_check IN ('exact', 'off_1d')
    LEFT JOIN dt od ON od.rcept_no = c.orig_rcept_no
),
ta AS (
    -- 자산총계 — 값 품질 격리(S1-c)의 축. 그룹당 한 값(`val` 의 pick, 모호하면 NULL).
    SELECT corp_code, bsns_year, reprt_code, fs_div, rp, CAST(v AS DOUBLE) AS v
    FROM val
    WHERE metric = 'total_asset'
),
scale AS (
    -- 단위 의심의 재료(e1.32.0 연구 DB S1-c). XBRL 전체 단위를 잘못 적은 보고서(×10³·×10⁶·÷10⁶)는 자산·매출이
    -- 같은 배수로 튄다(하나34호스팩 2025 1Q 자산 98,989,407.7억 — 앞뒤 분기 98.4억·99.6억). 같은 (법인, fs_div)
    -- 의 자산총계 **양수** 시계열(1차 격리 없는 행)에서 앞뒤 4칸(자기 포함 최대 9칸) 이동중앙값 대비
    -- |log10(자산 ÷ 중앙값)| 과 창 행 수를 낸다. 중앙값은 앞뒤를 함께 보므로 최신 행·첫 행 오류도 잡고,
    -- 계단 변화(합병)는 창의 과반이 새 수준이 되면 따라간다. 창 폭 넷 = 한 회계연도의 보고서 판본 수(`_rcode`)
    -- — ROWS 틀 폭도 숫자 리터럴 금지 규약(tests/test_equity_build.py)을 따른다.
    -- 판정에 필요한 열만 창에 싣는다(fin_std 빌드 메모리 상한이 빠듯하다 — 서버 최대 RSS 7.2GB / 8GB).
    SELECT corp_code, bsns_year, reprt_code, fs_div, rp,
           abs(log10(v / median(v) OVER w))                      AS dev,
           count(*) OVER w                                       AS n_win
    FROM (SELECT j.corp_code, j.bsns_year, j.reprt_code, j.fs_div, j.rp, j.period_end, j.report_code,
                 t.v, n.n_side
          FROM judged0 j
          JOIN ta t
            ON t.corp_code = j.corp_code AND t.bsns_year = j.bsns_year
           AND t.reprt_code = j.reprt_code AND t.fs_div = j.fs_div AND t.rp = j.rp
          CROSS JOIN (SELECT count(*) AS n_side FROM _rcode) n
          WHERE j.pre_reject IS NULL AND t.v > 0) s
    WINDOW w AS (PARTITION BY corp_code, fs_div
                 ORDER BY period_end, report_code, bsns_year, reprt_code, rp
                 ROWS BETWEEN n_side PRECEDING AND n_side FOLLOWING)
),
judged AS (
    -- 격리 2차 — 값 품질(e1.32.0 연구 DB S1-c). 1차 사유가 있으면 그것이 이긴다.
    -- `total_asset_nonpositive`: 자산총계 ≤ 0(BS 줄이 거의 다 0 인 빈 XBRL 7행 · 자산·부채만 0 인 정정본 1행).
    --   자산을 분모로 쓰는 비율이 무한대·NULL 이 되고 손익 0 이 TTM 에 섞인다. 로그 비율은 0 을 못 보므로 따로.
    -- `unit_scale_suspect`: 창 행 수 ≥ `unit_scale_min_rows` 이고 편차 ≥ `unit_scale_log10_min`(100배). 값을
    --   10^k 로 되돌리지 않는다 — EPS 는 같은 배수가 아니라 계정마다 되돌림이 다르다.
    -- 격리된 행은 `kept` 밖이라 4분기 파생·현금흐름 분기값·`revenue_basis_prev` 의 구성에서도 빠진다.
    SELECT j.* REPLACE (
             coalesce(j.pre_reject,
                      CASE WHEN t.v <= 0                           THEN 'total_asset_nonpositive'
                           WHEN s.n_win >= k.unit_scale_min_rows
                                AND s.dev >= k.unit_scale_log10_min THEN 'unit_scale_suspect'
                      END)                                       AS pre_reject)
    FROM judged0 j
    CROSS JOIN _const k
    LEFT JOIN ta t
      ON t.corp_code = j.corp_code AND t.bsns_year = j.bsns_year
     AND t.reprt_code = j.reprt_code AND t.fs_div = j.fs_div AND t.rp = j.rp
    LEFT JOIN scale s
      ON s.corp_code = j.corp_code AND s.bsns_year = j.bsns_year
     AND s.reprt_code = j.reprt_code AND s.fs_div = j.fs_div AND s.rp = j.rp
),
dup AS (
    -- 같은 grain 이 둘 이상이면 어느 판본이 옳은지 규칙이 못 고르므로 전부 `duplicate_vintage` 로 격리한다. 예외 하나 —
    -- 같은 접수가 두 bsns_year 로 온 grain(앞 해 보고서가 없어 그해 조회 응답에 다음 해 보고서가 실려 옴 — 082660
    -- 2024·2025, 10-31)은 같은 보고서라 bsns_year = 기말일 연도인 행이 정확히 하나면 그 행(`keep_year`)을 남긴다.
    -- DART `bsns_year` 는 기간 말일의 연도다(`kept` 주석 · #236). 남는 행 = `n_grain = 1 OR keep_year = bsns_year`.
    SELECT corp_code, period_end, report_code, fs_div, count(*) AS n_grain,
           CASE WHEN count(DISTINCT rcept_no) = 1
                     AND count(*) FILTER (WHERE TRY_CAST(bsns_year AS INTEGER) = year(period_end)) = 1
                THEN max(bsns_year) FILTER (WHERE TRY_CAST(bsns_year AS INTEGER) = year(period_end))
           END                                                   AS keep_year
    FROM judged
    WHERE pre_reject IS NULL
    GROUP BY corp_code, period_end, report_code, fs_div
),
kept AS (
    -- 산출에 남는 행(격리·`duplicate_vintage` 제외)의 회계기간 축. 4분기·현금흐름 분기 파생은
    -- `bsns_year` 가 아니라 이 축으로 묶는다(#236) — DART `bsns_year` 는 기간 말일의 연도라,
    -- 비12월 결산은 사업보고서와 같은 회계연도 분기의 연도가 다르다(3월 결산: 2021-03 사업보고서와
    -- 2021-06·09·12 분기가 둘 다 2021). 같은 회계연도는 결산월 말일에서 보고서 종류만큼 당긴
    -- 달의 말일로 찾는다(`pe_cand` 와 같은 달력 규약).
    -- 공개일은 원천 `rcept_dt` 가 아니라 stage 보정 공개일 `avail_dt` 를 싣는다(Q-4 병합 — `head` 주석).
    SELECT j.corp_code, j.bsns_year, j.reprt_code, j.fs_div, j.rp, j.period_end, j.report_code,
           j.avail_dt, j.period_start
    FROM judged j
    JOIN dup d
      ON d.corp_code = j.corp_code AND d.period_end = j.period_end
     AND d.report_code = j.report_code AND d.fs_div = j.fs_div
    WHERE j.pre_reject IS NULL AND (d.n_grain = 1 OR d.keep_year = j.bsns_year)
),
q4member AS (
    -- 사업보고서 행과 같은 회계연도의 1Q·반기·3Q 행
    SELECT a.corp_code, a.bsns_year, a.fs_div, a.rp,
           m.bsns_year                                           AS m_bsns_year,
           m.reprt_code                                          AS m_reprt_code,
           m.rp                                                  AS m_rp,
           m.report_code                                         AS m_report_code,
           m.avail_dt                                            AS m_avail_dt
    FROM kept a
    CROSS JOIN _const k
    JOIN kept m
      ON m.corp_code = a.corp_code AND m.fs_div = a.fs_div
     AND m.report_code IN (SELECT reprt_code FROM _qcode)
     AND m.period_end = last_day(a.period_end
                                 - INTERVAL (CASE m.report_code
                                                 WHEN '11013' THEN k.three_quarter_months
                                                 WHEN '11012' THEN k.half_months
                                                 ELSE k.quarter_months END) MONTH)
    WHERE a.reprt_code = '11011'
),
q4src AS (
    -- 같은 회계연도 1Q·반기·3Q 의 3개월 손익 값 수와 3분기 보고서의 9개월 누계(`val.v_ytd`, e1.32.0 연구 DB S1-d).
    -- 4분기는 누계만 빼지만 셋이 다 있어야(n_q = 3) 선다 — 성립 조건(부분합 금지)·구성 수·공개일 축은 그대로다.
    SELECT q.corp_code, q.bsns_year, q.fs_div, q.rp, v.metric,
           count(v.v)                                            AS n_q,
           max(v.v_ytd) FILTER (WHERE q.m_report_code = '11014') AS ytd_9m
    FROM q4member q
    JOIN val v
      ON v.corp_code = q.corp_code AND v.bsns_year = q.m_bsns_year
     AND v.reprt_code = q.m_reprt_code AND v.fs_div = q.fs_div AND v.rp = q.m_rp
    WHERE v.family = 'flow'
    GROUP BY q.corp_code, q.bsns_year, q.fs_div, q.rp, v.metric
),
q4 AS (
    -- 4분기 = 연간 − 9개월 누계(e1.32.0 연구 DB S1-d). 1분기·반기 '3개월' 칸을 더하던 옛 식은 3분기 보고서가
    -- 재분류·분할을 반영해 다시 적은 9개월과 기준이 섞였다(동진쎄미켐 FY2025 매출 1,493억 → 누계 식 3,092억 =
    -- WISE). 누계가 없으면 대체식 없이 NULL. 연간·누계 모두 그룹 최신 판(`api_restated`)이라 같은 규약이다.
    SELECT a.corp_code, a.bsns_year, a.fs_div, a.rp, a.metric,
           a.v - q.ytd_9m                                        AS v
    FROM val a
    JOIN q4src q
      ON q.corp_code = a.corp_code AND q.bsns_year = a.bsns_year
     AND q.fs_div = a.fs_div AND q.rp = a.rp AND q.metric = a.metric
    WHERE a.reprt_code = '11011' AND a.family = 'flow' AND a.v IS NOT NULL
      AND q.n_q = (SELECT count(*) FROM _qcode)
),
q4meta AS (
    -- 구성 보고서 수(사업보고서 + 같은 회계연도 분기, 최대 4)와 그 공개일의 max — 파생 컬럼의
    -- 공개시점(DESIGN §3). 구성 행은 회계기간 축(#236), 공개일은 stage 보정 공개일 `avail_dt`
    -- (J-41·C-11)다 — 구성 행 각자의 `available_date` 와 같은 축이어야 파생 값이 구성 행보다
    -- 먼저 공개되지 않는다(Q-4 병합, e1.27.0).
    SELECT a.corp_code, a.bsns_year, a.fs_div, a.rp,
           1 + count(DISTINCT q.m_report_code)                   AS n_rows,
           greatest(a.avail_dt, coalesce(max(q.m_avail_dt), a.avail_dt)) AS available_date
    FROM kept a
    LEFT JOIN q4member q
      ON q.corp_code = a.corp_code AND q.bsns_year = a.bsns_year AND q.fs_div = a.fs_div AND q.rp = a.rp
    WHERE a.reprt_code = '11011'
    GROUP BY a.corp_code, a.bsns_year, a.fs_div, a.rp, a.avail_dt
),
cfprev AS (
    -- 현금흐름 분기값의 직전 보고서 — 같은 회계연도 바로 앞 분기(기간 말일 = 자기 말일에서
    -- `quarter_months` 당긴 달의 말일)이고 보고서 종류가 대응표(`rules_s12.CF_PRIOR_REPORT`)대로다.
    -- 공개일은 두 행 모두 `avail_dt`(Q-4 병합).
    SELECT s.corp_code, s.bsns_year, s.reprt_code, s.fs_div, s.rp, s.report_code, s.avail_dt,
           s.period_start,
           p.period_end                                          AS p_period_end,
           p.bsns_year                                           AS p_bsns_year,
           p.reprt_code                                          AS p_reprt_code,
           p.rp                                                  AS p_rp,
           p.avail_dt                                            AS p_avail_dt
    FROM kept s
    CROSS JOIN _const k
    LEFT JOIN kept p
      ON p.corp_code = s.corp_code AND p.fs_div = s.fs_div
     AND p.report_code = CASE s.report_code WHEN '11012' THEN '11013'
                                            WHEN '11014' THEN '11012'
                                            WHEN '11011' THEN '11014' END
     AND p.period_end = last_day(s.period_end - INTERVAL (k.quarter_months) MONTH)
),
cfq AS (
    SELECT c.corp_code, c.bsns_year, c.reprt_code, c.fs_div, c.rp, s.metric,
           CASE WHEN c.report_code = '11013' THEN s.v
                -- 사업보고서가 직전 분기 말 뒤에 시작하면(분할 신설 등 2~10개월 회계연도) 그 누계는 9개월 누계를 품지
                -- 않는다 - 둘의 차는 4분기가 아니므로 비운다(N-116, `v_fin_latest` 의 `cf_prev_ok` 와 같은 조건)
                WHEN c.report_code = '11011' AND c.period_start > c.p_period_end THEN NULL
                -- 새 15칸(`rules_s12.CF_Q_SIGN_GUARDED`)은 앞 누계와 부호가 다르면 차가 두 값의 합으로 부풀어 비운다(N-116 4차).
                -- 기존 4칸은 그대로 둔다 - `v_fin_latest` TTM 과 `factor_inputs` 가 이미 읽는다
                WHEN s.metric IN ('cf_depreciation_ytd', 'cf_amortisation_ytd', 'cf_interest_expense_ytd', 'interest_paid_ytd',
                                  'income_tax_paid_ytd', 'capex_intangible_ytd', 'ppe_disposal_ytd', 'lease_paid_ytd',
                                  'st_borrow_proceeds_ytd', 'st_borrow_repaid_ytd', 'lt_borrow_proceeds_ytd', 'lt_borrow_repaid_ytd',
                                  'bonds_proceeds_ytd', 'bonds_repaid_ytd', 'lt_current_repaid_ytd')
                     AND sign(s.v) * sign(p.v) < 0 THEN NULL
                -- 한 방향으로만 쌓이는 칸(`rules_s12.CF_Q_ONE_WAY`, 법인세 납부 제외)은 누계 크기가 앞보다 줄면 분기 값이 뜻을 잃는다
                -- (같은 줄에서 값만 작아진 것이 대부분 - 연말 재분류 · 순액 표시 전환 · 원본 오류를 원장만으로 가를 수 없다)
                WHEN s.metric IN ('cf_depreciation_ytd', 'cf_amortisation_ytd', 'cf_interest_expense_ytd', 'interest_paid_ytd',
                                  'capex_intangible_ytd', 'ppe_disposal_ytd', 'lease_paid_ytd',
                                  'st_borrow_proceeds_ytd', 'st_borrow_repaid_ytd', 'lt_borrow_proceeds_ytd', 'lt_borrow_repaid_ytd',
                                  'bonds_proceeds_ytd', 'bonds_repaid_ytd', 'lt_current_repaid_ytd')
                     AND abs(s.v) < abs(p.v) THEN NULL
                -- 새 15칸은 앞 · 이번 보고서가 고른 줄 이름의 뜻 낱말 집합(`val.nm_words`)이 다르면 비운다(N-116 5차) - 3분기 '단기차입금의증가'
                -- 다음 사업보고서 '차입금의증가' 처럼 다른 줄의 차는 4분기 값이 아니다. 부호 · 한 방향 가드 뒤에 둬 EG3 두 기록이 겹치지 않는다
                WHEN s.metric IN ('cf_depreciation_ytd', 'cf_amortisation_ytd', 'cf_interest_expense_ytd', 'interest_paid_ytd',
                                  'income_tax_paid_ytd', 'capex_intangible_ytd', 'ppe_disposal_ytd', 'lease_paid_ytd',
                                  'st_borrow_proceeds_ytd', 'st_borrow_repaid_ytd', 'lt_borrow_proceeds_ytd', 'lt_borrow_repaid_ytd',
                                  'bonds_proceeds_ytd', 'bonds_repaid_ytd', 'lt_current_repaid_ytd')
                     AND s.nm_words <> p.nm_words THEN NULL
                ELSE s.v - p.v END                               AS v
    FROM cfprev c
    JOIN val s
      ON s.corp_code = c.corp_code AND s.bsns_year = c.bsns_year
     AND s.reprt_code = c.reprt_code AND s.fs_div = c.fs_div AND s.rp = c.rp
    LEFT JOIN val p
      ON p.corp_code = c.corp_code AND p.bsns_year = c.p_bsns_year
     AND p.reprt_code = c.p_reprt_code AND p.fs_div = c.fs_div AND p.rp = c.p_rp
     AND p.metric = s.metric
    WHERE s.family = 'cf'
),
cfqmeta AS (
    SELECT corp_code, bsns_year, reprt_code, fs_div, rp,
           CASE WHEN report_code = '11013' THEN 1
                WHEN p_reprt_code IS NOT NULL THEN 2 ELSE 1 END  AS n_rows,
           CASE WHEN report_code = '11013' THEN avail_dt
                ELSE greatest(avail_dt, coalesce(p_avail_dt, avail_dt)) END AS available_date
    FROM cfprev
),
ytd3m AS (
    -- 반기·3분기 '3개월' 칸이 누계인 분기 행(e1.32.0 연구 DB S1-d, `flow_3m_is_ytd`) — 매출·영업이익·순이익 중
    -- 하나라도 3개월 값 = 누계 ≠ 0 이고 같은 회계연도 바로 앞 보고서가 있다(`cfprev` 대응표 — 그래야 누계가
    -- 3개월보다 길다. 반기만 내는 리츠는 앞 보고서가 없어 빠진다). 값은 고치지 않는다(누계 − 직전 누계로 보정하면
    -- 보고서 사이 기준이 섞인다) — 표식만 싣고 `v_fin_latest` 가 그 분기를 품은 TTM 을 비운다(바이오비쥬 2026 반기).
    SELECT DISTINCT c.corp_code, c.bsns_year, c.reprt_code, c.fs_div, c.rp
    FROM cfprev c
    JOIN val v
      ON v.corp_code = c.corp_code AND v.bsns_year = c.bsns_year
     AND v.reprt_code = c.reprt_code AND v.fs_div = c.fs_div AND v.rp = c.rp
    WHERE c.report_code IN ('11012', '11014') AND c.p_reprt_code IS NOT NULL
      AND v.metric IN ('revenue', 'op_profit', 'net_income')
      AND v.v = v.v_ytd AND v.v <> 0
),
wide_acct AS (
    -- **그룹 축이 정본**이다 — 대응표 24 계정 중 하나도 안 걸린 그룹(표준계정 행은 있지만 전부
    -- 다른 계정)도 행을 가져야 `basis` 라벨이 「왜 값이 없는가」 를 말할 수 있다(T-H). `val` 로만
    -- 몰면 그런 그룹이 `wide` 에서 빠져 최종 SELECT 가 라벨을 지어내야 한다.
    SELECT g.corp_code, g.bsns_year, g.reprt_code, g.fs_div, g.rp,
           max(a.v) FILTER (WHERE a.metric = 'revenue')              AS revenue,
           max(a.basis) FILTER (WHERE a.metric = 'revenue' AND a.v IS NOT NULL) AS revenue_basis,
           max(a.v) FILTER (WHERE a.metric = 'cost_of_sales')        AS cost_of_sales,
           max(a.v) FILTER (WHERE a.metric = 'gross_profit')         AS gross_profit,
           max(a.v) FILTER (WHERE a.metric = 'op_profit')            AS op_profit,
           max(a.v) FILTER (WHERE a.metric = 'pretax_income')        AS pretax_income,
           max(a.v) FILTER (WHERE a.metric = 'net_income')           AS net_income,
           max(a.v) FILTER (WHERE a.metric = 'net_income_owners')    AS net_income_owners,
           max(a.v) FILTER (WHERE a.metric = 'eps_basic')            AS eps_basic,
           max(a.v) FILTER (WHERE a.metric = 'depreciation')         AS depreciation,
           max(a.v) FILTER (WHERE a.metric = 'interest_expense')     AS interest_expense,
           max(a.v) FILTER (WHERE a.metric = 'total_asset')          AS total_asset,
           max(a.v) FILTER (WHERE a.metric = 'total_liab')           AS total_liab,
           max(a.v) FILTER (WHERE a.metric = 'total_equity')         AS total_equity,
           max(a.v) FILTER (WHERE a.metric = 'equity_owners')        AS equity_owners,
           max(a.v) FILTER (WHERE a.metric = 'cash')                 AS cash,
           max(a.v) FILTER (WHERE a.metric = 'inventories')          AS inventories,
           max(a.v) FILTER (WHERE a.metric = 'current_assets')       AS current_assets,
           max(a.v) FILTER (WHERE a.metric = 'current_liab')         AS current_liab,
           max(a.v) FILTER (WHERE a.metric = 'lease_liab')           AS lease_liab,
           max(a.v) FILTER (WHERE a.metric = 'borrowings')           AS borrowings,
           max(a.v) FILTER (WHERE a.metric = 'cf_operating_ytd')     AS cf_operating_ytd,
           max(a.v) FILTER (WHERE a.metric = 'cf_investing_ytd')     AS cf_investing_ytd,
           max(a.v) FILTER (WHERE a.metric = 'cf_financing_ytd')     AS cf_financing_ytd,
           max(a.v) FILTER (WHERE a.metric = 'capex_ytd')            AS capex_ytd,
           max(a.v) FILTER (WHERE a.metric = 'income_tax_expense')AS income_tax_expense,
           max(a.v) FILTER (WHERE a.metric = 'finance_costs')     AS finance_costs,
           max(a.v) FILTER (WHERE a.metric = 'sga')               AS sga,
           max(a.v) FILTER (WHERE a.metric = 'eps_diluted')       AS eps_diluted,
           max(a.v) FILTER (WHERE a.metric = 'ppe')               AS ppe,
           max(a.v) FILTER (WHERE a.metric = 'intangible_assets') AS intangible_assets,
           max(a.v) FILTER (WHERE a.metric = 'retained_earnings') AS retained_earnings,
           max(a.v) FILTER (WHERE a.metric = 'nci_equity')        AS nci_equity,
           max(a.v) FILTER (WHERE a.metric = 'borrowings_st')     AS borrowings_st,
           max(a.v) FILTER (WHERE a.metric = 'borrowings_lt')     AS borrowings_lt,
           max(a.v) FILTER (WHERE a.metric = 'borrowings_lt_current')AS borrowings_lt_current,
           max(a.v) FILTER (WHERE a.metric = 'bonds')             AS bonds,
           max(a.v) FILTER (WHERE a.metric = 'convertible_bonds') AS convertible_bonds,
           max(a.v) FILTER (WHERE a.metric = 'short_term_instruments')AS short_term_instruments,
           max(a.v) FILTER (WHERE a.metric = 'investments_associates')AS investments_associates,
           max(a.v) FILTER (WHERE a.metric = 'receivables')       AS receivables,
           max(a.v) FILTER (WHERE a.metric = 'receivables_trade') AS receivables_trade,
           max(a.v) FILTER (WHERE a.metric = 'payables')          AS payables,
           max(a.v) FILTER (WHERE a.metric = 'payables_trade')    AS payables_trade,
           max(a.v) FILTER (WHERE a.metric = 'cf_depreciation_ytd')AS cf_depreciation_ytd,
           max(a.v) FILTER (WHERE a.metric = 'cf_amortisation_ytd')AS cf_amortisation_ytd,
           max(a.v) FILTER (WHERE a.metric = 'cf_interest_expense_ytd')AS cf_interest_expense_ytd,
           max(a.v) FILTER (WHERE a.metric = 'interest_paid_ytd') AS interest_paid_ytd,
           max(a.v) FILTER (WHERE a.metric = 'income_tax_paid_ytd')AS income_tax_paid_ytd,
           max(a.v) FILTER (WHERE a.metric = 'capex_intangible_ytd')AS capex_intangible_ytd,
           max(a.v) FILTER (WHERE a.metric = 'ppe_disposal_ytd')  AS ppe_disposal_ytd,
           max(a.v) FILTER (WHERE a.metric = 'lease_paid_ytd')    AS lease_paid_ytd,
           max(a.v) FILTER (WHERE a.metric = 'st_borrow_proceeds_ytd')AS st_borrow_proceeds_ytd,
           max(a.v) FILTER (WHERE a.metric = 'st_borrow_repaid_ytd')AS st_borrow_repaid_ytd,
           max(a.v) FILTER (WHERE a.metric = 'lt_borrow_proceeds_ytd')AS lt_borrow_proceeds_ytd,
           max(a.v) FILTER (WHERE a.metric = 'lt_borrow_repaid_ytd')AS lt_borrow_repaid_ytd,
           max(a.v) FILTER (WHERE a.metric = 'bonds_proceeds_ytd')AS bonds_proceeds_ytd,
           max(a.v) FILTER (WHERE a.metric = 'bonds_repaid_ytd')  AS bonds_repaid_ytd,
           max(a.v) FILTER (WHERE a.metric = 'lt_current_repaid_ytd')AS lt_current_repaid_ytd,
           -- 차입금 구성 칸 중 줄은 있는데 값이 갈려 비운 칸이 있는가(N-116) - 그러면 합을 믿을 수 없다
           bool_or(a.metric IN ('borrowings_st', 'borrowings_lt', 'borrowings_lt_current', 'bonds', 'convertible_bonds') AND a.v IS NULL)
                                                                 AS borrowings_parts_ambiguous,
           -- 합산 뒤에는 값만으로 출처를 알 수 없다 — 집계 한 줄(standard)인지 자산별 줄의
           -- 합(ppe_parts)인지를 `revenue_basis` 와 같은 꼴로 싣는다(DQ-8).
           max(a.basis) FILTER (WHERE a.metric = 'capex_ytd' AND a.v IS NOT NULL) AS capex_basis
    FROM grp g
    LEFT JOIN val a
      ON a.corp_code = g.corp_code AND a.bsns_year = g.bsns_year
     AND a.reprt_code = g.reprt_code AND a.fs_div = g.fs_div AND a.rp = g.rp
    GROUP BY g.corp_code, g.bsns_year, g.reprt_code, g.fs_div, g.rp
),
owners_unproven AS (
    -- 비울 지배순이익(N-85) — 순이익 · 기본EPS 와 부호가 둘 다 반대인데 같은 보고서의 비지배 순이익으로도 설명되지
    -- 않는 값. 비지배 몫이 크면 부호는 정상으로 갈리므로 `순이익 = 지배 + 비지배` 가 맞으면 여기 들지 않는다. 비지배
    -- 줄이 없으면 확인할 길이 없어 든다. axis 'own' = 3개월(연간) 값, 'ytd' = 연초 누계 — 둘은 따로 틀린다.
    -- 허용 차이는 세 값의 공통 표시 단위(`_display_unit`, `rules_s12.DISPLAY_UNITS`) 하나다: 셋을 저마다 반올림한
    -- 오차는 1.5단위 이하이고 차이는 단위의 배수다.
    SELECT x.corp_code, x.bsns_year, x.reprt_code, x.fs_div, x.rp, x.axis
    FROM (SELECT corp_code, bsns_year, reprt_code, fs_div, rp, s.axis,
                 max(CASE s.axis WHEN 'own' THEN v ELSE v_ytd END)
                     FILTER (WHERE metric = 'net_income_owners')           AS owners,
                 max(CASE s.axis WHEN 'own' THEN v ELSE v_ytd END)
                     FILTER (WHERE metric = 'net_income')                  AS net_income,
                 max(CASE s.axis WHEN 'own' THEN v ELSE v_ytd END)
                     FILTER (WHERE metric = 'eps_basic')                   AS eps
          FROM val
          CROSS JOIN (VALUES ('own'), ('ytd')) s(axis)
          WHERE metric IN ('net_income_owners', 'net_income', 'eps_basic')
          GROUP BY corp_code, bsns_year, reprt_code, fs_div, rp, s.axis) x
    LEFT JOIN (SELECT corp_code, bsns_year, reprt_code, fs_div, rp, thstrm_amount, thstrm_add_amount
               FROM fin
               WHERE sj_div IN ('IS', 'CIS')
                 AND concept = 'ProfitLossAttributableToNoncontrollingInterests') n
      ON n.corp_code = x.corp_code AND n.bsns_year = x.bsns_year
     AND n.reprt_code = x.reprt_code AND n.fs_div = x.fs_div AND n.rp = x.rp
    CROSS JOIN LATERAL (SELECT CASE x.axis WHEN 'own' THEN n.thstrm_amount
                                           ELSE n.thstrm_add_amount END AS nci) c
    CROSS JOIN _display_unit d
    WHERE x.owners <> 0 AND sign(x.owners) = -sign(x.net_income) AND sign(x.owners) = -sign(x.eps)
    GROUP BY x.corp_code, x.bsns_year, x.reprt_code, x.fs_div, x.rp, x.axis
    HAVING NOT coalesce(bool_or(
        x.net_income % d.unit = 0 AND x.owners % d.unit = 0 AND c.nci % d.unit = 0
        AND abs(x.net_income - x.owners - c.nci) <= d.unit), FALSE)
),
capex_zero AS (
    -- **유형자산 취득 줄이 없는 그룹**(F-A3) — 값 있는 PPE 취득 줄이 하나도 없는 현금흐름표.
    -- 현금흐름표는 그 기간의 현금흐름을 **다 적는 표**다. 리스·무형자산·소프트웨어·금융자산
    -- 취득만 적혀 있고 유형자산 취득 줄이 아예 없으면 그 기간에 유형자산을 안 산 것이고,
    -- 충실한 읽기는 결측이 아니라 **0** 이다(FY2025 92사 + 집계 줄이 값 공란인 9사).
    -- 결측으로 두면 FCF 가 통째로 비어 회사가 팩터 모집단에서 사라진다.
    -- 「유형자산 취득 줄」 판정은 OR 두 갈래다: ① capex 토큰(집계 concept · 자산별 9종 ·
    -- 비표준 이름 · 합산 줄)에 걸린 줄 ② 정규화 이름에 '유형자산' 과 '취득' 이 함께 든 줄
    -- (목록에 없는 변형까지 넓게 막는 쪽으로 판단한다). 그중 **금액이 있는** 줄이 하나라도
    -- 있으면 0 규칙을 막는다 — 값이 모호해(pick 이 갈려) NULL 이 된 그룹을 「안 샀다」 와 섞으면
    -- 안 되기 때문이다. 합산 줄도 여기 들어 0 을 막는다(값이 있으면 tier e 가 이미 채운다).
    -- 금액이 빈 줄은 「샀다」 는 증거가 아니라서 막지 않는다.
    -- 현금흐름표 자체가 있는지(소계가 잡혔는지)는 `wide` 에서 본다.
    SELECT f.corp_code, f.bsns_year, f.reprt_code, f.fs_div, f.rp
    FROM fin f
    LEFT JOIN _acct a
      ON a.metric = 'capex_ytd'
     AND ((a.kind = 'concept' AND list_contains(a.tokens, f.concept))
       OR (a.kind <> 'concept' AND list_contains(a.tokens, f.account_nm_norm)))
    WHERE f.sj_div = 'CF'
    GROUP BY f.corp_code, f.bsns_year, f.reprt_code, f.fs_div, f.rp
    HAVING NOT bool_or(coalesce(
        f.thstrm_amount IS NOT NULL
        AND (a.metric IS NOT NULL
             OR (f.account_nm_norm LIKE '%유형자산%' AND f.account_nm_norm LIKE '%취득%')),
        FALSE))
),
wide AS (
    -- 0 규칙은 `val`·`best_tier` 를 건드리지 않고 **뒤에서** 덮는다 — tier 해석은 그대로 두고
    -- 「줄이 없다」 는 사실만 읽는다. 현금흐름표가 있다는 증거는 영업·투자 소계다.
    -- `capex_q`(분기 차분)는 `val` 에서 나오므로 여기 0 은 옮겨가지 않는다 — 누계 축의 사실만
    -- 고친다.
    -- **값이 없는 사유도 여기서 라벨이 된다**(T-H, 2026-09-28). 예전에는 둘 다 `unavailable`
    -- 한 낱말이라 「볼 표가 없었다」 와 「표는 있는데 대응표가 못 잡았다」 가 구별되지 않았고,
    -- 그래서 DQ-6·DQ-8 같은 대응 실패가 게이트 숫자에 안 보였다. 갈래는 0 규칙의 분모를 그대로
    -- 뒤집어 쓴다: 영업·투자 소계가 둘 다 없으면 현금흐름표를 읽은 적이 없고
    -- (`no_cf_statement`), 있으면 표는 있었는데 못 잡은 것이다(`unmapped`). 매출은 같은 자리를
    -- `req`(IS·CIS 행이 있는 그룹)가 맡는다 — 행이 없으면 `no_is_statement`, 있으면 `unmapped`.
    -- `owners_unproven` 의 지배순이익은 비운다. 이름 줄로 대신하지 않는다 — 포괄손익의 지배주주 몫과 이름이
    -- 같다(fin_map 규칙 4).
    SELECT w.* REPLACE (
             CASE WHEN u.corp_code IS NULL THEN w.net_income_owners END AS net_income_owners,
             CASE WHEN w.revenue_basis IS NOT NULL THEN w.revenue_basis
                  WHEN r.corp_code IS NOT NULL     THEN 'unmapped'
                  ELSE 'no_is_statement' END                    AS revenue_basis,
             CASE WHEN w.capex_ytd IS NULL AND z.corp_code IS NOT NULL
                       AND (w.cf_operating_ytd IS NOT NULL OR w.cf_investing_ytd IS NOT NULL)
                  THEN 0 ELSE w.capex_ytd END                   AS capex_ytd,
             CASE WHEN w.capex_basis IS NOT NULL THEN w.capex_basis
                  WHEN z.corp_code IS NOT NULL
                       AND (w.cf_operating_ytd IS NOT NULL OR w.cf_investing_ytd IS NOT NULL)
                       THEN 'none_in_cf'
                  WHEN w.cf_operating_ytd IS NULL AND w.cf_investing_ytd IS NULL
                       THEN 'no_cf_statement'
                  ELSE 'unmapped' END                           AS capex_basis)
    FROM wide_acct w
    LEFT JOIN capex_zero z
      ON z.corp_code = w.corp_code AND z.bsns_year = w.bsns_year
     AND z.reprt_code = w.reprt_code AND z.fs_div = w.fs_div AND z.rp = w.rp
    LEFT JOIN req r
      ON r.corp_code = w.corp_code AND r.bsns_year = w.bsns_year
     AND r.reprt_code = w.reprt_code AND r.fs_div = w.fs_div AND r.rp = w.rp
    LEFT JOIN owners_unproven u
      ON u.corp_code = w.corp_code AND u.bsns_year = w.bsns_year
     AND u.reprt_code = w.reprt_code AND u.fs_div = w.fs_div AND u.rp = w.rp AND u.axis = 'own'
),
borrow_line AS (
    -- 차입금 합계(N-116)의 재료 - 재무상태표 줄 하나마다 다섯 구성 칸 중 몇 칸의 토큰(계정 ID · 이름)에 걸리는가.
    -- `hit` 과 같은 금지 이름(`ban_nms`)을 건다. 줄 키는 (계정 ID, 원문 이름, 금액)이다 - `fin` 에 순번이 없다.
    -- `bundle_nm` = 빚을 묶어 적는 줄 - 금융부채 · 금융채무 묶음과 회생채무 · 정리채무 · 유동화채무 · 금융상품부채
    -- (법원 회생 · 자산유동화로 바뀐 차입금, 차입 낱말이 없어 `borrow_nm` 에 걸리지 않는다).
    -- `borrow_nm` = 이름으로 본 차입 · 사채 줄. 전환사채 · 신주인수권부사채의 차감 · 가산 조정 줄(전환권조정 · 상환할증금 ·
    -- 신주인수권조정)도 넣는다 - 구성 칸은 액면을 싣고 조정 줄은 빠져 합이 부채총계를 넘는다(e1.45.0 실측 61행).
    -- '장기부채' · '단기부채' · '장기채무' 낱말 줄('9.유동성장기부채' · '비유동성장기부채' · '단기부채')도 빚 줄이다 - 구성 칸이
    -- 받지 않았으면 조용히 빠지지 않고 `unmapped` 가 된다. 충당 · 계약 · 매입 · 미지급 · 리스 줄과 '기타장기채무' · '기타장기부채'
    -- (기타 지급채무) 줄은 빚이 아니다.
    -- `deposit_nm` = 은행 · 보험의 예수부채 · 보험계약부채 - 차입 이름 줄이 없어도 0 이라 하지 않는다.
    SELECT f.corp_code, f.bsns_year, f.reprt_code, f.fs_div, f.rp,
           (f.account_nm_norm LIKE '%차입%' OR f.account_nm_norm LIKE '%사채%'
            OR f.account_nm_norm LIKE '%전환권조정%' OR f.account_nm_norm LIKE '%상환할증금%'
            OR f.account_nm_norm LIKE '%신주인수권조정%'
            OR (regexp_matches(f.account_nm_norm, '장기부채|단기부채|장기채무')
                AND NOT regexp_matches(f.account_nm_norm, '충당|계약|매입|미지급|리스|기타(장기|단기)')))
                                                                 AS borrow_nm,
           regexp_matches(f.account_nm_norm, '예수부채|보험계약부채') AS deposit_nm,
           (((f.account_nm_norm LIKE '%금융부채%' OR f.account_nm_norm LIKE '%금융채무%')
             AND NOT regexp_matches(f.account_nm_norm,
                                    '기타|비금융|파생|당기손익|공정가치|단기매매|매입채무|미지급|비지배|리스|보증'))
            OR (regexp_matches(f.account_nm_norm, '회생채무|정리채무|유동화채무|금융상품부채')
                AND NOT regexp_matches(f.account_nm_norm, '파생|당기손익|공정가치|단기매매')))
                                                                 AS bundle_nm,
           ((f.account_nm_norm LIKE '%기타%금융부채%' OR f.account_nm_norm LIKE '%기타%금융채무%')
            AND NOT regexp_matches(f.account_nm_norm, '비금융|매입채무|미지급'))
                                                                 AS other_fin_nm,
           f.thstrm_amount                                       AS amt,
           count(DISTINCT a.metric) FILTER (WHERE a.need_re IS NULL OR coalesce(list_contains(x.res, a.need_re), FALSE))
                                                                 AS n_metric,
           -- 구성 칸 ID 가 붙었는데 빚 낱말(`need_re`)이 없어 빠진 줄 가운데 '유동성' · '금융부채' 가 든 줄('유동성대체' ·
           -- '유동성장기기타금융부채')은 빚일 수 있어 조용히 빠뜨리지 않는다(N-116 5차). 리스 · 충당 · 파생 · 우선주 · 보증금 줄은 빼고 본다
           coalesce(bool_or(a.need_re IS NOT NULL AND NOT coalesce(list_contains(x.res, a.need_re), FALSE)), FALSE)
               AND regexp_matches(f.account_nm_norm, '유동성|금융부채')
               AND NOT regexp_matches(f.account_nm_norm, '리스|충당|파생|우선주|보증')
                                                                 AS dropped_debt_nm
    FROM fin f
    LEFT JOIN nm_res x
      ON x.account_nm_norm = f.account_nm_norm
    LEFT JOIN _acct a
      ON a.metric IN ('borrowings_st', 'borrowings_lt', 'borrowings_lt_current', 'bonds', 'convertible_bonds')
     AND ((a.kind = 'concept' AND list_contains(a.tokens, f.concept))
       OR (a.kind = 'nm' AND list_contains(a.tokens, f.account_nm_norm)))
     AND list_contains(a.ban_nms, f.account_nm_norm) IS NOT TRUE
    WHERE f.sj_div = 'BS' AND f.thstrm_amount IS NOT NULL
    GROUP BY f.corp_code, f.bsns_year, f.reprt_code, f.fs_div, f.rp, f.concept, f.account_nm, f.account_nm_norm,
             f.thstrm_amount
),
borrow_bs AS (
    -- 「차입 · 사채 줄」은 OR 두 갈래다: ① 구성 칸 토큰에 걸린 줄 ② `borrow_nm`(목록에 없는 변형까지 넓게 본다 -
    -- capex 0 규칙과 같은 판단). 재무상태표 줄이 있어도 금액이 다 비었으면 그룹이 없어 `no_bs_statement` 다. 금액이 0 이 아닌 줄만 증거다. ②에만 걸린 줄(차입부채 ·
    -- 유동성사채 · 사채할인발행차금 등)이 있으면 합이 다섯 칸으로 닫히지 않는다. 두 칸 이상의 토큰에 걸린 줄의
    -- 금액은 `shared_amts` 로 모은다 - 두 칸이 그 줄을 함께 골랐으면 합이 그 줄을 두 번 센다. 한 칸 이상의 토큰에 걸린
    -- 줄의 금액은 `matched_amts` 다 - 어느 칸도 그 금액을 고르지 않았으면(같은 이름 줄이 유동 · 비유동 두 곳, 높은 tier 가
    -- 다른 줄을 고름) 그 줄이 합에서 조용히 빠진다.
    SELECT corp_code, bsns_year, reprt_code, fs_div, rp,
           coalesce(bool_or(amt <> 0 AND (n_metric > 0 OR borrow_nm)), FALSE)      AS has_borrow,
           coalesce(bool_or(amt <> 0 AND n_metric = 0 AND (borrow_nm OR dropped_debt_nm)), FALSE) AS has_unmapped,
           list(amt) FILTER (WHERE n_metric >= 2 AND amt <> 0)   AS shared_amts,
           list(amt) FILTER (WHERE n_metric >= 1 AND amt <> 0)   AS matched_amts,
           coalesce(bool_or(amt <> 0 AND bundle_nm), FALSE)      AS has_bundle,
           coalesce(bool_or(amt <> 0 AND other_fin_nm), FALSE)   AS has_other_fin,
           coalesce(bool_or(amt <> 0 AND deposit_nm), FALSE)     AS has_deposit
    FROM borrow_line
    GROUP BY corp_code, bsns_year, reprt_code, fs_div, rp
),
borrow_cf AS (
    -- 현금흐름표의 차입 · 사채 흐름(이자 줄 제외). 끝말로 유입(증가 · 차입 · 발행 · 조달 · 유입)과 유출(상환 · 감소 ·
    -- 유출)을 가르고, 순증감 줄은 부호로 가른다. 사채상환손실 같은 손익 줄은 끝말이 달라 빠진다.
    SELECT corp_code, bsns_year, reprt_code, fs_div, rp,
           coalesce(sum(abs(thstrm_amount)) FILTER (
               WHERE regexp_matches(account_nm_norm, '(증가|차입|발행|조달|유입)\)?$')
                  OR (regexp_matches(account_nm_norm, '증감\)?$') AND thstrm_amount > 0)), 0) AS flow_in,
           coalesce(sum(abs(thstrm_amount)) FILTER (
               WHERE regexp_matches(account_nm_norm, '(상환|감소|유출)\)?$')
                  OR (regexp_matches(account_nm_norm, '증감\)?$') AND thstrm_amount < 0)), 0) AS flow_out
    FROM fin
    WHERE sj_div = 'CF' AND thstrm_amount IS NOT NULL AND thstrm_amount <> 0
      AND (account_nm_norm LIKE '%차입%' OR account_nm_norm LIKE '%사채%') AND account_nm_norm NOT LIKE '%이자%'
    GROUP BY corp_code, bsns_year, reprt_code, fs_div, rp
),
borrow_pre AS (
    -- 구성 칸이 하나라도 있으면 있는 칸만 더한다(`parts`). 재무상태표에 차입 · 사채 줄이 아예 없으면 빚이 없는
    -- 것이라 0 이다(`none_in_bs` - 주인 결정 2026-12-22 ①, capex `none_in_cf` 선례). 목록 밖 차입 줄이 있거나 구성
    -- 칸이 모호해 비었거나 한 줄이 두 칸에 함께 들어갔거나 구성 칸이 음수이거나 합이 부채총계를 넘으면 합을 믿을 수
    -- 없어 NULL(`unmapped`), 재무상태표 줄이 없으면 NULL(`no_bs_statement`). 예수부채 · 보험계약부채 줄이 있으면 0 도 내지 않는다.
    -- 빚을 품을 수 있는 묶음 줄(금융부채 · 단기금융부채 · 상각후원가측정금융부채 등)이 있으면 0 도 합도 내지 않는다 -
    -- 큰 회사가 차입금을 이 줄에 묶어 적어 합이 0 이나 일부만 되었다(e1.45.0 재검). '기타금융부채' 류는 보증금 ·
    -- 미지급금이 대부분이라 혼자서는 비우지 않고, 차입 현금흐름이나 부채총계의 `borrow_interest_liab_ratio_min`(1%)
    -- 를 넘는 이자 지급이 함께 있을 때만 0 을 비운다. 칸의 토큰에 걸린 줄을 어느 칸도 고르지 않았으면(`matched_amts`)
    -- 합이 닫히지 않아 비운다.
    SELECT w.corp_code, w.bsns_year, w.reprt_code, w.fs_div, w.rp,
           coalesce(c.flow_in, 0)                                AS flow_in,
           coalesce(c.flow_out, 0)                               AS flow_out,
           CASE WHEN b.corp_code IS NULL THEN 'no_bs_statement'
                WHEN b.has_unmapped OR b.has_bundle OR coalesce(w.borrowings_parts_ambiguous, FALSE) THEN 'unmapped'
                WHEN NOT coalesce(list_has_all([w.borrowings_st, w.borrowings_lt, w.borrowings_lt_current, w.bonds,
                                                w.convertible_bonds], b.matched_amts), TRUE) THEN 'unmapped'
                WHEN coalesce(list_contains(b.shared_amts, w.borrowings_st), FALSE)::INTEGER
                     + coalesce(list_contains(b.shared_amts, w.borrowings_lt), FALSE)::INTEGER
                     + coalesce(list_contains(b.shared_amts, w.borrowings_lt_current), FALSE)::INTEGER
                     + coalesce(list_contains(b.shared_amts, w.bonds), FALSE)::INTEGER
                     + coalesce(list_contains(b.shared_amts, w.convertible_bonds), FALSE)::INTEGER >= 2
                     THEN 'unmapped'
                -- 음수 구성 칸(현재가치할인차금 ID 가 붙은 줄 등)이나 부채총계를 넘는 합(머리줄과 아랫줄을 함께 셈)은 믿지 않는다
                WHEN least(w.borrowings_st, w.borrowings_lt, w.borrowings_lt_current, w.bonds, w.convertible_bonds) < 0
                     OR coalesce(w.borrowings_st, 0) + coalesce(w.borrowings_lt, 0) + coalesce(w.borrowings_lt_current, 0)
                        + coalesce(w.bonds, 0) + coalesce(w.convertible_bonds, 0) > w.total_liab THEN 'unmapped'
                WHEN coalesce(w.borrowings_st, w.borrowings_lt, w.borrowings_lt_current, w.bonds,
                              w.convertible_bonds) IS NOT NULL THEN 'parts'
                WHEN b.has_borrow OR b.has_deposit THEN 'unmapped'
                WHEN b.has_other_fin
                     AND (c.corp_code IS NOT NULL
                          OR abs(coalesce(w.interest_paid_ytd, 0))
                             > k.borrow_interest_liab_ratio_min * abs(w.total_liab)) THEN 'unmapped'
                -- 빚 줄이 없는데 이자를 부채총계의 1% 넘게 냈고 리스부채로 설명되지 않으면(리스부채 대비 10% 초과) 0 이 아니다
                WHEN abs(coalesce(w.interest_paid_ytd, 0)) > k.borrow_interest_liab_ratio_min * abs(w.total_liab)
                     AND abs(coalesce(w.interest_paid_ytd, 0))
                         > k.borrow_lease_interest_ratio_max * abs(coalesce(w.lease_liab, 0)) THEN 'unmapped'
                ELSE 'none_in_bs' END                            AS basis,
           CASE WHEN coalesce(w.borrowings_st, w.borrowings_lt, w.borrowings_lt_current, w.bonds,
                              w.convertible_bonds) IS NOT NULL
                THEN coalesce(w.borrowings_st, 0) + coalesce(w.borrowings_lt, 0)
                     + coalesce(w.borrowings_lt_current, 0) + coalesce(w.bonds, 0)
                     + coalesce(w.convertible_bonds, 0) END        AS parts_sum
    FROM wide_acct w
    LEFT JOIN borrow_bs b
      ON b.corp_code = w.corp_code AND b.bsns_year = w.bsns_year
     AND b.reprt_code = w.reprt_code AND b.fs_div = w.fs_div AND b.rp = w.rp
    LEFT JOIN borrow_cf c
      ON c.corp_code = w.corp_code AND c.bsns_year = w.bsns_year
     AND c.reprt_code = w.reprt_code AND c.fs_div = w.fs_div AND c.rp = w.rp
    CROSS JOIN _const k
),
borrow_open AS (
    -- 사업보고서 기말의 믿을 만한 차입금 잔액 - `parts` 합, 또는 차입 현금흐름도 없는 `none_in_bs` 의 0. 같은 기말에
    -- 값이 갈리면 모른다(NULL). `avail_dt` = 그 판의 공개일 - 쓰는 행의 공개일보다 늦으면 그때 몰랐던 잔액이라 쓰지 않는다.
    SELECT k.corp_code, k.fs_div, k.period_end,
           CASE WHEN count(DISTINCT coalesce(v.bal, -1)) = 1 THEN max(v.bal) END AS bal,
           max(k.avail_dt)                                       AS avail_dt
    FROM kept k
    JOIN (SELECT p.*, CASE WHEN p.basis = 'parts' THEN p.parts_sum
                           WHEN p.basis = 'none_in_bs' AND p.flow_in = 0 AND p.flow_out = 0 THEN 0 END AS bal
          FROM borrow_pre p) v
      ON v.corp_code = k.corp_code AND v.bsns_year = k.bsns_year
     AND v.reprt_code = k.reprt_code AND v.fs_div = k.fs_div AND v.rp = k.rp
    WHERE k.report_code = '11011'
    GROUP BY k.corp_code, k.fs_div, k.period_end
),
borrow_sum AS (
    -- 빚 줄이 없는데 차입 현금흐름이 있으면(`none_in_bs` 후보) 기초 잔액(회계연도 시작 전날이 기말인 사업보고서의
    -- 잔액, 이 행보다 늦게 공개된 판이면 쓰지 않는다)에 유입을 더하고 유출을 뺀 값이 0 근처(양쪽으로 기초 + 유입의
    -- `borrow_zero_residual_ratio_max` = 10% 안)일 때만 0 을 둔다. 기초를 모르거나 남는 빚이 있으면 `unmapped` 다 -
    -- 빌린 돈이 기말에 남았는데 재무상태표에 차입 이름 줄이 없는 것이다. 갚은 돈이 기초 + 유입보다 10% 넘게 많거나
    -- 기초 + 유입이 0 인데 갚은 돈이 있으면 기초 잔액이 맞지 않는 것이라 역시 `unmapped` 다.
    SELECT p.corp_code, p.bsns_year, p.reprt_code, p.fs_div, p.rp,
           CASE WHEN p.basis <> 'none_in_bs' OR (p.flow_in = 0 AND p.flow_out = 0) THEN p.basis
                WHEN o.bal IS NOT NULL AND o.bal + p.flow_in > 0
                     AND abs(o.bal + p.flow_in - p.flow_out) <= k.borrow_zero_residual_ratio_max * (o.bal + p.flow_in)
                     THEN 'none_in_bs'
                ELSE 'unmapped' END                              AS basis
    FROM borrow_pre p
    LEFT JOIN kept kp
      ON kp.corp_code = p.corp_code AND kp.bsns_year = p.bsns_year
     AND kp.reprt_code = p.reprt_code AND kp.fs_div = p.fs_div AND kp.rp = p.rp
    LEFT JOIN borrow_open o
      ON o.corp_code = p.corp_code AND o.fs_div = p.fs_div
     AND o.period_end = CAST(kp.period_start - INTERVAL 1 DAY AS DATE)
     AND o.avail_dt <= kp.avail_dt
    CROSS JOIN _const k
),
basis_prev AS (
    -- 직전 회계연도(`bsns_year` − 1) 의 같은 `report_code`·`fs_div` 행이 어떤 매출 기준으로
    -- 매출을 냈는가. **팩트를 하나 더 싣는 것**이지 성장률을 판정하는 것이 아니다 — 두 값이
    -- 다른 구간의 성장률을 버릴지는 팩터층이 정한다(WORKFLOW §0-2).
    -- 조회 원천은 산출에 남는 행뿐이다(격리 제외 · `duplicate_vintage` 로 접힐 grain 제외)
    -- — 소비자가 보는 표와 좌·우변이 같아야 EG3 가 이 컬럼을 되풀이해 검산할 수 있다.
    -- 같은 해 같은 보고서가 둘 이상이고 기준이 갈리면 이어 붙일 근거가 없으므로 NULL(모호):
    -- `val` 의 pick 과 같은 규약이다.
    SELECT j.corp_code, TRY_CAST(j.bsns_year AS INTEGER)          AS fy,
           j.report_code, j.fs_div,
           CASE WHEN count(DISTINCT w.revenue_basis) = 1
                THEN min(w.revenue_basis)
           END                                                    AS revenue_basis
    FROM judged j
    JOIN dup d
      ON d.corp_code = j.corp_code AND d.period_end = j.period_end
     AND d.report_code = j.report_code AND d.fs_div = j.fs_div
    LEFT JOIN wide w
      ON w.corp_code = j.corp_code AND w.bsns_year = j.bsns_year
     AND w.reprt_code = j.reprt_code AND w.fs_div = j.fs_div AND w.rp = j.rp
    WHERE j.pre_reject IS NULL AND (d.n_grain = 1 OR d.keep_year = j.bsns_year)
    GROUP BY j.corp_code, TRY_CAST(j.bsns_year AS INTEGER), j.report_code, j.fs_div
),
q4gate AS (
    -- 성립한 4분기(구성 넷)마다 손익 4분기 묶음의 라벨 하나(e1.32.0 연구 DB S1-d, `q4_derived_basis`).
    --   revenue_basis_mismatch — 연간과 3분기의 매출 기준(`revenue_basis`)이 다르다: 두 매출의 차는 4분기 매출이
    --     아니다 → 매출 4분기만 NULL(다른 계정은 매출 기준과 무관하다. 메리츠금융지주형 연간 banking_gross ·
    --     3분기 standard).
    --   negative_revenue — 기준이 같은데 매출 4분기 < 0(연간 매출 < 9개월 누계): 3분기 뒤 재분류·분할·단위 오류의
    --     신호다(WISE 분기 매출 약 4,100칸 중 음수 0) → 손익 4분기 전부 NULL. 영업이익·순이익의 음수 4분기는 흔한
    --     실제 손실이라 부호만으로는 못 가르고, 같은 신호가 그 계정도 흔들므로 함께 비운다.
    --   ytd_9m — 그 밖(누계가 없어 값이 빈 계정 포함 — 대체식은 없다).
    -- 구성이 모자란 행(`q4_derived_n_rows` < 4)은 라벨이 없다 — 그 사유는 구성 수가 말한다.
    SELECT m.corp_code, m.bsns_year, m.fs_div, m.rp,
           CASE WHEN wa.revenue_basis IS DISTINCT FROM w3.revenue_basis THEN 'revenue_basis_mismatch'
                WHEN r.v < 0                                          THEN 'negative_revenue'
                ELSE 'ytd_9m' END                                AS basis,
           -- 연간 값을 비웠거나 뺄 누계를 믿을 수 없으면 지배순이익 4분기도 비운다(N-85)
           wa.net_income_owners IS NOT NULL AND u.corp_code IS NULL AS owners_ok
    FROM q4meta m
    JOIN q4member t
      ON t.corp_code = m.corp_code AND t.bsns_year = m.bsns_year AND t.fs_div = m.fs_div
     AND t.rp = m.rp AND t.m_report_code = '11014'
    JOIN wide wa
      ON wa.corp_code = m.corp_code AND wa.bsns_year = m.bsns_year
     AND wa.reprt_code = '11011' AND wa.fs_div = m.fs_div AND wa.rp = m.rp
    JOIN wide w3
      ON w3.corp_code = t.corp_code AND w3.bsns_year = t.m_bsns_year
     AND w3.reprt_code = t.m_reprt_code AND w3.fs_div = t.fs_div AND w3.rp = t.m_rp
    LEFT JOIN q4 r
      ON r.corp_code = m.corp_code AND r.bsns_year = m.bsns_year AND r.fs_div = m.fs_div
     AND r.rp = m.rp AND r.metric = 'revenue'
    LEFT JOIN owners_unproven u
      ON u.corp_code = t.corp_code AND u.bsns_year = t.m_bsns_year
     AND u.reprt_code = t.m_reprt_code AND u.fs_div = t.fs_div AND u.rp = t.m_rp AND u.axis = 'ytd'
    WHERE m.n_rows = 1 + (SELECT count(*) FROM _qcode)
),
q4ok AS (
    -- 라벨대로 비운 뒤 남는 4분기 값 — 기준 불일치는 매출만, 음수 매출은 손익 전부를 뺀다.
    SELECT q.*
    FROM q4 q
    JOIN q4gate g ON g.corp_code = q.corp_code AND g.bsns_year = q.bsns_year AND g.fs_div = q.fs_div
                 AND g.rp = q.rp
    WHERE (g.basis = 'ytd_9m' OR (g.basis = 'revenue_basis_mismatch' AND q.metric <> 'revenue'))
      AND (q.metric <> 'net_income_owners' OR g.owners_ok)
),
q4wide AS (
    SELECT corp_code, bsns_year, fs_div, rp,
           max(v) FILTER (WHERE metric = 'revenue')              AS revenue_q4_derived,
           max(v) FILTER (WHERE metric = 'cost_of_sales')        AS cost_of_sales_q4_derived,
           max(v) FILTER (WHERE metric = 'gross_profit')         AS gross_profit_q4_derived,
           max(v) FILTER (WHERE metric = 'op_profit')            AS op_profit_q4_derived,
           max(v) FILTER (WHERE metric = 'pretax_income')        AS pretax_income_q4_derived,
           max(v) FILTER (WHERE metric = 'net_income')           AS net_income_q4_derived,
           max(v) FILTER (WHERE metric = 'net_income_owners')    AS net_income_owners_q4_derived,
           max(v) FILTER (WHERE metric = 'eps_basic')            AS eps_basic_q4_derived,
           max(v) FILTER (WHERE metric = 'depreciation')         AS depreciation_q4_derived,
           max(v) FILTER (WHERE metric = 'interest_expense')     AS interest_expense_q4_derived,
           max(v) FILTER (WHERE metric = 'income_tax_expense')AS income_tax_expense_q4_derived,
           max(v) FILTER (WHERE metric = 'finance_costs')     AS finance_costs_q4_derived,
           max(v) FILTER (WHERE metric = 'sga')               AS sga_q4_derived,
           max(v) FILTER (WHERE metric = 'eps_diluted')       AS eps_diluted_q4_derived
    FROM q4ok
    GROUP BY corp_code, bsns_year, fs_div, rp
),
cfqwide AS (
    SELECT corp_code, bsns_year, reprt_code, fs_div, rp,
           max(v) FILTER (WHERE metric = 'cf_operating_ytd')     AS cf_operating_q,
           max(v) FILTER (WHERE metric = 'cf_investing_ytd')     AS cf_investing_q,
           max(v) FILTER (WHERE metric = 'cf_financing_ytd')     AS cf_financing_q,
           max(v) FILTER (WHERE metric = 'capex_ytd')            AS capex_q,
           max(v) FILTER (WHERE metric = 'cf_depreciation_ytd')AS cf_depreciation_q,
           max(v) FILTER (WHERE metric = 'cf_amortisation_ytd')AS cf_amortisation_q,
           max(v) FILTER (WHERE metric = 'cf_interest_expense_ytd')AS cf_interest_expense_q,
           max(v) FILTER (WHERE metric = 'interest_paid_ytd') AS interest_paid_q,
           max(v) FILTER (WHERE metric = 'income_tax_paid_ytd')AS income_tax_paid_q,
           max(v) FILTER (WHERE metric = 'capex_intangible_ytd')AS capex_intangible_q,
           max(v) FILTER (WHERE metric = 'ppe_disposal_ytd')  AS ppe_disposal_q,
           max(v) FILTER (WHERE metric = 'lease_paid_ytd')    AS lease_paid_q,
           max(v) FILTER (WHERE metric = 'st_borrow_proceeds_ytd')AS st_borrow_proceeds_q,
           max(v) FILTER (WHERE metric = 'st_borrow_repaid_ytd')AS st_borrow_repaid_q,
           max(v) FILTER (WHERE metric = 'lt_borrow_proceeds_ytd')AS lt_borrow_proceeds_q,
           max(v) FILTER (WHERE metric = 'lt_borrow_repaid_ytd')AS lt_borrow_repaid_q,
           max(v) FILTER (WHERE metric = 'bonds_proceeds_ytd')AS bonds_proceeds_q,
           max(v) FILTER (WHERE metric = 'bonds_repaid_ytd')  AS bonds_repaid_q,
           max(v) FILTER (WHERE metric = 'lt_current_repaid_ytd')AS lt_current_repaid_q
    FROM cfq
    GROUP BY corp_code, bsns_year, reprt_code, fs_div, rp
)
SELECT
    j.corp_code,
    j.period_end,
    j.report_code,
    j.fs_div,
    'api_restated'                                              AS vintage_kind,
    j.bsns_year,
    j.rcept_no,
    j.rcept_dt,
    j.period_start,
    j.period_end_basis,
    j.currency,
    w.revenue_basis,
    bp.revenue_basis                                            AS revenue_basis_prev,
    w.capex_basis,
    bs.basis                                                    AS borrowings_parts_basis,
    TRUE                                                        AS restated_unknown,
    w.revenue, w.cost_of_sales, w.gross_profit, w.op_profit, w.pretax_income,
    w.net_income, w.net_income_owners, w.eps_basic, w.depreciation, w.interest_expense,
    w.total_asset, w.total_liab, w.total_equity, w.equity_owners, w.cash, w.inventories,
    w.current_assets, w.current_liab, w.lease_liab, w.borrowings,
    w.cf_operating_ytd, w.cf_investing_ytd, w.cf_financing_ytd, w.capex_ytd,
    w.income_tax_expense, w.finance_costs, w.sga, w.eps_diluted,
    w.ppe, w.intangible_assets, w.retained_earnings, w.nci_equity, w.borrowings_st, w.borrowings_lt,
    w.borrowings_lt_current, w.bonds, w.convertible_bonds, w.short_term_instruments,
    w.investments_associates, w.receivables, w.receivables_trade, w.payables, w.payables_trade,
    w.cf_depreciation_ytd, w.cf_amortisation_ytd, w.cf_interest_expense_ytd, w.interest_paid_ytd,
    w.income_tax_paid_ytd, w.capex_intangible_ytd, w.ppe_disposal_ytd, w.lease_paid_ytd,
    w.st_borrow_proceeds_ytd, w.st_borrow_repaid_ytd, w.lt_borrow_proceeds_ytd,
    w.lt_borrow_repaid_ytd, w.bonds_proceeds_ytd, w.bonds_repaid_ytd, w.lt_current_repaid_ytd,
    CASE bs.basis WHEN 'parts' THEN coalesce(w.borrowings_st, 0) + coalesce(w.borrowings_lt, 0)
                                    + coalesce(w.borrowings_lt_current, 0) + coalesce(w.bonds, 0)
                                    + coalesce(w.convertible_bonds, 0)
                  WHEN 'none_in_bs' THEN 0 END                  AS borrowings_parts_sum,
    q.revenue_q4_derived, q.cost_of_sales_q4_derived, q.gross_profit_q4_derived,
    q.op_profit_q4_derived, q.pretax_income_q4_derived, q.net_income_q4_derived,
    q.net_income_owners_q4_derived, q.eps_basic_q4_derived, q.depreciation_q4_derived,
    q.interest_expense_q4_derived,
    q.income_tax_expense_q4_derived, q.finance_costs_q4_derived, q.sga_q4_derived,
    q.eps_diluted_q4_derived,
    CASE WHEN j.reprt_code = '11011' THEN qm.n_rows END          AS q4_derived_n_rows,
    CASE WHEN j.reprt_code = '11011' THEN qm.available_date END  AS q4_derived_available_date,
    qg.basis                                                    AS q4_derived_basis,
    y.corp_code IS NOT NULL                                     AS flow_3m_is_ytd,
    cq.cf_operating_q, cq.cf_investing_q, cq.cf_financing_q, cq.capex_q,
    cq.cf_depreciation_q, cq.cf_amortisation_q, cq.cf_interest_expense_q, cq.interest_paid_q,
    cq.income_tax_paid_q, cq.capex_intangible_q, cq.ppe_disposal_q, cq.lease_paid_q,
    cq.st_borrow_proceeds_q, cq.st_borrow_repaid_q, cq.lt_borrow_proceeds_q, cq.lt_borrow_repaid_q,
    cq.bonds_proceeds_q, cq.bonds_repaid_q, cq.lt_current_repaid_q,
    cm.n_rows                                                   AS cf_q_n_rows,
    cm.available_date                                           AS cf_q_available_date,
    j.avail_dt                                                  AS available_date,
    'derived'                                                   AS available_basis,
    coalesce(j.pre_reject,
             CASE WHEN d.n_grain > 1 AND d.keep_year IS DISTINCT FROM j.bsns_year
                  THEN 'duplicate_vintage' END)                 AS reject_reason
FROM judged j
LEFT JOIN wide w
  ON w.corp_code = j.corp_code AND w.bsns_year = j.bsns_year
 AND w.reprt_code = j.reprt_code AND w.fs_div = j.fs_div AND w.rp = j.rp
LEFT JOIN q4wide q
  ON j.reprt_code = '11011' AND q.corp_code = j.corp_code AND q.bsns_year = j.bsns_year
 AND q.fs_div = j.fs_div AND q.rp = j.rp
LEFT JOIN q4meta qm
  ON qm.corp_code = j.corp_code AND qm.bsns_year = j.bsns_year AND qm.fs_div = j.fs_div
 AND qm.rp = j.rp
LEFT JOIN q4gate qg
  ON j.reprt_code = '11011' AND qg.corp_code = j.corp_code AND qg.bsns_year = j.bsns_year
 AND qg.fs_div = j.fs_div AND qg.rp = j.rp
LEFT JOIN ytd3m y
  ON y.corp_code = j.corp_code AND y.bsns_year = j.bsns_year
 AND y.reprt_code = j.reprt_code AND y.fs_div = j.fs_div AND y.rp = j.rp
LEFT JOIN cfqwide cq
  ON cq.corp_code = j.corp_code AND cq.bsns_year = j.bsns_year
 AND cq.reprt_code = j.reprt_code AND cq.fs_div = j.fs_div AND cq.rp = j.rp
LEFT JOIN cfqmeta cm
  ON cm.corp_code = j.corp_code AND cm.bsns_year = j.bsns_year
 AND cm.reprt_code = j.reprt_code AND cm.fs_div = j.fs_div AND cm.rp = j.rp
LEFT JOIN borrow_sum bs
  ON bs.corp_code = j.corp_code AND bs.bsns_year = j.bsns_year
 AND bs.reprt_code = j.reprt_code AND bs.fs_div = j.fs_div AND bs.rp = j.rp
LEFT JOIN basis_prev bp
  ON bp.corp_code = j.corp_code
 AND bp.fy = TRY_CAST(j.bsns_year AS INTEGER) - 1
 AND bp.report_code = j.report_code AND bp.fs_div = j.fs_div
LEFT JOIN dup d
  ON d.corp_code = j.corp_code AND d.period_end = j.period_end
 AND d.report_code = j.report_code AND d.fs_div = j.fs_div
