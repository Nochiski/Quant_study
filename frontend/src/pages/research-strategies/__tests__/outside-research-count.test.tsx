import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { NotedCount } from "../ui/outside-research-page";

describe("앱 밖 탐색 횟수 적기", () => {
  it("연구 기록을 읽지 못했으면 횟수를 적는 단추를 내지 않는다", () => {
    render(<NotedCount tableRows={3} note={{ status: "failed" }} saving={false} onApply={vi.fn()} />);

    expect(screen.getByRole("alert")).toHaveTextContent("세션에 적힌 횟수를 읽지 못했어요");
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByText(/적지 않음/u)).toBeNull();
  });

  it("읽는 중에는 단추를 내지 않는다", () => {
    render(<NotedCount tableRows={3} note={{ status: "loading" }} saving={false} onApply={vi.fn()} />);

    expect(screen.queryByRole("button")).toBeNull();
  });

  it("적힌 횟수와 줄 수 합이 다르면 줄 수 합을 적고, 같으면 단추를 내지 않는다", async () => {
    const onApply = vi.fn();
    const { rerender } = render(
      <NotedCount
        tableRows={3}
        note={{ status: "loaded", outsideTrials: null }}
        saving={false}
        onApply={onApply}
      />,
    );

    expect(screen.getByText("세션에 적힌 횟수: 적지 않음")).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "줄 수 합(3)을 횟수로 적기" }));
    expect(onApply).toHaveBeenCalledWith(3);

    rerender(
      <NotedCount
        tableRows={3}
        note={{ status: "loaded", outsideTrials: 3 }}
        saving={false}
        onApply={onApply}
      />,
    );
    expect(screen.queryByRole("button")).toBeNull();
  });
});
