/**
 * 조건 목록: 팩터 출력이 「조건들의 곱」인 그래프를 조건 하나씩 보이고 더하고 지운다. 조건 판정은
 * `productConditions`(backend 조건 분해와 같은 판정), 조건 틀의 그래프 모양은 backend 카탈로그, 노드 칸 표는
 * `nodeSlotsByKind`, 원문 보존은 `planSourceOperations` 가 소유한다. 여기서는 원문 연산만 만든다.
 */
import { productConditions } from "../../../entities/strategy";
import type { ConditionTemplate, FactorGraph } from "../../../shared/api";
import { valueAtPointer } from "../../../shared/lib/yaml12";
import {
  firstFreeNodeId,
  graphNodeIds,
  nodeSlotsByKind,
  setNodeField,
  settingShown,
  type NodeSlots,
} from "./graph-transactions";
import type { JsonSchema } from "./schema-navigator";
import { applyToTree, type SourceOperation } from "./source-transactions";

type GraphNode = FactorGraph["nodes"][number];
type ProductNode = Extract<GraphNode, { kind: "binary" }>;

export type ConditionItem = {
  /** 1 · 0 조건 노드의 pointer. */
  pointer: string;
  /** 1 · 0 조건 노드의 이름. 지우고 더해도 같은 조건을 가리킨다(pointer 는 자리가 당겨지면 바뀐다). */
  nodeId: string;
  predicateNodeId: string;
  /** 이 조건만 읽는 노드(조건 노드와 그 1 · 0 상수는 뺀다), 문서 순서. 숫자 · 필드를 고치는 칸이다. */
  own: string[];
  /** 다른 조건도 읽는 노드, 문서 순서. 고치면 그 조건도 함께 바뀐다. */
  shared: string[];
};

/** 조건 틀 카탈로그 요청의 상태. 화면이 「없다」와 「아직 모른다」를 구분해 말하게 한다. */
export type ConditionTemplatesState =
  | { status: "loading" }
  | { status: "unavailable" }
  | { status: "ready"; templates: readonly ConditionTemplate[] };

export type ConditionOperation =
  | { kind: "add"; template: ConditionTemplate }
  | { kind: "remove"; index: number };
export type ConditionFailure =
  "not-found" | "not-conditions" | "unknown-kind" | "malformed-graph";
export type ConditionTransaction =
  { ops: SourceOperation[] } | { error: ConditionFailure };

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

type Reading = {
  graph: FactorGraph;
  conditions: ReturnType<typeof productConditions>;
  /** 조건마다 그 조건이 읽는 노드의 문서 index(조건 노드 자신 포함). */
  reach: Set<number>[];
};

/** 이름이 없거나 겹친 그래프는 편집 대상의 정체성이 모호해 조건 목록으로 읽지 않는다. */
const read = (
  slots: ReadonlyMap<string, NodeSlots>,
  tree: unknown,
  factorPointer: string,
): Reading | null => {
  const graph = valueAtPointer(tree, `${factorPointer}/graph`).value;
  if (!isRecord(graph) || !Array.isArray(graph.nodes)) return null;
  const nodes: unknown[] = graph.nodes;
  const ids = nodes.map((node) => (isRecord(node) ? node.node_id : undefined));
  if (
    ids.some((id) => typeof id !== "string" || id === "") ||
    new Set(ids).size !== ids.length
  )
    return null;
  // reason: 위에서 노드가 이름 있는 record 임을 확인했다. 나머지 칸은 종류를 견준 뒤에만 읽는다.
  const typed = graph as unknown as FactorGraph;
  const conditions = productConditions(typed);
  if (conditions.length === 0) return null;
  const reach = conditions.map(({ conditionNodeId }) => {
    const seen = new Set<number>();
    const visit = (id: unknown) => {
      const index = ids.indexOf(id);
      if (index < 0 || seen.has(index)) return;
      seen.add(index);
      const node = nodes[index] as Record<string, unknown>;
      for (const { key } of slots.get(String(node.kind))?.inputs ?? [])
        visit(node[key]);
    };
    visit(conditionNodeId);
    return seen;
  });
  return { graph: typed, conditions, reach };
};

