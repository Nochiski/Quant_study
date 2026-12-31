import { useId, useState, type FormEvent } from "react";

import { t, tFill } from "../../../shared/config";
import { Button } from "../../../shared/ui";

const CONCLUSION_MAX_LENGTH = 300;

type SaveState = { isPending: boolean; isError: boolean };

type ConclusionProps = {
  conclusion: string | null;
  saving: SaveState;
  onSave: (conclusion: string | null, done: () => void) => void;
};

/** 결론 칸: 읽기와 고치기. 비워 저장하면 결론을 지운다. */
export const Conclusion = ({ conclusion, saving, onSave }: ConclusionProps) => {
  const fieldId = useId();
  const [draft, setDraft] = useState<string | null>(null);
  if (draft === null)
    return (
      <div className="strategy-session__conclusion">
        <h2>{t("history.session.conclusion")}</h2>
        <p className={conclusion ? undefined : "strategy-session__empty"}>
          {conclusion || t("history.session.conclusionEmpty")}
        </p>
        <Button tone="ghost" size="small" onClick={() => setDraft(conclusion ?? "")}>
          {conclusion ? t("history.session.conclusionEdit") : t("history.session.conclusionAdd")}
        </Button>
      </div>
    );
  const submit = (event: FormEvent) => {
    event.preventDefault();
    onSave(draft.trim() === "" ? null : draft.trim(), () => setDraft(null));
  };
  return (
    <form className="strategy-session__conclusion" onSubmit={submit}>
      <h2>{t("history.session.conclusion")}</h2>
      <label htmlFor={fieldId}>{t("history.session.conclusionLabel")}</label>
      <textarea
        className="ui-input"
        id={fieldId}
        rows={3}
        maxLength={CONCLUSION_MAX_LENGTH}
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
      />
      {saving.isError ? <p role="alert">{t("history.session.noteError")}</p> : null}
      <span className="data-list-page__actions">
        <Button type="submit" size="small" disabled={saving.isPending}>
          {t("history.session.noteSave")}
        </Button>
        <Button tone="ghost" size="small" onClick={() => setDraft(null)}>
          {t("history.session.noteCancel")}
        </Button>
      </span>
    </form>
  );
};

type OutsideTrialsProps = {
  count: number | null;
  saving: SaveState;
  onSave: (count: number | null, done: () => void) => void;
};

/**
 * 앱 밖에서 해 본 조합 수. 적어 둔 수가 있으면 시도 수에 들지 않는다는 경고를 보인다 — 시도 원장과 DSR
 * 계산은 바꾸지 않고 알리기만 한다.
 */
export const OutsideTrials = ({ count, saving, onSave }: OutsideTrialsProps) => {
  const fieldId = useId();
  const [draft, setDraft] = useState<string | null>(null);
  if (draft === null)
    return (
      <div className="strategy-session__outside">
        {count !== null && count > 0 ? (
          <p className="strategy-session__warning" role="note">
            {tFill("history.session.outsideTrialsWarning", {
              count: count.toLocaleString("ko-KR"),
            })}
          </p>
        ) : null}
        <Button tone="ghost" size="small" onClick={() => setDraft(count === null ? "" : String(count))}>
          {count !== null && count > 0
            ? t("history.session.outsideTrialsEdit")
            : t("history.session.outsideTrialsAdd")}
        </Button>
      </div>
    );
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const value = draft.trim() === "" ? null : Number(draft);
    onSave(value, () => setDraft(null));
  };
  return (
    <form className="strategy-session__outside" onSubmit={submit}>
      <label htmlFor={fieldId}>{t("history.session.outsideTrials")}</label>
      <input
        className="ui-input"
        id={fieldId}
        type="number"
        inputMode="numeric"
        min={0}
        step={1}
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
      />
      {saving.isError ? <p role="alert">{t("history.session.noteError")}</p> : null}
      <span className="data-list-page__actions">
        <Button type="submit" size="small" disabled={saving.isPending}>
          {t("history.session.noteSave")}
        </Button>
        <Button tone="ghost" size="small" onClick={() => setDraft(null)}>
          {t("history.session.noteCancel")}
        </Button>
      </span>
    </form>
  );
};
