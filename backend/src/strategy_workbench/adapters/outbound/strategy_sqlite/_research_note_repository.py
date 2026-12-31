from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from strategy_workbench.adapters.outbound.sqlite_store.facade.database import SqliteDatabase
from strategy_workbench.adapters.outbound.sqlite_store.facade.timestamp import datetime_text
from strategy_workbench.application.strategy_design.facade.ports import (
    ResearchNote,
    RevisionVerdict,
    RevisionVerdictEntry,
)

from ._errors import StrategyRepositoryStorageError
from ._schema import migrate_schema
from ._values import optional_text, required_int, required_text


class SQLiteResearchNoteRepository:
    """전략의 연구 기록(결론 · 앱 밖 탐색 횟수 · 버전 판정)의 최신값 저장소.

    값의 범위와 전략 · 리비전이 있는지는 유스케이스가 판정한다. 이 어댑터는 원자적으로 바꿔 적고
    읽은 행이 계약에 맞는지만 본다.
    """

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        busy_timeout_seconds: float = 5.0,
    ) -> None:
        self._database = SqliteDatabase(
            path,
            label="strategy research note repository",
            error=StrategyRepositoryStorageError,
            prepare=migrate_schema,
            busy_timeout_seconds=busy_timeout_seconds,
        )

    def get(self, strategy_id: str) -> ResearchNote:
        with self._database.transaction(write=False) as connection:
            note = connection.execute(
                "SELECT conclusion, outside_trials, updated_at FROM strategy_research_notes "
                "WHERE strategy_id = ?",
                (strategy_id,),
            ).fetchone()
            verdicts = connection.execute(
                "SELECT revision, verdict, updated_at FROM strategy_revision_verdicts "
                "WHERE strategy_id = ? ORDER BY revision",
                (strategy_id,),
            ).fetchall()
        try:
            return ResearchNote(
                strategy_id=strategy_id,
                conclusion=None if note is None else optional_text(note, "conclusion"),
                outside_trials=(
                    None
                    if note is None or note["outside_trials"] is None
                    else required_int(note, "outside_trials")
                ),
                updated_at=None if note is None else _stored_time(note),
                verdicts=tuple(
                    RevisionVerdictEntry(
                        revision=required_int(row, "revision"),
                        verdict=RevisionVerdict(required_text(row, "verdict")),
                        updated_at=_stored_time(row),
                    )
                    for row in verdicts
                ),
            )
        except ValueError as error:
            raise StrategyRepositoryStorageError(
                "stored research note failed integrity validation — "
                f"strategy_id={strategy_id}: {error}"
            ) from error

    def put_note(
        self,
        strategy_id: str,
        *,
        conclusion: str | None,
        outside_trials: int | None,
        updated_at: datetime,
    ) -> None:
        with self._database.transaction(write=True) as connection:
            if conclusion is None and outside_trials is None:
                connection.execute(
                    "DELETE FROM strategy_research_notes WHERE strategy_id = ?", (strategy_id,)
                )
                return
            connection.execute(
                """
                INSERT INTO strategy_research_notes
                    (strategy_id, conclusion, outside_trials, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (strategy_id) DO UPDATE SET
                    conclusion = excluded.conclusion,
                    outside_trials = excluded.outside_trials,
                    updated_at = excluded.updated_at
                """,
                (
                    strategy_id,
                    conclusion,
                    outside_trials,
                    datetime_text(updated_at, field="research note updated_at"),
                ),
            )

    def put_verdict(
        self,
        strategy_id: str,
        revision: int,
        verdict: RevisionVerdict | None,
        *,
        updated_at: datetime,
    ) -> None:
        with self._database.transaction(write=True) as connection:
            if verdict is None:
                connection.execute(
                    "DELETE FROM strategy_revision_verdicts WHERE strategy_id = ? AND revision = ?",
                    (strategy_id, revision),
                )
                return
            connection.execute(
                """
                INSERT INTO strategy_revision_verdicts (strategy_id, revision, verdict, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (strategy_id, revision) DO UPDATE SET
                    verdict = excluded.verdict,
                    updated_at = excluded.updated_at
                """,
                (
                    strategy_id,
                    revision,
                    verdict.value,
                    datetime_text(updated_at, field="revision verdict updated_at"),
                ),
            )


def _stored_time(row: sqlite3.Row) -> datetime:
    text = required_text(row, "updated_at")
    value = datetime.fromisoformat(text)
    if datetime_text(value, field="updated_at") != text:
        raise ValueError(f"updated_at is not in canonical UTC form — got={text!r}")
    return value
