import { describe, expect, it } from "vitest";

import { productConditions } from "../../../entities/strategy";
import type { ConditionTemplate, FactorGraph } from "../../../shared/api";
import { parseSource, valueAtPointer } from "../../../shared/lib/yaml12";
import { readBackendFixture } from "../../../shared/testing/backend-fixtures";
import {
  conditionTransaction,
  projectConditionList,
  type ConditionOperation,
} from "../model/condition-list";
import type { JsonSchema } from "../model/schema-navigator";
import { applyToTree, planSourceOperations } from "../model/source-transactions";

const schema = JSON.parse(
  readBackendFixture("strategy_documents/runtime-schema.json"),
) as JsonSchema;
const { templates } = JSON.parse(
  readBackendFixture("strategy_documents/condition-templates.json"),
) as { templates: ConditionTemplate[] };
const template = (id: string) =>
  templates.find((item) => item.template_id === id)!;
const factor = "/factors/0";
const blank =
  '# 유지할 머리\nschema_version: "1.2"\ntitle: "조건"\nfactors:\n  - factor_id: entry\n    graph:\n      nodes: []\n      output_node_id: ""\nportfolio:\n  selection_count: 7 # 유지할 꼬리\n';

const treeOf = (source: string) => {
  const parsed = parseSource(source, "yaml");
  if (parsed.status !== "ok") throw new Error("원문이 파싱되지 않습니다");
  return parsed.tree;
};
const graphOf = (source: string) =>
  valueAtPointer(treeOf(source), `${factor}/graph`).value as {
    nodes: Record<string, unknown>[];
    output_node_id: string;
  };
const ids = (source: string) => graphOf(source).nodes.map((node) => node.node_id);
const conditionsOf = (source: string) =>
  projectConditionList(schema, treeOf(source), factor);

/** 연산을 원문에 적용한다. 원문 편집 결과가 tree 쪽 같은 연산의 결과와 같아야 한다. */
const apply = (source: string, operation: ConditionOperation): string => {
  const tree = treeOf(source);
  const frozen = JSON.stringify(tree);
  const result = conditionTransaction(tree, schema, factor, operation);
  if ("error" in result) throw new Error(result.error);
  expect(JSON.stringify(tree)).toBe(frozen);
  const plan = planSourceOperations(source, "yaml", result.ops);
  if (plan.status !== "ok") throw new Error(plan.reason);
  let expected = tree;
  for (const op of result.ops) expected = applyToTree(expected, op)!;
  expect(treeOf(plan.edit.nextSource)).toEqual(expected);
  return plan.edit.nextSource;
};
const add = (source: string, id: string) =>
  apply(source, { kind: "add", template: template(id) });

describe("productConditions", () => {
  const { cases } = JSON.parse(
    readBackendFixture("strategy_documents/condition-decomposition.json"),
  ) as {
    cases: { name: string; graph: FactorGraph; predicate_node_ids: string[] }[];
  };

  it.each(cases.map((item) => [item.name, item] as const))(
    "backend 조건 분해와 같은 답을 낸다: %s",
    (_name, item) => {
      expect(
        productConditions(item.graph).map(
          (condition) => condition.predicateNodeId,
        ),
      ).toEqual(item.predicate_node_ids);
    },
  );
});

