import { useId, useState, type ReactNode } from "react";

import type { DatasetFieldProfile } from "../../../shared/api";
import { t } from "../../../shared/config";

import "./field-picker.css";

type FieldPickerProps = {
  fields: readonly DatasetFieldProfile[];
  value: string;
  onChange: (value: string) => void;
  /** 목록에 보일 필드 이름. 화면마다 다르다(레시피는 이름, 폼은 "id · 이름"). */
  optionLabel: (field: DatasetFieldProfile) => string;
  /** 묶음 앞에 둘 항목(선택 안 됨 · 비움 · 목록에 없는 지금 값). */
  leading?: ReactNode;
  id?: string;
  /** `<label htmlFor>` 가 없는 자리의 이름. 검색 칸 이름도 이것으로 짓는다. */
  ariaLabel?: string;
  /** 바깥 라벨 요소 id. `ariaLabel` 이 없을 때 검색 칸 이름을 이 라벨 + "검색"으로 짓는다. */
  labelledBy?: string;
  describedBy?: string;
};

/**
 * 필드 고르기(N-102): 위에 검색 칸(이름 · 설명 · id · 묶음 이름), 아래에 묶음별 목록.
 *
 * 목록은 기본 `<select>` 와 `<optgroup>` 이라 키보드 고르기와 화면 읽기 이름이 전과 같다. 지금 고른
 * 필드는 검색어에 맞지 않아도 목록에 남긴다 — 빠지면 select 가 엉뚱한 항목을 보인다. 바깥 요소는
 * `<span>` 이다 — 파이프라인 카드는 문장(`<p>`) 안에 이 부품을 둔다.
 */
export const FieldPicker = ({
  fields,
  value,
  onChange,
  optionLabel,
  leading,
  id,
  ariaLabel,
  labelledBy,
  describedBy,
}: FieldPickerProps) => {
  const [query, setQuery] = useState("");
  const suffixId = useId();
  const needle = query.trim().toLocaleLowerCase();
  const matches = (field: DatasetFieldProfile) =>
    needle === "" ||
    [field.field_id, field.label, field.description, field.group].some((text) =>
      text.toLocaleLowerCase().includes(needle),
    );
  const shown = fields.filter(
    (field) => field.field_id === value || matches(field),
  );
  const groups = new Map<string, DatasetFieldProfile[]>();
  for (const field of shown) {
    groups.set(field.group, [...(groups.get(field.group) ?? []), field]);
  }
  const matched = shown.some(matches);
  return (
    <span className="field-picker">
      <input
        type="search"
        className="ui-input"
        {...(ariaLabel === undefined
          ? { "aria-labelledby": `${labelledBy ?? ""} ${suffixId}`.trim() }
          : { "aria-label": `${ariaLabel} ${t("fieldPicker.search")}` })}
        placeholder={t("fieldPicker.searchPlaceholder")}
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      {ariaLabel === undefined ? (
        <span id={suffixId} className="sr-only">
          {t("fieldPicker.search")}
        </span>
      ) : null}
      <select
        className="ui-select"
        id={id}
        aria-label={ariaLabel}
        aria-describedby={describedBy}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      >
        {leading}
        {[...groups].map(([group, members]) => (
          <optgroup key={group} label={group}>
            {members.map((field) => (
              <option key={field.field_id} value={field.field_id}>
                {field.coverage.estimated_coverage_pct === 0
                  ? `${optionLabel(field)} (${t("fieldPicker.noData")})`
                  : optionLabel(field)}
              </option>
            ))}
          </optgroup>
        ))}
      </select>
      {needle !== "" && !matched ? (
        <span className="field-picker__empty" role="status">
          {t("fieldPicker.empty")}
        </span>
      ) : null}
    </span>
  );
};
