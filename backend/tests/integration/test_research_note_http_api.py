"""전략의 연구 기록 API — 결론 · 앱 밖 탐색 횟수 · 버전 판정을 적고 읽는다."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from strategy_workbench.bootstrap.facade.http import build_http_app

SOURCE = (
    Path(__file__).resolve().parent.parent
    / "fixtures"
    / "strategy_documents"
    / "quality_momentum.yaml"
).read_text(encoding="utf-8")


def _strategy_with_two_revisions(client: TestClient) -> str:
    created = client.post("/api/v1/strategy-documents", json={"source": SOURCE, "format": "yaml"})
    assert created.status_code == 201, created.text
    strategy_id = created.json()["strategy_id"]
    revised = client.post(
        f"/api/v1/strategy-documents/{strategy_id}/revisions",
        json={
            "source": SOURCE.replace("퀄리티 모멘텀", "퀄리티 모멘텀 2"),
            "format": "yaml",
            "expected_revision": 1,
        },
    )
    assert revised.status_code == 201, revised.text
    return strategy_id


def test_note_and_verdicts_round_trip_and_clear() -> None:
    client = TestClient(build_http_app())
    strategy_id = _strategy_with_two_revisions(client)
    base = f"/api/v1/strategies/{strategy_id}"

    empty = client.get(f"{base}/research-note")
    assert empty.status_code == 200
    assert empty.json() == {
        "strategy_id": strategy_id,
        "conclusion": None,
        "outside_trials": None,
        "updated_at": None,
        "verdicts": [],
    }

    written = client.put(
        f"{base}/research-note",
        json={"conclusion": "  보류 — 표본이 짧다  ", "outside_trials": 15000},
    )
    assert written.status_code == 200, written.text
    # 결론은 앞뒤 공백을 떼고 저장한다.
    assert written.json()["conclusion"] == "보류 — 표본이 짧다"
    assert written.json()["outside_trials"] == 15000
    assert written.json()["updated_at"] is not None

    assert (
        client.put(f"{base}/revisions/2/verdict", json={"verdict": "candidate"}).status_code == 200
    )
    judged = client.put(f"{base}/revisions/1/verdict", json={"verdict": "baseline"}).json()
    assert [(item["revision"], item["verdict"]) for item in judged["verdicts"]] == [
        (1, "baseline"),
        (2, "candidate"),
    ]

    cleared = client.put(f"{base}/revisions/1/verdict", json={"verdict": None}).json()
    assert [(item["revision"], item["verdict"]) for item in cleared["verdicts"]] == [
        (2, "candidate")
    ]
    # 결론만 비우면 횟수는 보낸 값 그대로 남는다(통째로 바꿔 적는다).
    kept = client.put(f"{base}/research-note", json={"conclusion": " ", "outside_trials": 15000})
    assert kept.json()["conclusion"] is None and kept.json()["outside_trials"] == 15000
    assert client.get(f"{base}/research-note").json() == kept.json()


def test_unknown_strategy_and_revision_are_not_found() -> None:
    client = TestClient(build_http_app())
    strategy_id = _strategy_with_two_revisions(client)

    for response in (
        client.get("/api/v1/strategies/missing/research-note"),
        client.put(
            "/api/v1/strategies/missing/research-note",
            json={"conclusion": "x", "outside_trials": None},
        ),
        client.put(
            f"/api/v1/strategies/{strategy_id}/revisions/3/verdict", json={"verdict": "rejected"}
        ),
    ):
        assert response.status_code == 404, response.text
        assert response.json()["detail"]["code"] == "strategy.not_found"
    # 없는 리비전의 판정은 남지 않는다.
    assert client.get(f"/api/v1/strategies/{strategy_id}/research-note").json()["verdicts"] == []


def test_out_of_range_values_are_rejected_with_the_field_and_nothing_is_stored() -> None:
    client = TestClient(build_http_app())
    strategy_id = _strategy_with_two_revisions(client)
    path = f"/api/v1/strategies/{strategy_id}/research-note"

    too_long = client.put(path, json={"conclusion": "가" * 301, "outside_trials": None})
    assert too_long.status_code == 422
    assert too_long.json()["detail"]["code"] == "strategy.research_note.conclusion_too_long"
    assert too_long.json()["detail"]["field"] == "conclusion"
    # 300자는 받는다(경계).
    assert (
        client.put(path, json={"conclusion": "가" * 300, "outside_trials": None}).status_code == 200
    )

    negative = client.put(path, json={"conclusion": None, "outside_trials": -1})
    assert negative.status_code == 422
    assert negative.json()["detail"]["code"] == "strategy.research_note.outside_trials_out_of_range"
    assert negative.json()["detail"]["field"] == "outside_trials"

    # 모양이 틀린 본문과 어휘 밖 판정도 코드가 붙는다.
    malformed = client.put(path, json={"conclusion": None, "outside_trials": "many"})
    assert malformed.status_code == 422
    assert malformed.json()["detail"]["code"] == "strategy.research_note.request_invalid"
    assert malformed.json()["detail"]["field"] == "outside_trials"
    unknown_verdict = client.put(
        f"/api/v1/strategies/{strategy_id}/revisions/1/verdict", json={"verdict": "winner"}
    )
    assert unknown_verdict.status_code == 422
    assert unknown_verdict.json()["detail"]["code"] == "strategy.research_note.request_invalid"

    # 거절된 요청은 앞서 저장한 값을 바꾸지 않는다.
    assert client.get(path).json()["conclusion"] == "가" * 300
