"""실행 기록 SQLite adapter 계약(검증 랩 spec D3, V1-03).

파일 claim·판본 대조 규칙은 공용 `sqlite_store` 가 소유한다. 여기서는 연구 기록 파일이 그 규칙을
따르는지와, run 레코드·요청이 파일을 다시 열어도 같은 값으로 돌아오는지를 본다.
"""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from strategy_workbench.adapters.outbound.research_sqlite._schema import V12_SCHEMA_OBJECTS
from strategy_workbench.adapters.outbound.research_sqlite.facade.repository import (
    ResearchStorageError,
    SQLiteBacktestRunRepository,
)
from strategy_workbench.adapters.outbound.strategy_memory.facade.repository import (
    InMemoryStrategyRepository,
)
from strategy_workbench.application.backtest_run.facade.ports import (
    RunDataSummary,
    run_conditions,
)
from strategy_workbench.application.backtest_run.facade.runs import (
    BacktestRunNotFoundError,
    BacktestRunSummary,
    RunKind,
)
from strategy_workbench.application.strategy_design.facade.design import StrategyDesignService
from strategy_workbench.application.strategy_design.facade.ports import PageRequest
from strategy_workbench.domain.analytics.facade.metrics import MetricScope
from strategy_workbench.domain.backtest.facade.environment import (
    RunEnvironment,
    environment_hash,
)
from strategy_workbench.domain.backtest.facade.runs import (
    BacktestRunSpec,
    BacktestRunState,
    InlineDraft,
    MetricWindow,
    RunStatus,
    SavedRevisionReference,
    StrategyProvenance,
    StrategySourceKind,
)
from strategy_workbench.domain.strategy.facade.specification import StrategyIdentity

_AT = datetime(2026, 9, 29, 9, 0, tzinfo=UTC)
_ENVIRONMENT = RunEnvironment(start=date(2021, 1, 4), end=date(2021, 6, 30), universe_id="u")
# canonical 표기에서 빠지는 저장 정체성이 따로 돌아오는지 보려고 기본값이 아닌 id·revision 을 쓴다.
_SPEC = replace(
    StrategyDesignService(InMemoryStrategyRepository(), new_id=lambda: "unused").template(),
    identity=StrategyIdentity("draft-7", 3),
)


# 원장 행은 `test_trial_ledger_repository.py` 가 본다. 여기서는 run 기록만 본다.
_NO_LINEAGE = {"lineage_id": None, "trial_key": "d" * 64}


def _summary(run_id: str, *, strategy_id: str | None = None) -> BacktestRunSummary:
    return BacktestRunSummary(
        run=BacktestRunState(
            run_id=run_id,
            status=RunStatus.QUEUED,
            progress=0.0,
            stage="queued",
            message="Run accepted",
            created_at=_AT,
            updated_at=_AT,
        ),
        strategy_provenance=StrategyProvenance(
            kind=(
                StrategySourceKind.INLINE_DRAFT
                if strategy_id is None
                else StrategySourceKind.SAVED_REVISION
            ),
            spec_hash="a" * 64,
            schema_version="1.2",
            strategy_id=strategy_id,
            revision=None if strategy_id is None else 1,
        ),
        kind=RunKind.SINGLE,
        experiment_id=None,
        experiment_paused=False,
    )


def _add(
    repository: SQLiteBacktestRunRepository,
    summary: BacktestRunSummary,
    request: BacktestRunSpec,
    **ledger: Any,
) -> None:
    repository.add(summary.run, summary.strategy_provenance, request, **ledger)


_REQUESTS = {
    "saved_revision": BacktestRunSpec(
        strategy_source=SavedRevisionReference("s-1", 1, "a" * 64, "saved_revision"),
        environment=_ENVIRONMENT,
        benchmark_security_id="005930",
        metric_windows=(
            MetricWindow(MetricScope.OUT_OF_SAMPLE, date(2021, 3, 2), date(2021, 6, 30), "OOS"),
        ),
        # 원본 요청의 파라미터 값(검증 랩 V3-02). int·float·bool 이 섞여 있다.
        parameter_values={"n": 20, "w": 1.0, "flag": True},
    ),
    "inline_draft": BacktestRunSpec(
        strategy_source=InlineDraft(_SPEC, "inline_draft", source_hash="b" * 64),
        environment=replace(_ENVIRONMENT, fee_bps=7.5),
    ),
    "legacy_strategy": BacktestRunSpec(strategy=_SPEC, environment=_ENVIRONMENT),
}


