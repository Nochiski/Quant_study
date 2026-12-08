"""shared_kis.kis_token — 가짜 KIS 로 토큰 공유·발급 절차를 시험한다(계획 2026-12-08 §7 T1~T7).

가짜 KIS 는 이 파일이 띄우는 127.0.0.1 HTTP 서버다. 실 KIS 와 같은 규칙으로 움직인다:
- POST /oauth2/tokenP: 마지막 발급 뒤 6시간 안이면 같은 토큰과 **원래** 만료, 아니면 새 토큰. 호출 수(= 알림톡 수)를 센다.
- 시세 GET: 토큰이 만료·폐기면 HTTP 500 + msg_cd=EGW00123, 아니면 200 + rt_cd=0.
- 시계는 가짜 서버와 모듈이 같은 가짜 시계를 쓴다(`kis_token._now` 를 바꿔 끼운다).

실 KIS 는 부르지 않는다.
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from shared_kis import kis_token

# 스레드 안 예외(연결 끊김 등)가 경고로 묻히지 않고 시험을 깨게 한다.
pytestmark = pytest.mark.filterwarnings("error::pytest.PytestUnhandledThreadExceptionWarning")

KST = timezone(timedelta(hours=9))
KEY, SECRET = "fake-appkey-0001", "fake-appsecret-0002"
T0 = datetime(2026, 12, 9, 15, 35, 2, tzinfo=KST).timestamp()
H = 3600
_SRC = Path(__file__).resolve().parents[1] / "src"
_TESTS = Path(__file__).resolve().parent


# ── 가짜 KIS ─────────────────────────────────────────────────────────────────

class Clock:
    def __init__(self, t: float) -> None:
        self.t = t


class FakeKis:
    """실 KIS 규칙을 흉내 낸다. 상태는 시험이 직접 만진다."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.lock = threading.Lock()
        self.token_calls = 0
        self.exp: dict[str, float] = {}           # 토큰 → 실제 만료(epoch)
        self.last: tuple[str, float] | None = None  # 마지막 발급 (토큰, 발급 시각)
        self.revoked: set[str] = set()
        self.rate_limit_next = 0                  # 앞으로 몇 번 EGW00133 을 줄지
        self.exp_shift = 0.0                      # 만료 문자열을 일부러 밀기(T3)
        self.delay = 0.0                          # tokenP 응답 지연(동시성 시험)
        self.truncate = False                     # tokenP 응답을 중간에 끊기(IncompleteRead)
        self.serial = 0

    def seed(self, token: str, issued_at: float) -> None:
        """다른 곳이 이미 받아 간 토큰을 만든다."""
        with self.lock:
            self.exp[token] = issued_at + 24 * H
            self.last = (token, issued_at)

    def token_p(self) -> tuple[int, dict]:
        if self.delay:
            time.sleep(self.delay)
        with self.lock:
            self.token_calls += 1
            if self.rate_limit_next > 0:
                self.rate_limit_next -= 1
                return 403, {"error_description": "접근토큰 발급 잠시 후 다시 시도하세요(1분당 1회)",
                             "error_code": "EGW00133"}
            now = self.clock.t
            if self.last and now - self.last[1] < 6 * H:
                tok = self.last[0]                # 6시간 안 재요청 → 같은 토큰, 원래 만료
            else:
                self.serial += 1
                tok = f"tok-{self.serial:03d}-" + "x" * 40
                self.exp[tok] = now + 24 * H
                self.last = (tok, now)
            exp_s = datetime.fromtimestamp(self.exp[tok] + self.exp_shift, KST).strftime("%Y-%m-%d %H:%M:%S")
            return 200, {"access_token": tok, "token_type": "Bearer", "expires_in": 86400,
                         "access_token_token_expired": exp_s}

    def quote(self, token: str) -> tuple[int, dict]:
        with self.lock:
            alive = token in self.exp and token not in self.revoked and self.clock.t < self.exp[token]
        if not alive:
            return 500, {"rt_cd": "1", "msg_cd": "EGW00123", "msg1": "기간이 만료된 token 입니다."}
        return 200, {"rt_cd": "0", "msg_cd": "MCA00000", "output": {"stck_prpr": "1000"}}


