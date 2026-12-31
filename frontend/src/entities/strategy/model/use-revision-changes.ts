import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import { summarizeChanges, type ChangeItem } from "./change-summary";
import type { ExpressionNames } from "./node-expression";
import { strategyConditionsQuery, strategyDiffQuery } from "./strategy-queries";

export type RevisionChanges =
  | { status: "loading" }
  | { status: "error" }
  | { status: "ready"; items: ChangeItem[] };

/**
 * 두 저장 리비전 사이에 「바꾼 것」. 차이는 backend 의미 diff, 조건 단위는 backend 조건 분해에서 읽고
 * 여기서는 문장으로 옮기기만 한다. `base` 가 없으면(첫 버전) 조회하지 않는다.
 */
export const useRevisionChanges = (
  strategyId: string,
  base: number | null,
  target: number,
  names: ExpressionNames,
): RevisionChanges | null => {
  const enabled = base !== null;
  const diff = useQuery({ ...strategyDiffQuery(strategyId, base ?? target, target), enabled });
  const before = useQuery({ ...strategyConditionsQuery(strategyId, base ?? target), enabled });
  const after = useQuery({ ...strategyConditionsQuery(strategyId, target), enabled });
  return useMemo(() => {
    if (!enabled) return null;
    if (diff.isError || before.isError || after.isError) return { status: "error" };
    if (!diff.data || !before.data || !after.data) return { status: "loading" };
    return {
      status: "ready",
      items: summarizeChanges(diff.data.changes, {
        base: before.data.spec,
        target: after.data.spec,
        conditions: { base: before.data.conditions, target: after.data.conditions },
        names,
      }),
    };
  }, [enabled, diff.data, diff.isError, before.data, before.isError, after.data, after.isError, names]);
};
