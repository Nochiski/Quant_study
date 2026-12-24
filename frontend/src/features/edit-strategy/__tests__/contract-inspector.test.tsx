import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import userEvent from "@testing-library/user-event";

import type {
  FactorCatalog,
  FieldContract,
  ResearchCatalog,
} from "../../../shared/api";
import { readBackendFixture } from "../../../shared/testing/backend-fixtures";
import {
  projectContractField,
  projectContractInspector,
  type ContractInspectorSource,
} from "../model/contract-inspector";
import type { JsonSchema } from "../model/schema-navigator";
import { ContractInspector } from "../ui/contract-inspector";

afterEach(cleanup);

const SCHEMA = JSON.parse(
  readBackendFixture("strategy_documents/runtime-schema.json"),
) as JsonSchema;

const CONTRACT: FieldContract[] = [
  {
    pointer: "/title",
    type: "string",
    required: true,
    example: null,
  },
  {
    pointer: "/risk/max_name_weight",
    type: "number",
    required: false,
    has_default: true,
    default: 0.1,
    unit: "ratio",
    display_unit: "%",
    applied_stage: "risk",
    description_key: "strategy.contract.risk.max_name_weight",
    example: 0.05,
    minimum: 0,
    exclusive_minimum: true,
    maximum: 1,
  },
  {
    pointer: "/factors/*/graph/nodes/*/field_id",
    branch: "field",
    type: "string",
    required: true,
    catalog: "equity-field",
  },
];

const EQUITY_CATALOG = {
  facets: { dataset_ids: ["prices"], frequencies: ["daily"], units: ["KRW"] },
  fields: [
    {
      available_date_basis: "session close",
      coverage: {
        ends_on: "2026-08-31",
        estimated_coverage_pct: 99.5,
        point_in_time: true,
        requires_confirmation: false,
        starts_on: "2000-01-04",
        supported_cell_kinds: ["observed", "missing"],
        venues: ["KOSPI", "KOSDAQ"],
      },
      dataset_id: "prices",
      description: "수정주가 종가",
      disclosure_basis: "exchange session",
      group: "가격",
      evidence: "KRX daily close",
      field_id: "close",
      frequency: "daily",
      label: "종가",
      recommended_lag_sessions: 0,
      unit: "KRW",
      value_type: "price",
    },
  ],
  page: 1,
  page_count: 1,
  page_size: 100,
  snapshot: {
    built_at: "2026-09-04T00:00:00Z",
    dataset_revisions: [
      { as_of: "2026-09-04", dataset_id: "prices", revision: "r12" },
    ],
    point_in_time: true,
    schema_version: "1",
    snapshot_id: "dataset-snapshot-v1",
    source: "equity-adapter",
  },
  total: 1,
} satisfies ResearchCatalog;

const FACTOR_CATALOG = {
  facets: {
    availability: ["implemented"],
    categories: ["price"],
    output_units: ["score"],
  },
  factors: [
    {
      availability: "implemented",
      category: "price",
      default_graph: null,
      description: "12개월 모멘텀",
      factor_id: "momentum_12m",
      label: "12M Momentum",
      minimum_history_sessions: 252,
      output_unit: "score",
      preference: "high",
      required_field_ids: ["close"],
      tags: ["momentum"],
    },
  ],
  page: 1,
  page_count: 1,
  page_size: 100,
  registry_version: "factor-registry-v1",
  total: 1,
} satisfies FactorCatalog;

const source = (
  overrides: Partial<ContractInspectorSource> = {},
): ContractInspectorSource => ({
  schema: {
    schema: SCHEMA,
    schema_hash: "schema-hash-v1",
    schema_version: "1.1",
  },
  contract: {
    contract: {
      contract_hash: "contract-hash-v1",
      dataset_snapshot_id: "dataset-snapshot-v1",
      factor_registry_version: "factor-registry-v1",
      fields: CONTRACT,
      schema_hash: "schema-hash-v1",
      schema_version: "1.1",
    },
    equity_catalog_url: "/api/v1/equity/catalog",
    factor_catalog_url: "/api/v1/factors/catalog",
  },
  equityCatalog: EQUITY_CATALOG,
  factorCatalog: FACTOR_CATALOG,
  state: {
    schema: "ready",
    contract: "ready",
    equityCatalog: "ready",
    factorCatalog: "ready",
  },
  ...overrides,
});

