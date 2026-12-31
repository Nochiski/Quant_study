import {
  expect,
  test,
  type Browser,
  type Locator,
  type Page,
  type Route,
} from "@playwright/test";
import { spawnSync } from "node:child_process";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { messages } from "../src/shared/config/messages";

import {
  compileStrategyDocument,
  createStrategy,
  explainFactorGraph,
  getBacktestResult,
  getStrategyDocument,
  getStrategyTemplate,
  traceStrategy,
  type BacktestRunSpec,
  type BacktestRunState,
  type BacktestStartResponse,
  type StartBacktestErrors,
  type StrategyTraceRequest,
} from "../src/shared/api/generated";
import { runtimeDatabasePath } from "./runtime";
import {
  apiClient,
  backtest,
  currentSource,
  editor,
  expectPhase,
  fillRunEnvironment,
  GOLDEN,
  mustReplace,
  openEditor,
  openRunSettingsGroup,
  openTraceWorkspace,
  openEditorWorkspace,
  openTraceSource,
  REQUESTED_ENVIRONMENT,
  replaceSource,
  requestedEnvironment,
  requireData,
  runSettingsInputs,
  save,
  saveAndWaitForRevision,
  strategyIdentity,
  upgradeBanner,
  upgradeButton,
  upgradeFromBanner,
  validate,
} from "./workbench-helpers";

const ownDirectory = dirname(fileURLToPath(import.meta.url));
/** mock 데이터 스냅샷 id — fixture 데이터의 판 뒤에 필드 계약 판이 붙는다(#235, 둘 다 16 hex). */
const MOCK_SNAPSHOT_ID = /^mock-equity-v0\.2-[0-9a-f]{16}:[0-9a-f]{16}$/u;

/** golden 그래프 끝에 붙이는 노드. 오류 노드 뒤에 비교 대상이 있어야 근접성을 잴 수 있다. */
const TRAILING_NODE = [
  "        - kind: field",
  "          node_id: trailing",
  "          field_id: price.close",
  "",
].join("\n");

const rowFor = (region: Locator, securityId: string): Locator =>
  region.getByRole("row").filter({ hasText: securityId });

const expectBacktestResultPresentation = async (page: Page) => {
  const result = page.getByRole("article", { name: "백테스트 결과" });
  // "결과 한눈에" 카드 묶음. 계좌 요약이 늦으면 최종 평가액 카드가 없어 네 장일 수 있다.
  const highlights = result
    .getByRole("region", { name: "결과 한눈에" })
    .locator(".metric-highlights");
  const backgrounds = new Map<string, string>();
  const scenarios = [
    { width: 1440, height: 900, colorScheme: "light", columns: 4 },
    { width: 1440, height: 900, colorScheme: "dark", columns: 4 },
    { width: 800, height: 900, colorScheme: "light", columns: 2 },
    { width: 800, height: 900, colorScheme: "dark", columns: 2 },
    { width: 520, height: 900, colorScheme: "light", columns: 1 },
    { width: 520, height: 900, colorScheme: "dark", columns: 1 },
  ] as const;

  for (const scenario of scenarios) {
    await page.setViewportSize({
      width: scenario.width,
      height: scenario.height,
    });
    await page.emulateMedia({ colorScheme: scenario.colorScheme });
    await expect
      .poll(() => page.evaluate(() => document.documentElement.dataset.theme))
      .toBe(scenario.colorScheme);
    await expect(result).toHaveCSS("display", "grid");
    await expect(highlights).toHaveCSS("display", "grid");

    const background = await result.evaluate(
      (element) => getComputedStyle(element).backgroundColor,
    );
    const columns = await highlights.evaluate(
      (element) => getComputedStyle(element).gridTemplateColumns,
    );
    // auto-fit 이 접은 빈 칸(0px)은 세지 않는다. 넓은 화면은 카드가 모두 한 줄에 선다(4장 이상).
    const tracks = columns.trim().split(/\s+/u).filter((track) => track !== "0px");
    if (scenario.columns === 4) expect(tracks.length).toBeGreaterThanOrEqual(4);
    else expect(tracks).toHaveLength(scenario.columns);
    expect(background).not.toBe("rgba(0, 0, 0, 0)");
    backgrounds.set(`${scenario.width}-${scenario.colorScheme}`, background);

    const box = await result.boundingBox();
    expect(box).not.toBeNull();
    if (box !== null) {
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(scenario.width + 1);
    }
    // 셸 칸 안쪽 여백이 있다 — 제목 줄이 창 위 끝에, 카드가 사이드바 경계와 창 끝에 붙지 않는다(#261).
    const shell = await page.getByRole("main").boundingBox();
    const title = await page
      .getByRole("heading", { name: "백테스트 실행", level: 1 })
      .boundingBox();
    expect(shell).not.toBeNull();
    expect(title).not.toBeNull();
    if (shell !== null && title !== null && box !== null) {
      expect(title.y - shell.y).toBeGreaterThanOrEqual(12);
      expect(box.x - shell.x).toBeGreaterThanOrEqual(12);
      expect(shell.x + shell.width - (box.x + box.width)).toBeGreaterThanOrEqual(
        12,
      );
    }
  }

  expect(backgrounds.get("1440-light")).not.toBe(backgrounds.get("1440-dark"));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({ colorScheme: "light" });
};

/**
 * 은퇴 버전 동결 row 를 backend 테스트 헬퍼 CLI 로 격리 SQLite에 직접 심고, 심은 전략 id 를 CLI 가 알린
 * 순서대로 돌려준다. `1.0` 은 YAML 원문 문서와 source 없는 legacy JSON 두 row, `1.1` 은 원문 문서 한 row 다.
 * 은퇴 버전 인코더가 없으므로 API로는 만들 수 없다. revision은 불변이라 serial 그룹 재시도가 같은 DB를
 * 다시 쓰면 지울 수 없으므로 시도마다 고유한 전략 id를 심는다(id 뒤 suffix). DB 경로와 suffix는 공백이
 * 있어도 shell이 쪼개지 않도록 환경 변수로 넘긴다.
 */
const seedFrozenRevisionRows = (schema: "1.0" | "1.1"): string[] => {
  const result = spawnSync(
    "uv",
    ["run", "python", "tests/frozen_revision_rows.py"],
    {
      cwd: resolve(ownDirectory, "../../backend"),
      encoding: "utf8",
      shell: process.platform === "win32",
      env: {
        ...process.env,
        STRATEGY_WORKBENCH_E2E_DB: runtimeDatabasePath(),
        STRATEGY_WORKBENCH_E2E_SEED_SUFFIX: `-${Date.now().toString(36)}`,
        STRATEGY_WORKBENCH_E2E_SEED_SCHEMA: schema,
      },
    },
  );
  if (result.status !== 0) {
    throw new Error(
      `frozen revision seeding failed — schema=${schema} status=${result.status} stdout=${result.stdout} stderr=${result.stderr}`,
    );
  }
  // CLI 는 심은 row 를 `<전략 id>@<revision>` 으로 적어 ", " 로 잇는다(backend 계약 테스트가 고정한다).
  return result.stdout
    .trim()
    .split(", ")
    .map((row) => row.split("@")[0]);
};

const openConflictingEditor = async (browser: Browser, revisionUrl: string) => {
  const context = await browser.newContext({
    locale: "ko-KR",
    timezoneId: "Asia/Seoul",
    viewport: { width: 1440, height: 900 },
    colorScheme: "light",
  });
  const page = await context.newPage();
  await openEditor(page, revisionUrl);
  await expectPhase(page, "저장됨");
  return { context, page };
};

