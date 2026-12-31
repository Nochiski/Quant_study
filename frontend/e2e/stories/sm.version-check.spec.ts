/**
 * 한상목의 스토리 e2e — 버전을 골라 나란히 비교하고(US-SM-20), 대표 종목 하나로 두 버전이 언제 사고파는지
 * 확인한다(US-SM-21). 이어서 결과 화면이 이 실행의 맥락과 종목 쏠림을 보이고(US-DM-04 · US-DM-10), 「규칙
 * 고치기」로 넘어간 편집기가 그 실행의 실행 설정을 이어받아 메모와 함께 저장하고 바로 백테스트한다(US-SM-03).
 *
 * 버전과 실행은 API 로 쌓고, 세션에서 버전을 골라 두 화면으로 가는 길과 그 화면이 보이는 것을 본다.
 */
import { expect, test } from "@playwright/test";

import {
  createStrategyDocument,
  getBacktestStatus,
  reviseStrategyDocument,
  startBacktest,
} from "../../src/shared/api/generated";
import {
  apiClient,
  backtest,
  expectPhase,
  replaceSource,
  REQUESTED_ENVIRONMENT,
  requireData,
  RUN_ENVIRONMENT,
} from "../workbench-helpers";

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

    // 판정을 적어 두면 비교 표의 맨 아래 줄에 그대로 보인다.
    await page.getByRole("combobox", { name: "v2 판정" }).selectOption({ label: "후보" });
    await expect(page.getByRole("combobox", { name: "v2 판정" })).toHaveValue("candidate");

    // 버전 둘을 골라 나란히 비교한다(US-SM-20).
    await page.getByRole("checkbox", { name: "v1 고르기" }).check();
    await page.getByRole("checkbox", { name: "v2 고르기" }).check();
    await page.getByRole("link", { name: "나란히 비교", exact: true }).click();
    await expect(page).toHaveURL(
      new RegExp(`/research/strategies/${first.strategy_id}/compare\\?versions=1(%2C|,)2`, "u"),
    );
    await expect(page.getByRole("heading", { level: 1, name: "버전 나란히 비교" })).toBeVisible();
    // 한 표에서 한 열이 한 버전이다: 바꾼 것 → 같은 실행 설정끼리의 숫자 → 판정을 위에서 아래로 읽는다.
    const table = page.getByRole("region", { name: "조건과 성과", exact: true });
    await expect(table.getByRole("columnheader", { name: "v1", exact: true })).toBeVisible();
    await expect(table.getByRole("columnheader", { name: "v2", exact: true })).toBeVisible();
    await expect(table.getByRole("row", { name: /^변경 메모/u })).toContainText(
      "느린 선을 60일로 늘림",
    );
    const changes = table.getByRole("row", { name: /^기준과 달라진 것/u });
    await expect(changes.getByRole("cell").nth(0)).toHaveText("기준");
    await expect(changes.getByRole("cell").nth(1)).toContainText("의 60일 지수이동평균");
    const returns = table.getByRole("row", { name: /^총수익률/u }).getByRole("cell");
    await expect(returns).toHaveText([/^(상승 |하락 )?[+−]?\d+\.\d{2}%$/u, /^(상승 |하락 )?[+−]?\d+\.\d{2}%$/u]);
    // 기준 대비는 기준 열이 비고, 다른 열은 총수익률 차(%p)다.
    await expect(table.getByRole("row", { name: /^기준 대비/u }).getByRole("cell")).toHaveText([
      "—",
      /^[+−]?\d+\.\d{2}%p$/u,
    ]);
    const runs = table.getByRole("row", { name: /^실행/u }).getByRole("link");
    await expect(runs.nth(0)).toHaveAttribute("href", `/research/backtests/${runIds[0]}`);
    await expect(runs.nth(1)).toHaveAttribute("href", `/research/backtests/${runIds[1]}`);
    // 버전마다 그 실행의 세션 수와 데이터 출처가 따로 붙는다 — 묶음 안에서도 출처는 실행의 것이다.
    await expect(table.getByRole("row", { name: /^실행 조건/u })).toBeVisible();
    await expect(table.getByRole("row", { name: /^데이터/u }).getByRole("cell")).toHaveText([
      /\d+세션.*연습용 데이터/u,
      /\d+세션.*연습용 데이터/u,
    ]);
    await expect(table.getByRole("row", { name: /^판정/u }).getByRole("cell")).toHaveText([
      /판정 없음$/u,
      /후보$/u,
    ]);
    // 같은 실행 설정으로 끝난 두 버전의 누적 수익률이 한 차트에 겹친다.
    const curves = page.getByRole("region", { name: "누적 수익률 겹쳐 보기" });
    await expect(
      curves.getByRole("img", { name: "버전 2개의 누적 수익률을 겹친 선 차트" }),
    ).toBeVisible();
    // 차트 제목이 어느 묶음의 어떤 데이터인지 말한다.
    await expect(curves.getByRole("heading", { name: /^실행 조건 .* · 연습용 데이터$/u })).toBeVisible();
    // 좁은 화면에서도 넓은 표는 자기 칸 안에서 스크롤하고 페이지는 가로로 넘치지 않는다.
    const wideViewport = page.viewportSize();
    await page.setViewportSize({ width: 360, height: 800 });
    expect(
      await page.evaluate(
        () => {
          const root = globalThis.document.documentElement;
          return root.scrollWidth - root.clientWidth;
        },
      ),
    ).toBeLessThanOrEqual(0);
    if (wideViewport) await page.setViewportSize(wideViewport);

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

