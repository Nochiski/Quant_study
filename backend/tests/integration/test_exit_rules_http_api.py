"""청산 규칙 구역(`exit`)이 문서에서 미리보기 · 백테스트 결과까지 같은 tape 로 이어진다(mock 원장).

규칙별 손계산은 `tests/domain/test_exit_holding_book.py`, 두 코어의 체결 세션은
`tests/integration/test_exit_rules_engine.py` 가 본다. 여기서는 HTTP 요청의 `exit` 가 그대로 읽혀
실제 팩터 평가 값으로 장부가 접히고, 실행된 체결이 그 tape 의 변경분 밖으로 나가지 않는지만 본다.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from strategy_workbench.bootstrap.facade.http import build_http_app
from tests.backtest_run_wait import wait_for_terminal_state
from tests.rust_core_guard import RUST_CORE

ENVIRONMENT = {"start": "2023-11-01", "end": "2024-01-12", "universe_id": "krx.common-stock"}


def _field_factor(factor_id: str, nodes: list[dict[str, Any]], output: str) -> dict[str, Any]:
    return {
        "factor_id": factor_id,
        "label": factor_id,
        "direction": "high",
        "weight": 1.0,
        "graph": {"nodes": nodes, "output_node_id": output},
    }


def _spec(client: TestClient, price_factor: dict[str, Any]) -> dict[str, Any]:
    """템플릿(알파 = 종가)에 가격 팩터와 청산 규칙을 더한 문서. mock 유니버스는 3종목이다."""
    spec = client.get("/api/v1/strategies/template").json()
    spec["factors"].append(price_factor)
    spec["portfolio"].update(
        {"selection_count": 3, "rebalance": "every_n_sessions", "rebalance_every_n_sessions": 1}
    )
    spec["exit"] = {
        "price_factor_id": price_factor["factor_id"],
        "stop_loss": 0.03,
        "max_holding_sessions": 5,
    }
    return spec


def _close_factor() -> dict[str, Any]:
    return _field_factor(
        "mark", [{"node_id": "close", "field_id": "price.close", "kind": "field"}], "close"
    )


@pytest.mark.parametrize("core", ["python", pytest.param("rust", marks=RUST_CORE)])
def test_executed_fills_stay_inside_the_changes_the_previewed_tape_ordered(core: str) -> None:
    client = TestClient(build_http_app())
    spec = _spec(client, _close_factor())

    preview = client.post(
        "/api/v1/portfolio/preview", json={"spec": spec, "environment": ENVIRONMENT}
    )
    assert preview.status_code == 200, preview.text
    frames = preview.json()["tape"]["frames"]
    ordered = {
        (frame["execution_on"], change["security_id"])
        for frame in frames
        for change in frame["changes"]
    }
    reasons = {
        reason
        for frame in frames
        for candidate in frame["candidates"]
        for reason in candidate["exclusion_reasons"]
    }
    assert {"exit_holding_period", "exit_stop_loss"} <= reasons, (
        "5세션 보유 상한과 3% 손절이 둘 다 실제로 걸리는 구간이어야 한다"
    )

    started = client.post(
        "/api/v1/backtests", json={"strategy": spec, "core": core, "environment": ENVIRONMENT}
    )
    assert started.status_code == 202, started.text
    run_id = started.json()["run"]["run_id"]
    assert wait_for_terminal_state(client, run_id)["status"] == "completed"
    result = client.get(f"/api/v1/backtests/{run_id}/result").json()

    assert result["manifest"]["target_tape_hash"] == preview.json()["tape"]["tape_hash"]
    fills = {(fill["session"], fill["security_id"]) for fill in result["artifacts"]["fills"]}
    assert fills and fills <= ordered
    assert {fill["side"] for fill in result["artifacts"]["fills"]} == {"buy", "sell"}


EMA_ENTRY_WITH_HOLDING_PERIOD = """\
schema_version: "1.2"
title: "지수이동평균 정배열 진입과 보유 기간 청산"
factors:
  - factor_id: ema_above
    label: "지수이동평균 정배열"
    direction: high
    graph:
      nodes:
        - kind: field
          node_id: adj_close
          field_id: price.adj_close
        - kind: time_series
          node_id: fast
          operator: ema
          input_node_id: adj_close
          window: 5
        - kind: field
          node_id: adj_close_2
          field_id: price.adj_close
        - kind: time_series
          node_id: slow
          operator: ema
          input_node_id: adj_close_2
          window: 20
        - kind: comparison
          node_id: above
          operator: gt
          left_node_id: fast
          right_node_id: slow
      output_node_id: above
  - factor_id: mark
    label: "수정 종가"
    direction: high
    graph:
      nodes:
        - kind: field
          node_id: adj_close
          field_id: price.adj_close
      output_node_id: adj_close
signal:
  normalization: none
  score_threshold: 0.5
portfolio:
  selection_count: 3
  rebalance: every_n_sessions
  rebalance_every_n_sessions: 1
