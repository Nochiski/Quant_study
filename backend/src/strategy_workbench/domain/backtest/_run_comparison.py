"""완료 run 여럿을 같은 세션 축에 놓는다 — 버전끼리 누적 수익률을 겹쳐 보는 투영.

결과를 읽을 때 만들고 저장하지 않는다. 견줄 수 있는 실행인지(실행 설정 · 파라미터 값 · 데이터
이름표가 같은지)는 부르는 쪽이 `run_comparison_key` 로 먼저 가린다.

- 누적 수익률: 그 실행의 자산 곡선 ÷ 첫 세션 자산 − 1. 전체 구간 총수익률(`compute_analytics` 의
  `equity[-1] / equity[0] - 1`)과 같은 기준이라 곡선의 마지막 값이 총수익률이다.
- 세션 축: 든 실행의 세션을 모두 합쳐 날짜순으로 둔다. 그 세션에 곡선 점이 없는 실행은 None 이다 —
  앞 값으로 메우지 않는다.
- 기준 대비: 총수익률에서 기준 실행의 총수익률을 뺀 값(비율 차). 총수익률은 부르는 쪽이 준 값
  (목록 머리 지표)을 그대로 쓴다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from ._models import BacktestRunResult


@dataclass(frozen=True)
class ComparedRun:
    run_id: str
    # `RunComparison.sessions` 와 같은 길이.
    cumulative_returns: tuple[float | None, ...]
    # 기준 실행 자신이거나, 기준이 없거나, 어느 한쪽 총수익률이 없으면 None.
    total_return_vs_base: float | None


@dataclass(frozen=True)
class RunComparison:
    base_run_id: str | None
    sessions: tuple[date, ...]
    runs: tuple[ComparedRun, ...]


def project_run_comparison(
    results: Sequence[BacktestRunResult],
    total_returns: Mapping[str, float | None],
    *,
    base_run_id: str | None,
) -> RunComparison:
    """`results` 순서대로 누적 수익률 곡선과 기준 대비 총수익률 차를 낸다."""
    curves = {result.manifest.run_id: _cumulative_returns(result) for result in results}
    sessions = tuple(sorted({session for curve in curves.values() for session in curve}))
    base_total = None if base_run_id is None else total_returns.get(base_run_id)
    return RunComparison(
        base_run_id=base_run_id,
        sessions=sessions,
        runs=tuple(
            ComparedRun(
                run_id=run_id,
                cumulative_returns=tuple(curve.get(session) for session in sessions),
                total_return_vs_base=_difference(
                    None if run_id == base_run_id else total_returns.get(run_id), base_total
                ),
            )
            for run_id, curve in curves.items()
        ),
    )


def _cumulative_returns(result: BacktestRunResult) -> dict[date, float]:
    points = sorted(result.series.equity, key=lambda point: point.session)
    if not points:
        return {}
    first = points[0].equity
    return {point.session: point.equity / first - 1.0 for point in points}


def _difference(value: float | None, base: float | None) -> float | None:
    return None if value is None or base is None else value - base