test(
  "US-DM-04 US-DM-10 US-SM-03 결과 화면이 이 실행의 맥락과 종목 쏠림을 보이고, 규칙 고치기로 간 편집기가 실행 설정을 이어받아 메모와 함께 저장하고 백테스트한다",
  { tag: ["@story", "@US-DM-04", "@US-DM-10", "@US-SM-03"] },
  async ({ page }) => {
    test.setTimeout(300_000);
    const title = `US-SM-03 메모 ${Date.now()}`;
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
          body: { expected_revision: first.revision, format: "yaml", source: document(title, 60) },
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

    // v2 실행의 결과 화면: 이 버전에서 바꾼 것과, 같은 실행 설정으로 돌린 v1 실행의 숫자가 나란히 보인다.
    await page.goto(`/research/backtests/${runIds[1]}`);
    const context = page.getByRole("region", { name: "이 실행의 맥락" });
    await expect(context).toContainText("v1 → v2 에서 바꾼 것");
    await expect(context).toContainText("의 60일 지수이동평균");
    await expect(context).toContainText("직전 버전 대비");
    await expect(context).toContainText(/총수익률 v1 [+−]?\d+\.\d{2}% → v2 [+−]?\d+\.\d{2}%/u);
    await expect(context.getByRole("link", { name: "v1 실행 열기" })).toHaveAttribute(
      "href",
      `/research/backtests/${runIds[0]}`,
    );
    await expect(context.getByRole("link", { name: "차이 보기" })).toHaveAttribute(
      "href",
      new RegExp(`/research/strategies/${first.strategy_id}/compare\\?versions=1(%2C|,)2`, "u"),
    );
    // 한 종목만 고르는 전략이라 수익이 그 종목에 기댄다 — 「운일까, 튼튼할까」가 쏠림을 말한다.
    await expect(page.getByRole("region", { name: "종목 쏠림" })).toContainText(
      /초기 자본 대비 손익률|손익률이 0 에 가까워/u,
    );
    // v1 실행에는 견줄 앞 버전이 없다.
    await page.goto(`/research/backtests/${runIds[0]}`);
    await expect(page.getByRole("region", { name: "이 실행의 맥락" })).toContainText(
      "첫 버전이라 견줄 앞 버전이 없어요.",
    );

    // 「규칙 고치기」로 간 편집기는 그 실행의 기간 · 유니버스를 이어받아, 설정을 다시 채우지 않아도 실행할 수 있다.
    await page.goto(`/research/backtests/${runIds[1]}`);
    await page.getByRole("link", { name: "규칙 고치기" }).click();
    await expect(page).toHaveURL(
      new RegExp(`/research/strategies/${first.strategy_id}/revisions/2`, "u"),
    );
    await page.getByRole("tab", { name: "YAML", exact: true }).click();
    await expectPhase(page, "저장됨");
    // 실행 설정이 비어 있으면 이 단추는 막혀 있다 — 열려 있다는 것이 이어받았다는 뜻이다.
    await expect(backtest(page)).toBeEnabled();
    await expect(page.getByText(RUN_ENVIRONMENT.start, { exact: false }).first()).toBeVisible();

    // 저장본을 고치면 저장 버튼 아래에 바꾼 것과 메모 칸이 생기고, 「저장하고 백테스트」가 새 버전으로 실행한다.
    await replaceSource(page, document(title, 90));
    await expectPhase(page, "검증 통과");
    const changes = page.getByText(/^바꾼 것 \d+건$/u);
    await expect(changes).toBeVisible();
    await changes.click();
    await expect(page.getByText("의 90일 지수이동평균", { exact: false }).first()).toBeVisible();
    await page.getByRole("textbox", { name: "왜 바꿨나요? (선택)" }).fill("느린 선을 90일로 더 늘림");
    await page.getByRole("button", { name: "저장하고 백테스트", exact: true }).click();
    await expect(page).toHaveURL(
      new RegExp(`/research/strategies/${first.strategy_id}/revisions/3`, "u"),
    );
    await expectPhase(page, "저장됨");

    // 세션의 v3 카드에 메모와 그 버전으로 돌린 백테스트가 남는다.
    await page.goto(`/research/strategies/${first.strategy_id}`);
    const latest = page.getByRole("article", { name: "v3" });
    await expect(latest).toContainText("느린 선을 90일로 더 늘림");
    await expect
      .poll(
        async () => {
          await page.reload();
          return latest.getByRole("link", { name: "백테스트" }).count();
        },
        { timeout: 60_000, intervals: [2_000] },
      )
      .toBeGreaterThan(0);
  },
);
