"""DART 일일 증분 러너 — 플랜 `docs/plans/2026-09-09-daily-incremental.md` Task 1.5 (결정 R4).

`daily_dart.sh` 를 대체한다. 그 스크립트의 결함 4건이 여기서 닫힌다 —

  · B01 열린 분기 창(스윕 유닛)은 구조적으로 영구 `mismatch` 라 그 `ingest_log.status` 로 "오늘이
    끝났는가" 를 판정할 수 없다 → 완료 판정은 원장 행(`dart_disclosure.rcept_dt=D`)과 **상세 유닛을
    받았는가**로 한다. (B01 은 2026-09-10 에 고쳐져 열린 창도 대조를 통과하면 `open` 으로 남는다. 그래서
    공시 목록을 다 받았는지는 2026-11-17 부터 건수 하한이 아니라 그 스윕 기록으로 본다 — `daily.dart_list`.)
    '받았다' = 그 유닛의 `ingest_log` 최종 행이 ok 또는 no_data(013 은 DART 의
    확정 답)이고 `ts` 가 계기 공시 최초 관측 이후(`received()`, N-24 3.1·3.2). 어제 이미 ok 였던
    유닛은 이 `ts` 조건이 막는다. 콜 기록(`dart_call_log`)은 실패·한도 콜도 남아 근거가 못 된다
    (배포 묶음 3 A-05).
  · B02 정기보고서 부속 6종이 `11011`(사업) 만 수집됐다 → 당일 공시의 기간 라벨에서 읽은
    **그 (bsns_year, reprt_code)** 로 부른다.
  · B03 stage 2 가 올해 사업연도를 안 쐈다 → 연도를 크론이 아니라 공시가 정한다.
  · B04 stage 5(DS005 조정계수 8종)가 빠져 있었다 → 주요사항보고서 corp 은 DS005 전부
    (15종 + N-91 의 사채 · 자사주 신탁 4종 = 19종).

핵심 구조는 **스윕 → 상세의 연결**이다(`COLLECT_PLAN.md:221`, findings B §8-2):
"당일 `list.json` 공시에 해당 유형이 있는 corp 만 그날 재호출 — 이벤트 없으면 0콜".
백필의 종결 판정은 `ok` 를 축 무관하게 **영구 종결**로 보므로(`backfill_dart.py:674-681`),
재호출하려면 그 유닛의 `ingest_log` 행을 먼저 지워야 한다(`unlock`). `store()` 가 멱등이라
재호출 자체는 안전하고, 백필 코드는 T15 예외 재시도 1건(N-23 ③) 말고는 고치지 않는다(플랜 §4
"백필 코드는 동결").
같은 D 를 다시 돌 때(18:05 저녁 → 06:00 아침) 지우고 부르는 것은 **받지 않은 유닛**과 재무 반영
지연 재확인, 재무 자료없음(013) 재확인뿐이다(`recall_targets()`, 배포 묶음 3 A-04) — 저녁
실패분은 받지 않은 유닛이라 아침에 그대로 다시 불린다. 여기에 더해 처음 본 지 `LANDING_DAYS` 안인 공시 가운데
접수번호가 아직 그 표에 없는 것은 D 와 상관없이 다시 부른다(`landing_recall()`, N-117 - 어제까지 본 공시만,
유닛마다 `LANDING_GAP_HOURS` 에 한 번) - DART 가 상세에
늦게 반영한 공시를 013 이나 옛 이력으로 받고 끝내던 빈틈(11-13 ~ 지분 · 주요사항 · 3분기 부속 6종)이다.

그 "당일" 의 정의는 접수일이 아니라 **처음 본 날**이다(플랜 v2 §3 Task A.2 Step 5). DART 목록에는
접수일이 지난 공시가 뒤늦게 나타난다 — 09-10 스윕에서 08-25 접수 8건·09-03 2건·09-07 1건이
처음 등장했다(검수 09-10 D). `rcept_dt = D` 로만 고르면 그런 공시는 접수일이 D 인 적이 없어
상세 축을 **영영** 못 받는다. 그래서 대상은 (a) `rcept_dt = D` ∪ (b) 그 D 의 첫 dart 런(보통
18:05 저녁)이 시작된 뒤에 처음 관측된 `rcept_dt < D` 공시다 — 이번 런 스윕 시작으로 잡으면 저녁이
처음 본 늦은 공시가 아침 plan 에서 빠져, 저녁 실패가 아침 OK 에 덮인다. 최초 관측 시각은 원장의
`collected_at` 인데,
`backfill_dart.store()` 가 `INSERT OR IGNORE` 라 처음 본 행의 값이 유지된다
(`backfill_dart.py:480-483`). 다만 재스윕은 같은 공시를 다른 `req_page_no` 로 한 번 더 적재하고
(요청 파라미터가 행 해시에 들어간다 — `sweep_disclosure.py:158-165`) 그 행의 `collected_at` 은
오늘이므로, 판정은 행이 아니라 **공시 단위 `MIN(collected_at)`** 로 한다. 행 기준으로 보면
늦은 공시 1건이 끼어들며 밀려난 그 뒤 전 구간이 통째로 "처음 본 공시" 가 되어 예산이 터진다.

하위 도구는 subprocess 로 부른다 — `sweep_disclosure.py`·`backfill_dart.py`·`backfill_docs.py`.
import 하지 않는 이유는 `universe.py` 와 같다: 그쪽은 import 시점에 `.env` 를 요구하는 `api` 를
끌어온다. 그래서 엔드포인트 이름도 여기에 다시 적고(`backfill_dart.py:128-139` 의 STAGES 와
`:141-205` 의 SPEC 축), 어긋나면 테스트가 잡는다(`tests/test_daily_dart.py` 드리프트 대조).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum

# 스크립트로 직접 실행될 때(`python src/daily/dart_daily.py`) `daily` 패키지를 찾게 한다 —
# `backfill_dart.py:27`·`sweep_disclosure.py:47` 과 같은 규약. `python -m daily.dart_daily` 로
# 부를 때는 이미 경로에 있어 무해하다.
_SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

import doc_targets
from daily import calendar as daily_calendar
from daily import dart_list, runlog

# ── 엔드포인트 (SoT = `backfill_dart.py` STAGES·SPEC. 드리프트는 테스트가 잡는다) ──────────
# stage 2 + stage 3 의 corp_year 축 6종. 정기보고서 하나가 이 7개를 되살린다.
PERIODIC_ENDPOINTS: tuple[str, ...] = ("fin", "dividend", "shares", "capital",
                                       "tesstk", "hyslr", "audit")
# stage 3 의 corp 축 2종. 지분공시(대량보유·임원소유)가 이 둘을 되살린다.
HOLDER_ENDPOINTS: tuple[str, ...] = ("elestock", "majorstock")
# stage 4(7) + stage 5(8) = DS005 15종. corp_range 축이라 1콜에 그 회사 전 이력이 온다.
# report_nm → 엔드포인트 매핑표를 두지 않고 전량 재호출하는 이유는 findings B §8-2:
# 매핑표는 새 유형이 조용히 빠지고, 전량은 일 300~510콜(용량의 0.6%)이라 누락 위험이 없다.
DS005_ENDPOINTS: tuple[str, ...] = (
    "tsstkAqDecsn", "piicDecsn", "cvbdIsDecsn", "ctrcvsBgrq", "dfOcr", "dsRsOcr", "bnkMngtPcbg",
    "fricDecsn", "pifricDecsn", "crDecsn", "cmpMgDecsn", "cmpDvDecsn", "cmpDvmgDecsn",
    "stkExtrDecsn", "tsstkDpDecsn")
# stage 6(4) = 신주인수권부사채 · 교환사채 · 자사주 신탁 체결 · 해지(N-91). 같은 공시가 되살리지만 받지 못해도 하루
# 판정을 실패시키지 않는다 — rc 2 면 그날 저녁 판이 전 거래일 공시로 나가는데(`scripts/postclose_chain.sh` ⓔ3) 이 4종을
# 읽는 표는 아직 없다. 실패는 런 로그 `runlog.DART_BOND_TRUST` 로 남아 일일 리포트가 warn 으로 센다.
BOND_TRUST_ENDPOINTS: tuple[str, ...] = ("bdwtIsDecsn", "exbdIsDecsn", "tsstkAqTrctrCnsDecsn",
                                         "tsstkAqTrctrCcDecsn")
MAJOR_ENDPOINTS: tuple[str, ...] = DS005_ENDPOINTS + BOND_TRUST_ENDPOINTS
# 한 런에서 새 4종 실행을 모두 합친 상한 — 하루 최대 172콜도 정상이면 2분 안이고, 넘기면 저녁 판 · 엑셀이 그만큼 늦는다
BOND_TRUST_TIMEOUT_S = 180
_RC_TIMEOUT = 124                      # 시간 상한으로 끊은 실행의 종료 코드(coreutils `timeout` 과 같은 값)
# `--only` 의 나열 순서 = 백필의 순회 순서다. 알파벳순 대신 선언순으로 둔다 —
# `fin` 이 먼저 끝나야 나머지를 기다리지 않고 재무를 쓸 수 있다(`backfill_dart.py:120-127`).
_EP_ORDER: dict[str, int] = {ep: i for i, ep in enumerate(
    (*PERIODIC_ENDPOINTS, *HOLDER_ENDPOINTS, *MAJOR_ENDPOINTS))}

# ── report_nm 어휘 (SoT = `src/equity/rules_s11.py:55-61`) ────────────────────────────
PERIODIC_PREFIXES: tuple[str, ...] = ("사업보고서", "반기보고서", "분기보고서")
EXCLUDED_TOKENS: tuple[str, ...] = ("연장신고", "유동화전문회사", "회계법인", "해외증권거래소")
CORRECTION_PREFIXES: tuple[str, ...] = ("기재정정", "첨부정정")
MAJOR_TOKEN = "주요사항보고서"
# 대량보유(5%)·임원소유 두 보고서. 가운데점 문자가 `ㆍ`/`·` 로 갈리므로 뒤쪽 조각으로 문다.
HOLDER_TOKENS: tuple[str, ...] = ("주식등의대량보유상황보고서", "특정증권등소유상황보고서")

_PREFIX_RE = re.compile(r"^(?:\[([^\]]*)\])+")
_ONE_PREFIX_RE = re.compile(r"\[([^\]]*)\]")
_LABEL_RE = re.compile(r"\((\d{4})\.(\d{2})\)")
# 12월 결산 기준. 분기보고서의 Q1/Q3 를 가르는 데만 쓴다 — 사업·반기는 이름이 먼저 정한다.
_QUARTER_REPRT: dict[str, str] = {"03": "11013", "09": "11014"}
# 비12월 결산: 라벨 월 − 결산월(acc_mt) 이 3 이면 1분기(11013), 9 면 3분기(11014). 6 은 반기(11012)인데 이름이
# 분기보고서면 원문 오기라 그대로 반기로 본다. bsns_year 는 12월 결산과 같이 **라벨 연도**(기간 종료 연도) —
# 실측 테라뷰(acc_mt 04): 반기 (2025.10) → 2025/11012 ok, 사업 (2026.04) → 2026/11011 ok(DART 는 기간 종료 연도).
_OFFSET_REPRT: dict[int, str] = {3: "11013", 9: "11014", 6: "11012"}

# ── 예산 (findings B §3-1·§7-5) ────────────────────────────────────────────────────
OUR_QUOTA_LIMIT = 40_000       # 우리 키(k2+k3) 합계 상한. 넘으면 중단한다
KAEL_KEY_ID = "kael"           # v3 프로덕션 키. 1콜이라도 나가면 crit
DEFAULT_MAX_DOCS = 3000        # `backfill_docs.sleep_to_kst_midnight()` 진입 방지
RUN_SOURCE = "dart"            # 런 로그 source — 18:05 저녁 · 06:00 새벽 런(공시 목록 대조까지 판정한다)
RUN_SOURCE_INTRADAY = "dart_intraday"   # 낮 분할 수집 런(12:30 · 14:30 · 16:15 · 17:15) — 목록 대조는 판정하지 않는다
LATE_SAMPLE_MAX = 20           # 늦게 등장한 공시의 rcept_no 표본 상한(로그용). 수는 n_late 가 센다


# ── 결과 값 타입 ──────────────────────────────────────────────────────────────────
class Kind(Enum):
    """당일 공시 1건의 재호출 유형. `CORRECTION` 은 **원 유형을 못 정한 정정본**만이다."""

    PERIODIC = "periodic"
    MAJOR = "major"
    HOLDER = "holder"
    CORRECTION = "correction"
    OTHER = "other"


@dataclass(frozen=True)
class Classified:
    """`classify()` 의 결과. 정정 여부는 유형과 직교한다 — 정정본도 원 유형의 유닛을 되살린다."""

    kind: Kind
    is_correction: bool
    nm_clean: str
    prefixes: tuple[str, ...] = ()
    bsns_year: str | None = None
    reprt_code: str | None = None
    detail: str = ""

    @property
    def resolved(self) -> bool:
        """정기보고서인데 (bsns_year, reprt_code) 를 못 읽었으면 False — 유닛을 만들 수 없다."""
        return self.kind is not Kind.PERIODIC or (self.bsns_year is not None
                                                  and self.reprt_code is not None)


@dataclass(frozen=True, order=True)
class Unit:
    """재호출 1유닛 = `ingest_log` PK 에서 `fs_div` 를 뺀 것.

    corp·corp_range 축은 `bsns_year`·`reprt_code` 가 빈 문자열이다
    (`backfill_dart.py:742` 가 `y or ""`·`rc or ""` 로 적는다).
    """

    endpoint: str
    corp_code: str
    bsns_year: str
    reprt_code: str


@dataclass(frozen=True)
class Trigger:
    """유닛을 만든 계기 공시들의 요약 — '받았다' 판정과 재무 재확인의 기준(N-24 3.1, N-23 ②).

    한 유닛을 여러 공시가 만들 수 있다(원본과 정정본, 같은 회사의 주요사항 여러 건). 둘 다
    최댓값이다 — 가장 늦게 본 공시를 본 뒤의 결과여야 그 공시까지 반영됐다고 볼 수 있다.
    """

    first_seen: str      # 계기 공시별 최초 관측 시각(공시 단위 MIN(collected_at))의 최댓값
    rcept_no: str        # 계기 공시 접수번호의 최댓값


@dataclass(frozen=True)
class DailyPlan:
    """D일 공시가 만들어 낸 재호출 계획. 콜은 아직 하나도 나가지 않았다.

    `n_rows`·`n_filings` 는 **접수일이 D 인 공시만** 센다 — 그날 물량의 기록이라 늦게 등장한 공시를
    섞지 않는다(판정에는 쓰지 않는다 — `filings` 게이트는 목록 스윕 대조를 본다). 늦게 등장한 쪽은
    `n_late` 로 따로 센다(게이트가 아니라 기록용).
    """

    date: str
    n_rows: int                                   # 접수일 D 인 상장사 공시 행수(중복 제거 전)
    n_filings: int                                # 접수일 D 인 DISTINCT rcept_no
    units: tuple[Unit, ...]
    kind_counts: dict[str, int]
    periodic_units: tuple[tuple[str, str, str], ...] = ()   # (corp_code, bsns_year, reprt_code)
    major_corps: tuple[str, ...] = ()
    holder_corps: tuple[str, ...] = ()
    unresolved: tuple[tuple[str, str], ...] = ()  # (rcept_no, report_nm) — 라벨을 못 읽은 정기보고서
    bad_corp_codes: tuple[tuple[str, str], ...] = ()        # (rcept_no, corp_code)
    n_late: int = 0                               # 그 D 의 첫 런 이후 처음 본 rcept_dt < D 공시 수
    late_rcept_nos: tuple[str, ...] = ()          # 그 표본(최대 LATE_SAMPLE_MAX 건, 로그용)
    # 유닛 → 계기 공시 요약. 키는 `units` 와 같다
    triggers: dict[Unit, Trigger] = field(default_factory=dict)


def calls_est(units: Sequence[Unit]) -> int:
    """콜 추정. `fin` 은 CFS 실패 시 OFS 로 한 번 더 간다(`backfill_dart.py:503` fallback).

    `run()` 은 plan 전 유닛이 아니라 이번 런에 실제로 부를 유닛으로 센다 — 두 번째 런은 거의 0 이다.
    사전 예산 점검(`budget()`)은 이 추정을 쓰지 않고 그날 이미 나간 콜만 센다.
    """
    return len(units) + sum(1 for u in units if u.endpoint == "fin")


@dataclass(frozen=True)
class BudgetStatus:
    """`dart_call_log` 파생값. 프로세스 재시작에 안전하다(findings B §1-3)."""

    ours: int
    kael: int
    limit: int
    since_ts: str

    @property
    def over_limit(self) -> bool:
        return self.ours > self.limit

    @property
    def kael_used(self) -> bool:
        return self.kael > 0

    @property
    def ok(self) -> bool:
        return not self.over_limit and not self.kael_used

    def describe(self) -> str:
        return (f"ours={self.ours:,}/{self.limit:,} kael={self.kael:,} "
                f"since={self.since_ts}")


@dataclass(frozen=True)
class Gate:
    """완료 판정 1항. 상세 유닛의 수신 여부는 `received()` 한 곳에서 판정한다(N-24 3.1)."""

    name: str
    ok: bool
    detail: str
    metrics: dict[str, int] = field(default_factory=dict)
    required: bool = True            # False 면 실패해도 하루 판정(rc)을 바꾸지 않고 주의로만 남긴다


class RunStatus(Enum):
    OK = "ok"
    DRY_RUN = "dry_run"
    GATE_FAILED = "gate_failed"
    BUDGET_EXCEEDED = "budget_exceeded"
    KAEL_KEY_USED = "kael_key_used"
    TOOL_FAILED = "tool_failed"


@dataclass(frozen=True)
class DartDailyResult:
    date: str
    status: RunStatus
    plan: DailyPlan
    budget: BudgetStatus
    gates: tuple[Gate, ...] = ()
    rc_sweep: int | None = None
    rc_backfill: tuple[int, ...] = ()
    rc_docs: int | None = None
    n_unlocked: int = 0
    n_calls: int = 0
    detail: str = ""
    n_calls_est: int = 0                    # 이번 런에 부를 유닛 기준 콜 추정
    n_missing: int = 0                      # 받지 않아 다시 부른 유닛 수(T13)
    n_fin_recheck: int = 0                  # 재무 반영 지연 재확인으로 다시 부른 유닛 수(N-23 ②)
    n_nodata_recheck: int = 0               # 재무 자료없음(013) 재확인으로 다시 부른 수(3.2 수정)
    n_landing_recheck: int = 0              # 접수번호가 표에 안 들어와 다시 부른 유닛 수(N-117)
    n_landing_deferred: int = 0             # 그 가운데 상한에 걸려 다음 런으로 넘긴 수
    n_unlanded: int = 0                     # 이번 런이 다시 묻는 표 미반영 공시 수(`LandingRecall.n_filings`)
    fin_lagged: tuple[Unit, ...] = ()       # 재확인 뒤에도 계기보다 옛 판인 재무 유닛(N-24 3.10)
    late_since: str | None = None           # (b) 창 시작(UTC) — None 이면 (b) 는 빈 집합
    late_source: str = ""                   # 그 출처: 첫 런 시작 / 이번 런 시작 / 스윕 시작 / 없음

    @property
    def ok(self) -> bool:
        return self.status in (RunStatus.OK, RunStatus.DRY_RUN)

    @property
    def exit_code(self) -> int:
        """플랜 §4 러너 공통 규약 — 0 성공 / 2 게이트·예산 실패."""
        return 0 if self.ok else 2


# ── 1. 분류 ──────────────────────────────────────────────────────────────────────
def classify(report_nm: str) -> Classified:
    """`report_nm` 한 건을 재호출 유형으로 가른다.

    접두 `[...]` 는 여러 개 붙을 수 있다(`[기재정정][첨부추가]…`). 접두를 벗긴 이름으로
    유형을 정하고, 접두에 `기재정정`·`첨부정정` 이 있으면 정정본으로 표시한다 —
    정정본도 **원 유형과 같은 유닛**을 되살린다(플랜 R4). `[첨부추가]` 는 원본 라벨이라
    정정이 아니다(`rules_s11.CORRECTION_PREFIXES` 와 같은 규약).

    정기보고서의 `reprt_code` 는 **이름이 먼저 정한다** — 사업 → 11011, 반기 → 11012.
    기간 라벨의 월은 분기보고서의 Q1/Q3 를 가를 때만 쓴다. 라벨 월만으로 정하면
    12월 결산이 아닌 법인(실측 3월 결산 32사)의 `사업보고서 (2026.03)` 가 11013(1분기)로
    둔갑한다. 12월 결산이 아닌 법인의 분기보고서는 라벨 월이 03/09 가 아니어서 판정을
    보류하고(`resolved=False`) 계획에 `unresolved` 로 남긴다 — 조용히 빠뜨리지 않는다.
    """
    nm = report_nm.strip()                        # 우측 공백 패딩 실측 (DART_CENSUS §12)
    head = _PREFIX_RE.match(nm)
    prefixes: tuple[str, ...] = () if head is None else tuple(
        _ONE_PREFIX_RE.findall(head.group(0)))
    nm_clean = nm[head.end():].strip() if head is not None else nm
    is_corr = any(p in CORRECTION_PREFIXES for p in prefixes)

    is_periodic = (any(nm_clean.startswith(p) for p in PERIODIC_PREFIXES)
                   and not any(t in nm_clean for t in EXCLUDED_TOKENS))
    if is_periodic:
        return _classify_periodic(nm_clean, prefixes, is_corr)
    if MAJOR_TOKEN in nm_clean:
        return Classified(Kind.MAJOR, is_corr, nm_clean, prefixes)
    if any(t in nm_clean for t in HOLDER_TOKENS):
        return Classified(Kind.HOLDER, is_corr, nm_clean, prefixes)
    kind = Kind.CORRECTION if is_corr else Kind.OTHER
    detail = "correction of an unhandled report type" if is_corr else ""
    return Classified(kind, is_corr, nm_clean, prefixes, detail=detail)


def _classify_periodic(nm_clean: str, prefixes: tuple[str, ...], is_corr: bool) -> Classified:
    m = _LABEL_RE.search(nm_clean)
    if m is None:
        return Classified(Kind.PERIODIC, is_corr, nm_clean, prefixes,
                          detail=f"no (YYYY.MM) period label in {nm_clean!r}")
    year, month = m.group(1), m.group(2)
    if nm_clean.startswith("사업보고서"):
        return Classified(Kind.PERIODIC, is_corr, nm_clean, prefixes, year, "11011")
    if nm_clean.startswith("반기보고서"):
        return Classified(Kind.PERIODIC, is_corr, nm_clean, prefixes, year, "11012")
    reprt = _QUARTER_REPRT.get(month)
    if reprt is None:
        return Classified(
            Kind.PERIODIC, is_corr, nm_clean, prefixes, year, None,
            detail=f"quarterly label month {month} is neither 03 nor 09 — non-December fiscal "
                   f"year, Q1/Q3 undecidable without dart_company.acc_mt: nm={nm_clean!r}")
    return Classified(Kind.PERIODIC, is_corr, nm_clean, prefixes, year, reprt)


def resolve_with_acc_mt(c: Classified, acc_mt: str | None) -> Classified | None:
    """`classify()` 가 보류한 비12월 결산 분기보고서를 법인의 결산월로 푼다. 못 풀면 None.

    09-23 실측: 테라뷰(acc_mt 04) '분기보고서 (2026.07)' 가 `unresolved` 로 남아 DART 게이트가 저녁·아침
    두 번 실패했고, 재실행마다 같은 자리에서 다시 실패한다(D 가 같으니). 결산월이 있으면 판정할 수 있다."""
    # 결산월을 아는 법인은 월 규칙(03→1분기, 09→3분기)을 **덮어쓴다** — 6월 결산 29사의 1분기 라벨은 09, 3분기는
    # 03 이라 12월 기준 월 규칙이 정반대로 코드를 매긴다(09-24 검수). 이미 판정된 반기·사업보고서는 건드리지 않는다.
    if c.kind is not Kind.PERIODIC or c.bsns_year is None or c.reprt_code in ("11011", "11012"):
        return None
    if not acc_mt or len(acc_mt) != 2 or not acc_mt.isdigit():
        return None
    m = _LABEL_RE.search(c.nm_clean)
    if m is None:
        return None
    offset = (int(m.group(2)) - int(acc_mt)) % 12
    reprt = _OFFSET_REPRT.get(offset)
    if reprt is None:
        return None
    return Classified(c.kind, c.is_correction, c.nm_clean, c.prefixes, c.bsns_year, reprt,
                      detail=f"resolved via dart_company.acc_mt={acc_mt}: label month {m.group(2)} "
                             f"offset {offset} → {reprt}")


def _acc_mt_by_corp(con: sqlite3.Connection) -> dict[str, str]:
    """corp_code → 결산월. `dart_company` 가 없는 절단본(테스트)에서는 빈 dict."""
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dart_company'").fetchone() is None:
        return {}
    return {str(r[0]): str(r[1] or "") for r in con.execute("SELECT corp_code, acc_mt FROM dart_company")}


# ── 2. 계획 ──────────────────────────────────────────────────────────────────────
def _first_seen(con: sqlite3.Connection, dates: Sequence[str]) -> dict[str, str]:
    """접수일이 `dates` 인 공시별 최초 관측 시각 = 공시 단위 `MIN(collected_at)`.

    행이 아니라 공시 단위인 이유와 접수일로 좁혀도 되는 이유는 `late_rows()` 와 모듈 docstring.
    `plan()` 의 (a)·(b) 와 '받았다' 판정의 기준(`Trigger.first_seen`)이 모두 이 정의 하나를 쓴다.
    """
    marks = ",".join("?" * len(dates))             # IN 절은 자리표시자만 조립한다
    return {str(r[0]): str(r[1] or "") for r in con.execute(
        f"SELECT rcept_no, MIN(collected_at) FROM dart_disclosure "
        f"WHERE rcept_dt IN ({marks}) GROUP BY rcept_no", list(dates))}


def seen_since(con: sqlite3.Connection, since_ts: str) -> list[tuple[str, str, str, str, str]]:
    """`since_ts` 이후에 **처음 관측된** 상장사 공시 (rcept_no, corp_code, report_nm, 접수일, 최초 관측 시각).

    두 걸음으로 나눈 이유는 비용이다. 원장은 실측 3.4M 행이고 `collected_at`·`rcept_dt` 에
    인덱스가 없다. 1단계는 그 뒤에 적재된 후보를 고르고, 2단계는 그 후보의 접수일에만
    걸어 `MIN(collected_at)` 을 잰다 — 전 원장을 rcept_no 로 묶으면 그룹이 300만 개가 된다.
    한 공시의 모든 행은 같은 `rcept_dt` 를 갖는다(같은 응답 필드라서) — 그래서 접수일로
    좁혀도 그 공시의 옛 행을 빠뜨리지 않는다. `IN` 에 들어가는 접수일 수는 재스윕 창
    (`SWEEP_LOOKBACK_DAYS` = 30일 + 그 창이 걸친 분기)만큼이라 수백 건을 넘지 않는다.
    """
    cand = [(str(r[0]), str(r[1] or ""), str(r[2] or ""), str(r[3] or "")) for r in con.execute(
        "SELECT DISTINCT rcept_no, corp_code, report_nm, rcept_dt FROM dart_disclosure "
        "WHERE collected_at >= ? AND stock_code <> '' ORDER BY rcept_no", (since_ts,))]
    if not cand:
        return []
    first_seen = _first_seen(con, sorted({d for *_x, d in cand}))
    # `collected_at` 이 비어 있으면 "" < since_ts 라 옛 공시로 본다 — 안전한 쪽(재호출 안 함)
    return [(rno, corp, nm, d, first_seen.get(rno, "")) for rno, corp, nm, d in cand
            if first_seen.get(rno, "") >= since_ts]


def late_rows(con: sqlite3.Connection, date_yyyymmdd: str,
              since_ts: str) -> list[tuple[str, str, str, str]]:
    """접수일이 D 이전인데 `since_ts` 이후에 **처음 관측된** 상장사 공시 행
    (rcept_no, corp_code, report_nm, 최초 관측 시각). 고르는 법은 `seen_since()`."""
    return [(rno, corp, nm, seen) for rno, corp, nm, d, seen in seen_since(con, since_ts)
            if d < date_yyyymmdd]


def _with_acc_mt(c: Classified, acc_mt: str | None) -> Classified:
    """분기보고서는 결산월이 있으면 그것으로 판정한다(보류분은 풀고, 비12월 결산은 월 규칙을 덮어쓴다)."""
    if (c.kind is Kind.PERIODIC and c.bsns_year is not None and c.reprt_code not in ("11011", "11012")
            and acc_mt and acc_mt != "12"):
        fixed = resolve_with_acc_mt(c, acc_mt)
        if fixed is not None:
            return fixed
    return c


def plan(con: sqlite3.Connection, date_yyyymmdd: str, *,
         since_ts: str | None = None) -> DailyPlan:
    """상장사 공시를 분류해 재호출 유닛을 만든다. 콜은 나가지 않는다(CQS — 조회 전용).

    대상은 (a) 접수일이 D 인 공시 ∪ (b) `since_ts`(그 D 의 첫 dart 런 시작 — `run()` 이 정한다)
    이후에 처음 관측된 접수일 D 이전 공시다. `since_ts=None`(앞선 런 없는 `--skip-sweep`)이면 (b) 는
    빈 집합이다. 분류·유닛 생성 규칙은 (a)·(b) 에 똑같이 걸린다 — 늦게 왔다고 다르게
    다룰 이유가 없고, 다르게 다루면 어느 축이 빠졌는지 나중에 알 수 없다.

    유닛마다 계기 공시의 최초 관측·접수번호 최댓값(`Trigger`)을 남긴다 — '받았다' 판정
    (`received()`)과 재무 재확인(`recall_targets()`)의 기준이다.
    """
    rows = con.execute(
        "SELECT DISTINCT rcept_no, corp_code, report_nm FROM dart_disclosure "
        "WHERE rcept_dt = ? AND stock_code <> '' ORDER BY rcept_no",
        (date_yyyymmdd,)).fetchall()
    n_filings = len({str(r[0]) for r in rows})
    n_rows_on_d = len(rows)                        # 게이트가 쓰는 값 — (a) 기준으로 굳힌다
    seen_on_d = _first_seen(con, [date_yyyymmdd]) if rows else {}
    late = [] if since_ts is None else late_rows(con, date_yyyymmdd, since_ts)
    late_nos = tuple(sorted({r[0] for r in late}))
    # (a) 는 rcept_dt = D, (b) 는 rcept_dt < D 라 두 집합은 서로소다 — 합쳐도 중복이 없다
    filings = [*((r[0], r[1], r[2], seen_on_d[str(r[0])]) for r in rows), *late]

    triggers: dict[Unit, Trigger] = {}
    periodic: set[tuple[str, str, str]] = set()
    major: set[str] = set()
    holder: set[str] = set()
    unresolved: list[tuple[str, str]] = []
    bad: list[tuple[str, str]] = []
    counts: dict[str, int] = {k.value: 0 for k in Kind}
    acc_mt_by_corp: dict[str, str] | None = None          # 비12월 결산 분기 라벨이 나올 때만 읽는다

    for rcept_no, corp_code, report_nm, seen in filings:
        rno, corp, nm = str(rcept_no), str(corp_code or ""), str(report_nm or "")
        c = classify(nm)
        if c.kind is Kind.PERIODIC and c.bsns_year is not None and c.reprt_code not in ("11011", "11012"):
            if acc_mt_by_corp is None:
                acc_mt_by_corp = _acc_mt_by_corp(con)
            c = _with_acc_mt(c, acc_mt_by_corp.get(corp))
        counts[c.kind.value] += 1
        if c.kind in (Kind.OTHER, Kind.CORRECTION):
            continue
        if not (len(corp) == 8 and corp.isdigit()):
            # 8자리 숫자가 아니면 `backfill_dart.py:600` 이 전량 거부한다. 조용히 섞지 않는다.
            bad.append((rno, corp))
            continue
        if c.kind is Kind.PERIODIC:
            if not c.resolved or c.bsns_year is None or c.reprt_code is None:
                unresolved.append((rno, nm))
                continue
            periodic.add((corp, c.bsns_year, c.reprt_code))
            made = [Unit(ep, corp, c.bsns_year, c.reprt_code) for ep in PERIODIC_ENDPOINTS]
        elif c.kind is Kind.MAJOR:
            major.add(corp)
            made = [Unit(ep, corp, "", "") for ep in MAJOR_ENDPOINTS]
        else:
            holder.add(corp)
            made = [Unit(ep, corp, "", "") for ep in HOLDER_ENDPOINTS]
        for u in made:
            t = triggers.get(u)
            triggers[u] = (Trigger(seen, rno) if t is None
                           else Trigger(max(t.first_seen, seen), max(t.rcept_no, rno)))

    return DailyPlan(date=date_yyyymmdd, n_rows=n_rows_on_d, n_filings=n_filings,
                     units=tuple(sorted(triggers)), kind_counts=counts,
                     periodic_units=tuple(sorted(periodic)), major_corps=tuple(sorted(major)),
                     holder_corps=tuple(sorted(holder)), unresolved=tuple(unresolved),
                     bad_corp_codes=tuple(bad), n_late=len(late_nos),
                     late_rcept_nos=late_nos[:LATE_SAMPLE_MAX], triggers=triggers)


# ── 2-1. 수신 판정 · 다시 부를 유닛 (배포 묶음 3 T12·T13) ────────────────────────────
@dataclass(frozen=True)
class Received:
    """`received()` 결과 — `ingest_log` 에서 읽은 사실만 낸다. 다시 부를 범위는
    `recall_targets()` 가 정한다."""

    ok: frozenset[Unit]              # 받음 — 완료 판정은 이것만 본다
    missing: dict[Unit, str]         # 받지 않음 → 사유
    nodata: frozenset[Unit]          # 받음 가운데 최종 행이 no_data 인 유닛 — 엔드포인트 무관


def received(con: sqlite3.Connection, daily_plan: DailyPlan) -> Received:
    """plan 유닛마다 '받았다'를 판정한다(N-24 3.1~3.3, 3.2 는 10-07 수정). 읽기만 한다.

    완료 판정(`check()`)과 다시 부를 유닛(`recall_targets()`)이 같이 쓰는 판정 하나다(P4).
    받았다 = 그 유닛의 `ingest_log`(`unlock` 과 같은 4튜플 키, `fs_div` 무시) 최종 행이
      ① `ok` 또는 `no_data`(모든 축) — 013 은 DART 의 확정 답이다. `ok_empty` 는 설명되지 않는
         빈 응답이라 받지 않은 것이다(P1).
      ② `ts` ≥ 계기 공시 최초 관측(`Trigger.first_seen`) — 어제 이미 ok 였던 유닛이 오늘 공시
         (정정본·새 DS005 사건)를 반영하지 않은 채 통과하지 못하게 한다(DEFECT-B01 의 우려).
    받음 가운데 최종 행이 `no_data` 인 유닛은 엔드포인트와 무관하게 `nodata` 로도 낸다 — 사실만
    낸다. 그중 무엇을 다시 부를지(재무만, N-24 3.2)는 `recall_targets()` 가 정한다.
    최종 행 = `ts` 가 가장 늦은 행. `fin` 은 CFS·OFS 두 행이 남을 수 있어 같은 시각이면 받지 않은
    쪽을 고른다(P1). 행이 없는 유닛(키 소진·키 오류 경로 `backfill_dart.py:723-737`)은 받지 않은
    것이다.
    """
    ok: set[Unit] = set()
    missing: dict[Unit, str] = {}
    nodata: set[Unit] = set()
    for u in daily_plan.units:
        rows = [(str(st), str(ts)) for st, ts in con.execute(
            "SELECT status, ts FROM ingest_log "
            "WHERE name=? AND corp_code=? AND bsns_year=? AND reprt_code=?",
            (u.endpoint, u.corp_code, u.bsns_year, u.reprt_code))]
        if not rows:
            missing[u] = "ingest_log 없음"
            continue
        last = max(ts for _st, ts in rows)
        latest = {st for st, ts in rows if ts == last}
        bad = sorted(latest - {"ok", "no_data"})
        first_seen = daily_plan.triggers[u].first_seen
        if bad:
            missing[u] = f"status={bad[0]}"
        elif last < first_seen:
            missing[u] = f"ts {last} < 최초 관측 {first_seen}"
        else:
            ok.add(u)
            if "no_data" in latest:
                nodata.add(u)
    return Received(frozenset(ok), missing, frozenset(nodata))


def _has_table(con: sqlite3.Connection, name: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                       (name,)).fetchone() is not None


def _fin_key(u: Unit) -> tuple[str, str, str]:
    return (u.corp_code, u.bsns_year, u.reprt_code)


def fin_rcept_max(con: sqlite3.Connection, keys: set[tuple[str, str, str]], *,
                  after_rowid: int | None = None,
                  table: str = "dart_fin_raw") -> dict[tuple[str, str, str], str]:
    """재무 유닛 키 (corp, bsns_year, reprt_code) 별 저장된 재무 행의 rcept_no 최댓값.

    `table` 을 주면 같은 요청축 열(`req_*`)을 쓰는 부속 6종 표에도 같은 질의를 건다(N-117).

    `dart_fin_raw`(실측 약 1,540만 행)에는 row_hash 외 색인이 없어 유닛마다 물으면 유닛 수만큼
    풀스캔이다. 그래서 한 번의 질의로 모은다 — 요청축 (연도, 보고서) 쌍으로만 거르고 회사는 여기서
    고른다(자리표시자 수가 회사 수와 무관하다). 색인은 추가하지 않는다(배포 묶음 3 T13).
    `after_rowid` 를 주면 그 rowid 뒤에 적재된 행만 본다 — rowid 표라 새 행은 기존 최댓값 뒤에
    붙으므로 재호출 직후 확인은 풀스캔이 아니다.
    """
    if not keys or not _has_table(con, table):
        return {}
    pairs = sorted({(y, r) for _c, y, r in keys})
    where = " OR ".join("(req_bsns_year = ? AND req_reprt_code = ?)" for _ in pairs)
    args: list[object] = [v for pair in pairs for v in pair]
    if after_rowid is not None:
        where = f"({where}) AND rowid > ?"
        args.append(after_rowid)
    out: dict[tuple[str, str, str], str] = {}
    for c, y, r, m in con.execute(                 # WHERE 는 자리표시자만 조립한다
            "SELECT req_corp_code, req_bsns_year, req_reprt_code, MAX(rcept_no) "
            f"FROM {table} WHERE {where} GROUP BY 1, 2, 3", args):
        key = (str(c), str(y), str(r))
        if key in keys:
            out[key] = str(m or "")
    return out


def _fin_max_rowid(con: sqlite3.Connection) -> int:
    """`dart_fin_raw` rowid 최댓값(표가 없으면 0) — 재호출 뒤 새로 적재된 행만 읽는 기준."""
    if not _has_table(con, "dart_fin_raw"):
        return 0
    return int(con.execute("SELECT COALESCE(MAX(rowid), 0) FROM dart_fin_raw").fetchone()[0])


@dataclass(frozen=True)
class Recall:
    """`recall_targets()` 의 결과 — 다시 부를 유닛과 사유. 세 사유는 서로 겹치지 않는다."""

    received: Received               # 받지 않음(`missing`)은 그대로 다시 부른다
    fin_lag: frozenset[Unit]         # 재무 재확인 — 저장된 재무 판이 계기 공시보다 옛것
    fin_nodata: frozenset[Unit]      # 재무 자료없음 재확인 — 받음 중 no_data 인 재무(N-24 3.2)

    @property
    def units(self) -> list[Unit]:
        return sorted({*self.received.missing, *self.fin_nodata, *self.fin_lag})


def recall_targets(con: sqlite3.Connection, daily_plan: DailyPlan) -> Recall:
    """다시 부를 유닛 = 받지 않음 + 재무 반영 지연 재확인 + 재무 자료없음 재확인. 읽기만 한다.

    T13 · N-23 ② · N-24 3.2(10-07 수정)·3.10. 그 D 의 재호출 범위는 여기서 정한다 - 받지 않음은
    `received()` 의 `missing` 그대로, 자료없음(013)은 `received()` 의 `nodata` 가운데 재무만 다시
    부른다. 접수번호가 아직 표에 없는 공시(재무 포함 - 처음 본 뒤 10일 창)는 `landing_recall()` 이 이것과
    겹치지 않게 따로 가려 상한 안에서 다시 부른다(N-117 - 013 비율로 고르면 마감일 아침 재호출이 1천 건 넘게 는다).
    재무 재확인 = 응답이 있었던(ok) `fin` 유닛 중 저장된 재무 행의 rcept_no 최댓값이 계기 공시
    rcept_no 보다 작은 것. DART 재무 API 는 최신 판만 주므로(`backfill_dart.py:72-74`) 저녁 응답이
    계기 공시를 아직 반영하지 못했으면 다음 런에 다시 부른다. no_data 인 재무 유닛은 이미 자료없음
    재확인으로 부르므로 여기서 빼고, ok 인 재무 유닛이 없으면(그 D 의 첫 런) 원장을 훑지 않는다.
    재확인으로 다시 부를 때 `unlock` 이 저녁의 받음 행을 먼저 지우므로, 그 호출이 실패하면 받음이
    받지 않음으로 바뀌어 완료 판정이 실패한다 — P1 쪽이라 그대로 둔다.
    """
    rec = received(con, daily_plan)
    fin_nodata = frozenset(u for u in rec.nodata if u.endpoint == "fin")
    fins = [u for u in rec.ok - rec.nodata if u.endpoint == "fin"]
    stored = fin_rcept_max(con, {_fin_key(u) for u in fins})
    return Recall(rec, frozenset(u for u in fins
                                 if stored.get(_fin_key(u), "") < daily_plan.triggers[u].rcept_no),
                  fin_nodata)


def fin_still_lagging(con: sqlite3.Connection, daily_plan: DailyPlan,
                      recheck: frozenset[Unit], *, after_rowid: int) -> tuple[Unit, ...]:
    """재확인으로 다시 부른 뒤에도 계기 공시보다 옛 판인 재무 유닛 — 판정엔 넣지 않는다(N-24 3.10).

    재확인 대상은 저장된 판이 이미 계기보다 옛것이었으므로 `after_rowid` 뒤로 새로 적재된 행만 보면
    된다 — 원장을 다시 훑지 않는다.
    """
    new = fin_rcept_max(con, {_fin_key(u) for u in recheck}, after_rowid=after_rowid)
    return tuple(sorted(u for u in recheck
                        if new.get(_fin_key(u), "") < daily_plan.triggers[u].rcept_no))


# ── 2-2. 표에 들어왔는가 (N-117) ─────────────────────────────────────────────────
# DART 는 공시를 목록에 먼저 올리고 상세 API 에는 늦게 반영한다(공식 FAQ: 다음 영업일 안). 그사이 물으면 상세는
# 013 이나 그 공시가 빠진 회사 이력을 주는데 둘 다 받음(`received()`)이다. 그래서 다시 부를지는 상태가 아니라
# **그 공시의 접수번호가 그 표에 들어왔는가**로 정한다. 하루 판정(`check()`)은 지금처럼 `received()` 로 한다 -
# 반영 지연을 FAIL 로 만들면 저녁 판이 전 거래일 공시로 나간다(N-24 3.2 ①과 같은 까닭).
LANDING_DAYS = 10          # 처음 본 뒤 이 날수 동안 다시 묻는다. 넘으면 '끝내 못 받음'(`daily.dart_unlanded`)
# 받음 기록이 이 시간 안에 남은 유닛은 다시 묻지 않는다 - 기준은 런 시작 시각이고 다시 묻기는 런 끝에 돌므로, 실제로는 아침 런과 그 6시간 뒤 첫 낮 런이 묻는다(대개 하루 두 번).
# 영영 안 오는 유닛(원래 자료 없음)을 낮 분할 런마다 부르지 않고, 06:00 에 아직 안 들어온 공시도 그날 안에 다시 묻는다
LANDING_GAP_HOURS = 6
LANDING_MAX_UNITS = 1_500  # 한 런에서 이 까닭으로 다시 부를 유닛 상한(약 1,650콜 · 17분). 나머지는 다음 런이 부른다
# 다시 묻기 전체의 벽시계 마감(초). 06:00 런은 `LANDING_MORNING_BUDGET_S`, 낮 · 저녁 런은 `LANDING_BUDGET_S` - 저녁 판 ·
# 08:10 빌드가 다시 묻기 때문에 늦지 않게 한다. 마감에 밀린 유닛은 받음을 남기지 않았으니 다음 런이 이어서 묻는다
LANDING_BUDGET_S = 180
LANDING_MORNING_BUDGET_S = 600
# 다시 묻는 동안 받음 행은 지우지 않고 상태만 이 표시로 바꾼다 - 백필은 ok · no_data 밖의 상태를 다시 쏜다. 원래 행은
# 같은 트랜잭션에서 `LANDING_SAVED` 에 옮겨 둔다. 그래서 중간에 죽어도(Ctrl-C · kill) 행 수가 줄지 않아 stage C3
# (`stg_units_dart` append_only)가 멈추지 않고, `restore_landing()` 이 다음 런 시작 · 08:10 빌드 앞에서 받음을 되살린다
LANDING_MARK = "landing_recheck"
LANDING_SAVED = "ingest_log_landing_saved"

# 원장 표 이름(SoT = `backfill_dart.py` SPEC 의 tbl. 드리프트는 테스트가 잡는다)
ENDPOINT_TABLE: dict[str, str] = {
    "fin": "dart_fin_raw", "dividend": "dart_dividend", "shares": "dart_shares",
    "capital": "dart_capital", "tesstk": "dart_tesstk", "hyslr": "dart_hyslr", "audit": "dart_audit",
    "elestock": "dart_elestock", "majorstock": "dart_majorstock",
    "tsstkAqDecsn": "dart_tsstk_aq_decsn", "piicDecsn": "dart_piic_decsn",
    "cvbdIsDecsn": "dart_cvbd_is_decsn", "ctrcvsBgrq": "dart_ctrcvs_bgrq", "dfOcr": "dart_df_ocr",
    "dsRsOcr": "dart_ds_rs_ocr", "bnkMngtPcbg": "dart_bnk_mngt_pcbg", "fricDecsn": "dart_fric_decsn",
    "pifricDecsn": "dart_pifric_decsn", "crDecsn": "dart_cr_decsn", "cmpMgDecsn": "dart_cmp_mg_decsn",
    "cmpDvDecsn": "dart_cmp_dv_decsn", "cmpDvmgDecsn": "dart_cmp_dvmg_decsn",
    "stkExtrDecsn": "dart_stk_extr_decsn", "tsstkDpDecsn": "dart_tsstk_dp_decsn",
    "bdwtIsDecsn": "dart_bdwt_is_decsn", "exbdIsDecsn": "dart_exbd_is_decsn",
    "tsstkAqTrctrCnsDecsn": "dart_tsstk_aq_trctr_cns_decsn",
    "tsstkAqTrctrCcDecsn": "dart_tsstk_aq_trctr_cc_decsn"}
# 주요사항보고서 제목(괄호 안, 띄어쓰기 · 가운데점을 뺀 것) → 그 공시가 줄을 남기는 표. 여기 없는 제목(타법인주식
# 양수 · 소송 · 자기전환사채 매도 등)은 받는 표가 없어 따라가지 않는다 - 9-01 ~ 12-24 상장사 목록에서 이 19개 밖의
# 제목은 표에 들어온 것이 0건이었다. 부르는 범위(19종 전부)는 그대로다(findings B §8-2).
MAJOR_TITLE_ENDPOINT: dict[str, str] = {
    "자기주식취득결정": "tsstkAqDecsn", "유상증자결정": "piicDecsn", "전환사채권발행결정": "cvbdIsDecsn",
    "회생절차개시신청": "ctrcvsBgrq", "부도발생": "dfOcr", "해산사유발생": "dsRsOcr",
    "채권은행등의관리절차개시": "bnkMngtPcbg", "무상증자결정": "fricDecsn", "유무상증자결정": "pifricDecsn",
    "감자결정": "crDecsn", "회사합병결정": "cmpMgDecsn", "회사분할결정": "cmpDvDecsn",
    "회사분할합병결정": "cmpDvmgDecsn", "주식교환이전결정": "stkExtrDecsn", "자기주식처분결정": "tsstkDpDecsn",
    "신주인수권부사채권발행결정": "bdwtIsDecsn", "교환사채권발행결정": "exbdIsDecsn",
    "자기주식취득신탁계약체결결정": "tsstkAqTrctrCnsDecsn", "자기주식취득신탁계약해지결정": "tsstkAqTrctrCcDecsn"}
# 표에 줄이 생기지 않는 공시. 첨부정정은 2015 ~ 2026 주요사항 2,134건 중 0건, 자회사 공시는 1,281건 중 11건이
# 들어왔다(정기보고서 첨부정정도 9-01 뒤 5건 중 0건)
NO_ROW_PREFIX = "첨부정정"
NO_ROW_TOKENS: tuple[str, ...] = ("자회사의주요경영사항", "종속회사의주요경영사항")
_TITLE_RE = re.compile(r"주요사항보고서\(([^)]*)\)")
_SQUEEZE_RE = re.compile(r"[\s·ㆍᆞ]")
_CHUNK = 500               # IN 자리표시자 묶음 크기


def _squeeze(text: str) -> str:
    return _SQUEEZE_RE.sub("", text)


def major_title(c: Classified) -> str:
    """주요사항보고서 제목을 띄어쓰기 · 가운데점 없이. 제목이 없으면 빈 문자열."""
    m = _TITLE_RE.search(c.nm_clean)
    return _squeeze(m.group(1)) if m else ""


def landing_endpoints(c: Classified) -> tuple[str, ...]:
    """이 공시가 줄을 남길 표의 엔드포인트. 줄이 생기지 않는 종류는 빈 튜플이다."""
    if NO_ROW_PREFIX in c.prefixes or any(t in _squeeze(c.nm_clean) for t in NO_ROW_TOKENS):
        return ()
    if c.kind is Kind.PERIODIC:
        return PERIODIC_ENDPOINTS if c.resolved else ()
    if c.kind is Kind.HOLDER:
        return ("majorstock",) if HOLDER_TOKENS[0] in _squeeze(c.nm_clean) else ("elestock",)
    if c.kind is Kind.MAJOR:
        ep = MAJOR_TITLE_ENDPOINT.get(major_title(c))
        return (ep,) if ep else ()
    return ()


@dataclass(frozen=True)
class Unlanded:
    """처음 본 지 `LANDING_DAYS` 안인데 접수번호가 아직 표에 없는 공시 하나."""

    rcept_no: str
    first_seen: str
    units: tuple[Unit, ...]          # 들어오지 않은 표의 유닛만


def _rcept_present(con: sqlite3.Connection, table: str, rcept_nos: Iterable[str]) -> set[str]:
    if not _has_table(con, table):
        return set()
    nos = sorted(set(rcept_nos))
    out: set[str] = set()
    for i in range(0, len(nos), _CHUNK):
        part = nos[i:i + _CHUNK]
        out |= {str(r[0]) for r in con.execute(           # IN 절은 자리표시자만 조립한다
            f"SELECT DISTINCT rcept_no FROM {table} WHERE rcept_no IN ({','.join('?' * len(part))})", part)}
    return out


def _later_corrections(con: sqlite3.Connection, filings: Sequence[tuple[str, str, Classified]]
                       ) -> dict[str, list[str]]:
    """주요사항 공시마다 같은 회사 · 같은 제목의 더 늦은 `[기재정정]` 접수번호. DART 주요사항 API 는 마지막
    기재정정 본만 주므로 원본 번호는 정정본이 나온 뒤로 영영 안 들어온다 - 정정본이 들어왔으면 받은 것이다.
    정정이 아닌 새 결정(두 번째 유상증자)은 같은 건으로 묶지 않는다."""
    if not filings:
        return {}
    since = min(rno for rno, _corp, _c in filings)[:8]
    corps = {corp for _rno, corp, _c in filings}
    later: dict[tuple[str, str], list[str]] = {}
    for rno, corp, nm in con.execute(
            "SELECT DISTINCT rcept_no, corp_code, report_nm FROM dart_disclosure "
            "WHERE rcept_dt >= ? AND report_nm LIKE '%기재정정%' AND report_nm LIKE '%주요사항보고서%'",
            (since,)):
        if str(corp) in corps:
            later.setdefault((str(corp), major_title(classify(str(nm)))), []).append(str(rno))
    return {rno: [x for x in later.get((corp, major_title(c)), []) if x > rno] for rno, corp, c in filings}


def unlanded(con: sqlite3.Connection, since_ts: str) -> list[Unlanded]:
    """`since_ts` 이후 처음 본 상장사 공시 가운데 접수번호가 아직 표에 없는 것. 읽기만 한다.

    들어왔다 = 지분(임원 · 5%)은 그 접수번호가 표에 있다. 주요사항은 그 번호나 같은 회사 · 같은 제목의 더 늦은
    기재정정 번호가 표에 있다. 정기보고서는 그 (회사, 연도, 보고서) 행의 접수번호 최댓값이 공시 번호 이상이다 -
    재무 API 는 마지막 판만 주므로(`recall_targets()` 의 재무 재확인과 같은 잣대) 부속 6종에도 같이 건다.
    """
    rows = seen_since(con, since_ts)
    acc: dict[str, str] | None = None
    filings: list[tuple[str, str, str, Classified, tuple[str, ...]]] = []
    for rno, corp, nm, _d, seen in rows:
        if not (len(corp) == 8 and corp.isdigit()):
            continue
        c = classify(nm)
        if c.kind is Kind.PERIODIC and c.bsns_year is not None and c.reprt_code not in ("11011", "11012"):
            if acc is None:
                acc = _acc_mt_by_corp(con)
            c = _with_acc_mt(c, acc.get(corp))
        eps = landing_endpoints(c)
        if eps:
            filings.append((rno, corp, seen, c, eps))

    corrections = _later_corrections(con, [(rno, corp, c) for rno, corp, _seen, c, _eps in filings
                                           if c.kind is Kind.MAJOR])
    present: dict[str, set[str]] = {}
    for ep in sorted({*HOLDER_ENDPOINTS, *MAJOR_ENDPOINTS}):
        nos = {x for rno, _corp, _seen, _c, eps in filings if ep in eps
               for x in (rno, *corrections.get(rno, ()))}
        present[ep] = _rcept_present(con, ENDPOINT_TABLE[ep], nos) if nos else set()
    keys = {(corp, c.bsns_year or "", c.reprt_code or "") for _rno, corp, _seen, c, _eps in filings
            if c.kind is Kind.PERIODIC}
    stored = {ep: fin_rcept_max(con, keys, table=ENDPOINT_TABLE[ep]) for ep in PERIODIC_ENDPOINTS} if keys else {}

    out: list[Unlanded] = []
    for rno, corp, seen, c, eps in filings:
        if c.kind is Kind.PERIODIC:
            key = (corp, c.bsns_year or "", c.reprt_code or "")
            units = tuple(Unit(ep, *key) for ep in eps if stored[ep].get(key, "") < rno)
        else:
            nos = {rno, *corrections.get(rno, ())}
            units = tuple(Unit(ep, corp, "", "") for ep in eps if not nos & present[ep])
        if units:
            out.append(Unlanded(rno, seen, units))
    return out


def _landing_rank(u: Unit) -> int:
    """상한에 걸릴 때 먼저 부를 순서 - 재무, 지분, 주요사항, 부속 6종."""
    if u.endpoint == "fin":
        return 0
    if u.endpoint in HOLDER_ENDPOINTS:
        return 1
    return 2 if u.endpoint in MAJOR_ENDPOINTS else 3


@dataclass(frozen=True)
class LandingRecall:
    """`landing_recall()` 의 결과 - 표에 안 들어와 이번 런에 다시 부를 유닛."""

    units: tuple[Unit, ...]
    n_filings: int                   # 아직 묻지 않은 표 미반영 공시 수(상한에 밀린 유닛만 가진 공시도 센다. 이번 런 재호출 · 최근에 물은 유닛만 가진 공시는 뺀다)
    n_deferred: int                  # 상한에 걸려 다음 런으로 넘긴 유닛 수


def landing_recall(con: sqlite3.Connection, since_ts: str, *, already: Iterable[Unit] = (),
                   seen_before: str | None = None, asked_since: str | None = None,
                   max_units: int = LANDING_MAX_UNITS) -> LandingRecall:
    """표에 안 들어온 공시의 유닛을 다시 부를 목록으로. `already`(이번 런에 이미 부를 유닛)는 빼고 센다.

    `seen_before`(런은 오늘 KST 자정)보다 먼저 본 공시만 고른다 - DART 는 다음 영업일 안에 반영하고, 9-01 ~ 12-24
    의 늦은 반영은 모두 하루 넘게 뒤의 호출에서 들어왔다. 같은 날 다시 물어 봐야 호출만 늘고 저녁 판이 늦는다.
    `asked_since`(런은 `LANDING_GAP_HOURS` 전) 뒤에 받음(ok · no_data) 기록이 남은 유닛은 뺀다. 다시 묻다 실패한
    유닛은 `ask_again()` 이 옛 기록을 되돌리므로 다음 런이 또 묻는다. 상한을 넘으면 재무 → 지분 → 주요사항 → 부속 순,
    같은 순위는 먼저 본 공시부터 부르고 나머지는 다음 런이 부른다.
    """
    skip = set(already)
    if asked_since is not None and _has_table(con, "ingest_log"):
        skip |= {Unit(*r) for r in con.execute(
            "SELECT DISTINCT name, corp_code, bsns_year, reprt_code FROM ingest_log WHERE ts >= ? "
            "AND status IN ('ok','no_data')", (asked_since,))}
    pending = [f for f in unlanded(con, since_ts) if seen_before is None or f.first_seen < seen_before]
    first: dict[Unit, str] = {}
    for f in pending:
        for u in f.units:
            if u not in skip and (u not in first or f.first_seen < first[u]):
                first[u] = f.first_seen
    order = sorted(first, key=lambda u: (_landing_rank(u), first[u], u))
    n_filings = sum(1 for f in pending if any(u not in skip for u in f.units))
    return LandingRecall(tuple(order[:max_units]), n_filings, max(0, len(order) - max_units))


# ── 3. 종결 해제 ─────────────────────────────────────────────────────────────────
def unlock(con: sqlite3.Connection, units: Iterable[Unit]) -> int:
    """대상 유닛의 `ingest_log` 행을 지운다. 지운 행수를 돌려준다.

    `ok` 는 축 무관 영구 종결이라(`backfill_dart.py:674-681`) 행이 남아 있으면 정정본도
    신규 DS005 사건도 영원히 안 들어온다. `fs_div` 는 **키에서 뺀다** — 백필의 `done` 집합이
    `(name, corp, bsns_year, reprt_code)` 4튜플이라 `fin` 의 CFS/OFS 두 행 중 하나만 남으면
    그 유닛이 되살아나지 않는다.
    """
    n = 0
    for u in units:
        cur = con.execute(
            "DELETE FROM ingest_log WHERE name=? AND corp_code=? AND bsns_year=? AND reprt_code=?",
            (u.endpoint, u.corp_code, u.bsns_year, u.reprt_code))
        n += cur.rowcount
    con.commit()
    return n


_KEY4 = "name=? AND corp_code=? AND bsns_year=? AND reprt_code=?"
_RECEIVED_SQL = "status IN ('ok','no_data')"


def hold_landing(con: sqlite3.Connection, units: Iterable[Unit]) -> int:
    """다시 묻기 전에 받음(ok · no_data)이 있는 유닛의 행을 모두 `LANDING_SAVED` 에 옮겨 두고 받음 행의 상태만
    `LANDING_MARK` 로 바꾼다. 바꾼 행수.

    한 트랜잭션이라 중간에 죽으면 아무것도 바뀌지 않는다. 행은 지우지 않는다 - `unlock()` 과 달리 행 수가 그대로다.
    키는 `unlock()` 과 같은 4튜플(`fs_div` 무시)이다. 받지 않음 행(fin 의 다른 `fs_div` 오류 등)도 함께 옮겨 두어야
    되돌릴 때 다시 묻기 전 행을 그대로 되살린다."""
    con.execute(f"CREATE TABLE IF NOT EXISTS {LANDING_SAVED} ("
                "name TEXT NOT NULL, corp_code TEXT NOT NULL, bsns_year TEXT NOT NULL DEFAULT '', "
                "reprt_code TEXT NOT NULL DEFAULT '', fs_div TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, "
                "n_rows INTEGER NOT NULL, note TEXT, ts TEXT NOT NULL, "
                "PRIMARY KEY (name, corp_code, bsns_year, reprt_code, fs_div))")
    n = 0
    try:
        for u in units:
            k = (u.endpoint, u.corp_code, u.bsns_year, u.reprt_code)
            if con.execute(f"SELECT 1 FROM ingest_log WHERE {_KEY4} AND {_RECEIVED_SQL}", k).fetchone() is None:
                continue
            con.execute(f"INSERT OR REPLACE INTO {LANDING_SAVED} SELECT * FROM ingest_log WHERE {_KEY4}", k)
            n += con.execute(f"UPDATE ingest_log SET status=? WHERE {_KEY4} AND {_RECEIVED_SQL}",
                             (LANDING_MARK, *k)).rowcount
        con.commit()
    except BaseException:
        con.rollback()
        raise
    return n


def restore_landing(con: sqlite3.Connection) -> int:
    """`hold_landing()` 이 옮겨 둔 행을 되돌린다. 되돌린 유닛 수. 한 트랜잭션이고 몇 번 불러도 같다.

    다시 물어 받음(ok · no_data)이 온 유닛은 그 답을 두고, 표시만 남은 행은 원래 행으로 되돌린다(행을 지우지 않는다,
    최종 행은 새 답). 답이 안 온 유닛(실패 · 마감 · 중단)은 옮겨 둔 행을 모두 그대로 되살리고, 그 호출이 다른 `fs_div`
    로 새로 남긴 행만 지운다 - 남겨 두면 최종 행이 실패라 그 유닛이 받지 않음(`received()`)으로 보여 같은 D 의 판정이
    바뀐다. 그래서 행 수는 다시 묻기 전보다 줄지 않는다."""
    if not _has_table(con, LANDING_SAVED):
        return 0
    try:
        keys = con.execute(f"SELECT DISTINCT name, corp_code, bsns_year, reprt_code FROM {LANDING_SAVED}").fetchall()
        for k in keys:
            saved = con.execute(f"SELECT * FROM {LANDING_SAVED} WHERE {_KEY4}", k).fetchall()
            answered = con.execute(f"SELECT 1 FROM ingest_log WHERE {_KEY4} AND {_RECEIVED_SQL}", k).fetchone()
            if answered is None:
                fs = [r[4] for r in saved]
                con.execute(f"DELETE FROM ingest_log WHERE {_KEY4} AND fs_div NOT IN ({','.join('?' * len(fs))})",
                            (*k, *fs))
            for row in saved:
                cur = con.execute(f"SELECT status FROM ingest_log WHERE {_KEY4} AND fs_div=?", (*k, row[4])).fetchone()
                if answered is None or cur is None or cur[0] == LANDING_MARK:
                    con.execute(f"INSERT OR REPLACE INTO ingest_log VALUES ({','.join('?' * len(row))})", row)
            con.execute(f"DELETE FROM {LANDING_SAVED} WHERE {_KEY4}", k)
        con.commit()
    except BaseException:
        con.rollback()
        raise
    return len(keys)


@dataclass(frozen=True)
class AskedAgain:
    """`ask_again()` 의 결과."""

    rcs: tuple[int, ...]             # 실행마다 rc
    n_held: int                      # 표시로 바꾼 받음 행수(`hold_landing()`)
    n_cut: int                       # 마감에 밀려 묻지 못한 유닛 수 - 다음 런이 이어서 묻는다


def ask_again(con: sqlite3.Connection, home: str, units: Sequence[Unit], *, dry_run: bool, limit: int,
              budget_s: float = LANDING_BUDGET_S, bond_trust_deadline: float | None = None) -> AskedAgain:
    """표 미반영 다시 묻기(N-117 ⑦). 하루 판정을 낸 뒤에 부른다.

    그룹마다 받음 행을 표시로 바꾸고(`hold_landing()`) 백필을 부른 뒤, 끝나면(예외 · Ctrl-C 에도) `restore_landing()` 으로
    되돌린다 - 답이 안 온 유닛은 받음이 그대로라 같은 D 의 다음 런 판정이 바뀌지 않는다. 프로세스가 죽으면 다음 런 시작 ·
    08:10 빌드 앞의 되돌리기가 한다. 전체는 `budget_s` 초에서 끊는다. 사채 · 신탁 4종은 N-91 처럼 런의 D 부분과 합쳐
    3분(`bond_trust_deadline`, monotonic)에서 끊는다.

    `units` 는 `landing_recall()` 이 낸 순서(재무 → 지분 → 주요사항 → 부속, 같은 순위는 먼저 본 공시부터)다. 마감에 걸릴 때
    그 순서가 지켜지게 그룹도 그 순서로 부른다 - 그룹 안 가장 앞선 유닛의 (순위, 자리). D 부분의 `group_units()` 순서는
    그대로다. '못 물음'(`n_cut`)은 시작하지 못한 그룹의 유닛과, 시간이 다 되어 끊긴 그룹에서 받음을 남기지 못한 유닛이다."""
    rcs: list[int] = []
    n_held = n_cut = 0
    end = time.monotonic() + budget_s
    pos = {u: i for i, u in enumerate(units)}
    groups = sorted(group_units(units), key=lambda g: min(
        (_landing_rank(u), pos.get(u, len(pos))) for u in (Unit(ep, c, g[0], g[1]) for ep in g[2] for c in g[3])))
    try:
        with tempfile.TemporaryDirectory(prefix="dart_landing_") as tmpdir:
            for i, (year, reprt, eps, corps) in enumerate(groups):
                use = corps[:limit] if dry_run else corps
                if not use:
                    continue
                now = time.monotonic()
                timeout_s = end - now
                if eps[0] in BOND_TRUST_ENDPOINTS:
                    if bond_trust_deadline is None:
                        bond_trust_deadline = now + BOND_TRUST_TIMEOUT_S
                    timeout_s = min(timeout_s, bond_trust_deadline - now)
                if timeout_s <= 0:
                    n_cut += len(use) * len(eps)
                    continue
                if not dry_run:
                    n_held += hold_landing(con, [Unit(ep, c, year, reprt) for ep in eps for c in use])
                path = _write_corps(tmpdir, f"{i:03d}", use)
                rc = _exec(_backfill_cmd(home, path, eps, year, reprt), cwd=home, timeout_s=timeout_s)
                rcs.append(rc)
                if rc == _RC_TIMEOUT and not dry_run:   # 끊긴 그룹 - 받음을 남기지 못한 유닛만(다른 실패와 섞지 않는다)
                    n_cut += sum(con.execute(f"SELECT 1 FROM ingest_log WHERE {_KEY4} AND {_RECEIVED_SQL}",
                                             (ep, c, year, reprt)).fetchone() is None for ep in eps for c in use)
    finally:
        if not dry_run:
            restore_landing(con)
    return AskedAgain(tuple(rcs), n_held, n_cut)


# ── 4. 예산 ──────────────────────────────────────────────────────────────────────
def kst_midnight_utc(con: sqlite3.Connection) -> str:
    """오늘 KST 자정을 `dart_call_log.ts` 와 같은 UTC 축으로. `backfill_docs.kst_cut` 과 동일."""
    row = con.execute(
        "SELECT strftime('%Y-%m-%dT%H:%M:%S','now','+9 hours','start of day','-9 hours')"
    ).fetchone()
    if row is None or row[0] is None:
        raise RuntimeError("sqlite strftime returned no row for the KST midnight cut")
    return str(row[0])


def budget(con: sqlite3.Connection, *, since_ts: str,
           limit: int | None = None) -> BudgetStatus:
    """창 안의 키별 콜 수. 우리 키 합계와 `kael` 을 따로 센다(findings B §7-5)."""
    counts = {str(k): int(n) for k, n in con.execute(
        "SELECT key_id, COUNT(*) FROM dart_call_log WHERE ts > ? GROUP BY key_id", (since_ts,))}
    return BudgetStatus(ours=sum(v for k, v in counts.items() if k != KAEL_KEY_ID),
                        kael=counts.get(KAEL_KEY_ID, 0),
                        limit=OUR_QUOTA_LIMIT if limit is None else limit, since_ts=since_ts)


# ── 5. 완료 판정 (findings B §7-1 ① · §7-2 · §7-3) ────────────────────────────────
def check(con: sqlite3.Connection, daily_plan: DailyPlan, *,
          trading_day: bool = True, list_gate: bool = True,
          swept_since: str | None = None) -> tuple[Gate, ...]:
    """"하루가 끝났는가" 판정. 근거는 **원장 행과 상세 유닛 수신**(`received()`)이다.

    plan 의 전 유닛 — 정기 7종 · DS005 15종 · 지분 2종 — 이 받았는지 본다(N-24 3.4: DS005
    '아무 1종' 통과는 폐지). 사채·자사주 신탁 4종은 종류마다 따로 보고 하루 판정에서는 뺀다
    (`required=False`). 콜 기록(`dart_call_log`)은 근거로 쓰지 않는다 — 실패한 콜·한도(020) 콜도 기록은 남고, 같은 D 의 두 번째 런은 받은 유닛을 다시 부르지 않는다(T13). 어제 이미 ok
    였던 유닛이 통과하는 것(DEFECT-B01 의 우려)은 `received()` 의 `ts ≥ 최초 관측` 이 막는다.

    `filings` 는 공시 목록을 다 받았는지다 — 건수가 아니라 목록 스윕이 DART 총건수와 대조를 통과했는지로
    본다(`daily.dart_list`). `swept_since` 는 이번 런 스윕의 시작 시각이고(그 뒤의 기록이어야 한다), 스윕 없는
    런은 None 이다. `list_gate=False`(낮 분할 수집)면 `filings` 를 뺀다 — 낮 스윕이 못 마쳐도 18:05 저녁 런이
    다시 받고 거기서 판정한다.
    """
    rec = received(con, daily_plan)

    def of(endpoints: tuple[str, ...]) -> list[Unit]:
        return [u for u in daily_plan.units if u.endpoint in endpoints]

    listed = ((_gate_filings(con, daily_plan, trading_day=trading_day, swept_since=swept_since),)
              if list_gate else ())
    return (*listed,
            _gate_received("periodic_followed", of(PERIODIC_ENDPOINTS), rec,
                           unresolved=daily_plan.unresolved),
            _gate_received("major_followed", of(DS005_ENDPOINTS), rec),
            _gate_received("holder_followed", of(HOLDER_ENDPOINTS), rec),
            _gate_docs(con, daily_plan),
            # 종류마다 관문 하나 — 표본이 잘려도 못 받은 종류의 이름이 기록에 다 남는다
            *(replace(_gate_received(ep, of((ep,)), rec), required=False)
              for ep in BOND_TRUST_ENDPOINTS))


def _gate_filings(con: sqlite3.Connection, daily_plan: DailyPlan, *, trading_day: bool,
                  swept_since: str | None) -> Gate:
    # 건수는 기록만 한다. 상장사 건수는 고유 공시로 센다 — 재스윕이 같은 공시를 다른 req_page_no 로 한 번 더
    # 적재한다(09-30 행 1,262 · 고유 725, N-24 3.5)
    row = con.execute(
        "SELECT COUNT(DISTINCT rcept_no), "
        "COUNT(DISTINCT CASE WHEN stock_code <> '' THEN rcept_no END) "
        "FROM dart_disclosure WHERE rcept_dt = ?", (daily_plan.date,)).fetchone()
    n_filings, n_listed = (0, 0) if row is None else (int(row[0]), int(row[1]))
    metrics = {"n_filings": n_filings, "n_listed": n_listed}
    if not trading_day:
        return Gate("filings", True, f"non-trading day, n_filings={n_filings} (0 is normal)",
                    metrics)
    sweep = dart_list.list_sweep(con, daily_plan.date, since_ts=swept_since)
    return Gate("filings", sweep.ok,
                f"{sweep.describe()} n_filings={n_filings} n_listed={n_listed} date={daily_plan.date}",
                metrics)


def _gate_received(name: str, units: Sequence[Unit], rec: Received, *,
                   unresolved: Sequence[tuple[str, str]] | None = None) -> Gate:
    """한 종류의 유닛이 전부 받았는가. 정기보고서는 라벨 미해석 공시(`unresolved`)가 있어도
    실패다 — 유닛을 만들지 못한 공시라 '받았다' 를 물을 수조차 없다."""
    missing = [(u, rec.missing[u]) for u in units if u in rec.missing]
    n_ok = len(units) - len(missing)
    metrics = {"n_units": len(units), "n_received": n_ok}
    detail = f"units={len(units)} received={n_ok}"
    if unresolved is not None:
        metrics["n_unresolved"] = len(unresolved)
        detail += f" unresolved={len(unresolved)}"
    sample = [(u.endpoint, u.corp_code, u.bsns_year, u.reprt_code, why) for u, why in missing[:5]]
    return Gate(name, not missing and not unresolved,
                f"{detail} missing={sample}{'…' if len(missing) > 5 else ''}", metrics)


# 대상 = 수집기 우선순위 술어의 합(`doc_targets` — 수집기 · 원장 건전성과 같은 술어)
_DOC_TARGET_SQL = f"""
WITH tgt AS ({doc_targets.TARGETS_ON_DATE_SQL})
SELECT COUNT(*),
       COALESCE(SUM(CASE WHEN s.zip_ok = 1 THEN 1 ELSE 0 END), 0),
       COALESCE(SUM(CASE WHEN s.rcept_no IS NULL THEN 1 ELSE 0 END), 0),
       COALESCE(SUM(CASE WHEN s.zip_ok = 0 AND COALESCE(s.http_status,'') <> '014'
                         THEN 1 ELSE 0 END), 0)
