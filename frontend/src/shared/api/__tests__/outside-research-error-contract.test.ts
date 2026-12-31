import { describe, expect, it } from "vitest";

import { messages } from "../../config";
import { readOpenApi, rejectionCodes } from "../../testing/openapi-codes";

// 앱 밖 연구 화면은 가져오기 · 조회 거절을 `history.outside.error.<code>` 번역으로 보인다. backend 가 코드를
// 늘리면 번역 누락을 여기서 먼저 잡는다(계약 파일 `openapi.json` 과 대조).
describe("outside research rejection code translations", () => {
  it("translates every coded outside research rejection in both locales", () => {
    const openapi = readOpenApi();
    const codes = new Set(
      Object.keys(openapi.paths)
        .filter((path) => path.includes("/outside-research"))
        .flatMap((path) => [...rejectionCodes(openapi, path)]),
    );

    expect(codes).toContain("strategy.outside_research.ragged_row");
    const untranslated = [...codes].flatMap((code) => {
      const key = `history.outside.error.${code}` as keyof (typeof messages)["en"];
      return [
        messages.ko[key] === undefined ? `${code} ko` : null,
        messages.en[key] === undefined ? `${code} en` : null,
      ].filter((item): item is string => item !== null);
    });
    expect(untranslated).toEqual([]);
  });
});
