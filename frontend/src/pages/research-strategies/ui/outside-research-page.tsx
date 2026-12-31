import { useQuery } from "@tanstack/react-query";
import { useId, useRef, useState, type ChangeEvent } from "react";
import { flushSync } from "react-dom";

import { CHART_SERIES_COLORS, LineChart } from "../../../entities/backtest";
import { strategyLatestQuery } from "../../../entities/strategy";
import {
  failureReason,
  type OutsideResearchColumnBody,
  type OutsideResearchFileBody,
} from "../../../shared/api";
import { t, tFill } from "../../../shared/config";
import { displayTime } from "../../../shared/lib/display-time";
import { Link, useParams } from "../../../shared/lib/router";
import { Badge, Button, FailureNotice } from "../../../shared/ui";
import "../../../shared/ui/data-list.css";
import {
  OUTSIDE_ROWS_PAGE_SIZE,
  outsideResearchErrorMessage,
  useOutsideResearch,
  useOutsideResearchCurves,
  useOutsideResearchRows,
  type OutsideRowsPage,
} from "../model/use-outside-research";
import { useResearchNote } from "../model/use-research-note";
import "./outside-research.css";

const ROUTE = "/research/strategies/$strategyId/outside";
/** 한 번에 겹치는 곡선 수: 선마다 다른 색을 쓸 수 있는 만큼이다(backend 가 받는 수보다 적다). */
const CURVES_MAX = CHART_SERIES_COLORS.length;
/** 곡선 파일을 처음 열 때 겹쳐 두는 열 수. */
const DEFAULT_CURVES = 4;

const count = (value: number) => value.toLocaleString("ko-KR");

type ImportFailure = { name: string; error: unknown };

