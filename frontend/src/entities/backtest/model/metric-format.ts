import type { MetricDefinition, MetricValue } from "../../../shared/api";
import { t } from "../../../shared/config";

/** 비율(0.0203 = 2.03%)로 온 머리 지표(총수익률 · 최대 낙폭 · 그 차)의 크기 표기. 부호와 색은 쓰는 쪽(`SignedValue`)이 붙인다. */
export const ratioPercentMagnitude = (value: number): string =>
  `${(Math.abs(value) * 100).toFixed(2)}%`;

/** 비율로 온 수익률(또는 그 차)에 부호를 붙인 표기. 색 없이 글자로만 적는 자리(문장 · 차트 눈금)에 쓴다. */
export const signedRatioPercent = (value: number): string =>
  `${value > 0 ? "+" : value < 0 ? "−" : ""}${ratioPercentMagnitude(value)}`;

/** registry 단위·자릿수대로 값을 적는다. 값은 서버가 계산한 그대로다. */
export const formatMetric = (
  metric: MetricValue,
  definition: MetricDefinition,
): string => {
  if (metric.value === null) return t("backtest.result.unavailable");
  const precision = definition.precision ?? 4;
  if (definition.unit === "percent") {
    return `${(metric.value * 100).toFixed(Math.min(precision, 2))}%`;
  }
  if (definition.unit === "currency") {
    return `₩${metric.value.toLocaleString("ko-KR", {
      maximumFractionDigits: precision,
    })}`;
  }
  if (definition.unit === "count" || definition.unit === "sessions") {
    return metric.value.toFixed(0);
  }
  return metric.value.toFixed(precision);
};
