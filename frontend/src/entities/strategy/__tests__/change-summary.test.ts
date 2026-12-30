import { describe, expect, it } from "vitest";

import type { DiffEntry, FactorGraph, StrategySpec } from "../../../shared/api";
import { summarizeChanges } from "../model/change-summary";

const names = {
  field: (id: string) =>
    ({ "price.adj_close": "조정 종가", "price.market_cap": "시가총액" })[id] ?? null,
};

const indicator = (id: string, predicate: string) =>
  [
    { kind: "constant", node_id: `${id}_1`, value: 1 },
    { kind: "constant", node_id: `${id}_0`, value: 0 },
    {
      kind: "conditional",
      node_id: id,
      predicate_node_id: predicate,
      true_node_id: `${id}_1`,
      false_node_id: `${id}_0`,
    },
  ] as const;

const entryGraph = (slow: number): FactorGraph => ({
  output_node_id: "first",
  nodes: [
    { kind: "field", node_id: "price", field_id: "price.adj_close" },
    { kind: "time_series", node_id: "fast", operator: "ema", input_node_id: "price", window: 5 },
    { kind: "time_series", node_id: "slow", operator: "ema", input_node_id: "price", window: slow },
    { kind: "comparison", node_id: "above", operator: "gt", left_node_id: "fast", right_node_id: "slow" },
    ...indicator("first", "above"),
  ],
});

const spec = (slow: number, overrides: Partial<StrategySpec> = {}): StrategySpec =>
  ({
    title: "정배열",
    eligibility: { rules: [{ field_id: "price.market_cap", operator: "gte", value: 1000 }] },
    factors: [{ factor_id: "entry", label: "진입 조건", direction: "high", graph: entryGraph(slow) }],
    portfolio: { selection_count: 30 },
    ...overrides,
  }) as unknown as StrategySpec;

const changed = (pointer: string, before: unknown, after: unknown): DiffEntry => ({
  pointer,
  kind: "changed",
  before,
  after,
});

describe("summarizeChanges", () => {
  it("그래프 노드 여러 줄의 차이를 조건 추가 · 삭제 한 쌍으로 묶는다", () => {
    const items = summarizeChanges(
      [
        changed("/factors/0/graph/nodes/2/window", 25, 60),
        changed("/factors/0/graph/nodes/2/node_id", "slow", "slower"),
      ],
      {
        base: spec(25),
        target: spec(60),
        conditions: {
          base: [{ factor_id: "entry", conditions: [{ node_id: "above", fingerprint: "a" }] }],
          target: [{ factor_id: "entry", conditions: [{ node_id: "above", fingerprint: "b" }] }],
        },
        names,
      },
    );

    expect(items).toEqual([
      {
        area: "알파 팩터",
        text: "진입 조건: 조건 추가 — 조정 종가의 5일 지수이동평균 > 조정 종가의 60일 지수이동평균",
      },
      {
        area: "알파 팩터",
        text: "진입 조건: 조건 삭제 — 조정 종가의 5일 지수이동평균 > 조정 종가의 25일 지수이동평균",
      },
    ]);
  });

  it("조건 분해가 없으면 식 전체의 이전 → 이후를 말한다", () => {
    const items = summarizeChanges([changed("/factors/0/graph/nodes/2/window", 25, 60)], {
      base: spec(25),
      target: spec(60),
      conditions: null,
      names,
    });

    expect(items).toEqual([
      {
        area: "알파 팩터",
        text:
          "진입 조건: 조정 종가의 5일 지수이동평균 > 조정 종가의 25일 지수이동평균 → " +
          "조정 종가의 5일 지수이동평균 > 조정 종가의 60일 지수이동평균",
      },
    ]);
  });

  it("거르기 규칙과 단계 설정은 필드 이름과 값으로 말한다", () => {
    const base = spec(25);
    const target = spec(25, {
      eligibility: { rules: [{ field_id: "price.market_cap", operator: "gte", value: 5000 }] },
    } as Partial<StrategySpec>);

    const items = summarizeChanges(
      [
        changed("/eligibility/rules/0/value", 1000, 5000),
        changed("/portfolio/selection_count", 30, 20),
        { pointer: "/exit/hold_factor_id", kind: "added", before: null, after: "entry" },
        changed("/description", "", "의도를 적음"),
      ],
      { base, target, conditions: null, names },
    );

    expect(items.map((item) => item.text)).toEqual([
      "거르기 규칙: 시가총액 ≥ 1000 → 시가총액 ≥ 5000",
      expect.stringMatching(/: 30 → 20$/),
      expect.stringMatching(/: 진입 조건 설정$/),
      "전략 설명:  → 의도를 적음",
    ]);
    expect(items.map((item) => item.area)).toEqual([
      "유니버스",
      "포트폴리오 구성",
      "청산 규칙",
      "문서",
    ]);
  });
});
