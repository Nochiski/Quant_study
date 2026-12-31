"""전략 세션의 앱 밖 연구 API — CSV 를 붙이고, 줄을 가려 읽고, 곡선을 읽고, 지운다."""

from __future__ import annotations

from pathlib import Path
from typing import get_args

import pytest
from fastapi.testclient import TestClient

from strategy_workbench.adapters.inbound.http_api._outside_research_routes import _REJECTION_CODE
from strategy_workbench.application.strategy_design.facade.design import OutsideResearchRejection
from strategy_workbench.bootstrap.facade.http import build_http_app

SOURCE = (
    Path(__file__).resolve().parent.parent
    / "fixtures"
    / "strategy_documents"
    / "quality_momentum.yaml"
).read_text(encoding="utf-8")

# 색인을 함께 쓴 결과 표: 첫 머리 칸이 비어 있고, 빈 칸과 따옴표 안 쉼표가 있다.
TABLE = (
    "\ufeff,매도 조건,수익률,승률,메모\n"
    '0,"정배열 깨짐, 익절 5%",-0.066,0.60,\n'
    "1,40세션 보유,-0.0863,,짧다\n"
    "2,원안,-0.2261,0.17,\n"
)
CURVES = "date,원안,익절 5%\n2026-09-01,1.0,1.0\n2026-09-02,0.98,\n2026-09-03,0.95,1.01\n"


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    return TestClient(build_http_app(strategy_repository_path=tmp_path / "strategy.sqlite3"))


@pytest.fixture
def base(client: TestClient) -> str:
    created = client.post("/api/v1/strategy-documents", json={"source": SOURCE, "format": "yaml"})
    assert created.status_code == 201, created.text
    return f"/api/v1/strategies/{created.json()['strategy_id']}/outside-research"


def _import(client: TestClient, base: str, name: str, content: str) -> dict:
    response = client.post(base, json={"name": name, "content": content})
    assert response.status_code == 201, response.text
    return response.json()


def test_a_result_table_and_a_curve_file_are_told_apart_and_counted(
    client: TestClient, base: str
) -> None:
    assert client.get(base).json() == {"files": [], "table_rows": 0}

    table = _import(client, base, "  final_results.csv ", TABLE)
    curves = _import(client, base, "final_curves.csv", CURVES)

    assert (table["name"], table["kind"], table["row_count"]) == ("final_results.csv", "table", 3)
    # 이름 없는 첫 머리 칸은 자리 번호로 부른다. 빈 칸만 있는 열은 숫자 열이 아니다.
    assert table["columns"] == [
        {"name": "#1", "numeric": True},
        {"name": "매도 조건", "numeric": False},
        {"name": "수익률", "numeric": True},
        {"name": "승률", "numeric": True},
        {"name": "메모", "numeric": False},
    ]
    assert (curves["kind"], curves["row_count"]) == ("curves", 3)
    listing = client.get(base).json()
    assert [file["file_id"] for file in listing["files"]] == [table["file_id"], curves["file_id"]]
    # 곡선 파일의 줄은 변형 수가 아니라 날짜 수라 세지 않는다.
    assert listing["table_rows"] == 3


def test_rows_are_read_in_pages_and_sorted_with_blanks_last(client: TestClient, base: str) -> None:
    file_id = _import(client, base, "final_results.csv", TABLE)["file_id"]
    rows = f"{base}/{file_id}/rows"

    in_file_order = client.get(rows).json()
    best_first = client.get(rows, params={"sort_by": "수익률", "descending": True}).json()
    by_win_rate = client.get(rows, params={"sort_by": "승률"}).json()
    by_win_rate_desc = client.get(rows, params={"sort_by": "승률", "descending": True}).json()
    second_page = client.get(rows, params={"sort_by": "매도 조건", "offset": 1, "limit": 1}).json()

    # 칸은 가져온 글자 그대로다 — `0.60` 을 0.6 으로 바꿔 적지 않는다.
    assert in_file_order["rows"][0] == ["0", "정배열 깨짐, 익절 5%", "-0.066", "0.60", None]
    assert [row[2] for row in best_first["rows"]] == ["-0.066", "-0.0863", "-0.2261"]
    # 빈 칸은 어느 방향으로 가려도 맨 뒤다.
    assert [row[3] for row in by_win_rate["rows"]] == ["0.17", "0.60", None]
    assert [row[3] for row in by_win_rate_desc["rows"]] == ["0.60", "0.17", None]
    assert (second_page["offset"], [row[1] for row in second_page["rows"]]) == (1, ["원안"])
    assert second_page["file"]["row_count"] == 3


