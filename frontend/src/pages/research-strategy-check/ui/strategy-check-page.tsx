import { queryOptions, skipToken, useQuery } from "@tanstack/react-query";
import { useId, useMemo } from "react";

import {
  backtestHistoryQuery,
  useBacktestHoldings,
  useBacktestRequest,
  type BacktestRunSummary,
} from "../../../entities/backtest";
import { chartCandlesQuery } from "../../../entities/chart";
import { strategyLatestQuery, strategyRevisionsQuery } from "../../../entities/strategy";
import { exclusionReasonLabel } from "../../../features/debug-strategy";
import {
  strategyWorkbenchApi,
  type HoldingsOverview,
  type RevisionSummary,
  type SecuritySeriesBody,
  type SecuritySeriesView,
} from "../../../shared/api";
import { t, tFill } from "../../../shared/config";
import { Link, useNavigate, useParams, useSearch } from "../../../shared/lib/router";
import { Badge, Button } from "../../../shared/ui";
import "../../../shared/ui/data-list.css";
import {
  StrategyCheckChart,
  checkSessions,
  heldIntervals,
  sessionsHeld,
  type CheckSide,
} from "../../../widgets/strategy-check-chart";
import { checkCandidates } from "../model/check-candidates";
import "./strategy-check.css";

const ROUTE = "/research/strategies/$strategyId/check";
const REVISION_LIMIT = 500;
const BACKTEST_LIMIT = 200;

/** 그 버전으로 끝난 가장 최근 단일 백테스트. */
const latestRunOf = (
  strategyId: string,
  revision: number | null,
  backtests: readonly BacktestRunSummary[],
): BacktestRunSummary | null =>
  backtests
    .filter(
      (summary) =>
        summary.run.status === "completed" &&
        summary.strategy_provenance.kind === "saved_revision" &&
        summary.strategy_provenance.strategy_id === strategyId &&
        summary.strategy_provenance.revision === revision,
    )
    .sort((left, right) => right.run.created_at.localeCompare(left.run.created_at))[0] ?? null;

const won = (value: number): string =>
  `${value < 0 ? "−" : value > 0 ? "+" : ""}${Math.round(Math.abs(value)).toLocaleString("ko-KR")}`;

