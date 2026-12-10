"""KIS 접근 토큰 — 서버의 모든 프로그램이 토큰 파일 하나와 발급 절차 하나를 함께 쓴다.

정본은 Quant_study 저장소 `database/src/shared_kis/kis_token.py` 하나다. 다른 프로그램은 이 파일을
경로로 불러 쓰거나 sha256 이 같은 사본을 둔다 — 고칠 때는 정본만 고친다.

공개 이름: `get_token` · `DEAD_CODES` · 예외 `TokenError` · `RateLimited`.

규칙(계획 2026-12-08 §5-2):
1. 만료는 KIS 응답 `access_token_token_expired`(KST)로 판단한다. `expires_in` 과 요청 시각은
   쓰지 않는다 — KIS 는 6시간 안에 다시 요청하면 예전 토큰을 그대로 돌려주므로
   "요청 시각 + 24h" 는 최대 6시간 길다.
2. 받은 만료가 [지금+18h, 지금+24h] 밖이면(시간대 오해석 등) 지금+18h 로 적고
   issue.log 에 경고를 남긴다.
3. 같은 토큰을 다시 받으면 파일의 만료와 응답의 만료 중 이른 쪽을 남긴다.
   단 파일의 만료가 이미 지났으면(그래서 물은 것이다) 파일 값은 틀린 것이라 쓰지 않는다 —
   지난 값을 이어 적으면 호출마다 발급한다.
4. 사용 중 본문 `msg_cd` 가 DEAD_CODES 면 호출부는 그 토큰을 `dead=` 로 넘겨 한 번만 다시 부른다.
   파일의 토큰이 이미 다른 것으로 바뀌어 있으면 발급하지 않고 그것을 준다.
5. 발급은 파일 잠금(flock)으로 한 번에 한 곳만 한다. 쓰기는 임시 파일 → 바꿔치기,
   폴더 700 · 파일 600.
6. 표준 라이브러리만, Python 3.9 문법만. 토큰·앱키·시크릿은 출력·로그·예외에 넣지 않는다
   (sha256 앞 8자리만).

파일(`KIS_TOKEN_DIR`, 없으면 `~/.kis`):
- `token.json`  — access_token · expires_at(KST, 저장한 만료) · seen_at_utc(받은 시각)
                   · by(받은 프로그램)
- `token.lock`  — 발급 잠금용 빈 파일
- `issue.log`   — tokenP 한 번에 한 줄(= 알림톡 장부). 토큰은 sha256 앞 8자리만 적는다.
- `token.fail`  — 직전 발급 시도가 실패로 끝난 표지(1분 제한 두 번 · 죽었다는 토큰을 다시 받음).
                   잠금을 기다리던 쪽과 그 뒤 잠깐(1분 제한 65초 · 같은 토큰 600초) 안에 오는
                   호출은 다시 묻지 않고 바로 실패한다(동시 호출이 알림톡·대기를 곱하지 않게).
"""
from __future__ import annotations

import fcntl
import hashlib
import http.client
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

KIS_BASE = "https://openapi.koreainvestment.com:9443"
# 사용 중 이 코드가 오면 토큰이 죽은 것이다.
# EGW00121 유효하지 않은 토큰, EGW00123 기간 만료(HTTP 500 으로 온다).
DEAD_CODES = frozenset({"EGW00121", "EGW00123"})
RATE_LIMIT_CODE = "EGW00133"      # 토큰 발급 1분당 1회 제한
RATE_LIMIT_WAIT = 65              # 1분 제한을 받으면 쉬는 초(기존 규칙 그대로)
REFRESH_BEFORE = 600              # 만료 10분 전부터는 쓰지 않고 새로 받는다
MIN_LIFE = 18 * 3600              # tokenP 는 6시간 안에 발급된 토큰을 준다 → 남은 수명 18h 이상
MAX_LIFE = 24 * 3600              # 그리고 24h 이하
CLOCK_SKEW = 300                  # KIS 와 우리 시계의 어긋남 허용 폭(갱신 여유 10분 안)
SAME_AS_DEAD_HOLD = 600           # KIS 가 죽었다던 토큰을 다시 준 뒤 그 토큰을 다시 묻지 않는 초
HTTP_TIMEOUT = 10
KST = timezone(timedelta(hours=9))
UTC = timezone.utc  # noqa: UP017 — Python 3.9 호환(datetime.UTC 는 3.11 부터)

# 시험이 가짜 시계로 바꿔 끼운다.
_now = time.time
_sleep = time.sleep


class TokenError(RuntimeError):
    """토큰을 얻지 못했다. 메시지에 토큰·앱키·시크릿을 넣지 않는다."""


class RateLimited(TokenError):
    """1분 제한(EGW00133)을 쉬고 한 번 더 받았는데도 제한이다."""


