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
 * 캐시에 넣고, 끝나면 서버 값을 다시 읽는다. 결론과 횟수는 한 요청이 통째로 바꾸므로, 한쪽만 고칠 때는 다른 쪽의 지금 값을 함께 보낸다.
 */
export const useResearchNote = (strategyId: string) => {
  const queryClient = useQueryClient();
  const note = useQuery(researchNoteQuery(strategyId));
  const store = (saved: ResearchNoteBody) =>
    queryClient.setQueryData(researchNoteKey(strategyId), saved);
  // 결론 · 판정 저장의 응답이 순서를 바꿔 도착하면 늦은 응답이 캐시를 옛 값으로 되돌린다. 저장이 끝날 때마다
  // 서버 값을 다시 읽어, 다음 저장이 낡은 칸을 함께 보내 서버 값을 덮지 않게 한다.
  const reload = () => queryClient.invalidateQueries({ queryKey: researchNoteKey(strategyId) });
  const update = useMutation({
    mutationFn: (patch: Partial<ResearchNoteUpdateRequest>) =>
      strategyWorkbenchApi.updateResearchNote(strategyId, {
        conclusion: note.data?.conclusion ?? null,
        outside_trials: note.data?.outside_trials ?? null,
        ...patch,
      }),
    onSuccess: store,
    onSettled: reload,
  });
  const verdict = useMutation({
    mutationFn: (input: { revision: number; verdict: RevisionVerdict | null }) =>
      strategyWorkbenchApi.setRevisionVerdict(strategyId, input.revision, input.verdict),
    onSuccess: store,
    onSettled: reload,
  });
  return { note, update, verdict };
};
