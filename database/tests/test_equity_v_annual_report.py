"""`v_holder_annual` · `v_dividend_annual` — 그날 최근 사업보고서 한 줄 (N-93).

정기보고서 표(S15 · S16)는 한 보고서가 주주 · 주식 종류마다 여러 줄이다. 두 뷰가 (법인, 공개일)마다
한 줄을 내고 워크벤치 어댑터는 그 줄을 읽기만 한다.
  규칙 1  그날까지 공개된 사업보고서 가운데 가장 최근 사업연도 보고서를 먼저 고르고 줄은 그 안에서
          고른다 — 읽을 줄이 없으면 빈 값이고 옛 해 값으로 돌아가지 않는다.
  규칙 2  지분율(더하는 값)은 같은 사업연도에 접수번호가 둘 이상이면 빈 값이다.
  규칙 3  종류 이름을 읽을 수 없는 줄에 지분이 남으면 합은 빈 값이고, 보통주가 아닌 것이 분명한
          이름은 그냥 뺀다.
"""
from __future__ import annotations

from datetime import date

import duckdb
import pytest
from equity import views

# (corp, bsns_year, reprt_code, stock_knd, rcept_no, available_date, trmend_rate_pct)
_Own = tuple[str, str, str, str | None, str, date, float | None]
# (corp, bsns_year, reprt_code, stock_knd, rcept_no, available_date, payout_pct)
_Div = tuple[str, str, str, str, str, date, float | None]
_LAST = date(2025, 12, 31)


def _connect(own: list[_Own], div: list[_Div] | None = None) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("CREATE TEMP TABLE ownership_snapshot (corp_code VARCHAR, bsns_year VARCHAR, "
                "reprt_code VARCHAR, stock_knd VARCHAR, rcept_no VARCHAR, available_date DATE, "
                "trmend_rate_pct DECIMAL(7,2), stlm_dt DATE)")
    for r in own:
        con.execute("INSERT INTO ownership_snapshot VALUES (?, ?, ?, ?, ?, ?, ?, "
                    "make_date(CAST(? AS INTEGER), 12, 31))", [*r, r[1]])
    con.execute("CREATE TEMP TABLE dividend_event (corp_code VARCHAR, bsns_year VARCHAR, "
                "reprt_code VARCHAR, stock_knd VARCHAR, rcept_no VARCHAR, available_date DATE, "
                "payout_pct DECIMAL(15,2), stlm_dt DATE, dps_krw DECIMAL(15,2), "
                "cash_total_krw DECIMAL(18,2), yield_pct DECIMAL(15,2))")
    for r in div or []:
        con.execute("INSERT INTO dividend_event VALUES (?, ?, ?, ?, ?, ?, ?, "
                    "make_date(CAST(? AS INTEGER), 12, 31), NULL, NULL, NULL)", [*r, r[1]])
    # 배당 총액 · 주당 배당의 잣대(N-94 · N-97) — 여기서는 가격 · 주식 총수 · 조정계수 행이 없어 검사하지 않는다
    con.execute("CREATE TEMP TABLE corp_ticker (ticker VARCHAR, corp_code VARCHAR, is_common BOOLEAN)")
    con.execute("CREATE TEMP TABLE price_daily (ticker VARCHAR, date DATE, shares_out DECIMAL(13,0), "
                "mktcap_krw DECIMAL(18,0), close DECIMAL(12,0))")
    con.execute("CREATE TEMP TABLE shares_outstanding (corp_code VARCHAR, bsns_year VARCHAR, "
                "reprt_code VARCHAR, se VARCHAR, rcept_no VARCHAR, stlm_dt DATE, "
                "available_date DATE, issued_shr DECIMAL(17,0), treasury_shr DECIMAL(15,0), "
                "distributed_shr DECIMAL(17,0))")
    con.execute("CREATE TEMP TABLE adj_factor (ticker VARCHAR, apply_date DATE, "
                "available_date DATE, share_factor DOUBLE, factor_ok BOOLEAN)")
    tables = ("ownership_snapshot", "dividend_event", "shares_outstanding", "corp_ticker",
              "price_daily", "adj_factor")
    names = ("v_holder_annual", "v_dividend_annual")
    assert set(views.install_temp_macros(con, {t: t for t in tables}, names=names)) == set(names)
    return con


def _holder(con: duckdb.DuckDBPyConnection, corp: str, as_of: date = _LAST
            ) -> list[tuple[str, date, float | None, str | None]]:
    """(사업연도, 공개일, 지분율 합, 빈 값 사유) — 공개일 순."""
    return con.execute(
        "SELECT bsns_year, available_date, largest_holder_stake_pct, stake_blank_reason "
        "FROM v_holder_annual(?) WHERE corp_code = ? ORDER BY available_date", [as_of, corp]
    ).fetchall()


def _report(corp: str, year: str, day: date, rows: list[tuple[str | None, float | None]],
            reprt_code: str = "11011", rcept_no: str | None = None) -> list[_Own]:
    rcept = rcept_no or f"{day:%Y%m%d}{corp}"
    return [(corp, year, reprt_code, knd, rcept, day, pct) for knd, pct in rows]


