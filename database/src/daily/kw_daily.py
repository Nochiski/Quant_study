"""키움 일일 증분 러너 — `--fetch`(06:00 체인) / `--merge`(08:10 체인). 플랜 Task 1.3 · R5.

백필(`backfill_kw.py`)은 동결이므로 TR 스펙 4개를 이 파일에 복사했다(출처는 각 항목 주석).
그쪽 모듈은 import 시점에 `TOK = A._kw_token()` 으로 실토큰을 발급하므로 import 재사용이 불가능하다.
`ingest_shard` 는 읽지도 쓰지도 않는다 — 백필의 재개 상태를 증분이 오염시키면 과거 구간 복구가 막힌다.

두 단계로 나뉜 이유(R1): 키움 4 TR 은 06:00 에 T-1 이 이미 차 있지만 대조 상대인 KRX 는 T+1 08:00
공표다. 그래서 06:00 에는 콜만 하고 `_kw_incoming_<tr>` 에 세워둔 뒤 오염 게이트 (b) 만 판정하고,
KRX 가 도착한 08:10 에 크로스소스 (c) 를 통과한 것만 원장에 머지한다 (d).

저녁 슬롯(18:05)은 예외다 — `--fetch --commit`(결정 V2-1)은 그날 확정된 투자자·공매도(ka10060·ka10014)를
KRX 대조 없이 곧장 원장에 넣는다. KRX 는 T+1 08:00 공표라 그날 저녁엔 대조 상대가 아예 없고, 그 이틀치
지연이 당일 저녁 스코어링을 막기 때문이다. 오염 게이트 (b) 는 그대로 통과 조건이다.

응답이 역방향(최신→과거)이라 1콜이 캡만큼(ka10014 372 · ka10060 100 · ka20068 100 · ka10008 50)
과거를 함께 준다. 그래서 갭이 며칠이든 **1회 실행 = 유니버스 × 4콜**이다.

06:00 보강(`--cover`, T-13 · H1-5)은 저녁 직행이 실패한 날의 방어선이다 — 원장 본 표의 `dt=D` 커버리지를
저녁 직행 게이트와 같은 술어(`judge_coverage`)로 재고, 미달인 TR 만 저녁과 같은 `--fetch --commit` 경로로
한 번 다시 받은 뒤 다시 잰다. 그래도 미달이면 rc 2(06:00 체인이 crit 으로 올린다).

종료코드(플랜 §4 공통 규약): 0 성공 / 2 게이트·토큰 실패 / 3 시각·대기 제약.
`--dry-run` 은 콜은 하되(`--limit` 만큼) 원장·incoming·`daily_run.db`·유니버스 상태에 쓰지 않는다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import math
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum
from types import ModuleType

from daily import calendar as trading_calendar
from daily import runlog, universe

KST = dt.timezone(dt.timedelta(hours=9))
RATE_PER_SEC = 4.4          # TR 당. 실측 상한 5.0 아래(backfill_kw.py:27). api.kiwoom 이 콜당 0.25s 쉰다
BACKOFF_SEC = 0.5           # 429 복구 실측 419~759ms(backfill_kw.py:28)
MAX_RETRY = 4
STALE_PCT_MAX = 30.0        # 오염 게이트 (b). 실측 정상일 9.7% / 오염일 99.0% (findings A §3-2)
# 저녁 직행(--commit) 전용 결손 게이트 (DEFECT-A01). 아침 경로는 08:10 KRX 대조가 판정하므로 적용하지 않는다.
# 06:00 보강 판정(--cover, T-13)도 이 값을 원장에 그대로 물린다 — 08:10 확정 체인의 필수 검사
# `kiwoom.ka10060.rows`(ledger_health, rows / requested ≥ 0.98, 2026-09-09 서버 실측 기대치)와 같은 하한이어야
# 06:00 에 충분하다고 본 날 08:10 이 그 검사에서 막히지 않는다. 바꾸면 ledger_health 의 하한도 같이 본다.
COMMIT_MIN_RATIO = 0.98     # dt=D 를 받은 종목 / 요청 종목. ledger_health 의 kiwoom.*.rows 하한과 같은 값
# 종목축이 요청 유니버스인 TR 만 위 비율로 잰다. ka10014(공매도)는 아니다 — 서버 실측 09-16~09-18
# 2,129~2,273 / 2,651(80~86%). 그래서 ledger_health 의 `kiwoom.ka10014.trend` 와 같은 술어로
# **자기 최근 20세션 평균**과 견준다.
COMMIT_UNIVERSE_TRS = frozenset({"ka10008", "ka10060", "ka20068"})
COMMIT_TREND_MIN_RATIO = 0.80
COMMIT_TREND_SESSIONS = 20
COMMIT_ERROR_FLOOR = 5      # 산발 실패(폐지 직전 종목 등)까지 막지는 않는다
COMMIT_ERROR_RATE = 0.005   # 그 위로는 콜 수의 0.5%
GRACE_DAYS = 5              # 유니버스 유예(R5)
INCOMING_PREFIX = "_kw_incoming_"
# 요청 창 안에서 0 부터 다시 세는 누적값 — 같은 dt 라도 창이 움직이면 값이 달라진다(STAGE_SPEC §2 ka10014
# 실측: 372행 창 경계마다 재시작, 프로브 09-11 00:05 자정 창 이동으로 변경). 원천 정정이 아니므로
# 머지의 `changed` 비교에서 뺀다. 원장에는 원문 그대로 남고 stage 가 `_valid` 로 다룬다.
WINDOW_RELATIVE_COLS: frozenset[str] = frozenset({"ovr_shrts_qty"})
# 원천이 필드를 옮긴 TR — TR → (새 필드, 옛 자리 필드). 원장 행의 새 필드가 NULL 이면(옮기기 전 첫 관측) 그 행의 두
# 열은 뜻이 달라 머지의 `changed` 비교에서 뺀다. ka10060 10-22 저녁: 거래량이 acc_trde_prica → acc_trde_qty 로 옮기고
# acc_trde_prica 는 거래대금(백만원) — 다시 받은 과거 행이 매일 약 25만 건 '정정'으로 찍혔다. 읽는 쪽 규칙은
# stage `rules_kiwoom` volume_shr(fallback_src)
FIELD_MOVES: dict[str, tuple[str, str]] = {"ka10060": ("acc_trde_qty", "acc_trde_prica")}
FETCH_SOURCE = "kiwoom_fetch"
MERGE_SOURCE = "kiwoom_merge"
COVER_SOURCE = "kiwoom_cover"   # 06:00 보강 판정(T-13) — 다시 받은 fetch 자체는 FETCH_SOURCE 에 따로 남는다
_META_COLS = ("ticker", "src_api", "collected_at", "fetched_at")
# 매일 받기 기록(N-109) - 종목마다 "물어봤고 무엇이 왔다"를 한 줄 남긴다. 나중에 공매도 0 과 빈칸을 가르는 근거라
# 공매도만 적는다(대차 · 수급 · 외국인 보유는 적어도 더 풀리는 칸이 없다). 백필 재개 상태(ingest_shard)와는 따로 둔다.
CALL_LOG_TABLE = "kw_daily_call"
CALL_LOG_TRS = frozenset({"ka10014"})


# ── TR 정의 (출처: backfill_kw.py:34-60 의 TRS. 백필 동결이라 복사한다) ─────────────
@dataclass(frozen=True)
class TrSpec:
    """1콜에 필요한 것 전부. `body(ticker, floor, end_dt)` 는 백필과 동일한 요청 본문을 만든다."""

    api_id: str
    url: str
    table: str
    rows_key: str | None        # None 이면 응답의 첫 list 값
    cap: int                    # 콜당 최대 행수(실측)
    floor: str                  # 요청 하한. 1콜이면 cap 이 실질 상한이라 최댓값 커버용으로만 쓴다
    cols: tuple[str, ...] | None  # None 이면 첫 응답에서 추론(ka10060)
    body: Callable[[str, str, str], dict[str, str]]


TRS: dict[str, TrSpec] = {
    "ka10014": TrSpec(
        api_id="ka10014", url="/api/dostk/shsa", table="ka10014_short_selling",
        # 응답 리스트 키는 `shrts_trnsn` 실측(probe_kw_timing.py:25). backfill_kw.py:36 은 "shrts" 로
        # 적혀 있으나 extract() 가 첫 list 로 폴백해 우연히 동작한 것이다.
        rows_key="shrts_trnsn", cap=372, floor="20080623",
        cols=("dt", "close_pric", "pred_pre_sig", "pred_pre", "flu_rt", "trde_qty",
              "shrts_qty", "ovr_shrts_qty", "trde_wght", "shrts_trde_prica", "shrts_avg_pric"),
        body=lambda tk, s, e: {"stk_cd": tk, "tm_tp": "1", "strt_dt": s, "end_dt": e}),
    "ka20068": TrSpec(
        api_id="ka20068", url="/api/dostk/slb", table="ka20068_lending_balance",
        rows_key=None, cap=100, floor="20110725",
        cols=("dt", "dbrt_trde_cntrcnt", "dbrt_trde_rpy", "dbrt_trde_irds", "rmnd", "remn_amt"),
        body=lambda tk, s, e: {"stk_cd": tk, "strt_dt": s, "end_dt": e, "all_tp": "0"}),
    "ka10060": TrSpec(
        api_id="ka10060", url="/api/dostk/chart", table="ka10060_investor_flows",
        rows_key=None, cap=100, floor="20100101", cols=None,
        # dt 는 조회 "종료일" 이다 — 구간이 아니라 끝점만 받는다
        body=lambda tk, s, e: {"dt": e, "stk_cd": tk, "amt_qty_tp": "1", "trde_tp": "0",
                               "unit_tp": "1000"}),
    "ka10008": TrSpec(
        api_id="ka10008", url="/api/dostk/frgnistt", table="ka10008_foreign_holdings",
        rows_key="stk_frgnr", cap=50, floor="20091101",
        cols=("dt", "close_pric", "pred_pre", "trde_qty", "chg_qty", "poss_stkcnt", "wght",
              "gain_pos_stkcnt", "frgnr_limit", "frgnr_limit_irds", "limit_exh_rt"),
        # 날짜 파라미터가 없다 — 호출 시점 최신 50영업일이 온다. 그래서 dt > D 행이 섞이고(머지에서 버림)
        # 장중에 돌리면 그날 행이 전일 잔고 복사본으로 온다(오염 게이트 (b) 가 잡는다).
        body=lambda tk, s, e: {"stk_cd": tk}),
}

# ka10060 투자자별 순매수 13주체(응답 열 이름, 키움 원장 열 순서) — 장 마감 수집(`daily.postclose`)과
# 프로브(`probe_postclose`)가 같이 쓴다
FLOW_KEYS = ("ind_invsr", "frgnr_invsr", "orgn", "fnnc_invt", "insrnc", "invtrt", "etc_fnnc",
             "bank", "penfnd_etc", "samo_fund", "natn", "etc_corp", "natfor")
# ka10060 응답 칸 18개 - 장 마감 수집(`daily.postclose`)과 합친 수급 받기(`kiwoom_unified`, N-130)가 같이 쓴다
KA10060_COLS = ("dt", "cur_prc", "pred_pre", "acc_trde_prica", "acc_trde_qty", *FLOW_KEYS)


def ka10060_base_price_sql(close: str, pred_pre: str) -> str:
    """ka10060 그날 기준가(SQL 식) = |cur_prc| − pred_pre — 조사 I-1: KRX `base_price_krw` 와 사건일
    4,219/4,219 · 표본 19,082/19,082 일치. `close` 는 부호를 뗀 종가(stage `close_krw`), `pred_pre` 는 부호를
    지킨 전일대비(`pred_pre_krw`). 하나라도 NULL 이면 NULL 이다. T-6 술어(아래)와 compat 장 마감 판 T 단계
    (QL-E T-41)가 같이 쓴다(P4)."""
    return f"({close} - {pred_pre})"


def ka10060_base_price_differs_sql(close: str, pred_pre: str, prev_close: str) -> str:
    """컷오버 T-6 첫 조건 — ka10060 그날 기준가가 직전 KRX 종가와 다른가(SQL 불리언 식).

    기준가는 `ka10060_base_price_sql`. 다르면 그날 기업행위·기준가 변경이다. 인자는 SQL 식이다 — `close` 는
    부호를 뗀 종가(stage `close_krw`), `pred_pre` 는 부호를 지킨 전일대비(`pred_pre_krw`), `prev_close` 는
    직전 KRX 종가. 셋 중 하나라도 없거나 직전 종가가 0 이하면 판정 불가 = 다르다(참)로 닫는다(P1 —
    3치 논리로 NULL 이 새면 `NOT` 거름망을 통과한다). compat 장 마감 T 행(QL-D)과 fi T 행(PR-5)이
    같이 쓴다.
    """
    return (f"({close} IS NULL OR {pred_pre} IS NULL OR {prev_close} IS NULL "
            f"OR {prev_close} <= 0 OR {ka10060_base_price_sql(close, pred_pre)} <> {prev_close})")


def ka10060_postclose_price_usable_sql(price_valid: str, close: str, volume: str) -> str:
    """장 마감 원장(`postclose.db`) ka10060 행의 가격을 T 가격으로 쓸 수 있는가(SQL 불리언 식).

    16:00 KST 전 응답(`price_valid` 참 — 그 뒤 응답은 가격이 애프터마켓 값, N-35 ①) · 종가 > 0 · 거래량
    있음. 하나라도 아니면 그 행의 가격은 쓰지 않는다(수급은 따로 — price_valid 와 무관하다). 인자는 SQL
    식이다 — `price_valid` 는 BOOLEAN(stage `price_valid`), `close` 는 부호를 뗀 종가(`close_krw`),
    `volume` 은 거래량(`volume_shr`). fi 장 마감 판 T 가격 행(PR-5)과 compat T 행의 ① postclose 선택
    (QL-D)이 같이 쓴다(P4).
    """
    return f"({price_valid} IS TRUE AND {close} > 0 AND {volume} IS NOT NULL)"


def pick_rows(api_id: str, rows: Sequence[Mapping[str, object]],
              target: str) -> list[dict[str, object]]:
    """저장할 행만 — 일별 TR 은 target 날짜 행(ka10060 `dt` · ka10086 `date`), 묶음 TR 은 전부."""
    if api_id == "ka10060":
        return [dict(r) for r in rows if str(r.get("dt")) == target]
    if api_id == "ka10086":          # 프로브 전용(`probe_postclose`) — 운영 수집기는 ka10086 을 부르지 않는다
        return [dict(r) for r in rows if str(r.get("date")) == target]
    return [dict(r) for r in rows]

GATE_TR = "ka10008"          # 오염·크로스소스 게이트의 판정 대상

# 키움 오류코드표 분류(backfill_kw.py:108-112)
_RATE_CODES = frozenset({"1700", "1701", "1702"})
_NODATA_CODES = frozenset({"1901", "1902", "1903"})       # 종목정보 없음 — 폐지종목 등, 정상
_TOKEN_CODES = frozenset({"8005", "8001"})
_CODE_RE = re.compile(r"\[(\d{4})[:\]]")


# ── 결과 값 타입 (python.md: 성공/실패는 위치형 튜플이 아니라 Result) ──────────────
class CallStatus(Enum):
    OK = "ok"
    NODATA = "nodata"
    TOKEN = "token"
    ERROR = "error"


@dataclass(frozen=True)
class CallOutcome:
    status: CallStatus
    rows: list[dict[str, object]]
    code: str | None
    detail: str


@dataclass(frozen=True)
class CallRecord:
    """매일 받기 기록 한 줄(N-109). `status` 는 ok(줄 있음) · empty(성공, 0줄) · nodata(종목 없음) · error."""

    api_id: str
    ticker: str
    req_end: str
    collected_at: str           # 그 응답으로 넣은 원장 줄의 `collected_at` 과 같은 값
    status: str
    n_rows: int
    first_dt: str | None
    last_dt: str | None
    code: str | None


def call_record(spec: TrSpec, ticker: str, req_end: str, stamp: str, out: CallOutcome) -> CallRecord:
    """콜 하나의 결과를 기록 한 줄로. 토큰 실패는 실행 전체가 멈추므로 여기 오지 않는다."""
    if out.status is CallStatus.OK:
        status = "ok" if out.rows else "empty"
    else:
        status = out.status.value
    dts = sorted(str(r["dt"]) for r in out.rows if r.get("dt") is not None)
    return CallRecord(spec.api_id, ticker, req_end, stamp, status, len(out.rows),
                      dts[0] if dts else None, dts[-1] if dts else None, out.code)


@dataclass(frozen=True)
class TrFetch:
    """TR 하나의 fetch 결과. `holdings_*` 는 ka10008 에서만 채워진다(오염 게이트 입력).
    `calls` 는 `CALL_LOG_TRS` 에서만 채워진다(매일 받기 기록, N-109)."""

    api_id: str
    n_calls: int
    n_rows: int
    n_nodata: int
    n_error: int
    token_failed: bool
    detail: str
    holdings_d: dict[str, str] = field(default_factory=dict)
    holdings_prev: dict[str, str] = field(default_factory=dict)
    calls: tuple[CallRecord, ...] = ()


@dataclass(frozen=True)
class StaleGate:
    """오염 게이트 (b) — `dt=D` 의 `poss_stkcnt` 가 `D-1` 과 같은 종목 비율."""

    n_compared: int
    n_stale: int
    basis: str                  # 'ledger' | 'incoming' | 'none'

    @property
    def pct(self) -> float | None:
        return None if self.n_compared == 0 else round(100.0 * self.n_stale / self.n_compared, 1)

    @property
    def passed(self) -> bool:
        pct = self.pct
        return True if pct is None else pct <= STALE_PCT_MAX


class FetchStatus(Enum):
    OK = "ok"
    GATE_FAILED = "gate_failed"
    COVERAGE_FAILED = "coverage_failed"      # 저녁 직행 결손·오류(A01)
    TOKEN_FAILED = "token_failed"
    TOO_EARLY = "too_early"


@dataclass(frozen=True)
class FetchResult:
    status: FetchStatus
    date: str
    n_universe: int
    n_calls: int
    n_rows: int
    gate: StaleGate
    detail: str
    calls: tuple[CallRecord, ...] = ()      # 통과한 실행에서만 싣는다 - 원장에 넣은 뒤 기록으로 쓴다(N-109)

    @property
    def ok(self) -> bool:
        return self.status is FetchStatus.OK


@dataclass(frozen=True)
class TrCoverage:
    """TR 하나의 `dt=D` 커버리지 판정 — 저녁 직행 게이트(incoming)와 06:00 보강 판정(원장, T-13)이 같이 쓴다.

    `base` 가 0 이면 기준선이 없어 판정하지 않는다(`short` 거짓, `basis='none'` 으로 남긴다).
    """

    api_id: str
    got: int                    # dt=D 를 받은 요청 종목 수
    base: float                 # 분모 — 요청 종목 수('universe') 또는 자기 최근 세션 평균('avg20')
    min_ratio: float
    basis: str                  # 'universe' | 'avg20' | 'none'

    @property
    def ratio(self) -> float | None:
        return None if self.base <= 0 else self.got / self.base

    @property
    def short(self) -> bool:
        ratio = self.ratio
        return ratio is not None and ratio < self.min_ratio

    def text(self) -> str:
        """로그·런 로그 한 토막 — 예: `ka10060 2167/2654(universe) 0.8165<0.98`."""
        head = f"{self.api_id} {self.got}/{self.base:.0f}({self.basis})"
        ratio = self.ratio
        if ratio is None:
            return f"{head} 판정 불가(기준선 없음)"
        return f"{head} {ratio:.4f}{'<' if self.short else '≥'}{self.min_ratio}"


@dataclass(frozen=True)
class Quote:
    """대조용 종가·거래량. 파싱 실패는 None 으로 남기고 불일치로 센다(조용한 통과 금지)."""

    close_krw: int | None
    volume: int | None


@dataclass(frozen=True)
class CrossCheck:
    """크로스소스 게이트 (c) — KRX 원장 ↔ 키움 incoming."""

    n_matched: int
    n_same_close: int
    n_same_vol: int
    samples: tuple[str, ...] = ()      # 불일치 예시(최대 5)

    @property
    def passed(self) -> bool:
        # 거래량만 판정한다. 종가는 2026-09-14 KRX 애프터마켓(16:00~20:00) 뒤 키움 `close_pric` 가 장후
        # 마지막 체결가라 KRX 공식 종가(15:30)와 다른 것이 정상이다(09-14 실측 2,135/2,649 불일치, 거래량은
        # 2,649/2,649 일치). `n_same_close` 는 기록만 남긴다(결정 11).
        return self.n_matched > 0 and self.n_same_vol == self.n_matched


@dataclass(frozen=True)
class TrMerge:
    api_id: str
    n_merged: int              # incoming 중 dt <= D 인 행(머지 대상)
    n_dropped_future: int
    n_new: int = 0             # 원장에 없던 (ticker, dt) — 실제 삽입
    n_changed: int = 0         # 원장에 이미 있고 값이 다른 행 — 덮어쓰지 않고 센다(사용자 결정 09-10)


class MergeStatus(Enum):
    OK = "ok"
    NO_INCOMING = "no_incoming"
    CROSS_SOURCE_FAILED = "cross_source_failed"
    KRX_PENDING = "krx_pending"
    TOO_EARLY = "too_early"


@dataclass(frozen=True)
class CommitResult:
    """저녁 직행 머지 결과(결정 V2-1) — KRX 대조 없이 넣은 TR 별 집계."""

    merged: tuple[TrMerge, ...]

    @property
    def n_new(self) -> int:
        return sum(m.n_new for m in self.merged)

    @property
    def n_changed(self) -> int:
        return sum(m.n_changed for m in self.merged)

    @property
    def detail(self) -> str:
        return (f"commit=1 new={self.n_new} changed={self.n_changed} "
                f"per_tr={[(m.api_id, m.n_merged, m.n_new, m.n_changed) for m in self.merged]}")


@dataclass(frozen=True)
class MergeResult:
    status: MergeStatus
    date: str
    cross: CrossCheck
    merged: tuple[TrMerge, ...]
    detail: str

    @property
    def n_rows(self) -> int:
        return sum(m.n_merged for m in self.merged)

    @property
    def n_dropped_future(self) -> int:
        return sum(m.n_dropped_future for m in self.merged)

    @property
    def ok(self) -> bool:
        return self.status is MergeStatus.OK


# ── 저수준 헬퍼 ────────────────────────────────────────────────────────────────
def _now_utc() -> str:
    """원장 `collected_at` 형식 — 서버 TZ=UTC 의 기존 값과 같은 모양(`2026-08-24T00:19:33`)."""
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S")


def _text(v: object) -> str | None:
    return None if v is None else str(v)


def _to_int(v: object) -> int | None:
    """'1,234' / '+1234' / '-70000' → int. 실패는 None(불일치로 집계되어 게이트가 큰 소리로 막는다)."""
    s = str(v).replace(",", "").replace("+", "").strip()
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        try:                       # '70000.0' 같은 실수 표기 방어
            return int(float(s))
        except ValueError:
            return None


def _rows(payload: Mapping[str, object], key: str | None) -> list[dict[str, object]]:
    """응답에서 행 리스트를 꺼낸다. 키가 없거나 list 가 아니면 첫 list 값(probe_kw_timing._rows 규칙)."""
    if key is not None:
        named = payload.get(key)
        if isinstance(named, list):
            return [r for r in named if isinstance(r, dict)]
    for v in payload.values():
        if isinstance(v, list):
            return [r for r in v if isinstance(r, dict)]
    return []


def _table_exists(con: sqlite3.Connection, table: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                       (table,)).fetchone() is not None


def _columns(con: sqlite3.Connection, table: str) -> list[str]:
    return [str(r[1]) for r in con.execute(f'PRAGMA table_info("{table}")')]


def ensure_table(con: sqlite3.Connection, table: str, cols: Sequence[str],
                 extra: Sequence[str] = ()) -> None:
    """`ticker + cols + src_api + collected_at + extra` 스키마를 보장한다(전 컬럼 TEXT, PK (ticker, dt)).

    백필과 같은 규약(`backfill_kw.ensure_table`) — 응답에 새 필드가 나오면 컬럼을 덧붙인다.
    첫 응답으로 컬럼셋을 고정하면 과거에만 있는 필드가 조용히 버려진다.
    """
    if "dt" not in cols:
        raise ValueError(f"kiwoom table needs a dt column for PK (ticker, dt): "
                         f"table={table} cols={list(cols)}")
    tail = [*cols, "src_api", "collected_at", *extra]
    if not _table_exists(con, table):
        ddl = ",\n  ".join(f'"{c}" TEXT' for c in tail)
        con.execute(f'CREATE TABLE "{table}" (\n  "ticker" TEXT NOT NULL,\n  {ddl},\n'
                    '  PRIMARY KEY ("ticker", "dt")\n)')
    have = set(_columns(con, table))
    for c in tail:
        if c not in have:
            con.execute(f'ALTER TABLE "{table}" ADD COLUMN "{c}" TEXT')
    con.commit()


def insert_rows(con: sqlite3.Connection, table: str, cols: Sequence[str], ticker: str,
                rows: Iterable[Mapping[str, object]], api_id: str, stamp: str,
                extra: Mapping[str, str] | None = None) -> int:
    """응답 행을 그대로 적재한다(전 컬럼 TEXT, `INSERT OR REPLACE` — PK 로 과거 정정이 자연 반영)."""
    ex = dict(extra or {})
    names = ["ticker", *cols, "src_api", "collected_at", *ex]
    quoted = ",".join(f'"{n}"' for n in names)
    holes = ",".join("?" * len(names))
    payload = [[ticker, *[_text(r.get(c)) for c in cols], api_id, stamp, *ex.values()]
               for r in rows]
    con.executemany(f'INSERT OR REPLACE INTO "{table}" ({quoted}) VALUES ({holes})', payload)
    return len(payload)


def _kiwoom_module() -> ModuleType:
    """`api` 는 import 시점에 .env 를 읽는다 — merge 경로에서는 로드하지 않는다(probe_kw_timing 과 동일)."""
    import api
    return api


def call_tr(client: ModuleType, spec: TrSpec, ticker: str, end_dt: str) -> CallOutcome:
    """종목 1개에 TR 1콜. 유량 코드만 백오프 재시도하고, 나머지는 사유를 담아 돌려준다.

    8005(토큰 무효)는 `api.kiwoom` 이 이미 1회 강제 재발급 후 재시도한다. 여기까지 오면 그 재시도도
    실패한 것이므로 조용히 건너뛰지 않고 TOKEN 으로 올려 실행 전체를 rc 2 로 세운다(플랜 §4).
    """
    body = spec.body(ticker, spec.floor, end_dt)
    last = "no attempt"
    for _ in range(MAX_RETRY):
        try:
            payload, _headers = client.kiwoom(spec.api_id, spec.url, body)
        except ValueError as e:
            # 비JSON 응답(점검 페이지·HTML 오류 — 09-23 21:20 실측 `requests.exceptions.JSONDecodeError`).
            # 종전엔 여기서 예외가 올라가 15분짜리 수집 전체가 rc 1 로 죽고 2,167/2,654 만 남았다. 한 종목의
            # 이상 응답은 재시도 뒤 ERROR 로 세고, 결손은 A01 커버리지 게이트가 판정한다(조용히 넘기지 않는다).
            last = f"non-json response — api={spec.api_id} ticker={ticker} err={type(e).__name__}: {str(e)[:80]}"
            time.sleep(BACKOFF_SEC)
            continue
        except OSError as e:                                   # requests 의 연결·타임아웃 예외는 OSError 계열
            last = f"transport — api={spec.api_id} ticker={ticker} err={type(e).__name__}: {str(e)[:80]}"
            time.sleep(BACKOFF_SEC)
            continue
        if not isinstance(payload, dict):
            last = (f"non-dict response — api={spec.api_id} ticker={ticker} "
                    f"type={type(payload).__name__}")
            time.sleep(BACKOFF_SEC)
            continue
        rc = payload.get("return_code")
        msg = str(payload.get("return_msg", ""))[:120]
        found = _CODE_RE.search(msg)
        code = found.group(1) if found else None
        if rc == 0:
            return CallOutcome(CallStatus.OK, _rows(payload, spec.rows_key), code, "")
        if code in _NODATA_CODES:
            return CallOutcome(CallStatus.NODATA, [], code, msg)
        if code in _TOKEN_CODES:
            return CallOutcome(CallStatus.TOKEN, [], code, msg)
        if code in _RATE_CODES or rc == 5:
            last = f"rate — api={spec.api_id} ticker={ticker} code={code} msg={msg}"
            time.sleep(BACKOFF_SEC)
            continue
        return CallOutcome(CallStatus.ERROR, [], code,
                           f"api={spec.api_id} ticker={ticker} return_code={rc} msg={msg}")
    return CallOutcome(CallStatus.ERROR, [], None,
                       f"exhausted {MAX_RETRY} retries — api={spec.api_id} ticker={ticker} "
                       f"end_dt={end_dt} last={last}")


# ── fetch (06:00 체인) ─────────────────────────────────────────────────────────
def clear_incoming(con: sqlite3.Connection, api_ids: Sequence[str] | None = None) -> None:
    """이번 fetch 가 세울 임시 테이블만 비운다(스키마는 남긴다 — 추론된 컬럼을 잃지 않기 위해).

    `api_ids` 를 주면 그 TR 만 비운다 — 06:00 체인(세 TR)과 08:10 체인(ka10008)이 incoming 을 나눠 세우므로
    한쪽이 다른 쪽을 지우면 안 된다."""
    for api_id in (TRS if api_ids is None else api_ids):
        table = INCOMING_PREFIX + api_id
        if _table_exists(con, table):
            con.execute(f'DELETE FROM "{table}"')
    con.commit()


def fetch_tr(spec: TrSpec, tickers: Sequence[str], *, date: str, prev_date: str, db_path: str,
             client: ModuleType, lock: threading.Lock, dry_run: bool) -> TrFetch:
    """TR 하나를 유니버스 전체에 대해 종목당 1콜씩 돈다. 4 TR 이 각자 이 함수를 스레드로 돌린다."""
    incoming = INCOMING_PREFIX + spec.api_id
    cols: list[str] = list(spec.cols) if spec.cols else []
    ensured: tuple[str, ...] = ()
    gap_sec = 1.0 / RATE_PER_SEC
    stamp = _now_utc()
    n_calls = n_rows = n_nodata = n_error = 0
    token_failed = False
    holdings_d: dict[str, str] = {}
    holdings_prev: dict[str, str] = {}
    errors: list[str] = []
    calls: list[CallRecord] = []
    con = sqlite3.connect(db_path, timeout=60)      # incoming 은 dry_run 에도 쓴다(스크래치)
    try:
        for ticker in tickers:
            started = time.time()
            out = call_tr(client, spec, ticker, date)
            n_calls += 1
            if out.status is CallStatus.TOKEN:
                token_failed = True
                errors.append(f"token code={out.code} ticker={ticker} msg={out.detail}")
                break
            if spec.api_id in CALL_LOG_TRS:
                calls.append(call_record(spec, ticker, date, stamp, out))
            if out.status is CallStatus.ERROR:
                n_error += 1
                if len(errors) < 5:
                    errors.append(out.detail)
                print(f"[kw_daily] 콜 실패 — date={date} {out.detail}", file=sys.stderr)
            elif out.status is CallStatus.NODATA:
                n_nodata += 1
            elif out.rows:
                if spec.api_id == GATE_TR:
                    for row in out.rows:
                        row_dt = str(row.get("dt", ""))
                        if row_dt == date:
                            holdings_d[ticker] = str(row.get("poss_stkcnt", ""))
                        elif row_dt == prev_date:
                            holdings_prev[ticker] = str(row.get("poss_stkcnt", ""))
                cols += [k for k in out.rows[0] if k not in cols]
                if con is None:
                    n_rows += len(out.rows)
                else:
                    with lock:
                        if tuple(cols) != ensured:
                            ensure_table(con, incoming, cols, extra=("fetched_at",))
                            ensured = tuple(cols)
                        n_rows += insert_rows(con, incoming, cols, ticker, out.rows,
                                              spec.api_id, stamp, {"fetched_at": stamp})
                        con.commit()
            time.sleep(max(0.0, gap_sec - (time.time() - started)))
    finally:
        if con is not None:
            con.close()
    return TrFetch(spec.api_id, n_calls, n_rows, n_nodata, n_error, token_failed,
                   "; ".join(errors), holdings_d, holdings_prev, tuple(calls))


def commit_error_max(n_calls: int) -> int:
    """저녁 직행 오류 허용 상한 — `max(5, ceil(0.5% × 콜 수))`. 2,651콜이면 14건."""
    return max(COMMIT_ERROR_FLOOR, math.ceil(COMMIT_ERROR_RATE * n_calls))


def incoming_coverage(db_path: str, api_ids: Sequence[str], date: str) -> dict[str, int]:
    """TR 별 `_kw_incoming_<tr>` 에서 `dt=date` 를 받은 **종목 수**. 테이블이 없으면 0.

    행수가 아니라 종목 수다 — 결손은 "그 종목이 통째로 빠지는" 모양으로 온다(A01 실측 경로).
    """
    out: dict[str, int] = {}
    con = sqlite3.connect(db_path, timeout=60)
    try:
        for api_id in api_ids:
            table = INCOMING_PREFIX + api_id
            if not _table_exists(con, table):
                out[api_id] = 0
                continue
            row = con.execute(
                f'SELECT COUNT(DISTINCT ticker) FROM "{table}" WHERE dt = ?', (date,)).fetchone()
            out[api_id] = 0 if row is None else int(row[0])
    finally:
        con.close()
    return out


def recent_ticker_avg(db_path: str, table: str, date: str,
                      n_sessions: int = COMMIT_TREND_SESSIONS) -> float | None:
    """원장 `table` 의 `dt < date` 최근 n세션 **세션당 종목 수** 평균. 이력이 없으면 None(판정 불가).

    `ledger_health.check_kiwoom` 의 `kiwoom.ka10014.trend` 와 같은 술어다 — 종목축이 요청 유니버스가
    아닌 TR 은 절대 비율로 재면 매일 실패한다(변동 12%, 실측 80~86%).
    """
    con = sqlite3.connect(db_path, timeout=60)
    try:
        if not _table_exists(con, table):
            return None
        row = con.execute(
            f'SELECT AVG(n) FROM (SELECT COUNT(DISTINCT ticker) n FROM "{table}" '
            f'WHERE dt < ? GROUP BY dt ORDER BY dt DESC LIMIT ?)', (date, n_sessions)).fetchone()
    finally:
        con.close()
    return None if row is None or row[0] is None else float(row[0])


def judge_coverage(db_path: str, api_id: str, got: int, n_requested: int, date: str) -> TrCoverage:
    """`dt=date` 커버리지 판정 술어 한 곳 — 저녁 직행 게이트(`fetch(commit=True)`)와 06:00 보강(`--cover`).

    종목축이 요청 유니버스인 TR 은 요청 종목 수 대비 `COMMIT_MIN_RATIO`, 아닌 TR(ka10014)은 원장의 자기
    최근 `COMMIT_TREND_SESSIONS` 세션 평균 대비 `COMMIT_TREND_MIN_RATIO` 다(유니버스 대비면 매일 80%대).
    """
    if api_id in COMMIT_UNIVERSE_TRS:
        return TrCoverage(api_id, got, float(n_requested), COMMIT_MIN_RATIO, "universe")
    avg = recent_ticker_avg(db_path, TRS[api_id].table, date)
    return TrCoverage(api_id, got, avg or 0.0, COMMIT_TREND_MIN_RATIO,
                      f"avg{COMMIT_TREND_SESSIONS}" if avg else "none")


def ledger_coverage(db_path: str, tickers: Sequence[str], date: str,
                    api_ids: Sequence[str]) -> tuple[TrCoverage, ...]:
    """원장 본 표에서 `dt=date` 를 받은 **요청 종목** 수를 TR 별로 재 판정한다(읽기 전용, T-13).

    분자는 요청 유니버스 안의 종목만 센다 — 저녁 직행 게이트가 재는 incoming 과 같은 축이다. 표가 없으면 0.
    """
    want = set(tickers)
    got: dict[str, int] = {}
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        for api_id in api_ids:
            table = TRS[api_id].table
            have = ({str(r[0]) for r in con.execute(f'SELECT DISTINCT ticker FROM "{table}" WHERE dt=?', (date,))}
                    if _table_exists(con, table) else set())
            got[api_id] = len(have & want)
    finally:
        con.close()
    return tuple(judge_coverage(db_path, a, got[a], len(tickers), date) for a in api_ids)


def stale_gate(db_path: str, prev_date: str, holdings_d: Mapping[str, str],
               holdings_prev: Mapping[str, str]) -> StaleGate:
    """오염 게이트 (b). 비교 기준은 원장 `dt=D-1`, 원장에 그 날이 없으면 같은 응답의 `D-1` 행.

    (첫 실행·갭 직후엔 원장에 D-1 이 없다. 그 경우에도 판정을 포기하지 않도록 응답 자체의 D-1 을 쓴다 —
    "D 가 D-1 의 복사본인가" 라는 질문은 어느 쪽 기준으로도 같은 답을 준다. 어느 기준을 썼는지는
    `basis` 에 남는다.)
    """
    prev: dict[str, str] = {}
    con = sqlite3.connect(db_path)
    try:
        if _table_exists(con, TRS[GATE_TR].table):
            prev = {str(t): str(p) for t, p in con.execute(
                f'SELECT ticker, poss_stkcnt FROM "{TRS[GATE_TR].table}" WHERE dt=?', (prev_date,))}
    finally:
        con.close()
    basis = "ledger" if prev else ""
    if not prev:
        prev = dict(holdings_prev)
        basis = "incoming" if prev else ""
    common = [t for t in holdings_d if t in prev]
    n_stale = sum(1 for t in common if holdings_d[t] == prev[t])
    return StaleGate(len(common), n_stale, basis if common else "none")


def fetch(tickers: Sequence[str], *, date: str, prev_date: str, db_path: str,
          client: ModuleType, dry_run: bool = False,
          trs: Sequence[str] | None = None, commit: bool = False) -> FetchResult:
    """유니버스 × 선택 TR 을 종목당 1콜씩 받아 `_kw_incoming_<tr>` 에 세우고 오염 게이트를 판정한다.

    `trs` 가 None 이면 4 TR 전부. 운영은 둘로 나눈다 — 06:00 체인은 ka10014·ka20068·ka10060(T-1 행이
    00:05 에 이미 확정, 프로브 19회 판독 불변), 08:10 체인은 ka10008(T-1 행이 07시 전후에 정정된다 —
    09-10 프로브 실측: 삼성전자 +45,960주·SK하이닉스 +30,660주, 사용자 결정 09-10). 오염 게이트(b)는
    ka10008 대상이라 그 TR 이 없는 호출에서는 `basis='skipped'` 로 통과시킨다.
    dry_run 이어도 incoming(스크래치 테이블)은 쓴다 — 원장(`ka*` 본 테이블)·runlog·유니버스 상태만 안 쓴다.
    그래야 `--merge --dry-run` 이 대조할 대상이 생긴다(G1 서버 드라이런).

    `commit=True`(저녁 직행, 18:05)는 KRX 대조가 없으므로 결손 게이트를 여기서 판정한다(DEFECT-A01) —
    TR 마다 오류 건수가 `commit_error_max` 를 넘거나 `dt=D` 커버리지가 `COMMIT_MIN_RATIO` 미만이면
    `COVERAGE_FAILED`(rc 2). 아침 경로는 08:10 크로스소스 게이트가 판정하므로 종전대로 둔다.
    """
    selected = [TRS[a] for a in (trs if trs is not None else tuple(TRS))]
    con = sqlite3.connect(db_path, timeout=60)
    try:
        clear_incoming(con, [s.api_id for s in selected])
    finally:
        con.close()
    lock = threading.Lock()
    with ThreadPoolExecutor(max_workers=len(selected)) as pool:
        futures = [pool.submit(fetch_tr, spec, tickers, date=date, prev_date=prev_date,
                               db_path=db_path, client=client, lock=lock, dry_run=dry_run)
                   for spec in selected]
        stats = [f.result() for f in futures]       # 예외는 여기서 올라온다(조용한 스킵 금지)
    for st in stats:
        print(f"[kw_daily] fetch tr={st.api_id} date={date} 콜={st.n_calls} 행={st.n_rows} "
              f"nodata={st.n_nodata} error={st.n_error}")
    gate_stat = next((s for s in stats if s.api_id == GATE_TR), None)
    gate = (StaleGate(0, 0, "skipped") if gate_stat is None
            else stale_gate(db_path, prev_date, gate_stat.holdings_d, gate_stat.holdings_prev))
    n_calls = sum(s.n_calls for s in stats)
    n_rows = sum(s.n_rows for s in stats)
    n_error = sum(s.n_error for s in stats)
    # 커버리지는 통과해도 detail 에 싣는다 — 결손이 어느 선까지 왔는지 로그에서 추세로 보여야 한다.
    cover = incoming_coverage(db_path, [s.api_id for s in selected], date)
    # 헤드라인 커버리지는 종목축이 유니버스인 TR 기준이다(ka10014 를 섞으면 매일 80%대로 읽힌다).
    on_universe = [n for a, n in cover.items() if a in COMMIT_UNIVERSE_TRS]
    n_cover = min(on_universe) if on_universe else (min(cover.values()) if cover else 0)
    detail = (f"trs={','.join(s.api_id for s in selected)} universe={len(tickers)} calls={n_calls} rows={n_rows} "
              f"stale={gate.n_stale}/{gate.n_compared} pct={gate.pct} basis={gate.basis} "
              f"coverage={n_cover}/{len(tickers)} "
              f"coverage_by_tr={[(a, cover[a]) for a in sorted(cover)]} "
              f"errors={n_error}")
    bad = [s for s in stats if s.token_failed]
    if bad:
        return FetchResult(FetchStatus.TOKEN_FAILED, date, len(tickers), n_calls, n_rows, gate,
                           detail + " | " + "; ".join(s.detail for s in bad))
    if not gate.passed:
        return FetchResult(FetchStatus.GATE_FAILED, date, len(tickers), n_calls, n_rows, gate,
                           detail + f" | stale_pct={gate.pct} > {STALE_PCT_MAX} "
                                    f"(정상일 실측 9.7% · 오염일 99.0%)")
    if commit:
        broken: list[str] = []
        bases: list[str] = []
        for st in stats:
            cap = commit_error_max(st.n_calls)
            if st.n_error > cap:
                broken.append(f"{st.api_id} errors={st.n_error} > {cap}")
            cov = judge_coverage(db_path, st.api_id, cover.get(st.api_id, 0), len(tickers), date)
            bases.append(f"{st.api_id}:{cov.basis}")
            # 기준선이 없으면(base 0) `short` 가 거짓 — 조용히 통과시키되 basis 를 남긴다
            if cov.short:
                broken.append(f"{st.api_id} coverage={cov.got}/{cov.base:.0f}({cov.basis}) "
                              f"ratio={cov.ratio:.4f} < {cov.min_ratio}")
        detail += f" coverage_basis={','.join(bases)}"
        if broken:
            return FetchResult(FetchStatus.COVERAGE_FAILED, date, len(tickers), n_calls, n_rows, gate,
                               detail + " | 저녁 직행 결손 게이트 실패(KRX 대조가 없는 경로라 여기서 막는다): "
                                        + "; ".join(broken))
    return FetchResult(FetchStatus.OK, date, len(tickers), n_calls, n_rows, gate, detail,
                       tuple(c for s in stats for c in s.calls))


# ── merge (08:10 체인) ────────────────────────────────────────────────────────
def krx_quotes(krx_db: str, date: str) -> dict[str, Quote]:
    """KRX 원장의 `bas_dd_req=date` 종가·거래량(유가 ∪ 코스닥). 테이블·행이 없으면 빈 dict."""
    out: dict[str, Quote] = {}
    con = sqlite3.connect(krx_db)
    try:
        for table in ("krx_stk_bydd_trd", "krx_ksq_bydd_trd"):
            if not _table_exists(con, table):
                continue
            for isu, close, vol in con.execute(
                    f'SELECT ISU_CD, TDD_CLSPRC, ACC_TRDVOL FROM "{table}" WHERE bas_dd_req=?',
                    (date,)):
                out[str(isu)] = Quote(_to_int(close), _to_int(vol))
    finally:
        con.close()
    return out


def incoming_quotes(con: sqlite3.Connection, date: str) -> dict[str, Quote]:
    """incoming ka10008 의 `dt=date` 종가·거래량. 가격의 +/- 는 방향 표시자라 abs 로 본다."""
    table = INCOMING_PREFIX + GATE_TR
    if not _table_exists(con, table):
        return {}
    out: dict[str, Quote] = {}
    for ticker, close, vol in con.execute(
            f'SELECT ticker, close_pric, trde_qty FROM "{table}" WHERE dt=?', (date,)):
        parsed = _to_int(close)
        out[str(ticker)] = Quote(None if parsed is None else abs(parsed), _to_int(vol))
    return out


def cross_source(krx: Mapping[str, Quote], kiwoom: Mapping[str, Quote]) -> CrossCheck:
    """게이트 (c). 거래량은 전건 일치를 요구한다(실측 20260820 2,602/2,602, findings A §6-2 D). 종가 일치
    수는 세되 판정에 넣지 않는다 — 09-14 애프터마켓 뒤 키움 종가는 장후 체결가다(결정 11). 불일치 표본은
    거래량이 다른 종목만 싣는다."""
    matched = sorted(set(krx) & set(kiwoom))
    same_close = same_vol = 0
    samples: list[str] = []
    for ticker in matched:
        k, w = krx[ticker], kiwoom[ticker]
        ok_close = k.close_krw is not None and k.close_krw == w.close_krw
        ok_vol = k.volume is not None and k.volume == w.volume
        same_close += int(ok_close)
        same_vol += int(ok_vol)
        if not ok_vol and len(samples) < 5:
            samples.append(f"{ticker}(krx {k.close_krw}/{k.volume} vs kw {w.close_krw}/{w.volume})")
    return CrossCheck(len(matched), same_close, same_vol, tuple(samples))


_NUMERIC_CHARS = "-.0123456789"
CHANGE_SAMPLE = 20          # 로그에 싣는 정정 표본 상한


def _changed_sql(col: str) -> str:
    """`i.<col>` 과 `m.<col>` 이 **값으로** 다른가. 원천 표기차는 정정이 아니다(DEFECT-A02).

    `"+0.00"` vs `"0"`, `"1,000"` vs `"1000"` 같은 표기차가 changed 를 오염시켜 9/17~9/19 사흘 내내
    같은 `changed=4` 가 찍혔다. 둘 다 순수 수치 표기일 때만 수치로 비교하고, 그 밖에는 문자열 그대로 본다
    (빈 문자열은 수치로 치지 않는다 — 결측과 0 은 다른 사실이다).
    """
    a, b = f'i."{col}"', f'm."{col}"'
    na = f"REPLACE(REPLACE({a}, '+', ''), ',', '')"
    nb = f"REPLACE(REPLACE({b}, '+', ''), ',', '')"
    same_number = (f"({a} IS NOT NULL AND {b} IS NOT NULL AND {a} <> '' AND {b} <> '' "
                   f"AND ltrim({na}, '{_NUMERIC_CHARS}') = '' AND ltrim({nb}, '{_NUMERIC_CHARS}') = '' "
                   f"AND CAST({na} AS REAL) = CAST({nb} AS REAL))")
    return f"({a} IS NOT {b} AND NOT {same_number})"


def merge_tr(con: sqlite3.Connection, spec: TrSpec, date: str, dry_run: bool) -> TrMerge:
    """incoming 의 `dt <= date` 행 중 **원장에 없는 (ticker, dt) 만** 본 테이블에 넣는다.

    `dt > date`(당일 개장 전 행)는 버린다. 이미 있는 행은 값이 달라도 덮어쓰지 않는다 — 원장은 "처음 본
    값"과 `collected_at` 을 지키고, 다른 행 수를 `n_changed` 로만 알린다. 종전 `INSERT OR REPLACE` 는
    응답에 실린 과거 이력 전부(4 TR 합 155만 행, ka10014 는 2008년치까지)를 매일 다시 써 최초 관측
    시각이 사라지고 원천 정정이 무기록으로 스며들었다(검수 B F-5). 키움은 과거를 고치지 않는다는
    가정은 사용자 결정(09-10)이며, `n_changed` 가 0 이 아니면 그 가정을 다시 본다."""
    incoming = INCOMING_PREFIX + spec.api_id
    if not _table_exists(con, incoming):
        return TrMerge(spec.api_id, 0, 0)
    cols = [c for c in _columns(con, incoming) if c not in _META_COLS]
    row_future = con.execute(f'SELECT COUNT(*) FROM "{incoming}" WHERE dt > ?', (date,)).fetchone()
    row_take = con.execute(f'SELECT COUNT(*) FROM "{incoming}" WHERE dt <= ?', (date,)).fetchone()
    n_future = 0 if row_future is None else int(row_future[0])
    n_take = 0 if row_take is None else int(row_take[0])
    if dry_run or n_take == 0:
        return TrMerge(spec.api_id, n_take, n_future)
    # `ensure_table` 이 이번에 붙인 컬럼은 기존 행이 전부 NULL 이라 "정정" 으로 세면 안 된다(DEFECT-A02).
    had = set(_columns(con, spec.table)) if _table_exists(con, spec.table) else set()
    ensure_table(con, spec.table, cols)
    names = ",".join(f'"{c}"' for c in ["ticker", *cols, "src_api", "collected_at"])
    compared = [c for c in cols if c != "dt" and c not in WINDOW_RELATIVE_COLS and c in had]
    join = (f'"{incoming}" i JOIN "{spec.table}" m ON m.ticker = i.ticker AND m.dt = i.dt '
            f'WHERE i.dt <= ?')
    n_changed = 0
    move = FIELD_MOVES.get(spec.api_id)
    if move is not None and move[0] not in had:      # 새 필드 열이 없던 원장 — 전 행이 옮기기 전 모양
        compared = [c for c in compared if c != move[1]]

    def _changed(c: str) -> str:
        if move is not None and c in move and move[0] in had:
            return f'(m."{move[0]}" IS NOT NULL AND {_changed_sql(c)})'
        return _changed_sql(c)

    if compared:
        differs = " OR ".join(_changed(c) for c in compared)
        row_changed = con.execute(f'SELECT COUNT(*) FROM {join} AND ({differs})', (date,)).fetchone()
        n_changed = 0 if row_changed is None else int(row_changed[0])
    if n_changed:
        # 무엇이 어떻게 바뀌었는지 남긴다 — 건수만으로는 "가정을 다시 본다" 는 재검토를 할 수 없다.
        parts = [f'SELECT i.ticker, i.dt, \'{c}\', m."{c}", i."{c}" FROM {join} AND {_changed(c)}'
                 for c in compared]
        sample = con.execute(" UNION ALL ".join(parts) + f" LIMIT {CHANGE_SAMPLE}",
                             tuple([date] * len(parts))).fetchall()
        print(f"[kw_daily] 원천 정정 {spec.api_id} changed={n_changed} (원장은 최초 관측판을 지킨다 — "
              f"상위 {len(sample)}건)")
        for tk, dd, col, old_v, new_v in sample:
            print(f"    {tk} dt={dd} {col}: {old_v!r} → {new_v!r}")
    before = con.total_changes
    con.execute(f'INSERT OR IGNORE INTO "{spec.table}" ({names}) '
                f'SELECT {names} FROM "{incoming}" WHERE dt <= ?', (date,))
    n_new = con.total_changes - before
    con.commit()
    return TrMerge(spec.api_id, n_take, n_future, n_new, n_changed)


def merge(*, date: str, db_path: str, krx_db: str, dry_run: bool = False) -> MergeResult:
    """KRX 대조를 통과했을 때만 incoming 을 원장에 머지한다. KRX 가 아직 없으면 대기(rc 3)."""
    krx = krx_quotes(krx_db, date)
    con = sqlite3.connect(db_path, timeout=60)
    try:
        kiwoom = incoming_quotes(con, date)
        if not kiwoom:
            return MergeResult(MergeStatus.NO_INCOMING, date, CrossCheck(0, 0, 0), (),
                               f"incoming {INCOMING_PREFIX}{GATE_TR} 에 dt={date} 행이 없다 — "
                               f"--fetch 가 아직 돌지 않았거나 게이트에서 막혔다 db={db_path}")
        if not krx:
            return MergeResult(MergeStatus.KRX_PENDING, date, CrossCheck(0, 0, 0), (),
                               f"KRX 원장에 bas_dd_req={date} 가 없다 — T+1 08:00 공표 전이거나 "
                               f"pending. 머지하지 않고 대기 krx_db={krx_db} kiwoom_rows={len(kiwoom)}")
        cross = cross_source(krx, kiwoom)
        head = (f"date={date} matched={cross.n_matched} same_close={cross.n_same_close} "
                f"same_vol={cross.n_same_vol} krx_rows={len(krx)} kw_rows={len(kiwoom)}")
        if not cross.passed:
            return MergeResult(MergeStatus.CROSS_SOURCE_FAILED, date, cross, (),
                               head + " | 거래량 전건 일치가 아니다(종가는 기록만, 결정 11) "
                                      f"불일치예시={list(cross.samples)}")
        merged = tuple(merge_tr(con, spec, date, dry_run) for spec in TRS.values())
    finally:
        con.close()
    rows = sum(m.n_merged for m in merged)
    future = sum(m.n_dropped_future for m in merged)
    new = sum(m.n_new for m in merged)
    changed = sum(m.n_changed for m in merged)
    return MergeResult(MergeStatus.OK, date, cross, merged,
                       head + f" | merged={rows} new={new} changed={changed} dropped_future={future} "
                              f"per_tr={[(m.api_id, m.n_merged, m.n_new, m.n_changed) for m in merged]}")


# ── commit (18:05 저녁 슬롯) ──────────────────────────────────────────────────
def write_call_log(con: sqlite3.Connection, calls: Sequence[CallRecord]) -> int:
    """매일 받기 기록(N-109)을 한 번에 넣는다. 키는 (요청 종류, 종목, 요청일, 받은 시각) - 다시 받으면 줄이 하나 더 생긴다."""
    if not calls:
        return 0
    con.execute(f'CREATE TABLE IF NOT EXISTS "{CALL_LOG_TABLE}" (\n'
                '  "src_api" TEXT NOT NULL, "ticker" TEXT NOT NULL, "req_end" TEXT NOT NULL,\n'
                '  "collected_at" TEXT NOT NULL, "status" TEXT NOT NULL, "n_rows" INTEGER NOT NULL,\n'
                '  "cap" INTEGER NOT NULL, "first_dt" TEXT, "last_dt" TEXT, "code" TEXT,\n'
                '  PRIMARY KEY ("src_api", "ticker", "req_end", "collected_at")\n)')
    con.executemany(
        f'INSERT INTO "{CALL_LOG_TABLE}" (src_api, ticker, req_end, collected_at, status, n_rows, cap, '
        'first_dt, last_dt, code) VALUES (?,?,?,?,?,?,?,?,?,?)',
        [(c.api_id, c.ticker, c.req_end, c.collected_at, c.status, c.n_rows, TRS[c.api_id].cap,
          c.first_dt, c.last_dt, c.code) for c in calls])
    con.commit()
    return len(calls)


def commit_incoming(*, date: str, db_path: str, api_ids: Sequence[str],
                    calls: Sequence[CallRecord] = ()) -> CommitResult:
    """선택 TR 의 incoming 을 KRX 대조 없이 본 테이블에 넣고, **넣은 TR 의 incoming 만** 비운다.

    저녁 슬롯(18:05, 결정 V2-1)용이다. 대조 상대인 KRX 는 T+1 08:00 공표라 그날 저녁엔 없다.
    통과 조건은 오염 게이트 (b) 하나뿐이고(`fetch` 가 판정한다), 넣는 규칙은 `merge_tr` 과 같다 —
    신규 (ticker, dt) 만 삽입하고 이미 있는 행은 덮어쓰지 않고 `n_changed` 로만 센다.
    비우는 이유: 08:10 `--merge` 가 같은 행을 다시 보지 않게 한다(아침 체인은 남은 incoming 만 처리).

    `calls`(매일 받기 기록, N-109)는 **원장에 줄을 넣은 다음에** 적는다. 먼저 적으면 넣다가 죽은 날에 실제 공매도가
    있던 종목까지 "답이 왔는데 줄이 없다"로 읽힌다. 기록 쓰기가 실패해도 원장 줄과 결과는 그대로이고 경고만 남긴다.
    """
    con = sqlite3.connect(db_path, timeout=60)
    try:
        merged = tuple(merge_tr(con, TRS[api_id], date, dry_run=False) for api_id in api_ids)
        clear_incoming(con, list(api_ids))
        try:
            n_logged = write_call_log(con, calls)
            if n_logged:
                print(f"[kw_daily] 매일 받기 기록 {CALL_LOG_TABLE} date={date} 줄={n_logged}")
        except sqlite3.Error as e:
            con.rollback()
            print(f"[kw_daily] 경고: 매일 받기 기록 쓰기 실패 - 원장 줄은 그대로 table={CALL_LOG_TABLE} "
                  f"date={date} 줄={len(calls)} db={db_path} err={type(e).__name__}: {e}", file=sys.stderr)
    finally:
        con.close()
    return CommitResult(merged)


# ── CLI ───────────────────────────────────────────────────────────────────────
_FETCH_RC = {FetchStatus.OK: 0, FetchStatus.GATE_FAILED: 2, FetchStatus.COVERAGE_FAILED: 2,
             FetchStatus.TOKEN_FAILED: 2, FetchStatus.TOO_EARLY: 3}
_MERGE_RC = {MergeStatus.OK: 0, MergeStatus.NO_INCOMING: 2, MergeStatus.CROSS_SOURCE_FAILED: 2,
             MergeStatus.KRX_PENDING: 3, MergeStatus.TOO_EARLY: 3}
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _base() -> str:
    """프로젝트 루트. `QL_HOME` 이 있으면 그것(서버·테스트가 이걸로 트리를 갈아끼운다)."""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.environ.get("QL_HOME") or os.path.dirname(os.path.dirname(here))


def _parse_date(value: str) -> dt.date:
    if not re.fullmatch(r"\d{8}", value):
        raise ValueError(f"--date must be YYYYMMDD: got {value!r}")
    return dt.date(int(value[:4]), int(value[4:6]), int(value[6:8]))


def _too_early(not_before: str | None) -> str | None:
    """`--not-before HH:MM`(KST) 미달이면 사유 문자열, 아니면 None."""
    if not not_before:
        return None
    if not _HHMM_RE.fullmatch(not_before):
        raise ValueError(f"--not-before must be HH:MM (KST): got {not_before!r}")
    now = dt.datetime.now(KST).strftime("%H:%M")
    if now < not_before:
        return f"now={now} KST < not_before={not_before}"
    return None


def _requested_universe(con: sqlite3.Connection, base: str, cal: trading_calendar.Calendar,
                        dry_run: bool) -> universe.RequestedUniverse:
    """요청 유니버스. dry-run 은 상태 파일 사본으로 돌려 유예 카운터를 전진시키지 않는다."""
    state = os.path.join(base, "data", "daily", "universe_kw.json")
    seed = os.path.join(base, "data", "jsonl", "tickers.txt")
    if not dry_run:
        return universe.requested(con, state_path=state, seed_path=seed, cal=cal,
                                  grace_days=GRACE_DAYS)
    with tempfile.TemporaryDirectory(prefix="kw_daily_dry_") as tmp:
        shadow = os.path.join(tmp, "universe_kw.json")
        if os.path.exists(state):
            shutil.copyfile(state, shadow)
        return universe.requested(con, state_path=shadow, seed_path=seed, cal=cal,
                                  grace_days=GRACE_DAYS)


def _run_fetch(*, date: str, prev_date: str, db_path: str, run_db: str, base: str,
               cal: trading_calendar.Calendar, limit: int, dry_run: bool, not_before: str | None,
               trs: Sequence[str] | None = None, commit: bool = False) -> int:
    early = _too_early(not_before)
    if early is not None:
        print(f"[kw_daily] fetch date={date} 실행 하한 미달 — {early}", file=sys.stderr)
        if not dry_run:
            rid = runlog.start(run_db, date=date, source=FETCH_SOURCE)
            runlog.finish(run_db, rid, status=FetchStatus.TOO_EARLY.value, detail=early)
        return _FETCH_RC[FetchStatus.TOO_EARLY]
    con = sqlite3.connect(db_path)
    try:
        req = _requested_universe(con, base, cal, dry_run)
    finally:
        con.close()
    tickers = req.tickers[:limit] if limit > 0 else req.tickers
    print(f"[kw_daily] fetch date={date} prev={prev_date} asof={req.asof} "
          f"universe={len(req.tickers)} 요청={len(tickers)} seeded_only={len(req.seeded_only)} "
          f"dropped={len(req.dropped)} tail_missing={len(req.tail_missing)} dry_run={dry_run}")
    if req.dropped:
        print(f"[kw_daily] 유예 만료 제외: {','.join(req.dropped)}"
              + (f" (마지막 등장일 데이터 미수신: {','.join(req.tail_missing)})" if req.tail_missing else ""))
    rid = None if dry_run else runlog.start(run_db, date=date, source=FETCH_SOURCE)
    result = fetch(tickers, date=date, prev_date=prev_date, db_path=db_path,
                   client=_kiwoom_module(), dry_run=dry_run, trs=trs, commit=commit)
    print(f"[kw_daily] fetch status={result.status.value} {result.detail}")
    detail = result.detail
    if commit:
        if dry_run:
            print("[kw_daily] dry-run: commit 생략 — 원장·daily_run.db 에 쓰지 않는다(incoming 만 남는다)")
        elif result.ok:
            committed = commit_incoming(date=date, db_path=db_path,
                                        api_ids=trs if trs is not None else tuple(TRS), calls=result.calls)
            detail += " | " + committed.detail
            print(f"[kw_daily] commit {committed.detail}")
        else:
            print(f"[kw_daily] commit 생략 — fetch status={result.status.value} date={date} "
                  f"trs={','.join(trs) if trs is not None else 'all'} "
                  f"(게이트·토큰 실패 시 원장에 넣지 않는다)", file=sys.stderr)
    if rid is not None:
        runlog.finish(run_db, rid, status=result.status.value, n_calls=result.n_calls,
                      n_rows=result.n_rows, detail=detail)
    return _FETCH_RC[result.status]


def _run_merge(*, date: str, db_path: str, krx_db: str, run_db: str, dry_run: bool,
               not_before: str | None) -> int:
    early = _too_early(not_before)
    if early is not None:
        print(f"[kw_daily] merge date={date} 실행 하한 미달 — {early}", file=sys.stderr)
        if not dry_run:
            rid = runlog.start(run_db, date=date, source=MERGE_SOURCE)
            runlog.finish(run_db, rid, status=MergeStatus.TOO_EARLY.value, detail=early)
        return _MERGE_RC[MergeStatus.TOO_EARLY]
    rid = None if dry_run else runlog.start(run_db, date=date, source=MERGE_SOURCE)
    result = merge(date=date, db_path=db_path, krx_db=krx_db, dry_run=dry_run)
    print(f"[kw_daily] merge status={result.status.value} {result.detail}")
    if rid is not None:
        runlog.finish(run_db, rid, status=result.status.value, n_rows=result.n_rows,
                      detail=result.detail)
    return _MERGE_RC[result.status]


def _run_cover(*, date: str, prev_date: str, db_path: str, run_db: str, base: str,
               cal: trading_calendar.Calendar, limit: int, dry_run: bool, trs: Sequence[str]) -> int:
    """06:00 저녁 키움 보강(T-13 · H1-5) — 원장에서 D 커버리지를 재고, 미달 TR 만 다시 받고, 다시 잰다.

    21:05 저녁 직행이 실패하면 08:10 필수 검사 `kiwoom.ka10060.rows` 가 FAIL 이라 그날 확정판이 막힌다(R-5).
    판정은 원장을 읽기만 한다(요청 유니버스도 dry-run 과 같은 상태 파일 그림자 사본으로 구한다). 다시 받기는
    저녁과 같은 `_run_fetch(commit=True)` 한 번 — 대기 한도·재시도 시각 없음(P9). 원장 락은 부르는 체인
    (daily_ledger.sh)이 쥔다. 그래도 미달이면 rc 2 — 체인이 소스 단계 실패로 crit 을 낸다.
    휴장일 D 는 판정하지 않는다(rc 0). dry-run 은 판정만 하고 콜·쓰기 없이 rc 0.
    커밋은 다시 받은 TR 묶음 단위다 — 하나라도(예: ka10014) 게이트에 미달이면 같이 받은 ka10060 도 이 단계에서는
    원장에 넣지 않는다. 남은 incoming 은 08:10 `--merge` 가 KRX 대조(ka10008 거래량) 통과 뒤 머지한다. TR 별
    커밋은 후속이다.
    """
    if not cal.is_trading_day(_parse_date(date)):
        print(f"[kw_daily] cover 판정 D={date} 휴장 — 건너뜀")
        return 0
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        req = _requested_universe(con, base, cal, dry_run=True)
    finally:
        con.close()
    tickers = req.tickers[:limit] if limit > 0 else req.tickers
    before = ledger_coverage(db_path, tickers, date, trs)
    short = [c.api_id for c in before if c.short]
    head = f"D={date} 요청={len(tickers)} | 전 {' · '.join(c.text() for c in before)}"
    if not short:
        line = f"{head} | 충분 — 보강 없음"
        print(f"[kw_daily] cover 판정 {line}")
        if not dry_run:
            runlog.finish(run_db, runlog.start(run_db, date=date, source=COVER_SOURCE),
                          status=FetchStatus.OK.value, detail=line)
        return 0
    if dry_run:
        print(f"[kw_daily] cover 판정 {head} | 미달 {','.join(short)} — dry-run: 보강 생략(콜·쓰기 없음)")
        return 0
    rid = runlog.start(run_db, date=date, source=COVER_SOURCE)
    # flush — 로그 파일로 갈 때 stdout 은 블록 버퍼라, 다시 받기의 stderr 줄보다 늦게 찍혀 순서가 뒤집힌다
    print(f"[kw_daily] cover 보강 시작 — D={date} trs={','.join(short)} ({head})", flush=True)
    rc_fetch = _run_fetch(date=date, prev_date=prev_date, db_path=db_path, run_db=run_db, base=base,
                          cal=cal, limit=limit, dry_run=False, not_before=None, trs=tuple(short),
                          commit=True)
    after = ledger_coverage(db_path, tickers, date, trs)
    still = [c.api_id for c in after if c.short]
    verdict = f"보강 뒤에도 미달 {','.join(still)}" if still else "보강 뒤 충족"
    line = (f"{head} | 보강 {','.join(short)} fetch rc={rc_fetch} | "
            f"후 {' · '.join(c.text() for c in after)} | {verdict}")
    print(f"[kw_daily] cover 판정 {line}")
    status = FetchStatus.COVERAGE_FAILED if still else FetchStatus.OK
    runlog.finish(run_db, rid, status=status.value, detail=line)
    return _FETCH_RC[status]


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="daily.kw_daily",
        description="키움 일일 증분 — --fetch(06:00, 콜+오염게이트) / --merge(08:10, KRX 대조+머지)")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fetch", action="store_true", help="콜 + _kw_incoming_<tr> 적재 + 오염 게이트")
    mode.add_argument("--merge", action="store_true", help="KRX 크로스소스 대조 후 원장 머지")
    mode.add_argument("--cover", action="store_true",
                      help="06:00 저녁 키움 보강(T-13) — 원장 dt=D 커버리지를 재고 미달 TR 만 --fetch --commit "
                           "으로 다시 받은 뒤 다시 잰다. --tr 필수")
    p.add_argument("--date", default=None, help="대상 거래일 YYYYMMDD (기본: 캘린더상 직전 거래일)")
    p.add_argument("--dry-run", action="store_true",
                   help="콜은 하되 원장(ka* 본 테이블)·daily_run.db·유니버스 상태에 쓰지 않는다 — incoming 스크래치는 쓴다")
    p.add_argument("--limit", type=int, default=0, help="요청 종목 수 제한(fetch 전용)")
    p.add_argument("--not-before", default=None, help="KST HH:MM 이전이면 rc 3")
    p.add_argument("--tr", default=None,
                   help="fetch 할 TR 을 쉼표로(기본 4개 전부). 운영: 18:05 체인 ka10060,ka10014(--commit) / "
                        "06:00 체인 ka20068 · 보강 판정 ka10060,ka10014(--cover) / 08:10 체인 ka10008")
    p.add_argument("--commit", action="store_true",
                   help="fetch 직후 선택 TR 을 KRX 대조 없이 원장에 넣고 그 incoming 을 비운다 — "
                        "저녁 슬롯(18:05) 전용, 결정 V2-1. --fetch 와만 쓴다")
    p.add_argument("--db", default=None, help="kiwoom.db 경로 (기본 data/raw/kiwoom.db)")
    p.add_argument("--krx-db", default=None, help="krx.db 경로 (기본 data/raw/krx.db)")
    a = p.parse_args(argv)
    if a.commit and not a.fetch:
        p.error("--commit 은 --fetch 와만 쓴다 — --merge(08:10)는 KRX 대조를 통과해야 머지한다")
    trs: tuple[str, ...] | None = None
    if a.tr:
        trs = tuple(t.strip() for t in a.tr.split(",") if t.strip())
        unknown = [t for t in trs if t not in TRS]
        if unknown or not trs:
            p.error(f"--tr 에 모르는 TR: {unknown} (가능: {','.join(TRS)})")
    if a.cover and trs is None:
        p.error("--cover 는 --tr 로 판정할 TR 을 정해야 한다(운영: ka10060,ka10014) — 기본 4 TR 이면 "
                "06:00 에 아직 머지 전인 ka10008·ka20068 까지 미달로 읽혀 매일 다시 받는다")

    base = _base()
    cal = trading_calendar.load(os.path.join(base, "data", "calendar", "kis_holidays.json"))
    date = a.date or cal.prev_trading_day(dt.datetime.now(KST).date()).strftime("%Y%m%d")
    prev_date = cal.prev_trading_day(_parse_date(date)).strftime("%Y%m%d")
    db_path = a.db or os.path.join(base, "data", "raw", "kiwoom.db")
    krx_db = a.krx_db or os.path.join(base, "data", "raw", "krx.db")
    run_db = os.path.join(base, "data", "raw", "daily_run.db")

    if a.fetch:
        return _run_fetch(date=date, prev_date=prev_date, db_path=db_path, run_db=run_db,
                          base=base, cal=cal, limit=a.limit, dry_run=a.dry_run,
                          not_before=a.not_before,
                          trs=trs, commit=a.commit)
    if a.cover:
        return _run_cover(date=date, prev_date=prev_date, db_path=db_path, run_db=run_db, base=base,
                          cal=cal, limit=a.limit, dry_run=a.dry_run,
                          trs=trs or ())     # trs 없음은 위 p.error 로 이미 끝났다(타입 좁히기용)
    return _run_merge(date=date, db_path=db_path, krx_db=krx_db, run_db=run_db,
                      dry_run=a.dry_run, not_before=a.not_before)


if __name__ == "__main__":
    sys.exit(main())
