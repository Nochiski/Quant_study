from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from strategy_workbench.adapters.outbound.sqlite_store.facade.database import SqliteDatabase
from strategy_workbench.adapters.outbound.sqlite_store.facade.timestamp import datetime_text
from strategy_workbench.application.strategy_design.facade.ports import (
    OutsideResearchColumn,
    OutsideResearchFile,
    OutsideResearchFileNotFoundError,
    OutsideResearchKind,
)

from ._errors import StrategyRepositoryStorageError
from ._schema import migrate_schema
from ._values import required_int, required_text

_FILE_COLUMNS = "strategy_id, file_id, name, kind, row_count, columns_json, imported_at"


class SQLiteOutsideResearchRepository:
    """전략 세션에 붙인 앱 밖 연구 파일(요약 + CSV 원문) 저장소.

    파일의 모양과 크기 상한은 유스케이스가 판정한다. 이 어댑터는 요약과 원문을 한 행에 적고, 읽은
    행이 계약에 맞는지만 본다.
    """

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        busy_timeout_seconds: float = 5.0,
    ) -> None:
        self._database = SqliteDatabase(
            path,
            label="strategy outside research repository",
            error=StrategyRepositoryStorageError,
            prepare=migrate_schema,
            busy_timeout_seconds=busy_timeout_seconds,
        )

    def list(self, strategy_id: str) -> tuple[OutsideResearchFile, ...]:
        with self._database.transaction(write=False) as connection:
            rows = connection.execute(
                f"SELECT {_FILE_COLUMNS} FROM strategy_outside_research_files "
                "WHERE strategy_id = ? ORDER BY import_order",
                (strategy_id,),
            ).fetchall()
        return tuple(_file(row) for row in rows)

    def add(self, file: OutsideResearchFile, content: str) -> None:
        with self._database.transaction(write=True) as connection:
            connection.execute(
                f"""
                INSERT INTO strategy_outside_research_files ({_FILE_COLUMNS}, content)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    file.strategy_id,
                    file.file_id,
                    file.name,
                    file.kind.value,
                    file.row_count,
                    json.dumps(
                        [[column.name, column.numeric] for column in file.columns],
                        ensure_ascii=False,
                    ),
                    datetime_text(file.imported_at, field="outside research imported_at"),
                    content,
                ),
            )

    def content(self, strategy_id: str, file_id: str) -> tuple[OutsideResearchFile, str]:
        with self._database.transaction(write=False) as connection:
            row = connection.execute(
                f"SELECT {_FILE_COLUMNS}, content FROM strategy_outside_research_files "
                "WHERE strategy_id = ? AND file_id = ?",
                (strategy_id, file_id),
            ).fetchone()
        if row is None:
            raise OutsideResearchFileNotFoundError(
                f"outside research file not found — strategy_id={strategy_id} file_id={file_id}"
            )
        file = _file(row)
        try:
            return file, required_text(row, "content")
        except ValueError as error:
            raise _corrupt(strategy_id, file_id, error) from error

    def delete(self, strategy_id: str, file_id: str) -> None:
        with self._database.transaction(write=True) as connection:
            deleted = connection.execute(
                "DELETE FROM strategy_outside_research_files WHERE strategy_id = ? AND file_id = ?",
                (strategy_id, file_id),
            )
            if deleted.rowcount != 1:
                raise OutsideResearchFileNotFoundError(
                    f"outside research file not found — strategy_id={strategy_id} file_id={file_id}"
                )


def _file(row: sqlite3.Row) -> OutsideResearchFile:
    strategy_id, file_id = row["strategy_id"], row["file_id"]
    try:
        columns = json.loads(required_text(row, "columns_json"))
        imported_text = required_text(row, "imported_at")
        imported_at = datetime.fromisoformat(imported_text)
        if datetime_text(imported_at, field="imported_at") != imported_text:
            raise ValueError(f"imported_at is not in canonical UTC form — got={imported_text!r}")
        return OutsideResearchFile(
            strategy_id=required_text(row, "strategy_id"),
            file_id=required_text(row, "file_id"),
            name=required_text(row, "name"),
            kind=OutsideResearchKind(required_text(row, "kind")),
            row_count=required_int(row, "row_count"),
            columns=tuple(_column(item) for item in columns),
            imported_at=imported_at,
        )
    except (TypeError, ValueError) as error:
        raise _corrupt(strategy_id, file_id, error) from error


def _column(item: object) -> OutsideResearchColumn:
    if (
        not isinstance(item, list)
        or len(item) != 2
        or not isinstance(item[0], str)
        or not isinstance(item[1], bool)
    ):
        raise ValueError(f"column entry must be [name, numeric] — got={item!r}")
    return OutsideResearchColumn(name=item[0], numeric=item[1])


def _corrupt(strategy_id: object, file_id: object, error: Exception) -> Exception:
    return StrategyRepositoryStorageError(
        "stored outside research file failed integrity validation — "
        f"strategy_id={strategy_id} file_id={file_id}: {error}"
    )
