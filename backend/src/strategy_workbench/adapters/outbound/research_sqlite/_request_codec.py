"""접수한 실행 요청(`BacktestRunSpec`) ↔ 저장 JSON.

전략 spec 은 두 번째 DTO 를 만들지 않고 domain 의 canonical JSON 과 hydrate 로 옮긴다
(`strategy_sqlite/_record_codec.py` 선례). canonical 표기에는 저장 정체성(`strategy_id`·
`revision`)이 빠지므로 옆에 따로 적는다. 나머지 칸(실행 설정·지표 창·저장 리비전 참조)은
HTTP 가 요청 본문을 읽을 때와 같은 dataclass 검증(pydantic `TypeAdapter`)으로 되읽어
`__post_init__` 불변식을 다시 탄다.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

from pydantic import TypeAdapter

from strategy_workbench.application.backtest_run.facade.ports import RetiredRunRequestError
from strategy_workbench.domain.backtest.facade.environment import RunEnvironment
from strategy_workbench.domain.backtest.facade.runs import BacktestRunSpec, InlineDraft
from strategy_workbench.domain.strategy.facade.document import (
    SUPPORTED_SCHEMA_VERSIONS,
    hydrate_strategy_document,
)
from strategy_workbench.domain.strategy.facade.specification import (
    ParameterValue,
    StrategyIdentity,
    StrategySpec,
    canonical_strategy_json,
)

from ._errors import ResearchStorageError

_RUN_SPEC = TypeAdapter(BacktestRunSpec)
# 저장 JSON 안 실행 구간의 경로. 원장 읽기가 요청을 다 풀지 않고 SQL `json_extract` 로 꺼낸다 —
# 형식의 정본이 이 codec 이라 경로도 여기 둔다(`encode_request` 의 `run_spec` 칸, #519 재리뷰).
RUN_ENVIRONMENT_PATH = "$.run_spec.environment"
RUN_PARAMETER_VALUES_PATH = "$.run_spec.parameter_values"
RUN_START_PATH = f"{RUN_ENVIRONMENT_PATH}.start"
RUN_END_PATH = f"{RUN_ENVIRONMENT_PATH}.end"
_RUN_ENVIRONMENT = TypeAdapter(RunEnvironment)
_PARAMETER_VALUES = TypeAdapter(dict[str, ParameterValue])


def encode_request(request: BacktestRunSpec) -> str:
    source = request.strategy_source
    draft = source if isinstance(source, InlineDraft) else None
    stripped = replace(request, strategy=None, strategy_source=None if draft else source)
    payload = {
        "run_spec": _RUN_SPEC.dump_python(stripped, mode="json"),
        "strategy": _encode_spec(request.strategy),
        "inline_draft": (
            None
            if draft is None
            else {"spec": _encode_spec(draft.spec), "source_hash": draft.source_hash}
        ),
    }
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, sort_keys=True)


def decode_request(text: str, *, run_id: str, legacy_spec: bool = False) -> BacktestRunSpec:
    try:
        payload = json.loads(text)
        # 실험의 구판 설계는 저장 리비전 기반 spec 자체를 담았다. 호환 읽기도 요청 codec이 맡는다.
        if legacy_spec:
            return _RUN_SPEC.validate_python(payload)
        request = _RUN_SPEC.validate_python(payload["run_spec"])
        draft = payload["inline_draft"]
        if draft is not None:
            request = replace(
                request,
                strategy_source=InlineDraft(
                    spec=_decode_spec(draft["spec"], run_id),
                    kind="inline_draft",
                    source_hash=draft["source_hash"],
                ),
            )
        strategy = payload["strategy"]
        return replace(
            request, strategy=None if strategy is None else _decode_spec(strategy, run_id)
        )
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        # pydantic `ValidationError` 도 `ValueError` 다.
        raise ResearchStorageError(
            f"stored backtest request failed integrity validation — run_id={run_id}: {error}"
        ) from error


def decode_environment(text: str | None, *, run_id: str) -> RunEnvironment | None:
    """저장 요청에서 `RUN_ENVIRONMENT_PATH` 로 꺼낸 실행 설정 JSON 을 읽는다.

    목록이 요청 전체(전략 spec 포함)를 풀지 않고 실행 조건만 읽을 때 쓴다. 실행 설정 없이 저장된
    옛 요청은 None 이다. 전략 spec 을 읽지 않으므로 은퇴한 판의 요청도 읽힌다.
    """
    if text is None:
        return None
    try:
        return _RUN_ENVIRONMENT.validate_json(text)
    except ValueError as error:
        raise ResearchStorageError(
            "stored backtest request environment failed integrity validation — "
            f"run_id={run_id}: {error}"
        ) from error


def decode_parameter_values(text: str | None, *, run_id: str) -> dict[str, ParameterValue]:
    """저장 요청에서 `RUN_PARAMETER_VALUES_PATH` 로 꺼낸 파라미터 값 JSON 을 읽는다.

    요청이 파라미터 값을 주지 않았으면(칸이 없거나 빈 객체) 빈 dict 다. 값의 뜻은 판정하지 않는다 —
    목록이 실행 조건을 견줄 때 쓰는 요청 원문이다.
    """
    if text is None:
        return {}
    try:
        return _PARAMETER_VALUES.validate_json(text)
    except ValueError as error:
        raise ResearchStorageError(
            "stored backtest request parameter values failed integrity validation — "
            f"run_id={run_id}: {error}"
        ) from error


def _encode_spec(spec: StrategySpec | None) -> dict[str, Any] | None:
    if spec is None:
        return None
    return {
        "strategy_id": spec.identity.strategy_id,
        "revision": spec.identity.revision,
        "canonical": canonical_strategy_json(spec),
    }


def _decode_spec(item: dict[str, Any], run_id: str) -> StrategySpec:
    canonical = item["canonical"]
    document = json.loads(canonical)
    version = document.get("schema_version") if isinstance(document, dict) else None
    if version not in SUPPORTED_SCHEMA_VERSIONS:
        # 손상이 아니라 은퇴한 판이다. 현재 판으로 올려 읽지 않는다(#313).
        raise RetiredRunRequestError(run_id, version)
    hydration = hydrate_strategy_document(
        document,
        identity=StrategyIdentity(item["strategy_id"], item["revision"]),
    )
    if not hydration.ok or hydration.spec is None:
        detail = ", ".join(f"{issue.code}@{issue.pointer}" for issue in hydration.issues[:5])
        raise ValueError(f"canonical strategy payload cannot hydrate — {detail}")
    if canonical_strategy_json(hydration.spec) != canonical:
        raise ValueError("stored strategy JSON is not canonical for its hydrated StrategySpec")
    return hydration.spec
