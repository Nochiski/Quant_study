"""가격 차트 위에 그릴 수 있는 노드 — 한 필드의 수준을 따라가는 시계열 노드만 든다."""

from __future__ import annotations

from strategy_workbench.domain.factor.facade.expression import (
    BinaryNode,
    BinaryOperator,
    FactorGraph,
    FieldNode,
    TimeSeriesNode,
    TimeSeriesOperator,
    UnaryNode,
    UnaryOperator,
    level_series_nodes,
)


def _series(node_id: str, operator: TimeSeriesOperator, source: str, window: int) -> TimeSeriesNode:
    return TimeSeriesNode(node_id, operator, source, window, "time_series")


def test_only_level_following_nodes_over_a_field_are_returned_in_declaration_order() -> None:
    graph = FactorGraph(
        nodes=(
            FieldNode("price", "price.adj_close", "field"),
            FieldNode("volume", "price.volume", "field"),
            _series("fast", TimeSeriesOperator.EMA, "price", 20),
            # 눈금이 다른 연산은 가격 위에 그릴 수 없다.
            _series("momentum", TimeSeriesOperator.MOMENTUM, "price", 20),
            _series("noise", TimeSeriesOperator.STANDARD_DEVIATION, "price", 20),
            # 수준 노드에 다시 건 평균 · 하루 밀린 값도 같은 눈금이다.
            _series("smooth", TimeSeriesOperator.MEAN, "fast", 5),
            UnaryNode("yesterday", UnaryOperator.LAG, "price", "unary", periods=1),
            _series("low", TimeSeriesOperator.MINIMUM, "yesterday", 60),
            # 수익률에 건 평균은 수준이 아니다.
            _series("drift", TimeSeriesOperator.MEAN, "momentum", 5),
            _series("turnover", TimeSeriesOperator.MEAN, "volume", 20),
            BinaryNode("ratio", BinaryOperator.DIVIDE, "fast", "smooth", "binary"),
            # 아래 합은 위 노드들을 모두 출력에 잇는다 — 출력에 닿는 노드만 선이 된다.
            BinaryNode("with_low", BinaryOperator.ADD, "ratio", "low", "binary"),
            BinaryNode("with_drift", BinaryOperator.ADD, "with_low", "drift", "binary"),
            BinaryNode("with_noise", BinaryOperator.ADD, "with_drift", "noise", "binary"),
            BinaryNode("total", BinaryOperator.ADD, "with_noise", "turnover", "binary"),
        ),
        output_node_id="total",
    )

    found = level_series_nodes(graph)

    assert [(item.node_id, item.field_id, item.field_node_id, item.window) for item in found] == [
        ("fast", "price.adj_close", "price", 20),
        ("smooth", "price.adj_close", "price", 5),
        ("low", "price.adj_close", "price", 60),
        ("turnover", "price.volume", "volume", 20),
    ]


def test_the_same_expression_under_another_node_name_has_the_same_signature() -> None:
    first = FactorGraph(
        nodes=(
            FieldNode("close", "price.adj_close", "field"),
            _series("ma", TimeSeriesOperator.EMA, "close", 20),
        ),
        output_node_id="ma",
    )
    second = FactorGraph(
        nodes=(
            FieldNode("p", "price.adj_close", "field"),
            _series("average", TimeSeriesOperator.EMA, "p", 20),
            _series("longer", TimeSeriesOperator.EMA, "p", 60),
            BinaryNode("spread", BinaryOperator.SUBTRACT, "average", "longer", "binary"),
        ),
        output_node_id="spread",
    )

    (ma,) = level_series_nodes(first)
    average, longer = level_series_nodes(second)

    assert ma.signature == average.signature
    assert ma.signature != longer.signature


def test_a_lagged_window_is_another_line_than_the_same_window_without_lag() -> None:
    graph = FactorGraph(
        nodes=(
            FieldNode("price", "price.adj_close", "field"),
            _series("now", TimeSeriesOperator.EMA, "price", 20),
            TimeSeriesNode("before", TimeSeriesOperator.EMA, "price", 20, "time_series", lag=5),
            BinaryNode("rising", BinaryOperator.SUBTRACT, "now", "before", "binary"),
        ),
        output_node_id="rising",
    )

    now, before = level_series_nodes(graph)

    assert (now.lag, before.lag) == (0, 5)
    assert now.signature != before.signature


def test_a_node_the_output_does_not_reach_is_not_a_line() -> None:
    """연결을 끊고 남겨 둔 노드는 평가되지 않아 값이 없다 — 선으로 고르면 추적이 거절된다."""
    graph = FactorGraph(
        nodes=(
            FieldNode("price", "price.adj_close", "field"),
            _series("fast", TimeSeriesOperator.EMA, "price", 20),
            _series("dead", TimeSeriesOperator.MEAN, "price", 60),
        ),
        output_node_id="fast",
    )

    assert [item.node_id for item in level_series_nodes(graph)] == ["fast"]
