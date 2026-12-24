/**
 * 김철수의 스토리 e2e — 필드를 묶음과 검색으로 찾아 고른다(US-CS-21).
 *
 * 스토리 문구와 수용 기준의 정본은 `docs/product/user-stories/stories/cs.md`다. 레시피(그래프 화면)와 고급
 * 그래프의 노드 설정(폼 화면)이 같은 고르기 부품을 쓰는지, 검색 칸으로 좁힌 뒤 키보드만으로 고를 수 있는지,
 * 고른 값이 원문에 그대로 들어가는지를 본다. 묶음 이름은 연결된 데이터(API 필드 정보의 묶음 칸)가 정한다.
 */
import { expect, test, type Locator } from "@playwright/test";

import { currentSource, replaceSource } from "../editor-helpers";
import { openEditor } from "../workbench-helpers";

const groupLabels = (select: Locator) =>
  select
    .locator("optgroup")
    .evaluateAll((groups) => groups.map((group) => group.getAttribute("label")));

test(
  "US-CS-21 레시피와 노드 설정에서 필드를 검색해 묶음별 목록에서 키보드로 고른다",
  { tag: ["@story", "@US-CS-21"] },
  async ({ page }) => {
    await openEditor(page, "/research/strategies/new");
    await replaceSource(page, 'schema_version: "1.2"\ntitle: "필드 고르기"\n');
    await page.getByRole("tab", { name: "그래프", exact: true }).click();
    const pipeline = page.getByRole("region", { name: "전략 파이프라인" });
    await pipeline.getByRole("button", { name: /팩터.*추가/ }).click();
    await page
      .getByRole("button", { name: "전략 구성으로 돌아가기", exact: true })
      .click();
    await pipeline.getByRole("button", { name: /레시피 열기/ }).click();
    const recipe = page.getByRole("region", { name: "팩터 레시피" });
    await recipe
      .getByRole("button", { name: "데이터 필드 노드 추가", exact: true })
      .click();

    // 그래프 화면(레시피): 검색 칸 아래 묶음별 목록
    const search = recipe.getByRole("searchbox", {
      name: "데이터 필드 1 검색",
      exact: true,
    });
    const select = recipe.getByRole("combobox", {
      name: "데이터 필드 1",
      exact: true,
    });
    await expect(select).toBeVisible();
    expect(await groupLabels(select)).toEqual(
      expect.arrayContaining(["가격", "재무", "수급", "공매도"]),
    );
    await search.focus();
    await page.keyboard.type("외국인 순매수");
    expect(await groupLabels(select)).toEqual(["수급"]);
    await page.keyboard.press("Tab");
    await expect(select).toBeFocused();
    await page.keyboard.press("ArrowDown");
    await expect(select).toHaveValue("flow.foreign_net_buy");
    await recipe.getByRole("button", { name: "단계 반영", exact: true }).click();
    await expect(recipe.getByRole("article")).toHaveCount(1);
    await page.getByRole("tab", { name: "YAML", exact: true }).click();
    expect(await currentSource(page)).toContain(
      "field_id: flow.foreign_net_buy",
    );

    // 폼 화면(고급 그래프의 선택한 노드 설정): 같은 부품. "id · 이름" 목록을 이름 글자로 찾는다
    await page.getByRole("tab", { name: "그래프", exact: true }).click();
    await recipe.getByRole("button", { name: "고급으로", exact: true }).click();
    const graph = page.getByRole("region", { name: "그래프 편집" });
    await graph.getByText("노드 추가 · 연산자 찾기", { exact: true }).click();
    await graph
      .getByRole("button", { name: "데이터 필드 노드 추가", exact: true })
      .click();
    const node = graph.getByRole("group", { name: /선택한 노드/ });
    const field = node.getByRole("combobox", {
      name: "데이터 필드",
      exact: true,
    });
    await node
      .getByRole("searchbox", { name: "데이터 필드 검색", exact: true })
      .fill("전방 조정");
    expect(await groupLabels(field)).toEqual(["가격"]);
    await field.focus();
    await page.keyboard.press("ArrowDown");
    await expect(field).toHaveValue("price.adj_close");
    await page.getByRole("tab", { name: "YAML", exact: true }).click();
    expect(await currentSource(page)).toContain("field_id: price.adj_close");
  },
);
