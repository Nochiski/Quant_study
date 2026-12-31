import {
  RUN_STATUS,
  runStageLabel,
  runStatusLabel,
} from "../../../entities/backtest";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useId } from "react";

import {
  BacktestRunFailure,
  backtestHistoryQuery,
  RUN_KINDS,
  runKindLabel,
  RunDataBrief,
  RunHeadline,
  type BacktestRunSummary,
  type RunKind,
} from "../../../entities/backtest";
import {
  strategiesQuery,
  strategyTitle,
  useStrategyTitles,
  type StrategyTitles,
} from "../../../entities/strategy";
import { displayTime } from "../../../shared/lib/display-time";
import { t } from "../../../shared/config";
import { Link, useNavigate, useSearch } from "../../../shared/lib/router";
import { Badge, Button, EmptyState } from "../../../shared/ui";
import "../../../shared/ui/data-list.css";

const ROUTE = "/research/backtests";
const PAGE_SIZE = 25;

const lastPageOffset = (total: number): number =>
  total === 0 ? 0 : Math.floor((total - 1) / PAGE_SIZE) * PAGE_SIZE;

const ShortHash = ({ value }: { value: string }) => (
  <code className="data-list-page__hash" title={value}>
    {value.slice(0, 12)}
  </code>
);

/** 전략 목록 한 번에 읽는 상한(backend `limit` 최대값). 넘는 전략은 주소로 들어온 것만 따로 보인다. */
const STRATEGY_FILTER_LIMIT = 500;

/**
 * 전략을 이름으로 골라 거른다. 주소의 `strategy` 는 전략 id 그대로라 지난 링크가 그대로 동작한다. 목록에
 * 없는 전략(상한 밖 · 지워진 전략)이 주소로 들어오면 그 하나를 선택지에 더해 지금 무엇으로 거르는지 보인다.
 */
const StrategyFilter = ({
  value,
  onChange,
}: {
  value: string | undefined;
  onChange: (strategyId: string | undefined) => void;
}) => {
  const selectId = useId();
  const strategies = useQuery(strategiesQuery({ limit: STRATEGY_FILTER_LIMIT }));
  const listed = strategies.data?.items ?? [];
  const unlisted =
    value !== undefined && !listed.some((item) => item.strategy_id === value)
      ? value
      : undefined;
  const titles = useStrategyTitles([unlisted]);
  return (
    <div className="data-list-page__filter">
      <label htmlFor={selectId}>{t("history.backtests.filter")}</label>
      <select
        className="ui-select"
        id={selectId}
        value={value ?? ""}
        onChange={(event) => onChange(event.target.value || undefined)}
      >
        <option value="">{t("history.backtests.filterAll")}</option>
        {unlisted === undefined ? null : (
          <option value={unlisted}>{strategyTitle(titles, unlisted)}</option>
        )}
        {listed.map((item) => (
          <option key={item.strategy_id} value={item.strategy_id}>
            {item.title || t("page.revision.untitled")}
          </option>
        ))}
      </select>
    </div>
  );
};

/** 실행 종류 필터(검증 랩 V5-03). 종류 판정은 backend 가 하고 화면은 고른 값을 목록 질의에 싣는다. */
const KindFilter = ({
  value,
  onChange,
}: {
  value: RunKind | undefined;
  onChange: (kind: RunKind | undefined) => void;
}) => (
  <div
    className="data-list-page__filter"
    role="group"
    aria-label={t("history.backtests.kind")}
  >
    <span>{t("history.backtests.kind")}</span>
    {[undefined, ...RUN_KINDS].map((kind) => (
      <Button
        key={kind ?? "all"}
        size="small"
        tone={kind === value ? "secondary" : "ghost"}
        aria-pressed={kind === value}
        onClick={() => onChange(kind)}
      >
        {kind === undefined
          ? t("history.backtests.kindAll")
          : runKindLabel(kind)}
      </Button>
    ))}
  </div>
);

/** 실행을 알아보는 이름. 저장 전략이면 그 전략의 지금 이름이고, 읽기 전·실패 때는 전략 id 다. */
const RunTitle = ({
  summary,
  titles,
}: {
  summary: BacktestRunSummary;
  titles: StrategyTitles;
}) => {
  const strategyId = summary.strategy_provenance.strategy_id;
  if (strategyId === null || strategyId === undefined) {
    return <strong>{t("history.backtests.unsaved")}</strong>;
  }
  return <strong>{strategyTitle(titles, strategyId)}</strong>;
};

