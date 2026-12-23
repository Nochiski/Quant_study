"""한국투자 종목 마스터 파일 대역 — 값은 전부 지어낸 것이고, 칸 자리는 공식 예제의 너비를 손으로 더한 숫자다."""
from __future__ import annotations

import io
import zipfile
from collections.abc import Iterable

TAIL = {"kospi": 227, "kosdaq": 221}
# 칸 이름 → (뒤쪽 고정폭 안의 시작 자리, 너비)
AT = {"kospi": {"group": (0, 2), "k200": (18, 1), "k100": (19, 1), "k50": (20, 1), "krx100": (24, 1), "margin": (74, 3),
                "credit": (77, 1), "days": (78, 3), "krx300": (161, 1), "lend": (226, 1)},
      "kosdaq": {"group": (0, 2), "krx100": (19, 1), "kq150": (35, 1), "margin": (69, 3), "credit": (72, 1),
                 "days": (73, 3), "krx300": (156, 1), "lend": (220, 1)}}
BASE = {"group": "ST", "k200": "0", "k100": "N", "k50": "N", "krx100": "N", "kq150": "N", "krx300": "N",
        "margin": "100", "credit": "N", "days": "000", "lend": "N"}


def line(market: str, code: str, **cells: str) -> bytes:
    tail = bytearray(b" " * TAIL[market])
    for name, (at, width) in AT[market].items():
        tail[at:at + width] = (BASE | cells)[name].ljust(width).encode()
    return code.ljust(9).encode() + b"KR0000000000" + "가짜회사".encode("cp949").ljust(40) + bytes(tail)


def lines(market: str, n: int = 1000, members: int | None = None, **cells: str) -> list[bytes]:
    """앞의 `members` 종목(기본: 코스피 200 · 코스닥 150)만 대표 지수에 든 `n` 종목."""
    members = {"kospi": 200, "kosdaq": 150}[market] if members is None else members
    flag = {"kospi": {"k200": "3"}, "kosdaq": {"kq150": "Y"}}[market]
    return [line(market, f"{i:06d}", **(cells | (flag if i < members else {}))) for i in range(n)]


def pack(market: str, rows: Iterable[bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo(f"{market}_code.mst", (2026, 12, 28, 7, 35, 0)), b"".join(r + b"\n" for r in rows))
    return buf.getvalue()
