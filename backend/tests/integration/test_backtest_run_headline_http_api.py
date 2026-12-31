"""완료 run 의 머리 지표(재설계 결정 1).

목록·한 행 응답이 결과 파일을 열지 않고 총수익률·샤프·최대 낙폭을 싣는다. 값은 결과의 FULL 범위
지표 그대로이고, 끝나지 않은 run 은 비어 있으며 재시작 뒤에도 남는다.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from strategy_workbench.adapters.outbound.research_sqlite._schema import V9_SCHEMA_OBJECTS
from strategy_workbench.adapters.outbound.research_sqlite.facade.repository import (
    SQLiteBacktestRunRepository,
)
from strategy_workbench.bootstrap.facade.http import build_http_app
from tests.backtest_run_wait import wait_for_terminal_state

_ENVIRONMENT = {"start": "2025-01-02", "end": "2026-01-16", "universe_id": "krx.common-stock"}


def _start(client: TestClient) -> str:
    template = client.get("/api/v1/strategies/template").json()
    template.pop("identity")
    template["schema_version"] = "1.2"
    document = client.post(
        "/api/v1/strategy-documents",
        json={"format": "json", "source": json.dumps(template, ensure_ascii=False, default=str)},
    ).json()
    response = client.post(
        "/api/v1/backtests",
        json={
            "strategy_source": {
                "kind": "saved_revision",
                "strategy_id": document["strategy_id"],
                "revision": document["revision"],
                "expected_spec_hash": document["spec_hash"],
            },
            "core": "python",
            "environment": _ENVIRONMENT,
        },
    )
    assert response.status_code == 202, response.text
    return response.json()["run"]["run_id"]


def _full(result: dict[str, Any], metric_id: str) -> float | None:
    return next(
        metric["value"]
        for metric in result["metrics"]
        if metric["scope"] == "full" and metric["metric_id"] == metric_id
    )


def test_completed_runs_carry_headline_metrics_in_list_and_summary(tmp_path: Path) -> None:
    research = tmp_path / "research.sqlite3"
    client = TestClient(build_http_app(research_db_path=research, artifact_root=tmp_path / "runs"))
    run_id = _start(client)
    assert wait_for_terminal_state(client, run_id)["status"] == "completed"

    result = client.get(f"/api/v1/backtests/{run_id}/result").json()
    expected = {
        "total_return": _full(result, "total_return"),
        "sharpe": _full(result, "sharpe"),
        "max_drawdown": _full(result, "max_drawdown"),
    }
    [item] = client.get("/api/v1/backtests").json()["items"]
    assert item["headline"] == expected
    assert client.get(f"/api/v1/backtests/{run_id}/summary").json()["headline"] == expected

    # 재시작한 서버도 결과 파일을 열지 않고 같은 머리 지표를 읽는다.
    restarted = TestClient(
        build_http_app(research_db_path=research, artifact_root=tmp_path / "runs")
    )
    assert restarted.get("/api/v1/backtests").json()["items"][0]["headline"] == expected


def test_list_rows_carry_the_conditions_and_data_the_result_screen_shows(tmp_path: Path) -> None:
    """이력 한 행의 실행 조건 · 데이터 요약은 결과 화면이 보이는 값과 같은 사실이다: 환경 해시는
    매니페스트의 것, 세션 수는 FULL 지표의 표본 수, 연습용 여부는 매니페스트의 mock 경고다."""
    research = tmp_path / "research.sqlite3"
    client = TestClient(build_http_app(research_db_path=research, artifact_root=tmp_path / "runs"))
    run_id = _start(client)

    accepted = client.get(f"/api/v1/backtests/{run_id}/summary").json()
    assert wait_for_terminal_state(client, run_id)["status"] == "completed"
    result = client.get(f"/api/v1/backtests/{run_id}/result").json()
    [item] = client.get("/api/v1/backtests").json()["items"]

    comparison_key = item["conditions"].pop("comparison_key")
    assert len(comparison_key) == 64
    assert item["conditions"] == {
        **_ENVIRONMENT,
        "environment_hash": result["manifest"]["environment_hash"],
    }
    # 기간 · 유니버스 · 환경 해시는 요청에서 읽어 결과가 나오기 전에도 같다. 견줌 키는 어떤 데이터로
    # 돌았는지(연습용 · 이름표)가 완료 때 정해지므로 완료 뒤의 값을 쓴다.
    assert accepted["conditions"].pop("comparison_key") != comparison_key
    assert accepted["conditions"] == item["conditions"]
    full_samples = {
        metric["sample_count"] for metric in result["metrics"] if metric["scope"] == "full"
    }
    assert full_samples == {item["data"]["sessions"]}
    assert "equity.mock_data" in {warning["code"] for warning in result["manifest"]["warnings"]}
    assert item["data"]["practice_data"] is True


def test_a_run_that_completes_between_the_read_and_the_overlay_is_not_shown_half_completed(
    tmp_path: Path,
) -> None:
    """목록 · 한 행 조회가 저장소를 읽은 직후 실행이 끝나도, 머리 지표와 데이터 요약이 없는 완료
    행을 내지 않는다. 화면은 완료 행에서 폴링을 멈추므로 그런 행은 「출처 미확인」으로 굳는다."""
    app = build_http_app(
        research_db_path=tmp_path / "research.sqlite3", artifact_root=tmp_path / "runs"
    )
    client = TestClient(app)
    runs = app.state.container.backtest_runs
    repository = runs._repository  # pyright: ignore[reportPrivateUsage]  # reason: 읽기와 덮기 사이를 벌린다

    # mock: 저장소 읽기와 메모리 상태 덮기 사이에 완료가 끼어드는 순서는 실제 저장소로 만들 수
    # 없어, 읽기가 값을 돌려주기 직전에 실행이 끝나도록 읽기 한 번만 감싼다.
    def read_then_finish(read: Callable[..., Any], run_id: str) -> Callable[..., Any]:
        def reading(*args: Any, **kwargs: Any) -> Any:
            stored = read(*args, **kwargs)
            assert wait_for_terminal_state(client, run_id)["status"] == "completed"
            return stored

        return reading

    listed_run = _start(client)
    read_list = repository.list
    repository.list = read_then_finish(read_list, listed_run)
    try:
        [listed] = client.get("/api/v1/backtests").json()["items"]
    finally:
        repository.list = read_list

    single_run = _start(client)
    read_one = repository.get
    repository.get = read_then_finish(read_one, single_run)
    try:
        single = client.get(f"/api/v1/backtests/{single_run}/summary").json()
    finally:
        repository.get = read_one

    for row in (listed, single):
        assert row["run"]["status"] != "completed"
        assert (row["headline"], row["data"]) == (None, None)
    settled = client.get("/api/v1/backtests").json()["items"]
    assert [item["run"]["status"] for item in settled] == ["completed", "completed"]
    assert all(item["headline"] is not None and item["data"] is not None for item in settled)


def test_latest_runs_route_is_not_read_as_a_run_id_and_needs_a_strategy(tmp_path: Path) -> None:
    """`/backtests/latest` 는 `/backtests/{run_id}` 와 겹친다 — 먼저 등록돼야 run 404 가 아니다."""
    client = TestClient(
        build_http_app(
            research_db_path=tmp_path / "research.sqlite3", artifact_root=tmp_path / "runs"
        )
    )

    found = client.get("/api/v1/backtests/latest", params={"strategy_id": ["s-1", "s-2"]})
    missing = client.get("/api/v1/backtests/latest")
    empty = client.get("/api/v1/backtests/latest", params={"strategy_id": ""})

    assert (found.status_code, found.json()) == (200, [])
    assert missing.status_code == empty.status_code == 422


def test_v9_file_migrates_and_old_runs_have_no_headline(tmp_path: Path) -> None:
    path = tmp_path / "old-research.sqlite3"
    with sqlite3.connect(path) as connection:
        for _, _, statement in V9_SCHEMA_OBJECTS:
            connection.execute(statement)
        connection.execute("PRAGMA application_id = 1398231635")
        connection.execute("PRAGMA user_version = 9")

    SQLiteBacktestRunRepository(path).close()

    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == (
            SQLiteBacktestRunRepository.SCHEMA_VERSION
        )
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE name = 'backtest_run_headlines'"
        ).fetchone() == ("backtest_run_headlines",)
