/**
 * 새 전략 단계별 안내(RD-04-D, 보드 04b). 전략 문서·YAML·편집기는 그대로 두고 만드는 과정만 한 단계씩
 * 보인다. 단계는 파이프라인 투영을 나눈 것(`guideSteps`)이고, 칸은 캔버스와 같은 문장 카드·목록
 * (`SentenceCard`·`StageList`)이며, 모든 선택은 같은 source 트랜잭션으로 문서에 들어간다 — 안내용 상태나
 * 직렬화 모델이 없다. 기본값을 고르지 않으면 문서에 아무것도 쓰지 않는다(카드 컨트롤이 기본값을 쓰지 않는다).
 */
import { useId, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";

import type { FactorDefinition } from "../../../shared/api";
import { t, tCode, tDescription, tFill, tName, tOptional } from "../../../shared/config";
import { useCommittedRef } from "../../../shared/lib/react";
import { ASSISTANT_WINDOW_STORAGE_KEY } from "../../../entities/assistant";
import { Badge, Button, FloatingWindow } from "../../../shared/ui";
import { buildCanonicalSnippetCatalog, type SnippetCatalogSource } from "../model/canonical-snippets";
import {
  catalogProfiles,
  type FormListSection,
  type FormProjection,
} from "../model/form-projection";
import { factorAddition, groupFactors, type FactorCategory } from "../model/guide-factors";
import { changedLines } from "../model/guide-preview";
import {
  guideOutsideErrors,
  guideStepState,
  leftStep,
  guideStepStatuses,
  guideSteps,
  type GuideStep,
} from "../model/guide-steps";
import {
  type StageSummaryParts,
  pipelineDocumentProperties,
  pipelineNames,
  projectPipeline,
  strategySummaryParts,
  type CatalogNames,
  type PipelineCard,
  type PipelineProjection,
} from "../model/pipeline-projection";
import type { DocumentDiagnostic } from "../model/document-state";
import type { JsonSchema } from "../model/schema-navigator";
import { NO_FOCUS } from "../model/use-field-editing";
import type { FormProjectionState } from "../model/use-form-projection";
import type { SourceTransactions } from "../model/use-source-transactions";
import { cardTemplate } from "../model/pipeline-projection";
import { type CardContext, SentenceCard, StageList } from "./pipeline-panel";
import { LibraryFactorPicker } from "./library-factor-picker";
import { FormFieldsEditor, type FormCatalogs } from "./strategy-form-panel";
import { TransactionFeedbackNote } from "./transaction-feedback";
import "./strategy-guide.css";

type GuideReviewSection = {
  id: string;
  title: string;
  /** 보일 내용이 없으면 null 을 주고 그 사정을 `empty` 문장으로 말한다. */
  content: ReactNode;
  empty?: string;
};

/** 안내의 feedback owner. 캔버스·Form·Graph와 슬롯을 나눈다. */
const GUIDE_OWNER = "guide";



const stepName = (step: GuideStep): string => {
  if (step.kind === "document") return t("guide.step.document");
  if (step.kind === "review") return t("guide.step.review");
  const stem = `strategy.stage.${step.stage}`;
  return (step.split ? tOptional(`guide.step.${step.stage}`) : null) ?? tName(stem) ?? step.stage;
};

export const StrategyGuide = ({
  form,
  schema,
  transactions,
  catalogs,
  snippetSource,
  source,
  step: stepId,
  onStep,
  status,
  assistant,
  assistantOpen = null,
  onAssistantOpenChange,
  onOpenGraph,
  onOpenEditor,
  onOpenSourceAt,
  visited: visitedProp,
  onVisit,
  onUndo,
  canUndo,
  review,
  reviewActions,
}: {
  form: FormProjectionState;
  schema: JsonSchema | null;
  transactions: SourceTransactions;
  catalogs: FormCatalogs;
  /** 팩터 카탈로그와 스키마(스니펫 preset 의 재료). */
  snippetSource: SnippetCatalogSource;
  /** 지금 문서 원문. 오른쪽 미리보기가 읽기만 한다. */
  source: string;
  /** URL 이 가진 단계 id. 없거나 모르면 첫 단계다. */
  step: string | undefined;
  onStep: (id: string) => void;
  /** 팩터 계산식을 레시피 편집기에서 연다(직접 만들기). */
  onOpenGraph: (pointer: string) => void;
  /** 안내를 닫고 같은 초안을 편집기 그래프 보기로 연다. */
  onOpenEditor: () => void;
  /**
   * 사용자가 지나간 단계. 필수 칸이 없는 단계는 지나가면 기본값을 받아들인 것으로 본다(`guideStepState`). 초안 단위
   * 화면 상태라 화면(page)이 들고 편집기 왕복·새로고침에도 남긴다(최종 리뷰 2). 없으면 이 컴포넌트가 기억한다.
   */
  visited?: ReadonlySet<string>;
  onVisit?: (stepId: string) => void;
  /** 안내를 닫고 편집기 원문에서 그 pointer 를 연다(안내에 고칠 자리가 없는 칸의 진단). */
  onOpenSourceAt?: (pointer: string) => void;
  onUndo: () => void;
  canUndo: boolean;
  /**
   * 확인 단계 본문의 하위 카드들(문제 목록·실행 설정과 선정 미리보기 등). 화면이 내용을 만들고 안내가 제목 붙은
   * 카드로 나란히 그린다.
   */
  review: readonly GuideReviewSection[];
  /** 확인 단계 카드 바닥의 행동(편집기에서 열기·저장)과 저장 상태. 다른 단계의 "다음" 자리에 놓인다. */
  reviewActions?: ReactNode;
  /** 머리 띠 오른쪽의 초안 저장 상태(서버 초안 동기화 문장). */
  status?: ReactNode;
  /**
   * 화면 위에 떠 있는 AI 도우미 창의 본문. 지금 단계를 받아 그 단계에 맞는 추천 질문을 고른다. 창은 처음 열 때
   * 본문을 마운트하고 최소화해도 유지한다 — 치던 문장·진행 중 답변을 잃지 않는다. 오른쪽 칸은 문서 미리보기다.
   */
  assistant?: (step: GuideStep) => ReactNode;
  /** 창이 열렸는가. null 이면 아직 정하지 못했다(공급자 연결 여부를 기다리는 중) — 창도 런처도 그리지 않는다. */
  assistantOpen?: boolean | null;
  onAssistantOpenChange?: (open: boolean) => void;
}) => {
  const titleId = useId();
  const pipeline: PipelineProjection | null = useMemo(
    () =>
      schema === null || form.projection === null
        ? null
        : projectPipeline(schema, form.projection, form.tree),
    [schema, form],
  );
  const steps = useMemo(() => guideSteps(pipeline), [pipeline]);
  const index = Math.max(
    0,
    steps.findIndex((candidate) => candidate.id === stepId),
  );
  const current = steps[index]!;
  const catalogName: CatalogNames = (catalog, value) =>
    catalogProfiles(catalogs, catalog)?.find(
      (profile) => profile.field_id === value,
    )?.label ?? null;
  // 안내를 떠나는 길(편집기·레시피·원문 열기)은 지금 단계를 지나간 것으로 남긴 뒤 떠난다 — 돌아왔을 때 떠나기 전
  // 단계가 미작성으로 되돌아가지 않는다(5차 리뷰 2). 기록은 화면이 소유하므로 떠난 뒤에도 남는다.
  const leaving =
    <Args extends unknown[]>(go: (...args: Args) => void) =>
    (...args: Args): void => {
      if (pipeline !== null) visit(current.id);
      go(...args);
    };
  const context: CardContext | null =
    pipeline === null || schema === null
      ? null
      : {
          names: pipelineNames(pipeline, catalogName),
          schema,
          tree: form.tree,
          transactions,
          catalogs,
          selectedPointer: undefined,
          revealSignal: undefined,
          onOpenGraph: leaving(onOpenGraph),
          onOpenAdvanced: undefined,
          librarySave: true,
          itemHeads: true,
        };
  const disabled = transactions.disabled;
  // 안내 밖 칸의 오류는 한 번 모아 단계 상태와 이름 단계 본문이 함께 쓴다(최종 리뷰 9).
  const outside = useMemo(
    () => (pipeline === null ? [] : guideOutsideErrors(pipeline)),
    [pipeline],
  );
  const statuses = useMemo(
    () => guideStepStatuses(steps, pipeline, outside),
    [steps, pipeline, outside],
  );
  const [localVisited, setLocalVisited] = useState<ReadonlySet<string>>(() => new Set());
  const visited = visitedProp ?? localVisited;
  const visit = onVisit ?? ((id: string) => setLocalVisited((previous) => new Set(previous).add(id)));
  const visitRef = useCommittedRef(visit);
  // 지금 단계가 바뀌면(버튼·뒤로/앞으로·딥링크·제안 적용 뒤 이동 무엇이든) 떠난 단계를 방문으로 남긴다. 단계는 URL
  // 이 소유하고 방문 기록은 화면(page)이 소유하므로 commit 과 같은 시점(layout effect)에 알린다 — 그리기 전이라 옛
  // 표시가 보이지 않는다(`frontend/docs/development/react-effects.md`, 가이드 재리뷰 6). 스키마가 오기 전의 임시 단계(문서 머리로
  // 떨어진 것)와 목록에서 사라져 대체된 단계는 세지 않는다(`leftStep`).
  const shownStep = useRef<string | null>(null);
  useLayoutEffect(() => {
    if (pipeline === null || current.id === shownStep.current) return;
    const left = leftStep(shownStep.current, steps);
    if (left !== null) visitRef.current(left);
    shownStep.current = current.id;
  }, [pipeline, steps, current.id, visitRef]);
  const states = steps.map((candidate, position) =>
    guideStepState(candidate, statuses[position]!, visited.has(candidate.id)),
  );
  const done = states.filter(
    (state, position) => steps[position]!.kind !== "review" && state === "done",
  ).length;
  const next = steps[index + 1];
  const changed = useChangedLines(source);

  return (
    <section className="strategy-guide" aria-labelledby={titleId}>
      <header className="strategy-guide__header">
        <div className="strategy-guide__heading">
          <h2 id={titleId}>{t("guide.title")}</h2>
          <p>{t("guide.description")}</p>
        </div>
        <div className="strategy-guide__header-actions">
          {status}
          <Button size="small" tone="ghost" onClick={onUndo} disabled={!canUndo}>
            {t("guide.undo")}
          </Button>
          <Button size="small" tone="secondary" onClick={leaving(onOpenEditor)}>
            {t("guide.openEditor")}
          </Button>
        </div>
      </header>
      <nav className="strategy-guide__steps" aria-label={t("guide.steps")}>
        <ol>
          {steps.map((candidate, position) => {
            const state = states[position]!;
            return (
              <li key={candidate.id}>
                <button
                  type="button"
                  aria-current={position === index ? "step" : undefined}
                  data-state={state}
                  // 상태(완료·오류 N)는 이름이 아니라 설명으로 읽는다 — 상태가 바뀔 때마다 단계 이름이 바뀌지
                  // 않게 한다(탭 표식과 같은 방식, 최종 리뷰 7).
                  aria-describedby={state === "todo" ? undefined : `${titleId}-state-${position}`}
                  onClick={() => onStep(candidate.id)}
                >
                  {/* 번호·체크는 목록 순서와 상태 설명이 이미 말한다. 버튼 이름은 단계 이름이다. */}
                  <span className="strategy-guide__step-number" aria-hidden="true">
                    {state === "done" ? <CheckIcon /> : position + 1}
                  </span>
                  <span className="strategy-guide__step-name">{stepName(candidate)}</span>
                  {state === "done" ? (
                    <span id={`${titleId}-state-${position}`} className="sr-only" aria-hidden="true">
                      {t("guide.stepState.done")}
                    </span>
                  ) : null}
                  {state === "error" ? (
                    <span
                      id={`${titleId}-state-${position}`}
                      className="strategy-guide__step-tag"
                      aria-hidden="true"
                    >
                      {tFill("guide.stepState.error", {
                        count: statuses[position]!.errors,
                      })}
                    </span>
                  ) : null}
                </button>
              </li>
            );
          })}
        </ol>
        <p className="strategy-guide__progress">
          {tFill("guide.progress", {
            done,
            total: steps.filter((candidate) => candidate.kind !== "review").length,
          })}
        </p>
      </nav>
      <div className="strategy-guide__body">
        <section
          className="strategy-guide__step"
          aria-labelledby={`${titleId}-step`}
        >
          <header className="strategy-guide__step-head">
            <p className="strategy-guide__step-position">
              {tFill("guide.stepPosition", { current: index + 1, total: steps.length })}
            </p>
            <h3 id={`${titleId}-step`}>{stepName(current)}</h3>
            {disabled !== null ? (
              <Badge tone="warn">{t(`form.disabled.${disabled}`)}</Badge>
            ) : null}
          </header>
          {/* 방금 한 일의 알림("전략 이름 반영됨")은 어느 단계든 머리 바로 아래 같은 줄에 둔다. */}
          <div className="strategy-guide__notices">
            <TransactionFeedbackNote
              feedback={transactions.feedbackFor(GUIDE_OWNER)}
              owner={GUIDE_OWNER}
            />
            <TransactionFeedbackNote
              feedback={transactions.feedbackFor("pipeline")}
              owner="pipeline"
            />
            <TransactionFeedbackNote
              feedback={transactions.feedbackFor("library")}
              owner="library"
            />
          </div>
          <div className="strategy-guide__step-body">
            {context === null || pipeline === null ? (
              <p className="strategy-guide__hint" role="status">
                {t(form.firstParsePending ? "form.panel.firstParsePending" : "form.panel.loading")}
              </p>
            ) : current.kind === "document" ? (
              <DocumentStep
                pipeline={pipeline}
                context={context}
                outside={outside}
                onReview={() => onStep("review")}
                onOpenSourceAt={onOpenSourceAt === undefined ? undefined : leaving(onOpenSourceAt)}
              />
            ) : current.kind === "stage" ? (
              <StageStep
                step={current}
                pipeline={pipeline}
                context={context}
                snippetSource={snippetSource}
                projection={form.projection}
              />
            ) : (
              <ReviewStep
                steps={steps}
                parts={strategySummaryParts(pipeline, catalogName)}
                sections={review}
                onStep={onStep}
              />
            )}
          </div>
          <footer className="strategy-guide__footer">
            <Button
              tone="ghost"
              disabled={index === 0}
              onClick={() => onStep(steps[index - 1]!.id)}
            >
              {t("guide.previous")}
            </Button>
            {next === undefined ? (
              current.kind === "review" && reviewActions !== undefined ? (
                <div className="strategy-guide__next">{reviewActions}</div>
              ) : null
            ) : (
              <div className="strategy-guide__next">
                <span className="strategy-guide__hint" aria-hidden="true">
                  {tFill("guide.nextStep", { name: stepName(next) })}
                </span>
                <Button tone="primary" onClick={() => onStep(next.id)}>
                  {t("guide.next")}
                </Button>
              </div>
            )}
          </footer>
        </section>
        <div className="strategy-guide__side">
          <YamlPreview source={source} changed={changed} />
        </div>
      </div>
      {assistant === undefined || assistantOpen === null ? null : (
        <FloatingWindow
          title={t("guide.side.assistant")}
          open={assistantOpen}
          onOpenChange={(open) => onAssistantOpenChange?.(open)}
          storageKey={ASSISTANT_WINDOW_STORAGE_KEY}
          launcherLabel={t("guide.assistant.open")}
          minimizeLabel={t("guide.assistant.minimize")}
        >
          {assistant(current)}
        </FloatingWindow>
      )}
    </section>
  );
};

const CheckIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" aria-hidden="true">
    <path d="M5 12l5 5L20 7" />
  </svg>
);

