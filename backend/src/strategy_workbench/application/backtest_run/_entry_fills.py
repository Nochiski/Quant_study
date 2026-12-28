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
    """진입 변경분(비중 > 0)마다 그 신호일의 매수 주문과 체결 수량을 대조한다.

    주문 수량보다 덜 체결된 진입과 한 주도 체결되지 않은 진입을 따로 센다. 엔진이 주문을 만들지
    않은 진입(신호일에 가격이 없던 종목)도 한 주도 체결되지 않은 것이다. 변경분이 없는 tape
    (청산 규칙 구역이 없는 전략)에는 경고가 없다.
    """
    entries = [
        (frame.signal_as_of, frame.execution_on, change.security_id)
        for frame in tape.frames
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
    partially_filled: list[str] = []
    unfilled: list[str] = []
    for signal_as_of, execution_on, security_id in entries:
        order = buy_orders.get((signal_as_of, security_id))
        quantity = Decimal(0) if order is None else filled.get(order.order_id, Decimal(0))
        where = f"{security_id}@{execution_on.isoformat()}"
        if order is None or quantity == 0:
            unfilled.append(where)
        elif quantity < Decimal(order.quantity):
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
