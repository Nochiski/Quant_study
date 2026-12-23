"""한국투자 종목 마스터 파일 — 키 없이 받는 공개 파일에서 지수 편입 · 신용 가능 · 대주 가능을 읽는다(N-90).

  원본       받은 zip 을 통째로 `kis_master_file` 에 둔다(해시 하나에 한 번). 받을 때마다 `kis_master_fetch` 에 받은 시각과
             응답의 `Last-Modified` 를 적는다. 표(`kis_stock_master`)는 원본에서 언제든 다시 만든다(`rebuild`).
  쓰는 날    `is_before_open=1`(09:00 KST 전에 받음)이면 `trade_date` 당일부터, 0 이면 그다음 거래일부터 쓸 수 있는 값이다.
             파일이 하루에 여러 번 바뀌고 언제 바뀌는지 모른다.
  표         지수 편입 · 신용 · 대주 칸만 푼다. 거래정지 · 관리 · 경고 · 단기과열 같은 나머지 칸은 원본에만 있다. 값은 파일의
             글자 그대로(양끝 빈칸만 뗀다)이고, 그 시장 파일에 없는 칸은 NULL 이다.
  멈춤       줄 길이 · 예/아니오 칸 · 코드 중복 · 지수와 신용 가능 종목 수(`bounds`) · 앞 파일 대비 종목 수가 어긋나면 칸이 밀렸거나 일부만 온
             것으로 보고 `BadFile` 을 낸다 — 원본은 남고 표는 만들지 않는다. 대주 가능 0종목은 멈추지 않는다 — 공매도가 전면 금지된
             기간에는 정상일 수 있어 실행 요약에 적기만 한다(`count_lendable`).

`lendable_ok` 는 한국투자가 고객에게 빌려주는 종목이라는 뜻이지 시장 전체의 공매도 가능 여부가 아니다. 칸 너비의 출처는 공식 예제
`stocks_info/kis_kospi_code_mst.py` · `kis_kosdaq_code_mst.py` 다.
"""
from __future__ import annotations

import hashlib
import io
import sqlite3
import zipfile
from collections import Counter
from dataclasses import dataclass

import requests

URL = "https://new.real.download.dws.co.kr/common/master/{market}_code.mst.zip"
TIMEOUT_S = (10, 30)
_HEAD = 9 + 12 + 40                      # 단축코드 · 표준코드 · 이름(cp949)
MIN_KEEP = 0.95                          # 종목 수가 앞 파일의 이 비율보다 적으면 일부만 온 것으로 본다

_DDL = (
    "CREATE TABLE IF NOT EXISTS kis_master_file (file_id INTEGER PRIMARY KEY, market TEXT NOT NULL, "
    "sha256 TEXT NOT NULL UNIQUE, body BLOB NOT NULL, first_fetched_at_utc TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS kis_master_fetch (market TEXT NOT NULL, fetched_at_utc TEXT NOT NULL, "
    "trade_date TEXT NOT NULL, last_modified TEXT, is_before_open INTEGER NOT NULL, file_id INTEGER NOT NULL, "
    "run_id INTEGER NOT NULL, PRIMARY KEY (market, fetched_at_utc)) WITHOUT ROWID",
)
_COLUMNS = ("group_code", "kospi200_sector", "kospi100", "kospi50", "kosdaq150", "krx300", "krx100", "margin_rate",
            "credit_ok", "credit_days", "lendable_ok")
_ROWS_DDL = (f"CREATE TABLE IF NOT EXISTS kis_stock_master (file_id INTEGER NOT NULL, code TEXT NOT NULL, "
             f"{', '.join(f'{c} TEXT' for c in _COLUMNS)}, PRIMARY KEY (file_id, code)) WITHOUT ROWID")
_YES_NO = ("kospi100", "kospi50", "kosdaq150", "krx300", "krx100", "credit_ok", "lendable_ok")


