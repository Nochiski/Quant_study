"""게이트 EG0~EG9·EG13 의 일반형 (EQUITY_GATES v1.0 §1·§6·§7).

폐기형(FAIL = 버전 폐기): EG0·EG1·EG2·EG3·EG4·EG5·EG6·EG8·EG9·EG13. 행 격리형: EG7.
실행 조건이 안 되는 게이트는 SKIP(사유)으로 남는다. 다만 (게이트, 사유, 표) 가 허용표
(`stage/skip_allow.py`, K1-7a)에 없으면 `run_all` 이 FAIL 로 센다 — 'SKIP = 통과' 가 아니다.
결과 타입은 원장 의존이 없는 `stage.gates` 의 것을 그대로 쓴다.

실행 순서는 GATES §7-1 이 고정한다: EG0 → EG7 → EG1 → EG2 → EG13 → EG3 → (테이블 특화) → EG4 → EG5.
**앞 게이트가 FAIL 하면 뒤는 실행하지 않고 `skip(upstream_failed)`** — 조인층은 EG0 실패
상태에서 EG1 을 돌리면 오해를 부르는 숫자가 나온다.

테이블 특화 술어(EG3 나머지·EG6·EG8·EG9·EG10~)는 `EquityTable.extra_gates` 훅으로 붙인다.
훅은 `(ctx) -> GateResult` 이고, 이름은 `fn.gate_name` 속성(없으면 `fn.__name__`)에서 읽는다.
"""
from __future__ import annotations

import json
import statistics
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
from stage import skip_allow
from stage import snapshot as stage_snapshot
from stage.gates import GateResult, GateStatus
from stage.manifest import BuildRecord

from . import inputs as inputs_mod
from .baseline import Baseline
from .model import PRICE_BASIS_KRX, RULES_VERSION, EquityTable

DEFAULT_THRESHOLDS: dict[str, float] = {
    "EG7": 0.001,     # 격리 비율 상한 — stage DEFAULT_THRESHOLDS["G7"] 초기값 계승 (GATES §1 EG7)
}

# GATES §0-2 의 폐쇄 어휘 + 프레임이 쓰는 것(upstream_failed·no_previous_build·inputs_changed)
# + 카탈로그 단계 EG5c 의 no_previous_snapshot(직전 `_asof/` 표본 없음, S06).
SKIP_REASONS: tuple[str, ...] = (
    "no_baseline", "no_fixtures", "no_cross_source", "no_multi_version", "declaration_table",
    "not_grid", "no_coverage", "not_built", "dimension_table", "upstream_failed",
    "no_previous_build", "inputs_changed", "no_previous_snapshot", "rules_changed",
)


class SkipGate(Exception):
    """게이트 안에서만 도는 내부 예외 — 상수 미등재 등 '판정 불가' 를 SKIP 으로 나른다."""

    def __init__(self, reason: str, metrics: dict[str, object] | None = None) -> None:
        if reason not in SKIP_REASONS:
            raise ValueError(f"skip reason outside vocabulary: got={reason!r} "
                             f"allowed={list(SKIP_REASONS)}")
        super().__init__(reason)
        self.reason = reason
        self.metrics: dict[str, object] = metrics or {}


@dataclass
class EquityGateContext:
    """게이트가 보는 전부. 산출은 tmp parquet 뷰, 입력은 `_pinned/` 뷰다."""

    con: duckdb.DuckDBPyConnection
    rule: EquityTable
    out_view: str                                 # 채택 행 (tmp parquet 기준)
    reject_view: str | None                       # 격리 행. 없으면 None
    pinned: dict[str, inputs_mod.PinnedBuild]     # stage 테이블 → 고정 입력
    n_out: int
    n_reject: int
    reject_by_reason: dict[str, int]
    inputs: dict[str, str]                        # BuildRecord.inputs 와 같은 dict
    partition_hashes: dict[str, str]              # 파티션 라벨 → content_hash (이번 빌드)
    baseline: Baseline
    previous: BuildRecord | None = None           # 직전 커밋 빌드 (EG5a)
    fixtures: list[dict[str, object]] | None = None
    thresholds: dict[str, float] = field(default_factory=dict)


def _one(con: duckdb.DuckDBPyConnection, sql: str) -> tuple[object, ...]:
    row = con.execute(sql).fetchone()
    if row is None:
        raise RuntimeError(f"gate query returned no row: {sql[:200]}")
    return row


