"""한 필드의 수준을 따라가는 시계열 노드를 그래프에서 찾는다.

지수이동평균 · 평균 · 최소 · 최대는 입력과 같은 눈금의 값을 낸다 — 가격 필드에 걸면 가격 차트 위에
그릴 수 있는 선이다. 수익률(`momentum`) · 차이(`delta`) · 표준편차(`std`)는 눈금이 달라 들지 않는다.
어느 필드가 가격인지는 이 모듈이 모른다. 호출자가 `field_id` 로 고른다.
"""

from __future__ import annotations

from dataclasses import dataclass

from ._nodes import (
    FactorGraph,
    FieldNode,
    TimeSeriesNode,
    TimeSeriesOperator,
    UnaryNode,
    UnaryOperator,
)
from ._validation import node_dependencies

LEVEL_SERIES_OPERATORS = frozenset(
    {
        TimeSeriesOperator.EMA,
        TimeSeriesOperator.MEAN,
        TimeSeriesOperator.MINIMUM,
        TimeSeriesOperator.MAXIMUM,
    }
)


@dataclass(frozen=True)
class LevelSeriesNode:
    """필드 하나의 수준을 따라가는 시계열 노드.

    `signature` 는 노드 이름과 무관한 식의 모양이다 — 팩터가 달라도 같은 식이면 같은 값이라, 같은
    선을 두 번 그리지 않는 데 쓴다.
    """

    node_id: str
    operator: TimeSeriesOperator
    window: int
    lag: int
    field_id: str
    # 이 선이 거슬러 올라가는 필드 노드. 그 필드 자체의 값(가격)을 같은 평가에서 읽는 데 쓴다.
    field_node_id: str
    signature: str


def level_series_nodes(graph: FactorGraph) -> tuple[LevelSeriesNode, ...]:
    """그래프 선언 순서로 수준 시계열 노드를 돌려준다.

    입력이 필드이거나, 필드로 거슬러 올라가는 수준 시계열 · 시차(`lag`)인 노드만 든다. 출력에 닿지
    않는 노드(연결을 끊고 남겨 둔 노드)는 평가되지 않아 값이 없으므로 들지 않는다.
    """
    nodes = {node.node_id: node for node in graph.nodes}
    reachable: set[str] = set()
    pending = [graph.output_node_id]
    while pending:
        node_id = pending.pop()
        if node_id in reachable or node_id not in nodes:
            continue
        reachable.add(node_id)
        pending.extend(node_dependencies(nodes[node_id]))
    resolved: dict[str, tuple[str, str, str] | None] = {}

    def source(node_id: str) -> tuple[str, str, str] | None:
        """(필드 id, 식 모양, 필드 노드 id). 수준을 따라가는 사슬이 아니면 None."""
        if node_id in resolved:
            return resolved[node_id]
        # 선언이 잘못된 순환 그래프에서도 끝나게 먼저 표시한다(검증은 다른 owner 가 한다).
        resolved[node_id] = None
        node = nodes.get(node_id)
        found: tuple[str, str, str] | None = None
        if isinstance(node, FieldNode):
            found = (node.field_id, node.field_id, node.node_id)
        elif isinstance(node, UnaryNode) and node.operator is UnaryOperator.LAG:
            inner = source(node.input_node_id)
            if inner is not None:
                found = (inner[0], f"lag({node.periods},{inner[1]})", inner[2])
        elif isinstance(node, TimeSeriesNode) and node.operator in LEVEL_SERIES_OPERATORS:
            inner = source(node.input_node_id)
            if inner is not None:
                found = (
                    inner[0],
                    f"{node.operator.value}({node.window},{node.lag},{inner[1]})",
                    inner[2],
                )
        resolved[node_id] = found
        return found

    series: list[LevelSeriesNode] = []
    for node in graph.nodes:
        if (
            node.node_id not in reachable
            or not isinstance(node, TimeSeriesNode)
            or node.operator not in LEVEL_SERIES_OPERATORS
        ):
            continue
        found = source(node.node_id)
        if found is not None:
            series.append(
                LevelSeriesNode(
                    node.node_id, node.operator, node.window, node.lag, found[0], found[2], found[1]
                )
            )
    return tuple(series)