/**
 * 확인 단계: 단계마다 문서에 들어간 내용을 라벨-값 목록으로 보이고 그 단계로 가는 길을 둔다. 값은 한 문장 요약과
 * 같은 조각(`strategySummaryParts`)이라 뜻을 다시 조립하지 않는다. 그 아래 화면이 준 하위 카드(문제·미리보기)를 둔다.
 */
const ReviewStep = ({
  steps,
  parts,
  sections,
  onStep,
}: {
  steps: readonly GuideStep[];
  parts: readonly StageSummaryParts[];
  sections: readonly GuideReviewSection[];
  onStep: (id: string) => void;
}) => {
  const summaryId = useId();
  const rows = steps.flatMap((step) => {
    if (step.kind !== "stage") return [];
    const stage = parts.find((candidate) => candidate.stage === step.stage);
    const values = [
      ...(stage?.lists ?? [])
        .filter((list) => step.listPointers.includes(list.pointer))
        .flatMap((list) => list.parts),
      ...(step.listOnly ? [] : (stage?.cards ?? [])),
    ];
    return [{ step, values }];
  });
  return (
    <>
      <section className="strategy-guide__review-card" aria-labelledby={summaryId}>
        <h4 id={summaryId}>{t("guide.review.summary")}</h4>
        <dl className="strategy-guide__review-list">
          {rows.map(({ step, values }) => (
            <div key={step.id} className="strategy-guide__review-row">
              <dt>{stepName(step)}</dt>
              <dd>
                {values.length === 0 ? (
                  <span className="strategy-guide__hint">{t("guide.review.default")}</span>
                ) : (
                  <ul>
                    {/* 조각 문장은 겹칠 수 있어 키로 쓰지 않는다 — 단계와 조각 순서가 키다(한정 리뷰 6). */}
                    {values.map((value, position) => (
                      <li key={`${step.id}:${position}`}>{value}</li>
                    ))}
                  </ul>
                )}
              </dd>
              <dd className="strategy-guide__review-edit">
                <Button
                  size="small"
                  tone="ghost"
                  aria-label={tFill("guide.review.edit.named", { name: stepName(step) })}
                  onClick={() => onStep(step.id)}
                >
                  {t("guide.review.edit")}
                </Button>
              </dd>
            </div>
          ))}
        </dl>
      </section>
      {sections.map((section) => (
        <section
          key={section.id}
          className="strategy-guide__review-card"
          aria-labelledby={`${summaryId}-${section.id}`}
        >
          <h4 id={`${summaryId}-${section.id}`}>{section.title}</h4>
          {section.content ?? (
            <p className="strategy-guide__hint" role="status">
              {section.empty}
            </p>
          )}
        </section>
      ))}
    </>
  );
};

