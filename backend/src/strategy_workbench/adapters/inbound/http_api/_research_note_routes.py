"""전략의 연구 기록 API — 결론 · 앱 밖 탐색 횟수 · 버전 판정.

값의 범위와 전략 · 리비전 확인은 application(`ResearchNoteService`)이 하고 이 모듈은 요청 · 응답
모양과 오류 코드만 옮긴다. 표시 전용 값이라 실행 · 시도 원장 · 결과 검증 라우트는 이 값을
읽지 않는다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, status

from strategy_workbench.application.strategy_design.facade.design import (
    InvalidResearchNoteError,
    ResearchNoteService,
)
from strategy_workbench.application.strategy_design.facade.ports import (
    ResearchNote,
    RevisionVerdict,
    StrategyNotFoundError,
)

from ._backtest_contract import CodedBodyValidationRoute

ResearchNoteErrorCode = Literal[
    "strategy.not_found",
    "strategy.research_note.request_invalid",
    "strategy.research_note.conclusion_too_long",
    "strategy.research_note.outside_trials_out_of_range",
]

_FIELD_CODE: dict[str, ResearchNoteErrorCode] = {
    "conclusion": "strategy.research_note.conclusion_too_long",
    "outside_trials": "strategy.research_note.outside_trials_out_of_range",
}


@dataclass(frozen=True)
class ResearchNoteErrorDetail:
    code: ResearchNoteErrorCode
    message: str
    field: str | None = None


@dataclass(frozen=True)
class ResearchNoteErrorResponse:
    detail: ResearchNoteErrorDetail


@dataclass(frozen=True)
class RevisionVerdictBody:
    revision: int
    verdict: RevisionVerdict
    updated_at: datetime


@dataclass(frozen=True)
class ResearchNoteBody:
    """전략 하나의 연구 기록. 적은 것이 없으면 값이 비어 있다."""

    strategy_id: str
    conclusion: str | None
    outside_trials: int | None
    updated_at: datetime | None
    verdicts: list[RevisionVerdictBody]


@dataclass(frozen=True)
class ResearchNoteUpdateRequest:
    """결론과 앱 밖 탐색 횟수를 통째로 바꿔 적는다. 비우려면 null 을 보낸다."""

    conclusion: str | None
    outside_trials: int | None


@dataclass(frozen=True)
class RevisionVerdictUpdateRequest:
    """버전의 판정. null 이면 지운다."""

    verdict: RevisionVerdict | None


class _ResearchNoteBodyRoute(CodedBodyValidationRoute):
    @staticmethod
    def coded_detail(issues: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        # reason: FastAPI 검증 오류 hook의 공개 JSON 계약을 그대로 받는다.
        location = next(iter(issues), {}).get("loc", ())
        path = ".".join(str(part) for part in location if part != "body")
        return {
            "code": "strategy.research_note.request_invalid",
            "message": f"research note request body failed validation — field={path}",
            "field": path or None,
        }


def _body(note: ResearchNote) -> ResearchNoteBody:
    return ResearchNoteBody(
        strategy_id=note.strategy_id,
        conclusion=note.conclusion,
        outside_trials=note.outside_trials,
        updated_at=note.updated_at,
        verdicts=[
            RevisionVerdictBody(entry.revision, entry.verdict, entry.updated_at)
            for entry in note.verdicts
        ],
    )


def _not_found(error: StrategyNotFoundError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"code": "strategy.not_found", "message": str(error)},
    )


def register_research_note_routes(app: FastAPI, service: ResearchNoteService) -> None:
    not_found: dict[int | str, dict[str, object]] = {404: {"model": ResearchNoteErrorResponse}}
    writes: dict[int | str, dict[str, object]] = {
        **not_found,
        422: {"model": ResearchNoteErrorResponse},
    }

    @app.get(
        "/api/v1/strategies/{strategy_id}/research-note",
        operation_id="getResearchNote",
        responses=not_found,
    )
    def get_research_note(strategy_id: str) -> ResearchNoteBody:
        try:
            return _body(service.get(strategy_id))
        except StrategyNotFoundError as error:
            raise _not_found(error) from error

    def update_research_note(strategy_id: str, body: ResearchNoteUpdateRequest) -> ResearchNoteBody:
        try:
            return _body(
                service.update(
                    strategy_id,
                    conclusion=body.conclusion,
                    outside_trials=body.outside_trials,
                )
            )
        except StrategyNotFoundError as error:
            raise _not_found(error) from error
        except InvalidResearchNoteError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "code": _FIELD_CODE[error.field],
                    "message": str(error),
                    "field": error.field,
                },
            ) from error

    def set_revision_verdict(
        strategy_id: str, revision: int, body: RevisionVerdictUpdateRequest
    ) -> ResearchNoteBody:
        try:
            return _body(service.set_verdict(strategy_id, revision, body.verdict))
        except StrategyNotFoundError as error:
            raise _not_found(error) from error

    app.router.add_api_route(
        "/api/v1/strategies/{strategy_id}/research-note",
        update_research_note,
        methods=["PUT"],
        operation_id="updateResearchNote",
        responses=writes,
        route_class_override=_ResearchNoteBodyRoute,
    )
    app.router.add_api_route(
        "/api/v1/strategies/{strategy_id}/revisions/{revision}/verdict",
        set_revision_verdict,
        methods=["PUT"],
        operation_id="setRevisionVerdict",
        responses=writes,
        route_class_override=_ResearchNoteBodyRoute,
    )
