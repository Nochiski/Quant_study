import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";

import {
  strategyWorkbenchApi,
  type EquityCatalogQuery,
  type ResearchCatalog,
} from "../../../shared/api";

export const datasetKeys = {
  all: ["dataset"] as const,
  catalogs: () => [...datasetKeys.all, "catalog"] as const,
  catalog: (query: EquityCatalogQuery) =>
    [...datasetKeys.catalogs(), query] as const,
  universes: () => [...datasetKeys.all, "universes"] as const,
};

export const useDatasetCatalog = (query: EquityCatalogQuery) =>
  useQuery({
    queryKey: datasetKeys.catalog(query),
    queryFn: () => strategyWorkbenchApi.getEquityCatalog(query),
    staleTime: 60_000,
  });

/** 한 쪽의 최대 크기(backend `MAX_PAGE_SIZE`). */
const LARGEST_PAGE = 100;

const everyField = async (): Promise<ResearchCatalog> => {
  const first = await strategyWorkbenchApi.getEquityCatalog({
    page_size: LARGEST_PAGE,
  });
  const rest = await Promise.all(
    Array.from({ length: first.page_count - 1 }, (_, index) =>
      strategyWorkbenchApi.getEquityCatalog({
        page_size: LARGEST_PAGE,
        page: index + 2,
      }),
    ),
  );
  const changed = rest.find(
    (page) => page.snapshot.snapshot_id !== first.snapshot.snapshot_id,
  );
  if (changed !== undefined)
    throw new Error(
      `필드 카탈로그를 받는 사이 데이터 판이 바뀌었다 — first=${first.snapshot.snapshot_id} ` +
        `page=${changed.page} snapshot=${changed.snapshot.snapshot_id}`,
    );
  const fields = [first, ...rest].flatMap((page) => page.fields);
  return { ...first, fields, page: 1, page_count: 1, page_size: fields.length };
};

/**
 * 편집기(필드 고르기 · 완성 · 계약 검사기)가 읽는 필드 카탈로그 전부. 필드가 한 쪽보다 많으면(매크로
 * 계열을 연 실데이터, N-111) 나머지 쪽도 받아 한 목록으로 잇는다 — 첫 쪽만 쓰면 뒤 필드가 조용히
 * 고를 수 없게 된다. 쪽 사이에 데이터 판이 바뀌면 섞지 않고 실패한다.
 */
export const useEveryDatasetField = () =>
  useQuery({
    queryKey: [...datasetKeys.catalogs(), "every"] as const,
    queryFn: everyField,
    staleTime: 60_000,
  });

/**
 * 연결된 시장 데이터가 실행에 쓸 수 있는 유니버스(id·표시명·설명). 선택지의 owner 는 backend 어댑터이고
 * 화면은 그대로 드롭다운으로 보인다. 어댑터 연결이 바뀌는 건 서버 재시작뿐이라 오래 신선하다고 본다.
 * 실패하면 화면은 id 직접 입력으로 돌아가므로 재시도로 오래 붙잡지 않는다.
 */
export const useEquityUniverses = () =>
  useQuery({
    queryKey: datasetKeys.universes(),
    queryFn: () => strategyWorkbenchApi.listEquityUniverses(),
    staleTime: 5 * 60_000,
    retry: false,
  });

/**
 * 필드 id → 화면 이름. 카탈로그를 아직 못 받았거나 모르는 필드면 null 이고 부르는 쪽이 id 를 보인다.
 * 식 읽기 · 바꾼 것 문장이 쓴다.
 */
export const useFieldNames = (): ((fieldId: string) => string | null) => {
  const fields = useEveryDatasetField().data?.fields;
  return useMemo(() => {
    const labels = new Map((fields ?? []).map((field) => [field.field_id, field.label]));
    return (fieldId: string) => labels.get(fieldId) ?? null;
  }, [fields]);
};
