import type { ReactNode } from "react";

import type {
  AccountReport,
  MarketReferenceSeries,
  MetricDefinition,
  MetricValue,
} from "../../../shared/api";
import { t, tFill } from "../../../shared/config";
import { SignedValue } from "../../../shared/ui";
import {
  metricPlainCopy,
  metricUnavailableCopy,
  type ResultLayoutMetricId,
} from "../model/metric-copy";
import { formatMetric } from "../model/metric-format";
import {
  MetricCell,
  SignedMetricCell,
  type MetricExplanation,
} from "./backtest-metrics";

/** 결과 화면 각 구역이 같은 전체 구간(FULL) 지표를 읽는 창구. 값은 서버 응답 그대로다. */
export type ResultMetrics = {
  metric: (metricId: ResultLayoutMetricId) => MetricValue | undefined;
  definition: (metricId: ResultLayoutMetricId) => MetricDefinition | undefined;
  explanationFor: (metric: MetricValue) => MetricExplanation | null;
};

const money = (value: number) =>
  `₩${value.toLocaleString("ko-KR", { maximumFractionDigits: 0 })}`;

/**
 * 지표 카드 하나. 제목은 i18n 이 소유하는 쉬운 이름이고 그 아래에 한 줄 뜻을 둔다(결과 설명 spec R4). 쉬운 이름이
 * 없는 지표는 registry `label` 을 제목으로 쓴다.
 */
const SummaryCard = ({
  metricId,
  metrics,
  signed,
  note,
  alsoExplains = [],
}: {
  metricId: ResultLayoutMetricId;
  metrics: ResultMetrics;
  signed: boolean;
  note?: ReactNode;
  /** 곁들여 보이는 지표(예: 샤프 옆의 표준오차)의 쉬운 이름·뜻도 같은 카드에 둔다. */
  alsoExplains?: readonly ResultLayoutMetricId[];
}) => {
  const metric = metrics.metric(metricId);
  const definition = metrics.definition(metricId);
  if (metric === undefined || definition === undefined) return null;
  const plain = metricPlainCopy(metricId);
  const Cell = signed ? SignedMetricCell : MetricCell;
  return (
    <div>
      <span>{plain?.name ?? definition.label}</span>
      <Cell
        definition={definition}
        explanation={metrics.explanationFor(metric)}
        metric={metric}
      />
      {note ? <p className="metric-highlights__note">{note}</p> : null}
      {plain === null && alsoExplains.length === 0 ? null : (
        // 긴 설명은 접어 둔다 — 숫자를 먼저 읽고, 뜻이 궁금할 때만 편다.
        <details className="ui-disclosure metric-highlights__explain">
          <summary>{t("backtest.summary.explain")}</summary>
          {plain === null ? null : (
            <p className="metric-highlights__plain">{plain.description}</p>
          )}
          {alsoExplains.map(metricPlainCopy).map((copy, index) =>
            copy === null ? null : (
              <p className="metric-highlights__plain" key={index}>
                <dfn>{copy.name}</dfn> {copy.description}
              </p>
            ),
          )}
        </details>
      )}
    </div>
  );
};

/**
 * "결과 한눈에"(RD-07-A). 총수익률·벤치마크 대비·샤프·최대 낙폭·최종 평가액을 맨 위에 둔다.
 * 수익 방향이 있는 값만 부호·색을 붙이고, 곁들이는 값(벤치마크·오차·회복 기간)도 서버 지표를 그대로 쓴다.
 */
export const ResultSummary = ({
  id,
  metrics,
  account,
  references = [],
}: {
  id: string;
  metrics: ResultMetrics;
  /** 계좌 보고서의 요약. 아직 없거나 계산할 수 없으면 최종 평가액 카드를 두지 않는다. */
  account: AccountReport["summary"] | undefined;
  /** 같은 기간 시장 지수. 그 지수의 최대 낙폭을 전략 최대 낙폭 옆에 둔다(값은 backend 지표 그대로). */
  references?: readonly MarketReferenceSeries[];
}) => {
  const benchmark = metrics.metric("benchmark_return");
  const benchmarkDefinition = metrics.definition("benchmark_return");
  const error = metrics.metric("sharpe_standard_error");
  const errorDefinition = metrics.definition("sharpe_standard_error");
  const recovery = metrics.metric("max_drawdown_recovery_sessions");
  const drawdownDefinition = metrics.definition("max_drawdown");
  const indexDrawdowns = references.flatMap((reference) => {
    const value = reference.metrics.find((item) => item.metric_id === "max_drawdown");
    return value?.value == null || drawdownDefinition === undefined
      ? []
      : [
          {
            name: reference.index_name,
            value: value.value,
            magnitude: formatMetric({ ...value, value: Math.abs(value.value) }, drawdownDefinition),
          },
        ];
  });
  return (
    <section
      id={id}
      tabIndex={-1}
      className="result-summary"
      aria-label={t("backtest.summary.title")}
    >
      <h4>{t("backtest.summary.title")}</h4>
      <div className="metric-highlights">
        <SummaryCard
          metricId="total_return"
          metrics={metrics}
          signed
          note={
            benchmark?.value != null && benchmarkDefinition ? (
              <>
                {t("backtest.summary.benchmark")}{" "}
                <SignedValue
                  value={benchmark.value}
                  magnitude={formatMetric(
                    { ...benchmark, value: Math.abs(benchmark.value) },
                    benchmarkDefinition,
                  )}
                />
              </>
            ) : null
          }
        />
        <SummaryCard metricId="excess_return" metrics={metrics} signed />
        <SummaryCard
          metricId="sharpe"
          metrics={metrics}
          signed={false}
          alsoExplains={["sharpe_standard_error"]}
          note={
            error?.value != null && errorDefinition
              ? tFill("backtest.summary.sharpeError", {
                  value: formatMetric(error, errorDefinition),
                })
              : null
          }
        />
        <SummaryCard
          metricId="max_drawdown"
          metrics={metrics}
          signed
          note={
            <>
              {recovery === undefined
                ? null
                : recovery.value !== null
                  ? tFill("backtest.summary.recovery", {
                      sessions: recovery.value.toFixed(0),
                    })
                  : recovery.unavailable_reason
                    ? metricUnavailableCopy(recovery.unavailable_reason)
                    : null}
              {indexDrawdowns.length > 0 ? (
                <>
                  <br />
                  {t("backtest.summary.indexDrawdowns")}{" "}
                  {indexDrawdowns.map((item, index) => (
                    <span key={item.name}>
                      {index > 0 ? " · " : null}
                      {item.name} <SignedValue value={item.value} magnitude={item.magnitude} />
                    </span>
                  ))}
                </>
              ) : null}
            </>
          }
        />
        <SummaryCard metricId="calmar" metrics={metrics} signed={false} />
        {account ? (
          <div>
            <span>{t("backtest.summary.finalEquity")}</span>
            <strong>{money(account.final_equity)}</strong>
            <p className="metric-highlights__note">
              {tFill("backtest.summary.finalEquityNote", {
                initial: money(account.initial_cash),
              })}
            </p>
          </div>
        ) : null}
      </div>
    </section>
  );
};
