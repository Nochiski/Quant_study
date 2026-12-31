"""전략 세션의 앱 밖 연구 API — CSV(결과 표 · 자산 곡선)를 붙이고, 줄과 곡선을 읽고, 지운다.

CSV 를 읽는 규칙 · 크기 상한 · 종류 판정은 application(`OutsideResearchService`)이 하고 이 모듈은
요청 · 응답 모양과 오류 코드만 옮긴다. 앱이 계산한 값이 아니라서 실행 · 시도 원장 · 결과 검증
라우트는 이 값을 읽지 않는다.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Any, Literal, TypeVar, get_args

from fastapi import FastAPI, HTTPException, Query, status
from pydantic import StringConstraints

from strategy_workbench.application.strategy_design.facade.design import (
    OUTSIDE_CURVES_MAX,
    OUTSIDE_ROWS_PAGE_MAX,
    InvalidOutsideResearchError,
    OutsideResearchCell,
    OutsideResearchRejection,
    OutsideResearchService,
)
from strategy_workbench.application.strategy_design.facade.ports import (
    OutsideResearchFile,
    OutsideResearchFileNotFoundError,
    OutsideResearchKind,
    StrategyNotFoundError,
)

from ._backtest_contract import CodedBodyValidationRoute

OutsideResearchErrorCode = Literal[
    "strategy.not_found",
    "strategy.outside_research.file_not_found",
    "strategy.outside_research.request_invalid",
    "strategy.outside_research.name_invalid",
    "strategy.outside_research.empty",
    "strategy.outside_research.too_large",
    "strategy.outside_research.too_many_rows",
    "strategy.outside_research.too_many_columns",
    "strategy.outside_research.duplicate_column",
    "strategy.outside_research.ragged_row",
    "strategy.outside_research.too_many_files",
    "strategy.outside_research.column_unknown",
    "strategy.outside_research.not_curves",
]

_REJECTION_CODE: dict[OutsideResearchRejection, OutsideResearchErrorCode] = {
    "name_invalid": "strategy.outside_research.name_invalid",
    "empty": "strategy.outside_research.empty",
    "too_large": "strategy.outside_research.too_large",
    "too_many_rows": "strategy.outside_research.too_many_rows",
    "too_many_columns": "strategy.outside_research.too_many_columns",
    "duplicate_column": "strategy.outside_research.duplicate_column",
    "ragged_row": "strategy.outside_research.ragged_row",
    "too_many_files": "strategy.outside_research.too_many_files",
    "column_unknown": "strategy.outside_research.column_unknown",
    "not_curves": "strategy.outside_research.not_curves",
}
# 유스케이스의 거절 사유가 늘면 코드 표가 따라와야 한다.
assert set(_REJECTION_CODE) == set(get_args(OutsideResearchRejection))

_T = TypeVar("_T")


@dataclass(frozen=True)
class OutsideResearchErrorDetail:
    code: OutsideResearchErrorCode
    message: str


@dataclass(frozen=True)
class OutsideResearchErrorResponse:
    detail: OutsideResearchErrorDetail


@dataclass(frozen=True)
class OutsideResearchColumnBody:
    name: str
    numeric: bool


@dataclass(frozen=True)
class OutsideResearchFileBody:
    file_id: str
    name: str
    kind: OutsideResearchKind
    row_count: int
    columns: list[OutsideResearchColumnBody]
    imported_at: datetime


@dataclass(frozen=True)
class OutsideResearchListingBody:
    """전략에 붙은 파일(가져온 순서)과 결과 표 줄 수 합."""

    files: list[OutsideResearchFileBody]
    table_rows: int


@dataclass(frozen=True)
class OutsideResearchImportRequest:
    """파일 이름과 CSV 원문."""

    name: str
    content: str


@dataclass(frozen=True)
class OutsideResearchRowsBody:
    """파일의 한 쪽. 칸은 `file.columns` 순서이고 숫자 열은 숫자, 빈 칸은 null 이다."""

    file: OutsideResearchFileBody
    offset: int
    rows: list[list[OutsideResearchCell]]


@dataclass(frozen=True)
class OutsideResearchSeriesBody:
    name: str
    values: list[float | None]


@dataclass(frozen=True)
class OutsideResearchCurvesBody:
    """곡선 파일에서 고른 열. `values` 는 `sessions` 와 같은 길이다."""

    file: OutsideResearchFileBody
    sessions: list[date]
    series: list[OutsideResearchSeriesBody]


class _OutsideResearchBodyRoute(CodedBodyValidationRoute):
    @staticmethod
    def coded_detail(issues: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        # reason: FastAPI 검증 오류 hook의 공개 JSON 계약을 그대로 받는다.
        location = next(iter(issues), {}).get("loc", ())
        path = ".".join(str(part) for part in location if part != "body")
        return {
            "code": "strategy.outside_research.request_invalid",
            "message": f"outside research request body failed validation — field={path}",
        }


def _file(file: OutsideResearchFile) -> OutsideResearchFileBody:
    return OutsideResearchFileBody(
        file_id=file.file_id,
        name=file.name,
        kind=file.kind,
        row_count=file.row_count,
        columns=[OutsideResearchColumnBody(column.name, column.numeric) for column in file.columns],
        imported_at=file.imported_at,
    )


def _answered(call: Callable[[], _T]) -> _T:
    """유스케이스의 없음 · 거절을 코드가 붙은 404 · 422 로 옮긴다."""
    try:
        return call()
    except StrategyNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "strategy.not_found", "message": str(error)},
        ) from error
    except OutsideResearchFileNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "strategy.outside_research.file_not_found", "message": str(error)},
        ) from error
    except InvalidOutsideResearchError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": _REJECTION_CODE[error.reason], "message": str(error)},
        ) from error


def register_outside_research_routes(app: FastAPI, service: OutsideResearchService) -> None:
    not_found: dict[int | str, dict[str, object]] = {404: {"model": OutsideResearchErrorResponse}}
    refusals: dict[int | str, dict[str, object]] = {
        **not_found,
        422: {"model": OutsideResearchErrorResponse},
    }
    base = "/api/v1/strategies/{strategy_id}/outside-research"

    @app.get(base, operation_id="listOutsideResearch", responses=not_found)
    def list_outside_research(strategy_id: str) -> OutsideResearchListingBody:
        listing = _answered(lambda: service.list(strategy_id))
        return OutsideResearchListingBody(
            files=[_file(file) for file in listing.files], table_rows=listing.table_rows
        )

    def import_outside_research(
        strategy_id: str, body: OutsideResearchImportRequest
    ) -> OutsideResearchFileBody:
        return _file(
            _answered(
                lambda: service.import_file(strategy_id, name=body.name, content=body.content)
            )
        )

    app.router.add_api_route(
        base,
        import_outside_research,
        methods=["POST"],
        operation_id="importOutsideResearch",
        status_code=status.HTTP_201_CREATED,
        responses=refusals,
        route_class_override=_OutsideResearchBodyRoute,
    )

    @app.get(
        f"{base}/{{file_id}}/rows",
        operation_id="getOutsideResearchRows",
        responses=refusals,
    )
    def get_outside_research_rows(
        strategy_id: str,
        file_id: str,
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=OUTSIDE_ROWS_PAGE_MAX)] = 50,
        sort_by: Annotated[str | None, Query(min_length=1)] = None,
        descending: bool = False,
    ) -> OutsideResearchRowsBody:
        page = _answered(
            lambda: service.rows(
                strategy_id,
                file_id,
                offset=offset,
                limit=limit,
                sort_by=sort_by,
                descending=descending,
            )
        )
        return OutsideResearchRowsBody(
            file=_file(page.file), offset=page.offset, rows=[list(row) for row in page.rows]
        )

    @app.get(
        f"{base}/{{file_id}}/curves",
        operation_id="getOutsideResearchCurves",
        responses=refusals,
    )
    def get_outside_research_curves(
        strategy_id: str,
        file_id: str,
        column: Annotated[
            list[Annotated[str, StringConstraints(min_length=1)]],
            Query(min_length=1, max_length=OUTSIDE_CURVES_MAX),
        ],
    ) -> OutsideResearchCurvesBody:
        curves = _answered(lambda: service.curves(strategy_id, file_id, column))
        return OutsideResearchCurvesBody(
            file=_file(curves.file),
            sessions=list(curves.sessions),
            series=[
                OutsideResearchSeriesBody(item.name, list(item.values)) for item in curves.series
            ],
        )

    @app.delete(
        f"{base}/{{file_id}}",
        operation_id="deleteOutsideResearch",
        status_code=status.HTTP_204_NO_CONTENT,
        responses=not_found,
    )
    def delete_outside_research(strategy_id: str, file_id: str) -> None:
        _answered(lambda: service.delete(strategy_id, file_id))
