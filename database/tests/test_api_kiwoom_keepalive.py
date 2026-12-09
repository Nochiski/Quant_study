"""`api.kiwoom` 은 콜마다 새 TCP 연결을 열지 않는다(연결 유지).

2026-12-04 부터 키움 앞단이 새 연결의 일부를 4.05초 뒤 응답 없이 닫아, 장 마감 수집(15:41~16:00)이 재시도에
시간을 잃고 16:00 마감에 잘렸다. 12-09 실측: 새 연결 방식 300콜 중 13회 끊김 · 연결 유지 방식 458콜 중 0회,
키움은 연결 하나에 100콜까지 받고 `Connection: close` 로 닫는다.

가짜 `requests.post` 로는 연결 수가 보이지 않으므로 진짜 소켓으로 로컬 HTTP/1.1 서버에 붙여 센다.
"""
from __future__ import annotations

import importlib
import sys
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

BODY = b'{"return_code": 0, "return_msg": "ok"}'


@dataclass
class Seen:
    """서버가 본 것 — 받아들인 TCP 연결 수와 요청 수."""
    connections: int = 0
    requests: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)


def _handler(seen: Seen, close_after: int | None) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"                       # 연결 유지를 받는 서버

        def setup(self) -> None:                            # 연결 하나에 한 번 불린다
            super().setup()
            self.served = 0
            with seen.lock:
                seen.connections += 1

        def do_POST(self) -> None:                          # http.server 가 정한 이름
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.served += 1
            with seen.lock:
                seen.requests += 1
            self.send_response(200)
            self.send_header("Content-Type", "application/json;charset=UTF-8")
            self.send_header("Content-Length", str(len(BODY)))
            if close_after is not None and self.served >= close_after:
                self.send_header("Connection", "close")     # 키움이 100콜째에 하는 일
            self.end_headers()
            self.wfile.write(BODY)

        def log_message(self, *_a: object) -> None:         # 테스트 출력에 접속 로그를 남기지 않는다
            return

    return Handler


@pytest.fixture
def kiwoom_server(tmp_path, monkeypatch) -> Iterator[object]:
    """진짜 `api` 모듈(가짜 .env · 토큰은 고정값)을 로컬 서버로 돌린다. `start(close_after)` → (api, Seen)."""
    env = tmp_path / ".env"
    env.write_text("KRX_API_KEY=krx\nKRX_ID=id\nKRX_PW=pw\nKIWOOM_APP_KEY=ak\nKIWOOM_SECRET_KEY=sk\n",
                   encoding="utf-8")
    monkeypatch.setenv("QL_ENV", str(env))
    monkeypatch.delitem(sys.modules, "api", raising=False)
    api = importlib.import_module("api")
    monkeypatch.setitem(sys.modules, "api", api)
    monkeypatch.setattr(api, "_kw_token", lambda force=False: "tok")   # 토큰 발급 콜 · 저장소 캐시를 건드리지 않는다
    monkeypatch.setattr(api.time, "sleep", lambda _s: None)
    servers: list[ThreadingHTTPServer] = []

    def start(close_after: int | None = None) -> tuple[object, Seen]:
        seen = Seen()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _handler(seen, close_after))
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        monkeypatch.setattr(api, "KW_BASE", f"http://127.0.0.1:{srv.server_address[1]}")
        return api, seen

    yield start
    for srv in servers:
        srv.shutdown()
        srv.server_close()


def _call(api: object, ticker: str) -> None:
    payload, _headers = api.kiwoom("ka10060", "/api/dostk/chart", {"stk_cd": ticker})
    assert payload["return_code"] == 0


def test_consecutive_calls_reuse_one_connection(kiwoom_server):
    api, seen = kiwoom_server()
    for ticker in ("005930", "000660", "035420"):
        _call(api, ticker)
    assert (seen.requests, seen.connections) == (3, 1)


def test_reconnects_after_server_closes_the_connection(kiwoom_server):
    """서버가 연결을 닫으면(키움은 100콜마다) 다음 콜은 새 연결로 그대로 받는다 — 콜을 잃지 않는다."""
    api, seen = kiwoom_server(close_after=2)
    for ticker in ("005930", "000660", "035420", "051910"):
        _call(api, ticker)
    assert (seen.requests, seen.connections) == (4, 2)


def test_each_thread_keeps_its_own_connection(kiwoom_server):
    """저녁 수집은 TR 두 개를 스레드 둘로 부른다 — 세션을 스레드끼리 나눠 쓰지 않는다."""
    api, seen = kiwoom_server()
    errors: list[BaseException] = []

    def work() -> None:
        try:
            _call(api, "005930")
            _call(api, "000660")
        except BaseException as e:  # noqa: BLE001  # reason: 스레드 안 실패를 본 스레드의 단언으로 옮긴다
            errors.append(e)

    for _ in range(2):
        t = threading.Thread(target=work)
        t.start()
        t.join()
    assert errors == []
    assert (seen.requests, seen.connections) == (4, 2)
