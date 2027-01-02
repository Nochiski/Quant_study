import type { FactorGraph } from "../../../shared/api";
import {
  t,
  tFill,
  tOptional,
  type MessageKey,
} from "../../../shared/config";

type GraphNode = FactorGraph["nodes"][number];

/** 식에 넣을 이름 풀이. 모르면 null 이고 id 를 그대로 보인다. */
export type ExpressionNames = {
  field: (fieldId: string) => string | null;
};

/** 조건 여럿을 한 문장으로 잇는다(「A 이고 B」). */
export const joinConditions = (conditions: readonly string[]): string =>
  conditions.join(t("strategy.expression.and"));

const INFIX: ReadonlySet<GraphNode["kind"]> = new Set(["binary", "comparison"]);

/** 참이면 1 · 거짓이면 0 을 내는 조건 노드인가. 그 판정 노드가 곧 조건이다. */
const indicatorPredicate = (
  node: GraphNode,
  nodes: ReadonlyMap<string, GraphNode>,
): string | null => {
  if (node.kind !== "conditional") return null;
  const whenTrue = nodes.get(node.true_node_id);
  const whenFalse = nodes.get(node.false_node_id);
  return whenTrue?.kind === "constant" &&
    whenFalse?.kind === "constant" &&
    whenTrue.value === 1 &&
    whenFalse.value === 0
    ? node.predicate_node_id
    : null;
};

/** 「조건들의 곱」의 조건 하나. `parent` 는 이 조건을 곱으로 묶은 노드와 그 입력 칸이고, 조건 하나짜리면 null 이다. */
export type ProductCondition = {
  conditionNodeId: string;
  predicateNodeId: string;
  parent: { nodeId: string; side: "left_node_id" | "right_node_id" } | null;
};

/** `startId` 가 1 · 0 조건 노드이거나 그런 노드끼리의 곱이면 그 조건을 곱의 왼쪽부터, 아니면 빈 배열. */
const conditionsUnder = (
  nodes: ReadonlyMap<string, GraphNode>,
  startId: string,
): ProductCondition[] => {
  const found: ProductCondition[] = [];
  const visiting = new Set<string>();
  const collect = (id: string, parent: ProductCondition["parent"]): boolean => {
    const node = nodes.get(id);
    if (node === undefined || visiting.has(id)) return false;
    if (node.kind === "binary" && node.operator === "multiply") {
      visiting.add(id);
      const matched =
        collect(node.left_node_id, { nodeId: id, side: "left_node_id" }) &&
        collect(node.right_node_id, { nodeId: id, side: "right_node_id" });
      visiting.delete(id);
      return matched;
    }
    const predicate = indicatorPredicate(node, nodes);
    if (predicate === null) return false;
    found.push({ conditionNodeId: id, predicateNodeId: predicate, parent });
    return true;
  };
  return collect(startId, null) ? found : [];
};

/**
 * 출력이 1 · 0 조건 노드들의 곱이면 그 조건을 곱의 왼쪽부터 돌려준다. 곱에 조건이 아닌 항이 하나라도 있으면
 * 빈 배열이다. 정본은 backend `product_condition_node_ids`(`domain/factor/_conditions.py`)이고 이것은 편집 중인
 * 문서를 그 자리에서 읽어야 하는 화면(조건 목록)이 쓰는 같은 판정이다 — 두 구현은 backend 가 내보낸 사례
 * (`condition-decomposition.json`)를 각자 풀어 같은 답을 내야 한다.
 */
export const productConditions = (graph: FactorGraph): ProductCondition[] =>
  conditionsUnder(
    new Map(graph.nodes.map((node) => [node.node_id, node])),
    graph.output_node_id,
  );

/**
 * 팩터 그래프의 한 노드를 사람이 읽는 식으로 푼다(「조정 종가의 5일 지수이동평균 > 조정 종가의 25일
 * 지수이동평균」). 값은 계산하지 않는다 — 문서에 적힌 모양을 문장으로 옮길 뿐이다. 연산자마다 틀이
 * 하나씩 있고(`strategy.expression.*`), 없는 참조와 순환은 노드 이름으로 물러난다.
 */
