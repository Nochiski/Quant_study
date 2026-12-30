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

  it("앞쪽 팩터를 지우면 위치가 밀린 포인터를 팩터 id 로 다시 짝지어 지운 팩터를 말한다", () => {
    const factor = (factor_id: string, label: string, field_id: string) => ({
      factor_id,
      label,
      direction: "high",
      graph: { output_node_id: "value", nodes: [{ kind: "field", node_id: "value", field_id }] },
    });
    const base = spec(25, {
      factors: [factor("momentum", "모멘텀", "price.adj_close"), factor("value", "가치", "price.market_cap")],
    } as Partial<StrategySpec>);
    const target = spec(25, {
      factors: [factor("value", "가치", "price.market_cap")],
    } as Partial<StrategySpec>);

    // backend 의미 차이는 배열을 위치로 견준다: 0번이 바뀌고 1번이 삭제된 것으로 온다.
    const items = summarizeChanges(
      [
        changed("/factors/0/factor_id", "momentum", "value"),
        changed("/factors/0/graph/nodes/0/field_id", "price.adj_close", "price.market_cap"),
        changed("/factors/0/label", "모멘텀", "가치"),
        { pointer: "/factors/1", kind: "removed", before: {}, after: null },
      ],
      { base, target, conditions: null, names },
    );

    expect(items.map((item) => item.text)).toEqual(["팩터 삭제 — 모멘텀"]);
  });

  it("앞쪽 거르기 규칙을 지우면 지운 규칙을 말한다", () => {
    const rule = (field_id: string, value: number) => ({ field_id, operator: "gte", value });
    const base = spec(25, {
      eligibility: { rules: [rule("price.market_cap", 1000), rule("price.adj_close", 5)] },
    } as Partial<StrategySpec>);
    const target = spec(25, {
      eligibility: { rules: [rule("price.adj_close", 5)] },
    } as Partial<StrategySpec>);

    const items = summarizeChanges(
      [
        changed("/eligibility/rules/0/field_id", "price.market_cap", "price.adj_close"),
        changed("/eligibility/rules/0/value", 1000, 5),
        { pointer: "/eligibility/rules/1", kind: "removed", before: {}, after: null },
      ],
      { base, target, conditions: null, names },
    );

    expect(items.map((item) => item.text)).toEqual(["거르기 규칙 삭제 — 시가총액 ≥ 1000"]);
  });

  it("개수가 같아도 규칙은 문장으로 견준다: 교체는 빠진 것 · 생긴 것, 순서만 바뀌면 말하지 않는다", () => {
    const rule = (field_id: string, value: number) => ({ field_id, operator: "gte", value });
    const withRules = (...rules: unknown[]) =>
      spec(25, { eligibility: { rules } } as Partial<StrategySpec>);
    const entries = [
      changed("/eligibility/rules/0/field_id", "x", "y"),
      changed("/eligibility/rules/1/field_id", "y", "z"),
    ];

    const replaced = summarizeChanges(entries, {
      base: withRules(rule("price.market_cap", 1000), rule("price.adj_close", 5)),
      target: withRules(rule("price.adj_close", 5), rule("price.volume", 10)),
      conditions: null,
      names,
    });
    expect(replaced.map((item) => item.text)).toEqual([
      "거르기 규칙: 시가총액 ≥ 1000 → price.volume ≥ 10",
    ]);

    const reordered = summarizeChanges(entries, {
      base: withRules(rule("price.market_cap", 1000), rule("price.adj_close", 5)),
      target: withRules(rule("price.adj_close", 5), rule("price.market_cap", 1000)),
      conditions: null,
      names,
    });
    expect(reordered).toEqual([]);
  });

  it("팩터 id 만 바꾸면 id 변경 한 줄로, 순서만 바꾸면 순서가 바뀌었다고 말한다", () => {
    const factor = (factor_id: string, label: string, field_id: string) => ({
      factor_id,
      label,
      direction: "high",
      graph: { output_node_id: "value", nodes: [{ kind: "field", node_id: "value", field_id }] },
    });
    const withFactors = (...factors: unknown[]) => spec(25, { factors } as Partial<StrategySpec>);
    const entries = [changed("/factors/0/factor_id", "a", "b")];

    const renamed = summarizeChanges(entries, {
      base: withFactors(factor("m", "모멘텀", "price.adj_close")),
      target: withFactors(factor("mom", "모멘텀", "price.adj_close")),
      conditions: null,
      names,
    });
    expect(renamed.map((item) => item.text)).toEqual([expect.stringMatching(/^모멘텀 · .*: m → mom$/u)]);

    const reordered = summarizeChanges(entries, {
      base: withFactors(factor("m", "모멘텀", "price.adj_close"), factor("v", "가치", "price.market_cap")),
      target: withFactors(factor("v", "가치", "price.market_cap"), factor("m", "모멘텀", "price.adj_close")),
      conditions: null,
      names,
    });
    expect(reordered.map((item) => item.text)).toEqual(["팩터 순서가 바뀜"]);
  });
});
