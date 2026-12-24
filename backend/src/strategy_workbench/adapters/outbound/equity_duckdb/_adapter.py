"""`EquityDuckdbAdapter` — equity 층 parquet·카탈로그 위에서 워크벤치 5포트를 답한다 (S21 본판).

범위(EQUITY_WORKFLOW §3-5 · FIELD_MAP §2·§3): 선언표 `_specs.py` 가 내는 field_id 전부. 이 빌드에
원천 테이블이 있는 것만 `list_fields()` 에 오르고, 나머지(FIELD_MAP 42 중 미지원·미확인)는 목록
밖이며 질의하면 `INVALID_QUERY`(detail 에 `unavailable` + 사유)다 — mock 값으로 대신하지 않는다.
`RawObservationPort` 가 본체이고, 같은 패널 코어 위에
`EquityDataPort`(`snapshot`·`list_fields`·`load_universe`·`load_panel`), `FactorMetadataPort`,
`BacktestDataPort` 를 올렸다 — 컨테이너(`build_container`)와 백테스트
파이프라인이 다섯을 다 요구한다.

**필드별 분기가 없다.** (원천, 컬럼식, 축 변환, 랙, 결측 규칙)은 전부 `_specs.SOURCE_SPECS` ·
`_specs.FIELD_SPECS` 의 데이터이고 이 모듈은 그 표를 SQL 과 셀 조회로 해석한다. 두 가지 읽는
방식만 있다(`SourceMode`):
  `GRID`   (ticker, session) 격자 행. 랙 n = 정확히 n 세션 전 행, 없으면 셀 없음(합성 금지).
           격자 셀에 원장 행이 둘 이상 올 수 있는 원천(`flow_daily` — grain 에 `src` 가 든다)은
           선언된 `pick_order` 로 한 행을 결정적으로 고른다(값을 섞지 않는다).
  `LATEST` `available_date` 축 관측. 셀 = 컷오프(as_of 에서 n 세션 전 거래일) 이하의 마지막 관측
           이고 `available_date` 는 그 관측의 공개일이다. 관측이 없으면 셀 없음.
값이 있으면 `CellKind.OBSERVED`, 없으면 격자 3테이블(S08~S10)의 `fill_kind.kind` 가 말하는 종류
(`_FILL_KIND_TO_CELL`: not_collected → NOT_COLLECTED, 나머지 → MISSING)이고 `fill_kind` 축이 없는
원천은 MISSING 이다. 원천이 행을 뺀 칸(`src_omitted`)이 그날 0 인 원천
(`SourceSpec.omitted_is_zero`)은 그 칸을 값 0 의 SOURCE_OMITTED_ZERO 로 낸다(#371). 원장 뷰가 일부러
가린 행(`SourceSpec.masked_expr`)은 MASKED 다(#298).
`load_panel` 과 `RawObservationPort` 가 같은 `_Observed.kind` 를 쓴다(둘의 셀 집합·값·공개일·kind
가 계약상 같아야 한다).

어휘(FIELD_MAP §1): `security_id = {ticker}:{span_seq}` · `market = 'KRX'` · `venue = 'XKRX'` ·
`universe_id` 는 `universe_policy` 의 행(`krx.` || policy)이고 술어(`predicate`)를 `universe_daily`
위에서 AND 로 평가해 종목 집합·`universe_member` 를 만든다(정책표 driven, 하드코딩 없음).

PIT: 모든 셀은 `available_date ≤ as_of` 다. 랙은 컬럼군별 상수(`SourceSpec.lag_sessions`, 근거는
`lag_basis`)이고 `dataset_profile`(S19)이 오면 프로필 값으로 바꾼다. 창 독립: `GRID` 는 (security,
date) 의 값, `LATEST` 는 (security, cutoff) 의 값이라 질의 창을 바꿔도 같은 셀은 같다.

`price.adj_close` = **전방 조정**(결정 09-05): S23 표 `price_adj_daily` 의 값이다. 원주가 × 그날까지
공개·적용된 계수의 누적 share_factor 이고, 종목의 첫 관측 수준을 고정하고 사건마다 이후 가격을
올린다(삼성전자 2018-05-03 2,650,000 그대로, 05-04 51,900 × 50 = 2,595,000). 값은 (security, date)
의 순수 함수라 창·as_of 에 무관하다. 워크벤치는 그 표를 **조정 공백 적용일 행만 가린 원장 뷰
`v_adj_close`** 로 읽는다(#220) — 원장이 그날 사건을 접지 못한 행(기준가 재설정일에 늦게 공개된
계수·가격 축까지 미해결인 기준가 재설정)은 결측이다. 가격 전용 보정으로 해결된 행은 가리지 않는다.
S23 은 카탈로그가 낡으면 조정가가 통째로 unavailable
이 되는 것을 피하려고 표를 만들었지만, 가림 규칙을 뷰가 소유하므로 워크벤치는 다시 카탈로그에
기댄다. 낡으면 원천을 뺀다(fail-closed) — 표로 돌아가 읽으면 가린 공백이 조용히 다시 열린다. 표
자체는 parquet 소비자를 위해 그대로 있다.

법인 축 테이블(`fin_std`·`dividend_event`·`holder_daily`)은 티커 컬럼이 없어 `corp_ticker` 로
전개하고 **한 법인의 종류주 티커 전부가 같은 값**을 받는다(`_specs` 모듈 docstring). `corp_ticker`
는 시점축 없는 현재 스냅샷이다.

`load_universe` 는 정책 미적용(`krx.all`) — 그날 `universe_daily` 에 있는 전 종목(ETF·우선주 포함,
생존편향 방지). 팩터 계산은 RawObservationPort를 읽는 공용 파이프라인이 소유한다.
`load_backtest_dataset` 은 원주가 bar(`price_kind='reference'` 행·GAP-14 행·저녁 잠정 행 미방출,
경고로 **각각** 건수 기록) + `security_span` 구간 + `adj_factor` factor_ok 행(S07 과 같은 유형
매핑) + 원장이 접지 못한 층 이동(카탈로그 뷰 `v_unfolded_event` 의 `factor_ok` 거짓 행 — 적용일
KRX 기준가 비로 수량을 바꾸는 분할·병합, 사건마다 경고, #369)이다. `adj_factor` 가 없거나 그 뷰를
읽을 수 없는 카탈로그면 예외다 — 분할 구간을 사건 없이 돌리는 백테스트는 조용히 틀린다.
저녁 잠정 행(`basis='evening'`, 규칙 e1.15.0)은 KRX 확정 전 키움 종가라 확정 행과 한 카운터에
섞지 않는다: "그날 데이터가 깨졌다"(`invalid_bars`)와 "잠정이라 뺐다"(`n_provisional`)는 다른
사실이다.
창 안 마지막 bar 뒤의 사건(정지 중 감자 뒤 상폐)은 엔진이 정산 못 하므로 빼고 경고로 남긴다.

duckdb 는 backend optional extra `equity` 다(`uv sync --extra equity`). 어댑터 생성 시 지연 import
하고 없으면 `EquityDuckdbSetupError` 로 알린다.

사용자에게 가는 문장(포트 결과 `detail`, 원천을 뺀 사유, `snapshot().source`, 질의 중 예외)에는 서버
경로를 싣지 않는다 — preview·trace 422 와 run `error` 로 그대로 나간다. 루트·카탈로그 경로는 운영자
채널인 부팅 예외와 경고 로그에만 남긴다(#163).
"""

from __future__ import annotations

import json
import logging
import re
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from threading import Event, Thread
from typing import TYPE_CHECKING, TypeVar

from strategy_workbench.application.backtest_run.facade.ports import (
    BacktestDataNotReadyError,
    BacktestDataQuery,
    BacktestDataset,
    BacktestDataUnavailableError,
    CorporateActionRecord,
    DelistingRecord,
    InvalidBarRecord,
    MarketBarRecord,
    MarketIndexCloses,
    UniverseMembershipRecord,
)
from strategy_workbench.application.factor_research.facade.ports import (
    FactorMetadataSnapshot,
)
from strategy_workbench.application.market_overview.facade.overview import SectorSnapshot
from strategy_workbench.application.portfolio_design.facade.ports import (
    RawFieldValue,
    RawObservation,
    RawObservationQuery,
    RawObservationSet,
    RawPanel,
)
from strategy_workbench.application.stock_chart.facade.ports import (
    ChartHistory,
    ChartInstrument,
    InstrumentRef,
)
from strategy_workbench.domain.backtest.facade.runs import DataWarning, WarningSeverity
from strategy_workbench.domain.equity.facade.research_data import (
    CellKind,
    DataLoadStatus,
    DatasetFieldProfile,
    DatasetRevision,
    DataSnapshot,
    FieldCoverageCapability,
    ResearchPanelCell,
    ResearchPanelQuery,
    ResearchPanelResult,
    SecurityRef,
    UniverseDefinition,
    UniverseHistoryQuery,
    UniverseHistoryResult,
    UniversePoint,
    describe_universe,
    field_contract_snapshot_id,
    field_group,
)
from strategy_workbench.domain.factor.facade.expression import (
    FieldMetadata,
    field_metadata,
)
from strategy_workbench.domain.market.facade.market import FlowDay, IndexBar

from ._source import (
    CATALOG_REBUILD,
    LEDGER_SYNC,
    CatalogState,
    EquityDuckdbSetupError,
    TableBuild,
    read_catalog,
    resolve_table,
    snapshot_id,
    table_builds,
    unreadable_catalog,
)
from ._specs import (
    CALENDAR_TABLE,
    CORP_TICKER_TABLE,
    FACTOR_TABLE,
    FIELD_BY_ID,
    FIELD_NOT_IN_LEDGER,
    FIELD_NOT_PROVIDED,
    FIELD_SPECS,
    INDEX_TABLE,
    POLICY_TABLE,
    PRICE_TABLE,
    PROFILE_TABLE,
    REQUIRED_TABLES,
    SECURITY_TABLE,
    SOURCE_BY_NAME,
    SOURCE_SPECS,
    SPAN_TABLE,
    UNFOLDED_MACRO,
    UNIVERSE_TABLE,
    UNSUPPORTED_FIELDS,
    FieldSpec,
    Reduce,
    SourceAxis,
    SourceMode,
    SourceSpec,
)

if TYPE_CHECKING:
    import duckdb

logger = logging.getLogger(__name__)
_T = TypeVar("_T")

MARKET = "KRX"
VENUE = "XKRX"
SCHEMA_VERSION = "equity-v1.2"
SECURITY_ID_SEP = ":"
_CHECKPOINT_ROWS = 256  # 취소 체크포인트 간격(행) — 포트의 `_CHECKPOINT_BATCH` 와 같은 크기
# duckdb 질의 동안 감시 스레드가 checkpoint 를 부르는 간격(초). 질의 하나는 나눌 수 없어 행 단위
# checkpoint 가 닿지 않는다(#160).
_INTERRUPT_POLL_SECONDS = 0.1
# 종목·법인 목록을 질의에 넘기는 자리. 짝이 되는 파라미터는 `_keys_param` 이 만든다. duckdb Python
# 클라이언트(1.5)는 리스트 파라미터를 원소마다 변환하며 pandas 가 없으면 원소마다 import 를 다시
# 시도해, 2천 종목 목록 하나에 약 2초를 쓴다 — 질의가 돌기 전이라 interrupt 로도 끊지 못한다(#160).
# JSON 문자열 하나로 넘기고 SQL 안에서 푼다(같은 목록 약 0.01초).
_KEYS_SQL = """unnest(from_json(?, '["VARCHAR"]'))"""
# 원시 로딩 진행 구간 경계(이슈 #162). 실데이터 4년 구간 실측(질의 약 7초, 격자 행 조립 약 16초,
# 관측 조립 약 17.5초, 생성 시 계약 검증 약 4초) 비율을 따른다.
_GRID_FETCHED = 0.3  # 격자 안: 질의·fetchall 완료
_LOAD_PANEL_END = 0.52  # 격자·LATEST 원천 완료
_LOAD_ROWS_END = 0.905  # 관측 조립 완료
_LOAD_SORTED = 0.91  # 정렬 완료, 이후 생성 시 계약 검증
REFERENCE_KIND = "reference"
# `price_daily.basis`(규칙 e1.15.0) — 'krx' 확정 / 'evening' 저녁 잠정(키움 종가·거래량만, OHL
# NULL). 옛 판 루트(e1.5.0 등)에는 컬럼 자체가 없고 그때는 전 행이 확정이다.
BASIS_COLUMN = "basis"
CONFIRMED_BASIS = "krx"
# adj_factor.event_type → 커널 CorporateActionType 값. ok 행은 전부 시총 불변이라 주식수 증가는
# split, 감소는 reverse_split 로 보내 수량이 조정되게 한다. 원장 소비자 계약 EG-C ④
# (`database/src/equity/contract.py`)가 서버 빌드마다 이 어댑터의 사건을 `adj_factor` 와 대조한다.
EVENT_TYPE_MAP: dict[str, str] = {
    "split": "split",
    "bonus": "split",
    "reverse_split": "reverse_split",
    "capred": "reverse_split",
}
# S06-2 의 KRX 기준가 원천이 만든 사건 — `corp_event` 에 없어 유형을 모른다(기준가 변화 + 같은 날
# 주식수 변화, 시총 불변). 방향은 share_factor 가 정한다: > 1 → split, < 1 → reverse_split
# (서버 factor_ok 55행). 어휘 밖 ok 행은 run 을 멈추므로 원장이 새 유형을 내면 EG-C ④ 가 먼저
# 잡는다.
# `unknown_price_only`(기준가만 변화)는 항상 factor_ok=false 라 여기 오지 않고, ok 로 실려 오면
# 어휘 밖이 맞다 — 시총 불변이 아닌 사건을 분할로 적용하면 안 된다.
RATIO_DIRECTED_EVENT_TYPES: frozenset[str] = frozenset({"unknown_krx"})
# 카탈로그 매크로 본문이 읽는 parquet 목록. duckdb 는 본문을 정규화해 목록은
# `read_parquet(main.list_value('<절대경로>', ...), ...)`, 파일 하나는 문자열 그대로 돌려준다. 필드
# 계약 판은 이 자리를 테이블 이름으로 바꿔, 기계마다 다른 경로와 파티션 수를 빼고 규칙만 해시한다
# (#235). parquet 경로가 아닌 문자열 목록(값 필터 등)은 규칙이라 그대로 둔다.
_PARQUET_PATH = r"'(?:[^']|'')*\.parquet'"
_PARQUET_LIST = re.compile(
    rf"main\.list_value\(\s*{_PARQUET_PATH}(?:\s*,\s*{_PARQUET_PATH})*\s*\)|{_PARQUET_PATH}"
)
_PARQUET_TABLE = re.compile(r"[\\/]([^\\/]+)[\\/]v=[^\\/]+[\\/]")
_TICKER_RE = re.compile(r"^[0-9A-Za-z]{1,12}$")
# equity 격자 3테이블(S08~S10)의 `fill_kind.kind` → 워크벤치 `CellKind`. 정본 어휘는
# `database/src/equity/model.py::FILL_KINDS` 이고 원천별 대응은 FIELD_MAP §1 「결측 어휘」다.
# `src_omitted` 는 여기서 MISSING 이다 — 그 칸이 그날 0 인 원천(`SourceSpec.omitted_is_zero`)만
# `_cell_kind` 가 SOURCE_OMITTED_ZERO 로 낸다(#371). 원장은 그 칸을 NULL 로 두고(DESIGN §9 결정 8)
# 도메인은 그 종류에 값을 요구하므로(`RawFieldValue.__post_init__`) 값 0 은 어댑터가 싣는다.
_FILL_KIND_TO_CELL: dict[str, CellKind] = {
    # 행을 관측했어도 개별 필드는 NULL일 수 있다(키움 전용 연기금 열의 KIS 행 등).
    # 값이 있는 셀은 아래에서 먼저 OBSERVED로 판정하므로 여기는 결측인 필드만 온다.
    "measured": CellKind.MISSING,
    "src_omitted": CellKind.MISSING,
    "empty_response": CellKind.MISSING,
    "not_collected": CellKind.NOT_COLLECTED,
}


