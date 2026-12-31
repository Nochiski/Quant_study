/**
 * 김철수의 스토리 e2e — 매수 조건을 미리 이어 둔 조건으로 넣고 숫자만 고친다.
 *
 * 빈 팩터를 조건으로 시작해 조건을 더하고 지우면, 레시피가 조건마다 읽는 문장을 보이고 원문에는 「조건들의
 * 곱」 그래프가 남는다. 넣을 수 있는 조건의 목록과 그래프 모양은 backend 가 정하므로, 여기서는 넣은 결과가
 * backend 검증을 지나는지와 화면이 문서에 적힌 모양을 그대로 읽는지만 본다.
 */
import { expect, test } from "@playwright/test";

import {
  currentSource,
  expectPhase,
  GOLDEN,
  mustReplace,
  openEditor,
  replaceSource,
} from "../workbench-helpers";

const ENTRY_FACTOR = `  - factor_id: entry_ok
    label: "매수 조건"
    direction: high
    weight: 0.1
    graph:
      nodes: []
      output_node_id: ""
`;

test("빈 팩터를 조건으로 시작해 조건을 더하고 숫자를 고치고 지우면 검증을 지나는 조건들의 곱이 된다", async ({
  page,
}) => {
  const source = mustReplace(
    mustReplace(GOLDEN, "퀄리티 모멘텀", "조건 목록"),
    "portfolio:\n",
    `${ENTRY_FACTOR}portfolio:\n`,
  );
  await openEditor(page, "/research/strategies/new");
  await replaceSource(page, source);
  await page.getByRole("tab", { name: "그래프", exact: true }).click();
  const pipeline = page.getByRole("region", { name: "전략 파이프라인" });
  await pipeline
    .getByRole("button", { name: "매수 조건 · 레시피 열기", exact: true })
    .click();
  const recipe = page.getByRole("region", { name: "팩터 레시피" });

  // 조건으로 시작: 정배열은 조건 두 개로 들어온다.
  await recipe
    .getByRole("region", { name: "조건으로 시작", exact: true })
    .getByRole("button", { name: "이동평균 정배열", exact: true })
    .click();
  const conditions = recipe.getByRole("list", { name: "조건 목록" });
  await expect(conditions.getByRole("article")).toHaveCount(2);
  await expect(
    conditions.getByRole("article", {
      name: /^조건 1: .+5일 지수이동평균 > .+25일 지수이동평균$/u,
    }),
  ).toBeVisible();
  await expect(recipe.getByRole("region", { name: "조건으로 시작" })).toHaveCount(0);

  // 조건이 자기만 읽는 노드의 숫자를 고치면 문장이 따라 바뀐다.
  const second = conditions.getByRole("article", { name: /^조건 2:/u });
  const longWindow = second.getByRole("spinbutton").first();
  await expect(longWindow).toHaveValue("75");
  await longWindow.fill("60");
  await longWindow.blur();
  await expect(
    conditions.getByRole("article", {
      name: /^조건 2: .+25일 지수이동평균 > .+60일 지수이동평균$/u,
    }),
  ).toBeVisible();

  // 조건을 더하면 기존 조건들과 곱으로 묶인다.
  await recipe
    .getByRole("region", { name: "조건 추가", exact: true })
    .getByRole("button", { name: "가격이 이동평균 위", exact: true })
    .click();
  await expect(conditions.getByRole("article")).toHaveCount(3);

  // 첫 조건을 지워도 다른 조건이 함께 쓰는 25일선은 남는다.
  await conditions
    .getByRole("article", { name: /^조건 1:/u })
    .getByRole("button", { name: "조건 지우기", exact: true })
    .click();
  await expect(conditions.getByRole("article")).toHaveCount(2);
  await expect(
    conditions.getByRole("article", {
      name: /^조건 1: .+25일 지수이동평균 > .+60일 지수이동평균$/u,
    }),
  ).toBeVisible();

  // 파이프라인의 팩터 카드가 같은 조건을 한 문장으로 읽는다.
  await recipe.getByRole("button", { name: "파이프라인으로", exact: true }).click();
  await expect(pipeline.getByText(/^조건 2개 · .+ 이고 .+$/u)).toBeVisible();

  // 원문에는 조건들의 곱이 남고 backend 검증을 지난다.
  await page.getByRole("tab", { name: "YAML", exact: true }).click();
  const saved = await currentSource(page);
  expect(saved).toContain("operator: multiply");
  expect(saved).toContain("window: 60");
  expect(saved).not.toContain("node_id: short");
  await expectPhase(page, "검증 통과");
});
