"""api._kis_token — quant-ledger 가 서버 공용 토큰(shared_kis.kis_token)을 쓰는지 가짜 KIS 로 본다(계획 2026-12-08 §7 T8).

호출부 약속(kis_daily · calendar_refresh · 동결 backfill_kis): 만료 응답(EGW00121·EGW00123)이면 `api._kis_tok = None` 으로
비우고 다시 부른다. 새 `_kis_token` 은 비운 토큰을 `dead=` 로 알려, 다른 프로그램이 이미 새 토큰을 받아 뒀으면 발급하지 않는다.
가짜 KIS · 가짜 시계는 test_kis_token 의 것을 쓴다. 실 KIS 는 부르지 않는다.
"""
from __future__ import annotations

import importlib
import sys
from types import SimpleNamespace

import pytest
import test_kis_token as t

H = t.H
_FAKE_ENV = (f"KRX_API_KEY=krx\nKRX_ID=id\nKRX_PW=pw\n"
             f"KIS_APP_KEY={t.KEY}\nKIS_APP_SECRET={t.SECRET}\n")
_CREDIT_URL = "/uapi/domestic-stock/v1/quotations/daily-credit-balance"


@pytest.fixture
def ql(tmp_path, monkeypatch):
    """quant-ledger `api` — 가짜 .env · 가짜 KIS · 임시 공용 토큰 폴더.

    `calendar_refresh`·`kis_daily` 가 지연 import 하는 `backfill_kis`·`backfill_dart` 는 끝나면 import 전 상태로
    되돌린다(test_calendar_refresh 의 api_mod 와 같은 이유 — 남기면 뒤 테스트의 SPEC 이 어긋난다).
    """
    before = {m: sys.modules.get(m) for m in ("backfill_kis", "backfill_dart")}
    clock = t.Clock(t.T0)
    tdir = t.use_token_dir(tmp_path / "kis", monkeypatch, clock)
    env = tmp_path / "fake.env"
    env.write_text(_FAKE_ENV, encoding="utf-8")
    monkeypatch.setenv("QL_ENV", str(env))
    api = importlib.import_module("api")
    old_cache = tmp_path / "old_kis_token.json"
    with t.running_fake(clock) as fake:
        monkeypatch.setitem(api._K, "KIS_APP_KEY", t.KEY)
        monkeypatch.setitem(api._K, "KIS_APP_SECRET", t.SECRET)
        monkeypatch.setattr(api, "KIS_BASE", fake.base)
        monkeypatch.setattr(api, "_kis_tok", None)
        monkeypatch.setattr(api, "_kis_last", None, raising=False)   # 옛 api(G1 재현)에는 없는 이름
        monkeypatch.setattr(api, "_KIS_CACHE", str(old_cache))
        monkeypatch.setattr(api.time, "sleep", lambda _s: None)       # 콜 간격·재시도 대기 제거
        yield SimpleNamespace(api=api, fake=fake, tdir=tdir, clock=clock, old_cache=old_cache)
    for name, mod in before.items():
        if mod is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = mod


def test_t8_first_call_uses_shared_file_without_issuing(ql):
    """공용 파일에 다른 프로그램이 받아 둔 토큰이 살아 있으면 quant-ledger 는 발급하지 않고 그것을 쓴다."""
    ql.fake.seed("shared-A", t.T0 - 2 * H)
    t.write_file(ql.tdir, "shared-A", t.T0 + 22 * H)
    assert ql.api._kis_token() == "shared-A"
    assert ql.fake.token_calls == 0
    assert not ql.old_cache.exists()                       # 옛 캐시 파일은 쓰지 않는다


def test_t8_caller_drop_takes_token_renewed_elsewhere(ql):
    """kis_daily.call — 쥐고 있던 토큰이 죽고(500+EGW00123) 다른 프로그램이 이미 새로 받아 뒀으면 발급 0."""
    from daily import kis_daily

    ql.fake.seed("ql-X", t.T0 - 10 * H)
    t.write_file(ql.tdir, "ql-X", t.T0 + 14 * H)
    assert ql.api._kis_token() == "ql-X"                   # 이 프로세스가 X 를 쥔다
    ql.fake.revoked.add("ql-X")                           # KIS 가 X 를 먼저 폐기
    ql.fake.seed("other-Y", t.T0 - 1 * H)                 # 다른 프로그램이 새로 받아 파일에 적음
    t.write_file(ql.tdir, "other-Y", t.T0 + 23 * H)

    out = kis_daily.call(_CREDIT_URL, "FHPST04760000", {"FID_INPUT_ISCD": "005930"}, "output", "t8")
    assert out.verdict == "ok" and out.n_calls == 2
    assert ql.fake.token_calls == 0
    assert ql.api._kis_tok == "other-Y"


def test_t8_caller_drop_issues_once_when_file_holds_the_dead_token(ql):
    """kis_daily.call — 공용 파일도 죽은 토큰이면 tokenP 1번으로 새로 받고 1회 재시도로 끝난다."""
    from daily import kis_daily

    ql.fake.seed("ql-X", t.T0 - 25 * H)                   # KIS 기준 이미 만료(파일은 모름)
    t.write_file(ql.tdir, "ql-X", t.T0 + 1 * H)
    out = kis_daily.call(_CREDIT_URL, "FHPST04760000", {"FID_INPUT_ISCD": "005930"}, "output", "t8")
    assert out.verdict == "ok" and out.n_calls == 2
    assert ql.fake.token_calls == 1
    assert t.saved(ql.tdir)["access_token"] == ql.api._kis_tok != "ql-X"


