import { describe, expect, it } from "vitest";

import type { SecuritySeriesDecision, SecuritySeriesView } from "../../../shared/api";
import {
  checkLineLabel,
  heldIntervals,
  mergedLines,
  sessionsHeld,
} from "../model/check-series";

const decision = (
  signal: string,
  execution: string,
  change: "entry" | "exit" | null,
): SecuritySeriesDecision => ({
  signal_as_of: signal,
  execution_on: execution,
  change,
  held: change !== "exit",
  eligible: true,
  selected: true,
  rank: 1,
  exclusion_reasons: change === "exit" ? ["exit_hold_condition"] : [],
});

const series = (lines: [string, number, number?][]): SecuritySeriesView =>
  ({
    lines: lines.map(([operator, window, lag = 0], index) => ({
      factor_id: "f",
      node_id: `n${index}`,
      operator,
      window,
      lag,
      field_id: "price.adj_close",
      signature: `${operator}(${window},${lag},price.adj_close)`,
      points: [],
    })),
  }) as unknown as SecuritySeriesView;

describe("heldIntervals", () => {
  it("진입 · 청산 판정을 체결 세션 기준 구간으로 잇고 끝까지 든 구간은 열어 둔다", () => {
    const intervals = heldIntervals([
      decision("2024-01-02", "2024-01-03", "entry"),
      decision("2024-01-03", "2024-01-04", null),
      decision("2024-01-04", "2024-01-05", "exit"),
      decision("2024-01-08", "2024-01-09", "entry"),
    ]);

    expect(intervals.map((item) => [item.entry, item.exit])).toEqual([
      ["2024-01-03", "2024-01-05"],
      ["2024-01-09", null],
    ]);
    expect(intervals[0].exitDecision?.exclusion_reasons).toEqual(["exit_hold_condition"]);
    const sessions = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08", "2024-01-09"];
    expect(intervals.map((item) => sessionsHeld(item, sessions))).toEqual([2, 1]);
  });
});

describe("mergedLines", () => {
  it("바꾼 뒤 버전의 선을 먼저 놓고 같은 선은 한 번만 든다", () => {
    const lines = mergedLines([
      { revision: 1, series: series([["ema", 5], ["ema", 25]]) },
      { revision: 2, series: series([["ema", 5], ["ema", 60]]) },
    ]);

    expect(lines.map((item) => [item.line.window, item.revision, item.shared])).toEqual([
      [5, 2, true],
      [60, 2, false],
      [25, 1, false],
    ]);
  });

  it("연산 · 기간이 같아도 시차가 다른 선은 따로 그린다", () => {
    const lines = mergedLines([{ revision: 1, series: series([["ema", 20], ["ema", 20, 5]]) }]);

    expect(lines.map((item) => item.line.lag)).toEqual([0, 5]);
    expect(lines.map(checkLineLabel)).toEqual([
      "20일 지수이동평균",
      "5일 전 기준 20일 지수이동평균",
    ]);
  });
});