exit:
  price_factor_id: mark
  max_holding_sessions: 5
"""


@pytest.mark.parametrize("core", ["python", pytest.param("rust", marks=RUST_CORE)])
def test_an_ema_entry_condition_with_a_holding_period_exit_compiles_and_runs(core: str) -> None:
    client = TestClient(build_http_app())
    compiled = client.post(
        "/api/v1/strategy-documents/compile",
        json={"source": EMA_ENTRY_WITH_HOLDING_PERIOD, "format": "yaml"},
    ).json()
    assert [item for item in compiled["diagnostics"] if item["severity"] == "error"] == []
    spec = compiled["spec"]

    preview = client.post(
        "/api/v1/portfolio/preview", json={"spec": spec, "environment": ENVIRONMENT}
    )
    assert preview.status_code == 200, preview.text
    frames = preview.json()["tape"]["frames"]
    entry_scores = {
        candidate["composite_score"]
        for frame in frames
        for candidate in frame["candidates"]
        if candidate["security_id"]
        in {change["security_id"] for change in frame["changes"] if change["weight"] > 0}
    }
    assert entry_scores == {1.0}, (
        "5세션 지수이동평균이 20세션 것보다 높은(비교 참 = 1) 종목만 점수 하한 0.5 를 넘어 진입한다"
    )
    reasons = {
        reason
        for frame in frames
        for candidate in frame["candidates"]
        for reason in candidate["exclusion_reasons"]
    }
    assert {"score_threshold", "exit_holding_period"} <= reasons, (
        "정배열이 아니라 못 든 종목과 5세션 보유 상한에 걸린 종목이 둘 다 있는 구간이어야 한다"
    )

    started = client.post(
        "/api/v1/backtests", json={"strategy": spec, "core": core, "environment": ENVIRONMENT}
    )
    assert started.status_code == 202, started.text
    run_id = started.json()["run"]["run_id"]
    assert wait_for_terminal_state(client, run_id)["status"] == "completed"
    result = client.get(f"/api/v1/backtests/{run_id}/result").json()

    assert result["manifest"]["target_tape_hash"] == preview.json()["tape"]["tape_hash"]
    assert {fill["side"] for fill in result["artifacts"]["fills"]} == {"buy", "sell"}


@pytest.mark.parametrize("core", ["python", pytest.param("rust", marks=RUST_CORE)])
def test_a_fully_invested_run_reports_the_entries_filled_short_of_their_order(core: str) -> None:
    client = TestClient(build_http_app())
    spec = _spec(client, _close_factor())
    spec["risk"].update({"max_name_weight": 1.0, "max_sector_weight": 1.0})
    frames = client.post(
        "/api/v1/portfolio/preview", json={"spec": spec, "environment": ENVIRONMENT}
    ).json()["tape"]["frames"]
    entries = sum(change["weight"] > 0 for frame in frames for change in frame["changes"])

    started = client.post(
        "/api/v1/backtests", json={"strategy": spec, "core": core, "environment": ENVIRONMENT}
    )
    run_id = started.json()["run"]["run_id"]
    assert wait_for_terminal_state(client, run_id)["status"] == "completed"
    warnings = client.get(f"/api/v1/backtests/{run_id}/result").json()["manifest"]["warnings"]

    (message,) = [
        item["message"] for item in warnings if item["code"] == "portfolio.entry_partially_filled"
    ]
    assert f"entries={entries} partially_filled=" in message, (
        "자리마다 1/3 씩 전액을 넣으면 판 대금이 새 자리 금액에 못 미치는 회전이 생긴다. 실행 "
        "결과는 계획의 진입 건수와 덜 체결된 건수를 경고로 싣는다"
    )


@pytest.mark.parametrize(
    ("missing", "refused"),
    [
        pytest.param("cross_sectional_median", True, id="같은 날 중앙값으로 채우기"),
        pytest.param("zero", True, id="0으로 채우기"),
        pytest.param("drop", False, id="그 종목을 빼기"),
        pytest.param("keep", False, id="빈 값 그대로 두기"),
    ],
)
def test_a_missing_policy_that_fills_is_refused_for_an_exit_strategy(
    missing: str, refused: bool
) -> None:
    """채우는 결측 처리는 청산 규칙이 값의 유무로 읽는 팩터까지 채운다.

    거래정지일의 체결 기준가(시가 결측)가 같은 날 다른 종목의 중앙값이나 0 으로 서면 정지 종목이
    거래된 것으로 판정되고 진입 기준가가 남의 값이 된다. 그래서 데이터를 읽기 전에 조합을 거절한다.
    """
    client = TestClient(build_http_app())
    spec = _spec(client, _close_factor())
    spec["exit"]["execution_price_factor_id"] = "mark"
    environment = {**ENVIRONMENT, "missing": missing}

    preview = client.post(
        "/api/v1/portfolio/preview", json={"spec": spec, "environment": environment}
    )
    started = client.post("/api/v1/backtests", json={"strategy": spec, "environment": environment})

    if not refused:
        assert (preview.status_code, started.status_code) == (200, 202), preview.text
        return
    for response in (preview, started):
        assert response.status_code == 422, response.text
        detail = response.json()["detail"]
        assert detail["code"] == "portfolio.strategy.invalid"
        (issue,) = detail["validation"]["issues"]
        assert (issue["code"], issue["path"], issue["severity"]) == (
            "strategy.exit.missing_policy_fills",
            "exit",
            "error",
        )
        assert issue["message"].startswith(
            "청산 규칙은 빈 팩터 값을 채우지 않는 결측 처리에서만 쓸 수 있습니다."
        )
        assert issue["message"].endswith(f"missing={missing!r}")


def test_a_filling_missing_policy_is_still_accepted_without_exit_rules() -> None:
    client = TestClient(build_http_app())
    spec = client.get("/api/v1/strategies/template").json()

    preview = client.post(
        "/api/v1/portfolio/preview",
        json={"spec": spec, "environment": {**ENVIRONMENT, "missing": "cross_sectional_median"}},
    )

    assert preview.status_code == 200, preview.text


def test_a_price_factor_that_is_not_a_price_level_is_a_coded_diagnostic() -> None:
    client = TestClient(build_http_app())
    negated = _field_factor(
        "mark",
        [
            {"node_id": "close", "field_id": "price.close", "kind": "field"},
            {"node_id": "minus_one", "value": -1.0, "kind": "constant"},
            {
                "node_id": "negated",
                "operator": "multiply",
                "left_node_id": "close",
                "right_node_id": "minus_one",
                "kind": "binary",
            },
        ],
        "negated",
    )

    response = client.post(
        "/api/v1/portfolio/preview",
        json={"spec": _spec(client, negated), "environment": ENVIRONMENT},
    )

    assert response.status_code == 422
    (issue,) = response.json()["detail"]["validation"]["issues"]
    assert (issue["code"], issue["path"]) == (
        "strategy.exit.price_not_positive",
        "exit.price_factor_id",
    )
    assert "price_factor_id='mark'" in issue["message"]


def test_trace_with_starting_holdings_is_refused_for_an_exit_strategy() -> None:
    client = TestClient(build_http_app())
    spec = _spec(client, _close_factor())
    frame = client.post(
        "/api/v1/portfolio/preview", json={"spec": spec, "environment": ENVIRONMENT}
    ).json()["tape"]["frames"][0]
    security_id = frame["targets"][0]["security_id"]
    request = {
        "strategy_source": {"kind": "inline_draft", "spec": spec},
        "environment": ENVIRONMENT,
        "as_of": frame["signal_as_of"],
        "security_ids": [security_id],
        "factor_id": "mark",
        "node_ids": ["close"],
    }

    flat = client.post("/api/v1/strategies/debug/trace", json={**request, "starting_holdings": []})
    seeded = client.post(
        "/api/v1/strategies/debug/trace",
        json={**request, "starting_holdings": [{"security_id": security_id, "weight": 0.1}]},
    )

    assert flat.status_code == 200, f"빈 시작 장부는 보유 유지 모드의 전제와 같다: {flat.text}"
    assert flat.json()["target"]["construction"][0]["estimated_order_delta"] == 0.1
    assert seeded.status_code == 422, seeded.text
    assert seeded.json()["detail"]["code"] == "trace.request.invalid"
    assert "청산 규칙이 있는 전략은 시작 보유를 받지 않습니다" in json.dumps(
        seeded.json(), ensure_ascii=False
    )


def test_a_holding_without_a_rank_in_the_frame_is_traced_without_an_invented_rank() -> None:
    client = TestClient(build_http_app())
    spec = _spec(client, _close_factor())
    spec["signal"].update({"normalization": "none", "score_threshold": 100_000.0})
    spec["exit"] = {"price_factor_id": "mark", "max_holding_sessions": 40}

    response = client.post(
        "/api/v1/strategies/debug/trace",
        json={
            "strategy_source": {"kind": "inline_draft", "spec": spec},
            "environment": ENVIRONMENT,
            "as_of": "2024-01-03",
            "security_ids": ["sec-005930-1"],
            "factor_id": "mark",
            "node_ids": ["close"],
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    (position,) = payload["target"]["targets"]
    (audit,) = payload["target"]["construction"]
    assert (audit["eligible"], audit["selected"]) == (False, True), (
        "알파(종가) 70,500 이 점수 하한 100,000 아래라 후보가 아니지만 보유 중이다"
    )
    assert (position["rank"], position["composite_score"]) == (None, 70_500.0)
    assert (audit["rank"], audit["composite_score"]) == (None, 70_500.0)
    assert [item["position"]["rank"] for item in payload["summary"]["targets"]][-1] is None, (
        "선정 종목 표는 순위가 없는 보유 종목을 뒤에 둔다"
    )