def test_t8_calendar_refresh_drop_takes_token_renewed_elsewhere(ql, monkeypatch):
    """calendar_refresh.fetch_page — 같은 약속. 다른 곳이 바꿔 둔 토큰으로 1회 재시도, 발급 0."""
    from daily import calendar_refresh as cr

    plain = ql.fake.quote

    def holiday_page(token: str):
        status, body = plain(token)
        if body.get("rt_cd") == "0":
            body = {"rt_cd": "0", "msg_cd": "MCA00000", "output": [{"bass_dt": "20261209", "opnd_yn": "Y"}]}
        return status, body

    monkeypatch.setattr(ql.fake, "quote", holiday_page)
    ql.fake.seed("ql-X", t.T0 - 10 * H)
    t.write_file(ql.tdir, "ql-X", t.T0 + 14 * H)
    assert ql.api._kis_token() == "ql-X"
    ql.fake.revoked.add("ql-X")
    ql.fake.seed("other-Y", t.T0 - 1 * H)
    t.write_file(ql.tdir, "other-Y", t.T0 + 23 * H)

    page = cr.fetch_page("20261209")
    assert page.status is cr.PageStatus.OK and page.n_calls == 2
    assert ql.fake.token_calls == 0


@pytest.mark.parametrize(("case", "no_answer"), [
    ("timeout", True), ("truncated", True), ("rejected", False), ("rate_limited", False), ("folder", False)])
def test_t8_calendar_refresh_tells_token_network_failure_from_other_token_errors(ql, monkeypatch, case, no_answer):
    """N-131 - 토큰 모듈은 까닭을 TokenError 하나로 올린다. 답을 받지 못한 것만 다시 시도할 실패로 가른다."""
    from daily import calendar_refresh as cr

    def boom(*_a, **_k):
        raise (TimeoutError("timed out") if case == "timeout" else PermissionError("denied"))

    if case == "timeout":
        monkeypatch.setattr(t.kis_token.urllib.request, "urlopen", boom)
    elif case == "truncated":
        ql.fake.truncate = True
    elif case == "rejected":
        monkeypatch.setattr(ql.fake, "token_p", lambda: (403, {"error_code": "EGW00002"}))
    elif case == "rate_limited":
        monkeypatch.setattr(t.kis_token, "_sleep", lambda _s: None)
        ql.fake.rate_limit_next = 2
    else:
        monkeypatch.setattr(t.kis_token, "_ensure_dir", boom)
    page = cr.fetch_page("20261209")
    assert page.status is cr.PageStatus.CALL_FAILED and "KIS 토큰" in page.detail
    assert page.no_answer is no_answer


def test_t8_token_error_has_no_secrets(ql, monkeypatch):
    """발급 실패 메시지에 응답 전문·앱키·시크릿이 실리지 않는다(DEFECT-A12 — 옛 api 시험을 옮김)."""
    def echo_fail():
        return 403, {"error_code": "EGW00002", "error_description": f"bad {t.KEY} {t.SECRET}",
                     "access_token_secret": "s3cret"}

    monkeypatch.setattr(ql.fake, "token_p", echo_fail)
    with pytest.raises(RuntimeError) as ei:
        ql.api._kis_token()
    msg = str(ei.value)
    assert t.KEY not in msg and t.SECRET not in msg and "s3cret" not in msg
    assert ql.api._kis_tok is None


def test_t8_reissue_returning_the_dead_token_stops_the_run(ql):
    """kis_daily.call — 재발급이 죽은 토큰을 그대로 다시 주면(6시간 안 재요청) 재시도를 다 쓴 뒤
    `retry` 가 아니라 verdict='token' 으로 올려 실행을 멈춘다(독립 검토 G5 #2). 발급은 그 1번뿐이다
    (재시도는 공용 모듈의 같은 토큰 600초 표지에 막혀 KIS 에 다시 묻지 않는다)."""
    from daily import kis_daily

    ql.fake.seed("ql-X", t.T0 - 1 * H)                    # 1시간 전 발급 — tokenP 는 6시간 안이라 X 를 다시 준다
    ql.fake.revoked.add("ql-X")                           # 그런데 시세 조회는 X 를 죽었다고 한다(EGW00123)
    t.write_file(ql.tdir, "ql-X", t.T0 + 23 * H)
    out = kis_daily.call(_CREDIT_URL, "FHPST04760000", {"FID_INPUT_ISCD": "005930"}, "output", "t8")
    assert (out.verdict, out.code) == ("token", "TokenError")
    assert ql.fake.token_calls == 1


def test_t8_one_transient_issue_failure_is_retried(ql, monkeypatch):
    """kis_daily.call — 발급이 한 번 일시 실패(503)해도 전처럼 재시도로 받아 이어 간다(독립 검토 G5 2차 #1).

    토큰 실패로 멈추는 것은 재시도를 다 써도 토큰을 못 받을 때뿐이다.
    """
    from daily import kis_daily

    plain = ql.fake.token_p
    tries = {"n": 0}

    def flaky():
        tries["n"] += 1
        if tries["n"] == 1:
            return 503, {"error_code": "EGW00500", "error_description": "일시 오류"}
        return plain()

    monkeypatch.setattr(ql.fake, "token_p", flaky)        # 공용 파일 비어 있음 → 발급 필요
    out = kis_daily.call(_CREDIT_URL, "FHPST04760000", {"FID_INPUT_ISCD": "005930"}, "output", "t8")
    assert out.verdict == "ok" and tries["n"] == 2