FROM tgt t LEFT JOIN doc_store s USING (rcept_no)
"""


def _gate_docs(con: sqlite3.Connection, daily_plan: DailyPlan) -> Gate:
    row = con.execute(_DOC_TARGET_SQL, (daily_plan.date,)).fetchone()
    n_target, n_ok, n_never, n_bad = (0, 0, 0, 0) if row is None else tuple(int(x) for x in row)
    metrics = {"n_target": n_target, "n_ok": n_ok, "n_never_tried": n_never,
               "n_failed_other": n_bad}
    # `http_status='014'`(DART 파일없음, 전부 정정공시)는 허용 실패다 — findings B §2-2.
    return Gate("documents", n_never == 0 and n_bad == 0,
                f"n_target={n_target} n_ok={n_ok} n_never_tried={n_never} "
                f"n_failed_other={n_bad} (014 는 허용)", metrics)


# ── 6. 하위 도구 실행 ────────────────────────────────────────────────────────────
def _exec(cmd: Sequence[str], *, cwd: str, timeout_s: float | None = None) -> int:
    """하위 도구 1회 실행. 표준출력은 상속한다(크론 로그에 그대로 남는다).

    `timeout_s` 를 넘기면 하위 프로세스를 끝내고(SIGKILL) `_RC_TIMEOUT` 을 돌려준다.
    테스트는 이 함수를 갈아끼워 실제 콜 없이 인자만 기록한다.
    """
    print("  $ " + " ".join(cmd), flush=True)
    try:
        return subprocess.run(list(cmd), cwd=cwd, check=False, timeout=timeout_s).returncode
    except subprocess.TimeoutExpired:
        print("  시간 상한을 넘겨 끊음", flush=True)
        return _RC_TIMEOUT


def to_date(date_yyyymmdd: str) -> dt.date:
    """'YYYYMMDD' → date. 시각축이 없는 값이라 naive datetime 을 거치지 않는다."""
    if not re.fullmatch(r"\d{8}", date_yyyymmdd):
        raise ValueError(f"date must be 8 digits YYYYMMDD: got {date_yyyymmdd!r}")
    return dt.date(int(date_yyyymmdd[:4]), int(date_yyyymmdd[4:6]), int(date_yyyymmdd[6:]))


# 직전 분기를 함께 쓸어담는 기간(일). 접수일이 지난 공시가 뒤늦게 목록에 나타난다 — 09-10 스윕에서
# 08-25 접수 8건이 처음 나타났다(검수 D H3, 16일 지연). 분기 첫 30일은 직전 분기 창도 page 1 부터
# 다시 받는다(`sweep_disclosure --lookback-days`). 비용은 그 기간에 하루 ≈600콜.
SWEEP_LOOKBACK_DAYS = 30


def sweep_from_for(date_yyyymmdd: str, lookback_days: int = SWEEP_LOOKBACK_DAYS) -> str:
    """D − lookback 이 속한 표준 분기 창부터. 좁히면 창 id 가 달라져 원장에 중복 적재된다
    (`sweep_disclosure.py:82-90` 주석)."""
    d = to_date(date_yyyymmdd) - dt.timedelta(days=lookback_days)
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


def _ep_rank(endpoint: str) -> tuple[int, str]:
    return (_EP_ORDER.get(endpoint, len(_EP_ORDER)), endpoint)


def group_units(units: Iterable[Unit]) -> list[tuple[str, str, tuple[str, ...], tuple[str, ...]]]:
    """`(bsns_year, reprt_code, endpoints, corps)` 로 묶는다 — subprocess 횟수를 최소화한다.

    `backfill_dart.py` 는 corps × endpoints 를 교차로 돈다. 그래서 corp 집합이 **정확히 같은**
    엔드포인트끼리만 한 호출로 묶을 수 있다. 정기보고서 7종·DS005 15종·지분 2종은 각각
    같은 corp 집합에서 나오므로 실제로는 (연도, 보고서종류) 그룹당 1회로 접힌다.
    사채·자사주 신탁 4종은 corp 집합이 같아도 따로, 맨 뒤에 부른다 — 백필은 한 실행 안에서 키를
    접으므로(한도·남용 판정) 같은 실행이면 새 종류의 오류가 기존 종류까지 막는다.

    순서는 **corp_year 축(정기보고서) 먼저**다. 반기·사업보고서 마감일에는 정기보고서가
    ~18,200콜로 그날 예산의 대부분을 차지하는데(findings B §3-5), 값싼 DS005 를 앞에 두면
    한도에 걸렸을 때 정작 재무가 통째로 밀린다.
    """
    by_axis: dict[tuple[str, str], dict[str, set[str]]] = {}
    for u in units:
        by_axis.setdefault((u.bsns_year, u.reprt_code), {}).setdefault(u.endpoint, set()) \
            .add(u.corp_code)
    out: list[tuple[str, str, tuple[str, ...], tuple[str, ...]]] = []
    for (year, reprt), by_ep in sorted(by_axis.items(), key=lambda kv: (not kv[0][0], kv[0])):
        merged: dict[tuple[bool, tuple[str, ...]], list[str]] = {}
        for ep in sorted(by_ep, key=_ep_rank):
            merged.setdefault((ep in BOND_TRUST_ENDPOINTS, tuple(sorted(by_ep[ep]))), []).append(ep)
        for (_last, corps_key), eps in sorted(merged.items()):
            out.append((year, reprt, tuple(eps), corps_key))
    return out


def _backfill_cmd(home: str, corps_path: str, endpoints: Sequence[str],
                  bsns_year: str, reprt_code: str) -> list[str]:
    cmd = [sys.executable, os.path.join(home, "src", "backfill_dart.py"),
           "--corps", corps_path, "--only", ",".join(endpoints),
           "--quota-window", "midnight"]
    if bsns_year:                      # corp·corp_range 축은 연도축이 없다 — 인자를 주지 않는다
        cmd += ["--years", bsns_year, "--reprt", reprt_code]
    return cmd


def _write_corps(tmpdir: str, tag: str, corps: Sequence[str]) -> str:
    """`--corps` 목록 파일. 탭이 없으면 `backfill_dart.py:585-595` 가 상장구간 게이팅을 끈다."""
    path = os.path.join(tmpdir, f"corps_{tag}.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(corps) + "\n")
    return path


# ── 7. 러너 ──────────────────────────────────────────────────────────────────────
_REQUIRED_TABLES = ("dart_disclosure", "ingest_log", "dart_call_log", "doc_store")


def _late_window(prior_ts: str | None, started_ts: str,
                 sweep_started_ts: str | None) -> tuple[str | None, str]:
    """(b) 창 시작과 출처 = 그 D 의 첫 dart 런 시작(앞선 런이 없으면 이번 런 시작)과 이번 스윕
    시작 중 이른 쪽. 스윕이 없는 런은 앞선 런이 본 것만 따른다 — 앞선 런도 없으면 (None, "없음"),
    (b) 는 빈 집합이다.
    """
    if sweep_started_ts is None:
        return (prior_ts, "첫 런 시작") if prior_ts else (None, "없음")
    if prior_ts:
        first, source = prior_ts, "첫 런 시작"
    else:
        first, source = started_ts, "이번 런 시작"
    return (first, source) if first <= sweep_started_ts else (sweep_started_ts, "스윕 시작")


def _late_text(since: str | None, source: str) -> str:
    return f"late 창 {since or '-'} ({source})"


def _open_dart(db_path: str) -> sqlite3.Connection:
    con = sqlite3.connect(db_path, timeout=60)
    con.execute("PRAGMA busy_timeout=60000")
    have = {str(r[0]) for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    missing = [t for t in _REQUIRED_TABLES if t not in have]
    if missing:
        con.close()
        raise RuntimeError(f"dart.db is missing tables {missing} — db={db_path} "
                           f"present={sorted(have)[:10]}; run the backfill tools once first")
    return con


def default_home() -> str:
    return os.environ.get("QL_HOME") or os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def run(date_yyyymmdd: str, *, home: str, skip_sweep: bool = False,
        sweep_from: str | None = None, max_docs: int = DEFAULT_MAX_DOCS,
        dry_run: bool = False, limit: int = 5, trading_day: bool = True,
        intraday: bool = False, landing_budget_s: float = LANDING_BUDGET_S) -> DartDailyResult:
    """D일 증분 1회. 순서 = 스윕 → 계획 → 다시 부를 유닛 → 종결 해제 → 상세 재호출 → 문서 → 판정 → 표 미반영 다시 묻기.

    다시 부를 유닛은 받지 않은 유닛 + 재무 반영 지연 재확인 + 재무 자료없음 재확인(`recall_targets()`)과,
    어제까지 처음 본 지 `LANDING_DAYS` 안인데 접수번호가 아직 표에 없는 공시의 유닛(`landing_recall()`, N-117 -
    상한 `LANDING_MAX_UNITS`, 판정을 낸 뒤 따로 풀고 불러 하루 판정에 넣지 않는다)이다. 같은 D 의 두 번째 런(06:00)이 저녁에 받은
    유닛을 전량 다시 부르지 않는다(배포 묶음 3 A-04). `skip_sweep` 이면 뒤쪽은 부르지 않는다.

    `dry_run` 은 플랜 §4 공통 정의를 따른다 — 콜은 `limit` 만큼 실제로 하되 원장·`daily_run.db`
    에 쓰지 않는다. 여기서 "쓰지 않는다" 는 `unlock`(= `ingest_log` 삭제)과 runlog 기록을
    건너뛰는 것이다. 종결 해제가 없으므로 백필은 이미 `ok` 인 유닛을 그냥 건너뛴다.

    `intraday` 는 낮 분할 수집이다(2026-11-14 — 정기보고서의 94~97% 가 17:30 전에 접수돼 18:05 한 번에 받으면
    기한 전날 88분이 걸렸다). 하는 일은 같고 공시 목록 대조(`filings`)를 판정하지 않으며 런 로그 source 가
    `RUN_SOURCE_INTRADAY` 다. 늦은 공시 창의 '그 D 의 첫 런'은 두 source 를 합쳐 가장 이른 런이다 — 낮 스윕이
    처음 본 늦은 공시를 뒤 런이 놓치지 않는다.
    """
    db = os.path.join(home, "data", "raw", "dart.db")
    con = _open_dart(db)
    try:
        if not dry_run:                  # 다시 묻다 죽은 런이 남긴 표시를 먼저 되돌린다(`restore_landing()`)
            restore_landing(con)
        started_ts = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S")
        window_ts = kst_midnight_utc(con)
        pre = budget(con, since_ts=window_ts)
        if not pre.ok:
            status = (RunStatus.KAEL_KEY_USED if pre.kael_used else RunStatus.BUDGET_EXCEEDED)
            reason = ("v3 production key 'kael' was used — stop and investigate"
                      if pre.kael_used else f"our keys exceeded {pre.limit:,} calls today")
            return DartDailyResult(date_yyyymmdd, status,
                                   DailyPlan(date_yyyymmdd, 0, 0, (), {}), pre,
                                   detail=f"{reason}: {pre.describe()}")

        # 이번 런을 기록하기 전에 읽어야 앞선 런만 보인다. 형식은 runlog 가 맞춰 준다(Z 없는 UTC)
        run_db = os.path.join(home, "data", "raw", "daily_run.db")
        prior = [ts for ts in (runlog.first_started_utc(run_db, source=src, date=date_yyyymmdd)
                               for src in (RUN_SOURCE, RUN_SOURCE_INTRADAY)) if ts is not None]
        prior_ts = min(prior) if prior else None
        run_id: int | None = None
        if not dry_run:
            run_id = runlog.start(os.path.join(home, "data", "raw", "daily_run.db"),
                                  date=date_yyyymmdd,
                                  source=RUN_SOURCE_INTRADAY if intraday else RUN_SOURCE)
        rc_sweep: int | None = None
        rc_backfill: list[int] = []
        rc_bond_trust: list[int] = []        # 사채·자사주 신탁 4종의 실행 — 하루 판정 밖
        rc_landing: list[int] = []           # 표 미반영 다시 묻기의 실행 - 하루 판정 밖(N-117)
        bond_trust_deadline: float | None = None
        rc_docs: int | None = None
        n_unlocked = 0
        sweep_started_ts: str | None = None
        try:
            if not skip_sweep:
                cmd = [sys.executable, os.path.join(home, "src", "sweep_disclosure.py"),
                       "--from", sweep_from or sweep_from_for(date_yyyymmdd),
                       "--lookback-days", str(SWEEP_LOOKBACK_DAYS),
                       "--quota-window", "midnight"]
                if dry_run:
                    cmd += ["--max-calls", str(limit)]
                # 스윕이 적재할 행의 `collected_at` 은 이 시각 이후다. 기동 **직전**에 잡는다 —
                # 뒤에 잡으면 스윕 도중 들어온 늦은 공시가 창 밖으로 떨어진다.
                sweep_started_ts = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S")
                rc_sweep = _exec(cmd, cwd=home)

            late_since, late_source = _late_window(prior_ts, started_ts, sweep_started_ts)
            daily_plan = plan(con, date_yyyymmdd, since_ts=late_since)
            # 저녁 실패분은 받지 않은 유닛이라 여기서 그대로 다시 불린다 — 유일한 재시도 경로다
            recall = recall_targets(con, daily_plan)
            # 접수번호가 아직 표에 없는 공시는 처음 본 뒤 LANDING_DAYS 동안 유닛마다 LANDING_GAP_HOURS 에 한 번 다시 묻는다(N-117).
            # `--skip-sweep`(손 재실행 · 날짜 연속 갭 메우기)은 그 D 만 본다 - 날짜마다 같은 유닛을 다시 부르지 않는다
            landing = LandingRecall((), 0, 0)
            if not skip_sweep:
                landing_since = (dt.datetime.strptime(started_ts, "%Y-%m-%dT%H:%M:%S")
                                 - dt.timedelta(days=LANDING_DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
                asked_since = (dt.datetime.strptime(started_ts, "%Y-%m-%dT%H:%M:%S")
                               - dt.timedelta(hours=LANDING_GAP_HOURS)).strftime("%Y-%m-%dT%H:%M:%S")
                landing = landing_recall(con, landing_since, already=recall.units, seen_before=window_ts,
                                         asked_since=asked_since)
            targets = sorted({*recall.units, *landing.units})
            groups = group_units(sorted(recall.units))
            if not dry_run:
                n_unlocked = unlock(con, recall.units)
            fin_rowid = _fin_max_rowid(con)      # 재확인 뒤 새로 적재된 재무 행만 읽는 기준

            with tempfile.TemporaryDirectory(prefix="dart_daily_") as tmpdir:
                for i, (year, reprt, eps, corps) in enumerate(groups):
                    use = corps[:limit] if dry_run else corps
                    if not use:
                        continue
                    path = _write_corps(tmpdir, f"{i:03d}", use)
                    cmd = _backfill_cmd(home, path, eps, year, reprt)
                    if eps[0] not in BOND_TRUST_ENDPOINTS:
                        rc_backfill.append(_exec(cmd, cwd=home))
                        continue
                    now = time.monotonic()       # 새 4종은 맨 뒤에 잇달아 돈다 — 첫 실행부터 합쳐서 잰다
                    if bond_trust_deadline is None:
                        bond_trust_deadline = now + BOND_TRUST_TIMEOUT_S
                    rc_bond_trust.append(_exec(cmd, cwd=home,
                                               timeout_s=max(0.0, bond_trust_deadline - now)))

            docs_cap = min(max_docs, limit) if dry_run else max_docs
            rc_docs = _exec([sys.executable, os.path.join(home, "src", "backfill_docs.py"),
                             "--max-calls", str(docs_cap)], cwd=home)

            post = budget(con, since_ts=window_ts)
            gates = check(con, daily_plan, trading_day=trading_day, list_gate=not intraday,
                          swept_since=sweep_started_ts)
            lagged = fin_still_lagging(con, daily_plan, recall.fin_lag, after_rowid=fin_rowid)

            # 표 미반영 다시 묻기는 판정을 낸 뒤에 부른다(N-117 ⑤ ⑦)
            landing_error = ""
            n_landing_cut = 0
            if landing.units:
                try:
                    asked = ask_again(con, home, landing.units, dry_run=dry_run, limit=limit,
                                      budget_s=landing_budget_s, bond_trust_deadline=bond_trust_deadline)
                    rc_landing, n_landing_cut = list(asked.rcs), asked.n_cut
                    n_unlocked += asked.n_held
                except (sqlite3.Error, OSError) as e:   # 판정은 이미 냈다 - 런을 error 로 덮지 않는다
                    landing_error = f"{type(e).__name__}: {e}"
            n_calls = int(con.execute("SELECT COUNT(*) FROM dart_call_log WHERE ts > ?",
                                      (started_ts,)).fetchone()[0])
            bad_rc = [rc for rc in (rc_sweep, rc_docs, *rc_backfill) if rc not in (None, 0)]
            status, detail = _verdict(post, gates, bad_rc, dry_run=dry_run)
            notice = _notice(gates, [rc for rc in rc_bond_trust if rc != 0])
            if notice:                           # 판정엔 넣지 않는다(N-91)
                detail = f"{detail}; 주의 {notice}"
            if lagged:                           # 판정엔 넣지 않고 런 로그에만 남긴다(N-24 3.10)
                detail = f"{detail}; 재무 반영 지연 {len(lagged)}건"
            if landing.units or landing.n_deferred:   # 판정엔 넣지 않는다(N-117)
                detail = (f"{detail}; 표 미반영 공시 {landing.n_filings}건 · 다시 부른 유닛 {len(landing.units)}"
                          f" · 다음 런으로 넘김 {landing.n_deferred}")
                if n_landing_cut:
                    detail = f"{detail} · 마감 {landing_budget_s:.0f}초로 못 물음 {n_landing_cut}"
                bad_landing = [rc for rc in rc_landing if rc != 0]
                if bad_landing:
                    detail = f"{detail} · 다시 묻기 rc={bad_landing}"
                if landing_error:
                    detail = f"{detail} · 다시 묻기 중단 {landing_error}"
            detail = f"{detail}; {_late_text(late_since, late_source)}"
            result = DartDailyResult(date_yyyymmdd, status, daily_plan, post, gates,
                                     rc_sweep, tuple(rc_backfill), rc_docs, n_unlocked,
                                     n_calls, detail, n_calls_est=calls_est(targets),
                                     n_missing=len(recall.received.missing),
                                     n_fin_recheck=len(recall.fin_lag),
                                     n_nodata_recheck=len(recall.fin_nodata),
                                     fin_lagged=lagged, late_since=late_since,
                                     late_source=late_source,
                                     n_landing_recheck=len(landing.units),
                                     n_landing_deferred=landing.n_deferred,
                                     n_unlanded=landing.n_filings)
        except BaseException as e:
            if run_id is not None:
                runlog.finish(os.path.join(home, "data", "raw", "daily_run.db"), run_id,
                              status="error", detail=f"{type(e).__name__}: {e}")
            raise
        if run_id is not None:
            runlog.finish(os.path.join(home, "data", "raw", "daily_run.db"), run_id,
                          status=result.status.value, n_calls=result.n_calls,
                          n_rows=result.plan.n_filings, detail=result.detail)
            if not intraday:                     # 낮 런의 실패는 18:05 런이 다시 부른다
                _record_bond_trust(run_db, date_yyyymmdd, notice)
        return result
    finally:
        con.close()


def _record_bond_trust(run_db: str, date_yyyymmdd: str, notice: str) -> None:
    """새 4종을 못 받았으면 주의 줄을, 못 받았던 D 를 다 받았으면 `ok` 줄을 남긴다(N-91). 하루 판정을 이미 적은
    뒤라 기록 실패(sqlite)는 화면에만 적는다 — 종료 코드가 바뀌면 저녁 판이 전 거래일 공시로 나간다."""
    source = runlog.DART_BOND_TRUST
    try:
        if notice or runlog.first_started_utc(run_db, source=source, date=date_yyyymmdd):
            runlog.finish(run_db, runlog.start(run_db, date=date_yyyymmdd, source=source),
                          status=(RunStatus.GATE_FAILED if notice else RunStatus.OK).value,
                          detail=notice or "못 받았던 유닛을 모두 받음")
    except sqlite3.Error as e:
        print(f"  ⚠ 런 기록 실패 source={source} date={date_yyyymmdd}: {e} — 남기려던 내용: {notice or 'ok'}",
              flush=True)


def _notice(gates: Sequence[Gate], bad_rc: Sequence[int]) -> str:
    """하루 판정 밖 관문(`required=False`)의 실패 요약. 없으면 빈 문자열."""
    parts = [f"{g.name}: {g.detail}" for g in gates if not g.ok and not g.required]
    if bad_rc:
        parts.append(f"bond_trust backfill rc={list(bad_rc)}")
    if _RC_TIMEOUT in bad_rc:
        parts.append(f"시간 상한 {BOND_TRUST_TIMEOUT_S}초를 넘겨 끊음")
    return "; ".join(parts)


def _verdict(post: BudgetStatus, gates: Sequence[Gate], bad_rc: Sequence[int], *,
             dry_run: bool) -> tuple[RunStatus, str]:
    if post.kael_used:
        return RunStatus.KAEL_KEY_USED, f"v3 production key used during the run: {post.describe()}"
    if post.over_limit:
        return RunStatus.BUDGET_EXCEEDED, f"our key budget exceeded: {post.describe()}"
    if bad_rc:
        return RunStatus.TOOL_FAILED, f"sub-tool returned non-zero: rc={list(bad_rc)}"
    if dry_run:
        failed = [g.name for g in gates if not g.ok and g.required]
        return RunStatus.DRY_RUN, f"dry-run — gates not enforced (would fail: {failed})"
    failed = [g for g in gates if not g.ok and g.required]
    if failed:
        return RunStatus.GATE_FAILED, "; ".join(f"{g.name}: {g.detail}" for g in failed)
    return RunStatus.OK, f"all gates passed; {post.describe()}"


# ── 8. CLI ───────────────────────────────────────────────────────────────────────
def _parse_date(s: str) -> str:
    t = s.strip().replace("-", "")
    if not re.fullmatch(r"\d{8}", t):
        raise ValueError(f"--date must be YYYYMMDD or YYYY-MM-DD: got {s!r}")
    to_date(t)                                    # 존재하지 않는 날짜(0230 등)를 여기서 거른다
    return t


def report(result: DartDailyResult) -> str:
    p = result.plan
    lines = [f"── DART 일일 증분 {result.date} · {result.status.value} (rc {result.exit_code})",
             (f"  공시 {p.n_filings:,}건(상장사 행 {p.n_rows:,}) · late={p.n_late:,} · "
              f"분류 {p.kind_counts}"),
             # 창을 정하기 전에 끝난 런(예산 초과 조기 반환)은 이 줄을 남기지 않는다
             *([f"  {_late_text(result.late_since, result.late_source)}"]
               if result.late_source else []),
             (f"  유닛 {len(p.units):,} · 콜 추정 {result.n_calls_est:,} · "
              f"해제 {result.n_unlocked:,} · 실제 콜 {result.n_calls:,}"),
             (f"  다시 부른 유닛 "
              f"{result.n_missing + result.n_fin_recheck + result.n_nodata_recheck + result.n_landing_recheck:,} "
              f"(받지 않음 {result.n_missing:,} · 재무 재확인 {result.n_fin_recheck:,} · "
              f"재무 자료없음 재확인 {result.n_nodata_recheck:,} · "
              f"표 미반영 {result.n_landing_recheck:,}, 넘김 {result.n_landing_deferred:,})"),
             f"  예산 {result.budget.describe()}"]
    if result.fin_lagged:
        # 재확인 뒤에도 계기 공시보다 옛 판 — 판정은 통과시키고 기록만 한다(N-24 3.10)
        lines.append(f"  ⚠ 재무 반영 지연 {len(result.fin_lagged)}건 (판정은 통과): "
                     f"{[_fin_key(u) for u in result.fin_lagged[:5]]}")
    if p.n_late:
        # 늦게 등장한 공시 = 접수일이 D 이전인데 그 D 의 첫 런 이후 처음 본 것. 게이트는 아니다
        lines.append(f"  ↻ 늦게 등장 {p.n_late:,}건 (표본 {len(p.late_rcept_nos)}): "
                     f"{list(p.late_rcept_nos)}")
    if p.unresolved:
        lines.append(f"  ⚠ 기간 라벨 미해석 {len(p.unresolved)}건: {p.unresolved[:3]}")
    if p.bad_corp_codes:
        lines.append(f"  ⚠ corp_code 형식 오류 {len(p.bad_corp_codes)}건: {p.bad_corp_codes[:3]}")
    lines += [f"  {'○' if g.ok else '✖' if g.required else '⚠'} {g.name}: {g.detail}" for g in result.gates]
    if result.detail:
        lines.append(f"  → {result.detail}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="DART 일일 증분 (플랜 Task 1.5)")
    ap.add_argument("--date", default="", help="대상 접수일 YYYYMMDD (기본: 직전 거래일)")
    ap.add_argument("--skip-sweep", action="store_true",
                    help="공시 스윕 생략 — 갭 메우기에서 날짜를 연속으로 돌 때")
    ap.add_argument("--sweep-from", default="", help="스윕 시작 창 YYYYQn (기본: D 가 속한 분기)")
    ap.add_argument("--max-docs", type=int, default=DEFAULT_MAX_DOCS,
                    help=f"문서 ZIP 콜 상한 (기본 {DEFAULT_MAX_DOCS})")
    ap.add_argument("--dry-run", action="store_true",
                    help="콜은 --limit 만큼 하되 ingest_log·daily_run.db 에 쓰지 않는다")
    ap.add_argument("--limit", type=int, default=5, help="dry-run 의 그룹당 corp 수 (기본 5)")
    ap.add_argument("--json", action="store_true", help="게이트 지표를 JSON 으로도 출력")
    ap.add_argument("--intraday", action="store_true",
                    help="낮 분할 수집 — 물량 관문을 판정하지 않고 런 로그 source 는 dart_intraday")
    ap.add_argument("--landing-budget-s", type=int, default=LANDING_BUDGET_S,
                    help=f"표 미반영 다시 묻기 전체 마감(초, 기본 {LANDING_BUDGET_S}). 06:00 런은 {LANDING_MORNING_BUDGET_S}")
    ap.add_argument("--restore-landing", action="store_true",
                    help="다시 묻다 죽은 런이 남긴 받음 표시만 되돌리고 끝낸다(08:10 빌드 앞, 콜 없음)")
    a = ap.parse_args(argv)

    home = default_home()
    if a.restore_landing:
        con = _open_dart(os.path.join(home, "data", "raw", "dart.db"))
        try:
            n = restore_landing(con)
        finally:
            con.close()
        print(f"── DART 다시 묻기 되돌리기: 유닛 {n:,}")
        return 0
    calendar = daily_calendar.load()
    if a.date:
        date_yyyymmdd = _parse_date(a.date)
    else:
        today_kst = (dt.datetime.now(dt.UTC) + dt.timedelta(hours=9)).date()
        date_yyyymmdd = calendar.prev_trading_day(today_kst).strftime("%Y%m%d")
    trading_day = calendar.is_trading_day(to_date(date_yyyymmdd))

    result = run(date_yyyymmdd, home=home, skip_sweep=a.skip_sweep,
                 sweep_from=a.sweep_from or None, max_docs=a.max_docs,
                 dry_run=a.dry_run, limit=a.limit, trading_day=trading_day, intraday=a.intraday,
                 landing_budget_s=a.landing_budget_s)
    print(report(result))
    if a.json:
        payload: dict[str, object] = {g.name: {"ok": g.ok, **g.metrics} for g in result.gates}
        # `plan` 은 게이트가 아니다 — 늦게 등장한 공시는 세어서 남기기만 한다(플랜 v2 A.2 Step 5)
        payload["plan"] = {"n_filings": result.plan.n_filings, "n_late": result.plan.n_late,
                           "late_rcept_no": list(result.plan.late_rcept_nos)}
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
