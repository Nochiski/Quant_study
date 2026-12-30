import type {
  ChartCandleBody,
  SecuritySeriesDecision,
  SecuritySeriesLine,
  SecuritySeriesView,
} from "../../../shared/api";
import { tFill, tOptional } from "../../../shared/config";

/** 한 버전의 계산 결과와 그 버전 번호. */
export type CheckSide = { revision: number; series: SecuritySeriesView };

/** 보유 구간 하나. 체결 세션 기준이고, 기간 끝까지 들고 있으면 `exit` 가 null 이다. */
export type HeldInterval = {
  entry: string;
  exit: string | null;
  /** 청산을 정한 프레임의 판정(청산 사유를 읽는다). */
  exitDecision: SecuritySeriesDecision | null;
};

/**
 * 판정 목록에서 보유 구간을 읽는다. 진입 · 청산은 backend 가 정한 `change` 이고, 날짜는 그 프레임의 체결
 * 세션(`execution_on`)이다 — 화면은 판정을 다시 하지 않고 이어 붙이기만 한다.
 */
export const heldIntervals = (decisions: readonly SecuritySeriesDecision[]): HeldInterval[] => {
  const intervals: HeldInterval[] = [];
  let open: string | null = null;
  for (const decision of decisions) {
    if (decision.change === "entry") open = decision.execution_on;
    else if (decision.change === "exit" && open !== null) {
      intervals.push({ entry: open, exit: decision.execution_on, exitDecision: decision });
      open = null;
    }
  }
  if (open !== null) intervals.push({ entry: open, exit: null, exitDecision: null });
  return intervals;
};

/** 구간이 걸친 세션 수(`sessions` 는 오름차순 날짜). 진입 세션부터 청산 세션 앞까지 센다. */
export const sessionsHeld = (interval: HeldInterval, sessions: readonly string[]): number =>
  sessions.filter(
    (session) => session >= interval.entry && (interval.exit === null || session < interval.exit),
  ).length;

export type CheckLine = { line: SecuritySeriesLine; revision: number; shared: boolean };

/**
 * 두 버전의 지표선을 한 목록으로: 바꾼 뒤 버전의 선을 먼저, 바꾸기 전에만 있는 선을 뒤에 둔다. 같은 식인
 * 선은 한 번만 그린다(`shared`). 같은 식인지는 backend 가 실어 준 식의 모양(`signature`)으로 가린다 —
 * 연산 · 기간이 같아도 시차가 다르면 다른 선이다.
 */
export const mergedLines = (sides: readonly CheckSide[]): CheckLine[] => {
  const ordered = [...sides].sort((left, right) => right.revision - left.revision);
  const seen = new Map<string, CheckLine>();
  for (const side of ordered)
    for (const line of side.series.lines) {
      const existing = seen.get(line.signature);
      if (existing === undefined)
        // 버전이 하나뿐이면 어느 버전의 선인지 가릴 것이 없다.
        seen.set(line.signature, { line, revision: side.revision, shared: sides.length < 2 });
      else existing.shared = true;
    }
  return [...seen.values()];
};

/**
 * 그릴 봉. 차트 봉이 있으면 계산한 기간의 봉만 쓰고, 없으면(조정 가격만 있는 종목) 종가 한 점짜리 봉을
 * 만든다 — 축과 날짜 눈금을 같은 부품으로 그리려는 것이고 시가 · 고가 · 저가를 지어내지 않는다.
 */
export const checkBars = (
  candles: readonly ChartCandleBody[] | null,
  prices: SecuritySeriesView["prices"],
  sessions: readonly string[],
): ChartCandleBody[] => {
  const first = sessions[0];
  const last = sessions[sessions.length - 1];
  if (first === undefined || last === undefined) return [];
  if (candles !== null)
    return candles.filter((candle) => candle.start >= first && candle.start <= last);
  return prices
    .filter((point): point is { as_of: string; value: number } => point.value !== null)
    .map((point) => ({
      start: point.as_of,
      end: point.as_of,
      open: point.value,
      high: point.value,
      low: point.value,
      close: point.value,
      change_pct: null,
      in_progress: false,
    }));
};

/** 계산한 세션 날짜(오름차순). 가격이 없으면 판정의 신호일을 쓴다. */
export const checkSessions = (series: SecuritySeriesView): string[] =>
  series.prices.length > 0
    ? series.prices.map((point) => point.as_of)
    : series.decisions.map((decision) => decision.signal_as_of);

/** 지표선의 범례 이름(「25일 지수이동평균」). 한 버전에만 있는 선은 버전을 덧붙인다. */
export const checkLineLabel = ({ line, revision, shared }: CheckLine): string => {
  const named = tFill("check.line", {
    window: line.window,
    operator: tOptional(`strategy.operator.time_series.${line.operator}`) ?? line.operator,
  });
  const label = line.lag > 0 ? tFill("check.lineLagged", { line: named, lag: line.lag }) : named;
  return shared ? label : tFill("check.lineOf", { line: label, revision });
};
