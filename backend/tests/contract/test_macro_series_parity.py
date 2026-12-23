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
            s.source, s.jump,
        )
        for s in _ledger_open_series()
    ]
    generated = [
        (
            s.series_id, s.name, s.unit, s.freq, s.offset_days, s.lag_sessions, s.source,
            s.jump,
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

    assert (len(opened), len(blocked)) == (60, 8)
    assert declared == opened
    assert not declared & blocked


@pytest.mark.parametrize("series", OPEN_MACRO_SERIES, ids=lambda s: s.series_id)
def test_매크로_필드의_랙은_원장_공개_규칙의_세션_랙이다(series: Any) -> None:
    spec = FIELD_BY_ID[series.field_id]
    source = SOURCE_BY_NAME[spec.source]
    lag = spec.lag_sessions if spec.lag_sessions is not None else source.lag_sessions
    assert lag == series.lag_sessions
    assert spec.expr == series.series_id


def test_일별_계열의_공개_지연은_하루_이하다() -> None:
    """`MacroSeries.pairing_sessions` 는 offset 달력일을 "다음 거래일 하나"로 센다(N-111 검토 경 4).

    offset 이 2 이상인 일별 계열이 오면 짝 맞추기 세션이 틀리므로 그 셈을 먼저 고친다.
    """
    daily = [(s.series_id, s.offset_days) for s in OPEN_MACRO_SERIES if s.freq == "D"]
    assert daily and all(offset <= 1 for _, offset in daily), daily


def test_일별_월별이_아닌_계열은_필드가_되지_않고_실패한다() -> None:
    """분기 계열을 "월 통계"로 잘못 보이지 않는다(N-111 검토 경 4)."""
    from dataclasses import replace

    from strategy_workbench.adapters.outbound.equity_duckdb._specs import _macro_field

    monthly = next(s for s in OPEN_MACRO_SERIES if s.freq == "M")
    with pytest.raises(ValueError, match="freq='Q'"):
        _macro_field(replace(monthly, freq="Q"))