@pytest.mark.parametrize("kind", sorted(_REQUESTS))
def test_the_accepted_request_survives_reopening_the_file(kind: str, tmp_path: Path) -> None:
    path = tmp_path / "research.sqlite3"
    _add(SQLiteBacktestRunRepository(path), _summary("run-1"), _REQUESTS[kind], **_NO_LINEAGE)

    assert SQLiteBacktestRunRepository(path).request("run-1") == _REQUESTS[kind]


def test_parameter_values_keep_their_types_through_the_file(tmp_path: Path) -> None:
    """`20 == 20.0 == True` 라 요청 `==` 로는 타입이 바뀐 것을 못 본다. 값마다 타입을 대조한다."""
    path = tmp_path / "research.sqlite3"
    _add(
        SQLiteBacktestRunRepository(path),
        _summary("run-1"),
        _REQUESTS["saved_revision"],
        **_NO_LINEAGE,
    )

    restored = SQLiteBacktestRunRepository(path).request("run-1").parameter_values
    assert {key: (type(value), value) for key, value in restored.items()} == {
        "n": (int, 20),
        "w": (float, 1.0),
        "flag": (bool, True),
    }


def test_states_list_newest_first_filter_by_strategy_and_report_unfinished(
    tmp_path: Path,
) -> None:
    path = tmp_path / "research.sqlite3"
    repository = SQLiteBacktestRunRepository(path)
    for run_id, strategy_id in (("run-1", "s-1"), ("run-2", None), ("run-3", "s-1")):
        _add(
            repository,
            _summary(run_id, strategy_id=strategy_id),
            _REQUESTS["saved_revision"],
            **_NO_LINEAGE,
        )
    completed = replace(
        _summary("run-3").run,
        status=RunStatus.COMPLETED,
        progress=1.0,
        stage="completed",
        updated_at=datetime(2026, 9, 29, 9, 5, tzinfo=UTC),
        artifact_sha256="c" * 64,
    )
    repository.update(completed)

    reopened = SQLiteBacktestRunRepository(path)
    page = reopened.list(PageRequest(offset=0, limit=2))
    assert [item.run.run_id for item in page.items] == ["run-3", "run-2"]
    assert page.total == 3
    assert page.items[0].run == completed
    assert (
        page.items[0].strategy_provenance
        == _summary("run-3", strategy_id="s-1").strategy_provenance
    )
    filtered = reopened.list(PageRequest(), strategy_id="s-1")
    assert [item.run.run_id for item in filtered.items] == ["run-3", "run-1"]
    assert filtered.total == 2
    assert [state.run_id for state in reopened.unfinished()] == ["run-1", "run-2"]
    # 여러 run 의 상태를 한 번에 읽는다(V3-04). 모르는 run 은 빠진다.
    assert reopened.states(["run-3", "run-1", "missing"]) == {
        "run-3": completed,
        "run-1": _summary("run-1").run,
    }
    assert reopened.states([]) == {}


def test_latest_reads_each_strategy_s_newest_run_once_with_the_kind_filter(
    tmp_path: Path,
) -> None:
    """전략별 최근 run 한 행을 목록과 같은 순서·거르기로 한 번에 읽는다(전략 목록 한 쪽용)."""
    path = tmp_path / "research.sqlite3"
    repository = SQLiteBacktestRunRepository(path)
    for run_id, strategy_id in (
        ("run-1", "s-1"),
        ("run-2", "s-2"),
        ("run-3", "s-1"),
        ("run-4", None),
        ("run-5", "s-1"),
    ):
        _add(
            repository,
            _summary(run_id, strategy_id=strategy_id),
            _REQUESTS["saved_revision"],
            **_NO_LINEAGE,
        )
    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT INTO experiments (experiment_id, created_at, design_json) VALUES (?, ?, ?)",
            ("e-1", _AT.isoformat(), "{}"),
        )
        connection.execute(
            "INSERT INTO experiment_attempts "
            "(experiment_order, trial_index, attempt, created_at, run_id) VALUES (1, 0, 1, ?, ?)",
            (_AT.isoformat(), "run-5"),
        )

    latest = repository.latest(["s-2", "s-1", "missing"])
    single = repository.latest(["s-2", "s-1"], kind=RunKind.SINGLE)

    assert [item.run.run_id for item in latest] == ["run-5", "run-2"]
    assert [item.run.run_id for item in single] == ["run-3", "run-2"]
    for item in single:
        strategy_id = item.strategy_provenance.strategy_id
        listed = repository.list(PageRequest(limit=1), strategy_id=strategy_id, kind=RunKind.SINGLE)
        assert listed.items == (item,)
    assert repository.latest([]) == ()


