"""KIS 해외 지수 · 금리 · 원자재 · 환율 기간별시세 25코드(`FHKST03030100`) → `macro.db`(N-78).

  코드       `CODES` — 시장 구분(N 해외지수 · 선물 · 원자재, I 금리, X 환율)과 코드. 구분은 응답의 뜻을 바꾸므로 계열 이름
             (`<구분>/<코드>`)에 남긴다.
  쪽         한 콜은 구간 안에서 가장 최근 것부터 최대 100행을 준다. 받은 가장 이른 날짜의 전날로 끝 날짜를 당기며 거꾸로
             이어 받고, 빈 응답이 오거나 시작 날짜를 지나면 끝낸다 — 행 수가 100 보다 적다고 끝났다고 보지 않는다.
             저장은 쪽마다 한다 — 뒤쪽에서 실패하면 그 코드는 실패로 끝나지만 앞쪽에서 넣은 행은 남는다(다음 실행이
             처음부터 다시 받고, 같은 내용은 다시 쌓이지 않는다).
  받은 그대로 마지막 행은 그 시장이 닫히기 전이면 장중 값이고, 환율엔 토요일(KST) 행이 있다. 원장은 고르지 않는다 — 장중
             값이 확정 값으로 바뀌면 새 판본이 쌓이고, 확정 판정은 받은 시각과 시장 마감 시각으로 stage 가 한다.
  호출       토큰 · 재시도 · 유량 물러섬은 `kis_daily.call`(신용잔고와 같은 규칙)이고 토큰 발급 · 캐시 코드는 여기 없다.
             토큰 오류 · 유량 초과로 끝나면 남은 코드를 부르지 않는다.
  멈춘 계열  실시간 실행에서 마지막 날짜가 구간 끝(오늘)보다 `Code.stale_days` 넘게 앞이면 실패(`stale`)다 — 받은 행은 남긴다.
             기준은 그 시장의 가장 긴 휴장 간격(달력일)에 도착이 늦는 날을 더한 것이다. 간격이 7일 이하로 확인된 시장(미국 ·
             홍콩 · 독일 · 런던)은 10일, 연휴가 11~13일까지 벌어지는 시장(중국 · 대만 · 일본 · 원/달러)과 근거가 모자란 계열은
             `LIVE_DAYS`(15일)다 — 그보다 오래 멈추면 구간에 행이 없어 `no_data` 다(ECOS 일 항목도 이 길로만 잡힌다).
  약관       KIS 고객 이용약관 제5조 ③(시세를 제3자에게 제공하지 않는다) — 이 값은 발송물 · 공유물에 싣지 않는다.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass

from macro import store
from macro.store import SeriesTable
from macro.tally import LIVE_DAYS, Tally, wanted, window

SOURCE = "kis_ovs"
URL = "/uapi/overseas-price/v1/quotations/inquire-daily-chartprice"
TR = "FHKST03030100"
TABLE = SeriesTable("kis_ovs_daily_chartprice", (
    "stck_bsop_date", "ovrs_nmix_prpr", "ovrs_nmix_oprc", "ovrs_nmix_hgpr", "ovrs_nmix_lwpr", "acml_vol", "mod_yn"),
    "stck_bsop_date")
BACKFILL_FROM = "20100104"
PAGE_ROWS = 100
MAX_PAGES = 150                          # 2010년부터 코드당 약 45~52쪽(환율은 토요일 행 때문에 더 많다)


@dataclass(frozen=True)
class Code:
    div: str                             # FID_COND_MRKT_DIV_CODE — N · I · X
    iscd: str
    label: str
    stale_days: int = 10                 # 마지막 날짜가 이 달력일보다 오래되면 멈춘 계열이다(모듈 docstring '멈춘 계열')

    @property
    def series(self) -> str:
        return f"{self.div}/{self.iscd}"


CODES: tuple[Code, ...] = (
    Code("N", "SPX", "S&P500"), Code("N", "COMP", "나스닥 종합"), Code("N", "NDX", "나스닥100"),
    Code("N", "SOX", "필라델피아 반도체"), Code("N", "VIX", "VIX"),
    Code("N", "SHANG", "상해종합", LIVE_DAYS), Code("N", "HK#HS", "항셍"),
    Code("N", "JP#NI225", "니케이225", LIVE_DAYS), Code("N", "TW#WT", "대만가권", LIVE_DAYS), Code("N", "GR#DAX", "독일 DAX"),
    Code("I", "Y0202", "미국 10년"), Code("I", "Y0201", "미국 30년"), Code("I", "Y0203", "미국 1년"),
    Code("I", "Y0204", "미국 연방기금", LIVE_DAYS), Code("I", "Y0207", "일본 10년", LIVE_DAYS),
    Code("N", "WTIF", "WTI 근월"), Code("N", "BRENTF", "브렌트 근월", LIVE_DAYS),
    Code("N", "DUBAIF", "두바이유", LIVE_DAYS),
    Code("N", "NYGOLD", "COMEX 금"), Code("N", "LMECOC", "LME 동"),
    Code("X", "FX@KRW", "원/달러", LIVE_DAYS), Code("X", "FX@JPY", "엔/달러"), Code("X", "FX@EUR", "달러/유로"),
    Code("X", "FX@CNY", "위안/달러", LIVE_DAYS),
    Code("N", "EDNH", "E-mini S&P500 선물"),
)


def _params(code: Code, d1: str, d2: str) -> dict[str, str]:
    return {"FID_COND_MRKT_DIV_CODE": code.div, "FID_INPUT_ISCD": code.iscd, "FID_INPUT_DATE_1": d1,
            "FID_INPUT_DATE_2": d2, "FID_PERIOD_DIV_CODE": "D"}


def _days_before(yyyymmdd: str, days: int) -> str:
    d = dt.datetime.strptime(yyyymmdd, "%Y%m%d").date()  # noqa: DTZ007  # reason: 날짜만 쓴다
    return (d - dt.timedelta(days=days)).strftime("%Y%m%d")


def run(con: sqlite3.Connection, ctx: store.RunContext, *, frm: str | None, to: str | None,
        only: Sequence[str]) -> Tally:
    # 지연 import — kis_daily.call 이 부르는 api 는 import 시점에 비밀 파일(QL_ENV)을 요구한다
    from daily import kis_daily

    tally = Tally(SOURCE)
    codes = [c for c in CODES if wanted(c.series, only)]
    d1, d2 = window(ctx.clock(), frm, to, backfill=ctx.backfill, backfill_from=BACKFILL_FROM)
    for i, code in enumerate(codes):
        backfill = store.is_backfill(con, ctx, SOURCE, code.series)
        end, newest, n_rows, status, note = d2, "", 0, "ok", ""
        for _ in range(MAX_PAGES):
            res = kis_daily.call(URL, TR, _params(code, d1, end), "output2", f"{code.series} {d1}~{end}")
            tally.n_calls += res.n_calls
            rows = [r for r in res.rows if r.get(TABLE.date_col)]
            n_new = 0
            if res.verdict not in ("ok", "empty"):
                status, note = res.verdict, res.code
            elif rows:
                try:
                    with con:
                        n_new = store.store_versions(con, TABLE, code.series, rows, ctx=ctx, req_from=d1,
                                                     req_to=end, fetched_at=ctx.now(), backfill=backfill).n_new
                except store.ShapeError as e:
                    status, note = "shape", str(e)
            page_note = note or (f"blank_rows={len(res.rows) - len(rows)}" if len(rows) != len(res.rows) else "")
            with con:
                store.log(con, ctx, source=SOURCE, series=code.series, req_from=d1, req_to=end,
                          n_calls=res.n_calls, n_rows=len(rows), n_new=n_new, status=status, backfill=backfill,
                          note=page_note)
            tally.n_new += n_new
            n_rows += len(rows)
            if status != "ok" or not rows:
                break
            newest = max(newest, *(str(r[TABLE.date_col]) for r in rows))
            oldest = min(str(r[TABLE.date_col]) for r in rows)
            if oldest > end:
                status, note = "error", f"요청 끝 날짜보다 뒤의 행만 왔다 end={end} oldest={oldest}"
                break
            end = _days_before(oldest, 1)
            if end < d1:
                break
        else:
            status, note = "error", f"쪽 수가 {MAX_PAGES} 을 넘었다 end={end}"
        if status == "ok" and n_rows == 0:      # 코드 · 시장 구분이 틀렸거나 계열이 끊겼다 — 조용히 넘기지 않는다
            status, note = "no_data", f"{d1}~{d2} 에 행이 없다"
        if status == "ok" and not ctx.backfill and newest < _days_before(d2, code.stale_days):
            status, note = "stale", f"마지막 날짜 {newest} 가 {d2} 보다 {code.stale_days}일 넘게 앞이다"
        if status in ("no_data", "stale"):      # 쪽 기록은 모두 ok 다 — 경고가 가리키는 ingest_log 에 이유를 남긴다
            with con:
                store.log(con, ctx, source=SOURCE, series=code.series, req_from=d1, req_to=d2, n_calls=0, n_rows=0,
                          n_new=0, status=status, backfill=backfill, note=note)
        if status == "ok":
            tally.ok += 1
            continue
        tally.failed += 1
        print(f"[macro] kis_ovs {code.series} ({code.label}) {status} {note}".rstrip())
        if status in ("token", "quota"):        # 같은 키로 남은 코드를 더 두드리지 않는다
            tally.stopped = f"{status} {note}"
            tally.skipped += len(codes) - i - 1
            break
    return tally


def plan(now: dt.datetime, *, frm: str | None, to: str | None, only: Sequence[str], backfill: bool) -> str:
    """부르지 않고 대상만 센다(`--plan`). 콜 수는 평일 수로 어림한 값이다(코드마다 끝 확인 콜 1회 포함)."""
    codes = [c for c in CODES if wanted(c.series, only)]
    d1, d2 = window(now, frm, to, backfill=backfill, backfill_from=BACKFILL_FROM)
    days = (dt.datetime.strptime(d2, "%Y%m%d") - dt.datetime.strptime(d1, "%Y%m%d")).days + 1  # noqa: DTZ007  # reason: 날짜 차이만 쓴다
    pages = (days * 5 // 7) // PAGE_ROWS + 2
    return f"{SOURCE} 코드 {len(codes)} {d1}~{d2} 콜 약 {len(codes) * pages}"
