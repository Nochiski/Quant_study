import { failureReason } from "../../../shared/api";
import type { ReactNode } from "react";

import { backtestStartRejectionMessage } from "../../../entities/backtest";
import { t } from "../../../shared/config";
import { Badge, Button, FailureNotice, Tooltip } from "../../../shared/ui";
import type { BacktestSourceDecision } from "../model/backtest-source";
import { type DocumentState } from "../model/document-state";
import type { RunBacktestStatus } from "../model/use-run-backtest";
import "./document-toolbar.css";

type DocumentToolbarProps = {
  state: DocumentState;
  onValidate: () => void;
  canValidate: boolean;
  validating: boolean;
  onSave: () => void;
  canSave: boolean;
  saving: boolean;
  onRun: () => void;
  canRun: boolean;
  runBlockedReason?: string;
  runSettings?: ReactNode;
  /** 저장 전 확인 줄(바꾼 것 · 변경 메모). 버튼 줄 아래에 둔다. */
  saveNote?: ReactNode;
  /** 거절이 가리킨 요청 본문의 칸(점 경로) → 실행 설정 칸 이름. 모르면 null. */
  runFieldLabel?: (field: string) => string | null;
  decision: BacktestSourceDecision;
  runStatus: RunBacktestStatus;
};

const decisionLabel = (decision: BacktestSourceDecision): string => {
  switch (decision.kind) {
    case "saved_revision":
      return t("toolbar.run.savedRevision").replace(
        "{revision}",
        String(decision.reference.revision),
      );
    case "inline_draft":
      return t("toolbar.run.inlineDraft");
    case "blocked":
      return t(`toolbar.run.blocked.${decision.reason}`);
  }
};

/**
 * Editor header actions and identity line (WORKFLOW P3-05): schema version, source hash,
 * backend canonical spec hash (never a frontend-computed one), then Validate · Save · Backtest.
 * Save and Backtest are disabled while the document is invalid or its compile result is stale.
 */
export const DocumentToolbar = ({
  state,
  onValidate,
  canValidate,
  validating,
  onSave,
  canSave,
  saving,
  onRun,
  canRun,
  runBlockedReason,
  runSettings,
  saveNote,
  runFieldLabel,
  decision,
  runStatus,
}: DocumentToolbarProps) => {
  const runBlocked = !canRun || runStatus.kind === "starting";
  return (
    <div className="doc-toolbar">
      <dl className="doc-toolbar__identity">
        <div>
          <dt>{t("toolbar.dirty")}</dt>
          <dd>
            <Badge tone={state.dirty ? "warn" : "neutral"}>
              {state.dirty ? t("toolbar.dirty.yes") : t("toolbar.dirty.no")}
            </Badge>
          </dd>
        </div>
      </dl>
      <div className="doc-toolbar__actions">
        <Button
          size="small"
          onClick={onValidate}
          disabled={!canValidate}
          aria-busy={validating || undefined}
          aria-keyshortcuts="Control+Enter Meta+Enter"
        >
          {t("toolbar.validate")}
        </Button>
        <Button
          size="small"
          tone="primary"
          onClick={onSave}
          disabled={!canSave}
          aria-busy={saving || undefined}
          aria-keyshortcuts="Control+S Meta+S"
        >
          {t("toolbar.saveRevision")}
        </Button>
        <Tooltip content={runBlockedReason ?? decisionLabel(decision)}>
          <Button
            size="small"
            onClick={runBlocked ? undefined : onRun}
            aria-disabled={runBlocked || undefined}
            aria-busy={runStatus.kind === "starting" || undefined}
            aria-keyshortcuts="Control+Shift+Enter Meta+Shift+Enter"
          >
            {runStatus.kind === "accepted"
              ? t("toolbar.run.open")
              : t("toolbar.backtest")}
          </Button>
        </Tooltip>
        <div className="doc-toolbar__settings">{runSettings}</div>
        {runStatus.kind === "accepted" ? (
          <span className="doc-toolbar__run-status" role="status">
            {t("toolbar.run.accepted").replace("{runId}", runStatus.runId)}
          </span>
        ) : null}
      </div>
      {saveNote}
      {runStatus.kind === "failed" ? (
        // 줄은 버튼 줄 아래에 따로 두어 긴 문장이 버튼 폭을 빼앗지 않게 한다(#260).
        <FailureNotice
          className="doc-toolbar__error"
          title={t("toolbar.run.failed")}
          message={backtestStartRejectionMessage(runStatus.error, runFieldLabel)}
          reason={failureReason(runStatus.error)}
        />
      ) : null}
    </div>
  );
};
