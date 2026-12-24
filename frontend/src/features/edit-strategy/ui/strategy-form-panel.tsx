import {
  useId,
  useRef,
  useState,
  type ChangeEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";

import type {
  DatasetFieldProfile,
} from "../../../shared/api";
import { t, tDescription, tName, tOptional } from "../../../shared/config";
import { Badge, Button } from "../../../shared/ui";
import {
  catalogProfiles,
  requiresValue,
  type FormControl,
  type FormField,
  type FormListItem,
  type FormSection,
} from "../model/form-projection";
import type { CanonicalSnippet } from "../model/canonical-snippets";
import { coversPointer } from "../model/diagnostic-navigation";
import type { SummaryNames } from "../model/pipeline-projection";
import type { DocumentDiagnostic } from "../model/document-state";
import type { FormProjectionState } from "../model/use-form-projection";
import {
  addPresetItemOperation,
  defaultFromValueOf,
  draftOf,
  itemKinds,
  itemSection,
  listAddition,
  parseDraft,
  renameIdentity,
  resetOperation,
  unsetOperation,
  type InvalidDraft,
  type ListSection,
  type ObjectSection,
} from "../model/form-transactions";
import type { JsonSchema } from "../model/schema-navigator";
import type { Scalar } from "../model/source-transactions";
import {
  FORM_OWNER,
  NO_FOCUS,
  useFieldCommit,
  useItemRemoval,
  type CommitPlanner,
} from "../model/use-field-editing";
import { useRevealSelection, useRevealedOpen } from "../model/use-reveal-selection";
import type { SourceTransactions } from "../model/use-source-transactions";
import { FieldPicker } from "./field-picker";
import { TransactionFeedbackNote } from "./transaction-feedback";
import "./strategy-form-panel.css";

export type FormCatalogs = {
  equityFields: readonly DatasetFieldProfile[] | null;
  /** 정합성 owner가 판본 불일치를 확인한 경우 로딩과 구별한다. */
  equityIncompatible?: boolean;
};

type StrategyFormPanelProps = {
  /** 투영·STALE·첫 parse 대기·삭제 가드 tree 를 한 벌로 받는다(`useFormProjection`). */
  form: FormProjectionState;
  transactions: SourceTransactions;
  catalogs: FormCatalogs;
  /** 목록 항목 추가가 materialize할 runtime schema(projection과 같은 출처). 없으면 추가 버튼 비활성. */
  schema?: JsonSchema | null;
  /** 팩터 카탈로그 preset(스니펫 카탈로그의 예시 항목) — "예시 팩터에서 추가" 메뉴(튜토리얼 전용). */
  catalogSnippets?: readonly CanonicalSnippet[];
  /** 팩터 항목의 graph를 Graph 화면에서 열기(view=graph, pointer 선택). 없으면 버튼을 그리지 않는다. */
  onOpenGraph?: (pointer: string) => void;
  /** URL `path`(Graph "Form에서 열기" 등). 그 pointer 아래의 목록 항목을 `aria-current`로 강조한다(P5-03). */
  selectedPointer?: string;
  /**
   * 같은 문제 행을 다시 눌렀을 때도 선택 카드를 다시 끌어오게 하는 신호. pointer가 같아도 이 값이 바뀌면
   * `useRevealSelection`의 effect가 다시 돈다(2차 리뷰 R2-2).
   */
  revealSignal?: number;
};

const UNSET = "__unset__";

/**
 * 편집 가능한 Form 패널(WORKFLOW P4-02). 모든 변경은 `SourceTransactions.apply` 한 번이고 YAML source에
 * 바로 반영되며 편집기 undo로 되돌린다. 컨트롤 종류·범위·기본값은 projection(=runtime schema)이 정한다.
 * 목록 섹션(factors·rules·parameters)의 편집은 P4-03이 더한다.
 */
export const StrategyFormPanel = ({
  form: { projection, stale, firstParsePending, noValidParse, tree },
  transactions,
  catalogs,
  schema = null,
  catalogSnippets = [],
  onOpenGraph,
  selectedPointer,
  revealSignal,
}: StrategyFormPanelProps) => {
  const disabled = transactions.disabled;
  const container = useRevealSelection<HTMLElement>(
    selectedPointer,
    revealSignal,
  );
  return (
    <section
      ref={container}
      className="strategy-form ui-control-touch"
      aria-label={t("form.panel.label")}
    >
      <header className="strategy-form__header">
        <div>
          <strong>{t("form.panel.label")}</strong>
          <span>{t("form.panel.notice")}</span>
        </div>
        <span className="strategy-form__badges">
          {stale ? (
            <Badge tone="warn">{t("form.panel.staleBadge")}</Badge>
          ) : null}
          {disabled !== null ? (
            <Badge tone="warn">{t(`form.disabled.${disabled}`)}</Badge>
          ) : (
            <Badge tone="ok">{t("form.panel.enabled")}</Badge>
          )}
        </span>
      </header>
      {/* 안내 문단은 role 없음: 실시간 알림(role=status)은 feedback 하나뿐이다(리뷰 DEFECT-P404-010). */}
      {stale ? (
        <p className="strategy-form__state">{t("form.panel.stale")}</p>
      ) : null}
      {disabled === "json" ? (
        <p className="strategy-form__state">
          {t("form.panel.jsonHint")}
        </p>
      ) : null}
      <TransactionFeedbackNote
        feedback={transactions.feedbackFor(FORM_OWNER)}
        owner={FORM_OWNER}
      />
      {projection === null ? (
        <p className="strategy-form__state" role="status">
          {t(
            firstParsePending
              ? "form.panel.firstParsePending"
              : noValidParse
                ? "form.panel.noValidParse"
                : "form.panel.loading",
          )}
        </p>
      ) : (
        projection.sections.map((section) => (
          <FormSectionView
            key={section.pointer === "" ? "root" : section.pointer}
            section={section}
            schema={schema}
            tree={tree}
            transactions={transactions}
            catalogs={catalogs}
            catalogSnippets={catalogSnippets}
            onOpenGraph={onOpenGraph}
            selectedPointer={selectedPointer}
            revealSignal={revealSignal}
            disabled={disabled !== null}
          />
        ))
      )}
    </section>
  );
};

const FormSectionView = ({
  section,
  schema,
  tree,
  transactions,
  catalogs,
  catalogSnippets,
  onOpenGraph,
  selectedPointer,
  revealSignal,
  disabled,
}: {
  section: FormSection;
  schema: JsonSchema | null;
  tree: unknown;
  transactions: SourceTransactions;
  catalogs: FormCatalogs;
  catalogSnippets: readonly CanonicalSnippet[];
  onOpenGraph: ((pointer: string) => void) | undefined;
  selectedPointer: string | undefined;
  revealSignal: number | undefined;
  disabled: boolean;
}) => {
  const notesId = useId();
  const [open, setOpen] = useRevealedOpen(
    selectedPointer !== undefined && sectionCovers(section, selectedPointer)
      ? `${selectedPointer}:${revealSignal ?? 0}`
      : null,
  );
  if (section.kind === "list") {
    return (
      <FormListSectionView
        section={section}
        schema={schema}
        tree={tree}
        transactions={transactions}
        catalogs={catalogs}
        catalogSnippets={catalogSnippets}
        onOpenGraph={onOpenGraph}
        selectedPointer={selectedPointer}
        revealSignal={revealSignal}
        disabled={disabled}
      />
    );
  }
  return (
    <fieldset className="strategy-form__section" disabled={disabled}>
      <legend>
        <SectionToggle
          schemaKey={section.key === "" ? null : section.key}
          descriptionKey={section.descriptionKey}
          open={open}
          onToggle={() => setOpen((value) => !value)}
        />
        {section.written ? null : (
          <span className="strategy-form__hint">
            {` · ${t("form.section.omitted")}`}
          </span>
        )}
        <SeverityBadge diagnostics={section.diagnostics} />
      </legend>
      <DiagnosticNotes id={notesId} diagnostics={section.diagnostics} />
      <div hidden={!open}>
        {section.fields.map((field) => (
          <FormFieldRow
            key={field.pointer}
            section={section}
            field={field}
            transactions={transactions}
            catalogs={catalogs}
            selectedPointer={selectedPointer}
          />
        ))}
        {/* 중첩 목록(`eligibility.rules`)은 루트 목록과 같은 뷰로 편집한다(P4-05). */}
        {section.lists.map((list) => (
          <FormListSectionView
            key={list.pointer}
            section={list}
            schema={schema}
            tree={tree}
            transactions={transactions}
            catalogs={catalogs}
            catalogSnippets={catalogSnippets}
            onOpenGraph={onOpenGraph}
            selectedPointer={selectedPointer}
            revealSignal={revealSignal}
            disabled={disabled}
          />
        ))}
      </div>
    </fieldset>
  );
};

/**
 * 섹션 제목 = 접기/펼치기 버튼(키보드: Enter/Space). 접힌 섹션은 DOM에 남긴다(`hidden`).
 *
 * 제목은 backend가 발행한 이름을 보이고 스키마 키는 보조 `<code>`로 내려간다(P1-03). 루트
 * 스칼라 섹션처럼 스키마 키가 없는 자리는 이름만 보인다. 이름도 키도 없는 마지막 분기는
 * 번역이 빠졌을 때의 폴백이다 — `screen-vocabulary.test.ts`가 누락 키를 막는 동안에는 도달하지
 * 않지만, 그때 빈 버튼을 보이는 것보다 키라도 보이는 편이 낫다.
 */
const SectionToggle = ({
  schemaKey,
  descriptionKey,
  open,
  onToggle,
}: {
  schemaKey: string | null;
  descriptionKey: string | null;
  open: boolean;
  onToggle: () => void;
}) => {
  const name = tName(descriptionKey);
  return (
    <button
      type="button"
      className="strategy-form__toggle ui-disclosure-toggle"
      aria-expanded={open}
      onClick={onToggle}
      title={tDescription(descriptionKey) ?? undefined}
    >
      {name === null ? null : (
        <span className="strategy-form__name">{name}</span>
      )}
      {schemaKey === null ? null : (
        <>
          {name === null ? null : " "}
          <code className={name === null ? undefined : "strategy-form__key"}>
            {schemaKey}
          </code>
        </>
      )}
      {name === null && schemaKey === null ? (
        <code>{t("form.section.root")}</code>
      ) : null}
    </button>
  );
};

/**
 * 목록 섹션(P4-03): 항목 추가(스키마 materialize, union이면 `kind` 선택), 팩터 카탈로그 preset 추가,
 * 삭제(다른 곳이 참조하면 목록을 보여주고 거부), 항목 필드는 P4-02 컨트롤 재사용.
 */
const FormListSectionView = ({
  section,
  schema,
  tree,
  transactions,
  catalogs,
  catalogSnippets,
  onOpenGraph,
  selectedPointer,
  revealSignal,
  disabled,
}: {
  section: ListSection;
  schema: JsonSchema | null;
  tree: unknown;
  transactions: SourceTransactions;
  catalogs: FormCatalogs;
  catalogSnippets: readonly CanonicalSnippet[];
  onOpenGraph: ((pointer: string) => void) | undefined;
  selectedPointer: string | undefined;
  revealSignal: number | undefined;
  disabled: boolean;
}) => {
  const notesId = useId();
  const addReasonId = `${notesId}-add`;
  const kinds = schema === null ? null : itemKinds(schema, section);
  const [kind, setKind] = useState<string>("");
  const chosenKind = kinds === null ? null : kind || (kinds[0] ?? "");
  const addition = listAddition(
    schema,
    section,
    chosenKind,
    transactions.settling,
  );
  const presets = catalogSnippets.filter(
    (snippet) =>
      snippet.kind === "factor" && snippet.sectionKey === section.key,
  );
  const presetExists = (snippet: CanonicalSnippet): boolean =>
    snippet.identity !== null &&
    section.items.some((item) =>
      item.fields.some(
        (field) =>
          field.key === snippet.identity!.field &&
          field.written &&
          Object.is(field.value, snippet.identity!.value),
      ),
    );
  const [open, setOpen] = useRevealedOpen(
    selectedPointer !== undefined && sectionCovers(section, selectedPointer)
      ? `${selectedPointer}:${revealSignal ?? 0}`
      : null,
  );
  const settling = transactions.settling;
  const addBlocked = addition.blocked;
  return (
    <fieldset className="strategy-form__section" disabled={disabled}>
      <legend>
        <SectionToggle
          schemaKey={section.key}
          descriptionKey={section.descriptionKey}
          open={open}
          onToggle={() => setOpen((value) => !value)}
        />
        <span className="strategy-form__hint">
          {` · ${t("form.list.count").replace("{count}", String(section.items.length))}`}
        </span>
        <SeverityBadge diagnostics={section.diagnostics} />
      </legend>
      <DiagnosticNotes id={notesId} diagnostics={section.diagnostics} />
      <div hidden={!open}>
        <div className="strategy-form__control">
          {kinds !== null ? (
            <select className="ui-select"
              aria-label={`${section.key} · ${t("form.list.kind")}`}
              value={chosenKind ?? ""}
              onChange={(event) => setKind(event.target.value)}
            >
              {kinds.map((candidate) => (
                <option key={candidate} value={candidate}>
                  {candidate}
                </option>
              ))}
            </select>
          ) : null}
          <Button
            size="small"
            disabled={addBlocked !== null}
            aria-describedby={addBlocked === null ? undefined : addReasonId}
            onClick={() => {
              if (addition.operation !== null)
                transactions.apply(
                  addition.operation,
                  section.key,
                  FORM_OWNER,
                  NO_FOCUS,
                );
            }}
            aria-label={`${section.key} · ${t("form.list.add")}`}
          >
            {t("form.list.add")}
          </Button>
          {presets.length > 0 ? (
            <select className="ui-select"
              aria-label={`${section.key} · ${t("form.list.addExample")}`}
              value=""
              disabled={settling}
              onChange={(event) => {
                const preset = presets.find(
                  (snippet) => snippet.id === event.target.value,
                );
                if (preset !== undefined)
                  transactions.apply(
                    addPresetItemOperation(section, preset.value),
                    preset.label,
                    FORM_OWNER,
                    NO_FOCUS,
                  );
              }}
            >
              <option value="">{t("form.list.addExample")}</option>
              {presets.map((snippet) => (
                <option
                  key={snippet.id}
                  value={snippet.id}
                  disabled={presetExists(snippet)}
                >
                  {presetExists(snippet)
                    ? `${snippet.label} · ${t("form.list.presetExists")}`
                    : snippet.label}
                </option>
              ))}
            </select>
          ) : null}
        </div>
        {/* 비활성 버튼이 이유를 말한다: 예전에는 눌러도 아무 일이 없고 왜인지 화면에 없었다(P1-04). */}
        {addBlocked === null ? null : (
          <p id={addReasonId} className="strategy-form__hint">
            {addBlocked}
          </p>
        )}
        {section.items.length === 0 ? (
          <p className="strategy-form__state">{t("form.list.empty")}</p>
        ) : null}
        {section.items.map((item) => (
          <FormListItemView
            key={item.pointer}
            section={section}
            item={item}
            tree={tree}
            transactions={transactions}
            catalogs={catalogs}
            onOpenGraph={onOpenGraph}
            selectedPointer={selectedPointer}
          />
        ))}
      </div>
    </fieldset>
  );
};

const FormListItemView = ({
  section,
  item,
  tree,
  transactions,
  catalogs,
  onOpenGraph,
  selectedPointer,
}: {
  section: ListSection;
  item: FormListItem;
  tree: unknown;
  transactions: SourceTransactions;
  catalogs: FormCatalogs;
  onOpenGraph: ((pointer: string) => void) | undefined;
  selectedPointer: string | undefined;
}) => {
  const notesId = useId();
  const { blocked, remove } = useItemRemoval(item, tree, transactions);
  const asSection = itemSection(section, item);
  const graphField = item.fields.find(
    (field) => field.control.kind === "graph-link",
  );
  // identity 확정은 rename 이다: 정의와 문서의 참조를 한 트랜잭션으로 바꾼다(WORKFLOW P4-03 결정 1).
  const planIdentity: CommitPlanner = (field, value) =>
    field.key === item.identityKey
      ? renameIdentity(tree, section, item, draftOf(value))
      : null;
  const selected = coversPointer(item.pointer, selectedPointer);
  return (
    <section
      className="strategy-form__item"
      aria-label={`${section.key} · ${item.summary}`}
      aria-current={selected ? "true" : undefined}
    >
      <header className="strategy-form__item-header">
        <strong>
          <code>{item.summary}</code>
        </strong>
        <SeverityBadge diagnostics={item.diagnostics} />
        {item.branches !== null ? (
          <span className="strategy-form__hint">
            {t("form.list.branchNeeded").replace(
              "{kinds}",
              item.branches.join(", "),
            )}
          </span>
        ) : null}
        {graphField !== undefined && onOpenGraph !== undefined ? (
          <Button
            size="small"
            tone="ghost"
            onClick={() => onOpenGraph(graphField.pointer)}
            aria-label={`${item.summary} · ${t("form.field.openGraph")}`}
          >
            {t("form.field.openGraph")}
          </Button>
        ) : null}
        <Button
          size="small"
          tone="danger"
          onClick={remove}
          disabled={transactions.settling}
          aria-label={`${item.summary} · ${t("form.list.remove")}`}
        >
          {t("form.list.remove")}
        </Button>
      </header>
      {/* Form 삭제 거부는 P4-04 까지 pointer 그대로다. 캔버스는 스키마 사실로 자리 이름을 쓴다(WORKFLOW P4-03 결정 3). */}
      {blocked !== null ? (
        <p className="strategy-form__invalid" role="alert">
          {t("form.list.blocked").replace(
            "{pointers}",
            blocked.map((reference) => reference.pointer).join(", "),
          )}
        </p>
      ) : null}
      <DiagnosticNotes id={notesId} diagnostics={item.diagnostics} />
      {item.fields.map((field) => (
        <FormFieldRow
          key={field.pointer}
          section={asSection}
          field={field}
          transactions={transactions}
          catalogs={catalogs}
          planCommit={planIdentity}
          selectedPointer={selectedPointer}
        />
      ))}
    </section>
  );
};

/**
 * 개수 배지. 본문은 `DiagnosticNotes`가 카드·필드 옆에 인라인으로 보인다 — 예전에는 첫 메시지를
 * `title`에만 담아 hover 없는 입력(키보드·터치·스크린리더)에서 원인을 읽을 수 없었다(WORKFLOW P1-04).
 */
export const SeverityBadge = ({
  diagnostics,
}: {
  diagnostics: DocumentDiagnostic[];
}): ReactNode => {
  const errors = diagnostics.filter((d) => d.severity === "error");
  const warnings = diagnostics.filter((d) => d.severity === "warning");
  if (errors.length === 0 && warnings.length === 0) return null;
  return (
    <Badge tone={errors.length > 0 ? "error" : "warn"}>
      {errors.length > 0
        ? t("form.badge.error").replace("{count}", String(errors.length))
        : t("form.badge.warning").replace("{count}", String(warnings.length))}
    </Badge>
  );
};

/**
 * 진단 본문을 그 자리(섹션 제목 아래·목록 항목 안·필드 아래·노드 카드 안)에 그대로 보인다. 문제
 * 목록과 같은 문장이고 backend가 완성해 보낸 것을 다시 조립하지 않는다(`docs/development/error-messages.md`).
 *
 * live region이 아니다(P1-04 리뷰 P3). 예전에는 필드 오류마다 `role="alert"`를 달았는데, 오류가
 * 여럿인 문서를 열면 assertive 알림이 동시에 삽입돼 스크린리더가 서로를 끊어 먹고 마지막 하나만
 * 읽었다 — 원인 문장을 읽히게 하려던 목적과 반대다. 본문은 컨트롤의 `aria-describedby`가 가리키므로
 * 포커스가 닿을 때 읽히고, 개수 알림은 문제 목록 요약 한 줄이 맡는다.
 */
export const DiagnosticNotes = ({
  id,
  diagnostics,
}: {
  id: string;
  diagnostics: DocumentDiagnostic[];
}): ReactNode => {
  if (diagnostics.length === 0) return null;
  return (
    <div id={id} className="strategy-form__diagnostics">
      {diagnostics.map((diagnostic, index) => (
        <p
          key={`${diagnostic.code}:${diagnostic.pointer}:${index}`}
          className={
            diagnostic.severity === "error"
              ? "strategy-form__invalid"
              : "strategy-form__warning"
          }
        >
          {diagnostic.message}
        </p>
      ))}
    </div>
  );
};

/** 섹션 진단 본문. id는 pointer가 아니라 `useId`라 같은 pointer를 그리는 두 자리가 충돌하지 않는다. */
const SectionDiagnosticNotes = ({
  diagnostics,
}: {
  diagnostics: DocumentDiagnostic[];
}): ReactNode => {
  const id = useId();
  return <DiagnosticNotes id={id} diagnostics={diagnostics} />;
};

/** 섹션이 이 pointer를 품는가(루트 스칼라 섹션은 pointer가 빈 문자열이라 필드로 본다). */
const sectionCovers = (section: FormSection, pointer: string): boolean =>
  section.pointer === ""
    ? section.kind === "object" &&
      section.fields.some((field) => field.pointer === pointer)
    : pointer === section.pointer ||
      pointer.startsWith(`${section.pointer}/`);

/** 편집 컨트롤이 없는 행(링크·const)은 `<label for>` 대신 `aria-labelledby`로 이름을 잇는다(리뷰 DEFECT-P402-004). */
const isPassiveControl = (control: FormControl): boolean =>
  control.kind === "graph-link" ||
  control.kind === "list-link" ||
  control.kind === "const";

/**
 * object 섹션의 필드 행 묶음. Graph 편집기(P5-02)가 노드 속성·그래프 설정에 같은 컨트롤을 쓴다 —
 * `owner`로 feedback 슬롯을 나눈다.
 */
export const FormFieldsEditor = ({
  section,
  transactions,
  catalogs,
  owner = FORM_OWNER,
  planCommit,
  selectedPointer,
  sectionDiagnostics = true,
  names,
  showIdentifiers = true,
  requirementTags = false,
}: {
  section: ObjectSection;
  transactions: SourceTransactions;
  catalogs: FormCatalogs;
  owner?: string;
  planCommit?: CommitPlanner;
  selectedPointer?: string;
  /**
   * 섹션 자신의 진단(어느 필드도 흡수하지 않은 것)을 여기서 그릴지. 그 진단을 이미 다른 자리가
   * 말하고 있으면 끈다 — Graph 편집기의 선택한 노드 패널이 그렇다(노드 카드가 같은 문장을 이미
   * 들고 있다, 2차 리뷰 P3).
   */
  sectionDiagnostics?: boolean;
  names?: SummaryNames;
  showIdentifiers?: boolean;
  /** 필수 별표 대신 "필수"·"선택" 표식을 라벨 옆에 둔다(새 전략 안내). */
  requirementTags?: boolean;
}) => (
  <>
    {/* 그래프 노드 진단은 노드 **객체** pointer로 오므로 어느 필드도 흡수하지 않는다. 그런 진단이
        화면에서 사라지지 않게 이 자리가 본문으로 받는다(1차 리뷰 차단 2). */}
    {sectionDiagnostics ? (
      <SectionDiagnosticNotes diagnostics={section.diagnostics} />
    ) : null}
    {section.fields.map((field) => (
      <FormFieldRow
        key={field.pointer}
        names={names}
        showIdentifiers={showIdentifiers}
        requirementTags={requirementTags}
        section={section}
        field={field}
        transactions={transactions}
        catalogs={catalogs}
        owner={owner}
        planCommit={planCommit}
        selectedPointer={selectedPointer}
      />
    ))}
  </>
);

/**
 * "기본값으로"(작성된 선택 필드의 키를 지운다)·"설정 안 함"(nullable 필드를 null 로). Form 행과 파이프라인 카드가
 * 같이 쓴다. `label` 은 버튼 이름의 앞머리이자 feedback 문구다(Form 은 스키마 키, 카드는 필드 이름).
 */
export const FieldActions = ({
  section,
  field,
  transactions,
  owner = FORM_OWNER,
  label = field.key,
  prefix,
}: {
  section: ObjectSection;
  field: FormField;
  transactions: SourceTransactions;
  owner?: string;
  label?: string;
  /** 버튼이 하나라도 있을 때만 앞에 붙는 표시(카드는 행 이름을 보인다). */
  prefix?: ReactNode;
}) => {
  if (isPassiveControl(field.control)) return null;
  const reset = field.written && !field.required;
  const unset = field.value === null ? null : unsetOperation(section, field);
  if (!reset && unset === null) return null;
  return (
    <>
      {prefix}
      {reset ? (
        <Button
          size="small"
          tone="ghost"
          onClick={() =>
            transactions.apply(resetOperation(field), label, owner, NO_FOCUS)
          }
          aria-label={`${label} · ${t("form.field.reset")}`}
        >
          {t("form.field.reset")}
        </Button>
      ) : null}
      {unset !== null ? (
        <Button
          size="small"
          tone="ghost"
          onClick={() => transactions.apply(unset, label, owner, NO_FOCUS)}
          aria-label={`${label} · ${t("form.field.unset")}`}
        >
          {t("form.field.unset")}
        </Button>
      ) : null}
    </>
  );
};

const FormFieldRow = ({
  section,
  field,
  transactions,
  catalogs,
  owner = FORM_OWNER,
  planCommit,
  selectedPointer,
  names,
  showIdentifiers = true,
  requirementTags = false,
}: {
  section: ObjectSection;
  field: FormField;
  transactions: SourceTransactions;
  catalogs: FormCatalogs;
  owner?: string;
  planCommit?: CommitPlanner;
  selectedPointer?: string;
  names?: SummaryNames;
  showIdentifiers?: boolean;
  requirementTags?: boolean;
}) => {
  const id = useId();
  const labelId = `${id}-label`;
  const notesId = `${id}-notes`;
  const invalidId = `${id}-invalid`;
  const editing = useFieldCommit({
    section,
    field,
    transactions,
    owner,
    planCommit,
    label: showIdentifiers ? field.key : tName(field.descriptionKey) ?? field.key,
  });
  const invalid = editing.invalid;
  const passive = isPassiveControl(field.control);
  const defaultFromValue = defaultFromValueOf(section.fields, field);
  // 라벨은 이름을 보이고 스키마 키는 보조 `<code>`다(P1-03). 설명은 `<stem>.description`.
  const name = tName(field.descriptionKey);
  // enum 필드는 고른 값의 설명·계산식이 있으면 그것을 보인다: "이 노드가 수행할 연산"보다 화면에서
  // 답이 되는 문장이 "최근 지정 기간의 평균"이다(연산자는 카탈로그의 `x-operator` 키, 나머지 enum은
  // `<stem>.value.<값>` 키 — 값 설명이 없으면 필드 설명으로 떨어진다).
  const valueKey =
    field.control.kind === "enum" && typeof field.value === "string"
      ? (field.control.labelKeys?.[field.value] ?? null)
      : null;
  const description =
    tDescription(valueKey) ?? tDescription(field.descriptionKey);
  const formula =
    valueKey === null ? null : tOptional(`${valueKey}.formula`);
  // 컨트롤이 자기 오류 본문을 가리킨다: 배지 개수만으로는 무엇이 잘못됐는지 알 수 없다(P1-04).
  const describedBy = [
    invalid === null ? null : invalidId,
    field.diagnostics.length === 0 ? null : notesId,
  ].filter((value): value is string => value !== null);
  const control = (
    <FieldControl
      id={id}
      labelId={labelId}
      describedBy={describedBy.length === 0 ? undefined : describedBy.join(" ")}
      field={field}
      names={names}
      catalogs={catalogs}
      {...editing.control}
    />
  );
  // 라벨 내용은 passive 행(링크·const)도 같다: 필수 별표·단위(P4-02 리뷰 010).
  const labelBody = (
    <>
      {name === null ? null : (
        <span className="strategy-form__name">{name}</span>
      )}
      {/* 구분 공백은 형제 text node여야 한다: 요소 안에 넣으면 accname 계산이 그 요소의 결과를
          trim해 "이름key"로 붙어 읽힌다(P1-03 리뷰). */}
      {name === null ? null : " "}
      {showIdentifiers ? <code className="strategy-form__key">{field.key}</code> : null}
      {requirementTags ? (
        <>
          {" "}
          {/* 기본값이 있거나 지금 꺼진 필수 칸은 채우지 않아도 되므로 "선택"이다(단계 완료 판정과 같은 술어). */}
          <span
            className="strategy-form__requirement"
            data-required={requiresValue(field, section) ? "true" : undefined}
          >
            {t(requiresValue(field, section) ? "form.field.required" : "form.field.optional")}
          </span>
        </>
      ) : field.required ? (
        <span aria-hidden="true"> *</span>
      ) : null}
      {(field.displayUnit ?? field.unit) ? (
        <>
          {/* 키와 단위 사이 공백도 형제 text node다 — 요소 안에 두면 "key· %"로 붙어 읽힌다. */}
          {" "}
          <span className="strategy-form__unit">
            {`· ${field.displayUnit ?? field.unit}`}
          </span>
        </>
      ) : null}
    </>
  );
  return (
    <div
      className="strategy-form__field"
      // 문제 행이 이 필드를 가리키면 `useRevealSelection`이 여기로 스크롤한다(P1-01 reveal과 한 쌍).
      aria-current={selectedPointer === field.pointer ? "true" : undefined}
      data-written={field.written}
      data-applicable={
        field.applicable === null ? "unknown" : String(field.applicable)
      }
    >
      {passive ? (
        <span
          id={labelId}
          className="strategy-form__label"
          title={showIdentifiers ? field.templatePointer : undefined}
        >
          {labelBody}
        </span>
      ) : (
        <label
          id={labelId}
          htmlFor={id}
          title={showIdentifiers ? field.templatePointer : undefined}
        >
          {labelBody}
        </label>
      )}
      <div className="strategy-form__control">
        {control}
        <FieldActions
          section={section}
          field={field}
          transactions={transactions}
          owner={owner}
          label={showIdentifiers ? field.key : name ?? field.key}
        />
        <SeverityBadge diagnostics={field.diagnostics} />
      </div>
      {invalid !== null ? (
        <p id={invalidId} className="strategy-form__invalid" role="alert">
          {invalid}
        </p>
      ) : null}
      <DiagnosticNotes id={notesId} diagnostics={field.diagnostics} />
      {field.applicable === false ? (
        <p className="strategy-form__hint">{t("form.field.inapplicable")}</p>
      ) : null}
      {!field.written && field.hasDefault ? (
        <p className="strategy-form__hint">
          {/* 값이 없는 기본값(null·빈 문자열)은 "기본값 null" 대신 비워 둬도 된다는 사람 말로 보인다. */}
          {draftOf(field.defaultValue) === ""
            ? t("form.field.defaultEmptyHint")
            : t("form.field.defaultHint").replace("{value}", draftOf(field.defaultValue))}
        </p>
      ) : !field.written && field.defaultFrom !== null && showIdentifiers ? (
        <p className="strategy-form__hint">
          {t("form.field.defaultFromHint")
            .replace("{key}", field.defaultFrom)
            .replace("{value}", draftOf(defaultFromValue) || "null")}
        </p>
      ) : null}
      {description !== null ? (
        <p className="strategy-form__description">
          {description}
          {formula === null ? null : (
            <>
              {" "}
              <code>{formula}</code>
            </>
          )}
        </p>
      ) : null}
    </div>
  );
};

type ControlProps = {
  id: string;
  labelId: string;
  /** `<label htmlFor>` 가 없는 자리(파이프라인 카드 문장)의 이름. 있으면 컨트롤이 `aria-label` 로 단다. */
  ariaLabel?: string;
  /**
   * 선택지 이름 풀이(파이프라인 캔버스, `pipelineNames`). 있으면 카탈로그·참조 선택지가 식별자 대신 이름만
   * 보인다. 없으면(Form) 카탈로그는 "id · 이름", 참조는 id 그대로다.
   */
  names?: SummaryNames;
  /** 이 필드의 오류 본문 id(있으면). 컨트롤이 `aria-describedby`로 가리킨다(P1-04). */
  describedBy: string | undefined;
  field: FormField;
  catalogs: FormCatalogs;
  /** 미작성 필드의 placeholder 값(runtime schema default 또는 `x-default-from` 형제 값). */
  placeholderValue: unknown;
  /** 값을 트랜잭션으로 넘긴다. 적용됐으면 true(`SourceTransactions.apply`와 같다). */
  onCommit: (value: Scalar) => boolean;
  onValid: () => void;
  onInvalid: (reason: InvalidDraft) => void;
  /** 숫자 칸 옆 끄는 막대(캔버스 카드). 확정은 끌기를 마칠 때 한 번이다 — 끄는 동안은 입력 칸만 따라간다. */
  slider?: SliderRange;
};

/** 막대의 표시 범위. 값 검증은 여전히 컨트롤 규칙(`parseDraft`)과 backend 몫이다. */
export type SliderRange = { min: number; max: number; step: number };

/** 컨트롤별 커밋 규칙: 텍스트류는 blur/Enter에서 바뀐 값만, 선택류는 변경 즉시. Escape는 입력 취소. */
export const FieldControl = (props: ControlProps) => {
  const { id, labelId, ariaLabel, describedBy, field, catalogs, onCommit } =
    props;
  const { control } = field;
  if (control.kind === "const")
    return (
      <code
        id={id}
        aria-labelledby={labelId}
        aria-describedby={describedBy}
        className="strategy-form__const"
      >
        {draftOf(control.value)}
      </code>
    );
  if (control.kind === "boolean")
    return (
      <input
        id={id}
        type="checkbox"
        aria-label={ariaLabel}
        aria-describedby={describedBy}
        checked={field.value === true}
        onChange={(event) => onCommit(event.target.checked)}
      />
    );
  if (
    control.kind === "enum" ||
    control.kind === "reference" ||
    control.kind === "catalog"
  ) {
    const current =
      typeof field.value === "string"
        ? field.value
        : field.value === null
          ? UNSET
          : "";
    const options =
      control.kind === "enum"
        ? control.values.map((value) => ({
            value,
            // 값은 이름 키(연산자는 카탈로그, 나머지는 `<stem>.value.<값>`)로 보인다. 없으면 값 그대로.
            label: tName(control.labelKeys?.[value]) ?? value,
          }))
        : control.kind === "reference"
          ? control.candidates.map((value) => ({
              value,
              label: props.names?.reference(value) ?? value,
            }))
          : catalogOptions(control.catalog, catalogs, props.names);
    if (options === null) return <TextualControl {...props} />;
    const known = options.some((option) => option.value === current);
    const leading = (
      <>
        {field.nullable ? (
          <option value={UNSET}>{t("form.field.unset")}</option>
        ) : null}
        {!known && current !== UNSET ? (
          <option value={current}>
            {current === "" ? t("form.field.unselected") : current}
          </option>
        ) : null}
      </>
    );
    const profiles =
      control.kind === "catalog"
        ? catalogProfiles(catalogs, control.catalog)
        : null;
    if (control.kind === "catalog" && profiles !== null)
      return (
        <FieldPicker
          fields={profiles}
          value={current}
          id={id}
          ariaLabel={ariaLabel}
          labelledBy={labelId}
          describedBy={describedBy}
          leading={leading}
          optionLabel={(profile) =>
            catalogOptionLabel(control.catalog, profile, props.names)
          }
          onChange={(value) => onCommit(value === UNSET ? null : value)}
        />
      );
    return (
      <select className="ui-select"
        id={id}
        aria-label={ariaLabel}
        aria-describedby={describedBy}
        value={current}
        onChange={(event: ChangeEvent<HTMLSelectElement>) =>
          onCommit(event.target.value === UNSET ? null : event.target.value)
        }
      >
        {leading}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    );
  }
  if (control.kind === "graph-link" || control.kind === "list-link")
    return (
      <p
        id={id}
        aria-labelledby={labelId}
        aria-describedby={describedBy}
        className="strategy-form__hint"
      >
        {control.kind === "graph-link"
          ? t("form.field.graphLink")
          : t("form.field.listLink")}
      </p>
    );
  return <TextualControl {...props} />;
};

/** 카탈로그 select 항목. 목록이 없는 카탈로그(universe)는 null → 텍스트 입력. */
const catalogOptions = (
  catalog: Extract<FormControl, { kind: "catalog" }>["catalog"],
  catalogs: FormCatalogs,
  names: SummaryNames | undefined,
): { value: string; label: string }[] | null =>
  catalogProfiles(catalogs, catalog)?.map((profile) => ({
    value: profile.field_id,
    label: catalogOptionLabel(catalog, profile, names),
  })) ?? null;

const catalogOptionLabel = (
  catalog: Extract<FormControl, { kind: "catalog" }>["catalog"],
  profile: DatasetFieldProfile,
  names: SummaryNames | undefined,
): string =>
  names?.catalog(catalog, profile.field_id) ??
  `${profile.field_id} · ${profile.label}`;

const TextualControl = ({
  id,
  ariaLabel,
  describedBy,
  field,
  placeholderValue,
  onCommit,
  onValid,
  onInvalid,
  slider,
}: ControlProps) => {
  const committed = draftOf(field.value);
  const [draft, setDraft] = useState(committed);
  // 같은 입력을 Enter와 blur가 연달아 확정해도 트랜잭션은 한 번이다.
  // 마지막으로 확정한 (draft, committed) 쌍과 그 결과. 같은 committed 값에서 같은 draft를 다시 확정하지
  // 않는다(Enter 뒤 같은 이벤트 안에서 오는 blur까지 동기적으로 막는다). 확정이 실패했으면(`failed`)
  // Enter로만 다시 시도한다 — blur마다 같은 값을 다시 계획하지 않는다(P4-02 리뷰 009/011).
  const submitted = useRef<{
    draft: string;
    committed: string;
    failed: boolean;
  } | null>(null);
  // 트랜잭션이 적용되어 projection 값이 바뀌면 입력을 그 값으로 되돌린다(렌더 중 파생 상태 조정). 단
  // 사용자가 손대지 않은(`pristine`) draft일 때만이다 — 확정 직후 150ms 안에 같은 필드를 지우고 다시 치는
  // 중이면 되돌리지 않는다. 되돌리면 지운 값이 되살아나 키 입력이 뒤에 붙어 `100101` 같은 오값이 확정됐다
  // (Phase 5 감사 DEFECT-P5X-001). `pristine`은 입력이 바뀌거나 확정이 실패하면 꺼지고, 확정 성공·값이 같은
  // 확정·Escape로 켜진다. 값 비교가 아니라 플래그인 이유: 예전에 확정했던 문자열을 경유해 치는 중에도 구분되어야 한다.
  const [seen, setSeen] = useState(committed);
  const [pristine, setPristine] = useState(true);
  if (seen !== committed) {
    setSeen(committed);
    if (pristine) setDraft(committed);
  }
  const { control } = field;
  const submit = (explicit: boolean): void => {
    // 값을 되돌리거나(Escape 포함) 다시 확정하면 이전 무효 안내는 사라진다(DEFECT-P402-003).
    if (draft === committed) {
      onValid();
      setPristine(true);
      return;
    }
    const last = submitted.current;
    // 같은 값의 재확정은 건너뛴다. 실패한 확정 뒤의 blur도 그렇다 — 이때 안내를 지우면 잘못된 입력만 남는다
    // (#145 리뷰 P2-1: 중복 `node_id` 거부 뒤 다른 필드를 눌러도 안내가 유지되어야 한다).
    if (
      last !== null &&
      last.draft === draft &&
      last.committed === committed &&
      (!last.failed || !explicit)
    )
      return;
    onValid();
    const parsed = parseDraft(control, draft);
    if (parsed.status === "invalid") {
      onInvalid(parsed.reason);
      return;
    }
    submitted.current = { draft, committed, failed: false };
    const applied = onCommit(parsed.value) !== false;
    if (!applied) submitted.current = { draft, committed, failed: true };
    setPristine(applied);
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>): void => {
    if (event.key === "Enter") {
      event.preventDefault();
      submit(true);
    } else if (event.key === "Escape") {
      event.preventDefault();
      setDraft(committed);
      setPristine(true);
      onValid();
    }
  };
  const numeric = control.kind === "number";
  const edit = (value: string): void => {
    // 새 입력은 새 확정 시도다. undo로 같은 원문 값에 돌아와도 이전 성공 기록에 막히지 않는다.
    submitted.current = null;
    setDraft(value);
    setPristine(false);
  };
  const input = (
    <input className="ui-input"
      id={id}
      aria-label={ariaLabel}
      aria-describedby={describedBy}
      type={control.kind === "date" ? "date" : numeric ? "number" : "text"}
      inputMode={numeric ? "decimal" : undefined}
      step={numeric ? (control.integer ? 1 : "any") : undefined}
      min={numeric && control.min?.inclusive ? control.min.value : undefined}
      max={numeric && control.max?.inclusive ? control.max.value : undefined}
      value={draft}
      placeholder={
        placeholderValue === undefined ? undefined : draftOf(placeholderValue)
      }
      onChange={(event) => edit(event.target.value)}
      onBlur={() => submit(false)}
      onKeyDown={onKeyDown}
    />
  );
  if (slider === undefined || !numeric) return input;
  // 막대는 입력 칸과 같은 draft 를 움직이고, 끌기(포인터)나 키 조작을 마칠 때 한 번 확정한다(WORKFLOW P4-03 결정 2).
  const shown = Number(draft === "" ? draftOf(placeholderValue) : draft);
  return (
    <>
      <input
        type="range"
        aria-label={ariaLabel}
        aria-describedby={describedBy}
        min={slider.min}
        max={slider.max}
        step={slider.step}
        value={Number.isFinite(shown) ? shown : slider.min}
        onChange={(event) => edit(event.target.value)}
        onPointerUp={() => submit(false)}
        onKeyUp={() => submit(false)}
        onBlur={() => submit(false)}
      />
      {input}
    </>
  );
};