const StrategySource = ({ summary }: { summary: BacktestRunSummary }) => {
  const provenance = summary.strategy_provenance;
  return (
    <>
      <strong>
        {provenance.kind === "saved_revision"
          ? t("history.backtests.saved")
          : t("history.backtests.inline")}
      </strong>
      <br />
      {provenance.strategy_id !== null &&
      provenance.strategy_id !== undefined &&
      provenance.revision !== null &&
      provenance.revision !== undefined ? (
        <Link
          to="/research/strategies/$strategyId/revisions/$revision"
          params={{
            strategyId: provenance.strategy_id,
            revision: String(provenance.revision),
          }}
          search={{}}
          title={provenance.strategy_id}
        >
          v{provenance.revision}
        </Link>
      ) : (
        <span>{t("history.backtests.unsaved")}</span>
      )}
    </>
  );
};

const Provenance = ({ summary }: { summary: BacktestRunSummary }) => {
  const provenance = summary.strategy_provenance;
  return (
    <dl className="data-list-page__provenance">
      <dt>{t("history.backtests.specHash")}</dt>
      <dd>
        <ShortHash value={provenance.spec_hash} />
      </dd>
      <dt>{t("history.backtests.schema")}</dt>
      <dd>{provenance.schema_version}</dd>
      <dt>{t("history.backtests.sourceHash")}</dt>
      <dd>
        {provenance.source_hash === null ||
        provenance.source_hash === undefined ? (
          t("history.backtests.sourceUnavailable")
        ) : (
          <ShortHash value={provenance.source_hash} />
        )}
      </dd>
    </dl>
  );
};

