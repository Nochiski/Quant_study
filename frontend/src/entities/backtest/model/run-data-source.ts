import type { RunDataSummary } from "../../../shared/api";
import { t } from "../../../shared/config";

/**
 * 완료 실행의 데이터 출처 이름: 연습용 데이터 · 데이터 이름표 · 실데이터 · 출처 미확인(요약 없이 끝난 옛 실행).
 * 무엇인지는 backend 요약이 정하고 여기서는 이름만 고른다. 배지(`RunDataSource`)와 차트 제목이 같은 이름을 쓴다.
 */
export const runDataSourceName = (data: RunDataSummary | null): string => {
  if (data === null) return t("backtest.data.source.unknown");
  if (data.practice_data) return t("chart.practice.badge");
  return data.label ?? t("backtest.data.source.real");
};
