import { describe, expect, it } from "vitest";

import type { StrategySpec, StrategyTraceResponse } from "../../../shared/api";
import { readBackendFixture } from "../../../shared/testing/backend-fixtures";
import {
  parseSecurityIds,
  parseStartingHoldings,
  prepareStrategyTrace,
  responseMatchesStrategyTrace,
  type StrategyDebuggerContext,
} from "../model/strategy-trace";
import { projectLinkedTraceRows } from "../model/linked-trace";
import { projectTargetTapeRows } from "../model/target-tape";

const SPEC = JSON.parse(
  readBackendFixture("strategy_documents/quality_momentum.legacy.json"),
) as StrategySpec;

const context = (): StrategyDebuggerContext => ({
  documentEpoch: 4,
  sourceVersion: 9,
  strategySource: {
    kind: "inline_draft",
    spec: SPEC,
    source_hash: "source-hash",
  },
  specHash: "spec-hash",
  expectedSnapshotId: "snapshot-v1",
  expectedRegistryVersion: "registry-v1",
  environment: {
    start: "2021-01-01",
    end: "2026-09-01",
    universe_id: "krx.common-stock",
  },
  factors: [
    {
      factorId: "momentum",
      label: "Momentum",
      pointer: "/factors/0/graph",
      outputNodeId: "ranked",
      expectedPlanHash: "plan-hash",
      nodes: [
        {
          nodeId: "ranked",
          operation: "cross_sectional.rank",
          pointer: "/factors/0/graph/nodes/2",
        },
      ],
    },
  ],
});

const response = (): StrategyTraceResponse => ({
  factor_preview: {
    valid_count: 0,
    missing_count: 0,
    missing: "drop",
    top: [],
  },
  spec_hash: "spec-hash",
  snapshot_id: "snapshot-v1",
  registry_version: "registry-v1",
  plan_hash: "plan-hash",
  factor_id: "momentum",
  as_of: "2026-08-31",
  provenance: {
    kind: "inline_draft",
    schema_version: "1.1",
    spec_hash: "spec-hash",
    source_hash: "source-hash",
    strategy_id: null,
    revision: null,
  },
  raw: [],
  raw_truncated: false,
  warnings: [],
  trace: {
    rows: [
      {
        node_id: "ranked",
        operation: "cross_sectional.rank",
        as_of: "2026-08-31",
        security_id: "sec-a",
        value: 0,
        status: "ok",
        inputs: [],
      },
    ],
    offset: 0,
    limit: 1,
    returned: 1,
    has_more: false,
  },
  target: {
    signal_as_of: "2026-08-31",
    execution_on: "2026-09-01",
    candidates: [
      {
        as_of: "2026-08-31",
        security_id: "sec-a",
        sector_id: null,
        eligible: true,
        composite_score: 0,
        rank: 1,
        selected: true,
        side: "long",
        exclusion_reasons: [],
        target_weight: 0,
      },
    ],
    targets: [],
    construction: [
      {
        as_of: "2026-08-31",
        security_id: "sec-a",
        factor_contributions: [
          {
            factor_id: "momentum",
            value: 0,
            configured_weight: 1,
            direction: "high",
            weighted_value: 0,
            normalized_contribution: 0,
            status: "ok",
          },
        ],
        composite_score: 0,
        rank: 1,
        eligible: true,
        selected: true,
        side: "long",
        unconstrained_target_weight: 0,
        constrained_target_weight: 0,
        previous_weight: null,
        estimated_order_delta: null,
        constraint_effect: "unchanged",
        exclusion_reasons: [],
      },
    ],
  },
});

