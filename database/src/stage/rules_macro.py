"""매크로 stage 테이블 선언 — 별도 원장 `macro.db`(N-78) 6표(N-100).

원장 한 행이 stage 한 행이다. 다시 받은 판 · 행이 준 판(`shrunk`)도 모두 남기고, 어느 판을 쓸지와 언제부터 쓸 수
있는 값인지(공개일)는 equity 가 정한다 — 월 통계의 기간 끝이나 거래일을 여기서 공개일로 적지 않는다.

`versioned=False`: 받은 시각이 자연키에 들어 판이 이미 키로 갈린다. 켜 두면 똑같은 행이 두 번 온 응답이 중복 접기로
조용히 줄어든다 — 끄면 키 유일성(G3)이 막는다.

`rows_never_drop`: 원장은 덧붙이기만 한다. 행이 줄었으면 원장이 새로 만들어졌거나 옛 백업으로 되돌아간 것이라 새 판본을
버린다 — 판본을 3개만 남기므로 그대로 두면 세 번 만에 온전한 판본이 모두 밀려난다.

세션(DEFECT-M1): 주간 · 야간 행이 같은 종목코드로 온다(옵션은 2025-06-10 부터, 선물은 2010~2020년에도). 선물은 `MKT_NM`,
옵션은 종목명 끝 '(정규)/(야간)' 으로 가른다. 미국달러 옵션(2021-06 까지)은 끝 표시가 없지만 야간 옵션이 없던 때라 주간이다.
코스닥150 위클리 옵션은 가릴 칸이 없어 `unknown` 이다 — 짐작하지 않고, 다른 상품에서 `unknown` 이 나오면 표를 폐기한다.

자릿수는 2025년 전수와 2026-11 표본에서 잰 최대에 여유를 더한 것이다.
"""
from __future__ import annotations

from .model import (
    AVAILABLE_NONE,
    KIND_BOOL,
    KIND_DATE_YMD8,
    KIND_NUMERIC,
    KIND_TEXT,
    ColumnRule,
    ExtraColumn,
    Invariant,
    SourceRef,
    TableRule,
    p_headroom,
)

_DRV_PRICE = p_headroom(10, 4)
_OVS_PRICE = p_headroom(11, 6)
_ECOS_VALUE = p_headroom(20, 6)
_QTY = p_headroom(9)
_VALUE_KRW = p_headroom(16)
_ID = p_headroom(9)

_PROVENANCE = (
    ColumnRule("fetched_at_utc", "fetched_at_utc", KIND_TEXT, key=True),
    ColumnRule("is_backfill", "is_backfill", KIND_BOOL),
    ColumnRule("run_id", "run_id", KIND_NUMERIC, *_ID),
)
_ROW_NO = ColumnRule("row_no", "row_no", KIND_NUMERIC, *_ID, key=True)


def _price(src: str, name: str, *, zero_is_missing: bool = False) -> ColumnRule:
    return ColumnRule(src, name, KIND_NUMERIC, *_DRV_PRICE, zero_is_missing=zero_is_missing)


def _table(name: str, src_table: str, columns: tuple[ColumnRule, ...], natural_key: tuple[str, ...], *,
           by_year: bool = False, extras: tuple[ExtraColumn, ...] = (),
           invariants: tuple[Invariant, ...] = ()) -> TableRule:
    """6표 공통 — 숫자 칸의 '-' 는 조용한 결측이 아니라 폐기 사유다(2025년 전수 0건)."""
    dash = " OR ".join(f"miss_kind.\"{c.name}\" = 'ledger_dash'" for c in columns if c.kind == KIND_NUMERIC)
    return TableRule(
        name=name,
        sources=(SourceRef("macro", src_table, "macro"),),
        columns=columns,
        natural_key=natural_key,
        partition_class="date_axis" if by_year else "whole",
        partition_expr="substr(BAS_DD, 1, 4)" if by_year else None,
        partition_src="BAS_DD" if by_year else None,
        observed_src="fetched_at_utc",
        write_mode="append_only",
        fanout=1,
        payload_exclude=(),
        lag_known=False,
        available=AVAILABLE_NONE,
        key_unique=True,
        extras=extras,
        invariants=(Invariant("dash", dash), *invariants),
        versioned=False,
        rows_never_drop=True,
    )


# ── KRX 파생 ──────────────────────────────────────────────────────────────────
_DRV_ID = (
    ColumnRule("BAS_DD", "date", KIND_DATE_YMD8, key=True),
    ColumnRule("ISU_CD", "contract_code", KIND_TEXT, key=True),
    ColumnRule("ISU_NM", "contract_name", KIND_TEXT),
    ColumnRule("PROD_NM", "product", KIND_TEXT),
)
_DRV_TRADE = (
    _price("TDD_OPNPRC", "open"),
    _price("TDD_HGPRC", "high"),
    _price("TDD_LWPRC", "low"),
    _price("TDD_CLSPRC", "close"),              # 스프레드 종목은 0 · 음수도 값이다
    ColumnRule("ACC_TRDVOL", "volume", KIND_NUMERIC, *_QTY),
    ColumnRule("ACC_TRDVAL", "value_krw", KIND_NUMERIC, *_VALUE_KRW),
    ColumnRule("ACC_OPNINT_QTY", "open_interest", KIND_NUMERIC, *_QTY),
)