describe("조건 목록", () => {
  it.each(templates.map((item) => [item.template_id]))(
    "빈 그래프에 틀 %s 을 넣으면 그 틀의 조건 수만큼 조건이 된다",
    (id) => {
      const added = add(blank, id);

      expect(conditionsOf(added)).toHaveLength(
        template(id).condition_node_ids.length,
      );
      expect(added.startsWith("# 유지할 머리\n")).toBe(true);
      expect(added).toContain("selection_count: 7 # 유지할 꼬리");
    },
  );

  it("기본값과 같은 설정은 문서에 적지 않는다", () => {
    const added = add(blank, "moving_average_order");

    expect(graphOf(added).nodes.find((node) => node.node_id === "fast")).toEqual({
      kind: "time_series",
      node_id: "fast",
      operator: "ema",
      input_node_id: "close",
      window: 5,
    });
  });

  it("조건을 더하면 기존 출력과 곱으로 묶고, 겹치는 노드 이름은 새로 짓는다", () => {
    const one = add(blank, "moving_average_order");
    const two = add(one, "price_over_moving_average");

    expect(graphOf(one).output_node_id).toBe("order_ok");
    expect(ids(two)).toContain("close_2");
    expect(graphOf(two).nodes.at(-1)).toEqual({
      kind: "binary",
      node_id: "all",
      operator: "multiply",
      left_node_id: "order_ok",
      right_node_id: "above_ok",
    });
    expect(graphOf(two).output_node_id).toBe("all");
    expect(conditionsOf(two)!.map((item) => item.predicateNodeId)).toEqual([
      "fast_over_slow",
      "close_over_average",
    ]);
  });

  it("조건이 읽는 노드를 자기 것과 함께 쓰는 것으로 나눈다", () => {
    const aligned = add(blank, "moving_average_alignment");
    const nameOf = (pointer: string) =>
      valueAtPointer(treeOf(aligned), `${pointer}/node_id`).value;
    const [short, mid] = conditionsOf(aligned)!;

    expect(short!.own.map(nameOf)).toEqual(["short", "short_over_mid"]);
    expect(short!.shared.map(nameOf)).toEqual(["close", "mid"]);
    expect(mid!.own.map(nameOf)).toEqual(["long", "mid_over_long"]);
  });

  it("가운데 조건을 지우면 그 조건만 읽던 노드와 곱 노드가 빠지고 나머지가 이어진다", () => {
    const three = add(
      add(add(blank, "moving_average_order"), "price_over_moving_average"),
      "value_threshold",
    );
    const removed = apply(three, { kind: "remove", index: 1 });

    expect(conditionsOf(removed)!.map((item) => item.predicateNodeId)).toEqual([
      "fast_over_slow",
      "value_passes",
    ]);
    expect(ids(removed)).not.toContain("close_2");
    expect(ids(removed)).not.toContain("all");
    expect(graphOf(removed).nodes.at(-1)).toMatchObject({
      node_id: "all_2",
      left_node_id: "order_ok",
      right_node_id: "value_ok",
    });
    expect(graphOf(removed).output_node_id).toBe("all_2");
  });

  it("함께 쓰는 노드는 한 조건을 지워도 남는다", () => {
    const aligned = add(blank, "moving_average_alignment");
    const removed = apply(aligned, { kind: "remove", index: 0 });

    expect(ids(removed)).toEqual([
      "close",
      "mid",
      "long",
      "mid_over_long",
      "mid_ok_yes",
      "mid_ok_no",
      "mid_ok",
    ]);
    expect(graphOf(removed).output_node_id).toBe("mid_ok");
  });

  it("마지막 조건을 지우면 빈 그래프로 돌아간다", () => {
    const removed = apply(add(blank, "value_threshold"), {
      kind: "remove",
      index: 0,
    });

    expect(graphOf(removed)).toEqual({ nodes: [], output_node_id: "" });
    expect(conditionsOf(removed)).toBeNull();
  });

  it("조건들의 곱이 아닌 그래프에는 조건을 더하지 않는다", () => {
    const chain = blank.replace(
      'nodes: []\n      output_node_id: ""',
      "nodes:\n        - { kind: field, node_id: close, field_id: price.adj_close }\n      output_node_id: close",
    );

    expect(conditionsOf(chain)).toBeNull();
    expect(
      conditionTransaction(treeOf(chain), schema, factor, {
        kind: "add",
        template: template("value_threshold"),
      }),
    ).toEqual({ error: "not-conditions" });
  });

  it("곱에 조건이 아닌 항이 섞이면 조건 목록으로 읽지 않는다", () => {
    const mixed = add(blank, "value_threshold").replace(
      "output_node_id: value_ok",
      "output_node_id: value",
    );

    expect(conditionsOf(mixed)).toBeNull();
  });

  it.each([
    ["graph 키가 없는 팩터", "  - factor_id: entry\n"],
    ["graph 가 값 없이 적힌 팩터", "  - factor_id: entry\n    graph:\n"],
    [
      "nodes 가 값 없이 적힌 팩터",
      '  - factor_id: entry\n    graph:\n      nodes:\n      output_node_id: ""\n',
    ],
    [
      "output_node_id 가 값 없이 적힌 팩터",
      "  - factor_id: entry\n    graph:\n      nodes: []\n      output_node_id:\n",
    ],
    ["output_node_id 가 없는 팩터", "  - factor_id: entry\n    graph:\n      nodes: []\n"],
  ])("%s 도 조건으로 시작한다", (_name, factorSource) => {
    const source = `schema_version: "1.2"\ntitle: "조건"\nfactors:\n${factorSource}portfolio:\n  selection_count: 7\n`;
    const added = add(source, "moving_average_alignment");

    expect(conditionsOf(added)).toHaveLength(2);
    expect(graphOf(added).output_node_id).toBe("all");
    expect(added).toContain("selection_count: 7");
  });

  it("출력에 닿지 않는 노드가 읽는 노드는 조건을 지워도 남긴다", () => {
    const two = add(add(blank, "moving_average_order"), "value_threshold");
    const withOrphan = two.replace(
      "      output_node_id: all",
      "        - { kind: time_series, node_id: orphan, operator: mean, input_node_id: fast, window: 3 }\n      output_node_id: all",
    );
    expect(ids(withOrphan)).toContain("orphan");

    const removed = apply(withOrphan, { kind: "remove", index: 0 });

    expect(ids(removed)).toEqual(
      expect.arrayContaining(["orphan", "fast", "close"]),
    );
    expect(ids(removed)).not.toContain("slow");
    expect(ids(removed)).not.toContain("order_ok");
    expect(graphOf(removed).output_node_id).toBe("value_ok");
  });

  it.each([
    ["graph 가 글자", "    graph: foo\n"],
    ["nodes 가 mapping", "    graph:\n      nodes: { a: 1 }\n"],
    ["output_node_id 가 목록", "    graph:\n      nodes: []\n      output_node_id:\n        - x\n"],
    ["output_node_id 가 mapping", "    graph:\n      nodes: []\n      output_node_id: { a: 1 }\n"],
  ])("받지 못하는 그래프 모양(%s)은 던지지 않고 사유를 돌려준다", (_name, graphSource) => {
    const source = `schema_version: "1.2"\ntitle: "조건"\nfactors:\n  - factor_id: entry\n${graphSource}`;

    expect(
      conditionTransaction(treeOf(source), schema, factor, {
        kind: "add",
        template: template("moving_average_order"),
      }),
    ).toEqual({ error: "malformed-graph" });
  });
});
