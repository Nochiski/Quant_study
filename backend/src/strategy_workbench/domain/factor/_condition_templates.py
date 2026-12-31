"""조건 틀: 자주 쓰는 판정을 미리 이어 둔 노드 묶음.

틀 하나는 「참이면 1 · 거짓이면 0」 조건 노드(`_conditions` 가 가려내는 모양)를 하나 이상 낸다.
화면은 틀의 노드를 팩터 그래프에 넣고 기존 출력과 곱으로 묶은 뒤, 숫자 · 필드를 노드 설정에서
고치게 한다. 틀이 정하는 것은 그래프 모양과 처음 값뿐이다 — 값의 뜻(창 · 연산자)은 노드 정의가
소유한다.
"""

from __future__ import annotations

from dataclasses import dataclass

from ._nodes import (
    ComparisonNode,
    ConditionalNode,
    ConstantNode,
    ExpressionNode,
    FactorComparisonOperator,
    FieldNode,
    TimeSeriesNode,
    TimeSeriesOperator,
)

_ADJUSTED_CLOSE = "price.adj_close"
_MARKET_CAP = "price.market_cap"


@dataclass(frozen=True)
class ConditionTemplate:
    """조건 틀 하나. `condition_node_ids` 는 이 틀이 내는 1 · 0 조건 노드다(틀 안의 순서).

    `description_key` 는 i18n 키 stem 이다 — `<stem>` 은 이름, `<stem>.description` 은 한 줄 설명
    (연산자 정의의 `description_key` 와 같은 약속).
    """

    template_id: str
    description_key: str
    nodes: tuple[ExpressionNode, ...]
    condition_node_ids: tuple[str, ...]


def _indicator(node_id: str, predicate_node_id: str) -> tuple[ExpressionNode, ...]:
    return (
        ConstantNode(f"{node_id}_yes", 1, "constant"),
        ConstantNode(f"{node_id}_no", 0, "constant"),
        ConditionalNode(
            node_id, predicate_node_id, f"{node_id}_yes", f"{node_id}_no", "conditional"
        ),
    )


def _ema(node_id: str, input_node_id: str, window: int) -> TimeSeriesNode:
    return TimeSeriesNode(node_id, TimeSeriesOperator.EMA, input_node_id, window, "time_series")


def _template(
    template_id: str, nodes: tuple[ExpressionNode, ...], *condition_node_ids: str
) -> ConditionTemplate:
    return ConditionTemplate(
        template_id=template_id,
        description_key=f"condition.template.{template_id}",
        nodes=nodes,
        condition_node_ids=condition_node_ids,
    )


_GT = FactorComparisonOperator.GREATER_THAN
_GTE = FactorComparisonOperator.GREATER_THAN_OR_EQUAL

CONDITION_TEMPLATES: tuple[ConditionTemplate, ...] = (
    _template(
        "value_threshold",
        (
            FieldNode("value", _MARKET_CAP, "field"),
            ConstantNode("limit", 100_000_000_000, "constant"),
            ComparisonNode("value_passes", _GTE, "value", "limit", "comparison"),
            *_indicator("value_ok", "value_passes"),
        ),
        "value_ok",
    ),
    _template(
        "moving_average_order",
        (
            FieldNode("close", _ADJUSTED_CLOSE, "field"),
            _ema("fast", "close", 5),
            _ema("slow", "close", 25),
            ComparisonNode("fast_over_slow", _GT, "fast", "slow", "comparison"),
            *_indicator("order_ok", "fast_over_slow"),
        ),
        "order_ok",
    ),
    _template(
        "moving_average_alignment",
        (
            FieldNode("close", _ADJUSTED_CLOSE, "field"),
            _ema("short", "close", 5),
            _ema("mid", "close", 25),
            _ema("long", "close", 75),
            ComparisonNode("short_over_mid", _GT, "short", "mid", "comparison"),
            ComparisonNode("mid_over_long", _GT, "mid", "long", "comparison"),
            *_indicator("short_ok", "short_over_mid"),
            *_indicator("mid_ok", "mid_over_long"),
        ),
        "short_ok",
        "mid_ok",
    ),
    _template(
        "price_over_moving_average",
        (
            FieldNode("close", _ADJUSTED_CLOSE, "field"),
            _ema("average", "close", 25),
            ComparisonNode("close_over_average", _GT, "close", "average", "comparison"),
            *_indicator("above_ok", "close_over_average"),
        ),
        "above_ok",
    ),
    _template(
        "moving_average_rising",
        (
            FieldNode("close", _ADJUSTED_CLOSE, "field"),
            _ema("average", "close", 75),
            TimeSeriesNode("change", TimeSeriesOperator.MOMENTUM, "average", 5, "time_series"),
            ConstantNode("flat", 0, "constant"),
            ComparisonNode("change_passes", _GTE, "change", "flat", "comparison"),
            *_indicator("rising_ok", "change_passes"),
        ),
        "rising_ok",
    ),
)
