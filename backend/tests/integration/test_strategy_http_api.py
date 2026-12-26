from __future__ import annotations

from fastapi.testclient import TestClient

from strategy_workbench.bootstrap.facade.http import build_http_app


def test_strategy_revision_flow_and_openapi_contract() -> None:
    client = TestClient(build_http_app())
    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    assert "StrategySpec" in openapi.json()["components"]["schemas"]

    template_response = client.get("/api/v1/strategies/template")
    assert template_response.status_code == 200
    draft = template_response.json()

    validation = client.post("/api/v1/strategies/validate", json=draft)
    assert validation.status_code == 200
    assert validation.json() == {"valid": True, "issues": []}

    created = client.post("/api/v1/strategies", json=draft)
    assert created.status_code == 201
    saved = created.json()
    strategy_id = saved["spec"]["identity"]["strategy_id"]
    assert saved["spec"]["identity"]["revision"] == 1
    assert len(saved["spec_hash"]) == 64

    revised_draft = saved["spec"] | {"title": "저변동성 전략"}
    revised = client.post(
        f"/api/v1/strategies/{strategy_id}/revisions",
        json={"expected_revision": 1, "spec": revised_draft},
    )
    assert revised.status_code == 201
    assert revised.json()["spec"]["identity"]["revision"] == 2
    assert (
        client.get(f"/api/v1/strategies/{strategy_id}?revision=1").json()["spec"]["title"]
        == "새 팩터 전략"
    )


def test_http_adapter_exposes_real_mock_equity_catalog() -> None:
    client = TestClient(build_http_app())
    response = client.get("/api/v1/equity/catalog")

    assert response.status_code == 200
    payload = response.json()
    assert payload["snapshot"]["source"] == "deterministic-memory-fixture"
    assert {field["field_id"] for field in payload["fields"]} >= {
        "price.close",
        "price.adj_close",
        "financial.book_equity",
        "classification.sector",
    }
    sector = next(
        field for field in payload["fields"] if field["field_id"] == "classification.sector"
    )
    assert sector["value_type"] == "category"
    assert payload["snapshot"]["point_in_time"] is True
    # 원주가·수정주가(이슈 #214), TTM 순이익(#212, P2-08 아이디어도 쓴다), 거래대금(P2-08),
    # 신용잔고율 분모 상장주식수(#234), 원장 필드 넷(#421), 최대주주 지분율(US-CS-19),
    # 선행 EPS 결산기 · FY2 · FY2 결산기(N-119) 포함
    assert payload["total"] == 21


def test_equity_catalog_filters_and_paginates_over_http() -> None:
    client = TestClient(build_http_app())

    response = client.get(
        "/api/v1/equity/catalog",
        params={"dataset_id": "price_daily", "page": 2, "page_size": 1},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    assert payload["page"] == 2
    assert payload["page_count"] == 4
    assert payload["fields"][0]["field_id"] == "price.market_cap"


def test_pit_panel_preview_never_exposes_a_future_revision() -> None:
    client = TestClient(build_http_app())
    body = {
        "query": {
            "start": "2024-01-04",
            "end": "2024-01-04",
            "security_ids": ["sec-005930-1"],
            "field_ids": ["consensus.forward_eps"],
            "lag_overrides": [],
        },
        "venue": "XKRX",
        "row_limit": 10,
        "column_limit": 10,
        "confirmed_warning_ids": [],
    }
    blocked = client.post("/api/v1/equity/panel/preview", json=body)
    assert blocked.status_code == 200
    warning_ids = [warning["warning_id"] for warning in blocked.json()["warnings"]]
    assert warning_ids == ["coverage_incomplete:consensus.forward_eps"]

    body["confirmed_warning_ids"] = warning_ids
    response = client.post("/api/v1/equity/panel/preview", json=body)

    assert response.status_code == 200
    payload = response.json()
    assert payload["confirmation_required"] is False
    assert [cell["value"] for cell in payload["panel"]["cells"]] == [5_000.0]
    assert 5_400.0 not in [cell["value"] for cell in payload["panel"]["cells"]]


def test_json_spec_api_keeps_label_required_while_document_defaults_apply() -> None:
    """의도된 비대칭(schema 1.1 S3): 문서 hydrate는 `label`을 factor_id로 채우지만, canonical
    payload만 받는 JSON spec API는 pydantic 모델대로 `label`을 요구한다. dataclass default가 있는
    `weight`·`data.market`·선택 섹션은 양쪽 모두 생략할 수 있다."""
    client = TestClient(build_http_app())
    template = client.get("/api/v1/strategies/template").json()

    without_label = {
        **template,
        "factors": [{k: v for k, v in template["factors"][0].items() if k != "label"}],
    }
    response = client.post("/api/v1/strategies/validate", json=without_label)
    assert response.status_code == 422, response.text
    assert any(error["loc"][-1] == "label" for error in response.json()["detail"])

    relaxed = {
        k: v
        for k, v in template.items()
        if k not in ("signal", "portfolio", "risk", "eligibility", "description")
    }
    relaxed["factors"] = [{k: v for k, v in template["factors"][0].items() if k != "weight"}]
    response = client.post("/api/v1/strategies/validate", json=relaxed)
    assert response.status_code == 200, response.text
    assert response.json()["valid"] is True
