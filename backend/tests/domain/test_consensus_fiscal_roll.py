"""선행 EPS 변화는 대상 결산기가 같은 추정치끼리만 견준다(N-119).

`consensus.forward_eps` 는 관측 달 이후로 끝나는 가장 가까운 결산기(FY1)의 추정치라, 1월 관측부터
12월 결산 회사의 FY1 이 한 해 뒤로 넘어간다. 값만 이어 변화율을 내면 그 한 달 동안 올해 추정치 대비
내년 추정치의 차이가 성장으로 잡힌다. 넘어간 창은 20세션 전의 다음 결산기(FY2) 추정치와 견주고,
그것도 대상 결산기가 다르면 빈칸이다.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from strategy_workbench.domain.factor.facade.evaluation import (
    FactorFieldValue,
    FactorObservation,
    evaluate_factor_graph,
)
from strategy_workbench.domain.factor.facade.expression import (
    FactorGraph,
    FieldNode,
    MissingPolicy,
    TimeSeriesNode,
    TimeSeriesOperator,
    UnaryNode,
    UnaryOperator,
)
from strategy_workbench.domain.factor.facade.registry import build_default_factor_registry

_START = date(2026, 12, 1)
_SESSIONS = 30
_ROLL = 22  # 이 세션부터 FY1 이 202612 → 202712 로 넘어간다


def _observations(next_period_before_roll: float) -> tuple[FactorObservation, ...]:
    rows = []
    for index in range(_SESSIONS):
        rolled = index >= _ROLL
        rows.append(
            FactorObservation(
                as_of=_START + timedelta(days=index),
                security_id="A",
                fields=(
                    # 넘어가기 전 FY1 은 100 에서 한 세션에 1씩 오른다.
                    # 넘어간 뒤 FY1 은 FY2 였던 값 수준이다
                    FactorFieldValue(
                        "consensus.forward_eps", 150.0 + index if rolled else 100.0 + index
                    ),
                    FactorFieldValue(
                        "consensus.forward_eps_period", 202712.0 if rolled else 202612.0
                    ),
                    FactorFieldValue("consensus.forward_eps_fy2", 300.0 if rolled else 140.0),
                    FactorFieldValue(
                        "consensus.forward_eps_fy2_period",
                        202812.0 if rolled else next_period_before_roll,
                    ),
                ),
            )
        )
    return tuple(rows)


def _growth(next_period_before_roll: float) -> dict[int, float | None]:
    graph = build_default_factor_registry().get("consensus.forward_eps_growth").default_graph
    assert graph is not None
    evaluation = evaluate_factor_graph(
        graph, observations=_observations(next_period_before_roll), missing=MissingPolicy.DROP
    )
    return {(value.as_of - _START).days: value.value for value in evaluation.values}


def test_결산기가_같은_창은_지금처럼_20세션_변화율이다() -> None:
    growth = _growth(202712.0)
    assert [index for index, value in growth.items() if value is not None][0] == 19
    for index in range(19, _ROLL):
        assert growth[index] == pytest.approx((100.0 + index) / (100.0 + index - 19) - 1)


def test_결산기가_같은_창의_값은_MOMENTUM_과_비트까지_같다() -> None:
    # 끝 자리만 달라도 같은 값끼리의 순위가 바뀐다. 실제 원장에서 (끝 - 처음) / 처음 꼴은
    # 끝 / 처음 - 1 과 끝 자리가 다른 칸이 많았다
    eps = [1234.567 + 0.731 * index * index - 3.1 * index for index in range(_SESSIONS)]
    observations = tuple(
        FactorObservation(
            as_of=_START + timedelta(days=index),
            security_id="A",
            fields=(
                FactorFieldValue("consensus.forward_eps", eps[index]),
                FactorFieldValue("consensus.forward_eps_period", 202612.0),
                FactorFieldValue("consensus.forward_eps_fy2", 1500.0),
                FactorFieldValue("consensus.forward_eps_fy2_period", 202712.0),
            ),
        )
        for index in range(_SESSIONS)
    )
    momentum = FactorGraph(
        nodes=(
            FieldNode("eps", "consensus.forward_eps", "field"),
            TimeSeriesNode("growth", TimeSeriesOperator.MOMENTUM, "eps", 20, "time_series"),
        ),
        output_node_id="growth",
    )
    graph = build_default_factor_registry().get("consensus.forward_eps_growth").default_graph
    assert graph is not None

    def values(target: FactorGraph) -> list[float | None]:
        evaluation = evaluate_factor_graph(
            target, observations=observations, missing=MissingPolicy.DROP
        )
        return [value.value for value in evaluation.values]

    assert values(graph) == values(momentum)


def test_결산기가_넘어간_창은_20세션_전의_다음_결산기_추정치와_견준다() -> None:
    growth = _growth(202712.0)
    for index in range(_ROLL, _SESSIONS):
        assert growth[index] == pytest.approx((150.0 + index) / 140.0 - 1)


def test_20세션_전_다음_결산기가_지금_결산기와_다르면_빈칸이다() -> None:
    growth = _growth(202812.0)
    assert [growth[index] for index in range(_ROLL, _SESSIONS)] == [None] * (_SESSIONS - _ROLL)


def test_1개월_이익_추정치_변경도_같은_필드를_요구한다() -> None:
    registry = build_default_factor_registry()
    fields = {
        "consensus.forward_eps",
        "consensus.forward_eps_period",
        "consensus.forward_eps_fy2",
        "consensus.forward_eps_fy2_period",
    }
    for factor_id in ("consensus.forward_eps_growth", "consensus.earnings_revision_1m"):
        assert set(registry.get(factor_id).required_field_ids) == fields


# 관측 달마다 대상 결산기를 다시 고르는 필드. 값만 이으면 결산기가 바뀌는 창에서 다른 해의
# 추정치를 견준다.
_PERIOD_SWITCHING_FIELDS = frozenset(
    {
        "consensus.forward_eps",
        "consensus.forward_eps_fy2",
        "consensus.forward_sales",
        "consensus.eps_dispersion",
    }
)


def test_결산기가_바뀌는_필드를_시점_간에_잇는_기본_그래프는_결산기를_함께_읽는다() -> None:
    offenders = []
    for definition in build_default_factor_registry().all():
        graph = definition.default_graph
        if graph is None:
            continue
        reads = {node.field_id for node in graph.nodes if isinstance(node, FieldNode)}
        spans_sessions = any(
            isinstance(node, TimeSeriesNode)
            or (isinstance(node, UnaryNode) and node.operator is UnaryOperator.LAG)
            for node in graph.nodes
        )
        if spans_sessions and reads & _PERIOD_SWITCHING_FIELDS:
            if "consensus.forward_eps_period" not in reads:
                offenders.append(definition.factor_id)
    assert offenders == []
