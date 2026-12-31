import { describe, expect, it } from "vitest";

import type { Experiment } from "../../../shared/api";
import { experimentKindLabel } from "../model/experiment-kind";

type Design = Experiment["record"]["design"];

const design = (kind?: Design["kind"]): Design => ({
  kind,
  search: { axes: [] },
  parameter_values: {},
  windows: [],
});

describe("experimentKindLabel", () => {
  it.each([
    ["parameter_search", "파라미터 탐색"],
    ["capacity_sweep", "용량 확인"],
  ] as const)("설계 종류 %s 는 %s 다", (kind, label) => {
    expect(experimentKindLabel({ design: design(kind), source_run_id: null })).toBe(label);
  });

  it("출발 실행이 실린 실험은 설계 종류와 상관없이 튼튼한지 확인이다", () => {
    expect(
      experimentKindLabel({ design: design("parameter_search"), source_run_id: "run-1" }),
    ).toBe("튼튼한지 확인");
  });

  it("종류를 싣지 않은 기록은 실험이라고만 부른다", () => {
    expect(experimentKindLabel({ design: design() })).toBe("실험");
  });
});
