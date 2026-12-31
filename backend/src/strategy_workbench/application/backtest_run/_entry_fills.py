"""보유 유지 모드의 진입 주문이 실제로 얼마나 체결됐는지 실행 기록과 대조한다.

실행 계획은 실행 전에 만들어 체결 수량을 모른다. 진입 주문은 한 번만 나가고 엔진은 현금이나 참여율
한도에 걸린 매수를 줄여 체결하므로(0주일 수도 있다) 부족분은 그 종목을 팔 때까지 남는다. 장부와
계좌가 갈린 이 사실을 실행 결과의 경고로 싣는다. 문장의 owner 는 이 모듈이고 코드는
`PortfolioWarningCode` 가 소유한다.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from strategy_workbench.domain.backtest.facade.runs import (
    BacktestRunResult,
    DataWarning,
    RawArtifactBundle,
)
from strategy_workbench.domain.portfolio.facade.construction import (
    ExclusionReason,
    PortfolioWarningCode,
    TargetFrame,
    TargetTape,
)

_EXAMPLE_LIMIT = 5


def with_entry_fill_warnings(result: BacktestRunResult, tape: TargetTape) -> BacktestRunResult:
    """실행 결과의 매니페스트에 진입 체결 경고를 더한다. 낼 경고가 없으면 결과를 그대로 돌려준다."""
    warnings = entry_fill_warnings(tape, result.artifacts)
    if not warnings:
        return result
    return replace(
        result,
        manifest=replace(result.manifest, warnings=(*result.manifest.warnings, *warnings)),
    )


def entry_fill_warnings(tape: TargetTape, artifacts: RawArtifactBundle) -> tuple[DataWarning, ...]:
    """진입 변경분(비중 > 0)마다 그 신호일의 매수 주문 · 체결과 계좌 보유를 대조한다.

    - 덜 체결된 진입: 매수 주문이 있고 체결 합이 0 보다 크지만 주문 수량보다 적다.
    - 한 주도 체결되지 않은 진입: 매수 주문이 있었는데 체결 합이 0 이거나, 주문이 없고 체결 세션
      끝의 계좌 보유도 0 이다. 주문 없이 계좌에 잔량이 있는 진입은 세지 않는다 — 잔량 정리 중 다시
      든 종목의 잔량이 목표보다 많아 매수 대신 매도가 나간 경우다. 장부가 스스로 되돌린 진입(다음
      프레임의 사유 `exit_unconfirmed_entry`)도 부족분이 남지 않으므로 세지 않는다. 마지막 프레임의
      진입은 장부가 되돌렸는지 볼 다음 프레임이 없어 판정하지 않는다.

    변경분이 없는 tape(청산 규칙 구역이 없는 전략)에는 경고가 없다.
    """
    frames = tape.frames
    entries = [
        (index, change.security_id)
        for index, frame in enumerate(frames)
        for change in frame.changes or ()
        if change.weight > 0
    ]
    if not entries:
        return ()
    buy_orders = {
        (order.session, order.security_id): order
        for order in artifacts.orders
        if order.side == "buy"
    }
    filled: dict[str, Decimal] = {}
    for fill in artifacts.fills:
        filled[fill.order_id] = filled.get(fill.order_id, Decimal(0)) + Decimal(fill.quantity)
    held = {
        (position.session, position.security_id): Decimal(position.quantity)
        for position in artifacts.positions
    }
    partially_filled: list[str] = []
    unfilled: list[str] = []
    for index, security_id in entries:
        frame = frames[index]
        where = f"{security_id}@{frame.execution_on.isoformat()}"
        order = buy_orders.get((frame.signal_as_of, security_id))
        quantity = Decimal(0) if order is None else filled.get(order.order_id, Decimal(0))
        if quantity > 0:
            if order is not None and quantity < Decimal(order.quantity):
                partially_filled.append(f"{where} filled={quantity}/{order.quantity}")
            continue
        if index + 1 == len(frames) or _reverted_by_the_book(frames[index + 1], security_id):
            continue
        in_account = held.get((frame.execution_on, security_id), Decimal(0))
        if order is None and in_account != 0:
            continue
        unfilled.append(f"{where} held={in_account}")
    warnings: list[DataWarning] = []
    if partially_filled:
        warnings.append(
            DataWarning(
                code=PortfolioWarningCode.ENTRY_PARTIALLY_FILLED.value,
                message=(
                    "보유 유지 모드의 진입 주문 가운데 주문 수량보다 덜 체결된 것이 있다(현금 "
                    "부족 · 참여율 한도). 진입 주문은 한 번만 나가므로 부족분은 그 종목을 팔 "
                    f"때까지 채워지지 않는다 — entries={len(entries)} "
                    f"partially_filled={len(partially_filled)} "
                    f"examples=[{', '.join(partially_filled[:_EXAMPLE_LIMIT])}]"
                ),
            )
        )
    if unfilled:
        warnings.append(
            DataWarning(
                code=PortfolioWarningCode.ENTRY_UNFILLED.value,
                message=(
                    "보유 유지 모드의 진입 주문 가운데 한 주도 체결되지 않은 것이 있다. 실행 "
                    "계획은 이 종목을 진입 비중만큼 든 것으로 보지만 계좌에는 그 주문으로 산 "
                    "수량이 없어(held 는 체결 세션 끝의 계좌 보유 — 0 이거나 앞서 남은 잔량이다), "
                    "청산 규칙에 걸릴 때까지 부족한 채로 자리를 차지한다 — "
                    f"entries={len(entries)} unfilled={len(unfilled)} "
                    f"examples=[{', '.join(unfilled[:_EXAMPLE_LIMIT])}]"
                ),
            )
        )
    return tuple(warnings)


def _reverted_by_the_book(next_frame: TargetFrame, security_id: str) -> bool:
    """장부가 그 진입을 스스로 되돌렸는가(다음 프레임의 사유 `exit_unconfirmed_entry`)."""
    return any(
        candidate.security_id == security_id
        and ExclusionReason.EXIT_UNCONFIRMED_ENTRY in candidate.exclusion_reasons
        for candidate in next_frame.candidates
    )
