import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import {
  backtestHistoryQuery,
  useBacktestHoldings,
  type BacktestRunSummary,
} from "../../../entities/backtest";
import { useFieldNames } from "../../../entities/dataset";
import { ChangeList, researchNoteQuery, useRevisionChanges } from "../../../entities/strategy";
import type { RunHeadline } from "../../../shared/api";
import { t, tFill } from "../../../shared/config";
import { Link } from "../../../shared/lib/router";
import { Badge } from "../../../shared/ui";
import "./result-context.css";

const BACKTEST_LIMIT = 200;

const percent = (value: number | null | undefined): string =>
  value == null ? "—" : `${value > 0 ? "+" : value < 0 ? "−" : ""}${(Math.abs(value) * 100).toFixed(2)}%`;

type ResultContextProps = {
  strategyId: string;
  revision: number;
  /** 이 실행의 목록 요약(실행 조건 · 머리 지표). */
  summary: BacktestRunSummary;
};

/**
 * 결과 머리 띠: 이 버전에서 바꾼 것과, 같은 실행 조건으로 돌린 직전 버전 실행의 숫자. 숫자는 실행 목록이
 * 실어 온 머리 지표 그대로이고 여기서 빼거나 다시 계산하지 않는다 — 나란히 놓기만 한다.
 */
export const ResultContext = ({ strategyId, revision, summary }: ResultContextProps) => {
  const fieldName = useFieldNames();
  const names = useMemo(() => ({ field: fieldName }), [fieldName]);
  const base = revision > 1 ? revision - 1 : null;
  const changes = useRevisionChanges(strategyId, base, revision, names);
  const history = useQuery({
    ...backtestHistoryQuery({ strategyId, kind: "single", limit: BACKTEST_LIMIT }),
    enabled: base !== null,
  });
  // 견줄 수 있는 실행: 실행 설정과 요청 파라미터 값이 모두 같은 실행(backend 가 낸 키).
  const comparisonKey = summary.conditions?.comparison_key;
  const previous =
    base === null || comparisonKey == null
      ? undefined
      : (history.data?.items ?? [])
          .filter(
            (item) =>
              item.run.status === "completed" &&
              item.strategy_provenance.kind === "saved_revision" &&
              item.strategy_provenance.revision === base &&
              item.conditions?.comparison_key === comparisonKey,
          )
          .sort((left, right) => right.run.created_at.localeCompare(left.run.created_at))[0];
  const metric = (name: string, pick: (headline: RunHeadline) => number | null) =>
    tFill("backtest.context.metric", {
      name,
      base,
      target: revision,
      before: percent(previous?.headline ? pick(previous.headline) : null),
      after: percent(summary.headline ? pick(summary.headline) : null),
    });
  return (
    <section className="result-context" aria-label={t("backtest.context.title")}>
      <div>
        <h3>
          {base === null
            ? t("history.session.changes")
            : tFill("backtest.context.changes", { base, target: revision })}
        </h3>
        {base === null ? (
          <p className="result-context__hint">{t("backtest.context.firstVersion")}</p>
        ) : (
          <>
            <ChangeList changes={changes} limit={3} />
            <span className="result-context__actions">
              <Link
                to="/research/strategies/$strategyId/compare"
                params={{ strategyId }}
                search={{ versions: `${base},${revision}` }}
              >
                {t("backtest.context.diff")}
              </Link>
              <Link
                to="/research/strategies/$strategyId/check"
                params={{ strategyId }}
                search={{ base, target: revision }}
              >
                {t("backtest.context.check")}
              </Link>
            </span>
          </>
        )}
      </div>
      {base === null ? null : (
        <div>
          <h3>{t("backtest.context.previous")}</h3>
          {previous === undefined ? (
            <p className="result-context__hint">
              {history.isPending ? t("page.loading") : tFill("backtest.context.previousNone", { base })}
            </p>
          ) : (
            <>
              <p>{metric(t("history.backtests.totalReturn"), (headline) => headline.total_return)}</p>
              <p>{metric(t("history.backtests.maxDrawdown"), (headline) => headline.max_drawdown)}</p>
              <Link to="/research/backtests/$runId" params={{ runId: previous.run.run_id }}>
                {tFill("backtest.context.previousRun", { base })}
              </Link>
            </>
          )}
        </div>
      )}
    </section>
  );
};

type ResultCaveatsProps = { runId: string; strategyId: string | null | undefined };

/**
 * 「운일까, 튼튼할까」에 더하는 두 가지: 수익이 한 종목에 기댔는지(backend 판정 그대로)와, 앱 밖에서 해 본
 * 조합 수(사용자가 적어 둔 값). 둘 다 알리기만 하고 검증 통계는 바꾸지 않는다.
 */
export const ResultCaveats = ({ runId, strategyId }: ResultCaveatsProps) => {
  const holdings = useBacktestHoldings(runId, true);
  const note = useQuery({ ...researchNoteQuery(strategyId ?? ""), enabled: Boolean(strategyId) });
  const concentration = holdings.data?.concentration;
  const outside = note.data?.outside_trials ?? 0;
  const showConcentration =
    concentration !== undefined && concentration.status !== "no_positions";
  if (!showConcentration && outside <= 0) return null;
  return (
    <div className="result-caveats">
      {showConcentration ? (
        <section aria-label={t("backtest.concentration.title")}>
          <h4>
            {t("backtest.concentration.title")}{" "}
            {concentration.flagged ? (
              <Badge tone="warn">{t("backtest.concentration.flagged")}</Badge>
            ) : null}
          </h4>
          {concentration.status === "return_near_zero" ? (
            <p>{t("backtest.concentration.nearZero")}</p>
          ) : (
            <>
              <p>
                {tFill("backtest.concentration.available", {
                  account: percent(concentration.account_return),
                  name:
                    concentration.top_security?.name ??
                    concentration.top_security?.ticker ??
                    concentration.top_security?.security_id ??
                    "—",
                  contribution:
                    concentration.top_contribution == null
                      ? "—"
                      : (concentration.top_contribution * 100).toFixed(2),
                  without: percent(concentration.return_without_top),
                })}
              </p>
              {concentration.flagged ? <p>{t("backtest.concentration.flaggedHint")}</p> : null}
              <p className="result-context__hint">{t("backtest.concentration.approx")}</p>
            </>
          )}
        </section>
      ) : null}
      {outside > 0 ? (
        <p className="result-caveats__warning" role="note">
          {tFill("history.session.outsideTrialsWarning", {
            count: outside.toLocaleString("ko-KR"),
          })}
        </p>
      ) : null}
    </div>
  );
};
