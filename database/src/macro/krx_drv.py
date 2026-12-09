"""KRX Open API 파생 3종 — 선물 일별 · 옵션 일별(주식 파생 제외) · 파생상품지수 → `macro.db`(N-78).

  대상 날짜  원장 `krx.db` 가 주식 가격(`sto/stk_bydd_trd`)을 ok 로 적은 날 가운데 조회 구간 안의 날. 달력을 따로 보지
             않는다 — 원장 KRX 수집이 끝난 날만 받으므로 앞 작업의 끝을 감지해 잇는 것과 같다(P9). `krx.db` 는 읽기만 한다.
  빈 응답    휴장이 아니라 `pending`(아직 공표 전 — KRX 는 T+1 08:00 KST 공표)이다. 다음 실행이 다시 부른다. 다만
             `PENDING_DAYS` 일이 지난 날의 빈 응답은 실패(`empty`)다 — 끝내 안 온 날이 조회 구간 밖으로 조용히 밀려나지 않게 한다.
  한 콜      그날 전체다. 받은 날짜(ok)는 다시 부르지 않고, `--refetch` 일 때만 다시 불러 내용이 바뀌었으면 새 판본을 쌓는다.
  세션       주간(정규) · 야간 행이 같은 `ISU_CD` 로 함께 온다(DEFECT-M1). 선물은 `MKT_NM` 으로, 옵션은 종목명 끝
             '(정규)/(야간)' 으로 갈리지만 코스닥150 위클리 옵션은 종목명까지 같다 — 원장은 가르지 않고 응답 순서대로 전부 쌓는다.
             D일 야간 행은 전 거래일 18:00 에 시작해 D일 새벽에 끝난 세션이다(11-20 실측 23일).
  호출       상태코드 판정 · 재시도 · 초당 콜 수는 기존 KRX 수집기(`backfill_krx` 의 `call` · `MAX_RETRY` · `RATE`)를 그대로 쓴다.
             401 이면 그 엔드포인트를 멈춘다.
  하루 예산  `DAY_BUDGET` 콜(KST 날짜, `ingest_log` 로 센다) — KRX 키 하루 10,000회에서 운영 체인 몫을 남긴다.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from macro import store
from macro.store import SnapshotTable
from macro.tally import Tally, wanted, window

SOURCE = "krx_drv"
LEDGER_PRICE_ENDPOINT = "sto/stk_bydd_trd"   # 원장 KRX 가 영업일을 판정하는 엔드포인트(`backfill_krx.EPS` 첫 항목)
BACKFILL_FROM = "20100104"               # KRX Open API 하한
DAY_BUDGET = 7000
ABORT_STREAK = 5                         # 연속 실패가 이만큼이면 남은 날짜를 두드리지 않는다(빈 응답은 세지 않는다)
PENDING_DAYS = 4                         # 빈 응답을 '아직 공표 전'으로 두는 기간(달력일 — 주말 · 하루 휴일을 덮는다)

FUT = SnapshotTable("krx_drv_fut_bydd_trd", (
    "BAS_DD", "PROD_NM", "MKT_NM", "ISU_CD", "ISU_NM", "TDD_CLSPRC", "CMPPREVDD_PRC", "TDD_OPNPRC", "TDD_HGPRC",
    "TDD_LWPRC", "SPOT_PRC", "SETL_PRC", "ACC_TRDVOL", "ACC_TRDVAL", "ACC_OPNINT_QTY"))
OPT = SnapshotTable("krx_drv_opt_bydd_trd", (
    "BAS_DD", "PROD_NM", "RGHT_TP_NM", "ISU_CD", "ISU_NM", "TDD_CLSPRC", "CMPPREVDD_PRC", "TDD_OPNPRC", "TDD_HGPRC",
    "TDD_LWPRC", "IMP_VOLT", "NXTDD_BAS_PRC", "ACC_TRDVOL", "ACC_TRDVAL", "ACC_OPNINT_QTY"))
IDX = SnapshotTable("krx_drv_drvprod_dd_trd", (
    "BAS_DD", "IDX_CLSS", "IDX_NM", "CLSPRC_IDX", "CMPPREVDD_IDX", "FLUC_RT", "OPNPRC_IDX", "HGPRC_IDX", "LWPRC_IDX"))


@dataclass(frozen=True)
class Endpoint:
    path: str                            # 계열 이름으로도 쓴다(`ingest_log.series`)
    table: SnapshotTable


ENDPOINTS: tuple[Endpoint, ...] = (
    Endpoint("drv/fut_bydd_trd", FUT),   # 지수 · 국채 · 통화 · 금 · 변동성지수 선물 — 정산가 · 미결제약정
    Endpoint("drv/opt_bydd_trd", OPT),   # 코스피200 · 미니 · 코스닥150 · 위클리 옵션, 행사가별 — 내재변동성
    Endpoint("idx/drvprod_dd_trd", IDX),  # 파생상품지수 — VKOSPI(코스피 200 변동성지수) 포함
)


def ledger_trading_days(krx_db: Path, d1: str, d2: str) -> list[str]:
    """원장 KRX 가 주식 가격을 받은 날(YYYYMMDD, 오름차순). 파일은 읽기 전용으로 연다."""
    con = sqlite3.connect(krx_db.absolute().as_uri() + "?mode=ro", uri=True)
    try:
        return [str(r[0]) for r in con.execute(
            "SELECT bas_dd FROM ingest_log WHERE endpoint=? AND status='ok' AND bas_dd BETWEEN ? AND ? "
            "ORDER BY bas_dd", (LEDGER_PRICE_ENDPOINT, d1, d2))]
    finally:
        con.close()


def targets(con: sqlite3.Connection, krx_db: Path, d1: str, d2: str, only: Sequence[str],
            refetch: bool) -> list[tuple[str, Endpoint]]:
    """부를 (날짜, 엔드포인트) — 날짜 오름차순. 이미 받은 것은 `refetch` 가 아니면 뺀다."""
    eps = [e for e in ENDPOINTS if wanted(e.path, only)]
    done = {e.path: (set() if refetch else store.ok_dates(con, SOURCE, e.path)) for e in eps}
    return [(d, e) for d in ledger_trading_days(krx_db, d1, d2) for e in eps if d not in done[e.path]]


def _ledger_krx() -> ModuleType:
    # 지연 import — backfill_krx 는 import 시점에 비밀 파일(QL_ENV)을 요구한다
    import backfill_krx

    return backfill_krx


def run(con: sqlite3.Connection, ctx: store.RunContext, *, krx_db: Path, frm: str | None, to: str | None,
        only: Sequence[str], refetch: bool) -> Tally:
    tally = Tally(SOURCE)
    if not krx_db.exists():
        tally.failed += 1
        tally.stopped = f"거래일을 읽을 {krx_db.name} 없음"
        return tally
    d1, d2 = window(ctx.clock(), frm, to, backfill=ctx.backfill, backfill_from=BACKFILL_FROM)
    todo = targets(con, krx_db, d1, d2, only, refetch)
    backfill = {e.path: store.is_backfill(con, ctx, SOURCE, e.path) for e in ENDPOINTS}
    used = store.calls_today(con, SOURCE, ctx.clock())
    pending_from = (ctx.clock().astimezone(store.KST).date() - dt.timedelta(days=PENDING_DAYS)).strftime("%Y%m%d")
    unauthorized: set[str] = set()
    streak = 0
    krx = _ledger_krx()
    for i, (day, ep) in enumerate(todo):
        if used >= DAY_BUDGET:
            tally.stopped = f"하루 예산 {DAY_BUDGET}콜 도달"
        elif streak >= ABORT_STREAK:
            tally.stopped = f"연속 실패 {streak}건"
        if tally.stopped:
            tally.skipped += len(todo) - i
            break
        if ep.path in unauthorized:
            tally.skipped += 1
            continue
        t0 = time.monotonic()
        rows, verdict = krx.call(ep.path, day)
        n_calls = krx.MAX_RETRY if verdict == "rate" else 1   # 유량 · 5xx 로 끝난 콜은 최대 시도 수로 센다
        status, note, n_new = verdict, "", 0
        if verdict == "ok" and rows:
            try:
                with con:
                    n_new = store.store_snapshot(con, ep.table, day, rows, ctx=ctx, fetched_at=ctx.now(),
                                                 backfill=backfill[ep.path])
            except store.ShapeError as e:
                status, note = "shape", str(e)
        elif verdict == "holiday" and day >= pending_from:   # 원장 KRX 가 거래일로 확인한 날의 빈 응답 = 아직 공표 전
            status, note = "pending", "empty response on a ledger trading day — not published yet"
        elif verdict == "holiday":
            status, note = "empty", f"empty response on a ledger trading day older than {PENDING_DAYS} days"
        elif verdict == "fatal":
            note = "401 Unauthorized — AUTH_KEY 만료 · 이용 신청 없음"
            unauthorized.add(ep.path)
        with con:
            store.log(con, ctx, source=SOURCE, series=ep.path, req_from=day, req_to=day, n_calls=n_calls,
                      n_rows=len(rows) if rows else 0, n_new=n_new, status=status, backfill=backfill[ep.path],
                      note=note)
        used += n_calls
        tally.n_calls += n_calls
        tally.n_new += n_new
        if status == "ok":
            tally.ok += 1
            streak = 0
        elif status == "pending":
            tally.pending += 1
        else:
            tally.failed += 1
            streak += status != "empty"  # 빈 응답은 서버가 답한 것이다 — 세면 과거의 빈 날 몇 개가 백필을 매번 같은 자리에서 멈춘다
            print(f"[macro] krx_drv {ep.path} {day} {status} {note}".rstrip())
        if (i + 1) % 300 == 0:
            print(f"[macro] krx_drv {i + 1}/{len(todo)} {tally.line()}")
        time.sleep(max(0.0, 1.0 / krx.RATE - (time.monotonic() - t0)))
    return tally


def plan(con: sqlite3.Connection, now: dt.datetime, *, krx_db: Path, frm: str | None, to: str | None,
         only: Sequence[str], refetch: bool, backfill: bool) -> str:
    """부르지 않고 대상만 센다(`--plan`)."""
    d1, d2 = window(now, frm, to, backfill=backfill, backfill_from=BACKFILL_FROM)
    if not krx_db.exists():
        return f"{SOURCE} {d1}~{d2} 거래일을 읽을 {krx_db.name} 없음"
    return f"{SOURCE} {d1}~{d2} 콜 {len(targets(con, krx_db, d1, d2, only, refetch))} (하루 예산 {DAY_BUDGET})"
