from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

# 필드 metadata 표시의 owner. 이 표시가 붙은 칸은 값이 기본값이면 tape 해시 payload 에서 빠져,
# 칸을 더해도 그 칸을 쓰지 않는 tape 의 `tape_hash` 가 그대로다.
OMITTED_FROM_TAPE_HASH_WHEN_DEFAULT = {"tape-hash": "omit-default"}


class CandidateSide(StrEnum):
    LONG = "long"
    SHORT = "short"


class ExclusionReason(StrEnum):
    NOT_IN_UNIVERSE = "not_in_universe"
    FUTURE_DATA = "future_data"
    MISSING_ELIGIBILITY = "missing_eligibility"
    ELIGIBILITY_FAILED = "eligibility_failed"
    # 값이 규칙을 어긴 것이 아니라 횡단면 순위에서 잘렸다(`top_percent`·`top_count`, spec D3 S5).
    # `ELIGIBILITY_FAILED` 와 한 값을 쓰면 "상위 20%에 못 들었다"가 "조건을 어겼다"로 읽힌다.
    ELIGIBILITY_RANK_CUT = "eligibility_rank_cut"
    MISSING_FACTOR = "missing_factor"
    SCORE_THRESHOLD = "score_threshold"
    REGIME_BLOCKED = "regime_blocked"
    LIQUIDITY_FAILED = "liquidity_failed"
    OUTSIDE_SELECTION = "outside_selection"
    MISSING_RISK = "missing_risk"
    TURNOVER_BUFFER = "turnover_buffer"
    MINIMUM_TRADE = "minimum_trade"
    # 금지가 없었으면 숏이었을 종목과 이미 숏이던 종목에만 붙는다. 롱으로 뽑힌 종목에는 붙지 않는다.
    SHORT_SALE_BANNED = "short_sale_banned"
    EXIT_STOP_LOSS = "exit_stop_loss"
    EXIT_TAKE_PROFIT = "exit_take_profit"
    EXIT_TRAILING_STOP = "exit_trailing_stop"
    EXIT_HOLDING_PERIOD = "exit_holding_period"
    EXIT_HOLD_CONDITION = "exit_hold_condition"
    EXIT_UNCONFIRMED_ENTRY = "exit_unconfirmed_entry"
    EXIT_REENTRY_COOLDOWN = "exit_reentry_cooldown"
    ENTRY_NOT_TRADED = "entry_not_traded"
    ENTRY_SECTOR_CAP = "entry_sector_cap"


class PortfolioWarningCode(StrEnum):
    """`portfolio.*` 경고 코드 — 결과 해석을 바꾸는 사실을 알린다.

    컴파일러가 tape 를 만들며 내는 경고와, 실행 뒤 tape 를 실행 기록과 대조해 내는 경고가 함께 있다.
    값은 실행 결과 매니페스트의 `DataWarning.code` 로 그대로 나간다.
    """

    # 섹터를 모르는 종목(`sector_id is None`)을 섹터 상한·섹터 중립 계산에서 뺐다(이슈 #203).
    SECTOR_UNKNOWN_EXCLUDED = "portfolio.sector_unknown_excluded"
    # 공매도 금지 기간에 체결하는 리밸런싱의 숏을 비우거나 금융주 숏을 뺐다(N-92).
    SHORT_SALE_BANNED = "portfolio.short_sale_banned"
    # 보유 유지 모드의 진입 주문이 덜 체결됐거나 한 주도 체결되지 않았다. 실행 기록을 봐야 알므로
    # 실행을 마친 쪽(`application/backtest_run` 의 `entry_fill_warnings`)이 낸다.
    ENTRY_PARTIALLY_FILLED = "portfolio.entry_partially_filled"
    ENTRY_UNFILLED = "portfolio.entry_unfilled"


@dataclass(frozen=True)
class PortfolioWarning:
    """컴파일러가 tape 를 만들며 알린 경고 한 건. `message` 는 한글로 완성된 진단 문장이다."""

    code: PortfolioWarningCode
    message: str


PortfolioInputValue = float | str | bool | None


@dataclass(frozen=True, slots=True)
class PortfolioFieldValue:
    field_id: str
    value: PortfolioInputValue
    available_date: date


