"""완료 결과에서 목록용 데이터 요약(세션 수 · 연습용 데이터 여부)을 읽는 규칙."""

from __future__ import annotations

from datetime import UTC, date, datetime

from strategy_workbench.application.backtest_run._computation import run_data_summary
from strategy_workbench.application.backtest_run.facade.ports import (
    MOCK_DATA_WARNING_CODE,
    RunDataSummary,
)
from strategy_workbench.domain.analytics.facade.metrics import MetricScope, MetricValue
from strategy_workbench.domain.backtest.facade.environment import RunEnvironment
from strategy_workbench.domain.backtest.facade.runs import (
    BacktestRunResult,
    BacktestRunSpec,
    BacktestSeries,
    DataWarning,
    RawArtifactBundle,
    RunManifest,
    StrategyProvenance,
    StrategySourceKind,
)


def _result(
    metrics: tuple[MetricValue, ...], warnings: tuple[DataWarning, ...]
) -> BacktestRunResult:
    at = datetime(2024, 1, 10, tzinfo=UTC)
    return BacktestRunResult(
        RunManifest(
            run_id="run-1",
            created_at=at,
            completed_at=at,
            engine_version="engine",
            run_fingerprint="fingerprint",
            run_spec=BacktestRunSpec(),
            strategy_hash="strategy-hash",
            data_snapshot_id="snapshot",
            target_tape_hash="tape",
            metric_registry_version="registry",
            environment=RunEnvironment(
                start=date(2024, 1, 2), end=date(2024, 1, 9), universe_id="test"
            ),
            environment_hash="environment-hash",
            strategy_provenance=StrategyProvenance(
                StrategySourceKind.INLINE_DRAFT, "strategy-hash", "1.2"
            ),
            warnings=warnings,
        ),
        (),
        metrics,
        BacktestSeries((), (), (), ()),
        RawArtifactBundle((), (), (), (), (), ()),
    )


_WINDOW = MetricValue("total_return", 0.02, MetricScope.OUT_OF_SAMPLE, sample_count=30)
_FULL = MetricValue("total_return", 0.1, MetricScope.FULL, sample_count=120)
_OTHER_WARNING = DataWarning("equity.corporate_action_feed_empty", "기업 행동 피드가 비었다")


def test_sessions_are_the_full_scope_sample_count_not_a_window_s() -> None:
    summary = run_data_summary(_result((_WINDOW, _FULL), (_OTHER_WARNING,)))

    assert summary == RunDataSummary(sessions=120, practice_data=False)


def test_practice_data_follows_the_mock_data_warning_on_the_manifest() -> None:
    mock = DataWarning(MOCK_DATA_WARNING_CODE, "연습용 데이터로 실행했다")

    summary = run_data_summary(_result((_FULL,), (_OTHER_WARNING, mock)))

    assert summary == RunDataSummary(sessions=120, practice_data=True)


def test_a_result_without_full_scope_metrics_has_no_summary_rather_than_zero_sessions() -> None:
    assert run_data_summary(_result((_WINDOW,), ())) is None
