import { client } from "./generated/client.gen";
import {
  addLibraryFactorVersion,
  getLibraryFactor,
  listLibraryFactors,
  matchLibraryFactors,
  saveLibraryFactor,
  setLibraryFactorVisibility,
  cancelBacktest,
  cancelExperiment,
  compileStrategyDocument,
  controlExperiment,
  createExperiment,
  createStrategyDocument,
  deleteStrategyDraft,
  diffStrategyDraft,
  diffStrategyRevisions,
  explainFactorGraph,
  getEquityCatalog,
  getExperiment,
  getExperimentAudit,
  getExperimentRemainingTime,
  getExperimentWalkForward,
  getExperimentParameterMap,
  selectExperimentTrial,
  previewRobustnessCheck,
  createRobustnessCheck,
  listRobustnessChecks,
  getExperimentContinuousAccount,
  runExperimentContinuousAccount,
  getContinuousAccount,
  getFactorCatalog,
  getBacktestRequest,
  getBacktestSummary,
  getBacktestResult,
  getBacktestAccountReport,
  getBacktestMarketReference,
  checkLedgerRefresh,
  getLedgerRefresh,
  getMarketOverview,
  getMarketSector,
  startLedgerRefresh,
  getBacktestHoldings,
  getBacktestSecurityTrades,
  getBacktestSessionHoldings,
  getBacktestValidationReport,
  getBacktestFactorRegression,
  previewCapacitySweep,
  createCapacitySweep,
  getExperimentCapacity,
  getStrategy,
  getStrategyDraft,
  getStrategyDocument,
  getStrategyDocumentContract,
  getStrategyDocumentSchema,
  getConditionTemplateCatalog,
  getStrategyOperatorCatalog,
  getBacktestStatus,
  getRunEnvironmentSchema,
  getTrialLedger,
  listBacktests,
  listEquityUniverses,
  listLatestBacktests,
  listExperimentTrials,
  listExperiments,
  listStrategies,
  listStrategyRevisions,
  mergeTrialLineage,
  previewBacktestTrial,
  previewExperiment,
  retryExperimentTrial,
  reviseStrategyDocument,
  saveStrategyDraft,
  startBacktest,
  streamExperimentEvents,
  traceStrategy as postStrategyTrace,
  traceSecuritySeries,
  traceSelectionFunnel,
  explainStrategy,
  getResearchNote,
  updateResearchNote,
  setRevisionVerdict,
  compareBacktests,
  deleteOutsideResearch,
  getOutsideResearchCurves,
  getOutsideResearchRows,
  importOutsideResearch,
  listOutsideResearch,
  upgradeStrategyDocument,
  createChartLine,
  deleteChartLine,
  findChartConfluence,
  getChartCandles,
  getChartChannels,
  getChartRegime,
  getChartRetracement,
  getChartZones,
  listChartLines,
  previewChartLine,
  searchChartInstruments,
  updateChartLine,
} from "./generated/sdk.gen";
import type {
  RunFactorRegression,
  CapacitySweepRequest,
  CapacityReport,
  ContinuousAccountLatest,
  ContinuousAccountState,
  AccountReport,
  AccountReportStatus,
  AccountReportSummary,
  AccountReportProvenance,
  HoldingChange,
  HoldingsOverview,
  SecurityTradesReport,
  SessionHoldingsReport,
  RunValidationReport,
  ApplicableWhen,
  BacktestResult,
  BacktestRunSpec,
  BacktestCancelResult,
  BacktestRunState,
  BacktestRunSummary,
  RunHeadline,
  BacktestStartResponse,
  CompileRequest,
  CompiledDocument,
  DatasetFieldProfile,
  DiffEntry,
  DraftDiff,
  DraftDiffRequest,
  Experiment,
  ExperimentAuditEvent,
  ExperimentControlsRequest,
  ExperimentPage,
  ExperimentTrialState,
  ExperimentPreview,
  ExperimentRequest,
  RobustnessPreview,
  FactorCatalog,
  FactorDefinition,
  FactorExplanation,
  FactorGraph,
  FactorGraphRequest,
  FactorValidationIssue,
  FieldContract,
  GetEquityCatalogData,
  GetFactorCatalogData,
  InlineDraft,
  MetricDefinition,
  MetricValue,
  NodeContract,
  OperatorDefinition,
  PageBacktestRunSummary,
  PageRevisionSummary,
  PageStrategySummary,
  SavedStrategy,
  LedgerRefreshBody,
  MarketOverviewBody,
  MarketSectorBody,
  MarketReferenceReport,
  MarketReferenceSeries,
  AddLibraryVersionBody,
  LibraryFactorBody,
  LibraryFactorList,
  LibraryFactorMatchesBody,
  LibraryMatchesBody,
  SaveLibraryFactorBody,
  ResearchCatalog,
  ReviseDocumentRequest,
  RevisionDiff,
  RevisionSummary,
  RunEnvironment,
  RunEnvironmentSchema,
  RunKind,
  SaveDocumentRequest,
  UniverseDefinition,
  SaveStrategyDraftRequest,
  SavedRevisionReference,
  SourceDiagnostic,
  StrategyDocument,
  StrategyDocumentContractResponse,
  StrategyDocumentInvalidDetail,
  StrategyDocumentSchema,
  StrategyDraft,
  StrategyDraftConflictDetail,
  ConditionTemplate,
  ConditionTemplateCatalog,
  StrategyOperatorCatalog,
  StrategyRevisionConflictDetail,
  StrategySpec,
  StrategySummary,
  StrategyTraceRequest,
  StrategyTraceResponse,
  TimeEstimate,
  TrialLedger,
  TrialRunRole,
  TrialPreview,
  UpgradedDocument,
  WalkForwardReport,
  ParameterMap,
  CellPlateau,
  ExperimentSelection,
  ExperimentSelectionRequest,
  CellVerdict,
  SearchAxis,
  ChartCandlesBody,
  ChartChannelsBody,
  ChartConfluenceBody,
  ChartConfluenceRequestBody,
  ChartInstrumentSearchBody,
  ChartDrawingBody,
  ChartLineBody,
  ChartLineEditBody,
  ChartLinePreviewBody,
  ChartLinesBody,
  ChartRegimeBody,
  ChartRetracementBody,
  ChartZonesBody,
  CreateChartLineBody,
  GetChartCandlesData,
  GetChartChannelsData,
  GetChartRegimeData,
  GetChartRetracementData,
  GetChartZonesData,
  InstrumentKind,
} from "./generated/types.gen";

// 개별종목차트 응답의 부품 타입(생성 SDK 그대로). 가격은 모두 화면 가격이고 레벨 선은 backend 가
// 준 두 점을 잇기만 한다 — frontend 는 가격·레벨을 계산하지 않는다.
export type {
  AnchorIssue,
  ChartAutoRecordBody,
  ChartCandleBody,
  ChartChannelCandidateBody,
  ChartConfluenceGroupBody,
  ChartConfluenceLineBody,
  ChartConfluenceMemberBody,
  ChartContextBody,
  ChartErrorDetail,
  ChartInstrumentBody,
  ChartLevelPathBody,
  ChartPivotBody,
  ChartPointBody,
  ChartWindowBody,
  ChartWindowSuggestionBody,
  ChartTickStepBody,
  ChartZoneBody,
  ChosenBy,
  LineIssue,
  LineKind,
  LineSource,
  RegimeReason,
  RegimeVerdict,
  Structure,
  SwingChoice,
  Timeframe,
  TrendDirection,
  WindowSource,
  ZoneSide,
} from "./generated/types.gen";

