"""N-104 뷰 셋 - `v_audit_annual` · `v_market_index` · `v_consensus_profit`. 값은 지어낸 것이다.

  감사의견   사업보고서의 당기 줄만 읽는다. 한정 · 부적정 · 의견거절이면 1, 모두 적정이면 0, 그 밖은 빈 값.
  시장 지수  수익률은 지수 안에서 먼저 재고 그날 시장으로 고른다 - 시장을 옮긴 날에도 끊기지 않는다.
  컨센서스  v3 미러가 멈춘 뒤 달은 WISE 매트릭스 행으로 잇고, 같은 달 먼저 알려진 행 하나만 남긴다.
"""
from __future__ import annotations

from datetime import date

import duckdb
from equity import views

_LAST = date(2025, 12, 31)


# ── 감사의견 ────────────────────────────────────────────────────────────────

# (corp, bsns_year, reprt_code, label, rcept_no, available_date, class)
_Audit = tuple[str, str, str, str | None, str, date, str | None]


def _audit(rows: list[_Audit], as_of: date = _LAST) -> list[tuple[str, str, int | None, str | None]]:
    con = duckdb.connect()
    con.execute("CREATE TEMP TABLE audit_opinion (corp_code VARCHAR, bsns_year VARCHAR, "
                "reprt_code VARCHAR, bsns_year_label VARCHAR, rcept_no VARCHAR, "
                "available_date DATE, adt_opinion_class VARCHAR, stlm_dt DATE)")
    con.executemany("INSERT INTO audit_opinion VALUES (?, ?, ?, ?, ?, ?, ?, NULL)", rows)
    assert views.install_temp_macros(con, {"audit_opinion": "audit_opinion"},
                                     names=("v_audit_annual",)) == ["v_audit_annual"]
    return con.execute("SELECT corp_code, bsns_year, audit_non_clean, audit_blank_reason "
                       "FROM v_audit_annual(?) ORDER BY corp_code, available_date",
                       [as_of]).fetchall()


def _three(corp: str, year: str, day: date, current: str | None, past: str = "적정",
           rcept: str | None = None) -> list[_Audit]:
    r = rcept or f"{day:%Y%m%d}{corp}"
    return [(corp, year, "11011", "제10기(당기)", r, day, current),
            (corp, year, "11011", "제9기(전기)", r, day, past),
            (corp, year, "11011", "제8기(전전기)", r, day, past)]


def test_당기_줄만_읽어_비적정이면_1_적정이면_0() -> None:
    got = _audit([
        *_three("A", "2022", date(2023, 3, 10), "한정"),
        *_three("B", "2022", date(2023, 3, 10), "적정", past="의견거절"),  # 전기 줄은 보지 않는다
        *_three("C", "2022", date(2023, 3, 10), "의견거절"),
        *_three("D", "2022", date(2023, 3, 10), "부적정"),
    ])
    assert got == [("A", "2022", 1, None), ("B", "2022", 0, None), ("C", "2022", 1, None),
                   ("D", "2022", 1, None)]


def test_분류를_못_한_의견과_당기_줄이_없는_보고서는_빈_값이다() -> None:
    got = _audit([
        *_three("A", "2022", date(2023, 3, 10), None),
        ("B", "2022", "11011", "제9기(전기)", "rb", date(2023, 3, 10), "적정"),
        # 줄이 하나뿐이고 기수 이름에 '전기'가 없으면 그 줄을 당기로 읽는다
        ("C", "2022", "11011", "제10기", "rc", date(2023, 3, 10), "한정"),
    ])
    assert got == [("A", "2022", None, "unknown_opinion"), ("B", "2022", None, "no_current_row"),
                   ("C", "2022", 1, None)]


def test_같은_사업연도_두_번째_보고서부터_빈_값이고_첫_보고서는_그_전까지_값을_낸다() -> None:
    got = _audit([
        *_three("A", "2022", date(2023, 3, 10), "적정", rcept="r1"),
        *_three("A", "2022", date(2023, 5, 2), "한정", rcept="r2"),
        ("B", "2022", "11013", "제10기(당기)", "rq", date(2022, 5, 10), "한정"),
        *_three("B", "2022", date(2023, 3, 10), "적정"),
    ])
    # 분기 보고서는 세지 않는다. 첫 보고서의 값은 뒤에 올 보고서로 바뀌지 않는다
    assert got == [("A", "2022", 0, None), ("A", "2022", None, "multi_rcept"),
                   ("B", "2022", 0, None)]


