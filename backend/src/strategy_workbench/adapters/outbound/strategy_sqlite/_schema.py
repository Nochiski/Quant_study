from __future__ import annotations

import sqlite3

from strategy_workbench.adapters.outbound.sqlite_store.facade.schema import (
    SchemaContract,
    SchemaUpgrade,
    ensure_schema,
)

from ._errors import StrategyRepositoryStorageError

SCHEMA_VERSION = 5
_APPLICATION_ID = 0x5357524B  # ASCII-ish "SWRK", scoped to this adapter's database.

_V1_SCHEMA_OBJECTS = (
    (
        "table",
        "strategy_heads",
        """
        CREATE TABLE strategy_heads (
            strategy_id TEXT NOT NULL COLLATE BINARY PRIMARY KEY,
            latest_revision INTEGER NOT NULL CHECK (
                typeof(latest_revision) = 'integer' AND latest_revision >= 1
            )
        ) WITHOUT ROWID
        """,
    ),
    (
        "table",
        "strategy_revisions",
        """
        CREATE TABLE strategy_revisions (
            strategy_id TEXT NOT NULL COLLATE BINARY,
            revision INTEGER NOT NULL CHECK (
                typeof(revision) = 'integer' AND revision >= 1
            ),
            schema_version TEXT NOT NULL,
            spec_json TEXT NOT NULL,
            spec_hash TEXT NOT NULL CHECK (length(spec_hash) = 64),
            source_format TEXT CHECK (source_format IN ('yaml', 'json')),
            source_text TEXT,
            source_hash TEXT CHECK (source_hash IS NULL OR length(source_hash) = 64),
            origin TEXT NOT NULL CHECK (origin IN ('document', 'legacy_json')),
            created_at TEXT NOT NULL,
            change_note TEXT,
            PRIMARY KEY (strategy_id, revision),
            FOREIGN KEY (strategy_id) REFERENCES strategy_heads(strategy_id)
                ON UPDATE RESTRICT ON DELETE RESTRICT,
            CHECK (
                (origin = 'document'
                    AND source_format IS NOT NULL
                    AND source_text IS NOT NULL
                    AND source_hash IS NOT NULL)
                OR
                (origin = 'legacy_json'
                    AND source_format IS NULL
                    AND source_text IS NULL
                    AND source_hash IS NULL)
            )
        ) WITHOUT ROWID
        """,
    ),
    (
        "trigger",
        "strategy_revisions_immutable_update",
        """
        CREATE TRIGGER strategy_revisions_immutable_update
        BEFORE UPDATE ON strategy_revisions
        BEGIN
            SELECT RAISE(ABORT, 'strategy revisions are immutable');
        END
        """,
    ),
    (
        "trigger",
        "strategy_revisions_immutable_delete",
        """
        CREATE TRIGGER strategy_revisions_immutable_delete
        BEFORE DELETE ON strategy_revisions
        BEGIN
            SELECT RAISE(ABORT, 'strategy revisions are immutable');
        END
        """,
    ),
)

_V2_ADDED_SCHEMA_OBJECTS = (
    (
        "table",
        "strategy_drafts",
        """
        CREATE TABLE strategy_drafts (
            draft_id TEXT NOT NULL COLLATE BINARY PRIMARY KEY CHECK (
                length(draft_id) BETWEEN 1 AND 512 AND length(trim(draft_id)) >= 1
            ),
            version INTEGER NOT NULL CHECK (
                typeof(version) = 'integer' AND version >= 1
            ),
            source_format TEXT NOT NULL CHECK (source_format IN ('yaml', 'json')),
            source_text TEXT NOT NULL,
            source_hash TEXT NOT NULL CHECK (length(source_hash) = 64),
            schema_version TEXT NOT NULL CHECK (length(trim(schema_version)) >= 1),
            strategy_id TEXT COLLATE BINARY,
            base_revision INTEGER,
            base_spec_hash TEXT,
            updated_at TEXT NOT NULL,
            CHECK (
                (strategy_id IS NULL
                    AND base_revision IS NULL
                    AND base_spec_hash IS NULL)
                OR
                (strategy_id IS NOT NULL
                    AND length(trim(strategy_id)) >= 1
                    AND typeof(base_revision) = 'integer'
                    AND base_revision >= 1
                    AND length(base_spec_hash) = 64)
            )
        ) WITHOUT ROWID
        """,
    ),
)


