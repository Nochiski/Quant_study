import { describe, expect, it } from "vitest";

import type { BacktestRunSummary } from "../../../shared/api";
import {
  comparisonGroups,
  groupCaption,
  groupDataNames,
  groupRuns,
  parseVersions,
} from "../model/compare-versions";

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

describe("groupCaption", () => {
  const [group] = comparisonGroups("s1", [1, 2], [run("r1", 1, "env", "2026-01-01T00:00:00Z")]);

  it("묶음이 하나면 기간과 유니버스만 적는다", () => {
    expect(groupCaption(group!, { index: 0, total: 1 })).toBe(
      "실행 조건 2024-01-02 ~ 2024-12-30 · krx.all",
    );
  });

  it("묶음이 둘 이상이면 번호를 붙여 기간과 유니버스가 같은 묶음도 가린다", () => {
    expect(groupCaption(group!, { index: 1, total: 2 })).toBe(
      "묶음 2 · 실행 조건 2024-01-02 ~ 2024-12-30 · krx.all",
    );
  });
});

describe("groupDataNames", () => {
  const withData = (summary: BacktestRunSummary, data: BacktestRunSummary["data"]) =>
    ({ ...summary, data }) as BacktestRunSummary;

  it("요약 없이 끝난 옛 실행이 섞인 묶음은 두 출처를 모두 적는다", () => {
    const [group] = comparisonGroups("s1", [1, 2, 3], [
      withData(run("r1", 1, "env", "2026-01-01T00:00:00Z"), null),
      withData(run("r2", 2, "env", "2026-01-02T00:00:00Z"), { sessions: 79, practice_data: false }),
      withData(run("r3", 3, "env", "2026-01-03T00:00:00Z"), { sessions: 79, practice_data: false }),
    ]);

    expect(groupDataNames(group!, [1, 2, 3])).toEqual(["출처 미확인", "실데이터"]);
  });

  it("이름표로 돈 실행은 그 이름표를 적는다", () => {
    const [group] = comparisonGroups("s1", [1, 2], [
      withData(run("r1", 1, "env", "2026-01-01T00:00:00Z"), {
        sessions: 3313,
        practice_data: false,
        label: "대용 점수",
      }),
    ]);

    expect(groupDataNames(group!, [1, 2])).toEqual(["대용 점수"]);
  });
});
