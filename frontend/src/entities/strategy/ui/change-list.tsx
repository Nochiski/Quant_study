import { t, tFill } from "../../../shared/config";
import type { RevisionChanges } from "../model/use-revision-changes";
import "./change-list.css";

type ChangeListProps = {
  /** null 이면 견줄 앞 버전이 없다(첫 버전). */
  changes: RevisionChanges | null;
  /** 보일 줄 수. 넘으면 「외 N건」으로 줄인다. 생략하면 전부 보인다. */
  limit?: number;
};

/** 「바꾼 것」 목록: 단계 이름과 바뀐 내용 한 줄씩. */
export const ChangeList = ({ changes, limit }: ChangeListProps) => {
  if (changes === null) return <p className="change-list__state">{t("strategy.change.first")}</p>;
  if (changes.status === "loading")
    return (
      <p className="change-list__state" role="status">
        {t("strategy.change.loading")}
      </p>
    );
  if (changes.status === "error")
    return <p className="change-list__state">{t("strategy.change.error")}</p>;
  if (changes.items.length === 0)
    return <p className="change-list__state">{t("strategy.change.none")}</p>;
  const shown = limit === undefined ? changes.items : changes.items.slice(0, limit);
  const rest = changes.items.length - shown.length;
  return (
    <ul className="change-list">
      {shown.map((item, index) => (
        <li key={`${item.area}:${item.text}:${index}`}>
          <span className="change-list__area">{item.area}</span>
          <span>{item.text}</span>
        </li>
      ))}
      {rest > 0 ? (
        <li className="change-list__state">{tFill("strategy.change.more", { count: rest })}</li>
      ) : null}
    </ul>
  );
};
