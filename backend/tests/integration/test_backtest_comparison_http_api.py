"""견줄 수 있는 완료 run 을 한 차트에 놓는 조회.

실제 엔진이 낸 결과로 본다: 곡선의 마지막 값은 목록이 보이는 총수익률과 같고, 기준 대비는 두
총수익률의 차이며, 실행 설정이 다른 실행은 함께 견주지 못한다. 데이터 이름표는 앱 설정에서 와
끝난 실행에 붙는다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from strategy_workbench.bootstrap.facade.http import build_http_app
from tests.backtest_run_wait import wait_for_terminal_state

_ENVIRONMENT = {"start": "2026-01-02", "end": "2026-03-31", "universe_id": "krx.common-stock"}


def _client(tmp_path: Path, **settings: Any) -> TestClient:
    return TestClient(
        build_http_app(
            research_db_path=tmp_path / "research.sqlite3",
            artifact_root=tmp_path / "runs",
            **settings,
        )
    )


def _completed_run(client: TestClient, source_hash: str, **environment: Any) -> str:
    spec = client.get("/api/v1/strategies/template").json()
    body: dict[str, Any] = {
        "strategy_source": {"kind": "inline_draft", "spec": spec, "source_hash": source_hash * 64},
        "core": "python",
        "environment": {**_ENVIRONMENT, **environment},
    }
    run_id = client.post("/api/v1/backtests", json=body).json()["run"]["run_id"]
    assert wait_for_terminal_state(client, run_id)["status"] == "completed"
    return str(run_id)


def _headline(client: TestClient, run_id: str) -> dict[str, float]:
    return client.get(f"/api/v1/backtests/{run_id}/summary").json()["headline"]


def test_curves_end_at_the_headline_return_and_the_gap_is_their_difference(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    base = _completed_run(client, "a")
    other = _completed_run(client, "b")

    response = client.get(
        "/api/v1/backtests/comparison", params={"run_id": [other], "base_run_id": base}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    # 기준 실행은 목록에 없어도 맨 앞에 든다.
    assert [run["run_id"] for run in body["runs"]] == [base, other]
    assert body["base_run_id"] == base
    result = client.get(f"/api/v1/backtests/{base}/result").json()
    assert body["sessions"] == [point["session"] for point in result["series"]["equity"]]
    for run in body["runs"]:
        curve = run["cumulative_returns"]
        assert len(curve) == len(body["sessions"])
        assert curve[0] == 0.0
        assert curve[-1] == pytest.approx(_headline(client, run["run_id"])["total_return"])
    assert body["runs"][0]["total_return_vs_base"] is None
    assert body["runs"][1]["total_return_vs_base"] == pytest.approx(
        _headline(client, other)["total_return"] - _headline(client, base)["total_return"]
    )


def test_runs_with_different_settings_are_refused_and_unknown_runs_are_not_found(
    tmp_path: Path,
) -> None:
    client = _client(tmp_path)
    base = _completed_run(client, "a")
    shorter = _completed_run(client, "b", end="2026-02-27")

    refused = client.get("/api/v1/backtests/comparison", params={"run_id": [base, shorter]})
    missing = client.get("/api/v1/backtests/comparison", params={"run_id": [base, "no-such-run"]})
    alone = client.get("/api/v1/backtests/comparison", params={"run_id": [shorter]})

    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == "backtest.comparison.not_comparable"
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "backtest.run.not_found"
    # 한 실행만 보는 것은 견줌이 아니라 곡선 조회다.
    assert alone.status_code == 200
    assert [run["total_return_vs_base"] for run in alone.json()["runs"]] == [None]


def test_the_base_counts_toward_the_run_limit(tmp_path: Path) -> None:
    client = _client(tmp_path)
    base = _completed_run(client, "a")
    others = [f"run-{number}" for number in range(8)]

    over = client.get(
        "/api/v1/backtests/comparison", params={"run_id": others, "base_run_id": base}
    )

    assert over.status_code == 422
    assert over.json()["detail"]["code"] == "backtest.comparison.not_comparable"


def test_the_configured_data_label_is_recorded_on_finished_runs(tmp_path: Path) -> None:
    labelled = _client(tmp_path / "labelled", equity_label="대용 점수")
    plain = _client(tmp_path / "plain")

    with_label = labelled.get(f"/api/v1/backtests/{_completed_run(labelled, 'a')}/summary").json()
    without = plain.get(f"/api/v1/backtests/{_completed_run(plain, 'a')}/summary").json()

    assert with_label["data"]["label"] == "대용 점수"
    assert without["data"]["label"] is None
    assert with_label["conditions"]["environment_hash"] == without["conditions"]["environment_hash"]
    assert with_label["conditions"]["comparison_key"] != without["conditions"]["comparison_key"]


def test_a_data_label_longer_than_a_badge_stops_the_app_from_starting(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="data_label"):
        _client(tmp_path, equity_label="가" * 41)