class _Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: dict, cut: bool = False) -> None:
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(raw) + (50 if cut else 0)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self) -> None:  # noqa: N802
        self.rfile.read(int(self.headers.get("content-length") or 0))
        if self.path == "/oauth2/tokenP":
            fake = self.server.fake  # type: ignore[attr-defined]
            self._send(*fake.token_p(), cut=fake.truncate)
        else:
            self._send(404, {})

    def do_GET(self) -> None:  # noqa: N802
        tok = (self.headers.get("authorization") or "").replace("Bearer ", "", 1)
        self._send(*self.server.fake.quote(tok))  # type: ignore[attr-defined]

    def log_message(self, *_a) -> None:
        pass


class _Server(ThreadingHTTPServer):
    request_queue_size = 64                       # 기본 5 는 동시 7건 이상에서 연결이 끊긴다(macOS ECONNRESET)


@pytest.fixture
def clock() -> Clock:
    return Clock(T0)


@contextmanager
def running_fake(clock: Clock) -> Iterator[FakeKis]:
    """가짜 KIS 를 127.0.0.1 에 띄운다(호출부 시험 test_api_kis_token 도 쓴다)."""
    fk = FakeKis(clock)
    srv = _Server(("127.0.0.1", 0), _Handler)
    srv.fake = fk  # type: ignore[attr-defined]
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    fk.base = f"http://127.0.0.1:{srv.server_address[1]}"  # type: ignore[attr-defined]
    try:
        yield fk
    finally:
        srv.shutdown()
        srv.server_close()


def use_token_dir(d: Path, monkeypatch, clock: Clock) -> Path:
    """공용 토큰 폴더를 d 로 돌리고 모듈 시계·sleep 을 가짜 시계로 바꾼다."""
    monkeypatch.setenv("KIS_TOKEN_DIR", str(d))
    monkeypatch.setattr(kis_token, "_now", lambda: clock.t)
    sleeps: list[float] = []

    def _fake_sleep(s: float) -> None:
        sleeps.append(s)
        clock.t += s

    monkeypatch.setattr(kis_token, "_sleep", _fake_sleep)
    clock.sleeps = sleeps  # type: ignore[attr-defined]
    return d


@pytest.fixture
def fake(clock):
    with running_fake(clock) as fk:
        yield fk


@pytest.fixture
def tdir(tmp_path, monkeypatch, clock):
    return use_token_dir(tmp_path / "kis", monkeypatch, clock)


# ── 호출부 흉내 ───────────────────────────────────────────────────────────────

