import { useQuery } from "@tanstack/react-query";
import { useMemo, type ReactNode } from "react";

import {
  CHART_SERIES_COLORS,
  LineChart,
  RunDataBrief,
  backtestHistoryQuery,
  ratioPercentMagnitude,
  requestRejectionMessage,
  runComparisonQuery,
  runDataSourceName,
  signedRatioPercent,
  type BacktestRunSummary,
} from "../../../entities/backtest";
import { useFieldNames } from "../../../entities/dataset";
import {
  ChangeList,
  researchNoteQuery,
  strategyLatestQuery,
  strategyRevisionsQuery,
  useRevisionChanges,
  type ExpressionNames,
} from "../../../entities/strategy";
import { failureReason } from "../../../shared/api";
import { t, tFill } from "../../../shared/config";
import { Link, useParams, useSearch } from "../../../shared/lib/router";
import { Badge, FailureNotice, SignedValue } from "../../../shared/ui";
import "../../../shared/ui/data-list.css";
import {
  comparisonGroups,
  groupRuns,
  parseVersions,
  type ComparisonGroup,
} from "../model/compare-versions";
import "./strategy-compare.css";

const ROUTE = "/research/strategies/$strategyId/compare";
const BACKTEST_LIMIT = 200;
const REVISION_LIMIT = 500;
const seriesColor = (index: number) => CHART_SERIES_COLORS[index % CHART_SERIES_COLORS.length]!;

const ChangesAgainstBase = ({
  strategyId,
  base,
  target,
  names,
}: {
  strategyId: string;
  base: number;
  target: number;
  names: ExpressionNames;
}) => <ChangeList changes={useRevisionChanges(strategyId, base, target, names)} />;

/** 묶음의 이름. 묶음이 둘 이상이면 번호를 붙여, 기간 · 유니버스가 같은 묶음끼리도 표와 차트에서 짝을 찾는다. */
const groupCaption = (group: ComparisonGroup, position: GroupPosition) => {
  const caption =
    group.conditions === null
      ? t("history.compare.groupUnknown")
      : tFill("history.compare.group", {
          start: group.conditions.start,
          end: group.conditions.end,
          universe: group.conditions.universe_id,
        });
  return position.total > 1
    ? tFill("history.compare.groupNumbered", { number: position.index + 1, caption })
    : caption;
};

type GroupPosition = { index: number; total: number };

const groupKey = (group: ComparisonGroup) =>
  group.conditions?.comparison_key ?? [...group.runs.values()][0]?.run.run_id;

/** 묶음 하나의 실행 비교(backend 계산). 견줄 실행이 둘 이상일 때만 묻는다. */
const useGroupComparison = (group: ComparisonGroup, versions: readonly number[]) => {
  const { runIds, baseRunId } = groupRuns(group, versions);
  return useQuery({ ...runComparisonQuery(runIds, baseRunId), enabled: runIds.length > 1 });
};

/** 묶음 하나의 성과 줄. 한 열이 한 버전이고, 기준 대비는 backend 가 낸 값을 그대로 적는다. */
const GroupRows = ({
  group,
  versions,
  position,
}: {
  group: ComparisonGroup;
  versions: readonly number[];
  position: GroupPosition;
}) => {
  const comparison = useGroupComparison(group, versions);
  const gaps = new Map(
    (comparison.data?.runs ?? []).map((run) => [run.run_id, run.total_return_vs_base]),
  );
  const cells = (render: (summary: BacktestRunSummary) => ReactNode) =>
    versions.map((revision) => {
      const summary = group.runs.get(revision);
      return (
        <td key={revision}>{summary === undefined ? t("history.compare.noRun") : render(summary)}</td>
      );
    });
  return (
    <tbody>
      <tr className="strategy-compare__group">
        <th colSpan={versions.length + 1} scope="rowgroup">
          {groupCaption(group, position)}
        </th>
      </tr>
      <tr>
        <th scope="row">{t("history.compare.data")}</th>
        {cells((summary) => (
          <RunDataBrief conditions={null} data={summary.data} completed />
        ))}
      </tr>
      <tr>
        <th scope="row">{t("history.backtests.totalReturn")}</th>
        {cells((summary) =>
          summary.headline?.total_return == null ? (
            "—"
          ) : (
            <SignedValue
              value={summary.headline.total_return}
              magnitude={ratioPercentMagnitude(summary.headline.total_return)}
            />
          ),
        )}
      </tr>
      <tr>
        <th scope="row">{t("history.compare.vsBase")}</th>
        {cells((summary) => {
          const gap = gaps.get(summary.run.run_id);
          return gap == null ? "—" : `${signedRatioPercent(gap)}p`;
        })}
      </tr>
      <tr>
        <th scope="row">{t("history.backtests.sharpe")}</th>
        {cells((summary) =>
          summary.headline?.sharpe == null ? "—" : summary.headline.sharpe.toFixed(2),
        )}
      </tr>
      <tr>
        <th scope="row">{t("history.backtests.maxDrawdown")}</th>
        {cells((summary) =>
          summary.headline?.max_drawdown == null ? (
            "—"
          ) : (
            <SignedValue
              value={summary.headline.max_drawdown}
              magnitude={ratioPercentMagnitude(summary.headline.max_drawdown)}
            />
          ),
        )}
      </tr>
      <tr>
        <th scope="row">{t("history.compare.run")}</th>
        {cells((summary) => (
          <Link to="/research/backtests/$runId" params={{ runId: summary.run.run_id }}>
            <code title={summary.run.run_id}>{summary.run.run_id.slice(0, 8)}</code>
          </Link>
        ))}
      </tr>
    </tbody>
  );
};

