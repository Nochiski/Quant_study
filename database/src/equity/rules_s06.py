"""S06 조정계수 슬라이스 — `adj_factor` (DESIGN v1.2 §4-2 · GATES v1.0 §3-⑩ · EG3-P04 · EG8).

원칙 ②(원주가 불변 + 계수 분리)의 계수 쪽이다. `price_daily` 는 손대지 않고, `corp_event` MVP 4종
(split·reverse_split·bonus·capred)에서 이벤트당 1행의 곱셈 계수를 낸다 — `share_factor = ratio`,
`price_factor = 1/ratio`(시총 불변). 계수를 못 내는 이벤트는 격리하지 않고 `factor_ok=false`·
계수 1 로 남긴다(사유 `factor_source`). 산출식은 `sql/adj_factor.sql`, 뷰 매크로는 `views.py`.

2차(서버 1차 빌드 EG8 실패 뒤): 계수를 **어느 세션에 적용할지**(`apply_date`)를 가격으로 가린다 —
명목 효력일에 기준가가 안 바뀌는 사건(감자는 정지 뒤 재개일, 감자병합은 복합 사건)이 많아
명목일 적용은 수정수익률 점프를 남긴다. `apply_basis` ∈ nominal · price_matched ·
price_matched_combined · unmatched(→ `factor_source='no_price_match'`, 계수 1). 규칙은 `.sql`
머리말.

3차(S06-2, 09-05): **KRX 기준가 원천 `krx_base_price`** — `price_daily.base_price_krw`(= close −
change_krw, 그날 KRX 기준가)가 직전 행 close 와 다른 (ticker, date) 를 사건으로 읽는다. (a) 창 안의
MVP 사건(성분은 곱)과 비율이 맞으면 그 사건의 계수·apply_date 를 기준가로 교체(`apply_basis=
'krx_base_price'`, share_factor = 같은 날 주식수 비 또는 1/price_factor) · (b) 사건 없이 주식수 변화
동반이면 신규 행 `unknown_krx`(ok = 곱 검사) · (c) 주식수 불변 ∧ 전일 무거래는 정지 재개 가격 재발견
(행 없음, 기록) · (d) 그 외는 `unknown_price_only` ok=false. 사건 매칭(2차)은 기준가 사건이 없을
때의 폴백으로 남는다. ETF(분배락·설정환매)와 재상장 첫 행은 후보 밖 — 근거는 `.sql` 머리말.

4차(E-1, e1.28.0): 사건 매칭 (a)(b)(c) 도 **기준가 후보 세션**만 고른다(잔여 = 기준가 비 ÷ 계수 − 1).
원수익률만 맞고 그날 기준가가 직전 종가 그대로인 세션은 ok 가 아니다 — 못 찾으면 옛 원수익률
판정의 세션이 기준가 후보면 옛 반증 경로(krx_base_inconsistent), 아니면 `no_base_price_evidence`.
그래서 ok 행의 apply_basis 는 `krx_base_price` 뿐이다(`OK_APPLY_BASIS`).

⑥ · ⑦(N-110, e1.46.0): ⑥ 정지 뒤 재개일에 기준가를 그대로 두고 주식 수만 정수배로 줄인 뒤 곧
상장폐지한 감자(와 `DECLARED_SHARE_RATIOS` 한 건)는 `apply_basis='krx_shares'` ok 행이고, 그
available_date 는 폐지를 안 날(구간 마지막 날의 다음 세션)이다. 같은 모양인데 창 안에 폐지로 끝나지
않으면 배수 1 not-ok 행(`halt_shares_unconfirmed`)이고 available_date 는 창이 지난 다음 세션이다
- 그날의 모양만으로 행이 생기므로 `v_adj_close` 의 가림이 뒤에 올 폐지에 기대지 않는다. 정지 중 참고가 행의 1원 자리표시
기준가는 기준가 후보가 아니다. ⑦ `dps_share_factor` · `dps_available_date` 는 주당 배당 뷰만 읽는
배수다 - 정의는 `.sql` 머리말 ⑥ · ⑦.

입력 — equity `corp_event`·`price_daily`(close·price_kind: 매칭 축 + EG8 · base_price_krw·
shares_out: 기준가 원천)·`trading_calendar`·`security`(sec_type·corp_code)·`security_span`(구간
첫날) + `stg_event_cr`(감자 유·무상 판정 축 `cr_mth`·`cr_rs`: corp_event 에는 구분 컬럼이 없다).
상수는 `corp_event.near_dup_window_days`·`corp_event.krx_share_change_tol` 와
`adj_factor.price_match_*` 4개 + `base_price_tol_rel`·`base_match_window_sessions`·
`factor_product_tol_base` + ⑥ `halt_delist_window_sessions`·`halt_share_integer_tol_rel` ·
⑦ `dps_ratio_tol_rel` 을 `_const` 로 읽는다(build.make_consts 의 `<table>.<metric>` 키).
⑥ · ⑦ 은 `price_daily.par_value_krw` · `security_span`(last_date·end_reason) · `corp_ticker`(is_common)
도 읽는다.

테이블 특화 술어(`extra_gates`):
  EG3_adj_factor — 어휘 폐쇄(factor_source·apply_basis·event_type) · EG3-P04 시총 불변
                   `price×share = 1`(허용오차 FACTOR_PRODUCT_TOL) · ok 행 `share_factor = ratio` ·
                   not-ok 행 계수 1 · apply_date 불변식(캘린더 세션 · 명목 세션 기준 창 안 ·
                   nominal 은 명목 세션 · 복합 성분은 같은 apply_date · 개별 ok 2건이 같은 날 0) ·
                   `available_date = min(announce, apply_date 다음 세션)` 독립 재계산(EG2-P02
                   대체 — announce 축은 회고 기재 원천에서 available < announce 가 정상이라 못
                   쓴다; KRX 기준가가 확정한 ok 행 — 사건 교체·unknown_krx — 은 min(announce,
                   apply_date) — C-07)
                   · corp_event 정합. 기록형: 사유·apply_basis 별 건수, 오프셋 분포.
  EG3_adj_factor ⑤(e1.26.0) — 가격 전용 계수 `price_only_factor`·표식 `price_resolution` 불변식:
                   게이트가 단위를 다시 만들어 단위당 계수 행 정확히 1 · 계수 = 그날 기준가 ÷ 직전
                   행 종가 · ok 접힘일·단위 밖 계수 행 0 · 계수 행은 factor_ok=false(보유 수량 축
                   불변) — `_price_only`. 기록형: 사유·종류·r 분포·unresolved 사유·근처 판정 수.
  EG3_adj_factor K1-6a(e1.29.0) — 기록형만: not-ok 행의 배타·완전한 묶음별 수(가격 축 해소 4갈래 ·
                   미해결 ① 제외 종류 ② 적용일 뒤 바 없음 ③ 인접 수익률 제한폭 안 ④ 점프 흔적 ·
                   unclassified) — 정본 `not_ok_bucket_sql`, 판정에 안 쓴다(EQUITY_GATES §14).
  EG8            — P02 수정수익률(행 대 행) 점프를 **apply_date** 에서 건별로, P03 은 이벤트 집합의
                   조정 거래량 20세션 중앙값 비의 중앙값 ∈ [1/band, band](방향 오류 탐지, 3차)
                   (`views` 의 같은 템플릿을 TEMP MACRO 로 올려 계산). 상수 미등재면
                   skip(no_baseline) 이되 **metric 은 항상 계산**.
  EG8-P01(KIS 수정종가 대조)은 독립 KIS 가격 stage 테이블이 없어 여전히 붙이지 않는다.
"""
from __future__ import annotations

from pathlib import Path

import duckdb
from stage.gates import GateResult, GateStatus

from . import views
from .gates import EquityGateContext, SkipGate, require_const
from .model import PRICE_BASIS_KRX, EquityTable, register
from .rules_s01 import TICKER_LEN
from .rules_s05 import MVP_EVENT_TYPES

SQL_DIR = Path(__file__).parent / "sql"

# 계수를 내는 corp_event 이벤트 어휘 (GATES §3-⑩ `_reg_vocab('factor_bearing_event')`) = S05 MVP
# 4종. EG1 우변의 corp_event 쪽 항이다.
FACTOR_BEARING_EVENTS: tuple[str, ...] = MVP_EVENT_TYPES
# S06-2 — KRX 기준가 원천이 만드는 신규 행의 event_type. corp_event 에 없다(event_id
# `{ticker}:krx_base:{date}`).
#   unknown_krx        : 기준가 + 같은 날 주식수 변화 — 시총 불변 검사 통과 시 ok(DART 공백기
#                        분할·감자)
#   unknown_price_only : 기준가만 변화(주식수 불변·전일 거래) — 항상 ok=false(권리락·주식배당락 등
#                        MVP 밖)
KRX_BASE_EVENT_TYPES: tuple[str, ...] = ("unknown_krx", "unknown_price_only")
EVENT_TYPE_VOCAB: tuple[str, ...] = (*FACTOR_BEARING_EVENTS, *KRX_BASE_EVENT_TYPES)
KRX_BASE_EVENT_ID_INFIX = ":krx_base:"
# factor_source 폐쇄 어휘 — mktcap_neutral 만 factor_ok=true 다(사유 우선순위는 sql/adj_factor.sql).
# S06-2: krx_base_inconsistent(기준가 비율 × 주식수 비가 1 ± factor_product_tol_base 밖, 또는 ok
# 사건의 apply_date 에 기준가 후보가 있는데 비율이 안 맞음) · unknown_price_only(위 (d) 행의 사유).
# E-1(e1.28.0): no_base_price_evidence — 원수익률로는 맞는 세션이 있었으나(옛 판정이 ok 로 받던
# 것, 소액은 무조건) 창 안 KRX 기준가가 그 계수를 확인하지 않았다(기준가 = 직전 종가인 날의 가짜
# 매칭 거부). 원수익률도 안 맞던 미매칭은 no_price_match 그대로.
FACTOR_SOURCE_VOCAB: tuple[str, ...] = ("mktcap_neutral", "ratio_null", "capred_paid",
                                        "near_dup_suppressed", "no_share_change",
                                        "no_price_match", "no_base_price_evidence",
                                        "same_day_suppressed",
                                        "krx_base_inconsistent", "unknown_price_only",
                                        "halt_shares_unconfirmed")
OK_FACTOR_SOURCE = "mktcap_neutral"
# 미매칭 사유 — apply_basis 'unmatched' 와 짝(apply_date 는 명목 세션)
UNMATCHED_FACTOR_SOURCES: tuple[str, ...] = ("no_price_match", "no_base_price_evidence")
# apply_basis 폐쇄 어휘. ok 행은 OK_APPLY_BASIS, 미매칭 사유 행만 unmatched, 그 외 not-ok 행은
# 매칭 결과(nominal·price_matched·krx_base_price) 유지. S06-2: krx_base_price = KRX 기준가가 정한
# 세션.
APPLY_BASIS_VOCAB: tuple[str, ...] = ("nominal", "price_matched", "price_matched_combined",
                                      "unmatched", "krx_base_price", "krx_shares")
# E-1(e1.28.0): ok 행은 KRX 기준가가 확인한 세션뿐이다 — (a)(b)(c) 가 기준가 후보 세션만 고르고
# S06-2 (a) 가 그 세션의 기준가 비로 계수를 교체하므로 nominal·price_matched·combined 는 ok 로
# 남지 않는다(1:1 짝에서 진 단위는 conflict → krx_base_inconsistent). 기준가 근거 = 그 세션이
# 기준가 후보(`n_krx_row_out_of_scope`)이고 계수 곱 = 기준가 비(`n_krx_price_factor_mismatch`).
# N-110(e1.46.0): ⑥ 정지 뒤 주식 수 변화 행(`krx_shares`)도 ok 다 - 기준가가 안 바뀐 세션이라 근거는
# KRX 주식 수 비와 폐지(규칙) 또는 선언이다.
OK_APPLY_BASIS: tuple[str, ...] = ("krx_base_price", "krx_shares")
KRX_BASE_APPLY_BASIS = "krx_base_price"
# baseline 상수 — 가격 매칭 창·허용치 (adj_factor 네임스페이스) + 근접 중복 창 (corp_event)
PRICE_MATCH_CONSTS: tuple[str, ...] = ("price_match_tol_rel", "price_match_tol_abs",
                                       "price_match_window_sessions",
                                       "price_match_lookback_sessions")
# S06-2 기준가 원천 상수 (adj_factor 네임스페이스). 주식수 변화 허용치는 corp_event 의 것을 복제
# 없이 읽는다(선언의 consts).
BASE_PRICE_CONSTS: tuple[str, ...] = ("base_price_tol_rel", "base_match_window_sessions",
                                      "factor_product_tol_base")
# ⑥ 정지 뒤 기준가를 안 고친 주식 수 변화(e1.46.0, N-110) - 정의는 `sql/adj_factor.sql` 머리말 ⑥.
# 신규 ok 행: event_type 'unknown_krx' · apply_basis 'krx_shares' · event_id `{ticker}:krx_shares:{date}`
# · share_factor = 그날 주식 수 비 · available_date = 구간 마지막 날의 다음 세션(폐지를 안 날).
KRX_SHARES_APPLY_BASIS = "krx_shares"
KRX_SHARES_EVENT_ID_INFIX = ":krx_shares:"
# 폐지로 확인되지 않은 ⑥ 모양 행의 사유(배수 1 · not-ok, 협업자 검토 12-28) - v_adj_close 가 ok 행과 같이 가린다
HALT_UNCONFIRMED_SOURCE = "halt_shares_unconfirmed"
HALT_SHARE_CONSTS: tuple[str, ...] = ("halt_delist_window_sessions", "halt_share_integer_tol_rel")
# ⑦ 주당 배당 축(e1.46.0, N-110) - 정의는 `sql/adj_factor.sql` 머리말 ⑦.
DPS_CONSTS: tuple[str, ...] = ("dps_ratio_tol_rel",)
# ⑧ 보유자가 주식을 받은 사건(N-122, e1.49.0) - 계단 창 · 공시 창 · 효과 대비 허용치 · 하한 ·
# 거래소 안내 창 · 유무상 첫 계단 상한
RECEIVED_CONSTS: tuple[str, ...] = ("received_step_window_sessions", "received_notice_window_days",
                                    "received_effect_tol_rel", "received_tol_abs",
                                    "received_exchange_notice_days",
                                    "received_bonus_first_step_sessions")
# ⑧ 근거 어휘(`shares_received_basis`). NULL 은 받지 않았거나 근거가 엇갈린 행
RECEIVED_BASIS_VOCAB: tuple[str, ...] = ("exchange_notice", "stock_dividend_notice", "bonus_notice",
                                         "bonus_rights_notice", "shares_step")
