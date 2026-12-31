import type { RunConditions, RunDataSummary } from "../../../shared/api";
import { t, tFill } from "../../../shared/config";
import { Badge, Tooltip } from "../../../shared/ui";
import { isSmallSample, MIN_SESSIONS_FOR_ANNUALIZED_METRICS } from "../model/result-caveats";
import { runDataSourceName } from "../model/run-data-source";
import "./run-data-brief.css";

type RunDataBriefProps = {
  conditions: RunConditions | null | undefined;
  data: RunDataSummary | null | undefined;
  /** 완료된 실행인가. 완료됐는데 요약이 없으면 「출처 미확인」을 보인다. */
  completed: boolean;
};

/**
 * 완료 실행의 데이터 출처 표시 하나: 연습용 데이터 · 데이터 이름표 · 실데이터 · 출처 미확인(요약 없이 끝난
 * 옛 실행). 무엇인지는 backend 요약이 정하고 여기서는 고르기만 한다. 목록 한 줄과 결과 화면이 함께 쓴다.
 */
export const RunDataSource = ({ data }: { data: RunDataSummary | null }) => {
  const name = runDataSourceName(data);
  if (data === null)
    return (
      <Tooltip content={t("backtest.data.source.unknown.description")}>
        <Badge className="run-data-brief__unknown" tabIndex={0}>
          {name}
        </Badge>
      </Tooltip>
    );
  if (data.practice_data) return <Badge tone="warn">{name}</Badge>;
  if (data.label != null)
    return (
      <Tooltip content={t("backtest.data.source.label.description")}>
        <Badge tone="warn" tabIndex={0}>
          {name}
        </Badge>
      </Tooltip>
    );
  return (
    <Tooltip content={t("backtest.data.source.real.description")}>
      <Badge tabIndex={0}>{name}</Badge>
    </Tooltip>
  );
};

/**
 * 실행 한 줄의 데이터 요약: 기간 · 세션 수 · 「표본 적음」과 데이터 출처 표시. 값은 실행 목록 응답이 실어 온
 * 것이고, 표본 문턱은 결과 화면과 같은 한 곳(`result-caveats`)에서 판정한다. 완료 실행에는 출처 표시가 늘
 * 하나 붙는다 — 요약 없이 끝난 옛 실행은 「출처 미확인」이다. 끝나지 않은 실행은 기간만 보인다.
 */
export const RunDataBrief = ({ conditions, data, completed }: RunDataBriefProps) => {
  if (conditions == null && data == null && !completed) return null;
  return (
    <span className="run-data-brief">
      {conditions == null ? null : (
        <span>
          {tFill("backtest.data.period", { start: conditions.start, end: conditions.end })}
        </span>
      )}
      {data == null ? (
        completed ? (
          <RunDataSource data={null} />
        ) : null
      ) : (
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
          <RunDataSource data={data} />
        </>
      )}
    </span>
  );
};
