/**
 * 결과 머리의 「표본 적음」 판정의 owner. 주의 표시일 뿐이고 지표 값은 가리거나 바꾸지 않는다. 「연습용 데이터」는
 * backend 가 판정해 실행 요약에 싣는다(`RunDataSummary.practice_data`) — 여기서 다시 판정하지 않는다.
 */
import type { MetricValue } from "../../../shared/api";

/** 거래일 1년. 표본이 이보다 적으면 연 환산 지표(샤프 · 변동성 등)가 불안정하다고 알린다. */
export const MIN_SESSIONS_FOR_ANNUALIZED_METRICS = 252;

/**
 * 전체 구간(FULL) 지표의 표본 수(세션 수). backend 가 한 구간의 모든 지표에 같은 표본 수를 실으므로 전체 지표 표의
 * 표본 수 칸과 같은 값이다. 전체 구간 지표가 없는 결과는 null 이다.
 */
export const fullScopeSessionCount = (
  metrics: readonly MetricValue[],
): number | null =>
  metrics.find((metric) => metric.scope === "full")?.sample_count ?? null;

export const isSmallSample = (sessions: number): boolean =>
  sessions < MIN_SESSIONS_FOR_ANNUALIZED_METRICS;
