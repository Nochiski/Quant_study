import { describe, expect, it } from "vitest";

import { factorExpressions } from "../model/factor-expressions";

const names = { field: (id: string) => (id === "price.adj_close" ? "조정 종가" : null) };

describe("factorExpressions", () => {
  it("팩터마다 출력 노드의 식을 읽고, 이름이 없으면 팩터 id 를 쓴다", () => {
    const tree = {
      factors: [
        {
          factor_id: "trend",
          label: "추세",
          graph: {
            output_node_id: "average",
            nodes: [
              { kind: "field", node_id: "price", field_id: "price.adj_close" },
              { kind: "time_series", node_id: "average", operator: "ema", input_node_id: "price", window: 20 },
            ],
          },
        },
        {
          factor_id: "raw",
          graph: { output_node_id: "price", nodes: [{ kind: "field", node_id: "price", field_id: "price.volume" }] },
        },
      ],
    };

    expect(factorExpressions(tree, names)).toEqual([
      { factorId: "trend", label: "추세", expression: "조정 종가의 20일 지수이동평균" },
      { factorId: "raw", label: "raw", expression: "price.volume" },
    ]);
  });

  it("고치는 도중이라 그래프가 덜 적힌 팩터는 건너뛴다", () => {
    expect(
      factorExpressions(
        { factors: [{ factor_id: "half", graph: { nodes: [{ kind: "field" }] } }, null, { label: "이름만" }] },
        names,
      ),
    ).toEqual([]);
    expect(factorExpressions(null, names)).toEqual([]);
  });
});
