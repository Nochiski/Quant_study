import { readNodeExpression, type ExpressionNames } from "../../../entities/strategy";
import type { FactorGraph } from "../../../shared/api";

export type FactorExpression = { factorId: string; label: string; expression: string };

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** parse tree 의 그래프가 식으로 읽을 만한 모양인가(고치는 도중의 문서는 칸이 비어 있을 수 있다). */
const readableGraph = (graph: unknown): graph is FactorGraph =>
  isRecord(graph) &&
  typeof graph.output_node_id === "string" &&
  Array.isArray(graph.nodes) &&
  graph.nodes.every(
    (node) => isRecord(node) && typeof node.node_id === "string" && typeof node.kind === "string",
  );

/**
 * parse tree 의 팩터마다 출력 노드를 사람이 읽는 식으로 푼다. 요약 문장이 팩터 이름만 말하는 자리를 보완한다 —
 * 「진입 조건」이 무엇을 견주는지 그래프를 열지 않고 읽는다. 읽을 수 없는 팩터(고치는 도중)는 건너뛴다.
 */
export const factorExpressions = (tree: unknown, names: ExpressionNames): FactorExpression[] => {
  const factors = isRecord(tree) && Array.isArray(tree.factors) ? tree.factors : [];
  return factors.flatMap((factor): FactorExpression[] => {
    if (!isRecord(factor) || typeof factor.factor_id !== "string" || !readableGraph(factor.graph))
      return [];
    return [
      {
        factorId: factor.factor_id,
        label: typeof factor.label === "string" && factor.label !== "" ? factor.label : factor.factor_id,
        expression: readNodeExpression(factor.graph, factor.graph.output_node_id, names),
      },
    ];
  });
};
