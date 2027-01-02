"""팩터 출력이 「조건들의 곱」인 그래프에서 조건을 가려낸다.

조건 하나는 참이면 1 · 거짓이면 0 을 내는 조건 노드(`conditional`)이고, 여러 조건은 곱으로 묶는다 —
모두 참일 때만 1 이다. 진입 조건 팩터가 이 모양이다. 화면이 조건 목록을 보이고 두 버전의 조건
차이를 말할 때 이 분해를 읽는다. 값은 계산하지 않는다.

편집 중인 문서를 그 자리에서 읽어야 하는 화면(레시피의 조건 목록)은 같은 판정을 frontend 에 한 벌
더 둔다(`entities/strategy/model/node-expression.ts` 의 `productConditions`). 규칙을 바꾸면 두 곳을
함께 바꾼다 — fixture `strategy_documents/condition-decomposition.json` 의 사례가 둘을 묶는다.
"""

from __future__ import annotations

from ._nodes import BinaryNode, BinaryOperator, ConditionalNode, ConstantNode, FactorGraph


def product_condition_node_ids(graph: FactorGraph) -> tuple[str, ...]:
    """출력이 0/1 조건 노드들의 곱이면 각 조건의 판정 노드 id 를 곱의 왼쪽부터 돌려준다.

    조건 하나짜리 출력도 조건이다. 곱에 0/1 조건이 아닌 항이 하나라도 있으면 빈 튜플이다 — 일부만
    조건으로 말하면 나머지 항이 점수에 주는 영향을 빠뜨린다.
    """
    nodes = {node.node_id: node for node in graph.nodes}
    predicates: list[str] = []
    visiting: set[str] = set()

    def collect(node_id: str) -> bool:
        # 선언이 잘못된 순환 그래프에서도 끝나게 한다(검증은 다른 owner 가 한다).
        if node_id in visiting:
            return False
        node = nodes.get(node_id)
        if isinstance(node, BinaryNode) and node.operator is BinaryOperator.MULTIPLY:
            visiting.add(node_id)
            matched = collect(node.left_node_id) and collect(node.right_node_id)
            visiting.discard(node_id)
            return matched
        if isinstance(node, ConditionalNode):
            true_node = nodes.get(node.true_node_id)
            false_node = nodes.get(node.false_node_id)
            if (
                isinstance(true_node, ConstantNode)
                and isinstance(false_node, ConstantNode)
                and true_node.value == 1
                and false_node.value == 0
            ):
                predicates.append(node.predicate_node_id)
                return True
        return False

    return tuple(predicates) if collect(graph.output_node_id) else ()
