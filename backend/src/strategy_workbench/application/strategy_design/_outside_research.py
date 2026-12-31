"""전략 세션에 앱 밖 연구 파일(결과 표 · 자산 곡선 CSV)을 붙이고 훑는 유스케이스.

CSV 를 읽는 규칙 · 크기 상한 · 숫자 열과 종류 판정의 owner 다. 값은 가져온 그대로 보이고 다시
계산하지 않는다 — 정렬과 쪽 나눔만 한다.
"""

from __future__ import annotations

import csv
import io
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

from .ports.outgoing.outside_research import (
    OutsideResearchColumn,
    OutsideResearchFile,
    OutsideResearchKind,
    OutsideResearchRepositoryPort,
)
from .ports.outgoing.strategy_repository import StrategyRepositoryPort

OUTSIDE_FILE_MAX_CHARACTERS = 8_000_000
"""CSV 원문의 글자 수 상한. 요청 본문 하나로 받고 조회마다 다시 읽는 크기다."""

OUTSIDE_FILE_MAX_ROWS = 50_000
OUTSIDE_FILE_MAX_COLUMNS = 60
OUTSIDE_FILE_NAME_MAX_LENGTH = 120
OUTSIDE_FILES_MAX = 30
"""전략 하나에 붙이는 파일 수의 상한."""

OUTSIDE_ROWS_PAGE_MAX = 200
OUTSIDE_CURVES_MAX = 8
"""한 번의 곡선 조회가 내는 열 수의 상한."""

OutsideResearchRejection = Literal[
    "name_invalid",
    "empty",
    "malformed",
    "too_large",
    "too_many_rows",
    "too_many_columns",
    "duplicate_column",
    "ragged_row",
    "too_many_files",
    "column_unknown",
    "not_curves",
]

OutsideResearchCell = str | None
"""표의 한 칸. 가져온 글자 그대로(앞뒤 공백만 뗀다)이고 빈 칸은 None 이다. 숫자 열의 칸도 글자다 —
`005930` 이나 `0.60` 을 숫자로 바꿔 적으면 원문과 달라진다. `nan` · `NA` 같은 결측 표기도 글자
그대로 보이고, 값이 없는 칸으로 치는 것은 숫자 열 판정과 가릴 때뿐이다."""

_MISSING = frozenset({"", "nan", "NaN", "NA", "null", "None"})
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
# 숫자로 읽는 글자: 평범한 십진 · 지수 표기만. `float()` 가 받는 밑줄(`5_20`) · 전각 숫자 · `inf` 는
# 이름이나 코드일 수 있어 숫자로 보지 않는다.
_PLAIN_NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?", re.ASCII)


class InvalidOutsideResearchError(ValueError):
    """가져오려는 파일이나 조회 요청이 규칙을 어겼다. `reason` 이 어긴 규칙이다."""

    def __init__(self, message: str, *, reason: OutsideResearchRejection) -> None:
        super().__init__(message)
        self.reason: OutsideResearchRejection = reason


@dataclass(frozen=True)
class OutsideResearchListing:
    files: tuple[OutsideResearchFile, ...]
    # 결과 표(곡선 파일 제외)의 줄 수 합 — 앱 밖에서 본 변형 수의 근거로 보인다.
    table_rows: int


@dataclass(frozen=True)
class OutsideResearchRows:
    file: OutsideResearchFile
    offset: int
    rows: tuple[tuple[OutsideResearchCell, ...], ...]


@dataclass(frozen=True)
class OutsideResearchSeries:
    name: str
    values: tuple[float | None, ...]


@dataclass(frozen=True)
class OutsideResearchCurves:
    file: OutsideResearchFile
    sessions: tuple[date, ...]
    series: tuple[OutsideResearchSeries, ...]