describe("strategy trace request contract", () => {
  it("선택값을 모든 추적 요청에 그대로 보내고 값·출처 실행별 캐시를 나눈다", () => {
    const selection = { asOf: "2026-08-31", security: "sec-a", factorId: "momentum", nodeId: "ranked" };
    const original = context();
    original.parameterValues = { scale: 0, enabled: false };
    original.parameterSourceRunId = "run-a";
    const first = prepareStrategyTrace(original, selection);
    const changed = prepareStrategyTrace({ ...original, parameterValues: { scale: 1, enabled: false } }, selection);
    const otherRun = prepareStrategyTrace({ ...original, parameterSourceRunId: "run-b" }, selection);
    if (first.kind !== "ready" || changed.kind !== "ready" || otherRun.kind !== "ready") throw new Error("추적 준비 실패");
    for (const request of [...first.linkedRequests, first.selectedRequest]) expect(request.parameter_values).toEqual({ scale: 0, enabled: false });
    expect(first.ownerKey).not.toBe(changed.ownerKey);
    expect(first.ownerKey).not.toBe(otherRun.ownerKey);
    expect(first.expected.planHash).toBe(changed.expected.planHash);
    const valid = { ...response(), parameter_values: { scale: 0, enabled: false, extra_default: 3 } };
    expect(responseMatchesStrategyTrace(first, valid)).toBe(true);
    expect(responseMatchesStrategyTrace(first, { ...valid, parameter_values: { scale: 1, enabled: false } })).toBe(false);
    expect(responseMatchesStrategyTrace(first, response())).toBe(false);
  });
  it("normalizes security IDs and builds bounded linked plus selected-node requests", () => {
    expect(parseSecurityIds(" sec-b,sec-a  sec-b\nsec-c ")).toEqual([
      "sec-b",
      "sec-a",
      "sec-c",
    ]);
    const expanded = context();
    expanded.factors[0]!.nodes.unshift({
      nodeId: "close",
      operation: "field",
      pointer: "/factors/0/graph/nodes/0",
    });
    const prepared = prepareStrategyTrace(expanded, {
      asOf: "2026-08-31",
      security: "sec-b, sec-a, sec-b",
      factorId: "momentum",
      nodeId: "ranked",
    });
    expect(prepared).toMatchObject({
      kind: "ready",
      request: {
        as_of: "2026-08-31",
        security_ids: ["sec-b", "sec-a"],
        factor_id: "momentum",
        node_ids: ["close", "ranked"],
        include_raw: true,
        offset: 0,
        limit: 4,
      },
      selectedRequest: {
        node_ids: ["ranked"],
        include_raw: false,
        limit: 2,
      },
    });
  });

  it("sends the run settings with every linked and selected request", () => {
    // 실행 설정이 없는 trace 는 backend 가 `run_environment.required` 로 거절한다(P3-02).
    const prepared = prepareStrategyTrace(context(), {
      asOf: "2026-08-31",
      security: "sec-a",
      factorId: "momentum",
      nodeId: "ranked",
    });

    expect(prepared.kind).toBe("ready");
    if (prepared.kind !== "ready") return;
    const environment = context().environment;
    for (const request of [
      ...prepared.linkedRequests,
      prepared.selectedRequest,
    ])
      expect(request.environment).toEqual(environment);
    expect(prepared.expected).toMatchObject({
      start: environment.start,
      end: environment.end,
    });
  });

  it("chunks more than 100 reachable nodes below the server cap", () => {
    const expanded = context();
    expanded.factors[0]!.nodes = Array.from({ length: 101 }, (_, index) => ({
      nodeId: `n${index}`,
      operation: `op.${index}`,
      pointer: `/factors/0/graph/nodes/${index}`,
    }));
    expanded.factors[0]!.outputNodeId = "n100";

    const prepared = prepareStrategyTrace(expanded, {
      asOf: "2026-08-31",
      security: "sec-a",
      factorId: "momentum",
      nodeId: "n100",
    });

    expect(prepared.kind).toBe("ready");
    if (prepared.kind !== "ready") return;
    expect(
      prepared.linkedRequests.map((item) => item.node_ids?.length),
    ).toEqual([64, 37]);
    expect(prepared.linkedRequests.map((item) => item.limit)).toEqual([64, 37]);
    expect(prepared.selectedRequest.node_ids).toEqual(["n100"]);
  });

  it("omits an empty as-of so the backend schedule owns the default", () => {
    const prepared = prepareStrategyTrace(context(), {
      asOf: "",
      security: "sec-a",
      factorId: "momentum",
      nodeId: "ranked",
    });
    expect(prepared.kind).toBe("ready");
    if (prepared.kind !== "ready") return;
    expect(prepared.request).not.toHaveProperty("as_of");
    expect(responseMatchesStrategyTrace(prepared, response())).toBe(true);
    expect(
      responseMatchesStrategyTrace(prepared, { ...response(), target: null }),
    ).toBe(false);
  });

  it("distinguishes source-owned, flat and explicit opening books", () => {
    expect(parseStartingHoldings(" ")).toEqual({ kind: "source" });
    expect(parseStartingHoldings("flat")).toEqual({
      kind: "explicit",
      holdings: [],
    });
    expect(parseStartingHoldings("sec-a=0.2, sec-b=-1e-1")).toEqual({
      kind: "explicit",
      holdings: [
        { security_id: "sec-a", weight: 0.2 },
        { security_id: "sec-b", weight: -0.1 },
      ],
    });
    expect(parseStartingHoldings("sec-a=0.2 sec-a=0.3")).toEqual({
      kind: "invalid",
    });
    const flat = prepareStrategyTrace(context(), {
      asOf: "2026-08-31",
      security: "sec-a",
      factorId: "momentum",
      nodeId: "ranked",
      startingHoldings: "flat",
    });
    expect(flat).toMatchObject({
      kind: "ready",
      request: { starting_holdings: [] },
    });
  });

  it("uses execution-source identity even when document and fingerprint identity stay unchanged", () => {
    const selection = {
      asOf: "2026-08-31",
      security: "sec-a",
      factorId: "momentum",
      nodeId: "ranked",
    };
    const inline = prepareStrategyTrace(context(), selection);
    const savedContext = context();
    savedContext.strategySource = {
      kind: "saved_revision",
      strategy_id: "strategy-1",
      revision: 3,
      expected_spec_hash: savedContext.specHash,
    };
    const saved = prepareStrategyTrace(savedContext, selection);

    expect(inline.kind).toBe("ready");
    expect(saved.kind).toBe("ready");
    if (inline.kind !== "ready" || saved.kind !== "ready") return;
    expect(saved.ownerKey).not.toBe(inline.ownerKey);
  });

  // #351: 키가 실행 설정을 빼면 설정만 바꾼 추적이 옛 캐시 칸을 읽어 옛 결과가 새 설정의 성공으로 보인다.
  it.each([
    ["universe", { universe_id: "krx.kospi200" }],
    ["period", { end: "2026-08-31" }],
    ["cost", { fee_bps: 25 }],
    ["execution", { participation_rate: 0.05 }],
  ] as const)(
    "gives a request whose run settings differ only in %s its own owner",
    (_setting, change) => {
      const selection = {
        asOf: "2026-08-31",
        security: "sec-a",
        factorId: "momentum",
        nodeId: "ranked",
      };
      const changedContext = context();
      changedContext.environment = { ...changedContext.environment, ...change };
      const before = prepareStrategyTrace(context(), selection);
      const after = prepareStrategyTrace(changedContext, selection);

      expect(before.kind).toBe("ready");
      expect(after.kind).toBe("ready");
      if (before.kind !== "ready" || after.kind !== "ready") return;
      expect(after.request.environment).toEqual(changedContext.environment);
      expect(after.ownerKey).not.toBe(before.ownerKey);
      expect(prepareStrategyTrace(context(), selection)).toMatchObject({
        ownerKey: before.ownerKey,
      });
    },
  );

  it.each([
    [
      "date",
      {
        asOf: "2026-02-31",
        security: "sec-a",
        factorId: "momentum",
        nodeId: "ranked",
      },
    ],
    [
      "security",
      {
        asOf: "2026-08-31",
        security: "",
        factorId: "momentum",
        nodeId: "ranked",
      },
    ],
    [
      "factor",
      {
        asOf: "2026-08-31",
        security: "sec-a",
        factorId: "unknown",
        nodeId: "ranked",
      },
    ],
    [
      "node",
      {
        asOf: "2026-08-31",
        security: "sec-a",
        factorId: "momentum",
        nodeId: "unknown",
      },
    ],
  ] as const)(
    "blocks an invalid %s selection before HTTP",
    (reason, selection) => {
      expect(prepareStrategyTrace(context(), selection)).toEqual({
        kind: "blocked",
        reason,
      });
    },
  );

  it("accepts only the exact source, request and four backend fingerprints", () => {
    const prepared = prepareStrategyTrace(context(), {
      asOf: "2026-08-31",
      security: "sec-a",
      factorId: "momentum",
      nodeId: "ranked",
    });
    expect(prepared.kind).toBe("ready");
    if (prepared.kind !== "ready") return;
    expect(responseMatchesStrategyTrace(prepared, response())).toBe(true);
    for (const mismatch of [
      { spec_hash: "other" },
      { snapshot_id: "other" },
      { registry_version: "other" },
      { plan_hash: "other" },
      { factor_id: "other" },
      { as_of: "2026-08-30" },
      { trace: { ...response().trace, offset: 1 } },
      { trace: { ...response().trace, returned: 2 } },
      {
        provenance: { ...response().provenance, source_hash: "other" },
      },
      {
        target: {
          ...response().target!,
          candidates: [
            { ...response().target!.candidates[0]!, as_of: "2026-08-30" },
          ],
        },
      },
      {
        target: {
          ...response().target!,
          execution_on: "2026-09-02",
        },
      },
      {
        raw: [
          {
            as_of: "2026-08-31",
            security_id: "other",
            field_id: "price.close",
            value: 1,
            available_date: "2026-08-31",
            kind: "observed" as const,
          },
        ],
      },
      {
        target: {
          ...response().target!,
          construction: [
            {
              ...response().target!.construction[0]!,
              security_id: "other",
            },
          ],
        },
      },
      {
        target: {
          ...response().target!,
          construction: [
            {
              ...response().target!.construction[0]!,
              composite_score: 0.5,
            },
          ],
        },
      },
      {
        target: {
          ...response().target!,
          candidates: [],
          construction: [],
        },
      },
    ]) {
      expect(
        responseMatchesStrategyTrace(prepared, { ...response(), ...mismatch }),
      ).toBe(false);
    }
  });

  it("accepts a kept holding whose score and rank are unavailable in the frame", () => {
    const prepared = prepareStrategyTrace(context(), {
      asOf: "2026-08-31",
      security: "sec-a",
      factorId: "momentum",
      nodeId: "ranked",
    });
    expect(prepared.kind).toBe("ready");
    if (prepared.kind !== "ready") return;
    const base = response();
    const unranked = { eligible: false, composite_score: null, rank: null };
    const held = {
      ...base,
      target: {
        ...base.target!,
        candidates: [
          { ...base.target!.candidates[0]!, ...unranked, target_weight: 0.5 },
        ],
        construction: [
          {
            ...base.target!.construction[0]!,
            ...unranked,
            unconstrained_target_weight: 0.5,
            constrained_target_weight: 0.5,
          },
        ],
        targets: [
          {
            security_id: "sec-a",
            weight: 0.5,
            composite_score: null,
            rank: null,
            side: "long" as const,
          },
        ],
      },
    };

    expect(
      responseMatchesStrategyTrace(prepared, held),
      "청산 규칙이 있는 전략의 보유 종목은 진입 조건이 풀려도 선정으로 남는다",
    ).toBe(true);
    expect(
      responseMatchesStrategyTrace(prepared, {
        ...held,
        target: {
          ...held.target,
          targets: [{ ...held.target.targets[0]!, rank: 0 }],
        },
      }),
      "목표에만 순위 0 을 지어내면 감사 값(null)과 달라 응답을 버린다",
    ).toBe(false);
  });

  it("keeps numeric zero distinct from unavailable values in the TargetTape projection", () => {
    expect(
      projectTargetTapeRows(response(), ["sec-a", "sec-missing"], "ranked"),
    ).toEqual([
      {
        securityId: "sec-a",
        score: 0,
        rank: 1,
        selected: true,
        exclusionReasons: [],
        targetWeight: 0,
        nodeValue: 0,
        nodeStatus: "ok",
      },
      {
        securityId: "sec-missing",
        score: null,
        rank: null,
        selected: null,
        exclusionReasons: [],
        targetWeight: null,
        nodeValue: null,
        nodeStatus: null,
      },
    ]);
  });

  it("joins the linked trace by server identities without recalculating values", () => {
    const payload = response();
    payload.raw = [
      {
        as_of: "2026-08-31",
        security_id: "sec-a",
        field_id: "flow.foreign_net_buy",
        value: 0,
        available_date: "2026-08-31",
        kind: "source_omitted_zero",
      },
    ];

    expect(projectLinkedTraceRows(payload, ["sec-a"])).toEqual([
      {
        securityId: "sec-a",
        raw: payload.raw,
        nodes: payload.trace.rows,
        construction: payload.target!.construction[0],
      },
    ]);
  });
});

it("summary requests keep the selected factor in request and cache identity", () => {
  const current = context();
  current.factors.push({
    ...current.factors[0]!,
    factorId: "other",
    expectedPlanHash: "other-plan",
  });
  const selection = {
    summaryOnly: true,
    asOf: "",
    security: "",
    nodeId: "",
    factorId: "other",
  };
  const selected = prepareStrategyTrace(current, selection);
  expect(selected.kind).toBe("ready");
  if (selected.kind !== "ready") return;
  expect(selected.request.factor_id).toBe("other");
  const first = prepareStrategyTrace(current, {
    ...selection,
    factorId: "momentum",
  });
  expect(first.kind === "ready" && first.ownerKey).not.toBe(selected.ownerKey);
  expect(
    prepareStrategyTrace(current, { ...selection, factorId: "removed" }),
  ).toEqual({ kind: "blocked", reason: "factor" });
});
