import { useState } from "react";

import { t } from "../../../shared/config";
import {
  conditionTransaction,
  type ConditionFailure,
  type ConditionOperation,
} from "./condition-list";
import type { JsonSchema } from "./schema-navigator";
import { NO_FOCUS } from "./use-field-editing";
import type { SourceTransactions } from "./use-source-transactions";

type Failure = {
  tree: unknown;
  factorPointer: string;
  reason: ConditionFailure;
};

/**
 * 조건 목록 편집을 원문에 반영한다. 실패 사유는 그 문서(tree)에서만 보인다 — 문서가 바뀌면 옛 사유가
 * 남지 않는다.
 */
export const useConditionCommit = ({
  tree,
  schema,
  factorPointer,
  transactions,
  owner,
  busy,
  onApplied,
}: {
  tree: unknown;
  schema: JsonSchema;
  factorPointer: string;
  transactions: SourceTransactions;
  owner: string;
  busy: boolean;
  onApplied: () => void;
}) => {
  const [failure, setFailure] = useState<Failure | null>(null);
  const commit = (operation: ConditionOperation) => {
    if (busy) return;
    const result = conditionTransaction(tree, schema, factorPointer, operation);
    if ("error" in result) {
      setFailure({ tree, factorPointer, reason: result.error });
      return;
    }
    if (
      transactions.apply(
        result.ops,
        t("recipe.conditions.edit"),
        owner,
        NO_FOCUS,
      )
    ) {
      setFailure(null);
      onApplied();
    }
  };
  const shown =
    failure !== null &&
    failure.tree === tree &&
    failure.factorPointer === factorPointer
      ? failure.reason
      : null;
  return { commit, failure: shown };
};