class OutsideResearchService:
    def __init__(
        self,
        files: OutsideResearchRepositoryPort,
        strategies: StrategyRepositoryPort,
        *,
        new_id: Callable[[], str],
        now: Callable[[], datetime],
    ) -> None:
        self._files = files
        self._strategies = strategies
        self._new_id = new_id
        self._now = now

    def list(self, strategy_id: str) -> OutsideResearchListing:
        """전략에 붙은 파일과 결과 표 줄 수 합.

        Raises:
            StrategyNotFoundError: 없는 전략일 때.
        """
        self._strategies.get(strategy_id)
        files = self._files.list(strategy_id)
        return OutsideResearchListing(
            files=files,
            table_rows=sum(
                file.row_count for file in files if file.kind is OutsideResearchKind.TABLE
            ),
        )

    def import_file(self, strategy_id: str, *, name: str, content: str) -> OutsideResearchFile:
        """CSV 원문을 읽어 모양을 판정하고 전략에 붙인다.

        Raises:
            StrategyNotFoundError: 없는 전략일 때.
            InvalidOutsideResearchError: 이름 · 크기 · 표 모양이 규칙을 어기거나 파일이 이미
                `OUTSIDE_FILES_MAX` 개일 때.
        """
        self._strategies.get(strategy_id)
        label = name.strip()
        if not 0 < len(label) <= OUTSIDE_FILE_NAME_MAX_LENGTH:
            raise InvalidOutsideResearchError(
                "outside research file name must be 1 to "
                f"{OUTSIDE_FILE_NAME_MAX_LENGTH} characters — strategy_id={strategy_id} "
                f"length={len(label)}",
                reason="name_invalid",
            )
        if len(content) > OUTSIDE_FILE_MAX_CHARACTERS:
            raise InvalidOutsideResearchError(
                "outside research file is too large — "
                f"strategy_id={strategy_id} name={label!r} characters={len(content)} "
                f"max_characters={OUTSIDE_FILE_MAX_CHARACTERS}",
                reason="too_large",
            )
        table = _parse(content, context=f"strategy_id={strategy_id} name={label!r}")
        if len(self._files.list(strategy_id)) >= OUTSIDE_FILES_MAX:
            raise InvalidOutsideResearchError(
                "strategy already holds the maximum number of outside research files — "
                f"strategy_id={strategy_id} max_files={OUTSIDE_FILES_MAX}",
                reason="too_many_files",
            )
        file = OutsideResearchFile(
            strategy_id=strategy_id,
            file_id=self._new_id(),
            name=label,
            kind=table.kind,
            row_count=len(table.rows),
            columns=table.columns,
            imported_at=self._now(),
        )
        self._files.add(file, content)
        return file

    def rows(
        self,
        strategy_id: str,
        file_id: str,
        *,
        offset: int = 0,
        limit: int = OUTSIDE_ROWS_PAGE_MAX,
        sort_by: str | None = None,
        descending: bool = False,
    ) -> OutsideResearchRows:
        """파일의 줄을 쪽으로 나눠 읽는다. `sort_by` 가 없으면 파일의 순서다.

        칸은 가져온 글자 그대로 낸다. 가릴 때만 숫자 열을 숫자로 읽고, 그 밖의 열은 글자로
        가린다. 빈 칸(숫자 열에서 숫자로 읽히지 않는 칸 포함)은 방향과 무관하게 맨 뒤다. 어느 열이
        숫자인지는 가져올 때 판정해 둔 요약을 따른다.

        Raises:
            OutsideResearchFileNotFoundError: 그 전략에 그런 파일이 없을 때.
            InvalidOutsideResearchError: `sort_by` 가 그 파일에 없는 열일 때.
        """
        file, content = self._files.content(strategy_id, file_id)
        table = _parse(content, context=f"strategy_id={strategy_id} file_id={file_id}")
        rows = list(table.rows)
        if sort_by is not None:
            index = _column_index(file.columns, sort_by, file)
            rows = _sorted(rows, index, numeric=file.columns[index].numeric, descending=descending)
        return OutsideResearchRows(
            file=file,
            offset=offset,
            rows=tuple(
                tuple(cell.strip() or None for cell in row) for row in rows[offset : offset + limit]
            ),
        )

    def curves(
        self, strategy_id: str, file_id: str, columns: Sequence[str]
    ) -> OutsideResearchCurves:
        """곡선 파일에서 고른 열의 값. 가져온 값 그대로이고 기준을 다시 맞추지 않는다. 파일의 줄
        순서와 무관하게 날짜순으로 낸다. 곡선 파일인지는 가져올 때 판정해 둔 요약을 따른다.

        Raises:
            OutsideResearchFileNotFoundError: 그 전략에 그런 파일이 없을 때.
            InvalidOutsideResearchError: 곡선 파일이 아니거나 없는 열을 골랐을 때.
        """
        file, content = self._files.content(strategy_id, file_id)
        if file.kind is not OutsideResearchKind.CURVES:
            raise InvalidOutsideResearchError(
                "outside research file is not a curve file — "
                f"strategy_id={strategy_id} file_id={file_id} kind={file.kind.value}",
                reason="not_curves",
            )
        table = _parse(content, context=f"strategy_id={strategy_id} file_id={file_id}")
        indexes = {name: _column_index(file.columns, name, file) for name in columns}
        rows = sorted(table.rows, key=lambda row: row[0].strip())
        return OutsideResearchCurves(
            file=file,
            sessions=tuple(date.fromisoformat(row[0].strip()) for row in rows),
            series=tuple(
                OutsideResearchSeries(name=name, values=tuple(_number(row[index]) for row in rows))
                for name, index in indexes.items()
            ),
        )

    def delete(self, strategy_id: str, file_id: str) -> None:
        """파일을 지운다.

        Raises:
            OutsideResearchFileNotFoundError: 그 전략에 그런 파일이 없을 때.
        """
        self._files.delete(strategy_id, file_id)


@dataclass(frozen=True)
class _Table:
    columns: tuple[OutsideResearchColumn, ...]
    rows: tuple[tuple[str, ...], ...]
    kind: OutsideResearchKind


