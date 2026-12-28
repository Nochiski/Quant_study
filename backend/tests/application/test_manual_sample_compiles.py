"""사용자 매뉴얼 1절의 첫 YAML 샘플이 현재 스키마로 깨끗이 compile되는지 고정한다.

스키마 1.0 → 1.1 전환 때 매뉴얼을 묶는 게이트가 없어 첫 실습 샘플이 조용히 낡았다(Phase 5 감사
DEFECT-P5X-002, #143 리뷰 회귀 방지 권고). 매뉴얼의 첫 ```yaml 블록을 그대로 뽑아 compile한다.
"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from strategy_workbench.adapters.outbound.document_codec.facade.codec import RuamelDocumentCodec
from strategy_workbench.application.strategy_authoring.facade.authoring import (
    CompileRequest,
    StrategyAuthoringService,
)
from strategy_workbench.application.strategy_authoring.facade.ports import SourceFormat
from strategy_workbench.bootstrap.facade.http import build_http_app
from strategy_workbench.domain.strategy._models import CURRENT_SCHEMA_VERSION

MANUAL = (
    Path(__file__).resolve().parents[3] / "docs" / "manual" / "strategy-workbench" / "README.md"
)


def _first_yaml_block(markdown: str) -> str:
    """1절("## 1.") 이후의 첫 ```yaml 블록.

    앞 절에 다른 YAML이 끼어도 대상이 바뀌지 않는다(#147 리뷰 P2-3).
    """
    section = markdown[markdown.index("\n## 1. ") :]
    blocks = re.findall(r"```yaml\n(.*?)```", section, re.S)
    assert blocks, "매뉴얼 1절에 ```yaml 블록이 없다"
    assert 'title: "사용자 매뉴얼 모멘텀"' in blocks[0], "1절 첫 블록이 실습 샘플이 아니다"
    return blocks[0]


def test_manual_first_sample_compiles_cleanly_on_the_current_schema() -> None:
    sample = _first_yaml_block(MANUAL.read_text(encoding="utf-8"))
    service = StrategyAuthoringService(
        RuamelDocumentCodec(),
        factor_registry_version="manual-test",
        dataset_snapshot_id=lambda: "manual-test",
    )
    compiled = service.compile(CompileRequest(sample, SourceFormat.YAML))
    assert list(compiled.diagnostics) == []
    assert compiled.spec is not None
    assert compiled.schema_version == CURRENT_SCHEMA_VERSION


def _exit_rules_sample() -> str:
    blocks = re.findall(r"```yaml\n(.*?)```", MANUAL.read_text(encoding="utf-8"), re.S)
    (sample,) = [block for block in blocks if "\nexit:\n" in block]
    return sample


def test_manual_exit_rules_sample_follows_its_note_on_the_practice_data() -> None:
    """청산 규칙 예시를 기본 앱(연습용 데이터의 필드 계약)으로 compile 한다.

    예시 위의 안내대로다: 그대로는 연습용 데이터에 없는 시가 필드 하나만 오류이고, 체결 기준가
    팩터를 빼면 경고와 함께 돈다.
    """
    client = TestClient(build_http_app())

    def diagnostics(source: str) -> list[tuple[str, str, str]]:
        compiled = client.post(
            "/api/v1/strategy-documents/compile", json={"source": source, "format": "yaml"}
        ).json()
        return [
            (item["severity"], item["code"], item["pointer"]) for item in compiled["diagnostics"]
        ]

    sample = _exit_rules_sample()
    assert [item for item in diagnostics(sample) if item[0] == "error"] == [
        ("error", "strategy.expression.field_missing", "/factors/2/graph/nodes/1")
    ], "연습용 데이터에는 `price.open` 이 없다"

    factor_start, factor_end = (
        sample.index("  - factor_id: fill_open"),
        sample.index("portfolio:\n"),
    )
    reference = "  execution_price_factor_id: fill_open\n"
    assert sample.count(reference) == 1
    without_execution_factor = (sample[:factor_start] + sample[factor_end:]).replace(reference, "")
    assert diagnostics(without_execution_factor) == [
        ("warning", "strategy.exit.factor_excluded", "/exit/price_factor_id"),
        (
            "warning",
            "strategy.exit.execution_price_factor_recommended",
            "/exit/execution_price_factor_id",
        ),
    ]


def test_manual_exit_rules_sample_compiles_and_only_reports_the_excluded_factors() -> None:
    """청산 규칙 절의 예시 문서도 낡지 않게 묶는다 — 오류가 없고 안내는 합성 제외뿐이다.

    예시는 권장 설정대로 체결 기준가 팩터를 적으므로 그 권장 warning 이 없어야 한다.
    """
    service = StrategyAuthoringService(
        RuamelDocumentCodec(),
        factor_registry_version="manual-test",
        dataset_snapshot_id=lambda: "manual-test",
    )

    compiled = service.compile(CompileRequest(_exit_rules_sample(), SourceFormat.YAML))

    assert [(item.code, item.pointer) for item in compiled.diagnostics] == [
        ("strategy.exit.factor_excluded", "/exit/price_factor_id"),
        ("strategy.exit.factor_excluded", "/exit/execution_price_factor_id"),
    ]
    assert compiled.spec is not None
    assert compiled.spec.exit.reentry_cooldown_sessions == 5