const IntervalTable = ({
  side,
  holdings,
}: {
  side: CheckSide;
  holdings: HoldingsOverview | undefined;
}) => {
  const titleId = useId();
  const sessions = checkSessions(side.series);
  const intervals = heldIntervals(side.series.decisions);
  const traded = holdings?.securities.find(
    (item) => item.security.security_id === side.series.security.security_id,
  );
  return (
    <section className="strategy-check__table" aria-labelledby={titleId}>
      <h3 id={titleId}>{tFill("check.table", { revision: side.revision })}</h3>
      {intervals.length === 0 ? (
        <p className="strategy-check__hint">{t("check.table.none")}</p>
      ) : (
        <table className="data-list-page__table">
          <thead>
            <tr>
              <th scope="col">{t("check.table.entry")}</th>
              <th scope="col">{t("check.table.exit")}</th>
              <th scope="col">{t("check.table.reason")}</th>
              <th scope="col">{t("check.table.sessions")}</th>
            </tr>
          </thead>
          <tbody>
            {intervals.map((interval) => (
              <tr key={interval.entry}>
                <td>{interval.entry}</td>
                <td>{interval.exit ?? t("check.table.open")}</td>
                <td>
                  {interval.exitDecision === null
                    ? "—"
                    : interval.exitDecision.exclusion_reasons.length === 0
                      ? t("check.table.noReason")
                      : interval.exitDecision.exclusion_reasons.map(exclusionReasonLabel).join(" · ")}
                </td>
                <td>{sessionsHeld(interval, sessions)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {traded === undefined ? null : (
        <p className="strategy-check__hint">
          {tFill("check.table.realized", {
            fills: traded.fill_count,
            pnl: traded.realized_pnl == null ? "—" : won(traded.realized_pnl),
          })}
        </p>
      )}
    </section>
  );
};

export const StrategyCheckPage = () => {
  const { strategyId } = useParams({ from: ROUTE });
  const search = useSearch({ from: ROUTE });
  const navigate = useNavigate();
  const securityId = useId();
  const latest = useQuery(strategyLatestQuery(strategyId));
  const revisions = useQuery(strategyRevisionsQuery(strategyId, { limit: REVISION_LIMIT }));
  const backtests = useQuery(
    backtestHistoryQuery({ strategyId, kind: "single", limit: BACKTEST_LIMIT }),
  );
  const byRevision = useMemo(
    () => new Map((revisions.data?.items ?? []).map((item) => [item.revision, item])),
    [revisions.data],
  );
  const newest = Math.max(0, ...byRevision.keys());
  const targetRevision = search.target ?? (newest > 0 ? newest : null);
  const baseRevision =
    search.base ?? (targetRevision !== null && targetRevision > 1 ? targetRevision - 1 : null);
  const target = targetRevision === null ? undefined : byRevision.get(targetRevision);
  const base = baseRevision === null ? undefined : byRevision.get(baseRevision);
  const runs = backtests.data?.items ?? [];
  const targetRun = latestRunOf(strategyId, targetRevision, runs);
  const baseRun = latestRunOf(strategyId, baseRevision, runs);
  // 실행 설정(기간 · 유니버스)은 전략 문서에 없다. 두 버전 중 하나의 가장 최근 실행이 쓴 설정으로 계산한다.
  const settingsRun = targetRun ?? baseRun;
  const targetRequest = useBacktestRequest(targetRun?.run.run_id ?? null);
  const baseRequest = useBacktestRequest(baseRun?.run.run_id ?? null);
  const environment = (targetRun ? targetRequest.data : baseRequest.data)?.environment ?? null;
  const targetHoldings = useBacktestHoldings(targetRun?.run.run_id ?? "", targetRun !== null);
  const baseHoldings = useBacktestHoldings(baseRun?.run.run_id ?? "", baseRun !== null);
  const candidates = useMemo(
    () => checkCandidates(baseHoldings.data, targetHoldings.data),
    [baseHoldings.data, targetHoldings.data],
  );
  const security = search.security ?? candidates[0]?.securityId ?? null;

  /**
   * 한 버전의 계열 조회. 캐시 키는 요청 본문 전체다 — 실행 설정이나 파라미터 값이 다른 요청이 같은 캐시를
   * 읽지 않는다. 그 버전의 실행이 있으면 그 실행 요청(파라미터 값)을 다 읽은 뒤에만 조회한다.
   */
  const seriesQuery = (
    revision: RevisionSummary | undefined,
    run: BacktestRunSummary | null,
    request: { data: { parameter_values?: SecuritySeriesBody["parameter_values"] } | undefined },
  ) => {
    const body: SecuritySeriesBody | null =
      revision === undefined ||
      security === null ||
      environment === null ||
      (run !== null && request.data === undefined)
        ? null
        : {
            strategy_source: {
              kind: "saved_revision",
              strategy_id: strategyId,
              revision: revision.revision,
              expected_spec_hash: revision.spec_hash,
            },
            environment,
            parameter_values: request.data?.parameter_values ?? {},
            security_id: security,
          };
    return queryOptions({
      queryKey: ["strategy", strategyId, "security-series", revision?.revision ?? null, body],
      queryFn:
        body === null
          ? skipToken
          : ({ signal }): Promise<SecuritySeriesView> =>
              strategyWorkbenchApi.traceSecuritySeries(body, signal),
      staleTime: Number.POSITIVE_INFINITY,
      retry: false,
    });
  };
  const targetSeries = useQuery(seriesQuery(target, targetRun, targetRequest));
  const baseSeries = useQuery(seriesQuery(base, baseRun, baseRequest));
  const shown = targetSeries.data ?? baseSeries.data;
  const ticker = shown?.price_scale === "display" ? shown.security.ticker : null;
  const candles = useQuery(
    chartCandlesQuery(ticker ? { kind: "stock", code: ticker } : null, "day"),
  );

  const title = latest.data?.spec.title || t("page.revision.untitled");
  const sides: CheckSide[] = [
    ...(base && baseSeries.data ? [{ revision: base.revision, series: baseSeries.data }] : []),
    ...(target && targetSeries.data ? [{ revision: target.revision, series: targetSeries.data }] : []),
  ];
  // 그 버전의 실행 요청(파라미터 값)을 읽지 못하면 계열을 조회할 수 없다 — 끝나지 않는 대기 대신 오류로
  // 보이고, 다시 시도는 요청부터 다시 읽는다.
  const pending = [
    [base, baseSeries, baseRun === null ? null : baseRequest],
    [target, targetSeries, targetRun === null ? null : targetRequest],
  ] as const;
  const choose = (next: string) =>
    void navigate({
      to: ROUTE,
      params: { strategyId },
      search: { base: baseRevision ?? undefined, target: targetRevision ?? undefined, security: next || undefined },
    });

  return (
    <section className="page strategy-check" aria-labelledby="strategy-check-title">
      <header className="strategy-check__header">
        <Link to="/research/strategies/$strategyId" params={{ strategyId }}>
          {tFill("check.back", { title })}
        </Link>
        <h1 id="strategy-check-title">{t("check.title")}</h1>
        <p className="strategy-check__hint">{t("check.lead")}</p>
      </header>
      {revisions.isPending || backtests.isPending ? (
        <p className="page-state" role="status">
          {t("page.loading")}
        </p>
      ) : target === undefined || base === undefined ? (
        <p className="page-state">{t("check.needVersions")}</p>
      ) : settingsRun === null ? (
        <p className="page-state">{t("check.needRun")}</p>
      ) : (
        <>
          <div className="strategy-check__controls">
            <span>
              <Badge tone="neutral">{t("check.base")}</Badge> v{base.revision}
            </span>
            <span>
              <Badge tone="info">{t("check.target")}</Badge> v{target.revision}
            </span>
            <div className="data-list-page__filter">
              <label htmlFor={securityId}>{t("check.security")}</label>
              <select
                className="ui-select"
                id={securityId}
                value={security ?? ""}
                onChange={(event) => choose(event.target.value)}
              >
                {security === null ? <option value="">{t("check.securityNone")}</option> : null}
                {security !== null && !candidates.some((item) => item.securityId === security) ? (
                  <option value={security}>{shown?.security.name ?? security}</option>
                ) : null}
                {candidates.map((item) => (
                  <option key={item.securityId} value={item.securityId}>
                    {tFill("check.securityOption", {
                      name: item.name,
                      base: item.baseDays,
                      target: item.targetDays,
                    })}
                  </option>
                ))}
              </select>
            </div>
            {settingsRun.conditions ? (
              <span className="strategy-check__hint">
                {tFill("check.period", {
                  start: settingsRun.conditions.start,
                  end: settingsRun.conditions.end,
                  universe: settingsRun.conditions.universe_id,
                })}
              </span>
            ) : null}
          </div>
          {security === null ? (
            <p className="page-state">
              {candidates.length === 0 && !targetHoldings.isPending && !baseHoldings.isPending
                ? t("check.noCandidates")
                : t("check.needSecurity")}
            </p>
          ) : (
            <>
              {pending.map(([revision, query, request]) =>
                revision === undefined ? null : query.isError || request?.isError ? (
                  <div className="page-state page-state--error" role="alert" key={revision.revision}>
                    <p>{tFill("check.error", { revision: revision.revision })}</p>
                    <Button
                      tone="ghost"
                      size="small"
                      onClick={() => void (request?.isError ? request.refetch() : query.refetch())}
                    >
                      {t("check.retry")}
                    </Button>
                  </div>
                ) : query.isPending ? (
                  <p className="page-state" role="status" key={revision.revision}>
                    {tFill("check.loading", { revision: revision.revision })}
                  </p>
                ) : null,
              )}
              {shown === undefined ? null : (
                <>
                  {shown.price_scale === "adjusted" && shown.prices.length > 0 ? (
                    <p className="strategy-check__hint">{t("check.adjusted")}</p>
                  ) : null}
                  {shown.lines.length === 0 ? (
                    <p className="strategy-check__hint">{t("check.noLines")}</p>
                  ) : null}
                  <StrategyCheckChart
                    candles={ticker === null ? null : (candles.data?.candles ?? null)}
                    sides={sides}
                    name={shown.security.name}
                  />
                  <div className="strategy-check__tables">
                    {sides.map((side) => (
                      <IntervalTable
                        key={side.revision}
                        side={side}
                        holdings={
                          side.revision === target.revision ? targetHoldings.data : baseHoldings.data
                        }
                      />
                    ))}
                  </div>
                </>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
};
