import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { setupServer } from "msw/node";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";

import type {
  HoldingsOverview,
  SecurityTradesReport,
  SessionHoldingsReport,
} from "../../../shared/api";
import { BacktestHoldings } from "../ui/backtest-holdings";

const BASE = "http://localhost:8000/api/v1/backtests/:runId/holdings";
const samsung = { security_id: "005930:1", ticker: "005930", name: "삼성전자" };
const unknown = { security_id: "999999:1", ticker: null, name: null };

const overview: HoldingsOverview = {
  run_id: "run-1",
  first_session: "2024-01-02",
  last_session: "2024-03-29",
  fill_count: 3,
  final_holding_count: 1,
  concentration: {
    status: "no_positions",
    account_return: null,
    top_security: null,
    top_contribution: null,
    return_without_top: null,
    flagged: false,
  },
  trade_sessions: [
    { session: "2024-01-02", holding_count: 2, opened_count: 2, closed_count: 0, fill_count: 2 },
    { session: "2024-02-01", holding_count: 1, opened_count: 0, closed_count: 1, fill_count: 1 },
  ],
  securities: [
    {
      security: samsung,
      holding_periods: [{ start: "2024-01-02", end: "2024-03-29", open: true }],
      fill_count: 1,
      realized_pnl: 0,
      final_quantity: "10",
      final_unrealized_return: 0.05,
    },
    {
      security: unknown,
      holding_periods: [{ start: "2024-01-02", end: "2024-01-31", open: false }],
      fill_count: 2,
      realized_pnl: -1200,
      final_quantity: null,
      final_unrealized_return: null,
    },
  ],
};

const sessionReport = (session: string): SessionHoldingsReport =>
  session === "2024-01-02" || session === "2024-02-01"
    ? {
        run_id: "run-1",
        session,
        status: "available",
        detail: null,
        holdings: {
          session,
          equity: 1_000_000,
          cash: 200_000,
          cash_weight: 0.2,
          day_pnl: session === "2024-01-02" ? 0 : -5_000,
          day_return: session === "2024-01-02" ? 0 : -0.005,
          holdings: [
            {
              security: samsung,
              quantity: "10",
              market_value: 800_000,
              weight: 0.8,
              unrealized_return: session === "2024-01-02" ? 0 : 0.05,
              change: session === "2024-01-02" ? "opened" : "held",
              filled_quantity: session === "2024-01-02" ? "10" : null,
            },
          ],
          closed:
            session === "2024-02-01"
              ? [{ security: unknown, change: "sold", previous_quantity: "5", realized_pnl: -1200, settled_amount: null }]
              : [],
          totals: {
            buy_count: 2,
            buy_notional: 900_000,
            sell_count: 0,
            sell_notional: 0,
            settled_count: 0,
            settled_notional: 0,
            fees: 135,
            taxes: 0,
            realized_pnl: session === "2024-01-02" ? null : -1_200,
          },
        },
      }
    : {
        run_id: "run-1",
        session,
        status: "session_not_recorded",
        detail: `그날은 이 실행의 계좌 기록이 없습니다(거래일이 아니거나 실행 기간 밖). session=${session}`,
        holdings: null,
      };

const securityReport: SecurityTradesReport = {
  run_id: "run-1",
  security: unknown,
  status: "available",
  detail: null,
  sessions: [
    {
      session: "2024-02-01",
      change: "sold",
      quantity_after: null,
      realized_pnl: -1200,
      fills: [
        { fill_id: "f-1", side: "sell", quantity: "5", price: 9_000, notional: 45_000, fee: 7, sell_tax: 81, delisting: false },
      ],
    },
  ],
};

const requested: string[] = [];
const server = setupServer(
  http.get(BASE, () => HttpResponse.json(overview)),
  http.get(`${BASE}/sessions/:session`, ({ params }) => {
    requested.push(`session:${String(params.session)}`);
    return HttpResponse.json(sessionReport(String(params.session)));
  }),
  http.get(`${BASE}/securities/:securityId`, ({ params }) => {
    requested.push(`security:${String(params.securityId)}`);
    return HttpResponse.json(securityReport);
  }),
);
beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => {
  cleanup();
  server.resetHandlers();
  requested.length = 0;
});
afterAll(() => server.close());

const renderHoldings = () =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <BacktestHoldings runId="run-1" enabled />
    </QueryClientProvider>,
  );

