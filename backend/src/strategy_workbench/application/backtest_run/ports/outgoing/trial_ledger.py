"""시도 원장 포트 (검증 랩 spec D2, V1-05).

실행이 어느 계열의 어느 시도인지는 접수 때 run 기록과 한 트랜잭션으로 적는다
(`BacktestRunRepositoryPort.add`). 이 포트는 그 뒤의 기록(대표 샤프·계열 합치기)과 계열
단위 조회를 맡는다. 시도로 묶고 N 을 세는 규칙은 domain(`summarize_trial_ledger`)이 소유한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from strategy_workbench.domain.backtest.facade.runs import BacktestRunState
from strategy_workbench.domain.backtest.facade.trials import TrialLedgerEntry


class TrialLineageAlreadyMergedError(ValueError):
    """두 계열이 이미 같은 계열이다(자기 자신과 합치기 포함)."""


@dataclass(frozen=True)
class TrialLedgerRecords:
    """계열 하나에 속한 원장 행. `lineage_id` 는 합친 뒤 남은 계열, `entries` 는 접수 순이다."""

    lineage_id: str
    merged_lineage_ids: tuple[str, ...]
    entries: tuple[TrialLedgerEntry, ...]


@dataclass(frozen=True)
class RunHeadline:
    """완료 run 의 머리 지표(FULL 범위). 목록이 결과 파일을 열지 않고 읽는 투영이다(재설계 결정 1).

    값은 결과의 지표 레지스트리 값 그대로이고 사용 불가면 None 이다. 다시 계산하지 않는다.
    """

    total_return: float | None
    sharpe: float | None
    max_drawdown: float | None


@dataclass(frozen=True)
class RunDataSummary:
    """완료 run 이 어떤 데이터로 얼마나 길게 돌았나. 목록이 결과 파일을 열지 않고 읽는 투영이다.

    머리 지표와 같은 자리(완료 기록)에서 한 번 적는다. 값을 정하는 규칙은 `run_data_summary` 가
    소유한다.
    """

    # FULL 범위 지표의 표본 수(세션 수익률 개수). 결과 화면의 지표 표·검증 보고가 보이는 값과 같다.
    sessions: int
    # 연습용(mock) 데이터로 돈 실행인가 — 결과 매니페스트 경고에 `MOCK_DATA_WARNING_CODE` 가 있다.
    practice_data: bool
    # 데이터 이름표. 받은 원장이 아닌 데이터(대용 점수를 넣은 연구용 원장 등)로 앱을 띄운 사람이
    # 설정에 적은 한 줄이고, 완료 기록 때 그 실행에 붙는다. 적지 않았으면 None 이다.
    label: str | None = None


class TrialLedgerPort(Protocol):
    def record_trial_result(
        self,
        completed: BacktestRunState,
        *,
        session_sharpe: float | None,
        metric_registry_version: str,
        headline: RunHeadline | None = None,
        data: RunDataSummary | None = None,
    ) -> None:
        """run 의 완료 전이와 대표 샤프 후보(세션 단위)·지표 레지스트리 판본을 한 트랜잭션에 적는다.

        `completed` 는 `COMPLETED` 상태여야 한다. `headline` 은 목록이 읽는 머리 지표, `data` 는
        목록이 읽는 데이터 요약이다. 함께 적어 완료가 아닌 run 에 대표 샤프·머리 지표·데이터
        요약이 남지 않게 한다 — 서비스는 취소와 선형화해 완료가 이긴 뒤에만 부른다(#581 리뷰).
        """
        ...

    def trial_ledger(self, lineage_id: str) -> TrialLedgerRecords:
        """계열(합쳐진 계열 포함)의 원장 행. 합쳐져 사라진 계열을 물으면 남은 계열의 행이다."""
        ...

    def merge_lineages(self, source_id: str, target_id: str, *, merged_at: datetime) -> None:
        """`source_id` 계열을 `target_id` 계열에 합친다. 되돌릴 수 없다.

        Raises:
            TrialLineageAlreadyMergedError: 두 계열이 이미 같은 계열일 때.
        """
        ...
