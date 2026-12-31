"""연구 기록 DB의 스키마 (검증 랩 spec D3).

전략 revision DB와 **다른 파일**이다. 저 쪽은 revision이 immutable이라 UPDATE/DELETE를 트리거로
막지만, 여기 run 은 상태가 바뀐다. 실험도 이 파일에 둔다.

## 버전

| 버전 | 바뀐 것 |
|---|---|
| 1 | 최초(V1-03): `backtest_runs` |
| 2 | 시도 원장(V1-05): `trial_ledger`·`lineage_merges`·`sealed_window_blocks` |
| 3 | 실험(V3-03): `experiments`·`experiment_attempts`·`experiment_selections` |
| 4 | 실험 대기열 조작(V3-04): `experiment_controls` |
| 5 | 워크포워드 창별 자동 선택(V3-05): `experiment_window_picks` |
| 6 | run 시작 시각(로드맵 M6 시간 추정): `backtest_run_starts` |
| 7 | 실험 조작 이력(로드맵 M6 감사 기록): `experiment_control_changes` |
| 8 | 실험을 만든 결과 실행(검증 랩 V5-02 튼튼한지 확인하기): `experiment_sources` |
| 9 | 합성 사전등록·모의 claim·관측 결과(실제 개봉 권위 없음) |
| 10 | 완료 run 의 머리 지표(목록 응답, 재설계 결정 1): `backtest_run_headlines` |
| 11 | 앱 홀드아웃 관문·V6 폐기(2026-11-05): v9 모의 표·`sealed_window_blocks` 를 지운다 |
| 12 | 개별종목차트의 선(#691): `chart_drawing` |
| 13 | 완료 run 의 데이터 요약(세션 수 · 연습용 데이터 여부): `backtest_run_data_summaries` |
| 14 | 완료 run 의 데이터 이름표: `backtest_run_data_labels` |

v1 에서 올린 파일의 기존 run 은 원장 행이 없어 어느 계열의 시도로도 세지 않는다. v5 에서 올린
파일의 기존 run 은 시작 시각이 없어 시간 추정의 근거가 되지 않는다. v9 에서 올린 파일의 기존 완료
run 은 머리 지표가 없어 목록에서 지표 칸이 비어 보인다(결과 화면은 그대로 읽힌다). v12 에서 올린
파일의 기존 완료 run 은 데이터 요약이 없어 목록에서 데이터 칸이 비어 보인다.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

from strategy_workbench.adapters.outbound.sqlite_store.facade.schema import (
    SchemaContract,
    SchemaUpgrade,
    ensure_schema,
)

from ._errors import ResearchStorageError

SCHEMA_VERSION = 14

# ASCII-ish "SWRS". 전략 DB("SWRK")·어시스턴트 DB("SWAI")와 달라야 세 파일을 서로 열지 않는다.
_APPLICATION_ID = 0x53575253

# `accepted_order` 는 rowid 별칭이라 넣을 때 비워 두면 접수 순서대로 커진다(행을 지우지 않는다).
# 상태·실패 코드 어휘는 domain(`RunStatus`·`RunFailureCode`)이 소유하고 읽을 때 검사한다 — DDL 에
# 두 번째 목록을 두면 코드가 늘 때마다 파일 판본을 올려야 한다.
V1_SCHEMA_OBJECTS: tuple[tuple[str, str, str], ...] = (
    (
        "table",
        "backtest_runs",
        """
        CREATE TABLE backtest_runs (
            accepted_order INTEGER PRIMARY KEY,
            run_id TEXT NOT NULL COLLATE BINARY CHECK (length(trim(run_id)) >= 1),
            status TEXT NOT NULL,
            progress REAL NOT NULL CHECK (
                typeof(progress) = 'real' AND progress BETWEEN 0 AND 1
            ),
            stage TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            error TEXT,
            error_code TEXT,
            artifact_sha256 TEXT CHECK (
                artifact_sha256 IS NULL OR length(artifact_sha256) = 64
            ),
            strategy_kind TEXT NOT NULL,
            spec_hash TEXT NOT NULL CHECK (length(spec_hash) = 64),
            schema_version TEXT NOT NULL,
            strategy_id TEXT COLLATE BINARY,
            revision INTEGER CHECK (
                revision IS NULL OR (typeof(revision) = 'integer' AND revision >= 1)
            ),
            source_hash TEXT,
            request_json TEXT NOT NULL
        )
        """,
    ),
    # UNIQUE 제약 대신 이름 있는 인덱스로 둔다. 제약이 만드는 `sqlite_autoindex_*` 는 DDL 이 없어
    # manifest 선언으로 적을 수 없다.
    (
        "index",
        "backtest_runs_run_id",
        "CREATE UNIQUE INDEX backtest_runs_run_id ON backtest_runs (run_id)",
    ),
    (
        "index",
        "backtest_runs_by_strategy",
        "CREATE INDEX backtest_runs_by_strategy ON backtest_runs (strategy_id, accepted_order)",
    ),
)


# `accepted_order` 로 run 한 줄에 원장 한 줄이다(rowid 별칭이라 자동 인덱스가 없다). 계열이 없는
# run(저장한 적 없는 초안)도 적고 N 에서 뺀다. 세션 샤프·판본은 완료 때 채운다.
_V2_ADDED_OBJECTS: tuple[tuple[str, str, str], ...] = (
    (
        "table",
        "trial_ledger",
        """
        CREATE TABLE trial_ledger (
            accepted_order INTEGER PRIMARY KEY REFERENCES backtest_runs (accepted_order),
            lineage_id TEXT COLLATE BINARY,
            trial_key TEXT NOT NULL CHECK (length(trial_key) = 64),
            session_sharpe REAL,
            metric_registry_version TEXT
        )
        """,
    ),
    (
        "index",
        "trial_ledger_by_lineage",
        "CREATE INDEX trial_ledger_by_lineage ON trial_ledger (lineage_id, accepted_order)",
    ),
    # 계열 합치기는 되돌릴 수 없고 한 계열은 한 번만 합쳐진다(합친 쪽은 남은 계열로 따라간다).
    (
        "table",
        "lineage_merges",
        """
        CREATE TABLE lineage_merges (
            merge_order INTEGER PRIMARY KEY,
            source_id TEXT NOT NULL COLLATE BINARY,
            target_id TEXT NOT NULL COLLATE BINARY CHECK (target_id <> source_id),
            merged_at TEXT NOT NULL
        )
        """,
    ),
    (
        "index",
        "lineage_merges_source",
        "CREATE UNIQUE INDEX lineage_merges_source ON lineage_merges (source_id)",
    ),
    # 봉인 원장의 "차단한 시도"(spec D11). 거절된 요청이라 run 이 없다.
    (
        "table",
        "sealed_window_blocks",
        """
        CREATE TABLE sealed_window_blocks (
            blocked_order INTEGER PRIMARY KEY,
            blocked_at TEXT NOT NULL,
            lineage_id TEXT COLLATE BINARY,
            trial_key TEXT NOT NULL CHECK (length(trial_key) = 64),
            spec_hash TEXT NOT NULL CHECK (length(spec_hash) = 64),
            start TEXT NOT NULL
        )
        """,
    ),
    (
        "index",
        "sealed_window_blocks_by_lineage",
        "CREATE INDEX sealed_window_blocks_by_lineage "
        "ON sealed_window_blocks (lineage_id, blocked_order)",
    ),
)

V2_SCHEMA_OBJECTS = V1_SCHEMA_OBJECTS + _V2_ADDED_OBJECTS

# 실험 설계(기반 요청·분할·해소된 그리드·창)는 만든 뒤 바뀌지 않아 JSON 한 칸에 둔다.
# trial 은 설계에서 다시 펴므로 행이 없다. attempt 는 실행에 배정되면 run_id, 접수가 거절되면
# 거절 코드와 문장만 싣고, 실행 상태는 적지 않는다(실행 기록에서 파생). run_id 는 같은 파일의
# `backtest_runs` 를 가리키지만 외래 키로 묶지 않는다 — 실행 기록은 실행 유스케이스의 저장소다.
_V3_ADDED_OBJECTS: tuple[tuple[str, str, str], ...] = (
    (
        "table",
        "experiments",
        """
        CREATE TABLE experiments (
            experiment_order INTEGER PRIMARY KEY,
            experiment_id TEXT NOT NULL COLLATE BINARY CHECK (length(trim(experiment_id)) >= 1),
            created_at TEXT NOT NULL,
            cancelled_at TEXT,
            design_json TEXT NOT NULL
        )
        """,
    ),
    (
        "index",
        "experiments_experiment_id",
        "CREATE UNIQUE INDEX experiments_experiment_id ON experiments (experiment_id)",
    ),
    (
        "table",
        "experiment_attempts",
        """
        CREATE TABLE experiment_attempts (
            attempt_order INTEGER PRIMARY KEY,
            experiment_order INTEGER NOT NULL REFERENCES experiments (experiment_order),
            trial_index INTEGER NOT NULL CHECK (
                typeof(trial_index) = 'integer' AND trial_index >= 0
            ),
            attempt INTEGER NOT NULL CHECK (typeof(attempt) = 'integer' AND attempt >= 1),
            created_at TEXT NOT NULL,
            run_id TEXT COLLATE BINARY,
            error_code TEXT,
            error TEXT,
            CHECK ((run_id IS NULL) <> (error_code IS NULL)),
            CHECK ((error_code IS NULL) = (error IS NULL))
        )
        """,
    ),
    (
        "index",
        "experiment_attempts_by_trial",
        "CREATE UNIQUE INDEX experiment_attempts_by_trial "
        "ON experiment_attempts (experiment_order, trial_index, attempt)",
    ),
    # 후보 선택 기록(spec D9)은 되돌릴 수 없고 쌓이기만 한다.
    (
        "table",
        "experiment_selections",
        """
        CREATE TABLE experiment_selections (
            selection_order INTEGER PRIMARY KEY,
            experiment_order INTEGER NOT NULL REFERENCES experiments (experiment_order),
            selection_json TEXT NOT NULL
        )
        """,
    ),
    (
        "index",
        "experiment_selections_by_experiment",
        "CREATE INDEX experiment_selections_by_experiment "
        "ON experiment_selections (experiment_order, selection_order)",
    ),
)

V3_SCHEMA_OBJECTS = V2_SCHEMA_OBJECTS + _V3_ADDED_OBJECTS

# 실험 단위 일시정지·우선순위(spec D6). 바꾼 적 없는 실험은 행이 없고 기본값(진행·1)이다.
_V4_ADDED_OBJECTS: tuple[tuple[str, str, str], ...] = (
    (
        "table",
        "experiment_controls",
        """
        CREATE TABLE experiment_controls (
            experiment_order INTEGER PRIMARY KEY REFERENCES experiments (experiment_order),
            paused INTEGER NOT NULL CHECK (paused IN (0, 1)),
            priority INTEGER NOT NULL CHECK (typeof(priority) = 'integer' AND priority >= 1)
        )
        """,
    ),
)

V4_SCHEMA_OBJECTS = V3_SCHEMA_OBJECTS + _V4_ADDED_OBJECTS

# 창마다 고른 칸과 그 검증 실행. 고를 칸이 없으면 칸·점수·실행이 모두 비고, 고른 칸이면 run_id 나
# 거절 코드·문장 하나만 싣는다(attempt 와 같은 규칙).
_V5_ADDED_OBJECTS: tuple[tuple[str, str, str], ...] = (
    (
        "table",
        "experiment_window_picks",
        """
        CREATE TABLE experiment_window_picks (
            pick_order INTEGER PRIMARY KEY,
            experiment_order INTEGER NOT NULL REFERENCES experiments (experiment_order),
            window_index INTEGER NOT NULL CHECK (
                typeof(window_index) = 'integer' AND window_index >= 0
            ),
            attempt INTEGER NOT NULL CHECK (typeof(attempt) = 'integer' AND attempt >= 1),
            trial_index INTEGER,
            train_sharpe REAL,
            created_at TEXT NOT NULL,
            run_id TEXT COLLATE BINARY,
            error_code TEXT,
            error TEXT,
            CHECK ((trial_index IS NULL) = (train_sharpe IS NULL)),
            CHECK (trial_index IS NOT NULL OR (run_id IS NULL AND error_code IS NULL)),
            CHECK (trial_index IS NULL OR ((run_id IS NULL) <> (error_code IS NULL))),
            CHECK ((error_code IS NULL) = (error IS NULL))
        )
        """,
    ),
    (
        "index",
        "experiment_window_picks_by_window",
        "CREATE UNIQUE INDEX experiment_window_picks_by_window "
        "ON experiment_window_picks (experiment_order, window_index, attempt)",
    ),
)

V5_SCHEMA_OBJECTS = V4_SCHEMA_OBJECTS + _V5_ADDED_OBJECTS

# run 이 처음 `running` 이 된 시각. `backtest_runs` 에 칸을 더하지 않고 곁 표로 둔다 — 칸을 더하면
# 올린 파일과 새 파일의 표 DDL 이 달라져 manifest 대조가 깨진다. 시작 전에 끝난 run 은 행이 없다.
_V6_ADDED_OBJECTS: tuple[tuple[str, str, str], ...] = (
    (
        "table",
        "backtest_run_starts",
        """
        CREATE TABLE backtest_run_starts (
            accepted_order INTEGER PRIMARY KEY REFERENCES backtest_runs (accepted_order),
            started_at TEXT NOT NULL
        )
        """,
    ),
)

V6_SCHEMA_OBJECTS = V5_SCHEMA_OBJECTS + _V6_ADDED_OBJECTS

# 실험 조작(일시정지·우선순위)을 바꿀 때마다 한 줄. `experiment_controls` 는 현재 값만 덮어쓰므로
# 감사 기록은 이 표가 정본이다. v7 이전에 바꾼 조작은 이력이 없다.
_V7_ADDED_OBJECTS: tuple[tuple[str, str, str], ...] = (
    (
        "table",
        "experiment_control_changes",
        """
        CREATE TABLE experiment_control_changes (
            change_order INTEGER PRIMARY KEY,
            experiment_order INTEGER NOT NULL REFERENCES experiments (experiment_order),
            changed_at TEXT NOT NULL,
            paused INTEGER NOT NULL CHECK (paused IN (0, 1)),
            priority INTEGER NOT NULL CHECK (typeof(priority) = 'integer' AND priority >= 1)
        )
        """,
    ),
)

V7_SCHEMA_OBJECTS = V6_SCHEMA_OBJECTS + _V7_ADDED_OBJECTS

# "튼튼한지 확인하기"가 만든 실험과 그 버튼이 있던 결과 실행. 결과 화면이 실행으로 실험을 찾는다.
# 설계 JSON 에 두지 않고 곁 표로 둬 실행 id 로 색인한다. 직접 만든 실험은 행이 없다.
_V8_ADDED_OBJECTS: tuple[tuple[str, str, str], ...] = (
    (
        "table",
        "experiment_sources",
        """
        CREATE TABLE experiment_sources (
            experiment_order INTEGER PRIMARY KEY REFERENCES experiments (experiment_order),
            source_run_id TEXT NOT NULL COLLATE BINARY CHECK (length(trim(source_run_id)) >= 1)
        )
        """,
    ),
    (
        "index",
        "experiment_sources_by_run",
        "CREATE INDEX experiment_sources_by_run ON experiment_sources (source_run_id)",
    ),
)

V8_SCHEMA_OBJECTS = V7_SCHEMA_OBJECTS + _V8_ADDED_OBJECTS


_V9_ADDED_OBJECTS: tuple[tuple[str, str, str], ...] = (
    (
        "table",
        "holdout_simulation_registrations",
        """
     CREATE TABLE holdout_simulation_registrations (
       registration_id TEXT NOT NULL, registration_hash TEXT NOT NULL,
       payload TEXT NOT NULL, payload_sha256 TEXT NOT NULL
     )""",
    ),
    (
        "trigger",
        "holdout_simulation_registrations_no_update",
        """
     CREATE TRIGGER holdout_simulation_registrations_no_update
     BEFORE UPDATE ON holdout_simulation_registrations BEGIN
       SELECT RAISE(ABORT, 'simulation registration is immutable'); END""",
    ),
    (
        "trigger",
        "holdout_simulation_registrations_no_delete",
        """
     CREATE TRIGGER holdout_simulation_registrations_no_delete
     BEFORE DELETE ON holdout_simulation_registrations BEGIN
       SELECT RAISE(ABORT, 'simulation registration is immutable'); END""",
    ),
    (
        "table",
        "holdout_simulation_claims",
        """
     CREATE TABLE holdout_simulation_claims (
       request_id TEXT NOT NULL,
       registration_id TEXT NOT NULL REFERENCES holdout_simulation_registrations(registration_id),
       registration_hash TEXT NOT NULL, namespace TEXT NOT NULL, window_id TEXT NOT NULL,
       claimed_at TEXT NOT NULL, status TEXT NOT NULL, completed_at TEXT
     )""",
    ),
    (
        "index",
        "holdout_simulation_window_once",
        """
     CREATE UNIQUE INDEX holdout_simulation_window_once
       ON holdout_simulation_claims(namespace, window_id)""",
    ),
    (
        "trigger",
        "holdout_simulation_claims_no_delete",
        """
     CREATE TRIGGER holdout_simulation_claims_no_delete BEFORE DELETE ON holdout_simulation_claims
     BEGIN SELECT RAISE(ABORT, 'simulation window consumption cannot be deleted'); END""",
    ),
    (
        "trigger",
        "holdout_simulation_claims_fixed_identity",
        """
     CREATE TRIGGER holdout_simulation_claims_fixed_identity
     BEFORE UPDATE OF request_id, registration_id, registration_hash, namespace, window_id,
                      claimed_at
     ON holdout_simulation_claims
     BEGIN SELECT RAISE(ABORT, 'simulation claim identity is immutable'); END""",
    ),
    (
        "table",
        "holdout_simulation_results",
        """
     CREATE TABLE holdout_simulation_results (
       request_id TEXT NOT NULL REFERENCES holdout_simulation_claims(request_id),
       payload TEXT NOT NULL, payload_sha256 TEXT NOT NULL
     )""",
    ),
)

_V9_ADDED_OBJECTS += (
    (
        "index",
        "holdout_simulation_registration_id",
        (
            "CREATE UNIQUE INDEX holdout_simulation_registration_id "
            "ON holdout_simulation_registrations(registration_id)"
        ),
    ),
    (
        "index",
        "holdout_simulation_request_id",
        (
            "CREATE UNIQUE INDEX holdout_simulation_request_id "
            "ON holdout_simulation_claims(request_id)"
        ),
    ),
    (
        "index",
        "holdout_simulation_result_id",
        (
            "CREATE UNIQUE INDEX holdout_simulation_result_id "
            "ON holdout_simulation_results(request_id)"
        ),
    ),
)

V9_SCHEMA_OBJECTS = V8_SCHEMA_OBJECTS + _V9_ADDED_OBJECTS

# 완료 run 의 머리 지표(FULL 범위 총수익률·샤프·최대 낙폭). 목록이 결과 파일을 열지 않고 읽는
# 투영이며, 완료 기록(`record_trial_result`, 완료 전이와 한 트랜잭션)에서 한 번 쓴다. 값이
# 없는(사용 불가) 지표는 NULL 이다.
_V10_ADDED_OBJECTS: tuple[tuple[str, str, str], ...] = (
    (
        "table",
        "backtest_run_headlines",
        """
        CREATE TABLE backtest_run_headlines (
            accepted_order INTEGER PRIMARY KEY REFERENCES backtest_runs (accepted_order),
            total_return REAL,
            sharpe REAL,
            max_drawdown REAL
        )
        """,
    ),
)

V10_SCHEMA_OBJECTS = V9_SCHEMA_OBJECTS + _V10_ADDED_OBJECTS

# v11 은 표를 지우기만 한다. 홀드아웃은 앱이 아니라 실험마다 사전등록 문서로 관리한다(2026-11-05
# 사용자 결정). 합성 모의 표에는 테스트가 만든 기록뿐이고, 봉인 원장의 차단 기록은 없어진 관문이
# 거절한 요청(결과 없음, N 밖)이라 옮길 곳이 없다. 자식 표부터 지운다 — 외래 키가 켜져 있으면 부모
# 표를 먼저 지울 때 자식 행이 막는다. 표의 트리거·인덱스는 표와 함께 지워진다.
_V11_DROPPED_TABLES: tuple[str, ...] = (
    "holdout_simulation_results",
    "holdout_simulation_claims",
    "holdout_simulation_registrations",
    "sealed_window_blocks",
)
V11_SCHEMA_OBJECTS = tuple(
    item
    for item in V10_SCHEMA_OBJECTS
    if not item[1].startswith(("holdout_simulation_", "sealed_window_blocks"))
)

# 개별종목차트의 선 하나 = 한 줄(설계 문서 4.7). 조회 키는 대상(종목·지수)이고 주기와 무관하게
# 그 대상의 선을 만든 순서로 읽는다. 기준점·레벨·자동 파라미터만 JSON 칸이고, 레벨 가격·중첩
# 같은 파생값은 싣지 않는다(기준점에서 다시 계산). 어휘(종류·출처·주기·판정)는 domain 이 소유하고
# 읽을 때 검사한다. 자동 기록 칸은 자동 선(source <> 'manual')에만 있다.
_V12_ADDED_OBJECTS: tuple[tuple[str, str, str], ...] = (
    (
        "table",
        "chart_drawing",
        """
        CREATE TABLE chart_drawing (
            drawing_order INTEGER PRIMARY KEY,
            line_id TEXT NOT NULL COLLATE BINARY CHECK (length(trim(line_id)) >= 1),
            instrument_kind TEXT NOT NULL,
            instrument_code TEXT NOT NULL COLLATE BINARY,
            timeframe TEXT NOT NULL,
            kind TEXT NOT NULL,
            source TEXT NOT NULL,
            anchors_json TEXT NOT NULL,
            levels_json TEXT,
            extend_right INTEGER NOT NULL CHECK (extend_right IN (0, 1)),
            memo TEXT NOT NULL,
            locked INTEGER NOT NULL CHECK (locked IN (0, 1)),
            visible INTEGER NOT NULL CHECK (visible IN (0, 1)),
            algorithm_version TEXT,
            params_json TEXT,
            regime_window_start TEXT,
            regime_window_end TEXT,
            regime_verdict TEXT,
            regime_strength REAL,
            regime_structure TEXT,
            chosen_by TEXT,
            window_source TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            CHECK ((source = 'manual') = (algorithm_version IS NULL))
        )
        """,
    ),
    (
        "index",
        "chart_drawing_line_id",
        "CREATE UNIQUE INDEX chart_drawing_line_id ON chart_drawing (line_id)",
    ),
    (
        "index",
        "chart_drawing_by_instrument",
        "CREATE INDEX chart_drawing_by_instrument "
        "ON chart_drawing (instrument_kind, instrument_code, drawing_order)",
    ),
)

V12_SCHEMA_OBJECTS = V11_SCHEMA_OBJECTS + _V12_ADDED_OBJECTS

# 완료 run 의 데이터 요약(세션 수 · 연습용 데이터 여부). 머리 지표처럼 목록이 결과 파일을 열지 않고
# 읽는 투영이고, 같은 완료 기록 트랜잭션에서 한 번 쓴다. 결과에 FULL 범위 지표가 없으면 행이 없다.
_V13_ADDED_OBJECTS: tuple[tuple[str, str, str], ...] = (
    (
        "table",
        "backtest_run_data_summaries",
        """
        CREATE TABLE backtest_run_data_summaries (
            accepted_order INTEGER PRIMARY KEY REFERENCES backtest_runs (accepted_order),
            sessions INTEGER NOT NULL CHECK (typeof(sessions) = 'integer' AND sessions >= 0),
            practice_data INTEGER NOT NULL CHECK (practice_data IN (0, 1))
        )
        """,
    ),
)

V13_SCHEMA_OBJECTS = V12_SCHEMA_OBJECTS + _V13_ADDED_OBJECTS

# 완료 run 의 데이터 이름표. 이름표를 준 설정으로 끝난 실행에만 행이 있다 — 데이터 요약과 같은 완료
# 기록 트랜잭션에서 한 번 쓴다.
_V14_ADDED_OBJECTS: tuple[tuple[str, str, str], ...] = (
    (
        "table",
        "backtest_run_data_labels",
        """
        CREATE TABLE backtest_run_data_labels (
            accepted_order INTEGER PRIMARY KEY REFERENCES backtest_runs (accepted_order),
            label TEXT NOT NULL CHECK (typeof(label) = 'text' AND length(label) > 0)
        )
        """,
    ),
)

V14_SCHEMA_OBJECTS = V13_SCHEMA_OBJECTS + _V14_ADDED_OBJECTS


def _added(objects: tuple[tuple[str, str, str], ...]) -> Callable[[sqlite3.Connection], None]:
    def apply(connection: sqlite3.Connection) -> None:
        for _object_type, _name, statement in objects:
            connection.execute(statement)

    return apply


def _upgrade_v10_to_v11(connection: sqlite3.Connection) -> None:
    for table in _V11_DROPPED_TABLES:
        connection.execute(f"DROP TABLE {table}")


def migrate_schema(connection: sqlite3.Connection) -> None:
    ensure_schema(
        connection,
        SchemaContract(
            label="research",
            application_id=_APPLICATION_ID,
            version=SCHEMA_VERSION,
            objects=V14_SCHEMA_OBJECTS,
            error=ResearchStorageError,
            upgrades=(
                SchemaUpgrade(1, V1_SCHEMA_OBJECTS, _added(_V2_ADDED_OBJECTS)),
                SchemaUpgrade(2, V2_SCHEMA_OBJECTS, _added(_V3_ADDED_OBJECTS)),
                SchemaUpgrade(3, V3_SCHEMA_OBJECTS, _added(_V4_ADDED_OBJECTS)),
                SchemaUpgrade(4, V4_SCHEMA_OBJECTS, _added(_V5_ADDED_OBJECTS)),
                SchemaUpgrade(5, V5_SCHEMA_OBJECTS, _added(_V6_ADDED_OBJECTS)),
                SchemaUpgrade(6, V6_SCHEMA_OBJECTS, _added(_V7_ADDED_OBJECTS)),
                SchemaUpgrade(7, V7_SCHEMA_OBJECTS, _added(_V8_ADDED_OBJECTS)),
                SchemaUpgrade(8, V8_SCHEMA_OBJECTS, _added(_V9_ADDED_OBJECTS)),
                SchemaUpgrade(9, V9_SCHEMA_OBJECTS, _added(_V10_ADDED_OBJECTS)),
                SchemaUpgrade(10, V10_SCHEMA_OBJECTS, _upgrade_v10_to_v11),
                SchemaUpgrade(11, V11_SCHEMA_OBJECTS, _added(_V12_ADDED_OBJECTS)),
                SchemaUpgrade(12, V12_SCHEMA_OBJECTS, _added(_V13_ADDED_OBJECTS)),
                SchemaUpgrade(13, V13_SCHEMA_OBJECTS, _added(_V14_ADDED_OBJECTS)),
            ),
        ),
    )
