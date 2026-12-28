-- adj_factor (S06, 2차 = apply_date · S06-2 v3 = KRX 기준가 원천) — 조정계수.
-- grain (ticker, effective_date, event_id). DESIGN v1.2 §4-2 · GATES §3-⑩ · EG3-P04 · EG8.
--
-- 원천: equity corp_event(MVP 4종 split · reverse_split · bonus · capred 만 계수를 낸다) · trading_calendar
--   (세션 축) · price_daily(close · price_kind — 계수를 **어느 세션에 적용할지** 가격으로 가린다 ·
--   base_price_krw · shares_out — S06-2 KRX 기준가 원천) · stg_event_cr(감자 결정공시 본문 cr_mth·cr_rs —
--   유·무상 축) · security(sec_type — ETF 는 기준가 원천 밖 · corp_code — 신규 행) · security_span(구간
--   첫날 - 재상장 첫 행은 직전 행이 옛 구간이라 기준가 후보 밖 · 마지막 날 · end_reason - ⑥ 폐지 판정) ·
--   price_daily.par_value_krw(⑦ 액면가 비) · corp_ticker(is_common - ⑦ 보통주 축, 주당 배당 뷰와 같다 · corp_code - ⑨) ·
--   선언표 `_declared_share_ratio`(⑥ 한 건 선언, rules_s06.install_declared_share_ratios) ·
--   stg_disclosure(report_nm · available_date - ⑧ 주식배당 · 무상 · 유상 결정 공시 제목, 공개일은 stage 가 고친 날 ·
--   corp_code - ⑨ 우선주가 같은 회사 공시를 읽는다).
--
-- 계수 정의 (결정 6 · 원칙 ②): 이벤트 **후** 기준으로 이전 가격·거래량을 맞추는 곱셈 계수.
--   share_factor = corp_event.ratio (= 이벤트 후 주식수 / 전 주식수)  · price_factor = 1 / ratio
--   split 50:1 → (1/50, 50) · bonus 1주당 r → (1/(1+r), 1+r) · reverse_split·무상 capred → 역방향(ratio < 1).
--   시총 불변 이벤트는 price_factor × share_factor = 1 (EG3-P04, 허용오차 = DOUBLE 역수 곱 정밀도,
--   rules_s06.FACTOR_PRODUCT_TOL). 가격·거래량 둘 다 **곱셈**.
--
-- apply_date (계수를 가격에 적용하는 세션, 서버 1차 실측 뒤 신설 — GATES §9 S06 2차):
--   명목 효력일(effective_date, 감자는 기준일)에 기준가가 바뀌지 않는 사건이 많다 — 감자는 매매거래정지 뒤
--   재개일에 조정되고(명목일 원수익률 0.0 = 정지, 최적일 중앙값 +13 세션), 감자병합은 개별 비율로는 어느
--   날도 맞지 않는다(복합 사건). 그래서 명목 세션(캘린더에서 effective_date 이상 첫 세션)의 **잔여 수익률**
--   dev = |close_t / 직전 **행** 종가 / price_factor − 1| 로 적용 세션을 가린다. 분모가 직전 거래 종가가
--   아니라 직전 행(참고가 행 포함)인 이유(3차, 서버 2차 실측): KRX 는 정지 중 참고가(reference) 행의 close 에
--   새 기준가를 먼저 싣는다 — 시계열의 점프는 거래 재개일이 아니라 그 전 무거래 행에서 일어나고, 뷰가
--   조정하는 대상이 price_daily 의 행 시계열이므로 매칭·EG8 전부 행 대 행이어야 한다(거래 유무 무관).
--   후보 세션도 거래 행만이 아니라 창 안 모든 가격 행이다. 허용치는 조정 후 잔여 기준
--   tol = max(tol_rel × m, tol_abs), m = |min(pf, 1/pf) − 1| (기대 점프 크기 — 50:1 분할 0.98 · 10:1 감자
--   0.9 · 5% 무상증자 0.048). 원수익률 기준 |r − pf| ≤ max(0.15|pf−1|, 0.05)(서버 실측에 쓴 식)과 감자에선
--   같고 분할에선 더 엄격하다 — 원수익률 기준은 50:1 분할에 r ∈ [0, 0.167] 을 허용해 조정 후 +735% 까지
--   통과시킨다(EG8-P02 가 잡을 구멍을 판정에서 미리 막는다).
--   ※ E-1(e1.28.0, v3 컷오버 트랙 QL-E 리뷰 MAJOR-2): 위 원수익률 잔여는 **세션을 고르는 근거로 쓰지
--     않는다**. 원수익률은 그날 시장 등락을 품어 기준가가 안 바뀐 날(조정 없음)에도 기대 점프와 맞을 수
--     있다 — 069080·091700(자기주식 소각, 주식수만 감소)·240600(권리락 07-29 를 두고 09-15 급락)·
--     291230(감자 기준일 급등)이 그렇게 ok 로 접혀 수정수익률을 틀었다(서버·로컬 사건 목록 같음).
--     KRX 기준가 사슬 Π 전일종가 ÷ 기준가 는 키움 수정주가와 932,265행 중 0행만 달라(I-1 실측과 같다)
--     '조정이 실제로 일어난 세션' 의 정본 증거다. 그래서 (a)(b)(c) 의 후보 세션은 아래 S06-2 기준가 후보
--     bp(기준가 ÷ 직전 행 종가 r 이 1 ± base_tol 밖, ETF·구간 첫날 제외)뿐이고 잔여는 dev = |r / pf − 1|
--     (같은 tol)이다. 기준가 NULL(저녁 잠정 행 — KRX 기본정보 없음)도 후보가 아니다: KRX 행 기준가 채움은
--     2010-01-04 ~ 2026-10-02 전 행 100%(로컬 10-03 판 실측)라 '옛 원천에 기준가가 없는 구간' 이 없고,
--     결측 행은 저녁 잠정 T 행뿐이라 결측으로 본다(P1 — 다음 아침 KRX 행이 다시 판정한다).
--   (a) nominal        : 명목 세션이 bp 이고 dev ≤ tol. 소액 이벤트(m ≤ tol_abs, 예 2~5% 무상증자·자기주식
--                        소각 감자)도 같은 조건 — 옛 규칙은 가격으로 날짜를 못 가린다며 명목 세션에 무조건
--                        ok 였다. 소액은 창 탐색((b)(c))을 안 한다(tol_abs 가 방향이 반대인 다른 권리락까지
--                        품는다) — 명목 세션 ± base_match_window_sessions 의 기준가는 S06-2 (a) 가 본다.
--   (b) price_matched  : 창 [n0 − lookback, n0 + window] 의 bp 세션(참고가 행 포함) 중 dev 최소가 tol 안.
--   (c) price_matched_combined : (a)(b) 실패 후보(소액 제외) 중 같은 티커·명목 세션 거리 ≤ window 로 이어진
--                        성분(연결 성분, 재귀 CTE)의 계수 곱으로 성분 창 [min n0 − lookback, max n0 + window]
--                        의 bp 세션에서 찾아 성분 전부에 같은 apply_date — 감자 + 액면병합 같은 복합 사건은
--                        개별 비율로는 어느 날도 맞지 않고 따로 적용하면 이중 계산이다.
--   (a)(b)(c) 로 고른 세션은 늘 기준가 후보라 S06-2 (a) 가 같은 세션(거리 0)에서 기준가 비로 계수를 교체한다
--   — ok 행의 apply_basis 는 결국 krx_base_price 뿐이다(1:1 짝에서 진 단위는 conflict 로 내려간다).
--   (d) (a)(b)(c) 가 못 찾으면 옛 원수익률 판정(소액은 명목 세션, 아니면 명목 세션 잔여 ≤ tol, 아니면 창 안
--       잔여 최소 세션 — 성분 (c) 는 사유 판정에 안 쓴다)이 고르던 세션 s 로 사유를 가른다:
--       · s 가 bp(비율은 안 맞았다) → 옛 경로 그대로 s 에 계수 후보로 두고 S06-2 (a)·conflict 가 판정한다
--         (대개 krx_base_inconsistent — 기준가가 계수를 반증, ⑤·v_unfolded_event 축 불변)
--       · s 가 bp 가 아님 → factor_ok=false · factor_source='no_base_price_evidence' · 계수 1 (기준가가 그
--         세션에 조정이 없었다고 말한다 — 옛 판정이 ok 로 접던 것)
--       · s 없음 → factor_source='no_price_match' · 계수 1
--       미매칭 둘은 apply_basis 'unmatched' · apply_date 명목 세션(기록용)이고 S06-2 (a) 단위로 남아 명목
--       세션 ± base_match_window_sessions 의 기준가로 다시 살아날 수 있다. 틀린 날에 적용하는 것보다 안 하는
--       게 낫다.
--   같은 티커의 개별 매칭(nominal·price_matched) ok 이벤트 2건이 같은 apply_date 에 닿으면 같은 사건을 두 원천
--   ·두 유형이 따로 실은 것(감자 cr + KRX 액면병합)이라 우선순위 낮은 쪽을 same_day_suppressed 로 누른다
--   (성분 매칭은 하나의 복합 사건이라 제외). 순서는 기준가로 찾은 후보 먼저, (d) 반증 경로 후보 뒤(E-1),
--   같은 축 안에서는 우선순위(rank_key). 창 폭·허용치는 _const(baseline adj_factor.price_match_*).
--
-- factor_ok=false 인 행 (격리가 아니다 — 이벤트는 실재하나 계수를 못 낸다. 계수 1 · 사유는 factor_source):
--   near_dup_suppressed  : 같은 (ticker, event_type) 이 **다른 원천**에서 near_dup_window_days 안에 2건
--                          (101970 2018-10-12 결정공시 / 10-13 자본변동) — 우선순위 낮은 쪽. 같은 원천의
--                          근접 2건은 다른 접수번호의 다른 사건이라 누르지 않는다(101970 2015-11-26·11-28).
--                          우선순위 = effective_basis(disclosure_body > krx_shares_change > krx_notice >
--                          unconfirmed) → ratio 있는 쪽 → source(결정공시 > 자본변동 > KRX) → announce_date
--                          → effective_date → event_id
--   ratio_null           : 자본변동(stg_capital) 단독 행은 전 주식수가 없어 ratio NULL (원칙 ④)
--   capred_paid          : 유상감자 — 시총 불변이 아니고 KRX 기준가 산식이 달라 price_factor 를 ratio 로 못
--                          낸다. corp_event 에 구분 축이 없으므로 결정공시 본문 stg_event_cr.cr_mth·cr_rs 에
--                          '유상' 이 있는 event_cr 행으로 판정한다
--   no_share_change      : ratio = 1 — 주식수가 안 바뀐 사건(액면가만 바뀐 KRX 관측 등). 계수 1 이라 조정할
--                          것이 없고, ok 로 두면 EG8 이 그날 원수익률(정지 뒤 재개일 ±)을 점프로 잰다
--   no_base_price_evidence : 위 (d) — 원수익률로는 맞았으나 KRX 기준가 근거 없음(E-1)
--   no_price_match       : 위 (d) — 원수익률로도 못 찾음
--   same_day_suppressed  : 위 같은 apply_date 규칙
--   사유 우선순위: near_dup_suppressed > ratio_null > capred_paid > no_share_change > no_base_price_evidence
--   · no_price_match > same_day_suppressed.
--   ok 가 아닌 행의 apply_date 는 명목 세션, apply_basis 는 미매칭 둘(no_base_price_evidence·no_price_match)만
--   'unmatched' 나머지 'nominal'.
--
-- available_date = min(announce_date, apply_date 다음 세션) · basis derived — 공시가 없어도 KRX 가격·주식수
--   변화가 그 다음 세션에 관측된다. 회고 기재 원천(자본변동, announce 가 수년 뒤)은 available < announce
--   가 정상이라 EG2-P02 announce 축을 못 쓴다(content_date_column 없음) — EG3_adj_factor 가 독립 재계산.
--   예외(C-07, e1.25.0): KRX 기준가가 확정한 ok 계수(아래 S06-2 (a) 사건 교체 · (b) unknown_krx 정상)는
--   min(announce_date, apply_date) — (b) 는 announce = apply 라 그날.
--
-- ── S06-2 KRX 기준가 원천 `krx_base_price` (v3, 09-05) — 위 사건 매칭은 기준가 사건이 없을 때의 폴백 ──
--   price_daily.base_price_krw(= close − change_krw) 가 그날 KRX 기준가라, 사건이 실제로 가격에 적용된 세션과
--   비율을 KRX 가 직접 준다. 후보 = 같은 티커의 직전 **행** close 대비 r = base / prev_close 가 1 ± base_price_tol_rel
--   밖인 (ticker, date). 후보에서 빼는 것: ETF(security.sec_type = 'etf' — 분배락이 기준가를 바꾸고 상장좌수는
--   설정·환매로 매일 바뀌어 주식수 변화가 사건의 증거가 아니다; 절단본 069500 후보 36 중 14 가 곱 검사를 우연히
--   통과한다) · 구간 첫날(security_span.first_date — 재상장 첫 행의 '직전 행' 은 수년 전 옛 구간 종가).
--   같은 날 주식수 변화비 S = shares_out / 직전 행 shares_out (|S − 1| > corp_event.krx_share_change_tol 일 때만).
--   분류(우선순위):
--   (a) 사건 교체 — 계수 후보(base_source mktcap_neutral, same_day 억제 제외; 성분 combined 은 한 단위로 곱)의
--       apply_date(미매칭은 명목 세션) ± base_match_window_sessions 안에 있고 |r / pf − 1| ≤ tol(위 판정식과 같은
--       허용치)이면 그 단위의 계수를 기준가로 교체: price_factor = r · share_factor = S(없으면 1/r) · apply_date =
--       그날 · apply_basis 'krx_base_price'. 단위 ↔ 후보는 1:1(dev, 거리 최소). 성분은 멤버 전부 같은 날로 옮기고
--       루트(min event_id)가 잔여 r / Π(다른 멤버 pf) 를 갖는다(다른 멤버는 원래 pf·ratio). 곱 |r × S − 1| ≤
--       factor_product_tol_base 면 mktcap_neutral, 밖이면 krx_base_inconsistent(ok=false, 계수 1). 기존
--       no_price_match 사건도 창 안에 기준가 사건이 있으면 여기서 살아난다.
--       기준가 후보가 ok 사건의 apply_date 에 있는데 비율이 안 맞아 묶이지 않은 사건은 기준가가 계수를 반증한
--       것이라 krx_base_inconsistent 로 내린다(같은 날 두 원천이 다른 값을 낸 채 둘 다 ok 일 수 없다 — 이중 적용).
--       E-1 뒤로 이 반증은 (d) 의 's 가 bp' 경로와 1:1 짝에서 진 단위에서만 생긴다.
--       이중 적용 방지(E-1): 한 기준가 세션의 비율은 소유자 하나만 접는다 — ok 단위 1개(1:1 짝 · 같은 날 개별
--       매칭은 same_day 억제) 또는 unknown_krx ok 행 또는 ⑤ 계수 행(ok 접힘일 제외). bp 가 아닌 세션에는 어떤
--       계수도 접히지 않는다((a)(b)(c) 가 bp 만 고르고 ok 행은 krx_base_price 뿐). 240600 의 07-29 기준가
--       0.836 과 09-15 계수 1.2 처럼 같은 사건이 두 날에 접히던 모양이 사라진다.
--   (b) 사건과 안 맞고 S 가 있으면 신규 행 event_id '<ticker>:krx_base:<date>' · event_type 'unknown_krx' ·
--       effective = announce = apply = date · corp_code = security.corp_code · 계수 (r, S) · ok 는 곱 검사
--       (2010~2014 DART 공백기의 액면분할·감자 변경상장일이 여기로 온다).
--   (c) 사건과 안 맞고 S 없음 · 직전 행이 reference(전일 무거래) → 정지 재개 가격 재발견, 행 없음(EG3 기록형).
--   (d) 그 외(주식수 불변 · 전일 거래) → 신규 행 event_type 'unknown_price_only' · ok=false · 계수 1
--       (유상증자 권리락·주식배당락 등 MVP 밖 — 시총 불변이 아니라 계수를 만들지 않는다).
--   available_date: ok 행((a) 교체 · (b) 곱 검사 통과)은 min(announce, apply_date)(C-07 — 기준가 r 과
--   주식수 비 S 가 그 세션의 KRX 일별 행에서 온다; (b) 는 announce = apply 라 그날) · 정상 아닌 행은
--   옛 식 그대로 — (b) krx_base_inconsistent·(d) 는 다음 세션, (a) 의 not-ok 행은 min(announce, 다음 세션).
--   상수는 전부 _const.
--
-- ── ⑤ 가격 전용 계수 `price_only_factor` · 가격 축 표식 `price_resolution` (e1.26.0, N-32 ②·N-33) ──
--   미해결(factor_ok=false) 사건 중 그날 KRX 기준가 근거가 있는 (ticker, d) **단위**마다 한 행에만
--   r = 그날 기준가 ÷ 직전 행 종가(위 bp.r — 방향은 price_factor 와 같다)를 싣는다. 보유 수량 경로는
--   그대로다: 계수를 실은 행도 factor_ok=false · price_factor = share_factor = 1 · factor_source
--   그대로라 두 백테스트 어댑터와 EGC-04 가 보는 사건 집합이 바뀌지 않는다. 이 열을 읽는 곳은
--   price_adj_daily 와 조정가 매크로뿐이다(가격 축만 — 거래량·누적계수 열은 그대로).
--   단위 (ticker, d): ① bp 후보 ② 그날 apply_date 인 not-ok 행 중 factor_source ∈
--   {krx_base_inconsistent, unknown_price_only} ∧ apply_basis='krx_base_price' 가 하나 이상 ③ 그날
--   ok 계수가 접히지 않음(ok 행의 apply_date 와 greatest(apply_date, available_date) 모두) ④ 종목
--   종류가 주식 계열(D6-1 — fund·ship_fund·reit 는 분배·배당락 반복 하락 추정이라 제외).
--   계수 행 = ② 중 최소 event_id 1행, 값은 그 행의 계수가 아니라 그날 bp.r(성분 루트는 잔여 비율).
--   available_date: 계수 행은 min(announce, apply_date)(C-07 을 이 행으로 넓힌다 — r 이 그 세션 KRX
--   일별 행에서 온다; 옛 식 다음 세션이면 하루 늦은 가짜 급락·반등), 나머지 행은 옛 식 그대로.
--   price_resolution(폐쇄 어휘):
--     factor          factor_ok
--     price_only      계수 행
--     price_only_dup  같은 단위의 다른 not-ok 행(같은 날 DART 명목 행·성분 다른 멤버 등) — 계수 1
--     factor_near     (D6-3, C-05 원안 '정상 사건의 중복본' — ok 계수 근처·같은 날 억제 중복)
--                     (가) 억제 중복본(near_dup_suppressed·same_day_suppressed) 중 그 행을 누른 형제가
--                          최종 ok 인 것 — 억제 중복본은 이 갈래로만 판정한다(형제가 미해결이면 근처에
--                          다른 ok 계수가 있어도 아래 (나)(다)로 가지 않는다)
--                     (나) 그날 기준가 후보가 없는 not-ok 행 중 [n − lookback, n + window] 세션 안에 ok
--                          계수의 적용일이 있고 같은 창에 (c) 재발견 후보가 없는 것(D6-2 와 같은 모양)
--                     (다) 그날 ok 계수가 접히는 not-ok 행(⑤ 단위 ③ 으로 빠지는 날)
--                     (나)(다) 에서 빼는 것: ② 사유 행(krx_base_inconsistent·unknown_price_only) — 그 행
--                     자체가 KRX 기준가 근거라 단위 밖이면 그 불연속은 아직 안 고쳐졌다(반증 행 포함) ·
--                     capred_paid — 유상감자는 시총 불변 사건이 아니라 '정상 사건의 중복본' 근거가 약하다
--     price_only_near (D6-2) 그날 기준가 후보가 없는 not-ok 행 중 [n − lookback, n + window] 세션 안에
--                     ⑤ 단위가 있고 같은 창에 (c) 재발견 후보(행 없는 기준가 리셋)가 없는 것 — 그 날짜엔
--                     가격 불연속이 없고 실제 불연속(⑤ 단위)은 고쳐졌다. 창은 사건 매칭 창과 같다
--     unresolved      나머지(기준가 근거 없는 DART 행·D6-1 제외 종류·ok 접힘일과 겹친 단위 등)
--   판정 순서는 위 순서(계수 행 > price_only_dup > factor_near > price_only_near > unresolved) —
--   두 근처가 겹치면 factor_near 로 가고 EG3 가 겹친 수를 기록형으로 센다.
-- ── ⑥ 정지 뒤 기준가를 안 고친 주식 수 변화 `krx_shares` (e1.46.0, N-110) ──────────────────────
--   정리매매로 이어진 감자는 KRX 가 재개일 기준가를 앞 종가 그대로 두고 주식 수만 줄이는 일이 있다 - 기준가
--   사건이 없어 옛 규칙은 행을 내지 않았고, 보유 수량은 그대로인데 주가만 1/k 로 떨어져 보였다.
--   (가) 규칙 - 셋 모두: 참고가 행(정지) 다음 행이고 기준가가 앞 종가와 base_price_tol_rel 안 · 주식 수 비가
--        정확히 1/k 또는 k(k ≥ 2, 허용 greatest(1주, 큰 쪽/k × halt_share_integer_tol_rel)) · 그 구간이
--        상장폐지로 끝나고 마지막 날이 그날부터 halt_delist_window_sessions 세션 안.
--   (나) 선언 - `_declared_share_ratio` 의 (ticker, date)만(rules_s06.DECLARED_SHARE_RATIOS, 근거는 거기).
--   행: event_id `<ticker>:krx_shares:<date>` · event_type unknown_krx · factor_ok · share_factor = 주식 수 비 ·
--   price_factor = 그 역수. 그날 기준가 후보(bp)가 있으면 내지 않는다(기준가 원천이 소유자).
--   available_date = 구간 마지막 날의 다음 세션 - 폐지(end_reason='delisted')는 security_span 이 마지막 가격
--   행 뒤 빌드에서야 아는 사실이라, 그 전 판은 이 행을 낼 수 없다. 조정가(price_adj_daily, 전방 조정)는
--   공개일부터 접으니 구간 안 어느 행 값도 바뀌지 않는다. 그래서 적용일부터 공개일 전날까지의 행은 배수만큼
--   튄 원주가 척도로 남고, v_adj_close 가 그 행을 모두 가린다.
--   폐지로 확인되지 않은 같은 모양(협업자 검토 12-28)은 배수 없는 not-ok 행(factor_source
--   `halt_shares_unconfirmed`, 계수 1)으로 남긴다. 공개일은 재개 뒤 halt_delist_window_sessions 가 지난 다음
--   세션이다 - 그날 '곧 폐지가 아니다' 를 안다. 가림이 폐지(뒤에 안 사실)에 기대지 않도록 v_adj_close 는
--   두 행을 똑같이 적용일부터 공개일 전날까지 가린다. 이 행은 주당 배당 축(⑦) 단위에서 뺀다.
--   정지 중 참고가 행의 기준가 1원은 자리표시라 기준가 후보(bp)에서 뺀다(2013-08 의 008080 한 종목 14행).
-- ── ⑦ 주당 배당 축 `dps_share_factor` · `dps_available_date` (e1.46.0, N-110) ─────────────────────
--   보유 수량 축이 배수를 못 정한(factor_ok 아님) 사건 가운데 주당 배당을 몇 배로 나눌지는 따로 정한다.
--   두 열은 주당 배당 뷰(views._DPS_SHARE_EVENTS · _DPS_UNKNOWN_EVENTS)만 읽는다 - 보유 수량 · 가격 축과
--   어댑터는 이 열을 보지 않는다. ok 행은 두 열 모두 빈 값이다(그 배수는 share_factor).
--   단위 (보통주 ticker, apply_date): not-ok 행만 있는 날. 근거 신호(그날 KRX 확정 행 · 직전 행):
--     B  기준가 비 = 앞 종가 ÷ 기준가(그날 bp 후보일 때만 '기준가가 고쳐졌다')
--     P  액면가 비(바뀐 날만) · S 그날 주식 수 비 · Sk 정수비 S(⑥ 과 같은 판정) ·
--     Sn 뒤 price_match_window_sessions 행 안 첫 주식 수 변화 · D 매칭 창 안 DART 결정공시 비의 곱
--        (억제 중복본 · 유상감자 · factor_near 행 제외)
--   (가) B 가 후보 P · P·D · P·Sn · D · Sk 하나와 dps_ratio_tol_rel 안 - 그날 아는 후보 먼저, B 에 가까운 것.
--   (나) (가) 가 없고 ok 계수가 ± base_match_window_sessions 안에 접히지 않을 때, 액면가 비(× D)를 그날 ·
--        뒤 주식 수가 dps_ratio_tol_rel 안에서 확인 - 기준가 산식이 다른 감자 · 정지 뒤 미조정.
--   채움: 단위의 최소 event_id 행에 배수, dps_available_date = 그날 · Sn 날 · D 공시일 가운데 쓴 근거의 늦은 날.
--   빈칸: 분할 · 병합(split · reverse_split, 억제 · ratio 없음 · factor_near 제외) 행이 있고 P · S · Sn 가운데
--   하나라도 바뀌었는데 채우지 못한 단위 - 그 행의 배수는 빈 값, dps_available_date = 적용일. 주당 배당 뷰는
--   그날부터 다음 사업보고서까지 빈 값(share_ratio_unknown)이다. 권리락 · 배당락 · 소각 · 유상증자처럼
--   1주의 몫이 그대로인 사건은 분할 · 병합이 아니라 빈칸 대상이 아니다. 예외는 ⑧ 에서 배정비가 계단 뒤에
--   공개돼 알게 된 날이 없는 받은 단위다(아래 ⑧) - 그 carrier 행도 같은 빈칸이다.
-- ── ⑧ 보유자가 주식을 받은 사건 `shares_received_basis` (e1.49.0, N-122) ──────────────────────
--   ⑤ 계수 행 가운데 사유가 unknown_price_only 인 행(기준가만 바뀌고 그날 주식 수는 그대로)은 권리락 ·
--   주식배당락 · 무상 권리락이 섞여 있다. 그 가운데 보유자가 주식을 더 받은 날(주식배당 · 무상증자)을
--   가려 근거를 적는다. 보유 수량 축(v_unfolded_event)과 ⑦ 주당 배당 축이 이 열 하나를 읽는다 - 이 열이
--   있는 행은 어댑터가 적용일에 보유 수량을 B 배로 늘린다. 가격 축(⑤)과 factor_ok 는 그대로다.
--   B = 1 / price_only_factor = 앞 종가 ÷ 그날 기준가. 허용치 tol = max(received_tol_abs,
--   received_effect_tol_rel × |B − 1|) - 효과(B − 1)에 견준다. 공시는 기준일 전 received_notice_window_days
--   일 안(stage 가 고친 공개일 available_date ≤ 기준일), 주식 수 계단은 기준일부터 received_step_window_sessions 세션 안 KRX 확정 행에서
--   주식 수가 krx_share_change_tol 넘게 바뀐 행(계단 비 = 그 행 ÷ 직전 행).
--     exchange_notice       : 기준일 전 received_exchange_notice_days 일 안 거래소 안내 제목에 종류가 적혀 있으면
--                             그것이 이긴다 - 「권리락(무상증자)」 · 「배당락(주식배당)」 이면 받음, 「권리락(유상증자)」
--                             이면 받지 않음(아래 근거를 보지 않는다), 둘 다 있으면 비운다. 「권리락(유무상증자)」 는
--                             유상 몫이 섞여 이 근거가 아니다(아래 bonus_rights_notice 로 간다). 2016년께부터 코스닥 위주로
--                             있고 그 전 · 코스피는 종류 없는 「권리락」 이거나 안내가 없어 아래로 간다.
--     stock_dividend_notice : 「주식배당」 제목 공시가 있다. 계단은 요구하지 않는다(기준일 전에 아는 사실이라
--                             석 달 뒤 신주 상장을 기다리지 않는다). 단 「유상증자」 공시도 있고 B 와 맞는
--                             계단이 없으면 권리락이 겹친 것이라 비운다(계단으로 확인했으면 알게 된 날은 그 계단 날).
--                             공시의 몫은 그 뒤 첫 기준가 재설정 하나이고 B > 1 이어야 한다 - 창 안 다른 재설정
--                             (인적분할 등)은 이 근거로 받지 않는다.
--     bonus_notice          : 「무상증자」 공시(유무상 아님)가 있고 창 안 어느 계단이든 B 와 맞거나, 무상 결정
--                             배정비(corp_event bonus ratio, 기준일 ± 공시 창) ÷ 계단이 B 와 맞는다.
--     bonus_rights_notice   : 「유무상증자」 공시가 있고 첫 계단이 received_bonus_first_step_sessions 세션 안이며
--                             (배정비 ÷ 계단이 B 와 맞거나, 계단 하나가 B 와 맞고 기준일 전 공시 창 안에 같은
--                             종목의 앞선 기준가 재설정이 있다). 유무상에서 무상 권리락일은 유상 신주 상장 직전에
--                             오고(첫 계단이 7 ~ 10 세션 뒤), 첫 계단이 그보다 멀면 그날은 유상 권리락일이다.
--     shares_step           : 주식배당 · 무상 · 유상 공시가 모두 없고 첫 계단이 B 와 맞는다(공시 목록 전 구간).
--   그 밖(유상 권리락 · 인적분할 · 근거가 엇갈린 행)은 NULL 이다 - 유상 권리락은 ⑨ `rights_offering_basis` 가 적는다.
--   어느 재설정이 받은 사건인지는 신주 상장일(계단)을 보고서야 정해지는 행이 있다(bonus_* · shares_step ·
--   유상 공시가 겹친 stock_dividend_notice) - ⑦ 주당 배당 배수는 전략이 읽으므로 그 공개일은 그 계단 날이다.
--   배정비는 판마다 맞춰 본다. 배정비로 맞춘 행은 그 판이 맞은 계단 날이나 그 전에 공개됐을 때만 그 계단
--   날에 알고, 맞은 판이 모두 계단 뒤에 공개됐으면 ⑦ 배수를 채우지 않고 '배수 모름'(배수 빈 값 · 공개일 =
--   적용일)으로 넘긴다(협업자 검토 12-28). 주당 배당 뷰가 공개일을 '주식 수가 바뀐 날'로 읽어 몇 해 뒤
--   공개일이면 그 사이 새 주식 기준 보고서까지 나누기 때문이다. 근거 열과 보유 수량 축은 그대로다. 배정비
--   없이 계단만으로 맞는 행은 계단 날 그대로다.
--   보유 수량 조정은 들고 있는 포지션의 회계라 전략 판단이 읽지 않는다(views.v_unfolded_event 의 PIT 예외).
-- ── ⑨ 유상증자 권리락 `rights_offering_basis` (e1.53.0, N-127) ─────────────────────────────
--   ⑧ 이 받음으로 세지 않은 unknown_price_only 계수 행 가운데 B > 1 이고 유상증자 권리락 근거가 있는 행.
--   보유자는 1주당 기준가의 B - 1 배 값을 신주인수권으로 받는다. v_unfolded_event 가 이 행을 실어 어댑터가 적용일에
--   보유 수량을 B 배로 늘린다 - 권리를 그날 기준가에 팔아 같은 종목을 더 산 셈이다(권리 값을 현금으로 넣지
--   않는다 - 엔진 판을 바꾸는 일이라 N-127 범위 밖이다). 받은 주식이 아니라 ⑦ 주당 배당 축은 이 열을 읽지 않는다.
--   근거(앞이 이긴다, 모두 공개일 available_date <= 기준일):
--     (무상 · 주식배당 안내)  : ⑧ rxn 의 ex_free(기준일 전 received_exchange_notice_days 일 안 「권리락(무상증자)」 ·
--                              「배당락(주식배당)」 안내)면 비운다.
--     exchange_notice        : ⑧ rxn 의 ex_paid(같은 창 안 「권리락(유상증자)」 안내, 종목에 붙는다).
--     decision_notice        : 기준일 전 rights_notice_window_days 일 안 같은 회사(corp_ticker.corp_code - 우선주도
--                              보통주 회사의 공시를 읽는다)의 「유상증자결정」 · 「유무상증자결정」 공시. 종속회사 ·
--                              자회사 · 철회 제목은 아니다. 제3자배정 · 일반공모는 권리락이 없어 기준가 재설정이
--                              생기지 않는다 - 배정 방식 stage(piic)는 공시 일부만 담아 거르는 데 쓰지 않는다.
--   인적분할 재상장은 정지 뒤 첫 거래일이라 ⑤ 의 (c) 재발견으로 이 계수 행이 되지 않는다. ⑨ 근거는 그날까지
--   공개된 안내 · 공시만 읽는다. 다만 ⑧ 이 뒤의 신주 계단을 보고 받음으로 정하면 그 행은 ⑨ 에서 ⑧ 로 옮겨
--   간다 - 뷰에 실리는지(⑧ 또는 ⑨)는 그대로다.
-- 숫자 리터럴은 0·1·2 만 쓴다(test_sql파일에_상수_하드코딩_없음) — 창 폭·허용치는 _const 로만 들어온다.
WITH RECURSIVE
cal AS (
    SELECT date, row_number() OVER (ORDER BY date) AS n FROM trading_calendar
),
k AS (
    SELECT CAST(near_dup_window_days AS INTEGER)         AS near_dup_days,
           CAST(price_match_window_sessions AS INTEGER)  AS win_after,
           CAST(price_match_lookback_sessions AS INTEGER) AS win_before,
           CAST(price_match_tol_rel AS DOUBLE)           AS tol_rel,
           CAST(price_match_tol_abs AS DOUBLE)           AS tol_abs,
           CAST(base_price_tol_rel AS DOUBLE)            AS base_tol,        -- S06-2 기준가 원천
           CAST(base_match_window_sessions AS INTEGER)   AS base_win,
           CAST(factor_product_tol_base AS DOUBLE)       AS prod_tol,
           CAST(krx_share_change_tol AS DOUBLE)          AS share_tol,
           CAST(halt_delist_window_sessions AS INTEGER)  AS halt_win,       -- ⑥ (N-110)
           CAST(halt_share_integer_tol_rel AS DOUBLE)    AS int_tol,
           CAST(dps_ratio_tol_rel AS DOUBLE)             AS dps_tol,        -- ⑦ (N-110)
           CAST(received_step_window_sessions AS INTEGER) AS rcv_win,       -- ⑧ (N-122)
           CAST(received_notice_window_days AS INTEGER)  AS rcv_days,
           CAST(received_effect_tol_rel AS DOUBLE)       AS rcv_rel,
           CAST(received_tol_abs AS DOUBLE)              AS rcv_abs,
           CAST(received_exchange_notice_days AS INTEGER) AS rcv_ex_days,
           CAST(received_bonus_first_step_sessions AS INTEGER) AS rcv_um_win,
           CAST(rights_notice_window_days AS INTEGER)    AS rt_days          -- ⑨ (N-127)
    FROM _const
),
cr_paid AS (
    -- 감자 결정공시 한 건(rcept_no, corp_code)의 유·무상 축. stage 사건 표는 재수집 판본이 쌓이는 표라
    -- 같은 키가 여러 행일 수 있다(회사명이 바뀐 뒤 다시 받으면 corp_name_current 만 다른 행 — 078130,
    -- 2026-11-20). 접지 않고 붙이면 사건이 판본 수만큼 분다(EG1). 판본 중 하나라도 '유상' 이면 유상
    SELECT rcept_no, corp_code,
           bool_or(cr_mth LIKE '%유상%' OR cr_rs LIKE '%유상%') AS paid
    FROM stg_event_cr
    GROUP BY rcept_no, corp_code
),
ev AS (
    SELECT e.event_id, e.ticker, e.corp_code, e.event_type, e.announce_date, e.effective_date,
           e.effective_basis, e.ratio, e.source,
           coalesce(e.event_type = 'capred' AND e.source = 'event_cr' AND cr.paid, FALSE) AS capred_paid
    FROM corp_event e
    LEFT JOIN cr_paid cr
           ON e.source = 'event_cr' AND cr.rcept_no = e.rcept_no AND cr.corp_code = e.corp_code
    WHERE e.event_type IN ('split', 'reverse_split', 'bonus', 'capred')
),
ranked AS (
    -- 우선순위 키. STRUCT 비교는 필드 순 사전식 — 작은 쪽이 이긴다.
    SELECT ev.*,
           row(list_position(['disclosure_body', 'krx_shares_change', 'krx_notice', 'unconfirmed'],
                             effective_basis),
               ratio IS NULL,
               list_position(['event_fric', 'event_pifric', 'event_cr', 'capital', 'krx_listing'],
                             source),
               announce_date, effective_date, event_id)                                   AS rank_key
    FROM ev
),
sup_pair AS (
    -- 근접 중복 쌍 (눌린 쪽 event_id, 누른 형제 sibling_id). 형제가 최종 ok 면 ⑤ factor_near(C-05)
    SELECT a.event_id, b.event_id AS sibling_id
    FROM ranked a
    JOIN ranked b
      ON b.ticker = a.ticker AND b.event_type = a.event_type AND b.event_id <> a.event_id
     AND b.source <> a.source
     AND abs(date_diff('day', a.effective_date, b.effective_date)) <= (SELECT near_dup_days FROM k)
     AND b.rank_key < a.rank_key
),
suppressed AS (
    SELECT DISTINCT event_id FROM sup_pair
),
judged AS (
    SELECT r.*,
           CASE WHEN s.event_id IS NOT NULL THEN 'near_dup_suppressed'
                WHEN r.ratio IS NULL          THEN 'ratio_null'
                WHEN r.capred_paid            THEN 'capred_paid'
                WHEN r.ratio = 1              THEN 'no_share_change'
                ELSE 'mktcap_neutral' END AS base_source
    FROM ranked r
    LEFT JOIN suppressed s ON s.event_id = r.event_id
),
nominal AS (
    -- 명목 세션 = 캘린더에서 effective_date 이상 첫 세션 (corp_event 범위 규칙이 캘린더 안을 보장한다)
    SELECT j.*, c.n AS n0, c.date AS nominal_date
    FROM judged j
    ASOF JOIN cal c ON j.effective_date <= c.date
),
-- ── KRX 기준가 후보 bp (S06-2 원천 · E-1 사건 매칭의 근거, 머리말 S06-2 · E-1) ──────────
bpx AS (
    -- 비ETF 전 가격 행 + 직전 행(참고가 행 포함)의 close·shares_out·price_kind
    SELECT p.ticker, p.date, p.close, p.base_price_krw, p.shares_out, p.price_kind, c.n,
           lag(p.close) OVER w        AS prev_close,
           lag(p.shares_out) OVER w   AS prev_shares,
           lag(p.price_kind) OVER w   AS prev_kind
    FROM price_daily p
    JOIN cal c ON c.date = p.date
    WHERE p.ticker NOT IN (SELECT ticker FROM security WHERE sec_type = 'etf')
    WINDOW w AS (PARTITION BY p.ticker ORDER BY p.date)
),
bp AS (
    -- 후보: r = 기준가 / 직전 행 close 가 1 ± base_tol 밖. 구간 첫날(재상장 첫 행)은 제외.
    -- 기준가 NULL(저녁 잠정 행 - price_daily 가 KRX 기본정보 없이 만든다)은 후보가 아니다(E-1).
    -- 정지 중 참고가 행의 기준가 1원은 자리표시라 후보가 아니다(N-110 - 머리말 ⑥)
    SELECT x.ticker, x.date, x.n, x.prev_kind,
           x.base_price_krw / x.prev_close                                             AS r,
           CASE WHEN x.prev_shares > 0 AND abs(x.shares_out / x.prev_shares - 1) > k.share_tol
                THEN x.shares_out / x.prev_shares END                                  AS share_ratio
    FROM bpx x CROSS JOIN k
    WHERE x.prev_close > 0 AND x.base_price_krw IS NOT NULL
      AND abs(x.base_price_krw / x.prev_close - 1) > k.base_tol
      AND NOT (x.price_kind = 'reference' AND x.base_price_krw = 1)
      AND NOT EXISTS (SELECT 1 FROM security_span sp
                      WHERE sp.ticker = x.ticker AND sp.first_date = x.date)
),
-- ── 원수익률 축: 후보 티커의 가격 행 + 직전 행 종가(참고가 행 포함, 행 대 행) — E-1 뒤로는
--    매칭에 안 쓰고 미해결 사유(no_base_price_evidence ↔ no_price_match)를 가르는 데만 쓴다 ────
px AS (
    SELECT p.ticker, p.date, p.close, p.price_kind,
           lag(p.close) OVER (PARTITION BY p.ticker ORDER BY p.date)                    AS prev_close
    FROM price_daily p
    WHERE p.ticker IN (SELECT DISTINCT ticker FROM nominal WHERE base_source = 'mktcap_neutral')
),
cand AS (
    -- 계수 후보(base ok) + 기대 점프 크기 m 과 허용치
    SELECT n.*, 1 / n.ratio AS pf,
           abs(least(1 / n.ratio, n.ratio) - 1)                                          AS jump_mag,
           greatest(k.tol_rel * abs(least(1 / n.ratio, n.ratio) - 1), k.tol_abs)        AS tol
    FROM nominal n CROSS JOIN k
    WHERE n.base_source = 'mktcap_neutral'
),
nom_dev AS (
    -- (a) 명목 세션이 기준가 후보일 때 기준가 비의 잔여 (E-1: 기준가 = 직전 종가인 세션은 후보 밖)
    SELECT c.event_id, abs(b.r / c.pf - 1) AS dev
    FROM cand c
    JOIN bp b ON b.ticker = c.ticker AND b.n = c.n0
),
step_a AS (
    SELECT c.event_id
    FROM cand c
    JOIN nom_dev d ON d.event_id = c.event_id
    WHERE d.dev <= c.tol
),
win AS (
    -- (b) 창 안 기준가 후보 세션(참고가 행 포함)의 기준가 비 잔여 (개별). 소액은 창 탐색 없음
    SELECT c.event_id, b.date, c.tol, abs(b.r / c.pf - 1) AS dev
    FROM cand c CROSS JOIN k
    JOIN bp b ON b.ticker = c.ticker AND b.n BETWEEN c.n0 - k.win_before AND c.n0 + k.win_after
    WHERE c.jump_mag > k.tol_abs
      AND c.event_id NOT IN (SELECT event_id FROM step_a)
),
step_b AS (
    SELECT event_id, date AS apply_date
    FROM win
    WHERE dev <= tol
    QUALIFY row_number() OVER (PARTITION BY event_id ORDER BY dev, date) = 1
),
unm AS (
    -- (a)(b) 둘 다 실패한 후보 → 복합 사건 성분 탐색 대상 (소액 제외 — 창 탐색을 안 한다)
    SELECT c.* FROM cand c CROSS JOIN k
    WHERE c.jump_mag > k.tol_abs
      AND c.event_id NOT IN (SELECT event_id FROM step_a)
      AND c.event_id NOT IN (SELECT event_id FROM step_b)
),
links AS (
    SELECT a.event_id AS a_id, b.event_id AS b_id
    FROM unm a JOIN unm b ON b.ticker = a.ticker AND b.event_id <> a.event_id
    CROSS JOIN k
    WHERE abs(a.n0 - b.n0) <= k.win_after
),
comp AS (
    -- 연결 성분: 같은 티커에서 창 안으로 이어진 후보 전부가 한 성분, 루트 = 성분의 최소 event_id
    SELECT event_id, event_id AS root FROM unm
    UNION
    SELECT l.b_id, c.root FROM comp c JOIN links l ON l.a_id = c.event_id
),
comp_root AS (
    SELECT event_id, min(root) AS root FROM comp GROUP BY event_id
),
groups AS (
    SELECT r.root, any_value(u.ticker) AS ticker, product(u.pf) AS pf_prod,
           min(u.n0) AS n_min, max(u.n0) AS n_max
    FROM comp_root r JOIN unm u ON u.event_id = r.event_id
    GROUP BY r.root
    HAVING count(*) > 1
),
gwin AS (
    -- (c) 성분 창의 기준가 후보 세션에서 기준가 비가 계수 곱과 맞는 세션
    SELECT g.root, b.date,
           abs(b.r / g.pf_prod - 1)                                                       AS dev,
           greatest(k.tol_rel * abs(least(g.pf_prod, 1 / g.pf_prod) - 1), k.tol_abs)   AS tol
    FROM groups g CROSS JOIN k
    JOIN bp b ON b.ticker = g.ticker AND b.n BETWEEN g.n_min - k.win_before
                                               AND g.n_max + k.win_after
),
step_c AS (
    SELECT root, date AS apply_date
    FROM gwin
    WHERE dev <= tol
    QUALIFY row_number() OVER (PARTITION BY root ORDER BY dev, date) = 1
),
-- ── (d) 기준가로 못 찾은 후보의 사유 — 옛 원수익률 판정(E-1 전 (a)(b))이 고르던 세션 s ──────
raw_nom AS (
    -- 옛 (a): 소액은 무조건, 아니면 명목 세션 원수익률 잔여 ≤ tol
    SELECT c.event_id, c.nominal_date AS apply_date, 'nominal' AS apply_basis
    FROM cand c CROSS JOIN k
    LEFT JOIN px x ON x.ticker = c.ticker AND x.date = c.nominal_date AND x.prev_close > 0
    WHERE c.jump_mag <= k.tol_abs OR abs(x.close / x.prev_close / c.pf - 1) <= c.tol
),
raw_win AS (
    -- 옛 (b): 창 안 가격 행 중 원수익률 잔여 최소 세션
    SELECT c.event_id, x.date AS apply_date, 'price_matched' AS apply_basis
    FROM cand c CROSS JOIN k
    JOIN cal w ON w.n BETWEEN c.n0 - k.win_before AND c.n0 + k.win_after
    JOIN px x ON x.ticker = c.ticker AND x.date = w.date
    WHERE x.prev_close > 0 AND abs(x.close / x.prev_close / c.pf - 1) <= c.tol
      AND c.event_id NOT IN (SELECT event_id FROM raw_nom)
    QUALIFY row_number() OVER (PARTITION BY c.event_id
                               ORDER BY abs(x.close / x.prev_close / c.pf - 1), x.date) = 1
),
raw_sel AS (
    -- on_bp: s 가 기준가 후보(비율은 (a)(b)(c) 에서 안 맞았다) → 옛 경로 그대로(아래 conflict 가
    -- krx_base_inconsistent 로 내린다 — 기준가 반증). 후보가 아니면 기준가 근거 없음
    SELECT r.*, b.ticker IS NOT NULL AS on_bp
    FROM (SELECT * FROM raw_nom UNION ALL SELECT * FROM raw_win) r
    JOIN cand c ON c.event_id = r.event_id
    LEFT JOIN bp b ON b.ticker = c.ticker AND b.date = r.apply_date
),
resolved AS (
    SELECT c.event_id, c.ticker, c.rank_key,
           CASE WHEN a.event_id IS NOT NULL THEN c.nominal_date
                WHEN b.event_id IS NOT NULL THEN b.apply_date
                WHEN sc.root IS NOT NULL    THEN sc.apply_date
                WHEN rs.on_bp               THEN rs.apply_date
                ELSE c.nominal_date END                                   AS apply_date,
           CASE WHEN a.event_id IS NOT NULL THEN 'nominal'
                WHEN b.event_id IS NOT NULL THEN 'price_matched'
                WHEN sc.root IS NOT NULL    THEN 'price_matched_combined'
                WHEN rs.on_bp               THEN rs.apply_basis
                ELSE 'unmatched' END                                      AS apply_basis,
           rs.event_id IS NOT NULL                                        AS raw_hit,
           -- (d) 's 가 bp' 경로로만 선 후보 — 기준가 비율이 안 맞는다(같은 날 억제 순서에 쓴다)
           (a.event_id IS NULL AND b.event_id IS NULL AND sc.root IS NULL
            AND coalesce(rs.on_bp, FALSE))                                AS via_raw
    FROM cand c
    LEFT JOIN step_a a ON a.event_id = c.event_id
    LEFT JOIN step_b b ON b.event_id = c.event_id
    LEFT JOIN comp_root cr ON cr.event_id = c.event_id
    LEFT JOIN step_c sc ON sc.root = cr.root
    LEFT JOIN raw_sel rs ON rs.event_id = c.event_id
),
same_day AS (
    -- 개별 매칭 ok 이벤트가 같은 (ticker, apply_date) 에 2건 이상 → 우선순위 낮은 쪽 억제.
    -- sibling_id = 이긴 쪽(rn 1) — ⑤ factor_near 판정에 쓴다
    -- E-1: 기준가로 찾은 후보((a)(b))가 원수익률로만 선 반증 경로 후보(via_raw)보다 먼저다 — 우선순위
    -- 높은 반증 후보가 이기면 기준가로 맞은 사건이 눌리고 그 세션 기준가가 어디에도 안 접힌다(직전 행이
    -- 참고가면 (c) 재발견이라 신규 행도 없다). 같은 축 안에서는 옛 순위 그대로
    SELECT event_id,
           row_number() OVER sd            AS rn,
           first_value(event_id) OVER sd   AS sibling_id
    FROM resolved
    WHERE apply_basis IN ('nominal', 'price_matched')
    WINDOW sd AS (PARTITION BY ticker, apply_date ORDER BY via_raw, rank_key)
),
final AS (
    SELECT n.*,
           coalesce(r.apply_date, n.nominal_date)                          AS apply_date,
           coalesce(r.apply_basis, 'nominal')                               AS apply_basis,
           CASE WHEN n.base_source <> 'mktcap_neutral' THEN n.base_source
                WHEN r.apply_basis = 'unmatched' AND r.raw_hit
                                                        THEN 'no_base_price_evidence'
                WHEN r.apply_basis = 'unmatched'        THEN 'no_price_match'
                WHEN sd.rn > 1                          THEN 'same_day_suppressed'
                ELSE 'mktcap_neutral' END                                   AS factor_source
    FROM nominal n
    LEFT JOIN resolved r ON r.event_id = n.event_id
    LEFT JOIN same_day sd ON sd.event_id = n.event_id
),
-- ── S06-2 KRX 기준가 원천 ───────────────────────────────────────────────────
elig AS (
    -- (a) 대상 단위: 계수 후보(same_day 억제 제외). 성분(combined)은 (ticker, apply_date) 한 단위
    SELECT f.event_id, f.ticker, f.apply_date, f.factor_source, 1 / f.ratio AS pf, f.ratio,
           CASE WHEN f.apply_basis = 'price_matched_combined'
                THEN f.ticker || '@' || CAST(f.apply_date AS VARCHAR) ELSE f.event_id END AS unit_id
    FROM final f
    WHERE f.factor_source IN ('mktcap_neutral', 'no_price_match', 'no_base_price_evidence')
),
unit AS (
    SELECT unit_id, any_value(ticker) AS ticker, any_value(apply_date) AS apply_date,
           product(pf) AS pf, product(ratio) AS sf, count(*) AS n_members, min(event_id) AS root_id
    FROM elig GROUP BY unit_id
),
pair AS (
    SELECT u.unit_id, b.ticker, b.date, b.r, abs(b.r / u.pf - 1) AS dev, abs(b.n - cu.n) AS dist,
           greatest(k.tol_rel * abs(least(u.pf, 1 / u.pf) - 1), k.tol_abs)              AS tol
    FROM unit u CROSS JOIN k
    JOIN cal cu ON cu.date = u.apply_date
    JOIN bp b ON b.ticker = u.ticker AND abs(b.n - cu.n) <= k.base_win
),
matched AS (
    -- 단위 ↔ 기준가 후보 1:1 — 양쪽 모두에서 (dev, 거리) 최소인 쌍만
    SELECT unit_id, ticker, date, r
    FROM pair
    WHERE dev <= tol
    QUALIFY row_number() OVER (PARTITION BY unit_id ORDER BY dev, dist, date) = 1
        AND row_number() OVER (PARTITION BY ticker, date ORDER BY dev, dist, unit_id) = 1
),
replaced AS (
    SELECT e.event_id, m.date AS apply_date,
           CASE WHEN u.n_members = 1        THEN m.r
                WHEN e.event_id = u.root_id THEN m.r / (u.pf / e.pf)
                ELSE e.pf END                                                          AS price_factor,
           CASE WHEN u.n_members = 1        THEN coalesce(b.share_ratio, 1 / m.r)
                WHEN e.event_id = u.root_id THEN coalesce(b.share_ratio, 1 / m.r) / (u.sf / e.ratio)
                ELSE e.ratio END                                                       AS share_factor,
           abs(m.r * coalesce(b.share_ratio, 1 / m.r) - 1) <= k.prod_tol                AS product_ok
    FROM elig e
    JOIN unit u ON u.unit_id = e.unit_id
    JOIN matched m ON m.unit_id = e.unit_id
    JOIN bp b ON b.ticker = m.ticker AND b.date = m.date
    CROSS JOIN k
),
conflict AS (
    -- ok 사건의 apply_date 에 기준가 후보가 있는데 (a) 로 묶이지 않음 → 기준가가 계수를 반증
    SELECT e.event_id
    FROM elig e
    JOIN bp b ON b.ticker = e.ticker AND b.date = e.apply_date
    WHERE e.factor_source = 'mktcap_neutral'
      AND e.unit_id NOT IN (SELECT unit_id FROM matched)
),
bp_new AS (
    -- (a) 에 쓰이지 않은 후보 → (b) unknown_krx · (c) 재발견(행 없음) · (d) unknown_price_only
    SELECT b.ticker, b.date, b.n, b.r, b.share_ratio,
           CASE WHEN b.share_ratio IS NOT NULL THEN 'unknown_krx'
                WHEN b.prev_kind = 'reference'  THEN NULL
                ELSE 'unknown_price_only' END                                          AS event_type
    FROM bp b
    WHERE NOT EXISTS (SELECT 1 FROM matched m WHERE m.ticker = b.ticker AND m.date = b.date)
),
out_events AS (
    SELECT f.ticker, f.effective_date, f.event_id, f.corp_code, f.event_type, f.announce_date,
           coalesce(rp.apply_date, f.apply_date)                                       AS apply_date,
           CASE WHEN rp.event_id IS NOT NULL THEN 'krx_base_price' ELSE f.apply_basis END AS apply_basis,
           CASE WHEN rp.event_id IS NOT NULL AND rp.product_ok THEN 'mktcap_neutral'
                WHEN rp.event_id IS NOT NULL                   THEN 'krx_base_inconsistent'
                WHEN cf.event_id IS NOT NULL                   THEN 'krx_base_inconsistent'
                ELSE f.factor_source END                                               AS factor_source,
           CASE WHEN rp.event_id IS NOT NULL THEN rp.price_factor ELSE 1 / f.ratio END AS pf_raw,
           CASE WHEN rp.event_id IS NOT NULL THEN rp.share_factor ELSE f.ratio END     AS sf_raw,
           FALSE                                                                       AS is_new,
           NULL::DATE                                                                  AS avail_fix
    FROM final f
    LEFT JOIN replaced rp ON rp.event_id = f.event_id
    LEFT JOIN conflict cf ON cf.event_id = f.event_id
),
out_new AS (
    SELECT b.ticker, b.date AS effective_date,
           b.ticker || ':krx_base:' || CAST(b.date AS VARCHAR)                         AS event_id,
           s.corp_code, b.event_type, b.date AS announce_date, b.date AS apply_date,
           'krx_base_price'                                                            AS apply_basis,
           CASE WHEN b.event_type = 'unknown_krx' AND abs(b.r * b.share_ratio - 1) <= k.prod_tol
                     THEN 'mktcap_neutral'
                WHEN b.event_type = 'unknown_krx' THEN 'krx_base_inconsistent'
                ELSE 'unknown_price_only' END                                          AS factor_source,
           b.r                                                                         AS pf_raw,
           b.share_ratio                                                               AS sf_raw,
           TRUE                                                                        AS is_new,
           NULL::DATE                                                                  AS avail_fix
    FROM bp_new b CROSS JOIN k
    LEFT JOIN security s ON s.ticker = b.ticker
    WHERE b.event_type IS NOT NULL
),
-- ── ⑥ 정지 뒤 기준가를 안 고친 주식 수 변화 (머리말 ⑥, N-110) ──────────────────────
po_kind AS (
    -- ④ D6-1 주식 계열 - rules_s06.PRICE_ONLY_SEC_TYPES 와 같다(테스트가 묶는다). ⑥ 도 같은 종류만
    SELECT ticker FROM security WHERE sec_type IN ('common', 'preferred', 'spac', 'foreign', 'dr')
),
halt_span AS (
    -- 가격 행이 든 구간과 그 구간 마지막 날의 다음 세션(폐지를 안 날)
    SELECT x.ticker, x.date, x.n, x.shares_out / x.prev_shares AS s,
           sp.end_reason, cl.n AS n_last, nx.date AS known_date,
           abs(x.base_price_krw / x.prev_close - 1) <= k.base_tol AS base_kept,
           -- 정수비: 큰 쪽 ÷ k 가 작은 쪽과 단주 절사 안쪽으로 같다(k ≥ 2)
           round(greatest(x.shares_out, x.prev_shares) / least(x.shares_out, x.prev_shares)) AS k_int,
           greatest(x.shares_out, x.prev_shares) AS big, least(x.shares_out, x.prev_shares) AS small
    FROM bpx x CROSS JOIN k
    JOIN po_kind t ON t.ticker = x.ticker
    JOIN security_span sp ON sp.ticker = x.ticker AND x.date BETWEEN sp.first_date AND sp.last_date
    JOIN cal cl ON cl.date = sp.last_date
    LEFT JOIN cal nx ON nx.n = cl.n + 1
    WHERE x.prev_kind = 'reference' AND x.prev_shares > 0 AND x.shares_out > 0
      AND x.prev_close > 0 AND x.base_price_krw > 0
      AND abs(x.shares_out / x.prev_shares - 1) > k.share_tol
),
halt_rows AS (
    -- (가) 모양: 기준가 = 앞 종가 · 주식 수 비가 정확히 k 또는 1/k - 재개일 KRX 행에 보인다. 구간이 폐지로
    --     끝나고 마지막 날이 halt_delist_window_sessions 세션 안이면 확인(`confirmed`, 공개일 = 폐지를 안 날),
    --     아니면 미확인(공개일 = 그 창이 지난 다음 세션, 캘린더가 그 전에 끝나면 마지막 세션 다음 날)
    --     (나) 선언: `_declared_share_ratio` 의 (ticker, date) - 정지 중 자리표시 기준가 때문에 (가) 에 안
    --     드는 한 건(근거는 rules_s06.DECLARED_SHARE_RATIOS), 늘 확인
    SELECT h.ticker, h.date, h.s, h.end_reason = 'delisted' AND h.n_last - h.n <= k.halt_win AS confirmed,
           CASE WHEN h.end_reason = 'delisted' AND h.n_last - h.n <= k.halt_win THEN h.known_date
                ELSE coalesce(wx.date, CAST((SELECT max(date) FROM cal) + INTERVAL 1 DAY AS DATE)) END
                                                                                       AS known_date
    FROM halt_span h CROSS JOIN k
    LEFT JOIN cal wx ON wx.n = h.n + k.halt_win + 1
    WHERE h.base_kept
      AND h.k_int >= 2 AND abs(h.big / h.k_int - h.small) <= greatest(1, h.big / h.k_int * k.int_tol)
      AND NOT EXISTS (SELECT 1 FROM _declared_share_ratio d WHERE d.ticker = h.ticker AND d.date = h.date)
    UNION
    SELECT h.ticker, h.date, h.s, TRUE, h.known_date
    FROM halt_span h JOIN _declared_share_ratio d ON d.ticker = h.ticker AND d.date = h.date
),
out_halt AS (
    SELECT h.ticker, h.date AS effective_date,
           h.ticker || ':krx_shares:' || CAST(h.date AS VARCHAR)                       AS event_id,
           s.corp_code, 'unknown_krx' AS event_type, h.date AS announce_date, h.date AS apply_date,
           'krx_shares'                                                                AS apply_basis,
           CASE WHEN h.confirmed THEN 'mktcap_neutral' ELSE 'halt_shares_unconfirmed' END AS factor_source,
           CASE WHEN h.confirmed THEN 1 / h.s ELSE 1 END                               AS pf_raw,
           CASE WHEN h.confirmed THEN h.s ELSE 1 END                                   AS sf_raw,
           TRUE                                                                        AS is_new,
           h.known_date                                                                AS avail_fix
    FROM halt_rows h
    LEFT JOIN security s ON s.ticker = h.ticker
    WHERE NOT EXISTS (SELECT 1 FROM bp b WHERE b.ticker = h.ticker AND b.date = h.date)
),
-- ── 재개 없음 축 (DEFECT-10) ────────────────────────────────────────────────
-- 티커별 마지막 실거래 세션. `price_kind='trade'` 만 센다 — 정지일 참고가 행(volume 0)은
-- 어댑터가 Bar 로 내지 않으므로 소비자에게는 존재하지 않는 세션이다.
last_trade AS (
    SELECT p.ticker, max(p.date) AS last_trade_date
    FROM price_daily p
    WHERE p.price_kind = 'trade'
    GROUP BY 1
),
out_all AS (
    SELECT * FROM out_events
    UNION ALL
    SELECT * FROM out_new
    UNION ALL
    SELECT * FROM out_halt
),
out_rows AS (
    -- 계수·사유가 정해진 전 행 + 적용 세션 번호(⑤ 창) + 옛 공개일(⑤ 계수 행 밖은 이 값 그대로)
    SELECT o.*, ca.n AS n_apply, lt.last_trade_date,
           -- 캘린더 마지막 세션의 기준가 사건은 다음 세션이 없다(서버 09-05 EG2 NULL 1) → 적용일
           -- (당일)로. C-07(N-26 4.1, e1.25.0): KRX 기준가가 apply 세션에 확정한 ok 계수(사건
           -- 교체 · unknown_krx 정상)는 그 세션에 알 수 있다 → min(announce, apply_date)(신규 행은
           -- announce = apply). 정정 공시 접수일이 announce 라 apply 보다 늦거나 신규 행이면 옛 식이
           -- 다음 세션이 되어 전방 조정이 하루 늦게 접혔다(002070 2026-07-31 수정수익률 −35.0% →
           -- 08-03 +159.6%). 정상 아닌 행·가격 매칭 계수는 옛 식 그대로(⑤ 계수 행은 최종 SELECT).
           -- ⑥ 행은 폐지를 안 날(구간 마지막 날의 다음 세션 - 머리말 ⑥)
           coalesce(o.avail_fix,
                    CASE WHEN o.apply_basis = 'krx_base_price' AND o.factor_source = 'mktcap_neutral'
                              THEN least(o.announce_date, o.apply_date)
                         WHEN o.is_new THEN nx.date
                         ELSE least(o.announce_date, nx.date) END,
                    o.apply_date)                                                     AS available_base
    FROM out_all o
    JOIN cal ca ON ca.date = o.apply_date
    LEFT JOIN cal nx ON nx.n = ca.n + 1
    LEFT JOIN last_trade lt ON lt.ticker = o.ticker
),
-- ── ⑤ 가격 전용 계수 (머리말 ⑤ 블록) ────────────────────────────────────────
ok_fold AS (
    -- ok 계수가 접히는 날 — 적용 세션 + price_adj_daily 의 fold_date(greatest(apply, available))
    SELECT ticker, apply_date AS d FROM out_rows WHERE factor_source = 'mktcap_neutral'
    UNION
    SELECT ticker, greatest(apply_date, available_base) AS d
    FROM out_rows WHERE factor_source = 'mktcap_neutral'
),
po_cand AS (
    -- ② 계수를 실을 수 있는 행: KRX 기준가가 정한 세션의 정상 아닌 행
    SELECT ticker, apply_date, event_id FROM out_rows
    WHERE factor_source IN ('krx_base_inconsistent', 'unknown_price_only')
      AND apply_basis = 'krx_base_price'
),
po_unit AS (
    -- 단위 (ticker, d) = ① ∧ ② ∧ ③ ∧ ④. 계수 행 = ② 중 최소 event_id, 값 = 그날 bp.r
    SELECT c.ticker, c.apply_date AS d, any_value(b.n) AS n, any_value(b.r) AS r,
           min(c.event_id) AS carrier_id
    FROM po_cand c
    JOIN bp b ON b.ticker = c.ticker AND b.date = c.apply_date
    JOIN po_kind s ON s.ticker = c.ticker
    LEFT JOIN ok_fold f ON f.ticker = c.ticker AND f.d = c.apply_date
    WHERE f.ticker IS NULL
    GROUP BY c.ticker, c.apply_date
),
po_rows AS (
    -- 단위 소속 행(같은 ticker·apply_date 의 not-ok 행 전부) — 계수 행이면 r
    SELECT o.event_id, (u.carrier_id = o.event_id) AS is_carrier, u.r
    FROM out_rows o
    JOIN po_unit u ON u.ticker = o.ticker AND u.d = o.apply_date
    WHERE o.factor_source <> 'mktcap_neutral'
),
sibling AS (
    -- 억제 중복본 ↔ 그 행을 누른 형제 (C-05 원안: near_dup_suppressed · same_day_suppressed)
    SELECT event_id, sibling_id FROM sup_pair
    UNION ALL
    SELECT event_id, sibling_id FROM same_day WHERE rn > 1
),
near_ok AS (
    -- D6-3 factor_near (가): 형제가 최종 ok 인 억제 중복본
    SELECT s.event_id
    FROM sibling s
    JOIN out_rows o ON o.event_id = s.sibling_id
    WHERE o.factor_source = 'mktcap_neutral'
    GROUP BY s.event_id
),
fold_day AS (
    -- D6-3 factor_near (다): 그날 ok 계수가 접히는 not-ok 행
    SELECT o.event_id
    FROM out_rows o
    JOIN ok_fold f ON f.ticker = o.ticker AND f.d = o.apply_date
    WHERE o.factor_source <> 'mktcap_neutral'
),
po_free AS (
    -- 단위 밖 not-ok 행 중 그날 기준가 후보가 없는 행(날짜가 다른 DART 행)
    SELECT o.event_id, o.ticker, o.n_apply
    FROM out_rows o
    LEFT JOIN bp b ON b.ticker = o.ticker AND b.date = o.apply_date
    WHERE o.factor_source <> 'mktcap_neutral' AND b.ticker IS NULL
),
po_c AS (
    -- (c) 정지 재개 가격 재발견 — 행이 없는 기준가 후보(숨은 점프)
    SELECT ticker, n FROM bp_new WHERE event_type IS NULL
),
near_c AS (
    SELECT x.event_id
    FROM po_free x CROSS JOIN k
    JOIN po_c c ON c.ticker = x.ticker AND c.n BETWEEN x.n_apply - k.win_before
                                               AND x.n_apply + k.win_after
    GROUP BY x.event_id
),
near_po AS (
    -- D6-2 price_only_near: 창 [n − lookback, n + window] 안 ⑤ 단위 ∧ 같은 창 (c) 없음
    SELECT x.event_id
    FROM po_free x CROSS JOIN k
    JOIN po_unit u ON u.ticker = x.ticker AND u.n BETWEEN x.n_apply - k.win_before
                                                  AND x.n_apply + k.win_after
    LEFT JOIN near_c g ON g.event_id = x.event_id
    WHERE g.event_id IS NULL
    GROUP BY x.event_id
),
ok_apply AS (
    SELECT ticker, n_apply AS n FROM out_rows WHERE factor_source = 'mktcap_neutral'
),
near_fac AS (
    -- D6-3 factor_near (나): 창 [n − lookback, n + window] 안 ok 계수 적용일 ∧ 같은 창 (c) 없음
    SELECT x.event_id
    FROM po_free x CROSS JOIN k
    JOIN ok_apply a ON a.ticker = x.ticker AND a.n BETWEEN x.n_apply - k.win_before
                                                   AND x.n_apply + k.win_after
    LEFT JOIN near_c g ON g.event_id = x.event_id
    WHERE g.event_id IS NULL
    GROUP BY x.event_id
),
res AS (
SELECT
    o.ticker,
    o.effective_date,
    o.event_id,
    o.corp_code,
    o.event_type,
    o.announce_date,
    o.apply_date,
    o.apply_basis,
    CASE WHEN o.factor_source = 'mktcap_neutral' THEN o.pf_raw ELSE 1 END             AS price_factor,
    CASE WHEN o.factor_source = 'mktcap_neutral' THEN o.sf_raw ELSE 1 END             AS share_factor,
    o.factor_source,
    (o.factor_source = 'mktcap_neutral')                                             AS factor_ok,
    -- ⑤ 가격 전용 계수 — 계수 행만 그날 기준가 ÷ 직전 행 종가, 다른 행은 1
    CASE WHEN p.is_carrier THEN p.r ELSE 1 END                                       AS price_only_factor,
    CASE WHEN o.factor_source = 'mktcap_neutral' THEN 'factor'
         WHEN p.is_carrier                        THEN 'price_only'
         WHEN p.event_id IS NOT NULL              THEN 'price_only_dup'
         WHEN fn.event_id IS NOT NULL             THEN 'factor_near'
         WHEN o.factor_source NOT IN ('near_dup_suppressed', 'same_day_suppressed',
                                      'krx_base_inconsistent', 'unknown_price_only',
                                      'capred_paid')
              AND (fa.event_id IS NOT NULL OR fd.event_id IS NOT NULL) THEN 'factor_near'
         WHEN pn.event_id IS NOT NULL             THEN 'price_only_near'
         ELSE 'unresolved' END                                                       AS price_resolution,
    -- DEFECT-10: 적용일 이후 그 종목의 실거래 세션이 하나도 없으면 참. 커널은 사건 시점 이후
    -- 바가 있는 세션을 반드시 찾으므로(engine/loop.py `_settlement_session`) 이런 행을 그냥
    -- 내보내면 run 전체가 죽는다. equity 는 버리지 않고 **사실을 싣는다** — 정지 중 감자는
    -- 보유 수량을 실제로 바꾸고, 26건 중 18건은 거래소가 정지 기간에 기준가를 공표했다.
    -- 소비자가 이 열로 거르거나 정산 정책을 고른다.
    (o.last_trade_date IS NULL OR o.apply_date > o.last_trade_date)                   AS no_bar_after_apply,
    -- ⑤ 계수 행은 min(announce, apply_date) — r 이 그 세션 KRX 일별 행에서 온다(C-07 규칙 확장).
    -- 나머지 행은 out_rows 의 옛 식 그대로
    CASE WHEN p.is_carrier THEN least(o.announce_date, o.apply_date)
         ELSE o.available_base END                                                   AS available_date,
    'derived'                                                                        AS available_basis,
    NULL::VARCHAR                                                                    AS reject_reason
FROM out_rows o
LEFT JOIN po_rows p  ON p.event_id = o.event_id
LEFT JOIN near_ok fn ON fn.event_id = o.event_id
LEFT JOIN near_fac fa ON fa.event_id = o.event_id
LEFT JOIN fold_day fd ON fd.event_id = o.event_id
LEFT JOIN near_po pn ON pn.event_id = o.event_id
),
-- ── ⑧ 보유자가 주식을 받은 사건 `shares_received_basis` (머리말 ⑧, N-122) ───────────────
rx AS (
    -- ⑤ 계수 행 가운데 사유가 unknown_price_only 인 행. B = 앞 종가 ÷ 그날 기준가
    SELECT r.event_id, r.ticker, r.apply_date AS d, c.n, 1 / r.price_only_factor AS b,
           greatest(k.rcv_abs, k.rcv_rel * abs(1 / r.price_only_factor - 1)) AS tol
    FROM res r CROSS JOIN k
    JOIN cal c ON c.date = r.apply_date
    WHERE r.factor_source = 'unknown_price_only' AND r.price_resolution = 'price_only'
      AND r.price_only_factor > 0
),
rxp AS (
    SELECT p.ticker, c.n, p.date, p.shares_out AS so,
           lag(p.shares_out) OVER (PARTITION BY p.ticker ORDER BY p.date) AS ps
    FROM price_daily p
    JOIN cal c ON c.date = p.date
    WHERE p.basis = 'krx' AND p.ticker IN (SELECT ticker FROM rx)
),
rxs AS (
    -- 주식 수 계단(KRX 확정 행, 직전 행 대비 krx_share_change_tol 넘게 바뀐 행)
    SELECT x.ticker, x.n, x.date, x.so / x.ps AS s
    FROM rxp x CROSS JOIN k
    WHERE x.ps > 0 AND x.so > 0 AND abs(x.so / x.ps - 1) > k.share_tol
),
rxn AS (
    -- 기준일 전 공시 창의 결정 공시 제목 · 기준일 전 거래소 안내 창의 권리락 · 배당락 종류(공백 무시)
    SELECT x.event_id,
           bool_or(d.report_nm LIKE '%주식배당%')                                AS sd,
           max(d.available_date) FILTER (WHERE d.report_nm LIKE '%주식배당%')     AS sd_date,
           bool_or(d.report_nm LIKE '%무상증자%' AND d.report_nm NOT LIKE '%유무상%') AS bi,
           bool_or(d.report_nm LIKE '%유무상증자%')                              AS um,
           bool_or(d.report_nm LIKE '%유상증자%' AND d.report_nm NOT LIKE '%무상%') AS ri,
           bool_or(d.available_date >= x.d - k.rcv_ex_days
                   AND ((replace(d.report_nm, ' ', '') LIKE '%권리락(%무상증자)%'
                         AND replace(d.report_nm, ' ', '') NOT LIKE '%유무상%')
                        OR replace(d.report_nm, ' ', '') LIKE '%배당락(주식배당)%'))   AS ex_free,
           bool_or(d.available_date >= x.d - k.rcv_ex_days
                   AND replace(d.report_nm, ' ', '') LIKE '%권리락(%유상증자)%')      AS ex_paid
    FROM rx x CROSS JOIN k
    JOIN stg_disclosure d ON d.ticker = x.ticker
     AND d.available_date <= x.d AND d.available_date >= x.d - k.rcv_days
    GROUP BY x.event_id
),
rxq AS (
    -- 기준일 전 공시 창 안 같은 종목의 앞선 기준가 재설정(유무상의 유상 권리락일)
    SELECT DISTINCT x.event_id
    FROM rx x CROSS JOIN k
    JOIN bp b ON b.ticker = x.ticker AND b.date < x.d AND b.date >= x.d - k.rcv_days
),
rxd AS (
    -- 주식배당 공시 뒤 이 기준일 전에 이미 기준가 재설정이 있던 행 - 공시의 몫은 그 첫 재설정이다
    SELECT DISTINCT x.event_id
    FROM rx x
    JOIN rxn n ON n.event_id = x.event_id
    JOIN bp b ON b.ticker = x.ticker AND b.date >= n.sd_date AND b.date < x.d
),
rxr AS (
    -- 무상 결정 배정비(기준일 ± 공시 창)와 그 공개일(corp_event announce_date). 판마다 한 행
    SELECT DISTINCT x.event_id, e.ratio AS br, e.announce_date AS ann
    FROM rx x CROSS JOIN k
    JOIN ev e ON e.ticker = x.ticker AND e.event_type = 'bonus' AND e.ratio > 0
     AND e.effective_date BETWEEN x.d - k.rcv_days AND x.d + k.rcv_days
),
rxm AS (
    -- 창 안 계단과 B 맞춤: 계단 하나 = B · 배정비 ÷ 계단 = B · 첫 계단 = B (맞은 첫 계단 날짜).
    -- 배정비는 판마다 맞춰 본다. ratio_ontime 은 그 판이 계단 날이나 그 전에 공개된 맞춤의 계단 날이다
    SELECT x.event_id,
           min(s.date) FILTER (WHERE abs(s.s - x.b) <= x.tol)                    AS step_date,
           min(s.date) FILTER (WHERE abs(r.br / s.s - x.b) <= x.tol)             AS ratio_date,
           min(s.date) FILTER (WHERE abs(r.br / s.s - x.b) <= x.tol AND r.ann <= s.date) AS ratio_ontime,
           arg_min(s.s, s.n)                                                      AS s1,
           min(s.date)                                                            AS s1_date,
           min(s.n) - any_value(x.n)                                              AS s1_lag
    FROM rx x CROSS JOIN k
    JOIN rxs s ON s.ticker = x.ticker AND s.n BETWEEN x.n AND x.n + k.rcv_win
    LEFT JOIN rxr r ON r.event_id = x.event_id
    GROUP BY x.event_id
),
rxb AS (
    -- 근거 하나와 알게 된 날(공시 근거는 기준일, 계단 근거는 맞은 계단 날 - 유상 결정이 겹쳐 계단으로
    -- 확인한 주식배당도 계단 날. 배정비 근거는 배정비가 계단 날이나 그 전에 공개됐을 때만 그 계단 날이고,
    -- 맞은 배정비가 모두 계단 뒤에 공개됐으면 NULL - ⑦ 은 그 단위를 배수 모름으로 넘긴다)
    SELECT event_id, ticker, d, b, basis,
           CASE basis WHEN 'stock_dividend_notice' THEN CASE WHEN ri THEN step_date ELSE d END
                      WHEN 'exchange_notice' THEN d
                      WHEN 'bonus_notice' THEN least(step_date, ratio_ontime)
                      WHEN 'bonus_rights_notice' THEN CASE WHEN ratio_date IS NULL THEN step_date
                                                           ELSE ratio_ontime END
                      ELSE s1_date END                                          AS known
    FROM (
        SELECT x.event_id, x.ticker, x.d, x.b, m.step_date, m.ratio_date, m.ratio_ontime, m.s1_date,
               coalesce(n.ri, FALSE)                                              AS ri,
               CASE WHEN coalesce(n.ex_free AND n.ex_paid, FALSE) THEN NULL
                    WHEN coalesce(n.ex_free, FALSE) THEN 'exchange_notice'
                    WHEN coalesce(n.ex_paid, FALSE) THEN NULL
                    WHEN coalesce(n.sd, FALSE) AND x.b > 1 AND f.event_id IS NULL
                         AND NOT (coalesce(n.ri, FALSE) AND m.step_date IS NULL)
                        THEN 'stock_dividend_notice'
                    WHEN coalesce(n.sd, FALSE) THEN NULL
                    WHEN coalesce(n.um, FALSE) AND m.s1_lag <= k.rcv_um_win
                         AND (m.ratio_date IS NOT NULL
                              OR (m.step_date IS NOT NULL AND q.event_id IS NOT NULL))
                        THEN 'bonus_rights_notice'
                    WHEN coalesce(n.um, FALSE) THEN NULL
                    WHEN coalesce(n.bi, FALSE)
                         AND (m.step_date IS NOT NULL OR m.ratio_date IS NOT NULL)
                        THEN 'bonus_notice'
                    WHEN coalesce(n.bi, FALSE) OR coalesce(n.ri, FALSE) THEN NULL
                    WHEN abs(m.s1 - x.b) <= x.tol THEN 'shares_step'
               END                                                                AS basis
        FROM rx x CROSS JOIN k
        LEFT JOIN rxn n ON n.event_id = x.event_id
        LEFT JOIN rxm m ON m.event_id = x.event_id
        LEFT JOIN rxq q ON q.event_id = x.event_id
        LEFT JOIN rxd f ON f.event_id = x.event_id
    ) z
    WHERE basis IS NOT NULL
),
-- ── ⑨ 유상증자 권리락 `rights_offering_basis` (머리말 ⑨, N-127) ───────────────────────────
rgb AS (
    -- 거래소 안내는 ⑧ rxn 의 판정(ex_free · ex_paid)을 그대로 읽는다
    SELECT x.event_id,
           CASE WHEN coalesce(n.ex_free, FALSE) THEN NULL
                WHEN coalesce(n.ex_paid, FALSE) THEN 'exchange_notice'
                WHEN EXISTS (SELECT 1 FROM corp_ticker ct
                             JOIN stg_disclosure d ON d.corp_code = ct.corp_code
                             WHERE ct.ticker = x.ticker AND d.available_date <= x.d
                               AND d.available_date >= x.d - k.rt_days
                               AND (replace(d.report_nm, ' ', '') LIKE '%유상증자결정%'
                                    OR replace(d.report_nm, ' ', '') LIKE '%유무상증자결정%')
                               AND replace(d.report_nm, ' ', '') NOT LIKE '%종속회사%'
                               AND replace(d.report_nm, ' ', '') NOT LIKE '%자회사%'
                               AND replace(d.report_nm, ' ', '') NOT LIKE '%철회%')
                    THEN 'decision_notice'
           END                                                                    AS basis
    FROM rx x CROSS JOIN k
    LEFT JOIN rxn n ON n.event_id = x.event_id
    WHERE x.b > 1
      AND NOT EXISTS (SELECT 1 FROM rxb r WHERE r.event_id = x.event_id)
),
-- ── ⑦ 주당 배당 축 `dps_share_factor` · `dps_available_date` (머리말 ⑦, N-110) ─────────
dpx AS (
    -- 보통주(corp_ticker.is_common - 주당 배당 뷰와 같은 축) KRX 확정 행 + 직전 행(종가 · 액면가 · 주식 수)
    SELECT p.ticker, p.date, c.n, p.base_price_krw AS base, p.par_value_krw AS par,
           p.shares_out AS so,
           lag(p.close) OVER dw AS pc, lag(p.par_value_krw) OVER dw AS pp,
           lag(p.shares_out) OVER dw AS ps, row_number() OVER dw AS rn
    FROM price_daily p
    JOIN cal c ON c.date = p.date
    WHERE p.basis = 'krx' AND p.ticker IN (SELECT ticker FROM corp_ticker WHERE is_common)
    WINDOW dw AS (PARTITION BY p.ticker ORDER BY p.date)
),
dsch AS (
    -- 주식 수가 krx_share_change_tol 넘게 바뀐 행(Sn 축)
    SELECT x.ticker, x.date, x.rn, x.so / x.ps AS s
    FROM dpx x CROSS JOIN k
    WHERE x.ps > 0 AND x.so > 0 AND abs(x.so / x.ps - 1) > k.share_tol
),
okn AS (
    SELECT f.ticker, c.n FROM ok_fold f JOIN cal c ON c.date = f.d
),
du AS (
    -- 단위 (보통주, 적용일): not-ok 행만 있는 날. carrier = 최소 event_id, struct = 분할 · 병합 행
    SELECT r.ticker, r.apply_date AS d, ca.n,
           min(r.event_id)                                                         AS carrier_id,
           min(r.event_id) FILTER (WHERE r.event_type IN ('split', 'reverse_split')
                                     AND r.factor_source NOT IN ('near_dup_suppressed',
                                         'same_day_suppressed', 'no_share_change', 'ratio_null')
                                     AND r.price_resolution <> 'factor_near')      AS struct_id
    FROM res r
    JOIN (SELECT DISTINCT ticker FROM corp_ticker WHERE is_common) s ON s.ticker = r.ticker
    JOIN cal ca ON ca.date = r.apply_date
    GROUP BY r.ticker, r.apply_date, ca.n
    HAVING NOT bool_or(r.factor_ok) AND NOT bool_or(r.factor_source = 'halt_shares_unconfirmed')
),
du2 AS (
    -- ok_near: ok 계수가 접히는 날(적용일 · 늦은 공개일)이 ± base_match_window_sessions 안 - 그날 자기
    -- 기준가 후보가 없으면 그 ok 계수의 몫일 수 있어 (나) 채움 · 빈칸에서 뺀다
    SELECT u.*,
           EXISTS (SELECT 1 FROM okn o CROSS JOIN k WHERE o.ticker = u.ticker
                   AND o.n BETWEEN u.n - k.base_win AND u.n + k.base_win)          AS ok_near
    FROM du u
),
dsc AS (
    -- D: 원장이 접지 못한 DART 결정공시 비(억제 중복본 · 유상감자 · ok 근처 중복본 제외)
    SELECT r.ticker, e.effective_date, e.event_type, e.ratio, min(e.announce_date) AS ann
    FROM res r
    JOIN corp_event e ON e.event_id = r.event_id
    WHERE NOT r.factor_ok AND e.ratio IS NOT NULL
      AND e.source IN ('event_fric', 'event_pifric', 'event_cr')
      AND r.factor_source NOT IN ('near_dup_suppressed', 'same_day_suppressed', 'capred_paid')
      AND r.price_resolution <> 'factor_near'
    GROUP BY r.ticker, e.effective_date, e.event_type, e.ratio
),
dscn AS (
    SELECT d.*, c.n AS n0 FROM dsc d ASOF JOIN cal c ON d.effective_date <= c.date
),
dsn AS (
    -- Sn: 뒤 price_match_window_sessions 행 안 첫 주식 수 변화
    SELECT u.ticker, u.d, arg_min(c.s, c.rn) AS sn, arg_min(c.date, c.rn) AS sn_date
    FROM du2 u CROSS JOIN k
    JOIN dpx x ON x.ticker = u.ticker AND x.date = u.d
    JOIN dsch c ON c.ticker = u.ticker AND c.rn > x.rn AND c.rn <= x.rn + k.win_after
    GROUP BY u.ticker, u.d
),
ddr AS (
    -- D: 명목 세션이 사건 매칭 창 [n − window, n + lookback] 안인 사건의 곱. 알게 된 날은 곱에 든 공시가
    -- 모두 나온 날(가장 늦은 공시일)이다
    SELECT u.ticker, u.d, product(c.ratio) AS dr, max(c.ann) AS d_ann
    FROM du2 u CROSS JOIN k
    JOIN dscn c ON c.ticker = u.ticker AND c.n0 BETWEEN u.n - k.win_after AND u.n + k.win_before
    GROUP BY u.ticker, u.d
),
dsig AS (
    SELECT u.ticker, u.d, u.carrier_id, u.struct_id, u.ok_near,
           CASE WHEN x.pc > 0 AND x.base > 0 THEN x.pc / x.base END                   AS b,
           EXISTS (SELECT 1 FROM bp WHERE bp.ticker = u.ticker AND bp.date = u.d)    AS b_ok,
           CASE WHEN x.pp > 0 AND x.par > 0 AND x.pp <> x.par THEN x.pp / x.par END   AS p,
           CASE WHEN x.ps > 0 AND x.so > 0 AND abs(x.so / x.ps - 1) > k.share_tol
                THEN x.so / x.ps END                                                  AS s,
           -- Sk: 정수비(⑥ 과 같은 판정)
           CASE WHEN x.ps > 0 AND x.so > 0 AND x.ps <> x.so
                 AND round(greatest(x.so, x.ps) / least(x.so, x.ps)) >= 2
                 AND abs(greatest(x.so, x.ps) / round(greatest(x.so, x.ps) / least(x.so, x.ps))
                         - least(x.so, x.ps))
                     <= greatest(1, greatest(x.so, x.ps)
                                    / round(greatest(x.so, x.ps) / least(x.so, x.ps)) * k.int_tol)
                THEN x.so / x.ps END                                                  AS sk,
           n.sn, n.sn_date, r.dr, r.d_ann
    FROM du2 u CROSS JOIN k
    JOIN dpx x ON x.ticker = u.ticker AND x.date = u.d
    LEFT JOIN dsn n ON n.ticker = u.ticker AND n.d = u.d
    LEFT JOIN ddr r ON r.ticker = u.ticker AND r.d = u.d
),
dga AS (
    -- (가) KRX 가 고친 기준가 비 B 가 구조 후보 하나를 확인 - 그날 아는 후보(Sn 안 씀) 먼저, 가장 가까운 것
    SELECT c.ticker, c.d, c.v, c.sn_used, c.d_used
    FROM (SELECT ticker, d, b, p AS v, FALSE AS sn_used, FALSE AS d_used FROM dsig WHERE b_ok
          UNION ALL SELECT ticker, d, b, p * dr, FALSE, TRUE FROM dsig WHERE b_ok
          UNION ALL SELECT ticker, d, b, p * sn, TRUE, FALSE FROM dsig WHERE b_ok
          UNION ALL SELECT ticker, d, b, dr, FALSE, TRUE FROM dsig WHERE b_ok
          UNION ALL SELECT ticker, d, b, sk, FALSE, FALSE FROM dsig WHERE b_ok) c
    CROSS JOIN k
    WHERE c.v > 0 AND abs(c.v / c.b - 1) <= k.dps_tol
    QUALIFY row_number() OVER (PARTITION BY c.ticker, c.d
                               ORDER BY c.sn_used, abs(ln(c.v / c.b)), c.d_used) = 1
),
dgb AS (
    -- (나) 액면가 비(× 공시 비)를 그날 · 뒤 주식 수가 확인 - 기준가 산식이 다른 감자 · 정지 뒤 미조정
    SELECT c.ticker, c.d, c.v, c.sn_used, c.d_used
    FROM (SELECT ticker, d, p * dr AS v, s AS e, FALSE AS sn_used, TRUE AS d_used FROM dsig WHERE NOT ok_near
          UNION ALL SELECT ticker, d, p * dr, sn, TRUE, TRUE FROM dsig WHERE NOT ok_near
          UNION ALL SELECT ticker, d, p, s, FALSE, FALSE FROM dsig WHERE NOT ok_near
          UNION ALL SELECT ticker, d, p, sn, TRUE, FALSE FROM dsig WHERE NOT ok_near) c
    CROSS JOIN k
    WHERE c.v > 0 AND c.e > 0 AND abs(c.v / c.e - 1) <= k.dps_tol
      AND NOT EXISTS (SELECT 1 FROM dga a WHERE a.ticker = c.ticker AND a.d = c.d)
    QUALIFY row_number() OVER (PARTITION BY c.ticker, c.d ORDER BY c.d_used DESC, c.sn_used) = 1
),
dfill AS (
    -- 채움: 단위의 carrier 행에 배수와 알게 된 날(Sn 날 · 공시일 가운데 늦은 날, 없으면 그날)
    SELECT g.carrier_id, f.v,
           greatest(g.d, CASE WHEN f.sn_used THEN g.sn_date ELSE g.d END,
                    CASE WHEN f.d_used THEN coalesce(g.d_ann, g.d) ELSE g.d END)     AS known
    FROM dsig g
    JOIN (SELECT * FROM dga UNION ALL SELECT * FROM dgb) f ON f.ticker = g.ticker AND f.d = g.d
    WHERE NOT EXISTS (SELECT 1 FROM rxb r WHERE r.ticker = g.ticker AND r.d = g.d)
    UNION ALL
    -- ⑧ 주식을 받은 단위는 같은 판정으로 B 배, 알게 된 날은 ⑧ 의 근거 날(N-122)
    SELECT u.carrier_id, r.b, r.known
    FROM du2 u
    JOIN rxb r ON r.ticker = u.ticker AND r.d = u.d
    WHERE r.known IS NOT NULL
),
dunk AS (
    -- 못 정함: 분할 · 병합 행이 있고 액면가나 주식 수가 실제로 바뀌었는데 채우지 못한 단위 - 배수 빈칸
    SELECT g.struct_id, g.d
    FROM dsig g
    WHERE g.struct_id IS NOT NULL
      AND (g.b_ok OR NOT g.ok_near)
      AND (g.p IS NOT NULL OR g.s IS NOT NULL OR g.sn IS NOT NULL)
      AND NOT EXISTS (SELECT 1 FROM dga a WHERE a.ticker = g.ticker AND a.d = g.d)
      AND NOT EXISTS (SELECT 1 FROM dgb b WHERE b.ticker = g.ticker AND b.d = g.d)
      AND NOT EXISTS (SELECT 1 FROM rxb r WHERE r.ticker = g.ticker AND r.d = g.d)
    UNION ALL
    -- ⑧ 배정비가 계단 뒤에 공개돼 알게 된 날이 없는 단위 - 배수 모름(적용일부터 다음 사업보고서까지 빈 값)
    SELECT u.carrier_id, u.d
    FROM du2 u
    JOIN rxb r ON r.ticker = u.ticker AND r.d = u.d
    WHERE r.known IS NULL
)
SELECT r.*,
       f.v                                                                            AS dps_share_factor,
       coalesce(f.known, u.d)                                                         AS dps_available_date,
       x.basis                                                                        AS shares_received_basis,
       g.basis                                                                        AS rights_offering_basis
FROM res r
LEFT JOIN dfill f ON f.carrier_id = r.event_id
LEFT JOIN dunk u ON u.struct_id = r.event_id
LEFT JOIN rxb x ON x.event_id = r.event_id
LEFT JOIN rgb g ON g.event_id = r.event_id
