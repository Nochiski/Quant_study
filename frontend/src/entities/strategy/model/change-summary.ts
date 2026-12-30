import type { DiffEntry, FactorConditions, StrategySpec } from "../../../shared/api";
import { t, tFill, tOptional } from "../../../shared/config";
import { readNodeExpression, type ExpressionNames } from "./node-expression";

/** 「바꾼 것」 한 줄: 어느 단계의(`area`) 무엇이 어떻게 바뀌었나(`text`). */
export type ChangeItem = { area: string; text: string };

export type ChangeContext = {
  base: StrategySpec;
  target: StrategySpec;
  /** 두 문서의 조건 분해(`explainStrategy`). 없으면 그래프 변경을 조건 단위로 말하지 못한다. */
  conditions: {
    base: readonly FactorConditions[];
    target: readonly FactorConditions[];
  } | null;
  names: ExpressionNames;
};

/** 문서 최상위 칸 → 필드 이름 문구의 접두(`strategy.field.<접두>.<칸>`)와 단계 이름. */
const SECTIONS: Readonly<Record<string, { stem: string; area: () => string }>> = {
  eligibility: { stem: "eligibility_step", area: () => t("strategy.stage.eligibility") },
  factors: { stem: "factor_signal", area: () => t("strategy.stage.signal") },
  signal: { stem: "signal_step", area: () => t("strategy.stage.signal") },
  portfolio: { stem: "portfolio_step", area: () => t("strategy.stage.portfolio") },
  risk: { stem: "risk_step", area: () => t("strategy.stage.risk") },
  exit: { stem: "exit_step", area: () => t("strategy.section.exit") },
  parameters: { stem: "parameter", area: () => t("strategy.change.area.parameters") },
};

const areaOf = (section: string): string =>
  SECTIONS[section]?.area() ?? t("strategy.change.area.document");

/** 단계 안의 칸은 필드 이름, 문서 머리의 칸(제목 · 설명)은 섹션 이름으로 읽는다. 모르면 원문 그대로다. */
const fieldName = (section: string, name: string): string =>
  tOptional(`strategy.field.${SECTIONS[section]?.stem ?? section}.${name}`) ??
  (SECTIONS[section] === undefined ? tOptional(`strategy.section.${name}`) : null) ??
  name;

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/**
 * 의미 차이 목록을 단계별 「바꾼 것」 줄로 옮긴다. 차이 자체는 backend 가 계산했고 여기서는 포인터를
 * 문장으로 읽기만 한다. 팩터 그래프의 차이는 노드 단위가 아니라 조건 단위(추가 · 삭제)로 묶고, 조건으로
 * 나눌 수 없으면 식 전체의 이전 → 이후를 말한다.
 */
