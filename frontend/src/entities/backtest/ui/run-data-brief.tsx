import type { RunConditions, RunDataSummary } from "../../../shared/api";
import { t, tFill } from "../../../shared/config";
import { Badge, Tooltip } from "../../../shared/ui";
import { isSmallSample, MIN_SESSIONS_FOR_ANNUALIZED_METRICS } from "../model/result-caveats";
import "./run-data-brief.css";

type RunDataBriefProps = {
  conditions: RunConditions | null | undefined;
  data: RunDataSummary | null | undefined;
};

/**
 * 실행 한 줄의 데이터 요약: 기간 · 세션 수와 「표본 적음」 · 「연습용 데이터」 표시. 값은 실행 목록 응답이
 * 실어 온 것이고, 표본 문턱은 결과 화면과 같은 한 곳(`result-caveats`)에서 판정한다. 요약이 없는 실행(옛
 * 기록 · 끝나지 않은 실행)은 아무것도 보이지 않는다.
 */
export const RunDataBrief = ({ conditions, data }: RunDataBriefProps) => {
  if (conditions == null && data == null) return null;
  return (
    <span className="run-data-brief">
      {conditions == null ? null : (
        <span>
          {tFill("backtest.data.period", { start: conditions.start, end: conditions.end })}
        </span>
      )}
      {data == null ? null : (
        <>
          <span>
            {tFill("backtest.result.sessionCount", {
              count: data.sessions.toLocaleString("ko-KR"),
            })}
          </span>
          {isSmallSample(data.sessions) ? (
            <Tooltip
              content={tFill("backtest.result.smallSample.description", {
                sessions: MIN_SESSIONS_FOR_ANNUALIZED_METRICS,
              })}
            >
              <Badge tone="warn" tabIndex={0}>
                {t("backtest.result.smallSample")}
              </Badge>
            </Tooltip>
          ) : null}
          {data.practice_data ? <Badge tone="warn">{t("chart.practice.badge")}</Badge> : null}
        </>
      )}
    </span>
  );
};