def _count(con: duckdb.DuckDBPyConnection, sql: str) -> int:
    return int(str(_one(con, sql)[0]))


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def require_const(ctx: EquityGateContext, metric: str,
                  metrics: dict[str, object] | None = None) -> float:
    """baseline 상수. 미등재면 SkipGate('no_baseline') — 코드에 숫자를 못 쓰게 하는 지점이다."""
    v = ctx.baseline.get(ctx.rule.name, metric)
    if v is None:
        raise SkipGate("no_baseline", {"missing_metric": f"{ctx.rule.name}.{metric}",
                                       **(metrics or {})})
    return float(str(v))


def require_const_date(ctx: EquityGateContext, metric: str,
                       metrics: dict[str, object] | None = None) -> str:
    """날짜 상수(ISO 문자열). 미등재면 `require_const` 와 같은 규약으로 SkipGate('no_baseline')."""
    v = ctx.baseline.get(ctx.rule.name, metric)
    if v is None:
        raise SkipGate("no_baseline", {"missing_metric": f"{ctx.rule.name}.{metric}",
                                       **(metrics or {})})
    return str(v)


def threshold(ctx: EquityGateContext, gate: str) -> float:
    """격리 비율 임계. baseline `threshold_<gate>` → CLI override → 코드 기본값 순."""
    v = ctx.baseline.get(ctx.rule.name, f"threshold_{gate}")
    if gate in ctx.thresholds:
        return float(ctx.thresholds[gate])
    if v is not None:
        return float(str(v))
    return DEFAULT_THRESHOLDS[gate]


def _actual_columns(ctx: EquityGateContext, view: str) -> list[str]:
    return [str(r[0]) for r in ctx.con.execute(f"DESCRIBE {_q(view)}").fetchall()]


def eg0_inputs(ctx: EquityGateContext) -> GateResult:
    """EG0 — 입력 고정(P01) · stage 선언 컬럼 실재(P02) · 입력 게이트 fail 0(P03)
    · 산출 스키마 양방향·순서 대조(P04) · 파티션 축 대조(P06)."""
    unpinned: list[str] = []
    for table, build_id in sorted(ctx.inputs.items()):
        pb = ctx.pinned.get(table)
        if pb is None or pb.build_id != build_id or not pb.root.exists():
            unpinned.append(table)
    missing_columns: list[str] = []
    for table in sorted(ctx.pinned):
        declared = list(ctx.rule.declared_columns(table))
        if declared:
            missing_columns += [f"{table}.{c}"
                                for c in inputs_mod.declared_columns_missing(
                                    ctx.con, table, declared)]
    input_gate_fail: list[str] = []
    for table, pb in sorted(ctx.pinned.items()):
        gates_meta = pb.meta.get("gates")
        if isinstance(gates_meta, list):
            for g in gates_meta:
                if isinstance(g, dict) and g.get("status") == "fail":
                    input_gate_fail.append(f"{table}.{g.get('name')}")
    actual = [c for c in _actual_columns(ctx, ctx.out_view) if c != "year"]
    declared_out = list(ctx.rule.columns)
    schema_mismatch = actual != declared_out
    has_year = "year" in _actual_columns(ctx, ctx.out_view)
    axis_ok = has_year == (ctx.rule.partition_class != "whole")
    metrics: dict[str, object] = {
        "unpinned": unpinned, "missing_columns": missing_columns,
        "input_gate_fail": input_gate_fail, "declared_columns": declared_out,
        "actual_columns": actual, "partition_class": ctx.rule.partition_class,
        "has_year_axis": has_year}
    bad = bool(unpinned or missing_columns or input_gate_fail or schema_mismatch or not axis_ok)
    if not bad:
        return GateResult("EG0", GateStatus.PASS, "입력 고정·선언 대조", metrics)
    why: list[str] = []
    if unpinned:
        why.append(f"unpinned inputs {unpinned}")
    if missing_columns:
        why.append(f"stage columns missing {missing_columns}")
    if input_gate_fail:
        why.append(f"input stage gate fail {input_gate_fail}")
    if schema_mismatch:
        why.append(f"out schema expected {declared_out} got {actual}")
    if not axis_ok:
        why.append(f"partition axis {ctx.rule.partition_class} but has_year={has_year}")
    return GateResult("EG0", GateStatus.FAIL, "; ".join(why), metrics)