test.describe("professional YAML workflow", () => {
  test.describe.configure({ mode: "serial" });
  test.setTimeout(180_000);

  test("migrates old bookmarks without mounting the retired editor", async ({
    page,
  }) => {
    await openEditor(page, "/?step=portfolio&run=bt-old");
    await expect(page).toHaveURL(
      /\/research\/strategies\/new\?.*draft=draft-[a-f0-9]{32}/u,
    );
    expect(page.url()).not.toContain("step=");
    expect(page.url()).not.toContain("run=");
    await expect(page.getByText("Quick Builder", { exact: true })).toHaveCount(
      0,
    );

    await openEditor(page, "/legacy/builder?step=risk&run=bt-old");
    await expect(page).toHaveURL(
      /\/research\/strategies\/new\?.*draft=draft-[a-f0-9]{32}/u,
    );
    await expect(page.getByRole("link", { name: "기존 편집기" })).toHaveCount(
      0,
    );
  });

  test("creates, recovers, validates, versions, traces and backtests", { tag: ["@story", "@US-SM-01", "@US-SM-03", "@US-SM-05", "@US-CS-03"] }, async ({
    browser,
    page,
  }) => {
    const titleV1 = "P6-06 E2E 모멘텀";
    const sourceV1 = GOLDEN.replace("퀄리티 모멘텀", titleV1);
    await openEditor(page, "/research/strategies/new");

    const draftSaved = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        new URL(response.url()).pathname.startsWith(
          "/api/v1/strategy-drafts/",
        ) &&
        response.status() === 200,
    );
    await replaceSource(page, sourceV1);
    await expectPhase(page, "검증 통과");
    await draftSaved;
    await expect
      .poll(() =>
        page.evaluate(() =>
          localStorage.getItem("strategy-workbench.draft.new"),
        ),
      )
      .not.toBeNull();
    const draftUrl = new URL(page.url());

    await page.reload();
    await expect(editor(page)).toBeVisible();
    const localRecovery = page.getByRole("region", { name: "복구본" });
    await expect(localRecovery).toBeVisible();
    await expect(
      page.getByRole("region", { name: "복구할 서버 초안" }),
    ).toBeVisible();
    await localRecovery
      .getByRole("button", { name: "복구본 불러오기" })
      .click();
    await expect.poll(() => currentSource(page)).toBe(sourceV1);
    await page
      .getByRole("region", { name: "복구할 서버 초안" })
      .getByRole("button", { name: "서버 초안 적용" })
      .click();
    await expect.poll(() => currentSource(page)).toBe(sourceV1);
    const recoveredUrl = new URL(page.url());
    expect(recoveredUrl.pathname).toBe(draftUrl.pathname);
    expect(recoveredUrl.searchParams.get("draft")).toBe(
      draftUrl.searchParams.get("draft"),
    );

    const invalid = sourceV1.replace("max_name_weight", "max_name_wieght");
    await replaceSource(page, invalid);
    await expectPhase(page, "구조 오류");
    await expect(save(page)).toBeDisabled();
    await expect(backtest(page)).toBeDisabled();
    const problems = page.getByRole("region", { name: "문제" });
    await expect(problems).toContainText("/risk/max_name_wieght");
    // P1-05: 구조 오류는 한글 문장으로 오고, 오타에는 가까운 키를 제안한다. 문장은 계약 문자열인
    // 키를 번역하지 않고 백틱으로 인용하며, 같은 제안이 기계가 읽는 자리에도 실린다.
    await expect(problems).toContainText("모르는 키입니다");
    await expect(problems).toContainText("혹시 `max_name_weight`인가요?");
    await expect(problems).toContainText("got='max_name_wieght'");
    await expect(problems).toContainText("suggestion='max_name_weight'");
    await expect(problems).not.toContainText("unknown key");

    await replaceSource(page, sourceV1);
    await expectPhase(page, "검증 통과");
    await expect(validate(page)).toBeEnabled();
    const compiled = page.waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        new URL(response.url()).pathname ===
          "/api/v1/strategy-documents/compile" &&
        response.status() === 200,
    );
    await validate(page).click();
    await compiled;
    await expectPhase(page, "검증 통과");

    await saveAndWaitForRevision(page, 1);
    const { strategyId } = strategyIdentity(page);
    await page.reload();
    await expect(editor(page)).toBeVisible();
    await expectPhase(page, "저장됨");
    await expect.poll(() => currentSource(page)).toBe(sourceV1);

    const titleV2 = `${titleV1} v2`;
    const sourceV2 = sourceV1.replace(titleV1, titleV2);
    await replaceSource(page, sourceV2);
    await expectPhase(page, "검증 통과");
    await saveAndWaitForRevision(page, 2);
    const v2Url = `${new URL(page.url()).pathname}`;

    await page.getByRole("button", { name: "리비전 변경 비교", exact: true }).click();
    const diff = page.getByRole("region", { name: "StrategySpec Diff" });
    await expect(diff).toBeVisible();
    await expect(diff.getByText("저장 revision 비교")).toBeVisible();
    await expect(diff.getByLabel("기준 revision")).toHaveValue("1");
    await expect(diff.getByLabel("대상 revision")).toHaveValue("2");
    await expect(diff).toContainText("/title");

    await page.getByRole("tab", { name: "YAML", exact: true }).click();
    const conflicting = await openConflictingEditor(browser, v2Url);
    const sourceV3 = sourceV2.replace(titleV2, `${titleV1} v3`);
    await replaceSource(page, sourceV3);
    await expectPhase(page, "검증 통과");
    await saveAndWaitForRevision(page, 3);

    const finalTitle = `${titleV1} conflict v4`;
    const finalSource = sourceV2
      .replace(titleV2, finalTitle)
      .replace("selection_count: 20", "selection_count: 2");
    await replaceSource(conflicting.page, finalSource);
    await expectPhase(conflicting.page, "검증 통과");
    await expect(save(conflicting.page)).toBeEnabled();
    const conflictResponse = conflicting.page.waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        new URL(response.url()).pathname ===
          `/api/v1/strategy-documents/${strategyId}/revisions` &&
        response.status() === 409,
    );
    await save(conflicting.page).click();
    expect((await conflictResponse).status()).toBe(409);
    const conflict = conflicting.page.getByRole("region", {
      name: "리비전 충돌",
    });
    await expect(conflict).toBeVisible();
    await expect(conflict).toContainText("서버 최신 v3 · 현재 기준 v2");
    await expect.poll(() => currentSource(conflicting.page)).toBe(finalSource);
    await conflict
      .getByRole("button", { name: "현재 전체 문서로 v4 생성" })
      .click();
    await expect(conflicting.page).toHaveURL(
      new RegExp(
        `/research/strategies/${strategyId}/revisions/4(?:\\?.*)?$`,
        "u",
      ),
    );
    await expectPhase(conflicting.page, "저장됨");
    await expect.poll(() => currentSource(conflicting.page)).toBe(finalSource);

    const savedV4 = requireData(
      (
        await getStrategyDocument({
          client: apiClient,
          path: { strategy_id: strategyId, revision: 4 },
        })
      ).data,
      "get v4 strategy document",
    );
    expect(savedV4.source).toBe(finalSource);
    expect(savedV4.generated).toBe(false);
    expect(savedV4.origin).toBe("document");

    const workflow = conflicting.page;
    const securityIds = ["sec-005930-1", "sec-000660-1", "sec-035420-1"];
    const savedFactors = savedV4.spec.factors ?? [];
    const factor = savedFactors[0];
    if (factor === undefined) throw new Error("saved v4 has no factor");
    const traceRequest: StrategyTraceRequest = {
      strategy_source: {
        kind: "saved_revision",
        strategy_id: strategyId,
        revision: 4,
        expected_spec_hash: savedV4.spec_hash,
      },
      environment: REQUESTED_ENVIRONMENT,
      security_ids: securityIds,
      factor_id: factor.factor_id,
      node_ids: factor.graph.nodes.map((node) => node.node_id),
      include_raw: true,
      offset: 0,
      limit: factor.graph.nodes.length * securityIds.length,
    };
    // 추적은 실행 설정의 기간·유니버스 위에서 돈다(P3-02). 이 페이지는 따로 연 브라우저 문맥이라
    // 마지막 사용값이 없어 사용자가 정한다.
    await fillRunEnvironment(workflow);
    await openTraceWorkspace(workflow);
    await workflow
      .getByRole("textbox", { name: "종목 ID", exact: true })
      .fill(securityIds.join(", "));
    await workflow
      .getByRole("combobox", { name: "노드", exact: true })
      .selectOption("mom_252");
    await expect(
      workflow.getByRole("button", { name: "추적 실행" }),
    ).toBeEnabled();
    const submittedTrace = workflow.waitForRequest(
      (request) =>
        request.method() === "POST" &&
        new URL(request.url()).pathname === "/api/v1/strategies/debug/trace",
    );
    await workflow.getByRole("button", { name: "추적 실행" }).click();
    expect((await submittedTrace).postDataJSON()).toEqual(traceRequest);
    const provenance = workflow.getByLabel("추적 재현 정보");
    await openTraceSource(workflow);
    await expect(provenance).toBeVisible({ timeout: 60_000 });

    const trace = requireData(
      (await traceStrategy({ client: apiClient, body: traceRequest })).data,
      "trace saved v4",
    );
    expect(trace).toMatchObject({
      spec_hash: savedV4.spec_hash,
      snapshot_id: expect.stringMatching(MOCK_SNAPSHOT_ID),
      registry_version: "factor-registry-v1",
      as_of: "2026-07-31",
      factor_id: "momentum",
      raw_truncated: false,
      provenance: {
        kind: "saved_revision",
        spec_hash: savedV4.spec_hash,
        schema_version: savedV4.schema_version,
        strategy_id: strategyId,
        revision: 4,
        source_hash: savedV4.source_hash,
      },
      trace: { offset: 0, limit: 6, returned: 6, has_more: false },
    });
    expect(trace.spec_hash).toHaveLength(64);
    expect(trace.plan_hash).toHaveLength(64);
    expect(trace.raw.every((row) => row.available_date <= trace.as_of)).toBe(
      true,
    );
    expect(
      trace.raw.map(
        ({ security_id, field_id, value, available_date, kind }) => ({
          security_id,
          field_id,
          value,
          available_date,
          kind,
        }),
      ),
    ).toEqual([
      {
        security_id: "sec-000660-1",
        field_id: "price.adj_close",
        value: 212_570,
        available_date: "2026-07-31",
        kind: "observed",
      },
      {
        // mock 의 005930 은 1:50 분할이 있어 전방 조정가는 원주가의 50배다(첫 관측 수준 고정).
        security_id: "sec-005930-1",
        field_id: "price.adj_close",
        value: 5_814_250,
        available_date: "2026-07-31",
        kind: "observed",
      },
      {
        security_id: "sec-035420-1",
        field_id: "price.adj_close",
        value: 308_855,
        available_date: "2026-07-31",
        kind: "observed",
      },
    ]);

    const close660 = requireData(
      trace.trace.rows.find(
        (row) => row.node_id === "close" && row.security_id === "sec-000660-1",
      ),
      "close trace for sec-000660-1",
    );
    expect(close660).toEqual({
      node_id: "close",
      operation: "field",
      as_of: "2026-07-31",
      security_id: "sec-000660-1",
      value: 212_570,
      status: "ok",
      inputs: [],
    });
    const momentum660 = requireData(
      trace.trace.rows.find(
        (row) =>
          row.node_id === "mom_252" && row.security_id === "sec-000660-1",
      ),
      "momentum trace for sec-000660-1",
    );
    expect(momentum660).toEqual({
      node_id: "mom_252",
      operation: "time_series.momentum",
      as_of: "2026-07-31",
      security_id: "sec-000660-1",
      value: 0.02667014412117008,
      status: "ok",
      inputs: [{ node_id: "close", value: 212_570 }],
    });

    const targetTrace = requireData(trace.target ?? undefined, "target trace");
    const candidate660 = requireData(
      targetTrace.candidates.find((row) => row.security_id === "sec-000660-1"),
      "candidate for sec-000660-1",
    );
    expect(candidate660).toMatchObject({
      eligible: true,
      selected: true,
      rank: 2,
      side: "long",
      target_weight: 0.05,
      exclusion_reasons: [],
    });
    // schema 1.2 의 결합 전 정규화 기본값은 순위(`rank`)다(P2-04). 세 종목 기준일 모집단에서 가운데
    // 순위라 합성 점수가 0.5 이고, 원시 모멘텀 값(0.02667…)은 노드 추적 행에 남는다.
    expect(candidate660.composite_score).toBeCloseTo(0.5);
    const construction660 = requireData(
      targetTrace.construction.find(
        (row) => row.security_id === "sec-000660-1",
      ),
      "construction for sec-000660-1",
    );
    expect(construction660).toMatchObject({
      eligible: true,
      selected: true,
      rank: 2,
      side: "long",
      unconstrained_target_weight: 1 / 2,
      constrained_target_weight: 0.05,
      constraint_effect: "adjusted",
      exclusion_reasons: [],
    });
    expect(construction660.factor_contributions).toHaveLength(1);
    expect(construction660.factor_contributions[0]).toMatchObject({
      factor_id: "momentum",
      configured_weight: 0.6,
      direction: "high",
      status: "ok",
    });
    expect(
      construction660.factor_contributions[0]?.normalized_contribution,
    ).toBeCloseTo(0.5);
    const excludedCandidate = requireData(
      targetTrace.candidates.find((row) => row.security_id === "sec-005930-1"),
      "excluded candidate for sec-005930-1",
    );
    expect(excludedCandidate).toMatchObject({
      eligible: true,
      selected: false,
      rank: 3,
      side: null,
      target_weight: 0,
      exclusion_reasons: ["outside_selection"],
    });
    expect(excludedCandidate.composite_score).toBeCloseTo(0);
    const excludedConstruction = requireData(
      targetTrace.construction.find(
        (row) => row.security_id === "sec-005930-1",
      ),
      "excluded construction for sec-005930-1",
    );
    expect(excludedConstruction).toMatchObject({
      eligible: true,
      selected: false,
      rank: 3,
      side: null,
      unconstrained_target_weight: null,
      constrained_target_weight: 0,
      constraint_effect: "not_selected",
      exclusion_reasons: ["outside_selection"],
    });

    await expect(provenance).toContainText(trace.snapshot_id);
    await expect(provenance).toContainText("factor-registry-v1");
    await expect(provenance).toContainText("2026-07-31");
    await expect(provenance.getByTitle(trace.spec_hash)).toBeVisible();
    await expect(provenance.getByTitle(trace.plan_hash)).toBeVisible();
    const linked = workflow.getByRole("tabpanel", { name: "연결 추적" });
    const linkedList = linked.getByRole("list", { name: "연결 추적" });
    const pipeline660 = linkedList.getByRole("listitem", {
      name: "sec-000660-1",
      exact: true,
    });
    await expect(pipeline660).toContainText("212,570");
    await expect(pipeline660).toContainText("0.02667014");
    await expect(pipeline660).toContainText("순위 2 · long");
    await expect(pipeline660).toContainText("50.00%");
    await expect(pipeline660).toContainText("5.00%");
    await expect(pipeline660).toContainText("제약으로 조정됨");
    const excludedPipeline = linkedList.getByRole("listitem", {
      name: "sec-005930-1",
      exact: true,
    });
    await expect(excludedPipeline).toContainText("순위 3 · 없음");
    await expect(excludedPipeline).toContainText("outside_selection");
    await expect(excludedPipeline).toContainText("0.00%");
    await expect(excludedPipeline).toContainText("선택되지 않음");

    await workflow.getByRole("tab", { name: "TargetTape" }).click();
    const target = workflow.getByRole("region", {
      name: "TargetTape 후보와 선택 노드 결과",
    });
    const target660 = rowFor(target, "sec-000660-1");
    await expect(target660).toContainText("0.02667014");
    await expect(target660).toContainText("2");
    await expect(target660).toContainText("예");
    await expect(target660).toContainText("5.00%");
    await expect(target660).toContainText("계산됨");
    const excludedTarget = rowFor(target, "sec-005930-1");
    await expect(excludedTarget).toContainText("3");
    await expect(excludedTarget).toContainText("아니요");
    await expect(excludedTarget).toContainText("outside_selection");
    await expect(excludedTarget).toContainText("0.00%");
    await workflow.getByRole("tab", { name: "원시 데이터" }).click();
    const raw = workflow.getByRole("region", {
      name: "원시 필드 값, 공개일과 데이터 상태",
    });
    const raw660 = rowFor(raw, "sec-000660-1");
    await expect(raw660).toContainText("price.adj_close");
    await expect(raw660).toContainText("212,570");
    await expect(raw660).toContainText("2026-07-31");
    await expect(raw660).toContainText("관측값");
    await workflow.getByRole("tab", { name: "선택 노드" }).click();
    const selectedNode = workflow.getByRole("region", {
      name: "선택한 FactorGraph 노드의 실제 계산 결과",
    });
    const selected660 = rowFor(selectedNode, "sec-000660-1");
    await expect(selected660).toContainText("mom_252");
    await expect(selected660).toContainText("time_series.momentum");
    await expect(selected660).toContainText("close=212,570");
    await expect(selected660).toContainText("0.02667014");
    await expect(selected660).toContainText("계산됨");

    const explanation = requireData(
      (
        await explainFactorGraph({
          client: apiClient,
          body: {
            graph: factor.graph,
            parameter_ids: (savedV4.spec.parameters ?? []).map(
              (parameter) => parameter.parameter_id,
            ),
          },
        })
      ).data,
      "explain v4 factor graph",
    );
    const plan = requireData(explanation.plan ?? undefined, "factor plan");
    expect(plan.plan_hash).toBe(trace.plan_hash);
    expect(plan).toMatchObject({
      registry_version: trace.registry_version,
      minimum_history_sessions: 252,
      as_of_policy: "available_date_lte_as_of",
      missing_policy: "drop",
      required_field_ids: ["price.adj_close"],
      output_node_id: "mom_252",
    });
    expect(plan.graph_hash).toHaveLength(64);
    await workflow.getByRole("tab", { name: "실행 계획" }).click();
    const planPanel = workflow.getByRole("tabpanel", { name: "실행 계획" });
    await expect(
      planPanel.getByText("252 세션", { exact: true }).first(),
    ).toBeVisible();
    await expect(
      planPanel.getByText("available_date_lte_as_of", { exact: false }),
    ).toBeVisible();
    await expect(planPanel.getByText("drop", { exact: true })).toBeVisible();
    await expect(planPanel.getByTitle(plan.graph_hash)).toBeVisible();
    await expect(planPanel.getByTitle(plan.plan_hash)).toBeVisible();
    for (const step of plan.steps) {
      const planRow = planPanel
        .getByRole("row")
        .filter({ hasText: step.node_id })
        .filter({ hasText: step.operation });
      await expect(planRow).toContainText(step.operation);
      await expect(planRow).toContainText(
        `${step.minimum_history_sessions} 세션`,
      );
      for (const input of step.input_node_ids)
        await expect(planRow).toContainText(input);
    }
    await expect(
      planPanel.getByText("price.adj_close", { exact: true }),
    ).toBeVisible();

    await openEditorWorkspace(workflow);
    const settingsToggle = runSettingsInputs(workflow).toggle;
    await settingsToggle.click();
    await openRunSettingsGroup(workflow, "고급 실행");
    const core = workflow.getByRole("combobox", { name: "실행 core" });
    await core.selectOption("python");
    await expect(core).toHaveValue("python");
    await core.selectOption("rust");
    const initialCash = workflow.getByRole("spinbutton", {
      name: "초기 자본 (KRW)",
    });
    // 0 이하는 backend 가 거절하므로 패널이 먼저 막고, 요약 띠가 칸 이름과 이유를 말한다(이슈 #260).
    await initialCash.fill("0");
    await expect(backtest(workflow)).toBeDisabled();
    await expect(
      runSettingsInputs(workflow).summary,
    ).toContainText(
      "실행 설정의 초기 자본 칸을 고치세요: 0보다 큰 숫자를 입력하세요.",
    );
    await initialCash.fill("123456788");
    await expect(workflow.getByText("준비됨", { exact: true })).toBeVisible();

    // 서버 거절은 코드의 번역 문장과 접힌 서버 사유로 보이고, 긴 문장이 버튼 글자를 꺾지 않는다(이슈 #260).
    // 패널이 서버의 칸 규칙을 모두 먼저 막아 실제 서버에서 이 거절을 끌어낼 입력이 없으므로, 생성 계약 모양의
    // 응답으로 시작 요청 한 번만 가로챈다.
    const rejection: StartBacktestErrors[422] = {
      detail: {
        code: "backtest.run.field_invalid",
        field: "initial_cash",
        message:
          "Value error, initial_cash must be positive — initial_cash=0.0 — field=initial_cash",
      },
    };
    const rejectStart = async (route: Route) =>
      route.request().method() === "POST"
        ? route.fulfill({ status: 422, json: rejection })
        : route.fallback();
    await workflow.route("**/api/v1/backtests", rejectStart);
    await settingsToggle.click();
    await backtest(workflow).click();
    const failure = workflow.getByRole("alert");
    await expect(failure).toContainText(
      "백테스트 시작 실패: 서버가 실행 설정의 초기 자본 칸 값을 받지 않았습니다.",
    );
    await expect(failure).not.toContainText("API request failed");
    await expect(failure).not.toContainText("status=422");
    // 서버 원문은 접힌 "서버 사유"(details) 안에 있다. 펼치기 전에는 닫혀 있다.
    const reason = failure.getByRole("group");
    await expect(reason).toContainText("서버 사유");
    await expect(reason).toContainText("initial_cash must be positive");
    await expect(reason).not.toHaveAttribute("open");
    // 한 줄짜리 버튼 높이 그대로다. 전에는 "실/행/설/정"처럼 한 음절씩 꺾여 버튼이 세로로 길어졌다.
    for (const control of [
      settingsToggle,
      workflow.getByRole("button", { name: "검증", exact: true }),
      workflow.getByRole("button", { name: "리비전 저장", exact: true }),
      backtest(workflow),
    ]) {
      const box = await control.boundingBox();
      expect(box, "툴바 버튼이 보인다").not.toBeNull();
      expect(box!.height, "툴바 버튼이 한 줄로 보인다").toBeLessThan(44);
      expect(
        await control.evaluate(
          (element) => element.scrollWidth <= element.clientWidth,
        ),
        "툴바 버튼 글자가 잘리지 않는다",
      ).toBe(true);
    }
    await workflow.unroute("**/api/v1/backtests", rejectStart);
    // 거절 표시는 그 요청의 실행 설정에 묶인다. 값을 바꾸면 사라진다.
    await settingsToggle.click();
    await openRunSettingsGroup(workflow, "고급 실행");
    await initialCash.fill("123456789");
    await expect(workflow.getByRole("alert")).toHaveCount(0);
    await workflow
      .getByRole("textbox", { name: "벤치마크 종목 ID" })
      .fill("sec-005930-1");
    await workflow
      .getByRole("spinbutton", { name: "연환산 거래일" })
      .fill("260");
    await workflow.getByLabel("OOS 시작일 (선택)").fill("2025-01-02");
    await expect(workflow.getByText("준비됨", { exact: true })).toBeVisible();
    await settingsToggle.click();

    const expectedRunRequest: BacktestRunSpec = {
      core: "rust",
      initial_cash: 123_456_789,
      benchmark_security_id: "sec-005930-1",
      annualization_days: 260,
      environment: REQUESTED_ENVIRONMENT,
      metric_windows: [
        {
          scope: "out_of_sample",
          start: "2025-01-02",
          end: "2026-08-31",
          label: "OOS 2025-01-02",
        },
      ],
      strategy_source: {
        kind: "saved_revision",
        strategy_id: strategyId,
        revision: 4,
        expected_spec_hash: savedV4.spec_hash,
      },
    };
    await expect(backtest(workflow)).toBeEnabled();
    const submittedRun = workflow.waitForRequest(
      (request) =>
        request.method() === "POST" &&
        new URL(request.url()).pathname === "/api/v1/backtests",
    );
    await backtest(workflow).click();
    expect((await submittedRun).postDataJSON()).toEqual(expectedRunRequest);
    await expect(workflow).toHaveURL(/\/research\/backtests\/[^/?]+$/u);
    const runId = new URL(workflow.url()).pathname.split("/").at(-1)!;
    await expect(
      workflow.getByRole("status", { name: "실행 상태" }),
    ).toContainText("완료", { timeout: 120_000 });
    await expect(
      workflow.getByRole("article", { name: "백테스트 결과" }),
    ).toBeVisible({ timeout: 120_000 });
    const result = requireData(
      (
        await getBacktestResult({
          client: apiClient,
          path: { run_id: runId },
        })
      ).data,
      "get completed backtest result",
    );
    expect(result.manifest).toMatchObject({
      run_id: runId,
      strategy_hash: savedV4.spec_hash,
      strategy_provenance: {
        kind: "saved_revision",
        strategy_id: strategyId,
        revision: 4,
        spec_hash: savedV4.spec_hash,
        source_hash: savedV4.source_hash,
      },
      run_spec: expectedRunRequest,
    });
    expect(result.manifest.run_spec.strategy?.title).toBe(finalTitle);
    expect(result.manifest.run_fingerprint).toHaveLength(64);
    expect(result.manifest.target_tape_hash).toHaveLength(64);
    expect(result.manifest.data_snapshot_id).toMatch(MOCK_SNAPSHOT_ID);
    await expect(workflow.getByText(/RUST · 지표 사전/u)).toBeVisible();
    await expect(
      workflow.getByRole("button", { name: "동일 설정 재실행" }),
    ).toBeEnabled();
    await expectBacktestResultPresentation(workflow);
    const manifest = workflow.getByLabel(
      "실행 기록 · 데이터 경고 · 재현성 정보",
    );
    await manifest
      .getByText("실행 기록 · 데이터 경고 · 재현성 정보", { exact: true })
      .click();
    await expect(manifest).toContainText("RUST");
    await expect(manifest).toContainText("123,456,789");
    await expect(manifest).toContainText("sec-005930-1");
    await expect(manifest).toContainText("260");
    await expect(manifest).toContainText(
      "표본 외 구간: 2025-01-02 → 2026-08-31",
    );
    await expect(manifest).toContainText(`${strategyId} r4`);
    await expect(manifest).toContainText(result.manifest.data_snapshot_id);
    await expect(
      manifest.getByTitle(result.manifest.run_fingerprint),
    ).toBeVisible();
    await expect(
      manifest.getByTitle(result.manifest.strategy_hash).last(),
    ).toBeVisible();
    await expect(
      manifest.getByTitle(result.manifest.target_tape_hash),
    ).toBeVisible();

    await workflow.getByRole("link", { name: "백테스트" }).click();
    await expect(
      workflow.getByRole("heading", { name: "백테스트 이력" }),
    ).toBeVisible();
    // 이력 줄은 실행 ID 앞 8자를 보이고 전체 ID 는 그 글자의 title 로 둔다.
    const runRow = workflow
      .getByRole("row")
      .filter({ has: workflow.getByTitle(runId, { exact: true }) });
    await expect(runRow).toContainText("완료");
    // 실행은 전략의 지금 이름으로 보이고, 리비전 링크는 전략 id 를 title 로 남긴다.
    await expect(runRow).toContainText(finalTitle);
    await expect(runRow.getByRole("link", { name: "v4" })).toHaveAttribute(
      "title",
      strategyId,
    );

    await workflow.getByRole("link", { name: "전략 세션" }).click();
    await expect(
      workflow.getByRole("heading", { name: "전략 세션" }),
    ).toBeVisible();
    const strategyRow = workflow
      .getByRole("row")
      .filter({ hasText: strategyId })
      .first();
    await expect(strategyRow).toContainText(finalTitle);
    await expect(strategyRow).toContainText("v4");
    await workflow
      .getByRole("button", {
        name: `Revision 펼치기: ${finalTitle} (${strategyId})`,
      })
      .click();
    const revisions = workflow.getByRole("region", {
      name: `전략 이력: ${finalTitle} (${strategyId})`,
    });
    await expect(revisions).toContainText("v1");
    await expect(revisions).toContainText("v4");
    await expect(revisions.getByRole("link", { name: "Diff" })).toHaveCount(4);

    for (const revision of [1, 2, 3, 4]) {
      if (!(await revisions.isVisible())) {
        await workflow
          .getByRole("button", {
            name: `Revision 펼치기: ${finalTitle} (${strategyId})`,
          })
          .click();
        await expect(revisions).toBeVisible();
      }
      const revisionRow = revisions
        .getByRole("row")
        .filter({ hasText: `v${revision}` });
      const diffLink = revisionRow.getByRole("link", { name: "Diff" });
      const expectedHref = `/research/strategies/${strategyId}/revisions/${revision}?view=graph&compare=true`;
      await expect(diffLink).toHaveAttribute("href", expectedHref);
      await diffLink.click();
      const navigated = new URL(workflow.url());
      expect(`${navigated.pathname}${navigated.search}`).toBe(expectedHref);
      const immutableDiff = workflow.getByRole("region", {
        name: "StrategySpec Diff",
      });
      await expect(immutableDiff).toBeVisible();
      await expect(immutableDiff.getByLabel("기준 revision")).toHaveValue(
        String(Math.max(1, revision - 1)),
      );
      await expect(immutableDiff.getByLabel("대상 revision")).toHaveValue(
        String(revision),
      );
      await workflow.goBack();
      await expect(
        workflow.getByRole("heading", { name: "전략 세션" }),
      ).toBeVisible();
    }

    await conflicting.context.close();
  });

  test("cancels a nonterminal run and replays the server-owned request byte-for-byte", { tag: ["@story", "@US-SM-05"] }, async ({
    page,
  }) => {
    const acceptedRequest: BacktestRunSpec = {
      core: "python",
      initial_cash: 321_000_000,
      benchmark_security_id: "sec-benchmark",
      annualization_days: 260,
      metric_windows: [
        {
          scope: "out_of_sample",
          start: "2025-01-02",
          end: "2026-08-31",
          label: "desk OOS",
        },
      ],
      strategy_source: {
        kind: "saved_revision",
        strategy_id: "strategy-cancel-e2e",
        revision: 7,
        expected_spec_hash: "a".repeat(64),
      },
    };
    const runState = (
      runId: string,
      status: BacktestRunState["status"],
    ): BacktestRunState => ({
      run_id: runId,
      status,
      progress: status === "running" || status === "cancel_requested" ? 0.4 : 0,
      stage: "engine",
      message: status,
      created_at: "2026-09-06T00:00:00Z",
      updated_at: "2026-09-06T00:00:01Z",
    });
    let cancellationRequested = false;
    let requestReads = 0;
    let replayed = false;

    await page.route("**/api/v1/backtests/**", async (route) => {
      const { pathname } = new URL(route.request().url());
      if (pathname.endsWith("/request")) {
        requestReads += 1;
        await route.fulfill({ status: 200, json: acceptedRequest });
        return;
      }
      if (pathname === "/api/v1/backtests/run-cancellable/cancel") {
        cancellationRequested = true;
        await route.fulfill({
          status: 200,
          json: runState("run-cancellable", "cancel_requested"),
        });
        return;
      }
      if (pathname === "/api/v1/backtests/run-cancellable") {
        await route.fulfill({
          status: 200,
          json: runState(
            "run-cancellable",
            cancellationRequested ? "cancelled" : "running",
          ),
        });
        return;
      }
      if (pathname === "/api/v1/backtests/run-replayed") {
        await route.fulfill({
          status: 200,
          json: runState("run-replayed", "queued"),
        });
        return;
      }
      await route.abort("failed");
    });
    await page.route("**/api/v1/backtests", async (route) => {
      expect(route.request().method()).toBe("POST");
      expect(route.request().postDataJSON()).toEqual(acceptedRequest);
      replayed = true;
      const response: BacktestStartResponse = {
        run: runState("run-replayed", "queued"),
      };
      await route.fulfill({ status: 202, json: response });
    });

    const navigation = await page.goto("/research/backtests/run-cancellable");
    expect(navigation?.ok()).toBe(true);
    await expect(page.getByRole("status", { name: "실행 상태" })).toContainText(
      messages.ko["backtest.status.running"],
    );
    await page.getByRole("button", { name: "실행 취소" }).click();
    await expect(page.getByRole("status", { name: "실행 상태" })).toContainText(
      messages.ko["backtest.status.cancelled"],
    );
    const rerun = page.getByRole("button", { name: "동일 설정 재실행" });
    await expect(rerun).toBeEnabled();
    await rerun.click();
    await expect(page).toHaveURL("/research/backtests/run-replayed");
    expect(requestReads).toBeGreaterThanOrEqual(1);
    expect(replayed).toBe(true);
  });

  test("migrates a source-less legacy revision without changing meaning", { tag: ["@story", "@US-SM-07"] }, async ({
    page,
  }) => {
    const template = requireData(
      (await getStrategyTemplate({ client: apiClient })).data,
      "get legacy strategy template",
    );
    const saved = requireData(
      (await createStrategy({ client: apiClient, body: template })).data,
      "create legacy strategy",
    );
    const strategyId = saved.spec.identity.strategy_id;
    const generated = requireData(
      (
        await getStrategyDocument({
          client: apiClient,
          path: { strategy_id: strategyId, revision: 1 },
        })
      ).data,
      "get generated legacy document",
    );
    expect(generated.generated).toBe(true);
    expect(generated.origin).toBe("legacy_json");
    expect(generated.spec_hash).toBe(saved.spec_hash);

    await openEditor(page, `/research/strategies/${strategyId}/revisions/1`);
    await expect(page.getByText("legacy JSON에서 생성된 문서")).toBeVisible();
    const whitespaceOnly = `${generated.source.trimEnd()}\n\n`;
    await replaceSource(page, whitespaceOnly);
    await expectPhase(page, "검증 통과");
    await saveAndWaitForRevision(page, 2);
    const migrated = requireData(
      (
        await getStrategyDocument({
          client: apiClient,
          path: { strategy_id: strategyId, revision: 2 },
        })
      ).data,
      "get migrated strategy document",
    );
    expect(migrated.generated).toBe(false);
    expect(migrated.origin).toBe("document");
    expect(migrated.source).toBe(whitespaceOnly);
    expect(migrated.spec_hash).toBe(saved.spec_hash);
  });

  test("edits through the Form with the same hash as a YAML edit and adds a catalog factor that reaches the plan", { tag: ["@story", "@US-SM-08"] }, async ({
    page,
  }) => {
    // 같은 GOLDEN에서 출발하는 전략 둘: 하나는 Form으로, 하나는 YAML로 같은 값을 바꾼다.
    const title = "P4-04 E2E Form";
    const base = GOLDEN.replace("퀄리티 모멘텀", title);
    const viaYaml = base.replace(
      "max_name_weight: 0.05",
      "max_name_weight: 0.1",
    );

    await openEditor(page, "/research/strategies/new");
    await replaceSource(page, base);
    await expectPhase(page, "검증 통과");
    await saveAndWaitForRevision(page, 1);
    const { strategyId } = strategyIdentity(page);

    await page.getByRole("tab", { name: "그래프", exact: true }).click();
    const form = page.getByRole("region", { name: "전략 파이프라인" });
    await expect(form).toBeVisible();
    await expect(form.getByRole("spinbutton", { name: "종목별 최대 목표 비중 한도" })).toBeEnabled();
    const risk = form;
    const weight = risk.getByRole("spinbutton", { name: "종목별 최대 목표 비중 한도" });
    await expect(weight).toHaveValue("0.05");
    await weight.fill("0.1");
    await weight.press("Enter");
    await expect(
      form.getByRole("status").filter({ hasText: "반영됨" }),
    ).toContainText("종목별 최대 목표 비중 한도 반영됨");

    await page.getByRole("tab", { name: "YAML", exact: true }).click();
    // Form 편집은 hidden 편집기에 범위 교체 한 번이므로 GOLDEN의 주석·순서가 그대로다.
    const edited = await currentSource(page);
    expect(edited).toBe(viaYaml);
    await expectPhase(page, "검증 통과");
    await saveAndWaitForRevision(page, 2);
    const formSaved = requireData(
      (
        await getStrategyDocument({
          client: apiClient,
          path: { strategy_id: strategyId, revision: 2 },
        })
      ).data,
      "form-edited revision",
    );

    // 같은 값을 YAML로 직접 쓴 문서를 backend가 compile한 hash와 같다(Form 편집 = source 편집).
    const yamlSaved = requireData(
      (
        await compileStrategyDocument({
          client: apiClient,
          body: { source: viaYaml, format: "yaml" },
        })
      ).data,
      "compile yaml-edited source",
    );
    expect(formSaved.spec_hash).toBe(yamlSaved.spec_hash);
    expect(formSaved.source_hash).toBe(yamlSaved.source_hash);

    // 팩터 추가는 아래 빈 문서 → 세 노드 흐름이 검증한다.
  });

  test("adds a node in the Graph editor, rewires an input, refreshes the plan and saves", { tag: ["@story", "@US-SM-08", "@US-CS-01"] }, async ({
    page,
  }) => {
    const title = "P5-03 E2E Graph";
    await openEditor(page, "/research/strategies/new");
    await replaceSource(page, GOLDEN.replace("퀄리티 모멘텀", title));
    await expectPhase(page, "검증 통과");
    await saveAndWaitForRevision(page, 1);
    const { strategyId } = strategyIdentity(page);

    const baseSource = await currentSource(page);
    await page.getByRole("tab", { name: "그래프", exact: true }).click();
    await page.getByRole("button", { name: /· 노드 편집$/ }).first().click();
    const editor = page.getByRole("region", { name: "그래프 편집" });
    await expect(editor).toBeVisible();
    await expect(editor.getByText("편집 가능")).toBeVisible();

    await editor.getByText("노드 추가 · 연산자 찾기", { exact: true }).click();

    // 노드 추가: 연산자 팔레트에서 고르면 kind가 따라온다(WORKFLOW P1-04). 새 field 노드가 문서
    // 끝에 들어가고 바로 선택된다.
    await expect(
      editor.getByRole("combobox", { name: "노드 종류" }),
    ).toHaveCount(0);
    await editor
      .getByRole("button", { name: "데이터 필드 노드 추가", exact: true })
      .click();
    await expect(
      editor.getByRole("status").filter({ hasText: "반영됨" }),
    ).toContainText("field 반영됨");

    // 되돌리기는 툴바 버튼이라 Graph 탭에 머문 채로 동작한다 — 편집기는 이 탭에서 hidden이다(WORKFLOW P1-02).
    const undoButton = page.getByRole("button", { name: "실행 취소" });
    const redoButton = page.getByRole("button", { name: "다시 실행" });
    await expect(undoButton).not.toHaveAttribute("aria-disabled", "true");
    await undoButton.click();
    expect(
      await page
        .getByRole("tab", { name: "그래프", exact: true })
        .getAttribute("aria-selected"),
    ).toBe("true");
    await expect(redoButton).not.toHaveAttribute("aria-disabled", "true");
    // 트랜잭션 한 번 = 되돌리기 한 단계: YAML 원문이 노드 추가 전으로 정확히 돌아온다.
    await page.getByRole("tab", { name: "YAML", exact: true }).click();
    expect(await currentSource(page)).toBe(baseSource);
    await page.getByRole("tab", { name: "그래프", exact: true }).click();
    await redoButton.click();
    // 되돌리기는 선택까지 되살리지 않는다(선택 pointer는 URL, 문서 이력 밖) — 노드를 다시 고른다.
    await editor.getByRole("button", { name: /^노드 편집: 3\./ }).click();

    const selected = editor.getByRole("group", { name: /선택한 노드/ });
    const fieldId = selected.getByRole("combobox", { name: "데이터 필드", exact: true });
    const fieldOptions = fieldId.locator("option:not([disabled])");
    await expect.poll(async () => fieldOptions.count()).toBeGreaterThan(1);
    const chosenField = await fieldOptions.nth(1).getAttribute("value");
    await fieldId.selectOption({ index: 1 });
    await expect(
      editor.getByRole("status").filter({ hasText: "반영됨" }),
    ).toContainText("데이터 필드 반영됨");

    // 재연결: mom_252의 입력을 새 노드로.
    await editor.getByRole("button", { name: /^노드 편집: 2\./ }).click();
    // 계산식은 엔진의 창(`x[t-lag-window+1 … t-lag]`)과 같아야 한다(P1-03 1차 리뷰 P2). 표기법이라
    // 문구 다듬기에 흔들리지 않으므로 이 한 줄만 고정한다 — 사전이 브라우저에서 렌더된다는
    // 사실은 이것으로 증명된다. 산문 문장은 `screen-vocabulary.test.ts`가 소유한다.
    await expect(selected).toContainText("x[t-lag] / x[t-lag-window+1] - 1");
    await selected
      .getByRole("combobox", { name: "입력 노드", exact: true })
      .selectOption("field");
    await expect(
      editor.getByRole("status").filter({ hasText: "반영됨" }),
    ).toContainText("입력 노드 반영됨");

    // 문서 상태 배지는 탭 밖에 있어 Graph 탭에 머문 채 compile 결과를 본다(WORKFLOW P1-01).
    await expectPhase(page, "검증 통과");
    expect(
      await page
        .getByRole("tab", { name: "그래프", exact: true })
        .getAttribute("aria-selected"),
    ).toBe("true");

    // 편집은 source 트랜잭션이라 YAML에 그대로 있다. 원문 읽기는 편집기가 보이는 탭에서 한다.
    await page.getByRole("tab", { name: "YAML", exact: true }).click();
    const edited = await currentSource(page);
    // 줄 단위 단언: `node_id: field`는 `input_node_id: field`의 부분문자열이라 앞 공백까지 본다.
    expect(edited).toContain("\n          node_id: field\n");
    expect(edited).toContain(`\n          field_id: ${chosenField}\n`);
    expect(edited).toContain("\n          input_node_id: field\n");
    expect(
      edited.startsWith(
        GOLDEN.slice(0, GOLDEN.indexOf("factors:")).replace(
          "퀄리티 모멘텀",
          title,
        ),
      ),
    ).toBe(true);
    await saveAndWaitForRevision(page, 2);
    const saved = requireData(
      (
        await getStrategyDocument({
          client: apiClient,
          path: { strategy_id: strategyId, revision: 2 },
        })
      ).data,
      "graph-edited revision",
    );
    // Graph 편집 = source 편집: 편집기 텍스트를 backend가 compile한 hash와 저장된 revision의 hash가 같다.
    const compiled = requireData(
      (
        await compileStrategyDocument({
          client: apiClient,
          body: { source: edited, format: "yaml" },
        })
      ).data,
      "graph-edited compile",
    );
    expect(saved.spec_hash).toBe(compiled.spec_hash);
    expect(saved.source_hash).toBe(compiled.source_hash);

    // plan 투영(DAG 카드)에 새 노드가 들어온다.
    await page.getByRole("tab", { name: "그래프", exact: true }).click();
    await expect(
      page
        .getByRole("tabpanel", { name: "그래프" })
        .getByRole("button", { name: /^노드 편집: 3\./ }),
    ).toBeVisible();

    // 팩터 Graph → YAML 왕복: 노드별 소스 버튼과 구분한다.
    await editor.getByRole("button", { name: "momentum · 소스에서 열기", exact: true }).click();
    await expect(page.getByRole("textbox", { name: "편집기" })).toBeVisible();
  });

  test("picks the operator first in the palette and the document stays valid (P1-04)", async ({
    page,
  }) => {
    await openEditor(page, "/research/strategies/new");
    await replaceSource(page, GOLDEN.replace("퀄리티 모멘텀", "P1-04 E2E 팔레트"));
    await expectPhase(page, "검증 통과");

    await page.getByRole("tab", { name: "그래프", exact: true }).click();
    await page.getByRole("button", { name: /· 노드 편집$/ }).first().click();
    const editor = page.getByRole("region", { name: "그래프 편집" });
    await editor.getByText("노드 추가 · 연산자 찾기", { exact: true }).click();
    const palette = editor.getByRole("group", { name: "연산자 팔레트" });
    await expect(palette).toBeVisible();
    // kind 드롭다운은 없고, 카탈로그가 도착하면 연산자 이름과 계산식이 보인다(P1-03 카탈로그).
    await expect(editor.getByRole("combobox", { name: "노드 종류" })).toHaveCount(0);
    await expect(
      palette.getByRole("button", { name: "기간 평균 노드 추가", exact: true }),
    ).toBeVisible();

    // `기간 평균`을 고른다: 필수 정수 파라미터(`window`)가 있어 하한이 없으면 `window: 0`인
    // 노드가 만들어져 곧바로 검증 오류가 났다(P1-04). runtime schema가 하한을 발행하면서
    // 추가만으로 유효한 노드가 된다.
    await palette.getByRole("searchbox", { name: "연산자 검색" }).fill("기간 평균");
    await palette
      .getByRole("button", { name: "기간 평균 노드 추가", exact: true })
      .click();
    await expect(editor.getByRole("alert")).toHaveCount(0);
    await expect(
      editor.getByRole("status").filter({ hasText: "반영됨" }),
    ).toContainText("mean 반영됨");

    // 연산자를 고르면 kind와 파라미터 기본값이 따라오고, 문서는 그대로 검증을 통과한다.
    await expectPhase(page, "검증 통과");
    await page.getByRole("tab", { name: "YAML", exact: true }).click();
    const edited = await currentSource(page);
    expect(edited).toContain("\n        - kind: time_series\n");
    expect(edited).toContain("\n          node_id: mean\n");
    expect(edited).toContain("\n          operator: mean\n");
    expect(edited).toContain("\n          input_node_id: mom_252\n");
    // 파라미터 기본값은 runtime schema가 발행한 하한에서 온다(`window >= 1`).
    expect(edited).toContain("\n          window: 1\n");
  });

  test("keeps a node card readable when that node carries a diagnostic (P1-04)", async ({
    page,
  }) => {
    // P6: 노드 badge가 해당 인스펙터로 이동하고, 진단 본문은 그 인스펙터 폭을 사용한다.
    // 옛 목록 카드의 근접성 계약은 명시적 선택·소유권과 본문 폭 계약으로 옮긴다.
    await openEditor(page, "/research/strategies/new");
    // 노드 카드 폭 기준선은 AI 창 없이 찍었다 — 편집기의 AI 창은 최소화한 채 시작한다(PR #624 결정).
    // 오류를 **마지막이 아닌** 노드에 준다: 뒤에 노드가 없으면 근접성이 뒤집혀도 드러나지 않는다.
    // golden의 마지막 노드(`mom_252`)를 깨고 그 뒤에 노드를 하나 더 둔다.
    const withTrailingNode = mustReplace(
      mustReplace(
        mustReplace(GOLDEN, "퀄리티 모멘텀", "P1-04 노드 진단 레이아웃"),
        "window: 252",
        "window: 0",
      ),
      "      output_node_id: mom_252",
      TRAILING_NODE + "      output_node_id: mom_252",
    );
    await replaceSource(page, withTrailingNode);
    await expectPhase(page, "검증 오류");

    await page.getByRole("tab", { name: "그래프", exact: true }).click();
    await page.getByRole("button", { name: /· 노드 편집$/ }).first().click();
    const editorRegion = page.getByRole("region", { name: "그래프 편집" });
    await expect(editorRegion).toBeVisible();
    const canvas = editorRegion.getByRole("region", { name: "노드 캔버스" });
    const ownNode = canvas
      .locator(".node-canvas__node")
      .filter({ has: page.getByRole("button", { name: /^노드 편집: 2\./ }) });
    await ownNode.getByRole("button", { name: /문제 \d+개/ }).click();
    const inspector = editorRegion.getByRole("group", {
      name: /선택한 노드.*기간 수익률/,
    });
    await expect(inspector).toContainText(
      "window는 1 이상이고 lag는 0 이상이어야 합니다",
    );
    // 두 boundingBox를 따로 읽으면 그 사이 스크롤·레이아웃 이동으로 서로 다른 프레임의 좌표가 섞여
    // 순서가 뒤집힐 수 있었다(간헐 실패). 한 프레임에서 함께 재고 스크롤과 무관한 상대 좌표로 본다.
    const layout = await inspector.evaluate((element) => {
      const body = element.querySelector(".strategy-form__diagnostics");
      if (body === null) return null;
      const outer = element.getBoundingClientRect();
      const inner = body.getBoundingClientRect();
      return { width: inner.width, offset: inner.top - outer.top, outerWidth: outer.width };
    });
    expect(layout).not.toBeNull();
    if (layout === null) throw new Error("diagnostic inspector missing");
    expect(layout.width).toBeGreaterThan(layout.outerWidth * 0.8);
    expect(layout.offset).toBeGreaterThan(0);
    await expect(ownNode).not.toContainText(
      "window는 1 이상이고 lag는 0 이상이어야 합니다",
    );
    await page.mouse.move(0, 0);
    await expect(inspector).toHaveScreenshot("graph-node-diagnostic.png", {
      mask: [inspector.locator(".strategy-form__diagnostics")],
    });
  });

  test("upgrades frozen 1.1 and 1.0 revisions to the current schema, fills their run settings, saves them and backtests them", { tag: ["@story", "@US-SM-07"] }, async ({
    page,
  }) => {
    // 실 DB 에 남은 은퇴 row 는 사실상 전부 1.1 이고, 1.0 은 1.0 → 1.1 → 1.2 체인 전체를 탄다.
    const [retired] = seedFrozenRevisionRows("1.1");
    const [frozen, legacy] = seedFrozenRevisionRows("1.0");
    const nextRevision = 2;
    const banner = upgradeBanner(page);
    const { toggle, start, end, universe, fee } = runSettingsInputs(page);
    // 업그레이드는 의미를 바꾸지 않는다: 두 동결 문서(`quality_momentum.v1_1.yaml`·`v1_0.yaml`)의 현재
    // 버전 의미는 golden fixture에 1.1 합성 방식(원시값 가중 합)을 명시한 문서와 같다. 동결 문서의
    // 모멘텀은 원주가를 읽고 업그레이드는 필드를 바꾸지 않으므로, 수정주가로 옮긴 골든의 잎을
    // 원주가로 되돌려 비교한다(DEFECT-232-05). 현재 버전 문자열도 backend가 답한 값을 쓴다
    // (frontend는 schema 버전 리터럴을 갖지 않는다).
    const expected = requireData(
      (
        await compileStrategyDocument({
          client: apiClient,
          body: {
            source: mustReplace(
              mustReplace(
                GOLDEN,
                "field_id: price.adj_close\n",
                "field_id: price.close\n",
              ),
              "portfolio:\n",
              "signal:\n  normalization: none\nportfolio:\n",
            ),
            format: "yaml",
          },
        })
      ).data,
      "compile the golden fixture with the 1.1 composite made explicit",
    );
    expect(expected.spec_hash).not.toBeNull();

    for (const strategyId of [retired, frozen]) {
      await openEditor(page, `/research/strategies/${strategyId}/revisions/1`);
      await expectPhase(page, "구조 오류");
      await expect(banner).toContainText(
        "이 문서는 지원이 끝난 schema 버전입니다",
      );
      await expect(backtest(page)).toBeDisabled();
      // 채운 기간·유니버스가 옛 문서에서 왔는지 보려면 칸이 빈 채 시작해야 한다. 옛 문서의 수수료는 실행
      // 설정 기본값과 같아 채우지 않아도 칸 값이 맞으므로, 칸을 먼저 다른 값으로 바꿔 둔다.
      await toggle.click();
      for (const field of [start, end, universe])
        await expect(field).toHaveValue("");
      await openRunSettingsGroup(page, "비용");
      await fee.fill("30");
      await toggle.click();

      const { environment } = await upgradeFromBanner(page);
      if (environment === null)
        throw new Error(`upgrading ${strategyId} returned no run environment`);
      await expect(banner).toContainText("현재 버전으로 다시 썼습니다");
      // 옛 문서의 실행 설정(`data`·`execution`)은 문서를 떠나 응답으로 왔다. 배너가 그 값을 보이고, 사용자가
      // 누를 때만 실행 설정 패널에 들어간다.
      await expect(banner).toContainText(environment.universe_id);
      await banner.getByRole("button", { name: "실행 설정에 채우기" }).click();
      await expect(banner).toContainText("옛 문서의 실행 설정을 채웠습니다.");
      await toggle.click();
      await expect(start).toHaveValue(environment.start);
      await expect(end).toHaveValue(environment.end);
      await expect(universe).toHaveValue(environment.universe_id);
      await openRunSettingsGroup(page, "비용");
      await expect(fee).toHaveValue(String(environment.fee_bps));
      await toggle.click();
      const source = await currentSource(page);
      expect(source).toContain(`schema_version: "${expected.schema_version}"`);
      expect(source).toContain("  normalization: none\n");
      expect(source).not.toContain("  factors:\n");
      expect(source).not.toContain("\ndata:\n");
      await expectPhase(page, "검증 통과");

      await saveAndWaitForRevision(page, nextRevision);
      await expect(banner).toHaveCount(0);
      const saved = requireData(
        (
          await getStrategyDocument({
            client: apiClient,
            path: { strategy_id: strategyId, revision: nextRevision },
          })
        ).data,
        `get the upgraded revision of ${strategyId}`,
      );
      expect(saved.schema_version).toBe(expected.schema_version);
      expect(saved.requires_upgrade).toBe(false);
      expect(saved.spec_hash).toBe(expected.spec_hash);

      await expect(backtest(page)).toBeEnabled();
      const submittedRun = page.waitForRequest(
        (request) =>
          request.method() === "POST" &&
          new URL(request.url()).pathname === "/api/v1/backtests",
      );
      await backtest(page).click();
      expect((await submittedRun).postDataJSON()).toMatchObject({
        strategy_source: {
          kind: "saved_revision",
          strategy_id: strategyId,
          revision: nextRevision,
          expected_spec_hash: saved.spec_hash,
        },
        // 채운 옛 실행 설정이 그대로 실행 요청에 실린다(US-SM-07).
        environment: requestedEnvironment(environment),
      });
      await expect(page).toHaveURL(/\/research\/backtests\/[^/?]+$/u);
      await expect(
        page.getByRole("status", { name: "실행 상태" }),
      ).toContainText("완료", { timeout: 120_000 });
      // 채운 값은 마지막 사용값으로 남아 다음 문서의 칸을 채운 채 시작하게 한다(전략별 local UI state). 지워서
      // 다음 revision 도 첫 revision 처럼 빈 칸에서 시작한다.
      await page.evaluate(() => localStorage.clear());
    }

    // legacy JSON 동결 row: generated source가 이미 현재 버전이므로 업그레이드 대신 새 revision 저장만 제안한다.
    await openEditor(page, `/research/strategies/${legacy}/revisions/1`);
    await expect(banner).toContainText("이전 schema로 동결된 revision입니다");
    await expect(upgradeButton(page)).toHaveCount(0);
    await expectPhase(page, "검증 통과");

    await page.goto("/research/strategies");
    await expect(
      page.getByRole("heading", { name: "전략 세션" }),
    ).toBeVisible();
    const legacyRow = page
      .getByRole("row")
      .filter({ hasText: legacy })
      .first();
    await expect(legacyRow).toContainText("이전 버전 동결");
    const docRow = page
      .getByRole("row")
      .filter({ hasText: frozen })
      .first();
    await expect(docRow).toContainText(`v${nextRevision}`);
    await expect(docRow).not.toContainText("이전 버전 동결");
    await docRow.getByRole("button", { name: /Revision 펼치기/u }).click();
    const revisions = page.getByRole("region", {
      name: new RegExp(`전략 이력: .*${frozen}`, "u"),
    });
    await expect(
      revisions.getByRole("row").filter({ hasText: "v1" }),
    ).toContainText("이전 버전 동결");
    await expect(
      revisions.getByRole("row").filter({ hasText: `v${nextRevision}` }),
    ).not.toContainText("이전 버전 동결");
  });
});

