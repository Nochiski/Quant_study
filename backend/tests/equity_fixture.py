"""손 픽스처 equity_root 생성기 — `MANIFEST.json` + `v=<build>/[year=YYYY/]part0.parquet`.

equity 층 DESIGN §2 의 판본 골격(현재 빌드 포인터 `current_build` → `builds[].partitions[].path`)을
테스트 안에서 pyarrow 로 만든다. 산출물 파일에 의존하지 않는다(`docs/development/testing.md`).
컬럼 타입은 실물(`rules_s0*.py` 선언)과 같게 둔다 — 가격은 DECIMAL, 계수는 DOUBLE.
"""

from __future__ import annotations

import importlib
import json
import re
import sys
from collections.abc import Callable, Sequence
from datetime import date
from decimal import Decimal
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import cast

import pyarrow as pa
import pyarrow.parquet as pq

PriceRow = tuple[str, date, float | None, float | None, float | None, float | None, int | None]
"""ticker, date, open, high, low, close, volume_shr — None 은 NULL."""
SpanRow = tuple[str, int, date, date, str]
"""ticker, span_seq, first_date, last_date, end_reason."""
FactorRow = tuple[str, date, str, str, float, bool]
"""ticker, effective_date, event_id, event_type, share_factor, factor_ok."""


def write_equity_table(
    root: Path,
    table: str,
    data: pa.Table,
    *,
    build_id: str = "b_test",
    year_column: str | None = None,
) -> Path:
    """`<root>/<table>/v=<build_id>/…` 에 parquet 를 쓰고 MANIFEST 의 current_build 를 가리킨다.

    year_column 을 주면 `year=YYYY/part0.parquet` 하이브 디렉토리로 나눈다(date_axis 테이블).
    """
    table_root = root / table
    vdir = table_root / f"v={build_id}"
    partitions: list[dict[str, object]] = []
    if year_column is None:
        vdir.mkdir(parents=True, exist_ok=True)
        pq.write_table(data, vdir / "part0.parquet")
        partitions.append({"path": f"v={build_id}", "n_rows": data.num_rows})
    else:
        years = [session.year for session in data[year_column].to_pylist()]
        for year in sorted(set(years)):
            part = data.filter(pa.array([y == year for y in years], type=pa.bool_()))
            pdir = vdir / f"year={year}"
            pdir.mkdir(parents=True, exist_ok=True)
            pq.write_table(part, pdir / "part0.parquet")
            partitions.append({"path": f"v={build_id}/year={year}", "n_rows": part.num_rows})
    write_manifest(table_root, build_id, partitions, n_rows=data.num_rows)
    return table_root


def write_manifest(
    table_root: Path,
    current_build: str | None,
    partitions: list[dict[str, object]],
    *,
    n_rows: int = 0,
    builds: list[dict[str, object]] | None = None,
) -> Path:
    """stage `manifest.py` 와 같은 모양의 MANIFEST.json. `builds` 를 주면 그대로 싣는다."""
    table_root.mkdir(parents=True, exist_ok=True)
    record: dict[str, object] = {
        "build_id": current_build,
        "snapshot_id": "",
        "rules_version": "e_test",
        "built_at_utc": "2026-09-05T00:00:00+00:00",
        "n_rows": n_rows,
        "content_hash": "",
        "partitions": partitions,
        "gates": [],
        "inputs": {},
    }
    payload = {
        "table": table_root.name,
        "current_build": current_build,
        "keep": 3,
        "builds": [record] if builds is None and current_build is not None else (builds or []),
    }
    path = table_root / "MANIFEST.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def _decimal(values: Sequence[float | int | None], scale_type: pa.Decimal128Type) -> pa.Array:
    return pa.array(
        [None if v is None else Decimal(str(v if scale_type.scale else int(v))) for v in values],
        type=scale_type,
    )


def _dec4(values: Sequence[float | int | None]) -> pa.Array:
    """`fin_std`·`consensus_daily` 처럼 소수 자리가 있는 금액 컬럼 (DECIMAL(38,4))."""
    return pa.array(
        [None if v is None else Decimal(str(v)) for v in values], type=pa.decimal128(38, 4)
    )


def price_table(
    rows: list[PriceRow],
    shares_out: dict[str, int] | None = None,
    basis: list[str] | None = None,
    base_prices: dict[tuple[str, date], float] | None = None,
) -> pa.Table:
    """`price_daily` 관심 컬럼. `price_kind` 는 S04 규칙대로 volume>0 → trade, =0 → reference.

    `shares_out` 을 주면 S04 파생 셋을 붙인다 — `shares_out`(KRX 상장주식수, FIELD_MAP
    `price.shares_outstanding`) · `mktcap_krw = close × shares_out` · `value_krw = close × volume`.
    없는 티커는 NULL(결측은 결측 — 035420 이 그 자리다).

    `basis` 를 주면 e1.15.0 이 추가한 행 단위 판 컬럼을 붙인다(`'krx'` 확정 / `'evening'` 저녁
    잠정). 주지 않으면 그 컬럼이 아예 없는 옛 판 루트(e1.5.0 등) 모양 그대로다.

    `base_prices` 를 주면 S06-2 의 KRX 기준가 컬럼 `base_price_krw` 를 붙인다. 평소처럼 같은 티커
    앞 행 종가이고, 준 (ticker, date) 만 그 값이다. 행은 티커마다 날짜 순이어야 한다.
    """
    volumes = [r[6] for r in rows]
    columns: dict[str, pa.Array] = {
        "ticker": pa.array([r[0] for r in rows], type=pa.string()),
        "date": pa.array([r[1] for r in rows], type=pa.date32()),
        "open": _decimal([r[2] for r in rows], pa.decimal128(9, 0)),
        "high": _decimal([r[3] for r in rows], pa.decimal128(9, 0)),
        "low": _decimal([r[4] for r in rows], pa.decimal128(9, 0)),
        "close": _decimal([r[5] for r in rows], pa.decimal128(9, 0)),
        "volume_shr": _decimal(volumes, pa.decimal128(13, 0)),
        "value_krw": _decimal(
            [None if r[5] is None or r[6] is None else r[5] * r[6] for r in rows],
            pa.decimal128(16, 0),
        ),
        "price_kind": pa.array(
            [None if v is None else ("trade" if v > 0 else "reference") for v in volumes],
            type=pa.string(),
        ),
    }
    if shares_out is not None:
        columns["shares_out"] = _decimal(
            [shares_out.get(r[0]) for r in rows], pa.decimal128(13, 0)
        )
        columns["mktcap_krw"] = _decimal(
            [
                None if r[5] is None or r[0] not in shares_out else r[5] * shares_out[r[0]]
                for r in rows
            ],
            pa.decimal128(18, 0),
        )
    if basis is not None:
        columns["basis"] = pa.array(basis, type=pa.string())
        # 픽스처 단순화: 원장은 수익률 30% 초과 저녁 행만 TRUE 다. backend 는 이 열을 읽지 않는다.
        columns["corp_action_pending"] = pa.array([value == "evening" for value in basis])
    if base_prices is not None:
        previous: dict[str, float | None] = {}
        bases: list[float | None] = []
        for row in rows:
            bases.append(base_prices.get((row[0], row[1]), previous.get(row[0])))
            previous[row[0]] = row[5]
        columns["base_price_krw"] = _decimal(bases, pa.decimal128(10, 0))
    return pa.table(columns)


def span_table(rows: list[SpanRow]) -> pa.Table:
    return pa.table(
        {
            "ticker": pa.array([r[0] for r in rows], type=pa.string()),
            "span_seq": pa.array([r[1] for r in rows], type=pa.int64()),
            "first_date": pa.array([r[2] for r in rows], type=pa.date32()),
            "last_date": pa.array([r[3] for r in rows], type=pa.date32()),
            "n_days": pa.array([(r[3] - r[2]).days + 1 for r in rows], type=pa.int64()),
            "end_reason": pa.array([r[4] for r in rows], type=pa.string()),
        }
    )


def macro_series_table(rows: Sequence[tuple[str, str, date, date, float]]) -> pa.Table:
    """`macro_series`(원장 S28) 열. 뷰는 series_id · freq · date · available_date · value 만
    읽는다."""
    return pa.table(
        {
            "series_id": [row[0] for row in rows],
            "date": pa.array([row[2] for row in rows], type=pa.date32()),
            "available_date": pa.array([row[3] for row in rows], type=pa.date32()),
            "value": pa.array([row[4] for row in rows], type=pa.float64()),
            "unit": [None] * len(rows),
            "source": ["test"] * len(rows),
            "freq": [row[1] for row in rows],
            "value_basis": ["final"] * len(rows),
            "fetched_at_utc": [None] * len(rows),
            "is_backfill": pa.array([True] * len(rows), type=pa.bool_()),
            "available_basis": ["convention"] * len(rows),
        },
    )


def calendar_table(sessions: list[date]) -> pa.Table:
    ordered = sorted(sessions)
    return pa.table(
        {
            "date": pa.array(ordered, type=pa.date32()),
            "prev_td": pa.array([None, *ordered[:-1]], type=pa.date32()),
            "next_td": pa.array([*ordered[1:], None], type=pa.date32()),
        }
    )


def security_table(rows: list[tuple[str, str]], names: dict[str, str] | None = None) -> pa.Table:
    """`security` 관심 컬럼 (ticker, sec_type). `names` 를 주면 `name_current` 를 붙인다."""
    columns: dict[str, pa.Array] = {
        "ticker": pa.array([r[0] for r in rows], type=pa.string()),
        "sec_type": pa.array([r[1] for r in rows], type=pa.string()),
    }
    if names is not None:
        columns["name_current"] = pa.array([names.get(r[0]) for r in rows], type=pa.string())
    return pa.table(columns)


def factor_table(
    rows: list[FactorRow],
    apply_dates: list[date | None] | None = None,
    available_dates: list[date] | None = None,
    factor_sources: list[str] | None = None,
    apply_bases: list[str] | None = None,
) -> pa.Table:
    """`adj_factor` 관심 컬럼. `apply_dates` 를 주면 `apply_date`, `available_dates` 를 주면
    `available_date`, `factor_sources` 를 주면 `factor_source`, `apply_bases` 를 주면 `apply_basis`
    컬럼을 붙인다(S06 — `v_adj_close` 가 넷 다 읽는다)."""
    columns: dict[str, pa.Array] = {
        "ticker": pa.array([r[0] for r in rows], type=pa.string()),
        "effective_date": pa.array([r[1] for r in rows], type=pa.date32()),
        "event_id": pa.array([r[2] for r in rows], type=pa.string()),
        "event_type": pa.array([r[3] for r in rows], type=pa.string()),
        "price_factor": pa.array([1.0 / r[4] for r in rows], type=pa.float64()),
        "share_factor": pa.array([r[4] for r in rows], type=pa.float64()),
        "factor_ok": pa.array([r[5] for r in rows], type=pa.bool_()),
        # 가격 축을 따로 지정하지 않은 옛 손 픽스처는 미해결 사건을 유지한다.
        "price_resolution": pa.array(
            ["factor" if r[5] else "unresolved" for r in rows], type=pa.string()
        ),
        # 원장 S23 SQL(e1.26.0 ⑤)이 읽는 가격 전용 계수 — 'price_only' 가 아닌 행은 원장 게이트
        # 규칙대로 1 이다(NULL 0). 이 손 픽스처에는 ⑤ 사건이 없다.
        "price_only_factor": pa.array([1.0 for _ in rows], type=pa.float64()),
    }
    if apply_dates is not None:
        columns["apply_date"] = pa.array(apply_dates, type=pa.date32())
    if available_dates is not None:
        columns["available_date"] = pa.array(available_dates, type=pa.date32())
    if factor_sources is not None:
        columns["factor_source"] = pa.array(factor_sources, type=pa.string())
    if apply_bases is not None:
        columns["apply_basis"] = pa.array(apply_bases, type=pa.string())
    return pa.table(columns)


UniverseRow = tuple[str, date, str, str]
"""ticker, date, sec_type, status — `universe_daily` 중 정책 술어가 읽는 컬럼."""
PolicyRow = tuple[str, str, int, str]
"""universe_id, policy, rule_seq, predicate."""


UniverseState = tuple[str | None, bool, bool, int, str]
"""market, admin_state, signal_delist, listing_age_days, admin_state_basis - 종목 상태
필드(N-104)가 읽는 열."""


def universe_table(
    rows: list[UniverseRow], state: Sequence[UniverseState] | None = None
) -> pa.Table:
    columns: dict[str, pa.Array] = {
        "date": pa.array([r[1] for r in rows], type=pa.date32()),
        "ticker": pa.array([r[0] for r in rows], type=pa.string()),
        "status": pa.array([r[3] for r in rows], type=pa.string()),
        "sec_type": pa.array([r[2] for r in rows], type=pa.string()),
    }
    if state is not None:
        columns["market"] = pa.array([s[0] for s in state], type=pa.string())
        columns["admin_state"] = pa.array([s[1] for s in state], type=pa.bool_())
        columns["signal_delist"] = pa.array([s[2] for s in state], type=pa.bool_())
        columns["listing_age_days"] = pa.array([s[3] for s in state], type=pa.int64())
        columns["admin_state_basis"] = pa.array([s[4] for s in state], type=pa.string())
        columns["available_date"] = pa.array([r[1] for r in rows], type=pa.date32())
    return pa.table(columns)


def policy_table(rows: list[PolicyRow]) -> pa.Table:
    return pa.table(
        {
            "universe_id": pa.array([r[0] for r in rows], type=pa.string()),
            "policy": pa.array([r[1] for r in rows], type=pa.string()),
            "rule_seq": pa.array([r[2] for r in rows], type=pa.int64()),
            "predicate": pa.array([r[3] for r in rows], type=pa.string()),
        }
    )


def profile_table(rows: Sequence[tuple[str, int | None, str]]) -> pa.Table:
    """`dataset_profile` 중 어댑터가 읽는 세 컬럼 (field_id, 랙 세션, 근거)."""
    return pa.table(
        {
            "field_id": pa.array([r[0] for r in rows], type=pa.string()),
            "recommended_lag_sessions": pa.array([r[1] for r in rows], type=pa.int64()),
            "available_date_basis": pa.array([r[2] for r in rows], type=pa.string()),
        }
    )


