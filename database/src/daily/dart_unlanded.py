"""목록에는 있는데 표에 없는 DART 공시를 센다(N-117). 08:10 원장 건전성(`daily.ledger_health`)이 매일 부른다.

들어왔는지 판정은 `daily.dart_daily.unlanded()` 한 곳이 정하고(다시 묻는 범위는 그 위의 `landing_recall()`),
여기서는 그 결과를 처음 본 시각으로 나눠 센다 - 런이 아직 다시 묻는 중(`LANDING_DAYS` 안)과 그 창이 닫혔는데도 없는 '끝내 못 받음'.
읽기만 한다.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import dataclass

from daily.dart_daily import LANDING_DAYS, unlanded

LOOKBACK_DAYS = 30         # '끝내 못 받음' 을 세는 기간 - 창이 닫힌 뒤 이 날수까지
# 하루에 새로 '끝내 못 받음' 이 되는 공시가 이보다 많으면 warn(여러 날을 함께 세면 날수만큼 곱한다). 9-01 ~ 11-12(11-13 빠짐 전) 상장사 공시 가운데
# 지금도 표에 없는 것은 접수일 하루에 많아야 5건이었다(DART 가 목록에만 두고 상세로 주지 않는 것)
GIVEUP_WARN = 5
SAMPLE_MAX = 10
_FMT = "%Y-%m-%dT%H:%M:%S"


@dataclass(frozen=True)
class UnlandedCount:
    retrying: int              # 처음 본 지 LANDING_DAYS 안 - 런이 다시 묻는 중
    given_up_new: int          # 창이 이 시각 앞 `days` 일 사이에 닫혔는데 없음 - 지난 판정 뒤 새로 '끝내 못 받음'
    given_up: int              # 창이 닫힌 지 LOOKBACK_DAYS 안인데 없음
    sample: tuple[str, ...]    # 새로 '끝내 못 받음' 이 된 접수번호 표본
    days: int = 1              # given_up_new 를 센 날수

    @property
    def ok(self) -> bool:
        return self.given_up_new <= GIVEUP_WARN * self.days

    def value(self) -> dict[str, object]:
        return {"retrying": self.retrying, "given_up_new": self.given_up_new, "days": self.days,
                "given_up_30d": self.given_up, "sample": list(self.sample)}


EXPECTED = f"지난 판정 뒤 새로 '끝내 못 받음'(처음 본 지 {LANDING_DAYS}일 지나도 표에 없음) <= 하루 {GIVEUP_WARN}건 x 날수"


def count(con: sqlite3.Connection, now_utc: str, days: int = 1) -> UnlandedCount:
    """`now_utc`(UTC, `%Y-%m-%dT%H:%M:%S`) 기준으로 센다. 원장 건전성은 그날 KST 자정을 넘긴다.

    `days` 는 지난 판정 뒤 지난 날수다 - 건전성은 확정판이 이미 있는 날(평소 일 · 월)에 돌지 않으므로
    그 사이에 창이 닫힌 것을 함께 센다(원장 건전성은 D 와 직전 거래일 사이 날수를 넘긴다)."""
    now = dt.datetime.strptime(now_utc, _FMT)

    def ago(days: int) -> str:
        return (now - dt.timedelta(days=days)).strftime(_FMT)

    days = max(days, 1)
    window, new_from = ago(LANDING_DAYS), ago(LANDING_DAYS + days)
    pending = [f for f in unlanded(con, ago(LANDING_DAYS + LOOKBACK_DAYS)) if f.first_seen < now_utc]
    new = sorted(f.rcept_no for f in pending if new_from <= f.first_seen < window)
    return UnlandedCount(retrying=sum(1 for f in pending if f.first_seen >= window),
                         given_up_new=len(new),
                         given_up=sum(1 for f in pending if f.first_seen < window),
                         sample=tuple(new[:SAMPLE_MAX]), days=days)
