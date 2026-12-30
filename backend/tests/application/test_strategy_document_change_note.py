"""리비전 저장의 변경 메모: 한 줄 · 200자 이하만 리비전 출처에 실린다."""

from __future__ import annotations

from pathlib import Path

import pytest

from strategy_workbench.adapters.outbound.document_codec.facade.codec import RuamelDocumentCodec
from strategy_workbench.adapters.outbound.strategy_memory.facade.repository import (
    InMemoryStrategyRepository,
)
from strategy_workbench.application.strategy_authoring.facade.authoring import (
    InvalidChangeNoteError,
    ReviseDocumentRequest,
    SaveDocumentRequest,
    StrategyAuthoringService,
    StrategyDocumentService,
)
from strategy_workbench.application.strategy_authoring.facade.ports import SourceFormat
from strategy_workbench.application.strategy_design.facade.ports import PageRequest

_SOURCE = (
    Path(__file__).resolve().parent.parent
    / "fixtures"
    / "strategy_documents"
    / "quality_momentum.yaml"
).read_text(encoding="utf-8")


def _documents() -> StrategyDocumentService:
    authoring = StrategyAuthoringService(
        RuamelDocumentCodec(), factor_registry_version="r", dataset_snapshot_id=lambda: "s"
    )
    service = StrategyDocumentService(authoring, InMemoryStrategyRepository(), new_id=lambda: "s-1")
    service.save(SaveDocumentRequest(_SOURCE, SourceFormat.YAML))
    return service


def _stored_notes(service: StrategyDocumentService) -> list[str | None]:
    return [item.change_note for item in service.history("s-1", PageRequest()).items]


@pytest.mark.parametrize(
    ("given", "stored"),
    [
        ("  상한을 0.55 로 낮춤 \n", "상한을 0.55 로 낮춤"),
        ("가" * 200, "가" * 200),
        ("   \t\n", None),
        (None, None),
    ],
)
def test_revise_stores_the_trimmed_note_and_treats_blank_as_absent(
    given: str | None, stored: str | None
) -> None:
    service = _documents()

    service.revise("s-1", ReviseDocumentRequest(_SOURCE, SourceFormat.YAML, 1, change_note=given))

    assert _stored_notes(service) == [None, stored]


@pytest.mark.parametrize("note", ["가" * 201, "첫 줄\n둘째 줄", "첫 줄\r둘째 줄"])
def test_revise_refuses_a_long_or_multiline_note_and_stores_nothing(note: str) -> None:
    service = _documents()

    with pytest.raises(InvalidChangeNoteError, match="strategy_id=s-1"):
        service.revise(
            "s-1", ReviseDocumentRequest(_SOURCE, SourceFormat.YAML, 1, change_note=note)
        )

    assert _stored_notes(service) == [None]