/** 팩터 그래프가 조건들의 곱이면 조건 목록, 아니면 null. */
export const projectConditionList = (
  schema: JsonSchema,
  tree: unknown,
  factorPointer: string,
): ConditionItem[] | null => {
  const reading = read(nodeSlotsByKind(schema), tree, factorPointer);
  if (reading === null) return null;
  const { graph, conditions, reach } = reading;
  const pointerOf = (index: number) => `${factorPointer}/graph/nodes/${index}`;
  const indexOf = (id: string) =>
    graph.nodes.findIndex((node) => node.node_id === id);
  return conditions.map((condition, position) => {
    const node = graph.nodes[indexOf(condition.conditionNodeId)]!;
    const indicator = new Set([
      indexOf(condition.conditionNodeId),
      ...(node.kind === "conditional"
        ? [indexOf(node.true_node_id), indexOf(node.false_node_id)]
        : []),
    ]);
    const parts = [...reach[position]!]
      .filter((index) => !indicator.has(index))
      .sort((a, b) => a - b);
    const elsewhere = (index: number) =>
      reach.some((other, at) => at !== position && other.has(index));
    return {
      pointer: pointerOf(indexOf(condition.conditionNodeId)),
      nodeId: condition.conditionNodeId,
      predicateNodeId: condition.predicateNodeId,
      own: parts.filter((index) => !elsewhere(index)).map(pointerOf),
      shared: parts.filter(elsewhere).map(pointerOf),
    };
  });
};

/** 틀의 노드를 문서에 넣을 모양으로 옮긴다: 새 이름, 이어진 입력, 기본값과 같은 설정은 적지 않는다. */
const documentNode = (
  node: GraphNode,
  slots: NodeSlots,
  rename: ReadonlyMap<string, string>,
): Record<string, unknown> => {
  const source: Record<string, unknown> = node;
  const value: Record<string, unknown> = {
    kind: node.kind,
    node_id: rename.get(node.node_id),
  };
  if (slots.operator !== null) value[slots.operator] = source[slots.operator];
  for (const { key } of slots.inputs)
    value[key] = rename.get(String(source[key]));
  for (const { key, facts } of slots.settings)
    if (settingShown(source[key], facts.defaultValue)) value[key] = source[key];
  return value;
};