def eg7_range(ctx: EquityGateContext) -> GateResult:
    """EG7 — 격리형. 위반 행은 이미 `_reject/<reason>/` 로 갔고 여기서는 비율만 본다(`waiting_reasons` 는 뺀다)."""
    thr = threshold(ctx, "EG7")
    n_waiting = sum(ctx.reject_by_reason.get(r, 0) for r in ctx.rule.waiting_reasons)
    n_bad = ctx.n_reject - n_waiting
    total = ctx.n_out + n_bad
    ratio = (n_bad / total) if total else 0.0
    metrics: dict[str, object] = {"n_reject": ctx.n_reject, "n_waiting": n_waiting, "n_out": ctx.n_out,
                                  "reject_ratio": ratio, "threshold": thr,
                                  "reject_by_reason": dict(ctx.reject_by_reason)}
    ok = ratio <= thr
    return GateResult("EG7", GateStatus.PASS if ok else GateStatus.FAIL,
                      "격리 비율 이내" if ok else
                      f"reject ratio {ratio:.6f} > threshold {thr} "
                      f"(n_reject={n_bad} n_out={ctx.n_out})", metrics)


def eg1_equation(ctx: EquityGateContext) -> GateResult:
    """EG1 — `count(out) = <선언 우변> − Σ n_reject`. 등식이 없는 테이블은 착수 금지(FAIL).

    선언표(`declaration_table=True`)만 예외 — 행수 등식이 정의되지 않으므로
    `skip(declaration_table)` (GATES §0-2). 행수는 metrics 에 남긴다.
    """
    if ctx.rule.declaration_table:
        return GateResult("EG1", GateStatus.SKIP, "declaration_table",
                          {"n_out": ctx.n_out, "n_reject": ctx.n_reject})
    if not ctx.rule.eg1_lhs_sql.strip() or not ctx.rule.eg1_rhs_sql.strip():
        return GateResult("EG1", GateStatus.FAIL,
                          f"등식 미선언 — 표에 등식이 없는 테이블은 착수 금지: "
                          f"table={ctx.rule.name}", {"lhs_sql": ctx.rule.eg1_lhs_sql,
                                                     "rhs_sql": ctx.rule.eg1_rhs_sql})
    lhs = int(str(_one(ctx.con, ctx.rule.eg1_lhs_sql)[0]))
    rhs = int(str(_one(ctx.con, ctx.rule.eg1_rhs_sql)[0]))
    expect = rhs - ctx.n_reject
    metrics: dict[str, object] = {"lhs": lhs, "rhs": rhs, "n_reject": ctx.n_reject,
                                  "expect": expect, "delta": lhs - expect,
                                  "lhs_sql": ctx.rule.eg1_lhs_sql,
                                  "rhs_sql": ctx.rule.eg1_rhs_sql}
    ok = lhs == expect
    return GateResult("EG1", GateStatus.PASS if ok else GateStatus.FAIL,
                      "격자 등식 성립" if ok else
                      f"row equation broken: lhs={lhs} expected={expect} "
                      f"(rhs={rhs} - reject={ctx.n_reject}) delta={lhs - expect}", metrics)


def eg2_pit(ctx: EquityGateContext) -> GateResult:
    """EG2 — available_date NOT NULL(P01) · ≥ 내용일(P02) · basis 어휘 폐쇄(P03)."""
    rule = ctx.rule
    if not rule.is_fact:
        return GateResult("EG2", GateStatus.SKIP, "dimension_table",
                          {"available_rule": rule.available_rule})
    absent = [c for c in ("available_date", "available_basis") if c not in rule.columns]
    if absent:
        return GateResult("EG2", GateStatus.FAIL,
                          f"팩트 테이블에 PIT 컬럼이 없다: table={rule.name} missing={absent}",
                          {"missing_columns": absent})
    v = ctx.out_view
    n_null = _count(ctx.con, f"SELECT count(*) FROM {_q(v)} WHERE available_date IS NULL "
                             "AND available_basis IS DISTINCT FROM 'unknown'")
    vocab = ", ".join(f"'{b}'" for b in rule.basis_vocab)
    n_vocab = _count(ctx.con, f"SELECT count(*) FROM {_q(v)} WHERE available_basis IS NULL "
                              f"OR available_basis NOT IN ({vocab})")
    n_early = 0
    if rule.content_date_column is not None:
        n_early = _count(ctx.con, f"SELECT count(*) FROM {_q(v)} WHERE available_date < "
                                  f"{_q(rule.content_date_column)}")
    metrics: dict[str, object] = {"n_available_null": n_null, "n_basis_outside_vocab": n_vocab,
                                  "n_available_before_content": n_early,
                                  "basis_vocab": list(rule.basis_vocab),
                                  "content_date_column": rule.content_date_column}
    ok = (n_null + n_vocab + n_early) == 0
    return GateResult("EG2", GateStatus.PASS if ok else GateStatus.FAIL,
                      "PIT 불변식 성립" if ok else
                      f"available_date NULL={n_null} basis_outside_vocab={n_vocab} "
                      f"available<content={n_early}", metrics)


