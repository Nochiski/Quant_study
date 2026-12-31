import { describe, expect, it } from "vitest";

import type { FactorGraph } from "../../../shared/api";
import { messages } from "../../../shared/config";
import { joinConditions, readNodeExpression } from "../model/node-expression";

const names = {
  field: (id: string) => (id === "price.adj_close" ? "조정 종가" : null),
};

const graph: FactorGraph = {
  output_node_id: "both",
  nodes: [
    { kind: "field", node_id: "price", field_id: "price.adj_close" },
    { kind: "field", node_id: "volume", field_id: "price.volume" },
    { kind: "time_series", node_id: "fast", operator: "ema", input_node_id: "price", window: 5 },
    { kind: "time_series", node_id: "slow", operator: "ema", input_node_id: "price", window: 25 },
    { kind: "comparison", node_id: "above", operator: "gt", left_node_id: "fast", right_node_id: "slow" },
    { kind: "constant", node_id: "one", value: 1 },
    { kind: "constant", node_id: "zero", value: 0 },
    {
      kind: "conditional",
      node_id: "first",
      predicate_node_id: "above",
      true_node_id: "one",
      false_node_id: "zero",
    },
    { kind: "time_series", node_id: "slope", operator: "momentum", input_node_id: "slow", window: 6 },
    { kind: "comparison", node_id: "rising", operator: "gte", left_node_id: "slope", right_node_id: "zero" },
    { kind: "binary", node_id: "spread", operator: "subtract", left_node_id: "fast", right_node_id: "slow" },
    { kind: "binary", node_id: "ratio", operator: "divide", left_node_id: "spread", right_node_id: "slow" },
    { kind: "binary", node_id: "loop", operator: "add", left_node_id: "loop", right_node_id: "missing" },
    { kind: "binary", node_id: "both", operator: "multiply", left_node_id: "first", right_node_id: "first" },
  ],
};

describe("readNodeExpression", () => {
  it("이동평균 비교를 필드 이름과 기간으로 읽는다", () => {
    expect(readNodeExpression(graph, "above", names)).toBe(
      "조정 종가의 5일 지수이동평균 > 조정 종가의 25일 지수이동평균",
    );
    expect(readNodeExpression(graph, "rising", names)).toBe(
      "조정 종가의 25일 지수이동평균의 6일 수익률 ≥ 0",
    );
  });

  it("1 · 0 을 내는 조건 노드는 그 판정으로 읽는다", () => {
    expect(readNodeExpression(graph, "first", names)).toBe(
      readNodeExpression(graph, "above", names),
    );
  });

  it("조건끼리의 곱은 「이고」로 읽는다", () => {
    expect(readNodeExpression(graph, "both", names)).toBe(
      "조정 종가의 5일 지수이동평균 > 조정 종가의 25일 지수이동평균 이고 " +
        "조정 종가의 5일 지수이동평균 > 조정 종가의 25일 지수이동평균",
    );
  });

  it("사칙연산의 항이 사칙연산이면 괄호로 묶는다", () => {
    expect(readNodeExpression(graph, "ratio", names)).toBe(
      "(조정 종가의 5일 지수이동평균 − 조정 종가의 25일 지수이동평균) ÷ 조정 종가의 25일 지수이동평균",
    );
  });

  it("이름을 모르는 필드 · 없는 참조 · 순환은 id 로 물러난다", () => {
    expect(readNodeExpression(graph, "volume", names)).toBe("price.volume");
    expect(readNodeExpression(graph, "loop", names)).toBe("loop + missing");
    expect(readNodeExpression(graph, "nowhere", names)).toBe("nowhere");
  });

  it("편집 중이라 연산 칸이 비었거나 모르는 값이면 그 노드 이름으로 물러난다", () => {
    // reason: 저장 전 문서는 생성 타입이 허용하지 않는 값을 가질 수 있다.
    const editing = {
      output_node_id: "above",
      nodes: [
        ...graph.nodes.filter((node) => node.node_id !== "above"),
        { kind: "comparison", node_id: "above", operator: "", left_node_id: "fast", right_node_id: "slow" },
      ],
    } as unknown as FactorGraph;

    expect(readNodeExpression(editing, "above", names)).toBe("above");
    expect(readNodeExpression(editing, "first", names)).toBe("above");
  });

  it("편집 중이라 입력 칸이 비었거나 노드 종류를 모르면 문장이 비지 않는다", () => {
    // reason: 저장 전 문서는 생성 타입이 허용하지 않는 값을 가질 수 있다.
    const editing = {
      output_node_id: "first",
      nodes: [
        { kind: "constant", node_id: "one", value: 1 },
        { kind: "constant", node_id: "zero", value: 0 },
        { kind: "conditional", node_id: "first", predicate_node_id: "", true_node_id: "one", false_node_id: "zero" },
        { kind: "conditional", node_id: "second", true_node_id: "one", false_node_id: "zero" },
        { kind: "future_kind", node_id: "odd" },
        { kind: "conditional", node_id: "third", predicate_node_id: "odd", true_node_id: "one", false_node_id: "zero" },
      ],
    } as unknown as FactorGraph;

    expect(readNodeExpression(editing, "first", names)).toBe("(빈 입력)");
    expect(readNodeExpression(editing, "second", names)).toBe("(빈 입력)");
    expect(readNodeExpression(editing, "third", names)).toBe("odd");
  });

  it("조건 여럿은 「이고」로 잇는다", () => {
    expect(joinConditions(["A > B", "C ≥ 0"])).toBe("A > B 이고 C ≥ 0");
  });

  it("한 · 영 문구가 같은 자리표시자를 쓴다", () => {
    const placeholders = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    for (const key of Object.keys(messages.ko).filter((item) =>
      item.startsWith("strategy.expression."),
    ) as (keyof typeof messages.ko)[])
      expect(placeholders(messages.en[key]), key).toEqual(placeholders(messages.ko[key]));
  });
});
