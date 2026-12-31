import { describe, expect, it } from "vitest";

import type { HoldingsOverview } from "../../../shared/api";
import { checkCandidates } from "../model/check-candidates";

const overview = (
  securities: [string, string, [string, string][]][],
): HoldingsOverview =>
  ({
    securities: securities.map(([security_id, name, periods]) => ({
      security: { security_id, name, ticker: null },
      holding_periods: periods.map(([start, end]) => ({ start, end, open: false })),
    })),
  }) as unknown as HoldingsOverview;

describe("checkCandidates", () => {
  it("보유 일수 차이가 큰 종목을 앞에 놓고, 한쪽만 보유한 종목도 든다", () => {
    const base = overview([
      ["A", "가", [["2024-01-02", "2024-01-11"]]],
      ["B", "나", [["2024-01-02", "2024-03-01"]]],
    ]);
    const target = overview([
      ["A", "가", [["2024-01-02", "2024-01-11"]]],
      ["B", "나", [["2024-01-02", "2024-01-06"]]],
      ["C", "다", [["2024-02-01", "2024-02-10"]]],
    ]);

    expect(
      checkCandidates(base, target).map((item) => [item.securityId, item.baseDays, item.targetDays]),
    ).toEqual([
      ["B", 60, 5],
      ["C", 0, 10],
      ["A", 10, 10],
    ]);
  });

  it("실행이 없으면 후보가 없다", () => {
    expect(checkCandidates(undefined, undefined)).toEqual([]);
  });
});
