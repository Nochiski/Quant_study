import { useMemo } from "react";
import {
  keepPreviousData,
  queryOptions,
  skipToken,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";

import {
  ApiRequestError,
  strategyWorkbenchApi,
  type BacktestRunSpec,
  type BacktestRunSummary,
  type RunKind,
} from "../../../shared/api";

import { runEnvironmentFields } from "./run-environment-fields";
import { RUN_STATUS } from "./run-status";

// 실행 상태 폴링 간격(#161). 짧은 run 은 곧 끝나므로 처음 몇 번은 빠르게, 그 뒤로는 1초마다 묻는다.
// 실데이터 tape 는 수십 초라 250ms 고정이면 run 한 건에 수백 번 GET 이 나간다.
const STATUS_POLL_FAST_MS = 250;
const STATUS_POLL_FAST_READS = 8;
const STATUS_POLL_SLOW_MS = 1_000;

export const backtestHistoryKey = () => ["backtests", "history"] as const;

const retireBacktestHistoryQueries = async (
  queryClient: QueryClient,
): Promise<void> => {
  await queryClient.cancelQueries({ queryKey: backtestHistoryKey() });
  queryClient.removeQueries({ queryKey: backtestHistoryKey() });
};

/** 이력 목록·전략별 최근 실행이 함께 쓰는 폴링 규칙: 도는 run 이 보이는 동안만 1초마다 다시 읽는다. */
const HISTORY_POLL_MS = 1_000;
const pollWhileActive = (items: readonly BacktestRunSummary[] | undefined): number | false =>
  items?.some((item) => RUN_STATUS[item.run.status].active) ? HISTORY_POLL_MS : false;

export const backtestHistoryQuery = (
  page: {
    offset?: number;
    limit?: number;
    strategyId?: string;
    kind?: RunKind;
  } = {},
) =>
  queryOptions({
    queryKey: [
      ...backtestHistoryKey(),
      page.strategyId ?? null,
      page.kind ?? null,
      page.offset ?? 0,
      page.limit ?? 50,
    ],
    queryFn: () => strategyWorkbenchApi.listBacktests(page),
    refetchInterval: (query) => pollWhileActive(query.state.data?.items),
  });

/**
 * 견줄 수 있는 완료 실행들의 누적 수익률 곡선과 기준 대비 총수익률 차(backend 가 계산한 값 그대로). 완료
 * 결과에서 읽는 값이라 같은 실행 묶음이면 다시 읽지 않는다.
 */
export const runComparisonQuery = (runIds: readonly string[], baseRunId: string | null) =>
  queryOptions({
    queryKey: ["backtests", "comparison", [...runIds], baseRunId],
    queryFn: ({ signal }) => strategyWorkbenchApi.compareBacktests(runIds, baseRunId, signal),
    staleTime: Infinity,
  });

/**
 * 전략마다 가장 최근 run 한 행(전략 목록 한 쪽). 이력 목록과 같은 키 아래라 실행을 시작하면 함께 새로
 * 읽고, 도는 run 이 있으면 이력 목록처럼 1초마다 다시 읽는다.
 */
export const latestBacktestsQuery = (strategyIds: readonly string[], kind?: RunKind) =>
  queryOptions({
    queryKey: [...backtestHistoryKey(), "latest", kind ?? null, ...strategyIds],
    queryFn: () => strategyWorkbenchApi.listLatestBacktests(strategyIds, kind),
    enabled: strategyIds.length > 0,
    refetchInterval: (query) => pollWhileActive(query.state.data),
  });

/**
 * 실행 설정 스키마(P2-01, spec D6). 배포로만 바뀌고 서버가 `schema_hash` 를 ETag 로 답하므로 전략 문서
 * 스키마와 같은 staleTime 을 쓴다. 실행 설정 패널이 필드·기본값·범위를 읽는 유일한 출처다.
 */
export const runEnvironmentSchemaQuery = () =>
  queryOptions({
    queryKey: ["backtest", "run-environment-schema"],
    queryFn: () => strategyWorkbenchApi.getRunEnvironmentSchema(),
    staleTime: 5 * 60_000,
  });

export const useRunEnvironmentSchema = () => {
  const schema = useQuery(runEnvironmentSchemaQuery());
  const environmentFields = useMemo(
    () => schema.data === undefined ? [] : runEnvironmentFields(schema.data.schema),
    [schema.data],
  );
  return { ...schema, environmentFields };
};

const trialPreviewKey = () => ["backtest", "trial-preview"] as const;
const trialLedgerKey = () => ["backtest", "trial-ledger"] as const;

/**
 * 계열 시도 원장(검증 랩 spec D2). 시도 묶음·실행 역할(대표·재확인·대기·결과 없음)·N 은 backend 가 정하고
 * 화면은 그대로 보인다.
 */
export const trialLedgerQuery = (strategyId: string) =>
  queryOptions({
    queryKey: [...trialLedgerKey(), strategyId],
    queryFn: () => strategyWorkbenchApi.getTrialLedger(strategyId),
  });

/**
 * 다른 계열을 이 계열에 합친다. 되돌릴 수 없다. 합치면 두 계열의 원장과 캐시한 시도 판정이 모두 옛 값이다.
 */
export const useMergeTrialLineage = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (merge: { strategyId: string; sourceStrategyId: string }) =>
      strategyWorkbenchApi.mergeTrialLineage(
        merge.strategyId,
        merge.sourceStrategyId,
      ),
    onSuccess: () => {
      queryClient.removeQueries({ queryKey: trialPreviewKey() });
      return queryClient.invalidateQueries({ queryKey: trialLedgerKey() });
    },
  });
};