// 연구 흐름(연구 기록 · 조건 분해 · 대표 종목 확인 · 선정 통과 수 · 실행 비교 · 앱 밖 연구)의 타입(생성 SDK 그대로).
import type {
  OutsideResearchCurvesBody,
  OutsideResearchFileBody,
  OutsideResearchListingBody,
  OutsideResearchRowsBody,
  RunComparison,
  ResearchNoteBody,
  ResearchNoteUpdateRequest,
  RevisionVerdict,
  SecuritySeriesBody,
  SecuritySeriesView,
  SelectionFunnelBody,
  SelectionFunnelResponse,
  StrategyExplanation,
} from "./generated/types.gen";

export type {
  ComparedRun,
  ConditionPassAverage,
  FactorCondition,
  FactorConditions,
  OutsideResearchColumnBody,
  OutsideResearchCurvesBody,
  OutsideResearchFileBody,
  OutsideResearchKind,
  OutsideResearchListingBody,
  OutsideResearchRowsBody,
  OutsideResearchSeriesBody,
  RunComparison,
  ResearchNoteBody,
  ResearchNoteUpdateRequest,
  ReturnConcentration,
  RevisionVerdict,
  RevisionVerdictBody,
  RunConditions,
  RunDataSummary,
  SecuritySeriesBody,
  SecuritySeriesDecision,
  SecuritySeriesLine,
  SecuritySeriesPoint,
  SecuritySeriesView,
  SelectionFunnelAverage,
  SelectionFunnelBody,
  SelectionFunnelResponse,
  StrategyExplanation,
} from "./generated/types.gen";

// 홈 시장 블록·DB 새로고침 응답의 부품 타입(생성 SDK 그대로).
export type {
  FlowCardBody,
  FlowMarket,
  FlowPeriod,
  IndexCardBody,
  Investor,
  InvestorAmountBody,
  InvestorGroup,
  RefreshOutcome,
  SectorCardBody,
  SectorGroupBody,
  SectorMapBody,
} from "./generated/types.gen";

export const configureStrategyWorkbenchApi = (baseUrl: string): void => {
  client.setConfig({ baseUrl });
};

configureStrategyWorkbenchApi(
  import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000",
);

/**
 * A non-2xx reply the caller can branch on (404 → route not-found, 409 → conflict UI, 422 →
 * invalid document). `detail` is the server's human-readable message, when it sent one.
 */
export class ApiRequestError extends Error {
  readonly status: number;
  readonly code: string | undefined;
  readonly detail: string | undefined;
  readonly latestRevision: number | null;
  readonly currentDraft: StrategyDraft | null;
  /** 거절이 가리킨 요청 본문의 칸(점 경로, 예 `initial_cash`). detail 에 `field` 가 없으면 undefined. */
  readonly field: string | undefined;
  /**
   * 코드가 없는 FastAPI 기본 422(배열 `detail`)의 진단 요약. `detail` 과 달리 화면 본문에 쓰지 않고 접힌 진단
   * 상세에만 쓴다 — 저장 상태 줄(409·422)은 `detail` 을 본문으로 그린다(#268 리뷰 P3-4).
   */
  readonly diagnostic: string | undefined;
  /** detail 의 문자열 칸(`message` 제외). 거절 문장의 `{이름}` 자리표시자를 채운다(예: `parameter_invalid` 의 `{parameter_id}`). */
  readonly values: Readonly<Record<string, string>>;

  constructor(
    context: string,
    status: number,
    code?: string,
    detail?: string,
    latestRevision: number | null = null,
    currentDraft: StrategyDraft | null = null,
    field?: string,
    diagnostic?: string,
    values: Readonly<Record<string, string>> = {},
  ) {
    super(
      `API request failed: ${context} status=${status} code=${code ?? "-"}`,
    );
    this.name = "ApiRequestError";
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.latestRevision = latestRevision;
    this.currentDraft = currentDraft;
    this.field = field;
    this.diagnostic = diagnostic;
    this.values = values;
  }
}

/**
 * 실패한 요청의 서버 사유 — 화면이 접힌 진단 상세("서버 사유")에 두는 원문의 유일한 출처다. backend가 보낸
 * 문장(`detail`)이나 코드 없는 422 요약(`diagnostic`)만 싣고, `ApiRequestError.message`(`API request
 * failed: …`)는 개발자 진단이라 싣지 않는다. 응답 없이 난 오류(네트워크 등)는 그 오류 문장을 남긴다. 화면
 * 본문은 코드 번역이 맡는다(`frontend/docs/development/api-state.md`, #270).
 */
export const failureReason = (error: unknown): string | null =>
  error instanceof ApiRequestError
    ? (error.detail ?? error.diagnostic ?? null)
    : error instanceof Error
      ? error.message
      : null;

const requireData = <T>(data: T | undefined, context: string): T => {
  if (data === undefined) {
    throw new Error(`API response did not contain data: ${context}`);
  }
  return data;
};

const errorField = (
  error: unknown,
  field: "code" | "message",
): string | undefined => {
  if (typeof error !== "object" || error === null || !("detail" in error))
    return undefined;
  const detail = (error as { detail: unknown }).detail;
  return typeof detail === "object" && detail !== null && field in detail
    ? String((detail as Record<string, unknown>)[field])
    : undefined;
};

const errorCode = (error: unknown): string | undefined =>
  errorField(error, "code");

/** detail 의 `field`(문자열일 때만). `errorField` 는 null 을 "null" 문자열로 바꾸므로 따로 읽는다. */
const detailFieldPath = (error: unknown): string | undefined => {
  if (typeof error !== "object" || error === null || !("detail" in error))
    return undefined;
  const detail = (error as { detail: unknown }).detail;
  if (typeof detail !== "object" || detail === null || !("field" in detail))
    return undefined;
  const value = (detail as { field: unknown }).field;
  return typeof value === "string" ? value : undefined;
};

const detailValues = (error: unknown): Record<string, string> => {
  if (typeof error !== "object" || error === null || !("detail" in error))
    return {};
  const detail = (error as { detail: unknown }).detail;
  if (typeof detail !== "object" || detail === null) return {};
  return Object.fromEntries(
    // 서버 원문 `message` 는 번역 문장에 새지 않게 뺀다 — 접힌 진단 상세로만 간다.
    Object.entries(detail).filter(
      (entry): entry is [string, string] =>
        entry[0] !== "message" && typeof entry[1] === "string",
    ),
  );
};

/**
 * 저장·revise·upgrade의 `strategy_document.invalid` detail에는 `message`가 없다 — 첫 error 진단(pointer + 문구)을
 * detail 문구로 쓴다(Phase 5 감사 backlog 16: 저장 실패 사유가 화면에 비어 있었다).
 */