STG_MACRO_FUT_DAILY = _table(
    "stg_macro_fut_daily", "krx_drv_fut_bydd_trd",
    (*_DRV_ID, *_DRV_TRADE,
     _price("SPOT_PRC", "spot", zero_is_missing=True),       # 3년-10년 스프레드 선물은 현물가를 0 으로 준다
     _price("SETL_PRC", "settle", zero_is_missing=True),     # 2010년엔 정산가가 없는 종목을 0.00 으로 줬다(2025년은 빈칸)
     *_PROVENANCE),
    ("date", "contract_code", "session", "fetched_at_utc"),
    by_year=True,
    extras=(ExtraColumn("session", "CASE s.\"MKT_NM\" WHEN '정규' THEN 'day' WHEN '야간' THEN 'night' "
                                   "ELSE 'unknown' END"),),
    invariants=(Invariant("session_unknown", "session = 'unknown'"),),
)

STG_MACRO_OPT_DAILY = _table(
    "stg_macro_opt_daily", "krx_drv_opt_bydd_trd",
    (*_DRV_ID, ColumnRule("RGHT_TP_NM", "option_type", KIND_TEXT), *_DRV_TRADE,
     _price("IMP_VOLT", "implied_vol", zero_is_missing=True),     # 야간 행은 전부 0 — 거래소가 안 준 값이다
     _price("NXTDD_BAS_PRC", "next_base_price"),
     _ROW_NO, *_PROVENANCE),
    ("date", "contract_code", "session", "row_no", "fetched_at_utc"),
    by_year=True,
    extras=(ExtraColumn("session", "CASE WHEN s.\"ISU_NM\" LIKE '%(정규)' THEN 'day' "
                                   "WHEN s.\"ISU_NM\" LIKE '%(야간)' THEN 'night' "
                                   "WHEN s.\"PROD_NM\" = '미국달러 옵션' AND s.\"BAS_DD\" < '20250610' THEN 'day' "
                                   "ELSE 'unknown' END"),),
    invariants=(
        Invariant("session_unknown", "session = 'unknown' AND product NOT LIKE '코스닥150 위클리%'"),
        # 자연키의 row_no 때문에 key_unique 가 못 보는 것 — 세션을 가린 종목이 한 응답에 두 번 온 경우.
        # `stage_pq` 는 build 가 게이트에 주는 산출 뷰다
        Invariant("session_duplicate",
                  "session <> 'unknown' AND (date, contract_code, session, fetched_at_utc) IN ("
                  "SELECT (date, contract_code, session, fetched_at_utc) FROM stage_pq WHERE session <> 'unknown' "
                  "GROUP BY date, contract_code, session, fetched_at_utc HAVING count(*) > 1)"),
    ),
)

STG_MACRO_DRV_INDEX_DAILY = _table(
    "stg_macro_drv_index_daily", "krx_drv_drvprod_dd_trd",
    (ColumnRule("BAS_DD", "date", KIND_DATE_YMD8, key=True),
     ColumnRule("IDX_CLSS", "index_class", KIND_TEXT, key=True),
     ColumnRule("IDX_NM", "index_name", KIND_TEXT, key=True),
     _price("OPNPRC_IDX", "open"),
     _price("HGPRC_IDX", "high"),
     _price("LWPRC_IDX", "low"),
     _price("CLSPRC_IDX", "close"),
     *_PROVENANCE),
    ("date", "index_class", "index_name", "fetched_at_utc"),
    by_year=True,
)

