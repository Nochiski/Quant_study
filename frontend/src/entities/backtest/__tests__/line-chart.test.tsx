import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { LineChart } from "../ui/line-chart";

describe("LineChart", () => {
  it("값이 수십만 개인 곡선도 그리고 아래 눈금에 가장 낮은 값과 높은 값을 적는다", () => {
    const values = Array.from({ length: 50_000 }, (_, index) => index / 50_000);
    const series = ["a", "b", "c", "d"].map((label, offset) => ({
      label,
      color: "currentColor",
      values: values.map((value) => value + offset),
    }));

    render(<LineChart title="큰 곡선" series={series} formatValue={(value) => value.toFixed(2)} />);

    expect(screen.getByRole("img", { name: /큰 곡선/u })).toBeInTheDocument();
    expect(screen.getByText("0.00")).toBeInTheDocument();
    expect(screen.getByText("4.00")).toBeInTheDocument();
  });

  it("값이 하나도 없으면 빈 상태 문구를 보인다", () => {
    render(
      <LineChart
        title="빈 곡선"
        series={[{ label: "a", color: "currentColor", values: [null, null] }]}
        emptyText="그릴 값이 없어요"
      />,
    );

    expect(screen.getByText("그릴 값이 없어요")).toBeInTheDocument();
  });
});
