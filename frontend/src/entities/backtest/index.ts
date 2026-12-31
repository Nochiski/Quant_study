export { useBacktestAccountReport, useBacktestMarketReference, backtestHistoryQuery, latestBacktestsQuery, runComparisonQuery, trialLedgerQuery, useBacktestRequest, useBacktestResult, useBacktestStatus, useBacktestSummary, useBacktestTrialPreview, useCancelBacktest, useMergeTrialLineage, useRunEnvironmentSchema, useStartBacktest } from "./model/backtest-queries";
export { RUN_KINDS, isRunKind, runKindLabel } from "./model/run-kind";
export { runEnvironmentApplies, runEnvironmentDisplayValue, runEnvironmentFields, runEnvironmentLabel, runEnvironmentName, runEnvironmentOptionLabel, runEnvironmentValueLabel, runEnvironmentWireNumber, runEnvironmentWireText, type RunEnvironmentField } from "./model/run-environment-fields";
export { RUN_ENVIRONMENT_BRIEF_FIELDS } from "./model/run-environment-brief";
export {
  backtestErrorSentence,
  backtestStartRejectionMessage,
  requestRejectionMessage,
} from "./model/backtest-error";
export { ratioPercentMagnitude, signedRatioPercent } from "./model/metric-format";
export { BacktestRunDetail } from "./ui/backtest-run-detail";
export { CHART_SERIES_COLORS } from "./model/chart-series-colors";
export { LineChart, type ChartSeries } from "./ui/line-chart";
export {
  BacktestResultFailure,
  BacktestRunFailure,
} from "./ui/backtest-run-failure";
export type { BacktestResult, BacktestRunSpec, BacktestRunState, BacktestRunSummary, RunKind, TrialLedger } from "../../shared/api";

export { RUN_STATUS, runStatusLabel, runStageLabel } from "./model/run-status";

/** 실행 요청에서 전략 본문과 참조를 제외한 옵션. 두 실행 feature의 공통 계약이다. */
export type BacktestRequestOptions = Omit<import("../../shared/api").BacktestRunSpec, "strategy" | "strategy_source">;

export { BacktestAccountReport } from "./ui/backtest-account-report";
export { BacktestHoldings } from "./ui/backtest-holdings";
export { BacktestValidationReport } from "./ui/backtest-validation-report";
export { useBacktestValidationReport } from "./model/backtest-queries";

export { BacktestMetricTable } from "./ui/backtest-metrics";
export { useRunParameters } from "./model/use-run-parameters";
export type { RunParameterContext } from "./model/use-run-parameters";
export { RunParameterSelection } from "./ui/run-parameter-selection";

export { BacktestFactorRegression } from "./ui/backtest-factor-regression";
export { RunHeadline } from "./ui/run-headline";
export { RunDataBrief, RunDataSource } from "./ui/run-data-brief";
export { runDataSourceName } from "./model/run-data-source";
export { useBacktestHoldings } from "./model/backtest-queries";
