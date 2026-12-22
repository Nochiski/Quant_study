"""러너 실행 기록 — `data/raw/daily_run.db`. 건전성 판정·알림이 이 표를 읽는다. 플랜 Task 1.1."""
from __future__ import annotations

import datetime as dt
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path

_DDL = """CREATE TABLE IF NOT EXISTS run (
  run_id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL, source TEXT NOT NULL,
  started TEXT NOT NULL, ended TEXT,
  n_calls INTEGER, n_rows INTEGER, status TEXT NOT NULL, detail TEXT)"""
# started·ended 의 형식(UTC, Z 접미). 쓰는 곳은 `_now()`, 읽는 곳은 `first_started_utc()`
# (dart_daily 가 씀) — `scripts/daily_report.py` 는 아직 같은 형식을 직접 적는다
TS_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
# 러너가 '정상 종료지만 사람이 알아야 할' 상태로 정한 값(source → 상태). 일일 리포트
# (`scripts/daily_report.py`)가 이 상태를 crit(수집 실패)이 아니라 warn 으로 센다. 상태 이름은 러너가
# 정하고(장 마감 수집 `daily.postclose.Status`) 여기 한 곳에 등록한다 — 테스트가 둘을 맞춰 본다
# 두 판 대조(PR-7) 런 source — 장 마감 체인 morning 이 남긴다(POSTCLOSE_FOLLOWUPS 의 하나). X-2 연속 창 판정이 읽는다
POSTCLOSE_COMPARE = "postclose_compare"
# 조용한 손실 검사(K1-4a, `daily.silent_loss`) 런 source — 08:10 체인 맨 끝. 날짜 = 확정판의 거래일 D
SILENT_LOSS = "silent_loss"
# 저녁 DART 판(D13 · N-62, `daily.evening_dart`) 런 source — 장 마감 체인 evening 이 fi 앞에 남긴다. 판이 실패했거나 그날 DART
# 갈래가 실패해 전 거래일 공시 판으로 간 날은 fallback(warn — 판은 그대로 나간다, 갈래 1). 판의 필수 단계(POSTCLOSE_STEPS) 밖이다
POSTCLOSE_DART = "postclose_dart"
# 신주인수권부사채 · 교환사채 · 자사주 신탁 4종(N-91, `daily.dart_daily`)을 다 받지 못한 런이 남기는 source. 하루 판정
# (`dart`)은 이 4종으로 실패하지 않으므로 어느 종류를 못 받았는지는 이 줄의 detail 에만 남는다. 못 받았던 D 를 뒤 런이 다 받으면 ok 를 남긴다
DART_BOND_TRUST = "dart_bond_trust"
WARN_STATUSES: dict[str, frozenset[str]] = {
    # 16:00 컷오프 · 16:00 뒤 시작(콜 0) · 세션 예외일 건너뜀 — 남은 종목은 QL-D 가 21:05 저녁 값
    "kiwoom_postclose": frozenset({"cutoff", "late", "session_exception"}),
    # 두 판 대조(PR-7) rc 1 — 미설명 차이·Spearman 하한 미달. 실패가 아니라 기록이고 판정은 연속 창 집계 몫.
    # rules_changed — fi 규칙을 올린 배포 다음 날 연구 판 D' 만 옛 규칙이라 대조를 못 한 날(체인이 대조 rc 2 ·
    # 판정 파일 `rules_changed_day` 를 이 상태로 남긴다)
    POSTCLOSE_COMPARE: frozenset({"mismatch", "rules_changed"}),
    # 조용한 손실 기록형(N-42 Q4 — 그림자 시작 10-14 부터 2주 기록) — 미설명 > 0 · 판정 불가 표. 차단형으로 바꾸면
    # 같은 경우가 blocked(이 목록 밖 — 일일 리포트 crit)다
    SILENT_LOSS: frozenset({"unexplained", "undecidable"}),
    # 저녁 DART 판 실패·DART 갈래 실패 — 장 마감 판은 전 거래일 공시로 나간다(D13 갈래 1)
    POSTCLOSE_DART: frozenset({"fallback"}),
    # 낮 분할 수집(`daily.dart_daily --intraday`) — 받지 못한 유닛 · 도구 실패는 18:05 저녁 런이 다시 부른다.
    # 한도 초과 · v3 키 사용은 그대로 실패(crit)다
    "dart_intraday": frozenset({"gate_failed", "tool_failed"}),
    # 사채 · 자사주 신탁 4종(N-91) — 읽는 표가 아직 없다. 다음 런이 받지 못한 유닛을 다시 부른다
    DART_BOND_TRUST: frozenset({"gate_failed"}),
    # 신용잔고 일일 수집 — 일부 종목만 못 받고 완료 기준(판정일 행 비율)은 통과. 빠진 종목은 다음 날 40일 창 재수집이
    # 채운다(N-71 · N-73). 완료 기준을 못 넘긴 gate_failed 는 그대로 실패(crit)다
    "kis_credit": frozenset({"partial"}),
}
# 장 마감 판(`scripts/postclose_chain.sh`, 컷오버 PR-8)이 ①(수집 — 수집기가 `kiwoom_postclose` 로 남김) 뒤 단계마다 남기는
# source, 체인 순서. D13(N-62)부터 15:41 close 는 stage 까지(`POSTCLOSE_CLOSE_STEPS` — 16:30 워치독 postclose_board 가 본다),
# 나머지는 그날 DART 갈래가 끝난 뒤 evening 이 남긴다(`POSTCLOSE_EVENING_STEPS` — 저녁 워치독 evening_board 가 본다)
POSTCLOSE_CLOSE_STEPS: tuple[str, ...] = ("postclose_stage",)
POSTCLOSE_EVENING_STEPS: tuple[str, ...] = ("postclose_fi", "postclose_model", "postclose_excel",
                                             "postclose_v3")
