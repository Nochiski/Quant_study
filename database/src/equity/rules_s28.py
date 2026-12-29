"""S28 매크로 계열 — `macro_series` (N-101, 계획 2026-12-22 매크로 층 2 · 3-1 · 6절).

grain `(series_id, date, available_date)` · whole. 입력은 매크로 stage 6표(`data/macro_db/stage`, N-100)와
`trading_calendar`(알리는 검사의 휴장일 판정)다. 연구 stage 루트가 아니라 매크로 stage 루트로 짓는다.

**계열 선언의 정본은 이 파일의 `SERIES` 다** — 이름 · 단위 · 공개 규칙 · 시작일 · 막음 여부. SQL 은 `_macro_series`
임시 표로만 본다. 화면에 내는 뷰(`views.v_macro_series`)의 열은 `OPEN_SERIES` 에서만 만든다 — **막는 자리는 거기 하나다.**
막은 계열은 표에는 담지만 뷰에 열이 없다. 늦게 여는 계열(`Series.open_from`)은 그 앞 기간의 행이 표에만 있다.

**공개일** — `available_date` 는 값이 공개된 한국 날짜이고, 그날 장에서 못 쓰는 만큼은 `Rule.lag_sessions` 로 읽는 쪽이 더한다.
R = 규칙의 날(기간 끝 + `offset_days`), S = 그 값을 처음 받은 한국 날짜.
  ① S ≤ R                                              → S
  ② S > R, R 부터 받기 직전까지 원천이 답했는데 그 값이 없었다 → S (발표가 늦었다)
  ③ S > R, 그 사이 수집이 모두 실패했거나 없었다            → R (우리가 못 받았다)
  ④ 과거를 한꺼번에 받은 행(`is_backfill`)               → ① 이거나 R
고쳐진 값은 늘 받은 날이다 — R 은 처음 발표의 날이라 고친 날을 말해 주지 않는다. 랙 0 계열이 고쳐진 값과 ② 의 값을
한국 15:30(정규장 마감) 뒤에 받았으면 그날 장에서 쓸 수 없어 S 다음 날로 적는다(② 는 R 당일 아침 빈 답도 센다, ③ 은 그대로). ④ 의 근거로는 실시간 실행의 기록만 읽는다 —
처음 전 구간을 받을 때의 빈 응답 한 번이 과거 전체를 받은 날로 밀지 않게 한다.

**쓸 수 있는 판본** — 받은 뒤(해외는 그 시장이 닫힌 뒤) 다음 판본이 오기 전에 `ok` 수집 기록이 하나라도 있는 판본만 쓴다. 장중에
받은 값, 행이 준 판본(`shrunk`), 수집 기록이 없는 판본이 여기서 빠진다. 장중에 받았어도 닫힌 뒤 다시 받아 값이 그대로면 원장에
새 판본이 안 생기므로, 그 확인 기록으로 살린다. 그 값의 S 는 받은 날이 아니라 시장이 닫힌 한국 날짜다(미국 · 유럽은 다음 날).
마감 뒤 답이 그 날짜를 빈 값으로 돌려줬으면 장중 값을 버린다.
원천이 준 하루짜리 틀린 값(`WRONG_VALUES`)도 뺀다(`wrong_at_source`). 그날은 앞 거래일 값이 이어지고, 원천이 고쳐 주면 고친 값이 받은 날에 들어온다.
마감 뒤 기록을 아직 못 받은 행(`intraday`)과 장이 끝난 뒤 처음 알아 다음 날 공개될 행(`after_close`)은 다음 수집 · 다음 날 판에서
풀리는 행이라 EG7 격리 비율에 넣지 않고 따로 센다.

테이블 특화 술어(`extra_gates`):
  EG3_macro_series — 폐기형: 계획 6절 '멈추는 검사'.
  EG_macro_alert   — 기록형: 계획 6절 '알리는 검사'. 늘 PASS 이고 걸리면 detail 이 `warn:` 으로 시작한다. 날짜마다 보는 검사는
                     최근 `RECENT_SESSIONS` 거래일만 알린다 — 과거의 급변일로 매일 알리지 않는다.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import cast

import duckdb
from stage.gates import GateResult, GateStatus

from .gates import EquityGateContext
from .model import RULES_VERSION, EquityTable, changed_between, register

SQL_DIR = Path(__file__).parent / "sql"


KRX_CLOSE_UTC = "06:30"                  # 정규장 마감 15:30(한국). 랙 0 계열이 이 뒤에 안 값은 그날 장에서 못 쓴다


@dataclass(frozen=True)
class Rule:
    """공개 규칙. 신호일은 `available_date` 이후 첫 거래일에 `lag_sessions` 를 더한 날이다."""

    offset_days: int                     # 기간 끝 → 공개된 한국 날짜
    lag_sessions: int                    # 공개된 날 장에서 못 쓰면 1
    close_utc: str | None = None         # 그 시장이 닫히는 시각(D일 UTC) — 앞에 받은 값은 장중 값이다


K = Rule(1, 0)                           # 거래소 파생 — 다음 날 08:00
B = Rule(0, 1)                           # 한국은행 일별 — 그날 17시대
L = Rule(3, 1)                           # 한국은행 기준금리 — 원천이 달력 3일 늦게 싣는다(받아 본 기록 셋)
F = Rule(1, 1)                           # KOFR — 다음 날 오전
A = Rule(0, 1, "08:30")                  # 아시아 — 그날 저녁
U = Rule(1, 0, "22:00")                  # 미국 · 유럽 지수, 미국 국채 — 다음 날 아침
C = Rule(1, 1, "22:00")                  # 원자재 · 해외 환율 · 연방기금 — 다음 날, 뒤늦게 고쳐진 일이 있어 하루 더


def M(days: int) -> Rule:
    """월 · 분기 통계 — 기간 끝 + `days`."""
    return Rule(days, 1)


class Access(Enum):
    OPEN = "open"
    REVISED = "revised"                  # 크게 고쳐지는 통계의 지금 값 — 발표 당시 값이 아니라 막는다
    CHECK_ONLY = "check_only"            # 다른 계열과 겹쳐 검사에만 쓴다


@dataclass(frozen=True)
class Series:
    series_id: str
    name: str
    unit: str | None                     # None = 응답 단위 그대로
    rule: Rule
    source: str                          # 수집 기록(`stg_macro_ingest.source`)의 이름
    log_series: str                      # 수집 기록의 계열 이름
    kind: str = "series"                 # series · index(파생 지수 이름으로 고름) · calc(종목 행에서 계산) · spread(두 계열의 차)
    item: str = ""                       # index 의 지수 이름
    legs: tuple[str, str] | None = None
    freq: str = "D"
    start: str | None = None             # 원천에서 확인한 가장 이른 달(YYYY-MM). None = 미확인
    # 뷰가 내는 가장 이른 기간 끝(YYYY-MM-DD). None = 처음부터. 바꾸면 시작일 시험 둘 · N-101 · `EQUITY_DESIGN.md` · 화면 설명을
    # 함께 고친다. 표의 행은 그대로라 규칙 판본은 올리지 않는다
    open_from: str | None = None
    access: Access = Access.OPEN
    limits: tuple[float, float] | None = None    # 값의 범위(끝값 포함)
    jump: str | None = None              # 하루 변화 한도 묶음(`JUMP_LIMITS`)
    sticky: bool = False                 # 원래 여러 날 안 움직인다 — '멈춘 계열' 알림에서 뺀다


_RATE = (-2.0, 50.0)                   # 외환위기 때 CP 금리가 40% 를 조금 넘었다
_POSITIVE = (1e-12, float("inf"))
_IDX, _FUT, _OPT = "idx/drvprod_dd_trd", "drv/fut_bydd_trd", "drv/opt_bydd_trd"


def _index(series_id: str, name: str, item: str, jump: str | None, start: str) -> Series:
    return Series(series_id, name, "pt", K, "krx_drv", _IDX, kind="index", item=item, limits=_POSITIVE, jump=jump,
                  start=start)


def _calc(series_id: str, name: str, unit: str, log_series: str, limits: tuple[float, float] | None) -> Series:
    return Series(series_id, name, unit, K, "krx_drv", log_series, kind="calc", start="2010-01", limits=limits)


def _bok_rate(series_id: str, name: str, code: str, start: str, rule: Rule = B, *, stat: str = "817Y002",
              sticky: bool = False) -> Series:
    return Series(series_id, name, "%", rule, "ecos", f"{stat}/D/{code}", start=start, limits=_RATE, jump="rate",
                  sticky=sticky)


def _bok_stat(series_id: str, name: str, unit: str | None, key: str, days: int, start: str, *,
              access: Access = Access.OPEN, limits: tuple[float, float] | None = _POSITIVE) -> Series:
    return Series(series_id, name, unit, M(days), "ecos", key, freq=key.split("/")[1], start=start, access=access,
                  limits=limits)


def _ovs(series_id: str, name: str, unit: str, key: str, rule: Rule, jump: str, start: str = "2010-01", *,
         access: Access = Access.OPEN, sticky: bool = False, limits: tuple[float, float] | None = None,
         open_from: str | None = None) -> Series:
    return Series(series_id, name, unit, rule, "kis_ovs", key, start=start, open_from=open_from, access=access,
                  limits=limits or (_RATE if unit == "%" else _POSITIVE), jump=jump, sticky=sticky)


def _spread(series_id: str, name: str, a: str, b: str, rule: Rule, source: str) -> Series:
    return Series(series_id, name, "%p", rule, source, "", kind="spread", legs=(a, b))


SERIES: tuple[Series, ...] = (
    # ── 거래소 9 ──
    _index("vkospi", "코스피200 변동성지수", "코스피 200 변동성지수", "volatility", "2010-01"),
    _index("ktb_fut_index", "국채선물지수", "국채선물지수", None, "2010-01"),
    _index("ktb10_fut_index", "10년 국채선물지수", "10년국채선물지수", None, "2011-01"),
    _index("usd_fut_index", "미국달러선물지수", "미국달러선물지수", "fx", "2010-01"),
    _index("krx_gold_index", "KRX 금현물지수", "KRX 금현물지수", "commodity", "2015-01"),
    _calc("k200_basis_pct", "코스피200 선물 베이시스", "%", _FUT, None),
    _calc("k200_fut_oi", "코스피200 선물 미결제", "계약", _FUT, _POSITIVE),
    _calc("k200_pcr_volume", "코스피200 옵션 풋콜 비율(거래량)", "배", _OPT, _POSITIVE),
    _calc("k200_pcr_oi", "코스피200 옵션 풋콜 비율(미결제)", "배", _OPT, _POSITIVE),
    # ── 한국은행 32 ──
    _bok_rate("ktb1y", "국고채 1년", "010190000", "2000-02"),
    _bok_rate("ktb2y", "국고채 2년", "010195000", "2021-03"),
    _bok_rate("ktb3y", "국고채 3년", "010200000", "1998-11"),
    _bok_rate("ktb5y", "국고채 5년", "010200001", "2000-01"),
    _bok_rate("ktb10y", "국고채 10년", "010210000", "2000-12"),
    _bok_rate("ktb20y", "국고채 20년", "010220000", "2006-01"),
    _bok_rate("ktb30y", "국고채 30년", "010230000", "2012-09"),
    _bok_rate("ktb50y", "국고채 50년", "010240000", "2016-10"),
    _bok_rate("corp3y_aa", "회사채 3년 AA-", "010300000", "1995-01"),
    _bok_rate("corp3y_bbb", "회사채 3년 BBB-", "010320000", "2000-09"),
    _bok_rate("cd91", "CD 91일", "010502000", "1995-01", sticky=True),
    _bok_rate("cp91", "CP 91일", "010503000", "1995-01"),
    _bok_rate("call1d", "콜 1일", "010101000", "1995-01"),
    _bok_rate("koribor3m", "KORIBOR 3개월", "010150000", "2005-08"),
    _bok_rate("kofr", "KOFR", "010901000", "2021-11", F),
    _bok_rate("bok_base_rate", "한국은행 기준금리", "0101000", "1999-05", L, stat="722Y001", sticky=True),
    Series("usdkrw_basic", "원/달러 매매기준율", "원", B, "ecos", "731Y001/D/0000001", start="1964-05", limits=_POSITIVE,
           jump="fx"),
    Series("usdkrw_close", "원/달러 종가(15:30)", "원", B, "ecos", "731Y003/D/0000003", start="1990-03",
           limits=_POSITIVE, jump="fx"),
    _bok_stat("cpi", "소비자물가지수", "지수", "901Y009/M/0", 10, "1965-01"),
    _bok_stat("ppi", "생산자물가지수", "지수", "404Y014/M/*AA", 30, "1965-01"),
    _bok_stat("exports", "수출 금액", None, "901Y118/M/T002", 25, "2000-01"),
    _bok_stat("imports", "수입 금액", None, "901Y118/M/T004", 25, "2000-01"),
    _bok_stat("fx_reserves", "외환보유액", None, "732Y001/M/99", 10, "1971-01"),
    _bok_stat("unemployment", "실업률(원계열)", "%", "901Y027/M/I61BC/I28A", 25, "1999-06", limits=_RATE),
    _bok_stat("consumer_sentiment", "소비자심리지수", "지수", "511Y002/M/FME/99988", 5, "2008-07"),
    _bok_stat("leading_index", "선행지수 순환변동치", "지수", "901Y067/M/I16E", 40, "1970-01", access=Access.REVISED),
    _bok_stat("coincident_index", "동행지수 순환변동치", "지수", "901Y067/M/I16D", 40, "1970-01", access=Access.REVISED),
    _bok_stat("all_industry_output", "전산업생산지수(계절조정)", "지수", "901Y033/M/A00/2", 40, "2000-01",
              access=Access.REVISED),
    _bok_stat("all_industry_output_nsa", "전산업생산지수(원계열)", "지수", "901Y033/M/A00/1", 40, "2000-01",
              access=Access.REVISED),
    _bok_stat("current_account", "경상수지(계절조정)", None, "301Y017/M/SA000", 50, "1980-01", access=Access.REVISED,
              limits=None),
    _bok_stat("m2", "M2(평잔, 계절조정)", None, "161Y005/M/BBHS00", 55, "2003-10", access=Access.REVISED),
    _bok_stat("gdp_qoq", "실질 GDP 전기비(계절조정)", "%", "200Y102/Q/10111", 35, "1960-06", access=Access.REVISED, limits=None),
    # ── 해외 25 ──
    _ovs("spx", "S&P500", "pt", "N/SPX", U, "equity"),
    _ovs("nasdaq", "나스닥 종합", "pt", "N/COMP", U, "equity"),
    _ovs("ndx", "나스닥100", "pt", "N/NDX", U, "equity"),
    _ovs("sox", "필라델피아 반도체", "pt", "N/SOX", U, "equity"),
    _ovs("vix", "VIX", "pt", "N/VIX", U, "volatility", "2025-07"),
    _ovs("dax", "독일 DAX", "pt", "N/GR#DAX", U, "equity"),
    _ovs("us10y", "미국 국채 10년", "%", "I/Y0202", U, "rate"),
    _ovs("us30y", "미국 국채 30년", "%", "I/Y0201", U, "rate"),
    _ovs("us1y", "미국 국채 1년", "%", "I/Y0203", U, "rate"),
    _ovs("shanghai", "상해종합", "pt", "N/SHANG", A, "equity"),
    _ovs("hangseng", "항셍", "pt", "N/HK#HS", A, "equity"),
    _ovs("nikkei", "니케이225", "pt", "N/JP#NI225", A, "equity"),
    _ovs("taiex", "대만가권", "pt", "N/TW#WT", A, "equity"),
    _ovs("jp10y", "일본 국채 10년", "%", "I/Y0207", A, "rate"),
    # 2020-04-20 근월물이 배럴당 −37.63달러로 마감했다 — 양수로 묶으면 전체 과거가 서지 않는다
    _ovs("wti", "WTI 근월", "달러", "N/WTIF", C, "commodity", limits=(-100.0, float("inf"))),
    _ovs("brent", "브렌트 근월", "달러", "N/BRENTF", C, "commodity"),
    _ovs("dubai", "두바이유", "달러", "N/DUBAIF", C, "commodity"),
    _ovs("gold", "COMEX 금", "달러", "N/NYGOLD", C, "commodity"),
    _ovs("copper", "LME 구리", "달러", "N/LMECOC", C, "commodity"),
    _ovs("usdjpy", "엔/달러", "환율", "X/FX@JPY", C, "fx"),
    _ovs("eurusd", "달러/유로", "환율", "X/FX@EUR", C, "fx"),
    _ovs("usdcny", "위안/달러", "환율", "X/FX@CNY", C, "fx"),
    # 2010-01 ~ 2022-04-04 에 뷰가 비는 거래일이 300일이고, 2013년과 2016-12 ~ 2017-11 에는 정책금리와 다른 값이 섞여 있다.
    # 공개일 2022-04-05(기간 끝 04-04, 첫 신호일 04-06)부터는 비거나 틀린 날이 없어 거기서 연다
    _ovs("fed_funds", "미국 연방기금금리", "%", "I/Y0204", C, "rate", sticky=True, open_from="2022-04-04"),
    _ovs("usdkrw_ovs", "원/달러(해외 마감)", "원", "X/FX@KRW", C, "fx", access=Access.CHECK_ONLY),
    _ovs("es_fut", "E-mini S&P500 선물", "pt", "N/EDNH", C, "equity", access=Access.CHECK_ONLY),
    # ── 금리 차 3 ──
    _spread("kr_term_10y3y", "국고채 10년 − 3년", "ktb10y", "ktb3y", B, "ecos"),
    _spread("kr_credit_aa3y", "회사채 AA- 3년 − 국고채 3년", "corp3y_aa", "ktb3y", B, "ecos"),
    _spread("us_term_10y1y", "미국 국채 10년 − 1년", "us10y", "us1y", U, "kis_ovs"),
)
OPEN_SERIES: tuple[Series, ...] = tuple(s for s in SERIES if s.access is Access.OPEN)


@dataclass(frozen=True)
class WrongValue:
    """원천이 준 하루짜리 틀린 값. 값까지 같을 때만 뺀다 — 원천이 고쳐 주면 고친 값이 들어온다."""

    series_id: str
    day: str                             # YYYY-MM-DD
    mark: str                            # 틀린 값의 표시 — `declare` 의 `_mark`
    why: str


# 확인한 날만 손으로 적는다. 튀는 모양으로 자동으로 거르지 않는다 — 하루 크게 움직인 진짜 값이 있다(us30y 2020-03-09, us1y 2023-03-15).
# 약관 때문에 값은 적지 않고 해시 앞 세 자리만 둔다: 한 표시에 그럴듯한 범위에서 값 16 ~ 26개가 걸린다. 까닭에도 값의
# 크기를 적지 않는다 — 앞뒤 날 금리는 공개돼 있어 값이 하나로 좁혀진다. 고친 값이 우연히 같은 표시일 확률은 1/4096 이다. 목록을 바꾸면 규칙 판본도 올린다 — 그러지 않으면 '사라진 행' 검사가 새 판본을 막는다.
WRONG_VALUES: tuple[WrongValue, ...] = (
    WrongValue("us30y", "2013-07-03", "834", "앞뒤 날과 동떨어진 하루짜리 값"),
    WrongValue("us10y", "2013-02-13", "317", "앞뒤 날과 동떨어진 하루짜리 값"),
    WrongValue("us1y", "2011-08-08", "08c", "앞뒤 날과 동떨어진 하루짜리 값"),
    WrongValue("us1y", "2018-05-07", "a94", "앞뒤 날과 동떨어진 하루짜리 값"),
    WrongValue("jp10y", "2012-08-09", "7c9", "앞뒤 날과 동떨어진 하루짜리 값"),
    WrongValue("jp10y", "2019-05-08", "77a", "빈 칸을 0 으로 줬다"),
)

# 마지막 공개일에서 이만큼(달력일) 지나면 뷰가 값을 비운다 — 연휴는 넘기고 고장은 숨기지 않는 크기
STALE_DAYS: dict[str, int] = {"D": 15, "M": 45, "Q": 120}

# ── 알리는 검사의 기준(계획 6절) ──
RECENT_SESSIONS = 10
CORR_DAYS = 60
JUMP_LIMITS: dict[str, float] = {"volatility": 100.0, "equity": 15.0, "fx": 5.0, "commodity": 30.0,   # %
                                 "rate": 1.0}                                                         # %p
IV_GAP_MAX, IV_CORR_MIN = 15.0, 0.7                 # 조용한 장에서는 정상이어도 0.73 까지 내려간다(2010~2026)
KTB3_CORR_MAX = -0.7                               # 정상이어도 −0.72 까지 약해진다(2010~2026)
USD_FUT_GAP_PCT, USDKRW_GAP_PCT, BASIS_MAX_PCT = 1.0, 3.0, 3.0
STUCK_ROWS = 10

VALUE_BASIS: tuple[str, ...] = ("final", "first_seen", "revised_history")
REJECT_REASONS: tuple[str, ...] = ("not_whole", "not_published", "intraday", "after_close", "wrong_at_source")


def _lit(v: object) -> str:
    if v is None:
        return "NULL"
    return str(v) if isinstance(v, int | float) else "'" + str(v).replace("'", "''") + "'"


def _minutes(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:])


def declare(con: duckdb.DuckDBPyConnection, _rule: EquityTable) -> None:
    """`SERIES` 를 `_macro_series` 임시 표로, 환산 식을 임시 매크로로 올린다 — SQL 과 게이트가 같은 것을 본다."""
    for macro in ("_utc(s) AS strptime(s, '%Y-%m-%dT%H:%M:%SZ')", "_day(t) AS CAST(t + INTERVAL 9 HOUR AS DATE)",
                  "_kst_day(s) AS _day(_utc(s))",
                  f"_after_krx_close(t, d) AS t >= CAST(d AS TIMESTAMP) + to_minutes({_minutes(KRX_CLOSE_UTC)})",
                  "_mark(s, d, v) AS left(md5(s || ' ' || d || ' ' || printf('%.6f', v)), 3)",
                  "_pct(x) AS x * 100", "_diff(a, b) AS round(a - b, 6)"):
        con.execute(f"CREATE OR REPLACE TEMP MACRO {macro}")
    rows = []
    for s in SERIES:
        close = None if s.rule.close_utc is None else _minutes(s.rule.close_utc)
        a, b = s.legs or (None, None)
        lo, hi = s.limits or (None, None)
        rows.append((s.series_id, s.kind, s.source, s.log_series, s.item, s.unit, s.freq, s.rule.offset_days,
                     s.rule.lag_sessions, close, a, b,
                     lo, None if hi == float("inf") else hi, s.jump, s.sticky, s.start))
    values = ", ".join("(" + ", ".join(_lit(v) for v in r) + ")" for r in rows)
    con.execute(f"""CREATE OR REPLACE TEMP TABLE _macro_series AS
        SELECT series_id, kind, source, log_series, item, CAST(unit AS VARCHAR) AS unit, freq,
               CAST(offset_days AS INTEGER) AS offset_days, CAST(lag_sessions AS INTEGER) AS lag_sessions,
               CAST(close_min AS INTEGER) AS close_min,
               CAST(leg_a AS VARCHAR) AS leg_a, CAST(leg_b AS VARCHAR) AS leg_b, CAST(value_min AS DOUBLE) AS value_min,
               CAST(value_max AS DOUBLE) AS value_max, CAST(jump AS VARCHAR) AS jump, CAST(sticky AS BOOLEAN) AS sticky,
               CAST(start_month AS VARCHAR) AS start_month
        FROM (VALUES {values}) t(series_id, kind, source, log_series, item, unit, freq, offset_days, lag_sessions, close_min, leg_a,
                                 leg_b, value_min, value_max, jump, sticky, start_month)""")
    wrong = ", ".join(f"({_lit(w.series_id)}, DATE {_lit(w.day)}, {_lit(w.mark)})" for w in WRONG_VALUES)
    con.execute(f"CREATE OR REPLACE TEMP TABLE _macro_wrong AS FROM (VALUES {wrong}) t(series_id, date, mark)")


def _rows(ctx: EquityGateContext, sql: str) -> list[tuple[object, ...]]:
    return ctx.con.execute(sql).fetchall()


def _n(ctx: EquityGateContext, sql: str) -> int:
    return int(str(_rows(ctx, sql)[0][0]))


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


_PERIOD = """CASE freq WHEN 'D' THEN strftime(date, '%Y%m%d') WHEN 'M' THEN strftime(date, '%Y%m')
             ELSE year(date) || 'Q' || quarter(date) END"""


def _lost_days(ctx: EquityGateContext) -> dict[str, int] | None:
    """앞 판본에 있던 (계열, 날짜, 공개일)이 이번에 없는 날짜 → 행 수. 이 표의 규칙이 바뀌었으면 견주지 않는다(None).

    stage 의 G5 는 행 수만 본다 — 옛 백업으로 되돌아간 원장에 새 행이 더 쌓이면 가운데가 비어도 지나간다. 여기서 잡는다."""
    prev = ctx.previous
    if prev is None:
        return None
    changed = changed_between(prev.rules_version, RULES_VERSION)
    if changed is None or ctx.rule.name in changed:
        return None
    equity_root = next(iter(ctx.pinned.values())).root.parents[2]        # <equity_root>/_pinned/<표>/v=<판본>
    old = equity_root / ctx.rule.name / f"v={prev.build_id}" / "*.parquet"
    return {str(r[0]): int(str(r[1])) for r in _rows(ctx, f"""
        SELECT date, count(*) FROM read_parquet('{old}', hive_partitioning=false) o
        ANTI JOIN {_q(ctx.out_view)} USING (series_id, date, available_date) GROUP BY 1 ORDER BY 1""")}


def eg3_macro_series(ctx: EquityGateContext) -> GateResult:
    """멈추는 검사. 공개일은 SQL 과 다른 길로 다시 본다 — 산출 행을 수집 기록에 되대어 미래를 보는 행을 센다."""
    v = _q(ctx.out_view)
    # 받은 날보다 앞선 날을 공개일로 적었는데, 그날부터 받기 직전까지 원천이 답하고도 이 값이 없던 적이 있다
    n_ahead = _n(ctx, f"""
        WITH o AS (SELECT o.*, _kst_day(o.fetched_at_utc) AS got_day, {_PERIOD.replace('date', 'o.date').replace('freq', 'o.freq')} AS period,
                          count(*) OVER (PARTITION BY o.series_id, o.date ORDER BY o.available_date
                                         ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) > 0 AS later
                   FROM {v} o)
        SELECT count(*) FROM (SELECT * FROM o WHERE available_date < got_day) o JOIN _macro_series d USING (series_id)
        SEMI JOIN (SELECT *, _utc(fetched_at_utc) AS seen_at, _kst_day(fetched_at_utc) AS day
                   FROM stg_macro_ingest
                   WHERE status IN ('ok', 'pending', 'empty', 'no_data', 'stale', 'shrunk')) l
          ON l.source = d.source AND l.series = d.log_series AND o.period BETWEEN l.req_from AND l.req_to
             AND l.day >= o.available_date AND l.seen_at < _utc(o.fetched_at_utc)
             AND (d.close_min IS NULL OR l.seen_at >= CAST(o.date AS TIMESTAMP) + to_minutes(d.close_min))
             AND (o.later OR NOT o.is_backfill OR NOT l.is_backfill)""")
    n_early = _n(ctx, f"""SELECT count(*) FROM {v} o JOIN _macro_series d USING (series_id)
                          WHERE o.available_date < least(_kst_day(o.fetched_at_utc), o.date + d.offset_days)""")
    n_before_close = _n(ctx, f"""SELECT count(*) FROM {v} o JOIN _macro_series d USING (series_id)
                                 WHERE o.available_date < _day(CAST(o.date AS TIMESTAMP) + to_minutes(d.close_min))""")
    n_after = _n(ctx, f"""SELECT count(*) FROM {v} WHERE available_date >
                          (SELECT max(_kst_day(fetched_at_utc)) FROM stg_macro_ingest)""")
    missing = [str(r[0]) for r in _rows(ctx, f"""SELECT series_id FROM _macro_series
                                                 ANTI JOIN {v} USING (series_id) ORDER BY 1""")]
    bad_range = {str(r[0]): int(str(r[1])) for r in _rows(ctx, f"""
        SELECT series_id, count(*) FROM {v} JOIN _macro_series USING (series_id)
        WHERE isnan(value) OR value < value_min OR value > value_max GROUP BY 1 ORDER BY 1""")}
    mixed_unit = [str(r[0]) for r in _rows(ctx, """SELECT series FROM stg_macro_ecos GROUP BY 1
                                                   HAVING count(DISTINCT coalesce(unit_name, '')) > 1 ORDER BY 1""")]
    vocab = ", ".join(f"'{b}'" for b in VALUE_BASIS)
    checks: dict[str, int] = {
        "n_answered_without_value_after_available": n_ahead,
        "n_available_before_seen_and_rule": n_early,
        "n_available_before_close": n_before_close,
        "n_available_after_last_collect": n_after,
        "n_declared_series_missing": len(missing),
        "n_out_of_range": sum(bad_range.values()),
        "n_series_with_two_units": len(mixed_unit),
        "n_value_basis_outside_vocab": _n(ctx, f"SELECT count(*) FROM {v} WHERE value_basis NOT IN ({vocab})"),
        "n_session_unknown": _n(ctx, """
            SELECT (SELECT count(*) FROM stg_macro_fut_daily WHERE session = 'unknown') +
                   (SELECT count(*) FROM stg_macro_opt_daily
                    WHERE session = 'unknown' AND product NOT LIKE '코스닥150 위클리%')"""),
    }
    lost = _lost_days(ctx)
    lost_days = list(lost or {})
    checks["n_previous_rows_lost"] = sum((lost or {}).values())
    metrics: dict[str, object] = {**checks, "previous_compared": lost is not None, "missing_series": missing,
                                  "out_of_range": bad_range, "two_units": mixed_unit, "lost_days": lost_days}
    bad = {k: n for k, n in checks.items() if n}
    if not bad:
        return GateResult("EG3_macro_series", GateStatus.PASS, "공개일 · 계열 · 값 불변식 성립", metrics)
    why = "; ".join(f"{k}={n}" for k, n in sorted(bad.items()))
    detail = [x for x in (f"missing={missing[:5]}" if missing else "", f"range={bad_range}" if bad_range else "",
                          f"사라진 날짜={lost_days[:5]}" + (f" 외 {len(lost_days) - 5}일" if len(lost_days) > 5 else "")
                          if lost_days else "") if x]
    return GateResult("EG3_macro_series", GateStatus.FAIL, " ".join([why, *detail]), metrics)


eg3_macro_series.gate_name = "EG3_macro_series"     # type: ignore[attr-defined]


def _prepare_alerts(ctx: EquityGateContext) -> None:
    """알리는 검사가 함께 읽는 임시 표 — 계열별 지금 값과 선물 · 옵션의 마지막 판본에서 뽑은 견줄 값."""
    ctx.con.execute(f"""CREATE OR REPLACE TEMP TABLE _m_now AS
        SELECT series_id, source, freq, date, value FROM {_q(ctx.out_view)}
        QUALIFY row_number() OVER (PARTITION BY series_id, date ORDER BY available_date DESC) = 1""")
    ctx.con.execute(f"""CREATE OR REPLACE TEMP TABLE _m_recent AS
        SELECT date FROM trading_calendar
        WHERE date < (SELECT max(_kst_day(fetched_at_utc)) FROM stg_macro_ingest)
        ORDER BY date DESC LIMIT {RECENT_SESSIONS}""")
    ctx.con.execute("""CREATE OR REPLACE TEMP TABLE _m_near AS
        SELECT date, product, contract_code, settle, spot FROM (
            SELECT *, regexp_extract(contract_name, '\\sF\\s+([0-9]{6})', 1) AS ym FROM stg_macro_fut_daily
            WHERE session = 'day' AND product IN ('코스피200 선물', '3년국채 선물', '미국달러 선물')
            QUALIFY fetched_at_utc = max(fetched_at_utc) OVER (PARTITION BY date))
        WHERE ym <> '' QUALIFY ym = min(ym) OVER (PARTITION BY date, product)""")
    ctx.con.execute("""CREATE OR REPLACE TEMP TABLE _m_atm AS
        WITH o AS (
            SELECT date, option_type, CAST(implied_vol AS DOUBLE) AS iv,
                   regexp_extract(contract_name, '([0-9]{6})', 1) AS ym,
                   TRY_CAST(replace(regexp_extract(contract_name, '[0-9]{6}\\s+([0-9.,]+)', 1), ',', '') AS DOUBLE) AS strike
            FROM stg_macro_opt_daily WHERE session = 'day' AND product = '코스피200 옵션'
            QUALIFY fetched_at_utc = max(fetched_at_utc) OVER (PARTITION BY date)),
        m AS (SELECT o.*, n.spot FROM o JOIN _m_near n ON n.date = o.date AND n.product = '코스피200 선물'
              QUALIFY dense_rank() OVER (PARTITION BY o.date ORDER BY o.ym) = 2),
        z AS (SELECT * FROM m QUALIFY row_number() OVER (PARTITION BY date, option_type
                                                         ORDER BY abs(strike - spot), strike) = 1)
        SELECT date, avg(iv) AS iv FROM z WHERE iv > 0 GROUP BY 1""")


def _gap(ctx: EquityGateContext, pairs_sql: str, limit: float) -> tuple[dict[str, object], bool]:
    """`(date, gap)` 의 최대와 최근 거래일에 한도를 넘었는지."""
    n, top, recent = _rows(ctx, f"""SELECT count(*), max(gap), max(gap) FILTER (WHERE date IN (FROM _m_recent))
                                    FROM ({pairs_sql})""")[0]
    return {"n": n, "max": top, "recent_max": recent, "limit": limit}, recent is not None and float(str(recent)) > limit


def _corr(ctx: EquityGateContext, pairs_sql: str) -> tuple[int, float | None]:
    """`(date, x, y)` 의 최근 `CORR_DAYS` 쌍의 상관. 쌍이 모자라면 개수만 뜻이 있다."""
    n, r = _rows(ctx, f"SELECT count(*), corr(x, y) FROM (SELECT * FROM ({pairs_sql}) ORDER BY date DESC "
                      f"LIMIT {CORR_DAYS})")[0]
    return int(str(n)), None if r is None else float(str(r))


def _series_pair(a: str, b: str) -> str:
    return (f"SELECT a.date, a.value AS x, b.value AS y FROM _m_now a JOIN _m_now b USING (date) "
            f"WHERE a.series_id = '{a}' AND b.series_id = '{b}'")


def eg_macro_alert(ctx: EquityGateContext) -> GateResult:
    """알리는 검사 — 원천끼리 견주기 · 멈춘 계열 · 빠진 날 · 하루 변화. 판본은 버리지 않는다."""
    _prepare_alerts(ctx)
    metrics: dict[str, object] = {}
    warns: list[str] = []

    def gap(name: str, sql: str, limit: float) -> None:
        metrics[name], over = _gap(ctx, sql, limit)
        if over:
            warns.append(name)

    iv = "SELECT date, x.value AS x, a.iv AS y FROM _m_atm a JOIN _m_now x USING (date) WHERE x.series_id = 'vkospi'"
    gap("vkospi_vs_atm_iv", f"SELECT date, abs(x - y) AS gap FROM ({iv})", IV_GAP_MAX)
    usd = ("SELECT date, x.value AS x, CAST(n.settle AS DOUBLE) AS y FROM _m_near n JOIN _m_now x USING (date) "
           "WHERE n.product = '미국달러 선물' AND x.series_id = 'usdkrw_close'")
    gap("usd_futures_vs_usdkrw_pct", f"SELECT date, abs(y / x - 1) * 100 AS gap FROM ({usd})", USD_FUT_GAP_PCT)
    gap("usdkrw_two_sources_pct",
        f"SELECT date, abs(y / x - 1) * 100 AS gap FROM ({_series_pair('usdkrw_close', 'usdkrw_ovs')})", USDKRW_GAP_PCT)
    gap("k200_basis_abs_pct", "SELECT date, abs(value) AS gap FROM _m_now WHERE series_id = 'k200_basis_pct'",
        BASIS_MAX_PCT)

    # 하루 변화는 같은 종목 안에서만 잰다 — 근월이 바뀌는 날의 값 차이는 변화가 아니다
    ktb = """SELECT f.date, f.settle - f.prev AS x, k.value - k.prev AS y FROM
        (SELECT date, CAST(settle AS DOUBLE) AS settle, CAST(lag(settle) OVER (PARTITION BY contract_code ORDER BY date)
                AS DOUBLE) AS prev FROM _m_near WHERE product = '3년국채 선물') f
        JOIN (SELECT date, value, lag(value) OVER (ORDER BY date) AS prev FROM _m_now WHERE series_id = 'ktb3y') k
        USING (date) WHERE f.prev IS NOT NULL AND k.prev IS NOT NULL"""
    for name, sql, ok in (("vkospi_atm_iv_corr", iv, lambda r: r >= IV_CORR_MIN),
                          ("ktb3y_futures_change_corr", ktb, lambda r: r <= KTB3_CORR_MAX)):
        n, r = _corr(ctx, sql)
        metrics[name] = {"n": n, "corr": r}
        if n >= CORR_DAYS and (r is None or not ok(r)):
            warns.append(name)

    stale = "CASE freq " + " ".join(f"WHEN '{f}' THEN {d}" for f, d in STALE_DAYS.items()) + " END"
    opened = ", ".join(_lit(s.series_id) for s in OPEN_SERIES)
    lists = {
        "stuck_series": f"""
            SELECT series_id FROM (SELECT n.series_id, n.value FROM _m_now n JOIN _macro_series d USING (series_id)
                                   WHERE n.freq = 'D' AND NOT d.sticky AND d.kind <> 'spread'
                                   QUALIFY row_number() OVER (PARTITION BY series_id ORDER BY date DESC) <= {STUCK_ROWS})
            GROUP BY 1 HAVING count(*) = {STUCK_ROWS} AND count(DISTINCT value) = 1 ORDER BY 1""",
        "starts_late": """
            SELECT d.series_id FROM _macro_series d JOIN (SELECT series_id, min(date) AS first FROM _m_now GROUP BY 1)
            USING (series_id) WHERE strftime(first, '%Y-%m') > d.start_month ORDER BY 1""",
        # 틀린 값으로 선언한 날에 다른 값이 들어 있다 — 표시가 틀렸거나 원천이 고쳤다. 고친 것이면 목록에서 그 줄을 지운다
        "wrong_value_unmatched": f"""
            SELECT DISTINCT series_id || ' ' || date FROM {_q(ctx.out_view)} SEMI JOIN _macro_wrong USING (series_id, date)
            ORDER BY 1""",
        "session_without_krx": """
            SELECT CAST(date AS VARCHAR) FROM _m_recent
            WHERE date NOT IN (SELECT date FROM stg_macro_drv_index_daily) ORDER BY 1""",
        "krx_on_holiday": """
            SELECT DISTINCT CAST(date AS VARCHAR) FROM stg_macro_drv_index_daily
            WHERE date BETWEEN (SELECT min(date) FROM _m_recent) AND (SELECT max(date) FROM _m_recent)
              AND date NOT IN (SELECT date FROM trading_calendar) ORDER BY 1""",
        "jumps": f"""
            SELECT series_id || ' ' || date FROM (
                SELECT series_id, date, d.jump, abs(CASE WHEN d.jump = 'rate' THEN value - prev
                                                         ELSE (value / prev - 1) * 100 END) AS chg
                FROM (SELECT *, lag(value) OVER (PARTITION BY series_id ORDER BY date) AS prev FROM _m_now)
                JOIN _macro_series d USING (series_id) WHERE d.jump IS NOT NULL)
            WHERE date >= (SELECT min(date) FROM _m_recent)
              AND chg > CASE jump {' '.join(f"WHEN '{k}' THEN {x}" for k, x in JUMP_LIMITS.items())} END ORDER BY 1""",
        # 원천마다 '값이 살아 있는 계열' 수를 최근 두 거래일에서 견준다
        "fewer_series": f"""
            WITH s AS (SELECT date, row_number() OVER (ORDER BY date DESC) AS k FROM _m_recent),
            a AS (SELECT s.k, o.source, o.series_id, o.freq, s.date - max(o.available_date) AS age
                  FROM s JOIN {_q(ctx.out_view)} o ON o.available_date <= s.date WHERE s.k <= 2
                  GROUP BY s.k, s.date, o.source, o.series_id, o.freq),
            c AS (SELECT source, count(*) FILTER (WHERE k = 1) AS now, count(*) FILTER (WHERE k = 2) AS before FROM a
                  WHERE age <= {stale} GROUP BY 1)
            SELECT source || ' ' || before || '→' || now FROM c WHERE now < before ORDER BY 1""",
        # 여는 계열인데 마지막 거래일에 뷰가 빈 값인 것 — 살아날 때까지 날마다 알린다. 아직 보인 적 없는 계열은 세지 않는다
        "blank_series": f"""
            WITH e AS (SELECT o.series_id, o.freq, o.date, o.available_date, s.day FROM {_q(ctx.out_view)} o
                       JOIN (SELECT max(date) AS day FROM _m_recent) s ON o.available_date <= s.day
                       WHERE o.series_id IN ({opened}))
            SELECT series_id FROM (FROM e QUALIFY date = max(date) OVER (PARTITION BY series_id))
            GROUP BY series_id, freq, day HAVING day - max(available_date) > {stale} ORDER BY 1""",
    }
    for name, sql in lists.items():
        found = [str(r[0]) for r in _rows(ctx, sql)]
        metrics[name] = found
        if found:
            warns.append(f"{name}={found[:5]}" + (f" 외 {len(found) - 5}" if len(found) > 5 else ""))
    metrics["n_wrong_value_unmatched"] = len(cast("list[str]", metrics["wrong_value_unmatched"]))
    if warns:
        return GateResult("EG_macro_alert", GateStatus.PASS, "warn: " + " · ".join(warns), {**metrics, "warn": True})
    return GateResult("EG_macro_alert", GateStatus.PASS, "알릴 것 없음", metrics)


eg_macro_alert.gate_name = "EG_macro_alert"     # type: ignore[attr-defined]

_SEEN = ("fetched_at_utc", "is_backfill")

MACRO_SERIES = register(EquityTable(
    name="macro_series",
    grain=("series_id", "date", "available_date"),
    columns={"series_id": "VARCHAR", "date": "DATE", "available_date": "DATE", "value": "DOUBLE", "unit": "VARCHAR",
             "source": "VARCHAR", "freq": "VARCHAR", "value_basis": "VARCHAR", "fetched_at_utc": "VARCHAR",
             "is_backfill": "BOOLEAN", "available_basis": "VARCHAR"},
    inputs=("stg_macro_fut_daily", "stg_macro_opt_daily", "stg_macro_drv_index_daily", "stg_macro_ecos",
            "stg_macro_kis_ovs", "stg_macro_ingest", "trading_calendar"),
    partition_class="whole",
    partition_key_expr=None,
    available_rule=("derived: 규칙의 날(기간 끝 + offset_days)과 처음 받은 한국 날짜에서 정한다 — 모듈 머리말 ①~④. "
                    "measured = 받은 날, convention = 규칙의 날, derived = 금리 차(두 계열 중 늦은 쪽)"),
    # 계산 계열(calc · spread)은 원천 행과 한 대 한이 아니라 등식에서 뺀다
    eg1_lhs_sql="""SELECT count(*) FROM (SELECT DISTINCT series_id, date FROM "out_pq"
                   SEMI JOIN (SELECT series_id FROM _macro_series WHERE kind IN ('index', 'series')) USING (series_id))""",
    eg1_rhs_sql="""SELECT (SELECT count(*) FROM (SELECT DISTINCT index_name, date FROM stg_macro_drv_index_daily
                           SEMI JOIN (SELECT item AS index_name FROM _macro_series WHERE kind = 'index') USING (index_name)
                           WHERE close IS NOT NULL))
                        + (SELECT count(*) FROM (SELECT DISTINCT series, period FROM stg_macro_ecos
                           SEMI JOIN (SELECT log_series AS series FROM _macro_series WHERE source = 'ecos') USING (series)
                           WHERE value IS NOT NULL))
                        + (SELECT count(*) FROM (SELECT DISTINCT series, date FROM stg_macro_kis_ovs
                           SEMI JOIN (SELECT log_series AS series FROM _macro_series WHERE source = 'kis_ovs') USING (series)
                           WHERE close IS NOT NULL))""",
    sql_path=SQL_DIR / "macro_series.sql",
    input_columns={
        "stg_macro_fut_daily": ("date", "contract_code", "contract_name", "product", "session", "settle", "spot",
                                "open_interest", *_SEEN),
        "stg_macro_opt_daily": ("date", "contract_name", "product", "option_type", "session", "volume", "open_interest",
                                "implied_vol", *_SEEN),
        "stg_macro_drv_index_daily": ("date", "index_name", "close", *_SEEN),
        "stg_macro_ecos": ("series", "period", "period_end", "value", "unit_name", *_SEEN),
        "stg_macro_kis_ovs": ("series", "date", "close", *_SEEN),
        "stg_macro_ingest": ("source", "series", "req_from", "req_to", "status", "n_rows", *_SEEN),
        "trading_calendar": ("date",)},
    available_basis=("measured", "convention", "derived"),
    content_date_column="date",
    reject_reasons=REJECT_REASONS,
    waiting_reasons=("intraday", "after_close"),
    extra_gates=(eg3_macro_series, eg_macro_alert),
    # `dataset_profile`(S19)에 올리지 않는다 — 이 표가 없는 equity 루트에서 S19 가 죽고, 필드의 랙 · 단위는 `SERIES` 가 정본이다
    field_profiles=(),
    declarations=declare,
))

TABLES: tuple[EquityTable, ...] = (MACRO_SERIES,)

__all__ = ["JUMP_LIMITS", "MACRO_SERIES", "OPEN_SERIES", "RECENT_SESSIONS", "REJECT_REASONS", "SERIES", "STALE_DAYS",
           "TABLES", "WRONG_VALUES", "Access", "Rule", "Series", "WrongValue"]