# KRX300 · KRX100 은 두 파일에 나뉘어 있어 파일마다 정원이 없다
_SOME = dict.fromkeys(("krx300", "krx100", "credit_ok"), range(1, 1_000_000))


@dataclass(frozen=True)
class Market:
    name: str
    widths: tuple[int, ...]              # 이름 뒤 고정폭 칸의 너비
    at: dict[str, int]                   # 표 칸 → `widths` 의 몇 번째 칸
    bounds: dict[str, range]             # 칸 → 해당하는 종목 수의 정상 범위. 지수는 분할 · 합병 때 잠깐 정원을 벗어난다


MARKETS = (
    Market("kospi", (2, 1, 4, 4, 4, *[1] * 26, 9, 5, 5, 1, 1, 1, 2, 1, 1, 1, 2, 2, 2, 3, 1, 3, 12, 12, 8, 15, 21, 2, 7,
                     1, 1, 1, 1, 1, 9, 9, 9, 5, 9, 8, 9, 3, 1, 1, 1),
           {"group_code": 0, "kospi200_sector": 8, "kospi100": 9, "kospi50": 10, "krx100": 14, "margin_rate": 44,
            "credit_ok": 45, "credit_days": 46, "krx300": 57, "lendable_ok": 69},
           {"kospi200_sector": range(195, 206), "kospi100": range(95, 106), "kospi50": range(48, 53), **_SOME}),
    Market("kosdaq", (2, 1, 4, 4, 4, *[1] * 21, 9, 5, 5, 1, 1, 1, 2, 1, 1, 1, 2, 2, 2, 3, 1, 3, 12, 12, 8, 15, 21, 2, 7,
                      1, 1, 1, 1, 9, 9, 9, 5, 9, 8, 9, 3, 1, 1, 1),
           {"group_code": 0, "krx100": 9, "kosdaq150": 25, "margin_rate": 39, "credit_ok": 40, "credit_days": 41,
            "krx300": 52, "lendable_ok": 63},
           {"kosdaq150": range(145, 156), **_SOME}),
)


class BadFile(ValueError):
    """파일 모양이 기대와 다르다 — 표로 풀지 않는다."""


def unpack(market: Market, body: bytes) -> bytes:
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            return z.read(f"{market.name}_code.mst")
    except (zipfile.BadZipFile, KeyError) as e:
        raise BadFile(f"{type(e).__name__} {len(body)}바이트") from e


def parse(market: Market, body: bytes) -> list[dict[str, str]]:
    raw = unpack(market, body)
    lines = raw.removesuffix(b"\n").split(b"\n")
    want = _HEAD + sum(market.widths)
    odd = Counter(len(ln) for ln in lines if len(ln) != want)
    if odd:
        raise BadFile(f"줄 길이가 {want} 가 아닌 줄 {sum(odd.values())}개: {sorted(odd)[:3]}")
    rows: list[dict[str, str]] = []
    for ln in lines:
        row = {"code": ln[:9].decode("ascii", "replace").strip()}
        for col, i in market.at.items():
            start = _HEAD + sum(market.widths[:i])
            row[col] = ln[start:start + market.widths[i]].decode("ascii", "replace").strip()
        rows.append(row)
    for col in _YES_NO:
        off = {r[col] for r in rows if col in r} - {"Y", "N"}
        if off:
            raise BadFile(f"{col} 에 Y/N 이 아닌 값: {sorted(off)[:3]}")
    if len({r["code"] for r in rows}) != len(rows):
        raise BadFile("코드 중복")
    for col, normal in market.bounds.items():
        n = sum(r[col] not in ("N", "0") for r in rows)
        if n not in normal:
            raise BadFile(f"{col} {n}종목 — 정상 {normal[0]}" + (f"~{normal[-1]}" if len(normal) < 100 else " 이상"))
    return rows