# ⑨ 유상증자 권리락(N-127). 정의는 `sql/adj_factor.sql` 머리말 ⑨.
RIGHTS_CONSTS: tuple[str, ...] = ("rights_notice_window_days",)
# ⑨ 근거 어휘(`rights_offering_basis`). NULL 은 유상 권리락 근거가 없는 행
RIGHTS_BASIS_VOCAB: tuple[str, ...] = ("exchange_notice", "decision_notice")
# ⑥ (나) 한 건짜리 선언 - 규칙으로 일반화하지 않는다(N-110 ④). 행마다 (ticker, 날, 근거).
#   008080 2013-08-22: 정지 중 주식 수 비 1/924.47(정수비 아님). 그날부터 재개 전날까지 참고가 행의
#   종가 · 기준가가 1원 자리표시라 기준가 비로 쓸 수 없다(⑥ 의 자리표시 제외). 재개일(2013-09-11)
#   평가액은 정지 전의 0.135배로 다른 정리매매 감자와 같은 크기이고, 9 세션 뒤 폐지됐다.
DECLARED_SHARE_RATIOS: tuple[tuple[str, str, str], ...] = (
    ("008080", "2013-08-22", "정지 중 감자 · 자리표시 기준가 - 주식 수 비로 선언(N-110)"),
)
# EG1 우변 · EG3 의 독립 재계산이 쓰는 기준가 후보 CTE — `sql/adj_factor.sql` 의 bpx·bp 와 같은
# 정의를 게이트 쪽에서 따로 적는다(산출 SQL 을 재사용하지 않는다). ETF·구간 첫날은 플래그로 남겨
# 제외 건수를 센다.
_BASE_PRICE_CANDIDATES_CTE = """
bpc AS (
    SELECT x.ticker, x.date, x.prev_kind, x.is_etf,
           x.base_price_krw / x.prev_close AS r,
           CASE WHEN x.prev_shares > 0 AND abs(x.shares_out / x.prev_shares - 1) > k.share_tol
                THEN x.shares_out / x.prev_shares END AS share_ratio,
           EXISTS (SELECT 1 FROM security_span sp
                   WHERE sp.ticker = x.ticker AND sp.first_date = x.date) AS span_start
    FROM (SELECT p.ticker, p.date, p.base_price_krw, p.shares_out, p.price_kind,
                 lag(p.close) OVER w AS prev_close, lag(p.shares_out) OVER w AS prev_shares,
                 lag(p.price_kind) OVER w AS prev_kind,
                 p.ticker IN (SELECT ticker FROM security WHERE sec_type = 'etf') AS is_etf
          FROM price_daily p WINDOW w AS (PARTITION BY p.ticker ORDER BY p.date)) x
    CROSS JOIN (SELECT CAST(base_price_tol_rel AS DOUBLE) AS base_tol,
                       CAST(krx_share_change_tol AS DOUBLE) AS share_tol FROM _const) k
    WHERE x.prev_close > 0 AND x.base_price_krw IS NOT NULL
      AND abs(x.base_price_krw / x.prev_close - 1) > k.base_tol
      AND NOT (x.price_kind = 'reference' AND x.base_price_krw = 1))"""
# ⑥ 정지 뒤 주식 수 변화 행의 게이트 쪽 독립 재계산(`sql/adj_factor.sql` halt_span · halt_rows 와 같은
# 정의를 따로 적는다). 열: ticker · date · s(주식 수 비) · known_date(구간 마지막 날의 다음 세션).
# 그날 기준가 후보(`bpc`, 같은 WITH 에 있어야 한다)인 날은 뺀다.
_HALT_SHARE_CTE = """
hcal AS (SELECT date, row_number() OVER (ORDER BY date) AS n FROM trading_calendar),
hx AS (
    SELECT q.*, sp.end_reason, cl.n AS n_last, nx.date AS known_date, c.n
    FROM (SELECT p.ticker, p.date, p.base_price_krw AS base, p.shares_out AS so,
                 lag(p.close) OVER w AS pc, lag(p.shares_out) OVER w AS ps,
                 lag(p.price_kind) OVER w AS pk
          FROM price_daily p WINDOW w AS (PARTITION BY p.ticker ORDER BY p.date)) q
    JOIN hcal c ON c.date = q.date
    JOIN security s ON s.ticker = q.ticker
    JOIN security_span sp ON sp.ticker = q.ticker AND q.date BETWEEN sp.first_date AND sp.last_date
    JOIN hcal cl ON cl.date = sp.last_date
    LEFT JOIN hcal nx ON nx.n = cl.n + 1
    WHERE q.pk = 'reference' AND q.ps > 0 AND q.so > 0 AND q.pc > 0 AND q.base > 0
      AND s.sec_type IN ({kinds})),
hk AS (
    SELECT CAST(base_price_tol_rel AS DOUBLE) AS base_tol,
           CAST(krx_share_change_tol AS DOUBLE) AS share_tol,
           CAST(halt_delist_window_sessions AS INTEGER) AS halt_win,
           CAST(halt_share_integer_tol_rel AS DOUBLE) AS int_tol FROM _const),
halt AS (
    -- 폐지로 확인된 행(또는 선언)은 confirmed - 공개일은 폐지를 안 날. 아니면 창이 지난 다음 세션
    SELECT h.ticker, h.date, h.so / h.ps AS s,
           h.declared OR (h.end_reason = 'delisted' AND h.n_last - h.n <= hk.halt_win) AS confirmed,
           CASE WHEN h.declared OR (h.end_reason = 'delisted' AND h.n_last - h.n <= hk.halt_win)
                THEN h.known_date
                ELSE coalesce(wx.date, CAST((SELECT max(date) FROM hcal) + INTERVAL 1 DAY AS DATE))
           END AS known_date
    FROM (SELECT x.*, EXISTS (SELECT 1 FROM _declared_share_ratio d
                              WHERE d.ticker = x.ticker AND d.date = x.date) AS declared FROM hx x) h
    CROSS JOIN hk
    LEFT JOIN hcal wx ON wx.n = h.n + hk.halt_win + 1
    WHERE abs(h.so / h.ps - 1) > hk.share_tol
      AND NOT EXISTS (SELECT 1 FROM bpc b WHERE b.ticker = h.ticker AND b.date = h.date
                      AND NOT b.is_etf AND NOT b.span_start)
      AND ((abs(h.base / h.pc - 1) <= hk.base_tol
            AND abs(greatest(h.so, h.ps) / round(greatest(h.so, h.ps) / least(h.so, h.ps))
                    - least(h.so, h.ps))
                <= greatest(1, greatest(h.so, h.ps) / round(greatest(h.so, h.ps) / least(h.so, h.ps))
                               * hk.int_tol)
            AND round(greatest(h.so, h.ps) / least(h.so, h.ps)) >= 2)
           OR h.declared))"""
# 후보 중 원천이 실제로 쓰는 것(비ETF · 구간 첫날 아님)
_BP_IN_SCOPE = "NOT b.is_etf AND NOT b.span_start"
# EG3-P04 허용오차 — baseline 상수가 아니라 **산출 정밀도** 다: price_factor = 1/ratio 를 DOUBLE 로
# 두므로 곱은 1 ± 몇 ulp 다(실측 max |1/x·x − 1| = 1.1e-16, x ∈ [1, 1e5]). 1e-12 는 그 1e4 배
# 여유이고 계수 방향 오류(역수·제곱)는 1e-12 로는 절대 못 숨긴다.
FACTOR_PRODUCT_TOL = 1e-12
# EG8-P03 중앙값 창(전·후 세션 수, GATES §1 EG8 M03 의 20). 임계가 아니라 측정 방법의 일부라 코드
# 상수다. 아래 둘은 **기록형 보고 구간**(판정축 아님): 이벤트 거래량 비 > 10 건수 ·
# |조정수익률| > 0.30(일반 세션 가격제한폭 — 거래 재개 첫날은 제한폭이 없어 판정에 못 쓴다) 건수.
VOLUME_MEDIAN_WINDOW = 20
VOLUME_RATIO_REPORT_BAND = 10.0
RETURN_REPORT_LIMIT = 0.30
JUMP_SAMPLE_ROWS = 20

# ⑤ 가격 전용 계수(e1.26.0, N-32 ②·N-33) — 정의는 `sql/adj_factor.sql` 머리말 ⑤ 블록.
# `price_resolution` 폐쇄 어휘. 'factor' ⇔ factor_ok, 'price_only' = 계수 행(그날 기준가 ÷ 직전 행
# 종가를 `price_only_factor` 에 싣는 유일한 행). 나머지 셋은 계수 1 의 not-ok 행이 가격 축에서
# 해소됐다는 표식(같은 단위 · C-05 원안 정상 사건의 중복본(형제 ok·창 안 ok 적용일·ok 접힘일) ·
# 근처 단위), 'unresolved' 만 가격 축 미해결이다.
PRICE_RESOLUTION_VOCAB: tuple[str, ...] = ("factor", "price_only", "price_only_dup",
                                           "factor_near", "price_only_near", "unresolved")
PRICE_ONLY_RESOLUTION = "price_only"
PRICE_UNRESOLVED = "unresolved"
# ② 계수를 실을 수 있는 행의 사유(apply_basis='krx_base_price' 와 함께) — KRX 기준가가 정한 세션의
# 정상 아닌 행.
PRICE_ONLY_SOURCES: tuple[str, ...] = ("krx_base_inconsistent", "unknown_price_only")
# ④ D6-1 대상 종류 = 주식 계열. fund·ship_fund·reit 는 분배·배당락 반복 하락(추정)이라 접으면
# adj_close 가 분배 재투자 축이 된다. SQL `po_kind` 의 문자열 목록과 같아야 한다(테스트가 묶는다).
PRICE_ONLY_SEC_TYPES: tuple[str, ...] = ("common", "preferred", "spac", "foreign", "dr")
# ⑥ 게이트 재계산 CTE 의 종류 자리를 채운 판(SQL `po_kind` 와 같은 목록)
_HALT_SHARE_SQL = _HALT_SHARE_CTE.replace(
    "{kinds}", ", ".join(f"'{t}'" for t in PRICE_ONLY_SEC_TYPES))
# ⑧ 배정비가 계단 뒤에만 맞은 단위의 게이트 쪽 독립 재계산(`sql/adj_factor.sql` rx · rxs · rxr · rxm ·
# rxb 의 known 이 NULL 인 갈래와 같은 정의를 따로 적는다, 재검토 12-28). 근거가 bonus_notice ·
# bonus_rights_notice 인 계수 행 가운데 창 안 배정비 판이 계단과 맞았는데 맞은 판이 모두 그 계단 날 뒤에
# 공개된 단위(bonus_notice 는 계단 하나가 B 와 맞으면 계단 날에 알아서 빠진다). 열: ticker · d(적용일).
# `{v}` 는 산출 뷰다
_RECEIVED_LATE_CTE = """
rlk AS (SELECT CAST(received_step_window_sessions AS INTEGER) AS rcv_win,
               CAST(received_notice_window_days AS INTEGER) AS rcv_days,
               CAST(received_effect_tol_rel AS DOUBLE) AS rcv_rel,
               CAST(received_tol_abs AS DOUBLE) AS rcv_abs,
               CAST(krx_share_change_tol AS DOUBLE) AS share_tol FROM _const),
rlc AS (SELECT date, row_number() OVER (ORDER BY date) AS n FROM trading_calendar),
rlx AS (
    SELECT r.ticker, r.apply_date AS d, c.n, r.shares_received_basis AS basis,
           1 / r.price_only_factor AS b,
           greatest(k.rcv_abs, k.rcv_rel * abs(1 / r.price_only_factor - 1)) AS tol
    FROM {v} r CROSS JOIN rlk k
    JOIN rlc c ON c.date = r.apply_date
    WHERE r.shares_received_basis IN ('bonus_notice', 'bonus_rights_notice')
      AND r.price_only_factor > 0),
rls AS (
    SELECT x.ticker, c.n, x.date, x.so / x.ps AS s
    FROM (SELECT p.ticker, p.date, p.shares_out AS so,
                 lag(p.shares_out) OVER (PARTITION BY p.ticker ORDER BY p.date) AS ps
          FROM price_daily p
          WHERE p.basis = 'krx' AND p.ticker IN (SELECT ticker FROM rlx)) x
    JOIN rlc c ON c.date = x.date
    CROSS JOIN rlk k
    WHERE x.ps > 0 AND x.so > 0 AND abs(x.so / x.ps - 1) > k.share_tol),
rlm AS (
    SELECT x.ticker, x.d, any_value(x.basis) AS basis,
           coalesce(bool_or(abs(s.s - x.b) <= x.tol), FALSE) AS step_hit,
           coalesce(bool_or(abs(e.ratio / s.s - x.b) <= x.tol), FALSE) AS ratio_hit,
           coalesce(bool_or(abs(e.ratio / s.s - x.b) <= x.tol AND e.announce_date <= s.date),
                    FALSE) AS ratio_ontime
    FROM rlx x CROSS JOIN rlk k
    JOIN rls s ON s.ticker = x.ticker AND s.n BETWEEN x.n AND x.n + k.rcv_win
    LEFT JOIN corp_event e ON e.ticker = x.ticker AND e.event_type = 'bonus' AND e.ratio > 0
     AND e.effective_date BETWEEN x.d - k.rcv_days AND x.d + k.rcv_days
    GROUP BY x.ticker, x.d),
received_late AS (
    SELECT ticker, d FROM rlm
    WHERE ratio_hit AND NOT ratio_ontime AND (basis = 'bonus_rights_notice' OR NOT step_hit))"""
# D6-3 factor_near 갈래 판정 축 — 억제 중복본은 (가) 형제 ok 로만, (나)(다) 에서 빼는 사유(그 행
# 자체가 기준가 근거인 ② 사유 · 시총 불변이 아닌 유상감자). `sql/adj_factor.sql` 최종 CASE 와 같다.
SUPPRESSED_SOURCES: tuple[str, ...] = ("near_dup_suppressed", "same_day_suppressed")
FACTOR_NEAR_EXCLUDED_SOURCES: tuple[str, ...] = (*PRICE_ONLY_SOURCES, "capred_paid")
# 기록형 r 분포 보고 구간 |r − 1| (플랜 실측 ≤ 5% 838 · > 30% 610) — 판정축 아님.
PRICE_ONLY_R_SMALL, PRICE_ONLY_R_LARGE = 0.05, 0.30
# D6-5: EG8-P02(|수정수익률| ≤ adj_return_jump_max) 를 계수 행에도 같은 상수로 폐기형으로 건다 —
# 10-09 6-5 서버 재연(운영 입력 D=20261008) 초과 0(최대 0.300) → 폐기형(D6-5, N-33). False 로
# 되돌리면 기록형(metrics 만)으로 돌아간다.
PRICE_ONLY_JUMP_GATE = True

