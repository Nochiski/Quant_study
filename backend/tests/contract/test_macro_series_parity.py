"""매크로 필드의 이름 · 단위 · 랙은 원장 `rules_s28.OPEN_SERIES` 에서 온다(N-111).

워크벤치는 원장 선언의 생성물(`domain/equity/_macro_series.py`)만 읽는다. 원장 선언이 바뀌었는데
생성물을 다시 만들지 않았으면(한국은행 기준금리의 늦춤 일수 등) 여기서 실패한다 —
`backend/` 에서 `uv run python scripts/sync_macro_series.py` 로 다시 만든다.
"""

from __future__ import annotations

from typing import Any

import pytest

from strategy_workbench.adapters.outbound.equity_duckdb._specs import FIELD_BY_ID, SOURCE_BY_NAME
from strategy_workbench.domain.equity._macro_series import OPEN_MACRO_SERIES


def _ledger_open_series() -> tuple[Any, ...]:
    pytest.importorskip("duckdb", reason="원장 선언 모듈이 duckdb 를 import 한다(extra `equity`)")
    from tests.equity_fixture import import_ledger_module

    return import_ledger_module("equity.rules_s28").OPEN_SERIES


def test_생성물이_원장_OPEN_SERIES_와_같다() -> None:
    ledger = [
        (
            s.series_id, s.name, s.unit, s.freq, s.rule.offset_days, s.rule.lag_sessions,
            s.source, s.jump, s.open_from,
        )
        for s in _ledger_open_series()
    ]
    generated = [
        (
            s.series_id, s.name, s.unit, s.freq, s.offset_days, s.lag_sessions, s.source,
            s.jump, s.open_from,
        )
        for s in OPEN_MACRO_SERIES
    ]
    assert generated == ledger, (
        "원장 OPEN_SERIES 가 바뀌었다 — scripts/sync_macro_series.py 로 다시 만든다"
    )


def test_여는_계열만_필드가_되고_막은_계열은_없다() -> None:
    from tests.equity_fixture import import_ledger_module

    rules: Any = import_ledger_module("equity.rules_s28")
    declared = {field_id for field_id in FIELD_BY_ID if field_id.startswith("macro.")}
    opened = {f"macro.{s.series_id}" for s in rules.OPEN_SERIES}
    blocked = {f"macro.{s.series_id}" for s in rules.SERIES if s.access is not rules.Access.OPEN}

    # 전산업생산지수가 원계열 · 계절조정 둘로 갈라져 막은 계열이 9 다(N-112).
    assert (len(opened), len(blocked)) == (60, 9)
    assert declared == opened
    assert not declared & blocked


@pytest.mark.parametrize("series", OPEN_MACRO_SERIES, ids=lambda s: s.series_id)
def test_매크로_필드의_랙은_원장_공개_규칙의_세션_랙이다(series: Any) -> None:
    spec = FIELD_BY_ID[series.field_id]
    source = SOURCE_BY_NAME[spec.source]
    lag = spec.lag_sessions if spec.lag_sessions is not None else source.lag_sessions
    assert lag == series.lag_sessions
    assert spec.expr == series.series_id


@pytest.mark.parametrize(
    "series", [s for s in OPEN_MACRO_SERIES if s.freq == "D"], ids=lambda s: s.series_id
)
def test_일별_계열의_짝_세션과_설명이_공개_규칙과_맞다(series: Any) -> None:
    """공개가 하루 이하인 일별 계열은 어느 요일이든 공개 지연(날 수 + 세션 랙)만큼 전 시장의 값이다.

    공개를 며칠 늦춰 잡은 계열(한국은행 기준금리, 달력 6일)은 주말에 따라 거래일 수가 흔들린다.
    그런 계열의 설명은 "대개 N거래일 전"이라 적고, 같은 날끼리 짝이 된다고 말하지 않는다
    (#773 머리를 합친 뒤 검토).
    """
    description = FIELD_BY_ID[series.field_id].description
    if series.offset_days <= 1:
        assert series.pairing_is_exact
        assert series.pairing_sessions == series.offset_days + series.lag_sessions
        assert "같은 날끼리 짝이 됩니다" in description
    else:
        assert not series.pairing_is_exact
        assert f"대개 {series.pairing_sessions}거래일 전" in description
        assert "같은 날끼리 짝이 됩니다" not in description


def test_기준금리는_달력_6일_공개라_대개_5거래일_전_값이다() -> None:
    rate = next(s for s in OPEN_MACRO_SERIES if s.series_id == "bok_base_rate")
    assert (rate.offset_days, rate.lag_sessions) == (6, 1)
    assert (rate.pairing_sessions, rate.pairing_is_exact) == (5, False)
    assert "공개를 6일 늦춰 잡아" in FIELD_BY_ID[rate.field_id].description


def test_늦게_여는_계열은_설명에_처음_보이는_날을_적는다() -> None:
    """연방기금금리는 2022-04-04 값부터 연다 — 공개일 04-05, 첫 신호일 04-06."""
    description = FIELD_BY_ID["macro.fed_funds"].description
    assert "2022-04-04 값부터" in description
    assert "공개일 2022-04-05" in description and "첫 신호일 2022-04-06" in description


@pytest.mark.parametrize("series_id", ["usdjpy", "eurusd", "usdcny"])
def test_토요일_값이_있는_환율은_설명에_적는다(series_id: str) -> None:
    assert "토요일" in FIELD_BY_ID[f"macro.{series_id}"].description


def test_일별_월별이_아닌_계열은_필드가_되지_않고_실패한다() -> None:
    """분기 계열을 "월 통계"로 잘못 보이지 않는다(N-111 검토 경 4)."""
    from dataclasses import replace

    from strategy_workbench.adapters.outbound.equity_duckdb._specs import _macro_field

    monthly = next(s for s in OPEN_MACRO_SERIES if s.freq == "M")
    with pytest.raises(ValueError, match="freq='Q'"):
        _macro_field(replace(monthly, freq="Q"))
