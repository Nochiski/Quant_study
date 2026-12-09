"""원천 셋(ECOS · KRX 파생 · KIS 해외)이 함께 쓰는 실행 집계 · 대상 고르기 · 조회 구간(N-78)."""
from __future__ import annotations

import datetime as dt
import fnmatch
from collections.abc import Sequence
from dataclasses import dataclass

from macro.store import KST

LIVE_DAYS = 15                           # 실시간 실행이 매번 다시 받는 구간(달력일) — 이 안의 끊긴 날은 다음 실행이 메운다


@dataclass
class Tally:
    """원천 하나의 실행 집계. `failed` 나 `stopped` 가 있으면 그 실행은 깨끗하지 않다(종료코드 5)."""

    source: str
    ok: int = 0                          # 받은 수집 단위(계열 · 날짜)
    failed: int = 0
    pending: int = 0                     # 아직 공표 전(KRX) — 실패가 아니다
    skipped: int = 0                     # 멈춘 뒤 부르지 않은 단위
    n_new: int = 0                       # 새 판본으로 들어간 행
    n_calls: int = 0
    stopped: str = ""                    # 중간에 멈춘 이유(하루 예산 · 키 · 토큰 · 연속 실패)

    @property
    def clean(self) -> bool:
        return not (self.failed or self.stopped)

    def line(self) -> str:
        return (f"{self.source} ok={self.ok} failed={self.failed} pending={self.pending} skipped={self.skipped} "
                f"new={self.n_new} calls={self.n_calls}" + (f" stopped={self.stopped}" if self.stopped else ""))


def wanted(series: str, only: Sequence[str]) -> bool:
    """`--only` 무늬(쉼표로 여럿, `fnmatch`)에 맞는 계열인가. 무늬가 없으면 전부."""
    return not only or any(fnmatch.fnmatchcase(series, pat) for pat in only)


def window(now: dt.datetime, frm: str | None, to: str | None, *, backfill: bool,
           backfill_from: str) -> tuple[str, str]:
    """조회 구간 (d1, d2) — YYYYMMDD, 날짜는 KST. 끝은 `to`(없으면 오늘), 시작은 실시간이면 끝에서 `LIVE_DAYS` 일 앞,
    백필이면 `backfill_from` 이다."""
    d2 = to or now.astimezone(KST).strftime("%Y%m%d")
    end = dt.datetime.strptime(d2, "%Y%m%d").date()  # noqa: DTZ007  # reason: 날짜만 쓴다
    d1 = frm or (backfill_from if backfill else (end - dt.timedelta(days=LIVE_DAYS)).strftime("%Y%m%d"))
    if d1 > d2:
        raise ValueError(f"조회 구간이 뒤집혔다: from={d1} to={d2}")
    return d1, d2