# ── K1-6a not-ok 행 묶음(기록형, v3 컷오버 트랙 K1-6a · e1.29.0) — 정의·처리 규칙은 EQUITY_GATES §14 ──
# not-ok 행마다 배타·완전한 묶음 하나(`not_ok_bucket_sql` 의 CASE 순서). factor_source 는 보지 않는다 —
# 새 사유 어휘(E-1 no_base_price_evidence 등)도 같은 술어로 간다.
#   가격 축 해소 4갈래 = price_resolution 그대로(⑤ 가 수정종가를 이었다)
#   unresolved_excluded_kind  : ① 미해결 ∧ D6-1 제외 종류(fund·ship_fund·reit) — 설계상 제외
#   unresolved_no_bar_after   : ② 미해결 ∧ 주식 계열 ∧ no_bar_after_apply — 가격 축 영향 없음
#   unresolved_jump           : ④ 미해결 ∧ 주식 계열 ∧ 바 있음 ∧ 적용일 ±ADJ_JUMP_NEIGHBOR_SESSIONS 세션
#                               안 원종가 수익률(행 대 행, KRX 확정 행)이 그 행 날짜의 가격제한폭 밖
#   unresolved_within_limit   : ③ 그 밖의 주식 계열 미해결(인접 가격 행이 없는 경우 포함 — 수는 따로)
#   unclassified              : 위 어디에도 안 맞음(종류 etf·other·NULL · 적용일 캘린더 밖 · 표식 어휘
#                               밖). 0 이 정상이고 기록형이라 판정은 안 바꾼다
PRICE_RESOLVED_BRANCHES: tuple[str, ...] = tuple(
    v for v in PRICE_RESOLUTION_VOCAB if v not in ("factor", PRICE_UNRESOLVED))
UNRESOLVED_BUCKETS: tuple[str, ...] = ("unresolved_excluded_kind", "unresolved_no_bar_after",
                                       "unresolved_within_limit", "unresolved_jump")
NOT_OK_UNCLASSIFIED = "unclassified"
NOT_OK_BUCKET_VOCAB: tuple[str, ...] = (*PRICE_RESOLVED_BRANCHES, *UNRESOLVED_BUCKETS,
                                        NOT_OK_UNCLASSIFIED)
# D6-1 제외 종류 — 주식 계열(PRICE_ONLY_SEC_TYPES)과 겹치지 않고, 둘 밖(etf·other)은 unclassified
PRICE_ONLY_EXCLUDED_SEC_TYPES: tuple[str, ...] = ("fund", "ship_fund", "reit")
# KRX 일반 세션 가격제한폭(수익률이 난 행 날짜 기준)과 '인접' 세션 폭 — fi `factor_inputs.queries` 의
# 같은 이름 상수(H1-4 adj_jump_ok)와 값이 같아야 한다(테스트가 묶는다). fi queries 가 이 모듈을
# import 하므로 equity 쪽에서 fi 를 읽으면 순환이다 — 단일 정본으로 합치는 것은 fi 판본을 올리는
# 다음 fi PR 몫(EQUITY_GATES §14 후속).
PRICE_LIMIT_CHANGE_DATE = "2015-06-15"
PRICE_LIMIT_BEFORE, PRICE_LIMIT_AFTER = 0.15, 0.30
PRICE_LIMIT_EPS = 1e-9
ADJ_JUMP_NEIGHBOR_SESSIONS = 6


def not_ok_bucket_sql(adj: str = "adj_factor") -> str:
    """K1-6a 묶음 분류의 정본 SQL — `adj`(adj_factor 산출 뷰·표)의 not-ok 행마다 한 행.

    읽는 것: `adj` · `price_daily`(ticker·date·close·basis) · `security`(ticker·sec_type) ·
    `trading_calendar`(date). 열: event_id · ticker · apply_date · factor_source · price_resolution ·
    sec_type · no_bar_after_apply · n_adjacent_returns(창 안 수익률 행 수) · max_adjacent_abs_return ·
    bucket. EG3_adj_factor 기록형 지표와 서버 재판정(`python -m equity … gate adj_factor`)이 이것을 쓴다.
    """
    po = _vocab_sql(PRICE_RESOLVED_BRANCHES)
    exc, inc = _vocab_sql(PRICE_ONLY_EXCLUDED_SEC_TYPES), _vocab_sql(PRICE_ONLY_SEC_TYPES)
    w = ADJ_JUMP_NEIGHBOR_SESSIONS
    return f"""
        WITH cal AS (SELECT date, row_number() OVER (ORDER BY date) AS n FROM trading_calendar),
             nk AS (
          SELECT a.event_id, a.ticker, a.apply_date, a.factor_source, a.price_resolution,
                 a.no_bar_after_apply, s.sec_type, c.n AS n_apply
          FROM {adj} a
          LEFT JOIN security s ON s.ticker = a.ticker
          LEFT JOIN cal c ON c.date = a.apply_date
          WHERE NOT a.factor_ok),
             ret AS (
          -- 원종가 행 대 행 수익률(참고가 행 포함) — 저녁 잠정 T 행(basis evening)은 뺀다
          SELECT r.ticker, c.n, abs(r.close / r.prev_close - 1) AS abs_ret,
                 CASE WHEN r.date < DATE '{PRICE_LIMIT_CHANGE_DATE}' THEN {PRICE_LIMIT_BEFORE!r}
                      ELSE {PRICE_LIMIT_AFTER!r} END AS price_limit
          FROM (SELECT ticker, date, close,
                       lag(close) OVER (PARTITION BY ticker ORDER BY date) AS prev_close
                FROM price_daily
                WHERE basis = '{PRICE_BASIS_KRX}'
                  AND ticker IN (SELECT ticker FROM nk
                                 WHERE price_resolution = '{PRICE_UNRESOLVED}')) r
          JOIN cal c ON c.date = r.date
          WHERE r.prev_close > 0),
             adj_ret AS (
          SELECT k.event_id, count(r.n) AS n_adjacent_returns,
                 max(r.abs_ret) AS max_adjacent_abs_return,
                 coalesce(bool_or(r.abs_ret > r.price_limit + {PRICE_LIMIT_EPS!r}), FALSE) AS jump
          FROM nk k
          LEFT JOIN ret r ON r.ticker = k.ticker AND r.n BETWEEN k.n_apply - {w} AND k.n_apply + {w}
          WHERE k.price_resolution = '{PRICE_UNRESOLVED}'
          GROUP BY k.event_id)
        SELECT k.event_id, k.ticker, k.apply_date, k.factor_source, k.price_resolution, k.sec_type,
               k.no_bar_after_apply, j.n_adjacent_returns, j.max_adjacent_abs_return,
               CASE WHEN k.price_resolution IN ({po})                THEN k.price_resolution
                    WHEN k.price_resolution IS DISTINCT FROM '{PRICE_UNRESOLVED}'
                                                                     THEN '{NOT_OK_UNCLASSIFIED}'
                    WHEN k.sec_type IN ({exc})                       THEN 'unresolved_excluded_kind'
                    WHEN k.sec_type IS NULL OR k.sec_type NOT IN ({inc})
                                                                     THEN '{NOT_OK_UNCLASSIFIED}'
                    WHEN k.no_bar_after_apply                        THEN 'unresolved_no_bar_after'
                    WHEN k.n_apply IS NULL                           THEN '{NOT_OK_UNCLASSIFIED}'
                    WHEN j.jump                                      THEN 'unresolved_jump'
                    ELSE 'unresolved_within_limit' END                AS bucket
        FROM nk k LEFT JOIN adj_ret j ON j.event_id = k.event_id"""


def _row(ctx: EquityGateContext, sql: str) -> tuple[object, ...]:
    row = ctx.con.execute(sql).fetchone()
    if row is None:
        raise RuntimeError(f"gate query returned no row: table={ctx.rule.name} sql={sql[:200]}")
    return row


