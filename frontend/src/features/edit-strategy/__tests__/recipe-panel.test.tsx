import { useState } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type {
  ConditionTemplate,
  DatasetFieldProfile,
  OperatorDefinition,
} from "../../../shared/api";
import { parseSource } from "../../../shared/lib/yaml12";
import { readBackendFixture } from "../../../shared/testing/backend-fixtures";
import type { JsonSchema } from "../model/schema-navigator";
import { planSourceOperations } from "../model/source-transactions";
import type { SourceTransactions } from "../model/use-source-transactions";
import { RecipePanel } from "../ui/recipe-panel";

const schema = JSON.parse(
  readBackendFixture("strategy_documents/runtime-schema.json"),
) as JsonSchema;
const operators = (
  JSON.parse(
    readBackendFixture("strategy_documents/operator-catalog.json"),
  ) as { operators: OperatorDefinition[] }
).operators;
const conditionTemplates = (
  JSON.parse(
    readBackendFixture("strategy_documents/condition-templates.json"),
  ) as { templates: ConditionTemplate[] }
).templates;
const blank =
  'schema_version: "1.2"\ntitle: 레시피\nfactors:\n  - factor_id: alpha\n    label: 팩터\n    graph:\n      nodes: []\n      output_node_id: ""\n';
const catalogs = {
  equityFields: [
    { field_id: "price.adj_close", label: "수정 종가", coverage: { estimated_coverage_pct: 100 } },
    { field_id: "price.volume", label: "거래량", coverage: { estimated_coverage_pct: 100 } },
  ] as DatasetFieldProfile[],
};
afterEach(cleanup);
const setup = (
  initial = blank,
  extra: {
    selectedPointer?: string;
    blocked?: boolean;
    diagnostics?: React.ComponentProps<typeof RecipePanel>["diagnostics"];
    definitions?: OperatorDefinition[];
    conditionTemplates?: React.ComponentProps<typeof RecipePanel>["conditionTemplates"];
  } = {},
) => {
  let latest = initial;
  const onBack = vi.fn();
  const onAdvanced = vi.fn();
  function Harness() {
    const [source, setSource] = useState(initial);
    const [path, setPath] = useState<string | undefined>(
      extra.selectedPointer ?? "/factors/0/graph",
    );
    const parsed = parseSource(source, "yaml");
    if (parsed.status !== "ok") throw new Error("원문 파싱 실패");
    const transactions: SourceTransactions = {
      apply: (operation) => {
        const plan = planSourceOperations(
          source,
          "yaml",
          Array.isArray(operation) ? operation : [operation],
        );
        if (plan.status !== "ok") throw new Error(plan.reason);
        latest = plan.edit.nextSource;
        setSource(latest);
        return true;
      },
      run: vi.fn(),
      feedback: { status: "idle" },
      feedbackFor: () => ({ status: "idle" }),

      enabled: !extra.blocked,
      disabled: extra.blocked ? "syntax" : null,
      settling: false,
    };
    return (
      <RecipePanel
        tree={parsed.tree}
        schema={schema}
        transactions={transactions}
        catalogs={catalogs}
        operators={{
          status: "ready",
          definitions: extra.definitions ?? operators,
        }}
        conditionTemplates={
          extra.conditionTemplates ?? { status: "ready", templates: conditionTemplates }
        }
        factorIndex={0}
        plans={{ status: "blocked", reason: "pending" }}
        diagnostics={extra.diagnostics ?? []}
        selectedPointer={path}
        onSelectPointer={setPath}
        onBack={onBack}
        onAdvanced={onAdvanced}
      />
    );
  }
  render(<Harness />);
  return { source: () => latest, onBack, onAdvanced, user: userEvent.setup() };
};
const addHead = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(
    screen.getByRole("button", { name: "데이터 필드 노드 추가" }),
  );
  await user.selectOptions(
    screen.getByRole("combobox", { name: "데이터 필드 1" }),
    "price.adj_close",
  );
  await user.click(screen.getByRole("button", { name: "단계 반영" }));
};