export const invalidDocumentSummary = (error: unknown): string | undefined => {
  if (errorCode(error) !== "strategy_document.invalid") return undefined;
  const detail = (error as { detail: Partial<StrategyDocumentInvalidDetail> })
    .detail;
  const diagnostics = Array.isArray(detail.diagnostics)
    ? detail.diagnostics
    : [];
  const first =
    diagnostics.find((item) => item.severity === "error") ?? diagnostics[0];
  if (first === undefined) return undefined;
  const pointer = first.pointer === "" ? "/" : first.pointer;
  const rest = diagnostics.length - 1;
  return `${pointer}: ${first.message}${rest > 0 ? ` (+${rest})` : ""}`;
};

/**
 * 미리보기·추적·백테스트 접수의 `portfolio.strategy.invalid` detail에도 `message`가 없다 — 첫 error 진단(경로 +
 * 문구)을 detail 문구로 쓴다. 문서 검증은 통과했는데 실행 설정과의 조합이 거절된 경우(청산 규칙 + 채우는
 * 결측 처리 등)에는 이 문장이 사용자가 고칠 곳을 아는 유일한 길이다.
 */
export const invalidPortfolioSummary = (error: unknown): string | undefined => {
  if (errorCode(error) !== "portfolio.strategy.invalid") return undefined;
  const validation = (
    error as { detail: { validation?: { issues?: unknown } } }
  ).detail.validation;
  const issues = (
    Array.isArray(validation?.issues) ? validation.issues : []
  ) as { severity?: string; path?: string; message?: string }[];
  const first = issues.find((item) => item.severity === "error") ?? issues[0];
  if (first === undefined) return undefined;
  const rest = issues.length - 1;
  return `${first.path ?? "-"}: ${first.message ?? ""}${rest > 0 ? ` (+${rest})` : ""}`;
};

/**
 * FastAPI 기본 422(`detail` 배열)의 진단 문장. 첫 오류의 본문 경로와 문장에 나머지 개수를 붙인다. 코드화된
 * 계약이 없는 라우트에서도 서버 사유를 버리지 않으려는 방어다(이슈 #260: 배열 detail 에서 `code`·`message`
 * 를 꺼내지 못해 사유가 사라졌다). `ApiRequestError.diagnostic` 에만 싣는다 — 화면 본문이 아니라 접힌 진단 상세에
 * 쓴다.
 */
export const requestValidationSummary = (
  error: unknown,
): string | undefined => {
  if (typeof error !== "object" || error === null || !("detail" in error))
    return undefined;
  const detail = (error as { detail: unknown }).detail;
  if (!Array.isArray(detail) || detail.length === 0) return undefined;
  const first = detail[0] as { loc?: unknown; msg?: unknown };
  const location = Array.isArray(first.loc) ? first.loc.map(String) : [];
  const path =
    (location[0] === "body" && location.length > 1
      ? location.slice(1)
      : location
    ).join(".") || "-";
  const rest = detail.length - 1;
  return `${path}: ${String(first.msg ?? "")}${rest > 0 ? ` (+${rest})` : ""}`;
};

/** Runtime check at the HTTP boundary for the generated structured 409 detail. */
const revisionConflictDetail = (
  error: unknown,
): StrategyRevisionConflictDetail | null => {
  if (typeof error !== "object" || error === null || !("detail" in error))
    return null;
  const detail = (error as { detail: unknown }).detail;
  if (typeof detail !== "object" || detail === null) return null;
  const candidate = detail as Partial<StrategyRevisionConflictDetail>;
  return candidate.code === "strategy.revision_conflict" &&
    typeof candidate.message === "string" &&
    (candidate.latest_revision === null ||
      (typeof candidate.latest_revision === "number" &&
        Number.isSafeInteger(candidate.latest_revision) &&
        candidate.latest_revision > 0))
    ? (candidate as StrategyRevisionConflictDetail)
    : null;
};

const strategyDraftRecord = (
  candidate: unknown,
  expectedDraftId: string,
): StrategyDraft | null => {
  if (typeof candidate !== "object" || candidate === null) return null;
  const value = candidate as unknown as Record<string, unknown>;
  const savedIdentity =
    value.strategy_id === null &&
    value.base_revision === null &&
    value.base_spec_hash === null
      ? true
      : typeof value.strategy_id === "string" &&
        value.strategy_id.trim() !== "" &&
        typeof value.base_revision === "number" &&
        Number.isSafeInteger(value.base_revision) &&
        value.base_revision > 0 &&
        typeof value.base_spec_hash === "string" &&
        /^[a-f0-9]{64}$/u.test(value.base_spec_hash);
  return value.draft_id === expectedDraftId &&
    expectedDraftId.trim() !== "" &&
    expectedDraftId.length <= 512 &&
    typeof value.version === "number" &&
    Number.isSafeInteger(value.version) &&
    value.version > 0 &&
    typeof value.source === "string" &&
    (value.format === "yaml" || value.format === "json") &&
    typeof value.source_hash === "string" &&
    /^[a-f0-9]{64}$/u.test(value.source_hash) &&
    typeof value.schema_version === "string" &&
    value.schema_version.trim() !== "" &&
    typeof value.updated_at === "string" &&
    value.updated_at.endsWith("Z") &&
    Number.isFinite(Date.parse(value.updated_at)) &&
    savedIdentity
    ? (candidate as StrategyDraft)
    : null;
};

/** Runtime check for a CAS conflict, bound to the route identity that produced it. */
const draftConflictDetail = (
  error: unknown,
  expectedDraftId: string | undefined,
): StrategyDraftConflictDetail | null => {
  if (expectedDraftId === undefined) return null;
  if (typeof error !== "object" || error === null || !("detail" in error))
    return null;
  const detail = (error as { detail: unknown }).detail;
  if (typeof detail !== "object" || detail === null) return null;
  const candidate = detail as Partial<StrategyDraftConflictDetail>;
  const current = candidate.current;
  const validCurrent =
    current === null || strategyDraftRecord(current, expectedDraftId) !== null;
  return candidate.code === "strategy.draft.conflict" &&
    typeof candidate.message === "string" &&
    validCurrent
    ? (candidate as StrategyDraftConflictDetail)
    : null;
};

const requestError = (
  response: { error?: unknown; response?: { status: number } },
  context: string,
  expectedDraftId?: string,
): ApiRequestError => {
  const conflict = revisionConflictDetail(response.error);
  const draftConflict = draftConflictDetail(response.error, expectedDraftId);
  const responseStatus = response.response?.status ?? 0;
  if (
    expectedDraftId !== undefined &&
    responseStatus === 409 &&
    draftConflict === null
  ) {
    return new ApiRequestError(
      context,
      responseStatus,
      "client.response.invalid",
      "Draft conflict response did not match the requested draft identity.",
    );
  }
  return new ApiRequestError(
    context,
    responseStatus,
    errorCode(response.error),
    errorField(response.error, "message") ??
      invalidDocumentSummary(response.error) ??
      invalidPortfolioSummary(response.error),
    conflict?.latest_revision ?? null,
    draftConflict?.current ?? null,
    detailFieldPath(response.error),
    requestValidationSummary(response.error),
    detailValues(response.error),
  );
};