const DocumentStep = ({
  pipeline,
  context,
  outside,
  onReview,
  onOpenSourceAt,
}: {
  pipeline: PipelineProjection;
  context: CardContext;
  outside: readonly DocumentDiagnostic[];
  onReview: () => void;
  onOpenSourceAt: ((pointer: string) => void) | undefined;
}) => {
  const section = pipelineDocumentProperties(pipeline);
  // `outside`: 이 단계가 세는, 안내에 고칠 자리가 없는 칸의 오류(SoT 3차 경미 3). 숫자만 세고 문장을 숨기면
  // "오류 N"이 왜 붙었는지 알 수 없다. 문장은 backend 진단 그대로다.
  return (
    <>
      <p className="strategy-guide__hint">{t("guide.document.description")}</p>
      {outside.length === 0 ? null : (
        <section className="strategy-guide__outside" aria-label={t("guide.document.outside.title")}>
          <p className="strategy-guide__outside-title">{t("guide.document.outside.title")}</p>
          <ul>
            {outside.map((diagnostic, position) => (
              <li key={`${diagnostic.pointer}:${diagnostic.code}:${position}`}>
                {diagnostic.message}
                {onOpenSourceAt === undefined ? null : (
                  <>
                    {" "}
                    <Button
                      size="small"
                      tone="ghost"
                      onClick={() => onOpenSourceAt(diagnostic.pointer)}
                    >
                      {t("guide.document.outside.editor")}
                    </Button>
                  </>
                )}
              </li>
            ))}
          </ul>
          <p className="strategy-guide__hint">
            {t("guide.document.outside.hint")}{" "}
            <Button size="small" tone="ghost" onClick={onReview}>
              {t("guide.document.outside.review")}
            </Button>
          </p>
        </section>
      )}
      {section === null ? null : (
        <fieldset
          className="strategy-guide__properties"
          disabled={context.transactions.disabled !== null}
        >
          <legend className="sr-only">{t("guide.step.document")}</legend>
          <FormFieldsEditor
            section={section}
            transactions={context.transactions}
            catalogs={context.catalogs}
            owner={GUIDE_OWNER}
            names={context.names}
            showIdentifiers={false}
            requirementTags
          />
        </fieldset>
      )}
    </>
  );
};