def test_codes_and_formatted_numbers_keep_their_text_and_still_sort_as_numbers(
    client: TestClient, base: str
) -> None:
    """종목코드처럼 숫자로 읽히는 글자를 숫자로 바꿔 적지 않는다. 가릴 때만 숫자로 견준다."""
    content = (
        "종목코드,수익률,거래대금,조합\n"
        "005930,0.60,1000,5_20\n"
        "000660,nan,20,10_60\n"
        "035420,9e-1,300,5_60\n"
        "051910,10,5,1_1\n"
    )
    file = _import(client, base, "codes.csv", content)
    rows = f"{base}/{file['file_id']}/rows"

    in_file_order = client.get(rows).json()["rows"]
    by_turnover = client.get(rows, params={"sort_by": "거래대금"}).json()["rows"]
    by_return = client.get(rows, params={"sort_by": "수익률", "descending": True}).json()["rows"]

    # 밑줄이 든 조합 이름은 `float()` 로는 읽히지만 숫자가 아니다.
    assert [column["numeric"] for column in file["columns"]] == [True, True, True, False]
    assert in_file_order == [
        ["005930", "0.60", "1000", "5_20"],
        ["000660", "nan", "20", "10_60"],
        ["035420", "9e-1", "300", "5_60"],
        ["051910", "10", "5", "1_1"],
    ]
    # 글자로 견주면 오름차순이 1000 · 20 · 300 · 5, 내림차순이 nan · 9e-1 · 10 · 0.60 이 된다.
    # 결측 표기는 글자 그대로 보이되 어느 방향이든 맨 뒤다.
    assert [row[2] for row in by_turnover] == ["5", "20", "300", "1000"]
    assert [row[1] for row in by_return] == ["10", "9e-1", "0.60", "nan"]


def test_curves_come_back_as_imported_with_gaps_left_empty(client: TestClient, base: str) -> None:
    table_id = _import(client, base, "final_results.csv", TABLE)["file_id"]
    curves_id = _import(client, base, "final_curves.csv", CURVES)["file_id"]

    curves = client.get(f"{base}/{curves_id}/curves", params={"column": ["익절 5%", "원안"]}).json()
    from_table = client.get(f"{base}/{table_id}/curves", params={"column": ["수익률"]})
    unknown = client.get(f"{base}/{curves_id}/curves", params={"column": ["없는 열"]})

    assert curves["sessions"] == ["2026-09-01", "2026-09-02", "2026-09-03"]
    assert curves["series"] == [
        {"name": "익절 5%", "values": [1.0, None, 1.01]},
        {"name": "원안", "values": [1.0, 0.98, 0.95]},
    ]
    assert from_table.status_code == 422
    assert from_table.json()["detail"]["code"] == "strategy.outside_research.not_curves"
    assert unknown.status_code == 422
    assert unknown.json()["detail"]["code"] == "strategy.outside_research.column_unknown"


