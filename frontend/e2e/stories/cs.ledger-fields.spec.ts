/**
 * 김철수의 스토리 e2e — 원장에 이미 있던 지분 · 자사주 · 주식 수 · 배당과 고가 · 저가 필드를 팩터 재료로 쓴다(US-CS-19).
 *
 * 스토리 문구와 수용 기준의 정본은 `docs/product/user-stories/stories/cs.md`다. 여기서는 그 가운데 최대주주
 * 지분율 필드 하나로 팩터를 만들어, 필드 계약에 있어 검증을 통과하고 추적에서 종목마다 값이 읽히는지만 본다.
 * 정기보고서 표의 보고서 · 줄 고르기(최근 사업보고서 · 보통주 줄 합 · 빈 값 규칙)는 원장 뷰 시험과 backend 어댑터
 * 테스트가 본다.
 */
import { expect, test } from "@playwright/test";

import {
  expectPhase,
  fillRunEnvironment,
  GOLDEN,
  mustReplace,
  openEditor,
  openTraceSource,
  openTraceWorkspace,
  replaceSource,
  saveAndWaitForRevision,
} from "../workbench-helpers";

/** 최대주주 지분율 합을 같은 날 종목 사이에서 z-score 로 바꾼다. 결측 처리는 실행 설정의 몫이다. */
const HOLDER_FACTOR = `  - factor_id: holder_stake
    label: "최대주주 지분율"
    direction: high
    weight: 0.4
    graph:
      nodes:
        - kind: field
          node_id: stake
          field_id: event.largest_holder_stake
        - kind: cross_sectional
          node_id: stake_z
          operator: zscore
          input_node_id: stake
      output_node_id: stake_z
`;
const SECURITY_IDS = ["sec-005930-1", "sec-000660-1", "sec-035420-1"];
/** 화면이 숫자를 찍는 모양(`Intl.NumberFormat("en-US")`). 결측은 "—"라 여기에 맞지 않는다. */
const NUMBER = /^-?\d[\d,]*(?:\.\d+)?$/u;
/** 노드 값 상태 배지는 숨은 상태 낱말을 앞에 붙이므로 끝만 본다(#350). */
const STATUS_OK = /계산됨$/u;

test(
  "US-CS-19 최대주주 지분율 필드로 팩터를 만들면 검증을 통과하고 추적 원시 데이터에 종목마다 값이 보인다",
  { tag: ["@story", "@US-CS-19"] },
  async ({ page }) => {
    test.setTimeout(120_000);
    const source = mustReplace(
      mustReplace(GOLDEN, "퀄리티 모멘텀", "US-CS-19 지분 팩터"),
      "portfolio:\n",
      `${HOLDER_FACTOR}portfolio:\n`,
    );
    await openEditor(page, "/research/strategies/new");
    await replaceSource(page, source);
    // 연결된 데이터의 필드 계약에 없으면 "검증 오류"와 필드를 찾을 수 없다는 문제가 뜬다(US-CS-02).
    await expectPhase(page, "검증 통과");
    await saveAndWaitForRevision(page, 1);
    await fillRunEnvironment(page);
    await openTraceWorkspace(page);

    await page
      .getByRole("textbox", { name: "종목 ID", exact: true })
      .fill(SECURITY_IDS.join(", "));
    await page
      .getByRole("combobox", { name: "팩터", exact: true })
      .selectOption("holder_stake");
    await page
      .getByRole("combobox", { name: "노드", exact: true })
      .selectOption("stake_z");
    await page.getByRole("button", { name: "추적 실행" }).click();
    await openTraceSource(page);
    await expect(page.getByLabel("추적 재현 정보")).toBeVisible({
      timeout: 60_000,
    });

    // 원시 데이터: 팩터가 읽은 지분율 필드 값이 종목마다 숫자로 있다.
    await page.getByRole("tab", { name: "원시 데이터" }).click();
    const raw = page.getByRole("tabpanel", { name: "원시 데이터" });
    for (const securityId of SECURITY_IDS) {
      const row = raw
        .getByRole("row")
        .filter({ hasText: securityId })
        .filter({ hasText: "event.largest_holder_stake" })
        .first();
      await expect(row.getByRole("cell").nth(2)).toHaveText(NUMBER);
    }

    // 선택 노드: 표준화한 값이 종목마다 숫자이고 상태가 계산됨이다.
    await page.getByRole("tab", { name: "선택 노드" }).click();
    const node = page.getByRole("tabpanel", { name: "선택 노드" });
    for (const securityId of SECURITY_IDS) {
      const cells = node
        .getByRole("row")
        .filter({ hasText: securityId })
        .filter({ hasText: "stake_z" })
        .getByRole("cell");
      // 열: 종목 · 노드 · 연산 · 입력 · 값 · 상태
      await expect(cells.nth(4)).toHaveText(NUMBER);
      await expect(cells.nth(5)).toHaveText(STATUS_OK);
    }
  },
);