def test_the_kind_and_owning_experiment_come_from_the_experiment_rows(tmp_path: Path) -> None:
    # 실행 종류·쓰는 실험(검증 랩 V5-03, #382)은 같은 파일의 실험 attempt·워크포워드 창 선택이
    # run 을 가리키는지로 정한다. 일시정지는 그 실험의 조작 행에서 읽는다.
    path = tmp_path / "research.sqlite3"
    repository = SQLiteBacktestRunRepository(path)
    for run_id in ("run-1", "run-2", "run-3"):
        _add(repository, _summary(run_id), _REQUESTS["saved_revision"], **_NO_LINEAGE)
    with sqlite3.connect(path) as connection:
        for experiment_id in ("e-1", "e-2"):
            connection.execute(
                "INSERT INTO experiments (experiment_id, created_at, design_json) VALUES (?, ?, ?)",
                (experiment_id, _AT.isoformat(), "{}"),
            )
        connection.execute(
            "INSERT INTO experiment_attempts "
            "(experiment_order, trial_index, attempt, created_at, run_id) VALUES (1, 0, 1, ?, ?)",
            (_AT.isoformat(), "run-2"),
        )
        connection.execute(
            "INSERT INTO experiment_window_picks (experiment_order, window_index, attempt, "
            "trial_index, train_sharpe, created_at, run_id) VALUES (2, 0, 1, 0, 0.1, ?, ?)",
            (_AT.isoformat(), "run-3"),
        )
        connection.execute(
            "INSERT INTO experiment_controls (experiment_order, paused, priority) VALUES (2, 1, 1)"
        )

    owners = [
        (item.run.run_id, item.kind, item.experiment_id, item.experiment_paused)
        for item in repository.list(PageRequest()).items
    ]
    assert owners == [
        ("run-3", RunKind.WALK_FORWARD_VALIDATION, "e-2", True),
        ("run-2", RunKind.EXPERIMENT_TRIAL, "e-1", False),
        ("run-1", RunKind.SINGLE, None, False),
    ]
    for kind, run_id in (
        (RunKind.SINGLE, "run-1"),
        (RunKind.EXPERIMENT_TRIAL, "run-2"),
        (RunKind.WALK_FORWARD_VALIDATION, "run-3"),
    ):
        page = repository.list(PageRequest(), kind=kind)
        assert ([item.run.run_id for item in page.items], page.total) == ([run_id], 1)
    assert repository.get("run-3").experiment_id == "e-2"


def test_kind_filters_stay_exact_with_rejected_attempts_among_many_runs(tmp_path: Path) -> None:
    # #386 리뷰 P2-1: 역조회를 비상관 집계로 바꿨다. 거절된 attempt(run_id NULL)가 섞여도 단일 실행
    # 필터가 비지 않아야 한다. 규모별 시간은 PR 본문에 쟀고 여기서는 결과만 본다.
    path = tmp_path / "research.sqlite3"
    repository = SQLiteBacktestRunRepository(path)
    runs, at = 2_000, _AT.isoformat()
    with sqlite3.connect(path) as connection:
        connection.executemany(
            "INSERT INTO backtest_runs (run_id, status, progress, stage, message, created_at, "
            "updated_at, strategy_kind, spec_hash, schema_version, request_json) "
            "VALUES (?, 'completed', 1.0, 'completed', 'done', ?, ?, 'inline_draft', ?, '1.2', "
            "'{}')",
            [(f"run-{index}", at, at, "a" * 64) for index in range(runs)],
        )
        connection.execute(
            "INSERT INTO experiments (experiment_id, created_at, design_json) "
            "VALUES ('e-1', ?, '{}')",
            (at,),
        )
        # 짝수 run 은 attempt 가 가리키고 홀수 자리 attempt 는 거절돼 run 이 없다. 4 로 나눠 1 남는
        # run 은 창 선택이 가리킨다.
        connection.executemany(
            "INSERT INTO experiment_attempts (experiment_order, trial_index, attempt, created_at, "
            "run_id, error_code, error) VALUES (1, ?, 1, ?, ?, ?, ?)",
            [
                (index, at, f"run-{index}", None, None)
                if index % 2 == 0
                else (index, at, None, "backtest.run.invalid", "rejected")
                for index in range(runs)
            ],
        )
        connection.executemany(
            "INSERT INTO experiment_window_picks (experiment_order, window_index, attempt, "
            "trial_index, train_sharpe, created_at, run_id) VALUES (1, ?, 1, 0, 0.1, ?, ?)",
            [(index, at, f"run-{index}") for index in range(1, runs, 4)],
        )

    totals = {kind: repository.list(PageRequest(limit=1), kind=kind).total for kind in RunKind}
    assert totals == {
        RunKind.SINGLE: 500,
        RunKind.EXPERIMENT_TRIAL: 1_000,
        RunKind.WALK_FORWARD_VALIDATION: 500,
    }
    assert len(repository.states([f"run-{index}" for index in range(runs)])) == runs