# 사용자 팩터 라이브러리(US-CS-08). 항목 머리는 이름·숨김만 바뀌고, 버전 행은 쌓기만 한다 — 어느
# 전략이 어느 버전을 복사했는지 그래프 신원으로 다시 찾을 수 있어야 한다.
_V3_ADDED_SCHEMA_OBJECTS = (
    (
        "table",
        "factor_library",
        """
        CREATE TABLE factor_library (
            library_id TEXT NOT NULL COLLATE BINARY PRIMARY KEY CHECK (
                length(trim(library_id)) >= 1
            ),
            factor_key TEXT NOT NULL COLLATE BINARY CHECK (
                length(trim(factor_key)) >= 1
            ),
            name TEXT NOT NULL CHECK (length(trim(name)) >= 1),
            description TEXT NOT NULL,
            hidden INTEGER NOT NULL CHECK (hidden IN (0, 1)),
            latest_version INTEGER NOT NULL CHECK (
                typeof(latest_version) = 'integer' AND latest_version >= 1
            ),
            created_at TEXT NOT NULL
        ) WITHOUT ROWID
        """,
    ),
    (
        "index",
        "factor_library_key",
        "CREATE UNIQUE INDEX factor_library_key ON factor_library(factor_key)",
    ),
    (
        "table",
        "factor_library_versions",
        """
        CREATE TABLE factor_library_versions (
            library_id TEXT NOT NULL COLLATE BINARY,
            version INTEGER NOT NULL CHECK (typeof(version) = 'integer' AND version >= 1),
            identity TEXT NOT NULL CHECK (length(identity) = 64),
            factor_json TEXT NOT NULL,
            parameters_json TEXT NOT NULL,
            note TEXT,
            created_at TEXT NOT NULL,
            PRIMARY KEY (library_id, version),
            FOREIGN KEY (library_id) REFERENCES factor_library(library_id)
                ON UPDATE RESTRICT ON DELETE RESTRICT
        ) WITHOUT ROWID
        """,
    ),
    (
        "trigger",
        "factor_library_versions_immutable_update",
        """
        CREATE TRIGGER factor_library_versions_immutable_update
        BEFORE UPDATE ON factor_library_versions
        BEGIN
            SELECT RAISE(ABORT, 'factor library versions are immutable');
        END
        """,
    ),
    (
        "trigger",
        "factor_library_versions_immutable_delete",
        """
        CREATE TRIGGER factor_library_versions_immutable_delete
        BEFORE DELETE ON factor_library_versions
        BEGIN
            SELECT RAISE(ABORT, 'factor library versions are immutable');
        END
        """,
    ),
)

# 전략의 연구 기록(결론 · 앱 밖 탐색 횟수 · 버전 판정). 사람이 고치고 지우는 표시 전용 값이라 불변
# 리비전 표와 따로 둔다. 전략 · 리비전이 있는지는 유스케이스가 저장 전에 확인한다 — 경로 없이 여는
# 테스트용 저장소는 어댑터마다 메모리 DB 가 달라 외래 키로는 묶을 수 없다.
_V4_ADDED_SCHEMA_OBJECTS = (
    (
        "table",
        "strategy_research_notes",
        """
        CREATE TABLE strategy_research_notes (
            strategy_id TEXT NOT NULL COLLATE BINARY PRIMARY KEY,
            conclusion TEXT,
            outside_trials INTEGER CHECK (
                outside_trials IS NULL
                OR (typeof(outside_trials) = 'integer' AND outside_trials >= 0)
            ),
            updated_at TEXT NOT NULL,
            CHECK (conclusion IS NOT NULL OR outside_trials IS NOT NULL)
        ) WITHOUT ROWID
        """,
    ),
    (
        "table",
        "strategy_revision_verdicts",
        """
        CREATE TABLE strategy_revision_verdicts (
            strategy_id TEXT NOT NULL COLLATE BINARY,
            revision INTEGER NOT NULL CHECK (
                typeof(revision) = 'integer' AND revision >= 1
            ),
            verdict TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (strategy_id, revision)
        ) WITHOUT ROWID
        """,
    ),
)