describe("BacktestHoldings", () => {
  it("names a delisting settlement and shows its amount, keeping zero apart from no settlement", async () => {
    const settled = sessionReport("2024-02-01");
    settled.holdings!.closed = [
      { security: samsung, change: "delisted", previous_quantity: "10", realized_pnl: -90_000, settled_amount: 0 },
      { security: unknown, change: "sold", previous_quantity: "5", realized_pnl: -1_200, settled_amount: null },
    ];
    settled.holdings!.totals.settled_count = 1;
    server.use(http.get(`${BASE}/sessions/:session`, () => HttpResponse.json(settled)));
    renderHoldings();

    const closed = await screen.findByRole("region", { name: "모두 정리한 종목 표" });
    expect(within(closed).getByRole("columnheader", { name: "정산 금액" })).toBeInTheDocument();
    const [, delisted, sold] = within(closed).getAllByRole("row");
    expect(delisted).toHaveTextContent("상장폐지 정산10주₩0");
    expect(sold).toHaveTextContent("전량 매도5주—");
    const totals = screen.getByRole("complementary", { name: "이날 체결" });
    expect(totals).toHaveTextContent("매도0건 · ₩0상장폐지 정산1건 · ₩0");
  });

  it("opens on the latest trading day and reads only the day the user picks", async () => {
    const user = userEvent.setup();
    renderHoldings();

    expect(await screen.findByRole("heading", { name: /2024-02-01 장 마감 보유 1종목/ })).toBeInTheDocument();
    const closed = screen.getByRole("region", { name: "모두 정리한 종목 표" });
    // 이름을 모르는 종목은 id 를 이름 자리에 둔다.
    expect(within(closed).getByText("999999:1")).toBeInTheDocument();
    expect(within(closed).getByText("전량 매도")).toBeInTheDocument();
    expect(within(closed).queryByRole("columnheader", { name: "정산 금액" })).toBeNull();
    expect(requested).toEqual(["session:2024-02-01"]);
    // 이날 체결 칸은 서버가 낸 당일 손익·실현 손익을 부호와 함께 그대로 보인다.
    const totals = screen.getByRole("complementary", { name: "이날 체결" });
    expect(totals).toHaveTextContent("당일 총손익하락 −₩5,000 (하락 −0.5%)");
    expect(totals).toHaveTextContent("실현 손익하락 −₩1,200");
    expect(totals).not.toHaveTextContent("상장폐지 정산");

    await user.click(screen.getByRole("button", { name: /2024-01-02/ }));
    const table = await screen.findByRole("region", { name: "보유 종목 표" });
    await waitFor(() => expect(within(table).getByText("신규")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: /2024-01-02/ })).toHaveAttribute("aria-pressed", "true");
    expect(requested).toEqual(["session:2024-02-01", "session:2024-01-02"]);
    // 청산이 없는 날의 실현 손익은 0 이 아니라 "—" 다.
    expect(screen.getByRole("complementary", { name: "이날 체결" })).toHaveTextContent("실현 손익—");
  });

  it("moves between trading days with the arrow keys", async () => {
    const user = userEvent.setup();
    renderHoldings();
    const latest = await screen.findByRole("button", { name: /2024-02-01/ });
    latest.focus();

    await user.keyboard("{ArrowUp}");

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /2024-01-02/ })).toHaveAttribute("aria-pressed", "true"),
    );
    expect(screen.getByRole("button", { name: /2024-01-02/ })).toHaveFocus();
  });

  it("shows the server's reason for a day without an account record", async () => {
    renderHoldings();
    const input = await screen.findByLabelText("아무 날의 보유 보기");

    // 날짜 고르개는 완성된 날짜 하나를 값으로 넣는다.
    fireEvent.change(input, { target: { value: "2024-01-06" } });

    expect(await screen.findByText(/session=2024-01-06/)).toBeInTheDocument();
    // 매매일이 아닌 날은 목록에서 눌린 줄이 없다.
    expect(screen.getByRole("button", { name: /2024-01-02/ })).toHaveAttribute("aria-pressed", "false");
  });

  it("reads fills only for the security the user selects", async () => {
    const user = userEvent.setup();
    renderHoldings();
    await user.click(await screen.findByRole("tab", { name: "종목별 매매 내역" }));
    await user.click(screen.getByRole("button", { name: /999999:1, 정리함, 체결 2건/ }));

    const fills = await screen.findByRole("region", { name: "체결 기록 표" });
    expect(within(fills).getByText("매도")).toBeInTheDocument();
    expect(within(fills).getByText("₩45,000")).toBeInTheDocument();
    expect(requested.filter((item) => item.startsWith("security:"))).toEqual([
      "security:005930:1",
      "security:999999:1",
    ]);
  });

  it.each(["sell", "buy"])("names a %s-side delisting settlement in the fill records", async (side) => {
    const [session] = securityReport.sessions;
    const [fill] = session!.fills;
    server.use(
      http.get(`${BASE}/securities/:securityId`, () =>
        HttpResponse.json({
          ...securityReport,
          sessions: [{ ...session!, change: "delisted", fills: [{ ...fill!, side, delisting: true }] }],
        }),
      ),
    );
    const user = userEvent.setup();
    renderHoldings();
    await user.click(await screen.findByRole("tab", { name: "종목별 매매 내역" }));
    await user.click(screen.getByRole("button", { name: /999999:1, 정리함, 체결 2건/ }));

    const fills = await screen.findByRole("region", { name: "체결 기록 표" });
    // 구분 칸과 이날 변화 칸이 같은 말로 읽힌다.
    expect(within(fills).getAllByText("상장폐지 정산")).toHaveLength(2);
    expect(within(fills).queryByText(/^매[도수]$/u)).toBeNull();
  });

  it("keeps a half-typed date in the field without querying it", async () => {
    renderHoldings();
    const input = await screen.findByLabelText<HTMLInputElement>("아무 날의 보유 보기");
    await screen.findByRole("heading", { name: /2024-02-01 장 마감 보유/ });

    // 연도를 한 자리씩 치는 동안의 값. 실행 기간 밖이라 묻지 않고, 칸은 친 값을 지킨다.
    fireEvent.change(input, { target: { value: "0002-01-02" } });

    expect(input.value).toBe("0002-01-02");
    expect(requested).toEqual(["session:2024-02-01"]);
  });

  it("keeps the sign of a short weight that the server reports", async () => {
    server.use(
      http.get(`${BASE}/sessions/:session`, ({ params }) => {
        const report = sessionReport(String(params.session));
        const holdings = report.holdings!;
        return HttpResponse.json({
          ...report,
          holdings: {
            ...holdings,
            holdings: [{ ...holdings.holdings[0], quantity: "-10", market_value: -120_000, weight: -0.12 }],
          },
        });
      }),
    );
    renderHoldings();
    const table = await screen.findByRole("region", { name: "보유 종목 표" });
    expect(within(table).getByText("−12.0%")).toBeInTheDocument();
  });

  it("does not steal focus from the date input after an arrow key at the list edge", async () => {
    const user = userEvent.setup();
    renderHoldings();
    const first = await screen.findByRole("button", { name: /2024-01-02/ });
    await user.click(first);
    await waitFor(() => expect(first).toHaveAttribute("aria-pressed", "true"));
    first.focus();
    // 첫 매매일에서 ↑ 는 갈 곳이 없다.
    await user.keyboard("{ArrowUp}");
    const input = screen.getByLabelText("아무 날의 보유 보기");
    input.focus();

    fireEvent.change(input, { target: { value: "2024-02-01" } });

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /2024-02-01/ })).toHaveAttribute("aria-pressed", "true"),
    );
    expect(input).toHaveFocus();
  });

  it("moves from a non-trading day to the nearest trading day on either side", async () => {
    const user = userEvent.setup();
    renderHoldings();
    const input = await screen.findByLabelText("아무 날의 보유 보기");
    fireEvent.change(input, { target: { value: "2024-01-20" } });
    await screen.findByText(/session=2024-01-20/);

    screen.getByRole("button", { name: /2024-01-02/ }).focus();
    await user.keyboard("{ArrowDown}");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /2024-02-01/ })).toHaveAttribute("aria-pressed", "true"),
    );

    fireEvent.change(input, { target: { value: "2024-01-20" } });
    await screen.findByText(/session=2024-01-20/);
    screen.getByRole("button", { name: /2024-01-02/ }).focus();
    await user.keyboard("{ArrowUp}");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /2024-01-02/ })).toHaveAttribute("aria-pressed", "true"),
    );
  });

  it("scrolls a long trading-day list and renders only the rows in view", async () => {
    // 60 매매일(2024-01-01 부터 하루씩). 칸에는 일부만 그려진다.
    const many = Array.from({ length: 60 }, (_, index) => {
      const day = new Date(Date.UTC(2024, 0, 1 + index)).toISOString().slice(0, 10);
      return { session: day, holding_count: 1, opened_count: 0, closed_count: 0, fill_count: 1 };
    });
    server.use(
      http.get(BASE, () =>
        HttpResponse.json({
          ...overview,
          first_session: many[0].session,
          last_session: many[59].session,
          trade_sessions: many,
        }),
      ),
    );
    renderHoldings();
    const list = await screen.findByRole("group", { name: /매매한 날/ });

    // 처음에는 마지막 매매일 줄이 그려져 눌려 있고, 맨 앞 줄은 그려지지 않는다.
    await waitFor(() =>
      expect(within(list).getByRole("button", { name: /2024-02-29/ })).toHaveAttribute("aria-pressed", "true"),
    );
    expect(within(list).queryByRole("button", { name: /2024-01-01/ })).toBeNull();
    expect(within(list).getAllByRole("button").length).toBeLessThan(60);

    // 날짜로 맨 앞 날을 고르면 목록이 그 줄까지 스크롤해 그린다.
    fireEvent.change(screen.getByLabelText("아무 날의 보유 보기"), { target: { value: "2024-01-01" } });
    await waitFor(() =>
      expect(within(list).getByRole("button", { name: /2024-01-01/ })).toHaveAttribute("aria-pressed", "true"),
    );
  });
});