def _cell_kind(
    value: float | None, fill_kind: object, masked: bool = False, omitted_is_zero: bool = False
) -> tuple[float | None, CellKind]:
    """셀 (값, 종류) — 원장 뷰가 가린 행이면 MASKED, 값이 있으면 OBSERVED, 없으면 `fill_kind` 가
    말하는 대로(없으면 MISSING).

    값이 있는 셀을 무조건 OBSERVED 로 두는 것은 계약이다(관측 셀은 값을 가져야 한다). 값이
    없는 셀만 격자 테이블의 결측 어휘를 읽고, 어휘 밖 문자열·NULL 은 MISSING 으로 접는다. 원천이
    행을 뺀 칸이 그날 0 인 원천(`omitted_is_zero`)의 `src_omitted` 만 값 0 의 SOURCE_OMITTED_ZERO
    다(#371). 가림 표시는 값보다 먼저 본다 — 가린 행에 값이 실려 오면 셀 계약 검사가 크게 실패하게
    둔다. 결측 사유보다도 먼저 본다 — 가림 창 안에서 원래 값이 없던 행(not_collected·src_omitted)도
    MASKED 다.

    이 함수가 셀 종류 규칙의 한 벌이다. 열 경로(`_raw_panel.cell_rules`)는 (값 유무, 결측 사유,
    가림) 조합마다 이 함수를 불러 만든 표를 쓴다.
    """
    if masked:
        return value, CellKind.MASKED
    if value is not None:
        return value, CellKind.OBSERVED
    if omitted_is_zero and fill_kind == "src_omitted":
        return 0.0, CellKind.SOURCE_OMITTED_ZERO
    if fill_kind is None:
        return None, CellKind.MISSING
    return None, _FILL_KIND_TO_CELL.get(str(fill_kind), CellKind.MISSING)


def _parquet_table(match: re.Match[str]) -> str:
    """parquet 경로 목록 하나를 테이블 이름으로(`<table>/v=<build>/…` 규약). 못 찾으면 자리표시."""
    found = _PARQUET_TABLE.search(match.group(0))
    return found.group(1) if found is not None else "<parquet>"


def _noop_checkpoint() -> None:
    """취소를 요구하지 않는 호출자용 체크포인트 — `load_raw_observations` 의 기본값."""


def _noop_progress(fraction: float) -> None:
    """진행 보고를 요구하지 않는 호출자용 콜백 — `load_raw_observations_cancellable` 의 기본값."""


@dataclass(frozen=True, slots=True)
class _Observed:
    """셀 하나 — 값 · 공개일 · 내용일(관측이 가리키는 기간·사건의 날짜) · 셀 종류."""

    value: float | None
    available_date: date
    content_date: date
    kind: CellKind


@dataclass(frozen=True, slots=True)
class _Row:
    """패널 코어 한 행 = universe_daily 격자 (date, ticker) + 구간 + GRID 원천의 셀."""

    session: date
    ticker: str
    span_seq: int
    member: bool
    cells: dict[str, _Observed]  # field_id → 그 세션의 GRID 셀 (원천 행이 없으면 키가 없다)

    @property
    def security_id(self) -> str:
        return f"{self.ticker}{SECURITY_ID_SEP}{self.span_seq}"


@dataclass(frozen=True)
class _LatestSeries:
    """한 축 키의 `available_date` 오름차순 관측열 — 컷오프로 bisect 해서 마지막 관측을 찾는다."""

    dates: tuple[date, ...]
    cells: tuple[dict[str, _Observed], ...]


@dataclass(frozen=True)
class _Panel:
    """한 질의의 읽은 것 전부 — GRID 격자 행 + LATEST 원천별 관측열 + 티커→법인 대응."""

    rows: dict[tuple[str, date], _Row]
    latest: dict[str, dict[str, _LatestSeries]]  # source name → 축 키 → 관측열
    corp_by_ticker: dict[str, str]
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class _Span:
    ticker: str
    span_seq: int
    first_date: date
    last_date: date
    # 구간이 끝난 까닭(`security_span.end_reason`). 자료 끝까지 이어지는 구간은 None 이다.
    end_reason: str | None


@dataclass(frozen=True)
class _Window:
    """질의 [start, end] 를 캘린더 세션으로 푼 것. `history` 는 start 앞 워밍업 세션."""

    history: tuple[date, ...]
    requested: tuple[date, ...]
    warnings: tuple[str, ...]

    @property
    def sessions(self) -> tuple[date, ...]:
        return (*self.history, *self.requested)


@dataclass(frozen=True)
class _RawRequest:
    """원시 관측 질의를 받아들인 결과 — 창과 필드별 랙. 행 경로와 열 경로가 같이 쓴다."""

    window: _Window
    lags: dict[str, int]


@dataclass(frozen=True)
class _RawRejection:
    """원시 관측 질의를 실패 값으로 끝낼 사유(시장·유니버스·필드·창)."""

    status: DataLoadStatus
    detail: str


@dataclass(frozen=True)
class _FetchRange:
    """격자를 읽을 날짜 범위 — 창 첫 세션에서 최대 랙만큼 앞부터 창 끝까지."""

    start: date
    end: date
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class _GridSql:
    """격자 질의 하나. `layout` 은 GRID 원천마다 (원천 이름, 그 원천에서 읽는 field_id 들)이다.

    결과 열 이름: 행 `d`·`ticker`·`span_seq`·`member`, 원천 i 마다 `p{i}`(원천 행 있음)·`a{i}`
    (공개일)·`t{i}`(내용일)·`k{i}`(결측 사유)·`m{i}`(가림 표시)·`v{i}_{j}`(j 번째 필드 값).
    """

    sql: str
    params: list[object]
    layout: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True)
class _LatestSql:
    """LATEST 원천 질의 하나. (축 키, 공개일)마다 한 행이고 (k, av) 순서다.

    결과 열 이름: `k`(축 키)·`av`(행 공개일)·`ct`(내용일)·`c{j}`(j 번째 필드 값), 그 뒤에
    `late` 순서대로 `a{j}`(행보다 늦게 공개되는 j 번째 필드의 공개일). `late` 는 필드 위치 →
    공개일 열 식이다.
    """

    sql: str
    late: dict[int, str]


def _no_members_detail(query: RawObservationQuery) -> str:
    return (
        f"no members in universe — universe_id={query.universe_id} "
        f"start={query.start} end={query.end}"
    )


def _catalog_error_types() -> tuple[type[Exception], ...]:
    """원천을 빼도 되는 duckdb 오류 — 카탈로그·원장 파일의 성질이라 재시작해도 그대로인 것.

    duckdb 예외 계층(`duckdb.Error` 아래 약 30종)을 훑어 고른다(#245 리뷰 P3-1·P3-4).
    - 파일: `IOException`(누락·읽기 실패, `HTTPException` 포함) · `InvalidInputException`(손상·
      0바이트 parquet) · `PermissionException`(권한)
    - 카탈로그: `CatalogException`(매크로·표 누락) · `ParserException`(구운 매크로 본문을 못 읽음)
      · `BinderException`(열·스키마 드리프트)
    나머지는 일시적이거나 원천과 무관해 올린다 — `InterruptException` · `OutOfMemoryException` ·
    `InternalException` · `FatalException` · `ConnectionException` · `TransactionException` ·
    `SerializationException` 과 값 변환 계열(`ConversionException` 등, 바인딩만 하는 DESCRIBE 에서는
    나지 않는다).
    """
    import duckdb as module  # 지연 import — `_open` 과 같은 이유(optional extra `equity`)

    return (
        module.IOException,
        module.InvalidInputException,
        module.PermissionException,
        module.CatalogException,
        module.ParserException,
        module.BinderException,
    )


# 잠금 충돌도 손상과 같은 `IOException` 이라 duckdb 가 붙이는 자기 문장(OS 로캘과 무관한 영문)으로만
# 가른다. Windows 는 Restart Manager 가 찾은 점유 프로세스를 "File is already open in",
# POSIX 는 fcntl 잠금 실패를 "Could not set lock on file" 로 적는다(duckdb 1.5.5 실측, #247).
# Windows 표식은 Restart Manager 가 점유 프로세스를 찾았을 때만 붙는다. 못 찾으면(다른 사용자·서비스
# 등) 잠김이 손상으로 분류돼 원천이 빠지고, 사유는 카탈로그 재생성을 안내한다(#275 리뷰 P3-3).
_LOCK_CONFLICT_MARKERS = ("File is already open in", "Could not set lock on file")


def _is_lock_conflict(error: Exception) -> bool:
    """다른 프로세스가 카탈로그를 쓰기 모드로 잡아 열지 못했는가(`_LOCK_CONFLICT_MARKERS`)."""
    return any(marker in str(error) for marker in _LOCK_CONFLICT_MARKERS)


def _raise_unless_persistent(error: Exception, catalog: Path) -> None:
    """부팅 때 카탈로그를 열거나 읽다 난 duckdb 오류 중 원천을 빼도 되는 것만 돌려보낸다(#245·#247).

    원천을 뺀 사유는 재시작 전까지 캐시되므로, 뺄 수 있는 오류는 손상·누락처럼 재시작해도 그대로인
    카탈로그·파일 성격의 것(`_catalog_error_types`)뿐이다. 잠김과 일시 오류는 풀리면 원천이 돌아와야
    하므로 빼지 않고 코드화된 `EquityDuckdbSetupError` 로 부팅을 멈춘다. 부팅 예외는 운영자 채널이라
    경로와 duckdb 원문을 싣는다.
    """
    if _is_lock_conflict(error):
        raise EquityDuckdbSetupError(
            "다른 프로세스가 카탈로그 파일을 쓰기 모드로 열고 있어 부팅을 멈춘다 — 그 프로세스"
            "(DuckDB CLI·DB 도구·카탈로그를 여는 스크립트)를 닫은 뒤 다시 띄워야 한다 "
            f"(catalog_locked) — catalog={catalog} error={error!r}"
        ) from error
    if not isinstance(error, _catalog_error_types()):
        raise EquityDuckdbSetupError(
            "카탈로그를 확인하다 일시적인 duckdb 오류가 나서 부팅을 멈춘다 — 원천을 빼지 "
            "않았으므로 다시 띄우면 다시 확인한다 (catalog_transient_error) — "
            f"catalog={catalog} error={error!r}"
        ) from error


def _open(path: Path | None) -> duckdb.DuckDBPyConnection:
    """duckdb 연결 — 지연 import(optional extra `equity`). `path` 는 read_only 로 여는 카탈로그."""
    try:
        import duckdb as module
    except ImportError as error:
        raise EquityDuckdbSetupError(
            "duckdb is not installed — the equity_duckdb adapter needs the backend optional extra: "
            "`uv sync --extra equity` (pyproject [project.optional-dependencies] equity)"
        ) from error
    if path is None:
        return module.connect()
    return module.connect(str(path), read_only=True)


def _open_catalog(path: Path) -> duckdb.DuckDBPyConnection:
    """부팅 뒤 질의가 카탈로그를 연다. 다른 프로세스가 쓰기 모드로 잡은 잠김은 코드화된
    실패다(#318).

    duckdb 잠금 원문은 점유 프로세스 경로·PID·POSIX 계정명을 싣는데, 사유가 사용자에게 보이는
    곳(run 실패 사유)으로 가면 안 된다. 사유 문장이 조치만 싣고 원문은 예외 사슬로 서버 로그에
    남는다. 사유가 화면에 나가는 곳이 run 실패뿐이라 그 코드(`backtest.run.data_not_ready`)의
    예외로 올린다 — 미리보기·추적은 예전처럼 서버 오류로 멈춘다. 부팅 검사는 잠김을 부팅 문장으로
    분류하므로(`_raise_unless_persistent`) 이 함수를 쓰지 않는다.
    """
    try:
        return _open(path)
    except Exception as error:
        if not _is_lock_conflict(error):
            raise
        raise BacktestDataNotReadyError(
            "다른 프로세스가 카탈로그 파일을 쓰기 모드로 열고 있어 원장을 읽지 못했다 — 그 작업"
            "(카탈로그 재생성·원장 동기화·DB 도구)이 끝난 뒤 다시 실행한다 (catalog_locked)"
        ) from error


