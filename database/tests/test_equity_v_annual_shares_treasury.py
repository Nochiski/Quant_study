"""`v_shares_annual` · `v_treasury_annual` · `v_dividend_annual` 의 총액 — 그날 최근 사업보고서 한 줄 (N-94).

규칙 1 ~ 3(가장 최근 사업연도 보고서 먼저 · 접수번호 둘이면 빈 값 · 못 읽는 종류 이름)은
`v_holder_annual` 과 같고(`test_equity_v_annual_report.py`), 여기서는 표마다 다른 규칙을 본다.
  자사주  규칙 4 처분 · 소각은 크기로 · 규칙 5 신탁이 옮긴 주식 · 규칙 6 읽을 줄이 있으면 '-' 는 0 ·
          규칙 7 읽을 줄이 없으면 주식 총수 표의 자기주식수로 0 / 빈 값 · 규칙 12 단위 오류
  주식 수 규칙 8 자기주식수 '-' 이고 유통 = 발행이면 0 · 규칙 10 단위 오류
  배당    규칙 9 총액 '-' 는 주당 배당이 없을 때만 0 · 음수 총액 · 규칙 11 시가총액보다 큰 총액 ·
          N-97 보통주 주당 배당(줄 고르기 ① ~ ⑧)
N-98(#764 검토)은 자사주의 보유량을 취득에 적은 보고서 · 거래 칸이 빈데 기초 ≠ 기말 · 짝을 이룬 음수 처분 ·
같은 물량을 두 줄에 적은 보고서와, 배당성향 · 수익률은 있는데 총액이 0 인 보고서를 본다.
"""
from __future__ import annotations

from datetime import date

import duckdb
import pytest
from equity import views

_LAST = date(2025, 12, 31)
_DAY = date(2023, 3, 10)
_DIRECT = "장내직접취득"
_TRUST = "수탁자보유물량"
_MOVED = "현물보유량"
# (acqs_mth3, stock_knd, 기초, 취득, 처분, 소각, 기말)
_TRow = tuple[str, str, float | None, float | None, float | None, float | None, float | None]
# (corp, bsns_year, available_date, rows, rcept_no)
_TReport = tuple[str, str, date, list[_TRow], str | None]
# (corp, bsns_year, available_date, se, 발행, 자기, 유통)
_SRow = tuple[str, str, date, str, float | None, float | None, float | None]
# (corp, bsns_year, available_date, stock_knd, 주당 배당, 총액[, 배당성향, 수익률])
_DRow = (tuple[str, str, date, str, float | None, float | None]
         | tuple[str, str, date, str, float | None, float | None, float | None, float | None])
# (corp, 가격 날짜, 상장주식수, 시가총액) — 법인마다 보통주 티커 하나(`T` + corp), 종가 = 시가총액 ÷ 상장주식수
_PRow = tuple[str, date, float, float]
# (corp, 적용일, 공개일, 주식수 계수, factor_ok[, 주당 배당 배수, 그 공개일]) - 보통주 티커 `T` + corp 의
# 조정계수. 뒤 두 칸은 N-110 주당 배당 축(`dps_share_factor` · `dps_available_date`)이고 없으면 빈 값
_FRow = (tuple[str, date, date, float, bool]
         | tuple[str, date, date, float, bool, float | None, date | None])
# 거래일 달력은 2021 ~ 2026 평일에서 이 날을 뺀다(2023-06-06 화요일 현충일)
_HOLIDAYS = (date(2023, 6, 6),)


