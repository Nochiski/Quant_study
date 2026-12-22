/**
 * 김철수의 스토리 e2e — 공매도 금지 기간에 롱숏 전략의 숏이 비는 것과 그 이유를 본다(US-CS-19).
 *
 * 스토리 문구와 수용 기준의 정본은 `docs/product/user-stories/stories/cs.md`다. 어느 날이 금지인지는 backend
 * `_krx_short_sale.py` 가 정한다. 여기서는 금지 첫날(2020-03-16) 앞뒤의 화면만 본다.
 */
import { expect, test, type Page } from "@playwright/test";

import {
  createStrategyDocument,
  getBacktestStatus,
  startBacktest,
} from "../../src/shared/api/generated";
import {
  apiClient,
  expectPhase,
  fillRunEnvironment,
  openEditor,
  openTraceWorkspace,
  openTraceSource,
  replaceSource,
  REQUESTED_ENVIRONMENT,
  requireData,
} from "../workbench-helpers";

const ENVIRONMENT = {
  start: "2020-02-03",
  end: "2020-06-30",
  universe_id: "krx.common-stock",
};

const longShort = (title: string) => `schema_version: "1.2"
title: "${title}"
factors:
  - factor_id: price_level
    label: "주가"
    direction: high
    graph:
      nodes:
        - {node_id: value, kind: field, field_id: price.adj_close}
      output_node_id: value
portfolio:
  side: long_short
  selection_count: 1
  short_selection_count: 1
  rebalance: every_n_sessions
  rebalance_every_n_sessions: 1
risk:
  gross_exposure: 1
  net_exposure: 0
  max_name_weight: 1
  max_sector_weight: 1
`;

const SECURITY_IDS = ["sec-005930-1", "sec-000660-1", "sec-035420-1"];

const traceOn = async (page: Page, asOf: string) => {
  const controls = page.getByRole("form", { name: "전략 추적 범위" });
  await controls.getByLabel("기준일", { exact: true }).fill(asOf);
  await controls
    .getByRole("textbox", { name: "종목 ID", exact: true })
    .fill(SECURITY_IDS.join(", "));
  const response = page.waitForResponse(
    (item) =>
      item.url().endsWith("/api/v1/strategies/debug/trace") &&
      item.request().method() === "POST",
  );
  await controls
    .getByRole("button", { name: "추적 실행", exact: true })
    .click();
  expect((await response).ok()).toBe(true);
  await openTraceSource(page);
  await expect(page.getByLabel("추적 재현 정보")).toBeVisible({
    timeout: 60_000,
  });
};

test(
  "US-CS-19 공매도 금지 첫날부터 숏 후보에 공매도 금지 사유가 보이고 백테스트 결과가 비운 횟수를 알린다",
  { tag: ["@story", "@US-CS-19"] },
  async ({ page }) => {
    test.setTimeout(180_000);
    await openEditor(page, "/research/strategies/new");
    await replaceSource(page, longShort("US-CS-19 롱숏 추적"));
    await expectPhase(page, "검증 통과");
    await fillRunEnvironment(page, {}, ENVIRONMENT);
    await openTraceWorkspace(page);
    const target = page.getByRole("tabpanel", { name: "TargetTape" });
    // 열: 종목 · 합성 점수 · 순위 · 선택 · 제외 사유 · 목표 비중 · 노드 값 · 노드 상태
    const negativeWeights = target
      .locator("tbody tr td:nth-child(6)")
      .filter({ hasText: /^[-−]/u });

    // 3-12 신호는 3-13 체결이라 아직 숏이 있다.
    await traceOn(page, "2020-03-12");
    await page.getByRole("tab", { name: "TargetTape" }).click();
    await expect(negativeWeights).toHaveCount(1);
    await expect(target.getByText("공매도 금지")).toHaveCount(0);

    // 3-13 신호는 금지 첫날 체결이라 숏이 비고 이유가 보인다.
    await traceOn(page, "2020-03-13");
    await page.getByRole("tab", { name: "TargetTape" }).click();
    await expect(negativeWeights).toHaveCount(0);
    await expect(target.getByText("공매도 금지").first()).toBeVisible();

    const saved = requireData(
      (
        await createStrategyDocument({
          client: apiClient,
          body: {
            format: "yaml",
            source: longShort(`US-CS-19 롱숏 실행 ${Date.now()}`),
          },
        })
      ).data,
      "create strategy document",
    );
    const runId = requireData(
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
            environment: { ...REQUESTED_ENVIRONMENT, ...ENVIRONMENT },
          },
        })
      ).data,
      "start backtest",
    ).run.run_id;
    await expect
      .poll(
        async () =>
          requireData(
            (
              await getBacktestStatus({
                client: apiClient,
                path: { run_id: runId },
              })
            ).data,
            "poll backtest",
          ).status,
        { timeout: 60_000 },
      )
      .toBe("completed");

    await page.goto(`/research/backtests/${runId}`);
    const manifest = page.getByRole("group", {
      name: "Manifest · 데이터 경고 · 재현성 정보",
    });
    await manifest
      .getByText("Manifest · 데이터 경고 · 재현성 정보", { exact: true })
      .click();
    await expect(
      manifest.getByText("공매도 금지 기간에는 숏을 담지 않았습니다"),
    ).toBeVisible();
    await expect(manifest).toContainText(
      /공매도 금지로 숏을 비운 리밸런싱이 \d+\/\d+회입니다/u,
    );
    await expect(manifest).toContainText(/그중 \d+회는 전부 현금입니다/u);
  },
);
