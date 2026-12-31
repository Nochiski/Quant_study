"""`EquityDuckdbAdapter` 가 답하는 field_id 선언표 — 원천(`SOURCE_SPECS`)과 필드(`FIELD_SPECS`).

정본은 `database/docs/EQUITY_FIELD_MAP.md` §2 의 42 field_id 판정과 `EQUITY_DESIGN.md` §4-2~§4-6 의
테이블 grain·컬럼이다. 어댑터 본체(`_adapter.py`)는 **이 표를 해석만** 하고 field_id 별 분기를 두지
않는다 — 새 필드는 여기 한 행을 더하는 것으로 끝난다.

읽는 방식은 둘뿐이다(`SourceMode`).

`GRID`  (ticker, session) 격자 위의 일별 행 — `price_daily`·`price_adj_daily`(조정 공백 적용일을
        가린 카탈로그 뷰 `v_adj_close` 로 읽는다, #220) · 격자 3테이블
        `flow_daily`·`short_daily`·`credit_daily`(무상증자 척도 창을 가린 카탈로그 뷰
        `v_credit_balance` 로 읽는다, #249). 랙 n 은 **정확히 n 세션 전 행**이고 그 세션에
        행이 없으면 셀을 내지 않는다(합성 금지 — 재상장 구간 첫날이 직전 구간 값을 물지 않는다).
        격자 3테이블은 `fill_kind`(STRUCT(kind, evidence)) 로 결측 사유를 함께 주고
        (`SourceSpec.kind_expr`), 어댑터는 그것을 `CellKind` 로 옮긴다.
`LATEST` `available_date` 축의 관측 — 재무·컨센서스·의견·배당·자사주·임원지분. 셀 값은 **컷오프
        (as_of 에서 랙 n 세션 전 거래일) 이하의 마지막 관측**이고, `available_date` 는 그 관측의
        공개일이다(세션과 다를 수 있다 — 계약은 `available_date ≤ as_of` 만 요구한다). 관측이
        하나도 없으면 셀을 내지 않는다. 관측 하나를 고르는 규칙(`reduce`)이 grain 을 (축,
        available_date) 로 줄인다 — `pick`(정렬 1행) 또는 `sum`(같은 공개일의 행 합).

축(`SourceAxis`)은 `TICKER` 아니면 `CORP` 다. corp 축 테이블은 티커 컬럼이 없어(법인→티커 1:N,
DESIGN §4-4·§4-5) 어댑터가 `corp_ticker` 로 전개하며, **한 법인의 종류주 티커 전부가 같은 값을
받는다**(재무·지분은 법인 사실이라 옳고, `dividend_event` 는 종류 축을 접으므로 우선주 티커도
보통주 DPS 를 받는다 — FIELD_MAP §2 `event.dividend_per_share` 부분 판정의 근거 ②). `corp_ticker`
는 시점축 없는 현재 스냅샷이라 폐지·티커 재사용 구간에서 대응이 어긋날 수 있다(DESIGN §4-5 6).

랙의 정본은 **`dataset_profile`(S19)의 `recommended_lag_sessions`** 이고, 어댑터가 부팅할 때
읽어 field_id 마다 적용한다. 아래 `SourceSpec.lag_sessions`·`lag_basis` 는 그 표가 없는 루트
(구판·손 픽스처)를 위한 **폴백**일 뿐이며, 폴백이 쓰이면 `list_fields()` 의 `available_date_basis`
에 그 사실이 드러난다. 두 값이 갈리면 대장이 이긴다 — 어댑터가 자기 상수로 PIT 를 우기면
공개 전 값을 내주게 된다(TECH_DEBT §4). 소비자는 질의의 `lag_overrides` 로 필드마다 늘릴 수 있다.

여기 없는 field_id 는 `list_fields()` 밖이고 질의하면 `INVALID_QUERY` 다(mock 폴백 없음).
미지원 사유는 원장 프로필의 필드 존재 여부로 구분하고, `UNSUPPORTED_FIELDS` 에 개발 근거를 둔다.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum

from strategy_workbench.domain.equity.facade.research_data import (
    OPEN_MACRO_SERIES,
    FieldFrequency,
    FieldValueType,
    MacroSeries,
)

PRICE_TABLE = "price_daily"
CALENDAR_TABLE = "trading_calendar"
# 시장 지수 종가. 결과 옆 참고선(GAP-09)과, 종목 격자에 퍼뜨린 시장 지수 필드의 원천(N-104)이다.
INDEX_TABLE = "index_daily"
SPAN_TABLE = "security_span"
UNIVERSE_TABLE = "universe_daily"
PROFILE_TABLE = "dataset_profile"
POLICY_TABLE = "universe_policy"
SECURITY_TABLE = "security"
FACTOR_TABLE = "adj_factor"
CORP_TICKER_TABLE = "corp_ticker"
FIN_TABLE = "fin_std"
DISCLOSURE_TABLE = "disclosure_version"
CONSENSUS_TABLE = "consensus_daily"
OPINION_TABLE = "opinion_daily"
DIVIDEND_TABLE = "dividend_event"
# 정기보고서 표(원장 S15 · S16) — 한 보고서가 주주 · 취득방법 · 주식 종류마다 여러 줄이다.
OWNERSHIP_TABLE = "ownership_snapshot"
TREASURY_TABLE = "treasury_stock"
SHARES_TABLE = "shares_outstanding"
EVENT_TABLE = "corp_event"
HOLDER_TABLE = "holder_daily"
FLOW_TABLE = "flow_daily"
SHORT_TABLE = "short_daily"
CREDIT_TABLE = "credit_daily"
# WISE 컨센서스·재무비율 3표(원장 S26, e1.30.0 — #608). 2026-09-01 수집분부터 있다.
CONSENSUS_MATRIX_TABLE = "consensus_matrix"
CONSENSUS_ANNUAL_TABLE = "consensus_annual"
FIN_RATIO_WISE_TABLE = "fin_ratio_wise"
# WICS 업종 주간 스냅샷. 시점 축이 없어 필드로 내지 않고 홈 섹터맵(최신 장 하나)만 읽는다.
SECTOR_TABLE = "sector_snapshot"

ADJ_TABLE = "price_adj_daily"
CONSENSUS_MACRO = "v_consensus"
FIN_MACRO = "v_fin_latest"
CREDIT_MACRO = "v_credit_balance"
SHORT_MACRO = "v_short_merged"
ADJ_MACRO = "v_adj_close"
MACRO_SERIES_TABLE = "macro_series"
MACRO_SERIES_MACRO = "v_macro_series"
# 정기보고서 표의 그날 최근 사업보고서 한 줄(N-93) — 줄 고르기 규칙은 원장 뷰가 정한다
HOLDER_ANNUAL_MACRO = "v_holder_annual"
DIVIDEND_ANNUAL_MACRO = "v_dividend_annual"
# 주당 배당의 그날 주식 기준 판(N-97 ⑧) — 보고서 줄 + 공개일 뒤 보통주 주식 수가 바뀐 날마다 한 줄
DIVIDEND_DPS_MACRO = "v_dividend_dps"
SHARES_ANNUAL_MACRO = "v_shares_annual"
TREASURY_ANNUAL_MACRO = "v_treasury_annual"
# 원장이 접지 못한 사건(#369) — 필드 원천이 아니라 백테스트 사건 피드가 읽는다
UNFOLDED_MACRO = "v_unfolded_event"
# N-104 - 사업보고서 감사의견 비적정 · 코스피 · 코스닥 지수를 종목 격자에 · 컨센서스 영업이익 ·
# 순이익을 WISE 로 잇기. 판정 규칙은 원장 뷰가 정하고 어댑터는 열만 고른다.
AUDIT_TABLE = "audit_opinion"
AUDIT_ANNUAL_MACRO = "v_audit_annual"
MARKET_INDEX_MACRO = "v_market_index"
CONSENSUS_PROFIT_MACRO = "v_consensus_profit"

REQUIRED_TABLES = (CALENDAR_TABLE, SPAN_TABLE, UNIVERSE_TABLE, POLICY_TABLE, PRICE_TABLE)


class SourceMode(Enum):
    GRID = "grid"
    LATEST = "latest"


class SourceAxis(Enum):
    TICKER = "ticker"
    CORP = "corp_code"


class Reduce(Enum):
    NONE = "none"  # GRID — 격자 행이 이미 (축, 세션) 유일
    PICK = "pick"  # (축, available_date) 당 정렬 첫 행
    SUM = "sum"  # (축, available_date) 당 값 합 — 전부 NULL 이면 NULL


@dataclass(frozen=True)
class SourceSpec:
    """필드들이 공유하는 읽는 자리 하나. `relation` 은 테이블 이름 또는 카탈로그 매크로 이름.

    `kind_expr` 은 격자 테이블(S08~S10)의 `fill_kind` STRUCT 에서 결측 사유를 꺼내는 식이다
    (`fill_kind['kind']`). `short_daily` 처럼 한 테이블이 원천마다 `fill_kind` 를 따로 두면
    **읽는 자리도 원천마다 하나**다 — 같은 relation 위의 SourceSpec 두 개가 서로 다른
    `kind_expr` 을 갖는다. None 이면 그 원천에는 결측 사유 축이 없어 셀 종류는 값 유무로만
    갈린다(값 있으면 OBSERVED, 없으면 MISSING).

    `pick_order` 는 두 모드에 다 쓴다 — `LATEST` 는 (축 키, available_date) 당 1행,
    `GRID` 는 (축 키, date) 당 1행을 고른다. GRID 에서 필요한 것은 `flow_daily` 뿐이다
    (grain 에 `src` 가 들어 한 격자 셀에 원천 수만큼 행이 올 수 있다).

    `row_filter` 는 원장 필드 선언에 행 필터(`FieldProfile.row_filter`)가 있으면 그것을 그대로
    담고, 더 좁힐 때는 그 뒤에 `AND` 로 조건을 잇는다. 그 대조는
    `tests/contract/test_equity_field_contract_parity.py` 가 맡는다(#583).

    `date_expr` 는 격자 날짜 열이 `date` 가 아닌 표의 날짜 식이다(WISE 매트릭스·연간은 지식 세션
    `available_date`, #608). 어댑터가 관계식을 감싸 그 값을 `date` 로 붙이므로 격자 질의와 커버율이
    같은 열 이름을 읽는다. GRID·비매크로 원천만 쓴다.

    `carry_sessions` 는 날짜 식 격자에서 어떤 세션에 그 세션 판(수집분)이 **통째로** 없을 때
    이만큼 세션 안의 가장 최근 판을 그 세션 판으로 쓰는 한도다(WISE — 수집 시각이 바뀐 날,
    수집이 실패한 날).
    판 단위로만 잇고 종목별로는 잇지 않는다 — 그날 판에 없는 종목은 그대로 결측이다. 어댑터가
    관계식에서 판을 세션에 펼친다(`_adapter._relation`). `date_expr` 가 있는 원천만 쓴다.

    `required_columns` 는 매크로 원천이 선언 밖에서(`row_filter` 등) 읽는 열이다. 매크로는 게시돼
    있어도 옛 카탈로그면 그 열이 없을 수 있어, 어댑터가 부팅 때 확인하고 없으면 이 원천만 뺀다.

    `masked_expr` 은 원장 뷰가 값이 틀려 일부러 가린 행의 표시 식이다(참이면 셀 종류 MASKED, 값은
    NULL). 무엇을 가릴지는 뷰가 정하고 어댑터는 표시만 읽는다 — MASKED 셀은 실행 결측 정책이
    채우지 않는다(#298). 뷰의 가림 표시 열 선언은 원장 `views.MASK_COLUMNS` 이고, 이 배선이 그
    선언과 같은지는 `tests/contract/test_equity_field_contract_parity.py` 가 본다. 부팅 검사가
    카탈로그 열과 이름으로 대조하므로 식이 아니라 열 이름을 쓴다(없으면 `catalog_columns_missing`).
    가림 표시를 둔 원천은 필드를 하나만 낸다 — 팩터 평가기(`_value_spans`)가 가린 칸 경계를 필드마다
    따로 이어, 한 원천의 두 필드를 시점을 달리해 섞는 식은 같은 행의 층 이동을 건너도 결측이 되지
    않는다(필드를 더하려면 평가기를 먼저 원천 단위로 바꾼다, #349 리뷰 P3-3).

    `profiled` 가 거짓이면 이 원천 필드의 랙 · 값 타입 정본이 `dataset_profile` 이 아니다. 매크로
    계열(N-111)은 원장이 그 표에 올리지 않고 계열 선언(`rules_s28.OPEN_SERIES`)이 정본이라, 필드
    선언의 랙이 폴백이 아니라 정본의 생성물이다 — 부팅 폴백 경고와 근거의 폴백 표시를 내지 않는다.

    `omitted_is_zero` 는 그 원천의 `src_omitted`(원천이 행을 뺀 칸)가 원장 규약상 "그날 0" 이라는
    선언이다. 참이면 어댑터가 그 칸을 값 0 의 SOURCE_OMITTED_ZERO 로 내고, 거짓이면 MISSING 으로
    접는다(#371). 어느 원천이 참인가의 정본은 FIELD_MAP §1 「결측 어휘」다.
    """

    name: str
    dataset_id: str
    relation: str
    is_macro: bool
    mode: SourceMode
    axis: SourceAxis
    key_column: str
    available_expr: str
    content_expr: str
    reduce: Reduce
    row_filter: str | None
    pick_order: str | None
    lag_sessions: int
    lag_basis: str
    requires: tuple[str, ...]
    frequency: FieldFrequency
    kind_expr: str | None = None
    required_columns: tuple[str, ...] = ()
    masked_expr: str | None = None
    omitted_is_zero: bool = False
    date_expr: str | None = None
    carry_sessions: int | None = None
    profiled: bool = True


@dataclass(frozen=True)
class FieldSpec:
    """어댑터가 답하는 field_id 하나. `expr` 은 `source` 관계 위의 SELECT 식이다."""

    field_id: str
    source: str
    expr: str
    label: str
    unit: str
    value_type: FieldValueType
    description: str
    disclosure_basis: str
    evidence: str
    # 분할·증자 조정 없는 원주가 시계열이면 시점 간 변화를 잴 때 쓸 조정 필드 id(BACKLOG-018).
    # compile 이 필드 계약(`FieldMetadata.adjusted_field_id`)으로 읽어 warning 을 낸다.
    adjusted_field_id: str | None = None
    # 원천 폴백 랙(`SourceSpec.lag_sessions`)과 다른 필드만 적는다. 한 원천 안에서 원장
    # dataset_profile 의 랙이 갈리는 경우다(price 원천의 market_cap·shares_outstanding, 이슈 #246).
    lag_sessions: int | None = None
    lag_basis: str | None = None
    # 값이 행보다 늦게 공개되는 필드만 적는다 — 원천 relation 의 공개일 열 이름(LATEST PICK 원천).
    # 부팅 검사가 카탈로그 열과 이름으로 대조하므로 식은 쓰지 않는다.
    # 행은 원천의 `available_expr` 로 고르고, 이 날이 컷오프보다 늦으면 그 셀은 그때까지 결측이다.
    # 재무 TTM 은 창 안 분기가 정정 재제출로 행보다 늦게 접수되면 그날 완성된다(#238).
    available_expr: str | None = None
    # 필드 고르기 화면의 묶음(N-102). id 앞머리의 묶음(`field_group`)과 다른 필드만 적는다.
    group: str | None = None


# 재무 TTM 의 공개일 열(v_fin_latest, #238) — 창 안 네 분기값 공개일의 max. 흐름 필드가 행 대신
# 이 날부터 보인다. 옛 카탈로그에 이 열이 있는지는 어댑터가 부팅 때 이 선언에서 끌어와 확인한다.
_TTM_INCOME_AVAILABLE = "ttm_income_available_date"
_TTM_CF_AVAILABLE = "ttm_cf_available_date"

# ── 원천 (읽는 자리) ──────────────────────────────────────────────────────────
# 폴백 랙은 원장 dataset_profile(S19) 선언과 같다. 표가 없는 루트(옛 루트·부분 동기화 루트)에서도
# 원장보다 짧게 읽으면 공개 전 값을 조용히 쓰게 된다(silent look-ahead, 이슈 #246). 같은지는
# `tests/contract/test_equity_fallback_lag.py` 가 원장 선언과 대조한다.

_PRICE_LAG_BASIS = (
    "price_daily.available_date = date (S04 available_rule — 가격류 stage lag_known=true, 공표 "
    "시각 미제공이라 세션 종가 확정 시점) → 0 세션"
)
_ADJ_LAG_BASIS = (
    "price_adj_daily.available_date = date (S23 available_rule — fold_date = greatest(apply_date, "
    "available_date) 규약상 접힌 계수는 전부 그날 이전에 공개됐다) → 0 세션"
)
_SHARES_LAG_BASIS = (
    "price_daily.shares_out ← stg_listing_daily(stage lag_known=false) — KRX 일별 마스터 게시 "
    "시각을 모른다 → dataset_profile(S19) 선언과 같은 1 세션"
)
_DART_LAG_BASIS = (
    "available_date = rcept_dt (DART 접수일, basis derived) — 접수 시각 미제공이라 그날 장중에 쓸 "
    "수 있었는지 모른다 → dataset_profile(S19) 선언과 같은 1 세션"
)
_CONSENSUS_LAG_BASIS = (
    "wise available_date = fetched_date(measured), v3 = collected_date(measured) — 관측 시각은 "
    "미측정이라 dataset_profile(S19) 선언과 같은 1 세션(v3 의 +1영업일은 dataset_profile 이 "
    "적용한다)"
)
_OPINION_LAG_BASIS = (
    "opinion_daily.available_date = obs_date — wise 는 measured(fetched_date), v3 는 default + "
    "coverage_degraded(수집 시각 컬럼 없음, DESIGN §4-6) → dataset_profile(S19) 선언과 같은 1 "
    "세션이되 v3 구간은 잰 값이 아니다"
)
_GRID_LAG_BASIS = (
    "available_date = date (basis default) — S08~S10 stage 원천이 전부 lag_known=false 라 공표 "
    "시각을 모른다 → 익일 지식으로 쓴다. dataset_profile(S19) 선언과 같은 1 세션"
)
_CREDIT_LAG_BASIS = (
    "available_date = 잔고 기준일 (basis default) — 공표는 T+2 이나 우리 체인은 T+3 아침에 받는다"
    "(stage lag_known=false, 실입수 observed − date = +3일) → dataset_profile(S19) 선언과 같은 "
    "3 세션(EQUITY_FIELD_MAP DEFECT-E01 정정)"
)

_WISE_LAG_BASIS = (
    "available_date = WISE 수집 시각으로 센 지식 세션(원장 S26, basis derived — 장 시작 "
    "09:00 KST 전 수집분은 직전 세션, 그 뒤 수집분은 그 세션) → dataset_profile(S19) 선언과 "
    "같은 1 세션이라 장 전 수집분은 그날 쓴다"
)
# WISE 판(수집분)이 통째로 빠진 세션에 직전 판을 잇는 한도. 운영 fi 의 추정치 유예 상한
# (`FI_COVERAGE_GRACE_MAX` 5 거래일, N-47)과 같은 크기 — 그보다 오래 끊기면 값이 아니라 수집 장애다.
_WISE_SNAPSHOT_CARRY_SESSIONS = 5
_INDEX_LAG_BASIS = (
    "index_daily.available_date = date - 지수 종가는 장 마감 확정값이라 그날 쓴다 → "
    "dataset_profile(S19) 선언과 같은 0 세션"
)
_UNIVERSE_LAG_BASIS = (
    "universe_daily.available_date = date (basis default) - KRX 일별 마스터 · 공시 신호의 게시 "
    "시각을 모른다 → dataset_profile(S19) 선언과 같은 1 세션"
)

# WISE 컨센서스 매트릭스(c1050001 T4)의 계정 코드와 비교 시점(lookback)
_WISE_MATRIX_ACCOUNTS = {"op": "121500", "ni": "122710"}
_WISE_MATRIX_LOOKBACKS = ("current", "1w", "1m", "3m")
# 같은 매트릭스의 나머지 계정(N-104) - 지표 → (계정 코드, 이름, 단위, 값 타입, 단위 문구).
# 올해 결산 추정(`wise_annual_fy0`)은 영업이익 · 순이익만 읽으므로 위 표와 나눠 둔다.
_WISE_MATRIX_MORE: dict[str, tuple[str, str, str, FieldValueType, str]] = {
    "revenue": ("121000", "매출액", "억원", FieldValueType.AMOUNT, "억원"),
    "eps": ("312000", "EPS", "KRW", FieldValueType.AMOUNT, "원"),
    "bps": ("314000", "BPS", "KRW", FieldValueType.AMOUNT, "원"),
    "roe": ("211500", "ROE", "pct", FieldValueType.RATIO, "퍼센트"),
    "per": ("382000", "PER", "배", FieldValueType.RATIO, "배"),
    "pbr": ("382400", "PBR", "배", FieldValueType.RATIO, "배"),
    "recommendation": ("610100", "투자의견 점수", "score", FieldValueType.RATIO, "점, 실측 2 ~ 5"),
}
_WISE_MATRIX_CODES = {
    **_WISE_MATRIX_ACCOUNTS,
    **{metric: row[0] for metric, row in _WISE_MATRIX_MORE.items()},
}
# WISE cF4002 연간 비율(PER·PBR·현금배당수익률)의 계정 코드
_WISE_RATIO_ACCOUNTS = {"per": "382100", "pbr": "382500", "dividend_yield": "431800"}


def _wise_matrix_source(metric: str, lookback: str) -> SourceSpec:
    """WISE 매트릭스의 (계정, 비교 시점) 하나를 읽는 지식 세션 격자 원천.

    격자 날짜는 원장이 수집 시각으로 센 지식 세션(`available_date`)이다 — 장 전 수집분이 그날 셀에
    든다. 한 지식 세션에 수집분이 둘이면(토요일·월요일 06:00 수집은 둘 다 금요일 지식) 늦게 받은
    것을 쓰고, 한 세션에 판이 통째로 없으면 직전 판을 `_WISE_SNAPSHOT_CARRY_SESSIONS` 세션까지
    잇는다. 수집분마다 그 수집 달 이후로 끝나는 결산기 가운데 가장 가까운 기(원장 `fy_rank = 1`)를
    고른다. 1주·1개월·3개월 전 값은 우리가 이력을 늦춰 만든 값이 아니라 WISE 가 그 수집일에 준
    비교값이다. 행 필터는 원장 필드 선언(`rules_s26`) 그대로다.
    """
    return SourceSpec(
        name=f"wise_matrix_{metric}_{lookback}",
        dataset_id=CONSENSUS_MATRIX_TABLE,
        relation=CONSENSUS_MATRIX_TABLE,
        is_macro=False,
        mode=SourceMode.GRID,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="available_date",
        content_expr="coalesce(base_date, fetched_date)",
        reduce=Reduce.NONE,
        row_filter=(
            f"acc_cd = '{_WISE_MATRIX_CODES[metric]}' AND lookback = '{lookback}' "
            "AND fy_rank = 1"
        ),
        # fy_rank = 1 은 수집분당 한 행이다 — 같은 지식 세션이면 늦게 받은 수집분
        pick_order="fetched_date DESC",
        lag_sessions=1,
        lag_basis=_WISE_LAG_BASIS,
        requires=(CONSENSUS_MATRIX_TABLE,),
        frequency=FieldFrequency.DAILY,
        date_expr="available_date",
        carry_sessions=_WISE_SNAPSHOT_CARRY_SESSIONS,
    )


def _wise_ratio_source(name: str) -> SourceSpec:
    """WISE 재무비율 표(cF4002)의 계정 하나를 읽는 최신값 원천.

    원장이 같은 원문을 접어 `fetched_date` 는 그 원문을 처음 본 날이다 — 컷오프 이하 최신 판의
    값이 다음 판까지 이어진다. 한 지식 세션에 판이 둘이면 늦게 받은 판, 한 판 안에서는 추정이 아닌
    12월기 가운데 가장 늦은 기를 고른다.
    """
    return SourceSpec(
        name=f"wise_ratio_{name}",
        dataset_id=FIN_RATIO_WISE_TABLE,
        relation=FIN_RATIO_WISE_TABLE,
        is_macro=False,
        mode=SourceMode.LATEST,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="available_date",
        content_expr="fetched_date",
        reduce=Reduce.PICK,
        row_filter=(
            f"accode = '{_WISE_RATIO_ACCOUNTS[name]}' AND NOT is_estimate AND period LIKE '____12'"
        ),
        pick_order="fetched_date DESC, period DESC, seq",
        lag_sessions=1,
        lag_basis=_WISE_LAG_BASIS,
        requires=(FIN_RATIO_WISE_TABLE,),
        frequency=FieldFrequency.ANNUAL,
    )


_MACRO_LAG_BASIS = (
    "available_date = 값이 공개된 한국 날짜(원장 macro_series, 기간 끝 + 계열마다 정한 달력일) → "
    "그날 장에서 못 쓰는 만큼의 세션 랙은 필드마다 원장 계열 선언(rules_s28.OPEN_SERIES)을 따른다"
)


def _macro_source(name: str, frequency: FieldFrequency) -> SourceSpec:
    """매크로 계열을 모든 종목에 붙인 원장 뷰(`v_macro_series`, N-101)를 읽는 격자 원천.

    뷰가 그날 보이는 값(공개일 이하 가장 늦은 기간, 오래 멈춘 계열은 빈 값)을 고르고, 어댑터는 열만
    읽는다. 매크로 표가 없는 판이면 뷰가 카탈로그에 없어 이 원천의 필드만 빠진다. 일별과 월별은
    빈도만 다르다.
    """
    return SourceSpec(
        name=name,
        dataset_id=MACRO_SERIES_TABLE,
        relation=MACRO_SERIES_MACRO,
        is_macro=True,
        mode=SourceMode.GRID,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="available_date",
        content_expr="date",
        reduce=Reduce.NONE,
        row_filter=None,
        pick_order=None,
        # 필드마다 계열 선언의 랙을 적는다(`_macro_field`) — 이 값은 쓰이지 않는다
        lag_sessions=1,
        lag_basis=_MACRO_LAG_BASIS,
        requires=(MACRO_SERIES_TABLE, CALENDAR_TABLE, UNIVERSE_TABLE, MACRO_SERIES_MACRO),
        frequency=frequency,
        profiled=False,
    )


_BASE_SOURCES: tuple[SourceSpec, ...] = (
    SourceSpec(
        name="price",
        dataset_id=PRICE_TABLE,
        relation=PRICE_TABLE,
        is_macro=False,
        mode=SourceMode.GRID,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="date",
        content_expr="date",
        reduce=Reduce.NONE,
        row_filter=None,
        pick_order=None,
        lag_sessions=0,
        lag_basis=_PRICE_LAG_BASIS,
        requires=(PRICE_TABLE,),
        frequency=FieldFrequency.DAILY,
    ),
    SourceSpec(
        name="adj",
        dataset_id=ADJ_TABLE,
        # 조정 공백 적용일을 가린 수정주가를 원장 뷰에서 읽는다(#220). 가림 판정은 뷰 몫이라 여기
        # 다시 적지 않고, 가린 행(`adj_gap`)은 MASKED 로 내 결측 정책이 채우지 않는다(#298).
        # 카탈로그가 없거나 낡으면 이 원천도 빠진다 — 표로 돌아가 읽으면 가린 공백이 조용히 다시
        # 열린다.
        relation=ADJ_MACRO,
        is_macro=True,
        mode=SourceMode.GRID,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="available_date",
        content_expr="date",
        reduce=Reduce.NONE,
        row_filter=None,
        pick_order=None,
        lag_sessions=0,
        lag_basis=_ADJ_LAG_BASIS,
        requires=(ADJ_TABLE, FACTOR_TABLE, ADJ_MACRO),
        frequency=FieldFrequency.DAILY,
        masked_expr="adj_gap",
    ),
    SourceSpec(
        name="fin",
        dataset_id=FIN_TABLE,
        relation=FIN_MACRO,
        is_macro=True,
        mode=SourceMode.LATEST,
        axis=SourceAxis.CORP,
        key_column="corp_code",
        available_expr="available_date",
        content_expr="period_end",
        reduce=Reduce.PICK,
        # 옛 기간 정정본이 더 늦은 기간보다 늦게 접수되면 그 행은 고르지 않는다 — 컷오프에서 고를
        # 행은 "공개된 가장 최근 기간" 이고 그 판정은 뷰가 한다(v_fin_latest.period_frontier, #225).
        row_filter="period_frontier",
        # 같은 접수일에 여러 기간이 실리면(정정 일괄 재제출) 최신 기간·최신 보고서 종류를 고른다.
        pick_order="period_end DESC, report_code DESC",
        lag_sessions=1,
        lag_basis=_DART_LAG_BASIS,
        requires=(FIN_TABLE, DISCLOSURE_TABLE, CORP_TICKER_TABLE, FIN_MACRO),
        frequency=FieldFrequency.QUARTERLY,
        # #225 전에 만든 카탈로그의 v_fin_latest 에는 이 열이 없다 — 재생성 전까지 재무만 뺀다.
        required_columns=("period_frontier",),
    ),
    SourceSpec(
        name="consensus_eps",
        dataset_id=CONSENSUS_TABLE,
        relation=CONSENSUS_MACRO,
        is_macro=True,
        mode=SourceMode.LATEST,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="available_date",
        content_expr="obs_date",
        reduce=Reduce.PICK,
        # 관측 달 이후로 끝나는 회계기간(= FY1 이상)만 남기고 그 중 가장 가까운 기간을 고른다.
        row_filter="metric = 'eps' AND target_period >= strftime(obs_month, '%Y%m')",
        pick_order="target_period ASC, obs_month DESC",
        lag_sessions=1,
        lag_basis=_CONSENSUS_LAG_BASIS,
        requires=(CONSENSUS_TABLE, CONSENSUS_MACRO),
        frequency=FieldFrequency.MONTHLY,
    ),
    # FY2(N-119): 관측 달에서 12개월 뒤 이후로 끝나는 가장 가까운 회계기간. 1월에 FY1 이 넘어가도
    # 20세션 전 FY2 가 지금 FY1 과 같은 결산기라 같은 결산기끼리 변화율을 낸다. 한 공개일에 여러
    # 관측 달이 실리면(2026-09-01 의 지난 달 일괄 수집) 가장 늦은 관측 달을 먼저 고른다 - FY1 처럼
    # 기간을 먼저 고르면 옛 관측 달의 기간(그 달의 FY2 가 지금의 FY1)이 뽑힌다.
    SourceSpec(
        name="consensus_eps_fy2",
        dataset_id=CONSENSUS_TABLE,
        relation=CONSENSUS_MACRO,
        is_macro=True,
        mode=SourceMode.LATEST,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="available_date",
        content_expr="obs_date",
        reduce=Reduce.PICK,
        row_filter=(
            "metric = 'eps' AND target_period >= strftime(obs_month + INTERVAL 12 MONTH, '%Y%m')"
        ),
        pick_order="obs_month DESC, target_period ASC",
        lag_sessions=1,
        lag_basis=_CONSENSUS_LAG_BASIS,
        requires=(CONSENSUS_TABLE, CONSENSUS_MACRO),
        frequency=FieldFrequency.MONTHLY,
    ),
    SourceSpec(
        name="consensus_revenue",
        dataset_id=CONSENSUS_TABLE,
        relation=CONSENSUS_MACRO,
        is_macro=True,
        mode=SourceMode.LATEST,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="available_date",
        content_expr="obs_date",
        reduce=Reduce.PICK,
        row_filter="metric = 'revenue' AND target_period >= strftime(obs_month, '%Y%m')",
        pick_order="target_period ASC, obs_month DESC",
        lag_sessions=1,
        lag_basis=_CONSENSUS_LAG_BASIS,
        requires=(CONSENSUS_TABLE, CONSENSUS_MACRO),
        frequency=FieldFrequency.MONTHLY,
    ),
    SourceSpec(
        name="opinion",
        dataset_id=OPINION_TABLE,
        relation=OPINION_TABLE,
        is_macro=False,
        mode=SourceMode.LATEST,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="available_date",
        content_expr="obs_date",
        reduce=Reduce.PICK,
        row_filter=None,
        # 같은 (ticker, obs_date) 에 wise·v3 가 공존한다(DESIGN §4-6) — 잰 판본(coverage_degraded
        # = FALSE = wise)을 먼저 고르고 동률은 src 사전순. 겹친 구간의 값은 5축 전부 일치했다(P37).
        pick_order="coverage_degraded NULLS LAST, src",
        lag_sessions=1,
        lag_basis=_OPINION_LAG_BASIS,
        requires=(OPINION_TABLE,),
        frequency=FieldFrequency.DAILY,
    ),
    SourceSpec(
        name="buyback",
        dataset_id=EVENT_TABLE,
        relation=EVENT_TABLE,
        is_macro=False,
        mode=SourceMode.LATEST,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="available_date",
        content_expr="announce_date",
        reduce=Reduce.SUM,
        # 원장 사건 어휘다. `tsstk_aq` 는 원천 표(`stg_event_tsstk_aq`) 이름이라 행이 없다(#583).
        row_filter="event_type = 'treasury_buy'",
        pick_order=None,
        lag_sessions=1,
        lag_basis=_DART_LAG_BASIS,
        requires=(EVENT_TABLE,),
        frequency=FieldFrequency.EVENT,
    ),
    # ── 정기보고서 표(원장 S15 · S16) — 그날 최근 사업보고서 한 줄(N-93) ───────────────────
    # 사업보고서 고르기 · 줄 고르기 · 빈 값 규칙은 원장 뷰가 정하고 어댑터는 (법인, 공개일)마다
    # 한 줄을 읽기만 한다. 뷰는 늦게 낸 옛 연도 보고서에 행을 내지 않으므로 고를 행은 늘 하나다.
    SourceSpec(
        name="holder_annual",
        dataset_id=OWNERSHIP_TABLE,
        relation=HOLDER_ANNUAL_MACRO,
        is_macro=True,
        mode=SourceMode.LATEST,
        axis=SourceAxis.CORP,
        key_column="corp_code",
        available_expr="available_date",
        content_expr="coalesce(stlm_dt, available_date)",
        reduce=Reduce.PICK,
        row_filter=None,
        pick_order="bsns_year DESC",
        lag_sessions=1,
        lag_basis=_DART_LAG_BASIS,
        requires=(OWNERSHIP_TABLE, CORP_TICKER_TABLE, HOLDER_ANNUAL_MACRO),
        frequency=FieldFrequency.ANNUAL,
    ),
    SourceSpec(
        name="dividend_annual",
        dataset_id=DIVIDEND_TABLE,
        relation=DIVIDEND_ANNUAL_MACRO,
        is_macro=True,
        mode=SourceMode.LATEST,
        axis=SourceAxis.CORP,
        key_column="corp_code",
        available_expr="available_date",
        content_expr="coalesce(stlm_dt, available_date)",
        reduce=Reduce.PICK,
        row_filter=None,
        pick_order="bsns_year DESC",
        lag_sessions=1,
        lag_basis=_DART_LAG_BASIS,
        requires=(DIVIDEND_TABLE, CORP_TICKER_TABLE, DIVIDEND_ANNUAL_MACRO),
        frequency=FieldFrequency.ANNUAL,
    ),
    SourceSpec(
        name="dividend_dps",
        dataset_id=DIVIDEND_TABLE,
        relation=DIVIDEND_DPS_MACRO,
        is_macro=True,
        mode=SourceMode.LATEST,
        axis=SourceAxis.CORP,
        key_column="corp_code",
        available_expr="available_date",
        content_expr="coalesce(stlm_dt, available_date)",
        reduce=Reduce.PICK,
        row_filter=None,
        pick_order="bsns_year DESC",
        lag_sessions=1,
        lag_basis=_DART_LAG_BASIS,
        requires=(DIVIDEND_TABLE, CORP_TICKER_TABLE, DIVIDEND_DPS_MACRO),
        frequency=FieldFrequency.ANNUAL,
    ),
    SourceSpec(
        name="shares_annual",
        dataset_id=SHARES_TABLE,
        relation=SHARES_ANNUAL_MACRO,
        is_macro=True,
        mode=SourceMode.LATEST,
        axis=SourceAxis.CORP,
        key_column="corp_code",
        available_expr="available_date",
        content_expr="coalesce(stlm_dt, available_date)",
        reduce=Reduce.PICK,
        row_filter=None,
        pick_order="bsns_year DESC",
        lag_sessions=1,
        lag_basis=_DART_LAG_BASIS,
        requires=(SHARES_TABLE, CORP_TICKER_TABLE, SHARES_ANNUAL_MACRO),
        frequency=FieldFrequency.ANNUAL,
    ),
    SourceSpec(
        name="treasury_annual",
        dataset_id=TREASURY_TABLE,
        relation=TREASURY_ANNUAL_MACRO,
        is_macro=True,
        mode=SourceMode.LATEST,
        axis=SourceAxis.CORP,
        key_column="corp_code",
        available_expr="available_date",
        content_expr="coalesce(stlm_dt, available_date)",
        reduce=Reduce.PICK,
        row_filter=None,
        pick_order="bsns_year DESC",
        lag_sessions=1,
        lag_basis=_DART_LAG_BASIS,
        requires=(TREASURY_TABLE, CORP_TICKER_TABLE, TREASURY_ANNUAL_MACRO),
        frequency=FieldFrequency.ANNUAL,
    ),
    # ── 격자 3테이블 (S08~S10) — `fill_kind` 축을 갖는 GRID 원천 ──────────────
    SourceSpec(
        name="flow",
        dataset_id=FLOW_TABLE,
        relation=FLOW_TABLE,
        is_macro=False,
        mode=SourceMode.GRID,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="available_date",
        content_expr="date",
        reduce=Reduce.NONE,
        row_filter=None,
        # grain 이 (date, ticker, **src**) 라 한 격자 셀에 원장 행이 둘일 수 있다(상보 결합,
        # DESIGN §4-3). 포트 grain 은 (security, session, field) 하나뿐이므로 **결정적으로
        # 한 행을 고른다** — 키움(ka10060) 우선, 그다음 src 사전순. 키움을 앞세운 근거는
        # ① 13주체 전부를 주는 유일한 원천이고(KIS 는 etc_fnnc·natn·natfor 가 무대응 NULL)
        # ② 커버가 넓다(절단본 kiwoom 22,531행 vs kis 3,925행). 값을 섞지는 않는다 —
        # 고른 한 행의 값이 그대로 나가고, 두 원천이 겹치는 셀은 절단본 0 이며 서버에서도
        # `EG3_flow_daily.n_src_overlap` 이 매 빌드 센다. `src` 자체는 필드로 내지 않는다.
        pick_order="(src IS DISTINCT FROM 'kiwoom'), src",
        lag_sessions=1,
        lag_basis=_GRID_LAG_BASIS,
        requires=(FLOW_TABLE,),
        frequency=FieldFrequency.DAILY,
        kind_expr="fill_kind['kind']",
    ),
    SourceSpec(
        # 폐지 종목의 키움 빈칸을 KIS 로 채운 값을 원장 뷰에서 읽는다(N-105). 어느 원천을 쓰는지는
        # 뷰가 정한다. 카탈로그에 뷰가 없으면 이 원천이 빠진다 — 표로 돌아가면 폐지 종목이 조용히
        # 빈다.
        name="short",
        dataset_id=SHORT_TABLE,
        relation=SHORT_MACRO,
        is_macro=True,
        mode=SourceMode.GRID,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="available_date",
        content_expr="date",
        reduce=Reduce.NONE,
        row_filter=None,
        pick_order=None,  # grain (date, ticker) — 격자 셀당 1행
        lag_sessions=1,
        lag_basis=_GRID_LAG_BASIS,
        requires=(SHORT_TABLE, SHORT_MACRO),
        frequency=FieldFrequency.DAILY,
        kind_expr="fill_kind_short['kind']",
        # 키움 공매도 샤드가 그 종목·그날을 처리하고 행을 뺐으면 그날 공매도가 없었다(FX-3-001)
        omitted_is_zero=True,
    ),
    SourceSpec(
        name="lending",
        dataset_id=SHORT_TABLE,
        relation=SHORT_MACRO,
        is_macro=True,
        mode=SourceMode.GRID,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="available_date",
        content_expr="date",
        reduce=Reduce.NONE,
        row_filter=None,
        pick_order=None,
        lag_sessions=1,
        lag_basis=_GRID_LAG_BASIS,
        requires=(SHORT_TABLE, SHORT_MACRO),
        frequency=FieldFrequency.DAILY,
        kind_expr="fill_kind_lending['kind']",
    ),
    SourceSpec(
        name="credit",
        dataset_id=CREDIT_TABLE,
        # 무상증자 척도 창을 가린 잔고를 원장 뷰에서 읽는다(#249). 창 판정은 뷰 몫이라 여기
        # 다시 적지 않는다. 카탈로그가 없거나 낡으면 재무·컨센서스처럼 이 원천도 빠진다 — 표로
        # 돌아가 읽으면 가린 창이 조용히 다시 열린다.
        relation=CREDIT_MACRO,
        is_macro=True,
        mode=SourceMode.GRID,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="available_date",
        content_expr="date",
        reduce=Reduce.NONE,
        row_filter=None,
        pick_order=None,
        lag_sessions=3,
        lag_basis=_CREDIT_LAG_BASIS,
        requires=(CREDIT_TABLE, EVENT_TABLE, CREDIT_MACRO),
        frequency=FieldFrequency.DAILY,
        kind_expr="fill_kind['kind']",
        masked_expr="bonus_window",
    ),
    SourceSpec(
        name="insider",
        dataset_id=HOLDER_TABLE,
        relation=HOLDER_TABLE,
        is_macro=False,
        mode=SourceMode.LATEST,
        axis=SourceAxis.CORP,
        key_column="corp_code",
        available_expr="available_date",
        content_expr="rcept_dt",
        reduce=Reduce.SUM,
        row_filter="src = 'elestock'",
        pick_order=None,
        lag_sessions=1,
        lag_basis=_DART_LAG_BASIS,
        requires=(HOLDER_TABLE, CORP_TICKER_TABLE),
        frequency=FieldFrequency.EVENT,
    ),
    # ── WISE 3표(원장 S26, #608) — 2026-09-01 수집분부터 ─────────────────────────
    *(
        _wise_matrix_source(metric, lookback)
        for metric in _WISE_MATRIX_ACCOUNTS
        for lookback in _WISE_MATRIX_LOOKBACKS
    ),
    SourceSpec(
        name="wise_annual_fy0",
        dataset_id=CONSENSUS_ANNUAL_TABLE,
        relation=CONSENSUS_ANNUAL_TABLE,
        is_macro=False,
        # 그날 수집분에 당해 12월기 추정이 있는지가 곧 추정치 보유 여부라 격자로 읽는다 — 최신값으로
        # 읽으면 추정이 사라진 종목도 옛 수집분 값이 이어진다.
        mode=SourceMode.GRID,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="available_date",
        content_expr="fetched_date",
        reduce=Reduce.NONE,
        row_filter="period_kind = 'E' AND period = strftime(fetched_date, '%Y') || '12'",
        pick_order="fetched_date DESC, period_label",  # 같은 지식 세션이면 늦은 수집분
        lag_sessions=1,
        lag_basis=_WISE_LAG_BASIS,
        requires=(CONSENSUS_ANNUAL_TABLE,),
        frequency=FieldFrequency.DAILY,
        date_expr="available_date",
        carry_sessions=_WISE_SNAPSHOT_CARRY_SESSIONS,
    ),
    *(_wise_ratio_source(name) for name in _WISE_RATIO_ACCOUNTS),
    *(
        _wise_matrix_source(metric, lookback)
        for metric in _WISE_MATRIX_MORE
        for lookback in _WISE_MATRIX_LOOKBACKS
    ),
    # ── N-104 ─────────────────────────────────────────────────────────────────
    SourceSpec(
        name="market_index",
        dataset_id=INDEX_TABLE,
        # 지수 행을 그날 종목 격자에 붙이고 자기 시장 수익률을 고르는 일은 원장 뷰가 한다.
        relation=MARKET_INDEX_MACRO,
        is_macro=True,
        mode=SourceMode.GRID,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="available_date",
        content_expr="date",
        reduce=Reduce.NONE,
        row_filter=None,
        pick_order=None,
        lag_sessions=0,
        lag_basis=_INDEX_LAG_BASIS,
        requires=(INDEX_TABLE, UNIVERSE_TABLE, MARKET_INDEX_MACRO),
        frequency=FieldFrequency.DAILY,
    ),
    SourceSpec(
        name="universe",
        dataset_id=UNIVERSE_TABLE,
        relation=UNIVERSE_TABLE,
        is_macro=False,
        mode=SourceMode.GRID,
        axis=SourceAxis.TICKER,
        key_column="ticker",
        available_expr="available_date",
        content_expr="date",
        reduce=Reduce.NONE,
        row_filter=None,
        pick_order=None,
        lag_sessions=1,
        lag_basis=_UNIVERSE_LAG_BASIS,
        requires=(UNIVERSE_TABLE,),
        frequency=FieldFrequency.DAILY,
    ),
    SourceSpec(
        name="audit_annual",
        dataset_id=AUDIT_TABLE,
        relation=AUDIT_ANNUAL_MACRO,
        is_macro=True,
        mode=SourceMode.LATEST,
        axis=SourceAxis.CORP,
        key_column="corp_code",
        available_expr="available_date",
        content_expr="coalesce(stlm_dt, available_date)",
        reduce=Reduce.PICK,
        row_filter=None,
        pick_order="bsns_year DESC",
        lag_sessions=1,
        lag_basis=_DART_LAG_BASIS,
        requires=(AUDIT_TABLE, CORP_TICKER_TABLE, AUDIT_ANNUAL_MACRO),
        frequency=FieldFrequency.ANNUAL,
    ),
    SourceSpec(
        name="disclosure_delay",
        dataset_id=DISCLOSURE_TABLE,
        relation=DISCLOSURE_TABLE,
        is_macro=False,
        mode=SourceMode.LATEST,
        axis=SourceAxis.CORP,
        key_column="corp_code",
        available_expr="available_date",
        content_expr="rcept_dt",
        reduce=Reduce.PICK,
        # 원본 보고서만 - 정정은 과거 보고서의 지연을 바꾸지 않는다(원장 선언 그대로).
        row_filter="NOT is_correction",
        # 같은 날 원본이 둘이면(드물다) 더 늦은 쪽을 보수적으로 고른다.
        pick_order="delay_days DESC NULLS LAST, rcept_no DESC",
        lag_sessions=1,
        lag_basis=_DART_LAG_BASIS,
        requires=(DISCLOSURE_TABLE, CORP_TICKER_TABLE),
        frequency=FieldFrequency.QUARTERLY,
    ),
    *(
        SourceSpec(
            name=f"consensus_profit_{metric}",
            dataset_id=CONSENSUS_TABLE,
            # v3 미러가 멈춘 뒤 달을 WISE 매트릭스로 이은 뷰다. FY1 고르기는 v_consensus 와 같다.
            relation=CONSENSUS_PROFIT_MACRO,
            is_macro=True,
            mode=SourceMode.LATEST,
            axis=SourceAxis.TICKER,
            key_column="ticker",
            available_expr="available_date",
            content_expr="obs_date",
            reduce=Reduce.PICK,
            row_filter=f"metric = '{metric}' AND target_period >= strftime(obs_month, '%Y%m')",
            pick_order="target_period ASC, obs_month DESC",
            lag_sessions=1,
            lag_basis=_CONSENSUS_LAG_BASIS,
            requires=(CONSENSUS_TABLE, CONSENSUS_MATRIX_TABLE, CONSENSUS_PROFIT_MACRO),
            frequency=FieldFrequency.MONTHLY,
        )
        for metric in ("op", "ni")
    ),
)

# 같은 원장 뷰에서 새 열 하나만 읽는 원천(N-104). 옛 카탈로그에 새 열이 없으면 그 원천만 빠져야
# 하므로 기존 원천에 필드를 더하지 않고 이름만 다른 원천을 둔다 - 원천 이름 → 같은 설정을 빌릴 원천.
# 가림 표시를 둔 원천의 뷰에는 두지 않는다 - 평가기가 가린 칸 경계를 필드마다 따로 이어, 같은 행을
# 가리는 두 필드를 시점을 달리해 섞으면 층 이동을 건너도 결측이 되지 않는다(#349 리뷰 P3-3).
_SIBLING_SOURCES = {
    "holder_annual_max": "holder_annual",
}
_BASE_BY_NAME = {spec.name: spec for spec in _BASE_SOURCES}
SOURCE_SPECS: tuple[SourceSpec, ...] = (
    *_BASE_SOURCES,
    *(replace(_BASE_BY_NAME[base], name=name) for name, base in _SIBLING_SOURCES.items()),
    _macro_source("macro_daily", FieldFrequency.DAILY),
    _macro_source("macro_monthly", FieldFrequency.MONTHLY),
)

# ── 필드 ──────────────────────────────────────────────────────────────────────

# 흐름 계정(손익·현금흐름)은 v_fin_latest 의 ttm_* 를 낸다(#212). 원 계정은 보고서 종류가 기간을
# 정해 as-of 최신 관측을 그대로 내면 종목마다 기간이 섞였다. TTM 규칙(연속 4분기가 다 공개된 날
# 부터, 하나라도 비거나 연결·별도·매출 기준이 섞이면 결측, 3개월·연간 값으로 대신하지 않는다)의
# 정본은 원장 뷰 v_fin_latest 이고 어댑터는 컬럼만 고른다.
_FIN_TTM_DESCRIPTION = (
    "최근 4분기 합(TTM)입니다. 네 분기 값이 모두 공개된 날부터 보이고, 한 분기라도 비었거나 "
    "연결·별도 또는 매출 기준이 섞이면 빈 값입니다. 최신 기간의 합이 완성되지 않으면 이전 "
    "기간 값으로 대신하지 않습니다."
)
_FIN_EVIDENCE = (
    "equity.duckdb v_fin_latest(as_of) ← fin_std(vintage_kind='api_restated', CFS 우선 "
    "fs_div_used) × disclosure_version, 법인→티커는 corp_ticker"
)
_FIN_DISCLOSURE = "DART 정기보고서 접수일(rcept_no 의 rcept_dt) — 정정본 접수번호를 API 가 돌려준다"

# 격자 3테이블(S08~S10) 필드의 빈 셀 문장. 결측 어휘가 셀 종류로 옮겨지는 규칙은
# `SourceSpec.omitted_is_zero` 와 FIELD_MAP §1 「결측 어휘」가 정본이다.
_BLANK_NOT_ZERO = "값이 없는 날은 0 이 아니라 빈 값입니다."

# 정기보고서 표(S15 · S16) 필드의 공통 문장
_REPORT_DISCLOSURE = "DART 사업보고서 접수일(rcept_dt) 다음 거래일"
_REPORT_LATEST = (
    "그날까지 공개된 사업보고서 가운데 가장 최근 사업연도 보고서의 값이고, 그 보고서에 값이 없으면 "
    "옛 해 값으로 돌아가지 않고 빈 값입니다. 정정 보고서는 정정 접수일부터 보이므로 그 전까지는 "
    "전년 값이 보입니다."
)

# 자사주 표 세 필드의 빈 값 문장(N-94)
_TREASURY_BLANK = "거래가 없던 해는 0, 표를 못 읽거나 숫자 · 단위가 어긋난 보고서는 빈 값입니다. "
# 수량은 보고서 때 주식 수라 그날 상장주식수로 나누면 분할 뒤 틀린다(N-98)
_TREASURY_RATIO = "비율은 같은 보고서의 발행주식수로 나눕니다. "

# WISE 3표(원장 S26, #608) 필드의 공통 문장
_WISE_SINCE = "2026-09-01 수집분부터만 값이 있습니다."
_WISE_DISCLOSURE = (
    "WISE 화면 수집 시각(측정) — 장 시작 전 수집분은 그날, 그 뒤 수집분은 다음 세션부터 쓴다"
)
_WISE_METRIC_NAMES = {"op": "영업이익", "ni": "순이익"}
_WISE_LOOKBACK_NAMES = {"1w": "1주 전", "1m": "1개월 전", "3m": "3개월 전"}
# 비교 시점 0 을 빈 값으로 읽는 계정. 이미 연 영업이익 · 순이익의 같은 0 은 기존 값을 바꾸므로
# 따로 정한다(N-104 리뷰).
_WISE_ZERO_IS_BLANK = frozenset({"revenue"})


def _wise_matrix_field(metric: str, lookback: str) -> FieldSpec:
    if metric in _WISE_MATRIX_MORE:
        _, name, unit, value_type, unit_text = _WISE_MATRIX_MORE[metric]
    else:
        name, unit, value_type, unit_text = (
            _WISE_METRIC_NAMES[metric], "억원", FieldValueType.AMOUNT, "억원"
        )
    expr, zero_note, zero_evidence = "value", "", ""
    if lookback == "current":
        field_id, when, extra = f"wise.consensus_{metric}", "", ""
    else:
        when = _WISE_LOOKBACK_NAMES[lookback]
        field_id = f"wise.consensus_{metric}_{lookback}_ago"
        extra = f"WISE 가 그날 함께 준 {when} 시점 값이고 우리 이력을 늦춰 만든 값이 아닙니다. "
        if metric in _WISE_ZERO_IS_BLANK:
            # WISE 는 그 비교 시점에 컨센서스가 없으면 0 을 준다 - 매출 컨센서스가 0 일 수는 없다.
            # 행은 두고 값만 비워, 같은 판이 서는 세션에 앞 판 값을 잇지 않는다(N-104 리뷰).
            expr = "NULLIF(value, 0)"
            zero_note = f"{when} 시점에 컨센서스가 없던 종목은 0 이 아니라 빈 값입니다. "
            zero_evidence = ", 0 → NULL(그 시점 컨센서스 없음)"
    return FieldSpec(
        field_id=field_id,
        source=f"wise_matrix_{metric}_{lookback}",
        expr=expr,
        label=f"WISE 컨센서스 {name}{f'({when})' if when else ''}(가장 가까운 결산기, {unit_text})",
        unit=unit,
        value_type=value_type,
        description=(
            f"그날 수집 달 이후로 끝나는 가장 가까운 결산기의 {name} 컨센서스({unit_text})입니다. "
            + extra
            + zero_note
            + _WISE_SINCE
        ),
        disclosure_basis=_WISE_DISCLOSURE,
        evidence=(
            f"consensus_matrix.value (acc_cd='{_WISE_MATRIX_CODES[metric]}', "
            f"lookback='{lookback}', fy_rank = 1 — 수집 달 이후 가장 가까운 기, c1050001 T4)"
            + zero_evidence
        ),
    )


def _wise_ratio_field(name: str, label: str, unit: str, meaning: str) -> FieldSpec:
    return FieldSpec(
        field_id=f"wise.{name}",
        source=f"wise_ratio_{name}",
        expr="value",
        label=label,
        unit=unit,
        value_type=FieldValueType.RATIO,
        description=(
            f"WISE 가 주는 최근 12월 결산 실적 기준 {meaning}입니다. 결산기 말 주가 기준이라 그해 "
            "안에서는 거의 바뀌지 않고, 다음 판이 올 때까지 값이 이어집니다. " + _WISE_SINCE
        ),
        disclosure_basis=_WISE_DISCLOSURE,
        evidence=(
            f"fin_ratio_wise.value (accode='{_WISE_RATIO_ACCOUNTS[name]}', 추정이 아닌 12월기 중 "
            "가장 늦은 기, cF4002)"
        ),
        # 컨센서스가 아니라 확정 실적 기준 비율이다
        group="재무",
    )


# ── N-104 - 원장에 있던 값을 여는 필드 ────────────────────────────────────────
# 투자자 세부 주체(flow_daily) - 필드 이름 끝말, 원장 열, 화면 이름, KIS 대응 없음.
# KIS 행에는 기타금융 · 국가 · 지자체 · 기타외국인 열이 없다(원장 S08 KIS 대응표).
_FLOW_DETAIL: tuple[tuple[str, str, str, bool], ...] = (
    ("financial_investment", "fnnc_invt_krw", "금융투자", False),
    ("investment_trust", "invtrt_krw", "투신", False),
    ("insurance", "insrnc_krw", "보험", False),
    ("other_financial", "etc_fnnc_krw", "기타금융", True),
    ("bank", "bank_krw", "은행", False),
    ("government", "natn_krw", "국가 · 지자체", True),
    ("other_corporation", "etc_corp_krw", "기타법인", False),
    ("other_foreign", "natfor_krw", "기타외국인", True),
)
_FLOW_KIS_BLANK = "키움 원천이 없는 날 다른 원천으로 채운 행에는 이 주체가 없어 빈 값입니다. "
_FLOW_DISCLOSURE = "원장 날짜(공표 시각 미제공, basis default)"

_INDEX_DISCLOSURE = "지수 종가 확정 시점(장 마감)"
_UNIVERSE_DISCLOSURE = "KRX 일별 마스터 · 공시 신호(게시 시각 미측정)"


def _universe_field(
    field_id: str, expr: str, label: str, unit: str, description: str, evidence: str
) -> FieldSpec:
    return FieldSpec(
        field_id=field_id,
        source="universe",
        expr=expr,
        label=label,
        unit=unit,
        value_type=FieldValueType.COUNT,
        description=description,
        disclosure_basis=_UNIVERSE_DISCLOSURE,
        evidence=evidence,
    )


_N104_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec(
        field_id="benchmark.own_market_return",
        source="market_index",
        expr="own_market_return",
        label="자기 시장 지수 일간 수익률",
        unit="ratio",
        value_type=FieldValueType.RATIO,
        description=(
            "그날 이 종목이 속한 시장(코스피 · 코스닥) 지수의 전일 대비 수익률입니다(0.01 은 1%). "
            "지수 안에서 먼저 재므로 시장을 옮긴 날에도 끊기지 않습니다. 시장 구분이 없는 ETF, "
            "지수 값이 빠진 날과 그다음 날은 빈 값입니다."
        ),
        disclosure_basis=_INDEX_DISCLOSURE,
        evidence=(
            "equity.duckdb v_market_index(as_of).own_market_return ← index_daily.close_idx"
            "(코스피 · 코스닥)를 그 지수의 직전 행 종가로 나눈 값 − 1, 그날 universe_daily.market "
            "으로 고른다"
        ),
    ),
    *(
        FieldSpec(
            field_id=f"benchmark.{key}_close",
            source="market_index",
            expr=f"{key}_close",
            label=f"{name} 지수 종가",
            unit="pt",
            value_type=FieldValueType.PRICE,
            description=(
                f"{name} 지수 종가(포인트)입니다. 그날 모든 종목에 같은 값이 붙어 시장 국면 조건에 "
                "씁니다. 지수 값이 빠진 날은 빈 값입니다."
            ),
            disclosure_basis=_INDEX_DISCLOSURE,
            evidence=(
                f"equity.duckdb v_market_index(as_of).{key}_close ← index_daily.close_idx"
                f"(index_name='{name}')를 그날 universe_daily 행마다 붙인 값"
            ),
        )
        for key, name in (("kospi", "코스피"), ("kosdaq", "코스닥"))
    ),
    _universe_field(
        "universe.listing_age_days",
        "listing_age_days",
        "상장 경과일",
        "days",
        "상장일부터 그날까지의 달력일 수입니다. 재상장한 종목은 새 상장일부터 다시 셉니다. 상장 "
        "마스터에 상장일이 없는 종목은 원장에 처음 나온 날부터 세어 실제보다 작을 수 있습니다. 갓 "
        "상장한 종목을 거를 때 씁니다.",
        "universe_daily.listing_age_days = date − 상장일(KRX 상장 마스터)",
    ),
    _universe_field(
        "universe.is_kospi",
        "CASE market WHEN 'KOSPI' THEN 1 WHEN 'KOSDAQ' THEN 0 END",
        "코스피 소속(0/1)",
        "flag",
        "그날 코스피 소속이면 1, 코스닥이면 0 입니다. 코스닥에서 코스피로 옮긴 날의 행부터 "
        "1 이고(랙 1 이라 다음 세션부터 보입니다), 시장 구분이 없는 ETF 는 빈 값입니다.",
        "universe_daily.market = 'KOSPI' → 1, 'KOSDAQ' → 0, NULL(ETF) → NULL",
    ),
    _universe_field(
        "universe.is_admin",
        "CASE WHEN admin_state_basis IN ('measured', 'convention') "
        "THEN CAST(admin_state AS INTEGER) END",
        "관리종목(0/1)",
        "flag",
        "그날 관리종목이면 1, 아니면 0 입니다. 잰 값만 냅니다 - 코스닥은 2011-05-02 부터 소속부로, "
        "코스피는 2026-09-01 부터 종목 마스터로 잰 값이 있고 그 전 코스피는 빈 값입니다. 2026-09 "
        "전 코스닥은 투자주의환기종목도 1 입니다. ETF 는 2026-09 전에는 0 이고 그 뒤는 종목 "
        "마스터로 잰 값입니다.",
        "universe_daily.admin_state 를 admin_state_basis 가 measured(KOSDAQ 소속부 · 종목 마스터 "
        "is_admin_issue) · convention(ETF 거짓)인 행에서만 참 → 1, 거짓 → 0. "
        "derived_kospi_window · unknown 은 NULL",
    ),
    _universe_field(
        "universe.has_delist_signal",
        "CAST(signal_delist AS INTEGER)",
        "상장폐지 신호(0/1)",
        "flag",
        "그날 제목에 상장폐지가 든 공시가 접수됐으면 1, 아니면 0 입니다. 공시가 난 거래일에만 "
        "켜지는 신호이고 상태가 아닙니다. 해외 증권시장 상장폐지 결정 같은 공시도 잡습니다.",
        "universe_daily.signal_delist ← stg_disclosure.report_nm LIKE '%상장폐지%' 를 접수일 이후 "
        "첫 세션에 둔 값",
    ),
    *(
        FieldSpec(
            field_id=f"flow.{key}_net_buy",
            source="flow",
            expr=column,
            label=f"{name} 순매수(대금)",
            unit="KRW",
            value_type=FieldValueType.AMOUNT,
            description=(
                f"투자자 구분 가운데 {name}의 순매수 대금(원)입니다. "
                + (_FLOW_KIS_BLANK if kis_blank else "")
                + _BLANK_NOT_ZERO
            ),
            disclosure_basis=_FLOW_DISCLOSURE,
            evidence=(
                f"flow_daily.{column} ← 키움 ka10060"
                + (" (KIS 행은 무대응 NULL)" if kis_blank else " ∪ KIS 투자자별 매매")
                + ", 같은 셀에 둘 다 있으면 키움"
            ),
        )
        for key, column, name, kis_blank in _FLOW_DETAIL
    ),
    FieldSpec(
        field_id="event.largest_holder_max_stake",
        source="holder_annual_max",
        expr="largest_holder_max_stake_pct",
        label="최대주주 쪽 한 명 최대 지분율(최근 사업보고서, %)",
        unit="pct",
        value_type=FieldValueType.RATIO,
        description=(
            "최근 사업보고서의 최대주주 · 특수관계인 줄 가운데 가장 큰 한 명의 보통주 기말 "
            "지분율(퍼센트)입니다. 빈 값 규칙은 지분율 합과 같습니다. " + _REPORT_LATEST
        ),
        disclosure_basis=_REPORT_DISCLOSURE,
        evidence=(
            "v_holder_annual.largest_holder_max_stake_pct ← ownership_snapshot.trmend_rate_pct "
            "보통주 줄의 max, reprt_code='11011', 빈 값 사유는 stake_blank_reason"
        ),
    ),
    FieldSpec(
        field_id="event.audit_non_clean",
        source="audit_annual",
        expr="audit_non_clean",
        label="감사의견 비적정(최근 사업보고서, 0/1)",
        unit="flag",
        value_type=FieldValueType.COUNT,
        description=(
            "최근 사업보고서의 당기 감사의견이 한정 · 부적정 · 의견거절이면 1, 적정이면 0 입니다. "
            "비적정 의견 없이 분류할 수 없는 의견이 섞였거나, 그 보고서가 공개될 때까지 "
            "같은 해 보고서가 둘 보였으면 빈 값입니다. " + _REPORT_LATEST
        ),
        disclosure_basis=_REPORT_DISCLOSURE,
        evidence=(
            "v_audit_annual.audit_non_clean ← audit_opinion.adt_opinion_class 당기 줄"
            "(bsns_year_label), reprt_code='11011', 빈 값 사유는 audit_blank_reason"
        ),
    ),
    FieldSpec(
        field_id="event.disclosure_delay_days",
        source="disclosure_delay",
        expr="delay_days",
        label="정기보고서 제출 지연일(최근 원본)",
        unit="days",
        value_type=FieldValueType.COUNT,
        description=(
            "그날까지 공개된 정기보고서 원본 가운데 가장 늦게 공개된 것(같은 날 여럿이면 차이가 "
            "큰 것)의 법정 기한 대비 제출일 차이(일)입니다. 기한은 휴장일 보정이 없어, 기한이 "
            "휴장일이면 다음 거래일 제출도 양수(대부분 +1 ~ +3)로 보입니다. 음수는 기한 전 "
            "제출이고 정정 보고서는 보지 않습니다."
        ),
        disclosure_basis="DART 정기보고서 접수일(rcept_dt)",
        evidence=(
            "disclosure_version.delay_days = rcept_dt − legal_deadline(사업 90일 · 반기 / 분기 "
            "45일), NOT is_correction, 법인→티커는 corp_ticker"
        ),
    ),
    *(
        FieldSpec(
            field_id=f"consensus.forward_{metric}",
            source=f"consensus_profit_{metric}",
            expr="est_mean",
            label=f"선행 {name}(FY1 컨센서스 평균)",
            unit="억원",
            value_type=FieldValueType.AMOUNT,
            description=(
                f"가장 가까운 다음 회계연도(FY1)의 {name} 컨센서스 평균(억원)입니다. "
                "2026년 4월부터 값이 있고, 9월부터는 WISE 값으로 잇습니다. 원천이 바뀐 9월에는 "
                "값이 평소보다 크게 움직일 수 있습니다."
            ),
            disclosure_basis="WISE fetched_date(measured) / v3 collected_date(measured)",
            evidence=(
                f"equity.duckdb v_consensus_profit(as_of) ← consensus_daily(metric='{metric}') ∪ "
                f"consensus_matrix(acc_cd='{_WISE_MATRIX_ACCOUNTS[metric]}', lookback='current', "
                "fy_rank = 1), 같은 달은 먼저 알 수 있던 한 행(그 행이 빈 값이면 "
                "첫 값 있는 행도)"
            ),
        )
        for metric, name in (("op", "영업이익"), ("ni", "순이익"))
    ),
)


# 원장 계열 단위 → 필드 계약 단위. 새 단위는 자동 통과하지 않는다(모듈을 올릴 때 KeyError).
_MACRO_UNITS: dict[str | None, str] = {
    "%": "pct",
    "%p": "pct",
    "배": "배",
    "원": "KRW",
    "pt": "pt",
    "지수": "index",
    "계약": "contracts",
    "달러": "USD",
    "환율": "fx_rate",
    None: "source_unit",
}
# 나머지(지수 · 가격 · 환율 수준)는 PRICE
_MACRO_VALUE_TYPES: dict[str | None, FieldValueType] = {
    "%": FieldValueType.RATIO,
    "%p": FieldValueType.RATIO,
    "배": FieldValueType.RATIO,
    "계약": FieldValueType.COUNT,
    None: FieldValueType.AMOUNT,
}
_MACRO_REVISED = (
    "과거 값은 발표 당시 값이 아니라 나중에 고쳐진 지금 값이라, 그때는 몰랐던 숫자일 수 있습니다."
)


# 계열 하나에만 붙는 주의. 값 숫자는 적지 않는다(공개 저장소).
_MACRO_SATURDAY = (
    "2017년 무렵부터 토요일 값이 있어, 주말 뒤 보이는 값과 하루 변화는 금요일이 아니라 토요일 "
    "값 기준입니다."
)
_MACRO_NOTES: dict[str, str] = {
    "wti": "2020-04-20 값이 음수라 변화율로 쓰면 그 앞뒤가 뜻이 없습니다.",
    "usdjpy": _MACRO_SATURDAY,
    "eurusd": _MACRO_SATURDAY,
    "usdcny": _MACRO_SATURDAY,
}
_MACRO_OVERSEAS = (
    "해외 계열이라 한국과 그 나라 중 한쪽만 쉰 날 앞뒤로는 짝이 하루 어긋날 수 있습니다."
)


def _macro_group(series: MacroSeries) -> str:
    """필드 고르기 화면의 매크로 묶음 — 금리 · 환율 · 해외 지수 · 원자재 · 파생 · 물가와 경기."""
    if series.freq != "D":
        return "매크로 · 물가와 경기"
    if series.source == "krx_drv":
        return "매크로 · 파생"
    if series.unit in ("%", "%p"):
        return "매크로 · 금리"
    if series.jump == "fx":
        return "매크로 · 환율"
    if series.jump == "commodity":
        return "매크로 · 원자재"
    return "매크로 · 해외 지수"


def _macro_field(series: MacroSeries) -> FieldSpec:
    """원장 계열 선언 하나를 필드로 옮긴다. 이름 · 단위 · 랙은 생성물에서만 읽는다(N-111)."""
    if series.freq not in ("D", "M"):
        # 원천은 일별 · 월별 둘뿐이다. 분기 계열을 "월 통계"로 보이지 않게 여기서 멈춘다.
        raise ValueError(
            f"매크로 계열 {series.series_id} 의 freq={series.freq!r} 는 필드로 열 원천이 없다 "
            "(일별 D · 월별 M 만) — 원천과 묶음 라벨을 먼저 정한다"
        )
    unit_text = series.unit or "한국은행 응답 단위"
    daily = series.freq == "D"
    if daily:
        days = series.pairing_sessions
        label = series.name
        if series.pairing_is_exact:
            tail = (
                f"신호일에 보이는 값은 {days}거래일 전 시장의 값이라, 종목 수익률과 견줄 때는 "
                f"수익률을 {days}세션 물려야 같은 날끼리 짝이 됩니다."
            )
        else:
            tail = (
                f"공개를 {series.offset_days}일 늦춰 잡아 신호일에 보이는 값은 대개 {days}거래일 "
                "전 시장의 값입니다. 주말 · 휴일에 따라 거래일 수가 달라져 종목 수익률과 거래일 "
                "수로 짝을 맞출 수 없습니다."
            )
        if (first := series.first_visible()) is not None:
            published, signal = first
            tail += (
                f" {series.open_from} 값부터 엽니다(공개일 {published.isoformat()}, 첫 신호일 "
                f"{signal.isoformat()}). 그 앞은 원천이 비거나 틀려 열지 않습니다."
            )
        if series.source == "kis_ovs":
            tail += " " + _MACRO_OVERSEAS
    else:
        label = f"{series.name}(월 통계, 나중에 고쳐진 지금 값)"
        tail = _MACRO_REVISED
    return FieldSpec(
        field_id=series.field_id,
        source="macro_daily" if daily else "macro_monthly",
        expr=series.series_id,
        label=label,
        unit=_MACRO_UNITS[series.unit],
        value_type=_MACRO_VALUE_TYPES.get(series.unit, FieldValueType.PRICE),
        description=" ".join(
            part
            for part in (
                f"{series.name}({unit_text})입니다. 모든 종목에 같은 값이 붙습니다.",
                tail,
                _MACRO_NOTES.get(series.series_id, ""),
            )
            if part
        ),
        disclosure_basis=(
            f"기간 끝 + {series.offset_days}일에 공개된 한국 날짜, 그날 장에서 못 쓰면 "
            f"{series.lag_sessions}세션 더 물린다(원장 매크로 계열 공개 규칙)"
        ),
        evidence=(
            f"equity.duckdb v_macro_series(as_of).{series.series_id} ← macro_series "
            f"(source={series.source}, freq={series.freq}, rules_s28.OPEN_SERIES)"
        ),
        lag_sessions=series.lag_sessions,
        lag_basis=(
            f"available_date = 공개된 한국 날짜(기간 끝 + {series.offset_days}일, 원장 "
            f"rules_s28.OPEN_SERIES) → 그날 장에서 못 쓰는 만큼 {series.lag_sessions} 세션"
        ),
        group=_macro_group(series),
    )


FIELD_SPECS: tuple[FieldSpec, ...] = (
    # ── price_daily (FIELD_MAP §2 price.*) ──────────────────────────────────
    FieldSpec(
        field_id="price.close",
        source="price",
        expr="close",
        label="종가(원주가)",
        unit="KRW",
        value_type=FieldValueType.PRICE,
        description=(
            "KRX 종가(원주가)입니다. 분할·증자·병합을 반영하지 않아 사건일에 값이 끊기므로, "
            "수익률·모멘텀·이평·변동성은 수정주가(price.adj_close)로 잽니다. 가격 필터처럼 그날의 "
            "절대 가격이 필요할 때 씁니다."
        ),
        disclosure_basis="정규장 종가 확정 시점",
        evidence="price_daily.close ← stg_price_daily ∪ stg_etf_price_daily (EG20 원주가 불변)",
        adjusted_field_id="price.adj_close",
    ),
    # stage 가 '0' 을 NULL 로 둔 행은 그대로 NULL 이다(원칙 ④, GAP-14).
    FieldSpec(
        field_id="price.open",
        source="price",
        expr="open",
        label="시가(원주가)",
        unit="KRW",
        value_type=FieldValueType.PRICE,
        description="KRX 시가(원주가)입니다. 원천이 시가를 주지 않은 날은 0 이 아니라 빈 값입니다.",
        disclosure_basis="정규장 종가 확정 시점",
        evidence="price_daily.open ← stg_price_daily ∪ stg_etf_price_daily (원주가 무수정)",
    ),
    # 고가 · 저가는 원주가다. 분할 반영 고가 · 저가는 원장 뷰(`v_adj_close`)에 있으나, 수정
    # 종가와 같은 행을 가리는 원천이라 평가기를 원천 단위로 바꾸기 전에는 열지 않는다
    # (N-104, #349 리뷰 P3-3).
    FieldSpec(
        field_id="price.high",
        source="price",
        expr="high",
        label="고가(원주가)",
        unit="KRW",
        value_type=FieldValueType.PRICE,
        description=(
            "KRX 고가(원주가)입니다. 분할 · 병합 전후를 이어 견주면 틀리므로 하루 안의 비율"
            "(장중 변동폭 · 종가 위치)에만 쓰세요. 원천이 고가를 주지 않은 날은 빈 값입니다."
        ),
        disclosure_basis="정규장 종가 확정 시점",
        evidence="price_daily.high ← stg_price_daily ∪ stg_etf_price_daily (원주가 무수정)",
    ),
    FieldSpec(
        field_id="price.low",
        source="price",
        expr="low",
        label="저가(원주가)",
        unit="KRW",
        value_type=FieldValueType.PRICE,
        description=(
            "KRX 저가(원주가)입니다. 분할 · 병합 전후를 이어 견주면 틀리므로 하루 안의 비율"
            "(장중 변동폭 · 종가 위치)에만 쓰세요. 원천이 저가를 주지 않은 날은 빈 값입니다."
        ),
        disclosure_basis="정규장 종가 확정 시점",
        evidence="price_daily.low ← stg_price_daily ∪ stg_etf_price_daily (원주가 무수정)",
    ),
    # 분할 구간을 잇는 거래량 시계열은 원장 매크로 v_adj_volume_fwd 축이다(내부 스코프).
    FieldSpec(
        field_id="price.volume",
        source="price",
        expr="volume_shr",
        label="거래량(원거래량)",
        unit="shares",
        value_type=FieldValueType.COUNT,
        description="KRX 거래량(주)입니다. 분할·병합을 반영하지 않은 원거래량입니다.",
        disclosure_basis="정규장 종가 확정 시점",
        evidence="price_daily.volume_shr ← stage 값 무수정 (price_kind='reference' 행은 0)",
    ),
    # 우선주를 합친 법인 시총은 원장 v_firm_mktcap 이 따로 낸다.
    FieldSpec(
        field_id="price.market_cap",
        source="price",
        expr="mktcap_krw",
        label="시가총액",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description=(
            "종가 × 그날 KRX 상장주식수입니다. 종목별 값이라 같은 회사 우선주의 시가총액은 더하지 "
            "않습니다."
        ),
        disclosure_basis="정규장 종가 확정 시점 · KRX 상장주식수",
        evidence="price_daily.mktcap_krw = close × shares_out (stage MKTCAP 대조 불일치 0)",
        lag_sessions=1,
        lag_basis=_SHARES_LAG_BASIS,
    ),
    # 정본은 KRX 상장주식수(stg_listing_daily.list_shrs)다. DART 발행주식총수
    # (shares_outstanding.issued_shr)는 검산용이라 이 필드로 내지 않는다(DESIGN §4-5 6).
    FieldSpec(
        field_id="price.shares_outstanding",
        source="price",
        expr="shares_out",
        label="상장주식수",
        unit="shares",
        value_type=FieldValueType.COUNT,
        description=(
            "KRX 상장주식수(ETF 는 상장좌수)입니다. 비상장 종류주나 상장 전 신주가 빠져 DART "
            "발행주식총수와 다를 수 있습니다."
        ),
        disclosure_basis="KRX 일별 상장주식수(그날 원장)",
        evidence="price_daily.shares_out ← stg_listing_daily.list_shrs (listing 행 없으면 NULL)",
        lag_sessions=1,
        lag_basis=_SHARES_LAG_BASIS,
    ),
    FieldSpec(
        field_id="price.trading_value",
        source="price",
        expr="value_krw",
        label="거래대금",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description="KRX 거래대금(원)입니다.",
        disclosure_basis="정규장 종가 확정 시점",
        evidence="price_daily.value_krw ← stg_price_daily ∪ stg_etf_price_daily",
    ),
    # ── 카탈로그 매크로 (원장 field_scope=field_map) ─────────────────────────
    # 가림 규칙(원장이 접지 못한 적용일 = MASKED)의 정본은 원장 뷰 v_adj_close 다(#220·#298).
    # 가린 칸을 건너는 창·시점 비교가 결측이 되는 규칙은 팩터 평가기가 소유한다(#315·#337).
    FieldSpec(
        field_id="price.adj_close",
        source="adj",
        expr="adj_close",
        label="조정 종가(전방 조정)",
        unit="KRW",
        value_type=FieldValueType.PRICE,
        description=(
            "분할·무상증자·병합을 반영한 수정 종가입니다. 수익률·모멘텀·이평·변동성처럼 가격 "
            "변화를 잴 때 씁니다. 원장이 그날 사건을 반영하지 못한 날은 빈 값이고 결측 처리로도 "
            "채우지 않으며, 그날을 품는 집계와 그날을 사이에 둔 두 시점 비교도 빕니다. 유상증자 "
            "권리락처럼 조정하지 않는 사건은 가격 변화가 그대로 남습니다. 수준은 첫 관측 기준이라 "
            "종목 간 가격 비교에는 쓰지 않습니다."
        ),
        disclosure_basis=(
            "원주가 세션 확정 + 계수 available_date(min(공시 접수일, apply_date 다음 세션))"
        ),
        evidence=(
            "equity.duckdb v_adj_close(as_of) ← price_adj_daily.adj_close(S23 표 = price_daily × "
            "adj_factor × security_span) — 조정 공백 적용일 행만 adj_factor 로 가린다. "
            "카탈로그 매크로 v_adj_price_fwd 는 표와 같은 값을 내는 읽기 경로다"
        ),
    ),
    # ── fin_std (FIELD_MAP §2 financial.*) ───────────────────────────────────
    # 금융업은 표준계정 매출이 없어 원장이 대체 축(revenue_basis)을 쓴다(GAP-01). 이 필드는
    # 값만 내고 기준은 내지 않는다.
    FieldSpec(
        field_id="financial.revenue",
        source="fin",
        expr="ttm_revenue",
        label="매출액(TTM)",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description=(
            _FIN_TTM_DESCRIPTION
            + " 금융업은 표준 매출 계정이 없어 영업수익 같은 다른 기준의 값이 들어오고, 어느 "
            "기준인지는 싣지 않습니다."
        ),
        disclosure_basis=_FIN_DISCLOSURE,
        evidence=_FIN_EVIDENCE,
        available_expr=_TTM_INCOME_AVAILABLE,
    ),
    FieldSpec(
        field_id="financial.gross_profit",
        source="fin",
        expr="ttm_gross_profit",
        label="매출총이익(TTM)",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description=_FIN_TTM_DESCRIPTION,
        disclosure_basis=_FIN_DISCLOSURE,
        evidence=_FIN_EVIDENCE,
        available_expr=_TTM_INCOME_AVAILABLE,
    ),
    FieldSpec(
        field_id="financial.operating_income",
        source="fin",
        expr="ttm_op_profit",
        label="영업이익(TTM)",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description=_FIN_TTM_DESCRIPTION,
        disclosure_basis=_FIN_DISCLOSURE,
        evidence=_FIN_EVIDENCE,
        available_expr=_TTM_INCOME_AVAILABLE,
    ),
    FieldSpec(
        field_id="financial.net_income",
        source="fin",
        expr="ttm_net_income",
        label="당기순이익(TTM)",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description=_FIN_TTM_DESCRIPTION,
        disclosure_basis=_FIN_DISCLOSURE,
        evidence=_FIN_EVIDENCE,
        available_expr=_TTM_INCOME_AVAILABLE,
    ),
    # 원장 현금흐름은 보고서 종류와 무관하게 연초누계라(DEFECT-C02) 뷰가 누계 차로 분기값을
    # 만든다. 연초누계 원값은 이 필드로 내지 않는다.
    FieldSpec(
        field_id="financial.operating_cash_flow",
        source="fin",
        expr="ttm_cf_operating",
        label="영업활동현금흐름(TTM)",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description=(
            _FIN_TTM_DESCRIPTION
            + " 분기값을 누계 차로 만들어 직전 분기 보고서가 없으면 비므로, 손익 항목보다 빈 값이 "
            "많을 수 있습니다."
        ),
        disclosure_basis=_FIN_DISCLOSURE,
        evidence=_FIN_EVIDENCE,
        available_expr=_TTM_CF_AVAILABLE,
    ),
    FieldSpec(
        field_id="financial.total_assets",
        source="fin",
        expr="total_asset",
        label="자산총계",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description="재무상태표의 자산총계(보고 기간 말 잔액)입니다.",
        disclosure_basis=_FIN_DISCLOSURE,
        evidence=_FIN_EVIDENCE,
    ),
    FieldSpec(
        field_id="financial.total_liabilities",
        source="fin",
        expr="total_liab",
        label="부채총계",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description="재무상태표의 부채총계(보고 기간 말 잔액)입니다.",
        disclosure_basis=_FIN_DISCLOSURE,
        evidence=_FIN_EVIDENCE,
    ),
    # 지배주주분(equity_owners)은 내부 스코프다.
    FieldSpec(
        field_id="financial.book_equity",
        source="fin",
        expr="total_equity",
        label="자본총계",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description="재무상태표의 자본총계(보고 기간 말 잔액, 지배·비지배 합계)입니다.",
        disclosure_basis=_FIN_DISCLOSURE,
        evidence=_FIN_EVIDENCE,
    ),
    # ── consensus_daily · opinion_daily (FIELD_MAP §2 consensus.*) ───────────
    # 12M 선행 합성은 팩터층 몫이다(FIELD_MAP §2). v_consensus 가 관측 달 이후로 끝나는
    # 회계기간 중 가장 가까운 것(FY1)을 고르고, 단위의 정본은 행의 unit 열이다.
    FieldSpec(
        field_id="consensus.forward_eps",
        source="consensus_eps",
        expr="est_mean",
        label="선행 EPS(FY1 컨센서스 평균)",
        unit="KRW",
        # 주당 금액이다. 원장 dataset_profile 의 value_type='amount' 와 같다(#230).
        value_type=FieldValueType.AMOUNT,
        description=(
            "가장 가까운 다음 회계연도(FY1)의 EPS 컨센서스 평균(원)입니다. 12개월 선행 값이 "
            "아닙니다. 결산월이 지나면 다음 해 추정치로 넘어가므로(12월 결산 회사는 1월) 시점 "
            "간 변화를 잴 때는 consensus.forward_eps_period 가 같은지 함께 보세요."
        ),
        disclosure_basis="WISE fetched_date(measured) / v3 collected_date(measured)",
        evidence=(
            "equity.duckdb v_consensus(as_of) ← consensus_daily(metric='eps'), 겹치는 달은 먼저 "
            "알 수 있던 한 행으로 접힌다"
        ),
    ),
    # 대상 결산기(N-119)는 같은 결산기의 추정치끼리 견주는 비교용이다. 화면에서 숨기는 길이 없어
    # 목록에 보이고, 연월 숫자(202612)라 값 자체를 팩터로 쓰면 뜻이 없다는 것을 설명에 적는다.
    FieldSpec(
        field_id="consensus.forward_eps_period",
        source="consensus_eps",
        expr="CAST(target_period AS DOUBLE)",
        label="선행 EPS 대상 결산기(FY1, 연월)",
        unit="yyyymm",
        value_type=FieldValueType.COUNT,
        description=(
            "선행 EPS(FY1)가 가리키는 결산기를 연월 숫자(예: 202612)로 냅니다. 두 시점의 선행 "
            "EPS 가 같은 결산기인지 견주는 데 쓰고, 값 자체를 순위나 점수로 쓰면 뜻이 없습니다."
        ),
        disclosure_basis="WISE fetched_date(measured) / v3 collected_date(measured)",
        evidence="equity.duckdb v_consensus(as_of).target_period (metric='eps', FY1 행)",
    ),
    FieldSpec(
        field_id="consensus.forward_eps_fy2",
        source="consensus_eps_fy2",
        expr="est_mean",
        label="선행 EPS(FY2 컨센서스 평균)",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description=(
            "관측 달에서 12개월 뒤 이후로 끝나는 가장 가까운 회계연도(FY2)의 EPS 컨센서스 "
            "평균(원)입니다. 12월 결산 회사는 FY1 다음 해 추정치이고, 1월에 FY1 이 넘어가면 "
            "그 전 FY2 와 같은 결산기입니다. 새 관측 달에 FY2 추정치가 없으면 마지막 FY2 값을 "
            "이어 쓰니, 결산기가 FY1 과 같거나 묵은 값일 수 있습니다."
        ),
        disclosure_basis="WISE fetched_date(measured) / v3 collected_date(measured)",
        evidence="equity.duckdb v_consensus(as_of).est_mean (metric='eps', FY2 행)",
    ),
    FieldSpec(
        field_id="consensus.forward_eps_fy2_period",
        source="consensus_eps_fy2",
        expr="CAST(target_period AS DOUBLE)",
        label="선행 EPS 대상 결산기(FY2, 연월)",
        unit="yyyymm",
        value_type=FieldValueType.COUNT,
        description=(
            "FY2 선행 EPS 가 가리키는 결산기를 연월 숫자(예: 202712)로 냅니다. 견주는 데만 "
            "쓰고, 값 자체를 순위나 점수로 쓰면 뜻이 없습니다."
        ),
        disclosure_basis="WISE fetched_date(measured) / v3 collected_date(measured)",
        evidence="equity.duckdb v_consensus(as_of).target_period (metric='eps', FY2 행)",
    ),
    # 스케일 변환은 소비자 몫이다(FIELD_MAP §2 S17 표). FY1 선택은 forward_eps 와 같다.
    FieldSpec(
        field_id="consensus.forward_sales",
        source="consensus_revenue",
        expr="est_mean",
        label="선행 매출액(FY1 컨센서스 평균)",
        unit="억원",
        value_type=FieldValueType.AMOUNT,
        description=(
            "가장 가까운 다음 회계연도(FY1)의 매출액 컨센서스 평균입니다. 단위가 원이 아니라 "
            "억원입니다."
        ),
        disclosure_basis="WISE fetched_date(measured) / v3 collected_date(measured)",
        evidence="equity.duckdb v_consensus(as_of) ← consensus_daily(metric='revenue')",
    ),
    # 원장이 min·max 만 준다. wise 구간에만 있고 겹치는 달에 v_consensus 가 v3 를 고르면
    # 결측이다.
    FieldSpec(
        field_id="consensus.eps_dispersion",
        source="consensus_eps",
        expr="est_max - est_min",
        label="EPS 추정치 범위(max − min)",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description=(
            "FY1 EPS 추정치의 범위(최댓값 − 최솟값, 원)입니다. 표준편차가 아니고, 한 원천 "
            "구간에는 값이 없어 빌 수 있습니다."
        ),
        disclosure_basis="WISE fetched_date(measured)",
        evidence="equity.duckdb v_consensus(as_of).est_max − .est_min (metric='eps')",
    ),
    # 같은 (ticker, obs_date) 의 두 원천 중 잰 판본(wise)을 먼저 고르고, 없는 날은 v3
    # (coverage_degraded — 수집 시각을 원장이 주지 않는다)를 쓴다.
    FieldSpec(
        field_id="consensus.target_price",
        source="opinion",
        expr="target_price_krw",
        label="목표주가(컨센서스)",
        unit="KRW",
        value_type=FieldValueType.PRICE,
        description=(
            "애널리스트 목표주가 컨센서스(원)입니다. 보통주에만 있고 우선주·ETF 에는 없습니다."
        ),
        disclosure_basis="WISE 화면 수집일(measured) / v3 관측일(default, degraded)",
        evidence="opinion_daily.target_price_krw ← stg_analyst_summary ∪ stg_v3_analyst_opinions",
    ),
    # WISE 가 이미 접은 점수다 — 원장은 임계로 등급을 굽지 않는다(원칙 ①).
    FieldSpec(
        field_id="consensus.recommendation",
        source="opinion",
        expr="opinion_score",
        label="투자의견 점수(컨센서스)",
        unit="score",
        value_type=FieldValueType.RATIO,
        description=(
            "애널리스트 투자의견 컨센서스 점수입니다. 원천이 매긴 점수 그대로이고 보통주에만 "
            "있습니다."
        ),
        disclosure_basis="WISE 화면 수집일(measured) / v3 관측일(default, degraded)",
        evidence="opinion_daily.opinion_score ← stg_analyst_summary ∪ stg_v3_analyst_opinions",
    ),
    # consensus_daily 에는 n_analyst 가 없어 애널리스트 수 축은 opinion_daily 뿐이다(DESIGN §4-6).
    FieldSpec(
        field_id="consensus.analyst_count",
        source="opinion",
        expr="analyst_count",
        label="추정기관 수",
        unit="count",
        value_type=FieldValueType.COUNT,
        description="컨센서스에 참여한 추정기관 수입니다. 보통주에만 있습니다.",
        disclosure_basis="WISE 화면 수집일(measured) / v3 관측일(default, degraded)",
        evidence="opinion_daily.analyst_count ← stg_analyst_summary ∪ stg_v3_analyst_opinions",
    ),
    # ── flow_daily (FIELD_MAP §2 flow.*) ─────────────────────────────────────
    FieldSpec(
        field_id="flow.foreign_net_buy",
        source="flow",
        expr="frgnr_invsr_krw",
        label="외국인 순매수(대금)",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description=("외국인 순매수 대금(원)입니다. " + _BLANK_NOT_ZERO),
        disclosure_basis="원장 날짜(공표 시각 미제공, basis default)",
        evidence=(
            "flow_daily.frgnr_invsr_krw ← stg_flow_daily_kiwoom(ka10060) ∪ "
            "stg_flow_split_daily(KIS frgn_ntby_tr_pbmn_krw), 같은 셀에 둘 다 있으면 키움"
        ),
    ),
    # GAP-03 — `orgn` 은 원장의 합계 컬럼이라 기관 7주체 합과 다르고 12주체 항등식
    # (EG3-P06)에서도 빠진다.
    FieldSpec(
        field_id="flow.institution_net_buy",
        source="flow",
        expr="orgn_krw",
        label="기관 순매수(대금)",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description=(
            "기관 순매수 대금(원)입니다. 원장의 기관 합계 값이라 기관 세부 주체를 더한 값과 다를 "
            "수 있습니다. " + _BLANK_NOT_ZERO
        ),
        disclosure_basis="원장 날짜(공표 시각 미제공, basis default)",
        evidence="flow_daily.orgn_krw ← 키움 orgn_krw ∪ KIS orgn_ntby_tr_pbmn_krw",
    ),
    FieldSpec(
        field_id="flow.retail_net_buy",
        source="flow",
        expr="ind_invsr_krw",
        label="개인 순매수(대금)",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description=("개인 순매수 대금(원)입니다. " + _BLANK_NOT_ZERO),
        disclosure_basis="원장 날짜(공표 시각 미제공, basis default)",
        evidence="flow_daily.ind_invsr_krw ← 키움 ind_invsr_krw ∪ KIS prsn_ntby_tr_pbmn_krw",
    ),
    FieldSpec(
        field_id="flow.foreign_ownership",
        source="flow",
        expr="foreign_wght_pct",
        label="외국인 보유비중",
        unit="pct",
        value_type=FieldValueType.RATIO,
        description=(
            "외국인 보유비중(퍼센트)입니다. 52.79는 52.79%이며 비율로 쓰려면 100으로 나눕니다."
        ),
        disclosure_basis="원장 날짜(공표 시각 미제공, basis default)",
        evidence="키움 ka10008, 원장 퍼센트 척도 유지",
    ),
    FieldSpec(
        field_id="flow.foreign_limit_exhaustion",
        source="flow",
        expr="foreign_limit_exh_pct",
        label="외국인 한도소진율",
        unit="pct",
        value_type=FieldValueType.RATIO,
        description=(
            "외국인 취득 한도 소진율(퍼센트)입니다. 52.79는 52.79%입니다. 한도가 있는 업종"
            "에서는 보유비중과 다를 수 있습니다."
        ),
        disclosure_basis="원장 날짜(공표 시각 미제공, basis default)",
        evidence="키움 ka10008, 원장 퍼센트 척도 유지",
    ),
    FieldSpec(
        field_id="flow.pension_net_buy",
        source="flow",
        expr="pension_net_buy_kiwoom_krw",
        label="연기금등 순매수(대금, 키움)",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description=(
            "연기금등 순매수 대금(원)입니다. 키움 원천만 사용하며 "
            "다른 원천만 있는 날은 빈 값입니다."
        ),
        disclosure_basis="원장 날짜(공표 시각 미제공, basis default)",
        evidence="키움 ka10060 penfnd_etc_krw만 선택한 원장 열; KIS 폴백·재환산 금지",
    ),
    FieldSpec(
        field_id="flow.private_fund_net_buy",
        source="flow",
        expr="samo_fund_krw",
        label="사모펀드 순매수(대금)",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description=(
            "사모펀드 순매수 대금(원)입니다. 기관 합계를 이루는 세부 주체 가운데 하나입니다. "
            + _BLANK_NOT_ZERO
        ),
        disclosure_basis="원장 날짜(공표 시각 미제공, basis default)",
        evidence="flow_daily.samo_fund_krw ← 키움 samo_fund_krw ∪ KIS pe_fund_ntby_tr_pbmn_krw",
    ),
    # ── short_daily (FIELD_MAP §2 short.*) ───────────────────────────────────
    # 표는 키움 · KIS 를 나란히 두고, 뷰가 키움을 먼저 쓰되 키움이 주지 않는 폐지 종목만 KIS 로
    # 채운다(N-105, DESIGN §4-3). 두 원천이 함께 값을 가진 칸은 없다.
    FieldSpec(
        field_id="short.short_sale_volume",
        source="short",
        expr="short_volume_shr",
        label="공매도 거래량",
        unit="shares",
        value_type=FieldValueType.COUNT,
        description=(
            "공매도 거래량(주)입니다. 키움 값을 쓰고, 키움이 주지 않는 상장폐지 종목은 "
            "한국투자증권 값을 씁니다. 공매도가 없던 날은 0이고, 수집하지 못한 날은 빈 값입니다."
        ),
        disclosure_basis="원장 날짜(공표 시각 미제공, basis default)",
        evidence="v_short_merged.short_volume_shr ← 키움 ka10014, 폐지 종목은 KIS(N-105)",
    ),
    FieldSpec(
        field_id="short.short_sale_value",
        source="short",
        expr="short_value_krw",
        label="공매도 거래대금",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description=(
            "공매도 거래대금(원)입니다. 키움 값을 쓰고, 키움이 주지 않는 상장폐지 종목은 "
            "한국투자증권 값을 씁니다. 공매도가 없던 날은 0이고, 수집하지 못한 날은 빈 값입니다."
        ),
        disclosure_basis="원장 날짜(공표 시각 미제공, basis default)",
        evidence=(
            "v_short_merged.short_value_krw ← stg_short_daily_kiwoom.shrts_trde_prica_krw"
            "(unit_scale=1e3), 폐지 종목은 stg_short_daily_kis.ssts_tr_pbmn_krw(N-105)"
        ),
    ),
    # GAP-04 종결(S09-2)로 원천이 키움(ka20068)이다. 단위는 원장 항등식으로 주 단위를
    # 확정했고(금액축 ÷ 잔고 = 종가), 폐지 종목은 뷰가 KIS 로 채운다(N-105).
    FieldSpec(
        field_id="short.borrowed_quantity",
        source="lending",
        expr="lending_balance_shr",
        label="대차잔고(주식수)",
        unit="shares",
        value_type=FieldValueType.COUNT,
        description=(
            "대차잔고(주)입니다. 키움 값을 쓰고, 키움이 주지 않는 상장폐지 종목은 한국투자증권 "
            "값을 씁니다. 원천이 준 음수 잔고도 그대로 둡니다. "
            + _BLANK_NOT_ZERO
        ),
        disclosure_basis="원장 날짜(공표 시각 미제공, basis default)",
        evidence=(
            "v_short_merged.lending_balance_shr ← stg_lending_daily.rmnd, 폐지 종목은 "
            "stg_loan_daily_kis.rmnd_stcn_shr(N-105)"
        ),
    ),
    # ── credit_daily (FIELD_MAP §2 credit.*) ─────────────────────────────────
    # 주식수 축만 낸다 — 금액축은 단위 미상이다(amt_basis='unknown'). 척도 창 가림은 원장 뷰
    # v_credit_balance(#249), 상장주식수를 넘는 행은 S10 이 격리해 MISSING 이다(DESIGN §9 결정 9).
    FieldSpec(
        field_id="credit.margin_balance",
        source="credit",
        expr="whol_loan_rmnd_stcn_shr",
        label="신용융자 잔고(주식수)",
        unit="shares",
        value_type=FieldValueType.COUNT,
        description=(
            "신용융자 잔고(주)입니다. 무상증자 권리락 뒤 한동안은 잔고 단위가 섞여 빈 값이고 결측 "
            "처리로도 채우지 않습니다(공시가 늦은 일부 사건은 가리지 못합니다). 잔고가 "
            "상장주식수를 넘는 이상 행도 빈 값입니다. " + _BLANK_NOT_ZERO
        ),
        disclosure_basis=(
            "원장 날짜(basis default) — 신용잔고는 T+2 공표이고 우리 체인은 T+3 아침에 받는다. "
            "그래서 dataset_profile(S19)이 3 세션 뒤부터 쓰게 정한다"
            "(EQUITY_FIELD_MAP DEFECT-E01 정정)"
        ),
        evidence=(
            "equity.duckdb v_credit_balance(as_of) ← credit_daily.whol_loan_rmnd_stcn_shr ← "
            "stg_credit_daily(KIS 신용잔고) 무수정, 무상증자 척도 창만 corp_event(bonus)로 가린다"
        ),
    ),
    # ── 사건 (FIELD_MAP §2 event.*) ──────────────────────────────────────────
    # 연 1회(reprt_code='11011') 값이고 줄 고르기는 원장 뷰 `v_dividend_annual` 이 한다(N-97).
    # 락일이 없어 TR·배당 재투자 팩터의 재료가 아니다(DESIGN §4-5 5·§11).
    FieldSpec(
        field_id="event.dividend_per_share",
        source="dividend_dps",
        expr="dps_krw",
        label="주당 현금배당금(최근 사업보고서)",
        unit="KRW",
        # 주당 금액이다. 원장 dataset_profile 의 value_type='amount' 와 같다(#230).
        value_type=FieldValueType.AMOUNT,
        description=(
            "그날 주식 수로 맞춘 보통주 주당 현금배당금입니다(분할 날 포함). 무배당 · 우선주만 "
            "배당한 해는 0, 총액 · 성향 · 수익률만 있거나 음수 · 종가 초과면 빈 값입니다. "
            "재투자엔 못 쓰고 우선주도 같습니다. " + _REPORT_LATEST
        ),
        disclosure_basis="DART 사업보고서 접수일(결산일 + 3~8개월)",
        evidence=(
            "v_dividend_dps.dps_krw ← v_dividend_annual.dps_krw(dividend_event.dps_krw 보통주 줄 → "
            "법인 줄 '-' → 못 읽는 이름 줄 → 총액 ÷ 보통주 유통주식수와 맞는 우선주 줄, "
            "reprt_code='11011') ÷ 결산일 뒤 adj_factor 보통주 share_factor(factor_ok) 누적, "
            "빈 값 사유는 dps_blank_reason"
        ),
    ),
    # 사업보고서 확정치(treasury_stock)와는 축도 시점도 다르다. 창·감쇠는 팩터층 몫이다.
    FieldSpec(
        field_id="event.buyback_amount",
        source="buyback",
        expr="sum(amount_krw)",
        label="자기주식 취득 결정 금액(최근 공시)",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description=(
            "최근 자기주식 취득 결정 공시에서 이 종목의 주식 종류에 해당하는 취득예정금액(원)"
            "입니다. 보통주는 보통주식분, 우선주는 기타주식분만 받습니다. 결정일에 상장된 우선주가 "
            "둘 이상인 회사는 기타주식분이 어느 우선주 것인지 공시에 없어 우선주에 값이 없습니다. "
            "같은 날 "
            "공시는 합하고, 다음 공시 전까지 같은 값이 이어집니다."
        ),
        disclosure_basis="DART 주요사항보고 접수일(announce_date)",
        # 원장이 주식 종류별 class-row 로 싣는다(e1.31.0 — main e1.20.0, #589) — 어댑터는 티커 축
        # 그대로 옮긴다.
        evidence=(
            "corp_event.amount_krw (event_type='treasury_buy' ← stg_event_tsstk_aq, e1.9.0; "
            "보통주 aqpln_prc_ostk · 우선주 aqpln_prc_estk, e1.31.0 — main e1.20.0)"
        ),
    ),
    # DART 소유보고 API 가 롤링 2년 창만 주고 재수집이 불가능하다(DART_DESIGN P3e).
    FieldSpec(
        field_id="event.insider_net_buy",
        source="insider",
        # 한 보고서(rcept_no)에 보고자 여럿이 함께 실리면 DART 는 보고자마다 같은 변동을 준다 - 같은
        # 주식이라 (보고서, 변동)을 한 번만 센다. 다른 보고서의 같은 수(임원 각자 받은 자사주 상여
        # 등)는 저마다의 주식이라 더한다(N-115).
        expr=(
            "list_sum(list_transform(list_distinct(list({'r': rcept_no, 'c': qty_change_shr})), "
            "lambda x: x.c))"
        ),
        label="임원·주요주주 지분 증감(최근 보고, 주식수)",
        unit="shares",
        value_type=FieldValueType.COUNT,
        description=(
            "임원·주요주주 지분 증감(주, 최근 보고)입니다. 원천이 최근 2년치만 줘서 그 전 기간은 "
            "비어 있습니다. 같은 날 여러 보고는 합하고 다음 보고 전까지 값이 이어집니다. "
            "한 보고서에 보고자 여럿이 함께 실린 같은 주식은 한 번만 셉니다."
        ),
        disclosure_basis="DART 소유보고 접수일(rcept_dt)",
        evidence="holder_daily.qty_change_shr (src='elestock'), 법인→티커는 corp_ticker",
    ),
    # ── 정기보고서 표(원장 S15 · S16) — 최근 사업보고서, 법인 값이 종류주 티커에도 간다 ──────
    FieldSpec(
        field_id="event.largest_holder_stake",
        source="holder_annual",
        expr="largest_holder_stake_pct",
        label="최대주주·특수관계인 지분율 합(최근 사업보고서, %)",
        unit="pct",
        value_type=FieldValueType.RATIO,
        description=(
            "최근 사업보고서의 최대주주와 특수관계인 기말 지분율 합(퍼센트, 보통주 줄)입니다. "
            "종류를 읽을 수 없는 줄에 지분이 남았거나 같은 해 보고서를 두 번 낸 해는 빈 값입니다. "
            + _REPORT_LATEST
        ),
        disclosure_basis=_REPORT_DISCLOSURE,
        evidence=(
            "v_holder_annual.largest_holder_stake_pct ← ownership_snapshot.trmend_rate_pct 보통주 "
            "줄 합(주주마다 한 줄, 합계 줄 없음), reprt_code='11011', 빈 값 사유는 "
            "stake_blank_reason"
        ),
    ),
    FieldSpec(
        field_id="event.dividend_payout",
        source="dividend_annual",
        expr="payout_pct",
        label="현금배당성향(최근 사업보고서, %)",
        unit="pct",
        value_type=FieldValueType.RATIO,
        description=(
            "최근 사업보고서의 현금배당성향(퍼센트)입니다. 회사가 적은 값 그대로이고 "
            "연결 · 별도 중 어느 이익 기준인지는 회사마다 다를 수 있습니다. 적자인 해에 배당하면 "
            "음수라, 상한으로만 거르면 적자 회사가 들어옵니다. " + _REPORT_LATEST
        ),
        disclosure_basis=_REPORT_DISCLOSURE,
        evidence=(
            "v_dividend_annual.payout_pct ← dividend_event.payout_pct (stock_knd='-' 법인 줄, "
            "기준은 payout_basis), reprt_code='11011'"
        ),
    ),
    FieldSpec(
        field_id="event.dividend_total",
        source="dividend_annual",
        expr="cash_total_krw",
        label="현금배당금 총액(최근 사업보고서)",
        unit="KRW",
        value_type=FieldValueType.AMOUNT,
        description=(
            "최근 사업보고서의 현금배당금 총액(원)입니다. 배당이 없던 해와 배당 표를 비운 해는 "
            "0 이고, 주당 배당 · 성향만 적고 총액을 비운 보고서, 음수 총액, 시가총액보다 큰 총액은 "
            "빈 값입니다. "
            + _REPORT_LATEST
        ),
        disclosure_basis=_REPORT_DISCLOSURE,
        evidence=(
            "v_dividend_annual.cash_total_krw ← dividend_event.cash_total_krw (stock_knd='-' 법인 "
            "줄), reprt_code='11011', 빈 값 사유는 total_blank_reason"
        ),
    ),
    FieldSpec(
        field_id="event.treasury_acquired",
        source="treasury_annual",
        expr="acquired_shr",
        label="자기주식 취득 수량(최근 사업보고서, 주)",
        unit="shares",
        value_type=FieldValueType.COUNT,
        description=(
            "사업연도 동안 취득한 자기주식(보통주, 주)입니다. 신탁이 회사로 옮긴 "
            "주식은 뺍니다. " + _TREASURY_BLANK + _TREASURY_RATIO + _REPORT_LATEST
        ),
        disclosure_basis=_REPORT_DISCLOSURE,
        evidence=(
            "v_treasury_annual.acquired_shr ← treasury_stock.acquired_shr 보통주 잎 행 합 − "
            "min(현물보유량 취득, 신탁에서 나간 수량), reprt_code='11011'"
        ),
    ),
    FieldSpec(
        field_id="event.treasury_disposed",
        source="treasury_annual",
        expr="disposed_shr",
        label="자기주식 처분 수량(최근 사업보고서, 주)",
        unit="shares",
        value_type=FieldValueType.COUNT,
        description=(
            "사업연도 동안 처분한 자기주식(보통주, 주)입니다. 신탁이 회사로 옮긴 몫은 "
            "뺍니다. " + _TREASURY_BLANK + _TREASURY_RATIO + _REPORT_LATEST
        ),
        disclosure_basis=_REPORT_DISCLOSURE,
        evidence=(
            "v_treasury_annual.disposed_shr ← |treasury_stock.disposed_shr| 보통주 잎 행 합(같은 "
            "크기의 음수 · 양수 처분 짝은 뺌) − 적힌 신탁 처분에 한해 옮긴 수량, reprt_code='11011'"
        ),
    ),
    FieldSpec(
        field_id="event.treasury_retired",
        source="treasury_annual",
        expr="retired_shr",
        label="자기주식 소각 수량(최근 사업보고서, 주)",
        unit="shares",
        value_type=FieldValueType.COUNT,
        description=(
            "사업연도 동안 소각한 자기주식(보통주, 주)입니다. "
            + _TREASURY_BLANK
            + _TREASURY_RATIO
            + _REPORT_LATEST
        ),
        disclosure_basis=_REPORT_DISCLOSURE,
        evidence=(
            "v_treasury_annual.retired_shr ← |treasury_stock.retired_shr| 보통주 잎 행 합, "
            "reprt_code='11011'"
        ),
    ),
    *(
        FieldSpec(
            field_id=f"financial.shares_{kind}",
            source="shares_annual",
            expr=f"{kind}_shr",
            label=f"{name}(보통주, 최근 사업보고서, 주)",
            unit="shares",
            value_type=FieldValueType.COUNT,
            description=(
                f"최근 사업보고서 주식 총수 표의 보통주 {name}(주)입니다. 거래소 상장주식수와 뜻이 "
                "달라 신주 상장 전에는 값이 갈리고, 상장주식수의 500배 이상으로 적은 보고서는 빈 "
                "값입니다. " + _REPORT_LATEST
            ),
            disclosure_basis=_REPORT_DISCLOSURE,
            evidence=(
                f"v_shares_annual.{kind}_shr ← shares_outstanding.{kind}_shr 보통주 줄 하나, "
                "reprt_code='11011' — price.shares_outstanding(KRX 상장주식수)의 대체가 아니다"
            ),
        )
        for kind, name in (
            ("issued", "발행주식수"),
            ("treasury", "자기주식수"),
            ("distributed", "유통주식수"),
        )
    ),
    # ── WISE 3표(원장 S26, #608) ──────────────────────────────────────────────
    *(
        _wise_matrix_field(metric, lookback)
        for metric in _WISE_MATRIX_ACCOUNTS
        for lookback in _WISE_MATRIX_LOOKBACKS
    ),
    *(
        FieldSpec(
            field_id=f"wise.fy0_{metric}_estimate",
            source="wise_annual_fy0",
            expr=metric,
            label=f"WISE 올해 12월 결산 {_WISE_METRIC_NAMES[metric]} 추정(그날 수집분, 억원)",
            unit="억원",
            value_type=FieldValueType.AMOUNT,
            description=(
                f"그날 WISE 수집분에 실린 올해 12월 결산 {_WISE_METRIC_NAMES[metric]} 추정"
                "(억원)입니다. 그날 추정이 없으면 빈 값이라 추정치를 지금 갖고 있는지 가를 때 "
                "씁니다. " + _WISE_SINCE
            ),
            disclosure_basis=_WISE_DISCLOSURE,
            evidence=(
                f"consensus_annual.{metric} (period_kind='E', period = 수집 연도 12월, c1050001)"
            ),
        )
        for metric in _WISE_MATRIX_ACCOUNTS
    ),
    _wise_ratio_field("per", "WISE PER(최근 12월 결산 실적, 배)", "배", "PER(배)"),
    _wise_ratio_field("pbr", "WISE PBR(최근 12월 결산 실적, 배)", "배", "PBR(배)"),
    _wise_ratio_field(
        "dividend_yield",
        "WISE 현금배당수익률(최근 12월 결산 실적, %)",
        "pct",
        "현금배당수익률(퍼센트)",
    ),
    *(_wise_matrix_field(metric, lookback)
      for metric in _WISE_MATRIX_MORE
      for lookback in _WISE_MATRIX_LOOKBACKS),
    *_N104_FIELDS,
    # ── 매크로 계열 60 (원장 rules_s28.OPEN_SERIES 의 생성물, N-111) ───────────
    *(_macro_field(series) for series in OPEN_MACRO_SERIES),
)

# 아래 필드의 사용자 대면 사유 문장 — compile 진단과 질의 거절이 싣는다(#316). 원장
# `dataset_profile` 에 그 field_id 가 있는지로 둘을 가른다(#373): 원장에 있는데 이 어댑터가 내주지
# 않는 필드도 있다.
FIELD_NOT_IN_LEDGER = "원장이 이 필드를 싣지 않는다"
FIELD_NOT_PROVIDED = "원장에는 있지만 이 연결은 이 필드를 내주지 않는다"

# 어댑터가 내지 않는 FIELD_MAP §2 필드 — field_id → 사유 메모. `list_fields()` 밖이고(mock 폴백
# 금지, DESIGN §7) 메모는 원장 작업 기록이라 사용자에게 싣지 않는다.
UNSUPPORTED_FIELDS: dict[str, str] = {
    "benchmark.close": (
        "미지원(현 설계) — index_daily 는 security 축이 아니다. 벤치마크는 예약 접두 `idx:` 로 "
        "받되 S21 은 내지 않는다(GAP-09, FIELD_MAP §2)"
    ),
    "flow.block_buy": "미지원 — 대량매매 미수집(FACTORS.md §9)",
    "flow.block_sell": "미지원 — 대량매매 미수집(FACTORS.md §9)",
    "short.short_balance_ratio": (
        "미지원 — 분모가 다른 테이블(price_daily.shares_out)이라 셀 하나로 굽지 않는다. "
        "게다가 short_daily 가 주는 것은 잔고가 아니라 거래량이다(F45 취득 불가, 라벨 정정 필요)"
    ),
    "credit.net_buy": (
        "미지원(S10 판정 09-06) — stg_credit_daily 39컬럼에 순매수 축이 없다. 유일한 후보 "
        "`신규 − 상환` 은 순매수가 아니라 잔고 증감의 구성요소인데 실제 증감과도 맞지 않는다"
        "(절단본 융자 17,364/24,711 · 대주 24,672/24,711, 신규·상환 음수 6행)"
    ),
    "credit.collateral_value": "미지원 — 원천 없음",
    "credit.loan_value": "미지원 — 원천 없음",
    "credit.forced_liquidation": "미지원 — 원천 없음",
    "event.earnings_surprise": "미지원 — 잠정실적 공시일 원천이 없다(FACTORS.md §9)",
    "event.index_membership_change": "미지원 — 지수 구성종목 PIT 없음(WORKFLOW §6)",
    "event.disclosure_sentiment": "미지원 — 텍스트층(문서층 P4)",
    "classification.sector": (
        "미지원 — corp.induty_code 는 시점축 없는 **현재값 라벨**이라 과거 세션에 붙이면 "
        "look-ahead 다. DESIGN §7 이 sector_id=None 을 규약으로 못박았다(GAP-07)"
    ),
}

SOURCE_BY_NAME: dict[str, SourceSpec] = {spec.name: spec for spec in SOURCE_SPECS}
FIELD_BY_ID: dict[str, FieldSpec] = {spec.field_id: spec for spec in FIELD_SPECS}


def _reject_unread_declarations(
    source_specs: tuple[SourceSpec, ...], field_specs: tuple[FieldSpec, ...]
) -> None:
    """선언한 식을 그 원천의 질의가 읽지 않으면 모듈을 올릴 때 막는다.

    선언의 모양 규칙은 여기 한 곳에 둔다. 읽히지 않는 선언은 조용히 무시되고, 계약 테스트는
    선언만 본다.
    - 필드 공개일 열(`FieldSpec.available_expr`)은 LATEST 원천의 PICK 질의(`_latest`)만 읽는다.
      GRID 는 조용히 행 공개일로 보이고(look-ahead) SUM 은 집계 질의가 깨진다(#300 리뷰 P3-3·r2
      P3-1).
    - 가림 표시(`SourceSpec.masked_expr`)는 격자 질의(`_grid`)만 읽는다. LATEST 원천에 두면 셀이
      MASKED 가 되지 않아 결측 정책이 가린 셀을 다시 채운다(#311 리뷰 P3-3).
    - 원천 생략 0(`SourceSpec.omitted_is_zero`)은 결측 사유 축(`kind_expr`)이 있어야 읽힌다. 없으면
      계약 테스트는 mock 과 선언이 같다고 보는데 어댑터는 그 칸을 MISSING 으로 낸다(#371).
    - 날짜 식(`SourceSpec.date_expr`)은 비매크로 격자 원천의 관계식만 감싸고, 판 잇기
      (`SourceSpec.carry_sessions`)는 날짜 식이 있는 원천에만 양수로 둔다(#608).
    """
    by_name = {spec.name: spec for spec in source_specs}
    misplaced = [
        spec.field_id
        for spec in field_specs
        if spec.available_expr is not None
        and (by_name[spec.source].mode, by_name[spec.source].reduce)
        != (SourceMode.LATEST, Reduce.PICK)
    ]
    if misplaced:
        raise ValueError(f"available_expr needs a LATEST PICK source — fields={misplaced}")
    unread = [
        spec.name
        for spec in source_specs
        if spec.masked_expr is not None and spec.mode is not SourceMode.GRID
    ]
    if unread:
        raise ValueError(f"masked_expr needs a GRID source — sources={unread}")
    # 가림 표시는 원천 행 단위지만 평가기의 값 구간은 필드 단위다. 같은 원천에 두 필드를
    # 두면 서로 다른 시점의 가림 경계를 건너뛸 수 있으므로 선언 단계에서 막는다(#375 DR-A-08).
    unread = [
        spec.name
        for spec in source_specs
        if spec.masked_expr is not None
        and sum(field.source == spec.name for field in field_specs) != 1
    ]
    if unread:
        raise ValueError(f"masked_expr needs exactly one field — sources={unread}")
    # 같은 뷰를 읽는 원천을 이름만 달리해 더 두면 필드 하나 규칙을 우회한다(N-104 리뷰).
    unread = [
        spec.name
        for spec in source_specs
        if spec.masked_expr is not None
        and len({other.name for other in source_specs if other.relation == spec.relation}) != 1
    ]
    if unread:
        raise ValueError(f"masked_expr needs its own relation — sources={unread}")
    unread = [spec.name for spec in source_specs if spec.omitted_is_zero and spec.kind_expr is None]
    if unread:
        raise ValueError(f"omitted_is_zero needs a kind_expr — sources={unread}")
    # 날짜 식은 격자 질의만 읽고(LATEST 는 공개일 식으로 고른다), 매크로 호출은 감쌀 수 없다(#608).
    unread = [
        spec.name
        for spec in source_specs
        if spec.date_expr is not None and (spec.mode is not SourceMode.GRID or spec.is_macro)
    ]
    if unread:
        raise ValueError(f"date_expr needs a non-macro GRID source — sources={unread}")
    # 판 잇기는 날짜 식으로 펼친 판에만 뜻이 있다(#608).
    unread = [
        spec.name
        for spec in source_specs
        if spec.carry_sessions is not None and (spec.date_expr is None or spec.carry_sessions < 1)
    ]
    if unread:
        raise ValueError(
            f"carry_sessions needs a date_expr and a positive limit — sources={unread}"
        )


_reject_unread_declarations(SOURCE_SPECS, FIELD_SPECS)