export const BacktestsPage = () => {
  const search = useSearch({ from: ROUTE });
  const navigate = useNavigate();
  const offset = search.offset ?? 0;
  const history = useQuery(
    backtestHistoryQuery({
      offset,
      limit: PAGE_SIZE,
      strategyId: search.strategy,
      kind: search.kind,
    }),
  );
  const titles = useStrategyTitles(
    history.data?.items.map((item) => item.strategy_provenance.strategy_id) ??
      [],
  );
  const correctedOffset =
    history.data !== undefined && offset > 0 && offset >= history.data.total
      ? lastPageOffset(history.data.total)
      : offset;

  useEffect(() => {
    if (correctedOffset === offset) return;
    void navigate({
      to: ROUTE,
      search: {
        strategy: search.strategy,
        kind: search.kind,
        offset: correctedOffset === 0 ? undefined : correctedOffset,
      },
      replace: true,
    });
  }, [correctedOffset, navigate, offset, search.strategy, search.kind]);

  const move = (next: number) =>
    void navigate({
      to: ROUTE,
      search: {
        strategy: search.strategy,
        kind: search.kind,
        offset: next === 0 ? undefined : next,
      },
    });

  return (
    <section className="page data-list-page" aria-labelledby="backtests-title">
      <header className="data-list-page__header">
        <div>
          <h1 id="backtests-title">{t("history.backtests.title")}</h1>
          <p>{t("history.backtests.description")}</p>
        </div>
      </header>
      <div className="data-list-page__panel">
        <StrategyFilter
          value={search.strategy}
          onChange={(strategy) =>
            void navigate({
              to: ROUTE,
              search: { strategy, kind: search.kind, offset: undefined },
            })
          }
        />
        <KindFilter
          value={search.kind}
          onChange={(kind) =>
            void navigate({
              to: ROUTE,
              search: { strategy: search.strategy, kind, offset: undefined },
            })
          }
        />
        {history.isPending || correctedOffset !== offset ? (
          <p className="page-state" role="status">
            {t("page.loading")}
          </p>
        ) : history.isError ? (
          <div className="page-state page-state--error" role="alert">
            <p>{t("history.backtests.error")}</p>
            <Button tone="ghost" onClick={() => history.refetch()}>
              {t("page.error.retry")}
            </Button>
          </div>
        ) : history.data.total === 0 ? (
          <EmptyState
            title={t("history.backtests.emptyTitle")}
            description={
              search.strategy
                ? t("history.backtests.filteredEmpty")
                : search.kind
                  ? t("history.backtests.kindEmpty")
                  : t("history.backtests.empty")
            }
          />
        ) : (
          <>
            <div className="data-list-page__scroll">
              <table className="data-list-page__table">
                <caption className="sr-only">
                  {t("history.backtests.caption")}
                </caption>
                <thead>
                  <tr>
                    <th scope="col">{t("history.backtests.run")}</th>
                    <th scope="col">{t("history.backtests.kind")}</th>
                    <th scope="col">{t("history.backtests.status")}</th>
                    <th scope="col">{t("history.backtests.strategy")}</th>
                    <th scope="col">{t("history.backtests.result")}</th>
                    <th scope="col">{t("history.backtests.time")}</th>
                    <th scope="col">{t("history.actions")}</th>
                  </tr>
                </thead>
                <tbody>
                  {history.data.items.map((item) => (
                    <tr key={item.run.run_id}>
                      <td>
                        <RunTitle summary={item} titles={titles} />
                        <br />
                        <code
                          className="data-list-page__hash"
                          title={item.run.run_id}
                        >
                          {item.run.run_id.slice(0, 8)}
                        </code>
                        <br />
                        <span className="data-list-page__hash">
                          {runStageLabel(item.run.stage)}
                        </span>
                      </td>
                      <td>
                        <Badge tone="neutral">{runKindLabel(item.kind)}</Badge>
                        {item.experiment_id === null ? null : (
                          <>
                            <br />
                            <Link
                              className="data-list-page__hash"
                              to="/research/experiments/$experimentId"
                              params={{ experimentId: item.experiment_id }}
                            >
                              {t("history.backtests.experiment").replace(
                                "{experiment}",
                                item.experiment_id,
                              )}
                            </Link>
                          </>
                        )}
                        {item.experiment_paused ? (
                          <>
                            <br />
                            <Badge tone="warn">
                              {t("history.backtests.experimentPaused")}
                            </Badge>
                          </>
                        ) : null}
                      </td>
                      <td>
                        <Badge tone={RUN_STATUS[item.run.status].tone}>
                          {runStatusLabel(item.run.status)}
                        </Badge>
                        <br />
                        {Math.round(item.run.progress * 100)}%
                        <BacktestRunFailure
                          run={item.run}
                          className="data-list-page__error"
                          announce={false}
                        />
                      </td>
                      <td>
                        <StrategySource summary={item} />
                        {/* 재현 해시는 목록에서 접어 둔다. 결과 화면의 Manifest 가 전체를 보인다(RD-06-A). */}
                        <details className="ui-disclosure data-list-page__provenance-details">
                          <summary>{t("history.backtests.provenance")}</summary>
                          <Provenance summary={item} />
                        </details>
                      </td>
                      <td>
                        <RunHeadline headline={item.headline} layout="inline" />
                        <RunDataBrief
                          conditions={item.conditions}
                          data={item.data}
                          completed={item.run.status === "completed"}
                        />
                      </td>
                      <td>
                        {displayTime(item.run.created_at)}
                        <br />
                        <span className="data-list-page__hash">
                          {t("history.backtests.updated")} ·{" "}
                          {displayTime(item.run.updated_at)}
                        </span>
                      </td>
                      <td>
                        <Link
                          className="ui-button ui-button--secondary ui-button--small"
                          to="/research/backtests/$runId"
                          params={{ runId: item.run.run_id }}
                        >
                          {t("history.backtests.open")}
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <nav
              className="data-list-page__pager"
              aria-label={t("history.backtests.pagination")}
            >
              <Button
                size="small"
                tone="ghost"
                disabled={offset === 0}
                onClick={() => move(Math.max(0, offset - PAGE_SIZE))}
              >
                {t("history.previous")}
              </Button>
              <span>
                {offset + 1}–{Math.min(offset + PAGE_SIZE, history.data.total)}{" "}
                / {history.data.total}
              </span>
              <Button
                size="small"
                tone="ghost"
                disabled={offset + PAGE_SIZE >= history.data.total}
                onClick={() => move(offset + PAGE_SIZE)}
              >
                {t("history.next")}
              </Button>
            </nav>
          </>
        )}
      </div>
    </section>
  );
};
