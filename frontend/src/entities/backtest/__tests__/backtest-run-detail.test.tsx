/**
 * run 상세가 실행된 실행 설정을 보인다(P3-02, Phase 2 감사 #16). schema 1.2 부터 기간·유니버스·비용·결측은
 * 전략 문서 밖에 있고 manifest 의 `environment` 가 그 실행 설정의 유일한 기록이다. 같은 전략을 다른
 * 기간으로 돌렸는지는 strategy hash 가 아니라 environment hash 로 갈린다.
 */
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import type { BacktestResult } from "../../../shared/api";
import { readBackendFixture } from "../../../shared/testing/backend-fixtures";
import { runEnvironmentFields, runEnvironmentLabel } from "../model/run-environment-fields";
import { BacktestRunDetail } from "../ui/backtest-run-detail";

/** backend 가 만든 실행 설정 스키마 사본(`tools/export_runtime_schema.py`). */
const FIELDS = runEnvironmentFields(
  JSON.parse(
    readBackendFixture("strategy_documents/run-environment-schema.json"),
  ) as Record<string, unknown>,
);

afterEach(cleanup);

const result = (): BacktestResult => ({
  manifest: {
    run_id: "run-1",
    created_at: "2026-09-27T00:00:00Z",
    completed_at: "2026-09-27T00:00:05Z",
    engine_version: "test",
    run_fingerprint: "f".repeat(32),
    run_spec: { core: "rust", initial_cash: 100_000_000, annualization_days: 252, metric_windows: [] },
    strategy_hash: "a".repeat(64),
    data_snapshot_id: "snapshot",
    target_tape_hash: "b".repeat(64),
    metric_registry_version: "metric-registry-v1",
    environment: {
      market: "KRX",
      frequency: "daily",
      start: "2023-01-02",
      end: "2026-04-30",
      universe_id: "krx.common-stock",
      timing: "next_open",
      participation_rate: 0.2,
      participation_basis: "adv20",
      fee_bps: 7,
      slippage_bps: 3,
      impact_model: "sqrt",
      impact_coefficient: 0.8,
      sell_tax: "krx_statutory",
      sell_tax_bps: null,
      missing: "zero",
    },
    environment_hash: "e".repeat(64),
    strategy_provenance: {
      kind: "inline_draft",
      spec_hash: "a".repeat(64),
      schema_version: "1.2",
    },
    warnings: [],
  },
  metric_definitions: [],
  metrics: [],
  series: {
    equity: [],
    drawdown: [],
    monthly_returns: [],
    rolling_sharpe: [],
    rolling_sharpe_window_sessions: 126,
  },
  artifacts: {
    snapshots: [],
    position_count: 0,
    orders: [],
    fills: [],
    costs: [],
    trades: [],
  },
});