def test_an_unknown_run_is_not_found(tmp_path: Path) -> None:
    repository = SQLiteBacktestRunRepository(tmp_path / "research.sqlite3")

    with pytest.raises(BacktestRunNotFoundError):
        repository.get("missing")
    with pytest.raises(BacktestRunNotFoundError):
        repository.request("missing")
    with pytest.raises(BacktestRunNotFoundError):
        repository.update(_summary("missing").run)


def test_a_stored_failure_code_outside_the_vocabulary_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "research.sqlite3"
    _add(
        SQLiteBacktestRunRepository(path),
        _summary("run-1"),
        _REQUESTS["saved_revision"],
        **_NO_LINEAGE,
    )
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE backtest_runs SET error_code = 'backtest.run.gone'")

    with pytest.raises(ResearchStorageError, match="run_id=run-1"):
        SQLiteBacktestRunRepository(path).get("run-1")


def test_an_empty_file_is_claimed_once(tmp_path: Path) -> None:
    path = tmp_path / "research.sqlite3"
    path.touch()

    SQLiteBacktestRunRepository(path)
    SQLiteBacktestRunRepository(path)

    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA application_id").fetchone() == (0x53575253,)
        assert connection.execute("PRAGMA user_version").fetchone() == (
            SQLiteBacktestRunRepository.SCHEMA_VERSION,
        )


@pytest.mark.parametrize(
    ("prepare", "match"),
    [
        # 다른 앱(전략 DB 의 "SWRK")이 claim 한 파일
        ("PRAGMA application_id = 1398231627", "another application"),
        # 아무도 claim 하지 않았지만 비어 있지 않은 파일
        ("CREATE TABLE someone_elses_data (x)", "refusing to claim"),
    ],
)
def test_a_file_owned_by_someone_else_is_refused(prepare: str, match: str, tmp_path: Path) -> None:
    path = tmp_path / "research.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute(prepare)

    with pytest.raises(ResearchStorageError, match=match):
        SQLiteBacktestRunRepository(path)


@pytest.mark.parametrize(
    ("tamper", "match"),
    [
        ("PRAGMA user_version = 15", "newer than this server"),
        ("CREATE TABLE stray (x)", "does not match version 14"),
        ("DROP TABLE experiment_controls", "does not match version 14"),
        ("DROP TABLE experiment_window_picks", "does not match version 14"),
        ("DROP TABLE backtest_run_starts", "does not match version 14"),
        ("DROP TABLE experiment_control_changes", "does not match version 14"),
        ("DROP TABLE experiment_sources", "does not match version 14"),
        ("DROP TABLE backtest_run_headlines", "does not match version 14"),
    ],
)
def test_a_future_or_edited_schema_is_refused(tamper: str, match: str, tmp_path: Path) -> None:
    path = tmp_path / "research.sqlite3"
    SQLiteBacktestRunRepository(path)
    with sqlite3.connect(path) as connection:
        connection.execute(tamper)

    with pytest.raises(ResearchStorageError, match=match):
        SQLiteBacktestRunRepository(path)


