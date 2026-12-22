"""`v_short_merged` — 폐지 종목의 공매도 · 대차 빈칸을 KIS 값으로 채운다 (N-105).

키움은 폐지 종목의 공매도 · 대차를 주지 않아 그 칸이 비어 있었고, KIS 로 받은 값은 같은 표의 다른 열에 있다.
뷰가 행마다 원천 하나를 고르고 어느 쪽인지 `short_src` · `lending_src` 로 남긴다. 키움이 답한 칸은 바뀌지 않는다.
"""
from __future__ import annotations

from datetime import date

import duckdb
import pytest
from equity import views

D1, D2 = date(2024, 1, 2), date(2024, 1, 3)
_COLUMNS = ("ticker", "date", "kw_vol", "kw_val", "kw_kind", "kis_vol", "kis_val", "kis_kind",
            "kw_lend", "kw_lend_kind", "kis_lend", "kis_lend_kind")


def _connect(*rows: dict[str, object]) -> duckdb.DuckDBPyConnection:
    """값은 적은 칸만 준다 — 나머지는 값 NULL · `not_collected`."""
    con = duckdb.connect()
    con.execute("""CREATE TEMP TABLE short_daily (
        date DATE, ticker VARCHAR,
        short_volume_kiwoom_shr DECIMAL(10,0), short_value_kiwoom_krw DECIMAL(15,0),
        short_volume_kis_shr DECIMAL(12,0), short_value_kis_krw DECIMAL(18,0),
        lending_balance_kiwoom_shr DECIMAL(12,0), lending_balance_kis_shr DECIMAL(13,0),
        fill_kind_short_kiwoom STRUCT(kind VARCHAR, evidence VARCHAR),
        fill_kind_short_kis STRUCT(kind VARCHAR, evidence VARCHAR),
        fill_kind_lending_kiwoom STRUCT(kind VARCHAR, evidence VARCHAR),
        fill_kind_loan_kis STRUCT(kind VARCHAR, evidence VARCHAR),
        available_date DATE, available_basis VARCHAR)""")
    for given in rows:
        assert set(given) <= set(_COLUMNS), given
        r = {c: given.get(c, "not_collected" if c.endswith("kind") else None) for c in _COLUMNS}
        con.execute("""INSERT INTO short_daily SELECT $date, $ticker, $kw_vol, $kw_val, $kis_vol,
            $kis_val, $kw_lend, $kis_lend, {'kind': $kw_kind, 'evidence': 'none'},
            {'kind': $kis_kind, 'evidence': 'none'}, {'kind': $kw_lend_kind, 'evidence': 'none'},
            {'kind': $kis_lend_kind, 'evidence': 'none'}, $date, 'default'""", r)
    assert "v_short_merged" in views.install_temp_macros(con, {"short_daily": "short_daily"})
    return con


def _short(con: duckdb.DuckDBPyConnection) -> tuple[object, ...]:
    (row,) = con.execute("SELECT short_volume_shr, short_value_krw, fill_kind_short.kind, short_src "
                         "FROM v_short_merged(?)", [D2]).fetchall()
    return row


def _lending(con: duckdb.DuckDBPyConnection) -> tuple[object, ...]:
    (row,) = con.execute("SELECT lending_balance_shr, fill_kind_lending.kind, lending_src "
                         "FROM v_short_merged(?)", [D2]).fetchall()
    return row


@pytest.mark.parametrize("missing", ["not_collected", "empty_response"])
def test_키움이_비고_KIS_가_있으면_KIS_공매도를_쓴다(missing: str) -> None:
    con = _connect({"ticker": "A", "date": D1, "kw_kind": missing,
                    "kis_vol": 7, "kis_val": 700, "kis_kind": "measured"})
    assert _short(con) == (7, 700, "measured", "kis")


def test_KIS_가_준_0은_0이다() -> None:
    con = _connect({"ticker": "A", "date": D1, "kis_vol": 0, "kis_val": 0, "kis_kind": "measured"})
    assert _short(con) == (0, 0, "measured", "kis")


