"""대표 종목으로 확인 — 한 종목의 가격 눈금 지표선과 신호일별 판정이 실행 계획과 같은 값인가."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from strategy_workbench.bootstrap.facade.http import build_http_app

_ENVIRONMENT = {"start": "2024-01-02", "end": "2024-12-30", "universe_id": "krx.common-stock"}
_PATH = "/api/v1/strategies/debug/security-series"


def _spec_with_moving_averages(client: TestClient) -> dict[str, Any]:
    """조정 종가의 20일 지수이동평균 ÷ 60일 평균을 점수로 쓰는 전략."""
    spec = client.get("/api/v1/strategies/template").json()
    spec["factors"][0]["graph"] = {
        "nodes": [
            {"node_id": "price", "kind": "field", "field_id": "price.adj_close"},
            {
                "node_id": "fast",
                "kind": "time_series",
                "operator": "ema",
                "input_node_id": "price",
                "window": 20,
            },
            {
                "node_id": "slow",
                "kind": "time_series",
                "operator": "mean",
                "input_node_id": "price",
                "window": 60,
            },
            {
                "node_id": "ratio",
                "kind": "binary",
                "operator": "divide",
                "left_node_id": "fast",
                "right_node_id": "slow",
            },
        ],
        "output_node_id": "ratio",
    }
    return spec


def _request(spec: dict[str, Any], security_id: str) -> dict[str, Any]:
    return {
        "strategy_source": {"kind": "inline_draft", "spec": spec},
        "environment": _ENVIRONMENT,
        "security_id": security_id,
    }


def test_series_lines_and_decisions_match_the_executed_target_tape() -> None:
    client = TestClient(build_http_app())
    spec = _spec_with_moving_averages(client)
    preview = client.post(
        "/api/v1/portfolio/preview", json={"spec": spec, "environment": _ENVIRONMENT}
    )
    assert preview.status_code == 200, preview.text
    tape = preview.json()["tape"]
    security_id = tape["frames"][-1]["candidates"][0]["security_id"]

    response = client.post(_PATH, json=_request(spec, security_id))

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["target_tape_hash"] == tape["tape_hash"]
    assert payload["security"]["security_id"] == security_id
    # 연습용 데이터는 차트의 합성 봉과 맞지 않아 전략이 읽은 조정 가격 그대로 나간다.
    assert payload["price_scale"] == "adjusted"
    assert payload["price_field_id"] == "price.adj_close"
    assert [(line["node_id"], line["operator"], line["window"]) for line in payload["lines"]] == [
        ("fast", "ema", 20),
        ("slow", "mean", 60),
    ]
    dates = [point["as_of"] for point in payload["prices"]]
    assert dates == sorted(dates) and dates[0] >= _ENVIRONMENT["start"]
    for line in payload["lines"]:
        assert [point["as_of"] for point in line["points"]] == dates
    # 판정은 실행 계획 프레임에서 읽은 값이다 — 프레임마다 한 줄, 보유는 목표에 있고 없음.
    expected = []
    was_held = False
    for frame in tape["frames"]:
        held = any(target["security_id"] == security_id for target in frame["targets"])
        candidate = next(item for item in frame["candidates"] if item["security_id"] == security_id)
        change = "entry" if held and not was_held else "exit" if was_held and not held else None
        expected.append(
            {
                "signal_as_of": frame["signal_as_of"],
                "execution_on": frame["execution_on"],
                "held": held,
                "change": change,
                "eligible": candidate["eligible"],
                "selected": candidate["selected"],
                "rank": candidate["rank"],
                "exclusion_reasons": candidate["exclusion_reasons"],
            }
        )
        was_held = held
    assert payload["decisions"] == expected


def test_series_line_values_are_the_factor_node_values_on_the_trace_date() -> None:
    client = TestClient(build_http_app())
    spec = _spec_with_moving_averages(client)
    preview = client.post(
        "/api/v1/portfolio/preview", json={"spec": spec, "environment": _ENVIRONMENT}
    ).json()
    frame = preview["tape"]["frames"][-1]
    security_id = frame["candidates"][0]["security_id"]

    series = client.post(_PATH, json=_request(spec, security_id)).json()
    trace = client.post(
        "/api/v1/strategies/debug/trace",
        json={
            **_request(spec, security_id),
            "security_ids": [security_id],
            "factor_id": spec["factors"][0]["factor_id"],
            "as_of": frame["signal_as_of"],
            "node_ids": ["fast", "slow"],
        },
    )
    assert trace.status_code == 200, trace.text
    on_date = {row["node_id"]: row["value"] for row in trace.json()["trace"]["rows"]}

    for line in series["lines"]:
        point = next(item for item in line["points"] if item["as_of"] == frame["signal_as_of"])
        assert point["value"] == on_date[line["node_id"]]


def test_series_without_a_price_level_node_returns_decisions_only() -> None:
    client = TestClient(build_http_app())
    spec = client.get("/api/v1/strategies/template").json()
    preview = client.post(
        "/api/v1/portfolio/preview", json={"spec": spec, "environment": _ENVIRONMENT}
    ).json()
    security_id = preview["tape"]["frames"][-1]["candidates"][0]["security_id"]

    payload = client.post(_PATH, json=_request(spec, security_id)).json()

    assert payload["lines"] == [] and payload["prices"] == []
    assert payload["price_field_id"] is None
    assert len(payload["decisions"]) == len(preview["tape"]["frames"])


def test_series_rejects_an_unknown_security_with_a_coded_422() -> None:
    client = TestClient(build_http_app())
    spec = _spec_with_moving_averages(client)

    response = client.post(_PATH, json=_request(spec, "sec-999999-9"))

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "trace.request.invalid"


def test_series_ignores_a_level_node_the_output_does_not_reach() -> None:
    """출력에 닿지 않는 이동평균 노드가 남은 전략도 미리보기처럼 받아들인다(500 이 아니다)."""
    client = TestClient(build_http_app())
    spec = _spec_with_moving_averages(client)
    graph = spec["factors"][0]["graph"]
    graph["nodes"].append(
        {
            "node_id": "dead",
            "kind": "time_series",
            "operator": "mean",
            "input_node_id": "price",
            "window": 120,
        }
    )
    preview = client.post(
        "/api/v1/portfolio/preview", json={"spec": spec, "environment": _ENVIRONMENT}
    )
    assert preview.status_code == 200, preview.text
    security_id = preview.json()["tape"]["frames"][-1]["candidates"][0]["security_id"]

    response = client.post(_PATH, json=_request(spec, security_id))

    assert response.status_code == 200, response.text
    assert [line["node_id"] for line in response.json()["lines"]] == ["fast", "slow"]