const StageStep = ({
  step,
  pipeline,
  context,
  snippetSource,
  projection,
}: {
  step: Extract<GuideStep, { kind: "stage" }>;
  pipeline: PipelineProjection;
  context: CardContext;
  snippetSource: SnippetCatalogSource;
  projection: FormProjection | null;
}) => {
  const stage = pipeline.stages.find((candidate) => candidate.stage === step.stage);
  const lists = (stage?.lists ?? []).filter((list) =>
    step.listPointers.includes(list.pointer),
  );
  const describe = step.split
    ? tOptional(`guide.step.${step.stage}.description`)
    : tDescription(`strategy.stage.${step.stage}`);
  return (
    <fieldset
      className="strategy-guide__stage"
      disabled={context.transactions.disabled !== null}
    >
      <legend className="sr-only">{tName(`strategy.stage.${step.stage}`)}</legend>
      {describe === null ? null : <p className="strategy-guide__hint">{describe}</p>}
      {step.listOnly
        ? lists.map((list) => (
            <FactorSources
              key={list.pointer}
              list={list}
              context={context}
              snippetSource={snippetSource}
              projection={projection}
            />
          ))
        : null}
      {lists.map((list) => (
        <StageList
          key={list.pointer}
          list={list}
          context={context}
          // 목록 설명(거르기 규칙이면 "모두 만족하는 종목만 남습니다.")은 스키마 설명 키가 정본이다.
          note={tDescription(list.descriptionKey)}
        />
      ))}
      <Cards cards={step.primary} context={context} />
      {step.more.length === 0 ? null : (
        <details className="ui-disclosure strategy-guide__more">
          <summary>
            {tFill("guide.more", { count: step.more.length })}
          </summary>
          <Cards cards={step.more} context={context} />
        </details>
      )}
      {!step.listOnly && step.primary.length === 0 && step.more.length === 0 && lists.length === 0 ? (
        <p className="strategy-guide__hint">{t("guide.stage.empty")}</p>
      ) : null}
    </fieldset>
  );
};

