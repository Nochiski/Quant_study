"""뷰 매크로 SQL 템플릿 — `equity.duckdb` 의 테이블 매크로 본문 (DESIGN v1.2 §5 · 결정 1·6).

S06 이 내는 4개: `v_cum_adj`·`v_adj_price`·`v_adj_volume`·`v_firm_mktcap` + S21 후속(09-05, 전방
조정) 2개: `v_adj_price_fwd`·`v_adj_volume_fwd` + S17 1개: `v_consensus` + S21 본판 1개:
`v_fin_latest` + #249 1개: `v_credit_balance`(무상증자 척도 창을 가린 신용잔고) + #220·#369 2개:
`v_unfolded_event`(보유 수량 축 미해결 사건) · `v_adj_close`(가격 축 공백을 가린 수정주가) + N-93 2개:
`v_holder_annual` · `v_dividend_annual`(사업보고서 표의 그날 최근 보고서 한 줄) + N-94 2개:
`v_shares_annual` · `v_treasury_annual`(같은 규칙의 주식 총수 · 자사주 증감) + N-97 1개: `v_dividend_dps`
(주당 배당을 그날 주식 기준으로 — 분할 · 병합마다 한 줄) + N-105 1개: `v_short_merged`(폐지 종목 빈칸을
KIS 로 채운 공매도 · 대차) + N-101 1개: `v_macro_series`(매크로 계열을 모든 종목에 붙인 격자)
+ N-104 3개: `v_audit_annual`(사업보고서 감사의견 비적정) · `v_market_index`(코스피 · 코스닥을 종목
격자에) · `v_consensus_profit`(컨센서스 영업이익 · 순이익을 WISE 로 잇기). 본문은 하나의
템플릿이고 읽는 자리(`{price_daily}` 등)만 두 방식으로 채운다 —
  카탈로그: `render_macros(equity_root)` 가 커밋된 테이블의 MANIFEST 파티션 경로(**절대경로**,
            P1c)를 `read_parquet([...])` 로 넣어 `catalog.write_catalog` 에 준다.
  게이트  : `install_temp_macros(con, {...})` 가 같은 본문을 빌드 세션의 TEMP VIEW 이름(`out_pq` 등)
            위에 TEMP MACRO 로 올린다 — EG8 점프 게이트가 카탈로그 없이 뷰와 같은 식을 돈다.
두 경로가 한 템플릿을 쓰므로 게이트가 본 계산과 소비자가 보는 계산이 갈릴 수 없다.

as-of 규칙 (DESIGN §5): `v_cum_adj(as_of, lag_override := NULL)` —
  cum_*(d) = Π(계수 : d < apply_date ≤ as_of ∧ available_date ≤ cutoff ∧ factor_ok),
  base = as_of 에서 1. 축은 **apply_date**(계수를 가격에 적용하는 세션 — 감자는 정지 뒤 재개일,
  S06 2차)이지 명목 효력일이 아니다.
  cutoff = as_of 에서 `lag` 세션 전 거래일(trading_calendar 역산). lag 기본값은 컬럼군 세션 랙인데
  `dataset_profile`(S19)이 아직 없으므로 **가격 계열 0 세션** 을 본문 상수(FACTOR_LAG_SESSIONS)로
  둔다 — 근거: 계수의 available_date 는 min(공시 접수일, 효력일 다음 거래일)(KRX 기준가가 확정한
  ok 계수 — 사건 교체·unknown_krx — 와 ⑤ 가격 전용 계수 행(e1.26.0)은 min(공시 접수일, 적용일),
  C-07) 이라 이미 '그날 알 수
  있었던 날' 이고(stage 가격류 lag_known=true, 공표 시각 미제공 → S04 와 같은 규약), 랙을 더 두면
  분할 당일
  조정가가 하루 늦게 붙어 EG8 점프가 생긴다. 소비자는 `lag_override` 로 세션 단위로 늘릴 수 있다.
  가격 행 자체는 `date ≤ as_of` 로 자른다(가격 랙 0 세션, PRICE_LAG_SESSIONS).
매개변수 이름이 `as_of` 인 이유: `asof` 는 duckdb 예약어(ASOF JOIN)라 매크로 인자로 못 쓴다.

전방 조정 (S21 후속, 사용자 결정 09-05 "전방 조정으로 바꾸는 쪽으로 가자" — FIELD_MAP
`price.adj_close`):
  `v_adj_price_fwd(as_of, lag_override := NULL)` —
  adj_close_fwd(d) = close(d) × Π(share_factor : factor_ok ∧ **같은 security_span 구간** ∧
                                                 apply_date ≤ d ∧ available_date ≤ d
                                                 ∧ available_date ≤ cutoff)
                    ÷ Π(price_only_factor : price_resolution='price_only' ∧ 같은 구간 ∧ 같은
                                            fold·cutoff 규칙)   ← ⑤(e1.26.0, 별도 사슬),
  즉 종목의 **첫 관측 수준을 고정**하고 사건마다 이후 가격을 누적 배수로 올린다(시총 불변 사건은
  share_factor = 1/price_factor 라 위 `v_adj_price` 의 역수 축과 같은 값). 삼성전자 2018-05-03 =
  2,650,000(원주가 그대로) · 05-04 = 51,900 × 50 = 2,595,000. 접는 세션 fold_date =
  greatest(apply_date, available_date): 적용 세션이 와도 아직 공개 전인 계수(회고 원천 —
  available = apply 다음 세션)는 공개 세션부터 접는다. 그래서 (ticker, date) 의 값은 as_of·창에
  무관한 **순수 함수**이고(as_of 는 "아직 공개되지 않은 사건을 접지 않는다" 는 필터 + 행 절단
  `date ≤ as_of` 로만 작용), 출력 `available_date` = greatest(date, 접힌 계수의 available_date)
  는 fold 규칙상 항상 date 다 — 워크벤치 포트 계약 `available_date ≤ as_of` 가 어떤 랙에서도 선다.
  `v_adj_volume_fwd` = volume_shr × Π price_factor(= ÷ Π share_factor), 같은 fold 축.
  기존 `v_adj_price`(base = as_of, 차트·EG8 용)는 그대로 둔다.

컨센서스 (S17, DESIGN §5 "관측점별 최초 관측, target_period 노출"):
  `v_consensus(as_of, lag_override := NULL)` — `consensus_daily` 를 `available_date <= cutoff` 로
  자르고 겹치는 달의 wise·v3 2행을 먼저 알 수 있었던 한 행으로 접는다. `obs_month` 로는 자르지
  않는다(DESIGN §4-6 "obs_month 날짜 축 금지"). `_asof/`·EG11·EG5c 대상이 아니다 — 그 표본 규약은
  키가 (as_of, ticker, **date**)인데(`catalog.sample_sql`·`eg5c_asof_invariance`) 이 뷰에는 일별
  date 축이 없고, `obs_month` 를 `date` 로 이름만 바꿔 실으면 금지한 날짜 축을 카탈로그 산출물에
  굽는 셈이 된다. 뷰 결과의 결정성은 S17 e2e 테스트가 같은 카탈로그를 read_only 연결 두 개로 열어
  직접 대조한다(GATES §9 S17 블록).
"""
from __future__ import annotations

from pathlib import Path

import duckdb

from . import inputs, rules_s28

# 행 표식 통과 (규칙 e1.15.0 · 결정 V2-2):
#   가격 행을 싣는 두 뷰(`v_adj_price`·`v_adj_price_fwd`)가 `price_daily` 의 `basis` 와
#   `corp_action_pending` 을 그대로 통과시킨다. e1.15.0 에는 키움 잠정 T 행('evening')을 알리는 표식이었고,
#   e1.33.0(v3 컷오버 트랙 PR-10)에 그 행을 걷어 지금은 늘 'krx'·거짓이다 — 열은 소비자 계약이라 남긴다.
#   `v_adj_close`(#220)는 워크벤치 격자만 읽는 좁은 뷰이고 표식이 없는 옛 판 표에서도 서야 해서 두
#   표식을 싣지 않는다.
FACTOR_LAG_SESSIONS = 0     # 계수 available_date 컷오프 기본 랙(세션). 위 docstring 근거
PRICE_LAG_SESSIONS = 0      # 가격 행 컷오프 랙(세션) — 0 이라 `date <= as_of` 와 같다
CONSENSUS_LAG_SESSIONS = 0  # 컨센서스 available_date 컷오프 기본 랙(세션). 아래 v_consensus 근거
FIN_LAG_SESSIONS = 0        # 재무 available_date 컷오프 기본 랙(세션). 아래 v_fin_latest 근거
# TTM 창(4분기)의 period_end 폭 허용 범위(일) — 연속 4분기의 첫·끝 분기말 간격은 273~276일이다.
# 분기 하나가 빠지면 4행 창이 5분기에 걸쳐 365일 이상이 되므로 상한은 그보다 작아야 한다. 400 이던
# 동안 누락 창이 TTM 으로 섰다(실원장 289행, #212) — 정상 창과 누락 창 사이(281~364일)는 실측 0행이다.
TTM_SPAN_MIN_DAYS, TTM_SPAN_MAX_DAYS = 240, 300
# 인접 분기 보고서의 period_end 간격(일) — 실원장 90~92일(비분기말 결산도 분기 간격이다). 현금흐름
# 분기값(누계 − 직전 누계)은 직전 행이 바로 앞 분기일 때만 선다.
QUARTER_GAP_MIN_DAYS, QUARTER_GAP_MAX_DAYS = 80, 100
# 12개월로 보는 사업보고서 기간의 일수(시작일 · 말일 포함, 365 ± 15 — N-85)
FISCAL_YEAR_MIN_DAYS, FISCAL_YEAR_MAX_DAYS = 350, 380
# 무상증자 척도 창의 길이(세션, #249) — `v_credit_balance` 가 권리락일부터 이만큼의 신용잔고 행을
# 가린다. 실원장(2026-09-19 판) 무상증자 631건(권리락일 2019-06 이후)의 권리락일 → 신주 상장일은
# 중앙값 15 · p95 22 · p99 약 35 세션이고, 상장 뒤에도 옛 단위 융자가 상환되는 동안 잔고율 20세션
# 변화가 5세션쯤 위로 튄다(상위 1% 점유 4~8%). 잔고 행 25개를 가리면 워크벤치 기본 graph(잔고 랙 3 ·
# 20세션 창)가 권리락 3세션 뒤부터 46세션 뒤까지 결측이 되어 p95 사건의 상장 뒤 24세션까지 덮는다.
BONUS_SCALE_WINDOW_SESSIONS = 25

# 매크로 이름 → (시그니처, 읽는 테이블). 시그니처는 catalog._MACRO_NAME_RE 규약.
SIGNATURES: dict[str, str] = {
    "v_cum_adj": "v_cum_adj(as_of, lag_override := NULL)",
    "v_adj_price": "v_adj_price(as_of, lag_override := NULL)",
    "v_adj_volume": "v_adj_volume(as_of, lag_override := NULL)",
    "v_firm_mktcap": "v_firm_mktcap(d)",
    "v_adj_price_fwd": "v_adj_price_fwd(as_of, lag_override := NULL)",
    "v_adj_volume_fwd": "v_adj_volume_fwd(as_of, lag_override := NULL)",
    "v_consensus": "v_consensus(as_of, lag_override := NULL)",
    "v_fin_latest": "v_fin_latest(as_of, lag_override := NULL, vintage := 'restated')",
    "v_credit_balance": "v_credit_balance(as_of)",
    "v_unfolded_event": "v_unfolded_event(as_of)",
    "v_adj_close": "v_adj_close(as_of)",
    "v_sector": "v_sector(as_of)",                                  # S25 WICS 주간 스냅샷 as-of
    "v_holder_annual": "v_holder_annual(as_of)",                    # N-93 사업보고서 지분 합
    "v_dividend_annual": "v_dividend_annual(as_of)",                # N-93 사업보고서 배당 법인 줄
    "v_dividend_dps": "v_dividend_dps(as_of)",                      # N-97 주당 배당, 그날 주식 기준
    "v_shares_annual": "v_shares_annual(as_of)",                    # N-94 사업보고서 주식 총수
    "v_treasury_annual": "v_treasury_annual(as_of)",                # N-94 사업보고서 자사주 증감
    "v_short_merged": "v_short_merged(as_of)",                      # N-105 공매도 · 대차 원천 합침
    "v_macro_series": "v_macro_series(as_of)",                      # N-101 매크로 계열
    "v_audit_annual": "v_audit_annual(as_of)",                      # N-104 사업보고서 감사의견
    "v_market_index": "v_market_index(as_of)",                      # N-104 지수를 종목 격자에
    "v_consensus_profit": "v_consensus_profit(as_of)",              # N-104 영업이익 · 순이익 잇기
}
MACRO_INPUTS: dict[str, tuple[str, ...]] = {
    "v_cum_adj": ("price_daily", "adj_factor", "trading_calendar"),
    "v_adj_price": ("price_daily", "adj_factor", "trading_calendar"),
    "v_adj_volume": ("price_daily", "adj_factor", "trading_calendar"),
    "v_firm_mktcap": ("price_daily", "corp_ticker"),
    "v_adj_price_fwd": ("price_daily", "adj_factor", "trading_calendar", "security_span"),
    "v_adj_volume_fwd": ("price_daily", "adj_factor", "trading_calendar", "security_span"),
    "v_consensus": ("consensus_daily", "trading_calendar"),
    "v_fin_latest": ("fin_std", "disclosure_version", "trading_calendar"),
    "v_credit_balance": ("credit_daily", "corp_event", "trading_calendar"),
    "v_unfolded_event": ("adj_factor",),
    "v_adj_close": ("price_adj_daily", "adj_factor"),
    "v_sector": ("sector_snapshot",),
    "v_holder_annual": ("ownership_snapshot",),
    "v_dividend_annual": ("dividend_event", "shares_outstanding", "corp_ticker", "price_daily",
                          "adj_factor"),
    "v_dividend_dps": ("dividend_event", "shares_outstanding", "corp_ticker", "price_daily",
                       "adj_factor", "trading_calendar"),
    "v_shares_annual": ("shares_outstanding", "corp_ticker", "price_daily"),
    "v_treasury_annual": ("treasury_stock", "shares_outstanding", "corp_ticker", "price_daily"),
    "v_short_merged": ("short_daily",),
    "v_macro_series": ("macro_series", "trading_calendar", "universe_daily"),
    "v_audit_annual": ("audit_opinion",),
    "v_market_index": ("index_daily", "universe_daily"),
    "v_consensus_profit": ("consensus_daily", "consensus_matrix"),
}
# 만들지 못해도 카탈로그를 세우는 매크로(N-101) — 그 매크로만 빠지고 `macros_skipped` 에 까닭이 남는다. 연구 체인 밖에서 짓는
# 표를 읽는 뷰만 여기 둔다. 나머지 뷰는 지금처럼 하나라도 깨지면 카탈로그를 교체하지 않는다.
ISOLATED: tuple[str, ...] = ("v_macro_series",)
# 매크로가 다른 매크로를 부르는 경우 — 같은 카탈로그(또는 같은 세션)에 함께 있어야 한다.
MACRO_DEPENDS: dict[str, tuple[str, ...]] = {
    "v_adj_price": ("v_cum_adj",), "v_adj_volume": ("v_cum_adj",),
    "v_dividend_dps": ("v_dividend_annual",)}
