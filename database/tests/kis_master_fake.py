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


# 앞에서부터 몇 종목이 그 칸에 해당하는가(기본값) — 지수 정원과 같은 수다
MEMBERS = {"kospi": {"k200": 200, "k100": 100, "k50": 50, "krx300": 206, "krx100": 93, "credit": 400, "lend": 170},
           "kosdaq": {"kq150": 150, "krx300": 94, "krx100": 7, "credit": 300, "lend": 100}}


def lines(market: str, n: int = 1000, **members: int) -> list[bytes]:
    """`n` 종목. 칸마다 앞의 몇 종목이 해당하는지는 `members` 로 바꾼다."""
    counts = MEMBERS[market] | members
    return [line(market, f"{i:06d}", **{c: "3" if c == "k200" else "Y" for c, k in counts.items() if i < k})
            for i in range(n)]


def pack(market: str, rows: Iterable[bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo(f"{market}_code.mst", (2026, 12, 28, 7, 35, 0)), b"".join(r + b"\n" for r in rows))
    return buf.getvalue()
