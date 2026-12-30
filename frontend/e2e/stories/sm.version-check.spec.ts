/**
 * 한상목의 스토리 e2e — 버전을 골라 나란히 비교하고(US-SM-20), 대표 종목 하나로 두 버전이 언제 사고파는지
 * 확인한다(US-SM-21).
 *
 * 스토리 문구와 수용 기준의 정본은 `docs/product/user-stories/stories/sm.md`다. 버전과 실행은 API 로 쌓고,
 * 세션에서 버전을 골라 두 화면으로 가는 길과 그 화면이 보이는 것을 본다.
 */
import { expect, test } from "@playwright/test";

import {
  createStrategyDocument,
  getBacktestStatus,
  reviseStrategyDocument,
  startBacktest,
} from "../../src/shared/api/generated";
import { apiClient, REQUESTED_ENVIRONMENT, requireData } from "../workbench-helpers";

/** 조정 종가의 5일 지수이동평균 ÷ `slow`일 지수이동평균을 점수로 쓰는 전략. */
const document = (title: string, slow: number): string =>
  [
    'schema_version: "1.2"',
    `title: "${title}"`,
    'description: ""',
    "eligibility:",
    "  rules: []",
    "factors:",
    "  - factor_id: trend",
    '    label: "추세"',
    "    direction: high",
    "    weight: 1.0",
    "    graph:",
    "      nodes:",
    "        - {kind: field, node_id: close, field_id: price.adj_close}",
    "        - {kind: time_series, node_id: fast, operator: ema, input_node_id: close, window: 5}",
    `        - {kind: time_series, node_id: slow, operator: ema, input_node_id: close, window: ${slow}}`,
    "        - {kind: binary, node_id: ratio, operator: divide, left_node_id: fast, right_node_id: slow}",
    "      output_node_id: ratio",
    "portfolio:",
    "  selection_count: 1",
    "  rebalance: monthly",
    "risk:",
    "  max_name_weight: 1.0",
    "parameters: []",
    "",
  ].join("\n");

test(
  "US-SM-20 US-SM-21 버전 둘을 골라 나란히 비교하고 대표 종목으로 사고파는 날을 확인한다",
  { tag: ["@story", "@US-SM-20", "@US-SM-21"] },
  async ({ page }) => {
    test.setTimeout(300_000);
    const title = `US-SM-20 비교 ${Date.now()}`;
    const first = requireData(
      (
        await createStrategyDocument({
          client: apiClient,
          body: { format: "yaml", source: document(title, 20) },
        })
      ).data,
      "create strategy document",
    );
    const second = requireData(
      (
        await reviseStrategyDocument({
          client: apiClient,
          path: { strategy_id: first.strategy_id },
          body: {
            expected_revision: first.revision,
            format: "yaml",
            source: document(title, 60),
            change_note: "느린 선을 60일로 늘림",
          },
        })
      ).data,
      "revise strategy document",
    );
    const runIds: string[] = [];
    for (const saved of [first, second]) {
      const { run_id: runId } = requireData(
        (
          await startBacktest({
            client: apiClient,
            body: {
              strategy_source: {
                kind: "saved_revision",
                strategy_id: saved.strategy_id,
                revision: saved.revision,
                expected_spec_hash: saved.spec_hash,
              },
              environment: REQUESTED_ENVIRONMENT,
            },
          })
        ).data,
        "start backtest",
      ).run;
      await expect
        .poll(
          async () =>
            requireData(
              (await getBacktestStatus({ client: apiClient, path: { run_id: runId } })).data,
              "poll backtest run state",
            ).status,
          { timeout: 120_000, intervals: [1_000] },
        )
        .toBe("completed");
      runIds.push(runId);
    }

    // 세션: v2 카드가 무엇을 바꿨는지 문장으로 말하고 저장할 때 적은 메모를 보인다.
    await page.goto(`/research/strategies/${first.strategy_id}`);
    const latest = page.getByRole("article", { name: "v2" });
    await expect(latest).toContainText("의 20일 지수이동평균 → ");
    await expect(latest).toContainText("의 60일 지수이동평균");
    await expect(latest).toContainText("느린 선을 60일로 늘림");
    await expect(page.getByRole("article", { name: "v1" })).toContainText("첫 버전");

    // 버전 둘을 골라 나란히 비교한다(US-SM-20).
    await page.getByRole("checkbox", { name: "v1 고르기" }).check();
    await page.getByRole("checkbox", { name: "v2 고르기" }).check();
    await page.getByRole("link", { name: "나란히 비교", exact: true }).click();
    await expect(page).toHaveURL(
      new RegExp(`/research/strategies/${first.strategy_id}/compare\\?versions=1(%2C|,)2`, "u"),
    );
    await expect(page.getByRole("heading", { level: 1, name: "버전 나란히 비교" })).toBeVisible();
    const conditions = page.getByRole("region", { name: "조건", exact: true });
    await expect(conditions.getByRole("row", { name: /^v1/u })).toContainText("기준");
    await expect(conditions.getByRole("row", { name: /^v2/u })).toContainText(
      "의 60일 지수이동평균",
    );
    const performance = page.getByRole("region", { name: "성과", exact: true });
    await expect(performance.getByRole("row", { name: /^v1/u }).getByRole("link")).toHaveAttribute(
      "href",
      `/research/backtests/${runIds[0]}`,
    );
    await expect(performance.getByRole("row", { name: /^v2/u }).getByRole("link")).toHaveAttribute(
      "href",
      `/research/backtests/${runIds[1]}`,
    );
    await expect(performance.getByRole("row", { name: /^v2/u })).toContainText("총수익률");
    await expect(performance).toContainText("세션");

    // 대표 종목으로 확인(US-SM-21): 두 실행이 보유했던 종목이 기본으로 골라지고 차트와 구간 표가 보인다.
    await page.getByRole("link", { name: "v1 · v2 대표 종목으로 확인" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "대표 종목으로 확인" })).toBeVisible();
    await expect(page.getByText("바꾸기 전")).toBeVisible();
    await expect(page.getByText("바꾼 뒤")).toBeVisible();
    const security = page.getByRole("combobox", { name: "종목" });
    await expect(security).not.toHaveValue("", { timeout: 60_000 });
    const chart = page.getByRole("img", { name: /가격과 보유 구간$/u });
    await expect(chart).toBeVisible({ timeout: 120_000 });
    // 연습용 데이터는 차트의 봉과 맞출 수 없어 조정 종가 선으로 보인다.
    await expect(page.getByText("전략이 읽은 조정 종가를 선으로 보입니다", { exact: false })).toBeVisible();
    const legend = page.getByRole("list", { name: "범례" });
    await expect(legend).toContainText("5일 지수이동평균");
    await expect(legend).toContainText("60일 지수이동평균 (v2)");
    await expect(legend).toContainText("20일 지수이동평균 (v1)");
    await expect(legend).toContainText("v1 보유");
    await expect(legend).toContainText("v2 보유");
    for (const revision of [1, 2]) {
      const table = page.getByRole("region", { name: `v${revision} 보유 구간` });
      await expect(table).toBeVisible();
      await expect(table).toContainText(/진입일|이 종목을 산 적이 없어요/u);
    }

    // 버전을 하나만 고른 주소는 고르라는 안내를 보인다.
    await page.goto(`/research/strategies/${first.strategy_id}/compare?versions=2`);
    await expect(page.getByText("비교할 버전을 2~4개 골라야 해요", { exact: false })).toBeVisible();
  },
);
