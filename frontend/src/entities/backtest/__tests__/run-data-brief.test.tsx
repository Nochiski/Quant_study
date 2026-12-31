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
      <RunDataBrief
        conditions={conditions}
        data={{ sessions: 120, practice_data: true }}
        completed
      />,
    );

    expect(container).toHaveTextContent("2024-01-02 ~ 2024-06-28");
    expect(container).toHaveTextContent("120세션");
    expect(within(container).getByText("표본 적음")).toBeInTheDocument();
    expect(within(container).getByText("연습용 데이터")).toBeInTheDocument();
  });

  it("1년 이상이고 받은 원장 그대로면 「실데이터」 하나만 붙인다", () => {
    const { container } = render(
      <RunDataBrief
        conditions={conditions}
        data={{ sessions: 252, practice_data: false }}
        completed
      />,
    );

    expect(container).toHaveTextContent("252세션");
    expect(within(container).getByText("실데이터")).toBeInTheDocument();
    expect(within(container).queryByText("표본 적음")).toBeNull();
    expect(within(container).queryByText("연습용 데이터")).toBeNull();
  });

  it("데이터 이름표가 있으면 「실데이터」 대신 그 이름표를 보인다", () => {
    const { container } = render(
      <RunDataBrief
        conditions={conditions}
        data={{ sessions: 3313, practice_data: false, label: "대용 점수" }}
        completed
      />,
    );

    expect(within(container).getByText("대용 점수")).toBeInTheDocument();
    expect(within(container).queryByText("실데이터")).toBeNull();
  });

  it("요약 없이 끝난 옛 실행은 표시 없이 두지 않고 「출처 미확인」이라고 적는다", () => {
    const { container } = render(<RunDataBrief conditions={conditions} data={null} completed />);

    expect(within(container).getByText("출처 미확인")).toBeInTheDocument();
    expect(container).not.toHaveTextContent(/\d세션/);
  });

  it("끝나지 않은 실행은 기간만 보이고, 조건도 없으면 아무것도 보이지 않는다", () => {
    const running = render(<RunDataBrief conditions={conditions} data={null} completed={false} />);
    expect(running.container).toHaveTextContent("2024-01-02 ~ 2024-06-28");
    expect(within(running.container).queryByText("출처 미확인")).toBeNull();
    running.unmount();

    const { container } = render(<RunDataBrief conditions={null} data={null} completed={false} />);
    expect(container).toBeEmptyDOMElement();
  });
});
