"""재부팅 알림 - 서버가 다시 켜진 뒤 한 번, 꺼질 때 끊긴 작업과 꺼진 사이에 시작 시각이 지나간 작업을 가린다.

알리기만 한다(12-29 결정 - 저절로 다시 돌리지 않는다). 부르는 곳은 `scripts/reboot_alert.sh`(`@reboot` 크론)이고,
이 모듈은 판정과 문장만 만든다. 보내기(인터넷이 붙을 때까지 기다렸다 `notify.sh crit` 한 통)는 셸 몫이다.

입력(모두 읽기 전용)
  · 부팅 목록 - `TZ=UTC journalctl --list-boots --no-pager` 출력. -1 줄 = 꺼지기 전 부팅(첫 기록 · 마지막 기록).
    읽지 못하면 꺼진 시각을 추측하지 않고 「꺼진 시각 모름」으로 알린다.
  · 켜진 시각 - 셸이 `/proc/stat` 의 btime 을 준다(없으면 부팅 목록 0 줄의 첫 기록).
  · 크론 줄 - `crontab -l` 출력. 시각을 손으로 적지 않아 크론이 바뀌어도 따라간다. 서버 시간대는 UTC 다.
  · 실행 기록 - `data/raw/daily_run.db` 표 `run`, `data/raw/kis_extra.db` · `macro.db` 표 `run_log`(`mode=ro`).
  · 끝 표시 - `logs/notify.log`. 아침 빌드 · 백업 · gc · WICS 처럼 실행 기록이 없는 체인은 끝날 때 notify 한 줄
    (완료 · 실패 · 건너뜀)을 남긴다. 그 줄이 시작 뒤에 없으면 「끊겼을 수 있음」이다.
  · 저장소 밖 프로그램 이름 - 서버 전용 `local/reboot_alert.conf`(없어도 된다). 한 줄에 `무늬 | 이름 | 빠지는 것`
    - 크론 줄에 무늬(글자 그대로)가 있으면 그 이름으로 부른다. 보기(지어낸 값):
        sample-app | 예시 앱 주문 | 그날 예시 주문이 나가지 않는다

판정
  · 꺼진 때 = 부팅의 마지막 기록과 그 부팅 동안 notify.log 의 마지막 줄 중 늦은 쪽(journald 는 몇 분씩 모아 쓴다).
  · 판정할 꺼짐 = -1 부팅의 꺼짐부터 거슬러, 재부팅 알림 줄(`TITLE_PREFIX` · `TITLE_ERROR` - 걸린 것 없음 info 도 같은
    제목)을 남긴 부팅까지 시간 한도 없이. 알리기 전에 다시 꺼진 부팅(인터넷을 기다리는 중 등)의 꺼짐도 함께 본다.
    notify.log 에 알림 줄이 하나도 없으면(처음 배포 - 배포 때 info 한 줄로 표시해 두면 이 갈래는 오지 않는다) 마지막
    꺼짐에서 12시간 안의 꺼짐만 본다(첫 재부팅이 오래전 끊김까지 가지 않게).
  · 끊김 - 그 구간(가장 이른 꺼짐 12시간 전부터)에 시작해 끝나지 않은 실행 기록(`running` · `ended_utc` 없음). 그보다 앞
    줄은 영원히 남으므로 보지 않는다. 켜진 뒤 같은 일(같은 source · 날짜)이 다시 시작했으면 세지 않는다.
    실행 기록 줄은 그 줄보다 먼저 시작 시각이 온 크론 작업에 붙인다. 그 작업의 끝 표시가 실행 기록 시작보다 앞에 있으면
    손으로 돌린 것으로 본다.
  · 끊겼을 수 있음 - 꺼지기 전 12시간 안에 시작한 체인에 끝 표시가 없음. 끝 표시가 없는 저장소 밖 프로그램은
    꺼지기 30분 안에 시작했으면.
  · 못 돈 작업 - 크론 시작 시각이 (꺼진 때, 켜진 때 + 30초) 안에 든 것(`CRON_START_GRACE`). 거래일에만 일하는 작업은 휴장 달력이
    휴장으로 보는 KST 날짜를 뺀다(달력을 못 읽으면 빼지 않는다).
  · 알리지 않는 줄 - `@` 줄, 시(hour) 칸이 `*` 인 줄(5분마다 도는 것 등 - 다음 차례가 곧 온다), 감시 줄(watchdog 등).
  · 하나라도 못 읽으면 「확인 못 함」에 적고 알린다 - 조용히 넘어가지 않는다. 켜진 시각이 꺼진 시각보다 앞이면 시계가
    틀린 것이라 끊김 · 못 돈 작업을 만들지 않고 「확인 못 함」만 적는다.
  · 이름을 정하지 않은 크론 줄(`JOBS` 에도 `local/reboot_alert.conf` 에도 없는 것 - 서버에는 다른 프로그램 줄이 많다)은
    혼자서 알림을 만들지 않는다. 이름 있는 것이 걸려 알릴 때 끝에 수만 적고, 목록은 표준 오류(→ logs/reboot_alert.log)에만 남긴다.
  · 저녁 작업은 그날 실행 기록에서 ok 로 끝난 단계(`EVENING_STEPS`)를 빼고 못 끝낸 것만 적는다 - 이미 나간 엑셀을
    「안 나갔다」고 적으면 다시 보내 두 번 나간다. 다른 작업은 단계까지 가르지 않고 「빠질 수 있다」로 적는다.

출력 · rc: 첫 줄 제목, 나머지 본문(표준 출력). rc 1 = 알림(crit), 0 = 걸린 것 없음(셸이 info 한 줄만 남긴다), 2 = 판정 실패.
  사용: PYTHONPATH=src python -m daily.reboot_alert --home <QL_HOME> --boots <파일> --crontab <파일> [--booted <epoch>]
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sqlite3
import sys
import traceback
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from daily import calendar as cal

KST = dt.timezone(dt.timedelta(hours=9))
LOCAL_CONF = Path("local/reboot_alert.conf")
NOTIFY_LOG = Path("logs/notify.log")
# crit 제목 앞부분 - scripts/reboot_alert.sh 가 글자 그대로 적고 `window_judge.EXCLUDED_CRIT_PREFIXES` 가 이 앞부분으로 가른다
TITLE_PREFIX = "서버가 꺼졌다 켜짐 - "
TITLE_ERROR = "재부팅 알림 판정 실패(rc="
RUN_DB = Path("data/raw/daily_run.db")
# 끝 표시를 찾는 거리 - 가장 긴 체인(저녁 18:05 → 원장 락 대기를 넘겨 자정 전)보다 길게
END_LOOKBACK = dt.timedelta(hours=12)
# 켜진 그 분의 크론 작업은 돌지 않는다고 본다 - cron 데몬은 켜지고 몇십 초 뒤에 뜨고(12-28 실측: 켜짐 18:13:25 →
# cron 시작 18:13:50, 25초) 뜬 분의 작업은 건너뛴다. 그래서 켜짐 + 30초 앞의 시작 시각은 못 돈 작업이다
CRON_START_GRACE = dt.timedelta(seconds=30)
# 끝 표시가 없는 프로그램(저장소 밖)이 끊겼을 수 있다고 보는 거리
NO_END_WINDOW = dt.timedelta(minutes=30)
# 알리지 않는 감시 줄 - 놓쳐도 다음 차례에 다시 본다
_WATCHERS = re.compile(r"watchdog\.sh|cutover_watch")
_CRON_ENV = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_LOCK_END = "이미 대기 중인 실행 있음|락 실패|원장 락 대기 중 날짜가 바뀜"   # scripts/raw_lock.sh 가 남기는 끝
# 저녁 작업(daily_evening.sh)의 단계 - 실행 기록 source → 하는 일. 그날(date = 시작한 KST 날짜) 시작 뒤 ok 로 끝난 것은 뺀다
EVENING_STEPS: tuple[tuple[str, str], ...] = (
    ("dart", "공시 받기"),                     # daily.dart_daily.RUN_SOURCE
    ("postclose_excel", "저녁 엑셀"),          # daily.runlog.POSTCLOSE_EVENING_STEPS
    ("kiwoom_fetch", "키움 수급과 공매도"),    # daily.kw_daily.FETCH_SOURCE
)
UNNAMED_NOTE = "그 밖에 이름을 정하지 않은 작업 {n}개도 이때 걸렸다(목록은 logs/reboot_alert.log)"


@dataclass(frozen=True)
class Job:
    """저장소 체인 하나 - 크론 줄 무늬 · 하는 일 이름 · 그대로 두면 빠지는 것 · 끝을 아는 길."""

    pattern: str                         # 크론 명령 줄에 맞출 정규식
    name: str
    loses: str
    end: str | None = None               # notify.log 제목 정규식 - 체인이 끝날 때 남기는 줄
    run_db: str | None = None            # 끝나지 않은 실행 기록을 볼 원장 이름(data/raw/<이름>.db)
    trading_only: bool = False           # 휴장일에는 할 일이 없다
    steps: tuple[tuple[str, str], ...] = ()  # 단계별로 끝났는지 볼 실행 기록 source · 하는 일


# 각 체인의 끝 알림 제목은 scripts/<체인>.sh 맨 끝의 notify 줄이 정본이다
JOBS: tuple[Job, ...] = (
    Job(r"scripts/daily_ledger\.sh", "아침 원장 수집",
        "어제 장의 키움 · KIS · 공시 · 증권사 추정치 자료가 쌓이지 않을 수 있다",
        end=rf"^daily_ledger (완료|실패|중단|건너뜀|{_LOCK_END})", run_db="daily_run"),
    Job(r"scripts/daily_build\.sh", "아침 빌드와 아침 엑셀",
        "어제 자료를 정리한 표가 만들어지지 않아 백테스트와 점수가 하루 전 자료로 남을 수 있다",
        end=rf"^daily_build (완료|실패|중단|건너뜀|확정 빌드 후처리 실패|{_LOCK_END})", run_db="daily_run"),
    Job(r"scripts/daily_evening\.sh", "저녁 공시와 엑셀",
        "오늘 공시 · 저녁 엑셀 · 키움 수급과 공매도가 빠질 수 있다",
        end=rf"^daily_evening (완료|실패|중단|.+ — 건너뜀|{_LOCK_END})", run_db="daily_run", trading_only=True,
        steps=EVENING_STEPS),
    Job(r"scripts/postclose_chain\.sh close", "장 마감 수집",
        "오늘 장 마감 가격 · 수급을 받지 못해 저녁 엑셀을 만들지 못할 수 있다",
        end=r"^장 마감 (수집·stage 준비|체인 (?!.*락 대기))", run_db="daily_run", trading_only=True),
    Job(r"scripts/dart_intraday\.sh", "낮 공시 나눠 받기",
        "낮 공시를 미리 받지 못해 저녁에 한꺼번에 받느라 저녁 엑셀이 늦어질 수 있다", run_db="daily_run",
        trading_only=True),
    Job(r"scripts/backup_raw\.sh", "주간 자료 백업", "이번 주 자료 백업이 없어 지난주 사본만 남을 수 있다",
        end=r"^backup_raw (완료|실패)"),
    Job(r"scripts/gc\.sh", "주간 정리", "임시 파일 · 오래된 로그 정리가 한 주 밀릴 수 있다",
        end=r"^gc (완료|실패|건너뜀)"),
    Job(r"scripts/wics_weekly\.sh --retry", "업종 분류 다시 받기",
        "새벽에 비어 온 업종 분류를 다시 받지 못할 수 있다",
        end=rf"^(WICS 주간 스냅샷 dt=|wics_weekly ({_LOCK_END}))"),
    Job(r"scripts/wics_weekly\.sh", "주간 업종 분류 받기", "이번 주 업종 분류 자료가 빠질 수 있다",
        end=rf"^(WICS 주간 스냅샷 dt=|wics_weekly ({_LOCK_END}))"),
    Job(r"scripts/macro_collect\.sh", "거시 지표 받기", "그날 금리 · 환율 같은 거시 지표가 다음 실행 때까지 빌 수 있다", run_db="macro"),
    Job(r"scripts/kis_extra\.sh", "KIS 추가 자료 받기", "다시 받을 수 없는 KIS 자료가 그날 빠질 수 있다",
        run_db="kis_extra", trading_only=True),
)


# ── 크론 ───────────────────────────────────────────────────────────────────
def _field(spec: str, lo: int, hi: int) -> frozenset[int]:
    out: set[int] = set()
    for part in spec.split(","):
        base, _, step_s = part.partition("/")
        step = int(step_s) if step_s else 1
        if base == "*":
            a, b = lo, hi
        elif "-" in base:
            a_s, b_s = base.split("-", 1)
            a, b = int(a_s), int(b_s)
        else:
            a = int(base)
            b = hi if step_s else a
        if not (lo <= a <= b <= hi) or step < 1:
            raise ValueError(f"크론 칸 범위 밖: {spec!r} ({lo}~{hi})")
        out.update(range(a, b + 1, step))
    return frozenset(out)


@dataclass(frozen=True)
class CronLine:
    text: str
    command: str
    hour_star: bool
    minutes: frozenset[int]
    hours: frozenset[int]
    doms: frozenset[int]
    months: frozenset[int]
    dows: frozenset[int]                 # 0 = 일요일
    dom_star: bool
    dow_star: bool

    @classmethod
    def parse(cls, text: str) -> CronLine | None:
        """켜진 시각 줄이면 CronLine, `@` · 주석 · 환경 대입 줄이면 None. 칸을 못 읽으면 ValueError."""
        s = text.strip()
        if not s or s.startswith(("#", "@")) or _CRON_ENV.match(s):
            return None
        parts = s.split(None, 5)
        if len(parts) < 6:
            raise ValueError(f"크론 줄 칸이 모자람: {s[:80]!r}")
        mi, ho, dm, mo, dw, cmd = parts
        try:
            dows = frozenset(d % 7 for d in _field(dw, 0, 7))
            return cls(s, cmd, ho == "*", _field(mi, 0, 59), _field(ho, 0, 23), _field(dm, 1, 31),
                       _field(mo, 1, 12), dows, dm == "*", dw == "*")
        except ValueError as e:
            raise ValueError(f"크론 줄을 읽지 못함({e}): {s[:80]!r}") from e

    def matches(self, t: dt.datetime) -> bool:
        if t.minute not in self.minutes or t.hour not in self.hours or t.month not in self.months:
            return False
        dom_ok = t.day in self.doms
        dow_ok = (t.weekday() + 1) % 7 in self.dows
        # vixie cron: 날짜 칸과 요일 칸이 둘 다 제한되면 어느 하나만 맞아도 돈다
        return (dom_ok or dow_ok) if not (self.dom_star or self.dow_star) else (dom_ok and dow_ok)

    def fires(self, after: dt.datetime, until: dt.datetime) -> list[dt.datetime]:
        """(after, until) 안의 시작 시각(UTC, 분 단위)."""
        t = after.astimezone(dt.UTC).replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
        out = []
        while t < until:
            if self.matches(t):
                out.append(t)
            t += dt.timedelta(minutes=1)
        return out


@dataclass
class Task:
    """크론 줄을 하는 일 이름으로 묶은 것."""

    name: str
    loses: str
    job: Job | None
    named: bool = True                   # JOBS · local/reboot_alert.conf 에 이름이 있다
    lines: list[CronLine] = field(default_factory=list)


def _local_names(home: Path, unknown: list[str]) -> list[tuple[str, str, str]]:
    path = home / LOCAL_CONF
    if not path.exists():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        unknown.append(f"저장소 밖 프로그램 이름 파일({LOCAL_CONF})을 못 읽음 - {type(e).__name__}")
        return []
    out = []
    for ln in text.splitlines():
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        cols = [c.strip() for c in ln.split("|")]
        if len(cols) < 2 or not cols[0] or not cols[1]:
            unknown.append(f"{LOCAL_CONF} 줄을 못 읽음: {ln[:60]}")
            continue
        out.append((cols[0], cols[1], cols[2] if len(cols) > 2 else ""))
    return out


def tasks_from_crontab(text: str, home: Path, unknown: list[str]) -> list[Task]:
    local = _local_names(home, unknown)
    tasks: dict[str, Task] = {}
    for raw in text.splitlines():
        try:
            line = CronLine.parse(raw)
        except ValueError as e:
            unknown.append(str(e))
            continue
        if line is None or line.hour_star or _WATCHERS.search(line.command):
            continue
        job = next((j for j in JOBS if re.search(j.pattern, line.command)), None)
        if job is not None:
            key, name, loses = job.name, job.name, job.loses
        else:
            hit = next((x for x in local if x[0] in line.command), None)
            if hit is not None:
                key, name, loses = hit[1], hit[1], hit[2]
            else:
                key = name = line.text
                loses = ""
        tasks.setdefault(key, Task(name, loses, job, named=job is not None or name != line.text)).lines.append(line)
    return list(tasks.values())


# ── 기록 읽기 ──────────────────────────────────────────────────────────────
_TS = re.compile(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})(?: (\w+))?")


def parse_boots(text: str) -> dict[int, tuple[dt.datetime, dt.datetime]]:
    """`TZ=UTC journalctl --list-boots` 출력 → 부팅 번호별 (첫 기록, 마지막 기록). UTC 가 아닌 시각이 있으면 ValueError."""
    rows: dict[int, tuple[dt.datetime, dt.datetime]] = {}
    for ln in text.splitlines():
        m = re.match(r"\s*(-?\d+)\s+\S+\s+(.*)$", ln)
        if not m:
            continue
        stamps = []
        for ts, tz in _TS.findall(m.group(2)):
            if tz and tz != "UTC":
                raise ValueError(f"부팅 목록 시각이 UTC 가 아님({tz}) - TZ=UTC 로 읽어야 한다")
            stamps.append(dt.datetime.fromisoformat(ts).replace(tzinfo=dt.UTC))
        if stamps:
            rows[int(m.group(1))] = (stamps[0], stamps[-1])
    return rows


def _ts(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    t = dt.datetime.fromisoformat(s.strip().replace("Z", "+00:00").replace(" ", "T"))
    return t if t.tzinfo else t.replace(tzinfo=dt.UTC)


@dataclass(frozen=True)
class OpenRun:
    db: str
    source: str
    started: dt.datetime


def _ro(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(f"파일 없음: {path.name}")
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def open_runs(home: Path, db: str, lo: dt.datetime, booted: dt.datetime) -> list[OpenRun]:
    """[lo, booted) 에 시작해 끝나지 않은 실행 기록. 켜진 뒤 같은 일이 다시 시작한 줄은 뺀다."""
    path = home / "data" / "raw" / f"{db}.db"
    con = _ro(path)
    try:
        if db == "daily_run":
            rows = con.execute("SELECT source, date, started, status, ended FROM run").fetchall()
            done = [(s, d, _ts(st)) for s, d, st, _status, _e in rows]
            out = []
            for s, d, st, status, ended in rows:
                t = _ts(st)
                if status != "running" or ended or t is None or not lo <= t < booted:
                    continue
                if any(s2 == s and d2 == d and t2 is not None and t2 >= booted for s2, d2, t2 in done):
                    continue
                out.append(OpenRun(db, s, t))
            return out
        rows = con.execute("SELECT mode, args, started_utc, ended_utc FROM run_log").fetchall()
        out = []
        for mode, args, st, ended in rows:
            t = _ts(st)
            if ended or t is None or not lo <= t < booted:
                continue
            if any(m2 == mode and a2 == args and (t2 := _ts(s2)) is not None and t2 >= booted
                   for m2, a2, s2, _e in rows):
                continue
            out.append(OpenRun(db, f"{mode} {args}".strip(), t))
        return out
    finally:
        con.close()


def done_steps(home: Path, sources: Sequence[str], date: str, since: dt.datetime, until: dt.datetime) -> set[str]:
    """그날(date) [since, until) 에 시작해 ok 로 끝난 단계 source - 켜진 뒤 손으로 다시 돌린 것은 세지 않는다."""
    con = _ro(home / RUN_DB)
    try:
        rows = con.execute(f"SELECT source, started FROM run WHERE status = 'ok' AND date = ? "
                           f"AND source IN ({','.join('?' * len(sources))})", (date, *sources)).fetchall()
    finally:
        con.close()
    return {s for s, st in rows if (t := _ts(st)) is not None and since <= t < until}


def read_notify(home: Path, booted: dt.datetime) -> list[tuple[dt.datetime, str]]:
    """notify.log 의 켜지기 전 줄 (시각, 제목)."""
    out = []
    for ln in (home / NOTIFY_LOG).read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z) (?:crit|warn|info) (.*)$", ln)
        if not m:
            continue
        t = _ts(m.group(1))
        if t is not None and t < booted:
            out.append((t, m.group(2).split(" | ", 1)[0]))
    return out


# ── 판정 ───────────────────────────────────────────────────────────────────
@dataclass
class Verdict:
    alert: bool
    title: str
    body: str
    unnamed: list[str] = field(default_factory=list)   # 걸린 이름 없는 크론 줄 - logs/reboot_alert.log 에만


_WD = "월화수목금토일"


def kst(t: dt.datetime, with_date: bool = True) -> str:
    k = t.astimezone(KST)
    return f"{k:%m-%d}({_WD[k.weekday()]}) {k:%H:%M}" if with_date else f"{k:%H:%M}"


def _times(ts: list[dt.datetime], cap: int = 5) -> str:
    shown = ", ".join(kst(t) for t in ts[:cap])
    return shown + (f" 외 {len(ts) - cap}번" if len(ts) > cap else "")


def _downs(boots: dict[int, tuple[dt.datetime, dt.datetime]], up: dt.datetime,
           notes: list[tuple[dt.datetime, str]]) -> list[tuple[dt.datetime, dt.datetime, dt.datetime]]:
    """판정할 꺼짐 [(그 부팅 첫 기록, 꺼진 때, 다음에 켜진 때)], 오래된 것부터. -1 부팅부터 거슬러 재부팅 알림 줄을 남긴
    부팅에서 멈춘다. notify.log 에 알림 줄이 하나도 없으면(처음 배포) 마지막 꺼짐에서 12시간 안의 꺼짐만 본다."""
    judged = [t for t, title in notes if title.startswith((TITLE_PREFIX, TITLE_ERROR))]
    out: list[tuple[dt.datetime, dt.datetime, dt.datetime]] = []
    i = -1
    while i in boots:
        first, last = boots[i]
        nxt = boots[i + 1][0] if i + 1 in boots and i + 1 != 0 else up
        down = max([last, *(t for t, _ in notes if first <= t < nxt)])
        if not judged and out and down < out[-1][1] - END_LOOKBACK:
            break
        out.insert(0, (first, down, nxt))
        if any(first <= t < nxt for t in judged):
            break
        i -= 1
    return out


def judge(*, home: Path, boots_text: str | None, crontab_text: str | None, booted: dt.datetime | None
          ) -> Verdict:
    unknown: list[str] = []
    boots: dict[int, tuple[dt.datetime, dt.datetime]] = {}
    if boots_text is None:
        unknown.append("꺼진 시각 - 서버 부팅 기록(journalctl)을 못 읽음")
    else:
        try:
            boots = parse_boots(boots_text)
        except ValueError as e:
            unknown.append(f"꺼진 시각 - 부팅 기록을 못 읽음({e})")
        else:
            if -1 not in boots:
                unknown.append("꺼진 시각 - 부팅 기록에 앞 부팅 줄이 없음")
    up = booted or (boots[0][0] if 0 in boots else dt.datetime.now(dt.UTC))

    notes: list[tuple[dt.datetime, str]] | None
    try:
        notes = read_notify(home, up)
    except OSError as e:
        notes = None
        unknown.append(f"체인 끝 표시 - {NOTIFY_LOG} 를 못 읽음({type(e).__name__})")
    downs = _downs(boots, up, notes or [])

    tasks: list[Task] = []
    if crontab_text is None or not crontab_text.strip():
        unknown.append("못 돈 작업 - 크론 줄(crontab -l)을 못 읽음")
    else:
        tasks = tasks_from_crontab(crontab_text, home, unknown)

    cut: list[str] = []
    missed: list[str] = []
    unnamed: list[str] = []
    if not downs:
        unknown.append("끊긴 작업 · 못 돈 작업 - 꺼진 시각을 몰라 가리지 못했다. 체인 로그를 직접 본다")
    elif up <= downs[-1][1]:
        unknown.append(f"서버 시계가 맞지 않음 - 켜진 시각({kst(up)})이 꺼진 시각보다 앞이라 끊긴 작업 · 못 돈 작업을 "
                       "가리지 못했다. 체인 로그를 직접 본다")
    else:
        cut, missed, unnamed = _affected(home, tasks, downs, up, notes, unknown)

    first_down = downs[0][1] if downs else None
    title = f"{TITLE_PREFIX}{kst(first_down) + ' 쯤 꺼짐' if first_down else '꺼진 시각 모름'} · {kst(up)} 켜짐"
    body = [f"꺼진 때: {kst(first_down) + ' KST 쯤(마지막 기록)' if first_down else '모름'}"]
    body += [f"다시 꺼짐: {kst(downs[k - 1][2])} 에 켜졌다가 {kst(downs[k][1])} 쯤 다시 꺼짐" for k in range(1, len(downs))]
    body.append(f"켜진 때: {kst(up)} KST")
    if cut:
        body += ["끊긴 작업:", *cut]
    if missed:
        body += ["못 돈 작업(꺼진 사이에 시작 시각이 지나감):", *missed]
    if unknown:
        body += ["확인 못 함:", *(f" · {u}" for u in unknown)]
    alert = bool(cut or missed or unknown)
    if not alert:
        body.append("걸린 작업 없음")
    if unnamed:
        body.append(UNNAMED_NOTE.format(n=len(unnamed)))
    return Verdict(alert, title, "\n".join(body), unnamed)


def _affected(home: Path, tasks: list[Task], downs: list[tuple[dt.datetime, dt.datetime, dt.datetime]],
              up: dt.datetime, notes: list[tuple[dt.datetime, str]] | None, unknown: list[str]
              ) -> tuple[list[str], list[str], list[str]]:
    last_down = downs[-1][1]
    lo = max(downs[0][0], downs[0][1] - END_LOOKBACK)      # 가장 이른 꺼짐 12시간 전보다 앞에 시작한 것은 보지 않는다
    gaps = [(down, nxt + CRON_START_GRACE) for _, down, nxt in downs]

    def alive_fires(t: Task, a: dt.datetime, b: dt.datetime) -> list[dt.datetime]:
        """[a, b] 의 시작 시각 중 서버가 켜져 있던 것."""
        return sorted(f for ln in t.lines for f in ln.fires(a - dt.timedelta(minutes=1), b + dt.timedelta(seconds=1))
                      if not any(d < f < n for d, n in gaps))

    def ended(t: Task, a: dt.datetime, b: dt.datetime) -> bool:
        return bool(t.job and t.job.end and notes and any(a <= n <= b and re.search(t.job.end, x) for n, x in notes))

    # 끝나지 않은 실행 기록 - 원장마다 한 번 읽는다. 크론에 없는 원장(kis_extra · macro 미등록)은 보지 않는다
    dbs = ["daily_run"] + sorted({t.job.run_db for t in tasks if t.job and t.job.run_db and t.job.run_db != "daily_run"})
    runs: list[OpenRun] = []
    for db in dbs:
        try:
            runs += open_runs(home, db, lo, up)
        except (OSError, sqlite3.Error) as e:
            unknown.append(f"끊긴 작업 - 실행 기록 {db}.db 를 못 읽음({type(e).__name__}: {e})")

    # 실행 기록 줄 → 그보다 먼저 시작 시각이 온 크론 작업(같은 원장을 쓰는 것 중 가장 늦게 시작한 것). 그 작업이 실행 기록
    # 시작 전에 이미 끝났으면 손으로 돌린 것이다
    owned: dict[str, list[OpenRun]] = {}
    stray: list[OpenRun] = []
    for r in runs:
        cands = [(fs[-1], t) for t in tasks if t.job and t.job.run_db == r.db
                 if (fs := alive_fires(t, max(lo, r.started - END_LOOKBACK), r.started))]
        fire, task = max(cands, key=lambda c: c[0], default=(None, None))
        if task is None or fire is None or ended(task, fire, r.started):
            stray.append(r)
        else:
            owned.setdefault(task.name, []).append(r)

    try:
        days = cal.load(home / "data" / "calendar")
    except cal.CalendarUnavailable:
        days = None

    cut: list[str] = []
    missed: list[str] = []
    unnamed: list[str] = []
    calendar_gap = False
    for t in tasks:
        to_cut, to_missed = (cut, missed) if t.named else (unnamed, unnamed)
        fires = alive_fires(t, lo, last_down)
        last = fires[-1] if fires else None
        if t.name in owned:
            start = min(r.started for r in owned[t.name])
            to_cut.append(f" · {t.name} - {kst(start)} 시작, 꺼질 때 도는 중이었다(실행 기록이 '진행 중'으로 멈춤)."
                          f"{_loses(home, t, last, up, unknown)}")
        elif last is not None and t.job is not None and t.job.end is not None:
            if notes is not None and not ended(t, last, last_down):
                to_cut.append(f" · {t.name} - {kst(last)} 시작, 끝난 기록이 없다(끊겼을 수 있음)."
                              f"{_loses(home, t, last, up, unknown)}")
        elif last is not None and t.job is None and next(d for d, _ in gaps if d >= last) - last <= NO_END_WINDOW:
            to_cut.append(f" · {t.name} - {kst(last)} 시작, 그 시간대에 꺼져 끊겼을 수 있음.{_loses(home, t, None, up, unknown)}")

        gone = sorted(f for ln in t.lines for d, n in gaps for f in ln.fires(d, n))
        if t.job is not None and t.job.trading_only and gone:
            if days is None:
                calendar_gap = True
            else:
                gone = [f for f in gone if _trading(days, f)]
        if gone:
            to_missed.append(f" · {t.name} - {_times(gone)}.{_loses(home, t, None, up, unknown)}")
    for r in stray:
        cut.append(f" · 예약 밖에서 손으로 시작한 작업(기록 이름 {r.source}) - {kst(r.started)} 시작, '진행 중'으로 멈춤")
    if calendar_gap:
        unknown.append("휴장 달력을 못 읽어 거래일 전용 작업의 휴장일도 못 돈 작업에 넣었다")
    return cut, missed, [u[3:] for u in unnamed]


def _loses(home: Path, t: Task, started: dt.datetime | None, up: dt.datetime, unknown: list[str]) -> str:
    """「그대로 두면」 문구. 단계가 있는 작업은 시작 뒤 그날 ok 로 끝난 단계를 빼고 못 끝낸 것만 적는다
    (started 가 None 이면 시작하지 않은 것 - 전부 못 끝냄)."""
    if t.job is None or not t.job.steps:
        return f" 그대로 두면: {t.loses}." if t.loses else ""
    done: set[str] = set()
    if started is not None:
        try:
            done = done_steps(home, [s for s, _ in t.job.steps], f"{started.astimezone(KST):%Y%m%d}", started, up)
        except (OSError, sqlite3.Error) as e:
            unknown.append(f"저녁 작업 단계 - 실행 기록을 못 읽어 끝난 단계를 가리지 못함({type(e).__name__})")
            return " 실행 기록을 못 읽어 어느 단계까지 끝냈는지 모른다(엑셀이 나갔는지는 확인하지 못했다)."
    finished = [label for s, label in t.job.steps if s in done]
    left = [label for s, label in t.job.steps if s not in done]
    if not left:
        return f" {' · '.join(finished)}은 끝났다. 뒤 정리만 빠질 수 있다."
    head = f" 끝낸 것: {' · '.join(finished)}." if finished else ""
    return f"{head} 못 끝낸 것: {' · '.join(left)} - 빠질 수 있다."


def _trading(days: cal.Calendar, fire: dt.datetime) -> bool:
    try:
        return days.is_trading_day(fire.astimezone(KST).date())
    except KeyError:
        return True                       # 그 해 달력이 없으면 빼지 않는다(알리는 쪽)


def _read(path: str | None) -> str | None:
    if not path:
        return None
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="reboot_alert", description="재부팅 뒤 끊긴 작업 · 못 돈 작업 알림 판정")
    ap.add_argument("--home", required=True, help="quant-ledger 루트")
    ap.add_argument("--boots", help="`TZ=UTC journalctl --list-boots --no-pager` 출력 파일")
    ap.add_argument("--crontab", help="`crontab -l` 출력 파일")
    ap.add_argument("--booted", help="켜진 시각(epoch 초, /proc/stat btime)")
    a = ap.parse_args(argv)
    try:
        booted = dt.datetime.fromtimestamp(int(a.booted), dt.UTC) if a.booted else None
        boots_text = _read(a.boots)
        v = judge(home=Path(a.home), boots_text=boots_text if boots_text and boots_text.strip() else None,
                  crontab_text=_read(a.crontab), booted=booted)
    except Exception:  # noqa: BLE001  # reason: 판정 실패도 셸이 crit 으로 알리게 rc 2 로 돌려준다
        traceback.print_exc()
        return 2
    print(v.title)
    print(v.body)
    if v.unnamed:
        print("이름을 정하지 않은 작업(알림에는 수만 적음):", file=sys.stderr)
        for u in v.unnamed:
            print(f"  {u}", file=sys.stderr)
    return 1 if v.alert else 0


if __name__ == "__main__":
    sys.exit(main())
