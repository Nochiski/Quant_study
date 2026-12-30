"""선정 미리보기 — 단계 · 조건을 지날 때마다 남는 종목 수가 실행 계획의 판정과 같은가."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from strategy_workbench.bootstrap.facade.http import build_http_app

_ENVIRONMENT = {"start": "2024-01-02", "end": "2024-12-30", "universe_id": "krx.common-stock"}
_PATH = "/api/v1/strategies/debug/selection-funnel"
_FILTERS = {
    "future_data",
    "missing_eligibility",
    "eligibility_failed",
    "eligibility_rank_cut",
    "regime_blocked",
    "liquidity_failed",
}


def _indicator(prefix: str, predicate: str) -> list[dict[str, Any]]:
    return [
        {"node_id": f"{prefix}_1", "kind": "constant", "value": 1},
        {"node_id": f"{prefix}_0", "kind": "constant", "value": 0},
        {
            "node_id": prefix,
            "kind": "conditional",
            "predicate_node_id": predicate,
            "true_node_id": f"{prefix}_1",
            "false_node_id": f"{prefix}_0",
        },
    ]


def _condition_spec(client: TestClient) -> dict[str, Any]:
    """조건 둘(5일선 > 20일선 · 종가 > 5일선)의 곱을 점수로 쓰는 전략."""
    spec = client.get("/api/v1/strategies/template").json()

    def average(node_id: str, window: int) -> dict[str, Any]:
        return {
            "node_id": node_id,
            "kind": "time_series",
            "operator": "mean",
            "input_node_id": "price",
            "window": window,
        }

    def greater(node_id: str, left: str, right: str) -> dict[str, Any]:
        return {
            "node_id": node_id,
            "kind": "comparison",
            "operator": "gt",
            "left_node_id": left,
            "right_node_id": right,
        }

    spec["factors"][0]["graph"] = {
        "nodes": [
            {"node_id": "price", "kind": "field", "field_id": "price.adj_close"},
            average("fast", 5),
            average("slow", 20),
            greater("trend", "fast", "slow"),
            greater("above", "price", "fast"),
            *_indicator("first", "trend"),
            *_indicator("second", "above"),
            {
                "node_id": "both",
                "kind": "binary",
                "operator": "multiply",
                "left_node_id": "first",
                "right_node_id": "second",
            },
        ],
        "output_node_id": "both",
    }
    spec["signal"] = dict(spec.get("signal") or {}, normalization="none")
    return spec


def _post(client: TestClient, spec: dict[str, Any]) -> dict[str, Any]:
    response = client.post(
        _PATH,
        json={
            "strategy_source": {"kind": "inline_draft", "spec": spec},
            "environment": _ENVIRONMENT,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _tape(client: TestClient, spec: dict[str, Any]) -> dict[str, Any]:
    preview = client.post(
        "/api/v1/portfolio/preview", json={"spec": spec, "environment": _ENVIRONMENT}
    )
    assert preview.status_code == 200, preview.text
    return preview.json()["tape"]


def test_stage_averages_are_the_frame_verdict_counts() -> None:
    client = TestClient(build_http_app())
    spec = client.get("/api/v1/strategies/template").json()
    tape = _tape(client, spec)

    payload = _post(client, spec)

    frames = tape["frames"]
    assert payload["target_tape_hash"] == tape["tape_hash"]
    assert payload["frame_count"] == payload["sampled_frames"] == len(frames) <= 60
    assert payload["holds_positions"] is False

    def average(count: Any) -> float:
        return sum(count(frame) for frame in frames) / len(frames)

    def members(frame: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            item
            for item in frame["candidates"]
            if "not_in_universe" not in item["exclusion_reasons"]
        ]

    assert payload["stages"] == {
        "universe": average(lambda frame: len(members(frame))),
        "filtered": average(
            lambda frame: sum(
                _FILTERS.isdisjoint(item["exclusion_reasons"]) for item in members(frame)
            )
        ),
        "scored": average(
            lambda frame: sum(
                (_FILTERS | {"missing_factor"}).isdisjoint(item["exclusion_reasons"])
                for item in members(frame)
            )
        ),
        # 점수 하한까지 지난 수는 순위에 든 수(`eligible`)와 같다.
        "above_threshold": average(lambda frame: sum(item["eligible"] for item in members(frame))),
        "selected": average(lambda frame: sum(item["selected"] for item in frame["candidates"])),
    }
    # 조건들의 곱이 아닌 팩터는 조건별 수가 없다.
    assert payload["conditions"] == [] and payload["condition_factor_id"] is None
    assert payload["condition_base"] is None


def test_condition_passes_shrink_in_declaration_order_and_end_at_the_score() -> None:
    client = TestClient(build_http_app())
    spec = _condition_spec(client)
    tape = _tape(client, spec)

    payload = _post(client, spec)

    assert payload["condition_factor_id"] == spec["factors"][0]["factor_id"]
    assert [item["node_id"] for item in payload["conditions"]] == ["trend", "above"]
    assert 0 < payload["condition_sampled_frames"] <= 12
    first, second = (item["passed"] for item in payload["conditions"])
    # 조건 표의 출발 수는 조건을 읽은 같은 표본의 「거르기 통과」다(단계 표와 표본이 다를 수 있다).
    assert second <= first <= payload["condition_base"]
    # 두 조건을 모두 지난 종목은 점수가 1 인 종목이다 — 같은 표본 프레임의 실행 계획 점수와 맞춘다.
    sampled = _sampled_frames(tape["frames"], payload["condition_sampled_frames"])
    scored_one = sum(
        sum(
            item["composite_score"] == 1
            and _FILTERS.isdisjoint(item["exclusion_reasons"])
            and "not_in_universe" not in item["exclusion_reasons"]
            for item in frame["candidates"]
        )
        for frame in sampled
    ) / len(sampled)
    assert second == scored_one


def _sampled_frames(frames: list[dict[str, Any]], count: int) -> list[dict[str, Any]]:
    """처음과 끝을 포함해 고르게 `count` 개(응답의 표본 규칙)."""
    if len(frames) <= count:
        return frames
    last = len(frames) - 1
    return [frames[round(index * last / (count - 1))] for index in range(count)]