const Cards = ({
  cards,
  context,
}: {
  cards: readonly PipelineCard[];
  context: CardContext;
}) => (
  <>
    {cards.map((card) => (
      <SentenceCard
        key={card.pointer}
        label={tName(card.rows[0]!.field.descriptionKey) ?? ""}
        rows={card.rows}
        template={cardTemplate(
          card.rows.map((row) => row.field),
          card.rows[0]!.field.descriptionKey,
        )}
        context={context}
      />
    ))}
  </>
);

/** 팩터를 고르는 곳: 카탈로그(backend 레지스트리)와 내 팩터(라이브러리, US-CS-08). */
const FactorSources = ({
  list,
  context,
  snippetSource,
  projection,
}: {
  list: FormListSection;
  context: CardContext;
  snippetSource: SnippetCatalogSource;
  projection: FormProjection | null;
}) => {
  const [source, setSource] = useState<"catalog" | "mine">("catalog");
  return (
    <>
      <div className="strategy-guide__chips" role="group" aria-label={t("library.tabs")}>
        {(["catalog", "mine"] as const).map((candidate) => (
          <button
            key={candidate}
            type="button"
            className="strategy-guide__chip"
            aria-pressed={source === candidate}
            onClick={() => setSource(candidate)}
          >
            {t(`library.tab.${candidate}`)}
          </button>
        ))}
      </div>
      {source === "catalog" ? (
        <FactorPicker list={list} context={context} snippetSource={snippetSource} />
      ) : (
        <LibraryFactorPicker context={context} projection={projection} />
      )}
    </>
  );
};

