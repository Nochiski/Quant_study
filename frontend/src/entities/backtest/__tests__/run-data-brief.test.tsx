import { render, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RunDataBrief } from "../ui/run-data-brief";

const conditions = {
  start: "2024-01-02",
  end: "2024-06-28",
  universe_id: "krx.all",
  environment_hash: "env",
  comparison_key: "key",
};

describe("RunDataBrief", () => {
  it("기간과 세션 수를 보이고, 1년에 못 미치는 연습용 실행에는 두 표시를 붙인다", () => {
    const { container } = render(
      <RunDataBrief conditions={conditions} data={{ sessions: 120, practice_data: true }} />,
    );

    expect(container).toHaveTextContent("2024-01-02 ~ 2024-06-28");
    expect(container).toHaveTextContent("120세션");
    expect(within(container).getByText("표본 적음")).toBeInTheDocument();
    expect(within(container).getByText("연습용 데이터")).toBeInTheDocument();
  });

  it("1년 이상이고 실데이터면 표시가 없다", () => {
    const { container } = render(
      <RunDataBrief conditions={conditions} data={{ sessions: 252, practice_data: false }} />,
    );

    expect(container).toHaveTextContent("252세션");
    expect(within(container).queryByText("표본 적음")).toBeNull();
    expect(within(container).queryByText("연습용 데이터")).toBeNull();
  });

  it("요약이 없는 실행(옛 기록 · 끝나지 않은 실행)은 아무것도 보이지 않는다", () => {
    const { container } = render(<RunDataBrief conditions={null} data={null} />);

    expect(container).toBeEmptyDOMElement();
  });
});
