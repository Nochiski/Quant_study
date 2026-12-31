"""조건 틀 — 틀마다 검증을 지나고, 곱으로 묶으면 조건 분해가 그 조건들을 그대로 가려낸다."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from strategy_workbench.domain.factor.facade.conditions import (
    CONDITION_TEMPLATES,
    ConditionTemplate,
)
from strategy_workbench.domain.factor.facade.expression import (
    BinaryNode,
    BinaryOperator,
    ConditionalNode,
    ExpressionNode,
    FactorGraph,
    FieldMetadata,
    product_condition_node_ids,
)
from strategy_workbench.domain.factor.facade.validation import validate_factor_graph

_FIXTURES = Path(__file__).parent.parent / "fixtures" / "strategy_documents"
_FIXTURE = _FIXTURES / "condition-templates.json"

_FIELDS = (
    FieldMetadata(field_id="price.adj_close", unit="KRW"),
    FieldMetadata(field_id="price.market_cap", unit="KRW"),
)


def _product(template: ConditionTemplate) -> FactorGraph:
    """화면이 틀을 넣을 때 만드는 모양: 틀의 조건 노드를 왼쪽부터 곱으로 묶는다."""
    nodes: list[ExpressionNode] = list(template.nodes)
    output = template.condition_node_ids[0]
    for position, condition in enumerate(template.condition_node_ids[1:], start=1):
        product = BinaryNode(
            f"all_{position}", BinaryOperator.MULTIPLY, output, condition, "binary"
        )
        nodes.append(product)
        output = product.node_id
    return FactorGraph(tuple(nodes), output)


def test_template_ids_are_unique() -> None:
    ids = [template.template_id for template in CONDITION_TEMPLATES]

    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("template", CONDITION_TEMPLATES, ids=lambda item: item.template_id)
def test_a_template_validates_and_decomposes_into_its_own_conditions(
    template: ConditionTemplate,
) -> None:
    graph = _product(template)

    validation = validate_factor_graph(graph, fields=_FIELDS, require_field_metadata=True)
    predicates = {
        node.node_id: node.predicate_node_id
        for node in template.nodes
        if isinstance(node, ConditionalNode)
    }

    assert validation.issues == ()
    assert template.condition_node_ids
    assert product_condition_node_ids(graph) == tuple(
        predicates[node_id] for node_id in template.condition_node_ids
    )


def test_condition_template_fixture_is_current() -> None:
    """frontend 조건 목록 테스트가 이 사본의 틀을 넣어 본다 — 낡으면 옛 모양을 통과시킨다."""
    from tools.export_runtime_schema import condition_templates

    fixture = json.loads(_FIXTURE.read_text(encoding="utf-8"))

    assert fixture == json.loads(json.dumps(condition_templates())), (
        "condition-templates.json is stale; regenerate with: "
        "uv run python tools/export_runtime_schema.py"
    )


def test_condition_decomposition_fixture_is_current() -> None:
    """frontend 가 자기 판정으로 이 사례를 풀어 답을 대조한다 — 낡으면 옛 규칙끼리 맞아 통과한다."""
    from tools.export_runtime_schema import condition_decomposition_cases

    fixture = json.loads((_FIXTURES / "condition-decomposition.json").read_text(encoding="utf-8"))
    cases = json.loads(json.dumps(condition_decomposition_cases()))

    assert fixture == cases, (
        "condition-decomposition.json is stale; regenerate with: "
        "uv run python tools/export_runtime_schema.py"
    )
    answers = {case["name"]: case["predicate_node_ids"] for case in cases["cases"]}
    assert answers["product_of_two"] == ["a_p", "b_p"]
    assert answers["right_deep_product"] == ["a_p", "b_p", "c_p"]
    assert answers["product_with_a_plain_term"] == []
    assert answers["conditional_with_other_values"] == []