def _complete(repository: SQLiteBacktestRunRepository, run_id: str, **recorded: Any) -> None:
    repository.record_trial_result(
        replace(
            _summary(run_id).run,
            status=RunStatus.COMPLETED,
            progress=1.0,
            stage="completed",
            artifact_sha256="c" * 64,
        ),
        session_sharpe=None,
        metric_registry_version="metric-registry-v4",
        **recorded,
    )


def test_a_run_carries_its_request_conditions_before_it_has_a_result(tmp_path: Path) -> None:
    """실행 조건은 접수한 요청에서 읽는다. 해시는 그 요청의 실행 설정 전체로 낸 값이다 — 기간·
    유니버스가 같아도 수수료가 다르면 다른 조건이다."""
    path = tmp_path / "research.sqlite3"
    repository = SQLiteBacktestRunRepository(path)
    _add(repository, _summary("run-1"), _REQUESTS["saved_revision"], **_NO_LINEAGE)
    _add(repository, _summary("run-2"), _REQUESTS["inline_draft"], **_NO_LINEAGE)
    _add(repository, _summary("run-3"), BacktestRunSpec(), **_NO_LINEAGE)

    newest_first = SQLiteBacktestRunRepository(path).list(PageRequest()).items

    cheaper = replace(_ENVIRONMENT, fee_bps=7.5)
    assert [item.conditions for item in newest_first] == [
        None,
        run_conditions(cheaper, _REQUESTS["inline_draft"].parameter_values),
        run_conditions(_ENVIRONMENT, _REQUESTS["saved_revision"].parameter_values),
    ]
    assert environment_hash(cheaper) != environment_hash(_ENVIRONMENT)
    assert [item.data for item in newest_first] == [None, None, None]


def test_the_comparison_key_separates_runs_that_differ_only_in_parameter_values() -> None:
    """실행 설정이 같아도 요청이 준 파라미터 값이 다르면 숫자를 견줄 수 없는 실행이다."""
    default = run_conditions(_ENVIRONMENT, {})
    tuned = run_conditions(_ENVIRONMENT, {"window": 60})

    assert default.environment_hash == tuned.environment_hash
    assert default.comparison_key != tuned.comparison_key
    assert tuned.comparison_key == run_conditions(_ENVIRONMENT, {"window": 60}).comparison_key


def test_a_data_label_is_stored_with_the_summary_and_separates_the_comparison_key(
    tmp_path: Path,
) -> None:
    """받은 원장이 아닌 데이터로 돈 실행은 실행 설정이 같아도 다른 데이터라 견주지 않는다."""
    path = tmp_path / "research.sqlite3"
    repository = SQLiteBacktestRunRepository(path)
    for run_id in ("run-1", "run-2"):
        _add(repository, _summary(run_id), _REQUESTS["saved_revision"], **_NO_LINEAGE)
    plain = RunDataSummary(sessions=79, practice_data=False)
    labelled = RunDataSummary(sessions=3313, practice_data=False, label="대용 점수")

    _complete(repository, "run-1", data=plain)
    _complete(repository, "run-2", data=labelled)

    reopened = SQLiteBacktestRunRepository(path)
    first, second = reopened.get("run-1"), reopened.get("run-2")
    assert (first.data, second.data) == (plain, labelled)
    values = _REQUESTS["saved_revision"].parameter_values
    assert first.conditions == run_conditions(_ENVIRONMENT, values)
    assert second.conditions == run_conditions(_ENVIRONMENT, values, "대용 점수")
    assert first.conditions is not None and second.conditions is not None
    assert first.conditions.comparison_key != second.conditions.comparison_key
    assert first.conditions.environment_hash == second.conditions.environment_hash


def test_practice_data_runs_are_not_compared_with_ledger_runs(tmp_path: Path) -> None:
    """두 어댑터가 같은 유니버스 id 를 쓰므로, 같은 실행 설정이어도 연습용 데이터 실행은 받은
    원장 실행과 다른 키다. 받은 원장 실행의 키는 데이터 칸이 생기기 전과 같다."""
    path = tmp_path / "research.sqlite3"
    repository = SQLiteBacktestRunRepository(path)
    for run_id in ("run-1", "run-2"):
        _add(repository, _summary(run_id), _REQUESTS["saved_revision"], **_NO_LINEAGE)
    values = _REQUESTS["saved_revision"].parameter_values

    _complete(repository, "run-1", data=RunDataSummary(sessions=120, practice_data=True))
    _complete(repository, "run-2", data=RunDataSummary(sessions=120, practice_data=False))

    practice, ledger = repository.get("run-1").conditions, repository.get("run-2").conditions
    assert practice == run_conditions(_ENVIRONMENT, values, None, True)
    assert ledger == run_conditions(_ENVIRONMENT, values)
    assert practice is not None and ledger is not None
    assert practice.comparison_key != ledger.comparison_key