def eg13_available_future(ctx: EquityGateContext) -> GateResult:
    """EG13 — 판의 모든 행 `available_date ≤ 입력 stage 스냅샷의 KST 날짜` (K1-3a · 컷오버 T-12).

    EG2 는 하한(`≥ 내용일`)만 본다. 판을 지은 원장 스냅샷보다 뒤의 공개일은 그 판이 알 수 없었던
    값이다 — 연도 오타·참조표 조인 오류로 튀면 어떤 as-of 에서도 안 보이는 조용한 결측이 되고,
    EG2 와 함께 내용일도 스냅샷 뒤에 있을 수 없게 묶는다.

    기준일 = 고정 입력의 전이 폐포(`inputs.input_snapshot_ids`)에 있는 stage 판들의 스냅샷 KST 날짜
    중 **가장 늦은 것**. 한 stage 표가 그날 폐기돼 전날 판에 머물러도 나머지 입력은 오늘 원장에서
    왔다 — 가장 이른 날짜로 자르면 정상 행을 미래로 버린다.
    기준일을 못 세우면(입력 없음·스냅샷 id 형식 밖·위쪽 고정본 소실) FAIL 이다 — 모호하면 통과로
    두지 않는다(P1). 공개일 NULL 은 EG2-P01 규약(basis='unknown' 일 때만 허용)이 판정하므로
    여기서는 세지 않고 `n_available_null` 로만 남긴다.
    """
    rule = ctx.rule
    if not rule.is_fact:
        return GateResult("EG13", GateStatus.SKIP, "dimension_table",
                          {"available_rule": rule.available_rule})
    if "available_date" not in rule.columns:
        return GateResult("EG13", GateStatus.FAIL,
                          f"팩트 테이블에 available_date 가 없다: table={rule.name}",
                          {"missing_columns": ["available_date"]})
    try:
        snaps = inputs_mod.input_snapshot_ids(ctx.pinned)
    except FileNotFoundError as e:
        return GateResult("EG13", GateStatus.FAIL,
                          f"input snapshot lineage unresolvable — 기준일 없음: {e}",
                          {"inputs": dict(ctx.inputs)})
    kst: dict[str, str] = {}
    unparsed: dict[str, str] = {}
    for key, sid in snaps.items():
        try:
            kst[key] = stage_snapshot.snapshot_kst_date(sid).isoformat()
        except ValueError:
            unparsed[key] = sid
    metrics: dict[str, object] = {"input_snapshot_ids": sorted(set(snaps.values())),
                                  "unparsed_snapshot_ids": unparsed}
    if not snaps:
        return GateResult("EG13", GateStatus.FAIL,
                          f"no stage input snapshot — 기준일 없음: table={rule.name} "
                          f"inputs={dict(ctx.inputs)}", metrics)
    if unparsed:
        return GateResult("EG13", GateStatus.FAIL,
                          f"snapshot id outside {stage_snapshot.SNAPSHOT_ID_FORMAT!r} — 기준일 "
                          f"없음: {unparsed}", metrics)
    ref = max(kst.values())
    row = _one(ctx.con, f"SELECT count(*) FILTER (WHERE available_date > DATE '{ref}'), "
                        "count(*) FILTER (WHERE available_date IS NULL), "
                        f"CAST(max(available_date) AS VARCHAR) FROM {_q(ctx.out_view)}")
    n_future, n_null = int(str(row[0])), int(str(row[1]))
    max_available = None if row[2] is None else str(row[2])
    metrics.update({"snapshot_kst_date": ref, "n_available_after_snapshot": n_future,
                    "n_available_null": n_null, "max_available_date": max_available})
    if n_future:
        return GateResult("EG13", GateStatus.FAIL,
                          f"n_available_after_snapshot={n_future} snapshot_kst_date={ref} "
                          f"max_available_date={max_available}", metrics)
    return GateResult("EG13", GateStatus.PASS, "공개일이 입력 스냅샷 KST 날짜 이하", metrics)


