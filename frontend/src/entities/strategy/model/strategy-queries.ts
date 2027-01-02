import { queryOptions, type QueryClient } from "@tanstack/react-query";

import { strategyWorkbenchApi } from "../../../shared/api";

export const strategiesKey = () => ["strategies"] as const;

/**
 * Every successful strategy save changes list membership or its latest-revision projection.
 * Cancel before removal so an older in-flight page cannot restore stale list state later.
 */
export const retireStrategyListQueries = async (
  queryClient: QueryClient,
): Promise<void> => {
  await queryClient.cancelQueries({ queryKey: strategiesKey() });
  queryClient.removeQueries({ queryKey: strategiesKey() });
};

export const strategiesQuery = (
  page: { offset?: number; limit?: number } = {},
) =>
  queryOptions({
    queryKey: [...strategiesKey(), page.offset ?? 0, page.limit ?? 50],
    queryFn: () => strategyWorkbenchApi.listStrategies(page),
  });

/**
 * 전략의 최신 리비전. 이름을 바꾸면 새 리비전이 생기므로 캐시를 고정하지 않고 쓸 때 다시 읽는다 —
 * 백테스트 이력이 지난 실행에도 지금 이름을 보인다.
 */
export const strategyLatestQuery = (strategyId: string) =>
  queryOptions({
    queryKey: ["strategy", strategyId, "latest"],
    queryFn: ({ signal }) =>
      strategyWorkbenchApi.getStrategy(strategyId, signal),
  });

/** A saved revision's exact document is immutable, so it never goes stale once loaded. */
export const strategyDocumentQuery = (strategyId: string, revision: number) =>
  queryOptions({
    queryKey: ["strategy", strategyId, "document", revision],
    queryFn: () =>
      strategyWorkbenchApi.getStrategyDocument(strategyId, revision),
    staleTime: Number.POSITIVE_INFINITY,
  });

/** The runtime schema changes only with a deploy; the server also answers 304 on its ETag. */
export const strategySchemaQuery = () =>
  queryOptions({
    queryKey: ["strategy", "document-schema"],
    queryFn: () => strategyWorkbenchApi.getStrategyDocumentSchema(),
    staleTime: 5 * 60_000,
  });

/**
 * 연산자 카탈로그(P1-03). 배포로만 바뀌고 서버가 `catalog_hash`를 ETag로 답하므로 스키마와 같은
 * staleTime을 쓴다. 팔레트·노드 라벨이 읽는 유일한 연산자 목록이다(spec D8).
 */
export const strategyOperatorsQuery = () =>
  queryOptions({
    queryKey: ["strategy", "operator-catalog"],
    queryFn: () => strategyWorkbenchApi.getStrategyOperatorCatalog(),
    staleTime: 5 * 60_000,
  });

/** 조건 틀 카탈로그. 연산자 카탈로그처럼 배포로만 바뀌고 `catalog_hash` 가 ETag 다. */
export const conditionTemplatesQuery = () =>
  queryOptions({
    queryKey: ["strategy", "condition-templates"],
    queryFn: () => strategyWorkbenchApi.getConditionTemplateCatalog(),
    staleTime: 5 * 60_000,
  });

/** Field contract plus the catalog versions it was built against. */
export const strategyContractQuery = () =>
  queryOptions({
    queryKey: ["strategy", "document-contract"],
    queryFn: () => strategyWorkbenchApi.getStrategyDocumentContract(),
    staleTime: 5 * 60_000,
  });

/** Two stored revisions never change, so their diff is immutable too. */
export const strategyDiffQuery = (
  strategyId: string,
  base: number,
  target: number,
) =>
  queryOptions({
    queryKey: ["strategy", strategyId, "diff", base, target],
    queryFn: () =>
      strategyWorkbenchApi.diffStrategyRevisions(strategyId, base, target),
    staleTime: Number.POSITIVE_INFINITY,
  });

/**
 * 저장 리비전의 조건 분해(팩터마다 조건 노드와 구조 지문). 리비전은 바뀌지 않으므로 한 번 읽으면 끝이다.
 * 문서를 읽어 그 spec 을 설명 경로에 보낸다 — 분해 규칙은 backend 가 소유한다.
 */
export const strategyConditionsQuery = (strategyId: string, revision: number) =>
  queryOptions({
    queryKey: ["strategy", strategyId, "conditions", revision],
    queryFn: async ({ signal }) => {
      const document = await strategyWorkbenchApi.getStrategyDocument(strategyId, revision);
      const explanation = await strategyWorkbenchApi.explainStrategy(document.spec, signal);
      return { spec: document.spec, conditions: explanation.factor_conditions ?? [] };
    },
    staleTime: Number.POSITIVE_INFINITY,
  });

/** 전략의 연구 기록(결론 · 앱 밖 탐색 횟수 · 버전 판정). */
export const researchNoteKey = (strategyId: string) =>
  ["strategy", strategyId, "research-note"] as const;

export const researchNoteQuery = (strategyId: string) =>
  queryOptions({
    queryKey: researchNoteKey(strategyId),
    queryFn: ({ signal }) => strategyWorkbenchApi.getResearchNote(strategyId, signal),
  });

export const strategyRevisionsKey = (strategyId: string) =>
  ["strategy", strategyId, "revisions"] as const;

/** The history grows with every save: refetched when used, invalidated by a successful save. */
export const strategyRevisionsQuery = (
  strategyId: string,
  page: { offset?: number; limit?: number } = {},
) =>
  queryOptions({
    queryKey: [
      ...strategyRevisionsKey(strategyId),
      page.offset ?? 0,
      page.limit ?? 50,
    ],
    queryFn: () => strategyWorkbenchApi.listStrategyRevisions(strategyId, page),
  });
