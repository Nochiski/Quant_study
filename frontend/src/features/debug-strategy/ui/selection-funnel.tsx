import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";

import { useFieldNames } from "../../../entities/dataset";
import { readNodeExpression, strategyDocumentQuery } from "../../../entities/strategy";
import { strategyWorkbenchApi, type SelectionFunnelResponse } from "../../../shared/api";
import { t, tFill } from "../../../shared/config";
import { Button } from "../../../shared/ui";
import type { StrategyDebuggerContext } from "../model/strategy-trace";
import "./selection-funnel.css";

const STAGES = ["universe", "filtered", "scored", "above_threshold", "selected"] as const;

const count = (value: number): string =>
  value.toLocaleString("ko-KR", { maximumFractionDigits: 1 });

/**
 * 선정 미리보기의 통과 수: 단계 · 조건을 지날 때마다 남는 종목 수의 하루 평균. 수는 backend 가 실행 계획의
 * 판정과 평가기의 조건 값에서 센 것이고 여기서는 표로 놓기만 한다. 백테스트와 같은 계산을 한 번 돌리므로
 * 사용자가 누를 때만 부른다.
 */
export const SelectionFunnel = ({ context }: { context: StrategyDebuggerContext | null }) => {
  const titleId = useId();
  const [requested, setRequested] = useState<string | null>(null);
  const identity =
    context === null
      ? null
      : JSON.stringify([context.specHash, context.environment, context.parameterValues ?? {}]);
  const active = identity !== null && requested === identity;
  const funnel = useQuery({
    queryKey: ["strategy-selection-funnel", identity],
    queryFn: ({ signal }): Promise<SelectionFunnelResponse> =>
      strategyWorkbenchApi.traceSelectionFunnel(
        {
          strategy_source: context!.strategySource,
          environment: context!.environment,
          parameter_values: context!.parameterValues ?? {},
        },
        signal,
      ),
    enabled: active,
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
  const source = context?.strategySource;
  const saved = useQuery({
    ...strategyDocumentQuery(
      source?.kind === "saved_revision" ? source.strategy_id : "",
      source?.kind === "saved_revision" ? source.revision : 1,
    ),
    enabled: active && source?.kind === "saved_revision",
  });
  const spec = source?.kind === "inline_draft" ? source.spec : saved.data?.spec;
  const fieldName = useFieldNames();
  const data = active ? funnel.data : undefined;
  const factor = spec?.factors?.find((item) => item.factor_id === data?.condition_factor_id);
  return (
    <section className="selection-funnel" aria-labelledby={titleId}>
      <h4 id={titleId}>{t("strategy.funnel.title")}</h4>
      <p className="strategy-preview__hint">{t("strategy.funnel.description")}</p>
      <Button
        size="small"
        disabled={identity === null || (active && funnel.isFetching)}
        onClick={() => {
          if (active) void funnel.refetch();
          else setRequested(identity);
        }}
      >
        {t("strategy.funnel.run")}
      </Button>
      {active && funnel.isFetching ? <p role="status">{t("strategy.funnel.loading")}</p> : null}
      {active && funnel.isError ? <p role="alert">{t("strategy.funnel.error")}</p> : null}
      {data === undefined ? null : data.stages == null ? (
        <p>{t("strategy.funnel.empty")}</p>
      ) : (
        <>
          <table>
            <caption>
              {tFill("strategy.funnel.sample", {
                total: data.frame_count,
                sampled: data.sampled_frames,
              })}
            </caption>
            <thead>
              <tr>
                <th scope="col">{t("strategy.funnel.step")}</th>
                <th scope="col">{t("strategy.funnel.count")}</th>
              </tr>
            </thead>
            <tbody>
              {STAGES.map((stage) => (
                <tr key={stage}>
                  <th scope="row">
                    {stage === "selected" && data.holds_positions
                      ? t("strategy.funnel.stage.held")
                      : t(`strategy.funnel.stage.${stage}`)}
                  </th>
                  <td>{count(data.stages![stage])}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {data.conditions.length === 0 ? null : (
            <table>
              <caption>
                {tFill("strategy.funnel.conditions", {
                  factor: factor?.label || data.condition_factor_id || "",
                  sampled: data.condition_sampled_frames,
                })}
              </caption>
              <thead>
                <tr>
                  <th scope="col">{t("strategy.funnel.step")}</th>
                  <th scope="col">{t("strategy.funnel.count")}</th>
                </tr>
              </thead>
              <tbody>
                {data.condition_base == null ? null : (
                  <tr>
                    <th scope="row">{t("strategy.funnel.stage.filtered")}</th>
                    <td>{count(data.condition_base)}</td>
                  </tr>
                )}
                {data.conditions.map((condition, index) => (
                  <tr key={`${index}:${condition.node_id}`}>
                    <th scope="row">
                      {tFill("strategy.funnel.condition", {
                        index: index + 1,
                        expression:
                          factor === undefined
                            ? condition.node_id
                            : readNodeExpression(factor.graph, condition.node_id, {
                                field: fieldName,
                              }),
                      })}
                    </th>
                    <td>{count(condition.passed)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </section>
  );
};