def _file_stamp(path: Path) -> tuple[int, int] | None:
    """파일 교체를 알아보는 표식(수정 시각 ns, 크기). 파일이 없으면 None."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def _keys_param(keys: Sequence[str]) -> str:
    """`_KEYS_SQL` 자리에 넘길 파라미터 — 종목·법인 목록의 JSON 배열 문자열."""
    return json.dumps(list(keys))


def _fetchall(
    con: duckdb.DuckDBPyConnection,
    sql: str,
    params: list[object],
    checkpoint: Callable[[], None],
) -> list[tuple[object, ...]]:
    """`con.execute(sql, params).fetchall()` 과 같되, 도는 동안 취소되면 질의를 끊는다(#160)."""
    return _interruptible(con, lambda: con.execute(sql, params).fetchall(), checkpoint)


def _interruptible(
    con: duckdb.DuckDBPyConnection,
    call: Callable[[], _T],
    checkpoint: Callable[[], None],
) -> _T:
    """`con` 위의 duckdb 호출 `call` 하나를 돌리되, 도는 동안 취소되면 질의를 끊는다(#160).

    행 경로(`_fetchall`)와 열 경로(`_raw_panel` 의 `fetchnumpy`)가 같은 감시 방식을 쓴다.
    질의와 결과 변환은 호출 한 번이라 행 단위 checkpoint 가 닿지 않는다(실원장 6개월 구간 실측:
    격자 약 1초). 그동안 감시 스레드가 `_INTERRUPT_POLL_SECONDS` 마다 `checkpoint` 를 부르고,
    예외가 나면 호출이 끝날 때까지 폴링마다 `con.interrupt()` 로 끊는다 — 질의가 시작되기 전에 보낸
    interrupt 는 duckdb 가 버리므로 한 번으로는 모자란다. 끊긴 질의는 단계에 따라
    `InterruptException` 이나 `InvalidInputException`("INTERRUPT Error")으로 오므로 종류로 가리지
    않는다. 감시 스레드가 끊은 뒤의 오류면 `checkpoint()` 를 다시 불러 application 의 취소 예외로
    올린다 — 예외 정책은 application 소유다.
    """
    done = Event()
    interrupted = Event()

    def watch() -> None:
        while not done.wait(_INTERRUPT_POLL_SECONDS):
            try:
                checkpoint()
            except BaseException:  # 취소 신호다. 예외 종류는 application 이 정하므로 가리지 않는다
                interrupted.set()
                con.interrupt()

    watchdog = Thread(target=watch, name="equity-duckdb-interrupt", daemon=True)
    watchdog.start()
    try:
        return call()
    except Exception:
        if interrupted.is_set():
            checkpoint()
        raise
    finally:
        done.set()
        watchdog.join()


def _as_date(value: object, label: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raise EquityDuckdbSetupError(f"{label} must be a date — got {type(value).__name__}: {value!r}")


def _shared(pool: dict[_T, _T], value: _T) -> _T:
    """같은 값의 객체를 `pool` 에 하나만 두고 그것을 돌려준다(값 비교는 그대로)."""
    return pool.setdefault(value, value)


def _as_float(value: object, label: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        raise EquityDuckdbSetupError(
            f"{label} must be numeric — got {type(value).__name__}: {value!r}"
        )
    return float(value)


def _as_int(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int | Decimal):
        raise EquityDuckdbSetupError(
            f"{label} must be an integer — got {type(value).__name__}: {value!r}"
        )
    return int(value)


def _lit(session: date) -> str:
    return f"DATE '{session.isoformat()}'"


def _parse_security_id(security_id: str) -> tuple[str, int] | None:
    ticker, sep, seq = security_id.partition(SECURITY_ID_SEP)
    if not sep or not seq.isdigit() or not _TICKER_RE.match(ticker):
        return None
    return ticker, int(seq)


class EquityDuckdbAdapter:
    """equity_root 위의 워크벤치 5포트 구현. 모듈 docstring 이 계약이다.

    Args:
        equity_root: `trading_calendar`·`security_span`·`universe_daily`·`universe_policy`·
            `price_daily` MANIFEST 가 있는 equity 루트. 나머지 테이블·`equity.duckdb` 매크로는
            선택이며 없으면 그 원천의 field_id 가 `list_fields()` 에서 빠진다
            (`load_backtest_dataset` 만은 `adj_factor` 와 카탈로그 뷰 `v_unfolded_event` 를 요구해
            예외를 던진다).

    Raises:
        EquityDuckdbSetupError: duckdb 미설치 · 필수 테이블 미빌드 · MANIFEST 손상 ·
            카탈로그 파일 잠김(`catalog_locked`)·일시 오류(`catalog_transient_error`).
    """

    def __init__(self, equity_root: Path) -> None:
        _open(None).close()  # duckdb 미설치면 부팅 시점에 EquityDuckdbSetupError
        self._root = equity_root.resolve()
        builds = table_builds(self._root)
        missing = [table for table in REQUIRED_TABLES if table not in builds]
        if missing:
            raise EquityDuckdbSetupError(
                f"required equity tables not built — root={self._root} missing={missing} "
                f"built={sorted(builds)}"
            )
        self._builds = builds
        ledger_snapshot_id = snapshot_id(builds)
        self._tables: dict[str, TableBuild] = {
            table: resolve_table(self._root, table) for table in builds
        }
        self._catalog: CatalogState = self._checked_catalog(
            read_catalog(self._root, ledger_snapshot_id)
        )
        # 부팅 때 읽은 카탈로그 파일의 표식. sync 가 파일을 바꾸면 매크로 본문이 새 `v=` 경로를
        # 물어, 부팅 때 고정한 표 판본과 섞인다 — 질의가 카탈로그를 열 때마다 대조한다.
        self._catalog_stamp = _file_stamp(self._catalog.path) if self._catalog.usable else None
        self._event_feed_reason = self._unfolded_event_unavailable_reason()
        self._sessions: tuple[date, ...] = self._load_sessions()
        self._session_index = {session: index for index, session in enumerate(self._sessions)}
        self._policies: dict[str, tuple[str, ...]] = self._load_policies()
        self._source_reason: dict[str, str | None] = {
            name: self._source_unavailable_reason(spec) for name, spec in SOURCE_BY_NAME.items()
        }
        self._fields: dict[str, FieldSpec] = {
            spec.field_id: spec for spec in FIELD_SPECS if self._source_reason[spec.source] is None
        }
        self._profile: dict[str, tuple[int, str] | None] = self._load_profile()
        self._warn_lag_fallback()
        self._coverage_cache: dict[str, tuple[float, date]] | None = None
        # 개별종목차트 목록·확정 기준일 — 부팅 때 고정한 표 판본에서 처음 물을 때 한 번 읽는다.
        self._chart_instruments: tuple[ChartInstrument, ...] | None = None
        self._chart_confirmed: tuple[date | None] | None = None
        self._snapshot_id = field_contract_snapshot_id(ledger_snapshot_id, self._field_contract())

    # ── 구성 ──────────────────────────────────────────────────────────────────

    def _field_contract(self) -> dict[str, object]:
        """필드 계약 판의 입력 — 선언표·카탈로그 매크로·표 모양 코드 규칙(#235).

        같은 원장 빌드에서도 선언의 식·랙·고르는 규칙, 매크로 본문(재무 TTM 등), 셀 종류·기업행위
        대응표가 바뀌면 값이 달라진다. 선언은 id 키로 넘겨 순서에 흔들리지 않고, 사람용 문장
        칸은 `canonical_revision` 이 뺀다. 매크로 본문은 `_checked_catalog` 가 경로를 접어 읽어
        둔 것이고, 카탈로그를 쓸 수 없으면 매크로를 읽는 원천이 빠지므로 매크로도 싣지 않는다.
        """
        return {
            "sources": {spec.name: spec for spec in SOURCE_SPECS},
            "fields": {spec.field_id: spec for spec in FIELD_SPECS},
            "macro_signatures": sorted(self._catalog.macros) if self._catalog.usable else [],
            "macros": dict(self._catalog.bodies),
            "cell_kinds": _FILL_KIND_TO_CELL,
            "grid_lag_scope": "security_span",
            "event_types": EVENT_TYPE_MAP,
            "ratio_directed_event_types": RATIO_DIRECTED_EVENT_TYPES,
        }

    def _connect(self, sources: Iterable[SourceSpec]) -> duckdb.DuckDBPyConnection:
        """`sources` 를 읽을 연결 — 매크로 원천이 있으면 카탈로그를 read_only 로 연다(#278).

        표 원천은 parquet 를 절대 경로로 읽어(`TableBuild.parquet_source`) 메모리 연결로 충분하다.
        매크로를 읽지 않는 질의(유니버스·표 원천 격자)까지 카탈로그를 열면, 부팅 뒤 다른 프로세스가
        카탈로그를 쓰기 모드로 잡은 동안 그 질의도 실패한다. 백테스트 데이터는 층 이동 사건을
        카탈로그 뷰로 읽어 카탈로그를 연다(#369). 쓸 수 없는 카탈로그(stale 등)는 열지 않는다 —
        옛 판본을 가리키는 매크로를 조용히 읽지 않게 한다. 잠김은 `_open_catalog` 가
        코드화한다(#318).
        """
        macro = self._catalog.usable and any(source.is_macro for source in sources)
        return self._open_boot_catalog() if macro else _open(None)

    def _open_boot_catalog(self) -> duckdb.DuckDBPyConnection:
        """부팅 때 읽은 그 카탈로그 파일을 연다. 그 뒤 파일이 바뀌었으면 읽지 않고 멈춘다.

        먼저 열고 나서 표식을 본다 — 연 뒤에 바뀌면 POSIX 는 연 쪽이 옛 파일을 계속 보고 Windows
        는 열린 파일을 바꾸지 못한다. 바뀐 카탈로그의 매크로는 새 판본 경로를 물어 이 프로세스가
        부팅 때 고정한 표·`snapshot_id` 와 섞이므로(silent corrupt) 앱 반영(새 컨테이너)을
        기다리게 한다.
        """
        con = _open_catalog(self._catalog.path)
        if _file_stamp(self._catalog.path) == self._catalog_stamp:
            return con
        con.close()
        raise BacktestDataNotReadyError(
            "원장 카탈로그가 이 서버가 시작할 때 읽은 판과 달라졌다 — 새로 받은 데이터를 앱에 "
            "반영(DB 새로고침 완료 또는 서버 재시작)한 뒤 다시 실행한다 (catalog_changed)"
        )

    def _checked_catalog(self, catalog: CatalogState) -> CatalogState:
        """원천을 판정하기 전에 카탈로그 파일을 한 번 열어 매크로 본문을 읽는다(#247·#235).

        열리지 않는 파일(손상 등)은 카탈로그가 없을 때처럼 쓸 수 없는 것으로 두고 매크로를 읽는
        원천을 모두 빼고 경고한다(`catalog_unreadable`, meta 손상과 같은 규칙). 잠김·일시 오류는
        부팅을 멈춘다. 읽은 본문은 경로를 테이블 이름으로 접어 필드 계약 판에 싣는다.
        """
        if not catalog.usable:
            return catalog  # 사유와 경고는 `read_catalog` 가 이미 냈다
        import duckdb as module  # 지연 import — `_open` 과 같은 이유(optional extra `equity`)

        try:
            with _open(catalog.path) as con:
                rows = con.execute(
                    "SELECT function_name, macro_definition FROM duckdb_functions() "
                    "WHERE NOT internal AND function_type IN ('macro', 'table_macro')"
                ).fetchall()
        except module.Error as error:
            _raise_unless_persistent(error, catalog.path)
            return unreadable_catalog(catalog.path, catalog.path, error)
        bodies = ((str(name), _PARQUET_LIST.sub(_parquet_table, str(body))) for name, body in rows)
        return replace(catalog, bodies=tuple(bodies))

    def _source(self, table: str) -> str:
        return self._tables[table].parquet_source()

    def trading_sessions(self, start: date, end: date) -> tuple[date, ...]:
        sessions = self._sessions
        return sessions[bisect_left(sessions, start) : bisect_right(sessions, end)]

    def _load_sessions(self) -> tuple[date, ...]:
        con = _open(None)
        try:
            rows = con.execute(
                f"SELECT date FROM {self._source(CALENDAR_TABLE)} ORDER BY date"
            ).fetchall()
        finally:
            con.close()
        sessions = tuple(_as_date(row[0], "trading_calendar.date") for row in rows)
        if not sessions:
            raise EquityDuckdbSetupError(
                f"trading_calendar has no sessions — root={self._root} "
                f"build={self._builds[CALENDAR_TABLE]}"
            )
        return sessions

    def _load_profile(self) -> dict[str, tuple[int, str] | None]:
        """`dataset_profile` 의 field_id → (랙 세션, 근거). 표가 없으면 빈 dict(폴백).

        키는 원장이 싣는 field_id 전부다 — 랙이 미확정인 행은 None(폴백)이고, 선언표 밖 필드의
        사유 문장도 이 키로 가른다(`unavailable_factor_fields`, #373).

        equity 층이 필드마다 확정한 공개시차가 정본이다(TECH_DEBT §4). 어댑터의
        `SourceSpec.lag_sessions` 는 이 표가 없는 루트를 위한 폴백이며, 둘이 갈리면 대장이 이긴다.
        """
        if PROFILE_TABLE not in self._tables:
            return {}
        # 지연 import — 모듈 머리의 duckdb 는 TYPE_CHECKING 전용이라 except 절이 이름으로 참조하면
        # 이 경로에서 NameError 가 난다(#245).
        import duckdb as module

        con = _open(None)
        try:
            rows = con.execute(
                "SELECT field_id, recommended_lag_sessions, available_date_basis "
                f"FROM {self._source(PROFILE_TABLE)}"
            ).fetchall()
        except module.Error as exc:  # 파일이 빠졌거나 컬럼이 없는 구판 표 — 진단을 담아 멈춘다
            raise EquityDuckdbSetupError(
                f"{PROFILE_TABLE} exists but is unreadable — root={self._root} error={exc}"
            ) from exc
        finally:
            con.close()
        return {
            str(field_id): None if lag is None else (int(lag), str(basis))
            for field_id, lag, basis in rows
            if field_id is not None
        }

    def _warn_lag_fallback(self) -> None:
        """대장(`dataset_profile`)에 랙 행이 없는 필드가 있으면 부팅 때 한 번 경고한다(이슈 #246).

        폴백 상수는 원장 선언과 같게 맞췄지만, 원장 선언이 바뀌면 이 루트에서만 조용히 어긋난다.
        근거 문자열의 `fallback` 표시만으로는 아무도 보지 않으므로 운영 로그에 남긴다.
        """
        fallback = sorted(
            field_id
            for field_id, spec in self._fields.items()
            if SOURCE_BY_NAME[spec.source].profiled and not self._profile.get(field_id)
        )
        if not fallback:
            return
        rest = len(fallback) - 10
        shown = ", ".join(fallback[:10]) + (f" (+{rest})" if rest > 0 else "")
        logger.warning(
            f"{PROFILE_TABLE} 에 랙 행이 없는 필드는 어댑터의 폴백 랙(원천 상수)으로 읽는다 — "
            "폴백 값은 원장 선언과 맞췄지만 원장이 바뀌면 조용히 어긋나므로 원장의 "
            f"{PROFILE_TABLE}(S19)을 동기화해야 한다(`ledger_sync`) (profile_lag_fallback) — "
            f"table_present={PROFILE_TABLE in self._tables} fields={len(fallback)} "
            f"field_ids=[{shown}] root={self._root}"
        )

    def _field_lag(self, field_id: str) -> tuple[int, str]:
        """field_id 의 (랙, 근거). 대장에 있으면 대장, 없으면 필드·원천 상수 폴백.

        폴백 상수는 원장 선언과 같은 값이다(이슈 #246). 한 원천 안에서 랙이 갈리는 필드는
        `FieldSpec.lag_sessions` 가 원천 값을 덮는다. 대장에 오르지 않는 원천(`profiled` 거짓,
        매크로 계열)은 필드 선언이 원장 계열 선언의 생성물이라 폴백이 아니라 정본이다.
        """
        spec = self._fields[field_id]
        source = SOURCE_BY_NAME[spec.source]
        if not source.profiled and spec.lag_sessions is not None:
            return spec.lag_sessions, spec.lag_basis or source.lag_basis
        entry = self._profile.get(field_id)
        if entry is not None:
            return entry
        if spec.lag_sessions is not None:
            basis = spec.lag_basis or source.lag_basis
            return spec.lag_sessions, f"{basis} (fallback: no {PROFILE_TABLE} row)"
        return source.lag_sessions, f"{source.lag_basis} (fallback: no {PROFILE_TABLE} row)"

    def _load_policies(self) -> dict[str, tuple[str, ...]]:
        con = _open(None)
        try:
            rows = con.execute(
                f"SELECT universe_id, predicate FROM {self._source(POLICY_TABLE)} "
                "ORDER BY universe_id, rule_seq"
            ).fetchall()
        finally:
            con.close()
        policies: dict[str, list[str]] = {}
        for universe_id, predicate in rows:
            text = str(predicate).strip() if predicate is not None else ""
            if not text:
                raise EquityDuckdbSetupError(
                    f"universe_policy has an empty predicate — root={self._root} "
                    f"universe_id={universe_id!r} build={self._builds[POLICY_TABLE]}"
                )
            policies.setdefault(str(universe_id), []).append(text)
        return {universe_id: tuple(rules) for universe_id, rules in policies.items()}

    def _source_unavailable_reason(self, spec: SourceSpec) -> str | None:
        """원천을 읽을 수 없으면 왜인지 — 미빌드 테이블 · 쓸 수 없는 카탈로그 · 없는 매크로."""
        macros = {name for name in spec.requires if name.startswith("v_")}
        tables = [name for name in spec.requires if name not in macros]
        absent = [table for table in tables if table not in self._builds]
        if absent:
            return (
                f"원장 표가 없어 이 원천의 필드를 뺀다 — {LEDGER_SYNC} (table_missing) — "
                f"missing={absent}"
            )
        if not macros:
            return None
        if not self._catalog.usable:
            return self._catalog.reason
        skipped = [name for name in sorted(macros) if not self._catalog.has_macro(name)]
        if skipped:
            # 매크로를 더한 코드를 받고 카탈로그를 다시 만들지 않은 루트가 여기 온다(입력 표가 없는
            # 경우는 위 표 검사가 먼저 거른다) — 부팅 로그에 남겨야 운영 안내대로 재생성한다
            # (#292 리뷰 P2-2).
            reason = (
                f"카탈로그에 원천 {spec.name} 이 읽는 매크로가 없어 이 원천의 필드를 뺀다 — "
                f"{CATALOG_REBUILD} (catalog_macro_missing) — missing={skipped} "
                f"macros={list(self._catalog.macros)}"
            )
            logger.warning(f"{reason} catalog={self._catalog.path}")
            return reason
        return self._macro_unavailable_reason(spec)

    def _macro_unavailable_reason(self, spec: SourceSpec) -> str | None:
        """매크로 원천을 부팅 때 한 번 읽어 보고, 못 읽거나 요구하는 열이 없으면 뺄 사유를 돌려준다.

        매크로가 가리키는 parquet 가 빠졌거나 손상됐으면 `catalog_macro_unreadable`, 옛 카탈로그라
        원천이 읽는 열(`required_columns`·가림 표시 `masked_expr`·그 원천 필드의 `available_expr` 와
        열 이름인 `expr`)이 없으면 `catalog_columns_missing` 으로 경고한다.
        읽어 보지 않고 두면 커버율 질의가 원시 duckdb 오류를 던져 `list_fields()` 전체가 죽는다
        (#233 리뷰 P2-1, #275 리뷰 P3-5). DESCRIBE 는 바인딩만 하므로 매크로 본문을 실행하지 않는다.
        """
        if not spec.is_macro:
            return None
        import duckdb as module  # 지연 import — `_open` 과 같은 이유(optional extra `equity`)

        try:
            # 부팅 검사라 질의용 `_connect`(잠김을 run 실패로 코드화) 대신 카탈로그를 직접 연다 —
            # 잠김은 아래 분류기가 부팅 문장으로 올린다. 여기 오는 원천은 카탈로그를 쓸 수 있을
            # 때뿐이다
            with _open(self._catalog.path) as con:
                described = con.execute(
                    f"DESCRIBE SELECT * FROM {self._relation(spec, self.backfill_end)}"
                ).fetchall()
        except module.Error as error:
            # 스냅샷은 맞는데 매크로가 가리키는 parquet 가 빠졌거나 손상된 카탈로그 등 — 생성자
            # 밖으로 던지면 어댑터 전체가 뜨지 못한다(#233 리뷰 후속). 이 원천만 빼고 사유를 남긴다.
            # 연결도 같은 판정을 받는다 — 잠김·일시 오류는 빼지 않고 부팅을 멈춘다(#245·#247).
            _raise_unless_persistent(error, self._catalog.path)
            reason = (
                f"카탈로그 매크로 {spec.relation} 를 읽을 수 없어 원천 {spec.name} 의 필드를 "
                f"뺀다 — 원장 파일을 확인하고(`ledger_sync verify`) {CATALOG_REBUILD} "
                f"(catalog_macro_unreadable) — error={type(error).__name__}"
            )
            logger.warning(f"{reason} catalog={self._catalog.path} detail={error!r}")
            return reason
        present = {str(row[0]) for row in described}
        # 원천이 읽는 열 — 선언한 필수 열, 가림 표시 열(#298), 그 원천 필드의 공개일 열(#238)과
        # 열 이름인 값 식(뷰에 열을 더한 코드를 옛 카탈로그로 띄운 경우, N-94). 계산식은 보지 않는다
        fields = [f for f in FIELD_SPECS if f.source == spec.name]
        read = (
            *spec.required_columns,
            spec.masked_expr,
            *(f.available_expr for f in fields),
            *(f.expr for f in fields if f.expr.isidentifier()),
        )
        missing = [column for column in dict.fromkeys(read) if column and column not in present]
        if not missing:
            return None
        reason = (
            f"카탈로그 매크로 {spec.relation} 에 원천 {spec.name} 이 읽는 열이 없어 이 원천의 "
            f"필드를 뺀다 — {CATALOG_REBUILD} (catalog_columns_missing) — missing={missing}"
        )
        logger.warning(f"{reason} catalog={self._catalog.path}")
        return reason

    def _unfolded_event_unavailable_reason(self) -> str | None:
        """백테스트 사건 피드가 읽는 원장 뷰 `v_unfolded_event`(#369)를 쓸 수 없으면 왜인지.

        매크로 원천과 같은 카탈로그 규칙이다 — 표(`adj_factor`)로 돌아가 술어를 다시 적지 않는다.
        없거나 낡은 카탈로그는 `read_catalog` 가 이미 경고했고, 매크로만 없는 루트(코드를 받고
        카탈로그를 다시 만들지 않았다)는 여기서 부팅 로그에 남긴다.
        """
        if not self._catalog.usable:
            return self._catalog.reason
        if self._catalog.has_macro(UNFOLDED_MACRO):
            return None
        reason = (
            f"카탈로그에 백테스트가 읽는 매크로 {UNFOLDED_MACRO} 가 없다 — {CATALOG_REBUILD} "
            f"(catalog_macro_missing) — macros={list(self._catalog.macros)}"
        )
        logger.warning(f"실데이터 백테스트를 멈춘다 — {reason} catalog={self._catalog.path}")
        return reason

    @property
    def backfill_end(self) -> date:
        return self._sessions[-1]

    # ── EquityDataPort ────────────────────────────────────────────────────────

    def snapshot(self) -> DataSnapshot:
        return DataSnapshot(
            snapshot_id=self._snapshot_id,
            schema_version=SCHEMA_VERSION,
            built_at=max(build.built_at for build in self._tables.values()),
            source="equity_duckdb",
            point_in_time=True,
            dataset_revisions=tuple(
                DatasetRevision(table, build.build_id, self.backfill_end)
                for table, build in sorted(self._tables.items())
            ),
        )

    def list_fields(self) -> tuple[DatasetFieldProfile, ...]:
        """제공 필드의 프로필. 원천이 없는 field_id 는 싣지 않는다(질의하면 unavailable)."""
        coverage = self._coverage()
        profiles = []
        for spec in self._fields.values():
            source = SOURCE_BY_NAME[spec.source]
            pct, starts_on = coverage[spec.field_id]
            lag_sessions, lag_basis = self._field_lag(spec.field_id)
            profiles.append(
                DatasetFieldProfile(
                    field_id=spec.field_id,
                    dataset_id=source.dataset_id,
                    label=spec.label,
                    unit=spec.unit,
                    value_type=spec.value_type,
                    frequency=source.frequency,
                    available_date_basis=lag_basis,
                    recommended_lag_sessions=lag_sessions,
                    description=spec.description,
                    disclosure_basis=spec.disclosure_basis,
                    evidence=spec.evidence,
                    group=spec.group or field_group(spec.field_id),
                    coverage=FieldCoverageCapability(
                        starts_on=starts_on,
                        ends_on=self.backfill_end,
                        venues=(VENUE,),
                        estimated_coverage_pct=pct,
                        supported_cell_kinds=self._cell_kinds(source),
                        point_in_time=True,
                    ),
                )
            )
        return tuple(profiles)

    @staticmethod
    def _cell_kinds(source: SourceSpec) -> tuple[CellKind, ...]:
        """이 원천이 낼 수 있는 셀 종류 — 선언(`kind_expr`)에서 곧바로 나온다.

        `fill_kind` 축이 없는 원천은 값 유무만 있어 OBSERVED/MISSING 이다. 격자 3테이블은
        `not_collected` 를 더 내고, 원천 생략이 0 인 원천(`omitted_is_zero`)은 SOURCE_OMITTED_ZERO
        를, 원장 뷰가 가리는 원천(`masked_expr`)은 MASKED 를 더 낸다. `COVERAGE_GAP` 은 내지
        않는다: 구간·백필 밖은 셀 자체가 없다(합성 금지).
        """
        kinds = (CellKind.OBSERVED, CellKind.MISSING)
        if source.kind_expr is not None:
            kinds = (*kinds, CellKind.NOT_COLLECTED)
        if source.omitted_is_zero:
            kinds = (*kinds, CellKind.SOURCE_OMITTED_ZERO)
        return kinds if source.masked_expr is None else (*kinds, CellKind.MASKED)

    def _coverage(self) -> dict[str, tuple[float, date]]:
        """필드별 (커버율 %, 시작 세션). 한 번 재고 캐시한다.

        `GRID` 는 값이 있는 원천 행 / `universe_daily` 격자 행이고 시작은 그 필드에 값이 처음
        있는 격자 날짜다(N-102).
        `LATEST` 는 **종목 축 커버율** — 값이 하나라도 있는 축 키 / 유니버스의 축 키 — 이고
        시작은 첫 `available_date`(캘린더 안으로 자른다). 두 뜻이 달라 프로필 evidence 에 적는다.
        """
        if self._coverage_cache is not None:
            return self._coverage_cache
        grouped = self._fields_by_source(tuple(self._fields))
        con = self._connect(SOURCE_BY_NAME[name] for name in grouped)
        try:
            grid = con.execute(f"SELECT count(*) FROM {self._source(UNIVERSE_TABLE)}").fetchone()
            n_grid = max(_as_int((grid or (0,))[0], "universe_daily rows"), 1)
            n_ticker = _as_int(
                (
                    con.execute(
                        f"SELECT count(DISTINCT ticker) FROM {self._source(UNIVERSE_TABLE)}"
                    ).fetchone()
                    or (0,)
                )[0],
                "universe tickers",
            )
            n_corp = n_ticker
            if CORP_TICKER_TABLE in self._builds:
                n_corp = _as_int(
                    (
                        con.execute(
                            "SELECT count(DISTINCT corp_code) FROM "
                            f"{self._source(CORP_TICKER_TABLE)} WHERE ticker IN "
                            f"(SELECT DISTINCT ticker FROM {self._source(UNIVERSE_TABLE)})"
                        ).fetchone()
                        or (0,)
                    )[0],
                    "universe corps",
                )
            out: dict[str, tuple[float, date]] = {}
            for name, fields in grouped.items():
                source = SOURCE_BY_NAME[name]
                relation = self._relation(source, self.backfill_end)
                where = f"WHERE {source.row_filter}" if source.row_filter else ""
                denominator = (
                    n_grid
                    if source.mode is SourceMode.GRID
                    else (n_ticker if source.axis is SourceAxis.TICKER else n_corp)
                )
                sql = self._coverage_sql(source, fields, relation, where)
                row = con.execute(sql).fetchone()
                if row is None:
                    raise EquityDuckdbSetupError(f"{name} coverage returned no row")
                for index, field_id in enumerate(fields):
                    n = _as_int(row[2 * index], f"{field_id} coverage")
                    pct = min(100.0, 100.0 * n / max(denominator, 1))
                    out[field_id] = (pct, self._starts_on(row[2 * index + 1], field_id))
        finally:
            con.close()
        self._coverage_cache = out
        return out

    def _coverage_sql(
        self, source: SourceSpec, fields: Sequence[str], relation: str, where: str
    ) -> str:
        """원천 하나의 필드마다 (값 수, 첫 날)을 한 행에 내는 질의(N-102).

        `GRID` 의 첫 날은 그 필드에 값이 처음 있는 격자 날짜다. 원천 생략이 0 인 원천은 그 칸도
        값 0 으로 나가므로(`_cell_kind`, #371) 값으로 센다. `LATEST` 의 첫 날은 원천의 첫
        공개일이라 필드마다 같다.
        """
        if source.mode is SourceMode.GRID:
            columns = []
            for field_id in fields:
                expr = self._fields[field_id].expr
                present = (
                    f"{expr} IS NOT NULL OR {source.kind_expr} = 'src_omitted'"
                    if source.omitted_is_zero
                    else f"{expr} IS NOT NULL"
                )
                columns += [
                    f"count(*) FILTER (WHERE {present})",
                    f"min(date) FILTER (WHERE {present})",
                ]
            return f"SELECT {', '.join(columns)} FROM {relation} {where}"
        grouped = source.reduce is Reduce.SUM
        available = f"min({source.available_expr})" if grouped else source.available_expr
        values = ", ".join(
            f"{self._fields[field_id].expr} AS v{index}" for index, field_id in enumerate(fields)
        )
        group = f" GROUP BY {source.key_column}" if grouped else ""
        columns = []
        for index in range(len(fields)):
            columns += [f"count(DISTINCT k) FILTER (WHERE v{index} IS NOT NULL)", "min(a)"]
        return (
            f"SELECT {', '.join(columns)} FROM (SELECT {source.key_column} AS k, "
            f"{available} AS a, {values} FROM {relation} {where}{group})"
        )

    def _starts_on(self, first: object, field_id: str) -> date:
        """필드의 첫 날을 캘린더 안으로 자른다. 값이 하나도 없으면 캘린더 시작이다."""
        if first is None:
            return self._sessions[0]
        opened = max(_as_date(first, f"{field_id} first date"), self._sessions[0])
        return min(opened, self.backfill_end)

    def load_universe(self, query: UniverseHistoryQuery) -> UniverseHistoryResult:
        if query.venue != VENUE:
            return UniverseHistoryResult(
                points=(),
                status=DataLoadStatus.INVALID_QUERY,
                snapshot_id=self._snapshot_id,
                detail=f"unknown venue — venue={query.venue!r} supported=({VENUE!r},)",
            )
        window = self._window(query.start, query.end, 0)
        if isinstance(window, str):
            return UniverseHistoryResult((), DataLoadStatus.NO_DATA, self._snapshot_id, window)
        names = (
            f"LEFT JOIN {self._source(SECURITY_TABLE)} sec ON sec.ticker = u.ticker"
            if SECURITY_TABLE in self._tables
            else ""
        )
        name_expr = "sec.name_current" if SECURITY_TABLE in self._tables else "NULL"
        con = _open(None)
        try:
            rows = con.execute(
                f"""
                SELECT u.date, u.ticker, s.span_seq, {name_expr}
                FROM {self._source(UNIVERSE_TABLE)} u
                JOIN {self._source(SPAN_TABLE)} s
                  ON s.ticker = u.ticker AND u.date BETWEEN s.first_date AND s.last_date
                {names}
                WHERE u.date BETWEEN {_lit(window.requested[0])} AND {_lit(window.requested[-1])}
                ORDER BY u.date, u.ticker, s.span_seq
                """
            ).fetchall()
        finally:
            con.close()
        members: dict[date, list[SecurityRef]] = {session: [] for session in window.requested}
        for raw_date, ticker, span_seq, name in rows:
            session = _as_date(raw_date, "universe_daily.date")
            ticker_text = str(ticker)
            members.setdefault(session, []).append(
                SecurityRef(
                    security_id=f"{ticker_text}{SECURITY_ID_SEP}{_as_int(span_seq, 'span_seq')}",
                    ticker=ticker_text,
                    name=str(name) if name is not None else ticker_text,
                    venue=VENUE,
                )
            )
        points = tuple(
            UniversePoint(session=session, members=tuple(members[session]))
            for session in window.requested
        )
        if not any(point.members for point in points):
            return UniverseHistoryResult(
                points=(),
                status=DataLoadStatus.NO_DATA,
                snapshot_id=self._snapshot_id,
                detail=(
                    f"no universe rows — venue={query.venue} start={query.start} end={query.end}"
                ),
            )
        return UniverseHistoryResult(points, DataLoadStatus.OK, self._snapshot_id)

    def list_universes(self) -> tuple[UniverseDefinition, ...]:
        """원장 `universe_policy` 에 술어가 있는 유니버스 전부(id 오름차순).

        실행이 받는 id 와 같은 집합이다.
        """
        return tuple(
            describe_universe(universe_id, MARKET) for universe_id in sorted(self._policies)
        )

    def universe_securities(
        self, market: str, universe_id: str, as_of: date
    ) -> tuple[SecurityRef, ...]:
        """관측 질의와 같은 시장·유니버스로 그날 종목의 이름·티커를 준다(lang2 P4-03 기준일 요약).

        이름은 `load_universe` 가 종목 마스터에서 붙인 것이다. 모르는 시장·유니버스·날짜면 빈
        튜플이다.
        """
        if market != MARKET or universe_id not in self._policies:
            return ()
        result = self.load_universe(UniverseHistoryQuery(venue=VENUE, start=as_of, end=as_of))
        return next((point.members for point in result.points if point.session == as_of), ())

    def describe_securities(self, security_ids: Collection[str]) -> tuple[SecurityRef, ...]:
        """종목 id 의 이름·티커. 이름은 `load_universe` 와 같은 종목 마스터 현재 이름이다.

        `security_span` 에 없는 (티커, 구간) 과 형식이 틀린 id 는 빠진다. 종목 마스터가 없거나 그
        티커 행이 없으면 `load_universe` 처럼 티커를 이름으로 쓴다.
        """
        parsed = {
            security_id: item
            for security_id in set(security_ids)
            if (item := _parse_security_id(security_id)) is not None
        }
        tickers = sorted({ticker for ticker, _ in parsed.values()})
        known = {(span.ticker, span.span_seq) for span in self._spans(tickers)}
        names = self._security_names(tickers)
        return tuple(
            SecurityRef(
                security_id=security_id,
                ticker=ticker,
                name=names.get(ticker, ticker),
                venue=VENUE,
            )
            for security_id, (ticker, span_seq) in sorted(parsed.items())
            if (ticker, span_seq) in known
        )

    def _security_names(self, tickers: Sequence[str]) -> dict[str, str]:
        if not tickers or SECURITY_TABLE not in self._tables:
            return {}
        con = _open(None)
        try:
            rows = con.execute(
                f"SELECT ticker, name_current FROM {self._source(SECURITY_TABLE)} "
                f"WHERE ticker IN (SELECT {_KEYS_SQL})",
                [_keys_param(tickers)],
            ).fetchall()
        finally:
            con.close()
        return {str(ticker): str(name) for ticker, name in rows if name is not None}

    def load_panel(self, query: ResearchPanelQuery) -> ResearchPanelResult:
        unknown = self._unknown_fields(query.field_ids)
        if unknown:
            return ResearchPanelResult(
                (), DataLoadStatus.INVALID_QUERY, self._snapshot_id, (), unknown
            )
        parsed = {sid: _parse_security_id(sid) for sid in query.security_ids}
        malformed = sorted(security_id for security_id, item in parsed.items() if item is None)
        if malformed:
            return ResearchPanelResult(
                (),
                DataLoadStatus.INVALID_QUERY,
                self._snapshot_id,
                (),
                f"malformed security_id — expected <ticker>{SECURITY_ID_SEP}<span_seq> "
                f"got={malformed}",
            )
        wanted = {item for item in parsed.values() if item is not None}
        spans = self._spans(sorted({ticker for ticker, _ in wanted}))
        known = {(span.ticker, span.span_seq) for span in spans}
        unknown_ids = sorted(f"{t}{SECURITY_ID_SEP}{s}" for t, s in wanted - known)
        if unknown_ids:
            return ResearchPanelResult(
                (),
                DataLoadStatus.INVALID_QUERY,
                self._snapshot_id,
                (),
                f"unknown security_id — not in {SPAN_TABLE}: {unknown_ids}",
            )
        lags = self._lags(query.field_ids, tuple(query.lag_overrides))
        window = self._window(query.start, query.end, 0)
        if isinstance(window, str):
            return ResearchPanelResult((), DataLoadStatus.NO_DATA, self._snapshot_id, (), window)
        panel = self._panel(
            window,
            lags,
            tickers=tuple(sorted({ticker for ticker, _ in wanted})),
            predicate=None,
            field_ids=query.field_ids,
        )
        cells: list[ResearchPanelCell] = []
        for row in self._rows_in(panel, window.requested):
            if (row.ticker, row.span_seq) not in wanted:
                continue
            for field_id in query.field_ids:
                found = self._cell(panel, row, field_id, lags[field_id])
                if found is None:
                    continue
                cells.append(
                    ResearchPanelCell(
                        as_of=row.session,
                        security_id=row.security_id,
                        field_id=field_id,
                        source_effective_date=found.content_date,
                        available_date=found.available_date,
                        value=found.value,
                        kind=found.kind,
                    )
                )
        cells.sort(key=lambda cell: (cell.as_of, cell.security_id, cell.field_id))
        return ResearchPanelResult(
            cells=tuple(cells),
            status=DataLoadStatus.OK if cells else DataLoadStatus.NO_DATA,
            snapshot_id=self._snapshot_id,
            warnings=panel.warnings,
            detail=None if cells else f"no panel cells — query={query}",
        )

    # ── FactorMetadataPort ────────────────────────────

    def resolve_factor_fields(self, field_ids: tuple[str, ...]) -> FactorMetadataSnapshot:
        """제공 필드만 계약을 돌려준다 — 없는 필드는 그래프 컴파일이 막는다."""
        return FactorMetadataSnapshot(
            data_snapshot_id=self._snapshot_id,
            fields=tuple(
                field_metadata(self._fields[field_id], self._fields[field_id].adjusted_field_id)
                for field_id in field_ids
                if field_id in self._fields
            ),
        )

    def factor_field_catalog(self) -> tuple[FieldMetadata, ...]:
        """compile 이 읽는 필드 계약 전부(P2-07). `resolve_factor_fields` 와 같은 변환을 거친다.

        그룹 필드(`group_series`)는 주지 않으므로 그래프의 그룹 연산은 compile 에서 unsupported
        다. P2-08 스파이크가 원장을 확인했다: `dataset_profile` 의 `classification.sector` 는 시점
        축 없는 KSIC 현재값(`point_in_time=false`)이고, WICS `sector_snapshot` 은 스냅샷 하나뿐이라
        과거 세션에 값이 없다. 월별 WICS 백필(`database/docs/WICS_PROBE.md` 7-5절, 라이선스 미결)이
        들어와야 PIT 그룹 필드를 낼 수 있다.
        """
        return self.resolve_factor_fields(tuple(self._fields)).fields

    def unavailable_factor_fields(self) -> Mapping[str, str]:
        """선언했지만 주지 않는 필드 → 사유(#316). compile 진단과 질의 거절이 같은 표를 읽는다.

        부팅 검사가 원천을 뺀 필드는 그 원천의 사유(조치 `CATALOG_REBUILD`·`LEDGER_SYNC`)이고,
        내주지 않는 필드(`UNSUPPORTED_FIELDS`)는 원장 `dataset_profile` 에 있으면
        `FIELD_NOT_PROVIDED`, 없으면 `FIELD_NOT_IN_LEDGER` 한 문장이다(#373).
        """
        reasons = {
            spec.field_id: reason
            for spec in FIELD_SPECS
            if (reason := self._source_reason[spec.source]) is not None
        }
        return reasons | {
            field_id: FIELD_NOT_PROVIDED if field_id in self._profile else FIELD_NOT_IN_LEDGER
            for field_id in UNSUPPORTED_FIELDS
        }

    # ── RawObservationPort ────────────────────────────────────────────────────

    def load_raw_observations(self, query: RawObservationQuery) -> RawObservationSet:
        """원래의 preview/backtest 호출 계약 — 취소는 선택 능력이라 no-op 체크포인트로 위임한다."""
        return self.load_raw_observations_cancellable(query, checkpoint=_noop_checkpoint)

    def load_raw_observations_cancellable(
        self,
        query: RawObservationQuery,
        *,
        checkpoint: Callable[[], None],
    ) -> RawObservationSet:
        """`load_raw_observations` 와 같은 결과 + 협조적 취소. 진행 보고 없이 위임한다."""
        return self.load_raw_observations_reporting(
            query, checkpoint=checkpoint, progress=_noop_progress
        )

    def load_raw_observations_reporting(
        self,
        query: RawObservationQuery,
        *,
        checkpoint: Callable[[], None],
        progress: Callable[[float], None],
    ) -> RawObservationSet:
        """`load_raw_observations` 와 같은 결과 + 협조적 취소 + 진행 보고.

        `progress` 는 격자 질의·격자 행 조립(0~`_LOAD_PANEL_END`), 관측 조립(~`_LOAD_ROWS_END`),
        정렬, `RawObservationSet` 생성 시 계약 검증(~1.0)을 지나며 오르고, 생성이 끝난 뒤 1.0 을
        받는다(이슈 #162). SQL 은 로딩 시간의 일부이고(실측 2년 약 2초, 4년 콜드 캐시 약 7초)
        대부분은 파이썬 행 조립과 검증이라 그 루프들이 `_CHECKPOINT_ROWS` 행마다 보고한다. SQL
        한 번은 나눌 수 없어 그 동안만 보고가 없다. 실패 값으로 끝나는 경로는 보고하지 않는다.

        `checkpoint` 는 (1) duckdb 로 내려가기 전 1회, (2) 행 조립 루프에서
        `_CHECKPOINT_ROWS` 행마다, (3) `RawObservationSet` 계약 검증 중
        (`validation_checkpoint`) 호출된다. 콜백이 던지는 예외는 그대로 올라간다 —
        정책은 애플리케이션 소유다. duckdb 질의 동안은 감시 스레드가 불러 취소면 질의를 끊는다
        (`_fetchall`, #160). checkpoint 없이 가장 오래 도는 구간은 관측 정렬이다(실원장 6개월
        구간 약 0.3초).
        """

        def failure(status: DataLoadStatus, detail: str) -> RawObservationSet:
            return RawObservationSet(
                status,
                self._snapshot_id,
                (),
                (),
                (),
                detail,
                validation_checkpoint=checkpoint,
            )

        checkpoint()
        request = self._raw_request(query)
        if isinstance(request, _RawRejection):
            return failure(request.status, request.detail)
        window, lags = request.window, request.lags
        panel = self._panel(
            window,
            lags,
            tickers=None,
            predicate=self._predicate(query.universe_id),
            field_ids=query.field_ids,
            checkpoint=checkpoint,
            progress=lambda fraction: progress(fraction * _LOAD_PANEL_END),
        )
        rows = tuple(self._rows_in(panel, window.sessions))
        observations: list[RawObservation] = []
        # `_Row.security_id` 는 부를 때마다 새 문자열이다 — 관측 행마다 사본을 두지 않는다
        security_ids: dict[tuple[str, int], str] = {}
        # (종목, 필드)마다 직전에 만든 셀. 같은 원장 셀 객체(분기 재무처럼 세션마다 같은 관측)면
        # 그 셀을 다시 쓴다 — 객체 동일성으로만 가르므로 값은 그대로다(5년 run 메모리 부족)
        previous: dict[tuple[tuple[str, int], str], tuple[_Observed, RawFieldValue]] = {}
        for index, row in enumerate(rows):
            if index % _CHECKPOINT_ROWS == 0:
                checkpoint()
                progress(_LOAD_PANEL_END + (_LOAD_ROWS_END - _LOAD_PANEL_END) * index / len(rows))
            security_key = (row.ticker, row.span_seq)
            fields: list[RawFieldValue] = []
            for field_id in query.field_ids:
                found = self._cell(panel, row, field_id, lags[field_id])
                if found is None:
                    continue
                last = previous.get((security_key, field_id))
                if last is not None and last[0] is found:
                    fields.append(last[1])
                    continue
                cell = RawFieldValue(
                    field_id=field_id,
                    value=found.value,
                    available_date=found.available_date,
                    # load_panel 과 **같은 `_Observed.kind`**(`_cell_kind`)를 쓴다 — 원장 뷰가
                    # 가린 행이면 MASKED, 값이 있으면 OBSERVED, 없으면 격자 테이블의
                    # `fill_kind` 가 말하는 종류(없으면 MISSING)다.
                    # 값 있는 셀을 OBSERVED 밖으로 보내면 포트 계약이 생성 시점에 깨지고,
                    # 두 포트가 다른 규칙을 쓰면 kind 가 셀 단위로 어긋난다.
                    kind=found.kind,
                )
                previous[(security_key, field_id)] = (found, cell)
                fields.append(cell)
            security_id = security_ids.get(security_key)
            if security_id is None:
                security_id = security_ids[security_key] = row.security_id
            observations.append(
                RawObservation(
                    as_of=row.session,
                    security_id=security_id,
                    universe_member=row.member,
                    fields=tuple(fields),
                    sector_id=None,  # classification.sector 는 현재값 라벨이라 미제공(DESIGN §7)
                    previous_weight=0.0,
                )
            )
        # 패널·행은 관측을 만드는 데만 쓴다. 정렬·계약 검증 동안 쥐지 않는다
        warnings = tuple(sorted({*window.warnings, *panel.warnings}))
        del panel, rows
        observations.sort(key=lambda item: (item.as_of, item.security_id))
        progress(_LOAD_SORTED)
        result = RawObservationSet(
            status=DataLoadStatus.OK if observations else DataLoadStatus.NO_DATA,
            data_snapshot_id=self._snapshot_id,
            sessions=window.requested,
            history_sessions=window.history,
            observations=tuple(observations),
            detail=None if observations else _no_members_detail(query),
            warnings=warnings,
            validation_checkpoint=checkpoint,
            validation_progress=lambda fraction: progress(
                _LOAD_SORTED + (1.0 - _LOAD_SORTED) * fraction
            ),
        )
        progress(1.0)
        return result

    def load_raw_panel(
        self,
        query: RawObservationQuery,
        *,
        checkpoint: Callable[[], None] = _noop_checkpoint,
        progress: Callable[[float], None] = _noop_progress,
    ) -> RawPanel:
        """`ColumnarRawObservationPort` 능력 — 같은 원시 관측을 행 객체 없이 열로 낸다(T2-03).

        결과는 `RawPanel.from_observation_set(self.load_raw_observations(query),
        field_ids=query.field_ids)` 와 셀마다 같다(columnar-tape spec 5절 L0). 구현과 규칙은
        `_raw_panel.load_raw_panel` 이 소유한다. 운영 파이프라인은 아직 이 능력을 쓰지 않는다
        (T4-01).
        """
        return _raw_panel.load_raw_panel(self, query, checkpoint=checkpoint, progress=progress)

    # ── MarketDataPort(홈 시장 블록) ──────────────────────────────────────────

    def latest_session(self) -> date | None:
        return _market.latest_session(self)

    def index_bars(self, index_name: str, end: date, sessions: int) -> tuple[IndexBar, ...]:
        return _market.index_bars(self, index_name, end, sessions)

    def flow_days(self, end: date, sessions: int) -> tuple[FlowDay, ...]:
        return _market.flow_days(self, end, sessions)

    def sector_members(self, session: date) -> SectorSnapshot | None:
        return _market.sector_members(self, session)

    # ── ChartPricePort(개별종목차트) ──────────────────────────────────────────

    def confirmed_session(self) -> date | None:
        if self._chart_confirmed is None:
            self._chart_confirmed = (_chart.confirmed_session(self),)
        return self._chart_confirmed[0]

    def chart_instruments(self) -> tuple[ChartInstrument, ...]:
        if self._chart_instruments is None:
            self._chart_instruments = _chart.chart_instruments(self)
        return self._chart_instruments

    def chart_history(self, instrument: InstrumentRef, end: date) -> ChartHistory | None:
        return _chart.chart_history(self, instrument, end)

    # ── MarketIndexPort ───────────────────────────────────────────────────────

    def load_market_index_closes(
        self, index_names: Sequence[str], start: date, end: date
    ) -> MarketIndexCloses:
        """원장 `index_daily` 의 지수 종가. 지수는 security 축이 아니라 백테스트 bar 로 내지 않는다
        (GAP-09) — 결과 옆 참고선 전용이다. 표가 없으면 사유로 답한다."""
        if INDEX_TABLE not in self._tables:
            return MarketIndexCloses(
                unavailable_reason="원장에 시장 지수 표(index_daily)가 없습니다."
            )
        names = sorted(set(index_names))
        if not names:
            return MarketIndexCloses()
        con = _open(None)
        try:
            rows = con.execute(
                f"SELECT index_name, date, close_idx FROM {self._source(INDEX_TABLE)} "
                f"WHERE index_name IN ({', '.join('?' for _ in names)}) "
                "AND date BETWEEN ? AND ? AND close_idx IS NOT NULL",
                [*names, start, end],
            ).fetchall()
        finally:
            con.close()
        closes: dict[str, dict[date, float]] = {}
        for name, day, close in rows:
            closes.setdefault(str(name), {})[_as_date(day, "index_daily.date")] = float(close)
        return MarketIndexCloses(closes)

    # ── BacktestDataPort ──────────────────────────────────────────────────────

    def load_backtest_dataset(self, query: BacktestDataQuery) -> BacktestDataset:
        """원주가 bar + 구간 + adj_factor 사건. `BacktestDataset` 에 status 가 없어 실패는 예외다 —
        모르거나 형식이 틀린 종목 id 는 `BacktestDataUnavailableError`(#361)."""
        requested = list(query.security_ids)
        if query.benchmark_security_id is not None and query.benchmark_security_id not in requested:
            requested.append(query.benchmark_security_id)
        parsed: dict[str, tuple[str, int]] = {}
        for security_id in requested:
            item = _parse_security_id(security_id)
            if item is None:
                raise BacktestDataUnavailableError(
                    f"malformed security_id — expected <ticker>{SECURITY_ID_SEP}<span_seq> "
                    f"got={security_id!r} (benchmark idx:* is not served — GAP-09)"
                )
            parsed[security_id] = item
        spans = {
            (span.ticker, span.span_seq): span
            for span in self._spans(sorted({ticker for ticker, _ in parsed.values()}))
        }
        unknown = sorted(sid for sid, key in parsed.items() if key not in spans)
        if unknown:
            raise BacktestDataUnavailableError(
                f"unknown security_id — not in {SPAN_TABLE}: {unknown}"
            )
        if FACTOR_TABLE not in self._builds:
            raise BacktestDataNotReadyError(
                f"원장 표 {FACTOR_TABLE} 이 없어 백테스트를 멈춘다 — 기업행위 사건 없이 돌리면 "
                f"분할·병합 구간의 손익이 조용히 틀린다. {LEDGER_SYNC} (table_missing)"
            )
        if self._event_feed_reason is not None:
            raise BacktestDataNotReadyError(
                f"원장이 접지 못한 층 이동({UNFOLDED_MACRO})을 읽지 못해 백테스트를 멈춘다 — 사건 "
                f"없이 돌리면 그 종목을 든 동안 손익이 층 배수만큼 튄다 — {self._event_feed_reason}"
            )
        tickers = tuple(sorted({ticker for ticker, _ in parsed.values()}))
        # 워밍업은 start 앞 거래일 달력으로 센다(`_window` 와 같은 달력). 모자라면 있는 만큼 읽는다.
        warmup = query.history_sessions_before_start
        first = max(bisect_left(self._sessions, query.start) - warmup, 0)
        read_from = min(query.start, self._sessions[first]) if warmup else query.start
        con = self._open_boot_catalog()  # 층 이동 사건을 카탈로그 뷰로 읽는다(#369)
        try:
            price_columns = {
                str(row[0])
                for row in con.execute(
                    f"DESCRIBE SELECT * FROM {self._source(PRICE_TABLE)}"
                ).fetchall()
            }
            basis_expr = BASIS_COLUMN if BASIS_COLUMN in price_columns else f"'{CONFIRMED_BASIS}'"
            price_rows = con.execute(
                f"""
                SELECT ticker, date, open, high, low, close, volume_shr, value_krw, price_kind,
                       {basis_expr} AS basis
                FROM {self._source(PRICE_TABLE)}
                WHERE ticker IN (SELECT {_KEYS_SQL})
                  AND date BETWEEN {_lit(read_from)} AND {_lit(query.end)}
                ORDER BY ticker, date
                """,
                [_keys_param(tickers)],
            ).fetchall()
            factor_rows = con.execute(
                f"""
                SELECT ticker, event_id, event_type, share_factor, apply_date
                FROM {self._source(FACTOR_TABLE)}
                WHERE factor_ok AND ticker IN (SELECT {_KEYS_SQL})
                ORDER BY ticker, apply_date, event_id
                """,
                [_keys_param(tickers)],
            ).fetchall()
            # 원장이 접지 못한 층 이동(`v_unfolded_event` 의 `factor_ok` 거짓 행)과 적용일
            # KRX 기준가, 그 앞 행 종가. PIT: 기준가는 적용일 개장 전에 공표되는 값이라 수량
            # 조정이 미래 가격을 읽지 않는다. 어느 재설정이 미접힘인지는 원장이 다음 세션
            # 정보로 가르지만(뷰의 PIT 예외) 수량 조정은 들고 있는 포지션의 회계라 전략
            # 판단(target tape)이 읽지 않는다. 앞 행은 정지일 기준가 행을 포함한다 — 원장
            # 기준가 원천이 비를 재는 분모(`sql/adj_factor.sql` bp)와 같아, 한 정지 구간에
            # 재설정이 여럿이어도 비가 겹쳐 곱해지지 않는다.
            unfolded_rows = con.execute(
                f"""
                WITH ev AS (
                    SELECT ticker, apply_date FROM {UNFOLDED_MACRO}({_lit(query.end)})
                    WHERE NOT factor_ok AND apply_date >= {_lit(read_from)}
                      AND ticker IN (SELECT {_KEYS_SQL})
                ),
                px AS (
                    SELECT ticker, date, close, base_price_krw FROM {self._source(PRICE_TABLE)}
                    WHERE ticker IN (SELECT ticker FROM ev)
                )
                SELECT e.ticker, e.apply_date, p.close, b.base_price_krw
                FROM ev e
                LEFT JOIN px b ON b.ticker = e.ticker AND b.date = e.apply_date
                ASOF LEFT JOIN px p ON p.ticker = e.ticker AND e.apply_date > p.date
                ORDER BY e.ticker, e.apply_date
                """,
                [_keys_param(tickers)],
            ).fetchall()
        finally:
            con.close()
        by_ticker: dict[str, list[tuple[str, tuple[str, int]]]] = {}
        for security_id, key in parsed.items():
            by_ticker.setdefault(key[0], []).append((security_id, key))
        bars: list[MarketBarRecord] = []
        history_bars: list[MarketBarRecord] = []
        n_reference = 0
        invalid_bars: list[InvalidBarRecord] = []
        n_provisional = 0
        for ticker, raw_date, open_, high, low, close, volume, value, kind, basis in price_rows:
            session = _as_date(raw_date, "price_daily.date")
            if basis is not None and str(basis) != CONFIRMED_BASIS:
                # 저녁 잠정 행 — 확정 전 키움 종가라 bar 로 내보내지 않는다. 구간 루프 **밖**에서
                # 세는 이유: `security_span` 은 KRX 축(stg_listing_daily)이라 저녁 판에서도 D 에
                # 멈춰 T 행이 아래 구간 필터에 조용히 걸린다 — 안에서 세면 건수가 0 이 된다.
                n_provisional += 1
                continue
            # 워밍업 행은 bar 와 같은 규칙으로 거르되 측정 구간 경고(버린 행 수)에는 세지 않는다.
            measured = session >= query.start
            for security_id, key in by_ticker[str(ticker)]:
                span = spans[key]
                if not span.first_date <= session <= span.last_date:
                    continue
                if kind == REFERENCE_KIND:
                    n_reference += int(measured)  # 기준가·정지일 — 커널 규약: 방출하지 않는다
                    continue
                prices = [_as_float(v, "price") for v in (open_, high, low, close)]
                o, h, lo, c = (0.0 if p is None else float(p) for p in prices)
                if min(o, h, lo, c) <= 0 or h < max(o, c) or lo > min(o, c):
                    # GAP-14(open NULL ∧ volume>0) 류 — Bar 가 거절하는 행. 거래된 날이라 정지와
                    # 가를 수 있게 세션을 넘긴다(이슈 #241).
                    if measured:
                        invalid_bars.append(InvalidBarRecord(session, security_id))
                    continue
                (bars if measured else history_bars).append(
                    MarketBarRecord(
                        session=session,
                        security_id=security_id,
                        open=o,
                        high=h,
                        low=lo,
                        close=c,
                        volume=_as_int(volume, "volume_shr"),
                        trading_value=_as_float(value, "value_krw"),
                    )
                )
        actions: list[CorporateActionRecord] = []
        history_actions: list[CorporateActionRecord] = []

        def holders(ticker: object, session: date) -> list[str]:
            """구간이 세션을 품는 요청 종목 id. 읽은 창 [read_from, end] 밖 세션이면 없다."""
            return [
                security_id
                for security_id, key in by_ticker[str(ticker)]
                if spans[key].first_date <= session <= spans[key].last_date
                and read_from <= session <= query.end
            ]

        def record(session: date, security_id: str, kind: str, ratio: float, detail: str) -> None:
            # 창 앞 워밍업 사건은 엔진에 넘기지 않는다 — 충격 σ 가 분할 날 수익률을 빼는 데만 쓴다
            (actions if session >= query.start else history_actions).append(
                CorporateActionRecord(session, security_id, kind, repr(ratio), detail)
            )

        for ticker, event_id, event_type, share_factor, raw_ts in factor_rows:
            if raw_ts is None:
                raise ValueError(f"apply_date is NULL on a factor_ok row — event_id={event_id}")
            session = _as_date(raw_ts, "apply_date")
            ratio = _as_float(share_factor, "share_factor")
            if str(event_type) in RATIO_DIRECTED_EVENT_TYPES:
                if ratio is None or ratio == 1:
                    raise ValueError(
                        f"share_factor cannot direct a ratio-directed event — "
                        f"event_id={event_id} event_type={event_type} "
                        f"share_factor={share_factor!r}"
                    )
                action_type = "split" if ratio > 1 else "reverse_split"
            else:
                action_type = EVENT_TYPE_MAP.get(str(event_type))
            if action_type is None:
                raise ValueError(
                    f"adj_factor.event_type outside adapter vocabulary — event_id={event_id} "
                    f"event_type={event_type!r} "
                    f"known={sorted(EVENT_TYPE_MAP) + sorted(RATIO_DIRECTED_EVENT_TYPES)}"
                )
            if ratio is None or (ratio > 1) != (action_type == "split"):
                raise ValueError(
                    f"share_factor direction contradicts event_type — event_id={event_id} "
                    f"event_type={event_type} share_factor={share_factor!r}"
                )
            for security_id in holders(ticker, session):
                record(session, security_id, action_type, ratio, str(event_id))
        # 원장이 접지 못한 층 이동(#369)은 적용일 KRX 기준가 비(앞 행 종가 ÷ 기준가)만큼
        # 보유 수량을 바꾸는 분할·병합으로 싣고 사건마다 경고한다. 원장은 그날의 기준가
        # 후보(기준가와 앞 행 종가가 있는 행)에서만 이 사건을 내므로 비를 못 세우면 원장
        # 모순이다 — 조정 없이 층 배수를 손익에 넣지 않고 멈춘다.
        unfolded: list[DataWarning] = []
        for ticker, raw_session, prev_close, base_price in unfolded_rows:
            session = _as_date(raw_session, f"{UNFOLDED_MACRO}.apply_date")
            prev = _as_float(prev_close, "price_daily.close")
            base = _as_float(base_price, "price_daily.base_price_krw")
            if not (prev and base and min(prev, base) > 0):
                raise ValueError(
                    "unfolded level shift without a base-price ratio — the ledger emits these "
                    f"only on base-price candidates — ticker={ticker} apply_date={session} "
                    f"prev_close={prev_close!r} base_price_krw={base_price!r}"
                )
            ratio = prev / base
            prices = f"prev_close={prev_close} base={base_price}"
            for security_id in holders(ticker, session):
                kind = "split" if ratio > 1 else "reverse_split"
                record(session, security_id, kind, ratio, f"원장 미접힘·기준가 비 {prices}")
                if session >= query.start:
                    unfolded.append(
                        DataWarning(
                            code="equity.unfolded_level_shift",
                            message=(
                                "원장이 계수를 내지 못한 층 이동을 적용일 KRX 기준가 비로 보유 "
                                f"수량을 조정하는 사건으로 실었다 — {security_id}@{session} "
                                f"ratio={ratio!r} {prices}"
                            ),
                        )
                    )
        for records in (bars, history_bars):
            records.sort(key=lambda bar: (bar.session, bar.security_id))
        actions.sort(key=lambda action: (action.session, action.security_id, action.detail))
        # 창 안 마지막 bar 뒤에 오는 사건(정지 중 감자·병합 뒤 상폐)은 엔진이 정산할 세션이 없어
        # run 전체를 죽인다(`CorporateActionWithoutBar`, engine/loop.py). 그래서 사건을 빼고 경고로
        # 남긴다.
        last_bar: dict[str, date] = {}
        for bar in bars:  # session 오름차순이라 마지막 대입이 마지막 bar
            last_bar[bar.security_id] = bar.session
        unsettleable = [
            action
            for action in actions
            if action.security_id not in last_bar or last_bar[action.security_id] < action.session
        ]
        if unsettleable:
            skipped = {(a.security_id, a.session, a.detail) for a in unsettleable}
            actions = [a for a in actions if (a.security_id, a.session, a.detail) not in skipped]
        memberships = tuple(
            UniverseMembershipRecord(
                security_id=security_id,
                first_session=max(spans[key].first_date, query.start),
                last_session=min(spans[key].last_date, query.end),
            )
            for security_id, key in parsed.items()
            if spans[key].first_date <= query.end and spans[key].last_date >= query.start
        )
        # 관측이 비어 끝난 구간(`coverage_gap`·`data_gap`)은 폐지가 아니라 싣지 않는다.
        delistings = tuple(
            DelistingRecord(security_id, spans[key].last_date)
            for security_id, key in sorted(parsed.items())
            if spans[key].end_reason == "delisted"
            and query.start <= spans[key].last_date < query.end
        )
        warnings: list[DataWarning] = []
        if n_reference:
            warnings.append(
                DataWarning(
                    code="equity.reference_rows_dropped",
                    message=(
                        "기준가 행(price_kind='reference', 거래정지일)은 bar로 내보내지 않았다 — "
                        f"dropped={n_reference}"
                    ),
                    severity=WarningSeverity.INFO,
                )
            )
        if n_provisional:
            warnings.append(
                DataWarning(
                    code="equity.provisional_rows_dropped",
                    message=(
                        f"price_daily.basis <> '{CONFIRMED_BASIS}' 행(저녁 잠정판 T 세션 — "
                        "KRX 확정 전 키움 종가)은 bar로 내보내지 않았다 — "
                        f"dropped={n_provisional}"
                    ),
                )
            )
        if invalid_bars:
            warnings.append(
                DataWarning(
                    code="equity.invalid_ohlc_rows_dropped",
                    message=(
                        "OHLC가 NULL·0 이하이거나 서로 맞지 않는 행을 버렸다(GAP-14) — "
                        f"dropped={len(invalid_bars)}"
                    ),
                )
            )
        if unsettleable:
            warnings.append(
                DataWarning(
                    code="equity.corporate_action_without_bar_dropped",
                    message=(
                        "창 안에서 사건 세션이나 그 뒤에 거래된 bar가 없는 기업 행동을 뺐다"
                        "(그 사건은 보유 수량에 반영되지 않는다) — "
                        f"dropped={len(unsettleable)} "
                        + ", ".join(
                            f"{a.security_id}@{a.session}:{a.action_type}"
                            for a in unsettleable[:10]
                        )
                    ),
                )
            )
        warnings.extend(unfolded)
        return BacktestDataset(
            data_snapshot_id=self._snapshot_id,
            sessions=self._sessions[
                bisect_left(self._sessions, query.start) : bisect_right(self._sessions, query.end)
            ],
            bars=tuple(bars),
            memberships=memberships,
            corporate_actions=tuple(actions),
            delistings=delistings,
            benchmark_security_id=query.benchmark_security_id,
            warnings=tuple(warnings),
            invalid_bars=tuple(invalid_bars),
            history_bars=tuple(history_bars),
            history_corporate_actions=tuple(history_actions),
        )

    # ── 패널 코어 ─────────────────────────────────────────────────────────────

    def _raw_request(self, query: RawObservationQuery) -> _RawRequest | _RawRejection:
        """원시 관측 질의를 판정한다 — 시장 → 유니버스 → 필드 → 창 순서로 첫 실패 사유를 낸다."""
        if query.market != MARKET:
            return _RawRejection(
                DataLoadStatus.INVALID_QUERY,
                f"unknown market — market={query.market!r} supported=({MARKET!r},)",
            )
        if query.universe_id not in self._policies:
            return _RawRejection(
                DataLoadStatus.INVALID_QUERY,
                f"unknown universe_id — universe_id={query.universe_id!r} "
                f"supported={sorted(self._policies)} ({POLICY_TABLE} build="
                f"{self._builds[POLICY_TABLE]})",
            )
        unknown = self._unknown_fields(query.field_ids)
        if unknown:
            return _RawRejection(DataLoadStatus.INVALID_QUERY, unknown)
        window = self._window(query.start, query.end, query.history_sessions_before_start)
        if isinstance(window, str):
            return _RawRejection(DataLoadStatus.NO_DATA, window)
        return _RawRequest(window, self._lags(query.field_ids, ()))

    def _unknown_fields(self, field_ids: Sequence[str]) -> str | None:
        unknown = sorted(set(field_ids) - set(self._fields))
        if not unknown:
            return None
        reasons = self.unavailable_factor_fields()
        notes = [f"{field_id}: {reasons[field_id]}" for field_id in unknown if field_id in reasons]
        detail = (
            f"unavailable field_id — unknown_fields={unknown} "
            f"supported={sorted(self._fields)} (mock 대체 없음)."
        )
        return detail + (" " + " | ".join(notes) if notes else "")

    def _lags(self, field_ids: Sequence[str], overrides: Sequence[object]) -> dict[str, int]:
        """field_id → 세션 랙. 기본은 `dataset_profile` 값이고 질의의 override 가 이긴다."""
        lags = {field_id: self._field_lag(field_id)[0] for field_id in field_ids}
        for item in overrides:
            field_id = getattr(item, "field_id", None)
            sessions = getattr(item, "sessions", None)
            if isinstance(field_id, str) and isinstance(sessions, int) and field_id in lags:
                lags[field_id] = sessions
        return lags

    def _predicate(self, universe_id: str) -> str:
        return " AND ".join(f"({rule})" for rule in self._policies[universe_id])

    def _window(self, start: date, end: date, history: int) -> _Window | str:
        """[start, end] 안 세션 + start 앞 `history` 세션. 커버리지 밖은 진단 문자열."""
        if start < self._sessions[0] or end > self.backfill_end:
            return (
                f"query outside coverage — start={start} end={end} "
                f"calendar={self._sessions[0]}..{self.backfill_end}"
            )
        first = bisect_left(self._sessions, start)
        last = bisect_right(self._sessions, end)
        if first >= last:
            return f"no sessions in range — start={start} end={end}"
        history_first = first - history
        warnings: tuple[str, ...] = ()
        if history_first < 0:
            warnings = (
                "워밍업 이력에 쓸 거래일 달력이 모자라 달력 시작부터 읽었다 — "
                f"requested={history} "
                f"available={first} calendar_start={self._sessions[0]} start={start}",
            )
            history_first = 0
        return _Window(
            history=self._sessions[history_first:first],
            requested=self._sessions[first:last],
            warnings=warnings,
        )

    def _spans(self, tickers: Sequence[str]) -> tuple[_Span, ...]:
        if not tickers:
            return ()
        con = _open(None)
        try:
            rows = con.execute(
                "SELECT ticker, span_seq, first_date, last_date, end_reason "
                f"FROM {self._source(SPAN_TABLE)} "
                f"WHERE ticker IN (SELECT {_KEYS_SQL}) ORDER BY ticker, span_seq",
                [_keys_param(tickers)],
            ).fetchall()
        finally:
            con.close()
        return tuple(
            _Span(
                str(ticker),
                _as_int(span_seq, "span_seq"),
                _as_date(first, "first_date"),
                _as_date(last, "last_date"),
                None if end_reason is None else str(end_reason),
            )
            for ticker, span_seq, first, last, end_reason in rows
        )

    @staticmethod
    def _fields_by_source(field_ids: Sequence[str]) -> dict[str, tuple[str, ...]]:
        """원천 이름 → 그 원천에서 읽을 field_id 들(선언 순서 유지)."""
        grouped: dict[str, list[str]] = {}
        for field_id in field_ids:
            grouped.setdefault(FIELD_BY_ID[field_id].source, []).append(field_id)
        return {name: tuple(items) for name, items in grouped.items()}

    def _relation(self, source: SourceSpec, as_of: date) -> str:
        """원천을 읽는 duckdb 관계식 — 테이블이면 parquet, 매크로면 as_of 를 넘긴 호출.

        격자 날짜 열이 `date` 가 아닌 표(WISE 지식 세션 격자, #608)는 그 날짜 식을 `date` 로 붙여
        감싼다 — 격자 질의(`_grid_sql`)와 커버율이 같은 열 이름을 읽는다.

        판 잇기(`carry_sessions`)가 있으면 판(날짜 식의 값)마다 그 판이 가장 최근 판인 세션들에
        펼친다. 세션 s 의 판은 s 이하에서 가장 늦은 판이고, s 가 그 판 세션에서 한도보다 멀면
        펼치지 않는다. 판 세션은 판 날짜 이하 마지막 거래일이다(달력 끝 뒤의 판 날짜도 그렇다).
        """
        if source.is_macro:
            return f"{source.relation}(as_of := {_lit(as_of)})"
        relation = self._source(source.relation)
        if source.date_expr is None:
            return relation
        if source.carry_sessions is None:
            return f"(SELECT *, {source.date_expr} AS date FROM {relation})"
        calendar = self._source(CALENDAR_TABLE)
        return f"""(
            WITH src AS (SELECT *, {source.date_expr} AS snap_date FROM {relation}),
            cal AS (SELECT date AS session, row_number() OVER (ORDER BY date) AS n FROM {calendar}),
            snap AS (
                SELECT s.snap_date, c.n AS snap_n
                FROM (SELECT DISTINCT snap_date FROM src) s
                ASOF JOIN cal c ON s.snap_date >= c.session
            ),
            served AS (
                SELECT c.session, p.snap_date
                FROM cal c ASOF JOIN snap p ON c.session >= p.snap_date
                WHERE c.n - p.snap_n <= {source.carry_sessions}
            )
            SELECT src.* EXCLUDE (snap_date), served.session AS date
            FROM src JOIN served USING (snap_date)
        )"""

    def _panel(
        self,
        window: _Window,
        lags: dict[str, int],
        *,
        tickers: tuple[str, ...] | None,
        predicate: str | None,
        field_ids: Sequence[str],
        checkpoint: Callable[[], None] = _noop_checkpoint,
        progress: Callable[[float], None] = _noop_progress,
    ) -> _Panel:
        """격자 행 + 원천별 관측을 한 번에 읽는다.

        `tickers` 가 없으면 `predicate` 가 창 안에서 한 번이라도 참인 종목 집합(정책 driven)이고,
        있으면 그 종목이다. GRID 원천은 랙만큼 앞 세션까지 더 읽고, LATEST 원천은 창 끝까지의
        관측을 전부 읽어 세션별 컷오프를 파이썬에서 bisect 한다. `progress` 는 격자(0~0.9)와
        LATEST 원천(~1.0) 진행을, `checkpoint` 는 duckdb 질의·격자 행·LATEST 관측 조립 중
        협조적 취소를 받는다.
        """
        grouped = self._fields_by_source(field_ids)
        grid_sources = [name for name in grouped if SOURCE_BY_NAME[name].mode is SourceMode.GRID]
        fetch = self._fetch_range(window, lags, field_ids)
        fetch_start, fetch_end = fetch.start, fetch.end
        rows = self._grid(
            grouped,
            grid_sources,
            fetch_start,
            fetch_end,
            tickers=tickers,
            predicate=predicate,
            checkpoint=checkpoint,
            progress=lambda fraction: progress(0.9 * fraction),
        )
        panel_tickers = tuple(sorted({row.ticker for row in rows.values()}))
        latest_sources = [
            name for name in grouped if SOURCE_BY_NAME[name].mode is SourceMode.LATEST
        ]
        corp_by_ticker: dict[str, str] = {}
        if any(SOURCE_BY_NAME[name].axis is SourceAxis.CORP for name in latest_sources):
            corp_by_ticker = self._corp_map(panel_tickers, checkpoint=checkpoint)
        latest: dict[str, dict[str, _LatestSeries]] = {}
        for name in latest_sources:
            source = SOURCE_BY_NAME[name]
            keys = (
                panel_tickers
                if source.axis is SourceAxis.TICKER
                else tuple(sorted(set(corp_by_ticker.values())))
            )
            latest[name] = self._latest(
                source, grouped[name], keys, fetch_end, checkpoint=checkpoint
            )
        progress(1.0)
        return _Panel(rows, latest, corp_by_ticker, fetch.warnings)

    def _fetch_range(
        self, window: _Window, lags: dict[str, int], field_ids: Sequence[str]
    ) -> _FetchRange:
        """격자를 읽을 범위 — 랙 n 셀이 n 세션 앞 행을 읽으므로 최대 랙만큼 앞에서 시작한다."""
        max_lag = max((lags[f] for f in field_ids), default=0)
        first_index = self._session_index[window.sessions[0]]
        warnings: tuple[str, ...] = ()
        if first_index - max_lag < 0 and max_lag > 0:
            warnings = (
                "랙만큼 거슬러 올라갈 거래일 달력이 모자라 달력 시작부터 읽었다 — "
                f"max_lag={max_lag} "
                f"first_session={window.sessions[0]} calendar_start={self._sessions[0]}",
            )
        start = self._sessions[max(first_index - max_lag, 0)]
        return _FetchRange(start, window.sessions[-1], warnings)

    def _grid_sql(
        self,
        grouped: dict[str, tuple[str, ...]],
        grid_sources: Sequence[str],
        fetch_start: date,
        fetch_end: date,
        *,
        tickers: tuple[str, ...] | None,
        predicate: str | None,
    ) -> _GridSql:
        """`universe_daily` × `security_span` 격자에 GRID 원천을 (ticker, date) 로 붙이는 질의.

        행 경로(`_grid`)와 열 경로(`_raw_panel.load_raw_panel`)가 이 질의 하나를 쓴다. 결과 열
        이름은 `_GridSql` 이 적는다.
        """
        member_expr = (
            f"coalesce(({predicate}), FALSE)" if predicate is not None else "NULL::BOOLEAN"
        )
        selection = (
            "SELECT DISTINCT ticker FROM u WHERE member"
            if tickers is None
            else f"SELECT {_KEYS_SQL} AS ticker"
        )
        params: list[object] = [] if tickers is None else [_keys_param(tickers)]
        joins: list[str] = []
        selects: list[str] = []
        layout: list[tuple[str, tuple[str, ...]]] = []
        for index, name in enumerate(grid_sources):
            source = SOURCE_BY_NAME[name]
            fields = grouped[name]
            columns = ", ".join(
                f"{self._fields[field_id].expr} AS c{position}"
                for position, field_id in enumerate(fields)
            )
            where = [
                f"date BETWEEN {_lit(fetch_start)} AND {_lit(fetch_end)}",
                f"{source.key_column} IN (SELECT ticker FROM sel)",
            ]
            # `row_filter` 는 두 모드에 다 건다 — `_coverage` 가 이미 GRID 에도 걸고 있어
            # 여기서 빠뜨리면 커버율과 실제로 읽는 행이 어긋난다(현재 GRID 원천 중 선언한 것은
            # 없지만 선언표의 뜻은 모드와 무관하다).
            if source.row_filter:
                where.append(f"({source.row_filter})")
            picked = (
                f"SELECT {source.key_column} AS k, date AS d, {source.available_expr} AS av, "
                f"{source.content_expr} AS ct, {source.kind_expr or 'NULL'} AS kd, "
                f"{source.masked_expr or 'FALSE'} AS mk, {columns} "
                f"FROM {self._relation(source, fetch_end)} WHERE {' AND '.join(where)}"
            )
            if source.pick_order is not None:
                # 격자 셀에 원장 행이 둘 이상 올 수 있는 원천(`flow_daily` 는 grain 에 src 가
                # 든다) — 선언된 순서로 한 행을 고른다. 고르지 않으면 LEFT JOIN 이 격자 행을
                # 불려 (ticker, date) 중복으로 죽는다.
                picked = (
                    f"{picked} QUALIFY row_number() OVER (PARTITION BY {source.key_column}, "
                    f"date ORDER BY {source.pick_order}) = 1"
                )
            joins.append(
                f"LEFT JOIN ({picked}) g{index} ON g{index}.k = r.ticker AND g{index}.d = r.date"
            )
            selects.append(
                f"g{index}.k IS NOT NULL AS p{index}, g{index}.av AS a{index}, "
                f"g{index}.ct AS t{index}, g{index}.kd AS k{index}, g{index}.mk AS m{index}, "
                + ", ".join(
                    f"g{index}.c{position} AS v{index}_{position}"
                    for position in range(len(fields))
                )
            )
            layout.append((name, fields))
        sql = f"""
            WITH u AS (
                SELECT u.date, u.ticker, {member_expr} AS member
                FROM {self._source(UNIVERSE_TABLE)} u
                WHERE u.date BETWEEN {_lit(fetch_start)} AND {_lit(fetch_end)}
            ),
            sel AS ({selection}),
            r AS (
                SELECT u.date, u.ticker, s.span_seq, u.member
                FROM u JOIN sel USING (ticker)
                JOIN {self._source(SPAN_TABLE)} s
                  ON s.ticker = u.ticker AND u.date BETWEEN s.first_date AND s.last_date
            )
            SELECT r.date AS d, r.ticker AS ticker, r.span_seq AS span_seq,
                   r.member AS member{"".join(", " + s for s in selects)}
            FROM r
            {" ".join(joins)}
            ORDER BY r.date, r.ticker, r.span_seq
        """
        return _GridSql(sql, params, tuple(layout))

    def _grid(
        self,
        grouped: dict[str, tuple[str, ...]],
        grid_sources: Sequence[str],
        fetch_start: date,
        fetch_end: date,
        *,
        tickers: tuple[str, ...] | None,
        predicate: str | None,
        checkpoint: Callable[[], None] = _noop_checkpoint,
        progress: Callable[[float], None] = _noop_progress,
    ) -> dict[tuple[str, date], _Row]:
        """`_grid_sql` 격자 행을 (ticker, date) 로 조립한다.

        질의가 끝나면 `_GRID_FETCHED`, 파이썬 행 조립 동안 `_CHECKPOINT_ROWS` 행마다 그 뒤를 채워
        1.0 까지 보고한다. 조립 루프가 질의보다 훨씬 길다(2년 구간 실측 약 8.5초 대 2초).
        """
        grid = self._grid_sql(
            grouped,
            grid_sources,
            fetch_start,
            fetch_end,
            tickers=tickers,
            predicate=predicate,
        )
        con = self._connect(SOURCE_BY_NAME[name] for name in grid_sources)
        try:
            raw_rows = _fetchall(con, grid.sql, grid.params, checkpoint)
        finally:
            con.close()
        progress(_GRID_FETCHED)
        rows: dict[tuple[str, date], _Row] = {}
        # 행마다 새로 생기는 날짜·티커 객체를 하나씩만 둔다. 값은 같고 관측 행 수만큼의 사본이
        # 세션·종목 수만큼으로 준다(5년 실데이터 run 메모리 부족).
        date_pool: dict[date, date] = {}
        ticker_pool: dict[str, str] = {}
        total = len(raw_rows)
        # 다 읽은 원본 행을 바로 놓는다(뒤에서 꺼내 순서를 지킨다)
        raw_rows.reverse()
        index = -1
        while raw_rows:
            raw = raw_rows.pop()
            index += 1
            if index % _CHECKPOINT_ROWS == 0:
                checkpoint()
                progress(_GRID_FETCHED + (1.0 - _GRID_FETCHED) * index / total)
            session = _shared(date_pool, _as_date(raw[0], "universe_daily.date"))
            ticker = _shared(ticker_pool, str(raw[1]))
            cells: dict[str, _Observed] = {}
            offset = 4
            for name, fields in grid.layout:
                present = bool(raw[offset])
                available = raw[offset + 1]
                content = raw[offset + 2]
                fill_kind = raw[offset + 3]
                masked = bool(raw[offset + 4])
                if present and available is not None and content is not None:
                    source = SOURCE_BY_NAME[name]
                    for position, field_id in enumerate(fields):
                        value, kind = _cell_kind(
                            _as_float(raw[offset + 5 + position], field_id),
                            fill_kind,
                            masked,
                            source.omitted_is_zero,
                        )
                        cells[field_id] = _Observed(
                            value,
                            _shared(
                                date_pool,
                                _as_date(available, f"{source.relation}.{source.available_expr}"),
                            ),
                            _shared(
                                date_pool,
                                _as_date(content, f"{source.relation}.{source.content_expr}"),
                            ),
                            kind,
                        )
                offset += 5 + len(fields)
            row = _Row(
                session=session,
                ticker=ticker,
                span_seq=_as_int(raw[2], "span_seq"),
                member=bool(raw[3]),
                cells=cells,
            )
            key = (ticker, session)
            if key in rows:
                raise EquityDuckdbSetupError(
                    f"duplicate (ticker, date) in {UNIVERSE_TABLE}×{SPAN_TABLE} — key={key}"
                )
            rows[key] = row
        progress(1.0)
        return rows

    def _corp_map(
        self, tickers: Sequence[str], *, checkpoint: Callable[[], None]
    ) -> dict[str, str]:
        """티커 → 법인. `corp_ticker` 는 시점축 없는 현재 스냅샷이다(DESIGN §4-5 6)."""
        if not tickers or CORP_TICKER_TABLE not in self._builds:
            return {}
        con = _open(None)
        try:
            rows = _fetchall(
                con,
                f"SELECT ticker, corp_code FROM {self._source(CORP_TICKER_TABLE)} "
                f"WHERE ticker IN (SELECT {_KEYS_SQL}) AND corp_code IS NOT NULL",
                [_keys_param(tickers)],
                checkpoint,
            )
        finally:
            con.close()
        return {str(ticker): str(corp) for ticker, corp in rows}

    def _latest_sql(
        self, source: SourceSpec, fields: tuple[str, ...], fetch_end: date
    ) -> _LatestSql:
        """LATEST 원천 하나를 (축 키, 공개일)마다 한 행으로 줄여 읽는 질의.

        행 경로(`_latest`)와 열 경로(`_raw_panel.load_raw_panel`)가 이 질의 하나를 쓴다. 결과 열
        이름은 `_LatestSql` 이 적는다. 축 키 목록은 `_KEYS_SQL` 자리 파라미터 하나다.
        """
        outputs = {
            f"c{position}": self._fields[field_id].expr for position, field_id in enumerate(fields)
        }
        # 행보다 늦게 공개되는 필드(재무 TTM, #238)는 값 뒤에 그 공개일 열을 함께 읽는다.
        late = {
            position: expr
            for position, field_id in enumerate(fields)
            if (expr := self._fields[field_id].available_expr) is not None
        }
        outputs |= {f"a{position}": expr for position, expr in late.items()}
        columns = ", ".join(f"{expr} AS {name}" for name, expr in outputs.items())
        relation = self._relation(source, fetch_end)
        where = [f"{source.available_expr} <= {_lit(fetch_end)}"]
        if source.row_filter:
            where.append(f"({source.row_filter})")
        where.append(f"{source.key_column} IN (SELECT {_KEYS_SQL})")
        predicate = " AND ".join(where)
        picks = ", ".join(outputs)
        if source.reduce is Reduce.SUM:
            sql = (
                f"SELECT {source.key_column} AS k, {source.available_expr} AS av, "
                f"max({source.content_expr}) AS ct, {columns} "
                f"FROM {relation} WHERE {predicate} "
                f"GROUP BY {source.key_column}, {source.available_expr} ORDER BY k, av"
            )
        else:
            sql = (
                f"SELECT k, av, ct, {picks} FROM ("
                f"SELECT {source.key_column} AS k, {source.available_expr} AS av, "
                f"{source.content_expr} AS ct, {columns}, row_number() OVER ("
                f"PARTITION BY {source.key_column}, {source.available_expr} "
                f"ORDER BY {source.pick_order}) AS rn "
                f"FROM {relation} WHERE {predicate}) WHERE rn = 1 ORDER BY k, av"
            )
        return _LatestSql(sql, late)

    def _latest(
        self,
        source: SourceSpec,
        fields: tuple[str, ...],
        keys: Sequence[str],
        fetch_end: date,
        *,
        checkpoint: Callable[[], None],
    ) -> dict[str, _LatestSeries]:
        """축 키 → `available_date` 오름차순 관측열. `reduce` 가 grain 을 (키, 공개일)로 줄인다.

        `checkpoint` 는 질의 동안(`_fetchall`)과 관측 조립 중 `_CHECKPOINT_ROWS` 행마다 부른다.
        """
        if not keys:
            return {}
        latest_sql = self._latest_sql(source, fields, fetch_end)
        late = latest_sql.late
        con = self._connect([source])
        try:
            raw_rows = _fetchall(con, latest_sql.sql, [_keys_param(keys)], checkpoint)
        finally:
            con.close()
        dates: dict[str, list[date]] = {}
        cells: dict[str, list[dict[str, _Observed]]] = {}
        for index, raw in enumerate(raw_rows):
            if index % _CHECKPOINT_ROWS == 0:
                checkpoint()
            key = str(raw[0])
            available = _as_date(raw[1], f"{source.relation}.{source.available_expr}")
            content_raw = raw[2]
            content = (
                available
                if content_raw is None
                else _as_date(content_raw, f"{source.relation}.{source.content_expr}")
            )
            # LATEST 원천에는 `fill_kind` 축이 없다 — 셀 종류는 값 유무로만 갈린다.
            known = dict(zip(late, raw[3 + len(fields) :], strict=True))
            entry: dict[str, _Observed] = {}
            for position, field_id in enumerate(fields):
                value, kind = _cell_kind(_as_float(raw[3 + position], field_id), None)
                field_available = (
                    _as_date(known[position], f"{source.relation}.{late[position]}")
                    if position in known
                    else available
                )
                entry[field_id] = _Observed(value, field_available, content, kind)
            dates.setdefault(key, []).append(available)
            cells.setdefault(key, []).append(entry)
        return {key: _LatestSeries(tuple(dates[key]), tuple(cells[key])) for key in dates}

    @staticmethod
    def _rows_in(panel: _Panel, sessions: Sequence[date]) -> Iterator[_Row]:
        wanted = set(sessions)
        for row in panel.rows.values():
            if row.session in wanted:
                yield row

    def _cell(self, panel: _Panel, row: _Row, field_id: str, lag: int) -> _Observed | None:
        """`row.session` 에서 랙 `lag` 만큼 물린 셀. 관측이 없으면 None(합성하지 않는다)."""
        index = self._session_index[row.session] - lag
        if index < 0:
            return None
        cutoff = self._sessions[index]
        source = SOURCE_BY_NAME[self._fields[field_id].source]
        if source.mode is SourceMode.GRID:
            found = panel.rows.get((row.ticker, cutoff))
            # 랙이 상장 공백을 건너도 이전 상장 구간의 값을 새 종목 신원에 싣지 않는다.
            if found is None or found.span_seq != row.span_seq:
                return None
            return found.cells.get(field_id)
        key = (
            row.ticker if source.axis is SourceAxis.TICKER else panel.corp_by_ticker.get(row.ticker)
        )
        series = panel.latest.get(source.name, {}).get(key) if key is not None else None
        if series is None:
            return None
        position = bisect_right(series.dates, cutoff) - 1
        if position < 0:
            return None
        found = series.cells[position][field_id]
        # 행은 보이는데 이 필드 값은 더 늦게 공개된다(재무 TTM 창 안 분기의 늦은 정정본, #238).
        # 그때까지는 다른 행 값으로 대신하지 않고 결측이다.
        if found.available_date > cutoff:
            return _Observed(None, series.dates[position], found.content_date, CellKind.MISSING)
        return found


# `_raw_panel` 은 이 모듈의 규칙(`_cell_kind`·`_grid_sql`·`_latest_sql`)을 가져다 쓴다. 맨 위에서
# 불러오면 순환 import 라 정의가 모두 끝난 여기서 모듈을 불러온다(이름이 아니라 모듈이라 어느 쪽을
# 먼저 불러도 된다). 호출 때 불러오지 않는다 — run worker 는 판본 대조 뒤 처음 import 되는 프로젝트
# 모듈을 거절한다(run-worker spec D7, #591 2차 리뷰 P3-1).
# `_market`(홈 시장 블록 행)·`_chart`(개별종목차트 행)도 같은 이유로 여기서 불러온다.
from . import (  # noqa: E402  # reason: 위 순환 import 를 모듈 끝에서 푼다
    _chart,
    _market,
    _raw_panel,
)
