import { describe, expect, it } from "vitest";

import { ApiRequestError } from "../../../shared/api";
import { outsideResearchErrorMessage } from "../model/use-outside-research";

const rejection = (code: string) => new ApiRequestError("deleteOutsideResearch", 404, code);

describe("outsideResearchErrorMessage", () => {
  it("거절 코드가 있으면 그 코드의 문장으로 말한다", () => {
    expect(
      outsideResearchErrorMessage(
        rejection("strategy.outside_research.file_not_found"),
        "history.outside.deleteFailed",
      ),
    ).toBe("파일을 찾지 못했어요. 이미 지워졌을 수 있어요.");
  });

  it("코드가 없거나 모르는 코드면 그 자리의 일반 문장으로 말한다", () => {
    expect(outsideResearchErrorMessage(new Error("network"), "history.outside.deleteFailed")).toBe(
      "파일을 지우지 못했어요. 다시 시도하세요.",
    );
    expect(outsideResearchErrorMessage(rejection("strategy.outside_research.new_code"))).toBe(
      "파일을 가져오지 못했어요. CSV 인지 확인하고 다시 시도하세요.",
    );
  });
});