describe("run 상세의 실행 설정", () => {
  it("결과 둘러보기에서 접힌 재현성 정보를 열고 키보드로 원본 표를 읽는다", async () => {
    render(<BacktestRunDetail result={result()} environmentFields={FIELDS} />);
    const navigation = screen.getByRole("navigation", { name: "결과 둘러보기" });
    const drawer = screen.getByRole("group", { name: "Manifest · 데이터 경고 · 재현성 정보" });
    expect(within(drawer).getByText("100,000,000")).not.toBeVisible();
    const manifest = within(navigation).getByRole("link", { name: "Manifest · 데이터 경고 · 재현성 정보" });
    manifest.focus();
    await userEvent.setup().keyboard("{Enter}");
    expect(within(drawer).getByText("100,000,000")).toBeVisible();
    const metrics = screen.getByRole("region", { name: "Raw metric table" });
    metrics.focus();
    expect(metrics).toHaveFocus();
    expect(within(metrics).getByRole("table", { name: "Raw metric table" })).toBeVisible();
  });

  it("실행 상세에서 주문 상태 원본과 구조화된 유동성 사유를 보여 준다", async () => {
    const value = result();
    value.artifacts.order_updates = [{ session: "2026-10-12", order_id: "order-1", status: "open", reason_code: "liquidity_cap_zero", cap_volume: 0, detail: "original reason" }];
    render(<BacktestRunDetail result={value} environmentFields={FIELDS} />);
    const events = within(screen.getByRole("region", { name: "주문 상태 기록" }));
    expect(events.getByText("유동성 한도 0주 기록 1건 (이벤트 기준)")).toBeVisible();
    await userEvent.setup().click(events.getByText("주문 상태 원본 보기"));
    expect(events.getByRole("table")).toHaveTextContent("original reason");
  });

  it("결과 머리말에서 기간·유니버스·비용을 먼저 보이고 데이터 경고 건수로 기록을 연다", async () => {
    const base = result();
    render(
      <BacktestRunDetail
        result={{
          ...base,
          manifest: {
            ...base.manifest,
            warnings: [
              { code: "equity.mock_data", message: "서버 문장", severity: "warning" },
            ],
          },
        }}
        environmentFields={FIELDS}
        universeName={(id) => `KRX 보통주 (${id})`}
      />,
    );
    const brief = within(screen.getByRole("group", { name: "실행 설정 요약" }));
    expect(
      brief.getAllByRole("term").map((term) => term.textContent),
    ).toEqual(["시작일", "종료일", "유니버스", "수수료 (bp)", "슬리피지 (bp)", "데이터"]);
    const values = brief.getAllByRole("definition");
    expect(
      values.slice(0, 5).map((value) => value.textContent),
    ).toEqual(["2023-01-02", "2026-04-30", "KRX 보통주 (krx.common-stock)", "7bp", "미적용"]);
    expect(values[5]).toHaveTextContent("연습용 데이터");

    const drawer = screen.getByRole("group", {
      name: "Manifest · 데이터 경고 · 재현성 정보",
    });
    expect(within(drawer).getByText("서버 문장")).not.toBeVisible();
    await userEvent
      .setup()
      .click(screen.getByRole("link", { name: "데이터 경고 1건 보기" }));
    expect(within(drawer).getByText("서버 문장")).toBeVisible();
  });

  it("경고가 없고 스키마를 못 읽은 결과의 머리말에는 요약과 경고 건수를 두지 않는다", () => {
    render(<BacktestRunDetail result={result()} />);
    expect(screen.queryByRole("group", { name: "실행 설정 요약" })).toBeNull();
    expect(screen.queryByRole("link", { name: /데이터 경고 \d+건/u })).toBeNull();
  });

  const withFullSamples = (sampleCount: number): BacktestResult => {
    const base = result();
    return {
      ...base,
      metrics: [
        { metric_id: "total_return", value: 0.01, scope: "out_of_sample", sample_count: 40 },
        { metric_id: "total_return", value: 0.1, scope: "full", sample_count: sampleCount },
      ],
    };
  };

  it.each([
    [251, "251세션", true],
    [252, "252세션", false],
    [1476, "1,476세션", false],
  ])(
    "전체 구간 표본 %i세션을 머리말에 보이고 1년(252세션) 미만에만 표본 적음을 붙인다",
    (sampleCount, text, small) => {
      render(<BacktestRunDetail result={withFullSamples(sampleCount)} />);
      const brief = within(screen.getByRole("group", { name: "실행 설정 요약" }));
      expect(brief.getByRole("term")).toHaveTextContent("세션 수");
      expect(brief.getByRole("definition")).toHaveTextContent(text);
      const badge = brief.queryByText("표본 적음");
      if (small) {
        expect(badge).toHaveAccessibleDescription(
          "1년(252세션)이 안 돼 연 환산 지표가 불안정합니다",
        );
      } else {
        expect(badge).toBeNull();
      }
      expect(brief.queryByText("연습용 데이터")).toBeNull();
    },
  );

  it("manifest 의 실행 설정을 스키마 칸 순서·이름·단위·값 이름으로 보이고 environment hash 를 보인다", async () => {
    const recorded = result();
    recorded.manifest.run_spec = { ...recorded.manifest.run_spec, core: "python", initial_cash: 765_432_100, annualization_days: 260 };
    render(<BacktestRunDetail result={recorded} environmentFields={FIELDS} />);
    const user = userEvent.setup();
    const drawer = screen.getByRole("group", {
      name: "Manifest · 데이터 경고 · 재현성 정보",
    });
    await user.click(
      within(drawer).getByText("Manifest · 데이터 경고 · 재현성 정보"),
    );

    const row = (label: string) =>
      within(drawer).getByText(label, { exact: true }).closest("div")!;
    // 칸 목록은 손으로 적지 않고 실행 설정 스키마에서 읽는다(DEFECT-242-04). enum 은 패널과 같은 값 이름,
    // 숫자는 스키마 표시 단위(참여율 %)로 보인다.
    const labels = within(
      within(drawer).getByRole("group", { name: "실행 설정" }),
    )
      .getAllByRole("term")
      .map((term) => term.textContent);
    expect(labels).toEqual([...FIELDS.map(runEnvironmentLabel), "실행 설정 hash"]);
    expect(row("Core")).toHaveTextContent("PYTHON");
    expect(row("초기 자본 (KRW)")).toHaveTextContent("765,432,100");
    expect(row("연환산 거래일")).toHaveTextContent("260");
    expect(row("시장")).toHaveTextContent("한국거래소(KRX)");
    expect(row("빈도")).toHaveTextContent("일봉");
    expect(row("시작일")).toHaveTextContent("2023-01-02");
    expect(row("유니버스")).toHaveTextContent("krx.common-stock");
    expect(row("체결 시점")).toHaveTextContent("다음 거래일 시가");
    // 비용의 정본인 실행 설정이 실제로 쓴 값을 보인다.
    expect(row("참여율 (%)")).toHaveTextContent("20%");
    expect(row("참여 기준")).toHaveTextContent("20일 평균 거래대금");
    expect(row("수수료 (bp)")).toHaveTextContent("7bp");
    expect(row("가격 충격 모델")).toHaveTextContent(
      "√ 가격 충격(변동성·거래량 비례)",
    );
    expect(row("가격 충격 계수")).toHaveTextContent("0.8");
    expect(row("매도 거래세")).toHaveTextContent("법정 세율(날짜별)");
    expect(row("매도 거래세율 (bp)")).toHaveTextContent("미적용");
    expect(row("슬리피지 (bp)")).toHaveTextContent("미적용");
    expect(row("결측 처리")).toHaveTextContent("0으로 채우기");
    expect(row("실행 설정 hash")).toHaveTextContent(`${"e".repeat(16)}…`);
  });

  it("고정 충격·직접 세율 기록에서는 실제 적용한 값만 활성 값으로 보인다", () => {
    const recorded = result();
    recorded.manifest.environment = {
      ...recorded.manifest.environment,
      impact_model: "fixed_bps",
      sell_tax: "custom",
      sell_tax_bps: 12,
    };
    render(<BacktestRunDetail result={recorded} environmentFields={FIELDS} />);
    const recordedGroup = within(
      screen.getByRole("group", { name: "실행 설정", hidden: true }),
    );
    const row = (label: string) =>
      recordedGroup.getByText(label, { exact: true }).closest("div")!;
    expect(row("슬리피지 (bp)")).toHaveTextContent("3bp");
    expect(row("가격 충격 계수")).toHaveTextContent("미적용");
    expect(row("매도 거래세율 (bp)")).toHaveTextContent("12bp");
  });

  it("스키마를 아직 못 읽었으면 기록된 키와 값을 그대로 보인다", async () => {
    render(<BacktestRunDetail result={result()} environmentFields={null} />);
    const user = userEvent.setup();
    const drawer = screen.getByRole("group", {
      name: "Manifest · 데이터 경고 · 재현성 정보",
    });
    await user.click(
      within(drawer).getByText("Manifest · 데이터 경고 · 재현성 정보"),
    );
    const row = within(drawer)
      .getByText("missing", { exact: true })
      .closest("div")!;
    expect(row).toHaveTextContent("zero");
  });

  it("지금 스키마에 없는 기록 키도 스키마 칸 뒤에 원문으로 보인다(#251)", async () => {
    // 스키마가 칸을 빼거나 이름을 바꾼 뒤 연 옛 run. run 기록은 실행 설정의 유일한 사본이라 숨기면 값을 잃는다.
    const base = result();
    render(
      <BacktestRunDetail
        result={{
          ...base,
          manifest: {
            ...base.manifest,
            environment: {
              ...base.manifest.environment,
              borrow_bps: 40,
            } as typeof base.manifest.environment,
          },
        }}
        environmentFields={FIELDS}
      />,
    );
    const user = userEvent.setup();
    const drawer = screen.getByRole("group", {
      name: "Manifest · 데이터 경고 · 재현성 정보",
    });
    await user.click(
      within(drawer).getByText("Manifest · 데이터 경고 · 재현성 정보"),
    );
    const group = within(drawer).getByRole("group", { name: "실행 설정" });
    const labels = within(group)
      .getAllByRole("term")
      .map((term) => term.textContent);
    // 스키마 칸이 먼저, 기록에만 있는 키는 그 뒤, 해시가 맨 끝이다.
    expect(labels.slice(-2)).toEqual(["borrow_bps", "실행 설정 hash"]);
    expect(
      within(group).getByText("borrow_bps", { exact: true }).closest("div"),
    ).toHaveTextContent("40");
  });
});