export const useStartBacktest = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (spec: BacktestRunSpec) =>
      strategyWorkbenchApi.startBacktest(spec),
    onSuccess: () => {
      // 접수한 실행이 원장을 바꾸므로 캐시한 시도 판정은 옛 값이다 — 돌아와 패널을 열면 다시 묻는다.
      queryClient.removeQueries({ queryKey: trialPreviewKey() });
      return retireBacktestHistoryQueries(queryClient);
    },
  });
};

/**
 * 실행 전 미리 계산(검증 랩 spec D2). 새 시도인지·시도 수가 얼마가 되는지는 backend 가 판정하고 화면은 응답을
 * 보이기만 한다. 거절은 같은 요청이면 늘 같으므로 자동 재시도는 하지 않는다.
 * 실행 설정을 한 글자 고칠 때마다 요청이 바뀌므로, 새 답이 오기 전까지 직전 답을 보여 패널 높이가
 * 출렁이지 않게 한다(`isPlaceholderData` 로 옛 답임을 표시한다). 요청이 바뀌면 밀려난 요청은 끊는다.
 */
export const useBacktestTrialPreview = (spec: BacktestRunSpec | null) =>
  useQuery({
    queryKey: [...trialPreviewKey(), spec],
    queryFn:
      spec === null
        ? skipToken
        : ({ signal }) => strategyWorkbenchApi.previewBacktestTrial(spec, signal),
    retry: false,
    placeholderData: keepPreviousData,
  });

export const useBacktestStatus = (runId: string | null) =>
  useQuery({
    queryKey: ["backtest", runId, "status"],
    queryFn: () => strategyWorkbenchApi.getBacktestStatus(runId ?? ""),
    enabled: runId !== null,
    refetchInterval: (query) =>
      query.state.status === "error" ||
      (query.state.data !== undefined && !RUN_STATUS[query.state.data.status].active)
        ? false
        : query.state.dataUpdateCount < STATUS_POLL_FAST_READS
          ? STATUS_POLL_FAST_MS
          : STATUS_POLL_SLOW_MS,
  });

/**
 * 실행 한 건의 목록 요약. 출처 · 종류 · 실행 조건은 접수 때 정해지지만 머리 지표와 데이터 요약은 완료 기록과
 * 함께 붙는다 — `completed` 가 바뀌면 다시 읽어, 도는 동안 연 화면이 완료 뒤에도 빈 요약을 쥐고 있지 않게 한다.
 */
export const useBacktestSummary = (runId: string, completed = false) =>
  useQuery({
    queryKey: ["backtest", runId, "summary", completed],
    queryFn: () => strategyWorkbenchApi.getBacktestSummary(runId),
    staleTime: Number.POSITIVE_INFINITY,
    // 완료로 키가 바뀌는 동안만 이전 값을 쥔다. 다른 실행의 요약은 넘겨받지 않는다.
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[1] === runId ? previous : undefined,
  });

export const useBacktestRequest = (runId: string | null) =>
  useQuery({
    queryKey: ["backtest", runId, "request"],
    queryFn: () => strategyWorkbenchApi.getBacktestRequest(runId ?? ""),
    enabled: runId !== null,
    staleTime: Number.POSITIVE_INFINITY,
  });