def get_token(app_key: str, app_secret: str, *, dead: str | None = None,
              base_url: str = KIS_BASE) -> str:
    """쓸 수 있는 접근 토큰을 돌려준다. 파일에 쓸 만한 토큰이 없을 때만 KIS 에 발급을 요청한다.

    `dead`: 방금 KIS 가 죽었다고 한(DEAD_CODES) 토큰. 파일의 토큰이 이것과 같으면 새로 받고,
    이미 다른 토큰으로 바뀌어 있으면 발급 없이 그것을 준다.
    """
    if not app_key or not app_secret:
        raise TokenError("KIS 앱키·시크릿이 비어 있다")
    d = _dir()
    path = os.path.join(d, "token.json")
    tok = _usable(_read(path), dead)         # 잠금 없이 먼저 본다(대부분 여기서 끝난다)
    if tok:
        return tok
    try:
        _ensure_dir(d)
        with _locked(d):                     # 한 번에 한 곳만 발급한다
            rec = _read(path)
            tok = _usable(rec, dead)         # 기다리는 동안 다른 곳이 바꿨으면 그것을 쓴다
            if tok:
                return tok
            _refuse_if_just_failed(d, dead)  # 앞사람이 방금 실패했으면 다시 묻지 않는다
            secrets = (app_key, app_secret)
            try:
                body = _issue(d, base_url, secrets)
            except RateLimited:
                _sleep(RATE_LIMIT_WAIT)
                rec = _read(path)
                tok = _usable(rec, dead)
                if tok:
                    return tok
                try:
                    body = _issue(d, base_url, secrets)  # 한 번만 더
                except RateLimited:
                    _mark_failed(d, "rate-limited", "")
                    raise
            return _store(d, path, rec, body, dead)
    except OSError as e:                     # 폴더·잠금·쓰기 실패도 호출부가 잡는 TokenError 로
        raise TokenError(f"KIS 토큰 폴더 오류: {type(e).__name__}: {e}") from None


def _dir() -> str:
    return os.environ.get("KIS_TOKEN_DIR") or os.path.join(os.path.expanduser("~"), ".kis")


def _ensure_dir(d: str) -> None:
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)                       # makedirs 의 mode 는 umask 를 타고 옛 폴더엔 안 먹는다


