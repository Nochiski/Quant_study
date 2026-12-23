"""`data/raw/kis_extra.db` 저장 — 조회 하나의 응답 전체를 한 판본으로 쌓는다(N-90).

  파일       처음 한 번 `create` 로만 만든다. 매일 실행이 쓰는 `open_ledger` 는 파일이 없거나 0바이트면 `LedgerMissing` 이다 —
             사라진 원장을 새 파일이 덮으면 토요일 백업이 마지막 온전한 사본을 지운다.
  본문       받은 응답은 칸으로 풀기 전에 `kis_deriv_response` 에 통째로 남긴다(`store_response`, 실패한 응답도). 모양이 바뀌어
             표로 풀지 못한 날도 여기서 다시 풀 수 있다.
  칸         응답 칸 이름 그대로, 값은 받은 문자열 그대로(TEXT). 칸 목록을 미리 정해 두지 않는다 — 다시 받을 수 없는 자료라
             응답에 새 칸이 생기면 칸을 더한다. 표에 쓸 수 없는 이름이면 `BadColumns` 다(본문은 남아 있다).
  판본       판본 단위 = (거래일, 계열, 받은 시각). 내용이 직전 판본과 같으면 넣지 않는다(행 순서만 다르면 같은 내용이다).
             다르면 새 판본을 더하고 옛 판본은 둔다. 직전 판본이 그날 값으로 볼 수 없는 것이면 내용이 같아도 새로 넣는다.
  정본       같은 날 그날 값(`is_day_value=1`)이 여럿이면 받은 시각이 가장 늦은 것이 정본이다.
  is_day_value  1 = 그날 값으로 볼 수 있는 시각에 받았다. 0 = 저장만 한다(시각이 벗어났거나, 모양이 다르거나,
             전부 0 이거나, 직전 거래일의 그날 값과 같다).

실행 기록(`run_log`) · 수집 기록(`ingest_log`)은 매크로 원장과 같은 표 · 함수(`macro.store`)를 쓴다.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from macro import store as ledger

_COLUMN = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_META_DDL = ("trade_date TEXT NOT NULL, series TEXT NOT NULL, row_no INTEGER NOT NULL, fetched_at_utc TEXT NOT NULL, "
             "run_id INTEGER NOT NULL, is_backfill INTEGER NOT NULL, is_day_value INTEGER NOT NULL, "
             "req_params TEXT NOT NULL")
_META = tuple(part.split()[0] for part in _META_DDL.split(", "))


_RESPONSE_DDL = """CREATE TABLE IF NOT EXISTS kis_deriv_response (
  response_id INTEGER PRIMARY KEY, trade_date TEXT NOT NULL, series TEXT NOT NULL, fetched_at_utc TEXT NOT NULL,
  run_id INTEGER NOT NULL, req_params TEXT NOT NULL, body TEXT NOT NULL)"""


class BadColumns(ValueError):
    """응답 칸 이름을 표의 칸으로 쓸 수 없다."""


class LedgerMissing(RuntimeError):
    """원장 파일이 없거나 0바이트다."""


def create(path: Path, clock: Callable[[], dt.datetime]) -> None:
    """원장을 만들고 만든 때를 `run_log` 에 남긴다 — 그 앞의 거래일은 빠졌다고 보지 않는다."""
    if path.exists():
        raise FileExistsError(f"원장이 이미 있다: data/raw/{path.name} size={path.stat().st_size}")
    con = ledger.connect(path)
    ledger.finish_run(con, ledger.start_run(con, backfill=False, args="--init", clock=clock), "원장을 만들었다")
    con.close()


def open_ledger(path: Path) -> sqlite3.Connection:
    if not path.exists() or path.stat().st_size == 0:
        raise LedgerMissing(f"원장 data/raw/{path.name} 가 없거나 0바이트다 — 새로 만들지 않는다. 백업에서 되살린다"
                            "(한 번도 없었으면 --init)")
    return ledger.connect(path)


def _cell(v: object) -> str | None:
    return v if v is None or isinstance(v, str) else json.dumps(v, ensure_ascii=False)


def _content(rows: Sequence[Mapping[str, str | None]]) -> list[str]:
    """행 순서, 빈 칸(null)의 유무, 칸 이름의 대소문자에 기대지 않는 내용 비교값."""
    return sorted(json.dumps({k.lower(): v for k, v in r.items() if v is not None}, sort_keys=True, ensure_ascii=False)
                  for r in rows)


def _stored_columns(con: sqlite3.Connection, table: str) -> list[str]:
    return [c for c in (str(r[1]) for r in con.execute(f"PRAGMA table_info({table})")) if c not in _META]


def _ensure_columns(con: sqlite3.Connection, table: str, columns: Sequence[str]) -> list[str]:
    """표와 칸을 갖추고, 저장된 응답 칸 이름을 돌려준다. SQLite 는 칸 이름의 대소문자를 구별하지 않는다."""
    bad = [c for c in columns if not _COLUMN.fullmatch(c) or c.lower() in _META]
    if bad:
        raise BadColumns(f"칸 이름을 표에 쓸 수 없다: {bad[:3]}")
    if len({c.lower() for c in columns}) != len(columns):
        raise BadColumns("칸 이름이 대소문자만 다르다")
    con.execute(f"CREATE TABLE IF NOT EXISTS {table} ({_META_DDL}, "
                "PRIMARY KEY (trade_date, series, fetched_at_utc, row_no))")
    have = {c.lower() for c in _stored_columns(con, table)}
    for c in columns:
        if c.lower() not in have:
            con.execute(f'ALTER TABLE {table} ADD COLUMN "{c}" TEXT')
    return _stored_columns(con, table)


def store_response(con: sqlite3.Connection, body: object, *, trade_date: str, series: str, params: Mapping[str, str],
                   ctx: ledger.RunContext, fetched_at: str) -> None:
    """응답 본문을 통째로 남긴다. 커밋은 호출부가 한다 — 칸으로 풀기 전에 확정한다."""
    con.execute(_RESPONSE_DDL)
    con.execute("INSERT INTO kis_deriv_response (trade_date, series, fetched_at_utc, run_id, req_params, body) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (trade_date, series, fetched_at, ctx.run_id, json.dumps(dict(params), ensure_ascii=False),
                 json.dumps(body, ensure_ascii=False)))


def last_day_value(con: sqlite3.Connection, table: str, *, series: str, before: str,
                   columns: Sequence[str]) -> tuple[str, tuple[str | None, ...]] | None:
    """`before` 앞의 가장 최근 그날 값(거래일, `columns` 의 값). 없으면 None."""
    if not {c.lower() for c in columns} <= {c.lower() for c in _stored_columns(con, table)}:
        return None
    row = con.execute(f"SELECT trade_date, {', '.join(columns)} FROM {table} WHERE series=? AND trade_date<? "
                      "AND is_day_value=1 ORDER BY trade_date DESC, fetched_at_utc DESC LIMIT 1",
                      (series, before)).fetchone()
    return None if row is None else (str(row[0]), tuple(row[1:]))


def has_day_value(con: sqlite3.Connection, table: str, *, trade_date: str, series: str) -> bool:
    if not _stored_columns(con, table):
        return False                     # 아직 한 번도 받은 적이 없다
    return con.execute(f"SELECT 1 FROM {table} WHERE trade_date=? AND series=? AND is_day_value=1 LIMIT 1",
                       (trade_date, series)).fetchone() is not None


def store_snapshot(con: sqlite3.Connection, table: str, rows: Sequence[Mapping[str, object]], *, trade_date: str,
                   series: str, params: Mapping[str, str], ctx: ledger.RunContext, fetched_at: str,
                   is_day_value: bool) -> int:
    """응답 행 전체를 한 판본으로 넣고 넣은 행 수를 돌려준다(직전 판본과 같으면 0). 커밋은 호출부가 한다."""
    cells = [{k: _cell(v) for k, v in r.items()} for r in rows]
    columns = list(dict.fromkeys(k for r in cells for k in r))
    stored = _ensure_columns(con, table, columns)
    cols = ", ".join(f'"{c}"' for c in stored)
    latest = con.execute(
        f"SELECT is_day_value, {cols} FROM {table} WHERE trade_date=? AND series=? AND fetched_at_utc="
        f"(SELECT MAX(fetched_at_utc) FROM {table} WHERE trade_date=? AND series=?)",
        (trade_date, series, trade_date, series)).fetchall()
    same = _content([dict(zip(stored, r[1:], strict=True)) for r in latest]) == _content(cells)
    if same and latest and int(latest[0][0]) >= int(is_day_value):
        return 0
    names = ", ".join((*_META, *(f'"{c}"' for c in columns)))
    asked = json.dumps(dict(params), ensure_ascii=False)
    con.executemany(
        f"INSERT INTO {table} ({names}) VALUES ({', '.join('?' * (len(_META) + len(columns)))})",
        [(trade_date, series, i, fetched_at, ctx.run_id, int(ctx.backfill), int(is_day_value), asked,
          *(r.get(c) for c in columns)) for i, r in enumerate(cells)])
    return len(cells)