/**
 * 분류 칩과 팩터 목록. 바로 쓸 수 있는(`implemented`) 팩터만 담기가 켜지고, 준비 중·데이터 없음은 이유와
 * 함께 막는다. 담으면 아래 목록 카드에 항목이 생긴다.
 */
const FactorPicker = ({
  list,
  context,
  snippetSource,
}: {
  list: FormListSection;
  context: CardContext;
  snippetSource: SnippetCatalogSource;
}) => {
  const listId = useId();
  const snippets = useMemo(
    () => buildCanonicalSnippetCatalog(snippetSource),
    [snippetSource],
  );
  const groups = useMemo(
    () => groupFactors(snippetSource.factors),
    [snippetSource.factors],
  );
  const [chosen, setChosen] = useState<FactorCategory | null>(null);
  const category = chosen ?? groups[0]?.category ?? null;
  const shown = groups.find((group) => group.category === category)?.factors ?? [];
  if (snippetSource.status !== "ready")
    return (
      <p className="strategy-guide__hint" role="status">
        {t(
          snippetSource.status === "loading"
            ? "guide.factors.loading"
            : "guide.factors.unavailable",
        )}
      </p>
    );
  return (
    <div className="strategy-guide__factors">
      <div
        className="strategy-guide__chips"
        role="group"
        aria-label={t("guide.factors.categories")}
      >
        {groups.map((group) => (
          <button
            key={group.category}
            type="button"
            className="strategy-guide__chip"
            aria-pressed={group.category === category}
            aria-controls={listId}
            onClick={() => setChosen(group.category)}
          >
            {tCode(`guide.factors.category.${group.category}`, group.category)}{" "}
            <span className="strategy-guide__count">{group.factors.length}</span>
          </button>
        ))}
      </div>
      <ul id={listId} className="strategy-guide__factor-list">
        {shown.map((factor) => (
          <FactorRow
            key={factor.factor_id}
            factor={factor}
            list={list}
            context={context}
            snippets={snippets}
          />
        ))}
      </ul>
      <p className="strategy-guide__hint">{t("guide.factors.custom")}</p>
    </div>
  );
};

