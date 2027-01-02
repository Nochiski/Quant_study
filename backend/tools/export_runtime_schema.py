"""두 런타임이 함께 읽는 authoring fixture를 쓴다 (P3-03, P1-03).

- `runtime-schema.json`: StrategyDocument JSON Schema. frontend schema navigator 테스트가 이 파일을
  읽어 두 런타임이 같은 모양을 본다. 파일이 낡으면 `tests/domain/test_strategy_schema.py`가 깨진다.
- `operator-catalog.json`: `GET /api/v1/strategy-documents/operators` 응답. frontend i18n 커버리지
  테스트가 이 파일을 순회해 이름 없는 연산자가 화면에 나가지 못하게 한다(P1-03).
- `condition-templates.json`: `GET /api/v1/strategy-documents/condition-templates` 의
  `templates`(어댑터 없이 전부). frontend 조건 목록 테스트가 실제 틀을 넣어 보고, i18n 커버리지
  테스트가 이름 없는 틀이 화면에 나가지 못하게 한다.
- `condition-decomposition.json`: 조건 분해(`product_condition_node_ids`)의 사례와 답. 같은 판정이
  backend(`domain/factor/_conditions.py`)와 frontend(`productConditions`)에 한 벌씩 있어 한쪽만
  바뀌면 이력 화면과 편집 화면이 같은 팩터를 다르게 읽는다 — frontend 테스트가 자기 구현으로 이
  사례를 풀어 답을 대조한다.
- `run-environment-schema.json`: `GET /api/v1/run-environments/schema` 의 `schema`. frontend
  실행 설정 패널 테스트와 설명 키 커버리지 테스트가 이 파일을 읽는다(P3-02, BACKLOG-013). 전략
  문서 스키마와 다른 산출물이다 — 실행 설정은 전략 문서 밖에 있다(spec D6).
- `run-options-schema.json`: 같은 실행 설정 응답의 `options_schema`. 실행 요청의 기본값·enum을
  frontend 테스트가 복사하지 않고 읽는다(#336).
- `parameter-seeds.json`: `default: null`인 property마다 "화면이 새 노드를 만들 때 넣을 값"(씨앗).
  규칙이 TypeScript와 Python 양쪽에 한 벌씩 있어(`schema-navigator.ts`의 `nullDefaultSeed`,
  아래 `_seed_of`) 한쪽만 바뀌면 조용히 어긋난다 — 이 golden이 둘을 묶는다. 두 런타임의 테스트가
  자기 구현으로 같은 표를 만들어 이 파일과 대조한다(P1-04 2차 리뷰 P3).

`backend/`에서 실행한다:

    uv run python tools/export_runtime_schema.py
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from strategy_workbench.application.strategy_authoring.facade.authoring import (
    operator_catalog_hash,
)
from strategy_workbench.domain.backtest.facade.environment import (
    backtest_run_options_schema,
    run_environment_schema,
)
from strategy_workbench.domain.factor.facade.conditions import CONDITION_TEMPLATES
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
    product_condition_node_ids,
)
from strategy_workbench.domain.factor.facade.operators import operator_definitions
from strategy_workbench.domain.strategy.facade.schema import strategy_document_schema

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "strategy_documents"

NEWLINE = "\n"


def _write(name: str, payload: Any) -> None:
    path = FIXTURES / name
    text = json.dumps(payload, indent=2, ensure_ascii=False) + NEWLINE
    path.write_text(text, encoding="utf-8", newline=NEWLINE)
    print(f"wrote {path.relative_to(path.parents[3])}")


def _declared_type(node: dict[str, Any]) -> str | None:
    """nullable(`anyOf`) 포장을 벗긴 선언 타입."""
    declared = node.get("type")
    if isinstance(declared, str):
        return declared
    for member in node.get("anyOf", []):
        if isinstance(member, dict) and member.get("type") != "null":
            inner = member.get("type")
            return inner if isinstance(inner, str) else None
    return None


def _seed_of(node: dict[str, Any]) -> int | None:
    """`default: null`인 property의 씨앗. 정수이고 하한이 있으면 그 하한, 아니면 None.

    `number`는 제외한다 — null이 "제한 없음"을 뜻하는 선택 값(`portfolio.minimum_liquidity`,
    하한 `0`)을 하한으로 채우면 문서의 뜻이 바뀐다.
    """
    bound = node.get("minimum")
    if not isinstance(bound, int) or isinstance(bound, bool):
        return None
    return bound if _declared_type(node) == "integer" else None


def parameter_seeds(schema: dict[str, Any]) -> dict[str, int | None]:
    """`$defs`의 모든 `default: null` property → 씨앗(없으면 null). 이름은 `<정의>.<property>`."""
    seeds: dict[str, int | None] = {}
    for name, definition in schema.get("$defs", {}).items():
        for property_name, node in definition.get("properties", {}).items():
            if isinstance(node, dict) and node.get("default", _MISSING) is None:
                seeds[f"{name}.{property_name}"] = _seed_of(node)
    return dict(sorted(seeds.items()))


_MISSING = object()


def condition_templates() -> dict[str, Any]:
    """조건 틀 전부(어댑터로 거르지 않은 목록)."""
    return {"templates": [asdict(template) for template in CONDITION_TEMPLATES]}


def _indicator(
    node_id: str, predicate: str, true_value: float = 1, false_value: float = 0
) -> tuple[ExpressionNode, ...]:
    return (
        FieldNode(f"{predicate}_left", "price.adj_close", "field"),
        FieldNode(f"{predicate}_right", "price.close", "field"),
        ComparisonNode(
            predicate,
            FactorComparisonOperator.GREATER_THAN,
            f"{predicate}_left",
            f"{predicate}_right",
            "comparison",
        ),
        ConstantNode(f"{node_id}_true", true_value, "constant"),
        ConstantNode(f"{node_id}_false", false_value, "constant"),
        ConditionalNode(node_id, predicate, f"{node_id}_true", f"{node_id}_false", "conditional"),
    )


def _times(node_id: str, left: str, right: str) -> BinaryNode:
    return BinaryNode(node_id, BinaryOperator.MULTIPLY, left, right, "binary")


def condition_decomposition_cases() -> dict[str, Any]:
    """조건 분해의 사례마다 그래프와 backend 의 답(판정 노드 id, 곱의 왼쪽부터)."""
    a, b, c = _indicator("a", "a_p"), _indicator("b", "b_p"), _indicator("c", "c_p")
    graphs: dict[str, FactorGraph] = {
        "single_condition": FactorGraph(a, "a"),
        "product_of_two": FactorGraph((*a, *b, _times("all", "a", "b")), "all"),
        "left_deep_product": FactorGraph(
            (*a, *b, *c, _times("ab", "a", "b"), _times("all", "ab", "c")), "all"
        ),
        "right_deep_product": FactorGraph(
            (*a, *b, *c, _times("bc", "b", "c"), _times("all", "a", "bc")), "all"
        ),
        "same_condition_twice": FactorGraph((*a, _times("all", "a", "a")), "all"),
        "product_with_a_plain_term": FactorGraph((*a, _times("all", "a", "a_p_left")), "all"),
        "sum_of_conditions": FactorGraph(
            (*a, *b, BinaryNode("any", BinaryOperator.ADD, "a", "b", "binary")), "any"
        ),
        "conditional_with_other_values": FactorGraph(_indicator("a", "a_p", 1, -1), "a"),
        "swapped_one_and_zero": FactorGraph(_indicator("a", "a_p", 0, 1), "a"),
        "product_reading_itself": FactorGraph((*a, _times("all", "a", "all")), "all"),
        "missing_output": FactorGraph(a, "nowhere"),
        "plain_output": FactorGraph(a, "a_p_left"),
    }
    return {
        "cases": [
            {
                "name": name,
                "graph": asdict(graph),
                "predicate_node_ids": list(product_condition_node_ids(graph)),
            }
            for name, graph in graphs.items()
        ]
    }


def main() -> None:
    schema = strategy_document_schema()
    _write("runtime-schema.json", schema)
    _write("parameter-seeds.json", {"seeds": parameter_seeds(schema)})
    _write("run-environment-schema.json", run_environment_schema())
    _write("run-options-schema.json", backtest_run_options_schema())
    _write("condition-templates.json", condition_templates())
    _write("condition-decomposition.json", condition_decomposition_cases())
    operators = operator_definitions()
    _write(
        "operator-catalog.json",
        {
            "catalog_hash": operator_catalog_hash(operators),
            "operators": [asdict(definition) for definition in operators],
        },
    )


if __name__ == "__main__":
    main()
