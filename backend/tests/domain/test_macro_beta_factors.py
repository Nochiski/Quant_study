"""매크로 민감도 팩터(N-111, 계획의 팩터 35 · 36)의 날짜 짝 맞추기.

매크로 필드는 신호일에 그 계열의 공개 지연만큼 전 시장의 값이다. 그래프가 종목 수익률을 같은 세션
수만큼 물리지 않으면 다른 날끼리 짝을 지어 기울기가 엉뚱해진다(미래를 보지는 않는다). 지어낸
값으로 "같은 날끼리 짝을 지으면 기울기가 정확히 되살아난다"를 고정한다.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any

import pytest

from strategy_workbench.domain.equity.facade.research_data import OPEN_MACRO_SERIES
from strategy_workbench.domain.factor.facade.evaluation import (
    FactorFieldValue,
    FactorObservation,
    evaluate_factor_graph,
)
from strategy_workbench.domain.factor.facade.expression import (
    FactorGraph,
    MissingPolicy,
    TimeSeriesNode,
    TimeSeriesOperator,
)
from strategy_workbench.domain.factor.facade.registry import (
    FactorCategory,
    build_default_factor_registry,
)

_MACRO = [
    item
    for item in build_default_factor_registry().all()
    if item.category is FactorCategory.MACRO
]
_SESSIONS = 90
_BETAS = {"s1": 0.8, "s2": -1.5, "s3": 0.0}


def _node(graph: FactorGraph, node_id: str) -> Any:
    return next(node for node in graph.nodes if node.node_id == node_id)


def _series_of(graph: FactorGraph) -> Any:
    field_id = _node(graph, "macro").field_id
    return next(item for item in OPEN_MACRO_SERIES if item.field_id == field_id)


def test_매크로_민감도는_네_개이고_모두_구현_그래프가_있다() -> None:
    assert {item.factor_id for item in _MACRO} == {
        "macro.vkospi_beta_60d",
        "macro.rate_beta_60d",
        "macro.fx_beta_60d",
        "macro.oil_beta_60d",
    }
    assert all(item.default_graph is not None for item in _MACRO)


@pytest.mark.parametrize("definition", _MACRO, ids=lambda item: item.factor_id)
def test_수익률을_물리는_세션은_원장_계열_선언의_공개_지연이다(definition: Any) -> None:
    pytest.importorskip("duckdb", reason="원장 선언 모듈이 duckdb 를 import 한다(extra `equity`)")
    from tests.equity_fixture import import_ledger_module

    graph = definition.default_graph
    series = _series_of(graph)
    rules: Any = import_ledger_module("equity.rules_s28")
    ledger = next(item for item in rules.OPEN_SERIES if item.series_id == series.series_id)

    ret = _node(graph, "ret")
    assert isinstance(ret, TimeSeriesNode)
    assert (ret.operator, ret.window) == (TimeSeriesOperator.MOMENTUM, 2)
    assert ret.lag == ledger.rule.offset_days + ledger.rule.lag_sessions
    assert ledger.freq == "D"


def _change(operator: TimeSeriesOperator, before: float, after: float) -> float:
    return after - before if operator is TimeSeriesOperator.DELTA else after / before - 1


@pytest.mark.parametrize("definition", _MACRO, ids=lambda item: item.factor_id)
def test_같은_날끼리_짝을_지어_기울기를_정확히_되살린다(definition: Any) -> None:
    """시장 날 k 의 종목 수익률 = 기울기 × 그날 매크로 변화. 신호일 t 의 매크로 필드는 시장 날
    t − 지연 의 값이다(어댑터가 공개 규칙대로 내는 모양). 짝이 맞으면 잡음이 없으니 기울기가 그대로
    나오고, 하루라도 어긋나면 독립인 변화끼리 짝지어 0 근처가 된다."""
    graph = definition.default_graph
    series = _series_of(graph)
    delay = series.pairing_sessions
    change = _node(graph, "chg").operator
    rng = random.Random(7)
    levels = [100.0]
    for _ in range(_SESSIONS):
        levels.append(levels[-1] * (1 + rng.uniform(-0.03, 0.03)))
    moves = [0.0, *(_change(change, a, b) for a, b in zip(levels, levels[1:], strict=False))]
    closes = {security: [50.0] for security in _BETAS}
    for k in range(1, _SESSIONS + 1):
        for security, beta in _BETAS.items():
            closes[security].append(closes[security][-1] * (1 + beta * moves[k]))
    start = date(2024, 1, 1)
    observations = tuple(
        FactorObservation(
            as_of=start + timedelta(days=t),
            security_id=security,
            fields=(
                FactorFieldValue("price.adj_close", closes[security][t]),
                FactorFieldValue(series.field_id, levels[t - delay]),
            ),
        )
        for t in range(delay, _SESSIONS + 1)
        for security in _BETAS
    )

    evaluation = evaluate_factor_graph(graph, observations=observations, missing=MissingPolicy.DROP)

    last = start + timedelta(days=_SESSIONS)
    got = {v.security_id: v.value for v in evaluation.values if v.as_of == last}
    assert got == {security: pytest.approx(beta, abs=1e-9) for security, beta in _BETAS.items()}


@pytest.mark.parametrize("definition", _MACRO, ids=lambda item: item.factor_id)
def test_변화율로_쓰는_계열은_음수를_허용하지_않는다(definition: Any) -> None:
    """변화율은 값이 0 을 지나면 뜻이 없다(2020-04-20 WTI, N-111 검토 중 1).

    원장 계열 선언의 limits 아래쪽이 0 보다 작으면(음수 허용) 변화율 민감도에 쓰지 않는다.
    """
    pytest.importorskip("duckdb", reason="원장 선언 모듈이 duckdb 를 import 한다(extra `equity`)")
    from tests.equity_fixture import import_ledger_module

    graph = definition.default_graph
    chg = _node(graph, "chg")
    if chg.operator is not TimeSeriesOperator.MOMENTUM:
        return
    rules: Any = import_ledger_module("equity.rules_s28")
    series_id = _series_of(graph).series_id
    ledger = next(item for item in rules.OPEN_SERIES if item.series_id == series_id)
    assert ledger.limits is not None and ledger.limits[0] >= 0, (series_id, ledger.limits)


def test_짝_세션이_흔들리는_계열로는_민감도_그래프를_만들지_않는다() -> None:
    """공개를 며칠 늦춰 잡은 계열은 거래일 수로 같은 날끼리 짝을 맞출 수 없다."""
    from strategy_workbench.domain.factor._registry import _macro_beta_graph

    with pytest.raises(ValueError, match="bok_base_rate"):
        _macro_beta_graph("bok_base_rate", TimeSeriesOperator.DELTA)