# 뷰가 값이 틀려 일부러 가린 행의 표시 열 — 참이면 그 행 값이 NULL 이다. 워크벤치 어댑터는 이 열을
# 셀 종류 MASKED 로 읽고(`SourceSpec.masked_expr`), 실행 결측 정책은 그 셀을 채우지 않는다(#298).
# 무엇을 가리나는 뷰 본문이 정하고, 이 선언과 어댑터 배선이 같은지는 backend 계약 테스트가 본다.
MASK_COLUMNS: dict[str, str] = {"v_credit_balance": "bonus_window", "v_adj_close": "adj_gap"}

# 전방 조정 공통 CTE — `v_adj_price_fwd`·`v_adj_volume_fwd` 가 같은 본문을 쓴다(매크로는 둘,
# 정의는 하나). 계수를 (ticker, span_seq, fold_date) 로 접고(같은 날 두 이벤트 = 곱) 앞에서부터
# 누적한 뒤 ASOF JOIN 으로 '이 날 이전 마지막 접는 세션' 의 누적값을 붙인다 — 행별 GROUP BY 없음.
#
# **누적은 `security_span` 구간 안에서만** 한다(S23, 2026-09-06). 재상장 2종(036220·101970)에서
# 이전 구간의 계수가 새 구간으로 넘어오면 새 구간의 수준이 통째로 틀어진다 — 전방 조정의 앵커는
# 그 구간의 첫 관측이지 폐지 전 옛 구간이 아니다. 구간 부여는 ASOF 이고, 계수 쪽만 **엄격
# 부등호**(`fold_date > first_date`)라 구간 첫날에 접히는 계수는 앵커와 같은 날이 되어 어떤 행에도
# 곱해지지 않는다(그래야 "구간 첫 행 누적 = 1" 이 선다). 구간이 없는 계수는 span_seq −1 로
# 밀어 어떤 가격 행(span_seq ≥ 0)과도 만나지 않게 한다.
# **표 `price_adj_daily`(S23)가 같은 규칙의 저장본**이고, 그 표의 EG3_price_adj_daily 가 매 빌드
# 기본 랙에서 두 산출의 동일성을 증명한다. 표를 읽는 얇은 매크로로 합치지 않은 이유는
# `lag_override` 다 — 기본값 밖 랙에서는 계수 컷오프를 다시 계산해야 하는데 표에는 랙 축이 없다.
# ⑤ 가격 전용 계수(e1.26.0, N-32 ②): `adj_factor.price_resolution='price_only'` 행의
# `price_only_factor`(그날 기준가 ÷ 직전 행 종가)를 **별도 사슬**(po_*)로 같은 fold·구간 규칙에
# 누적하고 조정 OHLC 를 그 누적으로 나눈다. ok 계수 사슬(vis·fac·pre)에 섞지 않는 이유: 섞으면
# 창 곱의 결합 순서가 바뀌어 기존 누적계수가 끝자리에서 흔들릴 수 있고(거래량 축 불변 계약),
# 표(price_adj_daily)도 같은 두 사슬 구조라 비트 동일성이 선다. 출력 열은 늘리지 않는다 —
# `cum_price_only_factor` 는 CTE 안에서만 쓴다(`_asof/` 표본·EG5c 의 열 집합 불변).
_FWD_CTE = """
WITH cut AS (
    SELECT k.date AS cutoff
    FROM (SELECT date, row_number() OVER (ORDER BY date DESC) - 1 AS n
          FROM {trading_calendar} WHERE date <= as_of) k
    WHERE k.n = coalesce(lag_override, {lag_factor})
),
vis AS (
    SELECT ticker, greatest(apply_date, available_date) AS fold_date,
           price_factor, share_factor, available_date
    FROM {adj_factor}
    WHERE factor_ok AND apply_date <= as_of AND available_date <= (SELECT cutoff FROM cut)
),
spn AS (
    SELECT f.ticker, coalesce(s.span_seq, -1) AS span_seq, f.fold_date,
           f.price_factor, f.share_factor, f.available_date
    FROM vis f
    ASOF LEFT JOIN {security_span} s ON s.ticker = f.ticker AND f.fold_date > s.first_date
),
fac AS (
    SELECT ticker, span_seq, fold_date,
           product(price_factor) AS pf, product(share_factor) AS sf,
           max(available_date) AS available_date
    FROM spn
    GROUP BY ticker, span_seq, fold_date
),
pre AS (
    SELECT ticker, span_seq, fold_date,
           product(pf) OVER w AS cum_price_factor,
           product(sf) OVER w AS cum_share_factor,
           max(available_date) OVER w AS available_date
    FROM fac
    WINDOW w AS (PARTITION BY ticker, span_seq ORDER BY fold_date
                 ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
),
po_vis AS (
    SELECT ticker, greatest(apply_date, available_date) AS fold_date,
           price_only_factor, available_date
    FROM {adj_factor}
    WHERE price_resolution = 'price_only' AND apply_date <= as_of
      AND available_date <= (SELECT cutoff FROM cut)
),
po_spn AS (
    SELECT f.ticker, coalesce(s.span_seq, -1) AS span_seq, f.fold_date,
           f.price_only_factor, f.available_date
    FROM po_vis f
    ASOF LEFT JOIN {security_span} s ON s.ticker = f.ticker AND f.fold_date > s.first_date
),
po_fac AS (
    SELECT ticker, span_seq, fold_date, product(price_only_factor) AS pof,
           max(available_date) AS available_date
    FROM po_spn
    GROUP BY ticker, span_seq, fold_date
),
po_pre AS (
    SELECT ticker, span_seq, fold_date,
           product(pof) OVER pw AS cum_price_only_factor,
           max(available_date) OVER pw AS available_date
    FROM po_fac
    WINDOW pw AS (PARTITION BY ticker, span_seq ORDER BY fold_date
                 ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
),
px AS (
    SELECT p.*, coalesce(s.span_seq, 0) AS span_seq
    FROM (SELECT * FROM {price_daily} WHERE date <= as_of) p
    ASOF LEFT JOIN {security_span} s ON s.ticker = p.ticker AND p.date >= s.first_date
),
fwd AS (
    SELECT p.ticker, p.date, p.open, p.high, p.low, p.close, p.volume_shr, p.price_kind,
           p.basis, p.corp_action_pending,
           coalesce(c.cum_price_factor, 1) AS cum_price_factor,
           coalesce(c.cum_share_factor, 1) AS cum_share_factor,
           coalesce(q.cum_price_only_factor, 1) AS cum_price_only_factor,
           greatest(p.date, coalesce(c.available_date, p.date),
                    coalesce(q.available_date, p.date)) AS available_date
    FROM px p
    ASOF LEFT JOIN pre c
      ON c.ticker = p.ticker AND c.span_seq = p.span_seq AND p.date >= c.fold_date
    ASOF LEFT JOIN po_pre q
      ON q.ticker = p.ticker AND q.span_seq = p.span_seq AND p.date >= q.fold_date
)
"""

# ── 사업보고서 표 뷰(N-93) — 그날 최근 사업보고서 한 줄 ─────────────────────────────────
# 정기보고서 표(S15 · S16)는 한 보고서가 주주 · 주식 종류마다 여러 줄이고 원장 대장이 줄 고르기를
# 소비자에게 맡겼다. 두 뷰가 그 규칙을 한 곳에서 정한다.
#   규칙 1  그날까지 공개된 사업보고서(`reprt_code='11011'`) 가운데 가장 최근 사업연도 보고서를 먼저
#           고른다 — 보고서 = (법인, 사업연도, 공개일). 줄 고르기는 그 안에서 하고, 읽을 줄이 없으면
#           빈 값이다(옛 해 값으로 돌아가지 않는다). 이미 보인(같은 날 포함) 연도보다 옛 연도 보고서는
#           행을 내지 않는다 — 늦게 낸 옛 연도 보고서가 최신 값을 덮지 않는다.
#   규칙 2  더하는 값은 같은 사업연도에 접수번호가 둘 이상이면 빈 값이다. 원장 표 grain 에 접수번호가
#           없어 두 보고서의 같은 주주 줄이 한쪽에만 남는다(`ownership_snapshot.sql` 의 `folded`).
#           첫 판도 비우므로 그 빈 값은 원장의 지금 상태(뒤 판이 있다)로 정한 것이다 — 값이 새지는 않는다.
#   규칙 3  종류 이름을 읽을 수 없는 줄(같음표 · 오타 · 칸이 밀린 이름 · 숫자)에 지분이 남아 있으면 합은
#           빈 값이다. 보통주가 아닌 것이 분명한 이름은 그냥 뺀다.
# 종류 이름은 공백을 뗀 뒤 판정한다. 이름에 '보통'이 있으면 `MIXED_KIND_WORDS` 가 함께 있을 때 두 종류를
# 한 줄에 묶은 것이라 모름('보통주,전환우선주' · '보통주/종류주식'), '보통주외'면 보통주가 아님, 그 밖에는
# '없' · 'DR' 이 있어도 보통주다(의결권이 막힌 상호주 '의결권 없는 보통주', '보통주(DR)'). '보통'이 없으면
# `NON_COMMON_KIND_WORDS` 가 있을 때 아님, '의결권'으로 시작하면 보통주('의결권있는주식'), 나머지는 모름.
# 원장 S05 · S16 종류 어휘(`rules_s05.COMMON_KINDS`,
# 명시 문자열)는 '의결권 있는 주식'을 모호로 두지만 이 표에서는 그 이름만 쓰고 '보통주' 줄이 없는
# 사업보고서가 843 개라(11-27 사본) 보통주 자리로 읽는다.
NON_COMMON_KIND_WORDS: tuple[str, ...] = (
    "우선", "종류주", "없", "무의결", "의결권무", "보통주외", "기타주식", "DR", "예탁", "상환",
    "전환", "사채")
MIXED_KIND_WORDS: tuple[str, ...] = ("우선", "종류주", "상환", "전환")
_KIND = "regexp_replace({column}, '\\s', '', 'g')"


def kind_class_sql(column: str) -> str:
    """종류 이름 칸을 'other'(보통주가 아닌 것이 분명) · 'common' · 'unknown' 으로 가르는 CASE 식."""
    name = _KIND.format(column=column)
    mixed = " OR ".join(f"{name} LIKE '%{word}%'" for word in MIXED_KIND_WORDS)
    other = " OR ".join(f"{name} LIKE '%{word}%'" for word in NON_COMMON_KIND_WORDS)
    return (f"CASE WHEN {name} LIKE '%보통%' THEN (CASE WHEN {mixed} THEN 'unknown' "
            f"WHEN {name} LIKE '%보통주외%' THEN 'other' ELSE 'common' END) "
            f"WHEN {other} THEN 'other' "
            f"WHEN {name} LIKE '의결권%' THEN 'common' "
            "ELSE 'unknown' END")


# 보고서(법인, 사업연도, 공개일) 가운데 공개일 순으로 이미 보인 연도의 최댓값과 같은 보고서만 남긴다.
_ANNUAL_FRONTIER = (
    "QUALIFY bsns_year = max(bsns_year) OVER (PARTITION BY corp_code ORDER BY available_date "
    "RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)")
# 지분율 합 칸과 함께 보통주 줄 가운데 가장 큰 한 줄(최대주주 쪽 한 명 기준, N-104)도 낸다 - 빈 값 규칙은 같다.
_HOLDER_ANNUAL = f"""
WITH r AS (
    SELECT o.corp_code, o.bsns_year, o.rcept_no, o.stlm_dt, o.available_date, o.trmend_rate_pct,
           {kind_class_sql('o.stock_knd')} AS kind,
           count(DISTINCT o.rcept_no) OVER (PARTITION BY o.corp_code, o.bsns_year) AS n_rcept_year
    FROM {{ownership_snapshot}} o
    WHERE o.reprt_code = '11011' AND o.available_date IS NOT NULL
),
rep AS (
    SELECT corp_code, bsns_year, available_date,
           max(rcept_no) AS rcept_no, max(stlm_dt) AS stlm_dt, max(n_rcept_year) AS n_rcept_year,
           sum(trmend_rate_pct) FILTER (WHERE kind = 'common') AS common_sum,
           max(trmend_rate_pct) FILTER (WHERE kind = 'common') AS common_max,
           count(*) FILTER (WHERE kind = 'unknown' AND trmend_rate_pct <> 0) AS n_unknown
    FROM r
    GROUP BY corp_code, bsns_year, available_date
    {_ANNUAL_FRONTIER}
)
SELECT corp_code, bsns_year, rcept_no, stlm_dt, available_date,
       CASE WHEN n_rcept_year > 1 OR n_unknown > 0 THEN NULL
            ELSE CAST(common_sum AS DOUBLE) END                      AS largest_holder_stake_pct,
       CASE WHEN n_rcept_year > 1 OR n_unknown > 0 THEN NULL
            ELSE CAST(common_max AS DOUBLE) END                      AS largest_holder_max_stake_pct,
       CASE WHEN n_rcept_year > 1 THEN 'multi_rcept'
            WHEN n_unknown > 0 THEN 'unknown_kind'
            WHEN common_sum IS NULL THEN 'no_common_row' END          AS stake_blank_reason
FROM rep
WHERE available_date <= as_of
"""
# 단위를 틀리게 적은 보고서(규칙 10 · 11 · 12, N-94)를 가리는 잣대 — 보고서 공개일 이전 20일 안의 마지막
# 가격 행에서 읽은 보통주 상장주식수 · 시가총액이다. 법인에 보통주 티커가 여럿이면 큰 값을 쓰고, 못 찾으면
# 잣대가 없어 검사하지 않는다. 주식 수 칸이 상장주식수의 500배 이상이면 단위 오류로 본다(11-27 사본의
# 보고서들은 거의 정확히 1,000배 · 100만 배였고 정상 보고서는 50배를 넘지 않았다).
_LISTING_WINDOW_DAYS = 20
_UNIT_MISMATCH_RATIO = 500