def test_같은_날_공개된_같은_사업연도_보고서_둘은_둘_다_빈_값이다() -> None:
    got = _audit([*_three("A", "2022", date(2023, 3, 10), "적정", rcept="r1"),
                  *_three("A", "2022", date(2023, 3, 10), "한정", rcept="r2")])
    assert got == [("A", "2022", None, "multi_rcept"), ("A", "2022", None, "multi_rcept")]


def test_늦게_낸_옛_연도_보고서는_행을_내지_않고_공개일_뒤는_안_보인다() -> None:
    rows = [*_three("A", "2022", date(2023, 3, 10), "적정"),
            *_three("A", "2021", date(2023, 4, 1), "한정")]
    assert _audit(rows) == [("A", "2022", 0, None)]
    assert _audit(rows, as_of=date(2023, 3, 9)) == []


# ── 시장 지수 ───────────────────────────────────────────────────────────────

_DAYS = [date(2024, 6, d) for d in (17, 18, 19, 20, 21)]


def _market(index: list[tuple[str, str, date, float]], universe: list[tuple[str, date, str | None]],
            as_of: date = _DAYS[-1]) -> dict[tuple[str, date], tuple[float | None, ...]]:
    con = duckdb.connect()
    con.execute("CREATE TEMP TABLE index_daily (index_class VARCHAR, index_name VARCHAR, date DATE, "
                "close_idx DECIMAL(10,2))")
    con.executemany("INSERT INTO index_daily VALUES (?, ?, ?, ?)", index)
    con.execute("CREATE TEMP TABLE universe_daily (ticker VARCHAR, date DATE, market VARCHAR)")
    con.executemany("INSERT INTO universe_daily VALUES (?, ?, ?)", universe)
    assert views.install_temp_macros(
        con, {"index_daily": "index_daily", "universe_daily": "universe_daily"},
        names=("v_market_index",)) == ["v_market_index"]
    return {(t, d): (r, kp, kq, a) for t, d, r, kp, kq, a in con.execute(
        "SELECT ticker, date, own_market_return, kospi_close, kosdaq_close, available_date "
        "FROM v_market_index(?)", [as_of]).fetchall()}


_KOSPI = [100.0, 110.0, 99.0, 99.0, 108.9]
_KOSDAQ = [50.0, 40.0, 50.0, 55.0, 55.0]
_INDEX = [*(("KOSPI", "코스피", d, v) for d, v in zip(_DAYS, _KOSPI, strict=True)),
          *(("KOSDAQ", "코스닥", d, v) for d, v in zip(_DAYS, _KOSDAQ, strict=True)),
          # 이름이 다른 지수 · 같은 분류의 다른 지수는 읽지 않는다
          *(("KOSPI", "코스피 200", d, 1.0) for d in _DAYS)]


def test_시장을_옮긴_날도_수익률은_그날_시장_지수_안에서_잰다() -> None:
    # 종목 M 은 06-19 에 코스닥에서 코스피로 옮긴다 - 그날 수익률은 코스피 99 / 110 - 1 이다
    uni = [("M", d, "KOSDAQ" if d < _DAYS[2] else "KOSPI") for d in _DAYS]
    got = _market(_INDEX, uni)
    r = [got[("M", d)][0] for d in _DAYS]
    assert r[0] is None                                    # 첫 행은 직전 종가가 없다
    assert abs(r[1] - (40.0 / 50.0 - 1)) < 1e-12           # 코스닥
    assert abs(r[2] - (99.0 / 110.0 - 1)) < 1e-12          # 옮긴 날 - 코스피 안에서 잰 값
    assert abs(r[4] - (108.9 / 99.0 - 1)) < 1e-12
    assert got[("M", _DAYS[3])][1:] == (99.0, 55.0, _DAYS[3])


def test_시장_칸이_빈_행은_자기_시장_수익률만_빈_값이다() -> None:
    got = _market(_INDEX, [("E", d, None) for d in _DAYS])
    assert {v[0] for v in got.values()} == {None}
    assert got[("E", _DAYS[1])][1:3] == (110.0, 40.0)


def test_지수_행이_빠진_날은_그날과_다음_날_수익률이_빈_값이다() -> None:
    index = [row for row in _INDEX if not (row[1] == "코스피" and row[2] == _DAYS[2])]
    got = _market(index, [("P", d, "KOSPI") for d in _DAYS])
    assert [got[("P", d)][0] is None for d in _DAYS] == [True, False, True, True, False]