def test_보통주_줄을_보고서_하나_안에서_더하고_보통주가_아닌_이름은_뺀다() -> None:
    """의결권이 막힌 보통주(상호주) · 보통주 DR 처럼 이름에 '보통'이 있는 줄은 보통주로 더한다."""
    con = _connect(_report("A", "2022", date(2023, 3, 10), [
        ("보통주", 30.0), ("보 통 주", 5.0), ("의결권있는주식", 2.0), ("기명식보통주", 1.0),
        ("의결권없는주식(보통주)", 0.5), ("의결권 없는 보통주", 0.25),
        ("우선주", 9.0), ("종류주식", 9.0), ("의결권 없는 주식", 9.0),
        ("기타주식", 9.0), ("증권예탁증권(DR)", 9.0), ("상환전환우선주", 9.0), ("보통주외의주식", 9.0),
    ]))
    assert _holder(con, "A") == [("2022", date(2023, 3, 10), 38.75, None)]


def test_늦게_낸_옛_연도_보고서와_같은_날_낸_옛_연도_보고서는_행을_내지_않는다() -> None:
    """규칙 1 — 공개일 순으로 이미 보인(같은 날 포함) 연도보다 옛 연도 보고서는 최신 값을 덮지 않는다."""
    con = _connect([
        *_report("A", "2022", date(2023, 3, 10), [("보통주", 30.0)]),
        *_report("A", "2021", date(2023, 4, 1), [("보통주", 99.0)]),
        *_report("B", "2021", date(2023, 3, 10), [("보통주", 11.0)]),
        *_report("B", "2022", date(2023, 3, 10), [("보통주", 22.0)]),
    ])
    assert _holder(con, "A") == [("2022", date(2023, 3, 10), 30.0, None)]
    assert _holder(con, "B") == [("2022", date(2023, 3, 10), 22.0, None)]


def test_최신_보고서에_읽을_줄이_없으면_옛_해_값으로_돌아가지_않고_빈_값_행을_낸다() -> None:
    """규칙 1 — 행 필터를 보고서 고르기보다 먼저 걸면 빈 보고서가 사라져 옛 해 값이 이어진다."""
    con = _connect([
        *_report("C", "2021", date(2022, 3, 10), [("보통주", 40.0)]),
        *_report("C", "2022", date(2023, 3, 10), [("-", None)]),
        *_report("C", "2023", date(2024, 3, 10), [("우선주", 3.0)]),
    ])
    assert _holder(con, "C") == [
        ("2021", date(2022, 3, 10), 40.0, None),
        ("2022", date(2023, 3, 10), None, "no_common_row"),
        ("2023", date(2024, 3, 10), None, "no_common_row"),
    ]


def test_같은_사업연도에_접수번호가_둘이면_두_보고서_모두_빈_값이다() -> None:
    """규칙 2 — 원장 표가 (법인, 연도, 이름, 종류)마다 한 줄만 남겨 두 보고서가 명단을 나눠 갖는다.

    빈 값 판정은 원장의 지금 상태를 쓴다 — 첫 판 공개일로 잘라도 뒤 판이 있다는 것으로 비운다.
    """
    con = _connect([
        *_report("D", "2021", date(2022, 3, 10), [("보통주", 50.0)]),
        *_report("D", "2022", date(2023, 3, 10), [("보통주", 11.0)]),
        *_report("D", "2022", date(2023, 5, 2), [("보통주", 61.0)]),
        # 같은 날 접수번호 둘도 같다
        *_report("E", "2022", date(2023, 3, 10), [("보통주", 8.0)], rcept_no="r1"),
        *_report("E", "2022", date(2023, 3, 10), [("보통주", 53.0)], rcept_no="r2"),
    ])
    assert _holder(con, "D") == [
        ("2021", date(2022, 3, 10), 50.0, None),
        ("2022", date(2023, 3, 10), None, "multi_rcept"),
        ("2022", date(2023, 5, 2), None, "multi_rcept"),
    ]
    assert _holder(con, "D", as_of=date(2023, 3, 10))[-1] == (
        "2022", date(2023, 3, 10), None, "multi_rcept")
    assert _holder(con, "E") == [("2022", date(2023, 3, 10), None, "multi_rcept")]


def test_분기_반기_보고서는_사업보고서_접수번호_수에_들지_않는다() -> None:
    con = _connect([
        *_report("F", "2022", date(2022, 8, 10), [("보통주", 70.0)], reprt_code="11012"),
        *_report("F", "2022", date(2023, 3, 10), [("보통주", 30.0)]),
    ])
    assert _holder(con, "F") == [("2022", date(2023, 3, 10), 30.0, None)]


@pytest.mark.parametrize("name", ["〃", '"', "보퉁주", "보동주", "임원", "180,000", "-", None])
def test_종류를_읽을_수_없는_줄에_지분이_남으면_합은_빈_값이다(name: str | None) -> None:
    """규칙 3 — 같음표 · 오타 · 칸이 밀린 이름은 보통주인지 알 수 없어 합에 넣지도 빼지도 못한다."""
    con = _connect(_report("G", "2022", date(2023, 3, 10), [("보통주", 20.0), (name, 5.0)]))
    assert _holder(con, "G") == [("2022", date(2023, 3, 10), None, "unknown_kind")]


