from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from itertools import pairwise
from typing import Protocol

from strategy_workbench.domain.backtest.facade.runs import DataWarning

MOCK_DATA_WARNING_CODE = "equity.mock_data"
"""연습용(mock) 데이터 원천이 `BacktestDataset.warnings` 에 싣는 경고 코드.

실행이 연습용 데이터로 돌았는지는 결과 매니페스트 경고에 이 코드가 있는지로 판정한다.
"""


@dataclass(frozen=True)
class BacktestDataQuery:
    start: date
    end: date
    security_ids: tuple[str, ...]
    benchmark_security_id: str | None
    # start 앞 거래일 수. 그 세션의 bar 는 `BacktestDataset.history_bars` 로 따로 답한다 — 비용
    # 계산용 워밍업이고 측정 구간이 아니다(`cost_history_sessions`).
    history_sessions_before_start: int = 0


@dataclass(frozen=True, slots=True)
class MarketBarRecord:
    session: date
    security_id: str
    open: float
    high: float
    low: float
    close: float
    volume: int
    # 원화 거래대금(`price.trading_value` 와 같은 원천·단위). 원천에 값이 없으면 None.
    trading_value: float | None = None


@dataclass(frozen=True)
class UniverseMembershipRecord:
    security_id: str
    first_session: date
    last_session: date


@dataclass(frozen=True)
class InvalidBarRecord:
    """원장 행은 거래(`price_kind='trade'`)인데 OHLC가 무효라 bar로 내지 않은 세션(GAP-14).

    거래정지(기준가 행)와 달리 실제로 거래된 날이다. 벤치마크 경고가 둘을 가르는 데 쓴다(이슈 #241).
    """

    session: date
    security_id: str


@dataclass(frozen=True)
class CorporateActionRecord:
    session: date
    security_id: str
    action_type: str
    ratio: str
    detail: str


@dataclass(frozen=True)
class DelistingRecord:
    """창 안에서 상장이 끝난 종목과 상장 마지막 날. 엔진이 보유를 다음 거래일에 정산한다(N-108).

    원천이 폐지로 확인한 것만 싣는다. 자료가 끊긴 구간(`coverage_gap`)과 창 끝까지 상장된 종목은
    여기 없다.
    """

    security_id: str
    last_session: date


@dataclass(frozen=True)
class BacktestDataset:
    data_snapshot_id: str
    bars: tuple[MarketBarRecord, ...]
    memberships: tuple[UniverseMembershipRecord, ...]
    corporate_actions: tuple[CorporateActionRecord, ...]
    benchmark_security_id: str | None
    warnings: tuple[DataWarning, ...] = ()
    # 무효 OHLC 행으로 뺀 (세션, 종목). 원천에 그런 행이 없으면 비어 있다.
    invalid_bars: tuple[InvalidBarRecord, ...] = ()
    # 질의의 워밍업 세션(start 앞) bar. 엔진 세션이 아니며 비용 계산(참여 기준 ADV·충격 σ)에만 쓴다.
    history_bars: tuple[MarketBarRecord, ...] = ()
    # 워밍업 세션의 자본변동. 엔진에 넘기지 않고 충격 σ 가 분할 날 수익률을 빼는 데만 쓴다.
    history_corporate_actions: tuple[CorporateActionRecord, ...] = ()
    delistings: tuple[DelistingRecord, ...] = ()
    # 측정 구간의 거래 달력. bar가 없는 거래일도 포함한다. 실제 데이터 공급자는 반드시 답한다.
    # 기존 위치 인자 순서는 유지하되 달력 생략은 허용하지 않는다.
    sessions: tuple[date, ...] = field(kw_only=True)

    def __post_init__(self) -> None:
        if any(previous >= current for previous, current in pairwise(self.sessions)):
            raise ValueError(
                "backtest sessions must be strictly increasing — "
                f"snapshot={self.data_snapshot_id} sessions={self.sessions}"
            )
        outside_calendar = sorted({bar.session for bar in self.bars} - set(self.sessions))
        if outside_calendar:
            raise ValueError(
                "backtest bars must belong to the session calendar — "
                f"snapshot={self.data_snapshot_id} outside_sessions={outside_calendar} "
                f"calendar_sessions={len(self.sessions)} bars={len(self.bars)}"
            )


class BacktestDataNotReadyError(RuntimeError):
    """데이터 원천이 백테스트 데이터를 낼 준비가 안 됐다 — 원장 표나 카탈로그 뷰가 없거나
    낡았다(#369). 다른 프로세스가 카탈로그를 쓰기 모드로 잡은 동안도 같다(`catalog_locked`, #318).

    사용자 입력이 아니라 운영 조치(카탈로그 재생성 등)로 풀린다. 무엇을 할지는 어댑터가 사유 문장에
    싣고, run 은 서버 오류가 아니라 코드화된 실패로 끝난다. 사유는 화면에 나가므로 서버 경로·
    계정명을 담은 서드파티 원문을 싣지 않는다 — 원문은 예외 사슬로 서버 로그에 남는다.
    """


class BacktestDataUnavailableError(ValueError):
    """질의의 종목 id 를 데이터 원천이 모른다 — 형식이 틀리거나 원천에 없다(#361).

    tape 종목은 같은 어댑터의 유니버스에서 오므로 실제로는 실행 요청의 벤치마크 id 다. 사용자가
    고칠 입력이라 run 은 서버 오류가 아니라 코드화된 실패로 끝난다. 두 어댑터가 같은 질의에 이
    예외를 낸다 — 모르는 id 로 bar 를 지어내지 않는다.
    """


class BacktestDataPort(Protocol):
    def load_backtest_dataset(self, query: BacktestDataQuery) -> BacktestDataset: ...