def test_두_지수가_함께_빠진_날도_그날과_다음_날_수익률이_빈_값이다() -> None:
    index = [row for row in _INDEX if row[2] != _DAYS[2]]
    got = _market(index, [("P", d, "KOSPI") for d in _DAYS] + [("Q", d, "KOSDAQ") for d in _DAYS])
    for ticker in ("P", "Q"):
        assert [got[(ticker, d)][0] is None for d in _DAYS] == [True, False, True, True, False]


def test_as_of_뒤_행은_내지_않고_앞_행은_바뀌지_않는다() -> None:
    uni = [("P", d, "KOSPI") for d in _DAYS]
    early = _market(_INDEX, uni, as_of=_DAYS[2])
    assert max(d for _, d in early) == _DAYS[2]
    assert early == {k: v for k, v in _market(_INDEX, uni).items() if k[1] <= _DAYS[2]}


# ── 컨센서스 영업이익 · 순이익 잇기 ──────────────────────────────────────────

def _profit(daily: list[tuple[str, date, str, str, date, float, date]],
            matrix: list[tuple[str, str, str, str, int, date, float | None, date]],
            as_of: date = date(2026, 12, 31),
            fetched: dict[int, date] | None = None) -> list[tuple[object, ...]]:
    fetched = fetched or {}  # 매트릭스 행 번호 → 수집일(없으면 기준일과 같다)
    con = duckdb.connect()
    con.execute("CREATE TEMP TABLE consensus_daily (ticker VARCHAR, obs_month DATE, "
                "target_period VARCHAR, metric VARCHAR, src VARCHAR, obs_date DATE, "
                "est_mean DECIMAL(20,4), available_date DATE)")
    for row in daily:
        con.execute("INSERT INTO consensus_daily VALUES (?, ?, ?, ?, 'v3', ?, ?, ?)", row)
    con.execute("CREATE TEMP TABLE consensus_matrix (ticker VARCHAR, target_period VARCHAR, "
                "acc_cd VARCHAR, lookback VARCHAR, fy_rank BIGINT, base_date DATE, "
                "fetched_date DATE, value DECIMAL(24,6), available_date DATE)")
    con.executemany("INSERT INTO consensus_matrix VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(t, p, a, lb, k, b, fetched.get(i, b), v, av)
                     for i, (t, p, a, lb, k, b, v, av) in enumerate(matrix)])
    assert views.install_temp_macros(
        con, {"consensus_daily": "consensus_daily", "consensus_matrix": "consensus_matrix"},
        names=("v_consensus_profit",)) == ["v_consensus_profit"]
    return con.execute("SELECT ticker, obs_month, target_period, metric, src, CAST(est_mean AS DOUBLE) "
                       "FROM v_consensus_profit(?) ORDER BY metric, obs_month, src, available_date",
                       [as_of]).fetchall()


_AUG, _SEP, _OCT = date(2026, 8, 1), date(2026, 9, 1), date(2026, 10, 1)


def test_v3_가_멈춘_뒤_달은_WISE_현재_최근_결산기_행으로_잇는다() -> None:
    daily = [("T", _AUG, "202612", "op", date(2026, 8, 20), 10.0, date(2026, 8, 21)),
             ("T", _AUG, "202612", "ni", date(2026, 8, 20), 7.0, date(2026, 8, 21)),
             ("T", _AUG, "202612", "sales", date(2026, 8, 20), 99.0, date(2026, 8, 21))]
    matrix = [("T", "202612", "121500", "current", 1, date(2026, 9, 2), 11.0, date(2026, 9, 2)),
              ("T", "202612", "122710", "current", 1, date(2026, 9, 2), 8.0, date(2026, 9, 2)),
              # 비교 시점이 지난 값 · 다음 결산기 · 다른 계정은 싣지 않는다
              ("T", "202612", "121500", "1w", 1, date(2026, 9, 2), 90.0, date(2026, 9, 2)),
              ("T", "202712", "121500", "current", 2, date(2026, 9, 2), 91.0, date(2026, 9, 2)),
              ("T", "202612", "121000", "current", 1, date(2026, 9, 2), 92.0, date(2026, 9, 2)),
              # 같은 달 뒤에 온 행은 그 달 첫 행을 덮지 않는다
              ("T", "202612", "121500", "current", 1, date(2026, 9, 9), 12.0, date(2026, 9, 9)),
              ("T", "202612", "121500", "current", 1, date(2026, 10, 5), 13.0, date(2026, 10, 5))]
    assert _profit(daily, matrix) == [
        ("T", _AUG, "202612", "ni", "v3", 7.0),
        ("T", _SEP, "202612", "ni", "wise_matrix", 8.0),
        ("T", _AUG, "202612", "op", "v3", 10.0),
        ("T", _SEP, "202612", "op", "wise_matrix", 11.0),
        ("T", _OCT, "202612", "op", "wise_matrix", 13.0),
    ]


