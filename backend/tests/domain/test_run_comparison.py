"""완료 run 여럿을 같은 세션 축의 누적 수익률로 놓는 투영."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from strategy_workbench.domain.analytics.facade.metrics import EquityCurvePoint
from strategy_workbench.domain.backtest.facade.environment import RunEnvironment
from strategy_workbench.domain.backtest.facade.run_comparison import project_run_comparison
from strategy_workbench.domain.backtest.facade.runs import (
    BacktestRunResult,
    BacktestRunSpec,
    BacktestSeries,
    RawArtifactBundle,
    RunManifest,
    StrategyProvenance,
    StrategySourceKind,
)

D1, D2, D3 = date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)


def _result(run_id: str, equity: dict[date, float]) -> BacktestRunResult:
    created = datetime(2024, 1, 5, tzinfo=UTC)
    manifest = RunManifest(
        run_id=run_id,
        created_at=created,
        completed_at=created,
        engine_version="engine",
        run_fingerprint="fingerprint",
        run_spec=BacktestRunSpec(initial_cash=1_000.0),
        strategy_hash="strategy-hash",
        data_snapshot_id="snapshot",
        target_tape_hash="tape",
        metric_registry_version="registry",
        environment=RunEnvironment(start=D1, end=D3, universe_id="test"),
        environment_hash="environment-hash",
        strategy_provenance=StrategyProvenance(
            StrategySourceKind.SAVED_REVISION, "strategy-hash", "1.2", "strategy", 1
        ),
    )
    points = tuple(EquityCurvePoint(session, value, None) for session, value in equity.items())
    return BacktestRunResult(
        manifest,
        (),
        (),
        BacktestSeries(points, (), (), ()),
        RawArtifactBundle((), (), (), (), (), ()),
    )


def test_curves_start_at_zero_and_share_one_session_axis() -> None:
    base = _result("base", {D1: 1_000.0, D2: 900.0, D3: 800.0})
    # 둘째 세션에 곡선 점이 없는 실행은 그 칸이 비고, 앞 값으로 메우지 않는다.
    other = _result("other", {D1: 2_000.0, D3: 2_200.0})

    comparison = project_run_comparison(
        [base, other], {"base": -0.2, "other": 0.1}, base_run_id="base"
    )

    assert comparison.sessions == (D1, D2, D3)
    first, second = comparison.runs
    assert first.cumulative_returns == pytest.approx((0.0, -0.1, -0.2))
    assert second.cumulative_returns[1] is None
    assert second.cumulative_returns[0] == 0.0
    assert second.cumulative_returns[2] == pytest.approx(0.1)
    assert first.total_return_vs_base is None
    assert second.total_return_vs_base == pytest.approx(0.3)


def test_the_difference_is_empty_without_a_base_or_a_total_return() -> None:
    runs = [_result("a", {D1: 1.0, D2: 2.0}), _result("b", {})]

    no_base = project_run_comparison(runs, {"a": 1.0, "b": 0.5}, base_run_id=None)
    missing_total = project_run_comparison(runs, {"a": 1.0, "b": None}, base_run_id="a")

    assert [run.total_return_vs_base for run in no_base.runs] == [None, None]
    assert [run.total_return_vs_base for run in missing_total.runs] == [None, None]
    # 곡선이 없는 실행은 세션 축을 넓히지 않고 모든 칸이 빈다.
    assert no_base.sessions == (D1, D2)
    assert no_base.runs[1].cumulative_returns == (None, None)