/** 결과 표의 한 쪽. 숫자 열은 처음 누르면 큰 값부터, 글자 열은 가나다순부터 가린다. */
const RowsView = ({ strategyId, file }: { strategyId: string; file: OutsideResearchFileBody }) => {
  const [page, setPage] = useState<OutsideRowsPage>({
    offset: 0,
    sortBy: null,
    descending: false,
  });
  const rows = useOutsideResearchRows(strategyId, file.file_id, page);
  const sort = (column: OutsideResearchColumnBody) =>
    setPage((current) => ({
      offset: 0,
      sortBy: column.name,
      descending: current.sortBy === column.name ? !current.descending : column.numeric,
    }));
  const total = file.row_count;
  const from = total === 0 ? 0 : page.offset + 1;
  const to = Math.min(page.offset + OUTSIDE_ROWS_PAGE_SIZE, total);
  if (rows.isError)
    return (
      <p role="alert">{outsideResearchErrorMessage(rows.error, "history.outside.rowsError")}</p>
    );
  return (
    <>
      <div className="outside-research__scroll">
        <table className="data-list-page__table outside-research__rows">
          <thead>
            <tr>
              {file.columns.map((column) => (
                <th
                  key={column.name}
                  scope="col"
                  aria-sort={
                    page.sortBy !== column.name
                      ? undefined
                      : page.descending
                        ? "descending"
                        : "ascending"
                  }
                  className={column.numeric ? "outside-research__number" : undefined}
                >
                  <button
                    type="button"
                    className="outside-research__sort"
                    aria-label={tFill("history.outside.sortBy", { column: column.name })}
                    onClick={() => sort(column)}
                  >
                    {column.name}
                    {page.sortBy === column.name ? (
                      <span aria-hidden="true">{page.descending ? " ↓" : " ↑"}</span>
                    ) : null}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(rows.data?.rows ?? []).map((row, index) => (
              <tr key={page.offset + index}>
                {row.map((cell, position) => (
                  <td
                    key={file.columns[position]?.name ?? position}
                    className={
                      file.columns[position]?.numeric ? "outside-research__number" : undefined
                    }
                  >
                    {cell ?? "—"}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="data-list-page__actions">
        <span role="status">
          {tFill("history.outside.page", { from: count(from), to: count(to), total: count(total) })}
        </span>
        <Button
          tone="ghost"
          size="small"
          disabled={page.offset === 0}
          onClick={() =>
            setPage((current) => ({
              ...current,
              offset: Math.max(0, current.offset - OUTSIDE_ROWS_PAGE_SIZE),
            }))
          }
        >
          {t("history.outside.prev")}
        </Button>
        <Button
          tone="ghost"
          size="small"
          disabled={to >= total}
          onClick={() =>
            setPage((current) => ({ ...current, offset: current.offset + OUTSIDE_ROWS_PAGE_SIZE }))
          }
        >
          {t("history.outside.next")}
        </Button>
      </div>
    </>
  );
};

/**
 * 곡선 파일(첫 열이 날짜)에서 고른 열을 겹친다. 고른 열은 파일의 열 순서로 두어 고른 순서가 선 색을 바꾸지
 * 않는다. 조회는 앞서 읽은 곡선을 쥐고 있으므로(열을 모두 꺼도) 지금 고른 열만 그린다.
 */
const CurvesView = ({
  strategyId,
  file,
}: {
  strategyId: string;
  file: OutsideResearchFileBody;
}) => {
  const groupId = useId();
  const available = file.columns.slice(1).map((column) => column.name);
  const [picked, setPicked] = useState<string[]>(() => available.slice(0, DEFAULT_CURVES));
  const curves = useOutsideResearchCurves(strategyId, file.file_id, picked);
  const series = (curves.data?.series ?? []).filter((item) => picked.includes(item.name));
  const toggle = (name: string) =>
    setPicked((current) =>
      current.includes(name)
        ? current.filter((item) => item !== name)
        : available.filter((item) => item === name || current.includes(item)),
    );
  return (
    <>
      <fieldset className="outside-research__pick" aria-describedby={`${groupId}-hint`}>
        <legend>{tFill("history.outside.curvesPick", { max: CURVES_MAX })}</legend>
        {available.map((name) => {
          const checked = picked.includes(name);
          return (
            <label key={name}>
              <input
                type="checkbox"
                checked={checked}
                disabled={!checked && picked.length >= CURVES_MAX}
                onChange={() => toggle(name)}
              />
              {name}
            </label>
          );
        })}
      </fieldset>
      <p className="outside-research__hint" id={`${groupId}-hint`}>
        {t("history.outside.curvesHint")}
      </p>
      {curves.isError ? (
        <p role="alert">
          {outsideResearchErrorMessage(curves.error, "history.outside.curvesError")}
        </p>
      ) : (
        <LineChart
          title={file.name}
          series={series.map((item, index) => ({
            label: item.name,
            color: CHART_SERIES_COLORS[index % CHART_SERIES_COLORS.length]!,
            values: item.values,
          }))}
          summary={tFill("history.outside.curvesSummary", { count: series.length })}
        />
      )}
    </>
  );
};

type NotedCountProps = {
  tableRows: number;
  note: { status: "loading" } | { status: "failed" } | { status: "loaded"; outsideTrials: number | null };
  saving: boolean;
  onApply: (outsideTrials: number) => void;
};

/**
 * 세션에 적힌 앱 밖 탐색 횟수와 「줄 수 합을 횟수로 적기」. 연구 기록을 읽은 뒤에만 적을 수 있다 — 횟수 저장은
 * 결론과 함께 통째로 바꿔 적으므로, 읽지 못한 채 적으면 적어 둔 결론이 지워진다.
 */
export const NotedCount = ({ tableRows, note, saving, onApply }: NotedCountProps) => {
  if (note.status === "loading") return <p role="status">{t("page.loading")}</p>;
  if (note.status === "failed") return <p role="alert">{t("history.outside.countLoadError")}</p>;
  const noted = note.outsideTrials;
  return (
    <>
      <p>
        {tFill("history.outside.countNoted", {
          count: noted === null ? t("history.outside.countNone") : count(noted),
        })}
      </p>
      {tableRows > 0 && tableRows !== noted ? (
        <div>
          <Button
            tone="secondary"
            size="small"
            disabled={saving}
            onClick={() => onApply(tableRows)}
          >
            {tFill("history.outside.countApply", { count: count(tableRows) })}
          </Button>
        </div>
      ) : null}
    </>
  );
};

export const OutsideResearchPage = () => {
  const { strategyId } = useParams({ from: ROUTE });
  const inputId = useId();
  const latest = useQuery(strategyLatestQuery(strategyId));
  const { listing, importFile, remove } = useOutsideResearch(strategyId);
  const research = useResearchNote(strategyId);
  const [selected, setSelected] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const filesHeading = useRef<HTMLHeadingElement>(null);
  const confirmButton = useRef<HTMLButtonElement>(null);
  const [deleteButtons] = useState(() => new Map<string, HTMLButtonElement>());
  const askDelete = (fileId: string) => {
    flushSync(() => setConfirming(fileId));
    confirmButton.current?.focus();
  };
  const cancelDelete = (fileId: string) => {
    flushSync(() => setConfirming(null));
    deleteButtons.get(fileId)?.focus();
  };
  const confirmDelete = (fileId: string) => {
    flushSync(() => setConfirming(null));
    filesHeading.current?.focus();
    remove.mutate(fileId);
  };
  const [failures, setFailures] = useState<ImportFailure[]>([]);
  const title = latest.data?.spec.title || t("page.revision.untitled");
  const files = listing.data?.files ?? [];
  const viewing = files.find((file) => file.file_id === selected) ?? files[0];
  const tableRows = listing.data?.table_rows ?? 0;

  const importFiles = async (event: ChangeEvent<HTMLInputElement>) => {
    const chosen = [...(event.target.files ?? [])];
    event.target.value = "";
    const failed: ImportFailure[] = [];
    for (const file of chosen) {
      try {
        const imported = await importFile.mutateAsync(file);
        setSelected(imported.file_id);
      } catch (error) {
        failed.push({ name: file.name, error });
      }
    }
    setFailures(failed);
  };

  return (
    <section className="page outside-research" aria-labelledby="outside-research-title">
      <header className="outside-research__header">
        <Link to="/research/strategies/$strategyId" params={{ strategyId }}>
          {tFill("history.compare.back", { title })}
        </Link>
        <h1 id="outside-research-title">{t("history.outside.title")}</h1>
        <p className="outside-research__hint">{t("history.outside.lead")}</p>
      </header>

      <section aria-labelledby="outside-research-files">
        <div className="outside-research__bar">
          <h2 id="outside-research-files" ref={filesHeading} tabIndex={-1}>
            {t("history.outside.files")}
          </h2>
          <span>
            <input
              id={inputId}
              className="sr-only"
              type="file"
              accept=".csv,text/csv"
              multiple
              disabled={importFile.isPending}
              onChange={(event) => void importFiles(event)}
            />
            <label className="ui-button ui-button--primary ui-button--small" htmlFor={inputId}>
              {importFile.isPending ? t("history.outside.importing") : t("history.outside.import")}
            </label>
          </span>
        </div>
        {failures.map((failure) => (
          <FailureNotice
            key={failure.name}
            title={tFill("history.outside.importFailed", { name: failure.name })}
            message={outsideResearchErrorMessage(failure.error)}
            reason={failureReason(failure.error)}
          />
        ))}
        {remove.isError ? (
          <p role="alert">
            {outsideResearchErrorMessage(remove.error, "history.outside.deleteFailed")}
          </p>
        ) : null}
        {listing.isPending ? (
          <p role="status">{t("page.loading")}</p>
        ) : listing.isError ? (
          <p role="alert">{t("history.outside.listError")}</p>
        ) : files.length === 0 ? (
          <p className="page-state">{t("history.outside.filesEmpty")}</p>
        ) : (
          <div className="outside-research__scroll">
            <table className="data-list-page__table">
              <thead>
                <tr>
                  <th scope="col">{t("history.outside.file")}</th>
                  <th scope="col">{t("history.outside.kind")}</th>
                  <th scope="col" className="outside-research__number">
                    {t("history.outside.rows")}
                  </th>
                  <th scope="col">{t("history.outside.importedAt")}</th>
                  <th scope="col">
                    <span className="sr-only">{t("history.outside.actions")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {files.map((file) => (
                  <tr key={file.file_id}>
                    <th scope="row">
                      <button
                        type="button"
                        className="outside-research__file"
                        aria-label={tFill("history.outside.view", { name: file.name })}
                        aria-pressed={viewing?.file_id === file.file_id}
                        onClick={() => setSelected(file.file_id)}
                      >
                        {file.name}
                      </button>{" "}
                      {viewing?.file_id === file.file_id ? (
                        <Badge tone="info">{t("history.outside.viewing")}</Badge>
                      ) : null}
                    </th>
                    <td>{t(`history.outside.kind.${file.kind}`)}</td>
                    <td className="outside-research__number">{count(file.row_count)}</td>
                    <td>{displayTime(file.imported_at)}</td>
                    <td>
                      {confirming === file.file_id ? (
                        <span
                          className="data-list-page__actions"
                          role="group"
                          aria-label={tFill("history.outside.delete", { name: file.name })}
                        >
                          <span id={`${inputId}-confirm`}>{t("history.outside.deleteConfirm")}</span>
                          <Button
                            ref={confirmButton}
                            tone="danger"
                            size="small"
                            disabled={remove.isPending}
                            aria-describedby={`${inputId}-confirm`}
                            onClick={() => confirmDelete(file.file_id)}
                          >
                            {t("history.outside.deleteYes")}
                          </Button>
                          <Button
                            tone="ghost"
                            size="small"
                            onClick={() => cancelDelete(file.file_id)}
                          >
                            {t("history.outside.deleteNo")}
                          </Button>
                        </span>
                      ) : (
                        <Button
                          ref={(node) => {
                            if (node === null) deleteButtons.delete(file.file_id);
                            else deleteButtons.set(file.file_id, node);
                          }}
                          tone="ghost"
                          size="small"
                          aria-label={tFill("history.outside.delete", { name: file.name })}
                          onClick={() => askDelete(file.file_id)}
                        >
                          {t("history.outside.deleteYes")}
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section aria-labelledby="outside-research-count">
        <h2 id="outside-research-count">{t("history.outside.count")}</h2>
        <p>{tFill("history.outside.countRows", { count: count(tableRows) })}</p>
        <NotedCount
          tableRows={tableRows}
          note={
            research.note.isSuccess
              ? { status: "loaded", outsideTrials: research.note.data.outside_trials ?? null }
              : { status: research.note.isPending ? "loading" : "failed" }
          }
          saving={research.update.isPending}
          onApply={(outside_trials) => research.update.mutate({ outside_trials })}
        />
        {research.update.isError ? <p role="alert">{t("history.outside.countError")}</p> : null}
        <p className="outside-research__hint">{t("history.outside.countHint")}</p>
      </section>

      {viewing === undefined ? null : (
        <section aria-labelledby="outside-research-view">
          <h2 id="outside-research-view">
            {tFill("history.outside.tableOf", {
              name: viewing.name,
              count: count(viewing.row_count),
            })}
          </h2>
          {viewing.kind === "curves" ? (
            <CurvesView key={viewing.file_id} strategyId={strategyId} file={viewing} />
          ) : (
            <RowsView key={viewing.file_id} strategyId={strategyId} file={viewing} />
          )}
        </section>
      )}
    </section>
  );
};
