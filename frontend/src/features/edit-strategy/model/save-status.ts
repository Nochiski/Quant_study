import { t } from "../../../shared/config";
import {
  currentCompileOutcome,
  currentParseOutcome,
  isDocumentSettled,
  type DocumentState,
} from "./document-state";
import type { SaveStatus } from "./use-save-document";

/**
 * One line for the top bar. Text-derived facts (empty, dirty) win over the last save outcome so
 * "방금 저장됨" disappears as soon as the user types again; a failure stays visible until the
 * next attempt because the draft is still unsaved.
 */
export const saveStatusText = (
  state: DocumentState,
  status: SaveStatus,
): string => {
  if (status.kind === "saving") return t("save.saving");
  if (status.kind === "conflict") {
    return status.detail
      ? `${t("save.conflict")} (${status.detail})`
      : t("save.conflict");
  }
  if (status.kind === "invalid") {
    return status.detail
      ? `${t("save.invalid")}: ${status.detail}`
      : t("save.invalid");
  }
  if (status.kind === "failed") return t("save.failed");
  if (state.source.trim().length === 0) return t("save.empty");
  if (state.dirty && state.parse?.status === "rejected")
    return t("save.blocked.syntax");
  if (
    state.dirty &&
    currentCompileOutcome(state)?.diagnostics.some(
      (diagnostic) => diagnostic.severity === "error",
    )
  )
    return t("save.blocked.invalid");
  if (state.dirty) return t("save.unsaved");
  if (status.kind === "saved") return t("ide.savedJustNow");
  if (state.baseRevision !== null) {
    return `${t("save.savedRevision")} v${state.baseRevision}`;
  }
  return t("page.newStrategy.draft");
};

export const saveStatusTone = (
  state: DocumentState,
  status: SaveStatus,
): "ok" | "warn" | "error" => {
  if (
    status.kind === "conflict" ||
    status.kind === "invalid" ||
    status.kind === "failed"
  )
    return "error";
  if (state.dirty && state.parse?.status === "rejected") return "error";
  if (
    state.dirty &&
    currentCompileOutcome(state)?.diagnostics.some(
      (diagnostic) => diagnostic.severity === "error",
    )
  )
    return "error";
  if (state.dirty) return "warn";
  return "ok";
};

/** 짧은 저장 안내도 상태 소유자가 해석한다. 오류색만으로 저장 요청 실패를 단정하지 않는다. */
export const saveStatusSummary = (
  state: DocumentState,
  status: SaveStatus,
): string | null => {
  if (status.kind === "conflict") return t("save.summary.conflict");
  if (status.kind === "invalid") return t("save.summary.invalid");
  if (status.kind === "failed") return t("save.summary.failed");
  if (status.kind === "saving" || state.source.trim().length === 0) return null;
  if (state.dirty && currentParseOutcome(state)?.status === "rejected")
    return t("save.summary.syntax");
  if (
    state.dirty &&
    currentCompileOutcome(state)?.diagnostics.some(
      (diagnostic) => diagnostic.severity === "error",
    )
  )
    return t("save.summary.validation");
  return null;
};

export type SaveBlockedReason =
  | "saving"
  | "empty"
  | "syntax"
  | "invalid"
  | "checking"
  | "untouched"
  | "unchanged"
  | "unknown";

/** 저장할 수 없는 문서가 왜 막혔는지 판정한다(US-DM-13). 고칠 수 있는 오류를 변경 없음보다 먼저 말한다. */
export const saveBlockedReason = (
  state: DocumentState,
  status: SaveStatus,
): SaveBlockedReason => {
  if (status.kind === "saving") return "saving";
  if (state.source.trim().length === 0) return "empty";
  if (currentParseOutcome(state)?.status === "rejected") return "syntax";
  if (
    currentCompileOutcome(state)?.diagnostics.some(
      (diagnostic) => diagnostic.severity === "error",
    )
  )
    return "invalid";
  if (!isDocumentSettled(state)) return "checking";
  if (!state.dirty)
    return state.baseRevision === null ? "untouched" : "unchanged";
  return "unknown";
};

/** 사용자가 고쳐야 풀리는 이유만 주의 색으로 보인다. 기다리면 풀리거나 저장할 것이 없는 상태는 중립이다. */
export const saveBlockedTone = (reason: SaveBlockedReason): "warn" | "neutral" =>
  reason === "empty" ||
  reason === "syntax" ||
  reason === "invalid" ||
  reason === "unknown"
    ? "warn"
    : "neutral";
