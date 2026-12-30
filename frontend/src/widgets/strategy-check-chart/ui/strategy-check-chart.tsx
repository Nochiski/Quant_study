import { useId, useMemo } from "react";

import { CandlePlot, chartScale, type ChartCandleBody } from "../../../entities/chart";
import { t, tFill } from "../../../shared/config";
import {
  checkBars,
  checkLineLabel,
  checkSessions,
  heldIntervals,
  mergedLines,
  type CheckSide,
} from "../model/check-series";
import "./strategy-check-chart.css";

const WIDTH = 960;
const HEIGHT = 420;
// 가격 범위에 두는 여유(범위 대비). 아래쪽은 보유 구간 띠 두 줄이 봉을 가리지 않게 더 넓다.
const PAD_TOP = 0.06;
const PAD_BOTTOM = 0.18;
const BAND_HEIGHT = 8;
const BAND_GAP = 4;
const MARKER = 6;

type StrategyCheckChartProps = {
  /** 차트 봉(화면 가격). 봉과 맞출 수 없는 종목은 null — 종가 선만 그린다. */
  candles: readonly ChartCandleBody[] | null;
  /** 버전 오름차순(바꾸기 전, 바꾼 뒤). 하나만 있어도 그린다. */
  sides: readonly CheckSide[];
  name: string;
};

/**
 * 한 종목의 가격 위에 지표선 · 버전별 보유 구간 · 진입/청산 표식을 겹친다. 값은 모두 응답 그대로이고 여기서는
 * 화면 위치로 놓기만 한다. 가격 축은 지표선이 봉의 범위를 벗어나도 잘리지 않게 넓힌다.
 */