def test_읽을_수_없는_줄의_지분이_0_이나_빈_값이면_합을_낸다() -> None:
    con = _connect(_report("H", "2022", date(2023, 3, 10),
                           [("보통주", 20.0), ("〃", 0.0), ("임원", None)]))
    assert _holder(con, "H") == [("2022", date(2023, 3, 10), 20.0, None)]


def test_최대주주_한_명_지분율은_보통주_줄_가운데_가장_큰_줄이고_빈_값_규칙은_합과_같다() -> None:
    """N-104 - 합은 특수관계인을 다 더한 값이라 한 명 기준 칸을 따로 낸다."""
    con = _connect([
        *_report("A", "2022", date(2023, 3, 10), [("보통주", 30.0), ("보통주", 12.5), ("우선주", 40.0)]),
        *_report("E", "2022", date(2023, 3, 10), [("보통주", 8.0)], rcept_no="r1"),
        *_report("E", "2022", date(2023, 3, 10), [("보통주", 53.0)], rcept_no="r2"),
        *_report("G", "2022", date(2023, 3, 10), [("보통주", 20.0), ("〃", 5.0)]),
    ])
    got = dict(con.execute("SELECT corp_code, largest_holder_max_stake_pct FROM "
                           "v_holder_annual(?)", [_LAST]).fetchall())
    assert got == {"A": 30.0, "E": None, "G": None}


def test_공개일이_그날_뒤인_보고서는_내지_않는다() -> None:
    con = _connect([
        *_report("A", "2021", date(2022, 3, 10), [("보통주", 25.0)]),
        *_report("A", "2022", date(2023, 3, 10), [("보통주", 30.0)]),
    ])
    assert _holder(con, "A", as_of=date(2023, 3, 9)) == [("2021", date(2022, 3, 10), 25.0, None)]


@pytest.mark.parametrize(("name", "kind"), [
    ("보통주", "common"), ("보통주식", "common"), ("기명식 보통주", "common"),
    ("의결권있는주식", "common"), ("의결권 있는 주식", "common"),
    ("의결권 없는 보통주", "common"), ("의결권없는주식(보통주)", "common"), ("보통주(DR)", "common"),
    ("의결권무보통주", "common"),
    ("우선주", "other"), ("종류주식", "other"), ("A종종류주식", "other"), ("의결권없는주식", "other"),
    ("의결권무", "other"), ("무의결권주", "other"), ("보통주외의주식", "other"), ("기타주식", "other"),
    ("DR", "other"), ("증권예탁증권", "other"), ("상환전환주", "other"), ("전환사채", "other"),
    ("신주인수권부사채권", "other"),
    ("〃", "unknown"), ("보퉁주", "unknown"), ("보통주,전환우선주", "unknown"),
    ("보통주/종류주식", "unknown"), ("보통주(상환)", "unknown"), ("보통주,전환주", "unknown"), ("기타", "unknown"), ("최대주주", "unknown"),
    ("특수관계인", "unknown"), ("180,000", "unknown"), ("-", "unknown"), (None, "unknown"),
])
def test_종류_이름은_보통주_아닌_것_보통주_모름_셋으로_가른다(name: str | None, kind: str) -> None:
    sql = views.kind_class_sql("k")
    assert duckdb.sql(f"SELECT {sql} FROM (SELECT CAST(? AS VARCHAR) AS k)",
                      params=[name]).fetchone() == (kind,)


def _dividend(con: duckdb.DuckDBPyConnection, corp: str, as_of: date = _LAST
              ) -> list[tuple[str, date, float | None, str | None]]:
    return con.execute(
        "SELECT bsns_year, available_date, payout_pct, payout_blank_reason "
        "FROM v_dividend_annual(?) WHERE corp_code = ? ORDER BY available_date", [as_of, corp]
    ).fetchall()


def test_배당성향은_법인_줄에서만_읽고_없으면_옛_해로_돌아가지_않는다() -> None:
    """법인 값은 종류 '-' 줄에만 있다. 2023 보고서에 법인 줄이 없으면 2022 값(25)이 아니라 빈 값."""
    con = _connect([], [
        ("A", "2022", "11011", "-", "a1", date(2023, 3, 10), 25.0),
        ("A", "2022", "11011", "보통주", "a1", date(2023, 3, 10), 1.0),
        ("A", "2023", "11011", "보통주", "a2", date(2024, 3, 10), 1.0),
        ("A", "2024", "11011", "-", "a3", date(2025, 3, 10), None),
        ("A", "2021", "11011", "-", "a0", date(2025, 4, 1), 99.0),
        ("A", "2025", "11012", "-", "a4", date(2025, 8, 10), 50.0),
    ])
    assert _dividend(con, "A") == [
        ("2022", date(2023, 3, 10), 25.0, None),
        ("2023", date(2024, 3, 10), None, "no_corp_row"),
        ("2024", date(2025, 3, 10), None, "blank"),
    ]