def _listing_cte(*reports: str) -> str:
    """CTE `listing` — `reports`(corp_code · available_date 열이 있는 CTE)의 공개일마다 보통주 상장주식수 ·
    시가총액 · 종가."""
    pairs = " UNION ".join(f"SELECT corp_code, available_date FROM {r}" for r in reports)
    return f"""listing AS (
    SELECT q.corp_code, q.available_date,
           max(p.shares_out) AS listed_shr, max(p.mktcap_krw) AS mktcap_krw, max(p.close) AS close_krw
    FROM ({pairs}) q
    JOIN {{corp_ticker}} t ON t.corp_code = q.corp_code AND t.is_common
    ASOF JOIN {{price_daily}} p ON p.ticker = t.ticker AND q.available_date >= p.date
    WHERE q.available_date - p.date <= {_LISTING_WINDOW_DAYS}
    GROUP BY q.corp_code, q.available_date
)"""


# 주식 총수 표(S16)는 (법인, 사업연도, 보고서, 종류)마다 한 줄이다. CTE `sh` 는 보고서마다 보통주 줄 하나를
# 고른다 — 보통주로 읽히는 줄이 둘이면 발행주식수가 큰 줄이고, 보통주 줄이 없으면 아무 줄 하나에
# is_common_row = false 를 단다. `v_shares_annual` 과 `v_treasury_annual`(규칙 7 · 12)이 같은 정의를 쓴다.
_SHARES_REPORT = f"""sh AS (
    SELECT corp_code, bsns_year, rcept_no, stlm_dt, available_date, se,
           issued_shr, treasury_shr, distributed_shr,
           {kind_class_sql('se')} = 'common' AS is_common_row
    FROM {{shares_outstanding}}
    WHERE reprt_code = '11011' AND available_date IS NOT NULL
    QUALIFY row_number() OVER (PARTITION BY corp_code, bsns_year, available_date
                               ORDER BY is_common_row DESC, issued_shr DESC NULLS LAST, se) = 1
)"""


def _shares_unit_bad(s: str, listed: str) -> str:
    """규칙 10 — 주식 수 세 칸 가운데 하나라도 상장주식수의 500배 이상."""
    cells = ", ".join(f"coalesce({s}.{c}, 0)" for c in ("issued_shr", "treasury_shr", "distributed_shr"))
    return f"({listed} > 0 AND greatest({cells}) >= {_UNIT_MISMATCH_RATIO} * {listed})"


def _shares_treasury(s: str) -> str:
    """규칙 8 — 자기주식수가 '-' 이고 유통주식수가 발행주식수와 같으면 0."""
    return (f"coalesce({s}.treasury_shr, "
            f"CASE WHEN {s}.distributed_shr = {s}.issued_shr THEN 0 END)")


