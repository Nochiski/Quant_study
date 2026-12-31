import { runDataSourceName } from "../../../entities/backtest";
import type { BacktestRunSummary, RunConditions } from "../../../shared/api";
import { t, tFill } from "../../../shared/config";

export const COMPARE_MIN = 2;
export const COMPARE_MAX = 4;

/**
 * 주소의 `versions`(`1,2,3`)를 오름차순 버전 목록으로 읽는다. 양의 정수가 아니거나 겹친 값은 버리고,
 * 2~4개가 아니면 null 이다 — 화면이 고르라고 안내한다.
 */
export const parseVersions = (raw: string | undefined): number[] | null => {
  const versions = [
    ...new Set(
      (raw ?? "")
        .split(",")
        .map((item) => Number(item.trim()))
        .filter((item) => Number.isInteger(item) && item > 0),
    ),
  ].sort((left, right) => left - right);
  return versions.length >= COMPARE_MIN && versions.length <= COMPARE_MAX ? versions : null;
};

export type ComparisonGroup = {
  /** 실행 조건 요약. 요약이 없는 옛 실행의 묶음은 null 이다. */
  conditions: RunConditions | null;
  /** 버전 → 그 버전으로 끝난 가장 최근 실행. 없는 버전은 키가 없다. */
  runs: Map<number, BacktestRunSummary>;
};

/**
 * 고른 버전으로 끝난 단일 백테스트를 견줄 수 있는 것끼리 묶는다 — 무엇이 같아야 견줄 수 있는지는 backend 가 낸
 * `comparison_key` 가 정한다(실행 설정 · 요청 파라미터 값 · 데이터). 키가 다른 실행의 숫자는 한 표에 놓지 않는다. 한 묶음에서 같은 버전의 실행이 여럿이면 가장 최근 것만 든다. 묶음은
 * 든 버전이 많은 순, 같으면 최근 실행이 있는 순이다.
 */
export const comparisonGroups = (
  strategyId: string,
  versions: readonly number[],
  backtests: readonly BacktestRunSummary[],
): ComparisonGroup[] => {
  const wanted = new Set(versions);
  const groups = new Map<string, ComparisonGroup & { latest: string }>();
  for (const summary of backtests) {
    const provenance = summary.strategy_provenance;
    if (
      summary.run.status !== "completed" ||
      provenance.kind !== "saved_revision" ||
      provenance.strategy_id !== strategyId ||
      provenance.revision == null ||
      !wanted.has(provenance.revision)
    )
      continue;
    // 조건 요약이 없는 옛 실행은 서로 견줄 수 있는지 알 수 없다 — 한데 묶지 않고 실행마다 따로 둔다.
    const key = summary.conditions?.comparison_key ?? `run:${summary.run.run_id}`;
    const group = groups.get(key) ?? {
      conditions: summary.conditions ?? null,
      runs: new Map<number, BacktestRunSummary>(),
      latest: "",
    };
    const current = group.runs.get(provenance.revision);
    if (current === undefined || summary.run.created_at > current.run.created_at)
      group.runs.set(provenance.revision, summary);
    if (summary.run.created_at > group.latest) group.latest = summary.run.created_at;
    groups.set(key, group);
  }
  return [...groups.values()].sort(
    (left, right) =>
      right.runs.size - left.runs.size || right.latest.localeCompare(left.latest),
  );
};

/**
 * 묶음 하나에서 backend 에 견줘 달라고 보낼 실행: 고른 버전 순서의 실행 id 와 기준 버전(가장 낮은 버전)의
 * 실행 id. 기준 버전이 이 묶음에서 돈 적이 없으면 기준은 null 이다 — 기준 대비가 비어 온다.
 */
export const groupRuns = (
  group: ComparisonGroup,
  versions: readonly number[],
): { runIds: string[]; baseRunId: string | null } => ({
  runIds: versions.flatMap((revision) => {
    const summary = group.runs.get(revision);
    return summary === undefined ? [] : [summary.run.run_id];
  }),
  baseRunId: group.runs.get(versions[0] ?? Number.NaN)?.run.run_id ?? null,
});

/** 화면에 놓인 묶음의 자리: 몇 번째 묶음인지와 묶음 수. */
export type GroupPosition = { index: number; total: number };

/**
 * 묶음의 이름(기간 · 유니버스). 묶음이 둘 이상이면 번호를 붙여, 기간 · 유니버스가 같고 비용 · 파라미터 값 ·
 * 데이터 종류만 다른 묶음끼리도 표와 차트에서 짝을 찾는다.
 */
export const groupCaption = (group: ComparisonGroup, position: GroupPosition): string => {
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

/**
 * 묶음에 든 실행들의 데이터 출처 이름(겹치면 한 번, 버전 순). 데이터 요약 없이 끝난 옛 실행은 받은 원장 실행과
 * 같은 묶음에 들 수 있어 이름이 둘이 될 수 있다 — 한쪽만 적지 않는다.
 */
export const groupDataNames = (group: ComparisonGroup, versions: readonly number[]): string[] => [
  ...new Set(
    versions.flatMap((revision) => {
      const summary = group.runs.get(revision);
      return summary === undefined ? [] : [runDataSourceName(summary.data ?? null)];
    }),
  ),
];
