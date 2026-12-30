import { useQuery } from "@tanstack/react-query";
import { useId, useMemo } from "react";

import {
  ChangeList,
  strategyDocumentQuery,
  summarizeChanges,
  type ExpressionNames,
  type RevisionChanges,
} from "../../../entities/strategy";
import { t, tFill } from "../../../shared/config";
import { Button } from "../../../shared/ui";
import { currentSpec, type DocumentState } from "../model/document-state";
import { useDraftSemanticDiff } from "../model/use-draft-semantic-diff";
import "./save-note.css";

const NOTE_MAX_LENGTH = 200;

type SaveNoteProps = {
  state: DocumentState;
  names: ExpressionNames;
  note: string;
  onNote: (note: string) => void;
  onSaveAndRun: () => void;
  canSave: boolean;
};

/**
 * 저장 전 확인 줄: 저장본과 달라진 것(자동) · 변경 메모(선택) · 「저장하고 백테스트」. 고친 문서가 저장본
 * 위에 있을 때만 보인다. 차이는 backend 의미 diff 이고 여기서는 문장으로 옮기기만 한다.
 */
export const SaveNote = ({ state, names, note, onNote, onSaveAndRun, canSave }: SaveNoteProps) => {
  const noteId = useId();
  const visible = state.dirty && state.strategyId !== null && state.baseRevision !== null;
  const diff = useDraftSemanticDiff(state, visible);
  const base = useQuery({
    ...strategyDocumentQuery(state.strategyId ?? "", state.baseRevision ?? 1),
    enabled: visible,
  });
  const target = currentSpec(state);
  const changes = useMemo<RevisionChanges>(() => {
    if (diff.status === "unavailable" || diff.status === "incoherent" || base.isError)
      return { status: "error" };
    if (diff.status !== "ready" || base.data === undefined || target === null)
      return { status: "loading" };
    return {
      status: "ready",
      items: summarizeChanges(diff.changes, {
        base: base.data.spec,
        target,
        conditions: null,
        names,
      }),
    };
  }, [base.data, base.isError, diff, names, target]);
  if (!visible) return null;
  return (
    <div className="save-note">
      <details className="ui-disclosure save-note__changes">
        <summary>
          {changes.status === "ready"
            ? tFill("toolbar.saveNote.changes", { count: changes.items.length })
            : t("toolbar.saveNote.changesPending")}
        </summary>
        <ChangeList changes={changes} />
      </details>
      <label className="sr-only" htmlFor={noteId}>
        {t("toolbar.saveNote.label")}
      </label>
      <input
        className="ui-input save-note__input"
        id={noteId}
        type="text"
        maxLength={NOTE_MAX_LENGTH}
        value={note}
        placeholder={t("toolbar.saveNote.placeholder")}
        title={t("toolbar.saveNote.hint")}
        onChange={(event) => onNote(event.target.value)}
      />
      <Button size="small" onClick={onSaveAndRun} disabled={!canSave}>
        {t("toolbar.saveNote.saveAndRun")}
      </Button>
    </div>
  );
};
