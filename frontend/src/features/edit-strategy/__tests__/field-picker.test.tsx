import { useState } from "react";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DatasetFieldProfile } from "../../../shared/api";
import { FieldPicker } from "../ui/field-picker";

const field = (
  field_id: string,
  label: string,
  group: string,
  description = "",
  estimated_coverage_pct = 80,
) =>
  ({
    field_id,
    label,
    group,
    description,
    coverage: { estimated_coverage_pct },
  }) as DatasetFieldProfile;

const fields = [
  field("price.adj_close", "수정 종가", "가격", "분할에 맞춘 종가"),
  field("price.volume", "거래량", "가격"),
  field("flow.foreign_net_buy", "외국인 순매수", "수급", "외국인 매수 - 매도"),
  field("macro.spx", "S&P500", "매크로 · 해외 지수", "", 0),
];

const Harness = ({
  initial = "",
  labelledBy,
}: {
  initial?: string;
  labelledBy?: string;
}) => {
  const [value, setValue] = useState(initial);
  return (
    <>
      {labelledBy === undefined ? null : <span id={labelledBy}>재료</span>}
      <FieldPicker
        fields={fields}
        value={value}
        onChange={setValue}
        optionLabel={(profile) => profile.label}
        leading={<option value="">선택 안 됨</option>}
        {...(labelledBy === undefined
          ? { ariaLabel: "데이터 필드 1" }
          : { labelledBy })}
      />
    </>
  );
};

const groupsOf = (select: HTMLElement) =>
  within(select)
    .queryAllByRole("group")
    .map((group) => [
      group.getAttribute("label"),
      within(group)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ]);

afterEach(cleanup);

describe("필드 고르기", () => {
  it("목록을 API 묶음 칸으로 나누고 처음 나온 순서를 지킨다", () => {
    render(<Harness />);
    // 값이 한 번도 없는 필드(채움 0%)에만 "자료 없음"이 붙는다(N-111 검토 경 2)
    expect(
      groupsOf(screen.getByRole("combobox", { name: "데이터 필드 1" })),
    ).toEqual([
      ["가격", ["수정 종가", "거래량"]],
      ["수급", ["외국인 순매수"]],
      ["매크로 · 해외 지수", ["S&P500 (자료 없음)"]],
    ]);
  });

  it("검색 칸은 이름 · 설명 · id · 묶음 이름으로 목록을 좁히고, 맞는 것이 없으면 알린다", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const search = screen.getByRole("searchbox", {
      name: "데이터 필드 1 검색",
    });
    const select = screen.getByRole("combobox", { name: "데이터 필드 1" });
    await user.type(search, "매도");
    expect(groupsOf(select)).toEqual([["수급", ["외국인 순매수"]]]);
    await user.clear(search);
    await user.type(search, "PRICE.VOL");
    expect(groupsOf(select)).toEqual([["가격", ["거래량"]]]);
    expect(screen.queryByRole("status")).toBeNull();
    await user.clear(search);
    // 묶음 이름으로도 찾는다: 이름에 그 말이 없는 필드도 그 묶음이면 남는다
    await user.type(search, "수급");
    expect(groupsOf(select)).toEqual([["수급", ["외국인 순매수"]]]);
    await user.clear(search);
    await user.type(search, "없는말");
    expect(groupsOf(select)).toEqual([]);
    expect(screen.getByRole("status")).toHaveTextContent(
      "찾는 말에 맞는 필드가 없습니다",
    );
  });

  it("지금 고른 필드는 검색어에 맞지 않아도 남아 select 가 그 값을 보인다", async () => {
    const user = userEvent.setup();
    render(<Harness initial="price.volume" />);
    const select = screen.getByRole("combobox", { name: "데이터 필드 1" });
    await user.type(
      screen.getByRole("searchbox", { name: "데이터 필드 1 검색" }),
      "외국인",
    );
    expect(groupsOf(select)).toEqual([
      ["가격", ["거래량"]],
      ["수급", ["외국인 순매수"]],
    ]);
    expect(select).toHaveValue("price.volume");
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("지금 고른 필드 하나만 검색어에 맞으면 없다고 알리지 않는다", async () => {
    const user = userEvent.setup();
    render(<Harness initial="price.volume" />);
    const select = screen.getByRole("combobox", { name: "데이터 필드 1" });
    await user.type(
      screen.getByRole("searchbox", { name: "데이터 필드 1 검색" }),
      "거래량",
    );
    expect(groupsOf(select)).toEqual([["가격", ["거래량"]]]);
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("지금 고른 필드도 다른 필드도 검색어에 맞지 않으면 고른 필드는 남기고 없다고 알린다", async () => {
    const user = userEvent.setup();
    render(<Harness initial="price.volume" />);
    const select = screen.getByRole("combobox", { name: "데이터 필드 1" });
    await user.type(
      screen.getByRole("searchbox", { name: "데이터 필드 1 검색" }),
      "없는말",
    );
    expect(groupsOf(select)).toEqual([["가격", ["거래량"]]]);
    expect(select).toHaveValue("price.volume");
    expect(screen.getByRole("status")).toHaveTextContent(
      "찾는 말에 맞는 필드가 없습니다",
    );
  });

  it("키보드로 검색하고 고른다", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.tab();
    expect(
      screen.getByRole("searchbox", { name: "데이터 필드 1 검색" }),
    ).toHaveFocus();
    await user.keyboard("거래");
    await user.tab();
    const select = screen.getByRole("combobox", { name: "데이터 필드 1" });
    expect(select).toHaveFocus();
    await user.selectOptions(select, "price.volume");
    expect(select).toHaveValue("price.volume");
  });

  it("바깥 라벨로 이름이 붙는 자리에서는 검색 칸 이름도 그 라벨 + 검색이다", () => {
    render(<Harness labelledBy="label-1" />);
    expect(
      screen.getByRole("searchbox", { name: "재료 검색" }),
    ).toBeInTheDocument();
  });

  it("파이프라인 문장(<p>) 안에 넣어도 잘못된 HTML 이 되지 않는다", async () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    const user = userEvent.setup();
    render(
      <p>
        조건 <Harness /> 이상
      </p>,
    );
    await user.type(
      screen.getByRole("searchbox", { name: "데이터 필드 1 검색" }),
      "없는 말",
    );
    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(error).not.toHaveBeenCalled();
    error.mockRestore();
  });
});