describe("run 상세의 데이터 경고", () => {
  // main #239 가 벤치마크 경고를 원인별 코드로 나눴다. 코드마다 제목이 있어 코드 원문이 제목이 되지 않는다.
  it.each([
    "benchmark.no_bar_at_start",
    "benchmark.suspended_sessions_carried",
    "benchmark.delisted_sessions_frozen",
    "benchmark.invalid_bar_sessions_carried",
    "delisting.settled",
    "delisting.settled_at_zero",
    "positions.unpriced_at_end",
    "portfolio.sector_unknown_excluded",
    "portfolio.short_sale_banned",
    "portfolio.entry_partially_filled",
    "portfolio.entry_unfilled",
    "analytics.base_rate_carried_forward",
    "equity.reference_rows_dropped",
    "equity.provisional_rows_dropped",
    "equity.invalid_ohlc_rows_dropped",
    "equity.corporate_action_without_bar_dropped",
    "equity.unfolded_level_shift",
    "equity.mock_data",
    "equity.corporate_action_feed_empty",
    "mock_equity_data",
    "corporate_action_feed_empty",
  ])("%s 에 제목이 있다", async (code) => {
    const base = result();
    render(
      <BacktestRunDetail
        result={{
          ...base,
          manifest: {
            ...base.manifest,
            warnings: [{ code, message: "서버 문장", severity: "warning" }],
          },
        }}
      />,
    );
    const user = userEvent.setup();
    const drawer = screen.getByRole("group", {
      name: "Manifest · 데이터 경고 · 재현성 정보",
    });
    await user.click(
      within(drawer).getByText("Manifest · 데이터 경고 · 재현성 정보"),
    );
    const warning = within(drawer).getByText("서버 문장").closest("p")!;
    expect(warning.querySelector("strong")?.textContent).not.toBe(code);
    expect(warning.querySelector("code")?.textContent).toBe(code);
  });

  it("경고 제목을 코드로 고르고 서버 문장과 코드를 함께 보인다", async () => {
    const base = result();
    const sectorMessage =
      "섹터 정보가 없는 종목 3개를 섹터 상한·섹터 중립 계산에서 뺐습니다(프레임 2개).";
    render(
      <BacktestRunDetail
        result={{
          ...base,
          manifest: {
            ...base.manifest,
            warnings: [
              {
                code: "portfolio.sector_unknown_excluded",
                message: sectorMessage,
                severity: "warning",
              },
              // 제목이 없는 새 코드(예: 서버가 나중에 늘린 벤치마크 경고)는 코드를 제목으로 보인다.
              {
                code: "benchmark.future_code",
                message: "새 경고 문장",
                severity: "warning",
              },
            ],
          },
        }}
      />,
    );
    const user = userEvent.setup();
    const drawer = screen.getByRole("group", {
      name: "Manifest · 데이터 경고 · 재현성 정보",
    });
    await user.click(
      within(drawer).getByText("Manifest · 데이터 경고 · 재현성 정보"),
    );

    const sector = within(drawer)
      .getByText("섹터를 모르는 종목은 섹터 제약에서 뺐습니다")
      .closest("p")!;
    expect(sector).toHaveTextContent(sectorMessage);
    expect(sector).toHaveTextContent("portfolio.sector_unknown_excluded");

    const unknown = within(drawer)
      .getByText("benchmark.future_code", { selector: "strong" })
      .closest("p")!;
    expect(unknown).toHaveTextContent("새 경고 문장");
    expect(unknown.querySelector("code")).toBeNull();
  });
});