export const StrategyCheckChart = ({ candles, sides, name }: StrategyCheckChartProps) => {
  const clipId = useId();
  const latest = sides[sides.length - 1];
  const sessions = useMemo(() => (latest ? checkSessions(latest.series) : []), [latest]);
  const bars = useMemo(
    () => (latest ? checkBars(candles, latest.series.prices, sessions) : []),
    [candles, latest, sessions],
  );
  const lines = useMemo(() => mergedLines(sides), [sides]);
  const scale = useMemo(() => {
    const base = chartScale({
      candles: bars,
      view: { from: -0.5, to: Math.max(bars.length - 0.5, 0.5) },
      width: WIDTH,
      height: HEIGHT,
    });
    let low = Infinity;
    let high = -Infinity;
    for (const bar of bars) {
      low = Math.min(low, bar.low);
      high = Math.max(high, bar.high);
    }
    for (const { line } of lines)
      for (const point of line.points)
        if (point.value !== null) {
          low = Math.min(low, point.value);
          high = Math.max(high, point.value);
        }
    if (!Number.isFinite(low) || !Number.isFinite(high)) return base;
    const span = high - low || Math.abs(high) * 0.02 || 1;
    const priceMin = low - span * PAD_BOTTOM;
    const priceMax = high + span * PAD_TOP;
    const { plot } = base;
    return {
      ...base,
      priceMin,
      priceMax,
      yOfPrice: (price: number) =>
        plot.bottom - ((price - priceMin) / (priceMax - priceMin)) * (plot.bottom - plot.top),
      priceAtY: (y: number) =>
        priceMin + ((plot.bottom - y) / (plot.bottom - plot.top)) * (priceMax - priceMin),
    };
  }, [bars, lines]);

  if (latest === undefined || bars.length === 0) return null;
  const { plot } = scale;
  const lastSession = sessions[sessions.length - 1];
  const path = (points: readonly { as_of: string; value: number | null }[]): string => {
    let d = "";
    let pen = false;
    for (const point of points) {
      if (point.value === null) {
        pen = false;
        continue;
      }
      d += `${pen ? "L" : "M"}${scale.xOfDate(point.as_of).toFixed(1)} ${scale.yOfPrice(point.value).toFixed(1)}`;
      pen = true;
    }
    return d;
  };
  const barOn = (date: string) => bars.find((bar) => bar.start >= date) ?? bars[bars.length - 1];

  return (
    <figure className="check-chart">
      <svg
        className="check-chart__svg"
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img"
        aria-label={tFill("check.chart", { name })}
      >
        <defs>
          <clipPath id={clipId}>
            <rect x={plot.left} y={plot.top} width={plot.right - plot.left} height={plot.bottom - plot.top} />
          </clipPath>
        </defs>
        <CandlePlot candles={bars} scale={scale} instrumentKind="stock" height={HEIGHT} current={null} />
        <g clipPath={`url(#${clipId})`}>
          {candles === null ? (
            <path className="check-chart__price" d={path(latest.series.prices)} />
          ) : null}
          {lines.map((item, index) => (
            <path
              key={`${item.revision}:${item.line.node_id}`}
              className={`check-chart__line check-chart__line--${(index % 6) + 1}`}
              d={path(item.line.points)}
            />
          ))}
          {sides.map((side, sideIndex) => {
            const tone = side === latest && sides.length > 1 ? "target" : sides.length > 1 ? "base" : "target";
            const y = plot.bottom - (sides.length - sideIndex) * (BAND_HEIGHT + BAND_GAP);
            return (
              <g key={side.revision}>
                {heldIntervals(side.series.decisions).map((interval) => {
                  const left = scale.xOfDate(interval.entry);
                  const right = scale.xOfDate(interval.exit ?? lastSession);
                  const entryBar = barOn(interval.entry);
                  const exitBar = interval.exit === null ? null : barOn(interval.exit);
                  const entryY = scale.yOfPrice(entryBar.low) + MARKER * 2.2;
                  return (
                    <g key={interval.entry}>
                      <rect
                        className={`check-chart__band check-chart__band--${tone}`}
                        x={left}
                        y={y}
                        width={Math.max(right - left, 2)}
                        height={BAND_HEIGHT}
                      />
                      <path
                        className={`check-chart__marker check-chart__marker--entry check-chart__marker--${tone}`}
                        d={`M${left.toFixed(1)} ${(entryY - MARKER * 1.6).toFixed(1)}l${MARKER} ${MARKER * 1.6}h${-MARKER * 2}Z`}
                      >
                        <title>
                          {tFill("check.marker", {
                            revision: side.revision,
                            kind: t("check.entry"),
                            date: interval.entry,
                          })}
                        </title>
                      </path>
                      {exitBar === null || interval.exit === null ? null : (
                        <path
                          className={`check-chart__marker check-chart__marker--exit check-chart__marker--${tone}`}
                          d={`M${right.toFixed(1)} ${(scale.yOfPrice(exitBar.high) - MARKER * 0.6).toFixed(1)}l${MARKER} ${-MARKER * 1.6}h${-MARKER * 2}Z`}
                        >
                          <title>
                            {tFill("check.marker", {
                              revision: side.revision,
                              kind: t("check.exit"),
                              date: interval.exit,
                            })}
                          </title>
                        </path>
                      )}
                    </g>
                  );
                })}
              </g>
            );
          })}
        </g>
      </svg>
      <figcaption>
        <ul className="check-chart__legend" aria-label={t("check.legend")}>
          {candles === null ? (
            <li>
              <span className="check-chart__swatch check-chart__swatch--price" aria-hidden="true" />
              {t("check.price")}
            </li>
          ) : null}
          {lines.map((item, index) => (
            <li key={`${item.revision}:${item.line.node_id}`}>
              <span
                className={`check-chart__swatch check-chart__swatch--${(index % 6) + 1}`}
                aria-hidden="true"
              />
              {checkLineLabel(item)}
            </li>
          ))}
          {sides.map((side) => (
            <li key={side.revision}>
              <span
                className={`check-chart__swatch check-chart__swatch--band-${
                  side === latest && sides.length > 1 ? "target" : sides.length > 1 ? "base" : "target"
                }`}
                aria-hidden="true"
              />
              {tFill("check.held", { revision: side.revision })}
            </li>
          ))}
          <li>
            <span className="check-chart__glyph check-chart__glyph--entry" aria-hidden="true">
              ▲
            </span>
            {t("check.entry")}
          </li>
          <li>
            <span className="check-chart__glyph check-chart__glyph--exit" aria-hidden="true">
              ▼
            </span>
            {t("check.exit")}
          </li>
        </ul>
      </figcaption>
    </figure>
  );
};