export const summarizeChanges = (
  entries: readonly DiffEntry[],
  context: ChangeContext,
): ChangeItem[] => {
  const { base, target, names } = context;
  const baseFactors = base.factors ?? [];
  const targetFactors = target.factors ?? [];
  const factorLabel = (index: number): string => {
    const factor = targetFactors[index] ?? baseFactors[index];
    return factor?.label || factor?.factor_id || String(index);
  };
  const labelOfFactorId = (id: unknown): string | null => {
    const factor = [...targetFactors, ...baseFactors].find((item) => item.factor_id === id);
    return factor === undefined ? null : factor.label || factor.factor_id;
  };
  const valueText = (section: string, name: string, value: unknown): string => {
    if (typeof value === "string") {
      const stem = `strategy.field.${SECTIONS[section]?.stem ?? section}.${name}.value.${value}`;
      return tOptional(stem) ?? labelOfFactorId(value) ?? value;
    }
    return isRecord(value) || Array.isArray(value) ? JSON.stringify(value) : String(value);
  };
  const ruleText = (rule: unknown): string => {
    if (!isRecord(rule) || typeof rule.field_id !== "string") return JSON.stringify(rule);
    const operator = tOptional(`strategy.change.rule.${String(rule.operator)}`);
    return operator === null
      ? JSON.stringify(rule)
      : `${names.field(rule.field_id) ?? rule.field_id} ${operator} ${String(rule.value)}`;
  };
  const scalar = (label: string, entry: DiffEntry, section: string, name: string): string =>
    entry.kind === "added"
      ? tFill("strategy.change.added", { name: label, after: valueText(section, name, entry.after) })
      : entry.kind === "removed"
        ? tFill("strategy.change.removed", {
            name: label,
            before: valueText(section, name, entry.before),
          })
        : tFill("strategy.change.changed", {
            name: label,
            before: valueText(section, name, entry.before),
            after: valueText(section, name, entry.after),
          });

  type Factor = (typeof baseFactors)[number];
  const graphText = (before: Factor | undefined, after: Factor | undefined): string[] => {
    const named = after ?? before;
    const label = named?.label || named?.factor_id || "";
    if (before === undefined || after === undefined)
      return [tFill("strategy.change.graph", { factor: label })];
    const conditionsOf = (list: readonly FactorConditions[] | undefined, id: string) =>
      list?.find((item) => item.factor_id === id)?.conditions ?? [];
    const beforeConditions = conditionsOf(context.conditions?.base, before.factor_id);
    const afterConditions = conditionsOf(context.conditions?.target, after.factor_id);
    if (beforeConditions.length > 0 || afterConditions.length > 0) {
      const had = new Set(beforeConditions.map((item) => item.fingerprint));
      const has = new Set(afterConditions.map((item) => item.fingerprint));
      const lines = [
        ...afterConditions
          .filter((item) => !had.has(item.fingerprint))
          .map((item) =>
            tFill("strategy.change.conditionAdded", {
              factor: label,
              condition: readNodeExpression(after.graph, item.node_id, names),
            }),
          ),
        ...beforeConditions
          .filter((item) => !has.has(item.fingerprint))
          .map((item) =>
            tFill("strategy.change.conditionRemoved", {
              factor: label,
              condition: readNodeExpression(before.graph, item.node_id, names),
            }),
          ),
      ];
      if (lines.length > 0) return lines;
    }
    const beforeText = readNodeExpression(before.graph, before.graph.output_node_id, names);
    const afterText = readNodeExpression(after.graph, after.graph.output_node_id, names);
    return [
      beforeText === afterText
        ? tFill("strategy.change.graph", { factor: label })
        : tFill("strategy.change.changed", { name: label, before: beforeText, after: afterText }),
    ];
  };

  // 의미 차이의 포인터는 배열 위치다. 팩터를 더하거나 지우면 뒤 팩터의 위치가 밀려, 위치로 읽으면 다른
  // 팩터의 이름으로 말하게 된다. 팩터 id 가 위치마다 같을 때만 위치로 읽고, 아니면 id 로 짝지어 읽는다.
  const factorsAligned =
    baseFactors.length === targetFactors.length &&
    baseFactors.every((factor, index) => factor.factor_id === targetFactors[index]?.factor_id);
  const factorChangesById = (): string[] => {
    const before = new Map(baseFactors.map((factor) => [factor.factor_id, factor]));
    const after = new Map(targetFactors.map((factor) => [factor.factor_id, factor]));
    const nameOf = (factor: Factor) => factor.label || factor.factor_id;
    const lines: string[] = [];
    for (const factor of targetFactors)
      if (!before.has(factor.factor_id))
        lines.push(tFill("strategy.change.factorAdded", { factor: nameOf(factor) }));
    for (const factor of baseFactors)
      if (!after.has(factor.factor_id))
        lines.push(tFill("strategy.change.factorRemoved", { factor: nameOf(factor) }));
    for (const factor of targetFactors) {
      const previous = before.get(factor.factor_id);
      if (previous === undefined) continue;
      const fields = new Set([...Object.keys(previous), ...Object.keys(factor)]);
      for (const name of fields) {
        if (name === "graph" || name === "factor_id") continue;
        const was = (previous as Record<string, unknown>)[name];
        const now = (factor as Record<string, unknown>)[name];
        if (JSON.stringify(was) !== JSON.stringify(now))
          lines.push(
            tFill("strategy.change.changed", {
              name: `${nameOf(factor)} · ${fieldName("factors", name)}`,
              before: valueText("factors", name, was),
              after: valueText("factors", name, now),
            }),
          );
      }
      if (JSON.stringify(previous.graph) !== JSON.stringify(factor.graph))
        lines.push(...graphText(previous, factor));
    }
    return lines;
  };
  // 거르기 규칙에는 id 가 없다. 개수가 같으면 위치로 읽고, 달라졌으면 규칙 문장으로 견줘 빠진 것 · 새로
  // 생긴 것을 말한다(같은 문장이 여럿이면 개수만큼 센다).
  const baseRules = base.eligibility?.rules ?? [];
  const targetRules = target.eligibility?.rules ?? [];
  const rulesAligned = baseRules.length === targetRules.length;
  const ruleChangesByContent = (): string[] => {
    const before = baseRules.map(ruleText);
    const after = targetRules.map(ruleText);
    const remaining = [...before];
    const added = after.filter((text) => {
      const index = remaining.indexOf(text);
      if (index === -1) return true;
      remaining.splice(index, 1);
      return false;
    });
    return [
      ...added.map((rule) => tFill("strategy.change.ruleAdded", { rule })),
      ...remaining.map((rule) => tFill("strategy.change.ruleRemoved", { rule })),
    ];
  };

  const items: ChangeItem[] = [];
  const seen = new Set<string>();
  const once = (key: string): boolean => {
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  };
  for (const entry of entries) {
    const [section = "", second, third] = entry.pointer.split("/").slice(1);
    const area = areaOf(section);
    if (section === "factors" && second !== undefined && !factorsAligned) {
      if (once("factors")) items.push(...factorChangesById().map((text) => ({ area, text })));
      continue;
    }
    if (section === "factors" && second !== undefined) {
      const index = Number(second);
      if (third === undefined) {
        const factor = (entry.kind === "removed" ? baseFactors : targetFactors)[index];
        items.push({
          area,
          text: tFill(
            entry.kind === "removed" ? "strategy.change.factorRemoved" : "strategy.change.factorAdded",
            { factor: factor?.label || factor?.factor_id || second },
          ),
        });
      } else if (third === "graph") {
        if (once(`graph:${index}`))
          items.push(
            ...graphText(baseFactors[index], targetFactors[index]).map((text) => ({ area, text })),
          );
      } else {
        const label = `${factorLabel(index)} · ${fieldName(section, third)}`;
        items.push({ area, text: scalar(label, entry, section, third) });
      }
      continue;
    }
    if (section === "eligibility" && second === "rules" && third !== undefined && !rulesAligned) {
      if (once("rules")) items.push(...ruleChangesByContent().map((text) => ({ area, text })));
      continue;
    }
    if (section === "eligibility" && second === "rules" && third !== undefined) {
      if (!once(`rule:${third}`)) continue;
      const index = Number(third);
      const before = base.eligibility?.rules?.[index];
      const after = target.eligibility?.rules?.[index];
      items.push({
        area,
        text:
          before === undefined
            ? tFill("strategy.change.ruleAdded", { rule: ruleText(after) })
            : after === undefined
              ? tFill("strategy.change.ruleRemoved", { rule: ruleText(before) })
              : tFill("strategy.change.ruleChanged", {
                  before: ruleText(before),
                  after: ruleText(after),
                }),
      });
      continue;
    }
    const name = second ?? section;
    items.push({ area, text: scalar(fieldName(section, name), entry, section, name) });
  }
  return items;
};
