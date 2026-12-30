import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { researchNoteKey, researchNoteQuery } from "../../../entities/strategy";
import {
  strategyWorkbenchApi,
  type ResearchNoteBody,
  type ResearchNoteUpdateRequest,
  type RevisionVerdict,
} from "../../../shared/api";

/**
 * 전략의 연구 기록(결론 · 앱 밖 탐색 횟수 · 버전 판정) 읽기와 고치기. 저장 응답이 기록 전체라 그대로
 * 캐시에 넣는다. 결론과 횟수는 한 요청이 통째로 바꾸므로, 한쪽만 고칠 때는 다른 쪽의 지금 값을 함께 보낸다.
 */
export const useResearchNote = (strategyId: string) => {
  const queryClient = useQueryClient();
  const note = useQuery(researchNoteQuery(strategyId));
  const store = (saved: ResearchNoteBody) =>
    queryClient.setQueryData(researchNoteKey(strategyId), saved);
  const update = useMutation({
    mutationFn: (patch: Partial<ResearchNoteUpdateRequest>) =>
      strategyWorkbenchApi.updateResearchNote(strategyId, {
        conclusion: note.data?.conclusion ?? null,
        outside_trials: note.data?.outside_trials ?? null,
        ...patch,
      }),
    onSuccess: store,
  });
  const verdict = useMutation({
    mutationFn: (input: { revision: number; verdict: RevisionVerdict | null }) =>
      strategyWorkbenchApi.setRevisionVerdict(strategyId, input.revision, input.verdict),
    onSuccess: store,
  });
  return { note, update, verdict };
};