describe("레시피 단계 패널", () => {
  it.each(["", "/window"])(
    "11개 노드에서 뒤 단계 선택%s를 앞 부가 입력으로 오인하지 않고 다음에 삽입한다",
    async (suffix) => {
      const nodes = [
        { kind: "field", node_id: "head", field_id: "price.adj_close" },
        { kind: "field", node_id: "side", field_id: "price.volume" },
        {
          kind: "binary", node_id: "divide", operator: "divide",
          left_node_id: "head", right_node_id: "side",
        },
        ...Array.from({ length: 8 }, (_, index) => ({
          kind: "time_series", node_id: `mean_${index}`, operator: "mean",
          input_node_id: index === 0 ? "divide" : `mean_${index - 1}`, window: 20,
        })),
      ];
      const { user, source } = setup(JSON.stringify({
        schema_version: "1.2", title: "긴 레시피",
        factors: [{ factor_id: "alpha", graph: { nodes, output_node_id: "mean_7" } }],
      }), { selectedPointer: `/factors/0/graph/nodes/10${suffix}` });
      expect(screen.getByRole("article", { name: "10. 기간 평균" })).toHaveAttribute("aria-current", "true");
      expect(screen.getByRole("article", { name: "2. 나누기" })).not.toHaveAttribute("aria-current");
      await user.click(screen.getByRole("button", { name: "부호 뒤집기 노드 추가" }));
      const parsed = parseSource(source(), "yaml");
      if (parsed.status !== "ok") throw new Error("원문 파싱 실패");
      expect(parsed.tree).toMatchObject({ factors: [{ graph: {
        output_node_id: "negate",
        nodes: [...nodes, { node_id: "negate", input_node_id: "mean_7" }],
      } }] });
    },
  );
  it("빈 그래프에서 필드를 물어 추가하고 기존 컨트롤로 설정·이동·삭제한다", async () => {
    const { user, source } = setup(blank.replace("    label: 팩터\n", ""));
    await addHead(user);
    expect(screen.getByRole("region", { name: "팩터 레시피" }).textContent).not.toMatch(/factor_id|field_id|node_id|kind:/);
    await user.click(
      screen.getByRole("button", { name: "기간 평균 노드 추가" }),
    );
    const mean = screen.getByRole("article", { name: "2. 기간 평균" });
    const window = within(mean).getByRole("spinbutton", { name: /집계 기간/ });
    await user.clear(window);
    await user.type(window, "20");
    await user.tab();
    expect(source()).toContain("window: 20");
    await user.click(
      screen.getByRole("button", { name: "부호 뒤집기 노드 추가" }),
    );
    const negate = screen.getByRole("article", { name: "3. 부호 뒤집기" });
    await user.click(within(negate).getByRole("button", { name: "위로" }));
    expect(source().indexOf("node_id: negate")).toBeLessThan(
      source().indexOf("node_id: mean"),
    );
    await user.click(
      within(screen.getByRole("article", { name: "2. 부호 뒤집기" })).getByRole(
        "button",
        { name: "단계 삭제" },
      ),
    );
    expect(source()).not.toContain("node_id: negate");
    expect(source()).toContain("input_node_id: adj_close");
    expect(
      screen.getByRole("region", { name: "팩터 레시피" }).textContent,
    ).not.toMatch(/node_id|field_id|kind:/);
  });
  it("다중 입력은 취소하면 원문을 안 바꾸고 선택한 슬롯과 새 잎을 한 번에 넣는다", async () => {
    const { user, source } = setup();
    await addHead(user);
    const before = source();
    await user.click(screen.getByRole("button", { name: "나누기 노드 추가" }));
    await user.click(screen.getByRole("button", { name: "취소" }));
    expect(source()).toBe(before);
    await user.click(screen.getByRole("button", { name: "나누기 노드 추가" }));
    await user.selectOptions(
      screen.getByRole("combobox", { name: "데이터 필드 1" }),
      "price.volume",
    );
    await user.click(screen.getByRole("button", { name: "단계 반영" }));
    expect(source()).toContain("left_node_id: adj_close");
    expect(source()).toContain("right_node_id: volume");
  });
  it("선택 단계 다음에 삽입하고 연산 교체도 모델을 통해 처리한다", async () => {
    const { user, source } = setup();
    await addHead(user);
    await user.click(
      screen.getByRole("button", { name: "기간 평균 노드 추가" }),
    );
    await user.click(screen.getByRole("button", { name: "1. 데이터 필드" }));
    await user.click(
      screen.getByRole("button", { name: "부호 뒤집기 노드 추가" }),
    );
    expect(source()).toContain("input_node_id: negate");
    await user.click(
      within(screen.getByRole("article", { name: "2. 부호 뒤집기" })).getByRole(
        "button",
        { name: "연산 교체" },
      ),
    );
    await user.click(
      screen.getByRole("button", { name: "기간 평균 노드 추가" }),
    );
    expect(source()).not.toContain("node_id: negate");
    expect(source()).toContain("node_id: mean_2");
  });
  it("미지원 연산자를 숨기고 backend 진단은 해당 단계에 보인다", async () => {
    const fixture = readBackendFixture(
      "strategy_documents/ideas/momentum_12_1.yaml",
    );
    setup(fixture, {
      definitions: operators.map((entry) =>
        entry.operator === "negate"
          ? { ...entry, availability: "unsupported" }
          : entry,
      ),
      diagnostics: [
        {
          code: "factor.test",
          kind: "semantic",
          range: null,
          severity: "error",
          message: "검증용 단계 오류",
          pointer: "/factors/0/graph/nodes/1",
        },
      ],
    });
    expect(
      screen.queryByRole("button", { name: "부호 뒤집기 노드 추가" }),
    ).toBeNull();
    expect(
      within(screen.getByRole("article", { name: /2\./ })).getByText(
        "검증용 단계 오류",
      ),
    ).toBeVisible();
  });
  it("분기 그래프는 단계 UI 없이 고급 전환을 제공하고 잠긴 문서는 수정하지 않는다", async () => {
    const fixture = readBackendFixture(
      "strategy_documents/ideas/ma20_breakout.yaml",
    ).replace("left_node_id: adj_close_2", "left_node_id: adj_close");
    const { onAdvanced } = setup(fixture);
    expect(screen.queryByRole("article")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "고급으로" }));
    expect(onAdvanced).toHaveBeenCalledOnce();
    cleanup();
    const { source } = setup(blank, { blocked: true });
    expect(
      screen.getByRole("button", { name: "데이터 필드 노드 추가" }),
    ).toBeDisabled();
    expect(source()).toBe(blank);
  });
  it("조건을 넣으면 조건 목록으로 바뀌고 초점이 목록으로 간다 — 칸 묶음은 그 노드를 읽은 문장으로 가린다", async () => {
    const { user } = setup();
    await user.click(
      within(screen.getByRole("region", { name: "조건으로 시작" })).getByRole("button", {
        name: "이동평균 비교",
      }),
    );

    const list = screen.getByRole("list", { name: "조건 목록" });
    expect(list).toHaveFocus();
    const card = within(list).getByRole("article", {
      name: "조건 1: 수정 종가의 5일 지수이동평균 > 수정 종가의 25일 지수이동평균",
    });
    expect(
      within(card)
        .getAllByRole("heading", { level: 4 })
        .map((heading) => heading.textContent),
    ).toEqual([
      "수정 종가",
      "수정 종가의 5일 지수이동평균",
      "수정 종가의 25일 지수이동평균",
      "수정 종가의 5일 지수이동평균 > 수정 종가의 25일 지수이동평균",
    ]);
  });

  it.each([
    [{ status: "loading" } as const, "넣을 수 있는 조건을 불러오는 중입니다."],
    [
      { status: "unavailable" } as const,
      "넣을 수 있는 조건을 불러오지 못했습니다. 고급 편집기에서 직접 이을 수 있습니다.",
    ],
    [
      { status: "ready", templates: [] } as const,
      "연결된 데이터로 넣을 수 있는 조건이 없습니다. 고급 편집기에서 직접 이을 수 있습니다.",
    ],
  ])("넣을 수 있는 조건이 없는 상태(%j)는 단추 대신 그 사정을 말한다", (state, text) => {
    setup(blank, { conditionTemplates: state });

    const start = screen.getByRole("region", { name: "조건으로 시작" });
    expect(within(start).getByRole("status")).toHaveTextContent(text);
    expect(within(start).queryByRole("button")).toBeNull();
  });

  it("조건을 넣을 수 없는 graph 모양이면 아무 말 없이 끝나지 않고 사유를 알린다", async () => {
    const { user, source } = setup(
      'schema_version: "1.2"\ntitle: 레시피\nfactors:\n  - factor_id: alpha\n    graph: foo\n',
    );
    await user.click(
      within(screen.getByRole("region", { name: "조건으로 시작" })).getByRole("button", {
        name: "이동평균 비교",
      }),
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "이 팩터의 graph 가 조건을 넣거나 지울 수 있는 모양이 아닙니다.",
    );
    expect(source()).toContain("graph: foo");
  });

  it("조건을 지워도 그 조건 칸에 입력하던 상태가 옆 조건으로 옮겨 가지 않는다", async () => {
    const { user } = setup();
    await user.click(
      within(screen.getByRole("region", { name: "조건으로 시작" })).getByRole("button", {
        name: "가격이 이동평균 위",
      }),
    );
    const addAnother = () =>
      user.click(
        within(screen.getByRole("region", { name: "조건 추가" })).getByRole("button", {
          name: "가격이 이동평균 위",
        }),
      );
    await addAnother();
    await addAnother();
    const windowOf = (name: RegExp) =>
      within(screen.getByRole("article", { name })).getByRole("spinbutton", {
        name: /기간/u,
      });
    await user.clear(windowOf(/^조건 1:/u));
    await user.tab();
    expect(windowOf(/^조건 1:/u)).toHaveValue(null);

    await user.click(
      within(screen.getByRole("article", { name: /^조건 1:/u })).getByRole("button", {
        name: "조건 지우기",
      }),
    );

    expect(screen.getAllByRole("article")).toHaveLength(2);
    expect(screen.getByRole("list", { name: "조건 목록" })).toHaveFocus();
    expect(windowOf(/^조건 1:/u)).toHaveValue(25);
    expect(windowOf(/^조건 2:/u)).toHaveValue(25);
  });
});