const invalidDraftResponse = (
  context: string,
  detail: string,
): ApiRequestError =>
  new ApiRequestError(context, 200, "client.response.invalid", detail);

const requireStrategyDraft = (
  candidate: unknown,
  draftId: string,
  context: string,
): StrategyDraft => {
  const draft = strategyDraftRecord(candidate, draftId);
  if (draft === null) {
    throw invalidDraftResponse(
      context,
      "Draft response did not match the requested draft identity or contract.",
    );
  }
  return draft;
};

/** Turns an SDK reply into data or a typed error; every document call goes through here. */
const unwrap = <T>(
  response: { data?: T; error?: unknown; response?: { status: number } },
  context: string,
): T => {
  if (response.error !== undefined) {
    throw requestError(response, context);
  }
  return requireData(response.data, context);
};

export const strategyWorkbenchApi = {
  async listBacktests(
    page: {
      offset?: number;
      limit?: number;
      strategyId?: string;
      kind?: RunKind;
    } = {},
  ): Promise<PageBacktestRunSummary> {
    const response = await listBacktests({
      query: {
        offset: page.offset,
        limit: page.limit,
        strategy_id: page.strategyId,
        kind: page.kind,
      },
    });
    return unwrap(response, "listBacktests");
  },

  /** 전략마다 가장 최근 run 한 행(run 이 없는 전략은 빠진다) — 전략 목록 한 쪽을 한 번에 읽는다. */
  async listLatestBacktests(
    strategyIds: readonly string[],
    kind?: RunKind,
  ): Promise<BacktestRunSummary[]> {
    const response = await listLatestBacktests({
      query: { strategy_id: [...strategyIds], kind },
    });
    return unwrap(response, "listLatestBacktests");
  },

  /** 계열 시도 원장 — 시도 묶음·실행 역할·N(검증 랩 spec D2). 합쳐진 계열이면 남은 계열의 원장이다. */
  async getTrialLedger(strategyId: string): Promise<TrialLedger> {
    const response = await getTrialLedger({
      path: { strategy_id: strategyId },
    });
    return unwrap(response, "getTrialLedger");
  },

  /** `sourceStrategyId` 계열을 `strategyId` 계열에 합친다. 되돌릴 수 없다. */
  async mergeTrialLineage(
    strategyId: string,
    sourceStrategyId: string,
  ): Promise<TrialLedger> {
    const response = await mergeTrialLineage({
      path: { strategy_id: strategyId },
      body: { source_strategy_id: sourceStrategyId },
    });
    return unwrap(response, "mergeTrialLineage");
  },

  /** 실험 목록(최근에 만든 순)과 대기열 표면(슬롯 사용량·우선순위 상한, 검증 랩 spec D6). */
  /** 최근에 만든 순 한 쪽. `after` 는 앞 쪽 응답의 `next_after` 다. */
  async listExperiments(after?: string): Promise<ExperimentPage> {
    const response = await listExperiments({ query: { after } });
    return unwrap(response, "listExperiments");
  },

  async getExperiment(experimentId: string): Promise<Experiment> {
    const response = await getExperiment({
      path: { experiment_id: experimentId },
    });
    return unwrap(response, "getExperiment");
  },

  /** 시작 전 미리 계산 — 조합·실행 수와 계열 시도 수 변화(spec D2). */
  async previewExperiment(
    request: ExperimentRequest,
  ): Promise<ExperimentPreview> {
    const response = await previewExperiment({ body: request });
    return unwrap(response, "previewExperiment");
  },

  async createExperiment(request: ExperimentRequest): Promise<Experiment> {
    const response = await createExperiment({ body: request });
    return unwrap(response, "createExperiment");
  },

  /** 일시정지·재개·우선순위. 보내지 않은 칸은 그대로다. */
  async controlExperiment(
    experimentId: string,
    controls: ExperimentControlsRequest,
  ): Promise<Experiment> {
    const response = await controlExperiment({
      path: { experiment_id: experimentId },
      body: controls,
    });
    return unwrap(response, "controlExperiment");
  },

  /** trial 전개 순 상태. 재시도·선택 가능 여부는 backend 가 싣는다. */
  async listExperimentTrials(
    experimentId: string,
  ): Promise<ExperimentTrialState[]> {
    const response = await listExperimentTrials({
      path: { experiment_id: experimentId },
    });
    return unwrap(response, "listExperimentTrials");
  },

  async retryExperimentTrial(
    experimentId: string,
    trialIndex: number,
  ): Promise<ExperimentTrialState> {
    const response = await retryExperimentTrial({
      path: { experiment_id: experimentId, trial_index: trialIndex },
    });
    return unwrap(response, "retryExperimentTrial");
  },

  /** 실험·trial·attempt 에 일어난 일의 시각 순 기록(로드맵 M6 감사 기록). */
  async getExperimentAudit(
    experimentId: string,
  ): Promise<ExperimentAuditEvent[]> {
    const response = await getExperimentAudit({
      path: { experiment_id: experimentId },
    });
    return unwrap(response, "getExperimentAudit");
  },

  /** 남은 실행의 시간 어림(로드맵 M6 ETA). 계열에 시간을 잰 완료 실행이 없으면 null. */
  async getExperimentRemainingTime(
    experimentId: string,
  ): Promise<TimeEstimate | null> {
    const response = await getExperimentRemainingTime({
      path: { experiment_id: experimentId },
    });
    return unwrap(response, "getExperimentRemainingTime");
  },

  /** 워크포워드 결과(창별 자동 선택·검증 실행·유지율, 검증 랩 V3-05). */
  async getExperimentWalkForward(
    experimentId: string,
  ): Promise<WalkForwardReport> {
    const response = await getExperimentWalkForward({
      path: { experiment_id: experimentId },
    });
    return unwrap(response, "getExperimentWalkForward");
  },

  async getExperimentParameterMap(experimentId: string): Promise<ParameterMap> {
    const response = await getExperimentParameterMap({
      path: { experiment_id: experimentId },
    });
    return unwrap(response, "getExperimentParameterMap");
  },

  async selectExperimentTrial(experimentId: string, body: ExperimentSelectionRequest): Promise<ExperimentSelection> {
    return unwrap(await selectExperimentTrial({ path: { experiment_id: experimentId }, body }), "selectExperimentTrial");
  },

  /** 결과 실행의 "튼튼한지 확인하기" 미리 계산. 기본 설계는 backend 가 정한다(US-DM-11). */
  async previewRobustnessCheck(runId: string): Promise<RobustnessPreview> {
    const response = await previewRobustnessCheck({ path: { run_id: runId } });
    return unwrap(response, "previewRobustnessCheck");
  },

  async createRobustnessCheck(runId: string): Promise<Experiment> {
    const response = await createRobustnessCheck({ path: { run_id: runId } });
    return unwrap(response, "createRobustnessCheck");
  },

  /** 결과 실행에서 만든 확인 실험, 최근에 만든 순. */
  async listRobustnessChecks(runId: string): Promise<Experiment[]> {
    const response = await listRobustnessChecks({ path: { run_id: runId } });
    return unwrap(response, "listRobustnessChecks");
  },

  async getExperimentContinuousAccount(
    experimentId: string,
  ): Promise<ContinuousAccountLatest> {
    return unwrap(
      await getExperimentContinuousAccount({
        path: { experiment_id: experimentId },
      }),
      "getExperimentContinuousAccount",
    );
  },

  async runExperimentContinuousAccount(
    experimentId: string,
    clientRequestId: string,
  ): Promise<ContinuousAccountState> {
    return unwrap(
      await runExperimentContinuousAccount({
        path: { experiment_id: experimentId },
        body: { client_request_id: clientRequestId },
      }),
      "runExperimentContinuousAccount",
    );
  },

  async getContinuousAccount(
    evaluationId: string,
  ): Promise<ContinuousAccountState> {
    return unwrap(
      await getContinuousAccount({ path: { evaluation_id: evaluationId } }),
      "getContinuousAccount",
    );
  },

  /**
   * 실험 진행 스트림(SSE, spec D6). 프레임은 진행이 바뀌었다는 신호로만 쓰고, 서버는 실험이 끝나면 마지막 수를
   * 보낸 뒤 닫는다. 생성 SSE 클라이언트를 그대로 쓰는 typed wrapper 다.
   */
  openExperimentProgress(experimentId: string, signal: AbortSignal) {
    return streamExperimentEvents({
      path: { experiment_id: experimentId },
      signal,
      sseMaxRetryAttempts: 3,
    });
  },

  async cancelExperiment(experimentId: string): Promise<Experiment> {
    const response = await cancelExperiment({
      path: { experiment_id: experimentId },
    });
    return unwrap(response, "cancelExperiment");
  },

  async startBacktest(spec: BacktestRunSpec): Promise<BacktestStartResponse> {
    const response = await startBacktest({ body: spec });
    return unwrap(response, "startBacktest");
  },

  /** 실행 전 미리 계산 — 같은 요청이 결과를 내면 계열 시도 수가 어떻게 되는가(검증 랩 spec D2). */
  async previewBacktestTrial(
    spec: BacktestRunSpec,
    signal?: AbortSignal,
  ): Promise<TrialPreview> {
    const response = await previewBacktestTrial({ body: spec, signal });
    return unwrap(response, "previewBacktestTrial");
  },

  async getBacktestStatus(runId: string): Promise<BacktestRunState> {
    const response = await getBacktestStatus({ path: { run_id: runId } });
    return unwrap(response, "getBacktestStatus");
  },

  /** 이력 한 행 — 실행 종류(단일·실험 trial·워크포워드 검증)는 서버 판정이다. */
  async getBacktestSummary(runId: string): Promise<BacktestRunSummary> {
    const response = await getBacktestSummary({ path: { run_id: runId } });
    return unwrap(response, "getBacktestSummary");
  },

  async getBacktestRequest(runId: string): Promise<BacktestRunSpec> {
    const response = await getBacktestRequest({ path: { run_id: runId } });
    return unwrap(response, "getBacktestRequest");
  },

  async getBacktestResult(runId: string): Promise<BacktestResult> {
    const response = await getBacktestResult({ path: { run_id: runId } });
    return unwrap(response, "getBacktestResult");
  },

  async backtestAccountReport(runId: string): Promise<AccountReport> {
    const response = await getBacktestAccountReport({
      path: { run_id: runId },
    });
    return unwrap(response, "getBacktestAccountReport");
  },

  /** 홈 시장 블록. 연습용 원천이면 숫자 없이 `practice_data` 상태다. */
  async getMarketOverview(): Promise<MarketOverviewBody> {
    return unwrap(await getMarketOverview(), "getMarketOverview");
  },

  async getMarketSector(sectorCode: string): Promise<MarketSectorBody> {
    return unwrap(
      await getMarketSector({ path: { wics_l2_cd: sectorCode } }),
      "getMarketSector",
    );
  },

  /** 개별종목차트 종목·지수 검색. 연습용 원천이면 `practice_data`와 안내 문장이 실린다. */
  async searchChartInstruments(
    query: string,
    limit?: number,
  ): Promise<ChartInstrumentSearchBody> {
    return unwrap(
      await searchChartInstruments({ query: { query, limit } }),
      "searchChartInstruments",
    );
  },

  /** 화면 가격 캔들. 마지막 봉은 진행 중(`in_progress`, 표시만)일 수 있다. */
  async getChartCandles(query: ChartCandlesQuery): Promise<ChartCandlesBody> {
    return unwrap(await getChartCandles({ query }), "getChartCandles");
  },

  /** 판정 구간의 국면 판정(판정 문장·제안 구간 칩 포함). 구간을 주지 않으면 기본 구간이다. */
  async getChartRegime(query: ChartRegimeQuery): Promise<ChartRegimeBody> {
    return unwrap(await getChartRegime({ query }), "getChartRegime");
  },

  async getChartChannels(query: ChartChannelsQuery): Promise<ChartChannelsBody> {
    return unwrap(await getChartChannels({ query }), "getChartChannels");
  },

  async getChartRetracement(
    query: ChartRetracementQuery,
  ): Promise<ChartRetracementBody> {
    return unwrap(await getChartRetracement({ query }), "getChartRetracement");
  },

  async getChartZones(query: ChartZonesQuery): Promise<ChartZonesBody> {
    return unwrap(await getChartZones({ query }), "getChartZones");
  },

  /** 보이는 저장 선은 서버가 넣는다. `lines` 에는 저장하지 않은 보이는 선(자동 후보)만 싣는다. */
  async findChartConfluence(
    body: ChartConfluenceRequestBody,
  ): Promise<ChartConfluenceBody> {
    return unwrap(await findChartConfluence({ body }), "findChartConfluence");
  },

  /** 그 종목·지수의 선 전부(주기와 무관, 만든 순). */
  async listChartLines(
    kind: InstrumentKind,
    code: string,
  ): Promise<ChartLinesBody> {
    return unwrap(
      await listChartLines({ query: { kind, code } }),
      "listChartLines",
    );
  },

  /**
   * 저장 전 미리보기(저장하지 않는다). 수동 그리기 중 끄는 동안 frontend 는 가격을 계산하지 않고
   * 이것을 부른다 — 호출은 rAF/디바운스로 묶는다. 응답은 봉 시작일로 맞춘 기준점과 그릴 점이다.
   */
  async previewChartLine(body: ChartLinePreviewBody): Promise<ChartDrawingBody> {
    return unwrap(await previewChartLine({ body }), "previewChartLine");
  },

  /** 기준점은 화면 좌표(봉 날짜, 화면 가격)로 보낸다 — 저장 좌표 변환은 backend 가 한다. */
  async createChartLine(body: CreateChartLineBody): Promise<ChartLineBody> {
    return unwrap(await createChartLine({ body }), "createChartLine");
  },

  async updateChartLine(
    lineId: string,
    body: ChartLineEditBody,
  ): Promise<ChartLineBody> {
    return unwrap(
      await updateChartLine({ path: { line_id: lineId }, body }),
      "updateChartLine",
    );
  },

  async deleteChartLine(lineId: string): Promise<void> {
    const response = await deleteChartLine({ path: { line_id: lineId } });
    if (response.error !== undefined)
      throw requestError(response, "deleteChartLine", lineId);
  },

  async getLedgerRefresh(): Promise<LedgerRefreshBody> {
    return unwrap(await getLedgerRefresh(), "getLedgerRefresh");
  },

  /** 서버 판을 다시 확인한다(원격 목록만 읽는다). */
  async checkLedgerRefresh(): Promise<LedgerRefreshBody> {
    return unwrap(await checkLedgerRefresh(), "checkLedgerRefresh");
  },

  async startLedgerRefresh(): Promise<LedgerRefreshBody> {
    return unwrap(await startLedgerRefresh(), "startLedgerRefresh");
  },

  async backtestMarketReference(runId: string): Promise<MarketReferenceReport> {
    const response = await getBacktestMarketReference({
      path: { run_id: runId },
    });
    return unwrap(response, "getBacktestMarketReference");
  },

  async getBacktestHoldings(runId: string): Promise<HoldingsOverview> {
    return unwrap(await getBacktestHoldings({ path: { run_id: runId } }), "getBacktestHoldings");
  },

  /** `session` 은 `YYYY-MM-DD`. 계좌 기록이 없는 날은 200 의 `session_not_recorded` 로 답한다. */
  async getBacktestSessionHoldings(
    runId: string,
    session: string,
    signal?: AbortSignal,
  ): Promise<SessionHoldingsReport> {
    return unwrap(
      await getBacktestSessionHoldings({ path: { run_id: runId, session }, signal }),
      "getBacktestSessionHoldings",
    );
  },

  async getBacktestSecurityTrades(
    runId: string,
    securityId: string,
    signal?: AbortSignal,
  ): Promise<SecurityTradesReport> {
    return unwrap(
      await getBacktestSecurityTrades({
        path: { run_id: runId, security_id: securityId },
        signal,
      }),
      "getBacktestSecurityTrades",
    );
  },

  /** 현재 원장 통계는 완료 결과 파일과 별도로 조회한다. */
  async getBacktestValidationReport(runId: string): Promise<RunValidationReport> {
    const response = await getBacktestValidationReport({ path: { run_id: runId } });
    return unwrap(response, "getBacktestValidationReport");
  },

  async getBacktestFactorRegression(runId: string): Promise<RunFactorRegression> {
    return unwrap(await getBacktestFactorRegression({ path: { run_id: runId } }), "getBacktestFactorRegression");
  },
  async previewCapacitySweep(request: CapacitySweepRequest): Promise<ExperimentPreview> {
    return unwrap(await previewCapacitySweep({ body: request }), "previewCapacitySweep");
  },
  async createCapacitySweep(request: CapacitySweepRequest): Promise<Experiment> {
    return unwrap(await createCapacitySweep({ body: request }), "createCapacitySweep");
  },
  async getExperimentCapacity(experimentId: string): Promise<CapacityReport> {
    return unwrap(await getExperimentCapacity({ path: { experiment_id: experimentId } }), "getExperimentCapacity");
  },

  /** 취소 요청. 다른 소유자(실험)가 써서 계속 돌면 `kept_by_owners` 가 참이다(#382). */
  async cancelBacktest(runId: string): Promise<BacktestCancelResult> {
    const response = await cancelBacktest({ path: { run_id: runId } });
    return unwrap(response, "cancelBacktest");
  },

  /** Bounded projection from the same calculation that produces TargetTape/backtest input. */
  async traceStrategy(
    request: StrategyTraceRequest,
    signal?: AbortSignal,
  ): Promise<StrategyTraceResponse> {
    const response = await postStrategyTrace({ body: request, signal });
    return unwrap(response, "traceStrategy");
  },

  /** 한 종목의 가격 · 가격 눈금 지표선과 신호일별 판정(대표 종목으로 확인). */
  async traceSecuritySeries(
    request: SecuritySeriesBody,
    signal?: AbortSignal,
  ): Promise<SecuritySeriesView> {
    return unwrap(
      await traceSecuritySeries({ body: request, signal }),
      "traceSecuritySeries",
    );
  },

  /** 단계 · 조건을 지날 때마다 남는 종목 수의 하루 평균(선정 미리보기). */
  async traceSelectionFunnel(
    request: SelectionFunnelBody,
    signal?: AbortSignal,
  ): Promise<SelectionFunnelResponse> {
    return unwrap(
      await traceSelectionFunnel({ body: request, signal }),
      "traceSelectionFunnel",
    );
  },

  /** 전략 설명. 팩터마다 조건 분해(`factor_conditions`)를 함께 싣는다. */
  async explainStrategy(
    spec: StrategySpec,
    signal?: AbortSignal,
  ): Promise<StrategyExplanation> {
    return unwrap(await explainStrategy({ body: spec, signal }), "explainStrategy");
  },

  async getResearchNote(
    strategyId: string,
    signal?: AbortSignal,
  ): Promise<ResearchNoteBody> {
    return unwrap(
      await getResearchNote({ path: { strategy_id: strategyId }, signal }),
      "getResearchNote",
    );
  },

  /** 결론과 앱 밖 탐색 횟수를 통째로 바꾼다. 비우려면 null 을 보낸다. */
  async updateResearchNote(
    strategyId: string,
    request: ResearchNoteUpdateRequest,
  ): Promise<ResearchNoteBody> {
    return unwrap(
      await updateResearchNote({ path: { strategy_id: strategyId }, body: request }),
      "updateResearchNote",
    );
  },

  /** 버전 판정을 정한다. null 이면 판정을 지운다. */
  async setRevisionVerdict(
    strategyId: string,
    revision: number,
    verdict: RevisionVerdict | null,
  ): Promise<ResearchNoteBody> {
    return unwrap(
      await setRevisionVerdict({
        path: { strategy_id: strategyId, revision },
        body: { verdict },
      }),
      "setRevisionVerdict",
    );
  },

  /**
   * 견줄 수 있는 완료 실행들의 누적 수익률 곡선과 기준 대비 총수익률 차. 기준 실행은 목록에 없어도 함께
   * 온다. 견줌 키가 다른 실행이 섞이면 422(`backtest.comparison.not_comparable`)다.
   */
  async compareBacktests(
    runIds: readonly string[],
    baseRunId: string | null,
    signal?: AbortSignal,
  ): Promise<RunComparison> {
    return unwrap(
      await compareBacktests({
        query: { run_id: [...runIds], base_run_id: baseRunId ?? undefined },
        signal,
      }),
      "compareBacktests",
    );
  },

  async listOutsideResearch(
    strategyId: string,
    signal?: AbortSignal,
  ): Promise<OutsideResearchListingBody> {
    return unwrap(
      await listOutsideResearch({ path: { strategy_id: strategyId }, signal }),
      "listOutsideResearch",
    );
  },

  /** CSV 원문을 세션에 붙인다. 표 모양 · 크기 판정은 backend 가 하고 거절은 코드로 온다. */
  async importOutsideResearch(
    strategyId: string,
    request: { name: string; content: string },
  ): Promise<OutsideResearchFileBody> {
    return unwrap(
      await importOutsideResearch({ path: { strategy_id: strategyId }, body: request }),
      "importOutsideResearch",
    );
  },

  async getOutsideResearchRows(
    strategyId: string,
    fileId: string,
    page: { offset: number; limit: number; sortBy: string | null; descending: boolean },
    signal?: AbortSignal,
  ): Promise<OutsideResearchRowsBody> {
    return unwrap(
      await getOutsideResearchRows({
        path: { strategy_id: strategyId, file_id: fileId },
        query: {
          offset: page.offset,
          limit: page.limit,
          sort_by: page.sortBy ?? undefined,
          descending: page.descending,
        },
        signal,
      }),
      "getOutsideResearchRows",
    );
  },

  async getOutsideResearchCurves(
    strategyId: string,
    fileId: string,
    columns: readonly string[],
    signal?: AbortSignal,
  ): Promise<OutsideResearchCurvesBody> {
    return unwrap(
      await getOutsideResearchCurves({
        path: { strategy_id: strategyId, file_id: fileId },
        query: { column: [...columns] },
        signal,
      }),
      "getOutsideResearchCurves",
    );
  },

  async deleteOutsideResearch(strategyId: string, fileId: string): Promise<void> {
    const response = await deleteOutsideResearch({
      path: { strategy_id: strategyId, file_id: fileId },
    });
    if (response.error !== undefined)
      throw requestError(response, "deleteOutsideResearch", fileId);
  },

  async getEquityCatalog(
    query: EquityCatalogQuery = {},
  ): Promise<ResearchCatalog> {
    const response = await getEquityCatalog({ query });
    return unwrap(response, "getEquityCatalog");
  },

  async getFactorCatalog(
    query: FactorCatalogQuery = {},
  ): Promise<FactorCatalog> {
    const response = await getFactorCatalog({ query });
    return unwrap(response, "getFactorCatalog");
  },

  async explainFactorGraph(
    request: FactorGraphRequest,
    signal?: AbortSignal,
  ): Promise<FactorExplanation> {
    const response = await explainFactorGraph({ body: request, signal });
    return unwrap(response, "explainFactorGraph");
  },

  async listLibraryFactors(includeHidden = false): Promise<LibraryFactorList> {
    const response = await listLibraryFactors({
      query: { include_hidden: includeHidden },
    });
    return unwrap(response, "listLibraryFactors");
  },

  async getLibraryFactor(libraryId: string): Promise<LibraryFactorBody> {
    const response = await getLibraryFactor({ path: { library_id: libraryId } });
    return unwrap(response, "getLibraryFactor");
  },

  async saveLibraryFactor(
    request: SaveLibraryFactorBody,
  ): Promise<LibraryFactorBody> {
    const response = await saveLibraryFactor({ body: request });
    return unwrap(response, "saveLibraryFactor");
  },

  async addLibraryFactorVersion(
    libraryId: string,
    request: AddLibraryVersionBody,
  ): Promise<LibraryFactorBody> {
    const response = await addLibraryFactorVersion({
      path: { library_id: libraryId },
      body: request,
    });
    return unwrap(response, "addLibraryFactorVersion");
  },

  async setLibraryFactorVisibility(
    libraryId: string,
    hidden: boolean,
  ): Promise<LibraryFactorBody> {
    const response = await setLibraryFactorVisibility({
      path: { library_id: libraryId },
      body: { hidden },
    });
    return unwrap(response, "setLibraryFactorVisibility");
  },

  async matchLibraryFactors(
    request: LibraryMatchesBody,
    signal?: AbortSignal,
  ): Promise<LibraryFactorMatchesBody> {
    const response = await matchLibraryFactors({ body: request, signal });
    return unwrap(response, "matchLibraryFactors");
  },

  async listStrategies(
    page: { offset?: number; limit?: number } = {},
  ): Promise<PageStrategySummary> {
    const response = await listStrategies({ query: page });
    return unwrap(response, "listStrategies");
  },

  /** 전략의 최신 리비전(이름 표시용). 리비전을 고르지 않으면 서버가 최신을 준다. */
  async getStrategy(
    strategyId: string,
    signal?: AbortSignal,
  ): Promise<SavedStrategy> {
    const response = await getStrategy({
      path: { strategy_id: strategyId },
      signal,
    });
    return unwrap(response, "getStrategy");
  },

  async getStrategyDraft(draftId: string): Promise<StrategyDraft> {
    const response = await getStrategyDraft({ path: { draft_id: draftId } });
    return requireStrategyDraft(
      unwrap(response, "getStrategyDraft"),
      draftId,
      "getStrategyDraft",
    );
  },

  async saveStrategyDraft(
    draftId: string,
    request: SaveStrategyDraftRequest,
  ): Promise<StrategyDraft> {
    const response = await saveStrategyDraft({
      path: { draft_id: draftId },
      body: request,
    });
    if (response.error !== undefined) {
      throw requestError(response, "saveStrategyDraft", draftId);
    }
    const saved = requireStrategyDraft(
      requireData(response.data, "saveStrategyDraft"),
      draftId,
      "saveStrategyDraft",
    );
    const exactSuccessor =
      saved.version === request.expected_version + 1 &&
      saved.source === request.source &&
      saved.format === request.format &&
      saved.schema_version === request.schema_version &&
      saved.strategy_id === request.strategy_id &&
      saved.base_revision === request.base_revision &&
      saved.base_spec_hash === request.base_spec_hash;
    if (!exactSuccessor) {
      throw invalidDraftResponse(
        "saveStrategyDraft",
        "Saved draft response did not match the submitted CAS snapshot.",
      );
    }
    return saved;
  },

  async deleteStrategyDraft(
    draftId: string,
    expectedVersion: number,
  ): Promise<void> {
    const response = await deleteStrategyDraft({
      path: { draft_id: draftId },
      query: { expected_version: expectedVersion },
    });
    if (response.error !== undefined)
      throw requestError(response, "deleteStrategyDraft", draftId);
  },

  async getStrategyDocument(
    strategyId: string,
    revision: number,
  ): Promise<StrategyDocument> {
    const response = await getStrategyDocument({
      path: { strategy_id: strategyId, revision },
    });
    return unwrap(response, "getStrategyDocument");
  },

  /** Compile exact text; `signal` aborts a request the editor has already superseded. */
  async compileStrategyDocument(
    request: CompileRequest,
    signal?: AbortSignal,
  ): Promise<CompiledDocument> {
    const response = await compileStrategyDocument({ body: request, signal });
    return unwrap(response, "compileStrategyDocument");
  },

  /** 은퇴한 버전의 텍스트를 현재 지원 버전으로 다시 쓴 source와 그 compile 결과. 실패(422)는 텍스트를 바꾸지 않는다. */
  async upgradeStrategyDocument(
    request: CompileRequest,
    signal?: AbortSignal,
  ): Promise<UpgradedDocument> {
    const response = await upgradeStrategyDocument({ body: request, signal });
    return unwrap(response, "upgradeStrategyDocument");
  },

  async getStrategyDocumentSchema(): Promise<StrategyDocumentSchema> {
    const response = await getStrategyDocumentSchema();
    return unwrap(response, "getStrategyDocumentSchema");
  },

  /**
   * 실행 설정(`RunEnvironment`) 런타임 JSON Schema(P2-01, spec D6). 실행 설정 패널이 필드·기본값·
   * 범위를 여기서 읽는다 — 생성 SDK 타입에는 범위가 없다(pydantic 이 `__post_init__` 를 보지 못한다).
   */
  async getRunEnvironmentSchema(): Promise<RunEnvironmentSchema> {
    const response = await getRunEnvironmentSchema();
    return unwrap(response, "getRunEnvironmentSchema");
  },

  /** 연결된 시장 데이터가 실행에 쓸 수 있는 유니버스. 실행 설정 드롭다운의 유일한 출처다. */
  async listEquityUniverses(): Promise<UniverseDefinition[]> {
    const response = await listEquityUniverses();
    return unwrap(response, "listEquityUniverses");
  },

  /** 그래프 노드 연산자 정의 전부(P1-03, spec D8). 팔레트·라벨이 읽는 유일한 연산자 목록이다. */
  async getStrategyOperatorCatalog(): Promise<StrategyOperatorCatalog> {
    const response = await getStrategyOperatorCatalog();
    return unwrap(response, "getStrategyOperatorCatalog");
  },
  /** 조건 블록에 넣을 수 있는 조건 틀(미리 이어 둔 노드 묶음). 목록과 그래프 모양의 owner 는 backend 다. */
  async getConditionTemplateCatalog(): Promise<ConditionTemplateCatalog> {
    const response = await getConditionTemplateCatalog();
    return unwrap(response, "getConditionTemplateCatalog");
  },

  async getStrategyDocumentContract(): Promise<StrategyDocumentContractResponse> {
    const response = await getStrategyDocumentContract();
    return unwrap(response, "getStrategyDocumentContract");
  },

  async createStrategyDocument(
    request: SaveDocumentRequest,
  ): Promise<StrategyDocument> {
    const response = await createStrategyDocument({ body: request });
    return unwrap(response, "createStrategyDocument");
  },

  async reviseStrategyDocument(
    strategyId: string,
    request: ReviseDocumentRequest,
  ): Promise<StrategyDocument> {
    const response = await reviseStrategyDocument({
      path: { strategy_id: strategyId },
      body: request,
    });
    return unwrap(response, "reviseStrategyDocument");
  },

  /** 저장 전 의미 비교도 backend revision diff와 같은 정책으로 계산한다. */
  async diffStrategyDraft(
    strategyId: string,
    request: DraftDiffRequest,
    signal?: AbortSignal,
  ): Promise<DraftDiff> {
    const response = await diffStrategyDraft({
      path: { strategy_id: strategyId },
      body: request,
      signal,
    });
    return unwrap(response, "diffStrategyDraft");
  },

  /** Semantic diff between two stored revisions (identity, comments, formatting invisible). */
  async diffStrategyRevisions(
    strategyId: string,
    base: number,
    target: number,
  ): Promise<RevisionDiff> {
    const response = await diffStrategyRevisions({
      path: { strategy_id: strategyId },
      query: { base, target },
    });
    return unwrap(response, "diffStrategyRevisions");
  },

  async listStrategyRevisions(
    strategyId: string,
    page: { offset?: number; limit?: number } = {},
  ): Promise<PageRevisionSummary> {
    const response = await listStrategyRevisions({
      path: { strategy_id: strategyId },
      query: page,
    });
    return unwrap(response, "listStrategyRevisions");
  },
};