# ── 한국은행 ECOS ─────────────────────────────────────────────────────────────
# 계열 → 응답 `UNIT_NAME`. 실제 응답에서 확인한 것만 적는다 — 선언에 없는 계열도 단위 불일치로 폐기된다.
# 근거: 2026-12-24 까지 받은 전 구간 30계열과, 저장하지 않고 단위만 본 전산업생산지수 둘.
ECOS_UNITS: dict[str, str] = {
    **{f"817Y002/D/{item}": "연%" for item in (
        "010190000", "010195000", "010200000", "010200001", "010210000", "010220000", "010230000", "010240000",
        "010300000", "010320000", "010502000", "010503000", "010101000", "010150000", "010901000")},
    "722Y001/D/0101000": "연%",
    "731Y001/D/0000001": "원",
    "731Y003/D/0000003": "원",
    "901Y009/M/0": "2020=100",
    "404Y014/M/*AA": "2020=100",
    "901Y118/M/T002": "천불",
    "901Y118/M/T004": "천불",
    "732Y001/M/99": "천달러",
    "901Y027/M/I61BC/I28A": "%",
    "511Y002/M/FME/99988": "",              # 원천이 단위 칸을 비워 준다
    "901Y067/M/I16E": "2020=100",
    "901Y067/M/I16D": "2020=100",
    "901Y033/M/A00/1": "2020=100",
    "901Y033/M/A00/2": "2020=100",
    "301Y017/M/SA000": "백만달러",
    "161Y005/M/BBHS00": "십억원",
    "200Y102/Q/10111": "%",
}
_DECLARED_UNIT = ("CASE series " + " ".join(f"WHEN '{s}' THEN '{u}'" for s, u in ECOS_UNITS.items()) + " END")
_CYCLE = "split_part(s.\"series\", '/', 2)"
_PERIOD_END = f"""CASE
  WHEN {_CYCLE} = 'D' AND regexp_full_match(s."TIME", '[0-9]{{8}}')
    THEN CAST(try_strptime(s."TIME", '%Y%m%d') AS DATE)
  WHEN {_CYCLE} = 'M' AND regexp_full_match(s."TIME", '[0-9]{{6}}')
    THEN last_day(CAST(try_strptime(s."TIME" || '01', '%Y%m%d') AS DATE))
  WHEN {_CYCLE} = 'Q' AND regexp_full_match(s."TIME", '[0-9]{{4}}Q[1-4]')
    THEN last_day(make_date(CAST(s."TIME"[1:4] AS INTEGER), CAST(s."TIME"[6:6] AS INTEGER) * 3, 1))
END"""

STG_MACRO_ECOS = _table(
    "stg_macro_ecos", "ecos_statistic_search",
    (ColumnRule("series", "series", KIND_TEXT, key=True),
     ColumnRule("TIME", "period", KIND_TEXT, key=True),
     ColumnRule("DATA_VALUE", "value", KIND_NUMERIC, *_ECOS_VALUE),
     ColumnRule("UNIT_NAME", "unit_name", KIND_TEXT),
     ColumnRule("ITEM_NAME1", "item_name", KIND_TEXT),
     *_PROVENANCE),
    ("series", "period", "fetched_at_utc"),
    extras=(ExtraColumn("cycle", _CYCLE), ExtraColumn("period_end", _PERIOD_END)),
    invariants=(Invariant("unit", f"coalesce(unit_name, '') IS DISTINCT FROM {_DECLARED_UNIT}"),
                Invariant("period_end", "period_end IS NULL")),
)

# ── KIS 해외 ──────────────────────────────────────────────────────────────────
STG_MACRO_KIS_OVS = _table(
    "stg_macro_kis_ovs", "kis_ovs_daily_chartprice",
    (ColumnRule("series", "series", KIND_TEXT, key=True),
     ColumnRule("stck_bsop_date", "date", KIND_DATE_YMD8, key=True),
     ColumnRule("ovrs_nmix_oprc", "open", KIND_NUMERIC, *_OVS_PRICE),
     ColumnRule("ovrs_nmix_hgpr", "high", KIND_NUMERIC, *_OVS_PRICE),
     ColumnRule("ovrs_nmix_lwpr", "low", KIND_NUMERIC, *_OVS_PRICE),
     ColumnRule("ovrs_nmix_prpr", "close", KIND_NUMERIC, *_OVS_PRICE),
     ColumnRule("acml_vol", "volume", KIND_NUMERIC, *p_headroom(14)),
     *_PROVENANCE),
    ("series", "date", "fetched_at_utc"),
)

# ── 수집 기록 — '휴장이라 없음'과 '못 받음', 줄어든 판을 가리는 근거 ─────────────
STG_MACRO_INGEST = _table(
    "stg_macro_ingest", "ingest_log",
    (ColumnRule("id", "log_id", KIND_NUMERIC, *_ID, key=True),
     ColumnRule("source", "source", KIND_TEXT),
     ColumnRule("series", "series", KIND_TEXT),
     ColumnRule("req_from", "req_from", KIND_TEXT),          # 주기마다 형식이 다르다(YYYYMMDD · YYYYMM · YYYYQn)
     ColumnRule("req_to", "req_to", KIND_TEXT),
     ColumnRule("status", "status", KIND_TEXT),
     ColumnRule("note", "note", KIND_TEXT),
     ColumnRule("n_calls", "n_calls", KIND_NUMERIC, *_QTY),
     ColumnRule("n_rows", "n_rows", KIND_NUMERIC, *_QTY),
     ColumnRule("n_new", "n_new", KIND_NUMERIC, *_QTY),
     *_PROVENANCE),
    ("log_id",),
)

TABLES: tuple[TableRule, ...] = (STG_MACRO_FUT_DAILY, STG_MACRO_OPT_DAILY, STG_MACRO_DRV_INDEX_DAILY,
                                 STG_MACRO_ECOS, STG_MACRO_KIS_OVS, STG_MACRO_INGEST)