def eg3_keys(ctx: EquityGateContext) -> GateResult:
    """EG3 — PK 유일(P01) + 격리 사유 어휘 폐쇄. 테이블 특화 불변식은 extra_gates 로."""
    grain = ", ".join(_q(g) for g in ctx.rule.grain)
    n_dup = _count(ctx.con, f"SELECT count(*) FROM (SELECT {grain}, count(*) AS c "
                            f"FROM {_q(ctx.out_view)} GROUP BY {grain} HAVING c > 1)")
    undeclared = sorted(r for r in ctx.reject_by_reason if r not in ctx.rule.reject_reasons)
    metrics: dict[str, object] = {"n_duplicate_keys": n_dup, "grain": list(ctx.rule.grain),
                                 "undeclared_reject_reasons": undeclared,
                                 "declared_reject_reasons": list(ctx.rule.reject_reasons)}
    ok = n_dup == 0 and not undeclared
    why: list[str] = []
    if n_dup:
        why.append(f"duplicate key groups={n_dup} grain={list(ctx.rule.grain)}")
    if undeclared:
        why.append(f"reject_reason outside declared vocabulary: {undeclared} "
                   f"declared={list(ctx.rule.reject_reasons)}")
    return GateResult("EG3", GateStatus.PASS if ok else GateStatus.FAIL,
                      "키·어휘 불변식 성립" if ok else "; ".join(why), metrics)


_FIXTURE_KEYS = ("key", "column", "expect", "source")


def eg4_fixtures(ctx: EquityGateContext) -> GateResult:
    """EG4 — 골든 픽스처 전건 일치. **픽스처가 없으면 FAIL**(stage 는 SKIP 이었다).

    비교는 stage `g4_fixtures` 규약 그대로 양변을 VARCHAR 로 캐스팅한다.
    JSON `null` 은 SQL NULL 기대다.
    """
    if not ctx.fixtures:
        return GateResult("EG4", GateStatus.FAIL,
                          f"골든 픽스처 없음 — equity 는 픽스처 부재가 실패다: "
                          f"table={ctx.rule.name}", {"n_fixtures": 0, "n_mismatch": 0})
    n_mismatch = 0
    detail: list[str] = []
    for fx in ctx.fixtures:
        absent = [k for k in _FIXTURE_KEYS if k not in fx]
        if absent:
            raise ValueError(f"fixture entry missing keys: table={ctx.rule.name} "
                             f"missing={absent} entry={fx}")
        key = fx["key"]
        if not isinstance(key, dict):
            raise ValueError(f"fixture key must be a dict: table={ctx.rule.name} entry={fx}")
        where = " AND ".join(f"CAST({_q(str(k))} AS VARCHAR) = '{v}'" for k, v in key.items())
        col = str(fx["column"])
        row = ctx.con.execute(f"SELECT CAST({_q(col)} AS VARCHAR) FROM {_q(ctx.out_view)} "
                              f"WHERE {where}").fetchone()
        got = None if row is None else row[0]
        expect = fx["expect"]
        ok_one = (got is None and expect is None) or (
            got is not None and expect is not None and str(got) == str(expect))
        if not ok_one:
            n_mismatch += 1
            detail.append(f"{key}.{col}: expected {expect!r} got {got!r}")
    ok = n_mismatch == 0
    return GateResult("EG4", GateStatus.PASS if ok else GateStatus.FAIL,
                      "골든 픽스처 일치" if ok else "; ".join(detail[:10]),
                      {"n_fixtures": len(ctx.fixtures), "n_mismatch": n_mismatch})


