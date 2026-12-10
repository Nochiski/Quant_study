"""매크로 원장(`data/raw/macro.db`) 저장 — 표 두 종류의 판본 규칙 · 실행 기록 · 수집 기록(N-78).

  표         원천 응답 칸 이름 그대로, 값은 받은 문자열 그대로(TEXT). 모든 행에 받은 시각(`fetched_at_utc`) · 요청 날짜 ·
             실행 번호(`run_id`) · 백필 표시(`is_backfill`)를 싣는다. 형 변환 · 이름 바꾸기 · 확정 판정은 stage 몫이다.
  판본       내용이 직전 판본과 같으면 새 행을 만들지 않는다. 다르면 새 판본을 더하고 옛 판본은 그대로 둔다 — 지금 값은
             받은 시각이 가장 늦은 판본이다.
             · `SnapshotTable`(KRX 파생 — 한 콜이 그날 전체): 판본 단위 = (요청 날짜, 받은 시각)의 응답 전체. 행은 응답
               순서(`row_no`)로 구분한다. 종목코드를 키로 쓰지 않는다 — 주간 · 야간 행이 같은 `ISU_CD` 로 오고(DEFECT-M1),
               코스닥150 위클리 옵션은 종목명까지 같아 세션을 가릴 칸이 없다. 새 판본의 행이 직전 판본보다 적으면
               `SnapshotCount.shrunk` 로 알린다(일부만 온 응답일 수 있다 — 저장은 하고 호출부가 실패로 남긴다). 처음 받은
               응답이 일부뿐인 경우는 견줄 판본이 없어 가리지 못한다.
             · `SeriesTable`(ECOS · KIS — 계열 · 날짜마다 한 행): 판본 단위 = (계열, 날짜, 받은 시각).
  백필 표시  `is_backfill=0` 은 '앞선 실시간 실행이 이 계열을 이미 들여다봤고, 그 뒤에 새로 보인 값'이라는 뜻이다 — 그때만
             받은 시각이 공개 시각의 상한이 된다. `--backfill` 실행과, 계열을 처음 들여다본 실시간 실행이 넣은 행은 1 이다
             (소급분은 지금 값이지 발표 당시 값이 아니다).
  기록       `run_log`(실행마다 한 줄) · `ingest_log`(수집 단위마다 한 줄, 덧붙이기만 한다 — 실패한 시도와 그 콜 수도 남는다).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from daily.runlog import TS_FORMAT

KST = dt.timezone(dt.timedelta(hours=9))

_RUN_DDL = """CREATE TABLE IF NOT EXISTS run_log (
  run_id INTEGER PRIMARY KEY AUTOINCREMENT, started_utc TEXT NOT NULL, ended_utc TEXT,
  mode TEXT NOT NULL, args TEXT NOT NULL, summary TEXT)"""
_INGEST_DDL = """CREATE TABLE IF NOT EXISTS ingest_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL, source TEXT NOT NULL, series TEXT NOT NULL,
  req_from TEXT NOT NULL, req_to TEXT NOT NULL, fetched_at_utc TEXT NOT NULL,
  n_calls INTEGER NOT NULL, n_rows INTEGER NOT NULL, n_new INTEGER NOT NULL,
  status TEXT NOT NULL, note TEXT, is_backfill INTEGER NOT NULL)"""
_INGEST_INDEX = "CREATE INDEX IF NOT EXISTS ingest_log_series ON ingest_log (source, series, req_from)"


class ShapeError(ValueError):
    """응답 모양이 기대와 다르다 — 그 저장 호출(KRX 는 그날 응답 전체, ECOS 는 항목, KIS 는 쪽 하나)은 한 행도 넣지 않는다."""


@dataclass(frozen=True)
class SnapshotTable:
    """한 콜이 그날 전체인 표."""

    name: str
    columns: tuple[str, ...]             # 응답 칸 — 이 집합과 다르면 ShapeError
    date_col: str = "BAS_DD"             # 응답 행의 날짜 칸 — 요청 날짜와 다르면 ShapeError


@dataclass(frozen=True)
class SeriesTable:
    """계열 · 날짜마다 한 행인 표."""

    name: str
    columns: tuple[str, ...]
    date_col: str


@dataclass(frozen=True)
class RunContext:
    run_id: int
    backfill: bool                       # `--backfill` 실행
    clock: Callable[[], dt.datetime]     # 시간대 있는 지금 시각

    def now(self) -> str:
        return self.clock().strftime(TS_FORMAT)


@dataclass(frozen=True)
class SnapshotCount:
    n_new: int                           # 새 판본으로 들어간 행(직전 판본과 내용이 같으면 0)
    n_before: int                        # 직전 판본의 행 수(처음 받은 날이면 0)

    @property
    def shrunk(self) -> bool:
        return 0 < self.n_new < self.n_before


@dataclass(frozen=True)
class VersionCount:
    n_new: int                           # 새 판본으로 들어간 행
    n_same: int                          # 직전 판본과 같아 건너뛴 행


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=120)
    con.execute("PRAGMA journal_mode=WAL")
    for ddl in (_RUN_DDL, _INGEST_DDL, _INGEST_INDEX):
        con.execute(ddl)
    con.commit()
    return con


def open_for_plan(path: Path) -> sqlite3.Connection:
    """`--plan` 용 — 파일이 있으면 읽기 전용으로, 없으면 빈 기록 표만 있는 메모리 DB 를 연다(파일을 만들지 않는다)."""
    if path.exists():
        return sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)
    con = sqlite3.connect(":memory:")
    for ddl in (_RUN_DDL, _INGEST_DDL):
        con.execute(ddl)
    return con


def start_run(con: sqlite3.Connection, *, backfill: bool, args: str,
              clock: Callable[[], dt.datetime]) -> RunContext:
    cur = con.execute("INSERT INTO run_log (started_utc, mode, args) VALUES (?, ?, ?)",
                      (clock().strftime(TS_FORMAT), "backfill" if backfill else "live", args))
    con.commit()
    if cur.lastrowid is None:
        raise RuntimeError(f"run_log insert returned no rowid: args={args}")
    return RunContext(int(cur.lastrowid), backfill, clock)


def finish_run(con: sqlite3.Connection, ctx: RunContext, summary: str) -> None:
    con.execute("UPDATE run_log SET ended_utc=?, summary=? WHERE run_id=?", (ctx.now(), summary, ctx.run_id))
    con.commit()


def log(con: sqlite3.Connection, ctx: RunContext, *, source: str, series: str, req_from: str, req_to: str,
        n_calls: int, n_rows: int, n_new: int, status: str, backfill: bool, note: str = "") -> None:
    con.execute("INSERT INTO ingest_log (run_id, source, series, req_from, req_to, fetched_at_utc, n_calls, n_rows, "
                "n_new, status, note, is_backfill) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (ctx.run_id, source, series, req_from, req_to, ctx.now(), n_calls, n_rows, n_new, status, note,
                 int(backfill)))


def is_backfill(con: sqlite3.Connection, ctx: RunContext, source: str, series: str) -> bool:
    """이번 실행이 이 계열에 넣는 행의 백필 표시(모듈 docstring '백필 표시')."""
    if ctx.backfill:
        return True
    watched = con.execute(
        "SELECT 1 FROM ingest_log i JOIN run_log r ON r.run_id = i.run_id WHERE i.source=? AND i.series=? "
        "AND i.status='ok' AND r.mode='live' AND i.run_id<>? LIMIT 1", (source, series, ctx.run_id)).fetchone()
    return watched is None


def calls_today(con: sqlite3.Connection, source: str, now: dt.datetime) -> int:
    """오늘(KST) 이 원천에 쓴 콜 수 — 실패한 시도도 센다. 하루 예산 판정이 읽는다."""
    k = now.astimezone(KST)
    day_start = dt.datetime.combine(k.date(), dt.time(0), tzinfo=KST).astimezone(dt.UTC).strftime(TS_FORMAT)
    row = con.execute("SELECT COALESCE(SUM(n_calls), 0) FROM ingest_log WHERE source=? AND fetched_at_utc>=?",
                      (source, day_start)).fetchone()
    return int(row[0])


def ok_dates(con: sqlite3.Connection, source: str, series: str) -> set[str]:
    """이 계열에서 이미 받은 요청 날짜(`SnapshotTable` 용 — 다시 부르지 않는다)."""
    return {str(r[0]) for r in con.execute(
        "SELECT DISTINCT req_from FROM ingest_log WHERE source=? AND series=? AND status='ok'", (source, series))}


def _text(table: str, col: str, v: object) -> str | None:
    if v is None or isinstance(v, str):
        return v
    if isinstance(v, bool) or not isinstance(v, int | float):
        raise ShapeError(f"{table}.{col} 값이 문자열 · 숫자 · null 이 아니다: type={type(v).__name__}")
    return str(v)


def _payload(table: str, columns: tuple[str, ...], row: Mapping[str, object]) -> tuple[str | None, ...]:
    if set(row) != set(columns):
        missing, extra = sorted(set(columns) - set(row)), sorted(set(row) - set(columns))
        raise ShapeError(f"{table} 응답 칸이 다르다: missing={missing} unknown={extra}")
    return tuple(_text(table, c, row[c]) for c in columns)


def _hash(payload: Sequence[str | None]) -> str:
    return hashlib.sha256(json.dumps(list(payload), ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _columns_sql(columns: tuple[str, ...]) -> str:
    return ", ".join(f'"{c}"' for c in columns)


def store_snapshot(con: sqlite3.Connection, table: SnapshotTable, bas_dd: str,
                   rows: Sequence[Mapping[str, object]], *, ctx: RunContext, fetched_at: str,
                   backfill: bool) -> SnapshotCount:
    """그날 응답 전체를 한 판본으로 저장한다. 직전 판본과 내용이 같으면 넣지 않는다(`n_new=0`).

    행 순서만 다른 응답은 같은 내용으로 본다. 커밋은 호출부가 한다.
    """
    payloads = [_payload(table.name, table.columns, r) for r in rows]
    date_at = table.columns.index(table.date_col)
    off_day = sorted({str(p[date_at]) for p in payloads if p[date_at] != bas_dd})
    if off_day:
        raise ShapeError(f"{table.name} 응답에 요청 날짜가 아닌 행이 있다: bas_dd={bas_dd} {table.date_col}={off_day[:3]}")
    cols = _columns_sql(table.columns)
    con.execute(f"CREATE TABLE IF NOT EXISTS {table.name} ({', '.join(f'{chr(34)}{c}{chr(34)} TEXT' for c in table.columns)}, "
                "bas_dd_req TEXT NOT NULL, row_no INTEGER NOT NULL, fetched_at_utc TEXT NOT NULL, "
                "run_id INTEGER NOT NULL, is_backfill INTEGER NOT NULL, "
                "PRIMARY KEY (bas_dd_req, fetched_at_utc, row_no)) WITHOUT ROWID")
    latest = con.execute(
        f"SELECT {cols} FROM {table.name} WHERE bas_dd_req=? AND fetched_at_utc="
        f"(SELECT MAX(fetched_at_utc) FROM {table.name} WHERE bas_dd_req=?)", (bas_dd, bas_dd)).fetchall()
    if sorted(_hash(p) for p in latest) == sorted(_hash(p) for p in payloads):
        return SnapshotCount(0, len(latest))
    con.executemany(
        f"INSERT INTO {table.name} ({cols}, bas_dd_req, row_no, fetched_at_utc, run_id, is_backfill) "
        f"VALUES ({', '.join('?' * (len(table.columns) + 5))})",
        [(*p, bas_dd, i, fetched_at, ctx.run_id, int(backfill)) for i, p in enumerate(payloads)])
    stored = con.execute(f"SELECT count(*) FROM {table.name} WHERE bas_dd_req=? AND fetched_at_utc=?",
                         (bas_dd, fetched_at)).fetchone()[0]
    # 방어용 — 지금 키(응답 순서)와 INSERT 로는 늘 같다. 키 · 삽입 방식이 바뀌어 행이 덮어써지면(DEFECT-M1) 여기서 멈춘다
    if stored != len(payloads):
        raise RuntimeError(f"{table.name} 저장 행 수가 응답과 다르다: bas_dd={bas_dd} response={len(payloads)} "
                           f"stored={stored}")
    return SnapshotCount(len(payloads), len(latest))


def store_versions(con: sqlite3.Connection, table: SeriesTable, series: str,
                   rows: Sequence[Mapping[str, object]], *, ctx: RunContext, req_from: str, req_to: str,
                   fetched_at: str, backfill: bool) -> VersionCount:
    """응답 행을 (계열, 날짜)의 직전 판본과 비교해 바뀐 행만 새 판본으로 넣는다. 커밋은 호출부가 한다."""
    payloads = [_payload(table.name, table.columns, r) for r in rows]
    date_at = table.columns.index(table.date_col)
    dates = [p[date_at] for p in payloads]
    if any(not d for d in dates):
        raise ShapeError(f"{table.name} 응답에 {table.date_col} 가 빈 행이 있다: series={series}")
    if len(set(dates)) != len(dates):
        twice = sorted({str(d) for d in dates if dates.count(d) > 1})
        raise ShapeError(f"{table.name} 한 응답에 같은 {table.date_col} 가 두 번 있다: series={series} {twice[:3]}")
    con.execute(f"CREATE TABLE IF NOT EXISTS {table.name} (series TEXT NOT NULL, "
                f"{', '.join(f'{chr(34)}{c}{chr(34)} TEXT' for c in table.columns)}, req_from TEXT NOT NULL, "
                "req_to TEXT NOT NULL, fetched_at_utc TEXT NOT NULL, run_id INTEGER NOT NULL, "
                "is_backfill INTEGER NOT NULL, row_hash TEXT NOT NULL, "
                f'PRIMARY KEY (series, "{table.date_col}", fetched_at_utc)) WITHOUT ROWID')
    if not payloads:
        return VersionCount(0, 0)
    latest: dict[str, str] = {}          # 날짜 → 가장 늦은 판본의 해시(받은 시각 오름차순으로 덮어쓴다)
    for d, h in con.execute(
            f'SELECT "{table.date_col}", row_hash FROM {table.name} WHERE series=? AND "{table.date_col}" BETWEEN ? AND ? '
            "ORDER BY fetched_at_utc", (series, min(map(str, dates)), max(map(str, dates)))):
        latest[d] = h
    changed = [(p, h) for p in payloads if latest.get(str(p[date_at])) != (h := _hash(p))]
    con.executemany(
        f"INSERT INTO {table.name} (series, {_columns_sql(table.columns)}, req_from, req_to, fetched_at_utc, run_id, "
        f"is_backfill, row_hash) VALUES ({', '.join('?' * (len(table.columns) + 7))})",
        [(series, *p, req_from, req_to, fetched_at, ctx.run_id, int(backfill), h) for p, h in changed])
    return VersionCount(len(changed), len(payloads) - len(changed))