def _parse(content: str, *, context: str) -> _Table:
    """CSV 원문을 머리 줄과 값 줄로 읽고 숫자 열 · 종류를 판정한다.

    빈 줄은 건너뛴다. 이름 없는 머리 칸(색인을 함께 쓴 표의 첫 칸)은 자리 번호(`#1`)로 부른다.
    `_MISSING` 의 글자는 숫자가 없다는 표시라, 숫자 열을 판정하고 가릴 때 값이 없는 칸으로 본다.
    """
    reader = csv.reader(io.StringIO(content.removeprefix("\ufeff"), newline=""))
    try:
        lines = [line for line in reader if any(cell.strip() for cell in line)]
    except csv.Error as error:
        raise InvalidOutsideResearchError(
            f"outside research file is not readable as CSV — {context} line={reader.line_num}: "
            f"{error}",
            reason="malformed",
        ) from error
    if len(lines) < 2:
        raise InvalidOutsideResearchError(
            f"outside research file has no data rows — {context} lines={len(lines)}",
            reason="empty",
        )
    header, *body = lines
    if len(header) > OUTSIDE_FILE_MAX_COLUMNS:
        raise InvalidOutsideResearchError(
            "outside research file has too many columns — "
            f"{context} columns={len(header)} max_columns={OUTSIDE_FILE_MAX_COLUMNS}",
            reason="too_many_columns",
        )
    if len(body) > OUTSIDE_FILE_MAX_ROWS:
        raise InvalidOutsideResearchError(
            "outside research file has too many rows — "
            f"{context} rows={len(body)} max_rows={OUTSIDE_FILE_MAX_ROWS}",
            reason="too_many_rows",
        )
    names = [cell.strip() or f"#{position}" for position, cell in enumerate(header, start=1)]
    if len(set(names)) != len(names):
        raise InvalidOutsideResearchError(
            f"outside research file repeats a column name — {context} columns={names}",
            reason="duplicate_column",
        )
    for number, row in enumerate(body, start=2):
        if len(row) != len(names):
            raise InvalidOutsideResearchError(
                "outside research file has a row whose cell count differs from the header — "
                f"{context} line={number} cells={len(row)} columns={len(names)}",
                reason="ragged_row",
            )
    columns = tuple(
        OutsideResearchColumn(name=name, numeric=_is_numeric([row[index] for row in body]))
        for index, name in enumerate(names)
    )
    rows = tuple(tuple(row) for row in body)
    return _Table(columns=columns, rows=rows, kind=_kind(columns, rows))


def _is_numeric(cells: Sequence[str]) -> bool:
    present = [cell.strip() for cell in cells if cell.strip() not in _MISSING]
    return bool(present) and all(_finite(cell) is not None for cell in present)


def _finite(text: str) -> float | None:
    if _PLAIN_NUMBER.fullmatch(text) is None:
        return None
    value = float(text)
    return value if math.isfinite(value) else None


def _number(text: str) -> float | None:
    stripped = text.strip()
    return None if stripped in _MISSING else _finite(stripped)


def _sorted(
    rows: list[tuple[str, ...]], index: int, *, numeric: bool, descending: bool
) -> list[tuple[str, ...]]:
    """한 열로 가린다(같은 값은 파일의 순서). 숫자 열은 숫자로 읽은 값, 글자 열은 글자로 견주고
    값이 없는 칸은 맨 뒤다."""
    if numeric:
        numbers = [(value, row) for row in rows if (value := _number(row[index])) is not None]
        numbers.sort(key=lambda item: item[0], reverse=descending)
        return [row for _value, row in numbers] + [
            row for row in rows if _number(row[index]) is None
        ]
    texts = [(value, row) for row in rows if (value := row[index].strip())]
    texts.sort(key=lambda item: item[0], reverse=descending)
    return [row for _value, row in texts] + [row for row in rows if not row[index].strip()]


def _kind(
    columns: tuple[OutsideResearchColumn, ...], rows: tuple[tuple[str, ...], ...]
) -> OutsideResearchKind:
    """첫 열이 모두 서로 다른 날짜(YYYY-MM-DD)이고 나머지 열이 모두 숫자면 곡선, 아니면 결과
    표다. 같은 날짜가 두 번 나오는 표는 한 날짜에 값이 하나인 곡선이 아니다."""
    if len(columns) < 2 or not all(column.numeric for column in columns[1:]):
        return OutsideResearchKind.TABLE
    dates = [row[0].strip() for row in rows]
    if len(set(dates)) != len(dates) or not all(_ISO_DATE.fullmatch(text) for text in dates):
        return OutsideResearchKind.TABLE
    try:
        for text in dates:
            date.fromisoformat(text)
    except ValueError:
        return OutsideResearchKind.TABLE
    return OutsideResearchKind.CURVES


def _column_index(
    columns: tuple[OutsideResearchColumn, ...], name: str, file: OutsideResearchFile
) -> int:
    for index, column in enumerate(columns):
        if column.name == name:
            return index
    raise InvalidOutsideResearchError(
        "outside research file has no such column — "
        f"strategy_id={file.strategy_id} file_id={file.file_id} column={name!r}",
        reason="column_unknown",
    )
