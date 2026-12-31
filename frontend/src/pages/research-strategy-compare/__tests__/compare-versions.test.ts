import { describe, expect, it } from "vitest";

import type { BacktestRunSummary } from "../../../shared/api";
import { comparisonGroups, groupRuns, parseVersions } from "../model/compare-versions";

const run = (
  runId: string,
  revision: number,
  environmentHash: string | null,
  createdAt: string,
  status = "completed",
): BacktestRunSummary =>
  ({
    kind: "single",
    run: { run_id: runId, status, created_at: createdAt },
    strategy_provenance: { kind: "saved_revision", strategy_id: "s1", revision },
    conditions:
      environmentHash === null
        ? null
        : {
            start: "2024-01-02",
            end: "2024-12-30",
            universe_id: "krx.all",
            environment_hash: "env",
            comparison_key: environmentHash,
          },
  }) as unknown as BacktestRunSummary;

describe("parseVersions", () => {
  it("겹친 값과 숫자가 아닌 값을 버리고 오름차순으로 돌려준다", () => {
    expect(parseVersions("3,1,x,3,2")).toEqual([1, 2, 3]);
  });

  it("2~4개가 아니면 null 이다", () => {
    expect(parseVersions("2")).toBeNull();
    expect(parseVersions("1,2,3,4,5")).toBeNull();
    expect(parseVersions(undefined)).toBeNull();
  });
});

describe("comparisonGroups", () => {
  it("실행 조건이 같은 실행끼리 묶고 버전마다 가장 최근 실행만 든다", () => {
    const groups = comparisonGroups(
      "s1",
      [1, 2],
      [
        run("a-old", 1, "env-a", "2026-01-01T00:00:00Z"),
        run("a-new", 1, "env-a", "2026-01-03T00:00:00Z"),
        run("a-v2", 2, "env-a", "2026-01-02T00:00:00Z"),
        run("b-v2", 2, "env-b", "2026-01-05T00:00:00Z"),
        run("failed", 2, "env-a", "2026-01-09T00:00:00Z", "failed"),
        run("other", 3, "env-a", "2026-01-09T00:00:00Z"),
      ],
    );

    expect(
      groups.map((group) => [
        group.conditions?.comparison_key,
        [...group.runs].map(([revision, summary]) => [revision, summary.run.run_id]),
      ]),
    ).toEqual([
      ["env-a", [[1, "a-new"], [2, "a-v2"]]],
      ["env-b", [[2, "b-v2"]]],
    ]);
  });
});

describe("groupRuns", () => {
  it("고른 버전 순서로 실행을 보내고 가장 낮은 버전의 실행을 기준으로 삼는다", () => {
    const [group] = comparisonGroups("s1", [1, 2, 3], [
      run("r3", 3, "env", "2026-01-03T00:00:00Z"),
      run("r1", 1, "env", "2026-01-01T00:00:00Z"),
    ]);

    expect(groupRuns(group!, [1, 2, 3])).toEqual({ runIds: ["r1", "r3"], baseRunId: "r1" });
  });

  it("기준 버전이 그 묶음에서 돈 적이 없으면 기준 없이 보낸다", () => {
    const [group] = comparisonGroups("s1", [1, 2, 3], [
      run("r2", 2, "env", "2026-01-02T00:00:00Z"),
      run("r3", 3, "env", "2026-01-03T00:00:00Z"),
    ]);

    expect(groupRuns(group!, [1, 2, 3])).toEqual({ runIds: ["r2", "r3"], baseRunId: null });
  });
});
