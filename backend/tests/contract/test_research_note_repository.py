"""연구 기록 저장소 계약 — 최신값만 남기고, 빈 기록은 행을 지우며, 판 3 파일을 올린다."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from strategy_workbench.adapters.outbound.strategy_sqlite._schema import (
    _V1_SCHEMA_OBJECTS,
    _V2_ADDED_SCHEMA_OBJECTS,
    _V3_ADDED_SCHEMA_OBJECTS,
    SCHEMA_VERSION,
)
from strategy_workbench.adapters.outbound.strategy_sqlite.facade.repository import (
    SQLiteResearchNoteRepository,
    StrategyRepositoryStorageError,
)
from strategy_workbench.application.strategy_design.facade.ports import (
    ResearchNote,
    RevisionVerdict,
    RevisionVerdictEntry,
)

AT = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)


def test_unwritten_strategy_reads_as_an_empty_note() -> None:
    assert SQLiteResearchNoteRepository().get("s1") == ResearchNote(strategy_id="s1")


def test_note_is_replaced_whole_and_erased_when_both_values_are_cleared(tmp_path: Path) -> None:
    path = tmp_path / "strategy.sqlite3"
    repository = SQLiteResearchNoteRepository(path)
    repository.put_note("s1", conclusion="보류", outside_trials=15000, updated_at=AT)
    later = AT + timedelta(hours=1)
    # 한쪽만 남기면 다른 쪽은 지워진다 — 통째로 바꿔 적는 계약이다.
    repository.put_note("s1", conclusion=None, outside_trials=3, updated_at=later)

    # 다시 연 저장소에서도 같은 값이 읽힌다.
    assert SQLiteResearchNoteRepository(path).get("s1") == ResearchNote(
        strategy_id="s1", outside_trials=3, updated_at=later
    )

    repository.put_note("s1", conclusion=None, outside_trials=None, updated_at=later)
    assert repository.get("s1") == ResearchNote(strategy_id="s1")


def test_verdicts_keep_the_latest_per_revision_in_revision_order() -> None:
    repository = SQLiteResearchNoteRepository()
    # 서울 시각으로 적어도 UTC 로 옮겨 저장한다.
    seoul = datetime(2026, 12, 30, 18, 0, tzinfo=timezone(timedelta(hours=9)))
    repository.put_verdict("s1", 3, RevisionVerdict.CANDIDATE, updated_at=seoul)
    repository.put_verdict("s1", 1, RevisionVerdict.BASELINE, updated_at=AT)
    repository.put_verdict("s1", 2, RevisionVerdict.ON_HOLD, updated_at=AT)
    repository.put_verdict("s1", 2, RevisionVerdict.REJECTED, updated_at=AT)
    repository.put_verdict("s2", 1, RevisionVerdict.ALTERNATIVE, updated_at=AT)
    repository.put_verdict("s1", 1, None, updated_at=AT)

    assert repository.get("s1").verdicts == (
        RevisionVerdictEntry(2, RevisionVerdict.REJECTED, AT),
        RevisionVerdictEntry(3, RevisionVerdict.CANDIDATE, AT),
    )
    assert repository.get("s2").verdicts == (
        RevisionVerdictEntry(1, RevisionVerdict.ALTERNATIVE, AT),
    )


def test_a_version_3_file_gains_the_note_tables_without_losing_its_rows(tmp_path: Path) -> None:
    path = tmp_path / "strategy.sqlite3"
    with sqlite3.connect(path) as connection:
        for _type, _name, statement in (
            *_V1_SCHEMA_OBJECTS,
            *_V2_ADDED_SCHEMA_OBJECTS,
            *_V3_ADDED_SCHEMA_OBJECTS,
        ):
            connection.execute(statement)
        connection.execute(
            "INSERT INTO strategy_heads (strategy_id, latest_revision) VALUES ('s1', 1)"
        )
        connection.execute("PRAGMA application_id = 1398231627")
        connection.execute("PRAGMA user_version = 3")

    repository = SQLiteResearchNoteRepository(path)
    repository.put_note("s1", conclusion="보류", outside_trials=None, updated_at=AT)

    assert repository.get("s1").conclusion == "보류"
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,)
        assert connection.execute("SELECT strategy_id FROM strategy_heads").fetchall() == [("s1",)]


def test_a_stored_verdict_outside_the_vocabulary_is_an_integrity_error(tmp_path: Path) -> None:
    path = tmp_path / "strategy.sqlite3"
    repository = SQLiteResearchNoteRepository(path)
    repository.put_verdict("s1", 1, RevisionVerdict.BASELINE, updated_at=AT)
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE strategy_revision_verdicts SET verdict = 'winner'")

    with pytest.raises(StrategyRepositoryStorageError, match="strategy_id=s1"):
        repository.get("s1")