def test_키움_값이_있으면_KIS_가_있어도_키움이다() -> None:
    con = _connect({"ticker": "A", "date": D1, "kw_vol": 3, "kw_val": 300, "kw_kind": "measured",
                    "kis_vol": 7, "kis_val": 700, "kis_kind": "measured",
                    "kw_lend": 5, "kw_lend_kind": "measured",
                    "kis_lend": 9, "kis_lend_kind": "measured"})
    assert _short(con) == (3, 300, "measured", "kiwoom")
    assert _lending(con) == (5, "measured", "kiwoom")


def test_키움이_생략이면_KIS_가_있어도_생략이다() -> None:
    """생략은 그날 공매도가 없었다는 키움의 답이다 — 어댑터가 0 으로 낸다."""
    con = _connect({"ticker": "A", "date": D1, "kw_kind": "src_omitted",
                    "kis_vol": 7, "kis_val": 700, "kis_kind": "measured"})
    assert _short(con) == (None, None, "src_omitted", "kiwoom")


def test_대차는_키움이_생략이어도_KIS_값을_쓴다() -> None:
    """대차의 생략은 0 이라는 규약이 없다 — 화면에서 빈칸이던 칸이라 KIS 값이 채운다."""
    con = _connect({"ticker": "A", "date": D1, "kw_lend_kind": "src_omitted",
                    "kis_lend": 9, "kis_lend_kind": "measured"})
    assert _lending(con) == (9, "measured", "kis")


@pytest.mark.parametrize("kis", ["src_omitted", "empty_response", "not_collected"])
def test_둘_다_값이_없으면_키움의_사유를_그대로_두고_출처는_비운다(kis: str) -> None:
    """KIS 의 생략은 0 이라는 규약이 없다. 사유를 옮기면 어댑터가 0 으로 읽는다."""
    con = _connect({"ticker": "A", "date": D1, "kis_kind": kis, "kis_lend_kind": kis})
    assert _short(con) == (None, None, "not_collected", None)
    assert _lending(con) == (None, "not_collected", None)


def test_as_of_뒤의_행은_내지_않는다() -> None:
    con = _connect({"ticker": "A", "date": D1}, {"ticker": "A", "date": D2})
    assert con.execute("SELECT date FROM v_short_merged(?)", [D1]).fetchall() == [(D1,)]


def test_KIS_가_앞날_값을_되풀이한_2010년_아홉_거래일은_공매도만_비운다() -> None:
    """2010-05-24 ~ 06-04. 0 도 되풀이된 0 일 수 있어 함께 비운다. 앞뒤 거래일과 키움 값은 그대로다."""
    before, first, last, after = (date(2010, 5, 20), date(2010, 5, 24), date(2010, 6, 4),
                                  date(2010, 6, 7))
    kis = [{"ticker": "A", "date": d, "kis_vol": v, "kis_val": v * 100, "kis_kind": "measured",
            "kis_lend": 9, "kis_lend_kind": "measured"}
           for d, v in ((before, 7), (first, 7), (last, 0), (after, 0))]
    kiwoom = [{"ticker": "B", "date": d, "kw_vol": 3, "kw_val": 300, "kw_kind": "measured"}
              for d in (first, last)]
    con = _connect(*kis, *kiwoom)
    rows = con.execute("SELECT ticker, date, short_volume_shr, short_value_krw, fill_kind_short.kind, "
                       "short_src, lending_src FROM v_short_merged(?) ORDER BY ALL", [D2]).fetchall()
    assert rows == [
        ("A", before, 7, 700, "measured", "kis", "kis"),
        ("A", first, None, None, "not_collected", None, "kis"),
        ("A", last, None, None, "not_collected", None, "kis"),
        ("A", after, 0, 0, "measured", "kis", "kis"),
        ("B", first, 3, 300, "measured", "kiwoom", None),
        ("B", last, 3, 300, "measured", "kiwoom", None)]