def test_같은_달_v3_가_먼저_알려졌으면_v3_행이_남고_as_of_뒤는_안_보인다() -> None:
    daily = [("T", _SEP, "202612", "op", date(2026, 9, 1), 10.0, date(2026, 9, 1))]
    matrix = [("T", "202612", "121500", "current", 1, date(2026, 9, 2), 11.0, date(2026, 9, 2))]
    assert _profit(daily, matrix) == [("T", _SEP, "202612", "op", "v3", 10.0)]
    assert _profit([], matrix, as_of=date(2026, 9, 1)) == []


def test_그_달_첫_WISE_행이_빈_값이면_빈_행과_첫_값_있는_행을_함께_둔다() -> None:
    daily = [("T", _AUG, "202612", "op", date(2026, 8, 20), 10.0, date(2026, 8, 21))]
    matrix = [("T", "202612", "121500", "current", 1, date(2026, 9, 1), None, date(2026, 9, 1)),
              ("T", "202612", "121500", "current", 1, date(2026, 9, 2), 11.0, date(2026, 9, 2)),
              ("T", "202612", "121500", "current", 1, date(2026, 9, 3), 12.0, date(2026, 9, 3))]
    # 값이 들어오기 전(9/1)은 빈 값이고 8월 값을 잇지 않는다 - as_of 를 달 안에 잡아도 뒤에 잡아도 같다
    want = [("T", _AUG, "202612", "op", "v3", 10.0),
            ("T", _SEP, "202612", "op", "wise_matrix", None),
            ("T", _SEP, "202612", "op", "wise_matrix", 11.0)]
    assert _profit(daily, matrix) == want
    assert _profit(daily, matrix, as_of=date(2026, 9, 1)) == want[:2]


def test_한_지식_세션에_WISE_수집분이_둘이면_늦게_받은_쪽이_남는다() -> None:
    day = date(2026, 9, 4)
    early = ("T", "202612", "121500", "current", 1, day, 20.0, day)
    late = ("T", "202612", "121500", "current", 1, day, 21.0, day)
    saturday, monday = date(2026, 9, 5), date(2026, 9, 7)
    want = [("T", _SEP, "202612", "op", "wise_matrix", 21.0)]
    assert _profit([], [early, late], fetched={0: saturday, 1: monday}) == want
    assert _profit([], [late, early], fetched={0: monday, 1: saturday}) == want


def test_그_달_WISE_값이_모두_비면_옛_달_값을_잇지_않고_빈_값이_남는다() -> None:
    daily = [("T", _AUG, "202612", "op", date(2026, 8, 20), 10.0, date(2026, 8, 21))]
    matrix = [("T", "202612", "121500", "current", 1, date(2026, 9, 2), None, date(2026, 9, 2)),
              ("T", "202612", "121500", "current", 1, date(2026, 9, 9), None, date(2026, 9, 9))]
    assert _profit(daily, matrix) == [("T", _AUG, "202612", "op", "v3", 10.0),
                                      ("T", _SEP, "202612", "op", "wise_matrix", None)]


def test_한_지식_세션에_빈_수집분과_값_있는_수집분이_있으면_값_있는_한_행만_남는다() -> None:
    day = date(2026, 9, 2)
    valued = ("T", "202612", "121500", "current", 1, day, 110.0, day)
    blank = ("T", "202612", "121500", "current", 1, day, None, day)
    want = [("T", _SEP, "202612", "op", "wise_matrix", 110.0)]
    # 늦게 받은 쪽이 빈 값이어도 같은 세션의 값 있는 행 하나만 남는다(어댑터가 고를 동률이 없다)
    assert _profit([], [valued, blank], fetched={0: day, 1: date(2026, 9, 3)}) == want
    assert _profit([], [blank, valued], fetched={0: date(2026, 9, 3), 1: day}) == want
