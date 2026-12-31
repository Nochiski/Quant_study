/**
 * 김철수의 스토리 e2e — 청산 규칙을 진입 조건과 따로 적어 보유 종목을 보유 기간·손절로 정리한다(US-CS-23).
 *
 * 스토리 문구와 수용 기준의 정본은 `docs/product/user-stories/stories/cs.md`다. 규칙의 판정·사유는 backend
 * 가 정하므로(`tests/domain/test_exit_holding_book.py`) 여기서는 화면이 그 결과를 그대로 보이는지만 본다.
 * 청산이 걸리는 신호일은 연습용 데이터에 묶어 적지 않고, 같은 문서의 실행 계획 미리보기에서 찾는다.
 */
import {
  expect,
  test,
  type APIRequestContext,
  type Page,
} from "@playwright/test";

import type {
  CompiledDocument,
  PortfolioPreview,
} from "../../src/shared/api/generated";
import { waitForSettledDocument } from "../editor-helpers";
import {
  BACKEND,
  expectPhase,
  fillRunEnvironment,
  mustReplace,
  openEditor,
  openEditorWorkspace,
  openTraceSource,
  openTraceWorkspace,
  replaceSource,
} from "../workbench-helpers";

const ENVIRONMENT = {
  start: "2023-11-01",
  end: "2024-01-12",
  universe_id: "krx.common-stock",
} as const;
const SECURITIES = ["sec-005930-1", "sec-000660-1", "sec-035420-1"];
const SOURCE = `schema_version: "1.2"
title: "US-CS-23 청산 규칙"
factors:
  - factor_id: level
    label: "수정 종가 수준"
    direction: high
    graph:
      nodes:
        - {node_id: value, kind: field, field_id: price.adj_close}
      output_node_id: value
  - factor_id: mark
    label: "손익 기준 가격"
    direction: high
    graph:
      nodes:
        - {node_id: value, kind: field, field_id: price.adj_close}
      output_node_id: value
portfolio:
  selection_count: 2
  rebalance: every_n_sessions
  rebalance_every_n_sessions: 1
risk:
  max_name_weight: 1
  max_sector_weight: 1
exit:
  price_factor_id: mark
  stop_loss: 0.08
  max_holding_sessions: 5
`;

const pipeline = (page: Page) =>
  page.getByRole("region", { name: "전략 파이프라인" });
const problems = (page: Page) =>
  page.getByRole("region", { name: "문제", exact: true });
const linked = (page: Page, id: string) =>
  page
    .getByRole("list", { name: "연결 추적", exact: true })
    .getByRole("listitem", { name: id, exact: true });

/** 보유 기간 청산이 나가면서 다른 종목은 보유로 남는 신호일을 같은 문서의 실행 계획에서 찾는다. */
const frameWithAnExitAndAHolding = async (request: APIRequestContext) => {
  const compiled = (await (
    await request.post(`${BACKEND}/api/v1/strategy-documents/compile`, {
      data: { source: SOURCE, format: "yaml" },
    })
  ).json()) as CompiledDocument;
  const preview = (await (
    await request.post(`${BACKEND}/api/v1/portfolio/preview`, {
      data: { spec: compiled.spec, environment: ENVIRONMENT },
    })
  ).json()) as PortfolioPreview;
  for (const frame of preview.tape.frames) {
    const exited = frame.candidates.find((candidate) =>
      candidate.exclusion_reasons.includes("exit_holding_period"),
    );
    const held = frame.candidates.find((candidate) => candidate.selected);
    if (exited !== undefined && held !== undefined)
      return {
        asOf: frame.signal_as_of,
        exited: exited.security_id,
        held: held.security_id,
      };
  }
  throw new Error(
    "연습용 데이터의 실행 계획에 보유 기간 청산과 보유 종목이 함께 있는 신호일이 없다",
  );
};

test(
  "US-CS-23 청산 규칙을 적으면 검증·카드·문제 목록에 보이고, 추적에서 청산 사유와 보유 종목을 본다",
  { tag: ["@story", "@US-CS-23"] },
  async ({ page, request }) => {
    test.setTimeout(180_000);
    await openEditor(page, "/research/strategies/new");
    await replaceSource(page, SOURCE);
    await expectPhase(page, "검증 통과");

    const row = (text: string) =>
      problems(page).getByRole("listitem").filter({ hasText: text });
    await expect(row("합성 점수에서는 빠집니다")).toContainText(
      "/exit/price_factor_id",
    );
    await expect(
      row("체결 기준가 팩터(execution_price_factor_id)가 없어"),
    ).toContainText("/exit/execution_price_factor_id");

    await openEditorWorkspace(page);
    await page.getByRole("tab", { name: "그래프", exact: true }).click();
    await expect(
      pipeline(page).getByRole("spinbutton", { name: "손절 폭", exact: true }),
    ).toHaveValue("0.08");
    await expect(
      pipeline(page).getByRole("spinbutton", {
        name: "보유 세션 상한",
        exact: true,
      }),
    ).toHaveValue("5");
    await expect(pipeline(page)).toContainText("이상 내리면 판다");
    await expect(pipeline(page)).toContainText("거래일 보유하면 판다");

    await page.getByRole("tab", { name: "YAML", exact: true }).click();
    await replaceSource(
      page,
      mustReplace(
        SOURCE,
        "  rebalance: every_n_sessions\n  rebalance_every_n_sessions: 1\n",
        "  rebalance: monthly\n",
      ),
    );
    await waitForSettledDocument(page);
    const unsupported = row("이 칸을 every_n_sessions 로 바꾸세요");
    await expect(unsupported).toContainText(
      "청산 규칙은 이 설정과 함께 쓸 수 없습니다",
    );
    await expect(unsupported).toContainText("/portfolio/rebalance");

    await replaceSource(page, SOURCE);
    await expectPhase(page, "검증 통과");
    await fillRunEnvironment(page, {}, ENVIRONMENT);
    const { asOf, exited, held } = await frameWithAnExitAndAHolding(request);

    await openTraceWorkspace(page);
    const controls = page.getByRole("form", { name: "전략 추적 범위" });
    await controls.getByLabel("기준일", { exact: true }).fill(asOf);
    await controls
      .getByRole("textbox", { name: "종목 ID", exact: true })
      .fill(SECURITIES.join(", "));
    await controls
      .getByRole("combobox", { name: "팩터", exact: true })
      .selectOption("level");
    await controls
      .getByRole("button", { name: "추적 실행", exact: true })
      .click();
    await openTraceSource(page);
    await expect(page.getByLabel("추적 재현 정보")).toBeVisible({
      timeout: 60_000,
    });
    await expect(page.getByLabel("추적 재현 정보")).toContainText(asOf);

    await expect(linked(page, exited)).toContainText("보유 기간이 차서 청산");
    await expect(linked(page, held)).toContainText("선택됨");
  },
);