POSTCLOSE_STEPS: tuple[str, ...] = POSTCLOSE_CLOSE_STEPS + POSTCLOSE_EVENING_STEPS
# 그 뒤를 잇는 source — 21:05 저녁 원장 뒤 재반영(daily_evening.sh 훅) · 다음 날 아침 KRX 재반영 · 두 판 대조
# (daily_build.sh 훅). 날짜는 모두 판의 거래일 T 다
POSTCLOSE_FOLLOWUPS: tuple[str, ...] = ("postclose_v3_refill", "postclose_v3_morning",
                                         POSTCLOSE_COMPARE)


@dataclass(frozen=True)
class Run:
    run_id: int
    date: str
    source: str
    started: str
    ended: str | None
    n_calls: int | None
    n_rows: int | None
    status: str
    detail: str | None


def _now() -> str:
    return dt.datetime.now(dt.UTC).strftime(TS_FORMAT)


def _open(db: str | os.PathLike[str]) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.fspath(db)) or ".", exist_ok=True)
    con = sqlite3.connect(db)
    con.execute(_DDL)
    return con


def start(db: str | os.PathLike[str], *, date: str, source: str) -> int:
    con = _open(db)
    try:
        cur = con.execute("INSERT INTO run (date, source, started, status) VALUES (?,?,?,'running')",
                          (date, source, _now()))
        con.commit()
        rid = cur.lastrowid
        if rid is None:
            raise RuntimeError(f"runlog insert returned no rowid: db={db} date={date} source={source}")
        return int(rid)
    finally:
        con.close()


def finish(db: str | os.PathLike[str], run_id: int, *, status: str, n_calls: int | None = None,
           n_rows: int | None = None, detail: str | None = None) -> None:
    con = _open(db)
    try:
        n = con.execute("UPDATE run SET ended=?, status=?, n_calls=?, n_rows=?, detail=? WHERE run_id=?",
                        (_now(), status, n_calls, n_rows, detail, run_id)).rowcount
        con.commit()
        if n != 1:
            raise ValueError(f"runlog finish matched {n} rows: db={db} run_id={run_id}")
    finally:
        con.close()


def recent(db: str | os.PathLike[str], *, source: str | None = None, limit: int = 20) -> list[Run]:
    con = _open(db)
    try:
        sql = "SELECT run_id,date,source,started,ended,n_calls,n_rows,status,detail FROM run"
        args: tuple[object, ...] = ()
        if source is not None:
            sql += " WHERE source=?"
            args = (source,)
        sql += " ORDER BY run_id DESC LIMIT ?"
        rows = con.execute(sql, (*args, limit)).fetchall()
        return [Run(*r) for r in rows]
    finally:
        con.close()


def first_started_utc(db: str | os.PathLike[str], *, source: str, date: str) -> str | None:
    """그 source·date 의 가장 이른 `started` 를 Z 없는 UTC `%Y-%m-%dT%H:%M:%S` 로 돌려준다.

    원장의 `collected_at` 과 같은 축·형식으로 맞춰 준다(dart 늦은 공시 창). 파일·`run` 표·행이
    없으면 None — 읽기만 하고 파일·표를 만들지 않는다. `TS_FORMAT` 이 아닌 값은 조용히 넘기지
    않고 ValueError 로 멈춘다.
    """
    if not os.path.exists(db):
        return None
    # 절대 경로의 file: URI 로 연다 — 경로에 # · ? 가 있어도 mode=ro 가 잘리지 않는다
    con = sqlite3.connect(Path(db).absolute().as_uri() + "?mode=ro", uri=True)
    try:
        has_run = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='run'").fetchone()
        if has_run is None:
            return None
        row = con.execute("SELECT MIN(started) FROM run WHERE source=? AND date=?",
                          (source, date)).fetchone()
    finally:
        con.close()
    if row is None or row[0] is None:
        return None
    raw = str(row[0])
    try:
        stamp = dt.datetime.strptime(raw, TS_FORMAT)
    except ValueError as e:
        raise ValueError(f"runlog started 형식이 {TS_FORMAT} 가 아니다: db={db} source={source} "
                         f"date={date} started={raw!r}") from e
    return stamp.strftime("%Y-%m-%dT%H:%M:%S")