def store_file(con: sqlite3.Connection, market: Market, body: bytes, *, trade_date: str, fetched_at: str,
               last_modified: str | None, is_before_open: bool, run_id: int) -> int:
    """원본과 받은 기록을 남기고 `file_id` 를 돌려준다. 커밋은 호출부가 한다."""
    for ddl in _DDL:
        con.execute(ddl)
    sha = hashlib.sha256(body).hexdigest()
    con.execute("INSERT OR IGNORE INTO kis_master_file (market, sha256, body, first_fetched_at_utc) VALUES (?, ?, ?, ?)",
                (market.name, sha, body, fetched_at))
    file_id = int(con.execute("SELECT file_id FROM kis_master_file WHERE sha256=?", (sha,)).fetchone()[0])
    con.execute("INSERT INTO kis_master_fetch VALUES (?, ?, ?, ?, ?, ?, ?)",
                (market.name, fetched_at, trade_date, last_modified, int(is_before_open), file_id, run_id))
    return file_id


def build_rows(con: sqlite3.Connection, market: Market, file_id: int) -> int:
    """원본 하나를 표로 풀고 넣은 행 수를 돌려준다(이미 풀려 있으면 0). 커밋은 호출부가 한다."""
    con.execute(_ROWS_DDL)
    if con.execute("SELECT 1 FROM kis_stock_master WHERE file_id=? LIMIT 1", (file_id,)).fetchone():
        return 0
    body = con.execute("SELECT body FROM kis_master_file WHERE file_id=?", (file_id,)).fetchone()[0]
    rows = parse(market, body)
    prev = con.execute("SELECT count(*) FROM kis_stock_master WHERE file_id=(SELECT MAX(s.file_id) FROM kis_stock_master s "
                       "JOIN kis_master_file f USING (file_id) WHERE f.market=? AND s.file_id<?)",
                       (market.name, file_id)).fetchone()[0]
    if len(rows) < prev * MIN_KEEP:
        raise BadFile(f"종목 수 {len(rows)} — 앞 파일 {prev} 보다 5% 넘게 적다")
    con.executemany(f"INSERT INTO kis_stock_master VALUES ({', '.join('?' * (len(_COLUMNS) + 2))})",
                    [(file_id, r["code"], *(r.get(c) for c in _COLUMNS)) for r in rows])
    return len(rows)


def count_lendable(con: sqlite3.Connection, file_id: int) -> int:
    return int(con.execute("SELECT count(*) FROM kis_stock_master WHERE file_id=? AND lendable_ok='Y'",
                           (file_id,)).fetchone()[0])


def received(con: sqlite3.Connection, market: Market, trade_date: str) -> bool:
    """그날 받은 파일 가운데 열리는 것이 있는가. 기준에 걸려 표로 풀지 못했어도 원본이 온전하면 다시 풀 수 있다."""
    for ddl in _DDL:
        con.execute(ddl)
    for (body,) in con.execute("SELECT body FROM kis_master_file WHERE file_id IN (SELECT file_id FROM kis_master_fetch "
                               "WHERE market=? AND trade_date=?)", (market.name, trade_date)):
        try:
            unpack(market, body)
        except BadFile:
            continue
        return True
    return False


def download(market: Market) -> tuple[bytes, str | None]:
    r = requests.get(URL.format(market=market.name), timeout=TIMEOUT_S)
    r.raise_for_status()
    return r.content, r.headers.get("Last-Modified")


def rebuild(con: sqlite3.Connection) -> tuple[int, list[str]]:
    """표를 버리고 남아 있는 원본 전부에서 다시 만든다. 넣은 행 수와 풀지 못한 파일을 돌려준다. 커밋은 호출부가 한다."""
    by_name = {m.name: m for m in MARKETS}
    for ddl in _DDL:
        con.execute(ddl)
    con.execute("DROP TABLE IF EXISTS kis_stock_master")
    n, bad = 0, []
    for file_id, name in con.execute("SELECT file_id, market FROM kis_master_file ORDER BY file_id").fetchall():
        try:
            n += build_rows(con, by_name[name], file_id)
        except BadFile as e:
            bad.append(f"{name} file_id={file_id}({e})")
    return n, bad
