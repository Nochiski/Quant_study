"""상장이 끝난 보유를 언제 어떤 값으로 정산하는지 정한다(N-108). 정산 실행은 엔진이 한다."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from ._models import DataWarning, RawArtifactBundle, RawFill, WarningSeverity

# 마지막 거래일부터 상장 마지막 날까지 이보다 많은 거래일 동안 거래가 없었으면 0원으로 정산한다.
# 정리매매 없이 1년 넘게 정지된 채 폐지된 종목은 마지막 종가로 팔 수 있었다고 볼 수 없다.
WORTHLESS_AFTER_HALTED_SESSIONS = 250


@dataclass(frozen=True)
class DelistingSettlement:
    security_id: str
    session: date  # 정산 세션 = 상장 마지막 날의 다음 거래일
    halted_sessions: int  # 마지막 거래일 뒤 상장 마지막 날까지 거래가 없던 거래일 수

    @property
    def worthless(self) -> bool:
        return self.halted_sessions > WORTHLESS_AFTER_HALTED_SESSIONS


def delisting_settlements(
    sessions: Sequence[date],
    last_traded: Mapping[str, date],
    delisted: Iterable[tuple[str, date]],
) -> tuple[DelistingSettlement, ...]:
    """폐지 기록 `(종목, 상장 마지막 날)`마다 정산 세션을 정한다.

    `sessions`는 실행의 거래일 달력이다. 상장 마지막 날 뒤에 거래일이 없거나 실행 안에서 거래된 적이
    없는 종목은 뺀다.
    """
    settlements: list[DelistingSettlement] = []
    for security_id, last_listed in delisted:
        settled_at = bisect_right(sessions, last_listed)
        traded = last_traded.get(security_id)
        if settled_at == len(sessions) or traded is None:
            continue
        settlements.append(
            DelistingSettlement(
                security_id=security_id,
                session=sessions[settled_at],
                halted_sessions=settled_at - 1 - bisect_left(sessions, traded),
            )
        )
    return tuple(settlements)


def delisting_warnings(
    settlements: Iterable[DelistingSettlement], fills: Iterable[RawFill]
) -> tuple[DataWarning, ...]:
    """실제로 보유를 정산한 종목과 금액, 0원으로 친 종목과 까닭을 알린다."""
    settled = [fill for fill in fills if fill.delisting]
    if not settled:
        return ()
    sold = [fill for fill in settled if fill.side == "sell"]
    bought_back = [fill for fill in settled if fill.side == "buy"]
    warnings = [
        DataWarning(
            code="delisting.settled",
            message=(
                "보유 중 상장폐지된 종목을 상장 마지막 날의 다음 거래일에 정산했습니다. 값은 "
                "마지막 종가이고, 1년 넘게 거래가 멈춘 채 폐지된 종목은 0원입니다. 수수료·거래세·"
                "슬리피지는 보통 체결처럼 뺐고 거래량 한도는 두지 않았습니다. "
                f"securities={len({fill.security_id for fill in settled})} "
                f"amount={_total(sold)}"
                + (f" short_repaid={_total(bought_back)}" if bought_back else "")
                + " settlements="
                + ", ".join(
                    f"{fill.security_id}@{fill.session.isoformat()}:"
                    f"{'-' if fill.side == 'buy' else ''}{_total([fill])}"
                    for fill in settled
                )
            ),
            severity=WarningSeverity.INFO,
        )
    ]
    settled_ids = {fill.security_id for fill in settled}
    worthless = [item for item in settlements if item.worthless and item.security_id in settled_ids]
    if worthless:
        warnings.append(
            DataWarning(
                code="delisting.settled_at_zero",
                message=(
                    f"마지막 거래 뒤 {WORTHLESS_AFTER_HALTED_SESSIONS}거래일 넘게 거래가 없는 채 "
                    "상장폐지된 종목은 팔 수 있는 가격이 없었다고 보고 0원으로 정산했습니다. "
                    f"securities={len(worthless)} settlements="
                    + ", ".join(
                        f"{item.security_id}(halted_sessions={item.halted_sessions})"
                        for item in worthless
                    )
                ),
            )
        )
    return tuple(warnings)


def unpriced_position_warnings(
    artifacts: RawArtifactBundle, last_traded: Mapping[str, date]
) -> tuple[DataWarning, ...]:
    """마지막 날 시세가 없는 보유를 알린다. 상장폐지로 정산한 종목은 보유에 남지 않는다."""
    if not artifacts.snapshots:
        return ()
    last = artifacts.snapshots[-1]
    unpriced = [
        item
        for item in artifacts.positions
        if item.session == last.session and last_traded.get(item.security_id) != last.session
    ]
    if not unpriced:
        return ()
    value = sum(abs(item.market_value) for item in unpriced)
    return (
        DataWarning(
            code="positions.unpriced_at_end",
            message=(
                "실행 마지막 날 시세가 없는 보유가 있습니다. 거래가 멈췄거나 원장 시세가 거기서 "
                "끝난 종목이며, 팔지 않고 마지막 종가로 평가한 값이 최종 자산에 들어 있습니다. "
                f"positions={len(unpriced)} value={value:,.0f} weight={value / last.equity:.4f} "
                "last_traded="
                + ", ".join(
                    f"{item.security_id}@{last_traded[item.security_id].isoformat()}"
                    for item in unpriced
                )
            ),
        ),
    )


def _total(fills: Iterable[RawFill]) -> str:
    return f"{sum(float(fill.quantity) * fill.price for fill in fills):,.0f}"
