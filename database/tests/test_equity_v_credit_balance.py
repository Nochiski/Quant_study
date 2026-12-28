"""`v_credit_balance` — 무상증자 척도 창의 신용잔고를 결측으로 가린다 (#249).

무상증자에서 원천(KIS) 신용잔고 주식수는 권리락일부터 옛 단위(권리락 전 융자)와 새 단위(권리락 뒤
융자)가 섞이고, 상장주식수는 신주 상장일에야 바뀐다. 그래서 잔고 ÷ 상장주식수가 그 사이 부풀었다가
상장일에 꺾인다. 척도를 되돌릴 계수가 없으므로 뷰가 권리락일부터 `BONUS_SCALE_WINDOW_SESSIONS`
세션의 잔고를 결측으로 낸다. 가림 판단은 공시 접수일 **다음** 행부터만 쓴다(PIT) — 공시 전에는
가릴 근거가 없다.

분할 · 병합 · 감자는 원천 잔고가 거래정지 동안 새 단위로 오는데 상장주식수는 적용일에 바뀐다. 그날 보이는
것만으로 가린다(N-126, 협업자 검토 12-28): 정지 구간 안에서 0 이 아닌 잔고가 바로 앞 값의
`HALT_CREDIT_JUMP_RATIO` 배를 넘거나 1/그 배 아래로 뛴 날부터 그 정지 구간 끝까지. 가림 표시 열은 두 창을 합친
`scale_window` 하나다.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta

import duckdb
from equity import views

_K = views.BONUS_SCALE_WINDOW_SESSIONS
_J = views.HALT_CREDIT_JUMP_RATIO
_SESSIONS = tuple(
    d for d in (date(2022, 1, 3) + timedelta(days=n) for n in range(120)) if d.weekday() < 5)
_EX = 10  # 권리락일의 세션 index
_LAST = _SESSIONS[-1]


def _connect(events: list[tuple[str, str, date, date]],
             cells: Mapping[tuple[str, date], tuple[int | None, str]],
             factors: Sequence[tuple[str, str, date, str]] = (),
             halted: Sequence[tuple[str, date]] = (),
             sessions: Sequence[date] = _SESSIONS) -> duckdb.DuckDBPyConnection:
    """`events` 는 (ticker, event_type, 권리락일, 공시일), `factors` 는 adj_factor 의 (ticker, event_type,
    적용일, apply_basis), `halted` 는 거래정지(참고가 행) (ticker, date). 잔고는 전 세션 measured
    1,000 + index 이고 `cells` 가 (ticker, date) 별로 (값, fill_kind.kind) 를 덮는다. `sessions` 를 줄이면
    그날까지만 지은 원장이다(달력 · 가격 · 잔고 모두)."""
    con = duckdb.connect()
    con.execute("CREATE TEMP TABLE trading_calendar (date DATE)")
    con.executemany("INSERT INTO trading_calendar VALUES (?)", [(d,) for d in sessions])
    con.execute("CREATE TEMP TABLE corp_event (ticker VARCHAR, event_type VARCHAR, "
                "effective_date DATE, available_date DATE)")
    if events:
        con.executemany("INSERT INTO corp_event VALUES (?, ?, ?, ?)", events)
    # 이 뷰는 adj_factor 를 읽지 않는다(협업자 검토 12-28). 표는 '다시 지은 원장에는 뒤에 선 적용일 계수가
    # 있다' 를 흉내 내는 시험(옛 뷰가 그 계수로 가렸다)을 위해 둔다. 끝의 두 열은 #790 · #794 가 더하는 열이다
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
    tickers = sorted({e[0] for e in events} | {key[0] for key in cells} | {f[0] for f in factors}
                     | {h[0] for h in halted})
    for ticker in tickers:
        for i, d in enumerate(sessions):
            value, kind = cells.get((ticker, d), (1_000 + i, "measured"))
            rows.append((d, ticker, value, kind, d))
    con.executemany("INSERT INTO credit_daily SELECT ?, ?, ?, "
                    "struct_pack(kind := ?, evidence := 'unit_ok'), ?, 'default'", rows)
    con.execute("CREATE TEMP TABLE price_daily (ticker VARCHAR, date DATE, price_kind VARCHAR)")
    stop = set(halted)
    con.executemany("INSERT INTO price_daily VALUES (?, ?, ?)",
                    [(t, d, "reference" if (t, d) in stop else "trade")
                     for t in tickers for d in sessions])
    made = views.install_temp_macros(
        con, {"credit_daily": "credit_daily", "corp_event": "corp_event", "adj_factor": "adj_factor",
              "trading_calendar": "trading_calendar", "price_daily": "price_daily"},
        names=("v_credit_balance",))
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


_H0, _H1 = _EX + 20, _EX + 30  # 정지 구간(세션 index, 끝 포함)


def _halt(ticker: str, first: int = _H0, last: int = _H1) -> list[tuple[str, date]]:
    return [(ticker, _SESSIONS[i]) for i in range(first, last + 1)]


def test_정지_중_잔고가_뛰면_그날부터_정지가_풀릴_때까지_가린다() -> None:
    """분할(잔고 ×5)과 병합(잔고 ÷10)이 정지 중 원천 단위로 먼저 오면, 뛴 날(정지 4번째 날)부터 정지 구간
    끝까지 가린다. 정지 첫날 · 뛰기 전 정지 날과 정지가 풀린 거래일(적용일)은 값을 둔다. 무상증자 창 표시는
    서지 않는다(N-126)."""
    jump = _H0 + 3
    cells = {}
    for t, scale in (("S", 5.0), ("R", 0.1)):
        cells |= {(t, _SESSIONS[i]): (round((1_000 + i) * scale), "measured")
                  for i in range(jump, len(_SESSIONS))}
    con = _connect([], cells, halted=_halt("S") + _halt("R"))
    for t in ("S", "R"):
        rows = _rows(con, t)
        window = list(_SESSIONS[jump:_H1 + 1])
        assert _masked(rows) == window, t
        for d in window:
            assert rows[d][:3] == (None, "empty_response", "unit_ok"), (t, d)
        for i in (_H0, jump - 1, _H1 + 1):
            assert rows[_SESSIONS[i]][3] is False and rows[_SESSIONS[i]][0] is not None, (t, i)
    bonus = con.execute("SELECT count(*) FILTER (WHERE bonus_window) FROM v_credit_balance(?)",
                        [_LAST]).fetchone()
    assert bonus == (0,)


def test_정지_첫날에_뛰어도_정지_직전_거래일_값과_견준다() -> None:
    """정지 첫날의 바로 앞 값은 정지 직전 거래일 잔고다. 그 사이 빈 값은 건너뛴다(구간 안)."""
    cells: dict[tuple[str, date], tuple[int | None, str]] = {
        ("S", _SESSIONS[i]): (5_000 + i, "measured") for i in range(_H0, len(_SESSIONS))}
    cells[("S", _SESSIONS[_H0 + 1])] = (None, "not_collected")
    con = _connect([], cells, halted=_halt("S"))
    rows = _rows(con, "S")
    assert _masked(rows) == [d for d in _SESSIONS[_H0:_H1 + 1] if d != _SESSIONS[_H0 + 1]]
    # 원래 값이 없던 셀은 가리지 않고 사유를 그대로 둔다(0 이 아닌 잔고만 가린다)
    assert rows[_SESSIONS[_H0 + 1]] == (None, "not_collected", "unit_ok", False)


def test_정지_직전_거래일_잔고가_비면_그_앞_몇_세션_안의_마지막_잔고와_견준다() -> None:
    """재검토 12-28. 정지 직전 거래일의 원천 잔고가 비어도(원천 공백) 정지 첫날 뜀을 놓치지 않는다 - 정지 전
    `HALT_CREDIT_PREV_SESSIONS` 세션 안의 마지막 빈 값 아닌 잔고와 견준다. 그보다 오래 비면 견주지 않는다
    (첫날 뒤로는 새 단위끼리 견주어 구간 전체를 놓친다 - 한계)."""
    n = views.HALT_CREDIT_PREV_SESSIONS
    assert n >= 2
    jumped = {("S", _SESSIONS[i]): (5 * (1_000 + i), "measured") for i in range(_H0, len(_SESSIONS))}
    near = {("S", _SESSIONS[_H0 - 1]): (None, "not_collected")}
    far = {("S", _SESSIONS[i]): (None, "not_collected") for i in range(_H0 - n, _H0)}
    con = _connect([], jumped | near, halted=_halt("S"))
    assert _masked(_rows(con, "S")) == list(_SESSIONS[_H0:_H1 + 1])
    con = _connect([], jumped | far, halted=_halt("S"))
    assert _masked(_rows(con, "S")) == []


def test_잔고_0_과_거래된_날의_뜀과_배율_안쪽_변화는_그대로다() -> None:
    """거래된 날 잔고가 5배가 돼도(정지 아님) · 정지 중 0 으로 상환돼도 · 정지 중 배율 안쪽(×1.1)으로
    바뀌어도 가리지 않는다. 0 다음 날 값이 돌아와도 앞 값이 0 이라 견주지 않는다."""
    cells_t = {("T", _SESSIONS[i]): (5 * (1_000 + i), "measured") for i in range(_H0, len(_SESSIONS))}
    cells_z = {("Z", _SESSIONS[_H0 + 2]): (0, "measured")}
    small = 1.1
    assert small < _J
    cells_s = {("M", _SESSIONS[i]): (round(small * (1_000 + i)), "measured")
               for i in range(_H0 + 2, len(_SESSIONS))}
    con = _connect([], cells_t | cells_z | cells_s, halted=_halt("Z") + _halt("M"))
    for t in ("T", "Z", "M"):
        assert _masked(_rows(con, t)) == [], t
    assert _rows(con, "Z")[_SESSIONS[_H0 + 2]][0] == 0


def test_매일_지은_원장과_뒤에_다시_지은_원장이_같은_날을_가린다() -> None:
    """그날까지 지은 원장(달력 · 가격 · 잔고가 그날까지, 분할 적용일 계수 없음)과 적용일 뒤 다시 지은
    원장(적용일 계수가 있음)이 그날까지의 행을 똑같이 낸다(협업자 검토 12-28). 옛 뷰는 뒤에 서는 적용일로
    앞 5세션을 가려, 다시 지은 원장에서만 그 날들이 가려졌다."""
    jump, apply = _H0 + 3, _H1 + 1
    cells = {("S", _SESSIONS[i]): (5 * (1_000 + i), "measured") for i in range(jump, len(_SESSIONS))}
    full = _connect([], cells, [("S", "split", _SESSIONS[apply], "krx_base_price")], halted=_halt("S"))
    for day in range(_H0, apply):
        cut = _SESSIONS[day]
        daily = _connect([], {k: v for k, v in cells.items() if k[1] <= cut},
                         halted=[h for h in _halt("S") if h[1] <= cut], sessions=_SESSIONS[:day + 1])
        assert _rows(daily, "S", cut) == _rows(full, "S", cut), cut


def test_무상증자_창과_정지_중_뜀_창이_겹쳐도_한_번만_가리고_둘_다_표시한다() -> None:
    first = _EX + 3
    cells = {("A", _SESSIONS[i]): (5 * (1_000 + i), "measured") for i in range(first, len(_SESSIONS))}
    con = _connect([("A", "bonus", _SESSIONS[_EX], _SESSIONS[0])], cells,
                   halted=_halt("A", first, _EX + _K + 2))
    rows = _rows(con, "A")
    assert _masked(rows) == list(_SESSIONS[_EX:_EX + _K + 3])
