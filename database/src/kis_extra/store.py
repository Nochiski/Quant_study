"""`data/raw/kis_extra.db` 저장 — 조회 하나의 응답 전체를 한 판본으로 쌓는다(N-90).

  파일       처음 한 번 `create` 로만 만든다. 매일 실행이 쓰는 `open_ledger` 는 파일이 없거나 0바이트면 `LedgerMissing` 이다 —
             사라진 원장을 새 파일이 덮으면 토요일 백업이 마지막 온전한 사본을 지운다.
  칸         응답 칸 이름 그대로, 값은 받은 문자열 그대로(TEXT). 칸 목록을 미리 정해 두지 않는다 — 다시 받을 수 없는 자료라
             응답에 새 칸이 생기면 거절하지 않고 칸을 더한다.
  판본       판본 단위 = (거래일, 계열, 받은 시각). 내용이 직전 판본과 같으면 넣지 않는다(행 순서만 다르면 같은 내용이다).
             다르면 새 판본을 더하고 옛 판본은 둔다. 직전 판본이 그날 값으로 볼 수 없는 것이면 내용이 같아도 새로 넣는다.
  is_day_value  1 = 그날 값으로 볼 수 있는 시각에 받았다. 0 = 저장만 한다(장이 덜 끝났거나 야간장이 열린 뒤).

실행 기록(`run_log`) · 수집 기록(`ingest_log`)은 매크로 원장과 같은 표 · 함수(`macro.store`)를 쓴다.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Mapping, Sequence
from pathlib import Path

from macro import store as ledger

_COLUMN = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_META_DDL = ("trade_date TEXT NOT NULL, series TEXT NOT NULL, row_no INTEGER NOT NULL, fetched_at_utc TEXT NOT NULL, "
             "run_id INTEGER NOT NULL, is_backfill INTEGER NOT NULL, is_day_value INTEGER NOT NULL, "
             "req_params TEXT NOT NULL")
_META = tuple(part.split()[0] for part in _META_DDL.split(", "))


class LedgerMissing(RuntimeError):
    """원장 파일이 없거나 0바이트다."""


def create(path: Path) -> None:
    if path.exists():
        raise FileExistsError(f"원장이 이미 있다: data/raw/{path.name} size={path.stat().st_size}")
    ledger.connect(path).close()


def open_ledger(path: Path) -> sqlite3.Connection:
    if not path.exists() or path.stat().st_size == 0:
        raise LedgerMissing(f"원장 data/raw/{path.name} 가 없거나 0바이트다 — 새로 만들지 않는다. 백업에서 되살린다"
                            "(한 번도 없었으면 --init)")
    return ledger.connect(path)


def _cell(v: object) -> str | None:
    return v if v is None or isinstance(v, str) else json.dumps(v, ensure_ascii=False)


def _content(rows: Sequence[Mapping[str, str | None]]) -> list[str]:
    """행 순서와 빈 칸(null)의 유무에 기대지 않는 내용 비교값."""
    return sorted(json.dumps({k: v for k, v in r.items() if v is not None}, sort_keys=True, ensure_ascii=False)
                  for r in rows)


def _ensure_columns(con: sqlite3.Connection, table: str, columns: Sequence[str]) -> list[str]:
    """표와 칸을 갖추고, 저장된 응답 칸 이름을 돌려준다."""
    bad = [c for c in columns if not _COLUMN.fullmatch(c) or c.lower() in _META]
    if bad:
        raise ValueError(f"{table} 응답 칸 이름을 표에 쓸 수 없다: {bad[:3]}")
    con.execute(f"CREATE TABLE IF NOT EXISTS {table} ({_META_DDL}, "
                "PRIMARY KEY (trade_date, series, fetched_at_utc, row_no))")
    have = [str(r[1]) for r in con.execute(f"PRAGMA table_info({table})")]
    for c in columns:
        if c not in have:
            con.execute(f'ALTER TABLE {table} ADD COLUMN "{c}" TEXT')
            have.append(c)
    return [c for c in have if c not in _META]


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
