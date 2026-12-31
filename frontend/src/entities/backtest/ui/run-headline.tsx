import type { RunHeadline as RunHeadlineValues } from "../../../shared/api";
import { t } from "../../../shared/config";
import { SignedValue } from "../../../shared/ui";
import { ratioPercentMagnitude } from "../model/metric-format";
import "../../../shared/ui/data-list.css";

/**
 * 완료 run 의 머리 지표(총수익률·샤프·최대 낙폭). 서버가 결과의 FULL 지표를 옮겨 실은 값이고 다시 계산하지
 * 않는다. 끝나지 않았거나 옛 판본에서 끝난 run 은 값이 없어 "—"다(RD-06-A).
 *
 * `layout` 은 배치만 고른다 — 좁은 카드(전략 세션)는 세로로 쌓고(`stacked`), 표의 한 칸(백테스트 이력)은
 * 세 숫자를 한 줄에 놓아(`inline`) 줄끼리 견주기 쉽게 한다.
 */
export const RunHeadline = ({
  headline,
  layout = "stacked",
}: {
  headline: RunHeadlineValues | null | undefined;
  layout?: "stacked" | "inline";
}) => {
  if (headline == null) return <span aria-label={t("history.backtests.noHeadline")}>—</span>;
  return (
    <dl
      className={
        layout === "inline"
          ? "data-list-page__headline data-list-page__headline--inline"
          : "data-list-page__headline"
      }
    >
      <div>
        <dt>{t("history.backtests.totalReturn")}</dt>
        <dd>
          {headline.total_return == null ? "—" : (
            <SignedValue value={headline.total_return} magnitude={ratioPercentMagnitude(headline.total_return)} />
          )}
        </dd>
      </div>
      <div>
        <dt>{t("history.backtests.sharpe")}</dt>
        <dd>{headline.sharpe == null ? "—" : headline.sharpe.toFixed(2)}</dd>
      </div>
      <div>
        <dt>{t("history.backtests.maxDrawdown")}</dt>
        <dd>
          {headline.max_drawdown == null ? "—" : (
            <SignedValue value={headline.max_drawdown} magnitude={ratioPercentMagnitude(headline.max_drawdown)} />
          )}
        </dd>
      </div>
    </dl>
  );
};