export const useBacktestResult = (runId: string | null, enabled: boolean) =>
  useQuery({
    queryKey: ["backtest", runId, "result"],
    queryFn: () => strategyWorkbenchApi.getBacktestResult(runId ?? ""),
    enabled: runId !== null && enabled,
    staleTime: Number.POSITIVE_INFINITY,
  });

/** 초기자본 기준 계좌 보고서는 완료된 실행에서만 읽고 실행별 query cache에 둔다. */
export const useBacktestAccountReport = (runId: string | null, enabled: boolean) =>
  useQuery({
    queryKey: ["backtest", runId, "account-report"],
    retry: false,
    refetchOnReconnect: false,
    queryFn: () => strategyWorkbenchApi.backtestAccountReport(runId ?? ""),
    enabled: runId !== null && enabled,
    staleTime: Number.POSITIVE_INFINITY,
  });

/**
 * 같은 기간 코스피·코스닥 참고선과 그 지표. 완료 결과와 원장 지수가 바뀌지 않으므로 다시 읽지 않는다.
 * 곡선·지표는 backend 가 결과의 세션 달력과 Metric Registry 로 만든 값을 그대로 쓴다.
 */
export const useBacktestMarketReference = (runId: string | null, enabled: boolean) =>
  useQuery({
    queryKey: ["backtest", runId, "market-reference"],
    retry: false,
    refetchOnReconnect: false,
    queryFn: () => strategyWorkbenchApi.backtestMarketReference(runId ?? ""),
    enabled: runId !== null && enabled,
    staleTime: Number.POSITIVE_INFINITY,
  });

/**
 * 완료 결과의 보유·매매 투영. 결과 파일은 완료 뒤 바뀌지 않으므로 다시 읽지 않는다. 세션·종목 조회는 화면이
 * 고른 것 하나씩만 읽는다 — 매매한 세션 전부의 보유를 한 번에 받지 않는다.
 */
const holdingsQueryOptions = { retry: false, refetchOnReconnect: false, staleTime: Number.POSITIVE_INFINITY } as const;

export const useBacktestHoldings = (runId: string, enabled: boolean) =>
  useQuery({
    queryKey: ["backtest", runId, "holdings"],
    queryFn: () => strategyWorkbenchApi.getBacktestHoldings(runId),
    enabled,
    ...holdingsQueryOptions,
  });

export const useBacktestSessionHoldings = (runId: string, session: string | null) =>
  useQuery({
    queryKey: ["backtest", runId, "holdings", "session", session],
    queryFn:
      session === null
        ? skipToken
        : ({ signal }) =>
            strategyWorkbenchApi.getBacktestSessionHoldings(runId, session, signal),
    // 다른 날을 고르는 동안 직전 날의 표를 두어 표 높이가 출렁이지 않게 한다. 날짜를 빠르게 넘기면
    // 밀려난 날의 요청은 끊는다.
    placeholderData: keepPreviousData,
    ...holdingsQueryOptions,
  });

export const useBacktestSecurityTrades = (runId: string, securityId: string | null) =>
  useQuery({
    queryKey: ["backtest", runId, "holdings", "security", securityId],
    queryFn:
      securityId === null
        ? skipToken
        : ({ signal }) =>
            strategyWorkbenchApi.getBacktestSecurityTrades(runId, securityId, signal),
    placeholderData: keepPreviousData,
    ...holdingsQueryOptions,
  });

/** 원본 결과와 다른 조회 시점의 원장 값이다. 자동 재조회 없이 명시한 때만 새 근거를 읽는다. */
export const useBacktestValidationReport = (runId: string | null, enabled: boolean) => {
  const query = useQuery({
    queryKey: ["backtest", runId, "validation-report"],
    queryFn: () => strategyWorkbenchApi.getBacktestValidationReport(runId ?? ""),
    enabled: runId !== null && enabled,
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
    retryOnMount: false,
    refetchOnMount: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  return {
    ...query,
    refresh: () => {
      if (query.error instanceof ApiRequestError && query.error.status === 410) return;
      return query.refetch();
    },
  };
};

export const useCancelBacktest = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (runId: string) => strategyWorkbenchApi.cancelBacktest(runId),
    onSuccess: async (state, runId) => {
      queryClient.setQueryData(["backtest", runId, "status"], state);
      await retireBacktestHistoryQueries(queryClient);
    },
  });
};
