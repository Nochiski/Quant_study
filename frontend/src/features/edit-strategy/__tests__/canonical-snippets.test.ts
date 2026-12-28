import { describe, expect, it } from "vitest";

import type { FactorDefinition } from "../../../shared/api";
import { readBackendFixture } from "../../../shared/testing/backend-fixtures";
import {
  buildCanonicalSnippetCatalog,
  planSnippetEdit,
  type CanonicalSnippet,
} from "../model/canonical-snippets";
import type { JsonSchema } from "../model/schema-navigator";

const SCHEMA = JSON.parse(
  readBackendFixture("strategy_documents/runtime-schema.json"),
) as JsonSchema;

const FACTOR: FactorDefinition = {
  availability: "implemented",
  category: "price",
  default_graph: {
    nodes: [{ kind: "field", node_id: "px", field_id: "price.close" }],
    output_node_id: "px",
  },
  description: "Server factor",
  factor_id: "server.momentum",
  label: "Server momentum",
  minimum_history_sessions: 1,
  output_unit: "score",
  preference: "high",
  required_field_ids: ["price.close"],
};

const findSnippet = (
  snippets: readonly CanonicalSnippet[],
  id: string,
): CanonicalSnippet => {
  const snippet = snippets.find((candidate) => candidate.id === id);
  if (!snippet) throw new Error(`missing test snippet: ${id}`);
  return snippet;
};

const catalog = (
  schema: JsonSchema = SCHEMA,
  factors: readonly FactorDefinition[] = [FACTOR],
  status: "loading" | "ready" | "unavailable" = "ready",
): CanonicalSnippet[] =>
  buildCanonicalSnippetCatalog({ schema, factors, status });

