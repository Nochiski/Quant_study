import { useId, type ReactNode, type Ref } from "react";

import { readNodeExpression } from "../../../entities/strategy";
import type { ConditionTemplate, FactorGraph } from "../../../shared/api";
import { t, tCode, tDescription, tFill, tName } from "../../../shared/config";
import { valueAtPointer } from "../../../shared/lib/yaml12";
import { Button } from "../../../shared/ui";
import type {
  ConditionFailure,
  ConditionItem,
  ConditionOperation,
  ConditionTemplatesState,
} from "../model/condition-list";

export const ConditionFailureNote = ({
  reason,
}: {
  reason: ConditionFailure | null;
}) =>
  reason === null ? null : (
    <p role="alert">{tCode(`recipe.conditions.error.${reason}`, reason)}</p>
  );

/** 넣을 수 있는 조건(조건 틀) 목록. 이름과 설명은 backend 가 준 키로 찾는다. */
export const ConditionTemplatePicker = ({
  heading,
  templates,
  disabled,
  onPick,
}: {
  heading: string;
  templates: ConditionTemplatesState;
  disabled: boolean;
  onPick: (template: ConditionTemplate) => void;
}) => {
  const headingId = useId();
  return (
    <section className="recipe__templates" aria-labelledby={headingId}>
      <h3 id={headingId}>{heading}</h3>
      {templates.status === "ready" && templates.templates.length === 0 ? (
        <p role="status">{t("recipe.conditions.templatesEmpty")}</p>
      ) : templates.status === "ready" ? (
        <ul>
          {templates.templates.map((template) => (
            <li key={template.template_id}>
              <Button disabled={disabled} onClick={() => onPick(template)}>
                {tName(template.description_key) ?? template.template_id}
              </Button>
              <span>{tDescription(template.description_key)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p role="status">
          {t(
            templates.status === "loading"
              ? "recipe.conditions.templatesLoading"
              : "recipe.conditions.templatesUnavailable",
          )}
        </p>
      )}
    </section>
  );
};

/**
 * 조건들의 곱인 팩터의 조건 목록. 조건마다 읽는 문장(문서에 적힌 모양 그대로)과 그 조건이 읽는 노드의 설정
 * 칸을 보이고, 조건을 더하고 지운다. 노드 설정 칸은 레시피 단계와 같은 편집기를 쓴다.
 */
export const ConditionListView = ({
  tree,
  factorPointer,
  conditions,
  templates,
  busy,
  failure,
  fieldLabel,
  nodeFields,
  selectedPointer,
  listRef,
  onSelectPointer,
  onCommit,
}: {
  tree: unknown;
  factorPointer: string;
  conditions: readonly ConditionItem[];
  templates: ConditionTemplatesState;
  busy: boolean;
  failure: ConditionFailure | null;
  fieldLabel: (fieldId: string) => string | null;
  /** 노드의 설정 칸 편집기. 설정 칸이 없는 노드는 null 이다. */
  nodeFields: (pointer: string) => ReactNode;
  selectedPointer?: string;
  /** 조건을 더하거나 지운 뒤 초점을 받을 자리. 누른 단추가 사라지므로 목록으로 옮긴다. */
  listRef: Ref<HTMLOListElement>;
  onSelectPointer: (pointer: string) => void;
  onCommit: (operation: ConditionOperation) => void;
}) => {
  // reason: 조건 목록으로 읽힌 그래프라 노드가 이름 있는 record 다. 문장은 종류를 견준 칸만 읽는다.
  const graph = valueAtPointer(tree, `${factorPointer}/graph`)
    .value as FactorGraph;
  // 칸 편집기는 입력 중인 글자를 들고 있다. 자리(pointer)가 아니라 노드 이름으로 묶어야 조건을 지운 뒤 당겨진
  // 옆 조건이 그 상태를 물려받지 않는다.
  const nodeIdAt = (pointer: string) =>
    String(valueAtPointer(tree, `${pointer}/node_id`).value);
  const names = { field: fieldLabel };
  const part = (pointer: string, shared: boolean) => {
    const fields = nodeFields(pointer);
    return fields === null ? null : (
      <div key={nodeIdAt(pointer)} className="recipe__condition-part">
        <h4>{readNodeExpression(graph, nodeIdAt(pointer), names)}</h4>
        {shared ? <p>{t("recipe.conditions.shared")}</p> : null}
        {fields}
      </div>
    );
  };
  return (
    <>
      <p>{t("recipe.conditions.intro")}</p>
      <ol
        ref={listRef}
        tabIndex={-1}
        className="recipe__steps"
        aria-label={t("recipe.conditions.title")}
      >
        {conditions.map((condition, index) => {
          const number = tFill("recipe.conditions.item", { number: index + 1 });
          // 같은 조건 노드를 두 번 곱한 그래프에서만 0 이 아니다.
          const repeat = conditions
            .slice(0, index)
            .filter((other) => other.nodeId === condition.nodeId).length;
          const text = readNodeExpression(
            graph,
            condition.predicateNodeId,
            names,
          );
          const current =
            selectedPointer !== undefined &&
            [condition.pointer, ...condition.own].some(
              (pointer) =>
                selectedPointer === pointer ||
                selectedPointer.startsWith(`${pointer}/`),
            );
          return (
            <li key={`${condition.nodeId}:${repeat}`}>
              <article
                className="recipe__step"
                aria-label={`${number}: ${text}`}
                aria-current={current ? "true" : undefined}
              >
                <Button
                  tone="ghost"
                  onClick={() => onSelectPointer(condition.pointer)}
                >
                  {number}
                </Button>
                <p className="recipe__condition-text">{text}</p>
                <fieldset disabled={busy}>
                  {condition.own.map((pointer) => part(pointer, false))}
                  {condition.shared.map((pointer) => part(pointer, true))}
                </fieldset>
                <div className="recipe__actions">
                  <Button
                    disabled={busy}
                    onClick={() => onCommit({ kind: "remove", index })}
                  >
                    {t("recipe.conditions.remove")}
                  </Button>
                </div>
              </article>
            </li>
          );
        })}
      </ol>
      <ConditionTemplatePicker
        heading={t("recipe.conditions.add")}
        templates={templates}
        disabled={busy}
        onPick={(template) => onCommit({ kind: "add", template })}
      />
      <ConditionFailureNote reason={failure} />
    </>
  );
};