_SHARES_ANNUAL = f"""
WITH {_SHARES_REPORT},
rep AS (SELECT * FROM sh {_ANNUAL_FRONTIER}),
{_listing_cte("rep")},
j AS (
    SELECT rep.*, l.listed_shr,
           CASE WHEN NOT rep.is_common_row THEN 'no_common_row'
                WHEN {_shares_unit_bad('rep', 'l.listed_shr')} THEN 'unit_mismatch'
           END AS shares_blank_reason
    FROM rep LEFT JOIN listing l USING (corp_code, available_date)
)
SELECT corp_code, bsns_year, rcept_no, stlm_dt, available_date,
       CASE WHEN shares_blank_reason IS NULL THEN CAST(issued_shr AS DOUBLE) END      AS issued_shr,
       CASE WHEN shares_blank_reason IS NULL THEN CAST({_shares_treasury('j')} AS DOUBLE) END
                                                                                     AS treasury_shr,
       CASE WHEN shares_blank_reason IS NULL THEN CAST(distributed_shr AS DOUBLE) END AS distributed_shr,
       CAST(listed_shr AS DOUBLE)                                                    AS listed_shr,
       shares_blank_reason
FROM j
WHERE available_date <= as_of
"""
# 자사주 표(S16)는 (법인, 사업연도, 보고서, 취득방법 3축, 종류)마다 한 줄이고 소계 줄과 빈 줄('-')이 함께
# 실린다. 보통주 잎 줄(acqs_mth3 이 '소계' · '-' 가 아닌 줄)만 더한다 (N-94).
#   규칙 4  처분 · 소각은 크기로 읽는다(음수로 적은 보고서가 있다).
#   규칙 5  신탁이 회사로 옮긴 주식(현물보유량 취득)은 새 매수가 아니다. 옮긴 수량 = min(현물보유량 취득,
#           신탁에서 나간 수량)이고, 신탁에서 나간 수량은 신탁 줄(수탁자보유물량)의 처분 → 처분이 비었으면
#           신탁 줄의 기초 + 취득 − 소각 − 기말 → 신탁 줄이 통째로 비었으면 전년 사업보고서의 신탁 기말이다.
#           단 신탁 줄이 비었는데 기초 합이 전년 기말 합과 같으면 회사가 신탁 잔고를 이미 기초에 넣은 것이라
#           옮긴 수량은 0 이다(#767 재검토 중 1 — 그해 취득은 실제 매수다).
#           취득에서 옮긴 수량을 빼고, 처분에서는 신탁 처분이 적혀 있을 때만 같은 만큼 뺀다.
#   규칙 6  읽을 잎 줄이 있으면 '-' 는 0 이다.
#   규칙 7  읽을 잎 줄이 없으면 주식 총수 표의 자기주식수가 올해와 전년 모두 없거나 0 일 때만 0 이다.
#   규칙 12 기말 합이 같은 보고서 자기주식수(규칙 8 · 10 을 거친 값)의 500배 이상이거나 취득 · 처분이
#           상장주식수보다 크면 세 칸 모두 빈 값이다. 소각은 상장주식수를 줄이므로 뒤 조건에서 뺀다.
#   규칙 2 · 3 은 `v_holder_annual` 과 같다.
# N-98(#764 검토) — 같은 보고서 · 전년 보고서의 숫자와 어긋나는 값
#   음수 처분이 같은 보고서 다른 줄의 양수 처분과 크기가 같으면 옮겨 적은 것이라 둘 다 처분에서 뺀다(규칙 4 앞).
#   그렇게 계산한 취득이나 처분이 음수면 빈 값(`negative_flow`).
#   기말 합이 자기주식수의 꼭 2배이고 거래가 적혀 있으면 같은 물량을 두 줄에 적은 것이라 빈 값
#   (`double_counted`). 거래가 없으면 0 이다(기초 ≠ 기말이면 아래 `flow_missing` 이 막는다).
#   적힌 취득 · 처분 · 소각(옮긴 수량을 빼기 전)이 모두 0 인데 기초 합 ≠ 기말 합이면 거래를 적지 않은 것이라
#   빈 값(`flow_missing`).
#   기초가 비었고 적힌 취득 = 기말이며, 전년 사업보고서 기말이나 주식 총수 표의 자기주식수(전년 · 올해 모두)도
#   그 수면 보유량을 취득 칸에 적은 것이라 빈 값(`holding_as_acquired`). 전년 표는 올해 공개일까지 공개된
#   것만 본다. 전년 표가 없거나 수가 다르면 첫해 취득으로 둔다.
_TREASURY_ANNUAL = f"""
WITH t AS (
    SELECT corp_code, bsns_year, rcept_no, stlm_dt, available_date, acqs_mth3,
           {kind_class_sql('stock_knd')} AS kind,
           coalesce(acqs_mth3, '-') NOT IN ('소계', '-') AS leaf,
           begin_shr, acquired_shr, disposed_shr, abs(disposed_shr) AS disposed_abs,
           abs(retired_shr) AS retired_abs, end_shr,
           coalesce(begin_shr, acquired_shr, disposed_shr, retired_shr, end_shr) IS NOT NULL AS written,
           (coalesce(begin_shr, 0) <> 0 OR coalesce(acquired_shr, 0) <> 0
            OR coalesce(disposed_shr, 0) <> 0 OR coalesce(retired_shr, 0) <> 0
            OR coalesce(end_shr, 0) <> 0) AS nonzero,
           count(DISTINCT rcept_no) OVER (PARTITION BY corp_code, bsns_year) AS n_rcept_year
    FROM {{treasury_stock}}
    WHERE reprt_code = '11011' AND available_date IS NOT NULL
),
rep AS (
    SELECT corp_code, bsns_year, available_date,
           max(rcept_no) AS rcept_no, max(stlm_dt) AS stlm_dt, max(n_rcept_year) AS n_rcept_year,
           CAST(TRY_CAST(bsns_year AS INTEGER) - 1 AS VARCHAR) AS prev_year,
           count(*) FILTER (WHERE kind = 'common' AND leaf) AS n_leaf,
           count(*) FILTER (WHERE kind = 'unknown' AND nonzero) AS n_unknown,
           coalesce(sum(acquired_shr) FILTER (WHERE kind = 'common' AND leaf), 0) AS acq,
           coalesce(sum(disposed_abs) FILTER (WHERE kind = 'common' AND leaf), 0) AS disp,
           coalesce(sum(retired_abs) FILTER (WHERE kind = 'common' AND leaf), 0) AS ret,
           coalesce(sum(end_shr) FILTER (WHERE kind = 'common' AND leaf), 0) AS end_sum,
           coalesce(sum(begin_shr) FILTER (WHERE kind = 'common' AND leaf), 0) AS begin_sum,
           coalesce(sum(acquired_shr) FILTER (WHERE kind = 'common' AND acqs_mth3 = '현물보유량'), 0)
                                                                             AS moved_in,
           sum(disposed_abs) FILTER (WHERE kind = 'common' AND acqs_mth3 = '수탁자보유물량') AS trust_disp,
           count(*) FILTER (WHERE kind = 'common' AND acqs_mth3 = '수탁자보유물량' AND written)
                                                                             AS n_trust_written,
           coalesce(sum(coalesce(begin_shr, 0) + coalesce(acquired_shr, 0) - coalesce(retired_abs, 0)
                        - coalesce(end_shr, 0))
                    FILTER (WHERE kind = 'common' AND acqs_mth3 = '수탁자보유물량'), 0) AS trust_flow
    FROM t
    GROUP BY corp_code, bsns_year, available_date
    {_ANNUAL_FRONTIER}
),
prev_trust AS (
    SELECT corp_code, bsns_year, available_date, sum(end_shr) AS trust_end
    FROM t
    WHERE kind = 'common' AND acqs_mth3 = '수탁자보유물량'
    GROUP BY corp_code, bsns_year, available_date
),
prev_end AS (
    SELECT corp_code, bsns_year, available_date, sum(end_shr) AS end_sum
    FROM t
    WHERE kind = 'common' AND leaf
    GROUP BY corp_code, bsns_year, available_date
),
cancel AS (
    SELECT n.corp_code, n.bsns_year, n.available_date, sum(-n.disposed_shr) AS cancelled
    FROM t n
    WHERE n.kind = 'common' AND n.leaf AND n.disposed_shr < 0
      AND EXISTS (SELECT 1 FROM t p
                  WHERE p.corp_code = n.corp_code AND p.bsns_year = n.bsns_year
                    AND p.available_date = n.available_date AND p.kind = 'common' AND p.leaf
                    AND p.disposed_shr = -n.disposed_shr)
    GROUP BY n.corp_code, n.bsns_year, n.available_date
),
{_SHARES_REPORT},
held AS (
    SELECT r.corp_code, r.bsns_year, r.available_date,
           bool_or(coalesce(s.treasury_shr, 0) <> 0) AS held
    FROM rep r
    JOIN sh s ON s.corp_code = r.corp_code AND s.is_common_row
             AND s.bsns_year IN (r.bsns_year, r.prev_year) AND s.available_date <= r.available_date
    WHERE r.n_leaf = 0
    GROUP BY r.corp_code, r.bsns_year, r.available_date
),
{_listing_cte("rep")},
j AS (
    SELECT rep.*, pt.trust_end AS prev_trust_end, pe.end_sum AS prev_end_sum,
           coalesce(c.cancelled, 0) AS cancelled, coalesce(h.held, false) AS held, l.listed_shr,
           CASE WHEN {_shares_unit_bad('s', 'l.listed_shr')} THEN NULL ELSE {_shares_treasury('s')} END
                                                                             AS shares_treasury,
           CASE WHEN ps.is_common_row THEN {_shares_treasury('ps')} END   AS prev_shares_treasury
    FROM rep
    ASOF LEFT JOIN prev_trust pt
           ON pt.corp_code = rep.corp_code AND pt.bsns_year = rep.prev_year
          AND rep.available_date >= pt.available_date
    ASOF LEFT JOIN prev_end pe
           ON pe.corp_code = rep.corp_code AND pe.bsns_year = rep.prev_year
          AND rep.available_date >= pe.available_date
    LEFT JOIN cancel c
           ON c.corp_code = rep.corp_code AND c.bsns_year = rep.bsns_year
          AND c.available_date = rep.available_date
    LEFT JOIN held h
           ON h.corp_code = rep.corp_code AND h.bsns_year = rep.bsns_year
          AND h.available_date = rep.available_date
    LEFT JOIN listing l ON l.corp_code = rep.corp_code AND l.available_date = rep.available_date
    LEFT JOIN sh s
           ON s.corp_code = rep.corp_code AND s.bsns_year = rep.bsns_year
          AND s.available_date = rep.available_date AND s.is_common_row
    ASOF LEFT JOIN sh ps
           ON ps.corp_code = rep.corp_code AND ps.bsns_year = rep.prev_year
          AND rep.available_date >= ps.available_date
),
moved AS (
    SELECT *,
           greatest(least(moved_in,
                          CASE WHEN trust_disp IS NOT NULL THEN trust_disp
                               WHEN n_trust_written > 0 THEN trust_flow
                               WHEN begin_sum = prev_end_sum THEN 0
                               ELSE coalesce(prev_trust_end, 0) END), 0) AS moved_net
    FROM j
),
v AS (
    SELECT *, acq - moved_net AS acquired,
           disp - 2 * cancelled - CASE WHEN trust_disp IS NOT NULL THEN moved_net ELSE 0 END AS disposed
    FROM moved
),
out AS (
    SELECT *,
           CASE WHEN n_rcept_year > 1 THEN 'multi_rcept'
                WHEN n_unknown > 0 THEN 'unknown_kind'
                WHEN n_leaf = 0 AND held THEN 'no_rows_held'
                WHEN acquired < 0 OR disposed < 0 THEN 'negative_flow'
                WHEN (shares_treasury > 0 AND end_sum >= {_UNIT_MISMATCH_RATIO} * shares_treasury)
                  OR (listed_shr > 0 AND greatest(acquired, disposed) > listed_shr) THEN 'unit_mismatch'
                WHEN shares_treasury > 0 AND end_sum = 2 * shares_treasury
                 AND (acq <> 0 OR disp <> 0 OR ret <> 0) THEN 'double_counted'
                WHEN n_leaf > 0 AND acq = 0 AND disp = 0 AND ret = 0
                 AND begin_sum <> end_sum THEN 'flow_missing'
                WHEN begin_sum = 0 AND acq > 0 AND acq = end_sum
                 AND (prev_end_sum = end_sum
                      OR (shares_treasury = end_sum AND prev_shares_treasury = end_sum))
                     THEN 'holding_as_acquired'
           END AS treasury_blank_reason
    FROM v
)
SELECT corp_code, bsns_year, rcept_no, stlm_dt, available_date,
       CASE WHEN treasury_blank_reason IS NULL THEN CAST(acquired AS DOUBLE) END AS acquired_shr,
       CASE WHEN treasury_blank_reason IS NULL THEN CAST(disposed AS DOUBLE) END AS disposed_shr,
       CASE WHEN treasury_blank_reason IS NULL THEN CAST(ret AS DOUBLE) END      AS retired_shr,
       treasury_blank_reason
FROM out
WHERE available_date <= as_of
"""
# 배당 표는 (법인, 사업연도, 보고서, 종류)마다 한 줄이고 법인 값(배당성향 · 현금배당금 총액)은 종류 '-'
# 줄에만 있다. 배당성향은 회사가 적은 값 그대로다. 총액은(N-94)
#   규칙 9  비었고 같은 보고서의 주당 현금배당도 모두 없으면 0, 주당 배당(종류 '-' 줄 포함)은 있는데 총액이
#           없거나 0 이면 빈 값.
#   음수는 빈 값이다 — 주당순손실 같은 다른 숫자가 든 보고서가 있어 크기로 읽지 않는다.
#   규칙 11 그날 보통주 시가총액보다 크면 단위 오류라 빈 값.
#   N-98 총액이 0 인데 같은 보고서에 배당성향이나 배당수익률이 0 이 아니게 적혀 있으면 빈 값
#           (`ratio_without_total`). 배당 표를 통째로 비운 회사는 원장만으로 가릴 수 없어 0 이다.
# 보통주 주당 현금배당(N-97, 같은 보고서 안에서 위에서부터)
#   ① 보통주로 읽히는 줄(값이 다른 줄이 둘이면 큰 값) ② 법인 줄 '-' ③ 종류를 못 읽는 이름의 줄 —
#      '중간' · '분기'가 든 줄의 합에 나머지 줄의 최댓값을 더한다('중간배당' + '기말배당').
#   ④ 우선주 등에만 값이 있으면 보통주는 배당이 없던 해다(⑥과 같다). 단 총액 ÷ (적힌 배당금 × 같은 해
#      주식 총수 표의 보통주 유통주식수)가 0.9 ~ 1.1 이면 보통주 배당을 우선주 줄에 적은 것이라 그 값을
#      쓴다(#765 검토 중 1 — 11-27 사본 19 보고서는 0.99 ~ 1.00, 우선주만 배당한 40 보고서는 0.39 이하).
#   ⑤ 주당 값이 어느 줄에도 없는데 총액이 있으면 빈 값(`total_without_dps`).
#   ⑥ 배당이 없던 해는 `_NO_DIVIDEND_DPS_IS_ZERO` 가 정한다 — 참이면 0(배당 총액과 같은 뜻), 거짓이면
#      빈 값(`no_dividend`).
#   ⑦ 음수가 적힌 보고서(`negative`)와 공개일 무렵 보통주 종가보다 큰 값(`over_price`)은 빈 값.
#   ⑧ 적힌 값은 결산일 주식 기준이다(#765 검토 중 2 — 11-27 사본에서 결산일과 접수일 사이에 주식 수가
#      바뀐 100 보고서 중 결산일 기준 95 · 접수일 기준 3 · 가릴 수 없음 2, #765 재검토). 그 사이에 보통주
#      주식 수가 바뀌었으면(`_DPS_SHARE_EVENTS`) 계수로 나눠 공개일 주식 기준으로 맞춘다. 단 계수가 1.5
#      이상이거나 1/1.5 이하이고 총액 ÷ (적힌 값 × 결산일 보통주 상장주식수 × 계수)가 0.9 ~ 1.1 이면 이미
#      새 기준으로 적은 것이라 나누지 않는다(접수일 기준 3 보고서, #765 재검토 경 1). 계수가 그보다 1 에
#      가까우면 우선주 배당이 총액의 30% 쯤인 회사의 작은 무상증자와 가려지지 않고, 접수일 상장주식수로는
#      신주 상장이 늦은 보고서까지 걸린다. 총액이나 결산일 상장주식수가 없으면 나눈다. ⑦의 종가 비교도
#      맞춘 값으로 한다.
#      공개일 뒤 사건은 `v_dividend_dps` 가 사건마다 한 줄씩 더 나눈다(줄 날짜는 그 주석).
#   ⑨ 고른 값이 없는데(0 이 될 자리) 우선주 등이 아닌 줄의 배당수익률이 0 이 아니거나, 주당 배당이 어느 줄에도
#      없는데 배당성향이나 어느 줄 수익률이 0 이 아니면 빈 값(`ratio_without_dps`, N-98 고칠 것 5). 우선주에만
#      배당한 해의 배당성향 · 우선주 줄 수익률은 우선주 배당이라 0 그대로다.
_NO_DIVIDEND_DPS_IS_ZERO = True
_NO_DIVIDEND_DPS_REASON = "" if _NO_DIVIDEND_DPS_IS_ZERO else "WHEN dps_pick IS NULL THEN 'no_dividend'"
# 보통주 주식 수가 바뀐 사건 — factor_ok 이고 주식수 계수(이후 ÷ 이전)가 1 이 아닌 조정계수만(인적분할
# 처럼 가격만 바뀐 사건은 factor_ok 가 아니거나 계수 1 이라 빠진다). 날짜는 적용일과 공개일 중 늦은 날
# (주식 수가 실제로 바뀌고 알려진 날)이고 같은 날 여러 성분은 곱한다. 법인에 보통주 티커가 여럿이면 큰
# 계수를 쓴다(11-27 사본에는 없다). `on_apply` 는 계수가 적용일까지 공개됐는지다(`v_dividend_dps` 줄 날짜).
_DPS_SHARE_EVENTS = """fx AS (
    SELECT corp_code, eff_date, max(sf) AS sf, bool_and(on_apply) AS on_apply
    FROM (SELECT t.corp_code, f.ticker, greatest(f.apply_date, f.available_date) AS eff_date,
                 product(f.share_factor) AS sf, bool_and(f.available_date <= f.apply_date) AS on_apply
          FROM {adj_factor} f JOIN {corp_ticker} t ON t.ticker = f.ticker AND t.is_common
          WHERE f.factor_ok
          GROUP BY t.corp_code, f.ticker, eff_date)
    WHERE sf <> 1
    GROUP BY corp_code, eff_date
)"""
_DIVIDEND_ANNUAL = f"""
WITH d AS (
    SELECT *, CASE WHEN stock_knd = '-' THEN 'corp' ELSE {kind_class_sql('stock_knd')} END AS kind,
           regexp_matches(coalesce(stock_knd, ''), '중간|분기') AS interim
    FROM {{dividend_event}}
    WHERE reprt_code = '11011' AND available_date IS NOT NULL
),
rep AS (
    SELECT corp_code, bsns_year, available_date,
           max(rcept_no) AS rcept_no, max(stlm_dt) AS stlm_dt,
           max(payout_pct) FILTER (WHERE kind = 'corp') AS payout_pct,
           max(cash_total_krw) FILTER (WHERE kind = 'corp') AS cash_total_krw,
           count(*) FILTER (WHERE kind = 'corp') AS n_corp_row,
           count(*) FILTER (WHERE dps_krw > 0) AS n_dps,
           count(*) FILTER (WHERE coalesce(yield_pct, 0) <> 0) AS n_yield,
           count(*) FILTER (WHERE coalesce(yield_pct, 0) <> 0 AND kind <> 'other') AS n_yield_common,
           min(dps_krw) AS dps_min,
           max(dps_krw) FILTER (WHERE kind = 'common' AND dps_krw > 0) AS dps_common,
           max(dps_krw) FILTER (WHERE kind = 'corp' AND dps_krw > 0) AS dps_corp,
           max(dps_krw) FILTER (WHERE kind = 'other' AND dps_krw > 0) AS dps_other,
           coalesce(sum(dps_krw) FILTER (WHERE kind = 'unknown' AND dps_krw > 0 AND interim), 0)
           + coalesce(max(dps_krw) FILTER (WHERE kind = 'unknown' AND dps_krw > 0 AND NOT interim), 0)
                                                                             AS dps_unknown
    FROM d
    GROUP BY corp_code, bsns_year, available_date
    {_ANNUAL_FRONTIER}
),
{_SHARES_REPORT},
{_DPS_SHARE_EVENTS},
fx_rep AS (
    SELECT rep.corp_code, rep.available_date, rep.stlm_dt, product(fx.sf) AS sf
    FROM rep JOIN fx ON fx.corp_code = rep.corp_code
     AND fx.eff_date > coalesce(rep.stlm_dt, rep.available_date) AND fx.eff_date <= rep.available_date
    GROUP BY rep.corp_code, rep.available_date, rep.stlm_dt
),
stlm AS (SELECT corp_code, stlm_dt AS available_date FROM fx_rep),
{_listing_cte("rep", "stlm")},
j AS (
    SELECT rep.*, l.close_krw, coalesce(b.sf, 1) AS sf_between, ls.listed_shr AS stlm_shr,
           CASE WHEN dps_common > 0 THEN dps_common WHEN dps_corp > 0 THEN dps_corp
                WHEN dps_unknown > 0 THEN dps_unknown
                WHEN dps_other > 0 AND sh.is_common_row AND sh.distributed_shr > 0
                 AND cash_total_krw / (dps_other * sh.distributed_shr) BETWEEN 0.9 AND 1.1
                     THEN dps_other END AS dps_pick,
           CASE WHEN n_corp_row = 0 THEN 'no_corp_row'
                WHEN cash_total_krw < 0 THEN 'negative'
                WHEN coalesce(cash_total_krw, 0) = 0 AND n_dps > 0 THEN 'dps_without_total'
                WHEN coalesce(cash_total_krw, 0) = 0
                 AND (coalesce(payout_pct, 0) <> 0 OR n_yield > 0) THEN 'ratio_without_total'
                WHEN l.mktcap_krw > 0 AND cash_total_krw > l.mktcap_krw THEN 'unit_mismatch'
           END AS total_blank_reason
    FROM rep LEFT JOIN listing l USING (corp_code, available_date)
    LEFT JOIN fx_rep b USING (corp_code, available_date)
    LEFT JOIN listing ls ON ls.corp_code = rep.corp_code AND ls.available_date = b.stlm_dt
    ASOF LEFT JOIN sh ON sh.corp_code = rep.corp_code AND sh.bsns_year = rep.bsns_year
                     AND rep.available_date >= sh.available_date
),
j2 AS (
    SELECT * REPLACE (CASE WHEN (sf_between >= 1.5 OR sf_between <= 1 / 1.5)
                            AND cash_total_krw / (dps_pick * stlm_shr * sf_between) BETWEEN 0.9 AND 1.1
                           THEN 1 ELSE sf_between END AS sf_between)
    FROM j
),
k AS (
    SELECT *, dps_pick / sf_between AS dps_now,
           CASE WHEN dps_min < 0 THEN 'negative'
                WHEN dps_pick IS NULL AND n_dps = 0 AND cash_total_krw > 0 THEN 'total_without_dps'
                WHEN close_krw > 0 AND dps_pick / sf_between > close_krw THEN 'over_price'
                WHEN dps_pick IS NULL AND (n_yield_common > 0
                     OR (n_dps = 0 AND (coalesce(payout_pct, 0) <> 0 OR n_yield > 0)))
                     THEN 'ratio_without_dps'
                {_NO_DIVIDEND_DPS_REASON}
           END AS dps_blank_reason
    FROM j2
)
SELECT corp_code, bsns_year, rcept_no, stlm_dt, available_date,
       CAST(payout_pct AS DOUBLE) AS payout_pct,
       CASE WHEN n_corp_row = 0 THEN 'no_corp_row'
            WHEN payout_pct IS NULL THEN 'blank' END AS payout_blank_reason,
       CASE WHEN total_blank_reason IS NULL THEN CAST(coalesce(cash_total_krw, 0) AS DOUBLE) END
                                                    AS cash_total_krw,
       total_blank_reason,
       CASE WHEN dps_blank_reason IS NULL THEN CAST(coalesce(dps_now, 0) AS DOUBLE) END AS dps_krw,
       dps_blank_reason
FROM k
WHERE available_date <= as_of
"""
# 주당 배당의 그날 주식 기준 판(N-97 ⑧) — `v_dividend_annual` 의 보고서 줄에 더해, 공개일 뒤 다음 보고서가
# 보이기 전에 보통주 주식 수가 바뀐 사건(적용일 ≤ as_of)마다 그때까지 계수를 곱해 나눈 줄을 낸다. 0 · 빈 값은
# 나눠도 같아 줄을 더하지 않는다. 줄 날짜는 적용일의 직전 거래일이라(#765 검토 분할 날) 원천 랙 1세션을
# 지나 적용일부터 보여, 적용일 종가와 같은 주식 기준이다 — 분할 · 병합은 미리 공시되고 그날 기준가가 이미
# 새 기준이다. 계수가 적용일 뒤에 공개된 사건은 공개일 그대로다. 줄 날짜가 보고서 공개일보다 이르면(휴장일
# 접수) 공개일로 올리고, 한 날짜에 줄이 둘이면 나중 사건까지 나눈 새 기준 한 줄만 남긴다. 랙을 1세션이
# 아닌 값으로 바꿔 읽으면 분할 날이 그만큼 어긋난다.
_DIVIDEND_DPS = f"""
WITH r AS (
    SELECT corp_code, bsns_year, rcept_no, stlm_dt, available_date, dps_krw, dps_blank_reason,
           lead(available_date) OVER (PARTITION BY corp_code ORDER BY available_date) AS next_date
    FROM v_dividend_annual(as_of)
),
{_DPS_SHARE_EVENTS},
ev AS (
    SELECT fx.corp_code, fx.eff_date, fx.sf,
           CASE WHEN fx.on_apply THEN coalesce(c.date, fx.eff_date) ELSE fx.eff_date END AS row_date
    FROM fx ASOF LEFT JOIN {{trading_calendar}} c ON fx.eff_date > c.date
    WHERE fx.eff_date <= as_of
),
u AS (
    SELECT corp_code, bsns_year, rcept_no, stlm_dt, available_date, dps_krw, dps_blank_reason,
           NULL::DATE AS eff_date
    FROM r
    UNION ALL
    SELECT r.corp_code, r.bsns_year, r.rcept_no, r.stlm_dt, greatest(ev.row_date, r.available_date),
           r.dps_krw / product(ev.sf) OVER (PARTITION BY r.corp_code, r.available_date
                                            ORDER BY ev.eff_date),
           r.dps_blank_reason, ev.eff_date
    FROM r JOIN ev ON ev.corp_code = r.corp_code AND ev.eff_date > r.available_date
                  AND (r.next_date IS NULL OR ev.row_date < r.next_date)
    WHERE r.dps_krw > 0
)
SELECT corp_code, bsns_year, rcept_no, stlm_dt, available_date, dps_krw, dps_blank_reason
FROM u
QUALIFY row_number() OVER (PARTITION BY corp_code, available_date
                           ORDER BY eff_date DESC NULLS LAST) = 1
"""