@contextmanager
def _locked(d: str):
    # 부를 때마다 새로 연다 — flock 은 열린 파일마다 걸리므로 같은 프로세스의 스레드끼리도 막힌다.
    fd = os.open(os.path.join(d, "token.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)                         # 닫으면 잠금도 풀린다(예외로 나가도 여기를 지난다)


def _read(path: str) -> dict | None:
    """token.json → {"token", "exp"(epoch)}. 없거나 깨졌거나 시간대가 없는 만료면 None."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        tok = data["access_token"]
        exp_at = datetime.fromisoformat(data["expires_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(tok, str) or not tok or exp_at.tzinfo is None:
        return None                          # 시간대 없는 만료는 서버(UTC)·맥(KST)에서 9시간 갈린다
    return {"token": tok, "exp": exp_at.timestamp()}


def _refuse_if_just_failed(d: str, dead: str | None) -> None:
    try:
        with open(os.path.join(d, "token.fail"), encoding="utf-8") as f:
            fail = json.load(f)
        age = _now() - float(fail["at"])
        why, tok8 = fail["why"], fail.get("tok", "")
    except (OSError, ValueError, KeyError, TypeError):
        return
    if why == "rate-limited" and 0 <= age < RATE_LIMIT_WAIT:
        raise RateLimited("KIS 토큰 발급 1분 제한(EGW00133) — 직전 시도가 방금 실패했다")
    if (why == "same-as-dead" and dead is not None and tok8 == _h8(dead)
            and 0 <= age < SAME_AS_DEAD_HOLD):
        raise TokenError(f"KIS 가 방금 이 토큰(sha {tok8})을 다시 줬다 — 다시 묻지 않는다")


def _mark_failed(d: str, why: str, tok8: str) -> None:
    try:
        _write_json(d, os.path.join(d, "token.fail"), {"at": _now(), "why": why, "tok": tok8})
    except OSError:
        pass                                 # 표지는 덤 — 못 써도 원래 예외를 그대로 올린다


def _usable(rec: dict | None, dead: str | None) -> str | None:
    if rec and rec["token"] != dead and _now() < rec["exp"] - REFRESH_BEFORE:
        return rec["token"]
    return None


def _issue(d: str, base_url: str, secrets: tuple) -> dict:
    """tokenP 한 번. 결과와 상관없이 issue.log 에 한 줄 남긴다."""
    req = urllib.request.Request(
        base_url.rstrip("/") + "/oauth2/tokenP",
        data=json.dumps({"grant_type": "client_credentials", "appkey": secrets[0],
                         "appsecret": secrets[1]}).encode("utf-8"),
        headers={"content-type": "application/json; charset=utf-8"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:      # 4xx·5xx 도 본문에 사유가 온다
        status = e.code
        try:
            raw = e.read()
        except (OSError, http.client.HTTPException):
            raw = b""
    except (OSError, http.client.HTTPException) as e:  # 연결·TLS·시간 초과·끊긴 응답
        why = _scrub(str(getattr(e, "reason", e)), secrets)[:120]
        _log(d, f"result=fail-net err={type(e).__name__}")
        raise TokenError(f"KIS 토큰 발급 네트워크 실패: {type(e).__name__}: {why}") from None
    try:
        body = json.loads(raw.decode("utf-8"))
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    code = str(body.get("error_code") or body.get("msg_cd") or "")
    desc = _scrub(str(body.get("error_description") or body.get("msg1") or ""), secrets)[:80]
    if code == RATE_LIMIT_CODE or "1분당 1회" in desc:
        _log(d, f"result=rate-limited status={status} code={code}")
        raise RateLimited(f"KIS 토큰 발급 1분 제한(EGW00133): status={status}")
    tok = body.get("access_token")
    if status >= 400 or not isinstance(tok, str) or not tok:
        _log(d, f"result=fail status={status} code={code}")
        raise TokenError(f"KIS 토큰 발급 실패: status={status} code={code} msg={desc}")
    return body


def _store(d: str, path: str, rec: dict | None, body: dict, dead: str | None) -> str:
    new = body["access_token"]
    h = _h8(new)
    kis_raw = str(body.get("access_token_token_expired", ""))[:40]
    if dead is not None and new == dead:
        # KIS 는 이 토큰이 살아 있다며 그대로 줬다 — 되풀이하면 알림톡만 는다. 파일은 그대로 둔다.
        _log(d, f"result=same-as-dead tok={h} kis_exp={kis_raw!r}")
        _mark_failed(d, "same-as-dead", h)
        raise TokenError(f"KIS 가 죽었다고 한 토큰(sha {h})을 다시 줬다 — 되풀이하지 않는다")
    now = _now()
    lo, hi = now + MIN_LIFE, now + MAX_LIFE
    kis_exp = _parse_kst(kis_raw)
    warn = ""
    if kis_exp is not None and lo - CLOCK_SKEW <= kis_exp <= hi + CLOCK_SKEW:
        exp = min(kis_exp, hi)
    else:
        # 범위 밖이면 6시간 규칙이 보장하는 하한(지금+18h)으로 적는다.
        # 위로는 KIS 값보다 길게 믿지 않고, 아래로 틀린 값(지난 시각 등)에
        # 호출마다 발급하지 않게 한다. 실제로 일찍 죽으면 dead= 가 메운다.
        exp = lo
        warn = " WARN=kis_exp_out_of_range(saved=now+18h)"
    same = rec is not None and rec["token"] == new
    if same and rec["exp"] - REFRESH_BEFORE > now:
        exp = min(exp, rec["exp"])
    _log(d, f"result={'same' if same else 'new'} tok={h} kis_exp={kis_raw!r} "
            f"saved_exp={_iso_kst(exp)}{warn}")    # 장부 먼저 — 쓰기가 실패해도 발급은 남는다
    _write_token(d, path, new, exp, now)
    return new


def _write_token(d: str, path: str, token: str, exp: float, now: float) -> None:
    _write_json(d, path, {
        "access_token": token,
        "expires_at": _iso_kst(exp),
        "seen_at_utc": datetime.fromtimestamp(now, UTC).isoformat(timespec="seconds"),
        "by": _who(),
    })


def _write_json(d: str, path: str, payload: dict) -> None:
    # mkstemp 는 0600 으로 만든다
    fd, tmp = tempfile.mkstemp(prefix=".token.", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)                # 읽는 쪽은 옛 판이나 새 판만 본다
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _log(d: str, fields: str) -> None:
    line = f"{_iso_kst(_now())} pid={os.getpid()} by={_who()} {fields}\n"
    try:
        fd = os.open(os.path.join(d, "issue.log"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, line.encode("utf-8"))
        finally:
            os.close(fd)
    except OSError as e:
        # 장부를 못 써도 받은 토큰은 돌려준다 — 여기서 실패하면 다음 호출이 또 발급해 알림톡이 는다.
        print(f"[kis_token] issue.log 기록 실패: {type(e).__name__}", file=sys.stderr)


def _parse_kst(s: str) -> float | None:
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST).timestamp()
    except ValueError:
        return None


def _iso_kst(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, KST).isoformat(timespec="seconds")


def _h8(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:8]


def _scrub(text: str, secrets: tuple) -> str:
    for s in secrets:
        if s:
            text = text.replace(s, "***")
    return text


def _who() -> str:
    argv0 = (getattr(sys, "argv", None) or ["?"])[0] or "?"
    if argv0.startswith("-") or argv0 == "?":
        return argv0
    try:
        return os.path.abspath(argv0)
    except OSError:                          # 실행 폴더가 지워졌으면 getcwd 가 실패한다
        return argv0
