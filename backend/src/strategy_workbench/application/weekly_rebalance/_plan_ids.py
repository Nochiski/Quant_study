"""주문안 ID 형식(S07)의 정본. 정기 주문안은 `weekly-<신호일>`, 보충 주문안은
`weekly-<신호일>.r<n>`이다.

실행기는 `<주문안 ID>-`로 시작하는 주문을 그 주문안의 것으로 본다. 그래서 보충의 구분자는 `-`가
아니라 `.`다 — `-r1`이면 앞 주문안의 추적이 보충 주문을 제 것으로 보고 취소한다(2026-12-07 PR 직전
리뷰에서 재현). 이름순이 곧 만든 순서여야 장 마감 기록이 가장 최근 주문안을 고르므로 보충은
`.r9`까지다.
"""

from __future__ import annotations

import re
from datetime import date

MAX_REFILLS = 9
_REFILL = re.compile(r"weekly-\d{4}-\d{2}-\d{2}\.r[1-9]")
# 주문(의도) ID 앞머리의 주문안 ID. 의도 ID 는 `<주문안 ID>-<종목>-<방향>[-c<n>]`이다
INTENT_PLAN = re.compile(r"^(weekly-\d{4}-\d{2}-\d{2}(?:\.r[1-9])?)-")


def plan_id_for(signal_date: date) -> str:
    return f"weekly-{signal_date.isoformat()}"


def refill_id(plan_id: str, number: int) -> str:
    return f"{plan_id}.r{number}"


def refill_ids(plan_id: str, existing: tuple[str, ...]) -> list[str]:
    """그 주문안의 보충 주문안 ID(`.r1`부터), 만든 순서대로."""
    taken = set(existing)
    ids = (refill_id(plan_id, n) for n in range(1, MAX_REFILLS + 1))
    return [refill for refill in ids if refill in taken]


def is_refill(plan_id: str) -> bool:
    return _REFILL.fullmatch(plan_id) is not None
