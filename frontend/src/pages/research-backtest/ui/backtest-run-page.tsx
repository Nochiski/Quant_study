import { RUN_STATUS, runStageLabel, runStatusLabel } from "../../../entities/backtest";

import { useId, useRef, useState } from "react";

import {
  BacktestAccountReport,
  BacktestFactorRegression,
  BacktestHoldings,
  BacktestValidationReport,
  useBacktestAccountReport,
  useBacktestMarketReference,
  useBacktestValidationReport,
  BacktestResultFailure,
  BacktestRunDetail,
  BacktestRunFailure,
  useBacktestRequest,
  useBacktestSummary,
  useBacktestResult,
  useBacktestStatus,
  useRunEnvironmentSchema,
} from "../../../entities/backtest";
import { useEquityUniverses } from "../../../entities/dataset";
import {
  strategyRevisionLabel,
  useStrategyTitles,
} from "../../../entities/strategy";
import { AssistStrategySidebar } from "../../../features/assist-strategy";
import { CheckCapacity } from "../../../features/check-capacity";
import { RobustnessCheck } from "../../../features/check-robustness";
import {
  BacktestRunActions,
  rememberRunEnvironment,
  universeDisplayName,
} from "../../../features/run-backtest";
import { t } from "../../../shared/config";
import { Link, useNavigate, useParams } from "../../../shared/lib/router";
import { Badge, Button } from "../../../shared/ui";
import { ResultCaveats, ResultContext } from "./result-context";
import "./backtest-run-page.css";



/**
 * 결과 화면 우측 AI 패널의 열림 상태(결과 설명 spec R1). 페이지의 local UI state다.
 *
 * `mounted`는 처음 연 뒤로 계속 true다 — 닫았다 열어도 대화가 이어지고, 열기 전에는 어시스턴트
 * 질의가 나가지 않는다. 다른 실행으로 옮기면 둘 다 처음으로 되돌린다. 앞 실행에서 고른 대화가
 * 다음 실행의 사이드바에 남지 않게 하려는 것이다.
 */
type AssistantPanel = { runId: string; open: boolean; mounted: boolean };

