"""한국은행 ECOS `StatisticSearch` 32항목 → `macro.db`(N-78).

  항목       `ITEMS` — 일 18(시장금리 · 환율 · 기준금리) · 월 13 · 분기 1. 코드는 2026-11-20 실호출로 확인한 것이다. 전산업생산지수의
             구분 코드(1 원계열 · 2 계절조정)는 2026-12-24 항목 목록 조회로 확인했다 — 빼고 부르면 두 계열이 함께 온다(N-112).
  구간       일 항목은 실시간 실행에서 최근 15일, `--backfill` 에서 전 구간. 월 · 분기 항목은 매번 전 구간(1콜) — ECOS 응답엔
             판본 · 수정일 칸이 없어, 받을 때마다 직전 값과 비교해 바뀐 행만 새 판본으로 쌓아야 개정 전 값이 남는다.
  쪽         한 콜의 최대 행 수를 모른다(파일럿에서 잰다). `PAGE` 행씩 요청하고 받은 행 수가 `list_total_count` 에 닿을
             때까지 이어 받는다 — 서버가 더 적게 잘라 줘도 빠지지 않는다. 끝내 수가 안 맞으면 그 항목은 저장하지 않는다.
  키         `ECOS_API_KEY`(QL_ENV — v3 와 같은 키, N-78). **키가 URL 경로에 들어간다** — URL · 예외 문구를 출력 · 기록하지
             않고 예외는 종류 이름만 남긴다.
  하루 예산  `DAY_BUDGET` 콜(KST 날짜, 이 실행이 연 `macro.db` 의 `ingest_log` 로 센다 — v3 가 같은 키로 쓴 콜은 모른다).
             콜 하나가 재시도로 `RETRY` 콜까지 쓰므로 그만큼 남아 있을 때만 부른다. ECOS 는 '허용량 초과 시 사전 통보
             없이 키 사용 중단'이라 v3 가 같이 멈출 수 있다. 키 오류 · 이용 제한 응답이면 남은 항목을 부르지 않는다.
  빈 응답    INFO-200 을 준 항목은 나머지를 다 부른 뒤 한 번 더 부르고, 그래도 비면 실패다 — 자료가 있는 항목이 빈 응답을
             한 번 주고 다음 실행에서 정상으로 온 일이 있다(12-11~12-18 관측 276콜에 2번). 다시 부른 콜도 하루 예산에 든다.
  응답 코드  INFO-200(자료 없음) · INFO-100(키) · ERROR-602(호출 과다)만 따로 판정하고 나머지는 실패로 둔다 — 코드표는
             공개 개발 가이드 기준이고 실응답으로 확인한 것은 정상 응답뿐이다.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import chain

import requests

from macro import store
from macro.store import SeriesTable
from macro.tally import Tally, wanted, window

SOURCE = "ecos"
BASE = "https://ecos.bok.or.kr/api/StatisticSearch"
TABLE = SeriesTable("ecos_statistic_search", (
    "STAT_CODE", "STAT_NAME", "ITEM_CODE1", "ITEM_NAME1", "ITEM_CODE2", "ITEM_NAME2", "ITEM_CODE3", "ITEM_NAME3",
    "ITEM_CODE4", "ITEM_NAME4", "UNIT_NAME", "WGT", "TIME", "DATA_VALUE"), "TIME")
FULL_FROM = "19600101"                   # 전 구간의 시작 — 가장 이른 항목(원/달러 매매기준율 1964-05)보다 앞
DAY_BUDGET = 100
PAGE = 10_000
MAX_PAGES = 50
RETRY = 3                                # 네트워크 예외 · 429 · 5xx 에서 콜 하나의 최대 시도 수
RETRY_WAIT = 2.0
PACE = 0.3                               # 콜 사이 간격(초) — 초당 한도는 공개돼 있지 않다. 11-20 표본 수집이 쓴 값
ABORT_STREAK = 3                         # 연속 실패 항목이 이만큼이면 남은 항목을 부르지 않는다
_VERDICT = {"INFO-200": "no_data", "INFO-100": "key", "ERROR-602": "quota"}


@dataclass(frozen=True)
class Item:
    label: str
    stat: str                            # 통계표 코드
    cycle: str                           # D · M · Q
    codes: tuple[str, ...]               # 항목 코드(1~2단계)

    @property
    def series(self) -> str:
        return "/".join((self.stat, self.cycle, *self.codes))


def _rates(*pairs: tuple[str, str]) -> tuple[Item, ...]:
    return tuple(Item(label, "817Y002", "D", (code,)) for label, code in pairs)


ITEMS: tuple[Item, ...] = (
    *_rates(("국고채 1년", "010190000"), ("국고채 2년", "010195000"), ("국고채 3년", "010200000"),
            ("국고채 5년", "010200001"), ("국고채 10년", "010210000"), ("국고채 20년", "010220000"),
            ("국고채 30년", "010230000"), ("국고채 50년", "010240000"),
            ("회사채 3년 AA-", "010300000"), ("회사채 3년 BBB-", "010320000"),
            ("CD 91일", "010502000"), ("CP 91일", "010503000"), ("콜 1일", "010101000"),
            ("KORIBOR 3개월", "010150000"), ("KOFR", "010901000")),
    Item("원/달러 매매기준율", "731Y001", "D", ("0000001",)),
    Item("원/달러 종가(15:30)", "731Y003", "D", ("0000003",)),
    Item("한국은행 기준금리", "722Y001", "D", ("0101000",)),
    Item("경기 선행지수 순환변동치", "901Y067", "M", ("I16E",)),
    Item("경기 동행지수 순환변동치", "901Y067", "M", ("I16D",)),
    Item("전산업생산지수(원계열)", "901Y033", "M", ("A00", "1")),
    Item("전산업생산지수(계절조정)", "901Y033", "M", ("A00", "2")),
    Item("경상수지(계절조정)", "301Y017", "M", ("SA000",)),
    Item("수출 금액", "901Y118", "M", ("T002",)),
    Item("수입 금액", "901Y118", "M", ("T004",)),
    Item("생산자물가 총지수", "404Y014", "M", ("*AA",)),
    Item("소비자물가 총지수", "901Y009", "M", ("0",)),
    Item("외환보유액", "732Y001", "M", ("99",)),
    Item("M2(평잔, 계절조정)", "161Y005", "M", ("BBHS00",)),
    Item("실업률(원계열)", "901Y027", "M", ("I61BC", "I28A")),
    Item("소비자심리지수", "511Y002", "M", ("FME", "99988")),
    Item("실질 GDP 전기비(계절조정)", "200Y102", "Q", ("10111",)),
)


@dataclass(frozen=True)
class Page:
    verdict: str                         # ok · no_data · key · quota · error
    code: str
    rows: tuple[Mapping[str, object], ...] = ()
    total: int = 0
    n_calls: int = 1


def period(cycle: str, yyyymmdd: str) -> str:
    """요청 날짜를 주기 형식으로 — D `YYYYMMDD` · M `YYYYMM` · Q `YYYYQn`."""
    if cycle == "D":
        return yyyymmdd
    if cycle == "M":
        return yyyymmdd[:6]
    if cycle == "Q":
        return f"{yyyymmdd[:4]}Q{(int(yyyymmdd[4:6]) - 1) // 3 + 1}"
    raise ValueError(f"모르는 ECOS 주기: cycle={cycle}")


def _http_get(url: str) -> tuple[int, object]:
    r = requests.get(url, timeout=60)
    return r.status_code, r.json()


def fetch_page(key: str, item: Item, p1: str, p2: str, first: int, last: int) -> Page:
    """`first`~`last` 번째 행을 한 번 요청한다. 실패 사유에 URL(키)을 싣지 않는다."""
    url = f"{BASE}/{key}/json/kr/{first}/{last}/{item.stat}/{item.cycle}/{p1}/{p2}/{'/'.join(item.codes)}"
    code = ""
    for attempt in range(1, RETRY + 1):
        try:
            status, body = _http_get(url)
        except Exception as e:  # noqa: BLE001  # reason: 예외 문구에 URL(키)이 실린다 — 종류 이름만 남기고 재시도한다
            code = type(e).__name__
        else:
            if status == 200 and isinstance(body, dict):
                return _read(body, attempt)
            code = f"http{status}"
            if status not in (429, 500, 502, 503, 504):
                return Page("error", code, n_calls=attempt)
        if attempt < RETRY:
            time.sleep(RETRY_WAIT * attempt)
    return Page("error", code, n_calls=RETRY)


def _read(body: Mapping[str, object], n_calls: int) -> Page:
    block = body.get("StatisticSearch")
    if isinstance(block, dict):
        rows, total = block.get("row"), block.get("list_total_count")
        if isinstance(rows, list) and all(isinstance(r, dict) for r in rows) and isinstance(total, int):
            return Page("ok", "0", tuple(rows), total, n_calls)
        return Page("error", "shape", n_calls=n_calls)
    result = body.get("RESULT")
    code = str(result.get("CODE")) if isinstance(result, dict) else "no_result"
    return Page(_VERDICT.get(code, "error"), code, n_calls=n_calls)


def item_range(item: Item, now: dt.datetime, frm: str | None, to: str | None,
               backfill: bool) -> tuple[str, str]:
    """항목의 요청 구간(주기 형식). 월 · 분기는 언제나 전 구간이다."""
    if item.cycle == "D":
        d1, d2 = window(now, frm, to, backfill=backfill, backfill_from=FULL_FROM)
    else:
        d1, d2 = window(now, FULL_FROM, None, backfill=True, backfill_from=FULL_FROM)
    return period(item.cycle, d1), period(item.cycle, d2)


def _api_key() -> str:
    # 지연 import — api 는 import 시점에 비밀 파일(QL_ENV)을 요구한다
    import api

    return str(api._K.get("ECOS_API_KEY") or "")


def run(con: sqlite3.Connection, ctx: store.RunContext, *, frm: str | None, to: str | None,
        only: Sequence[str]) -> Tally:
    tally = Tally(SOURCE)
    items = [it for it in ITEMS if wanted(it.series, only)]
    if not items:
        return tally
    key = _api_key()
    if not key:
        tally.failed += 1
        tally.skipped = len(items)
        tally.stopped = "ECOS_API_KEY 없음"
        return tally
    used = store.calls_today(con, SOURCE, ctx.clock())
    streak = 0
    again: list[Item] = []               # 빈 응답을 준 항목 — `chain` 이 `items` 를 다 돈 뒤에 읽는다
    for i, item in enumerate(chain(items, again)):
        retried = i >= len(items)
        if i == len(items):
            streak = 0
        if used + RETRY > DAY_BUDGET:
            tally.stopped = f"하루 예산 {DAY_BUDGET}콜(오늘 {used}콜 씀 · 재시도 몫 {RETRY}콜)"
        elif streak >= ABORT_STREAK:
            tally.stopped = f"연속 실패 {streak}건"
        if tally.stopped:
            tally.skipped += max(len(items) - i, 0)
            break
        p1, p2 = item_range(item, ctx.clock(), frm, to, ctx.backfill)
        backfill = store.is_backfill(con, ctx, SOURCE, item.series)
        rows: list[Mapping[str, object]] = []
        status, note, n_calls, n_new = "ok", "", 0, 0
        for _ in range(MAX_PAGES):
            if used + n_calls + RETRY > DAY_BUDGET:
                status, note = "budget", f"하루 예산 {DAY_BUDGET}콜 — 받던 쪽을 버린다"
                break
            pg = fetch_page(key, item, p1, p2, len(rows) + 1, len(rows) + PAGE)
            time.sleep(PACE)
            n_calls += pg.n_calls
            if pg.verdict != "ok":
                status, note = pg.verdict, pg.code
                break
            rows.extend(pg.rows)
            if not pg.rows or len(rows) >= pg.total:
                if len(rows) != pg.total:
                    status, note = "short", f"rows={len(rows)} list_total_count={pg.total}"
                break
        else:
            status, note = "error", f"쪽 수가 {MAX_PAGES} 을 넘었다 rows={len(rows)}"
        if status == "ok":
            try:
                with con:
                    n_new = store.store_versions(con, TABLE, item.series, rows, ctx=ctx, req_from=p1, req_to=p2,
                                                 fetched_at=ctx.now(), backfill=backfill).n_new
            except store.ShapeError as e:
                status, note = "shape", str(e)
        with con:
            store.log(con, ctx, source=SOURCE, series=item.series, req_from=p1, req_to=p2, n_calls=n_calls,
                      n_rows=len(rows), n_new=n_new, status=status, backfill=backfill, note=note)
        used += n_calls
        tally.n_calls += n_calls
        tally.n_new += n_new
        if status == "ok":
            tally.ok += 1
            tally.failed -= retried      # 첫 빈 응답 때 센 실패를 되돌린다
            streak = 0
            continue
        tally.failed += not retried
        if status == "no_data" and not retried:
            again.append(item)
        streak += 1
        print(f"[macro] ecos {item.series} ({item.label}) {status} {note}".rstrip())
        if status in ("key", "quota"):   # 키 오류 · 이용 제한 — 같은 키를 더 두드리지 않는다
            tally.stopped = f"{status} {note}"
            tally.skipped += max(len(items) - i - 1, 0)
            break
    return tally


def plan(now: dt.datetime, *, frm: str | None, to: str | None, only: Sequence[str], backfill: bool) -> str:
    """부르지 않고 대상만 센다(`--plan`). 쪽 수는 받아 봐야 알아 콜 수는 하한이다."""
    items = [it for it in ITEMS if wanted(it.series, only)]
    ranges = sorted({f"{it.cycle} {'~'.join(item_range(it, now, frm, to, backfill))}" for it in items})
    return f"{SOURCE} 항목 {len(items)} 콜 {len(items)} 이상 (하루 예산 {DAY_BUDGET}) 구간 {' · '.join(ranges)}"
