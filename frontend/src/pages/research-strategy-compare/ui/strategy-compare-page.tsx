import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import {
  RunDataBrief,
  RunHeadline,
  backtestHistoryQuery,
} from "../../../entities/backtest";
import { useFieldNames } from "../../../entities/dataset";
import {
  ChangeList,
  strategyLatestQuery,
  useRevisionChanges,
  type ExpressionNames,
} from "../../../entities/strategy";
import { t, tFill } from "../../../shared/config";
import { Link, useParams, useSearch } from "../../../shared/lib/router";
import "../../../shared/ui/data-list.css";
import { comparisonGroups, parseVersions } from "../model/compare-versions";
import "./strategy-compare.css";

const ROUTE = "/research/strategies/$strategyId/compare";
const BACKTEST_LIMIT = 200;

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

export const StrategyComparePage = () => {
  const { strategyId } = useParams({ from: ROUTE });
  const search = useSearch({ from: ROUTE });
  const versions = parseVersions(search.versions);
  const latest = useQuery(strategyLatestQuery(strategyId));
  const backtests = useQuery({
    ...backtestHistoryQuery({ strategyId, kind: "single", limit: BACKTEST_LIMIT }),
    enabled: versions !== null,
  });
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

      <section aria-labelledby="strategy-compare-conditions">
        <h2 id="strategy-compare-conditions">{t("history.compare.conditions")}</h2>
        <p className="strategy-compare__hint">
          {tFill("history.compare.conditionsHint", { base })}
        </p>
        <div className="strategy-compare__scroll">
          <table className="data-list-page__table">
            <thead>
              <tr>
                <th scope="col">{t("history.compare.version")}</th>
                <th scope="col">{t("history.session.changes")}</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">v{base}</th>
                <td>{t("history.compare.baseline")}</td>
              </tr>
              {others.map((revision) => (
                <tr key={revision}>
                  <th scope="row">v{revision}</th>
                  <td>
                    <ChangesAgainstBase
                      strategyId={strategyId}
                      base={base}
                      target={revision}
                      names={names}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section aria-labelledby="strategy-compare-performance">
        <h2 id="strategy-compare-performance">{t("history.compare.performance")}</h2>
        <p className="strategy-compare__hint">{t("history.compare.performanceHint")}</p>
        {backtests.isPending ? (
          <p role="status">{t("page.loading")}</p>
        ) : backtests.isError ? (
          <p role="alert">{t("history.compare.runsError")}</p>
        ) : groups.length === 0 ? (
          <p className="page-state">{t("history.compare.noRuns")}</p>
        ) : (
          groups.map((group) => {
            const caption =
              group.conditions === null
                ? t("history.compare.groupUnknown")
                : tFill("history.compare.group", {
                    start: group.conditions.start,
                    end: group.conditions.end,
                    universe: group.conditions.universe_id,
                  });
            return (
              <div
                className="strategy-compare__scroll"
                key={group.conditions?.comparison_key ?? [...group.runs.values()][0]?.run.run_id}
              >
                <table className="data-list-page__table">
                  <caption>{caption}</caption>
                  <thead>
                    <tr>
                      <th scope="col">{t("history.compare.version")}</th>
                      <th scope="col">{t("history.compare.run")}</th>
                      <th scope="col">{t("history.backtests.result")}</th>
                      <th scope="col">{t("history.compare.data")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {versions.map((revision) => {
                      const summary = group.runs.get(revision);
                      return (
                        <tr key={revision}>
                          <th scope="row">v{revision}</th>
                          {summary === undefined ? (
                            <td colSpan={3}>{t("history.compare.noRun")}</td>
                          ) : (
                            <>
                              <td>
                                <Link
                                  to="/research/backtests/$runId"
                                  params={{ runId: summary.run.run_id }}
                                >
                                  <code title={summary.run.run_id}>
                                    {summary.run.run_id.slice(0, 8)}
                                  </code>
                                </Link>
                              </td>
                              <td>
                                <RunHeadline headline={summary.headline} layout="inline" />
                              </td>
                              <td>
                                <RunDataBrief conditions={null} data={summary.data} />
                              </td>
                            </>
                          )}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            );
          })
        )}
      </section>
    </section>
  );
};
