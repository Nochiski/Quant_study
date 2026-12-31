"""전략 설계 유스케이스가 소유하는 outgoing port: 전략 세션에 붙여 둔 앱 밖 연구 파일.

앱 밖(다른 도구 · 스크립트)에서 돌린 탐색의 결과 표와 자산 곡선을 CSV 원문 그대로 보관한다. 앱이
계산한 값이 아니라서 실행 · 시도 원장 · 결과 검증(PSR · DSR) 계산은 이 파일을 읽지 않는다.

파일의 모양(열 이름 · 숫자 열 · 종류)은 유스케이스(`OutsideResearchService`)가 가져올 때 한 번
판정해 함께 맡기고, 그 뒤의 목록 · 줄 · 곡선 조회는 모두 그 판정을 따른다. 전략이 실제로 있는지도
유스케이스가 전략 저장소 포트로 먼저 확인한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol


class OutsideResearchKind(StrEnum):
    """가져온 파일의 종류. 값의 owner 다."""

    # 한 줄이 변형 하나인 결과 표.
    TABLE = "table"
    # 첫 열이 날짜이고 나머지 열이 변형마다의 곡선 값인 표.
    CURVES = "curves"


@dataclass(frozen=True)
class OutsideResearchColumn:
    name: str
    # 빈 칸을 뺀 모든 값이 유한한 숫자인 열.
    numeric: bool


@dataclass(frozen=True)
class OutsideResearchFile:
    """가져온 파일 하나의 요약. 원문은 `OutsideResearchRepositoryPort.content` 로 따로 읽는다."""

    strategy_id: str
    file_id: str
    name: str
    kind: OutsideResearchKind
    # 머리 줄을 뺀 줄 수.
    row_count: int
    columns: tuple[OutsideResearchColumn, ...]
    imported_at: datetime


class OutsideResearchFileNotFoundError(LookupError):
    """그 전략에 그런 파일이 없다."""


class OutsideResearchRepositoryPort(Protocol):
    def list(self, strategy_id: str) -> tuple[OutsideResearchFile, ...]:
        """전략에 붙은 파일 요약. 가져온 순서다."""
        ...

    def add(self, file: OutsideResearchFile, content: str) -> None:
        """파일 요약과 CSV 원문을 함께 적는다."""
        ...

    def content(self, strategy_id: str, file_id: str) -> tuple[OutsideResearchFile, str]:
        """파일 요약과 CSV 원문.

        Raises:
            OutsideResearchFileNotFoundError: 그 전략에 그런 파일이 없을 때.
        """
        ...

    def delete(self, strategy_id: str, file_id: str) -> None:
        """파일을 지운다.

        Raises:
            OutsideResearchFileNotFoundError: 그 전략에 그런 파일이 없을 때.
        """
        ...
