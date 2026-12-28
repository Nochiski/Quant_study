"""S28 `macro_series` — 매크로 값의 공개일과 뷰 `v_macro_series` (N-101). 값은 모두 지어낸 것이다.

공개일은 백테스트가 미래를 보는지를 정한다. 앞 절은 SQL 을 메모리 위 원장 조각에 바로 돌려 규칙을 하나씩 보고, 뒤 절은
선언한 계열을 모두 갖춘 합성 stage 위에서 실제 `build_table` 로 게이트를 본다.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import importlib.util
import json
from collections.abc import Callable
from pathlib import Path

import duckdb
import pytest
from equity import build, catalog, model, rules_s28, views
from equity.baseline import Baseline
from equity.gates import GateResult, GateStatus
from equity.rules_s28 import OPEN_SERIES, SERIES, WRONG_VALUES, Access, WrongValue

D = dt.date
_SEEN = "fetched_at_utc VARCHAR, is_backfill BOOLEAN"
_DDL = {
    "stg_macro_ingest": f"source VARCHAR, series VARCHAR, req_from VARCHAR, req_to VARCHAR, status VARCHAR, n_rows BIGINT, {_SEEN}",
    "stg_macro_ecos": f"series VARCHAR, period VARCHAR, period_end DATE, value DECIMAL(20,4), unit_name VARCHAR, {_SEEN}",
    "stg_macro_kis_ovs": f"series VARCHAR, date DATE, close DECIMAL(20,4), {_SEEN}",
    "stg_macro_drv_index_daily": f"date DATE, index_name VARCHAR, close DECIMAL(20,4), {_SEEN}",
    "stg_macro_fut_daily": ("date DATE, contract_code VARCHAR, contract_name VARCHAR, product VARCHAR, session VARCHAR, "
                            f"settle DECIMAL(20,4), spot DECIMAL(20,4), open_interest BIGINT, {_SEEN}"),
    "stg_macro_opt_daily": ("date DATE, contract_name VARCHAR, product VARCHAR, option_type VARCHAR, session VARCHAR, "
                            f"volume BIGINT, open_interest BIGINT, implied_vol DECIMAL(20,4), {_SEEN}"),
}
BY_ID = {s.series_id: s for s in SERIES}
K200F, K200O = "코스피200 선물", "코스피200 옵션"


def utc(kst: str) -> str:
    """'2026-10-15 17:20'(한국 시각) → 원장이 적는 UTC 문자열."""
    return (dt.datetime.fromisoformat(kst) - dt.timedelta(hours=9)).strftime("%Y-%m-%dT%H:%M:%SZ")


def period_end(period: str) -> dt.date:
    if len(period) == 8:
        return D.fromisoformat(f"{period[:4]}-{period[4:6]}-{period[6:]}")
    y = int(period[:4])
    m = int(period[5:]) * 3 if "Q" in period else int(period[4:])
    return (D(y + m // 12, m % 12 + 1, 1)) - dt.timedelta(days=1)


class Ledger:
    """stage 6표의 조각. `got` 은 수집 한 번(값 + ok 기록), `answered` 는 값 없이 답만 한 수집이다."""

    def __init__(self) -> None:
        self.con = duckdb.connect()
        for table, cols in _DDL.items():
            self.con.execute(f"CREATE TABLE {table} ({cols})")

    def add(self, table: str, *row: object) -> None:
        self.con.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(row))})", row)

    def log(self, series_id: str, period: str, kst: str, *, status: str = "ok", n_rows: int = 1,
            backfill: bool = False) -> None:
        s = BY_ID[series_id]
        self.add("stg_macro_ingest", s.source, s.log_series, period, period, status, n_rows, utc(kst), backfill)

    def row(self, series_id: str, period: str, value: float | None, kst: str, *, backfill: bool = False) -> None:
        s = BY_ID[series_id]
        if s.source == "ecos":
            self.add("stg_macro_ecos", s.log_series, period, period_end(period), value, s.unit or "천달러", utc(kst), backfill)
        elif s.source == "kis_ovs":
            self.add("stg_macro_kis_ovs", s.log_series, period_end(period), value, utc(kst), backfill)
        else:
            self.add("stg_macro_drv_index_daily", period_end(period), s.item, value, utc(kst), backfill)

    def got(self, series_id: str, period: str, value: float | None, kst: str, *, backfill: bool = False) -> None:
        self.row(series_id, period, value, kst, backfill=backfill)
        self.log(series_id, period, kst, backfill=backfill)

    def fut(self, day: str, kst: str, *rows: tuple[str, str, float | None, float | None, int]) -> None:
        """(종목명, 세션, 정산가, 현물가, 미결제)"""
        for name, session, settle, spot, oi in rows:
            self.add("stg_macro_fut_daily", period_end(day), name, name, K200F, session, settle, spot, oi, utc(kst), False)
        self.log("k200_basis_pct", day, kst)

    def opt(self, day: str, kst: str, *rows: tuple[str, str, int, int], product: str = K200O) -> None:
        """(권리, 세션, 거래량, 미결제)"""
        for right, session, volume, oi in rows:
            self.add("stg_macro_opt_daily", period_end(day), "코스피200 C 202612 400.0", product, right, session, volume, oi,
                     None, utc(kst), False)
        self.log("k200_pcr_oi", day, kst)

    def run(self) -> None:
        rules_s28.declare(self.con, rules_s28.MACRO_SERIES)
        self.con.execute("CREATE OR REPLACE TEMP TABLE out AS " +
                         rules_s28.MACRO_SERIES.sql_path.read_text(encoding="utf-8"))

    def rows(self, series_id: str) -> list[tuple[dt.date, float]]:
        """(공개일, 값) — 공개일 순."""
        self.run()
        return self.con.execute("SELECT available_date, value FROM out WHERE series_id = ? AND reject_reason IS NULL "
                                "ORDER BY 1", [series_id]).fetchall()

    def rejects(self, series_id: str) -> list[str]:
        self.run()
        return [r[0] for r in self.con.execute(
            "SELECT reject_reason FROM out WHERE series_id = ? AND reject_reason IS NOT NULL", [series_id]).fetchall()]


@pytest.fixture
def led() -> Ledger:
    return Ledger()


# ── 공개일 ①~④: 9월 소비자물가, 규칙의 날 R = 2026-10-10 ─────────────────────────────────────

CPI, SEP, R = "cpi", "202609", D(2026, 10, 10)


@pytest.mark.parametrize("day", ["2026-10-02", "2026-10-10"])
def test_a_value_seen_by_the_rule_day_is_public_the_day_we_saw_it(led: Ledger, day: str) -> None:
    led.got(CPI, SEP, 120.5, f"{day} 17:20")
    assert led.rows(CPI) == [(D.fromisoformat(day), 120.5)]


def test_available_basis_says_whether_we_saw_it_or_assumed_it(led: Ledger) -> None:
    led.got(CPI, SEP, 120.5, "2026-10-10 17:20")
    led.got("ppi", SEP, 120.5, "2026-12-23 21:00", backfill=True)
    led.run()
    assert led.con.execute("SELECT series_id, available_basis FROM out ORDER BY 1").fetchall() == [
        ("cpi", "measured"), ("ppi", "convention")]


@pytest.mark.parametrize("status", ["ok", "pending", "empty", "no_data", "stale", "shrunk"])
def test_a_late_release_is_public_only_when_it_arrives(led: Ledger, status: str) -> None:
    """② — 규칙의 날이 지나 원천이 답했는데 값이 없었다. 규칙의 날로 적으면 닷새 앞을 본다."""
    led.log(CPI, SEP, "2026-10-12 17:20", status=status)
    led.got(CPI, SEP, 120.5, "2026-10-15 17:20")
    assert led.rows(CPI) == [(D(2026, 10, 15), 120.5)]


@pytest.mark.parametrize(("answered", "expect"), [
    ("2026-10-09 17:20", R),                     # 규칙의 날 전에 없던 것은 늦은 발표가 아니다
    ("2026-10-10 17:20", D(2026, 10, 15)),       # 규칙의 날 당일부터 센다
    ("2026-10-14 17:20", D(2026, 10, 15)),
    ("2026-10-15 10:20", D(2026, 10, 15)),       # 하루 두 번 받는 날 — 오전에 없던 값이다
])
def test_which_empty_answers_prove_a_late_release(led: Ledger, answered: str, expect: dt.date) -> None:
    led.log(CPI, SEP, answered)
    led.got(CPI, SEP, 120.5, "2026-10-15 17:20")
    assert led.rows(CPI) == [(expect, 120.5)]


@pytest.mark.parametrize("failures", [[], ["2026-10-12 17:20", "2026-10-14 17:20"]])
def test_when_only_our_collection_failed_the_rule_day_stands(led: Ledger, failures: list[str]) -> None:
    """③ — 수집이 실패했거나 돌지 않았다. 발표는 제때였다."""
    for kst in failures:
        led.log(CPI, SEP, kst, status="error")
    led.got(CPI, SEP, 120.5, "2026-10-15 17:20")
    assert led.rows(CPI) == [(R, 120.5)]


def test_one_empty_answer_among_failures_means_a_late_release(led: Ledger) -> None:
    for kst, status in (("2026-10-11 17:20", "error"), ("2026-10-12 17:20", "ok"), ("2026-10-13 17:20", "error")):
        led.log(CPI, SEP, kst, status=status)
    led.got(CPI, SEP, 120.5, "2026-10-15 17:20")
    assert led.rows(CPI) == [(D(2026, 10, 15), 120.5)]


def test_an_answer_about_another_month_or_series_proves_nothing(led: Ledger) -> None:
    led.log(CPI, "202608", "2026-10-12 17:20")
    led.log("ppi", SEP, "2026-10-12 17:20")
    led.got(CPI, SEP, 120.5, "2026-10-15 17:20")
    assert led.rows(CPI) == [(R, 120.5)]


@pytest.mark.parametrize(("series_id", "period", "expect"), [
    (CPI, SEP, R), ("vkospi", "20250102", D(2025, 1, 3)), ("ktb3y", "20250102", D(2025, 1, 2)),
    ("spx", "20250102", D(2025, 1, 3))])
def test_history_fetched_in_bulk_is_dated_by_the_rule(led: Ledger, series_id: str, period: str, expect: dt.date) -> None:
    """④ — 받은 날로 적으면 과거가 통째로 비고, 기간 끝으로 적으면 미래를 본다."""
    led.log(series_id, period, "2026-12-22 21:00", status="empty", backfill=True)   # 백필 중 한 번의 빈 응답은 근거가 아니다
    led.got(series_id, period, 3.5, "2026-12-23 21:00", backfill=True)
    assert led.rows(series_id) == [(expect, 3.5)]
    assert expect not in (D(2026, 12, 23), period_end(period)) or series_id == "ktb3y"


def test_history_fetched_before_its_rule_day_is_dated_when_we_saw_it(led: Ledger) -> None:
    led.got(CPI, SEP, 120.5, "2026-10-03 21:00", backfill=True)
    assert led.rows(CPI) == [(D(2026, 10, 3), 120.5)]


def test_a_live_answer_without_the_value_outweighs_the_bulk_fetch(led: Ledger) -> None:
    led.log(CPI, SEP, "2026-10-12 17:20")
    led.got(CPI, SEP, 120.5, "2026-10-15 21:00", backfill=True)
    assert led.rows(CPI) == [(D(2026, 10, 15), 120.5)]


@pytest.mark.parametrize("backfill", [False, True])
@pytest.mark.parametrize("revised", ["2026-10-05", "2026-10-20", "2027-01-05"])
def test_a_revision_is_public_when_it_arrives_and_keeps_the_old_value(led: Ledger, backfill: bool, revised: str) -> None:
    led.got(CPI, SEP, 120.5, "2026-10-02 17:20", backfill=backfill)
    led.got(CPI, SEP, 121.0, f"{revised} 17:20")
    assert led.rows(CPI) == [(D(2026, 10, 2), 120.5), (D.fromisoformat(revised), 121.0)]


def test_two_values_on_one_day_leave_the_later_one(led: Ledger) -> None:
    led.got("wti", "20261105", 70.0, "2026-11-06 07:03")
    led.got("wti", "20261105", 71.0, "2026-11-06 10:03")
    assert led.rows("wti") == [(D(2026, 11, 6), 71.0)]


# ── 랙 0 계열(K · U)이 장이 끝난 뒤 알게 된 값: 기간 끝 11-04(수), 규칙의 날 11-05(목) ─────────────────

@pytest.mark.parametrize(("series_id", "revised", "expect"), [
    ("spx", "15:29", [(D(2026, 11, 5), 101.0)]),                              # 장중에 고쳐 받으면 그날 값이다
    ("spx", "15:30", [(D(2026, 11, 5), 100.0), (D(2026, 11, 6), 101.0)]),     # 장이 끝난 뒤면 다음 날부터
    ("spx", "17:35", [(D(2026, 11, 5), 100.0), (D(2026, 11, 6), 101.0)]),
    ("vkospi", "17:35", [(D(2026, 11, 5), 100.0), (D(2026, 11, 6), 101.0)]),
    ("ktb3y", "17:35", [(D(2026, 11, 4), 100.0), (D(2026, 11, 5), 101.0)]),     # 랙 1 계열은 전과 같다(이미 하루 늦다)
])
def test_a_revision_seen_after_the_close_is_public_the_next_day(led: Ledger, series_id: str, revised: str,
                                                                   expect: list[tuple[dt.date, float]]) -> None:
    led.got(series_id, "20261104", 100.0, "2026-11-05 07:03")
    led.got(series_id, "20261104", 101.0, f"2026-11-05 {revised}")
    led.log(series_id, "20261105", "2026-11-06 07:03")
    assert led.rows(series_id) == expect


def test_a_signal_day_does_not_see_the_revision_learned_after_its_close(led: Ledger) -> None:
    led.got("spx", "20261104", 100.0, "2026-11-05 07:03")
    led.got("spx", "20261104", 101.0, "2026-11-05 17:35")
    led.log("spx", "20261105", "2026-11-06 07:03")
    got = seen(led, sessions("2026-11-02", "2026-11-06"), "spx")
    assert (got[D(2026, 11, 5)], got[D(2026, 11, 6)]) == (100.0, 101.0)


@pytest.mark.parametrize(("status", "expect"), [
    ("empty", D(2026, 11, 6)),          # 아침에 원천이 답했는데 없던 값 — 장이 끝난 뒤 처음 안 값이다
    ("error", D(2026, 11, 5)),          # 아침 수집이 실패했을 뿐이다 — 값은 제때 나와 있었다(③)
])
def test_a_first_value_seen_after_the_close_waits_only_if_the_source_had_answered_without_it(
        led: Ledger, status: str, expect: dt.date) -> None:
    led.log("spx", "20261104", "2026-11-05 10:20", status=status, n_rows=0)
    led.got("spx", "20261104", 101.0, "2026-11-05 17:35")
    led.log("spx", "20261105", "2026-11-06 07:03")
    assert led.rows("spx") == [(expect, 101.0)]


def test_a_late_first_value_seen_after_the_close_waits_for_the_next_day(led: Ledger) -> None:
    """다음 날 판에 들어올 행이다 — 격리 비율에 넣지 않는다."""
    led.log("spx", "20261104", "2026-11-05 10:20", status="empty", n_rows=0)
    led.got("spx", "20261104", 101.0, "2026-11-05 17:35")
    assert led.rows("spx") == []
    assert led.rejects("spx") == ["after_close"]
    assert "after_close" in rules_s28.MACRO_SERIES.waiting_reasons


def test_a_spread_follows_a_leg_revised_after_the_close(led: Ledger) -> None:
    led.got("us10y", "20261104", 4.0, "2026-11-05 07:03")
    led.got("us1y", "20261104", 3.0, "2026-11-05 07:03")
    led.got("us10y", "20261104", 4.5, "2026-11-05 17:35")
    led.log("us10y", "20261105", "2026-11-06 07:03")
    assert led.rows("us_term_10y1y") == [(D(2026, 11, 5), 1.0), (D(2026, 11, 6), 1.5)]


def test_a_version_that_changed_elsewhere_is_not_a_new_value(led: Ledger) -> None:
    """KRX 는 그날 응답의 한 칸만 바뀌어도 전체가 새 판본이다."""
    led.got("vkospi", "20261105", 20.0, "2026-11-06 17:20")
    led.got("vkospi", "20261105", 20.0, "2026-11-09 17:20")
    assert led.rows("vkospi") == [(D(2026, 11, 6), 20.0)]


def test_a_value_released_inside_its_own_month_waits_for_the_month_end(led: Ledger) -> None:
    """소비자심리는 그달 하순에 나온다. 공개일이 기간 끝보다 이를 수는 없다(EG2)."""
    led.got("consumer_sentiment", SEP, 99.0, "2026-09-23 17:20")
    led.log("consumer_sentiment", SEP, "2026-10-01 17:20")
    assert led.rows("consumer_sentiment") == [(D(2026, 9, 30), 99.0)]


def test_a_value_not_yet_public_is_held_back(led: Ledger) -> None:
    led.got("consumer_sentiment", SEP, 99.0, "2026-09-23 17:20")
    assert led.rows("consumer_sentiment") == []
    assert led.rejects("consumer_sentiment") == ["not_published"]


# ── 쓸 수 있는 판본: 장중 값 · 행이 준 판본 · 기록 없는 판본 ─────────────────────────────────────

@pytest.mark.parametrize(("series_id", "during", "after"), [
    ("nikkei", "2026-11-05 17:20", "2026-11-05 17:30"),        # 아시아 마감 08:30 UTC
    ("spx", "2026-11-06 06:59", "2026-11-06 07:00"),           # 미국 · 유럽 마감 22:00 UTC
])
def test_a_price_taken_before_the_close_is_dropped(led: Ledger, series_id: str, during: str, after: str) -> None:
    led.got(series_id, "20261105", 100.0, during)
    assert led.rows(series_id) == []
    assert led.rejects(series_id) == ["intraday"]
    led.row(series_id, "20261105", 102.0, after)               # 닫힌 뒤 받았는데 그 실행이 실패했다 — 기다리는 행이 아니다
    led.log(series_id, "20261105", after, status="error")
    assert led.rejects(series_id) == ["not_whole"]
    on_time = Ledger()
    on_time.got(series_id, "20261105", 100.0, during)
    on_time.got(series_id, "20261105", 101.0, after)
    assert [v for _, v in on_time.rows(series_id)] == [101.0]
    assert on_time.rejects(series_id) == []


@pytest.mark.parametrize(("series_id", "expect"), [
    ("nikkei", D(2026, 11, 5)), ("spx", D(2026, 11, 6)), ("dax", D(2026, 11, 6)), ("us10y", D(2026, 11, 6)),
    ("wti", D(2026, 11, 6))])
def test_an_intraday_price_confirmed_after_the_close_counts(led: Ledger, series_id: str, expect: dt.date) -> None:
    """마감 뒤 다시 받아도 값이 같으면 원장에 새 판본이 안 쌓인다 — 그 확인 기록이 없으면 그날 값이 영영 빠진다.
    공개일은 받은 날이 아니라 그 시장이 닫힌 한국 날짜다 — 미국 · 유럽은 다음 날 아침에 닫힌다."""
    led.got(series_id, "20261105", 100.0, "2026-11-05 17:20")
    led.log(series_id, "20261105", "2026-11-06 17:20")
    assert led.rows(series_id) == [(expect, 100.0)]


def test_an_intraday_price_blanked_after_the_close_is_not_a_close(led: Ledger) -> None:
    """마감 뒤 답이 그 날짜를 빈 값으로 돌려줬다 — 장중 값을 마감 값으로 굳히지도, 아직 기다리는 행으로 숨기지도 않는다."""
    led.got("spx", "20261105", 100.0, "2026-11-05 17:35")
    led.got("spx", "20261105", None, "2026-11-05 18:35")       # 아직 장중이다
    assert (led.rows("spx"), led.rejects("spx")) == ([], ["intraday"])
    led.got("nasdaq", "20261105", 100.0, "2026-11-05 17:35")
    led.got("nasdaq", "20261105", None, "2026-11-06 10:20")
    assert (led.rows("nasdaq"), led.rejects("nasdaq")) == ([], ["not_whole"])


def test_a_spread_of_intraday_legs_waits_for_the_close(led: Ledger) -> None:
    for leg, value in (("us10y", 4.5), ("us1y", 4.0)):
        led.got(leg, "20261105", value, "2026-11-05 17:35")
        led.log(leg, "20261105", "2026-11-06 10:20")
    assert led.rows("us_term_10y1y") == [(D(2026, 11, 6), 0.5)]


def test_a_final_price_seen_the_next_day_keeps_its_market_date(led: Ledger) -> None:
    """장중에 답한 것은 '마감 값이 없었다'는 근거가 아니다. 마감 뒤에 답한 것은 근거다."""
    led.got("nikkei", "20261105", 100.0, "2026-11-05 17:20")
    led.got("nikkei", "20261105", 101.0, "2026-11-06 17:20")
    assert led.rows("nikkei") == [(D(2026, 11, 5), 101.0)]
    led.log("shanghai", "20261105", "2026-11-05 18:00")
    led.got("shanghai", "20261105", 101.0, "2026-11-06 17:20")
    assert led.rows("shanghai") == [(D(2026, 11, 6), 101.0)]


def test_a_shrunken_answer_never_replaces_the_whole_one(led: Ledger) -> None:
    led.fut("20261105", "2026-11-06 17:20", ("코스피200 F 202612", "day", 101.0, 100.0, 30),
            ("코스피200 F 202703", "day", 102.0, 100.0, 12))
    led.add("stg_macro_fut_daily", D(2026, 11, 5), "x", "코스피200 F 202612", K200F, "day", 101.0, 100.0, 30,
            utc("2026-11-09 17:20"), False)
    led.log("k200_basis_pct", "20261105", "2026-11-09 17:20", status="shrunk")
    assert led.rows("k200_fut_oi") == [(D(2026, 11, 6), 42.0)]


@pytest.mark.parametrize("status", [None, "shrunk", "error"])
def test_a_value_without_a_successful_collection_record_is_not_whole(led: Ledger, status: str | None) -> None:
    led.row("vkospi", "20261105", 20.0, "2026-11-06 17:20")
    if status:
        led.log("vkospi", "20261105", "2026-11-06 17:20", status=status)
    assert led.rows("vkospi") == []
    assert led.rejects("vkospi") == ["not_whole"]
    led.got("spx", "20261104", 99.0, "2026-11-05 17:35")        # 같은 실행의 기록이 다른 날짜만 담았다
    led.row("spx", "20261105", 100.0, "2026-11-05 17:35")       # 장중이어도 수집 기록이 없으면 기다리는 행이 아니다
    assert led.rejects("spx") == ["not_whole"]


@pytest.mark.parametrize(("series_id", "period", "n_rows"), [
    ("spx", "20261106", 1),                      # 다른 날짜만 담은 기록
    ("nasdaq", "20261105", 1),                   # 같은 원천의 다른 계열
    ("spx", "20261105", 0),                      # ok 인데 받은 행이 없다
])
def test_only_a_record_that_covers_the_value_confirms_it(led: Ledger, series_id: str, period: str, n_rows: int) -> None:
    led.row("spx", "20261105", 100.0, "2026-11-06 10:20")
    led.log(series_id, period, "2026-11-06 10:20", n_rows=n_rows)
    assert (led.rows("spx"), led.rejects("spx")) == ([], ["not_whole"])


def test_an_empty_value_is_neither_a_value_nor_a_reject(led: Ledger) -> None:
    led.got("vkospi", "20261105", None, "2026-11-06 17:20")
    assert (led.rows("vkospi"), led.rejects("vkospi")) == ([], [])


# ── 값 · 단위 · value_basis ──────────────────────────────────────────────────────────────

def test_futures_series_use_the_day_session_of_outright_contracts(led: Ledger) -> None:
    led.fut("20261105", "2026-11-06 17:20",
            ("코스피200 F 202703 (주간)", "day", 103.0, 100.0, 7), ("코스피200 F 202612 (주간)", "day", 101.0, 100.0, 30),
            ("코스피200 F 202612 (야간)", "night", 150.0, 100.0, 1000), ("코스피200 SP 2612-2703 (주간)", "day", 2.0, 100.0, 500))
    assert led.rows("k200_basis_pct") == [(D(2026, 11, 6), pytest.approx(1.0))]
    assert led.rows("k200_fut_oi") == [(D(2026, 11, 6), 37.0)]


def test_a_front_contract_without_settlement_leaves_the_basis_blank(led: Ledger) -> None:
    led.fut("20261105", "2026-11-06 17:20", ("코스피200 F 202612", "day", None, 100.0, 30),
            ("코스피200 F 202703", "day", 103.0, 100.0, 7))
    assert led.rows("k200_basis_pct") == []
    assert led.rows("k200_fut_oi") == [(D(2026, 11, 6), 37.0)]


def test_put_call_ratio_is_put_over_call_in_the_day_session(led: Ledger) -> None:
    led.opt("20261105", "2026-11-06 17:20", ("PUT", "day", 30, 80), ("CALL", "day", 20, 100), ("CALL", "day", 20, 100),
            ("PUT", "night", 900, 900))
    led.opt("20261105", "2026-11-06 17:20", ("PUT", "day", 900, 900), product="미니코스피200 옵션")
    assert led.rows("k200_pcr_volume") == [(D(2026, 11, 6), 0.75)]
    assert led.rows("k200_pcr_oi") == [(D(2026, 11, 6), 0.4)]


def test_a_spread_waits_for_both_legs_and_follows_their_revisions(led: Ledger) -> None:
    led.got("ktb10y", "20261105", 3.7, "2026-11-05 17:20")
    assert led.rows("kr_term_10y3y") == []
    led.log("ktb3y", "20261105", "2026-11-05 17:20")
    led.got("ktb3y", "20261105", 3.2, "2026-11-06 17:20")
    led.got("ktb3y", "20261105", 3.3, "2026-11-10 17:20")
    assert led.rows("kr_term_10y3y") == [(D(2026, 11, 6), 0.5), (D(2026, 11, 10), 0.4)]


def test_value_basis_tells_a_first_print_from_revised_history(led: Ledger) -> None:
    led.got(CPI, "202608", 120.0, "2026-10-01 21:00", backfill=True)
    led.got(CPI, SEP, 120.5, "2026-10-02 17:20")
    led.got("ktb3y", "20260901", 3.0, "2026-10-01 21:00", backfill=True)
    led.run()
    assert led.con.execute("SELECT series_id, date, value_basis, unit FROM out ORDER BY 1, 2").fetchall() == [
        ("cpi", D(2026, 8, 31), "revised_history", "지수"), ("cpi", D(2026, 9, 30), "first_seen", "지수"),
        ("ktb3y", D(2026, 9, 1), "final", "%")]


# ── 선언 ────────────────────────────────────────────────────────────────────────────────

def test_the_declaration_covers_exactly_what_the_collectors_fetch() -> None:
    from macro import ecos, kis_ovs
    by_source = {src: {s.log_series for s in SERIES if s.source == src and s.kind == "series"} for src in ("ecos", "kis_ovs")}
    assert by_source == {"ecos": {i.series for i in ecos.ITEMS}, "kis_ovs": {c.series for c in kis_ovs.CODES}}
    assert (len(SERIES), len(BY_ID), len(OPEN_SERIES)) == (69, 69, 60)
    assert {s.series_id for s in SERIES if s.access is Access.REVISED} == {
        "leading_index", "coincident_index", "all_industry_output", "all_industry_output_nsa", "current_account", "m2",
        "gdp_qoq"}
    # 앞뒤 달을 견주는 이름은 계절조정이다 — 원계열은 명절이 든 달마다 크게 흔들린다
    assert (BY_ID["all_industry_output"].log_series, BY_ID["all_industry_output_nsa"].log_series) == (
        "901Y033/M/A00/2", "901Y033/M/A00/1")
    assert [s.series_id for s in SERIES if s.kind == "series" and s.start is None] == []


def test_kospi_and_kosdaq_are_not_defined_a_second_time() -> None:
    assert not {s.item for s in SERIES} & {"코스피", "코스닥", "코스피 200", "코스닥 150"}


# ── 뷰: 신호일마다 보이는 값 ────────────────────────────────────────────────────────────────

def sessions(first: str, last: str, holidays: tuple[str, ...] = ()) -> list[dt.date]:
    a, b = D.fromisoformat(first), D.fromisoformat(last)
    days = [a + dt.timedelta(days=i) for i in range((b - a).days + 1)]
    return [d for d in days if d.weekday() < 5 and d.isoformat() not in holidays]


def view(led: Ledger, cal: list[dt.date]) -> duckdb.DuckDBPyConnection:
    led.run()
    con = led.con
    con.execute("CREATE OR REPLACE TEMP TABLE macro_series AS SELECT * EXCLUDE (reject_reason) FROM out WHERE reject_reason IS NULL")
    con.execute("CREATE OR REPLACE TEMP TABLE trading_calendar AS SELECT unnest(?::DATE[]) AS date", [cal])
    con.execute("CREATE OR REPLACE TEMP TABLE universe_daily AS SELECT t AS ticker, date FROM trading_calendar, (VALUES ('000001'), ('000002')) x(t)")
    views.install_temp_macros(con, {t: t for t in views.MACRO_INPUTS["v_macro_series"]}, names=("v_macro_series",))
    return con


def seen(led: Ledger, cal: list[dt.date], series_id: str, as_of: dt.date | None = None) -> dict[dt.date, float | None]:
    return dict(view(led, cal).execute(f"SELECT date, {series_id} FROM v_macro_series(?) WHERE ticker = '000001' ORDER BY 1",
                                       [as_of or cal[-1]]).fetchall())


def first_signal_day(led: Ledger, cal: list[dt.date], series_id: str) -> dt.date:
    """그 값이 처음 쓰이는 신호일 — 뷰에 처음 보인 거래일에 규칙의 랙(세션)을 더한다."""
    got = seen(led, cal, series_id)
    return cal[next(i for i, d in enumerate(cal) if got[d] is not None) + BY_ID[series_id].rule.lag_sessions]


# 기간 끝 2026-11-05(목) — 계획 2절 표의 '실제로 처음 보이는 날'
@pytest.mark.parametrize(("series_id", "period", "expect"), [
    ("vkospi", "20261105", D(2026, 11, 6)),                # K 다음 거래일
    ("ktb3y", "20261105", D(2026, 11, 6)),                 # B 다음 거래일
    ("bok_base_rate", "20261105", D(2026, 11, 10)),        # L 11-08(일) — 다음 거래일의 다음 거래일
    ("bok_base_rate", "20261102", D(2026, 11, 6)),         # L 11-05(목)의 다음 거래일
    ("kofr", "20261105", D(2026, 11, 9)),                  # F 다다음 거래일
    ("nikkei", "20261105", D(2026, 11, 6)),                # A 다음 거래일
    ("spx", "20261105", D(2026, 11, 6)),                   # U 다음 거래일
    ("wti", "20261105", D(2026, 11, 9)),                   # C 다다음 거래일
    ("cpi", "202610", D(2026, 11, 11)),                    # M(10) — 11-10 의 다음 거래일
    ("ppi", "202610", D(2026, 12, 1)),                     # M(30) — 11-30 의 다음 거래일
    # 금요일 자료: 규칙의 날이 토요일이다
    ("vkospi", "20261106", D(2026, 11, 9)), ("spx", "20261106", D(2026, 11, 9)), ("wti", "20261106", D(2026, 11, 10)),
    ("ktb3y", "20261106", D(2026, 11, 9)),
])
def test_first_signal_day_matches_the_rule_table(led: Ledger, series_id: str, period: str, expect: dt.date) -> None:
    led.got(series_id, period, 3.5, "2026-12-23 21:00", backfill=True)
    assert first_signal_day(led, sessions("2026-10-26", "2026-12-23"), series_id) == expect


@pytest.mark.parametrize("arrived", ["2026-11-08", "2026-11-09"])       # 원천이 달력으로 사흘 늦게 실어 일요일에 받을 때 · 다음 날 받을 때
def test_a_base_rate_change_reaches_history_no_earlier_than_live(led: Ledger, arrived: str) -> None:
    """목요일에 바뀐 금리 — 과거를 한꺼번에 받은 행이 날마다 받을 때보다 먼저 보이면 백테스트만 먼저 안다."""
    cal = sessions("2026-10-26", "2026-12-23")
    for day in ("2026-11-05", "2026-11-06", "2026-11-09"):
        if day < arrived:
            led.log("bok_base_rate", "20261105", f"{day} 17:35")
    led.got("bok_base_rate", "20261105", 3.5, f"{arrived} 17:35")
    history = Ledger()
    history.got("bok_base_rate", "20261105", 3.5, "2026-12-23 21:00", backfill=True)
    assert first_signal_day(history, cal, "bok_base_rate") >= first_signal_day(led, cal, "bok_base_rate")


@pytest.mark.parametrize(("closed", "period", "expect"), [
    (("2026-02-16", "2026-02-17", "2026-02-18"), "20260213", D(2026, 2, 19)),     # 설 연휴 — 금요일 밤 미국 값
    (("2026-02-16", "2026-02-17", "2026-02-18"), "20260217", D(2026, 2, 19)),     # 연휴 중의 미국 값
    (("2025-12-31", "2026-01-01"), "20251230", D(2026, 1, 2)),                    # 연말 휴장 — 12-30 밤 값
])
def test_values_from_a_long_holiday_appear_on_the_first_session_back(led: Ledger, closed: tuple[str, ...], period: str,
                                                                     expect: dt.date) -> None:
    led.got("spx", period, 3.5, "2026-12-23 21:00", backfill=True)
    assert first_signal_day(led, sessions("2025-12-22", "2026-03-06", closed), "spx") == expect


def test_a_late_revision_of_an_old_month_never_hides_the_newest_month(led: Ledger) -> None:
    led.got(CPI, "202607", 118.0, "2026-08-04 17:20")
    led.got(CPI, SEP, 120.5, "2026-10-02 17:20")
    led.got(CPI, "202607", 999.0, "2026-10-06 17:20")
    led.got(CPI, SEP, 121.0, "2026-10-08 17:20")
    got = seen(led, sessions("2026-10-01", "2026-10-09"), CPI)
    assert [got[D(2026, 10, d)] for d in (1, 2, 6, 7, 8)] == [None, 120.5, 120.5, 120.5, 121.0]


def test_two_periods_released_together_show_the_newer_one(led: Ledger) -> None:
    for period, value in (("20261103", 1.0), ("20261104", 2.0)):
        led.log("ktb3y", period, "2026-11-04 17:20")
        led.got("ktb3y", period, value, "2026-11-05 17:20")
    assert seen(led, sessions("2026-11-05", "2026-11-05"), "ktb3y") == {D(2026, 11, 5): 2.0}


@pytest.mark.parametrize(("series_id", "period", "public", "limit"), [
    ("ktb3y", "20261002", D(2026, 10, 2), 15), (CPI, SEP, D(2026, 10, 10), 45)])
def test_a_series_that_stopped_goes_blank(led: Ledger, series_id: str, period: str, public: dt.date, limit: int) -> None:
    led.got(series_id, period, 3.5, "2026-12-23 21:00", backfill=True)
    last = public + dt.timedelta(days=limit)
    cal = [public, last, last + dt.timedelta(days=1)]
    assert list(seen(led, cal, series_id).values()) == [3.5, 3.5, None]


def test_as_of_hides_everything_published_later(led: Ledger) -> None:
    led.got(CPI, SEP, 120.5, "2026-10-02 17:20")
    led.got(CPI, SEP, 121.0, "2026-10-08 17:20")
    cal = sessions("2026-10-01", "2026-10-09")
    assert seen(led, cal, CPI, D(2026, 10, 7)) == {d: None if d.day == 1 else 120.5 for d in cal if d.day <= 7}


def test_the_view_has_every_open_series_and_no_blocked_one(led: Ledger) -> None:
    led.got("m2", SEP, 4000.0, "2026-10-02 17:20")
    con = view(led, sessions("2026-12-01", "2026-12-02"))
    cols = con.execute("SELECT * FROM v_macro_series(DATE '2026-12-02')").description
    assert [c[0] for c in cols] == ["ticker", "date", "available_date", *(s.series_id for s in OPEN_SERIES)]
    assert not {s.series_id for s in SERIES if s.access is not Access.OPEN} & {c[0] for c in cols}
    assert con.execute("SELECT count(*) FROM macro_series WHERE series_id = 'm2'").fetchone() == (1,)
    assert con.execute("SELECT count(*), count(DISTINCT ticker) FROM v_macro_series(DATE '2026-12-02')").fetchone() == (4, 2)


def test_fed_funds_opens_only_from_its_first_reliable_day(led: Ledger) -> None:
    """공개일 2022-04-05(첫 신호일 04-06)의 값부터 연다 — 그 앞은 비거나 틀린 값이라, 표에는 있어도 뷰에 이어지지 않는다."""
    for period, value in (("20220331", 1.1), ("20220401", 1.2), ("20220404", 1.3), ("20220405", 1.4)):
        led.got("fed_funds", period, value, "2026-12-23 21:00", backfill=True)
    got = seen(led, sessions("2022-04-01", "2022-04-06"), "fed_funds")
    assert list(got.items()) == [(D(2022, 4, 1), None), (D(2022, 4, 4), None), (D(2022, 4, 5), 1.3), (D(2022, 4, 6), 1.4)]
    assert len(led.rows("fed_funds")) == 4


def test_an_old_fed_funds_value_does_not_fill_the_opening_day(led: Ledger) -> None:
    led.got("fed_funds", "20220401", 1.2, "2026-12-23 21:00", backfill=True)
    led.got("wti", "20220401", 1.2, "2026-12-23 21:00", backfill=True)
    cal = sessions("2022-04-04", "2022-04-08")
    assert set(seen(led, cal, "fed_funds").values()) == {None}
    assert set(seen(led, cal, "wti").values()) == {1.2}


def test_the_view_stands_when_no_series_opens_late(led: Ledger, monkeypatch: pytest.MonkeyPatch) -> None:
    """뷰 본문은 모듈을 읽을 때 만들어진다 — 바꾼 선언으로 모듈 사본을 새로 읽는다."""
    monkeypatch.setattr(rules_s28, "OPEN_SERIES", tuple(dataclasses.replace(s, open_from=None) for s in OPEN_SERIES))
    spec = importlib.util.spec_from_file_location("equity._views_copy", views.__file__)
    assert spec is not None and spec.loader is not None
    copy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(copy)
    monkeypatch.setattr(views, "install_temp_macros", copy.install_temp_macros)
    led.got("fed_funds", "20220331", 1.1, "2026-12-23 21:00", backfill=True)
    assert seen(led, sessions("2022-04-01", "2022-04-01"), "fed_funds") == {D(2022, 4, 1): 1.1}


# ── 원천이 준 하루짜리 틀린 값 ─────────────────────────────────────────────────────────────────

def mark(series_id: str, day: str, value: float) -> str:
    return hashlib.md5(f"{series_id} {day} {value:.6f}".encode(), usedforsecurity=False).hexdigest()[:3]


@pytest.fixture
def wrong_us1y(monkeypatch: pytest.MonkeyPatch) -> None:
    """2026-11-04 의 us1y 9.0 을 틀린 값으로 선언한다."""
    monkeypatch.setattr(rules_s28, "WRONG_VALUES", (
        WrongValue("us1y", "2026-11-04", mark("us1y", "2026-11-04", 9.0), "지어낸 값"),))


def _three_days(led: Ledger, us1y: float) -> None:
    for day, a, b in (("20261103", 4.0, 3.5), ("20261104", 4.1, us1y), ("20261105", 4.2, 3.6)):
        led.got("us10y", day, a, "2026-12-23 21:00", backfill=True)
        led.got("us1y", day, b, "2026-12-23 21:00", backfill=True)


@pytest.mark.usefixtures("wrong_us1y")
def test_a_declared_wrong_value_is_dropped_and_the_day_before_carries_on(led: Ledger) -> None:
    _three_days(led, 9.0)
    cal = sessions("2026-11-04", "2026-11-06")
    assert list(seen(led, cal, "us1y").values()) == [3.5, 3.5, 3.6]
    assert list(seen(led, cal, "us_term_10y1y").values()) == [0.5, 0.5, 0.6]
    assert list(seen(led, cal, "us10y").values()) == [4.0, 4.1, 4.2]
    assert led.rejects("us1y") == ["wrong_at_source"]


@pytest.mark.usefixtures("wrong_us1y")
def test_another_value_on_the_declared_day_is_kept(led: Ledger) -> None:
    _three_days(led, 3.55)
    assert list(seen(led, sessions("2026-11-04", "2026-11-06"), "us1y").values()) == [3.5, 3.55, 3.6]
    assert led.rejects("us1y") == []


@pytest.mark.usefixtures("wrong_us1y")
@pytest.mark.parametrize("backfill", [False, True])
def test_a_value_corrected_by_the_source_enters_the_day_it_arrives(led: Ledger, backfill: bool) -> None:
    _three_days(led, 9.0)
    led.got("us1y", "20261104", 3.55, "2026-12-28 10:20", backfill=backfill)      # 장 마감 뒤면 다음 날이다(아래 랙 0 시험)
    assert (D(2026, 12, 28), 3.55) in led.rows("us1y")
    assert 9.0 not in dict(led.rows("us1y")).values()
    assert led.rejects("us1y") == []


def test_the_wrong_values_are_the_six_confirmed_days() -> None:
    # 표시는 실제 자료와 맞춰 본 것이다. 값을 저장소에 둘 수 없어 한 번 더 적어 오타를 막는다
    assert [(w.series_id, w.day, w.mark) for w in WRONG_VALUES] == [
        ("us30y", "2013-07-03", "834"), ("us10y", "2013-02-13", "317"), ("us1y", "2011-08-08", "08c"),
        ("us1y", "2018-05-07", "a94"), ("jp10y", "2012-08-09", "7c9"), ("jp10y", "2019-05-08", "77a")]
    assert mark("jp10y", "2019-05-08", 0.0) == WRONG_VALUES[-1].mark       # 빈 값을 0 으로 준 날


@pytest.mark.parametrize(("series_id", "days"), [
    ("us30y", ("20200306", "20200309", "20200310")), ("us1y", ("20230314", "20230315", "20230316"))])
def test_a_real_one_day_swing_is_not_filtered(led: Ledger, series_id: str, days: tuple[str, ...]) -> None:
    """금리가 하루 크게 내렸다 되돌아온 진짜 값 — 튀는 모양만 보고 거르지 않는다."""
    for day, value in zip(days, (5.0, 2.0, 5.0), strict=True):
        led.got(series_id, day, value, "2026-12-23 21:00", backfill=True)
    assert [v for _, v in led.rows(series_id)] == [5.0, 2.0, 5.0]


# ── 게이트: 선언한 계열을 모두 갖춘 합성 stage 위 실제 빌드 ───────────────────────────────────────

DAYS = sessions("2026-11-02", "2026-11-13")
LONG = sessions("2026-08-03", "2026-11-13")          # 상관(60쌍) · 멈춘 지 15일을 보려면 이만큼 있어야 한다
LAST = "2026-11-16 17:20"
Edit = Callable[[Ledger], None]


def _full(days: list[dt.date]) -> Ledger:
    """선언한 계열을 모두 갖춘 원장. 날마다 조금씩 움직이고, 과거를 한꺼번에 받은 꼴이며, 알릴 것이 없다."""
    led = Ledger()
    for i, day in enumerate(days):
        v = 3.0 + (i % 7) / 100
        for s in SERIES:
            if s.freq == "D" and s.kind in ("series", "index"):
                led.row(s.series_id, day.strftime("%Y%m%d"), v, LAST, backfill=True)
        for product, code, settle in ((K200F, "A", v), ("3년국채 선물", "B", 103 - v), ("미국달러 선물", "C", v)):
            led.add("stg_macro_fut_daily", day, code, f"{product} F 202612", product, "day", settle, 3.0, 30 + i % 7,
                    utc(LAST), True)
        for right in ("PUT", "CALL"):
            for ym in ("202611", "202612"):
                led.add("stg_macro_opt_daily", day, f"코스피200 {right[0]} {ym} 3.0", K200O, right, "day",
                        10 + (i % 7 if right == "PUT" else 0), 20 + (i % 7 if right == "PUT" else 0), v, utc(LAST), True)
    for s in SERIES:
        if s.freq != "D":
            led.row(s.series_id, "2026Q3" if s.freq == "Q" else SEP, 3.0, LAST, backfill=True)
    for source, log_series, freq in sorted({(s.source, s.log_series, s.freq) for s in SERIES if s.kind != "spread"}):
        a, b = {"D": ("20260801", "20261116"), "M": (SEP, "202611"), "Q": ("2026Q3", "2026Q4")}[freq]
        led.add("stg_macro_ingest", source, log_series, a, b, "ok", 10, utc(LAST), True)
    return led


@pytest.fixture(scope="module")
def base(tmp_path_factory: pytest.TempPathFactory) -> dict[int, Path]:
    out = {}
    for days in (DAYS, LONG):
        out[len(days)] = d = tmp_path_factory.mktemp("base")
        led = _full(days)
        for table in _DDL:
            led.con.execute(f"COPY {table} TO '{d / table}.parquet' (FORMAT PARQUET)")
    return out


Build = Callable[..., build.BuildResult]


@pytest.fixture
def do_build(tmp_path: Path, base: dict[int, Path], make_stage_tree, monkeypatch: pytest.MonkeyPatch) -> Build:
    """바탕 원장을 고쳐(`edit`) `tmp_path/equity` 에 한 판본을 짓는다. 선언의 시작 달은 비운다 — 열흘짜리 자료는 모두 늦게 시작한다."""
    monkeypatch.setattr(rules_s28, "SERIES", tuple(dataclasses.replace(s, start=None) for s in SERIES))
    root = tmp_path / "equity"

    def run(edit: Edit | None = None, *, build_id: str = "b_1", days: list[dt.date] = DAYS,
            rule: model.EquityTable = rules_s28.MACRO_SERIES,
            limits: dict[str, float] | None = None) -> build.BuildResult:
        led = Ledger()
        for table in _DDL:
            led.con.execute(f"INSERT INTO {table} FROM '{base[len(days)] / table}.parquet'")
        if edit is not None:
            edit(led)
        snap = "snap_20261116T083000Z"
        for table in _DDL:
            types = {r[0]: r[1] for r in led.con.execute(f"DESCRIBE {table}").fetchall()}
            rows = led.con.execute(f"SELECT * FROM {table}").fetchall()
            make_stage_tree(tmp_path, table, [dict(zip(types, r, strict=True)) for r in rows], types=types,
                            snapshot_id=snap, build_id=build_id)
        if not (root / "trading_calendar").exists():
            root.mkdir()
            make_stage_tree(tmp_path / "cal", "trading_calendar", [{"date": d} for d in days], types={"date": "DATE"},
                            snapshot_id=snap)
            (tmp_path / "cal" / "stage" / "trading_calendar").rename(root / "trading_calendar")
        fx = tmp_path / "fx.json"
        key = {"series_id": "vkospi", "date": "2026-11-06", "available_date": "2026-11-07"}
        fx.write_text(json.dumps([{"id": "t", "key": key, "column": "available_date", "expect": "2026-11-07", "source": "손"}]),
                      encoding="utf-8")
        return build.build_table(rule, tmp_path / "stage", root, Baseline({"macro_series": limits or {}}),
                                 build_id=build_id, fixtures_path=fx)
    return run


def _gate(r: build.BuildResult, name: str) -> GateResult:
    return next(g for g in r.gates if g.name == name)


def test_a_full_ledger_passes_every_gate_and_builds_the_same_twice(do_build: Build) -> None:
    a = do_build()
    b = do_build(build_id="b_2")
    assert a.ok and b.ok, [(g.name, g.detail) for g in (*a.gates, *b.gates) if g.status is GateStatus.FAIL]
    assert a.content_hash == b.content_hash
    assert _gate(b, "EG3_macro_series").metrics["previous_compared"] is True


def _sql(sql: str) -> Edit:
    return lambda led: led.con.execute(sql) and None


@pytest.mark.parametrize(("edit", "check"), [
    (_sql("DELETE FROM stg_macro_ecos WHERE series = '817Y002/D/010901000'"), "n_declared_series_missing"),
    (_sql("UPDATE stg_macro_ecos SET value = 51 WHERE series = '817Y002/D/010200000' AND period = '20261104'"),
     "n_out_of_range"),
    (_sql("UPDATE stg_macro_kis_ovs SET close = 0 WHERE series = 'N/SPX' AND date = DATE '2026-11-04'"), "n_out_of_range"),
    (_sql("UPDATE stg_macro_ecos SET unit_name = '원' WHERE series = '817Y002/D/010200000' AND period = '20261104'"),
     "n_series_with_two_units"),
    (_sql("UPDATE stg_macro_fut_daily SET session = 'unknown' WHERE contract_code = 'B'"), "n_session_unknown"),
])
def test_a_broken_ledger_is_refused(do_build: Build, edit: Edit, check: str) -> None:
    r = do_build(edit)
    g = _gate(r, "EG3_macro_series")
    assert not r.ok and g.status is GateStatus.FAIL
    assert [k for k, v in g.metrics.items() if k.startswith("n_") and v] == [check]


def test_a_rate_from_a_currency_crisis_is_kept(do_build: Build) -> None:
    """외환위기 때 단기 금리는 40% 를 넘었다 — 한도에 걸리면 그 하루 때문에 전체 과거가 서지 않는다."""
    r = do_build(_sql("UPDATE stg_macro_ecos SET value = 45 WHERE series = '817Y002/D/010503000' AND period = '20261104'"))
    assert r.ok, _gate(r, "EG3_macro_series").detail


@pytest.mark.usefixtures("wrong_us1y")
def test_a_dropped_wrong_value_is_counted_as_a_reject(do_build: Build) -> None:
    r = do_build(_sql("UPDATE stg_macro_kis_ovs SET close = 9 WHERE series = 'I/Y0203' AND date = DATE '2026-11-04'"),
                 days=LONG)
    assert _gate(r, "EG1").status is GateStatus.PASS
    assert _gate(r, "EG7").metrics["reject_by_reason"] == {"wrong_at_source": 1}


@pytest.mark.usefixtures("wrong_us1y")
@pytest.mark.parametrize(("close", "found", "detail"), [
    (9, [], "알릴 것 없음"),
    (3.05, ["us1y 2026-11-04"], "warn: wrong_value_unmatched=['us1y 2026-11-04']")])      # 표시가 틀렸거나 원천이 고쳤다
def test_a_declared_day_with_another_value_raises_an_alert(do_build: Build, close: float, found: list[str],
                                                           detail: str) -> None:
    r = do_build(_sql(f"UPDATE stg_macro_kis_ovs SET close = {close} WHERE series = 'I/Y0203' AND date = DATE '2026-11-04'"),
                 days=LONG)
    g = _gate(r, "EG_macro_alert")
    assert r.ok
    assert (g.metrics["wrong_value_unmatched"], g.metrics["n_wrong_value_unmatched"]) == (found, len(found))
    assert g.detail == detail


def test_crude_oil_may_close_below_zero(do_build: Build) -> None:
    r = do_build(_sql("UPDATE stg_macro_kis_ovs SET close = -12 WHERE series = 'N/WTIF' AND date = DATE '2026-11-04'"))
    assert r.ok, _gate(r, "EG3_macro_series").detail


def test_the_one_product_without_a_session_label_is_allowed(do_build: Build) -> None:
    r = do_build(lambda led: led.add(
        "stg_macro_opt_daily", DAYS[0], "코스닥150 위클리", "코스닥150 위클리M 옵션", "CALL", "unknown", 1, 1, 3.0, utc(LAST), True))
    assert _gate(r, "EG3_macro_series").status is GateStatus.PASS


def test_the_gate_catches_a_rule_that_looks_ahead(do_build: Build, tmp_path: Path) -> None:
    """SQL 이 늦은 발표를 놓쳐 규칙의 날로 적으면, 다른 길로 센 게이트가 그 판본을 버린다."""
    def late(led: Ledger) -> None:
        led.con.execute("DELETE FROM stg_macro_ecos WHERE series = '817Y002/D/010200000' AND period = '20261104'")
        led.log("ktb3y", "20261104", "2026-11-05 17:20")
        led.got("ktb3y", "20261104", 3.02, "2026-11-06 17:20")
    good = rules_s28.MACRO_SERIES
    text = good.sql_path.read_text(encoding="utf-8")
    broken = tmp_path / "broken.sql"
    assert " OR late.seen_at IS NOT NULL" in text
    broken.write_text(text.replace(" OR late.seen_at IS NOT NULL", ""), encoding="utf-8")
    assert do_build(late).ok
    r = do_build(late, build_id="b_2", rule=dataclasses.replace(good, sql_path=broken))
    g = _gate(r, "EG3_macro_series")
    assert g.status is GateStatus.FAIL and g.metrics["n_answered_without_value_after_available"] == 1


def test_the_gate_catches_a_price_dated_before_its_market_closed(do_build: Build, tmp_path: Path) -> None:
    def intraday(led: Ledger) -> None:
        led.con.execute("DELETE FROM stg_macro_kis_ovs WHERE series = 'N/SPX' AND date = DATE '2026-11-04'")
        led.got("spx", "20261104", 3.02, "2026-11-04 17:35")
    good = rules_s28.MACRO_SERIES
    text, floor = good.sql_path.read_text(encoding="utf-8"), ", _day(close_at)"
    assert text.count(floor) == 1
    broken = tmp_path / "broken.sql"
    broken.write_text(text.replace(floor, ""), encoding="utf-8")
    assert do_build(intraday).ok
    r = do_build(intraday, build_id="b_2", rule=dataclasses.replace(good, sql_path=broken))
    g = _gate(r, "EG3_macro_series")
    assert g.status is GateStatus.FAIL and g.metrics["n_available_before_close"] == 1


def _today(led: Ledger) -> None:
    """마지막 수집이 해외 계열의 그날 행을 장중 값으로 받았다."""
    for s in SERIES:
        if s.source == "kis_ovs" and s.kind == "series":
            led.row(s.series_id, "20261116", 3.0, LAST)


def test_todays_intraday_rows_are_counted_apart_from_rejects(do_build: Build) -> None:
    """이력이 짧으면 날마다 있는 장중 행만으로 격리 한도를 넘는다."""
    r = do_build(_today)
    g = _gate(r, "EG7")
    assert r.ok, g.detail
    assert (g.metrics["reject_by_reason"], g.metrics["n_waiting"], g.metrics["reject_ratio"]) == ({"intraday": 25}, 25, 0.0)


def test_other_rejects_still_stop_the_build(do_build: Build) -> None:
    def edit(led: Ledger) -> None:
        _today(led)
        led.row("vkospi", "20261117", 3.0, LAST)                 # 수집 기록이 담지 않는 날짜
    r = do_build(edit)
    g = _gate(r, "EG7")
    assert not r.ok and g.status is GateStatus.FAIL
    assert g.metrics["reject_by_reason"] == {"intraday": 25, "not_whole": 1}


def test_a_past_row_never_disappears(do_build: Build, monkeypatch: pytest.MonkeyPatch) -> None:
    gone = _sql("DELETE FROM stg_macro_kis_ovs WHERE series = 'N/SPX' AND date = DATE '2026-11-04'")
    assert do_build().ok
    r = do_build(gone, build_id="b_2")
    g = _gate(r, "EG3_macro_series")
    assert not r.ok and g.metrics["n_previous_rows_lost"] == 1
    # 이 표의 규칙이 바뀐 판본에서는 견주지 않는다 — 규칙을 고칠 수 없게 된다
    monkeypatch.setattr(rules_s28, "changed_between", lambda _a, _b: frozenset({"macro_series"}))
    assert do_build(gone, build_id="b_3").ok


def test_an_ordinary_ledger_raises_no_alert(do_build: Build) -> None:
    assert _gate(do_build(days=LONG), "EG_macro_alert").detail == "알릴 것 없음"


def test_a_ledger_restored_from_an_old_backup_is_refused_even_when_it_grew(do_build: Build, tmp_path: Path) -> None:
    """가운데 이틀이 비었지만 뒤에 나흘이 더 쌓여 stage 6표의 행은 모두 늘었다 — 행 수만 보는 stage G5 는 지나간다."""
    def without(where: str) -> Edit:
        def edit(led: Ledger) -> None:
            for table in ("stg_macro_fut_daily", "stg_macro_opt_daily", "stg_macro_drv_index_daily", "stg_macro_kis_ovs"):
                led.con.execute(f"DELETE FROM {table} WHERE {where}")
            led.con.execute(f"DELETE FROM stg_macro_ecos WHERE length(period) = 8 AND {where.replace('date', 'period_end')}")
            sizes.append(led.con.execute("SELECT count(*) FROM stg_macro_kis_ovs").fetchone())
        return edit
    sizes: list[object] = []
    assert do_build(without("date > DATE '2026-11-09'")).ok
    r = do_build(without("date IN (DATE '2026-11-04', DATE '2026-11-05')"), build_id="b_2")
    assert sizes[1] > sizes[0]
    g = _gate(r, "EG3_macro_series")
    assert not r.ok and g.status is GateStatus.FAIL
    assert "사라진 날짜=['2026-11-04', '2026-11-05']" in g.detail
    assert [k for k, v in g.metrics.items() if k.startswith("n_") and v] == ["n_previous_rows_lost"]
    manifest = json.loads((tmp_path / "equity" / "macro_series" / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["current_build"] == "b_1"


@pytest.mark.parametrize(("sql", "alert"), [
    ("UPDATE stg_macro_kis_ovs SET close = 3.5 WHERE series = 'N/SPX' AND date = DATE '2026-11-12'", "jumps=['spx 2026-11-12']"),
    ("UPDATE stg_macro_ecos SET value = 4.1 WHERE series = '817Y002/D/010230000' AND period = '20261113'",
     "jumps=['ktb30y 2026-11-13']"),
    ("UPDATE stg_macro_kis_ovs SET close = 3 WHERE series = 'N/SPX'", "stuck_series=['spx']"),
    ("UPDATE stg_macro_ecos SET value = 3 WHERE series = '722Y001/D/0101000'", None),       # 기준금리는 원래 안 움직인다
    ("UPDATE stg_macro_fut_daily SET settle = settle * 1.02 WHERE contract_code = 'C'", "usd_futures_vs_usdkrw_pct"),
    ("UPDATE stg_macro_kis_ovs SET close = close * 1.04 WHERE series = 'X/FX@KRW'", "usdkrw_two_sources_pct"),
    ("UPDATE stg_macro_fut_daily SET settle = settle * 1.04 WHERE contract_code = 'A'", "k200_basis_abs_pct"),
    ("UPDATE stg_macro_drv_index_daily SET close = close + 16 WHERE index_name = '코스피 200 변동성지수'", "vkospi_vs_atm_iv"),
    ("DELETE FROM stg_macro_drv_index_daily WHERE date = DATE '2026-11-10'", "session_without_krx=['2026-11-10']"),
    (("INSERT INTO stg_macro_drv_index_daily SELECT DATE '2026-11-08', * EXCLUDE (date) FROM stg_macro_drv_index_daily "
      "WHERE date = DATE '2026-11-06'"), "krx_on_holiday=['2026-11-08']"),
    # 마지막 공개일 10-28 에서 11-13 까지 16일 — 그날 처음 빈 값이 된다
    ("DELETE FROM stg_macro_kis_ovs WHERE series = 'N/SPX' AND date > DATE '2026-10-27'", "fewer_series=['kis_ovs 26→25'] · blank_series=['spx']"),
    # 하루 앞, 15일째까지는 값이 보인다
    ("DELETE FROM stg_macro_kis_ovs WHERE series = 'N/SPX' AND date > DATE '2026-10-28'", None),
    # 오래 멈춘 계열은 날마다 알린다. 막은 계열과, 아직 한 번도 보인 적 없는 계열은 세지 않는다
    ("DELETE FROM stg_macro_kis_ovs WHERE series = 'N/SPX' AND date > DATE '2026-09-10'", "blank_series=['spx']"),
    ("DELETE FROM stg_macro_kis_ovs WHERE series = 'N/EDNH' AND date > DATE '2026-09-10'", None),
    ("DELETE FROM stg_macro_kis_ovs WHERE series = 'N/SPX' AND date < DATE '2026-11-13'", None),
    ("UPDATE stg_macro_opt_daily SET implied_vol = 6 - implied_vol", "vkospi_atm_iv_corr"),
    ("UPDATE stg_macro_fut_daily SET settle = 206 - settle WHERE contract_code = 'B'", "ktb3y_futures_change_corr"),
    # 옛날의 급변일로 날마다 알리지 않는다
    ("UPDATE stg_macro_kis_ovs SET close = 9 WHERE series = 'N/SPX' AND date = DATE '2026-09-02'", None),
])
def test_an_odd_value_raises_one_alert_and_the_build_stands(do_build: Build, sql: str, alert: str | None) -> None:
    r = do_build(_sql(sql), days=LONG)
    assert r.ok
    assert _gate(r, "EG_macro_alert").detail == (f"warn: {alert}" if alert else "알릴 것 없음")


@pytest.mark.parametrize(("noise", "corr", "alert"), [
    (0.0193, 0.71, "알릴 것 없음"), (0.0203, 0.69, "warn: vkospi_atm_iv_corr")])
def test_the_volatility_alert_starts_below_a_correlation_of_0_7(do_build: Build, noise: float, corr: float,
                                                              alert: str) -> None:
    r = do_build(_sql(f"UPDATE stg_macro_opt_daily SET implied_vol = implied_vol + "
                      f"CASE WHEN dayofyear(date) % 2 = 0 THEN {noise} ELSE -{noise} END"), days=LONG)
    g = _gate(r, "EG_macro_alert")
    assert g.metrics["vkospi_atm_iv_corr"]["corr"] == pytest.approx(corr, abs=0.005)
    assert g.detail == alert


@pytest.mark.parametrize(("noise", "corr", "alert"), [
    (0.0119, -0.71, "알릴 것 없음"), (0.0126, -0.69, "warn: ktb3y_futures_change_corr")])
def test_the_bond_futures_alert_starts_above_a_correlation_of_minus_0_7(do_build: Build, noise: float, corr: float,
                                                                       alert: str) -> None:
    r = do_build(_sql(f"UPDATE stg_macro_fut_daily SET settle = settle + "
                      f"CASE WHEN dayofyear(date) % 2 = 0 THEN {noise} ELSE -{noise} END WHERE contract_code = 'B'"), days=LONG)
    g = _gate(r, "EG_macro_alert")
    assert g.metrics["ktb3y_futures_change_corr"]["corr"] == pytest.approx(corr, abs=0.005)
    assert g.detail == alert


def test_a_late_revision_of_an_old_day_does_not_hide_a_blank_series(do_build: Build) -> None:
    def edit(led: Ledger) -> None:
        led.con.execute("DELETE FROM stg_macro_kis_ovs WHERE series = 'N/SPX' AND "
                        "(date > DATE '2026-09-10' OR date = DATE '2026-09-01')")
        led.got("spx", "20260901", 3.02, "2026-09-02 10:20")
        led.got("spx", "20260901", 3.03, "2026-11-10 10:20")
    assert _gate(do_build(edit, days=LONG), "EG_macro_alert").detail == "warn: blank_series=['spx']"


def test_a_series_starting_later_than_declared_is_reported(do_build: Build, monkeypatch: pytest.MonkeyPatch) -> None:
    start = {"spx": "2026-10", "nikkei": "2026-11"}
    monkeypatch.setattr(rules_s28, "SERIES", tuple(dataclasses.replace(s, start=start.get(s.series_id)) for s in SERIES))
    assert _gate(do_build(), "EG_macro_alert").detail == "warn: starts_late=['spx']"


# ── 카탈로그: 깨진 매크로 표는 그 뷰만 뺀다 ──────────────────────────────────────────────────

@pytest.fixture
def equity_root(do_build: Build, tmp_path: Path, make_stage_tree) -> Path:
    assert do_build().ok
    root = tmp_path / "equity"
    for table, row in (("universe_daily", {"ticker": "000001", "date": DAYS[-1]}),
                       ("sector_snapshot", {"ticker": "000001", "snapshot_date": DAYS[0], "wics_l1_cd": "G", "wics_l1_nm": "가",
                                            "wics_l2_cd": "G1", "wics_l2_nm": "나", "float_shares_shr": 1,
                                            "float_mktcap_krw": 1, "wgt_in_l2_pct": 1.0})):
        make_stage_tree(tmp_path / "x", table, [row], types={"date": "DATE", "snapshot_date": "DATE"})
        (tmp_path / "x" / "stage" / table).rename(root / table)
    return root


def _meta(root: Path) -> dict[str, dict[str, str]]:
    return json.loads((root / catalog.META_NAME).read_text(encoding="utf-8"))


def _call(root: Path, sql: str) -> list[tuple]:
    with duckdb.connect(str(root / catalog.CATALOG_NAME), read_only=True) as con:
        return con.execute(sql).fetchall()


def _part(root: Path, table: str) -> Path:
    return next((root / table).glob("v=*/*.parquet"))


def _drop_column(p: Path, column: str) -> None:
    with duckdb.connect() as con:
        con.execute(f"COPY (SELECT * EXCLUDE ({column}) FROM read_parquet('{p}')) TO '{p}.new' (FORMAT PARQUET)")
    Path(f"{p}.new").replace(p)


_SECTOR = "SELECT ticker, wics_l2_nm FROM v_sector(DATE '2026-11-13')"


def test_the_catalog_carries_the_macro_view(equity_root: Path) -> None:
    r = catalog.publish(equity_root, Baseline({}))
    assert r.ok and "v_macro_series(as_of)" in r.macros
    assert _call(equity_root, "SELECT vkospi, k200_pcr_oi FROM v_macro_series(DATE '2026-11-13')") == [(3.01, 1.05)]


@pytest.mark.parametrize("harm", [lambda p: p.write_bytes(b"broken"), lambda p: p.unlink(),
                                  lambda p: _drop_column(p, "available_date")])
def test_a_broken_macro_table_costs_only_its_own_view(equity_root: Path, harm: Callable[[Path], object]) -> None:
    harm(_part(equity_root, "macro_series"))
    r = catalog.publish(equity_root, Baseline({}))
    assert r.ok
    assert "v_macro_series(as_of)" not in r.macros and "v_macro_series(as_of)" not in _meta(equity_root)["macros"]
    assert _meta(equity_root)["macros_skipped"]["v_macro_series"].startswith(catalog.BROKEN)
    assert _call(equity_root, _SECTOR) == [("000001", "나")]


def test_a_missing_macro_table_is_not_an_alarm(equity_root: Path) -> None:
    import shutil
    shutil.rmtree(equity_root / "macro_series")
    r = catalog.publish(equity_root, Baseline({}))
    assert r.ok and r.skipped["v_macro_series"].startswith("not_built")


def test_a_broken_existing_view_still_stops_the_catalog(equity_root: Path) -> None:
    assert catalog.publish(equity_root, Baseline({})).ok
    before = (equity_root / catalog.CATALOG_NAME).read_bytes()
    _drop_column(_part(equity_root, "sector_snapshot"), "wics_l2_nm")
    with pytest.raises(duckdb.Error):
        catalog.publish(equity_root, Baseline({}))
    assert (equity_root / catalog.CATALOG_NAME).read_bytes() == before