# ── S21 본판이 읽는 나머지 테이블 (S01·S05·S11·S12·S15·S16·S17·S18) ──────────
# 컬럼은 `database/src/equity/rules_s*.py` 의 선언 중 어댑터·매크로가 읽는 것만 만든다.

def corp_ticker_table(rows: list[tuple[str, str | None, bool]]) -> pa.Table:
    """`corp_ticker` (ticker, corp_code, is_common) — 법인 축 테이블을 종목 축으로 여는 대응표."""
    return pa.table(
        {
            "ticker": pa.array([r[0] for r in rows], type=pa.string()),
            "isin8": pa.array([f"KR7{r[0]}" for r in rows], type=pa.string()),
            "corp_code": pa.array([r[1] for r in rows], type=pa.string()),
            "common_ticker": pa.array([r[0] if r[2] else None for r in rows], type=pa.string()),
            "is_common": pa.array([r[2] for r in rows], type=pa.bool_()),
            "link_basis": pa.array(["corp_map"] * len(rows), type=pa.string()),
        }
    )


FIN_ACCOUNTS: tuple[str, ...] = (
    "revenue", "gross_profit", "op_profit", "net_income",
    "total_asset", "total_liab", "total_equity", "cf_operating_ytd", "cf_operating_q",
)
FIN_Q4_ACCOUNTS: tuple[str, ...] = ("revenue", "gross_profit", "op_profit", "net_income")


def fin_std_table(rows: list[dict[str, object]]) -> pa.Table:
    """`fin_std` 중 `v_fin_latest` 가 읽는 컬럼. 값 키가 없으면 NULL(결측은 결측)."""
    columns: dict[str, pa.Array] = {
        "corp_code": pa.array([r["corp_code"] for r in rows], type=pa.string()),
        "period_end": pa.array([r["period_end"] for r in rows], type=pa.date32()),
        "report_code": pa.array([r["report_code"] for r in rows], type=pa.string()),
        "fs_div": pa.array([r.get("fs_div", "CFS") for r in rows], type=pa.string()),
        "vintage_kind": pa.array(
            [r.get("vintage_kind", "api_restated") for r in rows], type=pa.string()
        ),
        "bsns_year": pa.array([r["bsns_year"] for r in rows], type=pa.string()),
        "rcept_no": pa.array([r["rcept_no"] for r in rows], type=pa.string()),
        "period_start": pa.array([r.get("period_start") for r in rows], type=pa.date32()),
        "currency": pa.array(["KRW"] * len(rows), type=pa.string()),
        "revenue_basis": pa.array(
            [r.get("revenue_basis", "standard") for r in rows], type=pa.string()
        ),
        "restated_unknown": pa.array([True] * len(rows), type=pa.bool_()),
    }
    for account in FIN_ACCOUNTS:
        columns[account] = _dec4([r.get(account) for r in rows])  # pyright: ignore[reportArgumentType]  # reason: 픽스처 dict 값은 숫자·None
    for account in FIN_Q4_ACCOUNTS:
        key = f"{account}_q4_derived"
        columns[key] = _dec4([r.get(key) for r in rows])  # pyright: ignore[reportArgumentType]  # reason: 위와 같다
    # 4분기 공개일(구성 행 max)과 누계 칸 분기 표식 — 뷰가 4분기를 fin_std 에서 읽는다
    # (원장 e1.32.0 연구 DB S1-d)
    columns["q4_derived_available_date"] = pa.array(
        [r.get("q4_derived_available_date") for r in rows], type=pa.date32()
    )
    columns["flow_3m_is_ytd"] = pa.array(
        [r.get("flow_3m_is_ytd", False) for r in rows], type=pa.bool_()
    )
    columns["available_date"] = pa.array([r["available_date"] for r in rows], type=pa.date32())
    columns["available_basis"] = pa.array(["derived"] * len(rows), type=pa.string())
    return pa.table(columns)


DisclosureRow = tuple[str, date | None, str, date, bool, int | None]
"""rcept_no, first_correction_dt, corp_code, rcept_dt(= available_date), is_correction,
delay_days."""


def disclosure_version_table(rows: list[DisclosureRow]) -> pa.Table:
    """`disclosure_version` 중 `v_fin_latest.has_correction` 이 읽는 (rcept_no, 첫 정정일)과
    `event.disclosure_delay_days`(N-104)가 읽는 법인 · 접수일 · 정정 여부 · 지연일."""
    return pa.table(
        {
            "rcept_no": pa.array([r[0] for r in rows], type=pa.string()),
            "first_correction_dt": pa.array([r[1] for r in rows], type=pa.date32()),
            "corp_code": pa.array([r[2] for r in rows], type=pa.string()),
            "rcept_dt": pa.array([r[3] for r in rows], type=pa.date32()),
            "is_correction": pa.array([r[4] for r in rows], type=pa.bool_()),
            "delay_days": pa.array([r[5] for r in rows], type=pa.int64()),
            "available_date": pa.array([r[3] for r in rows], type=pa.date32()),
        }
    )


AuditRow = tuple[str, str, str, str, date, str | None]
"""corp_code, bsns_year, bsns_year_label, rcept_no, available_date, adt_opinion_class."""


def audit_table(rows: list[AuditRow]) -> pa.Table:
    """`audit_opinion`(S15) 중 `v_audit_annual`(N-104)이 읽는 열 - 사업보고서(11011)만."""
    return pa.table(
        {
            "corp_code": pa.array([r[0] for r in rows], type=pa.string()),
            "bsns_year": pa.array([r[1] for r in rows], type=pa.string()),
            "reprt_code": pa.array(["11011"] * len(rows), type=pa.string()),
            "bsns_year_label": pa.array([r[2] for r in rows], type=pa.string()),
            "rcept_no": pa.array([r[3] for r in rows], type=pa.string()),
            "stlm_dt": pa.array([date(int(r[1]), 12, 31) for r in rows], type=pa.date32()),
            "adt_opinion_class": pa.array([r[5] for r in rows], type=pa.string()),
            "available_date": pa.array([r[4] for r in rows], type=pa.date32()),
        }
    )


def index_table(closes: dict[str, list[tuple[date, float]]]) -> pa.Table:
    """`index_daily` 중 `v_market_index`(N-104)가 읽는 열 - 지수 이름 → (날짜, 종가)."""
    classes = {"코스피": "KOSPI", "코스닥": "KOSDAQ"}
    rows = [(name, d, v) for name, series in closes.items() for d, v in series]
    return pa.table(
        {
            "index_class": pa.array([classes[r[0]] for r in rows], type=pa.string()),
            "index_name": pa.array([r[0] for r in rows], type=pa.string()),
            "date": pa.array([r[1] for r in rows], type=pa.date32()),
            "close_idx": _decimal([r[2] for r in rows], pa.decimal128(10, 2)),
            "available_date": pa.array([r[1] for r in rows], type=pa.date32()),
        }
    )


ConsensusRow = tuple[str, date, str, str, str, date, float | None, float | None, float | None, bool]
"""ticker, obs_month, target_period, metric, src, obs_date, est_mean, est_min, est_max, degraded."""


def consensus_table(rows: list[ConsensusRow], available: list[date]) -> pa.Table:
    return pa.table(
        {
            "ticker": pa.array([r[0] for r in rows], type=pa.string()),
            "obs_month": pa.array([r[1] for r in rows], type=pa.date32()),
            "target_period": pa.array([r[2] for r in rows], type=pa.string()),
            "metric": pa.array([r[3] for r in rows], type=pa.string()),
            "src": pa.array([r[4] for r in rows], type=pa.string()),
            "obs_date": pa.array([r[5] for r in rows], type=pa.date32()),
            "est_mean": _dec4([r[6] for r in rows]),
            "est_min": _dec4([r[7] for r in rows]),
            "est_max": _dec4([r[8] for r in rows]),
            "unit": pa.array(
                ["원" if r[3] == "eps" else "억원" for r in rows], type=pa.string()
            ),
            "coverage_degraded": pa.array([r[9] for r in rows], type=pa.bool_()),
            "available_date": pa.array(available, type=pa.date32()),
            "available_basis": pa.array(
                ["default" if r[9] else "measured" for r in rows], type=pa.string()
            ),
        }
    )


OpinionRow = tuple[str, date, str, float | None, float | None, float | None, bool]
"""ticker, obs_date, src, opinion_score, target_price_krw, analyst_count, coverage_degraded."""


def opinion_table(rows: list[OpinionRow]) -> pa.Table:
    return pa.table(
        {
            "ticker": pa.array([r[0] for r in rows], type=pa.string()),
            "obs_date": pa.array([r[1] for r in rows], type=pa.date32()),
            "src": pa.array([r[2] for r in rows], type=pa.string()),
            "opinion_score": _dec4([r[3] for r in rows]),
            "target_price_krw": _dec4([r[4] for r in rows]),
            "analyst_count": _dec4([r[5] for r in rows]),
            "coverage_degraded": pa.array([r[6] for r in rows], type=pa.bool_()),
            "available_date": pa.array([r[1] for r in rows], type=pa.date32()),
            "available_basis": pa.array(
                ["default" if r[6] else "measured" for r in rows], type=pa.string()
            ),
        }
    )


DividendRow = tuple[str, str, str, str, float | None, date, date]
"""corp_code, bsns_year, reprt_code, stock_knd, dps_krw, stlm_dt, available_date."""


def dividend_table(
    rows: list[DividendRow],
    totals: dict[tuple[str, str, str], tuple[float | None, float | None]] | None = None,
) -> pa.Table:
    """`totals` 는 (법인, 사업연도, 종류) → (현금배당금총액, 현금배당성향) 이다. 없는 행은 NULL."""
    found = [(totals or {}).get((r[0], r[1], r[3]), (None, None)) for r in rows]
    return pa.table(
        {
            "corp_code": pa.array([r[0] for r in rows], type=pa.string()),
            "bsns_year": pa.array([r[1] for r in rows], type=pa.string()),
            "reprt_code": pa.array([r[2] for r in rows], type=pa.string()),
            "stock_knd": pa.array([r[3] for r in rows], type=pa.string()),
            "rcept_no": pa.array([f"D{r[1]}{r[0]}" for r in rows], type=pa.string()),
            "stlm_dt": pa.array([r[5] for r in rows], type=pa.date32()),
            "dps_krw": _dec4([r[4] for r in rows]),
            "cash_total_krw": _decimal([t[0] for t in found], pa.decimal128(38, 2)),
            "payout_pct": _decimal([t[1] for t in found], pa.decimal128(15, 2)),
            "yield_pct": _decimal([None] * len(rows), pa.decimal128(15, 2)),
            "available_date": pa.array([r[6] for r in rows], type=pa.date32()),
            "available_basis": pa.array(["derived"] * len(rows), type=pa.string()),
        }
    )


OwnershipRow = tuple[str, str, str, str, str, float | None, date]
"""corp_code, bsns_year, reprt_code, nm, stock_knd, trmend_rate_pct, available_date."""


def ownership_table(rows: list[OwnershipRow]) -> pa.Table:
    """`ownership_snapshot`(S15) 관심 컬럼 — 주주마다 한 줄이고 합계 줄이 없다."""
    return pa.table(
        {
            "corp_code": pa.array([r[0] for r in rows], type=pa.string()),
            "bsns_year": pa.array([r[1] for r in rows], type=pa.string()),
            "reprt_code": pa.array([r[2] for r in rows], type=pa.string()),
            "nm": pa.array([r[3] for r in rows], type=pa.string()),
            "stock_knd": pa.array([r[4] for r in rows], type=pa.string()),
            "rcept_no": pa.array([f"O{r[6]:%Y%m%d}{r[0]}" for r in rows], type=pa.string()),
            "stlm_dt": pa.array([date(int(r[1]), 12, 31) for r in rows], type=pa.date32()),
            "trmend_rate_pct": _decimal([r[5] for r in rows], pa.decimal128(7, 2)),
            "available_date": pa.array([r[6] for r in rows], type=pa.date32()),
            "available_basis": pa.array(["derived"] * len(rows), type=pa.string()),
        }
    )


TreasuryRow = tuple[
    str, str, str, str, str,
    tuple[int | None, int | None, int | None, int | None, int | None], date,
]
"""corp_code, bsns_year, reprt_code, acqs_mth3, stock_knd, (기초, 취득, 처분, 소각, 기말),
available_date."""
# 취득방법 3축의 위 두 칸 — 원장 뷰는 잎 칸(`acqs_mth3`)만 읽는다
_TREASURY_PARENTS = {
    "장내직접취득": ("배당가능이익범위 이내 취득", "직접취득"),
    "수탁자보유물량": ("배당가능이익범위 이내 취득", "신탁계약에 의한취득"),
    "현물보유량": ("배당가능이익범위 이내 취득", "신탁계약에 의한취득"),
}


def treasury_table(rows: list[TreasuryRow]) -> pa.Table:
    """`treasury_stock`(S16) 관심 컬럼 — 취득방법 3축 · 종류마다 한 줄이고 소계 줄과 빈 줄('-')이
    함께 실린다. 접수번호는 공개일마다 하나다."""
    parents = [_TREASURY_PARENTS.get(r[3], (r[3], r[3])) for r in rows]
    cells = ("begin_shr", "acquired_shr", "disposed_shr", "retired_shr", "end_shr")
    return pa.table(
        {
            "corp_code": pa.array([r[0] for r in rows], type=pa.string()),
            "bsns_year": pa.array([r[1] for r in rows], type=pa.string()),
            "reprt_code": pa.array([r[2] for r in rows], type=pa.string()),
            "acqs_mth1": pa.array([p[0] for p in parents], type=pa.string()),
            "acqs_mth2": pa.array([p[1] for p in parents], type=pa.string()),
            "acqs_mth3": pa.array([r[3] for r in rows], type=pa.string()),
            "stock_knd": pa.array([r[4] for r in rows], type=pa.string()),
            "rcept_no": pa.array([f"T{r[6]:%Y%m%d}{r[0]}" for r in rows], type=pa.string()),
            "stlm_dt": pa.array([date(int(r[1]), 12, 31) for r in rows], type=pa.date32()),
            **{
                name: _decimal([r[5][i] for r in rows], pa.decimal128(15, 0))
                for i, name in enumerate(cells)
            },
            "available_date": pa.array([r[6] for r in rows], type=pa.date32()),
            "available_basis": pa.array(["derived"] * len(rows), type=pa.string()),
        }
    )


