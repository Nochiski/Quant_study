/**
 * 한상목의 스토리 e2e — 앱 밖에서 돌린 탐색의 결과 표와 자산 곡선을 전략 세션에 붙여 훑어본다.
 *
 * 세션에서 앱 밖 연구 화면으로 가서 CSV 둘을 가져오고, 결과 표를 가리고, 줄 수 합을 앱 밖 탐색 횟수로 적고,
 * 곡선을 겹쳐 보고, 파일을 지운다. 표 모양이 어긋난 파일은 무엇이 틀렸는지 말하며 거절된다.
 */
import { expect, test } from "@playwright/test";

import { createStrategyDocument } from "../../src/shared/api/generated";
import { apiClient, GOLDEN, mustReplace, requireData } from "../workbench-helpers";

const RESULTS = [
  "매도 조건,수익률,승률",
  "정배열 깨짐 + 익절 5%,-0.066,0.60",
  "40세션 보유,-0.0863,0.20",
  "원안,-0.2261,0.17",
  "",
].join("\n");
const CURVES = [
  "date,원안,익절 5%",
  "2026-09-01,1.0,1.0",
  "2026-09-02,0.98,1.01",
  "2026-09-03,0.95,1.02",
  "",
].join("\n");

const csv = (name: string, content: string) => ({
  name,
  mimeType: "text/csv",
  buffer: Buffer.from(content, "utf8"),
});

test("앱 밖 연구의 결과 표와 곡선을 세션에 붙여 가려 보고, 줄 수를 앱 밖 탐색 횟수로 적는다", async ({
  page,
}) => {
  const title = `앱 밖 연구 ${Date.now()}`;
  const saved = requireData(
    (
      await createStrategyDocument({
        client: apiClient,
        body: { format: "yaml", source: mustReplace(GOLDEN, "퀄리티 모멘텀", title) },
      })
    ).data,
    "create strategy document",
  );

  await page.goto(`/research/strategies/${saved.strategy_id}`);
  await page.getByRole("link", { name: "앱 밖 연구 파일 보기" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "앱 밖 연구" })).toBeVisible();
  await expect(page.getByText("아직 가져온 파일이 없어요", { exact: false })).toBeVisible();

  // 결과 표와 곡선 파일을 한 번에 가져오면 종류가 갈려 목록에 놓인다.
  await page
    .getByLabel("CSV 가져오기")
    .setInputFiles([csv("final_results.csv", RESULTS), csv("final_curves.csv", CURVES)]);
  const files = page.getByRole("region", { name: "가져온 파일" });
  await expect(files.getByRole("row", { name: /final_results\.csv/u })).toContainText("결과 표");
  await expect(files.getByRole("row", { name: /final_curves\.csv/u })).toContainText("자산 곡선");

  // 결과 표: 숫자 열을 누르면 큰 값부터, 다시 누르면 작은 값부터 가린다.
  await page.getByRole("button", { name: "final_results.csv 보기" }).click();
  const rows = page.getByRole("region", { name: "final_results.csv · 3줄" });
  const firstCells = () => rows.getByRole("row").nth(1).getByRole("cell");
  await expect(firstCells().first()).toHaveText("정배열 깨짐 + 익절 5%");
  await rows.getByRole("button", { name: "승률(으)로 가리기" }).click();
  await expect(firstCells().first()).toHaveText("정배열 깨짐 + 익절 5%");
  await expect(rows.getByRole("columnheader", { name: /승률/u })).toHaveAttribute(
    "aria-sort",
    "descending",
  );
  await rows.getByRole("button", { name: "승률(으)로 가리기" }).click();
  await expect(firstCells().first()).toHaveText("원안");
  await expect(rows.getByText("1–3 / 3")).toBeVisible();

  // 결과 표의 줄 수 합(곡선 파일은 빼고)을 앱 밖 탐색 횟수로 적으면 세션의 경고에 그 수가 붙는다.
  const counts = page.getByRole("region", { name: "앱 밖 탐색 횟수" });
  await expect(counts).toContainText("가져온 결과 표의 줄 수 합: 3");
  await expect(counts).toContainText("세션에 적힌 횟수: 적지 않음");
  await counts.getByRole("button", { name: "줄 수 합(3)을 횟수로 적기" }).click();
  await expect(counts).toContainText("세션에 적힌 횟수: 3");
  await expect(counts.getByRole("button", { name: /횟수로 적기/u })).toHaveCount(0);

  // 곡선 파일: 열을 골라 한 차트에 겹친다.
  await page.getByRole("button", { name: "final_curves.csv 보기" }).click();
  const curves = page.getByRole("region", { name: "final_curves.csv · 3줄" });
  await expect(curves.getByRole("img", { name: "가져온 곡선 2개를 겹친 선 차트" })).toBeVisible();
  await curves.getByRole("checkbox", { name: "원안" }).uncheck();
  await expect(curves.getByRole("img", { name: "가져온 곡선 1개를 겹친 선 차트" })).toBeVisible();

  // 칸 수가 머리 줄과 다른 파일은 무엇이 틀렸는지 말하며 거절되고 목록에 들지 않는다.
  await page
    .getByLabel("CSV 가져오기")
    .setInputFiles(csv("broken.csv", "규칙,수익률\n원안,1,2\n"));
  await expect(page.getByRole("alert", { name: "broken.csv을(를) 가져오지 못했어요" })).toContainText(
    "칸 수가 머리 줄과 다른 줄이 있어요.",
  );
  await expect(files.getByRole("row", { name: /broken\.csv/u })).toHaveCount(0);

  // 좁은 화면에서도 파일 목록 표는 자기 칸 안에서 스크롤하고 페이지는 가로로 넘치지 않는다.
  const wideViewport = page.viewportSize();
  await page.setViewportSize({ width: 360, height: 800 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    ),
  ).toBeLessThanOrEqual(0);
  if (wideViewport) await page.setViewportSize(wideViewport);

  // 지우기는 한 번 더 묻고, 지운 파일은 목록에서 빠진다.
  await files.getByRole("button", { name: "final_curves.csv 지우기" }).click();
  const confirm = files.getByRole("button", { name: "지우기", exact: true });
  await expect(confirm).toBeFocused();
  await confirm.click();
  await expect(files.getByRole("heading", { name: "가져온 파일" })).toBeFocused();
  await expect(files.getByRole("row", { name: /final_curves\.csv/u })).toHaveCount(0);
  await expect(files.getByRole("row", { name: /final_results\.csv/u })).toBeVisible();

  // 세션으로 돌아가면 적어 둔 횟수의 경고가 보인다.
  await page.getByRole("link", { name: `← ${title}` }).click();
  await expect(page.getByRole("note")).toContainText("앱 밖에서 3개 조합을 해 봤다고 적어 두셨어요.");
});