# 전략 세션에 붙인 앱 밖 연구 파일(요약 + CSV 원문). 연구 기록처럼 사람이 붙이고 지우는 값이다.
# 원문이 커서 rowid 표에 두고, 가져온 순서는 rowid 별칭(`import_order`)이 든다.
_V5_ADDED_SCHEMA_OBJECTS = (
    (
        "table",
        "strategy_outside_research_files",
        """
        CREATE TABLE strategy_outside_research_files (
            import_order INTEGER PRIMARY KEY,
            strategy_id TEXT NOT NULL COLLATE BINARY,
            file_id TEXT NOT NULL COLLATE BINARY,
            name TEXT NOT NULL,
            kind TEXT NOT NULL,
            row_count INTEGER NOT NULL CHECK (
                typeof(row_count) = 'integer' AND row_count >= 1
            ),
            columns_json TEXT NOT NULL,
            imported_at TEXT NOT NULL,
            content TEXT NOT NULL
        )
        """,
    ),
    (
        "index",
        "strategy_outside_research_files_by_strategy",
        "CREATE UNIQUE INDEX strategy_outside_research_files_by_strategy "
        "ON strategy_outside_research_files (strategy_id, file_id)",
    ),
)


def migrate_schema(connection: sqlite3.Connection) -> None:
    """Create our schema atomically, while refusing to claim or weaken any foreign file."""
    # 선언을 호출 시점에 읽는다 — 테스트가 모듈의 선언을 바꿔 실패하는 claim 을 재현한다.
    ensure_schema(
        connection,
        SchemaContract(
            label="strategy",
            application_id=_APPLICATION_ID,
            version=SCHEMA_VERSION,
            objects=(
                *_V1_SCHEMA_OBJECTS,
                *_V2_ADDED_SCHEMA_OBJECTS,
                *_V3_ADDED_SCHEMA_OBJECTS,
                *_V4_ADDED_SCHEMA_OBJECTS,
                *_V5_ADDED_SCHEMA_OBJECTS,
            ),
            error=StrategyRepositoryStorageError,
            upgrades=(
                SchemaUpgrade(1, _V1_SCHEMA_OBJECTS, _upgrade_v1_to_v2),
                SchemaUpgrade(
                    2, (*_V1_SCHEMA_OBJECTS, *_V2_ADDED_SCHEMA_OBJECTS), _upgrade_v2_to_v3
                ),
                SchemaUpgrade(
                    3,
                    (
                        *_V1_SCHEMA_OBJECTS,
                        *_V2_ADDED_SCHEMA_OBJECTS,
                        *_V3_ADDED_SCHEMA_OBJECTS,
                    ),
                    _upgrade_v3_to_v4,
                ),
                SchemaUpgrade(
                    4,
                    (
                        *_V1_SCHEMA_OBJECTS,
                        *_V2_ADDED_SCHEMA_OBJECTS,
                        *_V3_ADDED_SCHEMA_OBJECTS,
                        *_V4_ADDED_SCHEMA_OBJECTS,
                    ),
                    _upgrade_v4_to_v5,
                ),
            ),
        ),
    )


def _upgrade_v1_to_v2(connection: sqlite3.Connection) -> None:
    for _object_type, _name, statement in _V2_ADDED_SCHEMA_OBJECTS:
        connection.execute(statement)


def _upgrade_v2_to_v3(connection: sqlite3.Connection) -> None:
    for _object_type, _name, statement in _V3_ADDED_SCHEMA_OBJECTS:
        connection.execute(statement)


def _upgrade_v3_to_v4(connection: sqlite3.Connection) -> None:
    for _object_type, _name, statement in _V4_ADDED_SCHEMA_OBJECTS:
        connection.execute(statement)


def _upgrade_v4_to_v5(connection: sqlite3.Connection) -> None:
    for _object_type, _name, statement in _V5_ADDED_SCHEMA_OBJECTS:
        connection.execute(statement)