def eg21_recent_grid(ctx: EquityGateContext) -> GateResult:
    """EG21 (09-19 감사 DEFECT-C06) — **최신 구간 행수 완결성**. 폐기형.

    일일 운영에서 EG5a 는 매 빌드가 새 stage 판을 고정하므로 **항상** `skip(inputs_changed)`
    이고, EG5c 의 as-of 표본은 과거 고정일(`asof_sample_dates`)로 굳어 있다. 그래서
    "어제 들어온 것이 반쯤 비었다" 를 보는 폐기형 검사가 `price_daily` 의 EG14 하나뿐이었다
    (09-19 실측: 29표 전부 EG5a skip · EG5c n_diff 0). 그 자리를 격자·관측 축 표에서 이 게이트가
    맡는다.

    술어 — 표 자신의 `content_date_column` 축에서 날짜를 최신순으로 늘어놓고:
      · 최신 `recent_grid_lag_sessions` 개는 **판정 밖**이다(원천이 아직 안 들어온 구간.
        신용잔고는 실입수 T+3 이라 3 — DEFECT-E01)
      · 그다음 `recent_grid_window` 개가 **판정 대상**
      · 그 뒤 `recent_grid_baseline_window` 개의 행수 **중앙값** × `recent_grid_row_ratio_min`
        미만인 판정 세션이 하나라도 있으면 FAIL
    중앙값을 쓰는 이유는 월말 스냅샷·휴장 전후 같은 한두 날의 튐에 흔들리지 않기 위해서다.

    `basis` 열이 있는 표는 확정(`krx`) 행만 센다 — 저녁 잠정 T 세션은 키움 커버가 구조적으로
    작아 같은 잣대를 대면 매일 저녁 폐기된다(EG14 가 같은 규약을 쓴다).

    상수가 없으면 `skip(no_baseline)`, 창을 채울 세션이 모자라면 `skip(no_coverage)` 다.
    """
    window = int(require_const(ctx, "recent_grid_window"))
    base_window = int(require_const(ctx, "recent_grid_baseline_window"))
    ratio_min = require_const(ctx, "recent_grid_row_ratio_min")
    lag = int(require_const(ctx, "recent_grid_lag_sessions"))
    col = ctx.rule.content_date_column
    if not col:
        raise SkipGate("not_grid", {"reason": "content_date_column 미선언"})
    v = _q(ctx.out_view)
    where = f"{_q(col)} IS NOT NULL"
    if "basis" in _actual_columns(ctx, ctx.out_view):
        where += f" AND basis = '{PRICE_BASIS_KRX}'"
    rows = ctx.con.execute(
        f"SELECT CAST({_q(col)} AS VARCHAR), count(*) FROM {v} WHERE {where} "
        f"GROUP BY 1 ORDER BY 1 DESC LIMIT {lag + window + base_window}").fetchall()
    sessions = [(str(r[0]), int(str(r[1]))) for r in rows]
    consts: dict[str, object] = {
        "recent_grid_window": window, "recent_grid_baseline_window": base_window,
        "recent_grid_row_ratio_min": ratio_min, "recent_grid_lag_sessions": lag,
        "date_column": col, "n_sessions_seen": len(sessions)}
    if len(sessions) < lag + window + base_window:
        raise SkipGate("no_coverage", consts)
    judged = sessions[lag:lag + window]
    base = sessions[lag + window:lag + window + base_window]
    median = statistics.median(n for _, n in base)
    floor = ratio_min * median
    thin = [d for d, n in judged if n < floor]
    metrics: dict[str, object] = {
        **consts,
        "baseline_median_rows": median,
        "row_floor": floor,
        "recent_sessions": [{"date": d, "n_rows": n,
                             "row_ratio": (n / median) if median else None}
                            for d, n in judged],
        "thin_sessions": thin,
        "n_thin_recent_sessions": len(thin),
    }
    if thin:
        return GateResult("EG21", GateStatus.FAIL,
                          f"n_thin_recent_sessions={len(thin)} sessions={thin} "
                          f"floor={floor} median={median}", metrics)
    return GateResult("EG21", GateStatus.PASS, "최신 구간 행수 유지", metrics)


eg21_recent_grid.gate_name = "EG21"             # type: ignore[attr-defined]


def _previous_partition_hashes(prev: BuildRecord) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in prev.partitions:
        path = str(p.get("path", ""))
        h = p.get("content_hash")
        if h is None:
            continue
        label = path.split("/", 1)[1] if "/" in path else "whole"
        out[label] = str(h)
    return out


