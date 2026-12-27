"""`v_credit_balance` — 무상증자 척도 창의 신용잔고를 결측으로 가린다 (#249).

무상증자에서 원천(KIS) 신용잔고 주식수는 권리락일부터 옛 단위(권리락 전 융자)와 새 단위(권리락 뒤
융자)가 섞이고, 상장주식수는 신주 상장일에야 바뀐다. 그래서 잔고 ÷ 상장주식수가 그 사이 부풀었다가
상장일에 꺾인다. 척도를 되돌릴 계수가 없으므로 뷰가 권리락일부터 `BONUS_SCALE_WINDOW_SESSIONS`
세션의 잔고를 결측으로 낸다. 가림 판단은 공시 접수일 **다음** 행부터만 쓴다(PIT) — 공시 전에는
가릴 근거가 없다.

분할 · 병합 · 감자는 원천 잔고가 적용일 전부터 새 단위로 오는데 상장주식수는 적용일에 바뀌어, KRX 기준가로
정한 적용일 앞 `SPLIT_SCALE_WINDOW_SESSIONS` 세션을 가린다(N-126). 가림 표시 열은 두 창을 합친 `scale_window`
하나다.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta

import duckdb
from equity import views

_K = views.BONUS_SCALE_WINDOW_SESSIONS
_S = views.SPLIT_SCALE_WINDOW_SESSIONS
_SESSIONS = tuple(
    d for d in (date(2022, 1, 3) + timedelta(days=n) for n in range(120)) if d.weekday() < 5)
_EX = 10  # 권리락일의 세션 index
_LAST = _SESSIONS[-1]


def _connect(events: list[tuple[str, str, date, date]],
             cells: dict[tuple[str, date], tuple[int | None, str]],
             factors: Sequence[tuple[str, str, date, str]] = ()) -> duckdb.DuckDBPyConnection:
    """`events` 는 (ticker, event_type, 권리락일, 공시일), `factors` 는 adj_factor 의 (ticker, event_type,
    적용일, apply_basis). 잔고는 전 세션 measured 1,000 + index 이고 `cells` 가 (ticker, date) 별로
    (값, fill_kind.kind) 를 덮는다."""
    con = duckdb.connect()
    con.execute("CREATE TEMP TABLE trading_calendar (date DATE)")
    con.executemany("INSERT INTO trading_calendar VALUES (?)", [(d,) for d in _SESSIONS])
    con.execute("CREATE TEMP TABLE corp_event (ticker VARCHAR, event_type VARCHAR, "
                "effective_date DATE, available_date DATE)")
    if events:
        con.executemany("INSERT INTO corp_event VALUES (?, ?, ?, ?)", events)
    # adj_factor 만 읽는 다른 매크로(`v_unfolded_event`)도 함께 깔리므로 그 매크로가 읽는 열을 둔다. 끝의 두 열은
    # 그 매크로가 #790(N-122) · #794(N-127) 뒤에 읽는 열이다 - 없으면 그 둘과 합친 뒤 이 시험이 깨진다
    con.execute("CREATE TEMP TABLE adj_factor (ticker VARCHAR, event_type VARCHAR, apply_date DATE, "
                "apply_basis VARCHAR, factor_ok BOOLEAN, available_date DATE, factor_source VARCHAR, "
                "shares_received_basis VARCHAR, rights_offering_basis VARCHAR)")
    if factors:
        con.executemany("INSERT INTO adj_factor VALUES (?, ?, ?, ?, TRUE, ?, 'mktcap_neutral', NULL, NULL)",
                        [(*f, f[2]) for f in factors])
    con.execute("CREATE TEMP TABLE credit_daily (date DATE, ticker VARCHAR, "
                "whol_loan_rmnd_stcn_shr DECIMAL(10,0), "
                "fill_kind STRUCT(kind VARCHAR, evidence VARCHAR), available_date DATE, "
                "available_basis VARCHAR)")
    rows = []
    for ticker in sorted({e[0] for e in events} | {key[0] for key in cells} | {f[0] for f in factors}):
        for i, d in enumerate(_SESSIONS):
            value, kind = cells.get((ticker, d), (1_000 + i, "measured"))
            rows.append((d, ticker, value, kind, d))
    con.executemany("INSERT INTO credit_daily SELECT ?, ?, ?, "
                    "struct_pack(kind := ?, evidence := 'unit_ok'), ?, 'default'", rows)
    made = views.install_temp_macros(
        con, {"credit_daily": "credit_daily", "corp_event": "corp_event", "adj_factor": "adj_factor",
              "trading_calendar": "trading_calendar"})
    assert "v_credit_balance" in made
    return con


def _rows(con: duckdb.DuckDBPyConnection, ticker: str, as_of: date = _LAST
          ) -> dict[date, tuple[object, ...]]:
    """date → (잔고, fill_kind.kind, fill_kind.evidence, scale_window). 가림 표시 열은
    선언(`views.MASK_COLUMNS`)으로 읽어 뷰가 그 열을 실제로 내는지도 본다."""
    mask = views.MASK_COLUMNS["v_credit_balance"]
    return {r[0]: r[1:] for r in con.execute(
        f"SELECT date, whol_loan_rmnd_stcn_shr, fill_kind.kind, fill_kind.evidence, {mask} "
        "FROM v_credit_balance(?) WHERE ticker = ? ORDER BY date", [as_of, ticker]).fetchall()}


def _masked(rows: dict[date, tuple[object, ...]]) -> list[date]:
    return [d for d, (_, _, _, window) in rows.items() if window]


def test_권리락일부터_창_길이만큼_잔고를_가리고_창_밖은_값을_둔다() -> None:
    con = _connect([("A", "bonus", _SESSIONS[_EX], _SESSIONS[0])], {})
    rows = _rows(con, "A")
    window = _SESSIONS[_EX:_EX + _K]
    assert _masked(rows) == list(window)  # 거래일로 센다 — 주말은 창 길이에 들지 않는다
    for d in window:
        # 값만 지우고 수집 로그 사실(evidence)은 둔다 — 잔고 이상 격리 셀과 같은 어휘다
        assert rows[d][:3] == (None, "empty_response", "unit_ok"), d
    for i in (_EX - 1, _EX + _K):
        assert rows[_SESSIONS[i]] == (1_000 + i, "measured", "unit_ok", False), i


def test_공시_전_세션은_가리지_않는다() -> None:
    """권리락일 뒤에 공시된 사건(정기보고서 회고·정정본)은 공시 다음 행부터만 가린다."""
    filed = _EX + 3
    con = _connect([("B", "bonus", _SESSIONS[_EX], _SESSIONS[filed])], {})
    rows = _rows(con, "B")
    assert _masked(rows) == list(_SESSIONS[filed + 1:_EX + _K])
    for i in range(_EX, filed + 1):  # 공시일 당일도 아직 쓸 수 없다(접수 시각 미제공)
        assert rows[_SESSIONS[i]][0] == 1_000 + i


def test_무상증자가_아닌_사건과_원래_값이_없던_셀은_그대로다() -> None:
    inside = _SESSIONS[_EX + 1]
    con = _connect([("C", "split", _SESSIONS[_EX], _SESSIONS[0]),
                    ("D", "bonus", _SESSIONS[_EX], _SESSIONS[0])],
                   {("D", inside): (None, "not_collected")})
    assert _masked(_rows(con, "C")) == []
    # 값이 원래 없던 셀은 결측 사유를 바꾸지 않는다 — '안 물어봤다' 를 '물었는데 없다' 로 덮지
    # 않는다
    assert _rows(con, "D")[inside] == (None, "not_collected", "unit_ok", True)


def test_as_of_는_행만_자르고_가림은_바꾸지_않는다() -> None:
    con = _connect([("A", "bonus", _SESSIONS[_EX], _SESSIONS[0])], {})
    cut = _SESSIONS[_EX + 5]
    early = _rows(con, "A", cut)
    assert max(early) == cut
    assert early == {d: v for d, v in _rows(con, "A").items() if d <= cut}


def test_분할_병합_감자는_기준가로_정한_적용일_앞_창만_가린다() -> None:
    """KRX 기준가로 정한 적용일 앞 `SPLIT_SCALE_WINDOW_SESSIONS` 세션을 가리고, 적용일과 그 뒤 · 창 앞은
    둔다. 무상증자 창 표시(`bonus_window`)는 서지 않는다(N-126)."""
    apply = _EX + 20
    factors = [(t, kind, _SESSIONS[apply], "krx_base_price")
               for t, kind in (("S", "split"), ("R", "reverse_split"), ("K", "capred"))]
    con = _connect([], {}, factors)
    window = list(_SESSIONS[apply - _S:apply])
    for t in ("S", "R", "K"):
        rows = _rows(con, t)
        assert _masked(rows) == window, t
        for d in window:
            assert rows[d][:3] == (None, "empty_response", "unit_ok"), (t, d)
        for i in (apply - _S - 1, apply):
            assert rows[_SESSIONS[i]] == (1_000 + i, "measured", "unit_ok", False), (t, i)
    bonus = con.execute("SELECT count(*) FILTER (WHERE bonus_window) FROM v_credit_balance(?)",
                        [_LAST]).fetchone()
    assert bonus == (0,)


def test_계수가_격리된_분할도_적용일_앞_창을_가린다() -> None:
    """KRX 기준가는 바뀌었는데 주식수 비와 맞지 않아 계수가 격리된 사건(`factor_ok` 거짓 ·
    krx_base_inconsistent)도 적용일에 단위가 바뀌므로 가린다(N-126 리뷰)."""
    apply = _EX + 20
    con = _connect([], {}, [("S", "split", _SESSIONS[apply], "krx_base_price")])
    con.execute("UPDATE adj_factor SET factor_ok = FALSE, factor_source = 'krx_base_inconsistent'")
    assert _masked(_rows(con, "S")) == list(_SESSIONS[apply - _S:apply])


def test_명목일로_정한_적용일과_다른_유형의_계수는_가리지_않는다() -> None:
    apply = _SESSIONS[_EX + 20]
    con = _connect([], {}, [("N", "split", apply, "nominal"), ("U", "unknown_krx", apply, "krx_base_price"),
                            ("B", "bonus", apply, "krx_base_price")])
    for t in ("N", "U", "B"):
        assert _masked(_rows(con, t)) == [], t


def test_무상증자_창과_분할_창이_겹쳐도_한_번만_가리고_둘_다_표시한다() -> None:
    apply = _EX + 3
    con = _connect([("A", "bonus", _SESSIONS[_EX], _SESSIONS[0])], {},
                   [("A", "split", _SESSIONS[apply], "krx_base_price")])
    rows = _rows(con, "A")
    assert _masked(rows) == list(_SESSIONS[apply - _S:_EX + _K])