def quote(base: str, token: str) -> dict:
    req = urllib.request.Request(base + "/uapi/domestic-stock/v1/quotations/inquire-price",
                                 headers={"authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())


def use(base: str) -> bool:
    """호출부 약속: 만료 응답(DEAD_CODES)이면 방금 쓴 토큰을 dead= 로 넘겨 한 번만 다시 부른다."""
    tok = kis_token.get_token(KEY, SECRET, base_url=base)
    body = quote(base, tok)
    if body.get("msg_cd") in kis_token.DEAD_CODES:
        tok = kis_token.get_token(KEY, SECRET, base_url=base, dead=tok)
        body = quote(base, tok)
    return body.get("rt_cd") == "0"


def write_file(d: Path, token: str, exp: float) -> None:
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    (d / "token.json").write_text(json.dumps({
        "access_token": token,
        "expires_at": datetime.fromtimestamp(exp, KST).isoformat(timespec="seconds"),
        "seen_at_utc": "x", "by": "seed"}), encoding="utf-8")


def saved(d: Path) -> dict:
    return json.loads((d / "token.json").read_text(encoding="utf-8"))


def saved_exp(d: Path) -> float:
    return datetime.fromisoformat(saved(d)["expires_at"]).timestamp()


def log_lines(d: Path) -> list[str]:
    p = d / "issue.log"
    return p.read_text(encoding="utf-8").splitlines() if p.exists() else []


# 별도 프로세스(다른 프로그램 흉내). 같은 가짜 시계 값을 환경 변수로 받는다.
_CHILD = r"""
import os, sys, time
sys.path[:0] = [os.environ["T_SRC"], os.environ["T_TESTS"]]
import test_kis_token as t
t.kis_token._now = lambda: float(os.environ["T_NOW"])
open(os.environ["T_READY"], "w").close()
while not os.path.exists(os.environ["T_GO"]):
    time.sleep(0.002)
print("OK" if t.use(os.environ["T_BASE"]) else "FAIL")
"""


# ── T1 동시 조회 ──────────────────────────────────────────────────────────────

def test_t1_expired_concurrent_threads_and_processes_issue_once(fake, tdir, clock):
    """공용 파일의 토큰이 만료 — 스레드 7 + 별도 프로세스 2 가 동시에 조회해도 tokenP 는 1번."""
    fake.seed("old-token", T0 - 25 * H)
    write_file(tdir, "old-token", T0 - 1 * H)
    fake.delay = 0.4                              # 발급이 느려야 경합이 겹친다

    go = tdir.parent / "go"
    procs, readies = [], []
    for i in range(2):
        ready = tdir.parent / f"ready{i}"
        readies.append(ready)
        env = dict(os.environ, T_SRC=str(_SRC), T_TESTS=str(_TESTS), T_NOW=repr(clock.t),
                   T_READY=str(ready), T_GO=str(go), T_BASE=fake.base)
        procs.append(subprocess.Popen([sys.executable, "-c", _CHILD], env=env,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
    deadline = time.time() + 60
    while not all(r.exists() for r in readies):
        dead = [p for p in procs if p.poll() is not None]
        assert not dead, dead[0].communicate()[1][-800:]
        assert time.time() < deadline, "자식 프로세스가 준비되지 않았다"
        time.sleep(0.01)

    results: list[bool] = []
    barrier = threading.Barrier(8)

    def worker() -> None:
        barrier.wait()
        results.append(use(fake.base))

    threads = [threading.Thread(target=worker) for _ in range(7)]
    for th in threads:
        th.start()
    go.touch()
    barrier.wait()
    for th in threads:
        th.join(60)
    outs = [p.communicate(timeout=60) for p in procs]

    assert results == [True] * 7
    assert [o[0].strip() for o in outs] == ["OK", "OK"], [o[1][-500:] for o in outs]
    assert fake.token_calls == 1
    assert len([ln for ln in log_lines(tdir) if "result=new" in ln]) == 1
    assert len(log_lines(tdir)) == 1


# ── T2 되돌려 받은 토큰 ──────────────────────────────────────────────────────

@pytest.mark.parametrize("tz", ["UTC", "Asia/Seoul"])
def test_t2_returned_token_keeps_original_expiry(fake, tdir, clock, monkeypatch, tz):
    """t0 에 다른 곳이 A 를 받음 → t0+5h 에 요청하면 같은 A, 저장 만료 = t0+24h. 프로세스 시간대와 무관."""
    monkeypatch.setenv("TZ", tz)
    time.tzset()
    try:
        fake.seed("tok-A", T0)
        clock.t = T0 + 5 * H
        tok = kis_token.get_token(KEY, SECRET, base_url=fake.base)
        assert tok == "tok-A"
        assert saved_exp(tdir) == T0 + 24 * H     # t0+5h+24h 가 아니다
        assert saved(tdir)["expires_at"].endswith("+09:00")
        assert fake.token_calls == 1
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()


def test_fresh_token_expiry_is_kis_value(fake, tdir, clock):
    tok = kis_token.get_token(KEY, SECRET, base_url=fake.base)
    assert saved_exp(tdir) == T0 + 24 * H
    assert saved(tdir)["access_token"] == tok
    # 두 번째 호출은 파일에서 끝난다
    clock.t += 23 * H
    assert kis_token.get_token(KEY, SECRET, base_url=fake.base) == tok
    assert fake.token_calls == 1
    # 만료 10분 전부터는 새로 받는다
    clock.t = T0 + 24 * H - 599
    assert kis_token.get_token(KEY, SECRET, base_url=fake.base) != tok
    assert fake.token_calls == 2


# ── T3 범위 검사 ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("shift", [9 * H, -9 * H, 30 * 24 * H])
def test_t3_out_of_range_expiry_saved_as_now_plus_18h(fake, tdir, clock, shift):
    fake.exp_shift = shift
    kis_token.get_token(KEY, SECRET, base_url=fake.base)
    assert saved_exp(tdir) == clock.t + 18 * H
    lines = log_lines(tdir)
    assert len(lines) == 1 and "WARN=kis_exp_out_of_range" in lines[0]


def test_t3_missing_expiry_saved_as_now_plus_18h(fake, tdir, clock, monkeypatch):
    orig = fake.token_p

    def no_exp():
        st, body = orig()
        body.pop("access_token_token_expired", None)
        return st, body

    monkeypatch.setattr(fake, "token_p", no_exp)
    kis_token.get_token(KEY, SECRET, base_url=fake.base)
    assert saved_exp(tdir) == clock.t + 18 * H
    assert "WARN=kis_exp_out_of_range" in log_lines(tdir)[0]


def test_small_clock_skew_is_not_a_warning(fake, tdir, clock):
    """KIS 시계가 몇 초 앞서도 경고하지 않고, 24h 보다 길게 적지 않는다."""
    fake.exp_shift = 30
    kis_token.get_token(KEY, SECRET, base_url=fake.base)
    assert saved_exp(tdir) == clock.t + 24 * H
    assert "WARN" not in log_lines(tdir)[0]


# ── T4 만료 응답 보고 ────────────────────────────────────────────────────────

def test_t4_dead_report_reissues_once_and_late_reporter_gets_new(fake, tdir, clock):
    """파일엔 유효로 적힌 A 를 KIS 가 죽었다고 함(12-08 15:40 상황) → 재발급 1번.
    같은 A 를 뒤늦게 보고한 다른 호출자는 재발급 없이 새 토큰을 받는다."""
    fake.seed("tok-A", T0 - 24 * H - 60)          # 실제 만료는 1분 전
    write_file(tdir, "tok-A", T0 + 5 * H)         # 파일은 5시간 더 산다고 믿음(옛 코드가 남긴 오판)
    assert use(fake.base) is True
    assert fake.token_calls == 1
    new = saved(tdir)["access_token"]
    assert new != "tok-A"
    assert kis_token.get_token(KEY, SECRET, base_url=fake.base, dead="tok-A") == new
    assert fake.token_calls == 1


def test_t4_concurrent_dead_reports_issue_once(fake, tdir, clock):
    """12-08 15:35 EOD 흉내: 7종목 동시 조회가 모두 만료 응답을 받아도 tokenP 는 1번."""
    fake.seed("tok-A", T0 - 24 * H - 60)
    write_file(tdir, "tok-A", T0 + 5 * H)
    fake.delay = 0.3
    results: list[bool] = []
    barrier = threading.Barrier(7)

    def worker() -> None:
        barrier.wait()
        results.append(use(fake.base))

    threads = [threading.Thread(target=worker) for _ in range(7)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(60)
    assert results == [True] * 7
    assert fake.token_calls == 1


# ── T5 죽었다는 토큰을 다시 받음 ─────────────────────────────────────────────

def test_t5_same_token_as_dead_raises_without_loop(fake, tdir, clock):
    fake.seed("tok-A", T0 - 1 * H)                # 6시간 안 → KIS 는 같은 A 를 준다
    write_file(tdir, "tok-A", T0 + 23 * H)
    before = (tdir / "token.json").read_bytes()
    with pytest.raises(kis_token.TokenError) as ei:
        kis_token.get_token(KEY, SECRET, base_url=fake.base, dead="tok-A")
    assert "tok-A" not in str(ei.value)
    assert fake.token_calls == 1
    assert (tdir / "token.json").read_bytes() == before   # 파일은 그대로
    assert "result=same-as-dead" in log_lines(tdir)[0]


def test_t5_concurrent_same_as_dead_asks_once(fake, tdir, clock):
    """7곳이 동시에 같은 토큰을 죽었다고 알려도 KIS 가 같은 토큰을 주면 tokenP 는 1번(나머지는 바로 실패)."""
    fake.seed("tok-A", T0 - 1 * H)
    write_file(tdir, "tok-A", T0 + 23 * H)
    fake.delay = 0.2
    errors: list[str] = []
    barrier = threading.Barrier(7)

    def worker() -> None:
        barrier.wait()
        try:
            kis_token.get_token(KEY, SECRET, base_url=fake.base, dead="tok-A")
        except kis_token.TokenError as e:
            errors.append(type(e).__name__)

    threads = [threading.Thread(target=worker) for _ in range(7)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(60)
    assert errors == ["TokenError"] * 7
    assert fake.token_calls == 1
    # 표지가 풀리는 10분 뒤에는 한 번 더 물을 수 있다(하루 내내 막지 않는다)
    clock.t += kis_token.SAME_AS_DEAD_HOLD + 1
    with pytest.raises(kis_token.TokenError):
        kis_token.get_token(KEY, SECRET, base_url=fake.base, dead="tok-A")
    assert fake.token_calls == 2


# ── T6 1분 제한 ──────────────────────────────────────────────────────────────

def test_t6_rate_limited_then_retry_once(fake, tdir, clock):
    fake.rate_limit_next = 1
    tok = kis_token.get_token(KEY, SECRET, base_url=fake.base)
    assert tok.startswith("tok-")
    assert clock.sleeps == [65]
    assert fake.token_calls == 2
    assert ["rate-limited" in ln for ln in log_lines(tdir)] == [True, False]


def test_t6_rate_limited_uses_token_written_meanwhile(fake, tdir, clock, monkeypatch):
    """쉬는 동안 다른 곳이 파일에 쓴 토큰이 있으면 다시 요청하지 않고 그것을 쓴다."""
    fake.rate_limit_next = 1

    def sleep_and_other_writes(s: float) -> None:
        clock.t += s
        write_file(tdir, "tok-other", clock.t + 20 * H)

    monkeypatch.setattr(kis_token, "_sleep", sleep_and_other_writes)
    assert kis_token.get_token(KEY, SECRET, base_url=fake.base) == "tok-other"
    assert fake.token_calls == 1


def test_t6_rate_limited_twice_raises(fake, tdir, clock):
    fake.rate_limit_next = 5
    with pytest.raises(kis_token.RateLimited):
        kis_token.get_token(KEY, SECRET, base_url=fake.base)
    assert fake.token_calls == 2                  # 재시도는 한 번만
    assert clock.sleeps == [65]


def test_t6_concurrent_rate_limited_fails_fast(fake, tdir, clock):
    """1분 제한이 두 번 이어지면 기다리던 다른 호출자는 다시 묻지도 65초를 또 쉬지도 않는다."""
    fake.rate_limit_next = 100
    errors: list[str] = []

    def worker() -> None:
        try:
            kis_token.get_token(KEY, SECRET, base_url=fake.base)
        except kis_token.RateLimited as e:
            errors.append(type(e).__name__)

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(60)
    assert errors == ["RateLimited"] * 3
    assert fake.token_calls == 2
    assert clock.sleeps == [65]


# ── T7 권한·바꿔치기 ─────────────────────────────────────────────────────────

def _mode(p: Path) -> int:
    return stat.S_IMODE(p.stat().st_mode)


def test_t7_permissions(fake, tdir, clock):
    tdir.mkdir(mode=0o755)
    os.chmod(tdir, 0o755)                         # 이미 넓게 열린 폴더도 좁힌다
    kis_token.get_token(KEY, SECRET, base_url=fake.base)
    assert _mode(tdir) == 0o700
    for name in ("token.json", "token.lock", "issue.log"):
        assert _mode(tdir / name) == 0o600, name
    assert sorted(p.name for p in tdir.iterdir()) == ["issue.log", "token.json", "token.lock"]


def test_t7_readers_see_old_or_new_only(tdir):
    """쓰는 중에 읽어도 옛 판이나 새 판만 보인다(빈 파일·반쪽 JSON 없음)."""
    tdir.mkdir(mode=0o700)
    path = str(tdir / "token.json")
    kis_token._write_token(str(tdir), path, "A" * 300, T0, T0)
    stop = threading.Event()
    seen: set[str] = set()
    bad: list[str] = []

    def reader() -> None:
        while not stop.is_set():
            rec = kis_token._read(path)
            if rec is None:
                bad.append("none")
            else:
                seen.add(rec["token"][0])

    th = threading.Thread(target=reader)
    th.start()
    for i in range(300):
        kis_token._write_token(str(tdir), path, ("A" if i % 2 else "B") * 300, T0, T0)
    stop.set()
    th.join()
    assert bad == []
    assert seen <= {"A", "B"}
    assert [p.name for p in tdir.iterdir()] == ["token.json"]   # 임시 파일이 남지 않는다


# ── 그 밖: 누출·손상 ─────────────────────────────────────────────────────────

def test_secrets_never_in_errors_or_log(fake, tdir, clock, monkeypatch):
    def echo_fail():
        return 403, {"error_code": "EGW00002", "error_description": f"bad {KEY} {SECRET}"}

    monkeypatch.setattr(fake, "token_p", echo_fail)
    with pytest.raises(kis_token.TokenError) as ei:
        kis_token.get_token(KEY, SECRET, base_url=fake.base)
    msg = str(ei.value)
    assert KEY not in msg and SECRET not in msg
    assert "EGW00002" in msg
    text = (tdir / "issue.log").read_text(encoding="utf-8")
    assert KEY not in text and SECRET not in text


def test_token_never_in_log(fake, tdir, clock):
    tok = kis_token.get_token(KEY, SECRET, base_url=fake.base)
    text = (tdir / "issue.log").read_text(encoding="utf-8")
    assert tok not in text
    assert kis_token._h8(tok) in text


def test_network_failure_is_token_error(tdir):
    with pytest.raises(kis_token.TokenError) as ei:
        kis_token.get_token(KEY, SECRET, base_url="http://127.0.0.1:9")
    assert KEY not in str(ei.value) and SECRET not in str(ei.value)
    assert "result=fail-net" in log_lines(tdir)[0]


@pytest.mark.parametrize("content", [
    "", "{", "[]", '{"access_token": "x"}',
    '{"access_token": "x", "expires_at": "2099-01-01T00:00:00"}',   # 시간대 없는 만료는 안 믿는다
])
def test_broken_file_is_reissued(fake, tdir, clock, content):
    tdir.mkdir(mode=0o700)
    (tdir / "token.json").write_text(content, encoding="utf-8")
    tok = kis_token.get_token(KEY, SECRET, base_url=fake.base)
    assert tok.startswith("tok-")
    assert fake.token_calls == 1


def test_empty_credentials_rejected(tdir):
    with pytest.raises(kis_token.TokenError):
        kis_token.get_token("", SECRET)


def test_lock_released_after_error(fake, tdir, clock, monkeypatch):
    """잠금 안에서 예외가 나도 잠금이 풀려 다음 호출이 막히지 않는다."""
    monkeypatch.setattr(fake, "token_p", lambda: (500, {"msg_cd": "X"}))
    with pytest.raises(kis_token.TokenError):
        kis_token.get_token(KEY, SECRET, base_url=fake.base)
    monkeypatch.undo()
    monkeypatch.setenv("KIS_TOKEN_DIR", str(tdir))
    monkeypatch.setattr(kis_token, "_now", lambda: clock.t)
    done: list[str] = []
    th = threading.Thread(daemon=True,
                          target=lambda: done.append(kis_token.get_token(KEY, SECRET,
                                                                         base_url=fake.base)))
    th.start()
    th.join(10)
    assert done and done[0].startswith("tok-")


def test_truncated_response_is_token_error(fake, tdir, clock):
    """응답이 중간에 끊겨도(IncompleteRead — OSError 가 아니다) 호출부가 잡는 TokenError 로 나온다."""
    fake.truncate = True
    with pytest.raises(kis_token.TokenError):
        kis_token.get_token(KEY, SECRET, base_url=fake.base)
    assert "result=fail-net" in log_lines(tdir)[0]


def test_folder_error_is_token_error(tmp_path, monkeypatch):
    blocker = tmp_path / "afile"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("KIS_TOKEN_DIR", str(blocker / "kis"))
    with pytest.raises(kis_token.TokenError) as ei:
        kis_token.get_token(KEY, SECRET, base_url="http://127.0.0.1:9")
    assert "폴더" in str(ei.value)


def test_deleted_cwd_still_saves_token(fake, tdir, clock, monkeypatch):
    """실행 폴더가 지워져 getcwd 가 실패해도 받은 토큰을 저장한다(못 하면 호출마다 다시 발급)."""
    def no_cwd() -> str:
        raise FileNotFoundError("cwd gone")

    monkeypatch.setattr(sys, "argv", ["scripts/relative.py"])
    monkeypatch.setattr(os, "getcwd", no_cwd)
    tok = kis_token.get_token(KEY, SECRET, base_url=fake.base)
    assert saved(tdir)["access_token"] == tok
    assert saved(tdir)["by"] == "scripts/relative.py"


def test_same_token_with_stale_file_expiry_uses_kis_value(fake, tdir, clock):
    """파일엔 지난 만료로 적힌 A 를 KIS 가 같은 A 로 다시 주면(6시간 안) KIS 값을 쓴다.
    지난 파일 값을 이어 적으면 호출마다 발급한다(2차 검토 12-08)."""
    fake.seed("tok-A", T0 - 1 * H)                # KIS 기준 실제 만료 T0+23h
    write_file(tdir, "tok-A", T0 - 60)            # 파일은 이미 지났다고 적음(손으로 적은 값·시계 튐)
    assert kis_token.get_token(KEY, SECRET, base_url=fake.base) == "tok-A"
    assert saved_exp(tdir) == T0 + 23 * H
    assert "result=same" in log_lines(tdir)[0]
    for _ in range(3):
        kis_token.get_token(KEY, SECRET, base_url=fake.base)
    assert fake.token_calls == 1


def test_rate_limit_marker_write_failure_keeps_rate_limited(fake, tdir, clock, monkeypatch):
    """1분 제한 표지를 못 써도 호출부는 RateLimited 를 받는다(TokenError 로 바뀌지 않는다)."""
    fake.rate_limit_next = 5

    def broken(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(kis_token, "_write_json", broken)
    with pytest.raises(kis_token.RateLimited):
        kis_token.get_token(KEY, SECRET, base_url=fake.base)
