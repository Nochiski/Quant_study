"""전략의 연구 기록(결론 · 앱 밖 탐색 횟수 · 버전 판정)을 읽고 고치는 유스케이스."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from .ports.outgoing.research_note import (
    ResearchNote,
    ResearchNoteRepositoryPort,
    RevisionVerdict,
)
from .ports.outgoing.strategy_repository import StrategyRepositoryPort

CONCLUSION_MAX_LENGTH = 300
"""결론의 글자 수 상한. 세션 머리의 한 칸에 들어가는 길이다."""

OUTSIDE_TRIALS_MAX = 1_000_000_000
"""앱 밖 탐색 횟수의 상한. 저장 칸(정수)을 넘치게 하는 오타를 막는다."""


class InvalidResearchNoteError(ValueError):
    """연구 기록의 값이 범위를 어겼다. 저장 전에 거절한다. `field` 는 어긴 칸의 이름이다."""

    def __init__(self, message: str, *, field: str) -> None:
        super().__init__(message)
        self.field = field


class ResearchNoteService:
    def __init__(
        self,
        notes: ResearchNoteRepositoryPort,
        strategies: StrategyRepositoryPort,
        *,
        now: Callable[[], datetime],
    ) -> None:
        self._notes = notes
        self._strategies = strategies
        self._now = now

    def get(self, strategy_id: str) -> ResearchNote:
        """전략의 연구 기록.

        Raises:
            StrategyNotFoundError: 없는 전략일 때.
        """
        self._strategies.get(strategy_id)
        return self._notes.get(strategy_id)

    def update(
        self, strategy_id: str, *, conclusion: str | None, outside_trials: int | None
    ) -> ResearchNote:
        """결론과 앱 밖 탐색 횟수를 통째로 바꿔 적는다. 값 규칙의 owner 다.

        결론은 앞뒤 공백을 떼고 남은 글이 없으면 없는 것으로 본다.

        Raises:
            StrategyNotFoundError: 없는 전략일 때.
            InvalidResearchNoteError: 결론이 `CONCLUSION_MAX_LENGTH` 자를 넘거나 횟수가
                0 ~ `OUTSIDE_TRIALS_MAX` 밖일 때.
        """
        self._strategies.get(strategy_id)
        text = None if conclusion is None else conclusion.strip() or None
        if text is not None and len(text) > CONCLUSION_MAX_LENGTH:
            raise InvalidResearchNoteError(
                "research conclusion is too long — "
                f"strategy_id={strategy_id} length={len(text)} max_length={CONCLUSION_MAX_LENGTH}",
                field="conclusion",
            )
        if outside_trials is not None and not 0 <= outside_trials <= OUTSIDE_TRIALS_MAX:
            raise InvalidResearchNoteError(
                "outside trial count is out of range — "
                f"strategy_id={strategy_id} outside_trials={outside_trials} "
                f"min=0 max={OUTSIDE_TRIALS_MAX}",
                field="outside_trials",
            )
        self._notes.put_note(
            strategy_id,
            conclusion=text,
            outside_trials=outside_trials,
            updated_at=self._now(),
        )
        return self._notes.get(strategy_id)

    def set_verdict(
        self, strategy_id: str, revision: int, verdict: RevisionVerdict | None
    ) -> ResearchNote:
        """버전의 판정을 적거나(None 이면) 지운다.

        Raises:
            StrategyNotFoundError: 없는 전략 · 리비전일 때.
        """
        self._strategies.get(strategy_id, revision)
        self._notes.put_verdict(strategy_id, revision, verdict, updated_at=self._now())
        return self._notes.get(strategy_id)