export const readNodeExpression = (
  graph: FactorGraph,
  nodeId: string,
  names: ExpressionNames,
): string => {
  const nodes = new Map(graph.nodes.map((node) => [node.node_id, node]));
  const visiting = new Set<string>();

  const read = (id: string): string => {
    if (typeof id !== "string" || id === "")
      return t("strategy.expression.unset");
    const node = nodes.get(id);
    if (node === undefined || visiting.has(id)) return id;
    visiting.add(id);
    const text = readOne(node) ?? id;
    visiting.delete(id);
    return text;
  };

  const isCondition = (id: string): boolean =>
    conditionsUnder(nodes, id).length > 0;

  /** 사칙연산 · 비교의 항으로 들어가는 식. 같은 종류의 식이면 괄호로 묶는다. */
  const operand = (id: string): string => {
    const node = nodes.get(id);
    if (visiting.has(id)) return id;
    const text = read(id);
    return node !== undefined &&
      INFIX.has(node.kind) &&
      indicatorPredicate(node, nodes) === null
      ? `(${text})`
      : text;
  };

  /**
   * 연산자마다 틀이 하나씩 있다. 편집 중인 문서는 연산 칸이 비었거나 모르는 값일 수 있어, 틀이 없으면 노드
   * 이름으로 물러난다.
   */
  const phrase = (
    node: GraphNode,
    key: MessageKey,
    values: Readonly<Record<string, unknown>>,
  ): string => (tOptional(key) === null ? node.node_id : tFill(key, values));

  const readOne = (node: GraphNode): string | undefined => {
    switch (node.kind) {
      case "field":
        return names.field(node.field_id) ?? node.field_id;
      case "constant":
        return String(node.value);
      case "parameter":
        return node.parameter_id;
      case "unary":
        return phrase(node, `strategy.expression.unary.${node.operator}`, {
          input: operand(node.input_node_id),
          periods: node.periods ?? 1,
        });
      case "binary":
        // 1 · 0 조건끼리의 곱은 「모두 참」이다 — 곱셈 기호 대신 「이고」로 읽는다.
        if (node.operator === "multiply" && isCondition(node.node_id))
          return joinConditions([read(node.left_node_id), read(node.right_node_id)]);
        return phrase(node, `strategy.expression.binary.${node.operator}`, {
          left: operand(node.left_node_id),
          right: operand(node.right_node_id),
        });
      case "time_series": {
        const text = phrase(node, `strategy.expression.time_series.${node.operator}`, {
          input: operand(node.input_node_id),
          window: node.window,
        });
        return (node.lag ?? 0) > 0
          ? tFill("strategy.expression.lagged", { expression: text, lag: node.lag })
          : text;
      }
      case "cross_sectional":
        return phrase(node, `strategy.expression.cross_sectional.${node.operator}`, {
          input: operand(node.input_node_id),
        });
      case "group":
        return phrase(node, `strategy.expression.group.${node.operator}`, {
          input: operand(node.input_node_id),
          group: names.field(node.group_field_id) ?? node.group_field_id,
        });
      case "comparison":
        return phrase(node, `strategy.expression.comparison.${node.operator}`, {
          left: operand(node.left_node_id),
          right: operand(node.right_node_id),
        });
      case "conditional": {
        const predicate = indicatorPredicate(node, nodes);
        return predicate !== null
          ? read(predicate)
          : tFill("strategy.expression.conditional", {
              predicate: read(node.predicate_node_id),
              whenTrue: read(node.true_node_id),
              whenFalse: read(node.false_node_id),
            });
      }
      case "fill":
        return tFill("strategy.expression.fill", {
          input: operand(node.input_node_id),
          value: node.fill_value,
        });
      default:
        node satisfies never;
        return undefined;
    }
  };

  return read(nodeId);
};

