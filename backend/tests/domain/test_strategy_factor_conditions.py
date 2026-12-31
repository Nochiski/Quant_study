"""전략 설명의 조건 분해 — 조건들의 곱인 팩터만 조건 목록을 갖고, 지문은 이름과 무관하다."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from strategy_workbench.adapters.outbound.strategy_memory.facade.repository import (
    InMemoryStrategyRepository,
)
from strategy_workbench.application.strategy_design.facade.design import StrategyDesignService
from strategy_workbench.domain.factor.facade.expression import (
    BinaryNode,
    BinaryOperator,
    ComparisonNode,
    ConditionalNode,
    ConstantNode,
    ExpressionNode,
    FactorComparisonOperator,
    FactorGraph,
    FieldNode,
    TimeSeriesNode,
    TimeSeriesOperator,
    product_condition_node_ids,
)
from strategy_workbench.domain.strategy.facade.explanation import explain_strategy
from strategy_workbench.domain.strategy.facade.specification import StrategySpec


def _template() -> StrategySpec:
    service = StrategyDesignService(InMemoryStrategyRepository(), new_id=lambda: "strategy-1")
    return service.template()


def _indicator(prefix: str, predicate: str) -> tuple[ExpressionNode, ...]:
    """참이면 1 · 거짓이면 0 을 내는 조건 노드 하나."""
    return (
        ConstantNode(f"{prefix}_1", 1, "constant"),
        ConstantNode(f"{prefix}_0", 0, "constant"),
        ConditionalNode(prefix, predicate, f"{prefix}_1", f"{prefix}_0", "conditional"),
    )


def _average(node_id: str, window: int, source: str = "price") -> TimeSeriesNode:
    return TimeSeriesNode(node_id, TimeSeriesOperator.EMA, source, window, "time_series")


def _greater(node_id: str, left: str, right: str) -> ComparisonNode:
    return ComparisonNode(node_id, FactorComparisonOperator.GREATER_THAN, left, right, "comparison")


def _aligned(names: dict[str, str] | None = None) -> FactorGraph:
    """5일선 > 25일선 이고 25일선 > 75일선. `names` 로 노드 이름을 바꿔 같은 식을 다시 쓴다."""
    name: Any = (names or {}).get
    nodes: tuple[ExpressionNode, ...] = (
        FieldNode("price", "price.adj_close", "field"),
        _average("fast", 5),
        _average("middle", 25),
        _average("slow", 75),
        _greater("fast_over_middle", "fast", "middle"),
        _greater("middle_over_slow", "middle", "slow"),
        *_indicator("first", "fast_over_middle"),
        *_indicator("second", "middle_over_slow"),
        BinaryNode("both", BinaryOperator.MULTIPLY, "first", "second", "binary"),
    )
    if names is None:
        return FactorGraph(nodes, "both")
    renamed = []
    for node in nodes:
        changes = {
            key: name(value, value)
            for key, value in vars(node).items()
            if key == "node_id" or key.endswith("_node_id")
        }
        renamed.append(replace(node, **changes))
    return FactorGraph(tuple(reversed(renamed)), name("both", "both"))


def test_a_product_of_indicators_lists_each_predicate_left_to_right() -> None:
    assert product_condition_node_ids(_aligned()) == ("fast_over_middle", "middle_over_slow")


def test_a_product_with_a_non_indicator_term_has_no_conditions() -> None:
    graph = _aligned()
    scored = FactorGraph(
        (*graph.nodes, BinaryNode("scored", BinaryOperator.MULTIPLY, "both", "fast", "binary")),
        "scored",
    )

    assert product_condition_node_ids(scored) == ()
    assert product_condition_node_ids(FactorGraph(graph.nodes, "fast")) == ()


def test_condition_fingerprints_ignore_node_names_and_declaration_order() -> None:
    spec = _template()
    original = replace(spec, factors=(replace(spec.factors[0], graph=_aligned()),))
    renamed_graph = _aligned(
        {
            "price": "p",
            "fast": "e5",
            "middle": "e25",
            "slow": "e75",
            "fast_over_middle": "g1",
            "middle_over_slow": "g2",
        }
    )
    renamed = replace(spec, factors=(replace(spec.factors[0], graph=renamed_graph),))

    first = explain_strategy(original).factor_conditions[0].conditions
    second = explain_strategy(renamed).factor_conditions[0].conditions

    assert [item.node_id for item in first] == ["fast_over_middle", "middle_over_slow"]
    assert [item.node_id for item in second] == ["g1", "g2"]
    assert [item.fingerprint for item in first] == [item.fingerprint for item in second]
    assert first[0].fingerprint != first[1].fingerprint


def test_a_factor_that_is_not_a_product_of_conditions_has_an_empty_list() -> None:
    spec = _template()

    explanation = explain_strategy(spec)

    assert [(item.factor_id, item.conditions) for item in explanation.factor_conditions] == [
        (factor.factor_id, ()) for factor in spec.factors
    ]