/** 실행 중에는 진행 상태를, 완료되면 계좌 요약과 원본 결과를 보인다. */
export const BacktestRunPage = () => {
  const { runId } = useParams({ from: "/research/backtests/$runId" });
  const navigate = useNavigate();
  const status = useBacktestStatus(runId);
  const request = useBacktestRequest(runId);
  const completed = status.data?.status === "completed";
  const summary = useBacktestSummary(runId, completed);
  const source = summary.data?.strategy_provenance;
  const titles = useStrategyTitles([source?.strategy_id]);
  const result = useBacktestResult(runId, completed);
  const validationReport = useBacktestValidationReport(runId, completed && result.data !== undefined);
  const accountReport = useBacktestAccountReport(runId, completed);
  const marketReference = useBacktestMarketReference(runId, completed);
  // run 상세의 실행 설정 칸 이름·단위·값 이름은 실행 설정 스키마에서 읽는다(DEFECT-242-04).
  const runEnvironmentSchema = useRunEnvironmentSchema();
  const environmentFields = runEnvironmentSchema.data === undefined ? null : runEnvironmentSchema.environmentFields;
  const universes = useEquityUniverses().data;
  const assistantId = useId();
  const toggleRef = useRef<HTMLButtonElement>(null);
  const [panel, setPanel] = useState<AssistantPanel>({
    runId,
    open: false,
    mounted: false,
  });
  // 렌더 중에 실행 전환을 반영한다. effect로 미루면 앞 실행의 대화가 한 프레임 새 실행 화면에 보인다
  // (`frontend/docs/development/react-effects.md`).
  if (panel.runId !== runId) {
    setPanel({ runId, open: false, mounted: false });
  }
  const toggleAssistant = () =>
    setPanel((previous) => ({
      ...previous,
      open: !previous.open,
      mounted: true,
    }));
  const closeAssistant = () => {
    setPanel((previous) => ({ ...previous, open: false }));
    toggleRef.current?.focus();
  };

  if (status.isPending) {
    return (
      <div className="page">
        <p className="page-state">{t("page.loading")}</p>
      </div>
    );
  }
  if (status.isError || !status.data) {
    return (
      <div className="page">
        <BacktestResultFailure error={status.error} className="page-state page-state--error" />
      </div>
    );
  }
  const state = status.data;
  // 설명할 결과는 완료된 실행에만 있다. 진행 중·실패한 실행에는 진입점을 두지 않는다(spec R6).
  const assistantAvailable = completed && result.data !== undefined;
  const assistantOpen = assistantAvailable && panel.open;
  const provenance = result.data?.manifest.strategy_provenance ?? source;
  return (
    <div
      className={
        assistantOpen
          ? "page backtest-run-layout backtest-run-layout--assistant"
          : "page backtest-run-layout"
      }
    >
      <div className="backtest-run-layout__main">
        <header className="page-header">
          <h1>{t("page.backtest.title")}</h1>
          {/* 무엇을 돌린 실행인지 이름으로 먼저 보이고 run id 는 재현용으로 곁에 둔다. */}
          {source?.strategy_id && source.revision ? (
            <strong>
              {source.kind === "saved_revision" ? (
                <Link
                  to="/research/strategies/$strategyId"
                  params={{ strategyId: source.strategy_id }}
                >
                  {strategyRevisionLabel(titles, source.strategy_id, source.revision)}
                </Link>
              ) : (
                strategyRevisionLabel(titles, source.strategy_id, source.revision)
              )}
            </strong>
          ) : null}
          <code className="backtest-run-layout__run-id">{state.run_id}</code>
          <span role="status" aria-label={t("page.backtest.status")}>
            <Badge tone={RUN_STATUS[state.status].tone}>{runStatusLabel(state.status)}</Badge>
          </span>
          <BacktestRunActions
            runId={runId}
            status={state.status}
            request={request.data}
            requestFailed={request.isError}
            onReplayed={(nextRunId) =>
              void navigate({
                to: "/research/backtests/$runId",
                params: { runId: nextRunId },
              })
            }
          />
          {/* 새 실험 화면이 이 실행의 요청을 기반으로 읽는다. 실험 trial·검증 실행의 요청은 창 구간과 칸 값으로
              좁혀져 있어 단일 실행에서만 연다(종류는 서버 판정, #402 리뷰 P2-2). 저장 리비전만 기반이 되는지는
              backend 가 판정한다. */}
          {summary.data?.kind === "single" ? (
            <Link
              className="ui-button ui-button--secondary ui-button--small"
              to="/research/experiments/new"
              search={{ run: runId }}
            >
              {t("backtest.actions.experiment")}
            </Link>
          ) : null}
          {/* 저장 리비전으로 돈 실행만 그 리비전 편집기로 보낸다. 인라인 초안은 돌아갈 문서가 없다. */}
          {provenance?.kind === "saved_revision" &&
          provenance.strategy_id != null &&
          provenance.revision != null ? (
            <Link
              className="ui-button ui-button--secondary ui-button--small"
              to="/research/strategies/$strategyId/revisions/$revision"
              params={{
                strategyId: provenance.strategy_id,
                revision: String(provenance.revision),
              }}
              // 편집기가 이 실행의 기간 · 유니버스 · 비용으로 열리게 한다(조건만 바꿔 다시 돌릴 수 있다).
              onClick={() => {
                const environment = request.data?.environment;
                if (environment && provenance.strategy_id)
                  rememberRunEnvironment(provenance.strategy_id, environment, environmentFields);
              }}
            >
              {t("backtest.result.rules")}
            </Link>
          ) : null}
          {assistantAvailable ? (
            <Button
              ref={toggleRef}
              size="small"
              aria-expanded={assistantOpen}
              aria-controls={assistantId}
              onClick={toggleAssistant}
            >
              {t("page.backtest.askAi")}
            </Button>
          ) : null}
        </header>
        {completed ? null : (
          <p
            className="page-state"
            role="status"
            aria-label={t("page.backtest.progress")}
          >
            {runStageLabel(state.stage)} · {Math.round(state.progress * 100)}%
          </p>
        )}
        {RUN_STATUS[state.status].active ? (
          <progress
            className="backtest-run-layout__bar"
            value={state.progress}
            max={1}
            aria-label={t("page.backtest.progress")}
          />
        ) : null}
        {state.message ? <details className="ui-disclosure"><summary>{t("ui.failure.serverReason")}</summary><p>{state.message}</p></details> : null}
        <BacktestRunFailure
          run={state}
          className="page-state page-state--error"
        />
        {completed && result.isPending ? (
          <p className="page-state" role="status">
            {t("page.loading")}
          </p>
        ) : null}
        <BacktestResultFailure
          error={result.error}
          className="page-state page-state--error"
        />
        {result.data &&
        summary.data &&
        !summary.isPlaceholderData &&
        provenance?.kind === "saved_revision" &&
        provenance.strategy_id != null &&
        provenance.revision != null ? (
          <ResultContext
            strategyId={provenance.strategy_id}
            revision={provenance.revision}
            summary={summary.data}
          />
        ) : null}
        {result.data ? (
          <BacktestRunDetail
            result={result.data}
            validationReport={
              <BacktestValidationReport
                report={validationReport.data}
                error={validationReport.error}
                loading={validationReport.isPending}
                fetching={validationReport.isFetching}
                refresh={() => { void validationReport.refresh(); }}
              >
                {/* 실행 종류(서버 판정)를 읽은 뒤에 붙인다 — 단일 실행에서만 확인 실험을 만든다. */}
                {summary.data ? (
                  <RobustnessCheck runId={runId} single={summary.data.kind === "single"} />
                ) : null}
                <ResultCaveats runId={runId} strategyId={provenance?.strategy_id} />
              </BacktestValidationReport>
            }
            account={accountReport.data?.summary}
            marketReference={marketReference.data}
            holdings={<BacktestHoldings runId={runId} enabled={completed} />}
            regression={
              <BacktestFactorRegression runId={runId} fingerprint={result.data.manifest.run_fingerprint} />
            }
            capacityCheck={
              <CheckCapacity runId={runId} request={request.isError ? undefined : request.data} requestError={request.error} reloadRequest={() => { void request.refetch(); }} single={summary.data?.kind === "single"} />
            }
            accountReport={
              <BacktestAccountReport
                report={accountReport.data}
                error={accountReport.error}
                loading={accountReport.isPending}
                retry={() => { void accountReport.refetch(); }}
              />
            }
            environmentFields={environmentFields}
            universeName={(id) => universeDisplayName(universes, id)}
            data={
              summary.data === undefined || summary.isPlaceholderData
                ? undefined
                : (summary.data.data ?? null)
            }
          />
        ) : null}
      </div>
      {assistantAvailable && panel.mounted ? (
        // 결과 화면의 AI 패널. landmark·이름·제목은 여기가 소유하고 채팅 feature는 이름 없는
        // `<section>`이다(B-04 슬롯 계약과 같다). 모드는 서버가 세션(run_id)으로 정한다(spec R5).
        <aside
          id={assistantId}
          className="backtest-run-layout__assistant"
          aria-labelledby={`${assistantId}-title`}
          hidden={!assistantOpen}
        >
          <h2 id={`${assistantId}-title`}>{t("page.backtest.assistant")}</h2>
          <AssistStrategySidebar
            documentRef={{ run_id: runId }}
            copy="result"
            onClose={closeAssistant}
          />
        </aside>
      ) : null}
    </div>
  );
};