# 공매도 · 대차의 두 원천을 행마다 하나로 고른다(N-105). 표 `short_daily` 는 키움 · KIS 를 나란히 두고
# 합치지 않는다 — 키움은 폐지 종목을 주지 않아 화면에서 그 종목이 통째로 비었고(생존 편향), KIS 는 그 빈
# 종목을 메우려고 받은 원장이다. 두 원천이 함께 값을 가진 칸은 실원장에 0 이라 한 종목의 시계열 안에서
# 원천이 바뀌지 않는다.
#   · 키움이 답한 칸은 키움이다. 공매도의 `src_omitted` 도 답이다(그날 공매도가 없었다, FX-3-001).
#     대차의 `src_omitted` 는 0 이라는 규약이 없어 답이 아니다.
#   · 아니면 KIS 가 `measured` 일 때만 KIS. KIS 의 생략 · 빈 응답은 쓰지 않고 키움의 사유를 그대로 둔다 —
#     사유를 옮기면 어댑터가 KIS 의 생략을 0 으로 읽는다.
#   · 2010-05-24 ~ 06-04(아홉 거래일)의 KIS 공매도는 0 까지 고르지 않는다 — 원천이 앞 거래일 값을 되풀이한다:
#     0 보다 큰 1,188칸 중 584칸이 앞 거래일과 수량 · 금액이 같다(그 밖의 날은 306,053칸 중 143칸).
#     표에는 받은 그대로 남는다. 키움 값과 대차는 해당 없다.
#   · `short_src` · `lending_src` 는 고른 원천이고, 값을 준 원천이 없으면 NULL 이다.
_SHORT_MERGED = """
WITH pick AS (
    SELECT *,
           CASE WHEN fill_kind_short_kiwoom.kind IN ('measured', 'src_omitted') THEN 'kiwoom'
                WHEN fill_kind_short_kis.kind = 'measured'
                     AND date NOT BETWEEN DATE '2010-05-24' AND DATE '2010-06-04'
                     THEN 'kis' END                                            AS short_src,
           CASE WHEN fill_kind_lending_kiwoom.kind = 'measured' THEN 'kiwoom'
                WHEN fill_kind_loan_kis.kind = 'measured' THEN 'kis' END       AS lending_src
    FROM {short_daily}
    WHERE date <= as_of
)
SELECT ticker, date,
       CASE WHEN short_src = 'kis' THEN short_volume_kis_shr
            ELSE short_volume_kiwoom_shr END                   AS short_volume_shr,
       CASE WHEN short_src = 'kis' THEN short_value_kis_krw
            ELSE short_value_kiwoom_krw END                    AS short_value_krw,
       CASE WHEN short_src = 'kis' THEN fill_kind_short_kis
            ELSE fill_kind_short_kiwoom END                    AS fill_kind_short,
       short_src,
       CASE WHEN lending_src = 'kis' THEN lending_balance_kis_shr
            ELSE lending_balance_kiwoom_shr END                AS lending_balance_shr,
       CASE WHEN lending_src = 'kis' THEN fill_kind_loan_kis
            ELSE fill_kind_lending_kiwoom END                  AS fill_kind_lending,
       lending_src, available_date, available_basis
FROM pick
"""

# 매크로 계열(N-101) — 그날까지 공개된 값을 (날짜 × 종목) 격자의 모든 종목에 똑같이 붙인다. 열은 `rules_s28.OPEN_SERIES` 뿐이라
# 막은 계열은 여기서 읽을 수 없다. 공개된 것 가운데 **가장 늦은 기간**을 먼저 고르고 같은 기간 안에서 나중 판본을 고른다 —
# 공개일 순서만 보면 석 달 전 값의 수정본이 이번 달 값 자리에 들어간다. 그 값의 공개일에서 `STALE_DAYS` 가 지나면 빈 값이다.
# 그날 장에서 못 쓰는 하루(`Rule.lag_sessions`)는 여기서 더하지 않는다 — 다른 격자처럼 읽는 쪽이 세션 랙으로 더한다.
# 늦게 여는 계열(`Series.open_from`)은 그 앞 기간의 행을 먼저 뺀다 — 앞 값이 여는 날로 이어지지 않는다.
_MACRO_SERIES = f"""
WITH ev AS (
    SELECT series_id, freq, date, available_date, value FROM {{macro_series}}
    WHERE true {" ".join(f"AND NOT (series_id = '{s.series_id}' AND date < DATE '{s.open_from}')"
                        for s in rules_s28.OPEN_SERIES if s.open_from)}
    QUALIFY row_number() OVER (PARTITION BY series_id, available_date ORDER BY date DESC) = 1
),
cur AS (
    SELECT * FROM ev QUALIFY date = max(date) OVER (PARTITION BY series_id ORDER BY available_date)
),
cell AS (
    SELECT c.date, s.series_id FROM {{trading_calendar}} c
    CROSS JOIN (VALUES {", ".join(f"('{s.series_id}')" for s in rules_s28.OPEN_SERIES)}) s(series_id)
    WHERE c.date <= as_of
),
wide AS (
    SELECT cell.date,
           {", ".join(f"max(cur.value) FILTER (WHERE cur.series_id = '{s.series_id}') AS {s.series_id}"
                      for s in rules_s28.OPEN_SERIES)}
    FROM cell ASOF JOIN cur ON cur.series_id = cell.series_id AND cell.date >= cur.available_date
    WHERE cell.date - cur.available_date
          <= CASE cur.freq {" ".join(f"WHEN '{f}' THEN {d}" for f, d in rules_s28.STALE_DAYS.items())} END
    GROUP BY cell.date
)
SELECT u.ticker, u.date, u.date AS available_date, wide.* EXCLUDE (date)
FROM {{universe_daily}} u LEFT JOIN wide ON wide.date = u.date
WHERE u.date <= as_of
"""

# 사업보고서 감사의견의 비적정 여부(N-104). 표 `audit_opinion` 은 한 보고서가 당기 · 전기 · 전전기 줄을
# 함께 싣는다(11-27 사본 사업보고서 25,653개 중 24,219개가 세 줄). 당기 줄만 읽는다 - 기수 이름에
# '당기'가 있고 '전기'가 없는 줄, 그런 줄이 없으면 줄이 하나뿐이고 기수 이름에 '전기'가 없는 보고서의
# 그 줄. 당기 줄 가운데 하나라도 한정 · 부적정 · 의견거절이면 1, 모두 적정이면 0, 그 밖(분류를 못 한 값 ·
# 당기 줄을 못 고른 보고서)은 빈 값이다. 보고서마다 행을 내고 옛 연도 보고서는 `_ANNUAL_FRONTIER` 로
# 버린다 - 빈 값인 보고서도 행이 있어 앞 해 값으로 돌아가지 않는다. 표 grain 에 접수번호가 없어 같은
# 사업연도 두 보고서의 같은 기수 줄은 한쪽만 남을 수 있으므로, 그 보고서 공개일까지 같은 사업연도에
# 접수번호가 둘 이상 보였으면 빈 값이다. `v_holder_annual` 규칙 2 와 달리 뒤에 올 보고서는 세지 않는다 -
# 첫 보고서는 두 번째가 공개되기 전까지 자기 값을 낸다(11-27 사본 접수번호 둘 140 묶음 중 134 가 결산기
# 변경으로 결산일이 다른 두 보고서이고, 공개일 차이 중앙값 183일).
AUDIT_NON_CLEAN_CLASSES: tuple[str, ...] = ("한정", "부적정", "의견거절")
_AUDIT_NON_CLEAN = ", ".join(f"'{c}'" for c in AUDIT_NON_CLEAN_CLASSES)
_AUDIT_ANNUAL = f"""
WITH r AS (
    SELECT a.corp_code, a.bsns_year, a.rcept_no, a.stlm_dt, a.available_date,
           a.adt_opinion_class AS cls, a.bsns_year_label AS label,
           (coalesce(a.bsns_year_label, '') LIKE '%당기%'
            AND coalesce(a.bsns_year_label, '') NOT LIKE '%전기%')            AS is_current,
           count(*) OVER (PARTITION BY a.corp_code, a.rcept_no)              AS n_rows
    FROM {{audit_opinion}} a
    WHERE a.reprt_code = '11011' AND a.available_date IS NOT NULL
),
c AS (
    SELECT *, is_current OR (n_rows = 1 AND coalesce(label, '') NOT LIKE '%전기%') AS picked
    FROM r
),
rep AS (
    SELECT corp_code, bsns_year, rcept_no, available_date, max(stlm_dt) AS stlm_dt,
           count(*) OVER (PARTITION BY corp_code, bsns_year ORDER BY available_date
                          RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS n_rcept_year,
           count(*) FILTER (WHERE picked)                                   AS n_pick,
           count(*) FILTER (WHERE picked AND cls IN ({_AUDIT_NON_CLEAN}))   AS n_non_clean,
           count(*) FILTER (WHERE picked AND cls = '적정')                   AS n_clean
    FROM c
    GROUP BY corp_code, bsns_year, rcept_no, available_date
    {_ANNUAL_FRONTIER}
)
SELECT corp_code, bsns_year, rcept_no, stlm_dt, available_date,
       CASE WHEN n_rcept_year > 1 THEN NULL WHEN n_non_clean > 0 THEN 1
            WHEN n_pick > 0 AND n_clean = n_pick THEN 0 END                AS audit_non_clean,
       CASE WHEN n_rcept_year > 1 THEN 'multi_rcept'
            WHEN n_non_clean > 0 OR (n_pick > 0 AND n_clean = n_pick) THEN NULL
            WHEN n_pick = 0 THEN 'no_current_row' ELSE 'unknown_opinion' END AS audit_blank_reason
FROM rep
WHERE available_date <= as_of
"""
# 시장 지수를 종목 격자에 퍼뜨린다(N-104, GAP-09 의 종목 주소 원안 대신). 코스피 · 코스닥 지수 종가와
# 그 지수 안에서 잰 일간 수익률(그 지수의 직전 행 종가 대비)을 그날 `universe_daily` 행마다 붙인다.
# 자기 시장 수익률은 그날 행의 시장(KOSPI · KOSDAQ)으로 고른다 - 수익률을 지수 안에서 먼저 재므로
# 시장을 옮긴 날에도 끊기지 않는다. 시장 칸이 빈 행(ETF)은 자기 시장 수익률이 빈 값이고 두 종가는
# 붙는다. 한 지수의 그날 행이 없으면 그날과 다음 날 수익률이 빈 값이다(이어 붙이지 않는다). 날짜 축은
# 종목 격자의 날짜라 두 지수가 함께 빠진 날도 같다.
# 지수 행은 가격류라 그날 장 마감 값이다 - as_of 는 행 절단으로만 작용한다.
_MARKET_INDEX = """
WITH ix AS (
    SELECT date,
           CAST(max(close_idx) FILTER (WHERE index_name = '코스피') AS DOUBLE) AS kospi_close,
           CAST(max(close_idx) FILTER (WHERE index_name = '코스닥') AS DOUBLE) AS kosdaq_close
    FROM {index_daily}
    WHERE ((index_class = 'KOSPI' AND index_name = '코스피')
           OR (index_class = 'KOSDAQ' AND index_name = '코스닥'))
      AND date <= as_of
    GROUP BY date
),
d AS (
    SELECT DISTINCT u.date, ix.kospi_close, ix.kosdaq_close
    FROM {universe_daily} u LEFT JOIN ix ON ix.date = u.date
    WHERE u.date <= as_of
),
r AS (
    SELECT date, kospi_close, kosdaq_close,
           kospi_close / lag(kospi_close) OVER (ORDER BY date) - 1   AS kospi_return,
           kosdaq_close / lag(kosdaq_close) OVER (ORDER BY date) - 1 AS kosdaq_return
    FROM d
)
SELECT u.ticker, u.date,
       CASE u.market WHEN 'KOSPI' THEN r.kospi_return WHEN 'KOSDAQ' THEN r.kosdaq_return END
                                                                       AS own_market_return,
       r.kospi_close, r.kosdaq_close, u.date AS available_date
FROM {universe_daily} u JOIN r ON r.date = u.date
WHERE u.date <= as_of
"""
# 컨센서스 영업이익 · 순이익을 2026-09 부터 WISE 매트릭스로 잇는다(N-104, 주인 승인 12-22). v3 미러
# (`consensus_daily`, 2026-08-31 에서 멈춤)와 같은 모양 - (종목, 관측 달, 대상 결산기, 계정)마다 그 달
# 먼저 알 수 있던 한 행 - 으로 WISE 매트릭스(c1050001, 비교 시점 'current', 가장 가까운 결산기
# `fy_rank = 1`)를 싣는다. 관측 달은 WISE 수집분의 지식 세션(`available_date`) 달이라 장 전 수집분은
# 앞 달 관측이 되고, 같은 달 v3 행이 먼저 알려졌으면 v3 행이 남는다. 그 달 첫 행이 빈 값이면 그
# 빈 행과 그 달 첫 값 있는 행을 함께 두어, 값이 들어오기 전까지는 옛 달 값을 잇지 않고 빈 값이다
# (as_of 를 어디로 잡아도 같은 날의 값이 같다). 한 지식 세션에 수집분이 둘이면 값 있는 쪽, 둘 다 값이
# 있으면 늦게 받은 쪽이 남아 한 세션에 행은 하나다. 이은 달의 값 차이는 원천이
# 바뀐 차이다(11-27 사본, 같은 종목 · 결산기 v3 8월 → WISE 9월 첫 값 |변화| 중앙값 영업이익 2.2% ·
# 순이익 3.8%, 원천이 같은 7월 → 8월은 1.3% · 1.3%).
_CONSENSUS_PROFIT = """
WITH u AS (
    SELECT ticker, obs_month, target_period, metric, src, obs_date, est_mean, available_date,
           CAST(NULL AS TIMESTAMP) AS fetched
    FROM {consensus_daily}
    WHERE metric IN ('op', 'ni') AND available_date <= as_of
    UNION ALL
    SELECT ticker, CAST(date_trunc('month', available_date) AS DATE), target_period,
           CASE acc_cd WHEN '121500' THEN 'op' ELSE 'ni' END, 'wise_matrix',
           coalesce(base_date, fetched_date), CAST(value AS DECIMAL(20, 4)), available_date,
           CAST(fetched_date AS TIMESTAMP)
    FROM {consensus_matrix}
    WHERE acc_cd IN ('121500', '122710') AND lookback = 'current' AND fy_rank = 1
      AND available_date <= as_of
)
SELECT ticker, obs_month, target_period, metric, src, obs_date, est_mean, available_date
FROM u
QUALIFY row_number() OVER (PARTITION BY ticker, obs_month, target_period, metric
                           ORDER BY available_date, (est_mean IS NULL), src, fetched DESC,
                                    obs_date) = 1
     OR (est_mean IS NOT NULL
         AND row_number() OVER (PARTITION BY ticker, obs_month, target_period, metric,
                                             est_mean IS NULL
                                ORDER BY available_date, src, fetched DESC, obs_date) = 1)
"""

