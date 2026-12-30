"""Inbound-owned wire metadata for the scoped trace endpoint.

Application/domain dataclasses remain transport-agnostic. This adapter describes their HTTP
error envelopes and projects application-owned request caps into OpenAPI so generated clients do
not duplicate server constants.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Annotated, Any, Literal, TypeAlias

from pydantic import Field

from strategy_workbench.application.portfolio_design.facade.design import EngineCompatibility
from strategy_workbench.application.portfolio_design.facade.trace import (
    SecuritySeriesDecision,
    SecuritySeriesLine,
    SecuritySeriesPoint,
    StrategyTraceRequest,
)
from strategy_workbench.domain.backtest.facade.environment import RunEnvironment
from strategy_workbench.domain.equity.facade.research_data import SecurityRef
from strategy_workbench.domain.strategy.facade.provenance import (
    StrategyProvenance,
    StrategySource,
)
from strategy_workbench.domain.strategy.facade.specification import ParameterValue

from ._execution_error_contract import (
    BacktestEnvironmentRequiredDetail,
    BacktestParameterInvalidDetail,
    BacktestRunFieldInvalidDetail,
    PortfolioDataUnavailableDetail,
    PortfolioRawObservationInvalidDetail,
    PortfolioStrategyInvalidDetail,
)


@dataclass(frozen=True)
class TraceRequestInvalidDetail:
    code: Literal["trace.request.invalid"]
    message: str


@dataclass(frozen=True)
class TraceEngineIncompatibleDetail:
    code: Literal["trace.engine.incompatible"]
    compatibility: EngineCompatibility


@dataclass(frozen=True)
class TraceCapabilityUnsupportedDetail:
    code: Literal["trace.capability.unsupported"]
    capability: str
    message: str


@dataclass(frozen=True)
class TraceStrategyRequiresUpgradeDetail:
    code: Literal["trace.strategy.requires_upgrade"]
    message: str


# 실행 설정 거절·본문 검증 실패는 백테스트 시작과 같은 코드·detail 이다(#351).
TraceUnprocessableDetail: TypeAlias = Annotated[
    TraceRequestInvalidDetail
    | TraceStrategyRequiresUpgradeDetail
    | TraceEngineIncompatibleDetail
    | TraceCapabilityUnsupportedDetail
    | PortfolioStrategyInvalidDetail
    | PortfolioDataUnavailableDetail
    | PortfolioRawObservationInvalidDetail
    | BacktestRunFieldInvalidDetail
    | BacktestParameterInvalidDetail
    | BacktestEnvironmentRequiredDetail,
    Field(discriminator="code"),
]


@dataclass(frozen=True)
class TraceUnprocessableResponse:
    detail: TraceUnprocessableDetail


Trace422Response: TypeAlias = TraceUnprocessableResponse


@dataclass(frozen=True)
class TraceStrategyNotFoundDetail:
    code: Literal["trace.strategy.not_found"]
    message: str


@dataclass(frozen=True)
class TraceStrategyNotFoundResponse:
    detail: TraceStrategyNotFoundDetail


@dataclass(frozen=True)
class TraceStrategyStaleDetail:
    code: Literal["trace.strategy.stale"]
    message: str


@dataclass(frozen=True)
class TraceStrategyStaleResponse:
    detail: TraceStrategyStaleDetail


@dataclass(frozen=True)
class TraceCancelledDetail:
    code: Literal["trace.cancelled"]
    message: str


@dataclass(frozen=True)
class TraceCancelledResponse:
    detail: TraceCancelledDetail


@dataclass(frozen=True)
class SecuritySeriesBody:
    """대표 종목으로 확인 요청. 어느 필드의 선을 낼지는 서버가 정한다(차트 눈금에 맞는 필드)."""

    strategy_source: StrategySource
    security_id: str
    environment: RunEnvironment | None = None
    parameter_values: Mapping[str, ParameterValue] = field(default_factory=dict)


@dataclass(frozen=True)
class SelectionFunnelBody:
    strategy_source: StrategySource
    environment: RunEnvironment | None = None
    parameter_values: Mapping[str, ParameterValue] = field(default_factory=dict)


class SeriesPriceScale(StrEnum):
    """`prices` · `lines` 값의 눈금.

    `display` 는 개별종목차트의 봉과 같은 화면 가격이라 그 봉 위에 겹쳐 그릴 수 있다. `adjusted` 는
    전략이 읽은 조정 가격 그대로다 — 연습용 데이터이거나 차트 대상이 아닌 종목이라 맞출 봉이 없다.
    """

    DISPLAY = "display"
    ADJUSTED = "adjusted"


@dataclass(frozen=True)
class SecuritySeriesView:
    security: SecurityRef
    strategy: StrategyProvenance
    data_snapshot_id: str
    target_tape_hash: str
    parameter_values: Mapping[str, ParameterValue]
    price_scale: SeriesPriceScale
    price_field_id: str | None
    prices: tuple[SecuritySeriesPoint, ...]
    lines: tuple[SecuritySeriesLine, ...]
    decisions: tuple[SecuritySeriesDecision, ...]


def apply_trace_openapi_contract(schema: dict[str, Any]) -> None:
    """Overlay caps/discriminator from their application owner onto FastAPI's dataclass schema."""
    components = _mapping(_mapping(schema, "components"), "schemas")
    request = _mapping(components, "StrategyTraceRequest")
    properties = _mapping(request, "properties")

    _mapping(properties, "security_ids").update(
        minItems=0,
        maxItems=StrategyTraceRequest.MAX_SECURITY_IDS,
        uniqueItems=True,
        description=(
            "Securities to trace. An empty list skips per-security rows and returns only the "
            "as-of summary."
        ),
    )
    _mapping(properties, "node_ids").update(
        maxItems=StrategyTraceRequest.MAX_NODE_IDS,
        uniqueItems=True,
    )
    _mapping(properties, "limit").update(
        minimum=1,
        maximum=StrategyTraceRequest.MAX_LIMIT,
    )
    _mapping(properties, "offset").update(
        minimum=0,
        maximum=StrategyTraceRequest.MAX_SCAN_ROWS - 1,
        description=(
            "Zero-based flat trace offset. offset + limit must be <= "
            f"{StrategyTraceRequest.MAX_SCAN_ROWS}."
        ),
    )
    _mapping(properties, "factor_id")["minLength"] = 1

    starting_holdings = _mapping(properties, "starting_holdings")
    holding_array = next(
        (item for item in starting_holdings.get("anyOf", []) if item.get("type") == "array"),
        None,
    )
    if not isinstance(holding_array, dict):
        raise RuntimeError("StrategyTraceRequest.starting_holdings array schema is missing")
    holding_array["maxItems"] = StrategyTraceRequest.MAX_SECURITY_IDS
    starting_holdings["description"] = (
        "Optional full opening-book override. Security ids must be unique; omitted securities "
        "start at zero. null preserves the observation source's opening book."
    )

    source = _mapping(properties, "strategy_source")
    source["discriminator"] = {
        "propertyName": "kind",
        "mapping": {
            "saved_revision": "#/components/schemas/SavedRevisionReference",
            "inline_draft": "#/components/schemas/InlineDraft",
        },
    }

    item_schema = _mapping(_mapping(properties, "security_ids"), "items")
    item_schema["minLength"] = 1
    node_item_schema = _mapping(_mapping(properties, "node_ids"), "items")
    node_item_schema["minLength"] = 1
    _mapping(_mapping(components, "PortfolioStartingHolding"), "properties")["security_id"][
        "minLength"
    ] = 1


def _mapping(parent: dict[str, Any], key: str) -> dict[str, Any]:
    value = parent.get(key)
    if not isinstance(value, dict):
        raise RuntimeError(f"trace OpenAPI contract expected an object at {key!r}")
    return value
