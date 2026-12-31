import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiRequestError, strategyWorkbenchApi } from "../../../shared/api";
import { t, tOptional } from "../../../shared/config";

export const OUTSIDE_ROWS_PAGE_SIZE = 50;
/** 한 번에 겹쳐 보는 곡선 수. backend 가 받는 상한과 같고, 넘으면 backend 가 거절한다. */
export const OUTSIDE_CURVES_MAX = 8;

const outsideResearchKey = (strategyId: string) =>
  ["strategy", strategyId, "outside-research"] as const;

export type OutsideRowsPage = { offset: number; sortBy: string | null; descending: boolean };

/** 가져오기 거절의 번역 문장(`history.outside.error.<code>`). 코드가 없거나 번역이 없으면 일반 문장이다. */
export const outsideResearchErrorMessage = (error: unknown): string =>
  (error instanceof ApiRequestError && error.code
    ? tOptional(`history.outside.error.${error.code}`)
    : null) ?? t("history.outside.error.general");

/** 전략에 붙인 앱 밖 연구 파일의 목록 · 가져오기 · 지우기. 표 모양과 크기 판정은 backend 가 한다. */
export const useOutsideResearch = (strategyId: string) => {
  const queryClient = useQueryClient();
  const reload = () => queryClient.invalidateQueries({ queryKey: outsideResearchKey(strategyId) });
  const listing = useQuery({
    queryKey: [...outsideResearchKey(strategyId), "files"],
    queryFn: ({ signal }) => strategyWorkbenchApi.listOutsideResearch(strategyId, signal),
  });
  const importFile = useMutation({
    mutationFn: async (file: File) =>
      strategyWorkbenchApi.importOutsideResearch(strategyId, {
        name: file.name,
        content: await file.text(),
      }),
    onSettled: reload,
  });
  const remove = useMutation({
    mutationFn: (fileId: string) => strategyWorkbenchApi.deleteOutsideResearch(strategyId, fileId),
    onSettled: reload,
  });
  return { listing, importFile, remove };
};

/** 파일의 한 쪽. 가리기와 쪽 나눔은 backend 가 하고, 쪽을 넘기는 동안 앞 쪽을 그대로 둔다. */
export const useOutsideResearchRows = (
  strategyId: string,
  fileId: string,
  page: OutsideRowsPage,
) =>
  useQuery({
    queryKey: [
      ...outsideResearchKey(strategyId),
      "rows",
      fileId,
      page.offset,
      page.sortBy,
      page.descending,
    ],
    queryFn: ({ signal }) =>
      strategyWorkbenchApi.getOutsideResearchRows(
        strategyId,
        fileId,
        { ...page, limit: OUTSIDE_ROWS_PAGE_SIZE },
        signal,
      ),
    placeholderData: keepPreviousData,
  });

/** 곡선 파일에서 고른 열. 고른 열이 없으면 묻지 않는다. */
export const useOutsideResearchCurves = (
  strategyId: string,
  fileId: string,
  columns: readonly string[],
) =>
  useQuery({
    queryKey: [...outsideResearchKey(strategyId), "curves", fileId, [...columns]],
    queryFn: ({ signal }) =>
      strategyWorkbenchApi.getOutsideResearchCurves(strategyId, fileId, columns, signal),
    enabled: columns.length > 0,
    placeholderData: keepPreviousData,
  });