// P4-04: 실제 브라우저에서만 판정할 수 있는 폭·클릭 조건. 단위 DOM 테스트로 대체하지 않는다.
for (const width of [360, 640]) {
  test(`그래프와 YAML 탭은 ${width}px에서 폭을 갖고 클릭된다`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/research/strategies/new");
    const graph = page.getByRole("tab", { name: "그래프", exact: true });
    const yaml = page.getByRole("tab", { name: "YAML", exact: true });
    await expect(graph).toHaveAttribute("aria-selected", "true");
    for (const tab of [graph, yaml]) {
      await expect(tab).toBeVisible();
      const box = await tab.boundingBox();
      expect(box?.width).toBeGreaterThan(0);
      await tab.click();
      await expect(tab).toHaveAttribute("aria-selected", "true");
    }
    await expect(editor(page)).toBeVisible();
  });
}

test("빈 그래프에서 팩터·세 노드를 만들고 명시적 미리보기 뒤 백테스트한다", async ({ page }) => {
  await page.goto("/research/strategies/new");
  // 그래프 편집 칸이 한 화면에 들어오는지 본다 — 편집기의 AI 창은 최소화한 채 시작한다(PR #624 결정).
  const pipeline = page.getByRole("region", { name: "전략 파이프라인" });
  await expect(pipeline).toBeVisible();
  await expect(pipeline).not.toContainText("구조 오류");
  await pipeline.getByRole("button", { name: /팩터.*추가/ }).click();
  // 추가한 팩터의 노드 편집에서 구성으로 돌아온 뒤 레시피의 명시적인 입구를 사용한다.
  await page.getByRole("button", { name: "전략 구성으로 돌아가기", exact: true }).click();
  await expect(pipeline).toBeVisible();
  await pipeline.getByRole("button", { name: /레시피 열기/ }).click();
  await page.getByRole("region", { name: "팩터 레시피" }).getByRole("button", { name: "고급으로", exact: true }).click();
  const graph = page.getByRole("region", { name: "그래프 편집" });
  await graph.getByText("노드 추가 · 연산자 찾기", { exact: true }).click();
  await graph.getByRole("button", { name: "데이터 필드 노드 추가", exact: true }).click();
  await graph.getByRole("group", { name: /선택한 노드/ })
    .getByRole("combobox", { name: "데이터 필드", exact: true }).selectOption("price.close");
  for (const operation of ["양끝 자르기", "순위"]) {
    await graph.getByRole("button", { name: `${operation} 노드 추가`, exact: true }).click();
  }
  await graph.getByText("그래프 설정", { exact: true }).first().click();
  const output = graph.getByRole("combobox", { name: /출력 노드/ });
  await output.scrollIntoViewIfNeeded();
  await output.focus();
  await expect(output).toBeInViewport();
  await output.selectOption("rank");
  // 빈 제목의 검증 오류가 생겨도 선택한 컨트롤이 빈 스크롤 영역 뒤로 사라지면 안 된다.
  await expectPhase(page, "검증 오류");
  await test.info().attach("graph-layout", {
    contentType: "application/json",
    body: JSON.stringify(await output.evaluate((element) => {
      const ancestors = [];
      for (let node: Element | null = element; node !== null; node = node.parentElement) {
        const style = getComputedStyle(node);
        ancestors.push({
          tag: node.tagName, className: node.className,
          rect: node.getBoundingClientRect().toJSON(),
          scrollTop: node.scrollTop, scrollHeight: node.scrollHeight,
          clientHeight: node.clientHeight, overflow: style.overflow,
          flex: style.flex, minHeight: style.minHeight,
        });
      }
      return ancestors;
    })),
  });
  const selectedGraphScreenshot = test.info().outputPath("graph-selected.png");
  await page.screenshot({ path: selectedGraphScreenshot });
  await test.info().attach("graph-selected", {
    contentType: "image/png",
    path: selectedGraphScreenshot,
  });
  await expect(output).toBeInViewport();
  // 구조는 완성됐지만 이름은 필수다. 원문에서 이름을 적고 같은 그래프로 돌아온다.
  await page.getByRole("tab", { name: "YAML", exact: true }).click();
  const source = await currentSource(page);
  await replaceSource(page, mustReplace(source, 'title: ""', 'title: "빈 문서에서 만든 전략"'));
  await page.getByRole("tab", { name: "그래프", exact: true }).click();
  await expectPhase(page, "검증 통과");
  await page.getByRole("button", { name: "전략 구성으로 돌아가기", exact: true }).click();
  await expect(pipeline).not.toContainText(/_id|_node|kind:/);
  await fillRunEnvironment(page);
  const preview = page.getByRole("region", { name: "선정 미리보기" });
  await preview.getByRole("button", { name: "미리보기 새로고침" }).click();
  await expect(preview.getByRole("table", { name: "선정 종목" })).toBeVisible();
  await backtest(page).click();
  // 미저장 초안의 실행 결과로 이동할 때도 기존 이탈 보호를 명시적으로 거친다.
  const leaveGuard = page.getByRole("alertdialog", { name: "백테스트 실행이 접수되었습니다" });
  await leaveGuard.getByRole("button", { name: "결과 보기", exact: true }).click();
  await expect(page).toHaveURL(/\/backtests\//);
  await expect(page.getByRole("status", { name: "실행 상태" })).toContainText("완료", { timeout: 120_000 });
});

test("레시피에서 추가·수정·이동·삭제를 되돌리고 좁은 화면과 뒤로가기를 유지한다", { tag: ["@story", "@US-CS-03"] }, async ({ page }) => {
  await openEditor(page, "/research/strategies/new");
  await replaceSource(page, 'schema_version: "1.2"\ntitle: "레시피 편집 검증"\n');
  await page.getByRole("tab", { name: "그래프", exact: true }).click();
  const pipeline = page.getByRole("region", { name: "전략 파이프라인" });
  await pipeline.getByRole("button", { name: /팩터.*추가/ }).click();
  await page.getByRole("button", { name: "전략 구성으로 돌아가기", exact: true }).click();
  await expect(pipeline).toBeVisible();
  await pipeline.getByRole("button", { name: /레시피 열기/ }).click();
  const recipe = page.getByRole("region", { name: "팩터 레시피" });
  await expect(recipe).toBeVisible();
  await expect(page).toHaveURL((url) => url.searchParams.get("recipe") === "true");
  await recipe.getByRole("button", { name: "데이터 필드 노드 추가", exact: true }).click();
  await recipe.getByRole("combobox", { name: "데이터 필드 1", exact: true }).selectOption("price.adj_close");
  await recipe.getByRole("button", { name: "단계 반영", exact: true }).click();
  await expect(recipe.getByRole("article")).toHaveCount(1);
  await recipe.getByRole("button", { name: "기간 평균 노드 추가", exact: true }).click();
  const mean = recipe.getByRole("article", { name: "2. 기간 평균", exact: true });
  await mean.getByRole("spinbutton", { name: /집계 기간/ }).fill("20");
  await mean.getByRole("spinbutton", { name: /집계 기간/ }).press("Tab");
  await expectPhase(page, "검증 통과");
  const period = mean.getByRole("spinbutton", { name: /집계 기간/ });
  await period.fill("99");
  await period.press("Escape");
  await expect(period).toHaveValue("20");
  await recipe.getByRole("button", { name: "나누기 노드 추가", exact: true }).click();
  await recipe.getByRole("button", { name: "취소", exact: true }).click();
  await expect(recipe.getByRole("article")).toHaveCount(2);
  await recipe.getByRole("button", { name: "부호 뒤집기 노드 추가", exact: true }).click();
  await expect(recipe.getByRole("article")).toHaveCount(3);
  await recipe.getByRole("article", { name: "3. 부호 뒤집기", exact: true }).getByRole("button", { name: "위로", exact: true }).click();
  await expect(recipe.getByRole("article", { name: "2. 부호 뒤집기", exact: true })).toBeVisible();
  await recipe.getByRole("article", { name: "2. 부호 뒤집기", exact: true }).getByRole("button", { name: "단계 삭제", exact: true }).click();
  await expect(recipe.getByRole("article")).toHaveCount(2);
  await expect(page.getByRole("button", { name: "실행 취소", exact: true })).not.toHaveAttribute("aria-disabled", "true");
  await page.getByRole("button", { name: "실행 취소", exact: true }).click();
  await expect(recipe.getByRole("article")).toHaveCount(3);
  await expect(page.getByRole("button", { name: "다시 실행", exact: true })).not.toHaveAttribute("aria-disabled", "true");
  await page.getByRole("button", { name: "다시 실행", exact: true }).click();
  await expect(recipe.getByRole("article")).toHaveCount(2);
  await expectPhase(page, "검증 통과");
  await expect(recipe).not.toContainText(/node_id|field_id|kind:/);
  await recipe.getByRole("button", { name: "파이프라인으로", exact: true }).click();
  await expect(recipe).toHaveCount(0);
  await page.goBack();
  await expect(recipe).toBeVisible();
  await expect(recipe.getByRole("article")).toHaveCount(2);
  await fillRunEnvironment(page);
  await recipe.getByRole("button", { name: "파이프라인으로", exact: true }).click();
  await page.getByRole("link", { name: "선정 결과와 비교", exact: true }).click();
  const factorPreview = page.getByRole("region", { name: "선정 미리보기" });
  await factorPreview.getByRole("button", { name: "미리보기 새로고침" }).click();
  await expect(factorPreview.getByRole("table", { name: "팩터 상위 5개 (방향 기준)" })).toBeVisible();
  for (const width of [1440, 640, 360]) {
    await page.setViewportSize({ width, height: 1000 });
    await factorPreview.scrollIntoViewIfNeeded();
    await page.screenshot({ path: test.info().outputPath(`recipe-preview-${width}.png`) });
  }
  await page.getByRole("link", { name: "전략 규칙 읽기 · 편집", exact: true }).click();
  await pipeline.getByRole("button", { name: /레시피 열기/ }).click();
  for (const width of [1440, 640, 360]) {
    await page.setViewportSize({ width, height: 900 });
    await recipe.getByRole("button", { name: "1. 데이터 필드", exact: true }).click();
    const card = recipe.getByRole("article", { name: "1. 데이터 필드", exact: true });
    await expect(card).toBeInViewport();
    const box = await card.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.width).toBeGreaterThanOrEqual(Math.min(400, width - 128));
    expect(box!.x + box!.width).toBeLessThanOrEqual(width);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.screenshot({ path: test.info().outputPath(`recipe-${width}.png`) });
    const paletteSearch = recipe.getByRole("searchbox", { name: "연산자 검색" });
    await paletteSearch.scrollIntoViewIfNeeded();
    await expect(paletteSearch).toBeInViewport();
    const searchBox = await paletteSearch.boundingBox();
    expect(searchBox!.width).toBeGreaterThanOrEqual(Math.min(400, width - 128));
    await page.screenshot({ path: test.info().outputPath(`recipe-palette-${width}.png`) });
  }
});