describe("canonical StrategySpec snippets", () => {
  it("projects every area, defaults and factor graphs only from backend contracts", () => {
    const snippets = catalog();

    // schema 1.2: 섹션 스니펫은 스키마 루트의 object 섹션 전부를 스키마 순서로 싣고(`data`·
    // `execution` 은 실행 설정으로 떠났다, P2-03), 팩터 preset 은 "예시" 그룹이다(P3-01).
    const objectSections = Object.entries(
      SCHEMA.properties as Record<string, JsonSchema>,
    )
      .filter(([, property]) => {
        const ref = property.$ref;
        const target =
          typeof ref === "string"
            ? (SCHEMA.$defs as Record<string, JsonSchema>)[
                ref.replace("#/$defs/", "")
              ]
            : property;
        return target?.type === "object";
      })
      .map(([key]) => key);
    expect(objectSections).toEqual([
      "eligibility",
      "signal",
      "portfolio",
      "risk",
      "exit",
    ]);
    expect(
      snippets
        .filter((snippet) => snippet.category === "section")
        .map((snippet) => [snippet.id, snippet.descriptionKey]),
    ).toEqual(
      objectSections.map((key) => [
        `section:${key}`,
        `strategy.section.${key}`,
      ]),
    );
    expect(
      snippets
        .filter((snippet) => snippet.kind === "factor")
        .map((snippet) => snippet.category),
    ).toEqual(["example"]);
    // `normalization`은 schema 1.2의 결합 전 정규화다. 기본값이 `rank`라 스니펫도
    // 그 값을 그대로 materialize한다(P2-04).
    expect(findSnippet(snippets, "section:signal").value).toEqual({
      normalization: "rank",
      score_threshold: null,
      regime_field_id: null,
      regime_minimum: null,
    });
    expect(findSnippet(snippets, "section:risk").value).toMatchObject({
      max_name_weight: 0.1,
      sector_neutral: false,
    });
    expect(findSnippet(snippets, "factor:server.momentum").value).toEqual({
      factor_id: "server.momentum",
      label: "Server momentum",
      direction: "high",
      weight: 1,
      graph: FACTOR.default_graph,
    });
  });

  it("fails closed when two root arrays both carry authoring markers", () => {
    // P2-01 리뷰 P2-004: 순서가 유일한 tie-break가 되지 않도록 모호하면 팩터 스니펫을 내지 않는다.
    const ambiguous = structuredClone(SCHEMA);
    const root = ambiguous.properties as Record<string, JsonSchema>;
    root.alternates = root.factors;
    expect(
      catalog(ambiguous).some((snippet) => snippet.kind === "factor"),
    ).toBe(false);
    expect(catalog().some((snippet) => snippet.kind === "factor")).toBe(true);
  });

  it("fails closed for catalog-only, adapter-unavailable, missing graph and incomplete authoring metadata", () => {
    const unavailable = [
      { ...FACTOR, availability: "catalog_only" as const },
      // 연결된 어댑터가 기본 graph 의 필드를 주지 않는 구현 팩터(#370) — 넣자마자 compile 이 막는다.
      { ...FACTOR, availability: "unavailable" as const },
      { ...FACTOR, factor_id: "missing-graph", default_graph: null },
    ];
    expect(
      catalog(SCHEMA, unavailable).filter(
        (snippet) => snippet.kind === "factor",
      ),
    ).toEqual([]);

    const broken = structuredClone(SCHEMA);
    const defs = broken.$defs as Record<string, JsonSchema>;
    const properties = defs.FactorSignal.properties as Record<
      string,
      JsonSchema
    >;
    delete properties.weight["x-authoring-default"];
    expect(catalog(broken).some((snippet) => snippet.kind === "factor")).toBe(
      false,
    );
  });

  it("skips a recursive schema branch instead of crashing catalog projection", () => {
    const recursive: JsonSchema = {
      type: "object",
      properties: { risk: { $ref: "#/$defs/Loop" } },
      $defs: {
        Loop: {
          type: "object",
          properties: { self: { $ref: "#/$defs/Loop" } },
          required: ["self"],
        },
      },
    };
    expect(catalog(recursive)).toEqual([]);
    expect(catalog(SCHEMA, [FACTOR], "loading")).toEqual([]);
  });

  it("replaces a partial root key and validates the complete next YAML document", () => {
    const snippet = findSnippet(catalog(), "section:signal");
    const source = 'schema_version: "1.1"\nsig';
    const result = planSnippetEdit(
      source,
      "yaml",
      { from: source.length, to: source.length },
      snippet,
    );

    expect(result.status).toBe("ok");
    if (result.status !== "ok") return;
    expect(result.edit.nextSource).toBe(
      'schema_version: "1.1"\nsignal:\n  normalization: rank\n  score_threshold: null\n  regime_field_id: null\n  regime_minimum: null',
    );
    expect(result.edit).toMatchObject({
      from: source.length - 3,
      to: source.length,
    });
  });

  it("rejects a duplicate catalog factor without becoming a semantic validator", () => {
    const snippet = findSnippet(catalog(), "factor:server.momentum");
    const source = "factors:\n  - factor_id: server.momentum\n  ";
    expect(
      planSnippetEdit(
        source,
        "yaml",
        { from: source.length, to: source.length },
        snippet,
      ),
    ).toEqual({ status: "error", reason: "duplicate" });
  });

  it.each([
    ['schema_version: "1.1"\r\nsig\r\nrisk: {}\r\n', "\r\nrisk: {}\r\n"],
    ['schema_version: "1.1"\r\nsig', ""],
    ['schema_version: "1.1"\r\nsig\r\n\r\nrisk: {}', "\r\n\r\nrisk: {}"],
  ])("preserves CRLF at a partial-key boundary", (source, suffix) => {
    const snippet = findSnippet(catalog(), "section:signal");
    const cursor = source.indexOf("sig") + 3;
    const result = planSnippetEdit(
      source,
      "yaml",
      { from: cursor, to: cursor },
      snippet,
    );
    expect(result.status).toBe("ok");
    if (result.status !== "ok") return;
    expect(result.edit.nextSource.endsWith(suffix)).toBe(true);
    expect(result.edit.nextSource.replaceAll("\r\n", "")).not.toContain("\n");
  });

  it.each([
    [
      "# 첫 키 설명\nsig\nrisk: {}\n",
      "# 첫 키 설명\nsignal:\n  normalization: rank\n  score_threshold: null\n  regime_field_id: null\n  regime_minimum: null\nrisk: {}\n",
    ],
    [
      "risk:\n  a: 1\n# 주석\nsig\nportfolio: {}\n",
      "risk:\n  a: 1\n# 주석\nsignal:\n  normalization: rank\n  score_threshold: null\n  regime_field_id: null\n  regime_minimum: null\nportfolio: {}\n",
    ],
    [
      "\nsig\nrisk: {}\n",
      "\nsignal:\n  normalization: rank\n  score_threshold: null\n  regime_field_id: null\n  regime_minimum: null\nrisk: {}\n",
    ],
    [
      "# c\r\nsig\r\nrisk: {}\r\n",
      "# c\r\nsignal:\r\n  normalization: rank\r\n  score_threshold: null\r\n  regime_field_id: null\r\n  regime_minimum: null\r\nrisk: {}\r\n",
    ],
  ])(
    "keeps the snippet on the cursor line below leading comments and blank lines (review P1-1)",
    (source, expected) => {
      const snippet = findSnippet(catalog(), "section:signal");
      const cursor = source.indexOf("sig") + 3;
      const result = planSnippetEdit(
        source,
        "yaml",
        { from: cursor, to: cursor },
        snippet,
      );
      expect(result.status).toBe("ok");
      if (result.status !== "ok") return;
      expect(result.edit.nextSource).toBe(expected);
      // 교체 범위는 부분 키 `sig`부터 그 줄 끝까지다(머리말은 범위 밖).
      expect(result.edit.from).toBe(cursor - 3);
    },
  );

  it("inserts a factor item on the cursor line, below the comment that describes the next item", () => {
    const snippet = findSnippet(catalog(), "factor:server.momentum");
    const source =
      "factors:\n  # 첫 팩터 설명\n  \n  - factor_id: other\n    label: o\n    direction: high\n    graph: {}\n";
    const cursor = source.indexOf("  \n  - factor_id") + 2;
    const result = planSnippetEdit(
      source,
      "yaml",
      { from: cursor, to: cursor },
      snippet,
    );
    expect(result.status).toBe("ok");
    if (result.status !== "ok") return;
    expect(
      result.edit.nextSource.startsWith(
        "factors:\n  # 첫 팩터 설명\n  - factor_id: server.momentum\n",
      ),
    ).toBe(true);
    expect(
      result.edit.nextSource.endsWith(
        "\n  - factor_id: other\n    label: o\n    direction: high\n    graph: {}\n",
      ),
    ).toBe(true);
  });

  it("inserts a catalog factor as an indented array item at the cursor", () => {
    const snippet = findSnippet(catalog(), "factor:server.momentum");
    const source = 'schema_version: "1.1"\nfactors:\n  ';
    const result = planSnippetEdit(
      source,
      "yaml",
      { from: source.length, to: source.length },
      snippet,
    );

    expect(result.status).toBe("ok");
    if (result.status !== "ok") return;
    expect(result.edit.insert).toContain("- factor_id: server.momentum");
    expect(result.edit.insert).toContain(
      "    graph:\n      nodes:\n        - kind: field",
    );
    expect(result.edit.nextSource).toContain(
      "factors:\n  - factor_id: server.momentum",
    );
  });

  it("fails without mutation for duplicate, selected, JSON and unsafe cursor contexts", () => {
    const snippet = findSnippet(catalog(), "section:risk");
    const duplicate = "risk:\n  max_name_weight: 0.2\n";
    expect(
      planSnippetEdit(
        duplicate,
        "yaml",
        { from: duplicate.length, to: duplicate.length },
        snippet,
      ),
    ).toEqual({ status: "error", reason: "duplicate" });
    expect(planSnippetEdit("", "yaml", { from: 0, to: 1 }, snippet)).toEqual({
      status: "error",
      reason: "selection",
    });
    expect(planSnippetEdit("", "yaml", { from: 1, to: 1 }, snippet)).toEqual({
      status: "error",
      reason: "selection",
    });
    expect(planSnippetEdit("", "yaml", { from: -1, to: -1 }, snippet)).toEqual({
      status: "error",
      reason: "selection",
    });
    expect(planSnippetEdit("{}", "json", { from: 0, to: 0 }, snippet)).toEqual({
      status: "error",
      reason: "yaml-only",
    });
    const value = "title: here";
    expect(
      planSnippetEdit(
        value,
        "yaml",
        { from: value.length, to: value.length },
        snippet,
      ),
    ).toEqual({ status: "error", reason: "cursor-context" });
  });
});