def _connect(treasury: list[_TReport] | None = None, shares: list[_SRow] | None = None,
             dividend: list[_DRow] | None = None, prices: list[_PRow] | None = None,
             factors: list[_FRow] | None = None) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("CREATE TEMP TABLE treasury_stock (corp_code VARCHAR, bsns_year VARCHAR, "
                "reprt_code VARCHAR, acqs_mth3 VARCHAR, stock_knd VARCHAR, rcept_no VARCHAR, "
                "stlm_dt DATE, available_date DATE, begin_shr DECIMAL(15,0), "
                "acquired_shr DECIMAL(15,0), disposed_shr DECIMAL(15,0), "
                "retired_shr DECIMAL(15,0), end_shr DECIMAL(15,0))")
    for corp, year, day, rows, rcept in treasury or []:
        for mth3, knd, *cells in rows:
            con.execute("INSERT INTO treasury_stock VALUES (?, ?, '11011', ?, ?, ?, "
                        "make_date(CAST(? AS INTEGER), 12, 31), ?, ?, ?, ?, ?, ?)",
                        [corp, year, mth3, knd, rcept or f"T{day:%Y%m%d}{corp}", year, day,
                         *cells])
    con.execute("CREATE TEMP TABLE shares_outstanding (corp_code VARCHAR, bsns_year VARCHAR, "
                "reprt_code VARCHAR, se VARCHAR, rcept_no VARCHAR, stlm_dt DATE, "
                "available_date DATE, issued_shr DECIMAL(17,0), treasury_shr DECIMAL(15,0), "
                "distributed_shr DECIMAL(17,0))")
    for corp, year, day, se, *cells in shares or []:
        con.execute("INSERT INTO shares_outstanding VALUES (?, ?, '11011', ?, ?, "
                    "make_date(CAST(? AS INTEGER), 12, 31), ?, ?, ?, ?)",
                    [corp, year, se, f"S{day:%Y%m%d}{corp}", year, day, *cells])
    con.execute("CREATE TEMP TABLE dividend_event (corp_code VARCHAR, bsns_year VARCHAR, "
                "reprt_code VARCHAR, stock_knd VARCHAR, rcept_no VARCHAR, stlm_dt DATE, "
                "available_date DATE, dps_krw DECIMAL(15,2), cash_total_krw DECIMAL(18,2), "
                "payout_pct DECIMAL(15,2), yield_pct DECIMAL(15,2))")
    for corp, year, day, knd, dps, total, *ratios in dividend or []:
        payout, yld = (*ratios, None, None)[:2]
        con.execute("INSERT INTO dividend_event VALUES (?, ?, '11011', ?, ?, "
                    "make_date(CAST(? AS INTEGER), 12, 31), ?, ?, ?, ?, ?)",
                    [corp, year, knd, f"D{day:%Y%m%d}{corp}", year, day, dps, total, payout, yld])
    con.execute("CREATE TEMP TABLE corp_ticker (ticker VARCHAR, corp_code VARCHAR, "
                "is_common BOOLEAN)")
    con.execute("CREATE TEMP TABLE price_daily (ticker VARCHAR, date DATE, "
                "shares_out DECIMAL(13,0), mktcap_krw DECIMAL(18,0), close DECIMAL(12,0))")
    con.execute("CREATE TEMP TABLE adj_factor (ticker VARCHAR, apply_date DATE, "
                "available_date DATE, share_factor DOUBLE, factor_ok BOOLEAN, "
                "dps_share_factor DOUBLE, dps_available_date DATE)")
    for corp, day, known, factor, ok, *dps in factors or []:
        dps_factor, dps_known = (*dps, None, None)[:2]
        con.execute("INSERT INTO adj_factor VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [f"T{corp}", day, known, factor, ok, dps_factor, dps_known])
    for corp in sorted({p[0] for p in prices or []} | {f[0] for f in factors or []}):
        con.execute("INSERT INTO corp_ticker VALUES (?, ?, true)", [f"T{corp}", corp])
    for corp, day, listed, mktcap in prices or []:
        con.execute("INSERT INTO price_daily VALUES (?, ?, ?, ?, ?)",
                    [f"T{corp}", day, listed, mktcap, mktcap / listed])
    con.execute("CREATE TEMP TABLE trading_calendar AS SELECT CAST(d AS DATE) AS date "
                "FROM generate_series(DATE '2021-01-01', DATE '2026-12-31', INTERVAL 1 DAY) g(d) "
                "WHERE isodow(d) <= 5")
    con.executemany("DELETE FROM trading_calendar WHERE date = ?", [[d] for d in _HOLIDAYS])
    tables = ("treasury_stock", "shares_outstanding", "dividend_event", "corp_ticker", "price_daily",
              "adj_factor", "trading_calendar")
    names = ("v_shares_annual", "v_treasury_annual", "v_dividend_annual", "v_dividend_dps")
    assert set(views.install_temp_macros(con, {t: t for t in tables}, names=names)) == set(names)
    return con


def _treasury(con: duckdb.DuckDBPyConnection, corp: str, as_of: date = _LAST
              ) -> list[tuple[str, float | None, float | None, float | None, str | None]]:
    """(사업연도, 취득, 처분, 소각, 빈 값 사유) — 공개일 순."""
    return con.execute(
        "SELECT bsns_year, acquired_shr, disposed_shr, retired_shr, treasury_blank_reason "
        "FROM v_treasury_annual(?) WHERE corp_code = ? ORDER BY available_date", [as_of, corp]
    ).fetchall()


def _shares(con: duckdb.DuckDBPyConnection, corp: str
            ) -> list[tuple[str, float | None, float | None, float | None, str | None]]:
    """(사업연도, 발행, 자기, 유통, 빈 값 사유) — 공개일 순."""
    return con.execute(
        "SELECT bsns_year, issued_shr, treasury_shr, distributed_shr, shares_blank_reason "
        "FROM v_shares_annual(?) WHERE corp_code = ? ORDER BY available_date", [_LAST, corp]
    ).fetchall()


def _total(con: duckdb.DuckDBPyConnection, corp: str) -> list[tuple[str, float | None, str | None]]:
    """(사업연도, 현금배당금 총액, 빈 값 사유) — 공개일 순."""
    return con.execute(
        "SELECT bsns_year, cash_total_krw, total_blank_reason "
        "FROM v_dividend_annual(?) WHERE corp_code = ? ORDER BY available_date", [_LAST, corp]
    ).fetchall()


def _dps(con: duckdb.DuckDBPyConnection, corp: str) -> list[tuple[str, float | None, str | None]]:
    """(사업연도, 보통주 주당 배당, 빈 값 사유) — 공개일 순."""
    return con.execute(
        "SELECT bsns_year, dps_krw, dps_blank_reason "
        "FROM v_dividend_annual(?) WHERE corp_code = ? ORDER BY available_date", [_LAST, corp]
    ).fetchall()


def _dps_daily(con: duckdb.DuckDBPyConnection, corp: str, as_of: date = _LAST
               ) -> list[tuple[date, float | None]]:
    """(공개일, 그날 주식 기준 주당 배당) — `v_dividend_dps` 행, 공개일 순."""
    return con.execute(
        "SELECT available_date, dps_krw FROM v_dividend_dps(?) WHERE corp_code = ? "
        "ORDER BY available_date", [as_of, corp]
    ).fetchall()


def _f(corp: str, day: date, factor: float, ok: bool = True) -> _FRow:
    """공개일 = 적용일인 조정계수 행(분할 · 병합은 원장에서 그렇다)."""
    return (corp, day, day, factor, ok)


def _one(corp: str, rows: list[_TRow], year: str = "2022", day: date = _DAY,
         rcept_no: str | None = None) -> _TReport:
    return (corp, year, day, rows, rcept_no)


# ── 자사주 ────────────────────────────────────────────────────────────────────


def test_보통주_잎_줄만_더하고_소계_빈_줄_우선주_줄은_뺀다() -> None:
    con = _connect([_one("A", [
        (_DIRECT, "보통주", 0, 100, 10, 5, 85),
        ("기타취득", "보통주식", 0, 7, 0, 0, 7),
        ("소계", "보통주", 0, 100, 10, 5, 85),
        ("-", "보통주", 999, 999, 999, 999, 999),
        (_DIRECT, "우선주", 0, 50, 50, 50, 0),
    ])])
    assert _treasury(con, "A") == [("2022", 107.0, 10.0, 5.0, None)]


def test_처분과_소각은_음수로_적어도_크기로_읽는다() -> None:
    """규칙 4 — 음수로 적은 보고서도 기초 + 취득 − 처분 − 소각 = 기말이 크기로 맞는다."""
    con = _connect([_one("A", [(_DIRECT, "보통주", 100, 50, -30, -20, 100)])])
    assert _treasury(con, "A") == [("2022", 50.0, 30.0, 20.0, None)]


def test_신탁_처분이_적혀_있으면_옮긴_수량을_취득과_처분에서_뺀다() -> None:
    """규칙 5 — 신탁이 판 70 가운데 회사로 옮긴 40 은 새 매수도 처분도 아니다. 시장에 판 30 은 처분이다."""
    con = _connect([_one("A", [
        (_DIRECT, "보통주", 0, 100, 0, 0, 100),
        (_TRUST, "보통주", 20, 50, 70, 0, 0),
        (_MOVED, "보통주", 0, 40, 10, 0, 30),
    ])])
    assert _treasury(con, "A") == [("2022", 150.0, 40.0, 0.0, None)]


def test_신탁_처분이_비었으면_신탁_줄의_증감으로_옮긴_수량을_재고_처분은_그대로다() -> None:
    """규칙 5 — 신탁에서 나간 수량 = 기초 30 + 취득 20 − 소각 0 − 기말 10 = 40."""
    con = _connect([_one("A", [
        (_TRUST, "보통주", 30, 20, None, None, 10),
        (_MOVED, "보통주", 0, 60, 15, 0, 45),
    ])])
    assert _treasury(con, "A") == [("2022", 40.0, 15.0, 0.0, None)]


def test_신탁_줄이_통째로_비었으면_전년_신탁_기말만큼만_옮긴_수량으로_본다() -> None:
    """규칙 5 — 전년에 신탁에 남은 25 만 옮긴 주식이고 나머지 현물보유량 취득은 새로 산 주식이다."""
    con = _connect([
        _one("A", [(_TRUST, "보통주", 0, 25, 0, 0, 25)], year="2021", day=date(2022, 3, 10)),
        _one("A", [(_TRUST, "보통주", None, None, None, None, None),
                   (_MOVED, "보통주", 0, 100, 0, 0, 100)]),
    ])
    assert _treasury(con, "A") == [("2021", 25.0, 0.0, 0.0, None), ("2022", 75.0, 0.0, 0.0, None)]


def test_신탁_줄도_전년_신탁도_없으면_현물보유량_취득은_새로_산_주식이다() -> None:
    """규칙 5 — 같은 해에 신탁으로 사서 돌려받고 신탁 줄은 비운 보고서(검토 030200 2023)."""
    con = _connect([_one("A", [
        (_TRUST, "보통주", None, None, None, None, None),
        (_MOVED, "보통주", None, 9_755_952, None, None, 9_755_952),
        ("기타취득", "보통주", None, 4_994, None, None, 4_994),
    ])])
    assert _treasury(con, "A") == [("2022", 9_760_946.0, 0.0, 0.0, None)]


def test_신탁이_내준_몫을_신탁_취득에_음수로_적으면_옮긴_수량은_0_이다() -> None:
    """규칙 5 — 신탁 줄 합이 이미 상쇄돼 있으므로 한 번 더 빼지 않는다(검토 005720 2024, 음수 취득)."""
    con = _connect([_one("A", [
        (_TRUST, "보통주", 1_238_000, -1_238_000, None, None, 0),
        (_MOVED, "보통주", 0, 1_238_000, 0, 0, 1_238_000),
        (_DIRECT, "보통주", 0, 1_114_000, 0, 0, 1_114_000),
    ])])
    assert _treasury(con, "A") == [("2022", 1_114_000.0, 0.0, 0.0, None)]


def test_읽을_잎_줄이_있으면_빈_칸은_0_이다() -> None:
    """규칙 6 — 안 산 회사가 빈 값이면 순위 · 합친 점수에서 통째로 빠진다."""
    con = _connect([_one("A", [(_DIRECT, "보통주", 500, None, None, None, 500)])])
    assert _treasury(con, "A") == [("2022", 0.0, 0.0, 0.0, None)]


def test_읽을_줄이_없으면_자기주식수가_올해와_전년_모두_0_일_때만_0_이다() -> None:
    """규칙 7 · 규칙 1 — 옛 해 값(2021 취득 300)으로 돌아가지 않는다."""
    blank = [("-", "-", None, None, None, None, None)]
    con = _connect(
        [_one("A", [(_DIRECT, "보통주", 0, 300, 0, 0, 300)], year="2021", day=date(2022, 3, 10)),
         _one("A", blank),
         _one("B", blank), _one("C", blank)],
        shares=[
            ("A", "2021", date(2022, 3, 10), "보통주", 1_000, 300, 700),
            ("A", "2022", _DAY, "보통주", 1_000, 300, 700),
            ("B", "2021", date(2022, 3, 10), "보통주", 1_000, 50, 950),
            ("B", "2022", _DAY, "보통주", 1_000, None, 1_000),
            ("C", "2022", _DAY, "보통주", 1_000, 0, 1_000),
        ])
    assert _treasury(con, "A") == [("2021", 300.0, 0.0, 0.0, None),
                                   ("2022", None, None, None, "no_rows_held")]
    assert _treasury(con, "B") == [("2022", None, None, None, "no_rows_held")]
    assert _treasury(con, "C") == [("2022", 0.0, 0.0, 0.0, None)]


def test_같은_사업연도에_접수번호가_둘이면_자사주는_빈_값이다() -> None:
    """규칙 2 — 원장 표가 두 보고서의 줄을 섞어 한쪽씩만 남긴다."""
    con = _connect([
        _one("A", [(_DIRECT, "보통주", 0, 100, 0, 0, 100)], rcept_no="R1"),
        _one("A", [("기타취득", "보통주", 0, 5, 0, 0, 5)], day=date(2023, 6, 1), rcept_no="R2"),
    ])
    assert _treasury(con, "A") == [("2022", None, None, None, "multi_rcept")] * 2


@pytest.mark.parametrize("name", ["-", "〃", "100,000", "자기주식"])
def test_종류를_읽을_수_없는_줄에_수량이_남으면_자사주는_빈_값이다(name: str) -> None:
    """규칙 3 — 보통주가 아닌 것이 분명한 이름(우선주)은 그냥 뺀다."""
    con = _connect([_one("A", [(_DIRECT, "보통주", 0, 100, 0, 0, 100),
                               ("기타취득", name, 0, 5, 0, 0, 5)]),
                    _one("B", [(_DIRECT, "보통주", 0, 100, 0, 0, 100),
                               ("기타취득", name, None, 0, None, None, None),
                               ("기타취득", "우선주", 0, 5, 0, 0, 5)])])
    assert _treasury(con, "A") == [("2022", None, None, None, "unknown_kind")]
    assert _treasury(con, "B") == [("2022", 100.0, 0.0, 0.0, None)]


def test_기말이_자기주식수의_500배_이상이거나_취득_처분이_상장주식수보다_크면_빈_값이다() -> None:
    """규칙 12 — 소각은 상장주식수를 줄이는 정상 거래라 상장주식수보다 커도 걸지 않는다."""
    listed = 1_000_000.0
    con = _connect(
        [_one("A", [(_DIRECT, "보통주", 0, 0, 0, 0, 50_000_000)]),
         _one("B", [(_DIRECT, "보통주", 0, 2_000_000, 0, 0, 2_000_000)]),
         _one("C", [(_DIRECT, "보통주", 3_000_000, 0, 0, 3_000_000, 0)]),
         _one("D", [(_DIRECT, "보통주", 50_000, 0, 0, 0, 50_000)])],
        shares=[(c, "2022", _DAY, "보통주", 10_000_000, 50_000, 9_950_000) for c in "ABCD"],
        prices=[(c, date(2023, 3, 9), listed, 1e12) for c in "ABCD"],
    )
    assert _treasury(con, "A") == [("2022", None, None, None, "unit_mismatch")]
    assert _treasury(con, "B") == [("2022", None, None, None, "unit_mismatch")]
    assert _treasury(con, "C") == [("2022", 0.0, 0.0, 3_000_000.0, None)]
    assert _treasury(con, "D") == [("2022", 0.0, 0.0, 0.0, None)]


def test_자사주_보고서보다_늦게_공개된_주식_총수_표는_보지_않는다() -> None:
    """규칙 7 — 정정된 총수 표가 나중에 자기주식수를 적어도 그 전 공개일의 0 은 그대로다(#764 검토 경 4)."""
    blank = [("-", "-", None, None, None, None, None)]
    con = _connect([_one("A", blank)],
                   shares=[("A", "2022", date(2023, 6, 1), "보통주", 1_000, 300, 700)])
    assert _treasury(con, "A") == [("2022", 0.0, 0.0, 0.0, None)]


def test_기초를_비우고_전년과_같은_보유량을_취득에_적으면_세_칸_모두_빈_값이다() -> None:
    """N-98 — 해마다 보유량을 취득 칸에 적는 회사(검토 242040). 첫해(전년 보고서가 없거나 전년 기말이 다름)의
    취득은 그대로 두고, 전년 보고서는 올해 보고서 공개일까지 공개된 것만 본다."""
    held = [(_DIRECT, "보통주", None, 1_610_257, None, None, 1_610_257)]
    con = _connect([
        _one("A", held, year="2021", day=date(2022, 3, 10)), _one("A", held),
        _one("B", held),
        _one("C", [(_DIRECT, "보통주", None, 900, None, None, 900)], year="2021",
             day=date(2022, 3, 10)),
        _one("C", held),
        _one("D", held, year="2021", day=date(2023, 6, 1)), _one("D", held),
        # 조건 하나씩(#767 재검토 경 4) — E 는 기초가 있고, F 는 취득 ≠ 기말이고, G 는 전년 보고서에
        # 소계 줄이 함께 있다(전년 기말은 잎 줄만 더한다)
        _one("E", [(_DIRECT, "보통주", 1_000, None, None, None, 1_000)], year="2021",
             day=date(2022, 3, 10)),
        _one("E", [(_DIRECT, "보통주", 100, 1_000, None, None, 1_000)]),
        _one("F", [(_DIRECT, "보통주", 1_000, None, None, None, 1_000)], year="2021",
             day=date(2022, 3, 10)),
        _one("F", [(_DIRECT, "보통주", None, 900, None, None, 1_000)]),
        _one("G", [(_DIRECT, "보통주", 1_000, None, None, None, 1_000),
                   ("소계", "보통주", 1_000, None, None, None, 1_000)], year="2021",
             day=date(2022, 3, 10)),
        _one("G", [(_DIRECT, "보통주", None, 1_000, None, None, 1_000)]),
    ])
    assert _treasury(con, "A") == [("2021", 1_610_257.0, 0.0, 0.0, None),
                                   ("2022", None, None, None, "holding_as_acquired")]
    assert _treasury(con, "B") == [("2022", 1_610_257.0, 0.0, 0.0, None)]
    assert _treasury(con, "C")[-1] == ("2022", 1_610_257.0, 0.0, 0.0, None)
    assert _treasury(con, "D") == [("2022", 1_610_257.0, 0.0, 0.0, None)]
    assert _treasury(con, "E")[-1] == ("2022", 1_000.0, 0.0, 0.0, None)
    assert _treasury(con, "F")[-1] == ("2022", 900.0, 0.0, 0.0, None)
    assert _treasury(con, "G")[-1] == ("2022", None, None, None, "holding_as_acquired")


def test_보유량을_취득에_적었는지는_옮긴_수량을_빼기_전_취득과_주식_총수_표로도_본다() -> None:
    """#767 재검토 경 2 — A 는 전년 신탁 잔고가 있어 규칙 5 가 취득을 줄이지만 적힌 취득(1,700)이 기말 ·
    전년 기말과 같다(검토 049480 2025). B 는 전년 자사주 표가 없지만 주식 총수 표의 자기주식수가 전년과
    올해 모두 그 수다(036460 2019). C 는 총수 표가 그해에 늘어 산 것이고, D 는 전년 총수 표가 올해
    보고서보다 늦게 공개돼 보지 않는다."""
    prev = [(_DIRECT, "보통주", 1_000, None, None, None, 1_000), (_TRUST, "보통주", 700, None, None, None, 700)]
    bought = [(_DIRECT, "보통주", None, 4_000, None, None, 4_000)]
    con = _connect(
        [_one("A", prev, year="2021", day=date(2022, 3, 10)),
         _one("A", [(_MOVED, "보통주", None, 1_700, None, None, 1_700)]),
         _one("B", bought), _one("C", bought), _one("D", bought)],
        shares=[("B", "2021", date(2022, 3, 10), "보통주", 100_000, 4_000, 96_000),
                ("B", "2022", _DAY, "보통주", 100_000, 4_000, 96_000),
                ("C", "2021", date(2022, 3, 10), "보통주", 100_000, 0, 100_000),
                ("C", "2022", _DAY, "보통주", 100_000, 4_000, 96_000),
                ("D", "2021", date(2023, 6, 1), "보통주", 100_000, 4_000, 96_000),
                ("D", "2022", _DAY, "보통주", 100_000, 4_000, 96_000)],
    )
    assert _treasury(con, "A")[-1] == ("2022", None, None, None, "holding_as_acquired")
    assert _treasury(con, "B") == [("2022", None, None, None, "holding_as_acquired")]
    assert _treasury(con, "C") == [("2022", 4_000.0, 0.0, 0.0, None)]
    assert _treasury(con, "D") == [("2022", 4_000.0, 0.0, 0.0, None)]


def test_신탁이_끝난_다음_해에_기초에_신탁_잔고를_넣었으면_적힌_취득을_그대로_읽는다() -> None:
    """#767 재검토 중 1 — 신탁 줄이 비고 전년 신탁 기말(500)이 있다. A 는 현물 줄 기초가 전년 기말 전체
    (1,500)라 신탁 잔고가 이미 기초에 들어 있고 취득 800 은 실제 매수다(검토 058850 2022). B 는 기초에
    신탁 잔고가 없고 현물 줄 취득 500 이 신탁에서 옮긴 것뿐이라 0 이다(058860 2023) — 옮긴 수량을 빼기
    전 취득이 있으니 거래를 적지 않은 보고서(`flow_missing`)도 아니다."""
    prev = [(_DIRECT, "보통주", 1_000, None, None, None, 1_000), (_TRUST, "보통주", 500, None, None, None, 500)]
    con = _connect([
        _one("A", prev, year="2021", day=date(2022, 3, 10)),
        _one("A", [(_MOVED, "보통주", 1_500, 800, None, None, 2_300)]),
        _one("B", prev, year="2021", day=date(2022, 3, 10)),
        _one("B", [(_DIRECT, "보통주", 1_000, None, None, None, 1_000),
                   (_MOVED, "보통주", None, 500, None, None, 500)]),
    ])
    assert _treasury(con, "A") == [("2021", 0.0, 0.0, 0.0, None), ("2022", 800.0, 0.0, 0.0, None)]
    assert _treasury(con, "B")[-1] == ("2022", 0.0, 0.0, 0.0, None)


def test_계산한_취득이나_처분이_음수면_빈_값이다() -> None:
    """#767 재검토 경 3 — 음수 처분 둘에 같은 크기 양수 처분 하나면 짝 지우기가 음수를 둘 다 지워 처분이
    −50 이 된다. 지금 원장에는 이런 보고서가 없다. 양수 둘에 음수 하나(B)는 50 으로 맞다."""
    con = _connect([
        _one("A", [(_DIRECT, "보통주", 100, None, -50, None, 50),
                   ("기타취득", "보통주", None, None, -50, None, None),
                   (_MOVED, "보통주", None, None, 50, None, None)]),
        _one("B", [(_DIRECT, "보통주", 100, None, 50, None, 50),
                   ("기타취득", "보통주", None, None, 50, None, None),
                   (_MOVED, "보통주", None, None, -50, None, None)]),
    ])
    assert _treasury(con, "A") == [("2022", None, None, None, "negative_flow")]
    assert _treasury(con, "B") == [("2022", 0.0, 50.0, 0.0, None)]


def test_취득_처분_소각이_모두_비었는데_기초와_기말이_다르면_빈_값이다() -> None:
    """N-98 — 0 이 아니라 모름이다. 기초 = 기말이면 규칙 6 대로 0 이다."""
    con = _connect([_one("A", [(_DIRECT, "보통주", 2_544_056, None, None, None, 4_746_271)]),
                    _one("B", [(_DIRECT, "보통주", None, None, None, None, 300)]),
                    _one("C", [(_DIRECT, "보통주", 500, None, None, None, 500)])])
    assert _treasury(con, "A") == [("2022", None, None, None, "flow_missing")]
    assert _treasury(con, "B") == [("2022", None, None, None, "flow_missing")]
    assert _treasury(con, "C") == [("2022", 0.0, 0.0, 0.0, None)]


def test_같은_보고서의_음수_처분과_같은_크기의_양수_처분은_서로_지운다() -> None:
    """N-98 — 신탁 줄 +X 와 현물 줄 −X(검토 035890 2021), 기타취득 줄 −X 와 직접취득 줄 +X(060980 2019)는
    옮겨 적은 것이라 처분이 아니다. 짝이 없는 음수 처분은 규칙 4 대로 크기로 읽는다."""
    con = _connect([
        _one("A", [(_TRUST, "보통주", 5_040_224, None, 5_040_224, None, None),
                   (_MOVED, "보통주", 4_535_335, None, -5_040_224, None, 9_575_559)]),
        _one("B", [("기타취득", "보통주", -66_397, None, -66_397, None, None),
                   (_DIRECT, "보통주", 354_026, 42_992, 66_397, 330_621, None)]),
        _one("C", [(_DIRECT, "보통주", 100, 0, -30, 0, 70)]),
    ])
    assert _treasury(con, "A") == [("2022", 0.0, 0.0, 0.0, None)]
    assert _treasury(con, "B") == [("2022", 42_992.0, 0.0, 330_621.0, None)]
    assert _treasury(con, "C") == [("2022", 0.0, 30.0, 0.0, None)]


def test_기말_합이_자기주식수의_꼭_2배면_같은_물량을_두_줄에_적은_것이라_빈_값이다() -> None:
    """N-98 — 신탁 줄과 현물 줄에 같은 17,014,279주를 적은 보고서(검토 220630 2021)."""
    con = _connect(
        [_one("A", [(_TRUST, "보통주", 11_776_656, 5_237_623, None, None, 17_014_279),
                    (_MOVED, "보통주", None, 17_014_279, None, None, 17_014_279)]),
         _one("B", [(_DIRECT, "보통주", 0, 100, 0, 0, 100)]),
         _one("C", [(_TRUST, "보통주", 100, None, None, None, 100),
                    (_MOVED, "보통주", 100, None, None, None, 100)])],
        shares=[("A", "2022", _DAY, "보통주", 100_000_000, 17_014_279, 82_985_721),
                ("B", "2022", _DAY, "보통주", 1_000, 100, 900),
                ("C", "2022", _DAY, "보통주", 1_000, 100, 900)],
    )
    assert _treasury(con, "A") == [("2022", None, None, None, "double_counted")]
    assert _treasury(con, "B") == [("2022", 100.0, 0.0, 0.0, None)]
    # 거래가 없는 보고서는 2배여도 0 이다(#767 재검토 — 기초 ≠ 기말이면 `flow_missing` 이 따로 막는다)
    assert _treasury(con, "C") == [("2022", 0.0, 0.0, 0.0, None)]


# ── 주식 수 ───────────────────────────────────────────────────────────────────


def test_주식_수는_보통주_줄_하나를_고르고_없으면_옛_해로_돌아가지_않는다() -> None:
    """규칙 1 — 새 보고서에 '비고' 줄만 있으면 빈 값이다(검토 111710)."""
    con = _connect(shares=[
        ("A", "2021", date(2022, 3, 10), "보통주", 900, 90, 810),
        ("A", "2022", _DAY, "보통주", 1_000, 100, 900),
        ("A", "2022", _DAY, "보통주식", 10, 1, 9),
        ("A", "2022", _DAY, "우선주", 5_000, 0, 5_000),
        ("A", "2022", _DAY, "합계", 6_000, 100, 5_900),
        ("A", "2023", date(2024, 3, 10), "비고", None, None, None),
    ])
    assert _shares(con, "A") == [("2021", 900.0, 90.0, 810.0, None),
                                 ("2022", 1_000.0, 100.0, 900.0, None),
                                 ("2023", None, None, None, "no_common_row")]


def test_자기주식수가_비었고_유통이_발행과_같으면_0_이다() -> None:
    """규칙 8 — 유통이 발행과 다르면 자기주식수는 빈 값 그대로다."""
    con = _connect(shares=[("A", "2022", _DAY, "보통주", 1_000, None, 1_000),
                           ("B", "2022", _DAY, "보통주", 1_000, None, 990)])
    assert _shares(con, "A") == [("2022", 1_000.0, 0.0, 1_000.0, None)]
    assert _shares(con, "B") == [("2022", 1_000.0, None, 990.0, None)]


def test_주식_수가_상장주식수의_500배_이상이면_세_칸_모두_빈_값이다() -> None:
    """규칙 10 — 20일 안에 가격 행이 없으면 잣대가 없어 검사하지 않는다."""
    con = _connect(
        shares=[("A", "2022", _DAY, "보통주", 15_680_000_000_000, 0, 15_680_000_000_000),
                ("B", "2022", _DAY, "보통주", 15_680_000_000_000, 0, 15_680_000_000_000),
                ("C", "2022", _DAY, "보통주", 15_680_000, 0, 15_680_000)],
        prices=[("A", date(2023, 3, 9), 15_680_000, 1e12),
                ("B", date(2023, 1, 2), 15_680_000, 1e12),
                ("C", date(2023, 3, 9), 15_680_000, 1e12)],
    )
    assert _shares(con, "A") == [("2022", None, None, None, "unit_mismatch")]
    assert _shares(con, "B") == [("2022", 15_680_000_000_000.0, 0.0, 15_680_000_000_000.0, None)]
    assert _shares(con, "C") == [("2022", 15_680_000.0, 0.0, 15_680_000.0, None)]


# ── 배당 총액 ─────────────────────────────────────────────────────────────────


def test_배당_총액이_비었으면_주당_배당이_없을_때만_0_이다() -> None:
    """규칙 9 — 우선주에만 주당 배당을 적고 총액이 빈 보고서도 빈 값이다."""
    con = _connect(dividend=[
        ("A", "2022", _DAY, "보통주", None, None), ("A", "2022", _DAY, "-", None, None),
        ("B", "2022", _DAY, "보통주", 300, None), ("B", "2022", _DAY, "-", None, None),
        ("C", "2022", _DAY, "우선주", 50, None), ("C", "2022", _DAY, "-", None, 0),
        ("D", "2022", _DAY, "보통주", 300, None), ("D", "2022", _DAY, "-", None, 9_000),
        ("E", "2022", _DAY, "보통주", 300, None),
    ])
    assert _total(con, "A") == [("2022", 0.0, None)]
    assert _total(con, "B") == [("2022", None, "dps_without_total")]
    assert _total(con, "C") == [("2022", None, "dps_without_total")]
    assert _total(con, "D") == [("2022", 9_000.0, None)]
    assert _total(con, "E") == [("2022", None, "no_corp_row")]


def test_주당_배당을_법인_줄에만_적고_총액을_비우면_빈_값이다() -> None:
    """규칙 9 — 종류 '-' 줄의 주당 배당도 「주당 배당이 있다」로 센다."""
    con = _connect(dividend=[
        ("A", "2022", _DAY, "보통주", None, None), ("A", "2022", _DAY, "-", 300, None),
    ])
    assert _total(con, "A") == [("2022", None, "dps_without_total")]


def test_배당_총액을_음수로_적은_보고서는_빈_값이다() -> None:
    """주당순손실 같은 다른 숫자가 총액 칸에 든 보고서가 있어 크기로 읽지 않는다."""
    con = _connect(dividend=[
        ("A", "2022", _DAY, "보통주", None, None), ("A", "2022", _DAY, "-", None, -3_414),
        ("B", "2022", _DAY, "보통주", 213, None), ("B", "2022", _DAY, "-", None, -3_440),
    ])
    assert _total(con, "A") == [("2022", None, "negative")]
    assert _total(con, "B") == [("2022", None, "negative")]


def test_배당_총액이_그날_시가총액보다_크면_빈_값이다() -> None:
    """규칙 11 — 단위를 틀리게 적은 보고서는 고쳐 채우지 않고 비운다."""
    con = _connect(
        dividend=[("A", "2022", _DAY, "-", None, 2_000_000), ("B", "2022", _DAY, "-", None, 500)],
        prices=[("A", date(2023, 3, 9), 100, 1_000_000), ("B", date(2023, 3, 9), 100, 1_000_000)],
    )
    assert _total(con, "A") == [("2022", None, "unit_mismatch")]
    assert _total(con, "B") == [("2022", 500.0, None)]


def test_배당성향이나_수익률이_있는데_총액이_0_이면_빈_값이다() -> None:
    """N-98 — 같은 보고서가 배당을 말한다(검토 900260 2016). 배당 표를 통째로 비운 회사는 가릴 수 없어 0 이다."""
    con = _connect(dividend=[
        ("A", "2022", _DAY, "보통주", None, None, None, 1.90),
        ("A", "2022", _DAY, "-", None, None, 16.0, None),
        ("B", "2022", _DAY, "보통주", None, None, None, 0.88),
        ("B", "2022", _DAY, "-", None, 0, None, None),
        ("C", "2022", _DAY, "보통주", None, None, None, 0),
        ("C", "2022", _DAY, "-", None, None, 0, None),
        ("D", "2022", _DAY, "보통주", None, None, None, None),
        ("D", "2022", _DAY, "-", None, None, 16.0, None),
    ])
    assert _total(con, "A") == [("2022", None, "ratio_without_total")]
    assert _total(con, "B") == [("2022", None, "ratio_without_total")]
    assert _total(con, "C") == [("2022", 0.0, None)]
    assert _total(con, "D") == [("2022", None, "ratio_without_total")]


# ── 보통주 주당 배당 (N-97) ───────────────────────────────────────────────────


def test_주당_배당은_보통주_줄_법인_줄_못_읽는_이름_줄_순으로_읽는다() -> None:
    """① 보통주 줄(둘이면 큰 값) ② 법인 줄 '-' ③ 못 읽는 이름 — '중간' · '분기' 줄 합 + 나머지 최댓값.
    E 는 보통주 줄이 없어 ② 가 ③ 보다 먼저인지 본다(#765 검토 경)."""
    con = _connect(dividend=[
        ("A", "2022", _DAY, "보통주", 300, None), ("A", "2022", _DAY, "보통주(소액주주)", 350, None),
        ("A", "2022", _DAY, "-", 500, 9_000), ("A", "2022", _DAY, "기말배당", 900, None),
        ("B", "2022", _DAY, "-", 500, 9_000), ("B", "2022", _DAY, "우선주", 600, None),
        ("C", "2022", _DAY, "중간배당", 100, None), ("C", "2022", _DAY, "분기배당", 50, None),
        ("C", "2022", _DAY, "기말배당", 300, None), ("C", "2022", _DAY, "대주주", 200, None),
        ("C", "2022", _DAY, "-", None, 9_000),
        ("D", "2022", _DAY, "대주주", 500, None), ("D", "2022", _DAY, "소액주주", 400, None),
        ("D", "2022", _DAY, "-", None, 9_000),
        ("E", "2022", _DAY, "-", 500, 9_000), ("E", "2022", _DAY, "기말배당", 900, None),
    ])
    assert _dps(con, "A") == [("2022", 350.0, None)]
    assert _dps(con, "B") == [("2022", 500.0, None)]
    assert _dps(con, "C") == [("2022", 450.0, None)]
    assert _dps(con, "D") == [("2022", 500.0, None)]
    assert _dps(con, "E") == [("2022", 500.0, None)]


def test_주당_배당은_우선주에만_배당했거나_배당이_없던_해에_0_이고_총액만_있으면_빈_값이다() -> None:
    """④ · ⑥ 보통주는 배당이 없던 해라 0 · ⑤ 주당 값이 어느 줄에도 없는데 총액이 있으면 빈 값."""
    con = _connect(dividend=[
        ("A", "2022", _DAY, "보통주", None, None), ("A", "2022", _DAY, "우선주", 100, None),
        ("A", "2022", _DAY, "-", None, 5_000),
        ("B", "2022", _DAY, "보통주", None, None), ("B", "2022", _DAY, "-", None, None),
        ("C", "2022", _DAY, "보통주", None, None), ("C", "2022", _DAY, "-", None, 9_000),
    ])
    assert _dps(con, "A") == [("2022", 0.0, None)]
    assert _dps(con, "B") == [("2022", 0.0, None)]
    assert _dps(con, "C") == [("2022", None, "total_without_dps")]


def test_주당_배당이_0_인데_배당성향이나_보통주_쪽_수익률이_있으면_빈_값이다() -> None:
    """N-98 고칠 것 5 — 같은 보고서가 배당을 말하는데 주당 배당이 없다. 우선주에만 배당한 해(D)의 배당성향과
    우선주 줄 수익률은 우선주 배당이라 0 그대로고, 종류를 못 읽는 줄(H)의 수익률은 보통주일 수 있어 빈 값이다."""
    con = _connect(dividend=[
        ("A", "2022", _DAY, "보통주", None, None, None, 1.90),
        ("A", "2022", _DAY, "-", None, None, 16.0, None),
        ("B", "2022", _DAY, "보통주", None, None, None, None),
        ("B", "2022", _DAY, "-", None, None, 16.0, None),
        ("C", "2022", _DAY, "보통주", None, None, None, 1.20),
        ("C", "2022", _DAY, "우선주", 100, None, None, 1.50),
        ("C", "2022", _DAY, "-", None, 5_000, 10.0, None),
        ("D", "2022", _DAY, "보통주", None, None, None, 0),
        ("D", "2022", _DAY, "우선주", 100, None, None, 1.50),
        ("D", "2022", _DAY, "-", None, 5_000, 10.0, None),
        ("E", "2022", _DAY, "보통주", None, None, None, 0),
        ("E", "2022", _DAY, "-", None, None, 0, None),
        ("F", "2022", _DAY, "보통주", 300, None, None, 2.0),
        ("F", "2022", _DAY, "-", None, 9_000, 20.0, None),
        ("H", "2022", _DAY, "기말배당", None, None, None, 1.0),
        ("H", "2022", _DAY, "우선주", 100, None, None, 1.50),
        ("H", "2022", _DAY, "-", None, 5_000, 10.0, None),
    ])
    assert _dps(con, "A") == [("2022", None, "ratio_without_dps")]
    assert _dps(con, "B") == [("2022", None, "ratio_without_dps")]
    assert _dps(con, "C") == [("2022", None, "ratio_without_dps")]
    assert _dps(con, "D") == [("2022", 0.0, None)]
    assert _dps(con, "E") == [("2022", 0.0, None)]
    assert _dps(con, "F") == [("2022", 300.0, None)]
    assert _dps(con, "H") == [("2022", None, "ratio_without_dps")]


def test_보통주_배당을_우선주_줄에_적었으면_총액과_보통주_유통주식수로_가려_보통주_값으로_쓴다() -> None:
    """④ 앞 — 총액 ÷ (적힌 배당금 × 같은 해 보통주 유통주식수)가 0.9 ~ 1.1 이면 보통주 배당이다(검토 088350
    2016). 비율이 그 밖이거나 유통주식수 · 총액이 없어 못 내면 ④ 대로 우선주만 배당한 해다."""
    con = _connect(
        dividend=[
            ("A", "2022", _DAY, "보통주", None, None), ("A", "2022", _DAY, "우선주", 80, None),
            ("A", "2022", _DAY, "-", None, 760_000),
            ("B", "2022", _DAY, "우선주", 100, None), ("B", "2022", _DAY, "-", None, 5_000),
            ("C", "2022", _DAY, "우선주", 100, None), ("C", "2022", _DAY, "-", None, 1_000_000),
            ("D", "2022", _DAY, "우선주", 100, None), ("D", "2022", _DAY, "-", None, None),
        ],
        shares=[("A", "2022", _DAY, "보통주", 10_500, 500, 10_000),
                ("B", "2022", _DAY, "보통주", 1_000, 0, 1_000),
                ("D", "2022", _DAY, "보통주", 1_000, 0, 1_000)],
    )
    assert _dps(con, "A") == [("2022", 80.0, None)]
    assert _dps(con, "B") == [("2022", 0.0, None)]
    assert _dps(con, "C") == [("2022", 0.0, None)]
    assert _dps(con, "D") == [("2022", 0.0, None)]


def test_우선주에만_배당했고_총액이_보통주_기준과_2배쯤_다르면_0_이다() -> None:
    """#765 재검토 경 3 — 총액 ÷ (적힌 배당금 × 보통주 유통주식수)가 0.9 ~ 1.1 밖이면 ④ 대로 우선주만
    배당한 해다. 범위를 넓히면 우선주 배당이 보통주 배당으로 나온다."""
    con = _connect(
        dividend=[("E", "2022", _DAY, "우선주", 100, None), ("E", "2022", _DAY, "-", None, 200_000),
                  ("F", "2022", _DAY, "우선주", 100, None), ("F", "2022", _DAY, "-", None, 50_000)],
        shares=[("E", "2022", _DAY, "보통주", 1_000, 0, 1_000),
                ("F", "2022", _DAY, "보통주", 1_000, 0, 1_000)],
    )
    assert _dps(con, "E") == [("2022", 0.0, None)]
    assert _dps(con, "F") == [("2022", 0.0, None)]


def test_주당_배당은_음수가_적혔거나_공개일_종가보다_크면_빈_값이다() -> None:
    """⑦ 단위 · 칸을 틀리게 적은 보고서는 고쳐 채우지 않고 비운다."""
    con = _connect(
        dividend=[
            ("A", "2022", _DAY, "보통주", -100, None), ("A", "2022", _DAY, "-", None, 9_000),
            ("B", "2022", _DAY, "보통주", 2_000, None), ("C", "2022", _DAY, "보통주", 900, None),
        ],
        prices=[("B", date(2023, 3, 9), 100, 100_000), ("C", date(2023, 3, 9), 100, 100_000)],
    )
    assert _dps(con, "A") == [("2022", None, "negative")]
    assert _dps(con, "B") == [("2022", None, "over_price")]
    assert _dps(con, "C") == [("2022", 900.0, None)]


def test_주당_배당은_늦게_낸_옛_연도_보고서가_덮지_않는다() -> None:
    """규칙 1 — 2022 사업보고서 뒤에 낸 2021 보고서는 행을 내지 않는다."""
    con = _connect(dividend=[
        ("A", "2022", _DAY, "보통주", 300, None), ("A", "2021", date(2023, 4, 1), "보통주", 999, None),
    ])
    assert _dps(con, "A") == [("2022", 300.0, None)]


def test_보고서_뒤에_주식_수가_바뀌면_그날부터_새_주식_기준_주당_배당이다() -> None:
    """#765 검토 중 2 — 5:1 분할(2023-06-01) 뒤 A 는 1,000 ÷ 5 이고, 다음 보고서(2024-03-10)부터는 그
    보고서 값을 다시 그 뒤 분할(2024-06-03 월요일, 2:1)로 나눈다. 사건 줄 날짜는 적용일의 직전 거래일
    이라(#765 검토 분할 날) 원천 랙 1세션을 지나 적용일부터 보인다. 병합(B, 계수 0.1)은 곱해진다.
    factor_ok 가 아니거나 계수가 1 인 사건(C — 인적분할처럼 가격만 바뀐 사건)과 사건 없는 법인(D)은
    그대로다. 공개일이 적용일보다 늦은 사건(F — 무상증자 꼴)은 공개일 그대로다. 우선주 티커의 사건(D)은
    보지 않고, 0 은 나눠도 0 이라 줄을 더하지 않는다(G)."""
    con = _connect(
        dividend=[("A", "2022", _DAY, "보통주", 1_000, None),
                  ("A", "2023", date(2024, 3, 10), "보통주", 300, None),
                  ("B", "2022", _DAY, "보통주", 100, None),
                  ("C", "2022", _DAY, "보통주", 500, None),
                  ("D", "2022", _DAY, "보통주", 700, None),
                  ("F", "2022", _DAY, "보통주", 900, None),
                  ("G", "2022", _DAY, "보통주", 0, None)],
        factors=[_f("A", date(2023, 6, 1), 5.0), _f("A", date(2024, 6, 3), 2.0),
                 _f("B", date(2023, 6, 1), 0.1),
                 _f("C", date(2023, 6, 1), 5.0, ok=False), _f("C", date(2023, 7, 3), 1.0),
                 ("F", date(2023, 6, 1), date(2023, 6, 5), 1.5, True), _f("G", date(2023, 6, 1), 2.0)],
    )
    con.execute("INSERT INTO corp_ticker VALUES ('TDP', 'D', false)")
    con.execute("INSERT INTO adj_factor VALUES ('TDP', DATE '2023-06-01', DATE '2023-06-01', 2.0, true, "
                "NULL, NULL)")
    assert _dps_daily(con, "A") == [(_DAY, 1_000.0), (date(2023, 5, 31), 200.0),
                                    (date(2024, 3, 10), 300.0), (date(2024, 5, 31), 150.0)]
    assert _dps_daily(con, "A", as_of=date(2023, 5, 31)) == [(_DAY, 1_000.0)]
    assert _dps_daily(con, "B") == [(_DAY, 100.0), (date(2023, 5, 31), 1_000.0)]
    assert _dps_daily(con, "C") == [(_DAY, 500.0)]
    assert _dps_daily(con, "D") == [(_DAY, 700.0)]
    assert _dps_daily(con, "F") == [(_DAY, 900.0), (date(2023, 6, 5), 600.0)]
    assert _dps_daily(con, "G") == [(_DAY, 0.0)]


def test_원장이_접지_못한_분할도_주당_배당_배수가_있으면_나눈다() -> None:
    """N-110 ⑦ - 보유 수량 축이 배수를 못 정한 분할(factor_ok 아님 · 계수 1)이라도 `dps_share_factor` 가
    있으면 주당 배당은 그 배수로 나눈다. 날짜는 `dps_available_date`(H - 공개가 적용일보다 늦으면 그날).
    옛 뷰는 factor_ok 행만 읽어 1,000 그대로였다."""
    split = date(2023, 6, 1)
    con = _connect(
        dividend=[("A", "2022", _DAY, "보통주", 1_000, None),
                  ("H", "2022", _DAY, "보통주", 1_000, None)],
        factors=[("A", split, date(2023, 6, 2), 1.0, False, 5.0, split),
                 ("H", split, date(2023, 6, 2), 1.0, False, 5.0, date(2023, 6, 7))],
    )
    assert _dps_daily(con, "A") == [(_DAY, 1_000.0), (date(2023, 5, 31), 200.0)]
    assert _dps_daily(con, "H") == [(_DAY, 1_000.0), (date(2023, 5, 31), None),
                                    (date(2023, 6, 7), 200.0)]


def test_주당_배당_배수를_적용일_뒤에_알았으면_그_사이는_빈다() -> None:
    """N-110 경 1(004090 형) - 분할 배수를 적용일(06-01)이 아니라 뒤 주식 수 변화(06-07)로 알았다. 가격은
    적용일부터 새 주식 기준이라, 그 사이 옛 주식 기준 값을 내면 배당수익률이 배수만큼 커진다. 적용일부터
    알게 된 날 전날까지는 share_ratio_unknown 빈 값이고, 알게 된 날부터 나눈 값이다. 0 은 그대로(G).
    옛 뷰는 06-07 전까지 1,600 을 그대로 냈다."""
    split, known = date(2023, 6, 1), date(2023, 6, 7)
    con = _connect(
        dividend=[("A", "2022", _DAY, "보통주", 1_600, None),
                  ("G", "2022", _DAY, "보통주", 0, None)],
        factors=[("A", split, date(2023, 6, 2), 1.0, False, 20.0, known),
                 ("G", split, date(2023, 6, 2), 1.0, False, 20.0, known)],
    )
    assert _dps_daily(con, "A") == [(_DAY, 1_600.0), (date(2023, 5, 31), None), (known, 80.0)]
    assert _dps_daily(con, "A", as_of=date(2023, 6, 5)) == [(_DAY, 1_600.0),
                                                            (date(2023, 5, 31), None)]
    reason = con.execute("SELECT dps_blank_reason FROM v_dividend_dps(?) WHERE corp_code = 'A' "
                         "AND available_date = DATE '2023-05-31'", [_LAST]).fetchone()
    assert reason == ("share_ratio_unknown",)
    assert _dps_daily(con, "G") == [(_DAY, 0.0)]


def test_배수를_못_정한_분할_뒤는_다음_보고서까지_주당_배당이_빈다() -> None:
    """N-110 - `dps_available_date` 만 있고 배수가 빈 행(분할 · 병합인데 배수를 못 정함) 뒤로는 다음
    사업보고서가 보일 때까지 빈 값이고 사유는 share_ratio_unknown 이다. 다음 보고서(2024-03-10)는 새
    주식 기준이라 그대로 보인다. 그 뒤 정한 분할(2024-06-03)은 새 보고서 값만 나눈다. 0 은 나눠도 0
    이라 비우지 않는다(G). 옛 뷰는 이 행을 몰라 옛 주식 기준 1,000 을 그대로 냈다."""
    split = date(2023, 6, 1)
    con = _connect(
        dividend=[("A", "2022", _DAY, "보통주", 1_000, None),
                  ("A", "2023", date(2024, 3, 10), "보통주", 300, None),
                  ("G", "2022", _DAY, "보통주", 0, None)],
        factors=[("A", split, date(2023, 6, 2), 1.0, False, None, split),
                 _f("A", date(2024, 6, 3), 2.0),
                 ("G", split, date(2023, 6, 2), 1.0, False, None, split)],
    )
    assert _dps_daily(con, "A") == [(_DAY, 1_000.0), (date(2023, 5, 31), None),
                                    (date(2024, 3, 10), 300.0), (date(2024, 5, 31), 150.0)]
    reason = con.execute("SELECT dps_blank_reason FROM v_dividend_dps(?) WHERE corp_code = 'A' "
                         "AND available_date = DATE '2023-05-31'", [_LAST]).fetchone()
    assert reason == ("share_ratio_unknown",)
    assert _dps_daily(con, "G") == [(_DAY, 0.0)]


def test_분할_날_줄은_적용일의_직전_거래일에_내고_같은_날짜면_새_기준_한_줄만_남긴다() -> None:
    """#765 검토 분할 날 — 사건 줄 날짜는 적용일의 직전 거래일(달력 `trading_calendar`)이다.
    P1 보고서를 분할 직전 거래일에 냈다 → 그 날짜에 새 기준 한 줄. P2 보고서를 토요일에 냈고 다음 거래일
    (월요일)이 분할 날 → 앞 보고서는 금요일에 새 기준, 그 보고서는 접수일에 새 기준 한 줄(접수일 앞으로
    당기지 않는다). P3 다음 보고서를 분할 날에 냈다 → 앞 보고서가 직전 거래일에 새 기준. P4 다음 보고서를
    분할 직전 거래일에 냈다 → 그 보고서가 새 기준 한 줄. P5 월요일 적용 → 금요일. P6 휴장(06-06) 다음 날
    적용 → 휴장 전 거래일. P7 이어진 두 거래일의 사건 → 날마다 그때까지 곱한 값."""
    split, monday, after_holiday = date(2023, 6, 1), date(2023, 6, 5), date(2023, 6, 7)
    con = _connect(
        dividend=[("P1", "2022", date(2023, 5, 31), "보통주", 1_000, None),
                  ("P2", "2021", _DAY, "보통주", 800, None),
                  ("P2", "2022", date(2023, 6, 3), "보통주", 1_000, None),
                  ("P3", "2021", _DAY, "보통주", 1_000, None),
                  ("P3", "2022", split, "보통주", 600, None),
                  ("P4", "2021", _DAY, "보통주", 1_000, None),
                  ("P4", "2022", date(2023, 5, 31), "보통주", 600, None),
                  ("P5", "2022", _DAY, "보통주", 1_000, None),
                  ("P6", "2022", _DAY, "보통주", 1_000, None),
                  ("P7", "2022", _DAY, "보통주", 1_000, None)],
        factors=[_f("P1", split, 2.0), _f("P2", monday, 2.0), _f("P3", split, 2.0),
                 _f("P4", split, 2.0), _f("P5", monday, 2.0), _f("P6", after_holiday, 2.0),
                 _f("P7", split, 2.0), _f("P7", date(2023, 6, 2), 5.0)],
    )
    assert _dps_daily(con, "P1") == [(date(2023, 5, 31), 500.0)]
    assert _dps_daily(con, "P2") == [(_DAY, 800.0), (date(2023, 6, 2), 400.0), (date(2023, 6, 3), 500.0)]
    assert _dps_daily(con, "P3") == [(_DAY, 1_000.0), (date(2023, 5, 31), 500.0), (split, 300.0)]
    assert _dps_daily(con, "P4") == [(_DAY, 1_000.0), (date(2023, 5, 31), 300.0)]
    assert _dps_daily(con, "P5") == [(_DAY, 1_000.0), (date(2023, 6, 2), 500.0)]
    assert _dps_daily(con, "P6") == [(_DAY, 1_000.0), (monday, 500.0)]
    assert _dps_daily(con, "P7") == [(_DAY, 1_000.0), (date(2023, 5, 31), 500.0), (split, 100.0)]


def test_적용일_전_as_of_로_부르면_분할_날_줄이_없다() -> None:
    """#765 검토 분할 날 — 사건 줄은 적용일이 `as_of` 이하일 때만 낸다. 직전 거래일(금요일)에 부르면
    그 날짜의 사건 줄이 없고 보고서 줄(옛 기준)만 있다."""
    con = _connect(dividend=[("A", "2022", date(2023, 6, 2), "보통주", 1_000, None)],
                   factors=[_f("A", date(2023, 6, 5), 2.0)])
    assert _dps_daily(con, "A", as_of=date(2023, 6, 2)) == [(date(2023, 6, 2), 1_000.0)]
    assert _dps_daily(con, "A", as_of=date(2023, 6, 5)) == [(date(2023, 6, 2), 500.0)]


def test_보고서_둘_뒤에_분할이_오면_나중_보고서_값만_나눈다() -> None:
    """#765 재검토 경 3 — 사건 줄은 다음 보고서 전의 분할만 낸다. 나중 보고서가 배당이 없던 해(B)면
    분할 뒤에도 0 이고 앞 보고서 값(800)이 되살아나지 않는다."""
    split, before = date(2023, 6, 1), date(2022, 3, 10)
    con = _connect(
        dividend=[("A", "2021", before, "보통주", 800, None), ("A", "2022", _DAY, "보통주", 1_000, None),
                  ("B", "2021", before, "보통주", 800, None), ("B", "2022", _DAY, "보통주", 0, None)],
        factors=[_f("A", split, 2.0), _f("B", split, 2.0)],
    )
    assert _dps_daily(con, "A") == [(before, 800.0), (_DAY, 1_000.0), (date(2023, 5, 31), 500.0)]
    assert _dps_daily(con, "B") == [(before, 800.0), (_DAY, 0.0)]


def test_결산일과_공개일_사이에_주식_수가_바뀌면_보고서_값부터_공개일_주식_기준이다() -> None:
    """#765 검토 중 2 — 적힌 주당 배당은 결산일 주식 기준이다(11-27 사본에서 결산일과 접수일 사이에
    분할한 보고서 대부분이 그렇다). 결산일 전 분할(2022-12-01)은 이미 반영된 값이라 나누지 않는다.
    종가 초과(⑦)도 맞춘 값으로 본다 — E 의 1,500 은 2:1 분할 뒤 750 이라 공개일 종가 1,000 보다 작다."""
    con = _connect(
        dividend=[("A", "2022", _DAY, "보통주", 500, None), ("E", "2022", _DAY, "보통주", 1_500, None)],
        prices=[("E", date(2023, 3, 9), 100, 100_000)],
        factors=[_f("A", date(2022, 12, 1), 5.0), _f("A", date(2023, 2, 1), 2.0),
                 _f("E", date(2023, 2, 1), 2.0)],
    )
    assert _dps(con, "A") == [("2022", 250.0, None)]
    assert _dps_daily(con, "A") == [(_DAY, 250.0)]
    assert _dps(con, "E") == [("2022", 750.0, None)]


def test_결산일과_공개일_사이_분할을_이미_새_주식_기준으로_적었으면_총액으로_가려_나누지_않는다() -> None:
    """#765 재검토 경 1 — 계수가 1.5 이상이거나 1/1.5 이하이고 총액 ÷ (적힌 값 × 결산일 보통주
    상장주식수 × 계수)가 0.9 ~ 1.1 이면 회사가 이미 새 기준으로 적은 것이라 나누지 않는다(N 분할 · M 병합).
    접수일 상장주식수로 보면 N 도 옛 기준으로 보인다. 옛 기준(O), 작은 무상증자에 우선주 배당이 총액의
    30% 쯤 섞여 비율이 1.04 인 보고서(S, 계수 1.25), 총액(T) · 상장주식수(U)가 없는 보고서는 지금처럼
    나눈다."""
    split, stlm_day, day_before = date(2023, 2, 1), date(2022, 12, 29), date(2023, 3, 9)
    con = _connect(
        dividend=[("N", "2022", _DAY, "보통주", 200, None), ("N", "2022", _DAY, "-", None, 1_000_000),
                  ("M", "2022", _DAY, "보통주", 1_000, None), ("M", "2022", _DAY, "-", None, 1_000_000),
                  ("O", "2022", _DAY, "보통주", 1_000, None), ("O", "2022", _DAY, "-", None, 1_000_000),
                  ("S", "2022", _DAY, "보통주", 1_000, None), ("S", "2022", _DAY, "우선주", 300, None),
                  ("S", "2022", _DAY, "-", None, 1_300_000),
                  ("T", "2022", _DAY, "보통주", 200, None),
                  ("U", "2022", _DAY, "보통주", 200, None), ("U", "2022", _DAY, "-", None, 1_000_000)],
        prices=[("N", stlm_day, 1_000, 10_000_000), ("N", day_before, 5_000, 10_000_000),
                ("M", stlm_day, 5_000, 10_000_000), ("M", day_before, 1_000, 10_000_000),
                ("O", stlm_day, 1_000, 10_000_000), ("O", day_before, 5_000, 10_000_000),
                ("S", stlm_day, 1_000, 10_000_000), ("S", day_before, 1_250, 10_000_000),
                ("T", stlm_day, 1_000, 10_000_000), ("T", day_before, 5_000, 10_000_000)],
        factors=[_f("N", split, 5.0), _f("M", split, 0.2), _f("O", split, 5.0), _f("S", split, 1.25),
                 _f("T", split, 5.0), _f("U", split, 5.0)],
    )
    assert _dps(con, "N") == [("2022", 200.0, None)]
    assert _dps(con, "M") == [("2022", 1_000.0, None)]
    assert _dps(con, "O") == [("2022", 200.0, None)]
    assert _dps(con, "S") == [("2022", 800.0, None)]
    assert _dps(con, "T") == [("2022", 40.0, None)]
    assert _dps(con, "U") == [("2022", 40.0, None)]