export type EquityCatalogQuery = NonNullable<GetEquityCatalogData["query"]>;
export type ChartCandlesQuery = GetChartCandlesData["query"];
export type ChartRegimeQuery = GetChartRegimeData["query"];
export type ChartChannelsQuery = GetChartChannelsData["query"];
export type ChartRetracementQuery = GetChartRetracementData["query"];
export type ChartZonesQuery = GetChartZonesData["query"];
export type FactorCatalogQuery = NonNullable<GetFactorCatalogData["query"]>;

export type {
  ChartCandlesBody,
  ChartChannelsBody,
  ChartConfluenceBody,
  ChartConfluenceRequestBody,
  ChartInstrumentSearchBody,
  ChartLineBody,
  ChartDrawingBody,
  ChartLineEditBody,
  ChartLinePreviewBody,
  ChartLinesBody,
  ChartRegimeBody,
  ChartRetracementBody,
  ChartZonesBody,
  CreateChartLineBody,
  InstrumentKind,
  LedgerRefreshBody,
  MarketOverviewBody,
  MarketSectorBody,
  RunFactorRegression,
  CapacitySweepRequest,
  CapacityReport,
  RunValidationReport,
  ContinuousAccountLatest,
  ContinuousAccountState,
  AccountReport,
  AccountReportStatus,
  AccountReportSummary,
  AccountReportProvenance,
  MarketReferenceReport,
  MarketReferenceSeries,
  HoldingChange,
  HoldingsOverview,
  SecurityTradesReport,
  SessionHoldingsReport,
  ApplicableWhen,
  BacktestResult,
  BacktestRunSpec,
  BacktestCancelResult,
  BacktestRunState,
  BacktestRunSummary,
  RunHeadline,
  BacktestStartResponse,
  CompileRequest,
  CompiledDocument,
  DatasetFieldProfile,
  DiffEntry,
  DraftDiff,
  DraftDiffRequest,
  Experiment,
  ExperimentAuditEvent,
  ExperimentControlsRequest,
  ExperimentPage,
  ExperimentTrialState,
  ExperimentPreview,
  ExperimentRequest,
  RobustnessPreview,
  FactorCatalog,
  FactorDefinition,
  FactorExplanation,
  FactorGraph,
  FactorGraphRequest,
  FactorValidationIssue,
  FieldContract,
  InlineDraft,
  NodeContract,
  MetricDefinition,
  MetricValue,
  OperatorDefinition,
  PageRevisionSummary,
  PageBacktestRunSummary,
  PageStrategySummary,
  ResearchCatalog,
  ReviseDocumentRequest,
  RevisionDiff,
  RevisionSummary,
  RunEnvironment,
  RunEnvironmentSchema,
  UniverseDefinition,
  RunKind,
  SaveDocumentRequest,
  SaveStrategyDraftRequest,
  SavedRevisionReference,
  SourceDiagnostic,
  StrategyDocument,
  StrategyDocumentContractResponse,
  StrategyDocumentSchema,
  StrategyDraft,
  ConditionTemplate,
  ConditionTemplateCatalog,
  StrategyOperatorCatalog,
  StrategySpec,
  StrategySummary,
  StrategyTraceRequest,
  StrategyTraceResponse,
  TimeEstimate,
  TrialLedger,
  TrialRunRole,
  TrialPreview,
  UpgradedDocument,
  WalkForwardReport,
  ParameterMap,
  CellPlateau,
  ExperimentSelection,
  ExperimentSelectionRequest,
  CellVerdict,
  SearchAxis,
};
