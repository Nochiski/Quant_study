"""보유 유지 모드의 진입 주문이 실제로 얼마나 체결됐는지 실행 기록과 대조한다.

실행 계획은 실행 전에 만들어 체결 수량을 모른다. 진입 주문은 한 번만 나가고 엔진은 현금이나 참여율
한도에 걸린 매수를 줄여 체결하므로(0주일 수도 있다) 부족분은 그 종목을 팔 때까지 남는다. 장부와
계좌가 갈린 이 사실을 실행 결과의 경고로 싣는다. 경고 코드와 문장의 owner 는 이 모듈이다.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from strategy_workbench.domain.backtest.facade.runs import (
    BacktestRunResult,
    DataWarning,
    RawArtifactBundle,
)
from strategy_workbench.domain.portfolio.facade.construction import TargetTape

ENTRY_PARTIALLY_FILLED = "portfolio.entry_partially_filled"
ENTRY_UNFILLED = "portfolio.entry_unfilled"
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
    """진입 변경분(비중 > 0)마다 장부와 계좌 · 주문 기록을 대조한다.

    - 한 주도 체결되지 않은 진입: 장부는 다음 프레임에도 그 종목을 들고 있는데 체결 세션 끝의 계좌
      보유 수량이 0 이다. 매수 주문이 있었는지는 보지 않는다 — 잔량 정리 중 다시 든 종목은 계좌에
      잔량이 남아 매수 대신 매도가 나갈 수 있다. 장부가 스스로 되돌린 진입(체결 세션에 거래가
      없었다)은 부족분이 남지 않으므로 세지 않는다. 마지막 프레임의 진입은 다음 프레임이 없어
      판정하지 않는다.
    - 덜 체결된 진입: 그 신호일의 매수 주문이 있고 체결 합이 0 보다 크지만 주문 수량보다 적다.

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
        (position.session, position.security_id)
        for position in artifacts.positions
        if Decimal(position.quantity) != 0
    }
    partially_filled: list[str] = []
    unfilled: list[str] = []
    for index, security_id in entries:
        frame = frames[index]
        where = f"{security_id}@{frame.execution_on.isoformat()}"
        kept_by_the_book = index + 1 < len(frames) and any(
            target.security_id == security_id for target in frames[index + 1].targets
        )
        if kept_by_the_book and (frame.execution_on, security_id) not in held:
            unfilled.append(where)
            continue
        order = buy_orders.get((frame.signal_as_of, security_id))
        if order is None:
            continue
        quantity = filled.get(order.order_id, Decimal(0))
        if 0 < quantity < Decimal(order.quantity):
            partially_filled.append(f"{where} filled={quantity}/{order.quantity}")
    warnings: list[DataWarning] = []
    if partially_filled:
        warnings.append(
            DataWarning(
                code=ENTRY_PARTIALLY_FILLED,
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
                code=ENTRY_UNFILLED,
                message=(
                    "보유 유지 모드의 진입 주문 가운데 한 주도 체결되지 않은 것이 있다. 실행 "
                    "계획은 이 종목을 보유로 보지만 계좌에는 없어, 청산 규칙에 걸릴 때까지 자리를 "
                    f"차지한다 — entries={len(entries)} unfilled={len(unfilled)} "
                    f"examples=[{', '.join(unfilled[:_EXAMPLE_LIMIT])}]"
                ),
            )
        )
    return tuple(warnings)