/** 묶음 하나의 누적 수익률 차트. 선은 버전마다 하나이고 색은 열 순서를 따른다. */
const GroupCurves = ({
  group,
  versions,
  position,
}: {
  group: ComparisonGroup;
  versions: readonly number[];
  position: GroupPosition;
}) => {
  const comparison = useGroupComparison(group, versions);
  if (comparison.isError)
    return (
      <FailureNotice
        message={requestRejectionMessage(comparison.error, "history.compare.curvesError")}
        reason={failureReason(comparison.error)}
      />
    );
  if (comparison.data === undefined) return <p role="status">{t("page.loading")}</p>;
  const curves = new Map(comparison.data.runs.map((run) => [run.run_id, run.cumulative_returns]));
  const series = versions.flatMap((revision, index) => {
    const values = curves.get(group.runs.get(revision)?.run.run_id ?? "");
    return values === undefined
      ? []
      : [{ label: `v${revision}`, color: seriesColor(index), values }];
  });
  return (
    <LineChart
      title={tFill("history.compare.groupWithData", {
        caption: groupCaption(group, position),
        data: runDataSourceName(
          [...group.runs.values()].find((summary) => summary.data != null)?.data ?? null,
        ),
      })}
      series={series}
      summary={tFill("history.compare.curvesSummary", { count: series.length })}
      formatValue={signedRatioPercent}
    />
  );
};