describe("사용 불가 지표의 이유", () => {
  // 이슈 #241 P3-4: 지표 칸의 사용 불가 사유는 로케일 문구로 보이고, 그 이유를 적은 데이터 경고가
  // 있으면 칸에서 바로 그 경고로 간다. 전에는 "benchmark not available" 원문만 보였고 이유는 접힌
  // manifest 안에만 있었다.
  const unavailableBenchmark = (
    warnings: BacktestResult["manifest"]["warnings"],
  ): BacktestResult => {
    const base = result();
    return {
      ...base,
      manifest: { ...base.manifest, warnings },
      metric_definitions: [
        {
          metric_id: "benchmark_return",
          label: "Benchmark return",
          category: "benchmark",
          unit: "percent",
          higher_is_better: true,
          nullable: true,
        },
      ],
      metrics: [
        {
          metric_id: "benchmark_return",
          value: null,
          scope: "full",
          sample_count: 120,
          unavailable_reason: "benchmark_not_available",
        },
      ],
    };
  };

  it("사유를 로케일 문구로 보이고 이유를 적은 경고로 이어 준다", async () => {
    render(
      <BacktestRunDetail
        result={unavailableBenchmark([
          {
            code: "benchmark.no_bar_at_start",
            message: "창 시작부터 거래정지 중이었다",
            severity: "warning",
          },
        ])}
      />,
    );
    const row = screen
      .getByRole("table")
      .querySelector("tbody tr") as HTMLElement;
    expect(row).toHaveTextContent("벤치마크 값이 비어 계산할 수 없습니다");
    expect(row).not.toHaveTextContent("benchmark not available");

    const drawer = screen.getByRole("group", {
      name: "Manifest · 데이터 경고 · 재현성 정보",
    });
    expect(drawer).not.toHaveAttribute("open");
    const link = within(row).getByRole("link", {
      name: "데이터 경고에서 이유 보기",
    });
    await userEvent.setup().click(link);

    expect(drawer).toHaveAttribute("open");
    const target = document.getElementById(link.getAttribute("href")!.slice(1));
    expect(target).toHaveTextContent("창 시작부터 거래정지 중이었다");
    expect(target).toHaveTextContent("benchmark.no_bar_at_start");
  });

  it("이유를 적은 경고가 없으면 사유 문구만 보인다", () => {
    render(<BacktestRunDetail result={unavailableBenchmark([])} />);
    const row = screen
      .getByRole("table")
      .querySelector("tbody tr") as HTMLElement;
    expect(row).toHaveTextContent("벤치마크 값이 비어 계산할 수 없습니다");
    expect(within(row).queryByRole("link")).toBeNull();
  });
});