TEMPLATES: dict[str, str] = {
    # S25 — 종목별 `snapshot_date <= as_of` 최신 스냅샷 한 행 + 경과일(캘린더일). 주 1회 축이라
    # 세션 랙 대신 경과일로 묵은 정도를 알린다. 스냅샷 전 날짜(2026-09-18 이전)는 0행 — 채우지 않는다.
    "v_sector": """
SELECT s.ticker, s.snapshot_date, s.wics_l1_cd, s.wics_l1_nm, s.wics_l2_cd, s.wics_l2_nm,
       s.float_shares_shr, s.float_mktcap_krw, s.wgt_in_l2_pct,
       datediff('day', s.snapshot_date, CAST(as_of AS DATE)) AS days_since_snapshot
FROM {sector_snapshot} s
WHERE s.snapshot_date <= CAST(as_of AS DATE)
QUALIFY row_number() OVER (PARTITION BY s.ticker ORDER BY s.snapshot_date DESC) = 1
""",
    # ticker·date 별 누적 계수. 계수는 (ticker, apply_date) 로 먼저 접어(같은 날 두 이벤트 = 곱,
    # 복합 성분) 뒤에서부터 누적한 뒤 ASOF JOIN 으로 '이 날 이후 첫 적용 세션' 의 누적값을
    # 붙인다 — 행별 GROUP BY 없음.
    "v_cum_adj": """
WITH cut AS (
    SELECT k.date AS cutoff
    FROM (SELECT date, row_number() OVER (ORDER BY date DESC) - 1 AS n
          FROM {trading_calendar} WHERE date <= as_of) k
    WHERE k.n = coalesce(lag_override, {lag_factor})
),
fac AS (
    SELECT ticker, apply_date, product(price_factor) AS pf, product(share_factor) AS sf
    FROM {adj_factor}
    WHERE factor_ok AND apply_date <= as_of AND available_date <= (SELECT cutoff FROM cut)
    GROUP BY ticker, apply_date
),
suf AS (
    SELECT ticker, apply_date,
           product(pf) OVER w AS cum_price_factor,
           product(sf) OVER w AS cum_share_factor
    FROM fac
    WINDOW w AS (PARTITION BY ticker ORDER BY apply_date
                 ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING)
)
SELECT p.ticker, p.date,
       coalesce(s.cum_price_factor, 1) AS cum_price_factor,
       coalesce(s.cum_share_factor, 1) AS cum_share_factor
FROM (SELECT ticker, date FROM {price_daily} WHERE date <= as_of) p
ASOF LEFT JOIN suf s ON s.ticker = p.ticker AND p.date < s.apply_date
""",
    # 원주가 × 누적 가격계수 (FIELD_MAP price.adj_close). 원주가 컬럼은 그대로 함께 낸다(결정 6).
    # ⑤(e1.26.0): 조정 OHLC 에 가격 전용 계수 r 의 후방 누적(d < apply_date ≤ as_of ∧ available ≤
    # cutoff — `v_cum_adj` 와 같은 축)을 더 곱한다. 누적계수 열은 `v_cum_adj` 그대로 — 출력 열 불변.
    "v_adj_price": """
WITH cut AS (
    SELECT k.date AS cutoff
    FROM (SELECT date, row_number() OVER (ORDER BY date DESC) - 1 AS n
          FROM {trading_calendar} WHERE date <= as_of) k
    WHERE k.n = coalesce(lag_override, {lag_factor})
),
po AS (
    SELECT ticker, apply_date, product(price_only_factor) AS pof
    FROM {adj_factor}
    WHERE price_resolution = 'price_only' AND apply_date <= as_of
      AND available_date <= (SELECT cutoff FROM cut)
    GROUP BY ticker, apply_date
),
po_suf AS (
    SELECT ticker, apply_date,
           product(pof) OVER (PARTITION BY ticker ORDER BY apply_date
                              ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING) AS cum_po
    FROM po
)
SELECT p.ticker, p.date, p.open, p.high, p.low, p.close, p.volume_shr, p.price_kind,
       p.basis, p.corp_action_pending,
       c.cum_price_factor, c.cum_share_factor,
       p.open  * c.cum_price_factor * coalesce(s.cum_po, 1) AS adj_open,
       p.high  * c.cum_price_factor * coalesce(s.cum_po, 1) AS adj_high,
       p.low   * c.cum_price_factor * coalesce(s.cum_po, 1) AS adj_low,
       p.close * c.cum_price_factor * coalesce(s.cum_po, 1) AS adj_close
FROM {price_daily} p
JOIN v_cum_adj(as_of, lag_override := lag_override) c ON c.ticker = p.ticker AND c.date = p.date
ASOF LEFT JOIN po_suf s ON s.ticker = p.ticker AND p.date < s.apply_date
""",
    # 원거래량 × 누적 주식수계수 — 곱셈이다(FX-2-010 · FX-N-006). 나눗셈이면 분할 전 거래량이
    # 1/2500 이 된다.
    "v_adj_volume": """
SELECT p.ticker, p.date, p.volume_shr, c.cum_share_factor,
       p.volume_shr * c.cum_share_factor AS adj_volume
FROM {price_daily} p
JOIN v_cum_adj(as_of, lag_override := lag_override) c ON c.ticker = p.ticker AND c.date = p.date
""",
    # 전방 조정가 = 원주가 × 그날까지 접힌 누적 주식수계수 (FIELD_MAP price.adj_close, S21 후속).
    # 곱셈이다 — 나눗셈이면 분할 뒤 가격이 1/2500 로 떨어진다(FX-N-006 류, test_equity_s06_views).
    # ⑤(e1.26.0): ÷ 누적 가격 전용 계수 — 표 price_adj_daily 와 같은 식·같은 계산 순서.
    "v_adj_price_fwd": _FWD_CTE + """
SELECT ticker, date, open, high, low, close, volume_shr, price_kind,
       basis, corp_action_pending,
       cum_price_factor, cum_share_factor, available_date,
       open  * cum_share_factor / cum_price_only_factor AS adj_open,
       high  * cum_share_factor / cum_price_only_factor AS adj_high,
       low   * cum_share_factor / cum_price_only_factor AS adj_low,
       close * cum_share_factor / cum_price_only_factor AS adj_close
FROM fwd
""",
    # 전방 조정 거래량 = 원거래량 × 누적 가격계수(= ÷ 누적 주식수계수) — 분할 뒤 거래량을 분할 전
    # 주식수 척도로 내린다.
    "v_adj_volume_fwd": _FWD_CTE + """
SELECT ticker, date, volume_shr, cum_price_factor, cum_share_factor, available_date,
       volume_shr * cum_price_factor AS adj_volume
FROM fwd
""",
    # 기업 시총 = 그날 가격 행이 있는(= 상장) 종류주 시총의 합. 그룹 키는 corp_ticker 의
    # common_ticker(KR7 isin8 그룹), 비KR7·ETF 는 자기 티커 단독. EG3-P05 는 isin8 축으로 독립
    # 재계산해 대조한다.
    "v_firm_mktcap": """
SELECT min(ct.corp_code)                        AS corp_code,
       coalesce(ct.common_ticker, ct.ticker)    AS firm_ticker,
       p.date                                   AS date,
       count(*)                                 AS n_leg,
       sum(p.mktcap_krw)                        AS firm_mktcap_krw
FROM {price_daily} p
JOIN {corp_ticker} ct ON ct.ticker = p.ticker
WHERE p.date = d AND p.mktcap_krw IS NOT NULL
GROUP BY coalesce(ct.common_ticker, ct.ticker), p.date
""",
    # 관측점별 최초 관측 (DESIGN §5, S17). `consensus_daily` 는 이미 관측점(월)마다 최초 관측
    # 한 행이므로 뷰가 하는 일은 둘뿐이다:
    #   ① PIT 절단 — `available_date <= cutoff`. **`obs_month` 로 자르지 않는다**(DESIGN §4-6
    #      "obs_month 날짜 축 금지"): wise 판본은 2026-09-01 에야 알 수 있는데 obs_month 는
    #      2025-08 이라 obs_month 로 자르면 1년치 look-ahead 가 열린다(EG-C ⑨).
    #   ② 원천 해소 — 겹치는 달의 같은 키(ticker, obs_month, target_period, metric)는 테이블에
    #      wise·v3 2행이다(FX-5-004). 소비자가 두 번 세지 않도록 **먼저 알 수 있었던 행**
    #      (min(available_date), 동률이면 src 사전순)만 남긴다. available_date 는 행마다 고정이라
    #      as_of 가 커져도 한 번 고른 행이 바뀌지 않는다(단조).
    # obs_month 는 자르지 않고 **그대로 노출**한다 — 여러 관측점이 보여야 리비전 팩터(G05)를
    # 팩터층이 계산할 수 있다. 12M forward 합성도 팩터층 몫이다(FIELD_MAP §2 consensus.*).
    # 랙 기본값 0 세션(CONSENSUS_LAG_SESSIONS): available_date 가 이미 '그날 알 수 있었던 날'
    # (wise fetched_date measured · v3 collected_date measured, stage lag_known=true)이다.
    # `dataset_profile`(S19)이 생기면 그 값으로 교체한다.
    "v_consensus": """
WITH cut AS (
    SELECT k.date AS cutoff
    FROM (SELECT date, row_number() OVER (ORDER BY date DESC) - 1 AS n
          FROM {trading_calendar} WHERE date <= as_of) k
    WHERE k.n = coalesce(lag_override, {lag_consensus})
),
vis AS (
    SELECT c.*, row_number() OVER (
               PARTITION BY c.ticker, c.obs_month, c.target_period, c.metric
               ORDER BY c.available_date, c.src) AS rn
    FROM {consensus_daily} c
    WHERE c.available_date <= (SELECT cutoff FROM cut)
)
SELECT ticker, obs_month, target_period, metric, src, obs_date,
       est_mean, est_min, est_max, unit, coverage_degraded,
       available_date, available_basis
FROM vis
WHERE rn = 1
""",
    # 재무 판본 뷰 (DESIGN §5, S21 본판). 접는 축은 **판본과 재무제표 구분 둘뿐**이고 기간 축
    # (`period_end`)은 남긴다 — "latest" 는 vintage·fs_div 의 latest 다. as_of 로 기간을 하나로
    # 접지 않는 이유: 소비자(워크벤치 어댑터)는 세션마다 값이 필요한데 기간까지 접으면 세션 수만큼
    # 매크로를 다시 불러야 한다. 세션 축 절단은 소비자가 `available_date` 로 ASOF 조인한다
    # (`v_adj_price_fwd` 와 같은 규약 — as_of 는 컷오프·행 절단으로만 작용).
    #   ① 판본: `vintage` 인자 — 'restated' → `vintage_kind='api_restated'`(4A 가 내는 유일한 판),
    #      'pit' → `original`·`corrected`(4C=S14 대기라 현재는 빈 결과), 그 밖 값은 vintage_kind
    #      리터럴로 본다.
    #   ② 재무제표 구분: (corp_code, period_end, report_code) 당 **CFS 우선** 한 행 → `fs_div_used`.
    #      동률은 available_date 최신 → rcept_no 최신(정정 재제출).
    #   ③ TTM: 분기값(3개월) 4행 합인데 **4분기가 전부 보일 때만**이다. 창은 회계기간 축(법인별
    #      period_end 순서)이다.
    #      · 손익: 분기 보고서는 원 계정(3개월) — 단 fin_std `flow_3m_is_ytd`(반기·3분기 '3개월' 칸이
    #        누계)면 그 분기값은 NULL 이라 그 분기를 품은 TTM 이 NULL 이다. 사업보고서는 fin_std 의
    #        `<계정>_q4_derived`(연간 − 3분기 9개월 누계, e1.32.0 연구 DB S1-d — 4분기 식의 주인은 fin_std
    #        하나)를 읽는다. 직전 3행이 1분기·반기·3분기 보고서 순서이고 폭이 3분기(TTM_SPAN)이며 fs_div 가
    #        같고(`annual_ok`) 그 4분기의 공개일(`q4_derived_available_date` = 구성 행 max)이 컷오프 이하일
    #        때만 쓴다 — 그날까지 공개된 구성 행으로 만든 값만이다. (예전 #227 리뷰 P1-1 에는 fin_std 4분기가
    #        `bsns_year` 로 묶여 뷰가 연간 − 직전 3행을 따로 세웠다. #236 으로 fin_std 가 회계기간 축이 됐다.)
    #      · 사업보고서 행 자기 TTM 은 **연간 값 그대로**다(항등식): `annual_ok` 이고 직전 3행 값이 셋이며
    #        매출은 기준이 하나일 때. 4분기를 9개월 누계로 세우면 앞 3행 + 4분기의 합이 연간과 달라질 수
    #        있는데, 그 시점 12개월 값은 보고된 연간이 가장 정확하다. 공개일은 창 규칙 그대로다.
    #      · 회계연도가 12개월이 아닌 사업보고서(`short_fy`, 분할 신설 · 결산기 변경)의 자기 TTM 은 손익 · 현금흐름 모두
    #        NULL 이다(N-85) — 창 폭은 분기말 간격이라 첫 분기가 한 달이어도 통과한다. 그 4분기는 바른 3개월 값이라 다음
    #        해 창에는 그대로 쓴다. 단 사업보고서가 직전 분기 말 뒤에 시작하면(결산기 변경) 그 누계가 9개월 누계를
    #        품지 않으므로 현금흐름 4분기를 만들지 않는다. 기간 시작일이 없으면 짧다는 증거가 없어 세운다.
    #      · 현금흐름: 1분기 보고서는 누계 그대로, 나머지는 누계 − 바로 앞 분기 보고서 누계(간격
    #        QUARTER_GAP, 같은 fs_div).
    #      · 분기값의 공개일 = 그 값을 만든 행들의 available_date max(창 밖 행에 기대는 파생 포함) —
    #        사업보고서 손익은 greatest(available_date, q4_derived_available_date).
    #        창 안 네 분기값 공개일의 max 가 TTM 의 공개일이다 — 손익 `ttm_income_available_date`,
    #        현금흐름 `ttm_cf_available_date`(#238). 정정 재제출로 창 안 분기가 이 행보다 늦게
    #        접수되면 이 행의 TTM 은 그날 완성된다. 다른 기간 값으로 대신하는 것이 아니라 같은 기간
    #        TTM 이 늦게 서는 것이라 결측 정책(#212)과 맞는다. 소비자는 TTM 열을 그 공개일부터
    #        쓴다 — 행은 여전히 `available_date`·`period_frontier` 로 고른다.
    #      · 창의 non-null 4개 · 창의 period_end 폭이 3분기(240~300일) · 창 안 fs_div 가 하나(연결과
    #        별도를 더하지 않는다, P2-1) · 매출은 창 안 revenue_basis 도 하나(P3-2).
    #      하나라도 어긋나면 NULL 이다 — 부분합을 내면 분기 하나가 빠진 채 연간처럼 읽힌다.
    #   ④ `has_correction` = `disclosure_version.first_correction_dt <= cutoff`(DEFECT-E01 —
    #      정적 플래그가 아니라 기준일 판정이다). 링크가 없으면 FALSE.
    #   ⑤ `period_frontier` = 이 행의 available_date 까지 공개된 행(같은 날 포함) 중 이 행이
    #      가장 최근 (period_end, report_code) 인가(#225). restated 판본은 정정 재제출이 있으면 그
    #      기간 행의 공개일이 정정 접수일로 밀려, 옛 기간 행이 더 늦은 기간보다 늦게 접수될 수 있다.
    #      세션 컷오프에서 한 행을 고르는 소비자는 이 열이 참인 행만 보고 컷오프 이하 마지막 공개일
    #      행을 고른다 — 그 행이 곧 "컷오프까지 공개된 가장 최근 기간" 이다. 판정은 이 행 공개일
    #      이하의 행만 보므로 look-ahead 가 없고, as_of 를 늦춰도 이미 보이던 행의 값은 그대로다.
    # 랙 기본값 0 세션(FIN_LAG_SESSIONS): `available_date` 가 DART 접수일이라 이미 '그날 알 수
    # 있었던 날' 이다. `dataset_profile`(S19)이 생기면 그 값으로 교체한다.
    "v_fin_latest": """
WITH cut AS (
    SELECT k.date AS cutoff
    FROM (SELECT date, row_number() OVER (ORDER BY date DESC) - 1 AS n
          FROM {trading_calendar} WHERE date <= as_of) k
    WHERE k.n = coalesce(lag_override, {lag_fin})
),
vis AS (
    SELECT f.*
    FROM {fin_std} f
    WHERE f.available_date <= (SELECT cutoff FROM cut)
      AND CASE WHEN vintage = 'restated' THEN f.vintage_kind = 'api_restated'
               WHEN vintage = 'pit'      THEN f.vintage_kind IN ('original', 'corrected')
               ELSE f.vintage_kind = vintage END
),
pick AS (
    SELECT * FROM (
        SELECT v.*, row_number() OVER (
                   PARTITION BY v.corp_code, v.period_end, v.report_code
                   ORDER BY CASE WHEN v.fs_div = 'CFS' THEN 0 ELSE 1 END, v.fs_div,
                            v.available_date DESC, v.rcept_no DESC) AS rn
        FROM vis v)
    WHERE rn = 1
),
prev AS (
    SELECT p.*,
           count(*) OVER w3                                          AS p_n,
           min(p.period_end) OVER w3                                 AS p_first_end,
           min(p.fs_div) OVER w3                                     AS p_fs_min,
           max(p.fs_div) OVER w3                                     AS p_fs_max,
           min(p.revenue_basis) OVER w3                              AS p_basis_min,
           max(p.revenue_basis) OVER w3                              AS p_basis_max,
           count(p.revenue) OVER w3                                  AS p_cnt_revenue,
           count(p.gross_profit) OVER w3                             AS p_cnt_gross_profit,
           count(p.op_profit) OVER w3                                AS p_cnt_op_profit,
           count(p.net_income) OVER w3                               AS p_cnt_net_income,
           (lag(p.report_code, 3) OVER s = '11013' AND lag(p.report_code, 2) OVER s = '11012'
            AND lag(p.report_code, 1) OVER s = '11014')              AS p_fiscal_chain,
           lag(p.report_code, 1) OVER s                              AS p1_report_code,
           lag(p.period_end, 1) OVER s                               AS p1_period_end,
           lag(p.fs_div, 1) OVER s                                   AS p1_fs_div,
           lag(p.available_date, 1) OVER s                           AS p1_available,
           lag(p.cf_operating_ytd, 1) OVER s                         AS p1_cf_operating_ytd
    FROM pick p
    WINDOW s AS (PARTITION BY p.corp_code ORDER BY p.period_end, p.report_code),
           w3 AS (PARTITION BY p.corp_code ORDER BY p.period_end, p.report_code
                  ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING)
),
chain AS (
    SELECT r.*,
           (r.report_code = '11011' AND r.p_n = 3 AND coalesce(r.p_fiscal_chain, FALSE)
            AND date_diff('day', r.p_first_end, r.period_end)
                BETWEEN {ttm_span_min} AND {ttm_span_max}
            AND r.p_fs_min = r.fs_div AND r.p_fs_max = r.fs_div)    AS annual_ok,
           (r.p1_report_code = CASE r.report_code WHEN '11012' THEN '11013'
                                                  WHEN '11014' THEN '11012'
                                                  WHEN '11011' THEN '11014' END
            AND r.p1_fs_div = r.fs_div
            AND date_diff('day', r.p1_period_end, r.period_end)
                BETWEEN {quarter_gap_min} AND {quarter_gap_max}
            AND (r.report_code = '11011' AND r.period_start > r.p1_period_end) IS NOT TRUE) AS cf_prev_ok,
           (r.report_code = '11011'
            AND date_diff('day', r.period_start, r.period_end) + 1
                NOT BETWEEN {fiscal_year_min} AND {fiscal_year_max}) IS TRUE AS short_fy
    FROM prev r
),
q AS (
    SELECT c.*,
           CASE WHEN c.report_code <> '11011' THEN
                     CASE WHEN NOT c.flow_3m_is_ytd THEN c.revenue END
                WHEN c.q4_ok THEN c.revenue_q4_derived END           AS q_revenue,
           CASE WHEN c.report_code <> '11011' THEN
                     CASE WHEN NOT c.flow_3m_is_ytd THEN c.gross_profit END
                WHEN c.q4_ok THEN c.gross_profit_q4_derived END      AS q_gross_profit,
           CASE WHEN c.report_code <> '11011' THEN
                     CASE WHEN NOT c.flow_3m_is_ytd THEN c.op_profit END
                WHEN c.q4_ok THEN c.op_profit_q4_derived END         AS q_op_profit,
           CASE WHEN c.report_code <> '11011' THEN
                     CASE WHEN NOT c.flow_3m_is_ytd THEN c.net_income END
                WHEN c.q4_ok THEN c.net_income_q4_derived END        AS q_net_income,
           -- 사업보고서 행 자기 TTM(항등식) — 연간 값 그대로. 조건은 4분기를 뷰가 세우던 때와 같다.
           CASE WHEN c.annual_ok AND NOT c.short_fy AND c.p_cnt_revenue = 3
                     AND c.p_basis_min = c.revenue_basis AND c.p_basis_max = c.revenue_basis
                THEN c.revenue END                                   AS a_revenue,
           CASE WHEN c.annual_ok AND NOT c.short_fy AND c.p_cnt_gross_profit = 3
                THEN c.gross_profit END                              AS a_gross_profit,
           CASE WHEN c.annual_ok AND NOT c.short_fy AND c.p_cnt_op_profit = 3
                THEN c.op_profit END                                 AS a_op_profit,
           CASE WHEN c.annual_ok AND NOT c.short_fy AND c.p_cnt_net_income = 3
                THEN c.net_income END                                AS a_net_income,
           CASE WHEN c.report_code = '11013' THEN c.cf_operating_ytd
                WHEN c.cf_prev_ok
                THEN c.cf_operating_ytd - c.p1_cf_operating_ytd END  AS q_cf_operating,
           CASE WHEN c.report_code = '11011'
                THEN greatest(c.available_date,
                              coalesce(c.q4_derived_available_date, c.available_date))
                ELSE c.available_date END                            AS q_income_available,
           CASE WHEN c.report_code = '11013' THEN c.available_date
                ELSE greatest(c.available_date, coalesce(c.p1_available, c.available_date))
                END                                                  AS q_cf_available
    -- fin_std 4분기는 창 조건(`annual_ok`)을 지키고 그날까지 공개된 구성 행으로 만든 값일 때만 쓴다(PIT 가드)
    FROM (SELECT r.*, (r.annual_ok AND r.q4_derived_available_date <= (SELECT cutoff FROM cut))
                      AS q4_ok
          FROM chain r) c
),
ttm AS (
    SELECT q.*,
           count(*) OVER w                                           AS ttm_n_rows,
           max(q.q_income_available) OVER w                          AS ttm_income_available_date,
           max(q.q_cf_available) OVER w                              AS ttm_cf_available_date,
           min(q.period_end) OVER w                                  AS ttm_first_period_end,
           min(q.fs_div) OVER w                                      AS ttm_fs_min,
           max(q.fs_div) OVER w                                      AS ttm_fs_max,
           min(q.revenue_basis) OVER w                               AS ttm_basis_min,
           max(q.revenue_basis) OVER w                               AS ttm_basis_max,
           sum(q.q_revenue) OVER w                                   AS ttm_sum_revenue,
           count(q.q_revenue) OVER w                                 AS ttm_cnt_revenue,
           sum(q.q_gross_profit) OVER w                              AS ttm_sum_gross_profit,
           count(q.q_gross_profit) OVER w                            AS ttm_cnt_gross_profit,
           sum(q.q_op_profit) OVER w                                 AS ttm_sum_op_profit,
           count(q.q_op_profit) OVER w                               AS ttm_cnt_op_profit,
           sum(q.q_net_income) OVER w                                AS ttm_sum_net_income,
           count(q.q_net_income) OVER w                              AS ttm_cnt_net_income,
           sum(q.q_cf_operating) OVER w                              AS ttm_sum_cf_operating,
           count(q.q_cf_operating) OVER w                            AS ttm_cnt_cf_operating
    FROM q
    WINDOW w AS (PARTITION BY q.corp_code ORDER BY q.period_end, q.report_code
                 ROWS BETWEEN 3 PRECEDING AND CURRENT ROW)
),
ok AS (
    SELECT t.*,
           (t.ttm_n_rows = 4 AND t.ttm_fs_min = t.ttm_fs_max
            AND date_diff('day', t.ttm_first_period_end, t.period_end)
                BETWEEN {ttm_span_min} AND {ttm_span_max})           AS ttm_window_ok,
           (strftime(t.period_end, '%Y%m%d') || t.report_code) = max(
               strftime(t.period_end, '%Y%m%d') || t.report_code) OVER (
               PARTITION BY t.corp_code ORDER BY t.available_date
               RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)    AS period_frontier
    FROM ttm t
)
SELECT o.corp_code, o.period_end, o.report_code, o.fs_div AS fs_div_used,
       o.bsns_year, o.rcept_no, o.period_start, o.currency,
       o.revenue, o.revenue_basis, o.gross_profit, o.op_profit, o.net_income,
       o.total_asset, o.total_liab, o.total_equity, o.cf_operating_ytd, o.cf_operating_q,
       CASE WHEN o.report_code = '11011' THEN o.a_revenue
            WHEN o.ttm_window_ok AND o.ttm_cnt_revenue = 4
                 AND o.ttm_basis_min = o.ttm_basis_max
            THEN o.ttm_sum_revenue END                               AS ttm_revenue,
       CASE WHEN o.report_code = '11011' THEN o.a_gross_profit
            WHEN o.ttm_window_ok AND o.ttm_cnt_gross_profit = 4
            THEN o.ttm_sum_gross_profit END                          AS ttm_gross_profit,
       CASE WHEN o.report_code = '11011' THEN o.a_op_profit
            WHEN o.ttm_window_ok AND o.ttm_cnt_op_profit = 4
            THEN o.ttm_sum_op_profit END                             AS ttm_op_profit,
       CASE WHEN o.report_code = '11011' THEN o.a_net_income
            WHEN o.ttm_window_ok AND o.ttm_cnt_net_income = 4
            THEN o.ttm_sum_net_income END                            AS ttm_net_income,
       CASE WHEN o.ttm_window_ok AND NOT o.short_fy AND o.ttm_cnt_cf_operating = 4
            THEN o.ttm_sum_cf_operating END                          AS ttm_cf_operating,
       coalesce(d.first_correction_dt <= (SELECT cutoff FROM cut), FALSE) AS has_correction,
       o.ttm_income_available_date, o.ttm_cf_available_date,
       o.period_frontier, o.available_date, o.available_basis
FROM ok o
LEFT JOIN (SELECT rcept_no, first_correction_dt FROM {disclosure_version}) d
       ON d.rcept_no = o.rcept_no
""",
    # 신용잔고의 무상증자 척도 창(#249). 무상증자에서 원천(KIS) 잔고 주식수는 권리락일부터 옛 단위
    # (권리락 전 융자 — 새 단위로 일부만 바뀐다, 전환 비율 중앙값 0.41)와 새 단위(권리락가로 새로 낸
    # 융자)가 섞이고, 상장주식수는 신주 상장일에야 바뀐다. 그 사이 잔고 ÷ 상장주식수가 부풀었다가
    # 상장일에 꺾이고 옛 단위 융자가 상환되며 되돌아온다. 척도를 되돌릴 계수가 없으므로
    # 권리락일(`corp_event.effective_date`, 거래일)부터 `BONUS_SCALE_WINDOW_SESSIONS` 세션의 잔고를
    # 결측으로 낸다. 분할·병합·감자는 원천이 새 단위로 바뀌어(전환 비율 중앙값 1.0) 가리지 않는다.
    #   ① PIT: 공시 전에는 가릴 근거가 없다 — 공시 접수일(`available_date`) **다음** 행부터만
    #      가린다(접수 시각이 없어 당일은 아직 쓸 수 없다). 판정이 그 행과 그 전 공시만 보므로
    #      as_of 에 무관하고, as_of 는 행 절단으로만 작용한다(`v_adj_price_fwd` 와 같은 규약).
    #   ② 가린 행은 값 NULL · `fill_kind.kind` 'empty_response'(워크벤치 어댑터는 `bonus_window`
    #      로 MASKED, #298)이고 evidence 는 둔다 — 잔고 이상 격리 셀(`sql/credit_daily.sql`
    #      balance_over_shares)과 같은 어휘다(`FILL_KINDS` 를 늘리지 않는다). 값이 원래 없던 셀은
    #      사유를 그대로 둔다. 가림 여부는 `bonus_window` 가 나른다.
    #   ③ 대주 잔고 주식수(`whol_stln_rmnd_stcn_shr`, N-104)도 같은 원천 · 같은 주식수 단위라 같은 창에서
    #      가린다. 결측 사유 칸은 행 하나라 두 잔고가 함께 쓴다.
    "v_credit_balance": """
WITH cal AS (
    SELECT date, row_number() OVER (ORDER BY date) AS i FROM {trading_calendar}
),
win AS (
    SELECT e.ticker, c.i AS first_i, e.available_date
    FROM {corp_event} e JOIN cal c ON c.date = e.effective_date
    WHERE e.event_type = 'bonus'
),
bal AS (
    SELECT r.ticker, r.date, r.whol_loan_rmnd_stcn_shr, r.whol_stln_rmnd_stcn_shr, r.fill_kind,
           r.available_date, r.available_basis,
           EXISTS (SELECT 1 FROM win w
                   WHERE w.ticker = r.ticker AND w.available_date < r.date
                     AND c.i BETWEEN w.first_i AND w.first_i + {bonus_window} - 1) AS bonus_window
    FROM {credit_daily} r LEFT JOIN cal c ON c.date = r.date
    WHERE r.date <= as_of
)
SELECT ticker, date,
       CASE WHEN NOT bonus_window THEN whol_loan_rmnd_stcn_shr END  AS whol_loan_rmnd_stcn_shr,
       CASE WHEN NOT bonus_window THEN whol_stln_rmnd_stcn_shr END  AS whol_stln_rmnd_stcn_shr,
       CASE WHEN bonus_window AND fill_kind.kind = 'measured'
            THEN struct_pack(kind := 'empty_response', evidence := fill_kind.evidence)
            ELSE fill_kind END                                    AS fill_kind,
       bonus_window, available_date, available_basis
FROM bal
""",
    # 보유 수량 축에서 원장이 접지 못한 사건(#220·#369). 백테스트 데이터 포트는
    # factor_ok 가 거짓인 행만 적용일 KRX 기준가 비로 보유 수량을 조정한다.
    # 가격 전용 보정(⑤)은 factor_ok 를 바꾸지 않으므로 이 사건 집합도 바꾸지 않는다.
    # 가격 축 가림은 v_adj_close 가 price_resolution 으로 별도로 판정한다.
    #   ① KRX 기준가로 적용일을 정한(`apply_basis = 'krx_base_price'`) ok 계수가 늦게 공개된
    #      사건(`available_date > apply_date`) — fold_date 가 적용일 다음 세션이라 적용일 하루에
    #      스파이크가 선다(실원장 2020-03-19 이후 57건, 최대 38배). 다음 행부터는 접혀 있다.
    #   ② `krx_base_inconsistent` — KRX 기준가는 바뀌었는데 주식수 비와 곱이 안 맞아 계수를 못
    #      낸 사건. 적용일에 층이 영구히 바뀐다(295건, 적용일 점프 중앙값 약 2.9배).
    #   `factor_ok` 는 그 (ticker, 적용일)에 ok 계수가 하나라도 있는가다. 참이면 층 이동은 그 계수가
    #   설명한다 — ① 이거나, 기준가가 반증해 ② 로 내려간 사건과 같은 날 그 기준가로 선 ok 계수다
    #   (`sql/adj_factor.sql` 의 conflict·bp_new). 거짓이면 주식수 계수가 그날 층 이동을
    #   설명하지 않는다(가격 전용 보정과 별개).
    #   `unknown_price_only`(유상 권리락 등 MVP 밖 기준가 변화, 적용일 점프 중앙값 약 6%)와 명목일
    #   사건(no_price_match·ratio_null 등 — 적용일에 점프가 거의 없다)은 싣지 않는다. 명목일·가격
    #   매칭으로 적용일을 정한 늦은 ok 계수도 싣지 않는다 — 그날 기준가 재설정이 없어 아래 PIT 근거가
    #   서지 않는다(2020-03-19 이후 17행, 그날 값 오차 −12%~+10%).
    #   PIT: 공백 사건 대부분은 원장상 적용일 다음 세션에 공개되지만, 적용일의 KRX 기준가 재설정은
    #   그날 가격 데이터(랙 0)에 이미 보인다. 그래서 공개일을 기다리지 않고 as_of 는 적용일 절단으로만
    #   작용한다. 예외: 그날 보이는 재설정 가운데 무엇을 싣는지는 다음 세션 정보(늦은 공시·주식수
    #   랙 1)로 갈린다 — 소비자마다 영향 범위를 적는다.
    "v_unfolded_event": """
SELECT ticker, apply_date, bool_or(factor_ok) AS factor_ok
FROM {adj_factor}
WHERE apply_date <= as_of
GROUP BY ticker, apply_date
HAVING bool_or((factor_ok AND available_date > apply_date AND apply_basis = 'krx_base_price')
               OR (NOT factor_ok AND factor_source = 'krx_base_inconsistent'))
""",
    # 수정주가의 조정 공백(#220). S23 표 `price_adj_daily` 의 adj_close 를 그대로 내되, 원장이
    # 가격 축 사건을 접지 못한 **적용일 행**만 결측으로 낸다 — 그 행의 원주가는
    # 이미 사건 뒤 척도인데 누적 계수는 사건 전이라 값이 틀린다. 표는 parquet 소비자와 조정 규칙의
    # 저장본이라 그대로 두고, 가림은 이 뷰(작은 사건 집합과의 조인)가 한다. 창 연산은 창 안에
    # 결측이 하나라도 있으면 결측이라, 가린 행을 품는 창이 모두 결측이 된다(틀린 값 대신 결측).
    # 가림은 값을 바꾸지 않고 결측만 만들어 그날 모르는 정보를 새지 않는다. 공개 전 계수를 접는 것은
    # 아니다(fold 규칙은 S23 그대로). as_of 는 행 절단으로만 작용한다. 사건 술어의 PIT 예외가 닿는
    # 셀은 적용일 as_of 에 랙 0 으로 그 행을 읽는 셀뿐이다(기본 12-1 모멘텀은 랙 21 이라 무관).
    # ⑤로 가격이 해결된 not-ok 사건은 가리지 않는다. 늦은 ok 계수의 PIT 가림은 유지한다.
    # 같은 날 여러 사건이 있어도 미해결 사건 하나면 가리며, 가격 행을 중복시키지 않는다.
    # 같은 표의 조정 고가 · 저가(N-104)도 같은 행에서 함께 가린다 - 그 행의 원주가 고가 · 저가도 사건 뒤 척도다.
    "v_adj_close": """
SELECT a.ticker, a.date,
       CASE WHEN g.ticker IS NULL THEN a.adj_close END AS adj_close,
       g.ticker IS NOT NULL                             AS adj_gap,
       CASE WHEN g.ticker IS NULL THEN a.adj_high END  AS adj_high,
       CASE WHEN g.ticker IS NULL THEN a.adj_low END   AS adj_low,
       a.available_date
FROM {price_adj_daily} a
LEFT JOIN (
    SELECT ticker, apply_date
    FROM {adj_factor}
    WHERE apply_date <= as_of
    GROUP BY ticker, apply_date
    HAVING bool_or((factor_ok AND available_date > apply_date AND apply_basis = 'krx_base_price')
                   OR (NOT factor_ok AND factor_source = 'krx_base_inconsistent'
                       AND price_resolution = 'unresolved'))
) g ON g.ticker = a.ticker AND g.apply_date = a.date
WHERE a.date <= as_of
""",
    "v_holder_annual": _HOLDER_ANNUAL,
    "v_dividend_annual": _DIVIDEND_ANNUAL,
    "v_dividend_dps": _DIVIDEND_DPS,
    "v_shares_annual": _SHARES_ANNUAL,
    "v_treasury_annual": _TREASURY_ANNUAL,
    "v_short_merged": _SHORT_MERGED,
    "v_macro_series": _MACRO_SERIES,
    "v_audit_annual": _AUDIT_ANNUAL,
    "v_market_index": _MARKET_INDEX,
    "v_consensus_profit": _CONSENSUS_PROFIT,
}