const TREE = {
  schema_version: "1.1",
  title: "테스트 전략",
  risk: { max_name_weight: 0.05 },
  factors: [
    {
      factor_id: "alpha",
      graph: {
        nodes: [{ node_id: "px", kind: "field", field_id: "close" }],
        output_node_id: "px",
      },
    },
  ],
};

const treeWithDraftNode = (node: Record<string, unknown>) => ({
  ...TREE,
  factors: [
    {
      ...TREE.factors[0],
      graph: { nodes: [node], output_node_id: "draft" },
    },
  ],
});

describe("contract projection", () => {
  it("projects raw and display values, bounds, defaults and stage from one contract row", () => {
    const result = projectContractInspector(
      source(),
      "/risk/max_name_weight",
      TREE,
      false,
    );
    expect(result.status).toBe("ready");
    if (result.status !== "ready") return;
    expect(result.field.value).toMatchObject({
      present: true,
      raw: 0.05,
      formatted: "0.05",
      display: "5%",
    });
    expect(result.field.defaultValue).toBe(0.1);
    expect(result.field.minimum).toEqual({ value: 0, inclusive: false });
    expect(result.field.maximum).toEqual({ value: 1, inclusive: true });
    expect(result.field.appliedStage).toBe("risk");
    expect(result.field.descriptionKey).toBe(
      "strategy.contract.risk.max_name_weight",
    );
  });

  it("treats the wire contract's null example as absent", () => {
    const result = projectContractInspector(source(), "/title", TREE, false);
    expect(result.status).toBe("ready");
    if (result.status !== "ready") return;
    expect(result.field.hasExample).toBe(false);
    expect(result.field.example).toBeUndefined();
  });

  it.each([false, 0, ""])("keeps the falsy wire example %j", (example) => {
    const result = projectContractField(
      { type: "object", properties: { value: { type: "string" } } },
      [{ pointer: "/value", type: "string", required: false, example }],
      "/value",
      {},
    );
    expect(result?.hasExample).toBe(true);
    expect(result?.example).toBe(example);
  });

  it.each([undefined, "not_a_node_kind"])(
    "keeps an unresolved discriminator variant-based when document kind is %s",
    (kind) => {
      const pendingNode =
        kind === undefined
          ? { node_id: "pending" }
          : { node_id: "pending", kind };
      const pendingTree = treeWithDraftNode(pendingNode);
      const result = projectContractInspector(
        source(),
        "/factors/0/graph/nodes/0/kind",
        pendingTree,
        false,
      );
      expect(result.status).toBe("ready");
      if (result.status !== "ready") return;
      expect(result.field.discriminator?.selected).toBeNull();
      expect(result.field.discriminator?.variants).toContain("field");
      expect(result.field.enumValues).toEqual(
        result.field.discriminator?.variants,
      );
      expect(result.field.required).toBe(true);
      expect(result.field.hasConst).toBe(false);
      expect(result.field.constValue).toBeUndefined();

      const nodeId = projectContractInspector(
        source(),
        "/factors/0/graph/nodes/0/node_id",
        pendingTree,
        false,
      );
      expect(nodeId.status).toBe("ready");
      if (nodeId.status === "ready") {
        expect(nodeId.field.required).toBe(true);
        expect(nodeId.field.unresolvedBranches).toBeNull();
      }
    },
  );

  it.each([undefined, "not_a_parameter_kind"])(
    "keeps shared Parameter fields required while kind is %s",
    (kind) => {
      const parameterTree = {
        ...TREE,
        parameters: [
          {
            parameter_id: "lookback",
            ...(kind === undefined ? {} : { kind }),
          },
        ],
      };
      for (const pointer of [
        "/parameters/0/parameter_id",
        "/parameters/0/kind",
      ]) {
        const result = projectContractInspector(
          source(),
          pointer,
          parameterTree,
          false,
        );
        expect(result.status).toBe("ready");
        if (result.status === "ready") expect(result.field.required).toBe(true);
      }
    },
  );

  it.each([undefined, "not_a_node_kind"])(
    "withholds branch-dependent field contracts when document kind is %s",
    (kind) => {
      const pendingTree = treeWithDraftNode({
        node_id: "draft",
        ...(kind === undefined ? {} : { kind }),
        operator: "momentum",
        field_id: "close",
      });
      const operator = projectContractInspector(
        source(),
        "/factors/0/graph/nodes/0/operator",
        pendingTree,
        false,
      );
      expect(operator.status).toBe("ready");
      if (operator.status !== "ready") return;
      expect(operator.field.value.raw).toBe("momentum");
      expect(operator.field.discriminator?.selected).toBeNull();
      expect(operator.field.unresolvedBranches).toEqual(
        expect.arrayContaining(["unary", "time_series"]),
      );
      expect(operator.field.type).toBeNull();
      expect(operator.field.enumValues).toEqual([]);
      expect(operator.field.required).toBeNull();
      expect(operator.field.hasDefault).toBe(false);
      expect(operator.field.catalog).toBeNull();

      const fieldId = projectContractInspector(
        source(),
        "/factors/0/graph/nodes/0/field_id",
        pendingTree,
        false,
      );
      expect(fieldId.status).toBe("ready");
      if (fieldId.status !== "ready") return;
      expect(fieldId.field.unresolvedBranches).toEqual(["field"]);
      expect(fieldId.field.catalog).toBeNull();
      expect(fieldId.catalog).toBeNull();
    },
  );

  it("joins a field only to the contract-pinned snapshot and exposes PIT metadata", () => {
    const result = projectContractInspector(
      source(),
      "/factors/0/graph/nodes/0/field_id",
      TREE,
      false,
    );
    expect(result.status).toBe("ready");
    if (result.status !== "ready") return;
    expect(result.field.discriminator).toMatchObject({
      propertyName: "kind",
      selected: "field",
    });
    expect(result.field.discriminator?.variants).toContain("time_series");
    expect(result.catalog).toMatchObject({
      kind: "equity-field",
      status: "ready",
      id: "close",
      actualVersion: "dataset-snapshot-v1",
    });
    if (
      result.catalog?.kind !== "equity-field" ||
      result.catalog.status !== "ready"
    )
      return;
    expect(result.catalog.field.coverage.point_in_time).toBe(true);
    expect(result.catalog.snapshot.dataset_revisions[0].revision).toBe("r12");
  });

  it("fails closed for schema-contract drift and does not join catalog version drift", () => {
    const incompatible = projectContractInspector(
      source({
        schema: {
          schema: SCHEMA,
          schema_hash: "new-schema",
          schema_version: "2.0",
        },
      }),
      "/risk/max_name_weight",
      TREE,
      false,
    );
    expect(incompatible.status).toBe("incompatible");

    const mismatchedCatalog = {
      ...EQUITY_CATALOG,
      snapshot: { ...EQUITY_CATALOG.snapshot, snapshot_id: "new-snapshot" },
    };
    const field = projectContractInspector(
      source({ equityCatalog: mismatchedCatalog }),
      "/factors/0/graph/nodes/0/field_id",
      TREE,
      false,
    );
    expect(field.status).toBe("ready");
    if (field.status === "ready")
      expect(field.catalog).toMatchObject({ status: "mismatch" });
  });

  it("distinguishes loading, root, object, array and unknown paths", () => {
    expect(
      projectContractInspector(
        source({
          schema: null,
          state: { ...source().state, schema: "loading" },
        }),
        undefined,
        undefined,
        false,
      ).status,
    ).toBe("loading");
    const cases = [
      [undefined, "root"],
      ["/risk", "object"],
      ["/factors", "array"],
    ] as const;
    for (const [pointer, shape] of cases) {
      const result = projectContractInspector(source(), pointer, TREE, false);
      expect(result.status).toBe("ready");
      if (result.status === "ready") expect(result.field.shape).toBe(shape);
    }
    expect(
      projectContractInspector(source(), "/risk/not_a_field", TREE, false)
        .status,
    ).toBe("unknown");
  });
});