describe("청산 거래 표", () => {
  it("거래 비용 열은 수수료와 매도 거래세를 함께 담는다고 이름에 밝힌다", () => {
    const base = result();
    render(
      <BacktestRunDetail
        result={{
          ...base,
          artifacts: {
            ...base.artifacts,
            trades: [
              {
                security_id: "005930",
                side: "long",
                opened_on: "2026-01-05",
                closed_on: "2026-01-06",
                quantity: "10",
                entry_price: 100,
                exit_price: 110,
                // 수수료 1 + 매도 거래세 2.2(backend `_closed_trades` 가 합친다).
                fees: 3.2,
                pnl: 96.8,
                slippage_cost: 0,
              },
            ],
          },
        }}
        environmentFields={FIELDS}
      />,
    );

    expect(
      screen.getByRole("columnheader", { name: "비용(수수료·세금)" }),
    ).toBeInTheDocument();
  });

  it("거래 손익은 원 단위로 반올림한 값에 부호와 낭독 문구를 붙이고, 0원이 되면 방향을 붙이지 않는다", () => {
    const base = result();
    const trade = (security_id: string, pnl: number) => ({
      security_id,
      side: "long",
      opened_on: "2026-01-05",
      closed_on: "2026-01-06",
      quantity: "10",
      entry_price: 100,
      exit_price: 110,
      fees: 0,
      pnl,
      slippage_cost: 0,
    });
    render(
      <BacktestRunDetail
        result={{
          ...base,
          artifacts: {
            ...base.artifacts,
            trades: [
              trade("005930", 1234.6),
              trade("000660", -1234.6),
              trade("035420", -0.4),
            ],
          },
        }}
        environmentFields={FIELDS}
      />,
    );

    const pnl = (securityId: string): HTMLElement => {
      const row = screen.getByRole("cell", { name: securityId }).closest("tr");
      return row?.querySelector(".ui-signed") as HTMLElement;
    };
    expect(pnl("005930")).toHaveTextContent("상승 +1,235");
    expect(pnl("005930")).toHaveClass("ui-signed--up");
    expect(pnl("000660")).toHaveTextContent("하락 −1,235");
    expect(pnl("000660")).toHaveClass("ui-signed--down");
    expect(pnl("035420")).toHaveTextContent(/^0$/u);
    expect(pnl("035420")).not.toHaveClass("ui-signed--down");
  });
});

