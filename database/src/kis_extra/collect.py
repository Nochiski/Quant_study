"""과거를 다시 받을 수 없는 KIS 자료의 매일 받기 — `python -m kis_extra.collect`(N-90).

  자료       선물 · 콜 · 풋 투자자별 매매 7개, 대주 가능 목록, 신용 가능 목록, ETF 구성종목 10개. 모두 '지금 값'만 주고 날짜를
             고를 수 없다. 거래일(KST)에만 부르고, 받은 날을 거래일로 적는다.
  다시 받기  그날 이미 받은 조회는 부르지 않는다. 같은 명령을 한 번 더 돌리면 못 받은 것만 다시 부른다.
  격리       조회 하나가 실패해도(구분 코드가 틀렸거나 빈 응답) 나머지는 받는다. 토큰을 못 받거나 유량 초과가 이어지면 같은
             키라 남은 것을 부르지 않는다.
  그날 값    `DAY_FROM` 부터 자료별 `until` 전까지 받은 것만 그날 값(`is_day_value=1`)이다. 그 밖의 시각에 받은 것도 저장은
             하지만 실패(`outside_window`)로 남긴다. 선물 · 옵션은 18:00 에 야간장이 열리므로 그 전까지다. `DAY_FROM` 이
             17:00 인 것은 정규장이 한 시간 늦게 끝나는 날(수능일)에도 파생 정규장이 끝난 뒤여야 해서다.
  `--init`     원장 파일을 처음 한 번 만든다. 이미 있으면 실패다. 외부 호출은 없다.
  `--observe`  선물 · 옵션만, 이미 받았어도 다시 부른다. 그날 값이 굳는 시각을 재는 용도라 아무 시각에나 돌리고, 시각이
             벗어난 것을 실패로 세지 않는다.

호출 · 재시도 · 유량 물러섬은 `kis_daily.call_body`(신용잔고와 같은 규칙)이다. KIS 고객 이용약관 제5조 ③ 때문에 이 값은
발송물 · 공유물에 싣지 않는다. 마지막 줄이 실행 요약이다(래퍼가 알림 본문으로 쓴다).
종료코드: 0 전부 받음 · 휴장일 · 5 못 받은 조회가 있다 · 1 원장 파일이나 달력을 쓸 수 없음 · 예상 밖 예외 · 2 인자 오류.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sqlite3
import sys
import traceback
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from daily import calendar as trading_calendar
from daily.runlog import TS_FORMAT
from macro import store as ledger
from macro.tally import Tally

from kis_extra import store

DAY_FROM = dt.time(17, 0)
NIGHT_SESSION = dt.time(18, 0)
_QUOTATIONS = "/uapi/domestic-stock/v1/quotations/"


@dataclass(frozen=True)
class Unit:
    """조회 하나."""

    source: str
    series: str
    url: str
    tr: str
    params: dict[str, str]
    tables: dict[str, str]               # 응답 출력 이름 → 표. 하나라도 행이 없으면 실패다
    until: dt.time = dt.time.max         # 그날 값으로 볼 수 있는 마지막 시각(이 시각은 넣지 않는다)


def _deriv(market: str, product: str) -> Unit:
    return Unit("deriv", f"{market}/{product}", _QUOTATIONS + "inquire-investor-time-by-market", "FHPTJ04030000",
                {"FID_INPUT_ISCD": market, "FID_INPUT_ISCD_2": product}, {"output": "kis_deriv_investor"},
                NIGHT_SESSION)


def _etf(code: str) -> Unit:
    return Unit("etf", code, "/uapi/etfetn/v1/quotations/inquire-component-stock-price", "FHKST121600C0",
                {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": code, "FID_COND_SCR_DIV_CODE": "11216"},
                {"output1": "kis_etf_component_head", "output2": "kis_etf_component"})


# 시각에 매인 선물 · 옵션을 맨 앞에 둔다.
UNITS: tuple[Unit, ...] = (
    _deriv("K2I", "F001"), _deriv("K2I", "OC01"), _deriv("K2I", "OP01"),       # 코스피200 선물 · 콜 · 풋
    _deriv("MKI", "F004"), _deriv("MKI", "OC02"), _deriv("MKI", "OP02"),       # 미니
    _deriv("999", "S001"),                                                      # 주식선물
    Unit("lendable", "all", _QUOTATIONS + "lendable-by-company", "CTSC2702R",
         {"EXCG_DVSN_CD": "00", "PDNO": "", "THCO_STLN_PSBL_YN": "Y", "INQR_DVSN_1": "0", "CTX_AREA_FK200": "",
          "CTX_AREA_NK100": ""}, {"output1": "kis_lendable"}),
    Unit("credit", "all", _QUOTATIONS + "credit-by-company", "FHPST04770000",
         {"fid_rank_sort_cls_code": "0", "fid_slct_yn": "0", "fid_input_iscd": "0000",
          "fid_cond_scr_div_code": "20477", "fid_cond_mrkt_div_code": "J"}, {"output": "kis_credit_eligible"}),
    _etf("069500"), _etf("102110"),                                             # 코스피200
    _etf("229200"), _etf("232080"),                                             # 코스닥150
    _etf("292190"), _etf("237350"), _etf("122090"),                             # KRX300 · 코스피100 · 코스피50
    _etf("226980"), _etf("277650"), _etf("310970"),                             # 200 중소형 · 코스피 중형 · MSCI Korea
)


@dataclass(frozen=True)
class Outcome:
    status: str                          # ok · no_data · shape · outside_window · token · quota · retry · error
    note: str = ""
    n_calls: int = 0
    n_rows: int = 0
    n_new: int = 0


def _fetch_and_store(con: sqlite3.Connection, ctx: ledger.RunContext, unit: Unit, trade_date: dt.date) -> Outcome:
    # 지연 import — kis_daily · backfill_kis 가 부르는 api 는 import 시점에 비밀 파일(QL_ENV)을 요구한다
    from backfill_kis import normalize
    from daily import kis_daily

    res = kis_daily.call_body(unit.url, unit.tr, unit.params, f"{unit.source} {unit.series}")
    if res.verdict != "ok":
        return Outcome(res.verdict, res.code, res.n_calls)
    at = ctx.clock()
    kst = at.astimezone(ledger.KST)
    in_window = DAY_FROM <= kst.time() < unit.until      # 자정을 넘기면 DAY_FROM 앞이라 저절로 벗어난다
    n_rows = n_new = 0
    empty, odd_shape = [], []
    for out_key, table in unit.tables.items():
        rows, odd = normalize(res.body, out_key)
        if odd and odd != "out_is_object":       # 출력이 행 하나짜리 객체로 오는 조회가 있다(ETF 요약)
            odd_shape.append(f"{out_key} {odd}")
        rows = [r for r in rows if r]
        if not rows:
            empty.append(out_key)
            continue
        n_rows += len(rows)
        n_new += store.store_snapshot(con, table, rows, trade_date=trade_date.strftime("%Y%m%d"), series=unit.series,
                                      params=unit.params, ctx=ctx, fetched_at=at.strftime(TS_FORMAT),
                                      is_day_value=in_window)
    if odd_shape:
        status, note = "shape", " · ".join(odd_shape)
    elif empty:
        status, note = "no_data", " · ".join(empty)
    elif not in_window:
        status, note = "outside_window", f"{kst:%H:%M}"
    else:
        status, note = "ok", ""
    return Outcome(status, note, res.n_calls, n_rows, n_new)


def run(con: sqlite3.Connection, ctx: ledger.RunContext, trade_date: dt.date, *, observe: bool) -> tuple[Tally, list[str]]:
    """그날 못 받은 조회를 부른다. 집계와 실패한 조회 이름을 돌려준다."""
    day = trade_date.strftime("%Y%m%d")
    if observe:
        units = [u for u in UNITS if u.source == "deriv"]
    else:
        units = [u for u in UNITS if day not in ledger.ok_dates(con, u.source, u.series)]
    tally = Tally("kis_extra")
    failed: list[str] = []
    for i, unit in enumerate(units):
        try:
            with con:
                out = _fetch_and_store(con, ctx, unit, trade_date)
        except Exception as e:  # noqa: BLE001  # reason: 조회끼리 격리 — 하나가 죽어도 다시 못 받는 나머지는 끝까지 받는다
            traceback.print_exc()
            out = Outcome("exception", type(e).__name__)
        with con:
            ledger.log(con, ctx, source=unit.source, series=unit.series, req_from=day, req_to=day, n_calls=out.n_calls,
                       n_rows=out.n_rows, n_new=out.n_new, status=out.status, note=out.note, backfill=ctx.backfill)
        tally.n_calls += out.n_calls
        tally.n_new += out.n_new
        if out.status == "ok" or (observe and out.status == "outside_window"):
            tally.ok += 1
            continue
        tally.failed += 1
        failed.append(f"{unit.source} {unit.series}({f'{out.status} {out.note}'.strip()})")
        if out.status in ("token", "quota"):
            tally.stopped = f"{out.status} {out.note}"
            tally.skipped = len(units) - i - 1
            break
    return tally, failed


def main(argv: Sequence[str] | None = None, clock: Callable[[], dt.datetime] | None = None) -> int:
    p = argparse.ArgumentParser(prog="kis_extra.collect", description="과거를 다시 받을 수 없는 KIS 자료 매일 받기 (N-90)")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--init", action="store_true", help="원장 파일을 처음 한 번 만든다")
    mode.add_argument("--observe", action="store_true", help="선물 · 옵션만 다시 받는다(값이 굳는 시각 관측)")
    a = p.parse_args(argv)
    clock = clock or (lambda: dt.datetime.now(dt.UTC))
    base = Path(os.environ.get("QL_HOME") or Path(__file__).resolve().parents[2])
    db = base / "data" / "raw" / "kis_extra.db"
    if a.init:
        try:
            store.create(db)
        except FileExistsError as e:
            print(f"[kis_extra] {e}")
            return 1
        print(f"[kis_extra] 원장을 만들었다: data/raw/{db.name}")
        return 0

    trade_date = clock().astimezone(ledger.KST).date()
    try:
        con = store.open_ledger(db)
    except store.LedgerMissing as e:
        print(f"[kis_extra] {e}")
        return 1
    try:
        try:
            trading = trading_calendar.load(base / "data" / "calendar").is_trading_day(trade_date)
        except (trading_calendar.CalendarUnavailable, KeyError) as e:
            print(f"[kis_extra] 달력을 쓸 수 없어 멈춘다: date={trade_date} {e}")
            return 1
        if not trading:
            print(f"[kis_extra] {trade_date} 휴장일 — 부르지 않는다")
            return 0
        ctx = ledger.start_run(con, backfill=False, args=" ".join(argv if argv is not None else sys.argv[1:]),
                               clock=clock)
        tally, failed = run(con, ctx, trade_date, observe=a.observe)
        summary = f"[kis_extra] run={ctx.run_id} {trade_date} {tally.line()}"
        if failed:
            summary += " | 못 받음: " + ", ".join(failed)
        ledger.finish_run(con, ctx, summary)
    finally:
        con.close()
    print(summary)
    return 0 if tally.clean else 5


if __name__ == "__main__":
    sys.exit(main())