SharesRow = tuple[str, str, str, str, int | None, int | None, int | None, date]
"""corp_code, bsns_year, reprt_code, se, issued_shr, treasury_shr, distributed_shr,
available_date."""


def shares_table(rows: list[SharesRow]) -> pa.Table:
    """`shares_outstanding`(S16) 관심 컬럼 — 주식 종류(`se`)마다 한 줄이다."""
    return pa.table(
        {
            "corp_code": pa.array([r[0] for r in rows], type=pa.string()),
            "bsns_year": pa.array([r[1] for r in rows], type=pa.string()),
            "reprt_code": pa.array([r[2] for r in rows], type=pa.string()),
            "se": pa.array([r[3] for r in rows], type=pa.string()),
            "rcept_no": pa.array([f"S{r[7]:%Y%m%d}{r[0]}" for r in rows], type=pa.string()),
            "stlm_dt": pa.array([date(int(r[1]), 12, 31) for r in rows], type=pa.date32()),
            "issued_shr": _decimal([r[4] for r in rows], pa.decimal128(17, 0)),
            "treasury_shr": _decimal([r[5] for r in rows], pa.decimal128(15, 0)),
            "distributed_shr": _decimal([r[6] for r in rows], pa.decimal128(17, 0)),
            "available_date": pa.array([r[7] for r in rows], type=pa.date32()),
            "available_basis": pa.array(["derived"] * len(rows), type=pa.string()),
        }
    )


CorpEventRow = tuple[str, str, str, date, date, float | None]
"""event_id, ticker, event_type, announce_date, effective_date, amount_krw."""


def corp_event_table(rows: list[CorpEventRow]) -> pa.Table:
    return pa.table(
        {
            "event_id": pa.array([r[0] for r in rows], type=pa.string()),
            "ticker": pa.array([r[1] for r in rows], type=pa.string()),
            "event_type": pa.array([r[2] for r in rows], type=pa.string()),
            "announce_date": pa.array([r[3] for r in rows], type=pa.date32()),
            "effective_date": pa.array([r[4] for r in rows], type=pa.date32()),
            "amount_krw": pa.array([r[5] for r in rows], type=pa.int64()),
            "available_date": pa.array([r[3] for r in rows], type=pa.date32()),
            "available_basis": pa.array(["derived"] * len(rows), type=pa.string()),
        }
    )


HolderRow = tuple[str, str, str, str, float | None, date]
"""rcept_no, src, repror, corp_code, qty_change_shr, rcept_dt(=available_date)."""


def holder_table(rows: list[HolderRow]) -> pa.Table:
    return pa.table(
        {
            "rcept_no": pa.array([r[0] for r in rows], type=pa.string()),
            "src": pa.array([r[1] for r in rows], type=pa.string()),
            "repror": pa.array([r[2] for r in rows], type=pa.string()),
            "corp_code": pa.array([r[3] for r in rows], type=pa.string()),
            "rcept_dt": pa.array([r[5] for r in rows], type=pa.date32()),
            "qty_change_shr": _dec4([r[4] for r in rows]),
            "available_date": pa.array([r[5] for r in rows], type=pa.date32()),
            "available_basis": pa.array(["derived"] * len(rows), type=pa.string()),
        }
    )


# ── 격자 3테이블 (S08 flow · S09 short · S10 credit) ─────────────────────────
# 셋 다 (ticker, date) 격자 위의 일별 행이고 값 없는 셀은 **NULL + `fill_kind`** 다(0 채움 금지 —
# DESIGN §9 결정 8). `fill_kind` 는 STRUCT(kind VARCHAR, evidence VARCHAR) 이고 어휘는
# `database/src/equity/model.py::FILL_KINDS`·`FILL_EVIDENCE` 다.

_FILL_KIND_TYPE = pa.struct([("kind", pa.string()), ("evidence", pa.string())])


def _fill_kind(values: Sequence[tuple[str, str] | None]) -> pa.Array:
    return pa.array(
        [None if v is None else {"kind": v[0], "evidence": v[1]} for v in values],
        type=_FILL_KIND_TYPE,
    )


FlowRow = tuple[str, date, str | None, float | None, float | None, float | None, tuple[str, str]]
"""ticker, date, src, ind_invsr_krw, frgnr_invsr_krw, orgn_krw, (fill_kind.kind, .evidence)."""


FLOW_DETAIL_COLUMNS = (
    "fnnc_invt_krw", "invtrt_krw", "insrnc_krw", "etc_fnnc_krw", "bank_krw", "natn_krw",
    "etc_corp_krw", "natfor_krw",
)
FLOW_KIS_ABSENT = ("etc_fnnc_krw", "natn_krw", "natfor_krw")


def flow_table(
    rows: list[FlowRow],
    *,
    ownership: Sequence[float | None] | None = None,
    exhaustion: Sequence[float | None] | None = None,
    pension: Sequence[float | None] | None = None,
    samo: Sequence[float | None] | None = None,
) -> pa.Table:
    """`flow_daily` 중 어댑터가 읽는 컬럼. grain 은 (date, ticker, **src**) 다 — 같은 셀에 두
    원천이 다 있으면 2행이고 어댑터가 `pick_order` 로 하나를 고른다."""
    money = pa.decimal128(15, 0)
    return pa.table(
        {
            "date": pa.array([r[1] for r in rows], type=pa.date32()),
            "ticker": pa.array([r[0] for r in rows], type=pa.string()),
            "src": pa.array([r[2] for r in rows], type=pa.string()),
            "ind_invsr_krw": _decimal([r[3] for r in rows], money),
            "frgnr_invsr_krw": _decimal([r[4] for r in rows], money),
            "orgn_krw": _decimal([r[5] for r in rows], money),
            "foreign_wght_pct": _decimal(
                ownership if ownership is not None else [None] * len(rows), pa.decimal128(7, 2)
            ),
            "foreign_limit_exh_pct": _decimal(
                exhaustion if exhaustion is not None else [None] * len(rows), pa.decimal128(7, 2)
            ),
            "pension_net_buy_kiwoom_krw": _decimal(
                pension if pension is not None else [None] * len(rows), money
            ),
            "samo_fund_krw": _decimal(samo if samo is not None else [None] * len(rows), money),
            # 투자자 세부 주체(N-104) - 기관 순매수의 1/10 · 2/10 … 로 짓는다. KIS 행에는 기타금융 ·
            # 국가 · 지자체 · 기타외국인 열이 없다(원장 KIS 대응표의 무대응 NULL).
            **{
                column: _decimal(
                    [
                        None
                        if r[5] is None or (r[2] == "kis" and column in FLOW_KIS_ABSENT)
                        else r[5] * (n + 1) // 10
                        for r in rows
                    ],
                    money,
                )
                for n, column in enumerate(FLOW_DETAIL_COLUMNS)
            },
            "fill_kind": _fill_kind([r[6] for r in rows]),
            "available_date": pa.array([r[1] for r in rows], type=pa.date32()),
            "available_basis": pa.array(["default"] * len(rows), type=pa.string()),
        }
    )


ShortRow = tuple[
    str, date, float | None, float | None, float | None, tuple[str, str], tuple[str, str]
]
"""ticker, date, short_volume_kiwoom_shr, short_value_kiwoom_krw, lending_balance_kiwoom_shr,
fill_kind_short_kiwoom, fill_kind_lending_kiwoom — 결측 사유가 원천마다 하나다(S09).

KIS 축은 전부 `not_collected` 다 — 폐지 종목을 KIS 로 채우는 규칙은 원장
`tests/test_equity_v_short_merged.py` 와 절단본을 읽는 `tests/test_equity_s21_workbench.py` 가
본다."""


def short_table(rows: list[ShortRow]) -> pa.Table:
    return pa.table(
        {
            "date": pa.array([r[1] for r in rows], type=pa.date32()),
            "ticker": pa.array([r[0] for r in rows], type=pa.string()),
            "short_volume_kiwoom_shr": _decimal([r[2] for r in rows], pa.decimal128(10, 0)),
            "short_value_kiwoom_krw": _decimal([r[3] for r in rows], pa.decimal128(15, 0)),
            "lending_balance_kiwoom_shr": _decimal([r[4] for r in rows], pa.decimal128(12, 0)),
            "fill_kind_short_kiwoom": _fill_kind([r[5] for r in rows]),
            "fill_kind_lending_kiwoom": _fill_kind([r[6] for r in rows]),
            "short_volume_kis_shr": _decimal([None] * len(rows), pa.decimal128(10, 0)),
            "short_value_kis_krw": _decimal([None] * len(rows), pa.decimal128(15, 0)),
            "lending_balance_kis_shr": _decimal([None] * len(rows), pa.decimal128(12, 0)),
            "fill_kind_short_kis": _fill_kind([("not_collected", "none")] * len(rows)),
            "fill_kind_loan_kis": _fill_kind([("not_collected", "none")] * len(rows)),
            "available_date": pa.array([r[1] for r in rows], type=pa.date32()),
            "available_basis": pa.array(["default"] * len(rows), type=pa.string()),
        }
    )


CreditRow = tuple[str, date, float | None, tuple[str, str]]
"""ticker, date, whol_loan_rmnd_stcn_shr, (fill_kind.kind, .evidence). 대주잔고는 융자의 1/10."""


