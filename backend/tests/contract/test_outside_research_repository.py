"""앱 밖 연구 파일 저장소 계약 — 요약과 원문을 함께 적고, 전략마다 가져온 순서로 읽으며, 판 4 파일을
올린다."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from strategy_workbench.adapters.outbound.strategy_sqlite._schema import (
    _V1_SCHEMA_OBJECTS,
    _V2_ADDED_SCHEMA_OBJECTS,
    _V3_ADDED_SCHEMA_OBJECTS,
    _V4_ADDED_SCHEMA_OBJECTS,
    SCHEMA_VERSION,
)
from strategy_workbench.adapters.outbound.strategy_sqlite.facade.repository import (
    SQLiteOutsideResearchRepository,
    StrategyRepositoryStorageError,
)
from strategy_workbench.application.strategy_design.facade.ports import (
    OutsideResearchColumn,
    OutsideResearchFile,
    OutsideResearchFileNotFoundError,
    OutsideResearchKind,
)

AT = datetime(2026, 12, 31, 9, 0, tzinfo=UTC)
FILE = OutsideResearchFile(
    strategy_id="s1",
    file_id="f1",
    name="결과.csv",
    kind=OutsideResearchKind.TABLE,
    row_count=2,
    columns=(OutsideResearchColumn("규칙", False), OutsideResearchColumn("수익률", True)),
    imported_at=AT,
)
CONTENT = "규칙,수익률\n원안,-0.2\n변형,0.1\n"


def test_files_round_trip_in_import_order_per_strategy(tmp_path: Path) -> None:
    path = tmp_path / "strategy.sqlite3"
    repository = SQLiteOutsideResearchRepository(path)
    second = replace(FILE, file_id="f2", name="곡선.csv", kind=OutsideResearchKind.CURVES)
    other = replace(FILE, strategy_id="s2")
    repository.add(FILE, CONTENT)
    repository.add(other, "다른 전략")
    repository.add(second, "곡선 원문")

    reopened = SQLiteOutsideResearchRepository(path)

    assert reopened.list("s1") == (FILE, second)
    assert reopened.list("s2") == (other,)
    assert reopened.list("없는 전략") == ()
    assert reopened.content("s1", "f1") == (FILE, CONTENT)
    assert reopened.content("s2", "f1") == (other, "다른 전략")


def test_deleting_removes_one_file_and_a_missing_file_is_not_found(tmp_path: Path) -> None:
    repository = SQLiteOutsideResearchRepository(tmp_path / "strategy.sqlite3")
    repository.add(FILE, CONTENT)
    repository.add(replace(FILE, strategy_id="s2"), CONTENT)

    repository.delete("s1", "f1")

    assert repository.list("s1") == ()
    assert len(repository.list("s2")) == 1
    with pytest.raises(OutsideResearchFileNotFoundError, match="file_id=f1"):
        repository.delete("s1", "f1")
    with pytest.raises(OutsideResearchFileNotFoundError, match="strategy_id=s1"):
        repository.content("s1", "f1")


def test_a_version_4_file_gains_the_file_table_without_losing_its_rows(tmp_path: Path) -> None:
    path = tmp_path / "strategy.sqlite3"
    with sqlite3.connect(path) as connection:
        for _type, _name, statement in (
            *_V1_SCHEMA_OBJECTS,
            *_V2_ADDED_SCHEMA_OBJECTS,
            *_V3_ADDED_SCHEMA_OBJECTS,
            *_V4_ADDED_SCHEMA_OBJECTS,
        ):
            connection.execute(statement)
        connection.execute(
            "INSERT INTO strategy_heads (strategy_id, latest_revision) VALUES ('s1', 1)"
        )
        connection.execute("PRAGMA application_id = 1398231627")
        connection.execute("PRAGMA user_version = 4")

    repository = SQLiteOutsideResearchRepository(path)
    repository.add(FILE, CONTENT)

    assert repository.list("s1") == (FILE,)
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,)
        assert connection.execute("SELECT strategy_id FROM strategy_heads").fetchall() == [("s1",)]


def test_a_stored_kind_outside_the_vocabulary_is_an_integrity_error(tmp_path: Path) -> None:
    path = tmp_path / "strategy.sqlite3"
    repository = SQLiteOutsideResearchRepository(path)
    repository.add(FILE, CONTENT)
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE strategy_outside_research_files SET kind = 'notes'")

    with pytest.raises(StrategyRepositoryStorageError, match="strategy_id=s1 file_id=f1"):
        repository.list("s1")