def render_body(name: str, sources: dict[str, str], template: str | None = None) -> str:
    """템플릿의 읽는 자리를 `sources[table]`(관계식 문자열)로 채운다."""
    body = template if template is not None else TEMPLATES[name]
    fill = {t: sources[t] for t in MACRO_INPUTS[name]}
    return body.format(lag_factor=FACTOR_LAG_SESSIONS, lag_price=PRICE_LAG_SESSIONS,
                       lag_consensus=CONSENSUS_LAG_SESSIONS, lag_fin=FIN_LAG_SESSIONS,
                       ttm_span_min=TTM_SPAN_MIN_DAYS, ttm_span_max=TTM_SPAN_MAX_DAYS,
                       quarter_gap_min=QUARTER_GAP_MIN_DAYS,
                       quarter_gap_max=QUARTER_GAP_MAX_DAYS,
                       fiscal_year_min=FISCAL_YEAR_MIN_DAYS,
                       fiscal_year_max=FISCAL_YEAR_MAX_DAYS,
                       bonus_window=BONUS_SCALE_WINDOW_SESSIONS,
                       **fill).strip()


def parquet_source(equity_root: Path, table: str) -> str:
    """커밋된 equity 테이블의 current_build 파티션을 읽는 `read_parquet([...])` (절대경로).

    MANIFEST 의 `partitions[].path` 만 쓴다 — 디렉토리 glob 은 `_reject/`·구버전 `v=` 를 함께 문다.
    `hive_partitioning=false`: `year=`·`v=` 축은 테이블 컬럼이 아니다(파일 안에 없다).
    """
    pb = inputs.resolve(equity_root, table)
    globs = ", ".join(f"'{Path(g).resolve()}'" for g in pb.globs)
    return f"read_parquet([{globs}], hive_partitioning=false)"


