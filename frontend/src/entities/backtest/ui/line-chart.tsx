import { t } from "../../../shared/config";
import "./line-chart.css";

/** 같은 x 축(세션 순서)을 나눠 쓰는 선 하나. 값이 없는 칸은 선을 끊는다. */
export type ChartSeries = {
  label: string;
  color: string;
  values: Array<number | null>;
};

/**
 * 모든 선의 값 범위. 값이 수십만 개인 곡선(앱 밖 연구의 큰 파일)도 받으므로 `Math.min(...values)` 처럼 인자로
 * 펼치지 않고 한 번 훑는다. 값이 하나도 없으면 null 이다.
 */
const valueRange = (series: readonly ChartSeries[]): { minimum: number; maximum: number } | null => {
  let minimum = Number.POSITIVE_INFINITY;
  let maximum = Number.NEGATIVE_INFINITY;
  for (const item of series)
    for (const value of item.values) {
      if (value === null) continue;
      if (value < minimum) minimum = value;
      if (value > maximum) maximum = value;
    }
  return minimum > maximum ? null : { minimum, maximum };
};

/**
 * 값이 없는 칸에서 선을 끊어 그린다. 양옆이 모두 빈 점은 선이 되지 못하므로 길이 0 인 선으로 그려 둥근
 * 선 끝이 점으로 보이게 한다(하루 걸러 값이 있는 곡선이 통째로 사라지지 않는다).
 */
const chartPath = (
  values: Array<number | null>,
  minimum: number,
  span: number,
) => {
  const width = 620;
  const height = 180;
  const last = Math.max(values.length - 1, 1);
  return values
    .map((value, index) => {
      if (value === null) return null;
      const x = (index / last) * width;
      const y = height - ((value - minimum) / span) * height;
      const point = `${x.toFixed(2)},${y.toFixed(2)}`;
      const previous = values[index - 1];
      if (index > 0 && previous !== null) return `L${point}`;
      const next = values[index + 1];
      return next === null || next === undefined ? `M${point} L${point}` : `M${point}`;
    })
    .filter((value): value is string => value !== null)
    .join(" ");
};

/**
 * 결과 화면의 선 차트. 값은 서버가 준 곡선을 그대로 그리고 다시 계산하지 않는다(축 범위만 정한다).
 * 결과 상세와 검증 카드의 표본 밖 곡선이 같이 쓴다.
 */
export const LineChart = ({
  title,
  series,
  emptyText = t("backtest.result.chartEmpty"),
  summary,
  formatValue = (value) => value.toLocaleString(undefined, { maximumFractionDigits: 3 }),
}: {
  title: string;
  series: ChartSeries[];
  emptyText?: string;
  /** 화면 읽기용 한 문장 요약. 없으면 제목으로 이름을 단다. */
  summary?: string;
  /** 아래 눈금(가장 낮은 값 · 가장 높은 값)의 표기. 값의 단위를 아는 쪽이 준다. */
  formatValue?: (value: number) => string;
}) => {
  const range = valueRange(series);
  if (range === null) {
    return (
      <section className="result-chart">
        <header>
          <h4>{title}</h4>
        </header>
        <p className="inline-state">{emptyText}</p>
      </section>
    );
  }
  const { minimum, maximum } = range;
  const span = Math.max(maximum - minimum, Math.abs(maximum) * 0.01, 1e-9);

  return (
    <section className="result-chart">
      <header>
        <h4>{title}</h4>
        <div className="chart-legend">
          {series.map((item) => (
            <span key={item.label} style={{ color: item.color }}>
              {item.label}
            </span>
          ))}
        </div>
      </header>
      <svg
        aria-label={summary ?? `${title} ${t("backtest.result.chart")}`}
        preserveAspectRatio="none"
        role="img"
        viewBox="0 0 620 180"
      >
        <line x1="0" x2="620" y1="179" y2="179" />
        <line x1="0" x2="620" y1="90" y2="90" />
        {series.map((item) => (
          <path
            d={chartPath(item.values, minimum, span)}
            key={item.label}
            style={{ stroke: item.color }}
          />
        ))}
      </svg>
      <footer>
        <span>{formatValue(minimum)}</span>
        <span>{formatValue(maximum)}</span>
      </footer>
    </section>
  );
};