export const StrategyComparePage = () => {
  const { strategyId } = useParams({ from: ROUTE });
  const search = useSearch({ from: ROUTE });
  const versions = parseVersions(search.versions);
  const latest = useQuery(strategyLatestQuery(strategyId));
  const enabled = versions !== null;
  const backtests = useQuery({
    ...backtestHistoryQuery({ strategyId, kind: "single", limit: BACKTEST_LIMIT }),
    enabled,
  });
  const revisions = useQuery({
    ...strategyRevisionsQuery(strategyId, { limit: REVISION_LIMIT }),
    enabled,
  });
  const note = useQuery({ ...researchNoteQuery(strategyId), enabled });
  const fieldName = useFieldNames();
  const names = useMemo(() => ({ field: fieldName }), [fieldName]);
  const title = latest.data?.spec.title || t("page.revision.untitled");
  const back = (
    <Link to="/research/strategies/$strategyId" params={{ strategyId }}>
      {tFill("history.compare.back", { title })}
    </Link>
  );

  if (versions === null)
    return (
      <section className="page strategy-compare" aria-labelledby="strategy-compare-title">
        {back}
        <h1 id="strategy-compare-title">{t("history.compare.title")}</h1>
        <p className="page-state">{t("history.compare.invalid")}</p>
      </section>
    );

  const [base, ...others] = versions;
  const groups = comparisonGroups(strategyId, versions, backtests.data?.items ?? []);
  const overlaid = groups.filter((group) => group.runs.size > 1);
  const changeNotes = new Map(
    (revisions.data?.items ?? []).map((item) => [item.revision, item.change_note]),
  );
  const verdicts = new Map((note.data?.verdicts ?? []).map((item) => [item.revision, item.verdict]));
  return (
    <section className="page strategy-compare" aria-labelledby="strategy-compare-title">
      <header className="strategy-compare__header">
        {back}
        <h1 id="strategy-compare-title">{t("history.compare.title")}</h1>
        <span className="data-list-page__actions">
          {versions.map((revision) => (
            <Link
              key={revision}
              className="ui-button ui-button--ghost ui-button--small"
              to="/research/strategies/$strategyId/revisions/$revision"
              params={{ strategyId, revision: String(revision) }}
              search={{}}
            >
              {tFill("history.compare.open", { revision })}
            </Link>
          ))}
          {versions.length === 2 ? (
            <Link
              className="ui-button ui-button--secondary ui-button--small"
              to="/research/strategies/$strategyId/check"
              params={{ strategyId }}
              search={{ base: versions[0], target: versions[1] }}
            >
              {tFill("history.compare.check", { base: versions[0], target: versions[1] })}
            </Link>
          ) : null}
        </span>
      </header>

      <section aria-labelledby="strategy-compare-table">
        <h2 id="strategy-compare-table">{t("history.compare.table")}</h2>
        <p className="strategy-compare__hint">{tFill("history.compare.tableHint", { base })}</p>
        <div className="strategy-compare__scroll">
          <table className="data-list-page__table strategy-compare__table">
            <thead>
              <tr>
                <td />
                {versions.map((revision, index) => (
                  <th key={revision} scope="col">
                    <span
                      className="strategy-compare__swatch"
                      style={{ background: seriesColor(index) }}
                      aria-hidden="true"
                    />
                    v{revision}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">{t("history.compare.note")}</th>
                {versions.map((revision) => (
                  <td key={revision}>
                    {revisions.isPending
                      ? t("page.loading")
                      : revisions.isError
                        ? t("history.compare.unknown")
                        : changeNotes.get(revision) || t("history.session.noNote")}
                  </td>
                ))}
              </tr>
              <tr>
                <th scope="row">{t("history.compare.changes")}</th>
                <td>{t("history.compare.baseline")}</td>
                {others.map((revision) => (
                  <td key={revision}>
                    <ChangesAgainstBase
                      strategyId={strategyId}
                      base={base!}
                      target={revision}
                      names={names}
                    />
                  </td>
                ))}
              </tr>
            </tbody>
            {groups.map((group, index) => (
              <GroupRows
                key={groupKey(group)}
                group={group}
                versions={versions}
                position={{ index, total: groups.length }}
              />
            ))}
            <tbody>
              <tr>
                <th scope="row">{t("history.compare.verdict")}</th>
                {versions.map((revision) => {
                  const verdict = verdicts.get(revision);
                  return (
                    <td key={revision}>
                      {note.isPending ? (
                        t("page.loading")
                      ) : note.isError ? (
                        t("history.compare.unknown")
                      ) : (
                        <Badge tone={verdict === undefined ? "neutral" : "info"}>
                          {verdict === undefined
                            ? t("history.session.verdict.none")
                            : t(`history.session.verdict.${verdict}`)}
                        </Badge>
                      )}
                    </td>
                  );
                })}
              </tr>
            </tbody>
          </table>
        </div>
        {backtests.isPending ? (
          <p role="status">{t("page.loading")}</p>
        ) : backtests.isError ? (
          <p role="alert">{t("history.compare.runsError")}</p>
        ) : groups.length === 0 ? (
          <p className="page-state">{t("history.compare.noRuns")}</p>
        ) : null}
      </section>

      <section aria-labelledby="strategy-compare-curves">
        <h2 id="strategy-compare-curves">{t("history.compare.curves")}</h2>
        <p className="strategy-compare__hint">{t("history.compare.curvesHint")}</p>
        {overlaid.length === 0 ? (
          <p className="page-state">{t("history.compare.curvesNone")}</p>
        ) : (
          <div className="strategy-compare__charts">
            {overlaid.map((group) => (
              <GroupCurves
                key={groupKey(group)}
                group={group}
                versions={versions}
                position={{ index: groups.indexOf(group), total: groups.length }}
              />
            ))}
          </div>
        )}
      </section>
    </section>
  );
};