@dataclass(frozen=True, slots=True)
class PortfolioFactorValue:
    factor_id: str
    value: float | None
    available_date: date


@dataclass(frozen=True, slots=True)
class PortfolioObservation:
    """One (as_of, security) row the compiler scores.

    `universe_member` and `sector_id` carry no publication date, so the FUTURE_DATA guard cannot
    reach them: both are point-in-time facts the observation adapter owns (see the
    `RawObservationPort` contract). A retroactive index reconstitution or sector reclassification
    is therefore invisible here and shows up as silent look-ahead in selection and in the sector
    exposure constraint.

    `previous_weight` seeds the *first* rebalance frame only. Later frames read the book that
    `compile_target_tape` folds forward from the previous frame's targets, not this field.
    """

    as_of: date
    security_id: str
    universe_member: bool
    factor_values: tuple[PortfolioFactorValue, ...]
    fields: tuple[PortfolioFieldValue, ...] = ()
    sector_id: str | None = None
    previous_weight: float = 0.0


def published_factor_value(observation: PortfolioObservation, factor_id: str) -> float | None:
    """기준일까지 공개된 팩터 값. 값이 없거나 공개 전이면 `None` 이다(look-ahead 금지)."""
    value = next((item for item in observation.factor_values if item.factor_id == factor_id), None)
    if value is None or value.value is None or value.available_date > observation.as_of:
        return None
    return value.value


@dataclass(frozen=True, slots=True)
class CandidateDecision:
    as_of: date
    security_id: str
    eligible: bool
    selected: bool
    composite_score: float | None
    rank: int | None
    side: CandidateSide | None
    target_weight: float
    sector_id: str | None
    exclusion_reasons: tuple[ExclusionReason, ...]


@dataclass(frozen=True)
class TargetPosition:
    """목표 종목 하나. `composite_score` · `rank` 는 그 프레임의 후보 판정 값이다.

    보유 유지 모드에서 진입 조건이 풀렸거나 관측 행이 없는 보유 종목은 그 프레임의 점수 · 순위가
    없다(`None`). 그 밖의 프레임에서는 늘 값이 있다.
    """

    security_id: str
    weight: float
    composite_score: float | None
    rank: int | None
    side: CandidateSide


@dataclass(frozen=True)
class TargetChange:
    """보유 유지 모드에서 이 프레임이 바꾸는 종목 하나.

    진입은 진입 비중이고, 청산과 잔량 정리(장부에서 지운 종목에 한동안 다시 싣는 0)는 0 이다.
    """

    security_id: str
    weight: float


@dataclass(frozen=True)
class TargetFrame:
    """한 신호일의 목표.

    `changes` 가 `None` 이면 `targets` 가 목표 전체이고 목록에 없는 보유는 판다. 값이 있으면
    (청산 규칙 구역이 활성) 그 종목만 바꾸고 나머지 보유는 건드리지 않는다 — 이때 `targets` 는
    이 프레임 결정 뒤의 장부(진입 대기 + 보유)이고 비중은 진입 때 정한 값이다.
    """

    signal_as_of: date
    execution_on: date
    targets: tuple[TargetPosition, ...]
    candidates: tuple[CandidateDecision, ...]
    changes: tuple[TargetChange, ...] | None = field(
        default=None, metadata=OMITTED_FROM_TAPE_HASH_WHEN_DEFAULT
    )


@dataclass(frozen=True)
class TargetTape:
    data_snapshot_id: str
    strategy_hash: str
    tape_hash: str
    frames: tuple[TargetFrame, ...]
    execution_timing: str = "next_open"
    # 실제 평가 계획의 출처 판본. 프레임 값의 해시는 그대로 두고 실행 지문에서 소비한다.
    factor_evaluation_version: str | None = None
    # 해시 밖의 파생 사실이다. `tape_hash` 는 frames 로 계산하고, 경고는 같은 입력에서 결정적으로
    # 다시 나오므로 해시에 넣지 않는다(construction trace 와 같은 out-of-band 원칙).
    warnings: tuple[PortfolioWarning, ...] = ()