describe("롤링 샤프 차트", () => {
  // 세 세션 곡선의 롤링 값이 모두 빈 결과. 창 길이는 backend 가 정한다(#303).
  const emptyRolling = (windowSessions: number | null) => {
    const base = result();
    const sessions = ["2026-01-05", "2026-01-06", "2026-01-07"];
    render(
      <BacktestRunDetail
        result={{
          ...base,
          series: {
            ...base.series,
            equity: sessions.map((session, index) => ({
              session,
              equity: 100 + index,
              benchmark_equity: null,
            })),
            rolling_sharpe: sessions.map((session) => ({
              session,
              value: null,
            })),
            rolling_sharpe_window_sessions: windowSessions,
          },
        }}
        environmentFields={FIELDS}
      />,
    );
    const heading = screen.getByRole("heading", { name: "Rolling Sharpe" });
    return within(heading.closest("section") as HTMLElement);
  };

  it("실행이 창보다 짧으면 결과가 알려 준 창 길이로 이유를 말한다", () => {
    // 점 3개·창 3은 경계다: 수익률 2개라 창이 한 번도 차지 않는다.
    expect(
      emptyRolling(3).getByText(
        "실행이 롤링 창(3세션)보다 짧아 롤링 샤프 값이 없습니다.",
      ),
    ).toBeInTheDocument();
  });

  it("창보다 긴데 값이 비면 창 탓으로 말하지 않고 일반 문구를 보인다", () => {
    // 수익률 2개로 창(2)은 찼지만 흔들림 0 같은 다른 이유로 값이 없는 경우다.
    const chart = emptyRolling(2);
    expect(
      chart.getByText("이 구간에서 산출 가능한 값이 없습니다."),
    ).toBeInTheDocument();
    expect(chart.queryByText(/롤링 창/u)).not.toBeInTheDocument();
  });

  it("창 길이를 싣지 않은 옛 결과면 일반 문구를 보인다", () => {
    const chart = emptyRolling(null);
    expect(
      chart.getByText("이 구간에서 산출 가능한 값이 없습니다."),
    ).toBeInTheDocument();
    expect(chart.queryByText(/롤링 창/u)).not.toBeInTheDocument();
  });
});
