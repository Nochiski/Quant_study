import { describe, expect, it } from "vitest";

import { invalidPortfolioSummary } from "../strategy-workbench";

describe("invalidPortfolioSummary", () => {
  it("실행 준비 단계가 거절한 첫 오류 진단을 경로와 함께 서버 사유로 쓴다", () => {
    expect(
      invalidPortfolioSummary({
        detail: {
          code: "portfolio.strategy.invalid",
          validation: {
            valid: false,
            issues: [
              {
                code: "strategy.exit.factor_excluded",
                path: "exit.price_factor_id",
                message: "안내",
                severity: "warning",
              },
              {
                code: "strategy.exit.missing_policy_fills",
                path: "exit",
                message:
                  "청산 규칙은 빈 팩터 값을 채우지 않는 결측 처리에서만 쓸 수 있습니다.",
                severity: "error",
              },
            ],
          },
        },
      }),
    ).toBe(
      "exit: 청산 규칙은 빈 팩터 값을 채우지 않는 결측 처리에서만 쓸 수 있습니다. (+1)",
    );
  });

  it("다른 코드이거나 진단이 없으면 지어내지 않는다", () => {
    expect(
      invalidPortfolioSummary({
        detail: { code: "portfolio.data.unavailable", detail: "x" },
      }),
    ).toBeUndefined();
    expect(
      invalidPortfolioSummary({
        detail: {
          code: "portfolio.strategy.invalid",
          validation: { valid: false, issues: [] },
        },
      }),
    ).toBeUndefined();
  });
});
