"""run 기록 저장소 포트 (검증 랩 spec D3).

run 의 목록·상태·요청은 이 저장소가 정본이다. 서비스는 상태가 바뀔 때(접수·시작·취소 요청·종결)만
쓰고, 진행률 이벤트는 쓰지 않는다 — 진행 중 run 의 진행률은 서비스 메모리가 가진다. 같은 파일의 시도
원장(`TrialLedgerPort`)도 이 저장소가 구현한다.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Protocol

from strategy_workbench.application.strategy_design.facade.ports import Page, PageRequest
from strategy_workbench.domain.backtest.facade.environment import (
    RunEnvironment,
    environment_hash,
    run_comparison_key,
)
from strategy_workbench.domain.backtest.facade.runs import (
    BacktestRunSpec,
    BacktestRunState,
    StrategyProvenance,
)
from strategy_workbench.domain.strategy.facade.specification import ParameterValue

from .trial_ledger import RunDataSummary, RunHeadline, TrialLedgerPort


class RetiredRunRequestError(RuntimeError):
    """저장한 요청의 전략 schema 판을 이 서버가 더 읽지 않는다(#313).

    옛 요청을 현재 판으로 올려 읽지 않는다 — 기록과 다른 전략이 다시 실행되지 않게 한다. 손상된
    저장(무결성 실패)과 구별되는 영구 상태다.
    """

    def __init__(self, run_id: str, schema_version: object) -> None:
        self.run_id = run_id
        self.schema_version = schema_version
        super().__init__(
            "stored backtest request names a strategy schema this server no longer reads — "
            f"run_id={run_id} schema_version={schema_version!r}"
        )


class BacktestRunNotFoundError(KeyError):
    pass


class RunKind(StrEnum):
    """백테스트 이력의 실행 종류(검증 랩 V5-03, #382). 실험이 쓴 run 이면 그 쓰임새다."""

    SINGLE = "single"
    # 실험 trial(학습 창) 실행.
    EXPERIMENT_TRIAL = "experiment_trial"
    # 워크포워드 창마다 고른 칸의 검증 창 실행.
    WALK_FORWARD_VALIDATION = "walk_forward_validation"


@dataclass(frozen=True)
class RunConditions:
    """목록 한 행이 보이는 실행 조건. 접수한 요청에서 읽고 저장하지 않는다.

    `environment_hash` 는 결과 매니페스트가 적는 값과 같은 함수로 낸다. `comparison_key` 는 숫자를
    견줄 수 있는 실행끼리 묶는 키다(`run_comparison_key` — 실행 설정 · 요청 파라미터 값 · 데이터
    이름표 · 연습용 여부).
    """

    start: date
    end: date
    universe_id: str
    environment_hash: str
    comparison_key: str


def run_conditions(
    environment: RunEnvironment,
    parameter_values: Mapping[str, ParameterValue],
    data_label: str | None = None,
    practice_data: bool = False,
) -> RunConditions:
    """실행 설정 · 요청 파라미터 값 · 데이터(이름표 · 연습용 여부)에서 목록용 조건 요약을 만든다.
    어느 칸을 싣는지의 owner 다.

    데이터 칸은 완료 기록 때 붙으므로 끝나지 않은 실행의 견줌 키에는 들지 않는다 — 견주는 것은
    완료 실행뿐이다.
    """
    return RunConditions(
        start=environment.start,
        end=environment.end,
        universe_id=environment.universe_id,
        environment_hash=environment_hash(environment),
        comparison_key=run_comparison_key(
            environment, parameter_values, data_label, practice_data
        ),
    )


@dataclass(frozen=True)
class BacktestRunSummary:
    """One accepted run and the strategy meaning resolved before it started.

    종류와 쓰는 실험은 저장소가 읽을 때 정한다. 사용자가 시작한 run 을 실험이 이어 쓰면(같은 입력
    잇기) 실험 run 이다. `experiment_paused` 는 그 실험이 일시정지돼 대기 run 이 배정되지 않는다는
    뜻이다.
    """

    run: BacktestRunState
    strategy_provenance: StrategyProvenance
    kind: RunKind
    experiment_id: str | None
    experiment_paused: bool
    headline: RunHeadline | None = None
    """완료 run 의 머리 지표. 끝나지 않았거나 판본 10 이전에 끝난 run 은 None 이다."""
    conditions: RunConditions | None = None
    """접수한 요청의 실행 조건. 결과가 없어도 있다. 실행 설정 없이 저장된 옛 요청만 None 이다."""
    data: RunDataSummary | None = None
    """완료 run 의 데이터 요약. 끝나지 않았거나 판본 13 이전에 끝난 run 은 None 이다."""


class BacktestRunRepositoryPort(TrialLedgerPort, Protocol):
    def add(
        self,
        run: BacktestRunState,
        provenance: StrategyProvenance,
        request: BacktestRunSpec,
        *,
        lineage_id: str | None,
        trial_key: str,
    ) -> None:
        """접수한 run 을 접수 순서의 끝에 더한다. `request` 는 다시 제출할 수 있는 원본이다.

        run 이 속한 계열(없으면 None)과 시도 키를 같은 트랜잭션으로 원장에 적는다 — 원장에 없는
        run 이 생기면 N 이 조용히 줄어든다.
        """
        ...

    def update(self, state: BacktestRunState) -> None:
        """이미 있는 run 의 상태를 바꾼다. 없으면 `BacktestRunNotFoundError`.

        `started_at` 은 처음 실린 값만 남는다 — 처음 `running` 이 된 시각을 정하는 쪽은 실행
        서비스이고(`_emit`), 저장 실패로 놓친 시각은 뒤 전이가 같은 값을 다시 실어 채운다.
        """
        ...

    def get(self, run_id: str) -> BacktestRunSummary: ...

    def request(self, run_id: str) -> BacktestRunSpec: ...

    def list(
        self, page: PageRequest, *, strategy_id: str | None = None, kind: RunKind | None = None
    ) -> Page[BacktestRunSummary]:
        """최근 접수 순. `strategy_id`(저장 리비전 provenance)와 `kind`(실행 종류)로 거른다."""
        ...

    def latest(
        self, strategy_ids: Collection[str], *, kind: RunKind | None = None
    ) -> tuple[BacktestRunSummary, ...]:
        """전략마다 가장 최근 접수한 run 한 행(`list` 와 같은 순서·거르기의 첫 행).

        최근 접수 순이고, run 이 없는 전략은 빠진다. 목록 화면이 전략마다 따로 묻지 않게 한 번에
        읽는다.
        """
        ...

    def unfinished(self) -> tuple[BacktestRunState, ...]:
        """종결(`completed`·`failed`·`cancelled`)되지 않은 run 의 상태."""
        ...

    def states(self, run_ids: Collection[str]) -> dict[str, BacktestRunState]:
        """저장된 run 들의 마지막 상태(한 번에 읽는다). 없는 run 은 빠진다."""
        ...
