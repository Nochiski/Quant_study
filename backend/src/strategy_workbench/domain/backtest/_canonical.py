from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, replace

from strategy_workbench.domain.canonical.facade.encoding import (
    canonical_json_hash,
)
from strategy_workbench.domain.strategy.facade.specification import (
    ParameterValue,
    strategy_spec_fields,
)

from ._models import BacktestRunSpec, ResolvedBacktestRunSpec, RunEnvironment

# 엔진 체결·자본·비용 규칙의 판본. 매니페스트 `engine_version` 과 실행 지문에 실린다. 두 코어의
# 체결 결과나 비용 규칙(법정 세율표·ADV·σ 창·충격 상한·척도 공식)을 바꾸는 PR 은 이 값을 올린다 —
# `tests/test_engine_rules_version.py` 가 규칙 digest 와 짝으로 고정한다(#335). 올리지 않으면 같은
# 지문으로 옛 규칙의 결과를 공유한다.
# v4(#342 DOMAIN-V2-02): 참여 한도의 ADV 는 거래대금이 있는 앞선 행 20개가 다 차야 주고, 워밍업은
# 40세션을 읽는다.
# v6: 정수 후보의 실제 장부 여력 검증과 비례 바스켓 최종 정수 예산 재판정.
# v7: 종목 bar와 독립적인 거래 달력으로 빈 세션의 DAY 취소·평가·판단을 보존한다.
# v8: 상장폐지로 끝난 보유를 상장 마지막 날의 다음 거래일에 마지막 종가로 정산한다(N-108).
ENGINE_RULES_VERSION = "backtest-engine-v8"


def backtest_run_fingerprint(
    spec: BacktestRunSpec | ResolvedBacktestRunSpec,
    *,
    data_snapshot_id: str,
    target_tape_hash: str,
    engine_version: str,
    metric_registry_version: str,
    factor_evaluation_version: str | None = None,
) -> str:
    """Identify every semantic input needed to reproduce one engine result."""
    # How the strategy was referenced (saved revision id/hash, client source hash) is
    # provenance, recorded in RunManifest.strategy_provenance; it is not an engine input.
    # 계열(`lineage_strategy_id`)도 출처 정보라 뺀다(검증 랩 spec D2).
    # 실행 설정(`run_spec.environment`)은 run_spec 안에 통째로 실려 지문을 가른다. 같은 전략을
    # 다른 기간·유니버스·비용으로 돌린 두 실행은 결과 캐시를 공유하지 않는다(spec D6).
    # 접수가 해소한 파라미터 값(`run_spec.parameter_values`)도 함께 실려 값마다 지문이 갈린다
    # (spec D4).
    payload = {
        "run_spec": _run_spec_fields(spec),
        "data_snapshot_id": data_snapshot_id,
        "target_tape_hash": target_tape_hash,
        "engine_version": engine_version,
        "metric_registry_version": metric_registry_version,
    }
    # 역사 지문은 키 자체가 없었다. 미상 판본에는 null도 추가하지 않는다.
    if factor_evaluation_version is not None:
        payload["factor_evaluation_version"] = factor_evaluation_version
    return canonical_json_hash(payload)


def fingerprint_run_spec(spec: BacktestRunSpec | ResolvedBacktestRunSpec) -> BacktestRunSpec:
    """실행 결과를 가르는 요청 칸만 남긴 spec — 실행 지문과 같은 입력 잇기가 이것을 비교한다.

    전략 출처·계열은 출처 정보이고, 지표 창의 표시 이름(`label`)은 화면이 지은 문자열이라
    뺀다(#335). 이 투영을 바꾸면 같은 입력 잇기와 시도 원장 계수가 갈리므로 판본 상향과 함께
    바꾼다.
    """
    # 기존 지문의 null 출처 키를 보존한다. 새 내부 DTO를 직접 asdict하면 과거 지문이 바뀐다.
    wire = spec.to_wire() if isinstance(spec, ResolvedBacktestRunSpec) else spec
    return replace(
        wire,
        strategy_source=None,
        lineage_strategy_id=None,
        metric_windows=tuple(replace(window, label=None) for window in spec.metric_windows),
    )


def run_input_key(spec: BacktestRunSpec | ResolvedBacktestRunSpec) -> str:
    """접수 때 아는 실행 입력의 해시 — 같은 입력 잇기(중복 실행 제거)의 기준.

    실행 지문에서 실행 뒤에야 아는 칸(target tape 해시)과 프로세스 안에서 고정인 칸(데이터 스냅샷·
    엔진 규칙·지표 레지스트리 판본)을 뺀 것이다. JSON 표기라 `1` 과 `True` 가 갈린다. 어댑터가
    프로세스 안에서 snapshot 을 바꾸게 되면 이 키와 팩터 회귀 캐시 키에 `data_snapshot_id` 를
    넣는다.
    """
    return canonical_json_hash(_run_spec_fields(spec))


def _run_spec_fields(
    spec: BacktestRunSpec | ResolvedBacktestRunSpec,
) -> dict[str, object]:
    """해시에 싣는 run spec. 전략은 `strategy_spec_fields` 로 실어 선택 구역의 빈 칸이 빠진다."""
    run_spec = fingerprint_run_spec(spec)
    fields = asdict(run_spec)
    if run_spec.strategy is not None:
        fields["strategy"] = strategy_spec_fields(run_spec.strategy)
    return fields


def environment_hash(environment: RunEnvironment) -> str:
    """실행 설정의 sha256. run manifest 가 `spec_hash` 와 나란히 기록하는 두 번째 축이다."""
    return canonical_json_hash(asdict(environment))


def run_comparison_key(
    environment: RunEnvironment,
    parameter_values: Mapping[str, ParameterValue],
    data_label: str | None = None,
    practice_data: bool = False,
) -> str:
    """숫자를 견줄 수 있는 실행끼리 묶는 키: 실행 설정 · 요청이 준 파라미터 값 · 데이터(이름표 ·
    연습용 여부)가 모두 같아야 같다.

    전략 문서 없이 요청만으로 낸다 — 파라미터를 문서 기본값으로 해소하지 않는다. 그래서 값을 적지
    않은 요청과 기본값을 그대로 적은 요청은 다른 키다. 같은 값인 실행을 못 묶을 수는 있어도 다른
    값을 한데 묶지 않는다(보수 쪽). 전략 버전은 키에 넣지 않는다 — 버전끼리 견주는 것이 쓰임이다.

    데이터 이름표(`RunDataSummary.label`)는 받은 원장이 아닌 데이터로 돈 실행에 붙고, 연습용
    데이터(`RunDataSummary.practice_data`)는 앱에 든 합성 데이터다. 둘 중 하나라도 다르면 같은 실행
    설정이어도 다른 데이터라 묶지 않는다 — 두 어댑터가 같은 유니버스 id 를 쓸 수 있다. 이름표 없이
    받은 원장으로 돈 실행의 키는 이 칸들이 생기기 전과 같다(칸을 넣지 않는다).
    """
    payload: dict[str, object] = {
        "environment": asdict(environment),
        "parameter_values": dict(parameter_values),
    }
    if data_label is not None:
        payload["data_label"] = data_label
    if practice_data:
        payload["practice_data"] = True
    return canonical_json_hash(payload)
