/**
 * 김철수의 스토리 e2e — 지수이동평균을 팩터에 쓰고, 그 값이 집계 기간의 네 배 세션을 읽어 나오는 것을
 * 팔레트·실행 계획·추적에서 본다(US-CS-22).
 *
 * 스토리 문구와 수용 기준의 정본은 `docs/product/user-stories/stories/cs.md`다. 값과 읽는 창은 backend
 * 평가기가 정하므로 여기서는 화면이 그 결과를 그대로 보이는지만 본다. mock 의 000660 2024-01-08 신용잔고는
 * 원장이 가린 셀이고 신용 랙이 3세션이라 01-11 에 보인다(cs.masked-trace.spec.ts 와 같은 셀). 집계 기간 1 의
 * 지수이동평균은 4세션을 읽으므로 그 칸이 가장 먼 칸인 01-16 까지 비고 01-17 에 값이 돌아온다. mock 은 모든
 * 종목의 과거를 합성해 "이력 부족" 칸을 만들지 못한다 — 그 상태는 backend `test_factor_ema.py` 가 지킨다.
 */
import { expect, test, type Locator, type Page } from "@playwright/test";

import {
  expectPhase,
  fillRunEnvironment,
  GOLDEN,
  mustReplace,
  openEditor,
  openTraceWorkspace,
  openTraceSource,
  replaceSource,
  RUN_ENVIRONMENT,
} from "../workbench-helpers";

const PRICE_FACTOR_LABEL = "수정 종가 지수이동평균";
const EMA_FACTORS = `  - factor_id: close_ema
    label: "${PRICE_FACTOR_LABEL}"
    direction: high
    weight: 0.1
    graph:
      nodes:
        - kind: field
          node_id: adj
          field_id: price.adj_close
        - kind: time_series
          node_id: adj_ema
          operator: ema
          input_node_id: adj
          window: 5
      output_node_id: adj_ema
  - factor_id: credit_ema
    label: "신용잔고 지수이동평균"
    direction: low
    weight: 0.1
    graph:
      nodes:
        - kind: field
          node_id: balance
          field_id: credit.margin_balance
        - kind: time_series
          node_id: balance_ema
          operator: ema
          input_node_id: balance
          window: 1
      output_node_id: balance_ema
`;
const SECURITY_ID = "sec-000660-1";
const NUMBER = /^-?\d[\d,]*(?:\.\d+)?$/u;
const TRACE_COLUMN = { input: 3, value: 4, status: 5 } as const;

const runTrace = async (
  page: Page,
  scope: { asOf: string; factorId: string; nodeId: string },
): Promise<Locator> => {
  const controls = page.getByRole("form", { name: "전략 추적 범위" });
  await controls.getByLabel("기준일", { exact: true }).fill(scope.asOf);
  await page
    .getByRole("textbox", { name: "종목 ID", exact: true })
    .fill(SECURITY_ID);
  await page
    .getByRole("combobox", { name: "팩터", exact: true })
    .selectOption(scope.factorId);
  await page
    .getByRole("combobox", { name: "노드", exact: true })
    .selectOption(scope.nodeId);
  await page.getByRole("button", { name: "추적 실행" }).click();
  await openTraceSource(page);
  await expect(page.getByLabel("추적 재현 정보")).toBeVisible({
    timeout: 60_000,
  });
  await expect(page.getByLabel("추적 재현 정보")).toContainText(scope.asOf);
  await page.getByRole("tab", { name: "선택 노드" }).click();
  return page
    .getByRole("tabpanel", { name: "선택 노드" })
    .getByRole("row")
    .filter({ hasText: SECURITY_ID })
    .filter({ hasText: scope.nodeId })
    .getByRole("cell");
};

test(
  "US-CS-22 지수이동평균을 팔레트에서 읽고 집계 기간의 네 배 이력으로 계산한 값을 계획과 추적에서 본다",
  { tag: ["@story", "@US-CS-22"] },
  async ({ page }) => {
    test.setTimeout(180_000);
    const source = mustReplace(
      mustReplace(GOLDEN, "퀄리티 모멘텀", "US-CS-22 지수이동평균"),
      "portfolio:\n",
      `${EMA_FACTORS}portfolio:\n`,
    );
    await openEditor(page, "/research/strategies/new");
    await replaceSource(page, source);
    await expectPhase(page, "검증 통과");

    await page.getByRole("tab", { name: "그래프", exact: true }).click();
    await page
      .getByRole("button", {
        name: `${PRICE_FACTOR_LABEL} · 노드 편집`,
        exact: true,
      })
      .click();
    const editor = page.getByRole("region", { name: "그래프 편집" });
    const emaNode = editor.getByRole("button", { name: /^노드 편집: 2\./ });
    await expect(emaNode).toContainText("지수이동평균");
    await expect(emaNode).not.toContainText("ema");

    await editor.getByText("노드 추가 · 연산자 찾기", { exact: true }).click();
    const paletteEntry = editor
      .getByRole("group", { name: "연산자 팔레트" })
      .getByRole("listitem")
      .filter({
        has: page.getByRole("button", {
          name: "지수이동평균 노드 추가",
          exact: true,
        }),
      });
    await expect(paletteEntry).toContainText(
      "최근 값에 더 큰 가중치를 주는 이동평균입니다.",
    );
    await expect(paletteEntry).toContainText("최근 4×N 세션을 읽습니다.");
    await expect(paletteEntry).toContainText("α = 2/(window+1)");

    await emaNode.click();
    await expect(
      editor
        .getByRole("group", { name: /선택한 노드/u })
        .getByRole("spinbutton", { name: "집계 기간", exact: true }),
    ).toHaveValue("5");

    await fillRunEnvironment(page);
    await openTraceWorkspace(page);

    const onStartDay = await runTrace(page, {
      asOf: RUN_ENVIRONMENT.start,
      factorId: "close_ema",
      nodeId: "adj_ema",
    });
    await expect(onStartDay.nth(TRACE_COLUMN.input)).toHaveText(/^adj=\d/u);
    await expect(onStartDay.nth(TRACE_COLUMN.value)).toHaveText(NUMBER);
    await expect(onStartDay.nth(TRACE_COLUMN.status)).toHaveText(/계산됨$/u);

    await page.getByRole("tab", { name: "실행 계획" }).click();
    const emaStep = page
      .getByRole("tabpanel", { name: "실행 계획" })
      .getByRole("row")
      .filter({
        has: page.getByRole("button", { name: /^adj_ema 소스 열기/u }),
      });
    await expect(emaStep).toContainText("time_series.ema");
    await expect(emaStep.getByRole("cell").last()).toHaveText("20 세션");

    const maskedCellAtFarEnd = await runTrace(page, {
      asOf: "2024-01-16",
      factorId: "credit_ema",
      nodeId: "balance_ema",
    });
    await expect(maskedCellAtFarEnd.nth(TRACE_COLUMN.input)).toHaveText(
      /^balance=\d/u,
    );
    await expect(maskedCellAtFarEnd.nth(TRACE_COLUMN.value)).toHaveText("—");
    await expect(maskedCellAtFarEnd.nth(TRACE_COLUMN.status)).toHaveText(
      /원장이 가림$/u,
    );

    const pastTheMaskedCell = await runTrace(page, {
      asOf: "2024-01-17",
      factorId: "credit_ema",
      nodeId: "balance_ema",
    });
    await expect(pastTheMaskedCell.nth(TRACE_COLUMN.value)).toHaveText(NUMBER);
    await expect(pastTheMaskedCell.nth(TRACE_COLUMN.status)).toHaveText(
      /계산됨$/u,
    );
  },
);