@pytest.mark.parametrize(
    ("name", "content", "code"),
    [
        ("   ", TABLE, "strategy.outside_research.name_invalid"),
        ("a.csv", "규칙,수익률\n", "strategy.outside_research.empty"),
        ("a.csv", "규칙,규칙\n원안,1\n", "strategy.outside_research.duplicate_column"),
        ("a.csv", "규칙,수익률\n원안,1,2\n", "strategy.outside_research.ragged_row"),
        ("a.csv", "a\n" + "1\n" * 50_001, "strategy.outside_research.too_many_rows"),
        (
            "a.csv",
            ",".join(f"c{n}" for n in range(61)) + "\n" + ",".join("1" * 61) + "\n",
            "strategy.outside_research.too_many_columns",
        ),
        ("a.csv", "a\n" + "1" * 8_000_000, "strategy.outside_research.too_large"),
        # 닫히지 않은 따옴표 뒤가 csv 모듈의 한 칸 상한을 넘으면 읽기 자체가 실패한다.
        ("a.csv", 'a,b\n1,"oops\n' + "2,3\n" * 60_000, "strategy.outside_research.malformed"),
    ],
)
def test_a_file_that_breaks_a_rule_is_refused_and_not_stored(
    client: TestClient, base: str, name: str, content: str, code: str
) -> None:
    refused = client.post(base, json={"name": name, "content": content})

    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == code
    assert client.get(base).json()["files"] == []


def test_every_rejection_reason_has_an_error_code() -> None:
    assert set(_REJECTION_CODE) == set(get_args(OutsideResearchRejection))


@pytest.mark.parametrize(
    "content",
    [
        "date,원안\n2026-09-01,1.0\n2026-09-01,0.98\n",
        "date,원안\n2026-9-1,1.0\n2026-9-2,0.98\n",
        "date,원안\n20260901,1.0\n20260902,0.98\n",
    ],
)
def test_a_first_column_that_is_not_one_plain_date_per_row_is_a_result_table(
    client: TestClient, base: str, content: str
) -> None:
    assert _import(client, base, "a.csv", content)["kind"] == "table"


def test_curves_are_read_in_date_order_whatever_the_file_order(
    client: TestClient, base: str
) -> None:
    newest_first = "date,원안\n2026-09-03,0.95\n2026-09-01,1.0\n2026-09-02,0.98\n"
    file_id = _import(client, base, "curves.csv", newest_first)["file_id"]

    curves = client.get(f"{base}/{file_id}/curves", params={"column": ["원안"]}).json()

    assert curves["sessions"] == ["2026-09-01", "2026-09-02", "2026-09-03"]
    assert curves["series"] == [{"name": "원안", "values": [1.0, 0.98, 0.95]}]


def test_the_file_count_is_capped_and_a_deleted_file_frees_its_slot(
    client: TestClient, base: str
) -> None:
    ids = [_import(client, base, f"{n}.csv", "규칙,수익률\n원안,1\n")["file_id"] for n in range(30)]

    full = client.post(base, json={"name": "31.csv", "content": "규칙,수익률\n원안,1\n"})
    deleted = client.delete(f"{base}/{ids[0]}")
    again = client.delete(f"{base}/{ids[0]}")

    assert full.status_code == 422
    assert full.json()["detail"]["code"] == "strategy.outside_research.too_many_files"
    assert deleted.status_code == 204
    assert again.status_code == 404
    assert again.json()["detail"]["code"] == "strategy.outside_research.file_not_found"
    _import(client, base, "31.csv", "규칙,수익률\n원안,1\n")
    assert len(client.get(base).json()["files"]) == 30


def test_unknown_strategies_files_and_bodies_answer_with_codes(
    client: TestClient, base: str
) -> None:
    missing = "/api/v1/strategies/no-such-strategy/outside-research"

    assert client.get(missing).json()["detail"]["code"] == "strategy.not_found"
    assert (
        client.post(missing, json={"name": "a.csv", "content": TABLE}).json()["detail"]["code"]
        == "strategy.not_found"
    )
    rows = client.get(f"{base}/no-such-file/rows")
    assert (rows.status_code, rows.json()["detail"]["code"]) == (
        404,
        "strategy.outside_research.file_not_found",
    )
    malformed = client.post(base, json={"name": "a.csv"})
    assert (malformed.status_code, malformed.json()["detail"]["code"]) == (
        422,
        "strategy.outside_research.request_invalid",
    )
    file_id = _import(client, base, "final_results.csv", TABLE)["file_id"]
    unknown = client.get(f"{base}/{file_id}/rows", params={"sort_by": "없는 열"})
    assert unknown.json()["detail"]["code"] == "strategy.outside_research.column_unknown"