describe("field applicability in the contract projection (P2-03)", () => {
  const PORTFOLIO_ROW: FieldContract = {
    pointer: "/portfolio/selection_percentile",
    type: "number",
    required: false,
    example: null,
    applicable_when: {
      all_of: [
        {
          pointer: "/portfolio/selection_method",
          equals: "percentile",
          not_null: false,
        },
      ],
      description_key: "strategy.contract.applicable.selection_percentile",
      owned_by_error: null,
    },
  };

  it("reads the typed contract row first and judges it on the current tree", () => {
    const field = projectContractField(
      SCHEMA,
      [...CONTRACT, PORTFOLIO_ROW],
      "/portfolio/selection_percentile",
      { ...TREE, portfolio: { selection_method: "top_n" } },
    );
    expect(field?.applicability).toMatchObject({
      applicable: false,
      descriptionKey: "strategy.contract.applicable.selection_percentile",
      ownedByError: null,
    });
    expect(field?.applicability?.conditions[0]).toMatchObject({
      path: "portfolio.selection_method",
      equals: "percentile",
      holds: false,
    });
  });

  it("falls back to the schema's x-applicable-when and judges unwritten conditions on published defaults", () => {
    // CONTRACT에는 short_selection_count 행이 없다: runtime schema 마커에서 같은 모양을 읽고,
    // 문서에 portfolio가 없으므로 schema `default`(side long_only)로 판정한다.
    const byDefault = projectContractField(
      SCHEMA,
      CONTRACT,
      "/portfolio/short_selection_count",
      TREE,
    );
    expect(byDefault?.applicability?.applicable).toBe(false);
    expect(
      byDefault?.applicability?.conditions.map((c) => c.fromDefault),
    ).toEqual([true, true]);
    expect(byDefault?.applicability?.conditions.map((c) => c.path)).toEqual([
      "portfolio.side",
      "portfolio.selection_method",
    ]);
    const decided = projectContractField(
      SCHEMA,
      CONTRACT,
      "/portfolio/short_selection_count",
      { ...TREE, portfolio: { side: "long_only", selection_method: "top_n" } },
    );
    expect(decided?.applicability?.applicable).toBe(false);
    expect(
      projectContractField(SCHEMA, CONTRACT, "/risk/max_name_weight", TREE)
        ?.applicability,
    ).toBeNull();
  });

  it("renders the conditions, the verdict and the owning error code", () => {
    render(
      <ContractInspector
        source={source()}
        selectedPointer="/portfolio/minimum_liquidity"
        tree={{ ...TREE, portfolio: { minimum_liquidity: 1000 } }}
        stale={false}
      />,
    );
    expect(
      screen.getByRole("heading", { name: "적용 조건" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("✕ portfolio.liquidity_field_id 설정 (기본값으로 판정)"),
    ).toHaveAttribute("data-holds", "false");
    expect(
      screen.getByText("strategy.portfolio.liquidity_field"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "현재 문서에서는 읽히지 않습니다. portfolio.liquidity_field_id 설정일 때만 적용됩니다.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("최소 유동성 하한")).toBeInTheDocument();
  });
});

describe("ContractInspector UI", () => {
  it("표시값과 설명을 먼저 읽고 필요할 때 기술 경로를 펼친다", async () => {
    const user = userEvent.setup();
    render(
      <ContractInspector
        source={source()}
        selectedPointer="/risk/max_name_weight"
        tree={TREE}
        stale={false}
      />,
    );
    expect(screen.getByText("5%")).toBeVisible();
    expect(screen.getByText("종목별 최대 목표 비중 한도")).toBeVisible();
    const path = screen.getAllByText("/risk/max_name_weight")[0];
    expect(path).not.toBeVisible();
    await user.click(
      screen.getByText("필드 경로 · 타입 · 기술 근거", { selector: "summary" }),
    );
    expect(path).toBeVisible();
    expect(screen.getByText("number", { selector: "code" })).toBeVisible();
  });

  it("requires a kind before showing a branch-dependent field contract", () => {
    render(
      <ContractInspector
        source={source()}
        selectedPointer="/factors/0/graph/nodes/0/operator"
        tree={treeWithDraftNode({
          node_id: "draft",
          operator: "momentum",
        })}
        stale={false}
      />,
    );
    expect(
      screen.getByText(
        "kind를 먼저 선택해야 이 필드의 계약을 확정할 수 있습니다.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText("negate")).not.toBeInTheDocument();
    expect(screen.queryByText("허용 값")).not.toBeInTheDocument();
  });

  it("does not render a null wire example", () => {
    render(
      <ContractInspector
        source={source()}
        selectedPointer="/title"
        tree={TREE}
        stale={false}
      />,
    );
    expect(screen.queryByText("예시")).not.toBeInTheDocument();
  });

  it("renders localized backend description and raw/display values without sample metadata", () => {
    render(
      <ContractInspector
        source={source()}
        selectedPointer="/risk/max_name_weight"
        tree={TREE}
        stale={false}
      />,
    );
    const rows = screen.getByText("저장 값").closest("dl");
    expect(rows).not.toBeNull();
    expect(within(rows!).getAllByText("0.05").length).toBe(2);
    expect(within(rows!).getByText("5%")).toBeInTheDocument();
    expect(screen.getByText("종목별 최대 목표 비중 한도")).toBeInTheDocument();
    expect(screen.getByText("> 0 · ≤ 1")).toBeInTheDocument();
  });

  it("renders catalog-owned PIT evidence and exact snapshot provenance", () => {
    render(
      <ContractInspector
        source={source()}
        selectedPointer="/factors/0/graph/nodes/0/field_id"
        tree={TREE}
        stale={false}
      />,
    );
    expect(screen.getByText("데이터 필드 · PIT")).toBeInTheDocument();
    expect(screen.getByText("KRX daily close")).toBeInTheDocument();
    expect(
      screen.getByText(EQUITY_CATALOG.fields[0].description),
    ).toBeInTheDocument();
    expect(screen.getAllByText("dataset-snapshot-v1").length).toBeGreaterThan(
      0,
    );
    expect(screen.getAllByText("field").length).toBeGreaterThanOrEqual(2);
  });

  // #350(도메인 리뷰 A DR-A-11): 필드 계약 어휘는 backend 원문 대신 문구로 보인다.
  it("names the field's frequency, value type and cell states in words", () => {
    render(
      <ContractInspector
        source={source()}
        selectedPointer="/factors/0/graph/nodes/0/field_id"
        tree={TREE}
        stale={false}
      />,
    );
    const valueOf = (label: string) =>
      screen.getByText(label, { selector: "dt" }).nextElementSibling
        ?.textContent;

    expect(valueOf("빈도")).toBe("일별");
    expect(valueOf("값 타입")).toBe("가격");
    expect(valueOf("셀 상태")).toBe("관측값, 결측");
    expect(valueOf("가용 구간")).toBe("2000-01-04 → 2026-08-31");
  });

  // N-111 검토 경 2: 값이 한 번도 없는 필드(채움 0%)는 시작일 대신 자료가 아직 없다고 보인다.
  it("says a field with no value yet has no data instead of a start date", () => {
    const field = {
      ...EQUITY_CATALOG.fields[0],
      coverage: { ...EQUITY_CATALOG.fields[0].coverage, estimated_coverage_pct: 0 },
    };
    render(
      <ContractInspector
        source={source({
          equityCatalog: { ...EQUITY_CATALOG, fields: [field] },
        })}
        selectedPointer="/factors/0/graph/nodes/0/field_id"
        tree={TREE}
        stale={false}
      />,
    );
    expect(
      screen.getByText("가용 구간", { selector: "dt" }).nextElementSibling
        ?.textContent,
    ).toBe("자료가 아직 없습니다");
  });
  it("keeps ledger percent metadata distinct from fractional ratios", () => {
    const tree = structuredClone(TREE);
    tree.factors[0].graph.nodes[0].field_id = "flow.foreign_ownership";
    const field = {
      ...EQUITY_CATALOG.fields[0],
      field_id: "flow.foreign_ownership",
      label: "외국인 보유비중",
      unit: "pct",
      value_type: "ratio" as const,
      description: "52.79는 52.79%이며 비율로 쓰려면 100으로 나눕니다.",
      recommended_lag_sessions: 1,
    };
    render(
      <ContractInspector
        source={source({
          equityCatalog: { ...EQUITY_CATALOG, fields: [field] },
        })}
        selectedPointer="/factors/0/graph/nodes/0/field_id"
        tree={tree}
        stale={false}
      />,
    );
    expect(
      screen.getByText("단위", { selector: "dt" }).nextElementSibling
        ?.textContent,
    ).toBe("pct");
    expect(screen.getByText(field.description)).toBeInTheDocument();
  });
});