const FactorRow = ({
  factor,
  list,
  context,
  snippets,
}: {
  factor: FactorDefinition;
  list: FormListSection;
  context: CardContext;
  snippets: ReturnType<typeof buildCanonicalSnippetCatalog>;
}) => {
  const reasonId = useId();
  const addition = factorAddition(factor, snippets, list);
  return (
    <li className="strategy-guide__factor">
      <div>
        <strong>{factor.label}</strong>{" "}
        <Badge tone={factor.availability === "implemented" ? "ok" : "neutral"}>
          {tCode(`guide.factors.availability.${factor.availability}`, factor.availability)}
        </Badge>
        <p>{factor.description}</p>
      </div>
      <div className="strategy-guide__factor-action">
        <Button
          size="small"
          disabled={addition.status !== "ready" || context.transactions.settling}
          aria-describedby={addition.status === "ready" ? undefined : reasonId}
          aria-label={`${factor.label} · ${t("guide.factors.add")}`}
          onClick={() => {
            if (addition.status === "ready")
              context.transactions.apply(
                addition.operation,
                factor.label,
                GUIDE_OWNER,
                NO_FOCUS,
              );
          }}
        >
          {t("guide.factors.add")}
        </Button>
        {addition.status === "ready" ? null : (
          <span id={reasonId} className="strategy-guide__hint">
            {t(`guide.factors.blocked.${addition.reason}`)}
          </span>
        )}
      </div>
    </li>
  );
};

/**
 * 방금 바뀐 줄. 원문이 바뀌면 렌더 중에 직전 원문을 갈아 끼운다(effect 로 미루면 한 프레임 옛 강조가 남는다).
 * 미리보기 본문과 미리보기 탭의 "N줄 바뀜" 표식이 같은 집합을 읽는다.
 */
const useChangedLines = (source: string): ReadonlySet<number> => {
  const [tracked, setTracked] = useState({ previous: source, current: source });
  if (tracked.current !== source)
    setTracked({ previous: tracked.current, current: source });
  const { previous, current } = tracked;
  return useMemo(() => changedLines(previous, current), [previous, current]);
};

/** 만들어지는 YAML 을 읽기 전용으로 보이고, 방금 바뀐 줄을 표시한다. */
const YamlPreview = ({
  source,
  changed,
}: {
  source: string;
  changed: ReadonlySet<number>;
}) => {
  const lines = source.split("\n");
  return (
    <aside className="strategy-guide__preview" aria-label={t("guide.preview")}>
      <h3>{t("guide.preview")}</h3>
      <p className="strategy-guide__hint">{t("guide.preview.description")}</p>
      <pre tabIndex={0} aria-label={t("guide.preview.source")}>
        {lines.map((line, index) => (
          <span
            key={index}
            className={changed.has(index) ? "strategy-guide__line strategy-guide__line--changed" : "strategy-guide__line"}
          >
            {changed.has(index) ? (
              <span className="sr-only">{t("guide.preview.changed")} </span>
            ) : null}
            {line}
            {"\n"}
          </span>
        ))}
      </pre>
    </aside>
  );
};