def credit_table(rows: list[CreditRow]) -> pa.Table:
    return pa.table(
        {
            "date": pa.array([r[1] for r in rows], type=pa.date32()),
            "ticker": pa.array([r[0] for r in rows], type=pa.string()),
            "whol_loan_rmnd_stcn_shr": _decimal([r[2] for r in rows], pa.decimal128(10, 0)),
            # 대주잔고(N-104) - 손 픽스처는 융자잔고의 1/10 로 짓는다(값이 없으면 같이 없다)
            "whol_stln_rmnd_stcn_shr": _decimal(
                [None if r[2] is None else r[2] // 10 for r in rows], pa.decimal128(10, 0)
            ),
            "amt_basis": pa.array(["unknown"] * len(rows), type=pa.string()),
            "fill_kind": _fill_kind([r[3] for r in rows]),
            "available_date": pa.array([r[1] for r in rows], type=pa.date32()),
            "available_basis": pa.array(["default"] * len(rows), type=pa.string()),
        }
    )


# ── 카탈로그 (`equity.duckdb` + `_catalog_meta.json`) ────────────────────────
# `equity.catalog`·`equity.views`(database/src/equity) 의 테스트 대역. backend 런타임은 그 패키지를
# import 하지 않지만, 이 대역은 `import_ledger_module` 로 원장 모듈을 불러 쓸 수 있다(경로는 import
# 하는 동안만 올린다, #230). 매크로는 원장 템플릿을 렌더할 수 있으면 렌더한다(`LEDGER_MACROS`,
# #249·#220·#300) — 손 픽스처 표가 그 템플릿이 읽는 열을 다 가질 때다.
# snapshot_id도 원장 정본을 불러 워크벤치 사본과 대조되게 한다(#372).

_EQUITY_SRC = Path(__file__).resolve().parents[2] / "database" / "src"


def import_ledger_module(name: str) -> ModuleType:
    """원장 모듈(`database/src` 의 `equity.rules_s19` 등)을 import 한다.

    경로는 import 하는 동안만 올린다. `database/src` 최상위의 일반 이름 모듈(api·stage 등)이 이후
    테스트의 import 를 가리지 않게 한다(저장소 관례, test_core_parity.py).
    """
    if not _EQUITY_SRC.is_dir():
        raise FileNotFoundError(f"원장 선언 경로가 없다 — path={_EQUITY_SRC} module={name}")
    added = str(_EQUITY_SRC) not in sys.path
    if added:
        sys.path.insert(0, str(_EQUITY_SRC))
    try:
        return importlib.import_module(name)
    finally:
        if added:
            sys.path.remove(str(_EQUITY_SRC))


# 원장 템플릿(`equity.views`)을 그대로 렌더하는 매크로 — 본문을 여기 옮겨 적지 않는다(#249).
# 손 픽스처 표가 그 매크로가 읽는 열을 다 가질 때만 이렇게 쓸 수 있다(duckdb 는 매크로를 만들 때
# 바인딩한다). 다른 매크로를 부르는 매크로는 그 뒤에 둔다(`v_adj_close` → `v_unfolded_event`).
LEDGER_MACROS = (
    "v_fin_latest", "v_credit_balance", "v_unfolded_event", "v_adj_close", "v_consensus",
    "v_holder_annual", "v_dividend_annual", "v_dividend_dps", "v_shares_annual",
    "v_treasury_annual", "v_short_merged", "v_macro_series", "v_audit_annual", "v_market_index",
    "v_consensus_profit",
)


def table_builds(root: Path) -> dict[str, str]:
    """`<root>/<table>/MANIFEST.json` 의 current_build (밑줄·점으로 시작하는 디렉토리 제외)."""
    builds: dict[str, str] = {}
    for directory in sorted(root.iterdir()):
        manifest = directory / "MANIFEST.json"
        if directory.name.startswith(("_", ".")) or not manifest.exists():
            continue
        current = json.loads(manifest.read_text(encoding="utf-8")).get("current_build")
        if isinstance(current, str) and current:
            builds[directory.name] = current
    return builds


def snapshot_id(builds: dict[str, str]) -> str:
    """원장 판 — 정본 `equity.catalog.snapshot_id` 를 부른다. 여기 사본을 두면 워크벤치 사본
    (`equity_duckdb/_source.py`)과 함께 틀려도 테스트가 모른다(#372)."""
    return import_ledger_module("equity.catalog").snapshot_id(builds)


def _partition_source(root: Path, table: str, build_id: str) -> str:
    manifest = json.loads((root / table / "MANIFEST.json").read_text(encoding="utf-8"))
    record = next(b for b in manifest["builds"] if b["build_id"] == build_id)
    globs = ", ".join(
        f"'{(root / table / str(p['path'])).resolve() / '*.parquet'}'"
        for p in record["partitions"]
    )
    return f"read_parquet([{globs}], hive_partitioning=false)"


def price_adj_table(root: Path) -> pa.Table:
    """`price_adj_daily`(S23) — 이미 쓴 `price_daily`·`adj_factor`·`security_span` 위에서 굽는다.

    `price.adj_close` 의 산출처다. 원장의 S23 선언이 가리키는 SQL을 그대로 실행한다.
    옛 판 price_daily의 입력 모양만 현재 빌더 스키마로 맞추고 산출 규칙은 복제하지 않는다.
    """
    import duckdb  # 테스트 전용 — backend optional extra `equity`

    builds = table_builds(root)
    tables = ("price_daily", "adj_factor", "security_span")
    absent = [name for name in tables if name not in builds]
    if absent:
        raise ValueError(f"price_adj_daily needs these equity tables first: missing={absent} "
                         f"root={root} built={sorted(builds)}")
    sources = {name: _partition_source(root, name, builds[name]) for name in tables}
    con = duckdb.connect()
    try:
        for name, source in sources.items():
            projection = "*"
            if name == "price_daily":
                columns = con.sql(f"SELECT * FROM {source} LIMIT 0").columns
                # basis 없는 옛 판은 확정 KRX 값이다. 원본 parquet은 그대로 두므로 어댑터의
                # 구판 호환 테스트도 유지한다. 이는 입력 스키마 보충이지 조정 산출의 사본이 아니다.
                if "basis" not in columns:
                    projection += ", 'krx' AS basis, FALSE AS corp_action_pending"
            con.execute(f"CREATE VIEW {name} AS SELECT {projection} FROM {source}")
        rule = import_ledger_module("equity.rules_s23").PRICE_ADJ_DAILY
        sql = rule.sql_path.read_text(encoding="utf-8").strip().rstrip(";")
        return con.execute(f"{sql} ORDER BY ticker, date").to_arrow_table()
    finally:
        con.close()


def write_catalog(
    root: Path,
    *,
    snapshot: str | None = None,
    with_macros: bool = True,
    legacy_fin_columns: tuple[str, ...] = (),
) -> Path:
    """`equity.duckdb`(입력이 갖춰진 매크로 전부) + `_catalog_meta.json` 을 쓴다.

    `snapshot` 을 주면 meta 의 snapshot_id 를 그 값으로 둔다(stale 카탈로그 부정 픽스처).
    `with_macros=False` 면 매크로 없이 `macros_skipped` 만 남긴다.
    `legacy_fin_columns` 에 준 출력 열은 `v_fin_latest` 에서 빼고 굽는다 — 그 열이 없던 옛
    카탈로그(#225 전 `period_frontier`, #238 전 TTM 공개일 열, 재생성 전 로컬·서버 판) 부정 픽스처.
    """
    import duckdb  # 테스트 전용 — backend optional extra `equity`

    views = import_ledger_module("equity.views")
    # 본문·시그니처·입력 목록은 모두 원장 views에서 읽는다.
    renders: list[tuple[str, str, tuple[str, ...], Callable[[dict[str, str]], str]]] = [
        (name, views.SIGNATURES[name], views.MACRO_INPUTS[name], partial(views.render_body, name))
        for name in LEDGER_MACROS
    ]
    builds = table_builds(root)
    path = root / "equity.duckdb"
    if path.exists():
        path.unlink()
    macros: list[str] = []
    skipped: dict[str, str] = {}
    con = duckdb.connect(str(path))
    try:
        for name, signature, inputs, render in renders:
            absent = [table for table in inputs if table not in builds]
            if not with_macros or absent:
                skipped[name] = f"not_built: inputs={absent or list(inputs)}"
                continue
            body = render({t: _partition_source(root, t, builds[t]) for t in inputs})
            for column in legacy_fin_columns if name == "v_fin_latest" else ():
                body = re.sub(rf"\bo\.{column},\s*", "", body)
            con.execute(f"CREATE MACRO {signature} AS TABLE {body}")
            macros.append(signature)
    finally:
        con.close()
    (root / "_catalog_meta.json").write_text(
        json.dumps(
            {
                "snapshot_id": snapshot if snapshot is not None else snapshot_id(builds),
                "builds": builds,
                "macros": macros,
                "macros_skipped": skipped,
                "gates": [],
                "asof": {},
                "written_at_utc": "2026-09-05T00:00:00+00:00",
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    return path


# ── 워크벤치 어댑터(S21) 손 픽스처 루트 ──────────────────────────────────────
# 캘린더 13세션(2023-12-26 ~ 2024-01-12, backfill_end = 01-12). 종목:
#   005930 common 전 구간 · 000660 common 전 구간, 2024-01-08 2:1 분할(apply=available=01-08) +
#   01-10 정지(reference 행, status suspended) · 035420 common 01-04 상장, 주식수 미상(mktcap
#   NULL), 01-10 정지 · 036220 common 재상장 2구간([12-26, 12-29]·[01-08, 01-12]) · 005935
#   preferred · 069500 etf.
#   adj_factor 에 005930 not-ok 행 1(계수 1) — 사건·조정에 나오면 안 된다. 035420 에는 조정 공백
#   사건 셋(01-05 unknown_price_only · 01-09 다음 세션에 공개된 ok 계수 · 01-11
#   krx_base_inconsistent)이 있다 — 원장 뷰 `v_adj_close` 는 뒤 둘의 적용일 행을 가린다(#220).
#   01-11 은 KRX 기준가가 앞 행(01-10 정지일 기준가 행) 종가의 `WB_LEVEL_SHIFT` 배로 재설정돼
#   원주가 층이 바뀐 날이다 — 원장은 계수를 못 냈고 백테스트 데이터 포트가 기준가 비로 수량을
#   조정한다(#369). 정지일 종가는 직전 거래 종가(01-09)와 달라 비의 분모를 가른다.
# 정책: krx.all(TRUE) · krx.common-stock(sec_type='common' ∧ status='listed').

WB_SESSIONS: tuple[date, ...] = (
    date(2023, 12, 26), date(2023, 12, 27), date(2023, 12, 28), date(2023, 12, 29),
    date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4), date(2024, 1, 5),
    date(2024, 1, 8), date(2024, 1, 9), date(2024, 1, 10), date(2024, 1, 11), date(2024, 1, 12),
)
WB_SPLIT_DATE = date(2024, 1, 8)
WB_HALT_DATE = date(2024, 1, 10)
# 035420 의 조정 공백 적용일(#220) — 다음 세션에 공개된 ok 계수 · krx_base_inconsistent
WB_LATE_FACTOR, WB_INCONSISTENT = date(2024, 1, 9), date(2024, 1, 11)
WB_LEVEL_SHIFT = 10  # 035420 의 01-11 기준가 ÷ 앞 종가 — 그날부터 원주가가 이 배수 층에 있다
# 저녁 잠정판(e1.15.0)의 T 세션 — 캘린더·격자·`security_span` 밖이다(그 셋은 KRX 축이라 저녁
# 빌드에서도 D 에 멈춘다). `price_daily` 에만 `basis='evening'` 행으로 얹힌다.
WB_EVENING_SESSION = date(2024, 1, 15)
WB_SPANS: list[SpanRow] = [
    ("005930", 1, WB_SESSIONS[0], WB_SESSIONS[-1], "coverage_gap"),
    ("000660", 1, WB_SESSIONS[0], WB_SESSIONS[-1], "coverage_gap"),
    ("035420", 1, date(2024, 1, 4), WB_SESSIONS[-1], "coverage_gap"),
    ("036220", 1, WB_SESSIONS[0], date(2023, 12, 29), "delisted"),
    ("036220", 2, WB_SPLIT_DATE, WB_SESSIONS[-1], "coverage_gap"),
    ("005935", 1, WB_SESSIONS[0], WB_SESSIONS[-1], "coverage_gap"),
    ("069500", 1, WB_SESSIONS[0], WB_SESSIONS[-1], "coverage_gap"),
]
WB_SEC_TYPES = {
    "005930": "common", "000660": "common", "035420": "common", "036220": "common",
    "005935": "preferred", "069500": "etf",
}
WB_SHARES = {"005930": 5_969_782_550, "000660": 728_002_365, "036220": 1_000_000,
             "005935": 822_886_700, "069500": 100_000_000}
WB_BASE_CLOSE = {"005930": 70_000, "000660": 100_000, "035420": 200_000, "036220": 10_000,
                 "005935": 60_000, "069500": 30_000}

# 법인 축(S12·S15·S16) — 005930 과 우선주 005935 는 **같은 법인**이다. 035420 은 법인 대응은
# 있으나 재무·배당·지분 행이 하나도 없고(관측 없음 → 셀 없음), 069500(ETF)은 법인 자체가 없다.
WB_CORP = {"005930": "C05930", "005935": "C05930", "000660": "C00660", "035420": "C35420",
           "036220": "C36220"}
WB_FIN_RCEPT = {  # (corp, period_end) → 접수번호. `disclosure_version` 이 정정 여부를 붙인다
    ("C05930", date(2022, 3, 31)): "R05930Q1_22",
    ("C05930", date(2022, 6, 30)): "R05930Q2_22",
    ("C05930", date(2022, 9, 30)): "R05930Q3_22",
    ("C05930", date(2022, 12, 31)): "R05930FY22",
    ("C05930", date(2023, 3, 31)): "R05930Q1",
    ("C05930", date(2023, 6, 30)): "R05930Q2",
    ("C05930", date(2023, 9, 30)): "R05930Q3",
    ("C05930", date(2023, 12, 31)): "R05930FY",
    ("C00660", date(2023, 3, 31)): "R00660Q1C",
    ("C00660", date(2023, 6, 30)): "R00660Q2",
    ("C36220", date(2023, 12, 31)): "R36220FY",
}
# 005930 2023 4분기 = 연간 − 3분기 누계. 연간 460 = 100 + 110 + 120 + 130 이라 TTM 이 연간과 같다.
# 2022 4분기는 뷰가 fin_std 4분기(`*_q4_derived` — 연간 − 3분기 9개월 누계, 원장 e1.32.0
# 연구 DB S1-d)를 그 공개일(`q4_derived_available_date`)부터 읽는다(매출 400 − 305 = 95 ·
# 순이익 80 − 62 = 18). 영업현금 분기값은 뷰가 누계 차로 세운다(90 − 70 = 20,
# `cf_operating_q` 는 읽지 않는다). 그래서 2023 3분기 행에서도 TTM(2022 4분기 ~ 2023 3분기)이
# 선다 — 매출 95 + 100 + 110 + 120 = 425, 순이익 18 + 20 + 22 + 24 = 84,
# 영업현금 20 + 25 + 35 + 40 = 120.
WB_FIN_ROWS: list[dict[str, object]] = [
    {"corp_code": "C05930", "period_end": date(2022, 3, 31), "report_code": "11013",
     "bsns_year": "2022", "rcept_no": "R05930Q1_22", "available_date": date(2022, 5, 16),
     "revenue": 100, "gross_profit": 40, "op_profit": 30, "net_income": 20,
     "total_asset": 960, "total_liab": 380, "total_equity": 580,
     "cf_operating_ytd": 25, "cf_operating_q": 25},
    {"corp_code": "C05930", "period_end": date(2022, 6, 30), "report_code": "11012",
     "bsns_year": "2022", "rcept_no": "R05930Q2_22", "available_date": date(2022, 8, 16),
     "revenue": 100, "gross_profit": 40, "op_profit": 30, "net_income": 20,
     "total_asset": 970, "total_liab": 385, "total_equity": 585,
     "cf_operating_ytd": 50, "cf_operating_q": 25},
    {"corp_code": "C05930", "period_end": date(2022, 9, 30), "report_code": "11014",
     "bsns_year": "2022", "rcept_no": "R05930Q3_22", "available_date": date(2022, 11, 14),
     "revenue": 105, "gross_profit": 42, "op_profit": 32, "net_income": 22,
     "total_asset": 980, "total_liab": 390, "total_equity": 590,
     "cf_operating_ytd": 70, "cf_operating_q": 20},
    {"corp_code": "C05930", "period_end": date(2022, 12, 31), "report_code": "11011",
     "bsns_year": "2022", "rcept_no": "R05930FY22", "available_date": date(2023, 3, 14),
     "revenue": 400, "gross_profit": 160, "op_profit": 120, "net_income": 80,
     "total_asset": 990, "total_liab": 395, "total_equity": 595,
     "cf_operating_ytd": 90, "cf_operating_q": 20,
     "revenue_q4_derived": 95, "gross_profit_q4_derived": 38,
     "op_profit_q4_derived": 28, "net_income_q4_derived": 18,
     "q4_derived_available_date": date(2023, 3, 14)},
    {"corp_code": "C05930", "period_end": date(2023, 3, 31), "report_code": "11013",
     "bsns_year": "2023", "rcept_no": "R05930Q1", "available_date": date(2023, 5, 15),
     "revenue": 100, "gross_profit": 40, "op_profit": 30, "net_income": 20,
     "total_asset": 1000, "total_liab": 400, "total_equity": 600,
     "cf_operating_ytd": 25, "cf_operating_q": 25},
    {"corp_code": "C05930", "period_end": date(2023, 6, 30), "report_code": "11012",
     "bsns_year": "2023", "rcept_no": "R05930Q2", "available_date": date(2023, 8, 14),
     "revenue": 110, "gross_profit": 44, "op_profit": 33, "net_income": 22,
     "total_asset": 1010, "total_liab": 405, "total_equity": 605,
     "cf_operating_ytd": 60, "cf_operating_q": 35},
    {"corp_code": "C05930", "period_end": date(2023, 9, 30), "report_code": "11014",
     "bsns_year": "2023", "rcept_no": "R05930Q3", "available_date": date(2023, 11, 14),
     "revenue": 120, "gross_profit": 48, "op_profit": 36, "net_income": 24,
     "total_asset": 1020, "total_liab": 410, "total_equity": 610,
     "cf_operating_ytd": 100, "cf_operating_q": 40},
    {"corp_code": "C05930", "period_end": date(2023, 12, 31), "report_code": "11011",
     "bsns_year": "2023", "rcept_no": "R05930FY", "available_date": date(2024, 1, 4),
     "revenue": 460, "gross_profit": 184, "op_profit": 138, "net_income": 92,
     "total_asset": 1030, "total_liab": 415, "total_equity": 615,
     "cf_operating_ytd": 150, "cf_operating_q": 50,
     "revenue_q4_derived": 130, "gross_profit_q4_derived": 52,
     "op_profit_q4_derived": 39, "net_income_q4_derived": 26,
     "q4_derived_available_date": date(2024, 1, 4)},
    # 000660 — 같은 grain 에 CFS·OFS 2행. v_fin_latest 는 CFS 를 고른다(OFS 값은 나오면 안 된다).
    {"corp_code": "C00660", "period_end": date(2023, 6, 30), "report_code": "11012",
     "bsns_year": "2023", "rcept_no": "R00660Q2", "available_date": date(2023, 8, 14),
     "fs_div": "CFS", "revenue": 200, "gross_profit": 80, "op_profit": 60, "net_income": 40,
     "total_asset": 2000, "total_liab": 800, "total_equity": 1200,
     "cf_operating_ytd": 70, "cf_operating_q": 30},
    {"corp_code": "C00660", "period_end": date(2023, 6, 30), "report_code": "11012",
     "bsns_year": "2023", "rcept_no": "R00660Q2", "available_date": date(2023, 8, 14),
     "fs_div": "OFS", "revenue": 999, "gross_profit": 999, "op_profit": 999, "net_income": 999,
     "total_asset": 9999, "total_liab": 9999, "total_equity": 9999,
     "cf_operating_ytd": 999, "cf_operating_q": 999},
    # 000660 2023 1분기 정정본 — 반기(2023-08-14)보다 늦게 접수됐다(restated 판본은 공개일이
    # 정정 접수일로 밀린다). 셀은 이 옛 기간으로 되돌아가면 안 된다(#225, `period_frontier`).
    {"corp_code": "C00660", "period_end": date(2023, 3, 31), "report_code": "11013",
     "bsns_year": "2023", "rcept_no": "R00660Q1C", "available_date": date(2024, 1, 9),
     "revenue": 190, "gross_profit": 76, "op_profit": 57, "net_income": 38,
     "total_asset": 1900, "total_liab": 780, "total_equity": 1120,
     "cf_operating_ytd": 40, "cf_operating_q": 40},
    # 036220 — 값이 일부만 있는 행(매출 결측 → MISSING, 순이익 7 → OBSERVED). 창 안 공개일.
    {"corp_code": "C36220", "period_end": date(2023, 12, 31), "report_code": "11011",
     "bsns_year": "2023", "rcept_no": "R36220FY", "available_date": date(2024, 1, 9),
     "net_income": 7, "total_asset": 70, "total_liab": 30, "total_equity": 40},
]
WB_CORRECTION = date(2024, 1, 11)  # R05930FY 의 첫 정정 접수일 — v_fin_latest.has_correction 축
WB_CONSENSUS_ROWS: list[ConsensusRow] = [
    # 2023-12 관측점: FY1 = 202312(5,000원), FY2 = 202412(6,000원)
    ("005930", date(2023, 12, 1), "202312", "eps", "wise", date(2023, 12, 29),
     5_000, 4_000, 6_000, False),
    ("005930", date(2023, 12, 1), "202412", "eps", "wise", date(2023, 12, 29),
     6_000, 5_000, 7_000, False),
    # 2024-01 관측점: 202312 은 이미 지난 기간이라 FY1 = 202412(6,500원)
    ("005930", date(2024, 1, 1), "202412", "eps", "wise", date(2024, 1, 5),
     6_500, 6_000, 7_200, False),
    # 매출(억원) — v3 판본이라 min/max 가 없다(dispersion 은 eps 축에서만 선다)
    ("005930", date(2024, 1, 1), "202412", "revenue", "v3", date(2024, 1, 5),
     3_000_000, None, None, True),
    ("000660", date(2023, 12, 1), "202412", "eps", "wise", date(2023, 12, 27),
     1_200, 1_000, 1_500, False),
    # 1월 관측에 남은 끝난 결산기(202312) 영업이익 - 고르지 않아 그 달 WISE 첫 행이 이어진다
    ("005930", date(2024, 1, 1), "202312", "op", "v3", date(2024, 1, 5),
     999, None, None, True),
]
WB_CONSENSUS_AVAILABLE = [
    date(2023, 12, 29), date(2023, 12, 29), date(2024, 1, 5), date(2024, 1, 5),
    date(2023, 12, 27), date(2024, 1, 5),
]
WB_OPINION_ROWS: list[OpinionRow] = [
    # 같은 (ticker, obs_date) 에 v3·wise 공존 — 잰 판본(wise)이 이긴다
    ("005930", date(2024, 1, 4), "v3", 3.8, 90_000, 25, True),
    ("005930", date(2024, 1, 4), "wise", 4.1, 95_000, 28, False),
    ("005930", date(2024, 1, 9), "v3", 4.0, 97_000, 30, True),
    ("000660", date(2024, 1, 4), "wise", 4.5, 150_000, 20, False),
]
WB_DIVIDEND_ROWS: list[DividendRow] = [
    # 2022 사업연도 — 종류 축 3행. 접는 규칙(값 있는 행 · 최신 연도 · stock_knd 사전순)상 보통주.
    ("C05930", "2022", "11011", "보통주", 361, date(2022, 12, 31), date(2023, 3, 7)),
    ("C05930", "2022", "11011", "우선주", 362, date(2022, 12, 31), date(2023, 3, 7)),
    ("C05930", "2022", "11011", "-", None, date(2022, 12, 31), date(2023, 3, 7)),
    # 2023 사업연도 — 창 안(01-09)에 공개돼 as-of 가 갈린다
    ("C05930", "2023", "11011", "보통주", 400, date(2023, 12, 31), date(2024, 1, 9)),
    ("C05930", "2023", "11011", "-", None, date(2023, 12, 31), date(2024, 1, 9)),
    ("C00660", "2022", "11011", "보통주", 1_200, date(2022, 12, 31), date(2023, 3, 8)),
    # 2024 사업연도 — 법인 줄('-')이 없는 보고서다. 배당성향은 앞 해 값이 아니라 빈 값이다.
    # 주당 배당(90,000)이 공개일 종가(75,500)보다 커 주당 배당도 빈 값이다(N-97 규칙 7).
    ("C05930", "2024", "11011", "보통주", 90_000, date(2024, 12, 31), date(2024, 1, 11)),
    # N-97 — 늦게 낸 2021 사업보고서(01-05)와 2024 3분기 보고서(01-10)의 분기 배당은 그날 최근
    # 사업보고서의 주당 배당(361 · 400)을 덮지 않는다.
    ("C05930", "2021", "11011", "보통주", 999, date(2021, 12, 31), date(2024, 1, 5)),
    ("C05930", "2024", "11014", "보통주", 100, date(2024, 9, 30), date(2024, 1, 10)),
    # 036220 — 2022 는 법인 줄 총액이 비었고 주당 배당도 없어 총액 0, 2023 은 주당 배당(100)만 적고
    # 총액을 비워 빈 값이다(규칙 9).
    ("C36220", "2022", "11011", "보통주", None, date(2022, 12, 31), date(2024, 1, 4)),
    ("C36220", "2022", "11011", "-", None, date(2022, 12, 31), date(2024, 1, 4)),
    ("C36220", "2023", "11011", "보통주", 100, date(2023, 12, 31), date(2024, 1, 9)),
    ("C36220", "2023", "11011", "-", None, date(2023, 12, 31), date(2024, 1, 9)),
    # N-97 — 2023 은 보통주 줄이 둘이라 큰 값(120)이다. 2024(01-11)는 종류를 못 읽는 이름뿐이라
    # 중간 배당 합(50)에 나머지 줄의 최댓값(70)을 더한다.
    ("C36220", "2023", "11011", "보통주(소액주주)", 120, date(2023, 12, 31), date(2024, 1, 9)),
    ("C36220", "2024", "11011", "중간배당", 50, date(2024, 12, 31), date(2024, 1, 11)),
    ("C36220", "2024", "11011", "기말배당", 70, date(2024, 12, 31), date(2024, 1, 11)),
    # 000660 2023 — 총액이 그날 시가총액보다 커 단위 오류로 빈 값이다(규칙 11)
    ("C00660", "2023", "11011", "-", None, date(2023, 12, 31), date(2024, 1, 9)),
    # N-97 — 2023 은 우선주에만 주당 배당을 적었다. 보통주는 배당이 없던 해라 0 이다.
    ("C00660", "2023", "11011", "우선주", 300, date(2023, 12, 31), date(2024, 1, 9)),
]
# 현금배당금총액·성향은 법인 축이라 원장이 `-` 줄에만 싣는다. 보통주 줄의 값(111 · 1.0)은 그 규칙을
# 가르는 미끼다. 000660 의 2022 보고서에는 `-` 줄이 없어 성향이 빈 값이다.
WB_DIVIDEND_TOTALS: dict[tuple[str, str, str], tuple[float | None, float | None]] = {
    ("C05930", "2022", "-"): (9_000_000_000, 20.5),
    ("C05930", "2022", "보통주"): (111, 1.0),
    ("C05930", "2023", "-"): (10_000_000_000, 25.0),
    ("C00660", "2023", "-"): (1_000_000_000_000_000, None),
}
# 사업보고서 지분 표(S15)는 한 보고서가 주주마다 여러 줄이다. 원장 뷰 `v_holder_annual` 이 그날까지
# 공개된 가장 최근 사업연도 보고서를 먼저 고르고 그 안에서 보통주 줄을 더한다.
#   005930 — 2021 사업보고서를 01-05 에 늦게 냈다(옛 연도라 최신 값을 덮으면 안 된다). 2024 보고서
#            (01-11)는 둘째 줄부터 같음표라 합이 빈다(규칙 3).
#   000660 — 2021 · 2022 사업보고서를 같은 날(01-04) 냈다(최근 해만 남는다). 2023 사업보고서는 두
#            판(01-08 · 01-10)이 주주 줄을 나눠 실어 두 판 모두 빈 값이다(규칙 2).
#   036220 — 2023 사업보고서(01-09)에 종류가 '-' 인 빈 줄뿐이라 빈 값이다(규칙 1).
_OWNERSHIP_2022 = date(2023, 3, 7)
_STALE_OLD_YEAR = date(2024, 1, 5)
_SAME_DAY_YEARS = date(2024, 1, 4)
WB_OWNERSHIP_ROWS: list[OwnershipRow] = [
    # 2022 — 보통주 줄 합 10 + 5 + 0.5 = 15.5. 의결권이 막힌 보통주(상호주) 줄도 이름에
    # '보통'이 있어 더한다. 우선주 · 종류주식 · DR · 보통주 외 주식 줄은 보통주가 아닌 것이
    # 분명해 그냥 빠진다.
    ("C05930", "2022", "11011", "이대주", "보통주", 10.0, _OWNERSHIP_2022),
    ("C05930", "2022", "11011", "이특수", "보통 주", 5.0, _OWNERSHIP_2022),
    ("C05930", "2022", "11011", "이대주", "우선주", 1.0, _OWNERSHIP_2022),
    ("C05930", "2022", "11011", "재단", "의결권없는주식(보통주)", 0.5, _OWNERSHIP_2022),
    ("C05930", "2022", "11011", "계열사", "보통주외의주식", 0.25, _OWNERSHIP_2022),
    ("C05930", "2022", "11011", "이우선", "종류주식", 3.0, _OWNERSHIP_2022),
    ("C05930", "2022", "11011", "해외", "증권예탁증권(DR)", 2.0, _OWNERSHIP_2022),
    # 분기보고서는 읽지 않는다
    ("C05930", "2023", "11014", "이대주", "보통주", 50.0, date(2024, 1, 4)),
    ("C05930", "2021", "11011", "이대주", "보통주", 99.0, _STALE_OLD_YEAR),
    # 2023 — 12 + 4 = 16, 01-09 공개 → 01-10 부터
    ("C05930", "2023", "11011", "이대주", "보통주", 12.0, date(2024, 1, 9)),
    ("C05930", "2023", "11011", "이특수", "의결권있는주식", 4.0, date(2024, 1, 9)),
    # 2024 — 같음표 줄에 5 가 남아 합(20)을 내지 않는다. 창이 1월이라 손 픽스처의 2024 보고서는
    # 공개일이 결산일보다 앞선다 — 뷰는 사업연도와 공개일로 고르고 결산일을 쓰지 않는다.
    ("C05930", "2024", "11011", "이대주", "보통주", 20.0, date(2024, 1, 11)),
    ("C05930", "2024", "11011", "이특수", "〃", 5.0, date(2024, 1, 11)),
    ("C00660", "2021", "11011", "최대주", "보통주", 30.0, _SAME_DAY_YEARS),
    ("C00660", "2021", "11011", "최특수", "보통주", 5.0, _SAME_DAY_YEARS),
    ("C00660", "2022", "11011", "최대주", "보통주", 20.0, _SAME_DAY_YEARS),
    ("C00660", "2022", "11011", "최특수", "보통주", 3.0, _SAME_DAY_YEARS),
    ("C00660", "2023", "11011", "최대주", "보통주", 18.0, date(2024, 1, 8)),
    ("C00660", "2023", "11011", "최특수", "보통주", 6.0, date(2024, 1, 10)),
    ("C36220", "2022", "11011", "정대주", "보통주", 40.0, _SAME_DAY_YEARS),
    ("C36220", "2023", "11011", "-", "-", None, date(2024, 1, 9)),
]
# 사업보고서 자사주 · 주식 총수 표(S16) — 원장 뷰 `v_treasury_annual` · `v_shares_annual`(N-94)이
# 지분과 같은 보고서 고르기 뒤 표마다 규칙을 건다. 셀은 (기초, 취득, 처분, 소각, 기말)이다.
_NONE5 = (None, None, None, None, None)
WB_TREASURY_ROWS: list[TreasuryRow] = [
    # 005930 2022 — 처분 −12 · 소각 −20 은 크기로 읽는다(규칙 4 — 같은 크기의 양수 처분 줄이 없어
    # N-98 짝 지우기에 걸리지 않는다). 신탁이 판 70 가운데 회사로 옮긴 40 은 새 매수도 처분도
    # 아니다(규칙 5). 취득 100 + 50 + 40 + 5 − 40 = 155, 처분 12 + 70 + 10 − 40 = 52, 소각 20.
    # 소계 · 빈 줄('-') · 우선주 줄은 더하지 않는다.
    ("C05930", "2022", "11011", "장내직접취득", "보통주", (0, 100, -12, 0, 88), _OWNERSHIP_2022),
    ("C05930", "2022", "11011", "소계", "보통주", (0, 100, -12, 0, 88), _OWNERSHIP_2022),
    ("C05930", "2022", "11011", "수탁자보유물량", "보통주", (20, 50, 70, 0, 0), _OWNERSHIP_2022),
    ("C05930", "2022", "11011", "현물보유량", "보통주", (0, 40, 10, -20, 10), _OWNERSHIP_2022),
    ("C05930", "2022", "11011", "기타취득", "보통주", (0, 5, 0, 0, 5), _OWNERSHIP_2022),
    ("C05930", "2022", "11011", "-", "보통주", (999, 999, 999, 999, 999), _OWNERSHIP_2022),
    ("C05930", "2022", "11011", "장내직접취득", "우선주", (0, 7, 7, 7, 0), _OWNERSHIP_2022),
    # 분기보고서는 읽지 않는다
    ("C05930", "2023", "11014", "장내직접취득", "보통주", (0, 77, 0, 0, 77), date(2024, 1, 4)),
    # 005930 2023 — 신탁 줄이 통째로 비었고 전년 신탁 기말이 0 이라 현물보유량 취득 300 은 새로 산
    # 주식이다(규칙 5). 읽을 잎 줄이 있으니 빈 칸은 0 이다(규칙 6).
    ("C05930", "2023", "11011", "수탁자보유물량", "보통주", _NONE5, date(2024, 1, 9)),
    ("C05930", "2023", "11011", "현물보유량", "보통주", (10, 300, None, None, 310),
     date(2024, 1, 9)),
    ("C05930", "2023", "11011", "장내직접취득", "보통주", _NONE5, date(2024, 1, 9)),
    # 005930 2024 — 종류가 같음표('〃')인 줄에 수량이 남아 세 칸 모두 빈 값이다(규칙 3)
    ("C05930", "2024", "11011", "장내직접취득", "보통주", (310, 7, 0, 0, 317), date(2024, 1, 11)),
    ("C05930", "2024", "11011", "기타취득", "〃", (0, 3, 0, 0, 3), date(2024, 1, 11)),
    # 000660 2023 — 두 판(01-08 · 01-10)이 줄을 나눠 실어 두 판 모두 빈 값이다(규칙 2).
    # 2024(01-11)는 표가 빈 줄뿐인데 주식 총수 표의 자기주식수(2023 판 50)가 있어 빈 값이다
    # (규칙 7) — 앞 판 값으로 돌아가지 않는다(규칙 1).
    ("C00660", "2023", "11011", "장내직접취득", "보통주", (0, 300, 0, 0, 300), date(2024, 1, 8)),
    ("C00660", "2023", "11011", "기타취득", "보통주", (0, 20, 0, 0, 20), date(2024, 1, 10)),
    ("C00660", "2024", "11011", "-", "-", _NONE5, date(2024, 1, 11)),
    # 036220 2022 — 표가 빈 줄뿐이고 자기주식수가 올해 0 · 전년 없음이라 세 칸 모두 0 이다(규칙 7).
    # 2023 — 취득 2,000,000 이 그날 상장주식수 1,000,000 보다 커 단위 오류로 빈 값이다(규칙 12).
    ("C36220", "2022", "11011", "-", "-", _NONE5, _SAME_DAY_YEARS),
    ("C36220", "2023", "11011", "장내직접취득", "보통주", (0, 2_000_000, 0, 0, 2_000_000),
     date(2024, 1, 9)),
]
WB_SHARES_ROWS: list[SharesRow] = [
    # 005930 2022 — 보통주 줄 하나만 읽는다(우선주 · 합계 · 비고 줄은 아니다)
    ("C05930", "2022", "11011", "보통주", 1_000, 100, 900, _OWNERSHIP_2022),
    ("C05930", "2022", "11011", "우선주", 200, 0, 200, _OWNERSHIP_2022),
    ("C05930", "2022", "11011", "합계", 1_200, 100, 1_100, _OWNERSHIP_2022),
    ("C05930", "2022", "11011", "비고", None, None, None, _OWNERSHIP_2022),
    # 005930 2023 — 자기주식수가 '-' 이고 유통 = 발행이라 0 이다(규칙 8)
    ("C05930", "2023", "11011", "보통주", 1_000, None, 1_000, date(2024, 1, 9)),
    # 000660 2022 — 발행 · 유통을 상장주식수(728,002,365)의 100만 배로 적었다(규칙 10)
    ("C00660", "2022", "11011", "보통주", 728_002_365_000_000, 0, 728_002_365_000_000,
     _SAME_DAY_YEARS),
    ("C00660", "2023", "11011", "보통주", 728_002_365, 50, 728_002_315, date(2024, 1, 8)),
    # 036220 — 2023 사업보고서(01-09)는 '비고' 줄뿐이라 빈 값이다(규칙 1, 옛 해로 돌아가지 않는다)
    ("C36220", "2022", "11011", "보통주", 1_000_000, 0, 1_000_000, _SAME_DAY_YEARS),
    ("C36220", "2023", "11011", "비고", None, None, None, date(2024, 1, 9)),
]
# 000660 무상증자 — 01-02 공시, 권리락일 01-04. 원장 뷰 `v_credit_balance` 가 권리락일부터
# 신용잔고를 가린다(#249).
WB_BONUS_EX = date(2024, 1, 4)
WB_EVENT_ROWS: list[CorpEventRow] = [
    # 같은 공시일 2건 → 합 1,500,000
    ("E1", "005930", "treasury_buy", date(2024, 1, 5), date(2024, 1, 5), 1_000_000),
    ("E2", "005930", "treasury_buy", date(2024, 1, 5), date(2024, 1, 5), 500_000),
    # 유형이 다른 행은 event.buyback_amount 에 섞이지 않는다
    ("E3", "005930", "split", date(2024, 1, 8), date(2024, 1, 8), None),
    ("E4", "000660", "treasury_buy", date(2023, 12, 27), date(2023, 12, 27), 2_000_000),
    ("E5", "000660", "bonus", date(2024, 1, 2), WB_BONUS_EX, None),
]
# 격자 3테이블(S08~S10) — 셀 종류 5갈래를 한 창 안에서 다 낸다.
#   measured + 값       → OBSERVED      · measured + 0      → OBSERVED(진짜 0)
#   src_omitted (NULL)  → MISSING(수급·신용), 값 0 의 SOURCE_OMITTED_ZERO(키움 공매도, #371)
#   empty_response      → MISSING
#   not_collected(NULL) → NOT_COLLECTED
# 01-12 에는 아무 행도 없다 — 격자 원천은 행이 없으면 셀 자체를 내지 않는다(합성 금지).
WB_FLOW_ROWS: list[FlowRow] = [
    # 같은 셀에 두 원천 — 어댑터 pick_order 가 키움을 고른다(KIS 값 9,999 가 나오면 안 된다)
    ("005930", WB_SPLIT_DATE, "kiwoom", 3_000_000, -1_000_000, -2_000_000, ("measured", "none")),
    ("005930", WB_SPLIT_DATE, "kis", 9_999, 9_999, 9_999, ("measured", "none")),
    ("005930", date(2024, 1, 9), "kiwoom", None, None, None, ("src_omitted", "shard_done")),
    ("005930", WB_HALT_DATE, None, None, None, None, ("not_collected", "none")),
    ("005930", date(2024, 1, 11), "kiwoom", 0, 0, 0, ("measured", "none")),
    # 키움이 없는 셀은 KIS 단독 행이다(원천이 상보적이라 셀당 행은 여전히 하나)
    ("000660", WB_SPLIT_DATE, "kis", 500_000, -200_000, -300_000, ("measured", "none")),
    ("000660", date(2024, 1, 9), "kiwoom", None, None, None, ("empty_response", "shard_empty")),
]
# 사모펀드 순매수(`samo_fund_krw`) — `WB_FLOW_ROWS` 순서. KIS 행 값(9,999)은 키움 행에 가려야 한다
WB_FLOW_SAMO: list[float | None] = [2_000_000, 9_999, None, None, 0.0, -700_000, None]
WB_SHORT_ROWS: list[ShortRow] = [
    ("005930", WB_SPLIT_DATE, 1_000, 70_000_000, None,
     ("measured", "shard_done"), ("not_collected", "none")),
    ("005930", date(2024, 1, 9), None, None, 12_345,
     ("src_omitted", "shard_done"), ("measured", "unit_ok")),
    # 대차 잔고 음수는 원장 값 그대로 보존한다(GAP-04)
    ("005930", WB_HALT_DATE, None, None, -50,
     ("empty_response", "shard_empty"), ("measured", "unit_ok")),
    ("000660", WB_SPLIT_DATE, 2_000, 100_000_000, 7_000,
     ("measured", "shard_done"), ("measured", "unit_ok")),
    # 대차의 src_omitted — 잔고라 원천이 행을 뺐다고 0 이 되지 않는다(#371 리뷰 P3-1)
    ("000660", date(2024, 1, 9), None, None, None,
     ("not_collected", "none"), ("src_omitted", "shard_done")),
]
# 신용잔고 랙은 원장처럼 3세션이다(이슈 #246). 행을 01-04~01-09 에 두어 랙 뒤에 보이는 세션이
# 01-09~01-12 로 캘린더 안에 들어오게 한다.
WB_CREDIT_ROWS: list[CreditRow] = [
    ("005930", date(2024, 1, 4), 8_359_855, ("measured", "unit_ok")),
    ("005930", date(2024, 1, 5), None, ("src_omitted", "unit_ok")),
    ("005930", date(2024, 1, 8), None, ("not_collected", "none")),
    # 잔고 > 상장주식수로 격리된 원장 행의 자리 — 셀은 남고 종류는 empty_response 다(결정 9)
    ("005930", date(2024, 1, 9), None, ("empty_response", "unit_ok")),
    # 000660 은 권리락일(01-04)부터 무상증자 척도 창이다 — 원장 값 1,234 는 뷰가 가리고, 창 안에서
    # 원래 값이 없던 행(01-05 not_collected)은 사유를 그대로 둔 채 가림 표시만 선다
    ("000660", date(2024, 1, 3), 1_200, ("measured", "unit_ok")),
    ("000660", WB_BONUS_EX, 1_234, ("measured", "unit_ok")),
    ("000660", date(2024, 1, 5), None, ("not_collected", "none")),
]
WB_HOLDER_ROWS: list[HolderRow] = [
    ("H1", "elestock", "홍길동", "C05930", 1_000, date(2024, 1, 9)),
    ("H1", "elestock", "김철수", "C05930", -400, date(2024, 1, 9)),
    # majorstock 축은 event.insider_net_buy 에 섞이지 않는다
    ("H2", "majorstock", "국민연금", "C05930", 99_999, date(2024, 1, 9)),
    # 값이 결측인 보고 하나뿐 → 합도 결측(MISSING)
    ("H3", "elestock", "박영희", "C00660", None, date(2024, 1, 4)),
    # 한 보고서(H4)에 함께 실린 두 보고자는 같은 주식을 보고한 것이라 한 번만 센다.
    # 다른 보고서(H5)의 같은 수량은 임원 각자의 주식이라 더한다(N-115): 300 + 300
    ("H4", "elestock", "가법인", "C35420", 300, date(2024, 1, 5)),
    ("H4", "elestock", "나법인", "C35420", 300, date(2024, 1, 5)),
    ("H5", "elestock", "다임원", "C35420", 300, date(2024, 1, 5)),
]


# ── N-104 손 픽스처 ─────────────────────────────────────────────────────────────
# 시장 - 035420 은 01-08 에 코스닥에서 코스피로 옮긴다. ETF 는 시장 칸이 비어 있다.
WB_MARKET_MOVE = WB_SPLIT_DATE
WB_MARKET = {"005930": "KOSPI", "005935": "KOSPI", "000660": "KOSPI", "036220": "KOSDAQ",
             "069500": None}
# 036220 은 재상장 구간이 관리종목이고, 01-09 에 상장폐지 신호가 켜진다
# 관리종목 근거 - 코스닥은 소속부로 잰 값(measured), 코스피는 공시 창 추정(derived_kospi_window)
# 이지만 000660 은 마스터로 잰 값이다(원장 2026-09-01 ~ 처럼). ETF 는 관례상 거짓(convention).
WB_ADMIN_MEASURED_KOSPI = "000660"


def wb_admin_basis(ticker: str, market: str | None) -> str:
    if market is None:
        return "convention"
    if market == "KOSDAQ" or ticker == WB_ADMIN_MEASURED_KOSPI:
        return "measured"
    return "derived_kospi_window"


WB_DELIST_SIGNAL = ("036220", date(2024, 1, 9))
# 지수 종가 - 코스피는 01-09 행이 빠졌다(그날과 다음 날 수익률이 빈 값)
WB_KOSPI_GAP = date(2024, 1, 9)
WB_INDEX_CLOSES = {
    "코스피": [(d, 2_000.0 + 10 * i) for i, d in enumerate(WB_SESSIONS) if d != WB_KOSPI_GAP],
    "코스닥": [(d, 800.0 - 4 * i) for i, d in enumerate(WB_SESSIONS)],
}
# 감사의견 - 005930 2023 사업보고서는 당기 적정(전기 한정 줄은 보지 않는다), 000660 2022 는 당기
# 한정, 036220 2023 은 당기 의견을 분류하지 못해 빈 값이다.
WB_AUDIT_ROWS: list[AuditRow] = [
    ("C05930", "2023", "제55기(당기)", "R05930FY", date(2024, 1, 4), "적정"),
    ("C05930", "2023", "제54기(전기)", "R05930FY", date(2024, 1, 4), "한정"),
    # 기수 이름에 당기와 전기가 함께 든 줄은 당기 줄이 아니다
    ("C05930", "2023", "제55기(당기) 및 제54기(전기)", "R05930FY", date(2024, 1, 4), "한정"),
    ("C00660", "2022", "제75기(당기)", "R00660FY22", date(2023, 3, 10), "한정"),
    ("C36220", "2023", "제10기(당기)", "R36220FY", date(2024, 1, 9), None),
]
# 정기보고서 지연일 - 접수번호 → (정정 여부, 지연일). 000660 1분기 정정본은 읽지 않는다.
WB_DISCLOSURE_DELAY: dict[str, tuple[bool, int]] = {
    "R05930Q1_22": (False, -2), "R05930Q2_22": (False, -1), "R05930Q3_22": (False, -1),
    "R05930FY22": (False, -16), "R05930Q1": (False, 0), "R05930Q2": (False, 0),
    "R05930Q3": (False, 0), "R05930FY": (False, -86), "R00660Q1C": (True, 99),
    "R00660Q2": (False, 0), "R36220FY": (False, 3),
}
# 036220 은 같은 날 원본을 하나 더 냈다(지연 1) - 같은 날 원본이 여럿이면 지연이 큰 쪽(3)을 읽는다
WB_DELAY_SAME_DAY: DisclosureRow = ("R36220FYB", None, "C36220", date(2024, 1, 9), False, 1)


def wb_close(ticker: str, session: date) -> float:
    """손계산 가능한 종가: base + 500 × 세션 index, 000660 은 분할일부터 절반, 035420 은 층 이동
    (`WB_INCONSISTENT`)부터 `WB_LEVEL_SHIFT` 배."""
    index = WB_SESSIONS.index(session)
    close = WB_BASE_CLOSE[ticker] + 500 * index
    if ticker == "000660" and session >= WB_SPLIT_DATE:
        close = close // 2
    if ticker == "035420" and session >= WB_INCONSISTENT:
        close *= WB_LEVEL_SHIFT
    return float(close)


# 035420 층 이동일의 KRX 기준가 — 앞 행(01-10 정지일) 종가 205,000 의 `WB_LEVEL_SHIFT` 배.
# 직전 거래 종가(01-09) 204,500 이 분모면 비가 0.1 이 아니라 0.09976 이다
WB_LEVEL_SHIFT_BASE = WB_LEVEL_SHIFT * wb_close("035420", WB_HALT_DATE)


# ── WISE 3표(원장 S26, #608) ────────────────────────────────────────────────────
# 열은 어댑터 선언이 읽는 것만 둔다(실물 표의 일부). 수집이 해를 넘겨(2023-12 → 2024-01) 결산기
# 고르기(`fy_rank`) 경계가 드러난다. 가용일은 원장처럼 수집 시각으로 센 지식 세션이다
# (`WB_WISE_KNOWLEDGE`): 장 뒤 수집은 그 세션, 장 전 수집(01-03·01-06 토·01-08)은 직전 세션 —
# 01-06·01-08 수집은 둘 다 01-05(금) 지식이라 늦은 01-08 수집이 이긴다.
WB_WISE_FIELDS = (
    *(
        f"wise.consensus_{metric}{suffix}"
        for metric in ("op", "ni", "revenue", "eps", "bps", "roe", "per", "pbr", "recommendation")
        for suffix in ("", "_1w_ago", "_1m_ago", "_3m_ago")
    ),
    "wise.fy0_op_estimate",
    "wise.fy0_ni_estimate",
    "wise.per",
    "wise.pbr",
    "wise.dividend_yield",
)
WB_WISE_MATRIX_FETCHES = (
    date(2023, 12, 28), date(2024, 1, 3), date(2024, 1, 4), date(2024, 1, 6), date(2024, 1, 8)
)
# 수집일 → 지식 세션(원장 S26 `available_date`). 장 뒤(18:05) 수집은 그 세션, 장 전(06:00)
# 수집은 직전 세션.
WB_WISE_KNOWLEDGE = {
    date(2023, 12, 27): date(2023, 12, 27),
    date(2023, 12, 28): date(2023, 12, 28),
    date(2024, 1, 3): date(2024, 1, 2),
    date(2024, 1, 4): date(2024, 1, 4),
    date(2024, 1, 6): date(2024, 1, 5),
    date(2024, 1, 8): date(2024, 1, 5),
}
WB_WISE_MATRIX_BASE = {"121500": 1000.0, "122710": 500.0,
                       # N-104 - 매출액 · EPS · BPS · ROE · PER · PBR · 투자의견 점수
                       "121000": 3000.0, "312000": 50.0, "314000": 400.0, "211500": 12.0,
                       "382000": 8.0, "382400": 2.0, "610100": 4.0}
WB_WISE_TARGET_OFFSET = {"202312": 0.0, "202412": 100.0}
WB_WISE_LOOKBACKS = {"1": "current", "2": "1w", "3": "1m", "4": "3m", "5": "1y"}
WB_WISE_LOOKBACK_OFFSET = {"current": 0.0, "1w": -1.0, "1m": -2.0, "3m": -3.0, "1y": -4.0}
# WISE 는 그 비교 시점에 컨센서스가 없으면 0 을 준다 - 01-04 수집분 매출 3개월 전 값(N-104 리뷰)
WB_WISE_ZERO = ("121000", "3m", date(2024, 1, 4))


def wb_wise_matrix_value(acc_cd: str, target: str, lookback: str, fetched: date) -> float:
    """손 픽스처 매트릭스 값 — 계정·결산기·비교 시점·수집 차수에서 정해진다."""
    return (
        WB_WISE_MATRIX_BASE[acc_cd]
        + WB_WISE_TARGET_OFFSET[target]
        + WB_WISE_LOOKBACK_OFFSET[lookback]
        + 10.0 * WB_WISE_MATRIX_FETCHES.index(fetched)
    )


# (수집일, 결산기, 구분, 영업이익, 순이익) — 01-04 수집분에는 2024/12 추정이 없다(추정 소멸)
WB_WISE_ANNUAL_ROWS: list[tuple[date, str, str, float, float]] = [
    (date(2023, 12, 28), "202212", "A", 800.0, 300.0),
    (date(2023, 12, 28), "202312", "E", 900.0, 400.0),
    (date(2023, 12, 28), "202412", "E", 950.0, 450.0),
    (date(2024, 1, 3), "202412", "E", 960.0, 460.0),
    (date(2024, 1, 3), "202512", "E", 990.0, 490.0),
    (date(2024, 1, 4), "202512", "E", 995.0, 495.0),
]
# cF4002 판 두 개 — (수집일, 계정, 마지막 실적 12월 값). 추정(E) 열에는 다른 값을 둔다.
WB_WISE_RATIO_ROWS: list[tuple[date, str, float]] = [
    (date(2023, 12, 27), "382100", 10.0),
    (date(2023, 12, 27), "382500", 1.5),
    (date(2023, 12, 27), "431800", 2.0),
    (date(2024, 1, 4), "382100", 11.0),
    (date(2024, 1, 4), "382500", 1.6),
    (date(2024, 1, 4), "431800", 2.1),
]
WB_WISE_ESTIMATE_COLUMN = -99.0


def _wise_fy_rank(fetched: date, target: str) -> int | None:
    month = f"{fetched.year}{fetched.month:02d}"
    upcoming = sorted(t for t in WB_WISE_TARGET_OFFSET if t >= month)
    return upcoming.index(target) + 1 if target in upcoming else None


def wise_matrix_table() -> pa.Table:
    """`consensus_matrix`(S26) 중 어댑터가 읽는 열 — 005930 한 종목."""
    rows = [
        (fetched, target, acc_cd, idx)
        for fetched in WB_WISE_MATRIX_FETCHES
        for target in WB_WISE_TARGET_OFFSET
        for acc_cd in WB_WISE_MATRIX_BASE
        for idx in WB_WISE_LOOKBACKS
    ]
    return pa.table(
        {
            "ticker": ["005930"] * len(rows),
            "fetched_date": pa.array([r[0] for r in rows], pa.date32()),
            "target_period": [r[1] for r in rows],
            "acc_cd": [r[2] for r in rows],
            "lookback_idx": [r[3] for r in rows],
            "lookback": [WB_WISE_LOOKBACKS[r[3]] for r in rows],
            # WISE 기준일 라벨은 수집일 전 거래일이다 — 손 픽스처는 하루 전 달력일로 둔다
            "base_date": pa.array(
                [date.fromordinal(r[0].toordinal() - 1) for r in rows], pa.date32()
            ),
            "value": _decimal(
                [
                    0.0
                    if (r[2], WB_WISE_LOOKBACKS[r[3]], r[0]) == WB_WISE_ZERO
                    else wb_wise_matrix_value(r[2], r[1], WB_WISE_LOOKBACKS[r[3]], r[0])
                    for r in rows
                ],
                pa.decimal128(24, 6),
            ),
            "fy_rank": pa.array([_wise_fy_rank(r[0], r[1]) for r in rows], pa.int64()),
            "available_date": pa.array([WB_WISE_KNOWLEDGE[r[0]] for r in rows], pa.date32()),
            "available_basis": ["derived"] * len(rows),
        }
    )


def wise_annual_table() -> pa.Table:
    """`consensus_annual`(S26) 중 어댑터가 읽는 열 — 005930 한 종목."""
    rows = WB_WISE_ANNUAL_ROWS
    return pa.table(
        {
            "ticker": ["005930"] * len(rows),
            "fetched_date": pa.array([r[0] for r in rows], pa.date32()),
            "period_label": [f"{r[1][:4]}.{r[1][4:]}({r[2]})" for r in rows],
            "period": [r[1] for r in rows],
            "period_kind": [r[2] for r in rows],
            "op": _decimal([r[3] for r in rows], pa.decimal128(20, 4)),
            "ni": _decimal([r[4] for r in rows], pa.decimal128(20, 4)),
            "available_date": pa.array([WB_WISE_KNOWLEDGE[r[0]] for r in rows], pa.date32()),
            "available_basis": ["derived"] * len(rows),
        }
    )


def wise_ratio_table() -> pa.Table:
    """`fin_ratio_wise`(S26) — cF4002 연간 열 6개(과거 5기 + 추정 1기)를 편 행. 005930 한 종목."""
    years = [*range(2018, 2023), 2023]
    rows = [
        (fetched, seq, accode, slot, value)
        for seq, (fetched, accode, value) in enumerate(WB_WISE_RATIO_ROWS)
        for slot in range(1, 7)
    ]
    return pa.table(
        {
            "ticker": ["005930"] * len(rows),
            "fetched_date": pa.array([r[0] for r in rows], pa.date32()),
            "seq": pa.array([r[1] for r in rows], pa.int32()),
            "slot": pa.array([r[3] for r in rows], pa.int32()),
            "accode": [r[2] for r in rows],
            "period_label": [
                f"{years[r[3] - 1]}/12{'(E)' if r[3] == 6 else ''}(IFRS연결)" for r in rows
            ],
            "period": [f"{years[r[3] - 1]}12" for r in rows],
            "is_estimate": [r[3] == 6 for r in rows],
            "value": _decimal(
                [
                    WB_WISE_ESTIMATE_COLUMN if r[3] == 6 else r[4] if r[3] == 5 else 0.0
                    for r in rows
                ],
                pa.decimal128(38, 6),
            ),
            "available_date": pa.array([WB_WISE_KNOWLEDGE[r[0]] for r in rows], pa.date32()),
            "available_basis": ["derived"] * len(rows),
        }
    )


# `dataset_profile`(S19) 이 확정한 필드별 공개시차 — 서버 실측 모양 그대로다(랙 0 은 장중 가격
# 축, 신용잔고는 실입수 기준 3세션, 나머지는 1세션). 어댑터는 이 표를 정본으로 읽고, 표가 없을
# 때만 원천 상수로 폴백한다. 원장 선언과 같은지는 `tests/contract/test_equity_fallback_lag.py` 가
# 본다(이슈 #246).
WB_PROFILE_LAG_THREE = ("credit.margin_balance",)
# 사업보고서 뷰(`v_holder_annual` · `v_dividend_annual` · `v_shares_annual` ·
# `v_treasury_annual`)에서 여는 필드 — 접수일 다음 세션부터 쓴다
WB_REPORT_FIELDS = (
    "event.largest_holder_stake",
    "event.dividend_payout",
    "event.dividend_total",
    "event.treasury_acquired",
    "event.treasury_disposed",
    "event.treasury_retired",
    "financial.shares_issued",
    "financial.shares_treasury",
    "financial.shares_distributed",
    "event.largest_holder_max_stake",
    "event.audit_non_clean",
)
WB_PROFILE_LAG_ZERO = (
    "price.close",
    "price.open",
    "price.high",
    "price.low",
    "price.volume",
    "price.trading_value",
    "price.adj_close",
)
# N-104 - 시장 지수(`market_index=True` 루트에서만 원천이 선다)와 나머지 새 필드
WB_INDEX_FIELDS = (
    "benchmark.own_market_return",
    "benchmark.kospi_close",
    "benchmark.kosdaq_close",
)
WB_N104_FIELDS = (
    "universe.listing_age_days",
    "universe.is_kospi",
    "universe.is_admin",
    "universe.has_delist_signal",
    *(
        f"flow.{key}_net_buy"
        for key in ("financial_investment", "investment_trust", "insurance", "other_financial",
                    "bank", "government", "other_corporation", "other_foreign")
    ),
    "event.disclosure_delay_days",
    "consensus.forward_op",
    "consensus.forward_ni",
)
WB_PROFILE_FIELDS = (
    *WB_PROFILE_LAG_ZERO,
    "price.market_cap",
    "price.shares_outstanding",
    "financial.revenue",
    "financial.gross_profit",
    "financial.operating_income",
    "financial.net_income",
    "financial.operating_cash_flow",
    "financial.total_assets",
    "financial.total_liabilities",
    "financial.book_equity",
    "consensus.forward_eps",
    "consensus.forward_eps_period",
    "consensus.forward_eps_fy2",
    "consensus.forward_eps_fy2_period",
    "consensus.forward_sales",
    "consensus.eps_dispersion",
    "consensus.target_price",
    "consensus.recommendation",
    "consensus.analyst_count",
    "flow.foreign_net_buy",
    "flow.foreign_ownership",
    "flow.foreign_limit_exhaustion",
    "flow.pension_net_buy",
    "flow.institution_net_buy",
    "flow.retail_net_buy",
    "flow.private_fund_net_buy",
    "short.short_sale_volume",
    "short.short_sale_value",
    "short.borrowed_quantity",
    "credit.margin_balance",
    "event.dividend_per_share",
    "event.buyback_amount",
    "event.insider_net_buy",
    *WB_REPORT_FIELDS,
    *WB_WISE_FIELDS,
    *WB_INDEX_FIELDS,
    *WB_N104_FIELDS,
)
# 매크로 계열 손 픽스처(원장 S28, N-111) — (series_id, freq, 기간 날짜, 공개된 한국 날짜, 값).
# 값은 지어낸 것이다. 거래소 파생(vkospi)은 다음 날 공개, 한국은행 일별(ktb3y)은 그날 공개, 월 통계
# (cpi)는 기간 끝 + 10일 공개다.
WB_MACRO_ROWS: list[tuple[str, str, date, date, float]] = [
    *(("vkospi", "D", day, nxt, 14.0 + 0.5 * i)
      for i, (day, nxt) in enumerate(zip(WB_SESSIONS[4:-1], WB_SESSIONS[5:], strict=True))),
    *(("ktb3y", "D", day, day, 3.20 + 0.01 * i) for i, day in enumerate(WB_SESSIONS[4:])),
    ("cpi", "M", date(2023, 11, 30), date(2023, 12, 10), 112.0),
    ("cpi", "M", date(2023, 12, 31), date(2024, 1, 10), 113.0),
]


WB_PROFILE_ROWS = [
    (
        field_id,
        0 if field_id in (*WB_PROFILE_LAG_ZERO, *WB_INDEX_FIELDS)
        else 3 if field_id in WB_PROFILE_LAG_THREE else 1,
        "session_close" if field_id in (*WB_PROFILE_LAG_ZERO, *WB_INDEX_FIELDS)
        else "next_session_open",
    )
    for field_id in WB_PROFILE_FIELDS
]


def build_workbench_root(
    root: Path,
    *,
    catalog: bool = True,
    profile: bool = True,
    extra_factor_rows: list[FactorRow] | None = None,
    evening_session: date | None = None,
    invalid_ohlc: tuple[str, date] | None = None,
    inconsistent_ohlc: tuple[str, date] | None = None,
    profile_rows: Sequence[tuple[str, int | None, str]] | None = None,
    extra_policy_rows: list[PolicyRow] | None = None,
    wise: bool = True,
    market_index: bool = False,
    macro: bool = True,
) -> Path:
    """워크벤치 어댑터 손 픽스처 equity_root 를 만든다.

    `catalog=False` 면 equity.duckdb 없음, `profile=False` 면 `dataset_profile` 없음
    (어댑터가 원천 상수로 폴백하는 구판 루트). `extra_factor_rows` 는 `adj_factor` 에 덧붙일
    사건 행(apply_date = available_date = effective_date, factor_source·apply_basis 는 ok 면
    mktcap_neutral·nominal, 아니면 no_price_match·unmatched). `extra_policy_rows` 는
    `universe_policy` 에 덧붙일 정책 행(멤버가 없는 정책 등)이다.

    `evening_session` 을 주면 e1.15.0 저녁 잠정판 모양이 된다 — `price_daily` 에 `basis` 컬럼이
    생기고 그 세션에 005930 잠정 행 1개(키움 종가·거래량만, OHL NULL)가 붙는다. 주지 않으면
    `basis` 컬럼 자체가 없는 옛 판 루트다.

    `invalid_ohlc=(ticker, session)` 을 주면 그 행이 거래 행(volume>0)인데 open 이 NULL 인 GAP-14
    모양이 된다(어댑터가 bar 로 내지 않는 무효 행). `inconsistent_ohlc=(ticker, session)` 은 값은 다
    있는데 high 가 종가보다 낮아 OHLC 가 서로 맞지 않는 무효 행이다(어댑터의 다른 무효 분기).

    `profile_rows` 를 주면 `dataset_profile` 을 그 행으로 쓴다(기본 `WB_PROFILE_ROWS`). 일부 필드의
    행만 빠진 대장을 만들 때 쓴다.

    `wise=False` 면 WISE 3표(원장 S26, #608)가 없는 옛 판 루트다. `macro=False` 면 매크로 계열 표
    (원장 S28, N-111)가 없는 판이다 — 실제 원장 사본이 아직 그렇다.
    `market_index=True` 면 코스피 · 코스닥 `index_daily` 를 더한다(N-104) - 기본은 지수 표가 없는
    루트다.
    """
    prices: list[PriceRow] = []
    universe: list[UniverseRow] = []
    state: list[UniverseState] = []
    for ticker, seq, first, last, _reason in WB_SPANS:
        for session in WB_SESSIONS:
            if not first <= session <= last:
                continue
            close = wb_close(ticker, session)
            halted = ticker in ("000660", "035420") and session == WB_HALT_DATE
            prices.append(
                (ticker, session, None, None, None, close, 0)
                if halted
                else (ticker, session, None, close + 200, close - 200, close, 1_000)
                if invalid_ohlc == (ticker, session)
                else (ticker, session, close - 100, close - 50, close - 200, close, 1_000)
                if inconsistent_ohlc == (ticker, session)
                else (ticker, session, close - 100, close + 200, close - 200, close, 1_000)
            )
            universe.append(
                (ticker, session, WB_SEC_TYPES[ticker], "suspended" if halted else "listed")
            )
            market = (
                ("KOSDAQ" if session < WB_MARKET_MOVE else "KOSPI")
                if ticker == "035420"
                else WB_MARKET[ticker]
            )
            state.append((
                market,
                ticker == "036220" and seq == 2,
                (ticker, session) == WB_DELIST_SIGNAL,
                (session - first).days,
                wb_admin_basis(ticker, market),
            ))
    price_basis: list[str] | None = None
    if evening_session is not None:
        # 저녁 잠정 행 — 키움 종가·거래량만 있고 OHL 은 NULL 이다(`sql/price_daily.sql:76-110`).
        # 파생 컬럼(value_krw·mktcap_krw)은 실물에서 NULL 이지만 이 경로가 읽는 것은
        # OHLC·volume_shr·price_kind·basis 뿐이라 픽스처는 그대로 둔다.
        price_basis = ["krx"] * len(prices) + ["evening"]
        prices.append(
            ("005930", evening_session, None, None, None,
             wb_close("005930", WB_SESSIONS[-1]) + 500, 1_000)
        )
    write_equity_table(root, "trading_calendar", calendar_table(list(WB_SESSIONS)))
    write_equity_table(root, "security_span", span_table(WB_SPANS))
    write_equity_table(
        root,
        "security",
        security_table(
            [(t, WB_SEC_TYPES[t]) for t in sorted(WB_SEC_TYPES)],
            names={"005930": "삼성전자", "000660": "SK하이닉스", "035420": "NAVER"},
        ),
    )
    write_equity_table(
        root,
        "price_daily",
        price_table(
            prices,
            shares_out=WB_SHARES,
            basis=price_basis,
            base_prices={("035420", WB_INCONSISTENT): WB_LEVEL_SHIFT_BASE},
        ),
        year_column="date",
    )
    write_equity_table(
        root, "universe_daily", universe_table(universe, state), year_column="date"
    )
    write_equity_table(
        root,
        "universe_policy",
        policy_table(
            [
                ("krx.all", "all", 1, "TRUE"),
                ("krx.common-stock", "common-stock", 1, "sec_type = 'common'"),
                ("krx.common-stock", "common-stock", 2, "status = 'listed'"),
                *(extra_policy_rows or []),
            ]
        ),
    )
    # (행, 공개일, factor_source, apply_basis) — 적용일은 행의 effective_date 다.
    factors: list[tuple[FactorRow, date, str, str]] = [
        (("000660", WB_SPLIT_DATE, "000660:split:2024-01-08", "split", 2.0, True),
         WB_SPLIT_DATE, "mktcap_neutral", "krx_base_price"),
        (("005930", date(2024, 1, 3), "005930:capred:2024-01-03", "capred", 1.0, False),
         date(2024, 1, 3), "no_share_change", "nominal"),
        # S06-2 KRX 기준가 원천 행 — corp_event 에 없어 유형을 모른다. 방향은
        # share_factor 가 정한다(서버 factor_ok 55행이 이 유형이다).
        (("036220", date(2024, 1, 9), "036220:krx_base:2024-01-09", "unknown_krx", 0.5, True),
         date(2024, 1, 9), "mktcap_neutral", "krx_base_price"),
        # 035420 — 원장 뷰 `v_adj_close` 가 가리는 조정 공백(#220). 기준가 재설정일에 다음 세션에야
        # 공개된 ok 계수와 계수를 못 낸 기준가 재설정은 적용일 행이 결측이고, unknown_price_only 는
        # 가리지 않는다.
        (("035420", date(2024, 1, 5), "035420:krx_base:2024-01-05", "unknown_price_only", 1.0,
          False), date(2024, 1, 8), "unknown_price_only", "krx_base_price"),
        (("035420", WB_LATE_FACTOR, "035420:krx_base:2024-01-09", "unknown_krx", 0.5, True),
         date(2024, 1, 10), "mktcap_neutral", "krx_base_price"),
        (("035420", WB_INCONSISTENT, "035420:capred:2024-01-11", "capred", 1.0, False),
         date(2024, 1, 12), "krx_base_inconsistent", "krx_base_price"),
        *((row, row[1], "mktcap_neutral", "nominal") if row[5]
          else (row, row[1], "no_price_match", "unmatched")
          for row in extra_factor_rows or []),
    ]
    write_equity_table(
        root,
        "adj_factor",
        factor_table(
            [row for row, _, _, _ in factors],
            apply_dates=[row[1] for row, _, _, _ in factors],
            available_dates=[available for _, available, _, _ in factors],
            factor_sources=[source for _, _, source, _ in factors],
            apply_bases=[basis for _, _, _, basis in factors],
        ),
        year_column="effective_date",
    )
    write_equity_table(
        root,
        "corp_ticker",
        corp_ticker_table(
            [(t, WB_CORP.get(t), t != "005935") for t in sorted(WB_SEC_TYPES)]
        ),
    )
    # 전방 조정가 표(S23) — price_daily·adj_factor·security_span 이 먼저 있어야 한다
    write_equity_table(root, "price_adj_daily", price_adj_table(root), year_column="date")
    write_equity_table(root, "fin_std", fin_std_table(WB_FIN_ROWS), year_column="period_end")
    filed = {str(r["rcept_no"]): (str(r["corp_code"]), r["available_date"]) for r in WB_FIN_ROWS}
    write_equity_table(
        root,
        "disclosure_version",
        disclosure_version_table(
            [
                (
                    rcept,
                    WB_CORRECTION if rcept == "R05930FY" else None,
                    filed[rcept][0],
                    cast(date, filed[rcept][1]),
                    *WB_DISCLOSURE_DELAY[rcept],
                )
                for rcept in sorted(set(WB_FIN_RCEPT.values()))
            ]
            + [WB_DELAY_SAME_DAY]
        ),
    )
    write_equity_table(root, "audit_opinion", audit_table(WB_AUDIT_ROWS))
    if market_index:
        write_equity_table(root, "index_daily", index_table(WB_INDEX_CLOSES), year_column="date")
    write_equity_table(
        root,
        "consensus_daily",
        consensus_table(WB_CONSENSUS_ROWS, WB_CONSENSUS_AVAILABLE),
        year_column="obs_month",
    )
    write_equity_table(
        root, "opinion_daily", opinion_table(WB_OPINION_ROWS), year_column="obs_date"
    )
    write_equity_table(
        root, "dividend_event", dividend_table(WB_DIVIDEND_ROWS, WB_DIVIDEND_TOTALS)
    )
    write_equity_table(root, "ownership_snapshot", ownership_table(WB_OWNERSHIP_ROWS))
    write_equity_table(root, "treasury_stock", treasury_table(WB_TREASURY_ROWS))
    write_equity_table(root, "shares_outstanding", shares_table(WB_SHARES_ROWS))
    write_equity_table(
        root, "corp_event", corp_event_table(WB_EVENT_ROWS), year_column="announce_date"
    )
    write_equity_table(root, "holder_daily", holder_table(WB_HOLDER_ROWS))
    write_equity_table(
        root, "flow_daily",
        flow_table(
            WB_FLOW_ROWS,
            ownership=[52.79, 99.99, None, None, 0.0, 12.34, None],
            exhaustion=[62.79, 99.99, None, None, 0.0, 22.34, None],
            pension=[-123_000_000, None, None, None, 0.0, None, None],
            samo=WB_FLOW_SAMO,
        ),
        year_column="date",
    )
    write_equity_table(root, "short_daily", short_table(WB_SHORT_ROWS), year_column="date")
    write_equity_table(root, "credit_daily", credit_table(WB_CREDIT_ROWS), year_column="date")
    if wise:
        write_equity_table(
            root, "consensus_matrix", wise_matrix_table(), year_column="fetched_date"
        )
        write_equity_table(
            root, "consensus_annual", wise_annual_table(), year_column="fetched_date"
        )
        write_equity_table(root, "fin_ratio_wise", wise_ratio_table(), year_column="fetched_date")
    if macro:
        write_equity_table(root, "macro_series", macro_series_table(WB_MACRO_ROWS))
    if profile:
        write_equity_table(
            root, "dataset_profile", profile_table(profile_rows or WB_PROFILE_ROWS)
        )
    if catalog:
        write_catalog(root)
    return root