def render_macros(equity_root: Path) -> tuple[dict[str, str], dict[str, str]]:
    """카탈로그용 `{시그니처: 본문}` 과 `{매크로: 건너뛴 이유}`.

    입력 테이블이 아직 커밋되지 않은 매크로(또는 그것에 의존하는 매크로)는 만들지 않고 이유를
    남긴다 — 깨진 매크로를 카탈로그에 싣지 않는다(카탈로그 없는 상태 = 소비 불가, GATES §9 §8-6).
    """
    resolved: dict[str, str] = {}
    missing: dict[str, str] = {}
    for table in sorted({t for ts in MACRO_INPUTS.values() for t in ts}):
        try:
            resolved[table] = parquet_source(equity_root, table)
        except FileNotFoundError as e:
            missing[table] = str(e)
    macros: dict[str, str] = {}
    skipped: dict[str, str] = {}
    for name in SIGNATURES:
        absent = [t for t in MACRO_INPUTS[name] if t not in resolved]
        dep_skipped = [d for d in MACRO_DEPENDS.get(name, ()) if d in skipped]
        if absent or dep_skipped:
            skipped[name] = (f"not_built: inputs={absent}" if absent
                             else f"depends_on_skipped: {dep_skipped}")
            continue
        macros[SIGNATURES[name]] = render_body(name, resolved)
    return macros, skipped


def install_temp_macros(con: duckdb.DuckDBPyConnection, sources: dict[str, str],
                        overrides: dict[str, str] | None = None,
                        names: tuple[str, ...] | None = None) -> list[str]:
    """`sources` 로 채울 수 있는 매크로를 TEMP MACRO 로 세션에 올린다. 만든 이름을 돌려준다.

    `names` 를 주면 그 매크로와 그것이 직접 부르는 매크로(`MACRO_DEPENDS` 한 단계)만 올린다 —
    입력 열을 좁혀 읽는 빌드 세션(`input_columns`)에서 쓰지 않는 매크로가 없는 열에 바인딩하다
    멈추지 않게 한다. 의존은 한 단계만 편다(지금 `MACRO_DEPENDS` 는 깊이 1 이다).
    `overrides[name]` 은 그 매크로의 템플릿을 바꿔 끼운다 — 부정 픽스처(FX-N-006 나눗셈)용.
    """
    wanted = (None if names is None
              else {*names, *(d for n in names for d in MACRO_DEPENDS.get(n, ()))})
    made: list[str] = []
    for name, sig in SIGNATURES.items():
        if wanted is not None and name not in wanted:
            continue
        if any(t not in sources for t in MACRO_INPUTS[name]):
            continue
        if any(d not in made for d in MACRO_DEPENDS.get(name, ())):
            continue
        body = render_body(name, sources, (overrides or {}).get(name))
        con.execute(f"CREATE OR REPLACE TEMP MACRO {sig} AS TABLE {body}")
        made.append(name)
    return made


__all__ = ["AUDIT_NON_CLEAN_CLASSES", "BONUS_SCALE_WINDOW_SESSIONS", "CONSENSUS_LAG_SESSIONS", "FACTOR_LAG_SESSIONS",
           "FIN_LAG_SESSIONS", "FISCAL_YEAR_MAX_DAYS", "FISCAL_YEAR_MIN_DAYS", "ISOLATED", "MACRO_DEPENDS",
           "MACRO_INPUTS", "MIXED_KIND_WORDS", "NON_COMMON_KIND_WORDS", "PRICE_LAG_SESSIONS",
           "QUARTER_GAP_MAX_DAYS",
           "QUARTER_GAP_MIN_DAYS", "SIGNATURES", "TEMPLATES", "TTM_SPAN_MAX_DAYS",
           "TTM_SPAN_MIN_DAYS", "install_temp_macros", "kind_class_sql", "parquet_source", "render_body",
           "render_macros"]