/** 여러 연산의 pointer 는 앞 연산을 반영한 tree 기준이다. 이 tree 는 계획 중에만 존재한다. */
export const conditionTransaction = (
  tree: unknown,
  schema: JsonSchema,
  factorPointer: string,
  operation: ConditionOperation,
): ConditionTransaction => {
  const factor = valueAtPointer(tree, factorPointer).value;
  if (!isRecord(tree) || !isRecord(factor)) return { error: "not-found" };
  const slots = nodeSlotsByKind(schema);
  const graphPointer = `${factorPointer}/graph`;
  const nodesPointer = `${graphPointer}/nodes`;
  const reading = read(slots, tree, factorPointer);
  let current = tree;
  const ops: SourceOperation[] = [];
  // 손으로 쓴 문서는 `graph` 아래가 어떤 모양이든 될 수 있다. 받지 못하는 모양은 던지지 않고 사유로 돌려준다 —
  // 던지면 단추가 아무 말 없이 끝난다.
  let malformed = false;
  const emit = (op: SourceOperation): void => {
    const next = malformed ? null : applyToTree(current, op);
    if (next === null) {
      malformed = true;
      return;
    }
    current = next;
    ops.push(op);
  };
  const finish = (expected: number): ConditionTransaction => {
    if (malformed) return { error: "malformed-graph" };
    return (projectConditionList(schema, current, factorPointer)?.length ??
      0) === expected
      ? { ops }
      : { error: "not-conditions" };
  };

  if (operation.kind === "remove") {
    const target = reading?.conditions[operation.index];
    if (reading === undefined || reading === null || target === undefined)
      return { error: "not-found" };
    const { graph, conditions, reach } = reading;
    const indexOf = (id: string) =>
      graph.nodes.findIndex((node) => node.node_id === id);
    const parentIndex =
      target.parent === null ? -1 : indexOf(target.parent.nodeId);
    // 지우는 것은 이 조건만 읽던 노드다. 다른 조건이나 출력에 닿지 않는 노드가 읽는 것은 남긴다.
    const kept = new Set<number>();
    const keep = (index: number) => {
      if (index < 0 || index === parentIndex || kept.has(index)) return;
      kept.add(index);
      const node: Record<string, unknown> = graph.nodes[index]!;
      for (const { key } of slots.get(String(node.kind))?.inputs ?? [])
        keep(indexOf(String(node[key])));
    };
    const own = reach[operation.index]!;
    graph.nodes.forEach((_, index) => {
      if (
        !own.has(index) ||
        reach.some((other, at) => at !== operation.index && other.has(index))
      )
        keep(index);
    });
    const doomed = new Set([...own].filter((index) => !kept.has(index)));
    if (target.parent === null) {
      emit(setNodeField(current, graphPointer, "output_node_id", ""));
    } else {
      const parent = graph.nodes[parentIndex] as ProductNode;
      const sibling =
        target.parent.side === "left_node_id"
          ? parent.right_node_id
          : parent.left_node_id;
      // 곱 노드를 읽던 자리(위쪽 곱 또는 출력)가 남은 쪽을 바로 읽게 한다.
      if (graph.output_node_id === parent.node_id)
        emit(setNodeField(current, graphPointer, "output_node_id", sibling));
      graph.nodes.forEach((node, index) => {
        if (index === parentIndex) return;
        const record: Record<string, unknown> = node;
        for (const { key } of slots.get(node.kind)?.inputs ?? [])
          if (record[key] === parent.node_id)
            emit(
              setNodeField(current, `${nodesPointer}/${index}`, key, sibling),
            );
      });
      doomed.add(parentIndex);
    }
    for (const index of [...doomed].sort((a, b) => b - a))
      emit({ kind: "remove", pointer: `${nodesPointer}/${index}` });
    return finish(conditions.length - 1);
  }

  const graph = factor.graph;
  const taken = new Set(graphNodeIds(tree, factorPointer));
  if (
    reading === null &&
    isRecord(graph) &&
    Array.isArray(graph.nodes) &&
    graph.nodes.length > 0
  )
    return { error: "not-conditions" };
  const claim = (base: string): string => {
    const id = firstFreeNodeId(taken, base);
    taken.add(id);
    return id;
  };
  const { template } = operation;
  const rename = new Map(
    template.nodes.map((node) => [node.node_id, claim(node.node_id)]),
  );
  const added: Record<string, unknown>[] = [];
  for (const node of template.nodes) {
    const own = slots.get(node.kind);
    if (own === undefined) return { error: "unknown-kind" };
    added.push(documentNode(node, own, rename));
  }
  let output = reading === null ? null : reading.graph.output_node_id;
  for (const conditionId of template.condition_node_ids) {
    const condition = rename.get(conditionId);
    if (condition === undefined) return { error: "not-found" };
    if (output === null) {
      output = condition;
      continue;
    }
    const product: ProductNode = {
      kind: "binary",
      node_id: claim("all"),
      operator: "multiply",
      left_node_id: output,
      right_node_id: condition,
    };
    added.push(product);
    output = product.node_id;
  }
  if (output === null) return { error: "not-found" };
  // 값 없이 적힌 키(`graph:` · `nodes:` · `output_node_id:`)는 그 키를 채우는 연산으로 낸다 — 이미 있는 키를 다시
  // 넣거나 빈 값을 스칼라로 바꾸는 연산은 원문 계획이 받지 않는다.
  if (graph === undefined) {
    emit({
      kind: "insert-key",
      parentPointer: factorPointer,
      key: "graph",
      value: { nodes: added, output_node_id: output },
    });
    return finish(template.condition_node_ids.length);
  }
  if (!isRecord(graph) && graph !== null) return { error: "malformed-graph" };
  const nodes = isRecord(graph) ? graph.nodes : undefined;
  if (nodes === undefined)
    emit({
      kind: "insert-key",
      parentPointer: graphPointer,
      key: "nodes",
      value: added,
    });
  else if (nodes === null || Array.isArray(nodes))
    for (const value of added)
      emit({ kind: "insert-item", parentPointer: nodesPointer, value });
  else return { error: "malformed-graph" };
  const written = isRecord(graph) ? graph.output_node_id : undefined;
  if (written === null)
    emit({ kind: "remove", pointer: `${graphPointer}/output_node_id` });
  if (written !== output)
    emit(setNodeField(current, graphPointer, "output_node_id", output));
  return finish(
    (reading?.conditions.length ?? 0) + template.condition_node_ids.length,
  );
};