def eg5a_reproducibility(ctx: EquityGateContext) -> GateResult:
    """EG5a — `inputs` 불변이면 파티션 `content_hash` 전량 동일 (§2-5 함정 1의 회귀 게이트)."""
    prev = ctx.previous
    if prev is None:
        return GateResult("EG5a", GateStatus.SKIP, "no_previous_build",
                          {"partition_hashes": dict(ctx.partition_hashes)})
    if prev.rules_version != RULES_VERSION:
        # 규칙(SQL·게이트)이 바뀐 빌드는 같은 inputs 여도 산출이 달라지는 것이 정상이다 —
        # 비교 대상은 같은 규칙 판본의 직전 빌드뿐이다(09-05 corp_event 4차에서 실측).
        return GateResult("EG5a", GateStatus.SKIP, "rules_changed",
                          {"previous_rules_version": prev.rules_version,
                           "rules_version": RULES_VERSION,
                           "partition_hashes": dict(ctx.partition_hashes)})
    if dict(prev.inputs) != dict(ctx.inputs):
        return GateResult("EG5a", GateStatus.SKIP, "inputs_changed",
                          {"previous_inputs": dict(prev.inputs), "inputs": dict(ctx.inputs),
                           "partition_hashes": dict(ctx.partition_hashes)})
    prev_hashes = _previous_partition_hashes(prev)
    if not prev_hashes:
        return GateResult("EG5a", GateStatus.SKIP, "no_previous_build",
                          {"previous_build": prev.build_id,
                           "partition_hashes": dict(ctx.partition_hashes)})
    diff: dict[str, tuple[str | None, str | None]] = {
        k: (prev_hashes.get(k), v) for k, v in ctx.partition_hashes.items()
        if prev_hashes.get(k) != v}
    diff.update({k: (v, None) for k, v in prev_hashes.items()
                 if k not in ctx.partition_hashes})
    metrics: dict[str, object] = {"previous_build": prev.build_id,
                                  "partition_hashes": dict(ctx.partition_hashes),
                                  "previous_partition_hashes": prev_hashes,
                                  "n_changed_partitions": len(diff)}
    ok = not diff
    return GateResult("EG5a", GateStatus.PASS if ok else GateStatus.FAIL,
                      "같은 inputs — 파티션 해시 전량 동일" if ok else
                      f"content_hash changed with unchanged inputs: {sorted(diff)} "
                      f"previous_build={prev.build_id}", metrics)


def _gate_name(fn: Callable[[EquityGateContext], GateResult]) -> str:
    name = getattr(fn, "gate_name", None)
    return str(name) if name else getattr(fn, "__name__", "EG?")


def run_all(ctx: EquityGateContext) -> list[GateResult]:
    """GATES §7-1 순서. 첫 FAIL 이후는 전부 `skip(upstream_failed)`.

    SKIP 은 허용표(`stage/skip_allow.py`)에 (게이트, 사유, 표) 가 있을 때만 통과다. 표 밖 SKIP 은
    FAIL 로 세고(K1-7a — equity 게이트는 전부 폐기형) 뒤 게이트는 upstream_failed 가 된다.
    """
    steps: list[tuple[str, Callable[[EquityGateContext], GateResult]]] = [
        ("EG0", eg0_inputs), ("EG7", eg7_range), ("EG1", eg1_equation), ("EG2", eg2_pit),
        ("EG13", eg13_available_future), ("EG3", eg3_keys)]
    steps += [(_gate_name(fn), fn) for fn in ctx.rule.extra_gates]
    steps += [("EG4", eg4_fixtures), ("EG5a", eg5a_reproducibility)]
    results: list[GateResult] = []
    failed = False
    for name, fn in steps:
        if failed:
            results.append(GateResult(name, GateStatus.SKIP, "upstream_failed", {}))
            continue
        try:
            r = fn(ctx)
        except SkipGate as s:                 # 상수 미등재 — 측정치는 남긴다 (GATES §7-3)
            r = GateResult(name, GateStatus.SKIP, s.reason, s.metrics)
        r = skip_allow.judge("equity", r, table=ctx.rule.name)
        results.append(r)
        if r.status is GateStatus.FAIL:
            failed = True
    return results


def load_fixtures(rule_name: str, equity_root: Path,
                  fixtures_path: Path | None = None) -> list[dict[str, object]] | None:
    """골든 픽스처는 코드와 함께 산다 — `src/equity/fixtures/` 정본,
    `<equity_root>/fixtures/` 폴백."""
    candidates = [fixtures_path] if fixtures_path is not None else [
        Path(__file__).parent / "fixtures" / f"{rule_name}.json",
        equity_root / "fixtures" / f"{rule_name}.json"]
    for p in candidates:
        if p is not None and p.exists():
            raw = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ValueError(f"fixture file must hold a list: path={p} "
                                 f"got={type(raw).__name__}")
            return raw
    return None
