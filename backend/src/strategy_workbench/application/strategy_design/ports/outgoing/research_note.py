"""전략 설계 유스케이스가 소유하는 outgoing port: 전략의 연구 기록.

연구 기록은 사람이 적는 표시 전용 값이다 — 전략마다 결론 한 줄과 앱 밖에서 탐색한 변형 수, 버전마다
판정. 실행 · 시도 원장 · 결과 검증(PSR · DSR) 계산은 이 값을 읽지 않는다. 시도 원장은 지울 수 없지만
이 기록은 언제든 고치고 지울 수 있어 저장 자리도 따로다.

전략이나 리비전이 실제로 있는지는 이 포트가 모른다. 유스케이스(`ResearchNoteService`)가 전략 저장소
포트로 먼저 확인한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol


class RevisionVerdict(StrEnum):
    """버전 하나에 사람이 붙이는 판정. 값의 owner 다."""

    BASELINE = "baseline"
    CANDIDATE = "candidate"
    ALTERNATIVE = "alternative"
    REJECTED = "rejected"
    ON_HOLD = "on_hold"


@dataclass(frozen=True)
class RevisionVerdictEntry:
    revision: int
    verdict: RevisionVerdict
    updated_at: datetime


@dataclass(frozen=True)
class ResearchNote:
    """전략 하나의 연구 기록. 아무것도 적지 않은 전략은 빈 값이다(`updated_at` 도 None)."""

    strategy_id: str
    conclusion: str | None = None
    # 앱 밖(다른 도구 · 스크립트)에서 본 변형의 수. 시도 원장의 시도 수와 더하지 않는다.
    outside_trials: int | None = None
    updated_at: datetime | None = None
    # 리비전 오름차순.
    verdicts: tuple[RevisionVerdictEntry, ...] = ()


class ResearchNoteRepositoryPort(Protocol):
    def get(self, strategy_id: str) -> ResearchNote:
        """전략의 연구 기록. 적은 것이 없으면 빈 `ResearchNote` 다."""
        ...

    def put_note(
        self,
        strategy_id: str,
        *,
        conclusion: str | None,
        outside_trials: int | None,
        updated_at: datetime,
    ) -> None:
        """결론과 앱 밖 탐색 횟수를 통째로 바꿔 적는다. 둘 다 None 이면 행을 지운다."""
        ...

    def put_verdict(
        self,
        strategy_id: str,
        revision: int,
        verdict: RevisionVerdict | None,
        *,
        updated_at: datetime,
    ) -> None:
        """버전의 판정을 적는다. None 이면 지운다."""
        ...
