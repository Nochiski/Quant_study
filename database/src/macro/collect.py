"""매크로 원장 수집 실행기 — `python -m macro.collect`(N-78, 계획 `docs/plans/2026-11-20-macro-stage1.md`).

  실시간(기본)   최근 15일을 받아 바뀐 행만 새 판본으로 쌓는다(ECOS 월 · 분기 항목은 매번 전 구간).
  `--backfill`   과거 구간을 받는다 — KRX 파생 · KIS 는 2010-01-04 부터, ECOS 일 항목은 전 구간. 넣는 행은 `is_backfill=1`.
  `--from/--to`  조회 구간(YYYYMMDD, KST 날짜)을 직접 준다. 실시간 실행에서는 최근 15일 안에서만 좁힐 수 있다 — 더 이른
                 구간은 `--backfill` 과 함께 준다(실시간 실행이 받으면 소급분이 `is_backfill=0` 으로 들어간다).
  `--source`     ecos · krx · kis 가운데 고른다(쉼표). `--only` 는 계열 이름 무늬(쉼표, `fnmatch`)로 더 좁힌다 —
                 예: `--only '817Y002/D/010200000,N/SPX'`, ECOS 일 항목만 `--only '*/D/*'`.
  `--refetch`    KRX 파생에서 이미 받은 날짜도 다시 부른다(내용이 같으면 새 판본을 만들지 않는다). 이어 받기가 없다 —
                 매번 구간의 처음부터 다시 부르므로 `--from/--to` 로 하루 예산 안 구간만 준다.
  `--plan`       부르지 않고 대상 · 콜 수만 찍는다. 파일도 만들지 않는다.
  `--db`         원장 경로(기본 `$QL_HOME/data/raw/macro.db`). 기본 경로의 원장이 없거나 0바이트면 실시간 실행은 만들지 않고 실패로
                 끝낸다 — 사라진 원장을 새 파일이 덮으면 토요일 백업이 마지막 온전한 사본을 지운다(N-84). 새로 만드는 것은
                 `--backfill` 이나 `--db` 를 준 실행뿐이다. 관측 · 시험은 다른 경로로 돌린다. 하루 예산은 이 파일의
                 기록으로 세므로 파일마다 따로다 — 같은 날 두 파일로 돌리면 각자 예산을 쓴다.
  `--krx-db`     KRX 파생의 거래일을 읽을 원장 KRX 경로(기본 `$QL_HOME/data/raw/krx.db`, 읽기 전용).

원천끼리는 격리한다 — 하나가 예외로 죽어도 나머지는 끝까지 간다. 마지막 줄이 실행 요약이다(래퍼가 알림 본문으로 쓴다).
종료코드: 0 전부 받음 · 5 못 받은 단위가 있거나 중간에 멈춤(래퍼가 warn) · 1 예상 밖 예외 · 원장 파일 없음 · 2 인자 오류.
운영 DB 로는 `scripts/macro_collect.sh` 로만 돌린다 — 래퍼 밖에서 돌리면 자기 락이 없어 두 실행이 같은 콜을 두 번 쓴다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
import traceback
from collections.abc import Callable, Sequence
from pathlib import Path

from macro import ecos, kis_ovs, krx_drv, store
from macro.tally import Tally, wanted, window

SOURCES = ("ecos", "krx", "kis")


def _csv(value: str) -> list[str]:
    return [x.strip() for x in value.split(",") if x.strip()]


def _date(value: str) -> str:
    try:
        dt.datetime.strptime(value, "%Y%m%d")  # noqa: DTZ007  # reason: 형식 검사만 한다
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"날짜는 YYYYMMDD 다: {value!r}") from e
    return value


def main(argv: Sequence[str] | None = None, clock: Callable[[], dt.datetime] | None = None) -> int:
    p = argparse.ArgumentParser(prog="macro.collect",
                                description="ECOS · KRX 파생 · KIS 해외 시세 → data/raw/macro.db (N-78)")
    p.add_argument("--source", default=",".join(SOURCES), help=f"쉼표로 고른다: {' · '.join(SOURCES)}")
    p.add_argument("--only", default="", help="계열 이름 무늬(쉼표, fnmatch)")
    p.add_argument("--from", dest="frm", type=_date, default=None, metavar="YYYYMMDD")
    p.add_argument("--to", type=_date, default=None, metavar="YYYYMMDD")
    p.add_argument("--backfill", action="store_true", help="과거 구간 — 넣는 행은 is_backfill=1")
    p.add_argument("--refetch", action="store_true", help="KRX 파생: 받은 날짜도 다시 부른다")
    p.add_argument("--plan", action="store_true", help="부르지 않고 대상 · 콜 수만 찍는다")
    p.add_argument("--db", default=None, help="원장 경로 (기본 $QL_HOME/data/raw/macro.db)")
    p.add_argument("--krx-db", default=None, help="거래일을 읽을 원장 KRX 경로 (기본 $QL_HOME/data/raw/krx.db)")
    a = p.parse_args(argv)
    sources, only = _csv(a.source), _csv(a.only)
    if not sources or set(sources) - set(SOURCES):
        p.error(f"--source 는 {' · '.join(SOURCES)} 가운데서 고른다: {a.source!r}")
    base = Path(os.environ.get("QL_HOME") or Path(__file__).resolve().parents[2])
    db = Path(a.db) if a.db else base / "data" / "raw" / "macro.db"
    krx_db = Path(a.krx_db) if a.krx_db else base / "data" / "raw" / "krx.db"
    clock = clock or (lambda: dt.datetime.now(dt.UTC))
    try:
        # 백필의 시작 날짜는 원천마다 달라 여기서는 가리지 않는다(가장 이른 값을 준다)
        window(clock(), a.frm, a.to, backfill=a.backfill, backfill_from="00000000")
    except ValueError as e:
        p.error(str(e))
    series = {"ecos": [it.series for it in ecos.ITEMS], "krx": [e.path for e in krx_drv.ENDPOINTS],
              "kis": [c.series for c in kis_ovs.CODES]}
    unmatched = [pat for pat in only if not any(wanted(s, [pat]) for name in sources for s in series[name])]
    if unmatched:
        p.error(f"--only 무늬에 맞는 계열이 고른 원천({' · '.join(sources)})에 없다: {unmatched}")

    if a.plan:
        con = store.open_for_plan(db)
        try:
            lines = {
                "ecos": lambda: ecos.plan(clock(), frm=a.frm, to=a.to, only=only, backfill=a.backfill),
                "krx": lambda: krx_drv.plan(con, clock(), krx_db=krx_db, frm=a.frm, to=a.to, only=only,
                                            refetch=a.refetch, backfill=a.backfill),
                "kis": lambda: kis_ovs.plan(clock(), frm=a.frm, to=a.to, only=only, backfill=a.backfill),
            }
            for name in sources:
                print(f"[macro] plan {lines[name]()}")
        finally:
            con.close()
        return 0

    if not a.backfill and not a.db and (not db.exists() or db.stat().st_size == 0):
        print("[macro] 원장 data/raw/macro.db 가 없거나 0바이트다 — 새로 만들지 않는다. 백업에서 되살린다"
              "(처음 만드는 것이면 --backfill)")
        return 1

    con = store.connect(db)
    try:
        ctx = store.start_run(con, backfill=a.backfill, args=" ".join(argv if argv is not None else sys.argv[1:]),
                              clock=clock)
        runners: dict[str, Callable[[], Tally]] = {
            "ecos": lambda: ecos.run(con, ctx, frm=a.frm, to=a.to, only=only),
            "krx": lambda: krx_drv.run(con, ctx, krx_db=krx_db, frm=a.frm, to=a.to, only=only, refetch=a.refetch),
            "kis": lambda: kis_ovs.run(con, ctx, frm=a.frm, to=a.to, only=only),
        }
        parts: list[str] = []
        clean, crashed = True, False
        for name in sources:
            try:
                tally = runners[name]()
            except Exception as e:  # noqa: BLE001  # reason: 원천끼리 격리 — 하나가 죽어도 나머지는 끝까지 간다(rc 1 로 알린다)
                con.rollback()
                crashed = True
                traceback.print_exc()
                parts.append(f"{name} 예외 {type(e).__name__}")
                continue
            clean = clean and tally.clean
            parts.append(tally.line())
        summary = f"[macro] run={ctx.run_id} mode={'backfill' if a.backfill else 'live'} | " + " | ".join(parts)
        store.finish_run(con, ctx, summary)
    finally:
        con.close()
    print(summary)
    return 1 if crashed else 0 if clean else 5


if __name__ == "__main__":
    sys.exit(main())
