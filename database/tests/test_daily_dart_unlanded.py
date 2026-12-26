"""목록에는 있는데 표에 없는 DART 공시 세기(N-117) - 원장 건전성 `dart.unlanded`."""
from __future__ import annotations

import datetime as dt
import sqlite3

from daily import dart_daily as dd
from daily import dart_unlanded as du
from daily import ledger_health as lh

NOW = "2026-12-26T15:00:00"                  # 12-27 00:00 KST
C1 = "00126380"


def _seen(days: float) -> str:
    return (dt.datetime.strptime(NOW, "%Y-%m-%dT%H:%M:%S") - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


def _db(filings: list[tuple[str, float]], landed: tuple[str, ...] = ()) -> sqlite3.Connection:
    """임원 보고 공시 (접수번호, 처음 본 지 며칠)와 표에 들어온 접수번호."""
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE dart_disclosure (row_hash TEXT PRIMARY KEY, rcept_no TEXT, rcept_dt TEXT, "
                "corp_code TEXT, stock_code TEXT, report_nm TEXT, collected_at TEXT NOT NULL)")
    con.executemany("INSERT INTO dart_disclosure VALUES (?,?,?,?,'005930','임원ㆍ주요주주특정증권등소유상황보고서',?)",
                    [(rno, rno, rno[:8], C1, _seen(days)) for rno, days in filings])
    con.execute("CREATE TABLE dart_elestock (row_hash TEXT PRIMARY KEY, rcept_no TEXT, req_corp_code TEXT, "
                "collected_at TEXT NOT NULL)")
    con.executemany("INSERT INTO dart_elestock VALUES (?,?,?,'t')", [(r, r, C1) for r in landed])
    return con


def test_counts_retrying_newly_given_up_and_given_up() -> None:
    d = dd.LANDING_DAYS
    con = _db([("20261225000001", 1), ("20261225000002", 2),           # 다시 묻는 중(하나는 들어옴)
               ("20261215000001", d + 0.5),                            # 오늘 새로 끝내 못 받음
               ("20261201000001", d + 15),                             # 지난 '끝내 못 받음'
               ("20261101000001", d + du.LOOKBACK_DAYS + 5)],          # 세는 기간 밖
              landed=("20261225000002",))
    u = du.count(con, NOW)
    assert (u.retrying, u.given_up_new, u.given_up, u.sample) == (1, 1, 2, ("20261215000001",))
    assert u.ok


def test_warns_when_more_filings_than_usual_were_given_up_today() -> None:
    con = _db([(f"2026121500{i:04d}", dd.LANDING_DAYS + 0.5) for i in range(du.GIVEUP_WARN + 1)])
    u = du.count(con, NOW)
    assert (u.given_up_new, u.ok) == (du.GIVEUP_WARN + 1, False)
    check = {c.name: c for c in lh.check_dart(con, "20261224", True, NOW)}["dart.unlanded"]
    assert (check.level, check.status) == (lh.Level.WARN, lh.Status.FAIL)
    assert check.value["given_up_new"] == du.GIVEUP_WARN + 1  # type: ignore[index]