def test_the_data_summary_is_written_once_with_the_completion(tmp_path: Path) -> None:
    path = tmp_path / "research.sqlite3"
    repository = SQLiteBacktestRunRepository(path)
    for run_id in ("run-1", "run-2", "run-3"):
        _add(repository, _summary(run_id), _REQUESTS["saved_revision"], **_NO_LINEAGE)

    _complete(repository, "run-1", data=RunDataSummary(sessions=120, practice_data=True))
    _complete(repository, "run-2", data=RunDataSummary(sessions=0, practice_data=False))
    _complete(repository, "run-3")

    reopened = SQLiteBacktestRunRepository(path)
    assert reopened.get("run-1").data == RunDataSummary(sessions=120, practice_data=True)
    # 0세션·실데이터는 「값 없음」과 다르다.
    assert reopened.get("run-2").data == RunDataSummary(sessions=0, practice_data=False)
    assert reopened.get("run-3").data is None


def test_a_version_12_file_gains_the_data_summary_and_its_old_runs_have_none(
    tmp_path: Path,
) -> None:
    path = tmp_path / "research.sqlite3"
    with sqlite3.connect(path) as connection:
        for _object_type, _name, statement in V12_SCHEMA_OBJECTS:
            connection.execute(statement)
        connection.execute(
            "INSERT INTO backtest_runs (run_id, status, progress, stage, message, created_at, "
            "updated_at, artifact_sha256, strategy_kind, spec_hash, schema_version, request_json) "
            "VALUES ('run-1', 'completed', 1.0, 'completed', 'm', '2026-09-29T09:00:00+00:00', "
            f"'2026-09-29T09:00:00+00:00', '{'c' * 64}', 'inline_draft', '{'a' * 64}', '1.2', "
            "'{}')"
        )
        connection.execute("PRAGMA application_id = 1398231635")
        connection.execute("PRAGMA user_version = 12")

    repository = SQLiteBacktestRunRepository(path)

    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (
            SQLiteBacktestRunRepository.SCHEMA_VERSION,
        )
    old = repository.get("run-1")
    assert (old.run.status, old.data) == (RunStatus.COMPLETED, None)


def test_the_first_start_time_is_kept_and_read_everywhere(tmp_path: Path) -> None:
    """로드맵 M6 시간 추정: 시작 시각은 처음 `running` 이 된 전이 하나만 남고 모든 읽기에 실린다."""
    path = tmp_path / "research.sqlite3"
    repository = SQLiteBacktestRunRepository(path)
    _add(repository, _summary("run-1"), _REQUESTS["saved_revision"], **_NO_LINEAGE)
    started = datetime(2026, 9, 29, 9, 1, tzinfo=UTC)
    running = replace(
        _summary("run-1").run,
        status=RunStatus.RUNNING,
        stage="data",
        updated_at=started,
        started_at=started,
    )
    repository.update(running)
    # 같은 run 의 뒤 전이가 다른 시각을 실어 와도 처음 시각이 정본이다.
    completed = replace(
        running,
        status=RunStatus.COMPLETED,
        progress=1.0,
        stage="completed",
        updated_at=datetime(2026, 9, 29, 9, 5, tzinfo=UTC),
    )
    repository.update(replace(completed, started_at=datetime(2026, 9, 29, 9, 4, tzinfo=UTC)))

    reopened = SQLiteBacktestRunRepository(path)
    assert reopened.get("run-1").run == completed
    assert reopened.states(["run-1"])["run-1"] == completed
    # 시작 전 run 은 시작 시각이 없다.
    _add(reopened, _summary("run-2"), _REQUESTS["saved_revision"], **_NO_LINEAGE)
    assert reopened.unfinished()[0].started_at is None