def _n(ctx: EquityGateContext, sql: str) -> int:
    return int(str(_row(ctx, sql)[0]))


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _vocab_sql(values: tuple[str, ...]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


def _counts(ctx: EquityGateContext, column: str) -> dict[str, int]:
    return {str(r[0]): int(str(r[1])) for r in ctx.con.execute(
        f"SELECT {_q(column)}, count(*) FROM {_q(ctx.out_view)} GROUP BY 1 ORDER BY 1").fetchall()}


def _result(name: str, checks: dict[str, int], metrics: dict[str, object],
            detail_ok: str) -> GateResult:
    bad = {k: v for k, v in checks.items() if v}
    merged: dict[str, object] = {**checks, **metrics}
    if not bad:
        return GateResult(name, GateStatus.PASS, detail_ok, merged)
    return GateResult(name, GateStatus.FAIL, "; ".join(f"{k}={v}" for k, v in sorted(bad.items())),
                      merged)


def _const_or_none(ctx: EquityGateContext, table: str, metric: str) -> float | None:
    v = ctx.baseline.get(table, metric)
    return None if v is None else float(str(v))


# ── EG3_adj_factor ───────────────────────────────────────────────────────────

def eg3_adj_factor(ctx: EquityGateContext) -> GateResult:
    """EG3-P04·P07·P13 + 계수·apply_date 불변식 + available_date 독립 재계산 + corp_event 정합
    + S06-2 기준가 원천 불변식(ok 기준가 행의 계수 = price_daily 기준가/직전 행 close 독립 재계산 ·
    unknown_krx 의 share_factor = 같은 날 주식수 비 · unknown_price_only 는 ok 0 · ETF·구간 첫날
    아님 · 같은 날 이중 ok 없음) + 후보 분류 (a)(b)(c)(d) 기록."""
    v = _q(ctx.out_view)
    krx, krx_sh = KRX_BASE_APPLY_BASIS, KRX_SHARES_APPLY_BASIS
    # EG3-P04 허용오차: corp_event ratio 행은 산출 정밀도(FACTOR_PRODUCT_TOL), 기준가 원천 행은
    # baseline
    # `factor_product_tol_base`(기준가 비율 × 주식수 비 — 호가단위 반올림·자기주식 신주 미배정 등
    # KRX 산식 잔여).
    prod_tol = _const_or_none(ctx, ctx.rule.name, "factor_product_tol_base")
    tol_expr = (f"CASE WHEN apply_basis = '{krx}' THEN {prod_tol!r} ELSE {FACTOR_PRODUCT_TOL!r} END"
                if prod_tol is not None else repr(FACTOR_PRODUCT_TOL))
    (n_src_vocab, n_basis_vocab, n_type_vocab, n_ticker_bad, n_product_off, n_not_ok_ne_one,
     n_ok_source, n_ok_basis_bad, n_unmatched_mismatch, n_avail_null, n_basis, n_apply_null,
     max_dev) = _row(ctx, f"""
        SELECT
          (SELECT count(*) FROM {v} WHERE factor_source IS NULL
             OR factor_source NOT IN ({_vocab_sql(FACTOR_SOURCE_VOCAB)})),
          (SELECT count(*) FROM {v} WHERE apply_basis IS NULL
             OR apply_basis NOT IN ({_vocab_sql(APPLY_BASIS_VOCAB)})),
          (SELECT count(*) FROM {v} WHERE event_type IS NULL
             OR event_type NOT IN ({_vocab_sql(EVENT_TYPE_VOCAB)})),
          (SELECT count(*) FROM {v} WHERE ticker IS NULL OR typeof(ticker) <> 'VARCHAR'
             OR length(ticker) <> {TICKER_LEN}),
          (SELECT count(*) FROM {v} WHERE factor_ok
             AND (price_factor IS NULL OR share_factor IS NULL
                  OR abs(price_factor * share_factor - 1) > {tol_expr})),
          (SELECT count(*) FROM {v} WHERE NOT factor_ok
             AND (price_factor IS DISTINCT FROM 1 OR share_factor IS DISTINCT FROM 1)),
          (SELECT count(*) FROM {v}
             WHERE factor_ok IS DISTINCT FROM (factor_source = '{OK_FACTOR_SOURCE}')),
          (SELECT count(*) FROM {v} WHERE factor_ok
             AND apply_basis NOT IN ({_vocab_sql(OK_APPLY_BASIS)})),
          (SELECT count(*) FROM {v}
             WHERE (factor_source IN ({_vocab_sql(UNMATCHED_FACTOR_SOURCES)}))
                   IS DISTINCT FROM (apply_basis = 'unmatched')),
          (SELECT count(*) FROM {v} WHERE available_date IS NULL),
          (SELECT count(*) FROM {v} WHERE available_basis IS DISTINCT FROM 'derived'),
          (SELECT count(*) FROM {v} WHERE apply_date IS NULL),
          (SELECT coalesce(max(abs(price_factor * share_factor - 1)), 0) FROM {v}
             WHERE factor_ok)""")
    # corp_event · 캘린더 정합 — 키·속성·ratio · 명목 세션 · apply 창 · available 재계산.
    lookback = _const_or_none(ctx, ctx.rule.name, "price_match_lookback_sessions")
    window = _const_or_none(ctx, ctx.rule.name, "price_match_window_sessions")
    base_win = _const_or_none(ctx, ctx.rule.name, "base_match_window_sessions")
    # 창 검사: 개별(nominal·price_matched·unmatched)은 자기 명목 세션 창, 복합 성분(combined)은
    # **성분 창** [min(명목) − lookback, max(명목) + window] — 성분 = 같은 티커·같은 apply_date 의
    # combined 행(서버 3차: 멤버 명목일이 떨어진 성분의 공통 apply_date 가 멤버 자기 창 밖이라
    # FAIL 했다). S06-2 기준가 교체 행(krx_base_price, corp_event 있음)은 같은 (ticker, apply_date)
    # 단위 창에 ± base_match_window_sessions 를 더한다(교체 전 apply_date 가 창 안이고 기준가는 그
    # ± base_win 안). 기준가 신규 행은 effective = apply 라 거리 0.
    base_win_expr = (f"(CASE WHEN apply_basis = '{krx}' THEN {int(base_win)} ELSE 0 END)"
                     if base_win is not None else "0")
    win_sql = ("count(*) FILTER (WHERE n_apply IS NOT NULL AND n_lo IS NOT NULL AND "
               f"(n_apply < n_lo - {int(lookback)} - {base_win_expr} "
               f"OR n_apply > n_hi + {int(window)} + {base_win_expr}))"
               if lookback is not None and window is not None else "NULL")
    mvp_types = _vocab_sql(FACTOR_BEARING_EVENTS)
    krx_types = _vocab_sql(KRX_BASE_EVENT_TYPES)
    (n_event_mismatch, n_share_ne_ratio, n_avail_mismatch, n_avail_before_announce,
     n_apply_off_cal, n_nominal_ne, n_apply_outside, max_off, max_off_ind, max_off_comb,
     n_off_pos, med_off, n_krx_new_bad, n_price_only_ok, krx_sf_dev_max) = _row(ctx, f"""
        WITH cal AS (SELECT date, row_number() OVER (ORDER BY date) AS n FROM trading_calendar),
             j0 AS (
          SELECT a.*, e.event_id AS e_id, e.ticker AS e_ticker, e.effective_date AS e_eff,
                 e.event_type AS e_type, e.announce_date AS e_ann, e.corp_code AS e_corp, e.ratio,
                 ca.n AS n_apply,
                 (SELECT min(c.n) FROM cal c WHERE c.date >= a.effective_date) AS n_nom,
                 (SELECT c.date FROM cal c WHERE c.n = ca.n + 1) AS next_session,
                 -- ⑥ 행의 공개일 = 적용일이 든 구간 마지막 날의 다음 세션(폐지를 안 날)
                 (SELECT nx.date FROM security_span sp
                    JOIN cal cl ON cl.date = sp.last_date JOIN cal nx ON nx.n = cl.n + 1
                   WHERE sp.ticker = a.ticker
                     AND a.apply_date BETWEEN sp.first_date AND sp.last_date) AS halt_known,
                 -- 폐지로 확인되지 않은 ⑥ 행의 공개일 = 재개 뒤 창이 지난 다음 세션(캘린더 밖이면 끝 다음 날)
                 coalesce((SELECT c.date FROM cal c
                            WHERE c.n = ca.n + (SELECT CAST(halt_delist_window_sessions AS INTEGER)
                                                FROM _const) + 1),
                          CAST((SELECT max(c.date) FROM cal c) + INTERVAL 1 DAY AS DATE)) AS halt_window_end
          FROM {v} a
          LEFT JOIN corp_event e ON e.event_id = a.event_id
          LEFT JOIN cal ca ON ca.date = a.apply_date),
             j AS (
          SELECT j0.*,
                 CASE WHEN apply_basis IN ('price_matched_combined', '{krx}')
                      THEN min(n_nom) OVER (PARTITION BY ticker, apply_date, apply_basis)
                      ELSE n_nom END AS n_lo,
                 CASE WHEN apply_basis IN ('price_matched_combined', '{krx}')
                      THEN max(n_nom) OVER (PARTITION BY ticker, apply_date, apply_basis)
                      ELSE n_nom END AS n_hi
          FROM j0)
        SELECT
          count(*) FILTER (WHERE event_type IN ({mvp_types})
                             AND (e_id IS NULL OR ticker IS DISTINCT FROM e_ticker
                              OR effective_date IS DISTINCT FROM e_eff
                              OR event_type IS DISTINCT FROM e_type
                              OR announce_date IS DISTINCT FROM e_ann
                              OR corp_code IS DISTINCT FROM e_corp)),
          count(*) FILTER (WHERE factor_ok AND apply_basis NOT IN ('{krx}', '{krx_sh}')
                             AND share_factor IS DISTINCT FROM ratio),
          count(*) FILTER (WHERE available_date IS DISTINCT FROM
                                 CASE WHEN apply_basis = '{krx_sh}' AND factor_ok THEN halt_known
                                      WHEN apply_basis = '{krx_sh}' THEN halt_window_end
                                      WHEN factor_ok AND apply_basis = '{krx}'
                                      THEN least(e_ann, apply_date)
                                      WHEN price_resolution = '{PRICE_ONLY_RESOLUTION}'
                                      THEN least(e_ann, apply_date)
                                      ELSE coalesce(least(e_ann, next_session), apply_date)
                                 END),
          count(*) FILTER (WHERE available_date < e_ann),
          count(*) FILTER (WHERE n_apply IS NULL),
          count(*) FILTER (WHERE apply_basis = 'nominal' AND n_apply IS DISTINCT FROM n_nom),
          {win_sql},
          coalesce(max(n_apply - n_nom) FILTER (WHERE factor_ok), 0),
          coalesce(max(n_apply - n_nom) FILTER (WHERE factor_ok
                     AND apply_basis IN ('nominal', 'price_matched')), 0),
          coalesce(max(n_apply - n_nom) FILTER (WHERE factor_ok
                     AND apply_basis = 'price_matched_combined'), 0),
          count(*) FILTER (WHERE factor_ok AND n_apply <> n_nom),
          coalesce(median(n_apply - n_nom) FILTER (WHERE factor_ok AND n_apply <> n_nom), 0),
          count(*) FILTER (WHERE event_type IN ({krx_types}) AND apply_basis <> '{krx_sh}'
                             AND (e_id IS NOT NULL OR apply_basis <> '{krx}'
                              OR effective_date IS DISTINCT FROM apply_date
                              OR announce_date IS DISTINCT FROM apply_date
                              OR event_id IS DISTINCT FROM ticker || '{KRX_BASE_EVENT_ID_INFIX}'
                                 || CAST(apply_date AS VARCHAR))),
          count(*) FILTER (WHERE event_type = 'unknown_price_only' AND factor_ok),
          coalesce(max(abs(share_factor / ratio - 1)) FILTER (WHERE factor_ok
                     AND apply_basis = '{krx}' AND ratio IS NOT NULL), 0)
        FROM j""")
    # 복합 성분은 같은 apply_date · 개별 매칭 ok 2건이 같은 apply_date 를 나눠 갖지 않는다
    n_combined_inconsistent = _n(ctx, f"""
        WITH cal AS (SELECT date, row_number() OVER (ORDER BY date) AS n FROM trading_calendar),
             c AS (SELECT a.*,
                          (SELECT min(x.n) FROM cal x WHERE x.date >= a.effective_date) AS n_nom
                   FROM {v} a WHERE apply_basis = 'price_matched_combined')
        SELECT count(*) FROM c a JOIN c b ON b.ticker = a.ticker AND a.event_id < b.event_id
        WHERE abs(a.n_nom - b.n_nom) <= {int(window) if window is not None else 0}
          AND a.apply_date <> b.apply_date""") if window is not None else 0
    n_same_day_individual = _n(ctx, f"""
        SELECT count(*) FROM {v} a JOIN {v} b
          ON b.ticker = a.ticker AND b.apply_date = a.apply_date AND a.event_id < b.event_id
        WHERE a.factor_ok AND b.factor_ok
          AND a.apply_basis IN ('nominal', 'price_matched')
          AND b.apply_basis IN ('nominal', 'price_matched')""")
    near_dup = ctx.baseline.get("corp_event", "near_dup_window_days")
    checks: dict[str, int] = {
        "n_factor_source_outside_vocab": int(str(n_src_vocab)),
        "n_apply_basis_outside_vocab": int(str(n_basis_vocab)),
        "n_event_type_outside_factor_bearing": int(str(n_type_vocab)),
        "n_ticker_bad_width": int(str(n_ticker_bad)),
        "n_ok_product_off_one": int(str(n_product_off)),           # EG3-P04
        "n_not_ok_factor_ne_one": int(str(n_not_ok_ne_one)),
        "n_ok_source_mismatch": int(str(n_ok_source)),
        "n_ok_factor_one": _n(ctx, f"SELECT count(*) FROM {v} WHERE factor_ok "
                                   "AND share_factor = 1"),
        "n_ok_apply_basis_bad": int(str(n_ok_basis_bad)),
        "n_unmatched_source_mismatch": int(str(n_unmatched_mismatch)),
        "n_available_null": int(str(n_avail_null)),
        "n_basis_not_derived": int(str(n_basis)),
        "n_apply_date_null": int(str(n_apply_null)),
        "n_apply_off_calendar": int(str(n_apply_off_cal)),
        "n_nominal_apply_ne_nominal_session": int(str(n_nominal_ne)),
        "n_corp_event_mismatch": int(str(n_event_mismatch)),
        "n_ok_share_factor_ne_ratio": int(str(n_share_ne_ratio)),
        "n_available_mismatch": int(str(n_avail_mismatch)),        # EG2-P02 대체
        "n_combined_apply_inconsistent": n_combined_inconsistent,
        "n_ok_same_apply_date_individual": n_same_day_individual,
    }
    if n_apply_outside is not None:
        checks["n_apply_outside_window"] = int(str(n_apply_outside))
    if near_dup is not None:
        # 교차 원천 근접 쌍(S05 EG3_corp_event.n_near_dup_cross_source 와 같은 축)이 둘 다 ok 면
        # 이중 곱
        checks["n_near_dup_both_ok"] = _n(ctx, f"""
            SELECT count(*) FROM {v} a JOIN {v} b
              ON b.ticker = a.ticker AND b.event_type = a.event_type AND a.event_id < b.event_id
            JOIN corp_event ea ON ea.event_id = a.event_id
            JOIN corp_event eb ON eb.event_id = b.event_id
            WHERE ea.source <> eb.source
              AND abs(date_diff('day', a.effective_date, b.effective_date))
                  <= {int(str(near_dup))}
              AND a.factor_ok AND b.factor_ok""")
    by_source = _counts(ctx, "factor_source")
    by_basis = _counts(ctx, "apply_basis")
    by_type = _counts(ctx, "event_type")
    basis_by_type = {f"{r[0]}:{r[1]}": int(str(r[2])) for r in ctx.con.execute(
        f"SELECT event_type, apply_basis, count(*) FROM {v} WHERE factor_ok "
        "GROUP BY 1, 2 ORDER BY 1, 2").fetchall()}
    tol_abs = _const_or_none(ctx, ctx.rule.name, "price_match_tol_abs")
    n_small_nominal = (_n(ctx, f"""
        SELECT count(*) FROM {v} WHERE factor_ok AND apply_basis = 'nominal'
          AND abs(least(price_factor, share_factor) - 1) <= {tol_abs!r}""")
        if tol_abs is not None else None)
    # no_price_match 중 창 안에 가격 행이 아예 없는 사건(상장폐지 기간 등) — 매칭 실패가 아니라
    # 가격 부재
    n_unmatched_no_price = _n(ctx, f"""
        WITH cal AS (SELECT date, row_number() OVER (ORDER BY date) AS n FROM trading_calendar),
             u AS (SELECT a.ticker, a.event_id,
                          (SELECT min(x.n) FROM cal x WHERE x.date >= a.effective_date) AS n_nom
                   FROM {v} a WHERE factor_source = 'no_price_match')
        SELECT count(*) FROM u
        WHERE NOT EXISTS (
          SELECT 1 FROM price_daily p JOIN cal c ON c.date = p.date
          WHERE p.ticker = u.ticker
            AND c.n BETWEEN u.n_nom - {int(lookback) if lookback is not None else 0}
                        AND u.n_nom + {int(window) if window is not None else 0})""")
    # ── S06-2 기준가 원천 — price_daily 에서 후보를 독립 재계산해 산출과 대조 ──
    # ok 기준가 행의 계수 = 그날 기준가 / 직전 행 close(성분은 같은 (ticker, apply_date) 곱) · ok
    # unknown_krx
    # 행의 share_factor = 같은 날 주식수 비 · 기준가 행은 ETF·구간 첫날이 아님 · ok unknown_krx 행은
    # 같은 날
    # 다른 ok 행과 겹치지 않음(이중 적용) · 후보 분류 건수(a)(b)(c)(d) · 기준가 사건 없는 ok 사건
    # 수.
    bp_base_win = int(base_win) if base_win is not None else 0
    (n_krx_pf_mismatch, n_unknown_krx_share_bad, n_krx_out_of_scope, n_unknown_krx_shared,
     n_bp_candidates, n_bp_etf, n_bp_span_start, n_bp_consumed, n_bp_rediscovery,
     n_bp_share_change, n_bp_price_only, n_ok_no_bp) = _row(ctx, f"""
        WITH cal AS (SELECT date, row_number() OVER (ORDER BY date) AS n FROM trading_calendar),
             {_BASE_PRICE_CANDIDATES_CTE},
             grp AS (
          SELECT ticker, apply_date, product(price_factor) AS pf_prod,
                 bool_or(event_type IN ({mvp_types})) AS has_event
          FROM {v} WHERE factor_ok AND apply_basis = '{krx}' GROUP BY ticker, apply_date),
             krx_rows AS (
          SELECT a.ticker, a.apply_date, a.event_id, a.event_type, a.factor_ok, a.share_factor,
                 b.r, b.share_ratio, b.is_etf, b.span_start
          FROM {v} a LEFT JOIN bpc b ON b.ticker = a.ticker AND b.date = a.apply_date
          WHERE a.apply_basis = '{krx}'),
             consumed AS (
          SELECT DISTINCT ticker, apply_date AS date FROM {v}
          WHERE apply_basis = '{krx}' AND event_type IN ({mvp_types})),
             scope AS (SELECT b.* FROM bpc b WHERE {_BP_IN_SCOPE}),
             free AS (SELECT s.* FROM scope s
                      WHERE NOT EXISTS (SELECT 1 FROM consumed c
                                        WHERE c.ticker = s.ticker AND c.date = s.date)),
             ok_ev AS (
          SELECT a.ticker, ca.n FROM {v} a JOIN cal ca ON ca.date = a.apply_date
          WHERE a.factor_ok AND a.apply_basis <> '{krx}')
        SELECT
          (SELECT count(*) FROM grp g
             LEFT JOIN bpc b ON b.ticker = g.ticker AND b.date = g.apply_date
            WHERE b.r IS NULL OR abs(g.pf_prod / b.r - 1) > {FACTOR_PRODUCT_TOL!r}),
          (SELECT count(*) FROM krx_rows
            WHERE factor_ok AND event_type = 'unknown_krx'
              AND (share_ratio IS NULL OR share_factor IS DISTINCT FROM share_ratio)),
          (SELECT count(*) FROM krx_rows WHERE r IS NULL OR is_etf OR span_start),
          (SELECT count(*) FROM krx_rows k
            WHERE k.factor_ok AND k.event_type = 'unknown_krx'
              AND EXISTS (SELECT 1 FROM {v} o WHERE o.factor_ok AND o.ticker = k.ticker
                          AND o.apply_date = k.apply_date AND o.event_id <> k.event_id)),
          (SELECT count(*) FROM scope),
          (SELECT count(*) FROM bpc b WHERE b.is_etf),
          (SELECT count(*) FROM bpc b WHERE NOT b.is_etf AND b.span_start),
          (SELECT count(*) FROM consumed),
          (SELECT count(*) FROM free WHERE share_ratio IS NULL AND prev_kind = 'reference'),
          (SELECT count(*) FROM free WHERE share_ratio IS NOT NULL),
          (SELECT count(*) FROM free
            WHERE share_ratio IS NULL AND prev_kind IS DISTINCT FROM 'reference'),
          (SELECT count(*) FROM ok_ev o
            WHERE NOT EXISTS (SELECT 1 FROM scope s JOIN cal c ON c.date = s.date
                              WHERE s.ticker = o.ticker AND abs(c.n - o.n) <= {bp_base_win}))""")
    price_only_by_month = {str(r[0]): int(str(r[1])) for r in ctx.con.execute(f"""
        SELECT strftime(apply_date, '%Y-%m'), count(*) FROM {v}
        WHERE event_type = 'unknown_price_only' GROUP BY 1 ORDER BY 1""").fetchall()}
    by_type_source = {f"{r[0]}:{r[1]}": int(str(r[2])) for r in ctx.con.execute(f"""
        SELECT event_type, factor_source, count(*) FROM {v} WHERE apply_basis = '{krx}'
        GROUP BY 1, 2 ORDER BY 1, 2""").fetchall()}
    checks.update({
        "n_krx_new_row_invariant_bad": int(str(n_krx_new_bad)),
        "n_unknown_price_only_ok": int(str(n_price_only_ok)),
        "n_krx_price_factor_mismatch": int(str(n_krx_pf_mismatch)),
        "n_unknown_krx_ok_share_factor_bad": int(str(n_unknown_krx_share_bad)),
        "n_krx_row_out_of_scope": int(str(n_krx_out_of_scope)),
        "n_unknown_krx_shared_apply_date": int(str(n_unknown_krx_shared)),
    })
    po_checks, po_metrics = _price_only(ctx)
    checks.update(po_checks)
    hd_checks, hd_metrics = _halt_and_dps(ctx)
    checks.update(hd_checks)
    rv_checks, rv_metrics = _received(ctx)
    checks.update(rv_checks)
    rt_checks, rt_metrics = _rights(ctx)
    checks.update(rt_checks)
    metrics: dict[str, object] = {
        **po_metrics,
        **hd_metrics,
        **rv_metrics,
        **rt_metrics,
        **_not_ok_buckets(ctx),                 # K1-6a 기록형(판정 밖)
        # ── S06-2 기준가 원천 분류 (a)(b)(c)(d) ──
        "n_base_price_candidates": int(str(n_bp_candidates)),
        "n_base_price_etf_excluded": int(str(n_bp_etf)),
        "n_base_price_span_start_excluded": int(str(n_bp_span_start)),
        "n_base_price_replaced_units": int(str(n_bp_consumed)),                 # (a) 단위 수
        "n_krx_replaced_rows": sum(n for k, n in by_type_source.items()
                                   if k.split(":")[0] in FACTOR_BEARING_EVENTS),
        "n_unknown_krx": by_type.get("unknown_krx", 0),                          # (b) 행 수
        "n_unknown_krx_ok": by_type_source.get("unknown_krx:mktcap_neutral", 0),   # (b) ok
        "n_base_price_share_change_free": int(str(n_bp_share_change)),          # (b) 후보 수
        "n_base_price_rediscovery": int(str(n_bp_rediscovery)),                 # (c)
        "n_unknown_price_only": by_type.get("unknown_price_only", 0),           # (d)
        "n_base_price_only_free": int(str(n_bp_price_only)),
        "n_base_price_only_by_month": price_only_by_month,
        "n_krx_base_inconsistent": by_source.get("krx_base_inconsistent", 0),
        "n_krx_by_event_type_factor_source": by_type_source,
        "n_ok_without_base_price_event": int(str(n_ok_no_bp)),   # 폴백(사건 매칭)으로만 선 ok 행
        "krx_share_factor_ratio_dev_max": float(str(krx_sf_dev_max)),
        "base_match_window_sessions": base_win,
        "factor_product_tol_base": prod_tol,
        "base_price_tol_rel": _const_or_none(ctx, ctx.rule.name, "base_price_tol_rel"),
        "krx_share_change_tol": ctx.baseline.get("corp_event", "krx_share_change_tol"),
        "n_ok": _n(ctx, f"SELECT count(*) FROM {v} WHERE factor_ok"),
        "n_by_factor_source": by_source,
        "n_by_apply_basis": by_basis,
        "n_ok_by_event_type_apply_basis": basis_by_type,
        "n_by_event_type": by_type,
        "n_near_dup_suppressed": by_source.get("near_dup_suppressed", 0),
        "n_same_day_suppressed": by_source.get("same_day_suppressed", 0),
        "n_ratio_null": by_source.get("ratio_null", 0),
        "n_capred_paid": by_source.get("capred_paid", 0),
        "n_no_share_change": by_source.get("no_share_change", 0),
        "n_no_price_match": by_source.get("no_price_match", 0),
        "n_no_base_price_evidence": by_source.get("no_base_price_evidence", 0),   # E-1
        "n_no_price_match_no_price_rows": n_unmatched_no_price,
        "n_nominal_small_expected": n_small_nominal,
        "n_ok_apply_ne_nominal": int(str(n_off_pos)),
        "apply_offset_sessions_max": int(str(max_off)),                 # combined 포함 실측
        "apply_offset_sessions_max_individual": int(str(max_off_ind)),  # 자기 창 기준(≤ window)
        "apply_offset_sessions_max_combined": int(str(max_off_comb)),   # 성분 창 기준
        "apply_offset_sessions_median_nonzero": float(str(med_off)),
        "max_ok_product_dev": float(str(max_dev)),
        "n_available_before_announce": int(str(n_avail_before_announce)),
        "near_dup_window_days": near_dup,
        "price_match_lookback_sessions": lookback, "price_match_window_sessions": window,
        "price_match_tol_abs": tol_abs,
        "factor_product_tol": FACTOR_PRODUCT_TOL,
        "factor_source_vocab": list(FACTOR_SOURCE_VOCAB),
        "apply_basis_vocab": list(APPLY_BASIS_VOCAB),
        "factor_bearing_events": list(FACTOR_BEARING_EVENTS),
    }
    detail_ok = "계수·apply_date 불변식·어휘·available 재계산 성립"
    if rt_metrics["warn"]:
        detail_ok += (f" (warn: 유상 권리락 행 {rt_metrics['n_rights_previous']} -> "
                      f"{rt_metrics['n_rights']})")
    return _result("EG3_adj_factor", checks, metrics, detail_ok)


eg3_adj_factor.gate_name = "EG3_adj_factor"     # type: ignore[attr-defined]


def _halt_and_dps(ctx: EquityGateContext) -> tuple[dict[str, int], dict[str, object]]:
    """⑥ 정지 뒤 주식 수 변화 행 · ⑦ 주당 배당 축 불변식(폐기형) + 기록형(N-110, e1.46.0).

    ⑥ 은 게이트가 price_daily · security_span · 선언표에서 집합을 다시 세워(`_HALT_SHARE_CTE`) 산출의
    `krx_shares` 행과 (ticker, apply_date) · 주식 수 비를 대조한다. ⑦ 은 칸의 모양만 본다 - ok 행에는
    없다 · 배수가 있으면 날짜도 있다 · 배수 > 0 · 날짜 ≥ 적용일 · 단위 (ticker, apply_date) 마다 한 행 ·
    보통주(`corp_ticker.is_common`)만 · 빈칸(날짜만)은 분할 · 병합 행이나 ⑧ 받은 단위 가운데 맞은 배정비
    판이 모두 계단 뒤에 공개된 단위(게이트가 `_RECEIVED_LATE_CTE` 로 다시 세운다, 협업자 검토 · 재검토
    12-28)만. 우선주의 ⑧ 단위는 ⑦ 축 밖이라 두 칸이 모두 빈다.
    """
    v = _q(ctx.out_view)
    sh = KRX_SHARES_APPLY_BASIS
    (n_missing, n_extra, n_sf_bad, n_row_bad, n_rows, n_unconfirmed, n_declared) = _row(ctx, f"""
        WITH {_BASE_PRICE_CANDIDATES_CTE}, {_HALT_SHARE_SQL},
             got AS (SELECT * FROM {v} WHERE apply_basis = '{sh}')
        SELECT
          (SELECT count(*) FROM halt h WHERE NOT EXISTS (
             SELECT 1 FROM got g WHERE g.ticker = h.ticker AND g.apply_date = h.date)),
          (SELECT count(*) FROM got g WHERE NOT EXISTS (
             SELECT 1 FROM halt h WHERE g.ticker = h.ticker AND g.apply_date = h.date)),
          (SELECT count(*) FROM got g JOIN halt h ON g.ticker = h.ticker AND g.apply_date = h.date
            WHERE abs(g.share_factor / CASE WHEN h.confirmed THEN h.s ELSE 1 END - 1)
                  > {FACTOR_PRODUCT_TOL!r}),
          (SELECT count(*) FROM got g LEFT JOIN halt h ON g.ticker = h.ticker AND g.apply_date = h.date
            WHERE g.factor_ok IS DISTINCT FROM h.confirmed
               OR g.factor_source IS DISTINCT FROM CASE WHEN h.confirmed THEN '{OK_FACTOR_SOURCE}'
                                                        ELSE '{HALT_UNCONFIRMED_SOURCE}' END
               OR g.event_type IS DISTINCT FROM 'unknown_krx'
               OR g.effective_date IS DISTINCT FROM g.apply_date
               OR g.announce_date IS DISTINCT FROM g.apply_date
               OR g.event_id IS DISTINCT FROM g.ticker || '{KRX_SHARES_EVENT_ID_INFIX}'
                  || CAST(g.apply_date AS VARCHAR)),
          (SELECT count(*) FROM got),
          (SELECT count(*) FROM got WHERE NOT factor_ok),
          (SELECT count(*) FROM got g JOIN _declared_share_ratio d
             ON d.ticker = g.ticker AND d.date = g.apply_date)""")
    late = _RECEIVED_LATE_CTE.replace("{v}", v)
    (n_dps_on_ok, n_dps_no_date, n_dps_nonpos, n_dps_before_apply, n_dps_multi, n_dps_not_common,
     n_unknown_bad, n_filled, n_unknown, n_late) = _row(ctx, f"""
        WITH {late},
             d AS (SELECT * FROM {v}
                   WHERE dps_share_factor IS NOT NULL OR dps_available_date IS NOT NULL)
        SELECT
          (SELECT count(*) FROM d WHERE factor_ok),
          (SELECT count(*) FROM d WHERE dps_share_factor IS NOT NULL AND dps_available_date IS NULL),
          (SELECT count(*) FROM d WHERE dps_share_factor <= 0),
          (SELECT count(*) FROM d WHERE dps_available_date < apply_date),
          (SELECT count(*) FROM (SELECT ticker, apply_date FROM d GROUP BY 1, 2
                                 HAVING count(*) > 1)),
          (SELECT count(*) FROM d WHERE ticker NOT IN (SELECT ticker FROM corp_ticker
                                                       WHERE is_common)),
          (SELECT count(*) FROM d WHERE dps_share_factor IS NULL
             AND event_type NOT IN ('split', 'reverse_split')
             AND NOT EXISTS (SELECT 1 FROM received_late r WHERE r.ticker = d.ticker
                             AND r.d = d.apply_date)),
          (SELECT count(*) FROM d WHERE dps_share_factor IS NOT NULL),
          (SELECT count(*) FROM d WHERE dps_share_factor IS NULL),
          (SELECT count(*) FROM d WHERE dps_share_factor IS NOT NULL
             AND dps_available_date > apply_date)""")
    checks = {
        "n_halt_share_missing": int(str(n_missing)),
        "n_halt_share_extra": int(str(n_extra)),
        "n_halt_share_factor_mismatch": int(str(n_sf_bad)),
        "n_halt_share_row_bad": int(str(n_row_bad)),
        "n_dps_on_ok_row": int(str(n_dps_on_ok)),
        "n_dps_factor_without_date": int(str(n_dps_no_date)),
        "n_dps_factor_nonpositive": int(str(n_dps_nonpos)),
        "n_dps_available_before_apply": int(str(n_dps_before_apply)),
        "n_dps_unit_multi_row": int(str(n_dps_multi)),
        "n_dps_not_common": int(str(n_dps_not_common)),
        "n_dps_unknown_not_split": int(str(n_unknown_bad)),
    }
    metrics: dict[str, object] = {
        "n_halt_share_rows": int(str(n_rows)),
        "n_halt_share_unconfirmed": int(str(n_unconfirmed)),
        "n_halt_share_declared": int(str(n_declared)),
        "n_dps_filled": int(str(n_filled)),
        "n_dps_unknown": int(str(n_unknown)),
        "n_dps_filled_late": int(str(n_late)),
        "declared_share_ratios": [list(r[:2]) for r in DECLARED_SHARE_RATIOS],
    }
    return checks, metrics


def _received(ctx: EquityGateContext) -> tuple[dict[str, int], dict[str, object]]:
    """⑧ 보유자가 주식을 받은 사건(N-122, e1.49.0) 불변식(폐기형) + 기록형.

    근거 열은 닫힌 어휘이고, ⑤ 계수 행 가운데 사유가 unknown_price_only 인 정상 아님 행에만 있다
    (그래야 `v_unfolded_event` 가 싣는 날이 그날 기준가 비를 가진다). 같은 (종목, 적용일) 단위에 주당 배당
    배수가 있으면(⑦ 은 단위의 최소 event_id 행에 싣는다) 기준가 비와 같고 공개일이 있다(⑦ 이 같은 판정을
    읽는다). 받지 않은 계수 행 수는 기록만 한다 - 그 가운데 ⑨ 유상 권리락도 아닌 행
    (`n_price_only_unmarked`, `_rights`)이 G-02 꼴(가짜 손실)이 남은 크기다."""
    v = _q(ctx.out_view)
    (n_vocab, n_not_carrier, n_dps_bad, n_dps_date, n_unreceived) = _row(ctx, f"""
        SELECT
          (SELECT count(*) FROM {v} WHERE shares_received_basis IS NOT NULL
             AND shares_received_basis NOT IN ({_vocab_sql(RECEIVED_BASIS_VOCAB)})),
          (SELECT count(*) FROM {v} WHERE shares_received_basis IS NOT NULL
             AND NOT (factor_source = 'unknown_price_only' AND NOT factor_ok
                      AND price_resolution = '{PRICE_ONLY_RESOLUTION}')),
          (SELECT count(*) FROM {v} r JOIN {v} u ON u.ticker = r.ticker AND u.apply_date = r.apply_date
             WHERE r.shares_received_basis IS NOT NULL AND u.dps_share_factor IS NOT NULL
             AND abs(u.dps_share_factor * r.price_only_factor - 1) > {FACTOR_PRODUCT_TOL!r}),
          (SELECT count(*) FROM {v} r JOIN {v} u ON u.ticker = r.ticker AND u.apply_date = r.apply_date
             WHERE r.shares_received_basis IS NOT NULL AND u.dps_share_factor IS NOT NULL
             AND u.dps_available_date IS NULL),
          (SELECT count(*) FROM {v} WHERE shares_received_basis IS NULL
             AND factor_source = 'unknown_price_only'
             AND price_resolution = '{PRICE_ONLY_RESOLUTION}')""")
    by_basis = {str(k): int(str(n)) for k, n in ctx.con.execute(
        f"SELECT shares_received_basis, count(*) FROM {v} "
        "WHERE shares_received_basis IS NOT NULL GROUP BY 1 ORDER BY 1").fetchall()}
    checks = {
        "n_received_basis_outside_vocab": int(str(n_vocab)),
        "n_received_not_price_only_carrier": int(str(n_not_carrier)),
        "n_received_dps_factor_mismatch": int(str(n_dps_bad)),
        "n_received_dps_date_missing": int(str(n_dps_date)),
    }
    metrics: dict[str, object] = {
        "n_received_by_basis": by_basis,
        "n_received": sum(by_basis.values()),
        "n_price_only_unreceived": int(str(n_unreceived)),
    }
    return checks, metrics


def _rights(ctx: EquityGateContext) -> tuple[dict[str, int], dict[str, object]]:
    """⑨ 유상증자 권리락(N-127) 불변식(폐기형) + 기록형 + 행 수 급변 경보(판정 밖).

    근거 열은 `v_unfolded_event` 가 싣는 날이 그날 기준가 비를 갖도록 unknown_price_only 계수 행에만
    있다. 경보는 공시 stage 가 비거나 제목 형식이 바뀐 날을 빌드 기록(metrics.warn · detail)에 남긴다 -
    알림으로 보내는 길은 없어 배포 뒤 사람이 기록을 본다."""
    v = _q(ctx.out_view)
    (n_vocab, n_not_carrier, n_both, n_unmarked) = _row(ctx, f"""
        SELECT
          (SELECT count(*) FROM {v} WHERE rights_offering_basis IS NOT NULL
             AND rights_offering_basis NOT IN ({_vocab_sql(RIGHTS_BASIS_VOCAB)})),
          (SELECT count(*) FROM {v} WHERE rights_offering_basis IS NOT NULL
             AND NOT (factor_source = 'unknown_price_only' AND NOT factor_ok
                      AND price_resolution = '{PRICE_ONLY_RESOLUTION}')),
          (SELECT count(*) FROM {v} WHERE rights_offering_basis IS NOT NULL
             AND shares_received_basis IS NOT NULL),
          (SELECT count(*) FROM {v} WHERE rights_offering_basis IS NULL
             AND shares_received_basis IS NULL AND factor_source = 'unknown_price_only'
             AND price_resolution = '{PRICE_ONLY_RESOLUTION}')""")
    by_basis = {str(k): int(str(n)) for k, n in ctx.con.execute(
        f"SELECT rights_offering_basis, count(*) FROM {v} "
        "WHERE rights_offering_basis IS NOT NULL GROUP BY 1 ORDER BY 1").fetchall()}
    n_rights = sum(by_basis.values())
    prev = None
    for g in ctx.previous.gates if ctx.previous is not None else []:
        m = g.get("metrics") if isinstance(g, dict) and g.get("name") == "EG3_adj_factor" else None
        if isinstance(m, dict) and isinstance(m.get("n_rights"), int):
            prev = int(m["n_rights"])
    rel = _const_or_none(ctx, ctx.rule.name, "rights_count_change_rel_warn")
    warn = (prev is not None and rel is not None
            and abs(n_rights - prev) > rel * max(prev, 1))
    checks = {
        "n_rights_basis_outside_vocab": int(str(n_vocab)),
        "n_rights_not_price_only_carrier": int(str(n_not_carrier)),
        "n_rights_and_received": int(str(n_both)),
    }
    metrics: dict[str, object] = {
        "n_rights_by_basis": by_basis,
        "n_rights": n_rights,
        "n_rights_previous": prev,
        "rights_count_change_rel_warn": rel,
        "n_price_only_unmarked": int(str(n_unmarked)),
        "warn": warn,
    }
    return checks, metrics


def _price_only(ctx: EquityGateContext) -> tuple[dict[str, int], dict[str, object]]:
    """⑤ 가격 전용 계수 불변식(폐기형) + 기록형. 단위는 **게이트가 다시 만든다** — 산출 SQL 을
    재사용하지 않고 price_daily 기준가 후보(`_BASE_PRICE_CANDIDATES_CTE`)·산출의 not-ok KRX 행·
    ok 접힘일·security 종류로 (ticker, d) 를 세워 계수 행과 대조한다.

    폐기 술어: 어휘 닫힘 · 'factor' ⇔ factor_ok · price_only_factor NULL 0 · 계수 행 아닌데
    계수 ≠ 1 0 · 계수 행은 factor_ok=false ∧ apply_basis krx_base_price ∧ 사유 ② ∧ 허용 종류 ·
    계수 = 그날 기준가 ÷ 직전 행 종가(FACTOR_PRODUCT_TOL) · 단위당 계수 행 정확히 1 · 단위 밖
    계수 행 0 · ok 접힘일 계수 행 0 · price_only_dup 은 계수 행과 같은 (ticker, apply_date) ·
    근처 표식의 **비보수 방향**(해소로 잘못 센 행, 리뷰 중-1): price_only_near 는 그날 기준가 후보
    없음 ∧ 창 [n − lookback, n + window] 안 계수 행 ∃ ∧ 같은 창 (c) 재발견 후보 없음, 억제 중복본이
    아닌 factor_near 는 제외 사유가 아니고 (나 그날 기준가 후보 없음 ∧ 창 안 ok 적용일 ∃ ∧ 창 안
    (c) 없음) ∨ (다 그날 ok 접힘). 창·(c) 는 게이트가 기준가 후보에서 다시 세운다.
    available_date 의 계수 행 분기는 eg3 본문 재계산식에 있다.
    """
    v = _q(ctx.out_view)
    po, krx = PRICE_ONLY_RESOLUTION, KRX_BASE_APPLY_BASIS
    srcs, kinds = _vocab_sql(PRICE_ONLY_SOURCES), _vocab_sql(PRICE_ONLY_SEC_TYPES)
    (n_vocab, n_factor_mismatch, n_pof_null, n_noncarrier_ne_one, n_carrier_bad, n_pof_mismatch,
     n_unit_ne_one, n_outside, n_on_fold, n_dup_outside, n_unit_no_row, n_r_small, n_r_large,
     r_min, r_q10, r_med, r_q90, r_max) = _row(ctx, f"""
        WITH {_BASE_PRICE_CANDIDATES_CTE},
             scope AS (SELECT b.* FROM bpc b WHERE {_BP_IN_SCOPE}),
             okf AS (SELECT ticker, apply_date AS d FROM {v} WHERE factor_ok
                     UNION
                     SELECT ticker, greatest(apply_date, available_date) FROM {v} WHERE factor_ok),
             kind AS (SELECT ticker, sec_type FROM security),
             cand AS (SELECT DISTINCT ticker, apply_date AS d FROM {v}
                      WHERE NOT factor_ok AND factor_source IN ({srcs})
                        AND apply_basis = '{krx}'),
             gunit AS (
          SELECT c.ticker, c.d FROM cand c
          JOIN scope s ON s.ticker = c.ticker AND s.date = c.d
          JOIN kind t ON t.ticker = c.ticker
          LEFT JOIN okf f ON f.ticker = c.ticker AND f.d = c.d
          WHERE t.sec_type IN ({kinds}) AND f.ticker IS NULL),
             carrier AS (
          SELECT a.*, t.sec_type FROM {v} a LEFT JOIN kind t ON t.ticker = a.ticker
          WHERE a.price_resolution = '{po}'),
             per_unit AS (
          SELECT g.ticker, g.d, count(c.event_id) AS n_carrier FROM gunit g
          LEFT JOIN carrier c ON c.ticker = g.ticker AND c.apply_date = g.d
          GROUP BY g.ticker, g.d),
             notok_dates AS (SELECT DISTINCT ticker, apply_date AS d FROM {v} WHERE NOT factor_ok),
             unit_no_row AS (
          SELECT n.ticker FROM notok_dates n
          JOIN scope s ON s.ticker = n.ticker AND s.date = n.d
          JOIN kind t ON t.ticker = n.ticker
          LEFT JOIN okf f ON f.ticker = n.ticker AND f.d = n.d
          LEFT JOIN cand c ON c.ticker = n.ticker AND c.d = n.d
          WHERE t.sec_type IN ({kinds}) AND f.ticker IS NULL AND c.ticker IS NULL)
        SELECT
          (SELECT count(*) FROM {v} WHERE price_resolution IS NULL
             OR price_resolution NOT IN ({_vocab_sql(PRICE_RESOLUTION_VOCAB)})),
          (SELECT count(*) FROM {v} WHERE (price_resolution = 'factor') IS DISTINCT FROM factor_ok),
          (SELECT count(*) FROM {v} WHERE price_only_factor IS NULL),
          (SELECT count(*) FROM {v} WHERE price_resolution IS DISTINCT FROM '{po}'
             AND price_only_factor IS DISTINCT FROM 1),
          (SELECT count(*) FROM carrier WHERE factor_ok OR apply_basis IS DISTINCT FROM '{krx}'
             OR factor_source NOT IN ({srcs}) OR sec_type IS NULL OR sec_type NOT IN ({kinds})),
          (SELECT count(*) FROM carrier c
             LEFT JOIN scope s ON s.ticker = c.ticker AND s.date = c.apply_date
            WHERE s.r IS NULL OR abs(c.price_only_factor / s.r - 1) > {FACTOR_PRODUCT_TOL!r}),
          (SELECT count(*) FROM per_unit WHERE n_carrier <> 1),
          (SELECT count(*) FROM carrier c LEFT JOIN gunit g
             ON g.ticker = c.ticker AND g.d = c.apply_date WHERE g.ticker IS NULL),
          (SELECT count(*) FROM carrier c JOIN okf f ON f.ticker = c.ticker AND f.d = c.apply_date),
          (SELECT count(*) FROM {v} a LEFT JOIN carrier c
             ON c.ticker = a.ticker AND c.apply_date = a.apply_date
            WHERE a.price_resolution = 'price_only_dup' AND c.ticker IS NULL),
          (SELECT count(*) FROM unit_no_row),
          (SELECT count(*) FROM carrier WHERE abs(price_only_factor - 1) <= {PRICE_ONLY_R_SMALL!r}),
          (SELECT count(*) FROM carrier WHERE abs(price_only_factor - 1) > {PRICE_ONLY_R_LARGE!r}),
          (SELECT min(price_only_factor) FROM carrier),
          (SELECT quantile_cont(price_only_factor, 0.1) FROM carrier),
          (SELECT median(price_only_factor) FROM carrier),
          (SELECT quantile_cont(price_only_factor, 0.9) FROM carrier),
          (SELECT max(price_only_factor) FROM carrier)""")
    checks = {
        "n_price_resolution_outside_vocab": int(str(n_vocab)),
        "n_price_resolution_factor_mismatch": int(str(n_factor_mismatch)),
        "n_price_only_factor_null": int(str(n_pof_null)),
        "n_non_carrier_price_only_factor_ne_one": int(str(n_noncarrier_ne_one)),
        "n_price_only_carrier_bad": int(str(n_carrier_bad)),
        "n_price_only_factor_mismatch": int(str(n_pof_mismatch)),
        "n_price_only_unit_carrier_ne_one": int(str(n_unit_ne_one)),
        "n_price_only_outside_unit": int(str(n_outside)),
        "n_price_only_on_ok_fold": int(str(n_on_fold)),
        "n_price_only_dup_outside_unit": int(str(n_dup_outside)),
    }

    def _f(x: object) -> float | None:
        return None if x is None else float(str(x))

    by_source_kind = {f"{r[0]}:{r[1]}": int(str(r[2])) for r in ctx.con.execute(f"""
        SELECT a.factor_source, t.sec_type, count(*) FROM {v} a
        LEFT JOIN security t ON t.ticker = a.ticker
        WHERE a.price_resolution = '{po}' GROUP BY 1, 2 ORDER BY 1, 2""").fetchall()}
    unresolved_by_source = {str(r[0]): int(str(r[1])) for r in ctx.con.execute(f"""
        SELECT factor_source, count(*) FROM {v} WHERE price_resolution = '{PRICE_UNRESOLVED}'
        GROUP BY 1 ORDER BY 1""").fetchall()}
    near_by_source = {f"{r[0]}:{r[1]}": int(str(r[2])) for r in ctx.con.execute(f"""
        SELECT price_resolution, factor_source, count(*) FROM {v}
        WHERE price_resolution IN ('price_only_near', 'factor_near')
        GROUP BY 1, 2 ORDER BY 1, 2""").fetchall()}
    # D6-3 factor_near 갈래(가 형제 ok · 다 ok 접힘일 · 나 창 안 ok 적용일) — 기록형
    branch = {str(r[0]): int(str(r[1])) for r in ctx.con.execute(f"""
        WITH okf AS (SELECT ticker, apply_date AS d FROM {v} WHERE factor_ok
                     UNION
                     SELECT ticker, greatest(apply_date, available_date) FROM {v} WHERE factor_ok)
        SELECT CASE WHEN a.factor_source IN ('near_dup_suppressed', 'same_day_suppressed')
                    THEN 'sibling_ok'
                    WHEN f.ticker IS NOT NULL THEN 'ok_fold_day'
                    ELSE 'near_ok_apply' END, count(*)
        FROM {v} a LEFT JOIN okf f ON f.ticker = a.ticker AND f.d = a.apply_date
        WHERE a.price_resolution = 'factor_near' GROUP BY 1 ORDER BY 1""").fetchall()}
    # 근처 표식 재판정 — 게이트가 기준가 후보에서 창·(c) 재발견 후보·계수 행·ok 적용일을 다시
    # 세운다. ① 비보수 방향 폐기형(price_only_near·factor_near 를 해소로 잘못 센 행) ② 두 근처(ok
    # 적용일·⑤ 단위)가 겹친 행 — 판정 순서상 factor_near 로 갔다(기록형).
    lookback = _const_or_none(ctx, ctx.rule.name, "price_match_lookback_sessions")
    window = _const_or_none(ctx, ctx.rule.name, "price_match_window_sessions")
    n_overlap: object | None = None
    if lookback is not None and window is not None:
        lb, wn = int(lookback), int(window)
        sup, excl = _vocab_sql(SUPPRESSED_SOURCES), _vocab_sql(FACTOR_NEAR_EXCLUDED_SOURCES)
        n_overlap, n_pon_bad, n_fn_bad = _row(ctx, f"""
            WITH cal AS (SELECT date, row_number() OVER (ORDER BY date) AS n
                         FROM trading_calendar),
                 {_BASE_PRICE_CANDIDATES_CTE},
                 scope AS (SELECT b.* FROM bpc b WHERE {_BP_IN_SCOPE}),
                 consumed AS (SELECT DISTINCT ticker, apply_date AS d FROM {v}
                              WHERE apply_basis = '{krx}'
                                AND event_type IN ({_vocab_sql(FACTOR_BEARING_EVENTS)})),
                 cfree AS (
              SELECT s.ticker, c.n FROM scope s JOIN cal c ON c.date = s.date
              LEFT JOIN consumed u ON u.ticker = s.ticker AND u.d = s.date
              WHERE s.share_ratio IS NULL AND s.prev_kind = 'reference' AND u.ticker IS NULL),
                 car AS (SELECT a.ticker, c.n FROM {v} a JOIN cal c ON c.date = a.apply_date
                         WHERE a.price_resolution = '{po}'),
                 okapp AS (SELECT a.ticker, c.n FROM {v} a JOIN cal c ON c.date = a.apply_date
                           WHERE a.factor_ok),
                 okf AS (SELECT ticker, apply_date AS d FROM {v} WHERE factor_ok
                         UNION
                         SELECT ticker, greatest(apply_date, available_date) FROM {v}
                         WHERE factor_ok),
                 nr AS (
              SELECT a.event_id, a.ticker, a.price_resolution, a.factor_source, c.n,
                     s.ticker IS NOT NULL AS own_bp, f.ticker IS NOT NULL AS on_fold
              FROM {v} a JOIN cal c ON c.date = a.apply_date
              LEFT JOIN scope s ON s.ticker = a.ticker AND s.date = a.apply_date
              LEFT JOIN okf f ON f.ticker = a.ticker AND f.d = a.apply_date
              WHERE a.price_resolution IN ('price_only_near', 'factor_near')),
                 fl AS (
              SELECT x.*,
                     EXISTS (SELECT 1 FROM car p WHERE p.ticker = x.ticker
                             AND p.n BETWEEN x.n - {lb} AND x.n + {wn}) AS has_car,
                     EXISTS (SELECT 1 FROM okapp o WHERE o.ticker = x.ticker
                             AND o.n BETWEEN x.n - {lb} AND x.n + {wn}) AS has_ok,
                     EXISTS (SELECT 1 FROM cfree q WHERE q.ticker = x.ticker
                             AND q.n BETWEEN x.n - {lb} AND x.n + {wn}) AS has_c
              FROM nr x)
            SELECT
              count(*) FILTER (WHERE price_resolution = 'factor_near' AND NOT own_bp
                               AND has_car AND NOT has_c),
              count(*) FILTER (WHERE price_resolution = 'price_only_near'
                               AND (own_bp OR NOT has_car OR has_c)),
              count(*) FILTER (WHERE price_resolution = 'factor_near'
                               AND factor_source NOT IN ({sup})
                               AND (factor_source IN ({excl})
                                    OR NOT ((NOT own_bp AND has_ok AND NOT has_c) OR on_fold)))
            FROM fl""")
        checks["n_price_only_near_bad"] = int(str(n_pon_bad))
        checks["n_factor_near_bad"] = int(str(n_fn_bad))
    metrics: dict[str, object] = {
        "n_by_price_resolution": _counts(ctx, "price_resolution"),
        "n_price_only_by_source_sec_type": by_source_kind,
        "n_unresolved_by_factor_source": unresolved_by_source,
        "n_near_by_factor_source": near_by_source,
        "n_factor_near_by_branch": branch,
        "n_near_overlap_to_factor_near": None if n_overlap is None else int(str(n_overlap)),
        # 기록형 — (c) 재발견과 DART 행이 같은 날이면 1 이상일 수 있다(086830 2016-05-19 ratio_null)
        "n_unit_without_carrier_row": int(str(n_unit_no_row)),
        "n_price_only_r_dev_le_005": int(str(n_r_small)),
        "n_price_only_r_dev_over_030": int(str(n_r_large)),
        "price_only_factor_quantiles": {"min": _f(r_min), "p10": _f(r_q10), "p50": _f(r_med),
                                        "p90": _f(r_q90), "max": _f(r_max)},
        "price_only_sec_types": list(PRICE_ONLY_SEC_TYPES),
        "price_resolution_vocab": list(PRICE_RESOLUTION_VOCAB),
    }
    return checks, metrics


def _not_ok_buckets(ctx: EquityGateContext) -> dict[str, object]:
    """K1-6a 기록형 — not-ok 행의 묶음별 수(`not_ok_bucket_sql`). checks 에 넣지 않는다(판정 불변)."""
    ctx.con.execute("CREATE OR REPLACE TEMP TABLE _not_ok_bucket AS "
                    + not_ok_bucket_sql(_q(ctx.out_view)))
    got = {str(r[0]): int(str(r[1])) for r in ctx.con.execute(
        "SELECT bucket, count(*) FROM _not_ok_bucket GROUP BY 1").fetchall()}
    by_bucket = {b: got.get(b, 0) for b in NOT_OK_BUCKET_VOCAB}
    by_source = {f"{r[0]}:{r[1]}": int(str(r[2])) for r in ctx.con.execute(
        "SELECT bucket, factor_source, count(*) FROM _not_ok_bucket "
        "GROUP BY 1, 2 ORDER BY 1, 2").fetchall()}
    n_no_adjacent = _n(ctx, "SELECT count(*) FROM _not_ok_bucket "
                            "WHERE bucket = 'unresolved_within_limit' AND n_adjacent_returns = 0")
    jump_ids = [str(r[0]) for r in ctx.con.execute(
        "SELECT event_id FROM _not_ok_bucket WHERE bucket = 'unresolved_jump' "
        f"ORDER BY event_id LIMIT {JUMP_SAMPLE_ROWS}").fetchall()]
    return {
        "n_not_ok_by_bucket": by_bucket,
        "n_not_ok_unclassified": by_bucket[NOT_OK_UNCLASSIFIED],
        "n_not_ok_by_bucket_factor_source": by_source,
        "n_unresolved_within_limit_no_adjacent_return": n_no_adjacent,
        "unresolved_jump_event_ids": jump_ids,
        "not_ok_bucket_vocab": list(NOT_OK_BUCKET_VOCAB),
        "adj_jump_neighbor_sessions": ADJ_JUMP_NEIGHBOR_SESSIONS,
    }


# ── EG8 — 적용 세션 점프 ─────────────────────────────────────────────────────

def _jump_table(ctx: EquityGateContext, asof: str) -> None:
    """이벤트별 수정수익률·조정 거래량 통계를 `_eg8` 임시 테이블로. 뷰 템플릿을 TEMP MACRO 로
    올려 쓴다. 측정 세션은 apply_date(캘린더 세션임은 EG3_adj_factor 가 보장).

    수익률은 **행 대 행**(그 티커의 직전 가격 행, 참고가 행 포함) — KRX 는 정지 중 참고가 행에
    새 기준가를 먼저 싣고, 뷰가 조정하는 것도 행 시계열이다(GATES §9 S06 3차).
    거래량은 이벤트별 20세션 중앙값 비 `median_after / median_before`(둘 다 조정 거래량 —
    계수 방향이 뒤집히면 share_factor² 배로 튄다).
    """
    views.install_temp_macros(ctx.con, {"price_daily": "price_daily", "adj_factor": ctx.out_view,
                                        "trading_calendar": "trading_calendar"})
    v = _q(ctx.out_view)
    w = VOLUME_MEDIAN_WINDOW
    ctx.con.execute(f"""
        CREATE OR REPLACE TEMP TABLE _eg8 AS
        WITH ev AS (SELECT ticker, effective_date, apply_date, apply_basis, event_id, event_type,
                           factor_ok, price_resolution FROM {v}),
             tk AS (SELECT DISTINCT ticker FROM ev),
             ap AS (SELECT a.*,
                           lag(a.adj_close) OVER (PARTITION BY a.ticker ORDER BY a.date)
                             AS prev_adj_close,
                           lag(a.close) OVER (PARTITION BY a.ticker ORDER BY a.date)
                             AS raw_prev_close
                    FROM v_adj_price(DATE '{asof}') a JOIN tk USING (ticker)),
             av AS (SELECT a.* FROM v_adj_volume(DATE '{asof}') a JOIN tk USING (ticker)),
             ci AS (SELECT date, row_number() OVER (ORDER BY date) AS n FROM trading_calendar),
             evn AS (SELECT ev.*, ci.n FROM ev JOIN ci ON ci.date = ev.apply_date),
             ret AS (
               SELECT e.event_id, x.adj_close, x.prev_adj_close, x.close AS raw_close,
                      x.raw_prev_close
               FROM evn e JOIN ap x ON x.ticker = e.ticker AND x.date = e.apply_date),
             vb AS (
               SELECT e.event_id, median(av.adj_volume) AS med_before,
                      count(av.adj_volume) AS n_before
               FROM evn e
               JOIN ci wd ON wd.n BETWEEN e.n - {w} AND e.n - 1
               LEFT JOIN av ON av.ticker = e.ticker AND av.date = wd.date
               GROUP BY e.event_id),
             va AS (
               SELECT e.event_id, median(av.adj_volume) AS med_after,
                      count(av.adj_volume) AS n_after
               FROM evn e
               JOIN ci wd ON wd.n BETWEEN e.n AND e.n + {w} - 1
               LEFT JOIN av ON av.ticker = e.ticker AND av.date = wd.date
               GROUP BY e.event_id),
             vol AS (
               SELECT e.event_id, av.adj_volume
               FROM evn e JOIN av ON av.ticker = e.ticker AND av.date = e.apply_date)
        SELECT e.ticker, e.effective_date, e.apply_date, e.apply_basis, e.event_id, e.event_type,
               e.factor_ok, e.price_resolution,
               r.adj_close, r.prev_adj_close,
               r.adj_close / nullif(r.prev_adj_close, 0) - 1     AS adj_return,
               r.raw_close / nullif(r.raw_prev_close, 0) - 1     AS raw_return,
               vol.adj_volume, vb.med_before, vb.n_before, va.med_after, va.n_after,
               vol.adj_volume / nullif(vb.med_before, 0)         AS volume_jump,
               va.med_after / nullif(vb.med_before, 0)           AS volume_ratio
        FROM evn e
        LEFT JOIN ret r USING (event_id)
        LEFT JOIN vb USING (event_id)
        LEFT JOIN va USING (event_id)
        LEFT JOIN vol USING (event_id)""")


def eg8_adj_jump(ctx: EquityGateContext) -> GateResult:
    """EG8-P02·P03 (asof = KRX 확정 행의 최신일 — e1.15.0 유도값, factor_ok 이벤트의
    **apply_date** 기준).

    P02 |수정수익률(행 대 행)| ≤ `adj_return_jump_max` — 건별.
    P03 이벤트 집합의 조정 거래량 20세션 중앙값 비 `median_after / median_before` 의 **중앙값** ∈
        [1/band, band], band = `adj_volume_ratio_band` — 집합 통계. 얇은 종목의 재개일 급증은
        정상이라 건별 임계는 의미가 없고, 목적은 계수 방향 오류(÷↔×, share_factor² 배) 탐지다.
        분포 p10/p50/p90/p99·max·> 10 건수·중앙값 미정의(정지 구간) 건수는 기록형.
    임계 상수(`adj_return_jump_max`·`adj_volume_ratio_band`)가 없어도 측정은 한다 — 결과는
    skip(no_baseline) 의 metrics 에 남는다(GATES §7-3 ①). 기록형 보조 축:
    |수정수익률| > 0.30(일반 세션 가격제한폭) 건수 — 거래 재개 첫날은 제한폭이 없어 판정축이
    아니다.
    """
    # 규칙 e1.15.0 — as-of 는 baseline 상수가 아니라 **KRX 확정 행의 최신일**에서 유도한다
    # (플랜 v2 §4 B.2 · v1 §8 Task 5.1). 저녁 잠정판의 키움 T 행(basis='evening')에는 계수가
    # 없으므로 그 날짜로 as-of 를 올리면 아직 반영 못 한 사건이 점프로 잡힌다. 상수로 두면
    # 거래일이 늘 때마다 사람이 올려야 하는 것도 같은 고장이다.
    asof_basis = "derived:max(price_daily.date WHERE basis='krx')"
    (asof,) = _row(ctx, "SELECT CAST(max(date) AS VARCHAR) FROM price_daily "
                        f"WHERE basis = '{PRICE_BASIS_KRX}'")
    if asof is None:
        raise SkipGate("no_coverage", {"asof_basis": asof_basis,
                                       "detail": "price_daily 에 basis='krx' 행이 없다"})
    _jump_table(ctx, str(asof))
    (n_ok, n_ok_price, n_ok_no_prev, max_ret, n_ret_over_030, n_ratio_judged, n_ratio_undef,
     ratio_med, q10, q90, q99, ratio_max, n_ratio_over, max_day_jump, n_unadj_price,
     max_raw_unadj, n_apply_ne_eff) = _row(ctx, f"""
        SELECT
          (SELECT count(*) FROM {_q(ctx.out_view)} WHERE factor_ok),
          count(*) FILTER (WHERE factor_ok AND adj_close IS NOT NULL),
          count(*) FILTER (WHERE factor_ok AND adj_close IS NOT NULL AND prev_adj_close IS NULL),
          coalesce(max(abs(adj_return)) FILTER (WHERE factor_ok), 0),
          count(*) FILTER (WHERE factor_ok AND abs(adj_return) > {RETURN_REPORT_LIMIT!r}),
          count(*) FILTER (WHERE factor_ok AND volume_ratio IS NOT NULL),
          count(*) FILTER (WHERE factor_ok AND volume_ratio IS NULL AND adj_close IS NOT NULL),
          median(volume_ratio) FILTER (WHERE factor_ok),
          quantile_cont(volume_ratio, 0.1) FILTER (WHERE factor_ok),
          quantile_cont(volume_ratio, 0.9) FILTER (WHERE factor_ok),
          quantile_cont(volume_ratio, 0.99) FILTER (WHERE factor_ok),
          max(volume_ratio) FILTER (WHERE factor_ok),
          count(*) FILTER (WHERE factor_ok AND volume_ratio > {VOLUME_RATIO_REPORT_BAND!r}),
          coalesce(max(volume_jump) FILTER (WHERE factor_ok), 0),
          count(*) FILTER (WHERE NOT factor_ok AND adj_close IS NOT NULL),
          coalesce(max(abs(raw_return)) FILTER (WHERE NOT factor_ok), 0),
          count(*) FILTER (WHERE factor_ok AND apply_date <> effective_date)
        FROM _eg8""")
    # ⑤ 계수 행의 적용일 수정수익률(= 종가 ÷ 그날 기준가 − 1) — 폐기형(D6-5, 10-09 6-5 재연 근거,
    # PRICE_ONLY_JUMP_GATE). v_adj_price 가 ⑤ 를 접으므로 같은 템플릿으로 잰다.
    po = PRICE_ONLY_RESOLUTION
    n_po, n_po_price, max_po_ret, n_po_over_030 = _row(ctx, f"""
        SELECT count(*) FILTER (WHERE price_resolution = '{po}'),
               count(*) FILTER (WHERE price_resolution = '{po}' AND adj_return IS NOT NULL),
               coalesce(max(abs(adj_return)) FILTER (WHERE price_resolution = '{po}'), 0),
               count(*) FILTER (WHERE price_resolution = '{po}'
                                AND abs(adj_return) > {RETURN_REPORT_LIMIT!r})
        FROM _eg8""")
    sample = [dict(zip(("event_id", "apply_basis", "adj_return", "raw_return", "volume_ratio",
                        "volume_jump", "factor_ok"), r, strict=True))
              for r in ctx.con.execute(f"""
        SELECT event_id, apply_basis, adj_return, raw_return, volume_ratio, volume_jump, factor_ok
        FROM _eg8 WHERE adj_close IS NOT NULL
        ORDER BY abs(adj_return) DESC NULLS LAST, event_id LIMIT {JUMP_SAMPLE_ROWS}""").fetchall()]
    ratio_median = None if ratio_med is None else float(str(ratio_med))
    metrics: dict[str, object] = {
        "asof_used": str(asof), "asof_basis": asof_basis,
        "n_ok_events": int(str(n_ok)), "n_ok_events_with_price": int(str(n_ok_price)),
        "n_ok_no_prev_price": int(str(n_ok_no_prev)),
        "max_abs_adj_return_jump": float(str(max_ret)),
        "n_ok_abs_adj_return_over_030": int(str(n_ret_over_030)),
        "adj_volume_ratio_median": ratio_median,
        "adj_volume_ratio_quantiles": {
            "p10": None if q10 is None else float(str(q10)),
            "p90": None if q90 is None else float(str(q90)),
            "p99": None if q99 is None else float(str(q99)),
            "max": None if ratio_max is None else float(str(ratio_max))},
        "n_ok_volume_ratio_judged": int(str(n_ratio_judged)),
        "n_ok_volume_ratio_undefined": int(str(n_ratio_undef)),
        "n_ok_volume_ratio_over_10": int(str(n_ratio_over)),
        "max_adj_volume_jump_day": float(str(max_day_jump)),
        "n_unadjusted_events_with_price": int(str(n_unadj_price)),
        "max_abs_raw_return_unadjusted": float(str(max_raw_unadj)),
        "n_ok_apply_ne_effective": int(str(n_apply_ne_eff)),
        "volume_median_window": VOLUME_MEDIAN_WINDOW,
        "n_price_only_events": int(str(n_po)),
        "n_price_only_with_price": int(str(n_po_price)),
        "max_abs_price_only_adj_return": float(str(max_po_ret)),
        "n_price_only_abs_adj_return_over_030": int(str(n_po_over_030)),
        "price_only_jump_gate": PRICE_ONLY_JUMP_GATE,
        "events": sample,
    }
    ret_max = require_const(ctx, "adj_return_jump_max", metrics)
    band = require_const(ctx, "adj_volume_ratio_band", metrics)
    n_ret_over = _n(ctx, f"SELECT count(*) FROM _eg8 WHERE factor_ok "
                         f"AND abs(adj_return) > {ret_max!r}")
    n_po_over = _n(ctx, f"SELECT count(*) FROM _eg8 WHERE price_resolution = '{po}' "
                        f"AND abs(adj_return) > {ret_max!r}")
    out_of_band = int(ratio_median is not None and not (1 / band <= ratio_median <= band))
    checks = {"n_return_jump_over": n_ret_over,
              "n_volume_ratio_out_of_band": out_of_band}
    if PRICE_ONLY_JUMP_GATE:
        checks["n_price_only_return_jump_over"] = n_po_over
    metrics.update({"adj_return_jump_max": ret_max, "adj_volume_ratio_band": band,
                    "n_price_only_return_jump_over": n_po_over})
    return _result("EG8", checks, metrics, "적용 세션 수정수익률·조정 거래량 중앙값 비 이내")


eg8_adj_jump.gate_name = "EG8"                  # type: ignore[attr-defined]


# ── 선언 ─────────────────────────────────────────────────────────────────────

def install_declared_share_ratios(con: duckdb.DuckDBPyConnection, rule: EquityTable) -> None:
    """⑥ (나) 선언표 `_declared_share_ratio(ticker, date, reason)` 를 올린다 - `_const` 와 같은 통로.

    SQL 본문에 날짜 · 종목 리터럴을 두지 않으려고 선언을 표로 넣는다(숫자 리터럴 금지 검사).
    """
    con.execute("CREATE OR REPLACE TEMP TABLE _declared_share_ratio "
                "(ticker VARCHAR, date DATE, reason VARCHAR)")
    if DECLARED_SHARE_RATIOS:
        con.executemany("INSERT INTO _declared_share_ratio VALUES (?, CAST(? AS DATE), ?)",
                        [list(r) for r in DECLARED_SHARE_RATIOS])


# ── S19 필드 선언 ────────────────────────────────────────────────────────────
# **없다.** 조정가 `price.adj_close` 의 선언은 S23 `price_adj_daily` 로 옮겼다(2026-09-06) —
# 조정가가 뷰가 아니라 표의 컬럼이 되었으므로 소유 테이블은 그 표이고, `dataset_profile` 의
# grain 이 field_id 라 두 표가 같은 field_id 를 선언하면 키가 중복된다. `adj_factor` 는 계수
# 표이고 소비자에게 나가는 필드가 없다(커널 어댑터가 `CorporateActionRecord` 로 읽는 축은
# field_id 가 아니다).

ADJ_FACTOR = register(EquityTable(
    name="adj_factor",
    grain=("ticker", "effective_date", "event_id"),
    columns={"ticker": "VARCHAR", "effective_date": "DATE", "event_id": "VARCHAR",
             "corp_code": "VARCHAR", "event_type": "VARCHAR", "announce_date": "DATE",
             "apply_date": "DATE", "apply_basis": "VARCHAR",
             "price_factor": "DOUBLE", "share_factor": "DOUBLE", "factor_source": "VARCHAR",
             "factor_ok": "BOOLEAN",
             # ⑤ 가격 전용 계수·가격 축 표식(e1.26.0) — 보유 수량 축(위 4열)과 분리
             "price_only_factor": "DOUBLE", "price_resolution": "VARCHAR",
             "no_bar_after_apply": "BOOLEAN",
             "available_date": "DATE", "available_basis": "VARCHAR",
             # ⑦ 주당 배당 축(e1.46.0, N-110) - 주당 배당 뷰만 읽는다. 보유 수량 · 가격 축과 분리
             "dps_share_factor": "DOUBLE", "dps_available_date": "DATE",
             # ⑧ 보유자가 주식을 받은 사건의 근거(e1.49.0, N-122) - 보유 수량 축(v_unfolded_event) ·
             # ⑦ 이 읽는다
             "shares_received_basis": "VARCHAR",
             # ⑨ 유상증자 권리락의 근거(e1.53.0, N-127) - 보유 수량 축(v_unfolded_event)만 읽는다
             "rights_offering_basis": "VARCHAR"},
    inputs=("corp_event", "price_daily", "trading_calendar", "stg_event_cr", "security",
            "security_span", "corp_ticker", "stg_disclosure"),
    partition_class="date_axis",
    partition_key_expr="year(effective_date)",
    available_rule=("derived: min(corp_event.announce_date, apply_date 다음 세션) · 기준가 신규 "
                    "행은 apply_date 다음 세션 · 기준가가 확정한 ok 행(사건 교체·unknown_krx)과 "
                    "⑤ 가격 전용 계수 행(e1.26.0)은 min(announce_date, apply_date)(C-07) · "
                    "⑥ krx_shares ok 행(e1.46.0)은 security_span 구간 마지막 날의 다음 세션 · "
                    "폐지로 확인되지 않은 행은 재개 뒤 halt_delist_window_sessions 창이 지난 다음 세션 - "
                    "EG2-P02 축 없음(회고 기재 원천은 available < announce 가 정상), "
                    "EG3_adj_factor 가 독립 재계산"),
    # GATES §3-⑩ (S06-2): 좌변 행수 = corp_event 의 계수 대상 이벤트 수 + 기준가 신규 행 수(격리
    # 없음). 신규 행 수 = price_daily 기준가 후보(비ETF·구간 첫날 아님) − (a) 로 사건에 붙은 날짜 −
    # (c) 재발견(주식수 불변 ∧ 직전 행 reference). 후보·재발견은 입력에서 독립 재계산하고 (a) 소비
    # 날짜만 산출의 (ticker, apply_date) 를 읽는다.
    eg1_lhs_sql="SELECT count(*) FROM out_pq",
    # N-110(e1.46.0): + ⑥ 정지 뒤 주식 수 변화 행 수(게이트 쪽 `_HALT_SHARE_CTE` 독립 재계산).
    eg1_rhs_sql=(f"WITH {_BASE_PRICE_CANDIDATES_CTE}, {_HALT_SHARE_SQL} "
                 "SELECT (SELECT count(*) FROM corp_event WHERE event_type IN "
                 f"({_vocab_sql(FACTOR_BEARING_EVENTS)})) "
                 f"+ (SELECT count(*) FROM bpc b WHERE {_BP_IN_SCOPE} "
                 "AND NOT (b.share_ratio IS NULL AND b.prev_kind = 'reference') "
                 "AND NOT EXISTS (SELECT 1 FROM out_pq o WHERE o.ticker = b.ticker "
                 f"AND o.apply_date = b.date AND o.apply_basis = '{KRX_BASE_APPLY_BASIS}' "
                 f"AND o.event_type IN ({_vocab_sql(FACTOR_BEARING_EVENTS)})))"
                 "+ (SELECT count(*) FROM halt)"),
    sql_path=SQL_DIR / "adj_factor.sql",
    input_columns={
        "corp_event": ("event_id", "ticker", "corp_code", "event_type", "announce_date",
                       "effective_date", "effective_basis", "ratio", "rcept_no", "source"),
        # `basis` 는 산출식이 아니라 EG8 의 as-of 유도가 읽는다 (e1.15.0) — 저녁 잠정 T 행을
        # as-of 에서 빼야 아직 계수가 없는 날이 점프로 잡히지 않는다. `corp_action_pending` 은
        # EG8 이 세션에 올리는 매크로 `v_adj_price` 가 그대로 통과시키는 컬럼이다(views.py).
        # `par_value_krw` 는 ⑦ 주당 배당 축의 액면가 비 P 다(e1.46.0).
        "price_daily": ("ticker", "date", "open", "high", "low", "close", "volume_shr",
                        "price_kind", "base_price_krw", "shares_out", "basis",
                        "corp_action_pending", "par_value_krw"),
        "trading_calendar": ("date",),
        "stg_event_cr": ("rcept_no", "corp_code", "cr_mth", "cr_rs"),
        "security": ("ticker", "sec_type", "corp_code"),
        # `last_date` · `end_reason` 는 ⑥ 의 폐지 판정과 그 공개일이다(e1.46.0).
        "security_span": ("ticker", "span_seq", "first_date", "last_date", "end_reason"),
        # ⑦ 보통주 축 - 주당 배당 뷰(`views._DPS_SHARE_EVENTS`)와 같은 `is_common`(e1.46.0)
        # `corp_code` 는 ⑨ 우선주가 같은 회사 공시를 읽는 축이다(e1.53.0)
        "corp_ticker": ("ticker", "is_common", "corp_code"),
        # ⑧ 주식배당 · 무상 · 유상 결정 공시와 거래소 권리락 · 배당락 안내 제목(e1.49.0, N-122)
        # `corp_code` 는 ⑨ 유상증자 결정 공시를 회사로 찾는다(e1.53.0, N-127)
        "stg_disclosure": ("ticker", "available_date", "report_nm", "corp_code")},
    available_basis=("derived",),
    content_date_column=None,
    reject_reasons=(),
    consts=("corp_event.near_dup_window_days", *PRICE_MATCH_CONSTS, *BASE_PRICE_CONSTS,
            "corp_event.krx_share_change_tol", *HALT_SHARE_CONSTS, *DPS_CONSTS,
            *RECEIVED_CONSTS, *RIGHTS_CONSTS),
    extra_gates=(eg3_adj_factor, eg8_adj_jump),
    declarations=install_declared_share_ratios,
))

TABLES: tuple[EquityTable, ...] = (ADJ_FACTOR,)

BASELINE_SEED = Path(__file__).parent / "baseline_seed_s06.json"
"""이 슬라이스가 요구하는 상수의 초기값(절단본 실측 + 서버 재측정 표기). 승인 뒤 `baseline.json`
에 병합."""

__all__ = ["ADJ_FACTOR", "APPLY_BASIS_VOCAB", "BASELINE_SEED", "BASE_PRICE_CONSTS",
           "EVENT_TYPE_VOCAB", "FACTOR_BEARING_EVENTS", "FACTOR_PRODUCT_TOL",
           "FACTOR_SOURCE_VOCAB", "KRX_BASE_APPLY_BASIS", "KRX_BASE_EVENT_ID_INFIX",
           "KRX_BASE_EVENT_TYPES", "OK_APPLY_BASIS",
           # N-110 ⑥ · ⑦
           "DECLARED_SHARE_RATIOS", "DPS_CONSTS", "HALT_SHARE_CONSTS", "HALT_UNCONFIRMED_SOURCE",
           "KRX_SHARES_APPLY_BASIS",
           "KRX_SHARES_EVENT_ID_INFIX", "install_declared_share_ratios",
           # N-122 ⑧
           "RECEIVED_BASIS_VOCAB", "RECEIVED_CONSTS",
           # N-127 ⑨
           "RIGHTS_BASIS_VOCAB", "RIGHTS_CONSTS", "OK_FACTOR_SOURCE", "PRICE_MATCH_CONSTS",
           "PRICE_ONLY_JUMP_GATE", "PRICE_ONLY_RESOLUTION", "PRICE_ONLY_SEC_TYPES",
           "PRICE_ONLY_SOURCES", "PRICE_RESOLUTION_VOCAB", "PRICE_UNRESOLVED",
           "FACTOR_NEAR_EXCLUDED_SOURCES", "SUPPRESSED_SOURCES", "RETURN_REPORT_LIMIT",
           "TABLES", "UNMATCHED_FACTOR_SOURCES", "VOLUME_MEDIAN_WINDOW",
           "VOLUME_RATIO_REPORT_BAND",
           # K1-6a
           "ADJ_JUMP_NEIGHBOR_SESSIONS", "NOT_OK_BUCKET_VOCAB", "NOT_OK_UNCLASSIFIED",
           "PRICE_LIMIT_AFTER", "PRICE_LIMIT_BEFORE", "PRICE_LIMIT_CHANGE_DATE", "PRICE_LIMIT_EPS",
           "PRICE_ONLY_EXCLUDED_SEC_TYPES", "PRICE_RESOLVED_BRANCHES", "UNRESOLVED_BUCKETS",
           "not_ok_bucket_sql"]
