"""stage 규칙의 타입·컬럼 종류·헬퍼 (STAGE_DESIGN v2.2 §3·§5). 테이블 선언은 rules_<source>.py.

(p,s) 는 survey v2 전수 측정(`survey_out/v2/ps_table.json`) + 여유 자릿수 PS_HEADROOM_DIGITS.
컬럼 참조는 원장 실명(`pragma_table_info` 로 G0 가 선검증)이며, 식별자는 숫자 캐스팅·zfill 금지.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

# 2.6.0: 참조표 룩업 공개일도 접수번호 날짜보다 이르지 않다(J-41, N-26 4.2)
# (10-09 핫픽스, 판본 그대로) 컨센서스 월간 G8: 5001·5002 한쪽만 빈 값은 불일치가 아니라 n_one_side_null 로 기록만 — 산출 행 불변
# 2.7.0: stg_fin_wise·_q 연속 판 접기 — 같은 (종목, ep, pkey) 의 바로 앞 원장 blob 과 sha256 이 같으면
#        파싱 전에 버린다(§1 예외 (f), 묶음 7 N-37). 두 표 fetched_date 뜻이 '그 원문을 처음 본 날'로 바뀐다
# 2.8.0: stg_flow_postclose_kiwoom 추가 — 장 마감 직후 원장(postclose.db) ka10060, stg_flow_daily_kiwoom 과 같은
#        열 규칙 + price_valid·collected_at(컷오버 PR-2). G4 골든 물려받기(golden_from). 다른 표 산출 불변
# 2.9.0: ka10060 거래량(volume_shr) = `acc_trde_qty`, 그 열이 NULL 인 행(10-22 저녁 키움 응답 변경 전에 처음 관측된
#        행)만 `acc_trde_prica` — ColumnRule.fallback_src. 10-22 부터의 행만 값이 바뀐다(거래대금 → 거래량)
# 2.10.0: WISE blob 표 7개(`rules_wise._blob_table` — 연간·분기·매트릭스·재무 2·의견 2)에 수집 시각 `fetched_at_utc` 열 추가(#608) — equity S26 이 행마다
#        가용일(장 전 수집은 그날 쓴다)을 센다. 기존 열·행 산출 불변, 열 하나 추가.
#        W 계보(feat/equity-wise-fields)에서 2.9.0 으로 매겼던 것을 갈래 병합 때 다시 매김 — 서버 임시 빌드
#        snap_20261022T232524Z 의 2.9.0 은 이 변경이다(운영 빌드 기록의 2.9.0 은 위 ka10060 줄)
# 2.11.0: 문서층 `stg_doc_prelim` 추가 — 잠정실적 공정공시 서식 표(파서 p1.6, N-64). 다른 표 산출 불변
# 2.12.0: `stg_rcept_dt_map` 접수일이 갈린 접수번호는 늦은 날짜 하나(N-82, `key_conflict_keep_max`). 갈린 키가
#        없으면 산출 불변(12-11 원천 1행 정리 뒤 0건) — 공개일 참조표라 전파는 `rules.affected_between` 이 센다
# 2.13.0: 매크로 6표 추가 — 별도 원장 `macro.db`(N-100, `rules_macro`). 다른 표 산출 불변
# 2.14.0: `stg_analyst_summary` 요약이 '3개월 의견 없음'인데 같은 화면 제공처별 표에 기준일 3달력월 전보다 뒤의 의견이 있으면
#        추정기관수를 0 이 아니라 모름(NULL)으로 둔다(N-118). 9-01 ~ 12-25 에서 12-25 의 372행만 바뀐다
RULES_VERSION = "2.14.0"
# 판본마다 산출이 **직접** 바뀐 표(연구 DB S1-a) — 판본을 올리면 여기 한 줄을 더한다(규율 테스트가 현재 판본이
# 키에 있는지 본다). 건전성 C4·조용한 손실 검사는 판본이 바뀐 날 이 선언과 그 전파(공개일 참조표 `rules.affected_between`,
# equity 는 표 입력)에 든 표만 '규칙 변경'으로 빼고 나머지는 판본을 넘어 대조한다. 맨 앞 판본이 선언 시작이다 —
# 그 앞 판본에서 넘어오는 대조는 None(전부 바뀜, 선언 전 동작)이라 맨 앞 판본의 집합은 기록으로만 남는다.
RULES_CHANGED: dict[str, frozenset[str]] = {
    "2.9.0": frozenset({"stg_flow_daily_kiwoom"}),
    "2.10.0": frozenset({"stg_analyst_broker", "stg_analyst_summary", "stg_consensus_annual",
                         "stg_consensus_matrix", "stg_consensus_quarterly", "stg_fin_wise",
                         "stg_fin_wise_q"}),
    "2.11.0": frozenset({"stg_doc_prelim"}),
    "2.12.0": frozenset({"stg_rcept_dt_map"}),
    "2.13.0": frozenset({"stg_macro_drv_index_daily", "stg_macro_ecos", "stg_macro_fut_daily", "stg_macro_ingest",
                         "stg_macro_kis_ovs", "stg_macro_opt_daily"}),
    "2.14.0": frozenset({"stg_analyst_summary"}),
}
# N-82 `key_conflict_keep_max` 표의 G3 기록형 지표 — 값이 갈려 최댓값 판을 고른 키 수(build 가 싣고 health C4 가 읽는다)
KEY_CONFLICT_METRIC = "n_key_conflict_kept_max"
PS_HEADROOM_DIGITS = 2   # survey 최대 자릿수 + 2 (성장 여유). 초과 = cast_failed → G2


def declared_changes(declared: Mapping[str, frozenset[str]], prev: str, cur: str) -> frozenset[str] | None:
    """판본 (prev, cur] 사이 선언의 합집합 — stage·equity `RULES_CHANGED` 가 함께 쓴다. prev == cur 면 빈 집합.

    prev·cur 가 선언에 없거나(선언 시작 전 판본 · 선언 밖 갈래 판본) prev 가 cur 보다 뒤면(되돌림) None 이다 —
    읽는 쪽은 그 층 표가 전부 바뀐 것으로 본다(fail-safe). 판본 순서는 숫자 마디로 정한다(문자열로는 2.9.0 > 2.10.0).
    """
    if prev == cur:
        return frozenset()
    if prev not in declared or cur not in declared:
        return None
    order = sorted(declared, key=lambda v: tuple(int(n) for n in re.findall(r"\d+", v)))
    lo, hi = order.index(prev), order.index(cur)
    if lo > hi:
        return None
    return frozenset().union(*(declared[v] for v in order[lo + 1:hi + 1]))


def changed_between(prev: str, cur: str) -> frozenset[str] | None:
    """stage 판본 (prev, cur] 이 산출을 직접 바꾼 표. None = 선언이 없어 전부 바뀐 것으로 본다."""
    return declared_changes(RULES_CHANGED, prev, cur)


# 빌드 basis — 하루 2판 규약 (플랜 v2 §4 Task B.1). 빌드 id 접두어가 판을 구분한다:
# 저녁 잠정판 `e_`(키움 종가 축) · 아침 확정판 `m_`(KRX 축) · 사람이 돌린 판 `b_`.
# equity 층도 같은 접두어를 쓴다 — MANIFEST 의 `basis` 는 이 접두어에서 파생한다.
BASIS_MANUAL = "manual"
BASIS_PREFIX: dict[str, str] = {"evening": "e_", "morning": "m_", BASIS_MANUAL: "b_"}
# 주말 보강판(N-45) `s_` — factor_inputs·모델 층만 짓는 판이다. stage·equity 의 `--basis` 선택지(위
# BASIS_PREFIX)에는 넣지 않고 빌드 id 접두어 대응에만 더한다(두 층은 이 판을 짓지 않는다)
BASIS_SUPPLEMENT = "supplement"
_DERIVED_BASIS_PREFIX: dict[str, str] = {BASIS_SUPPLEMENT: "s_"}
_BASIS_BY_PREFIX: dict[str, str] = {v: k for k, v in {**BASIS_PREFIX,
                                                     **_DERIVED_BASIS_PREFIX}.items()}
BUILD_ID_TIME_FORMAT = "%Y%m%dT%H%M%S_%fZ"


def make_build_id(basis: str, now: datetime | None = None) -> str:
    """`<접두어><UTC 시각>` 빌드 id. 모르는 basis 는 예외 — 조용히 `b_` 로 떨어지지 않는다."""
    prefix = BASIS_PREFIX.get(basis) or _DERIVED_BASIS_PREFIX.get(basis)
    if prefix is None:
        raise ValueError(f"unknown build basis: basis={basis!r} "
                         f"allowed={sorted({**BASIS_PREFIX, **_DERIVED_BASIS_PREFIX})}")
    return prefix + (now or datetime.now(UTC)).strftime(BUILD_ID_TIME_FORMAT)


def basis_of_build_id(build_id: str) -> str:
    """빌드 id 접두어 → basis. 모르는 접두어(구 레코드·픽스처 포함)는 manual."""
    return _BASIS_BY_PREFIX.get(build_id[:2], BASIS_MANUAL)


def build_id_time(build_id: str) -> datetime | None:
    """빌드 id 가 박은 UTC 시작 시각. 형식이 다른 id(테스트 픽스처 등)는 None."""
    try:
        return datetime.strptime(build_id[2:], BUILD_ID_TIME_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        return None


KIND_TEXT = "text"
KIND_NUMERIC = "numeric"
KIND_DATE_YMD8 = "date_yyyymmdd"
KIND_DATE_ISO = "date_iso"          # YYYY-MM-DD
KIND_DATE_SLASH = "date_slash"      # YYYY/MM/DD (WISE 관측 라벨)
KIND_DATE_KOREAN = "date_korean"    # YYYY년 MM월 DD일 (DART DS005)
KIND_DATE_DOT = "date_dot"          # YYYY.MM.DD (dart_capital.isu_dcrs_de — SPEC §2-14)
KIND_DATE_YY_SLASH = "date_yy_slash"  # YY/MM/DD (WISE cTB24 최종일자 — %y: 00~68 → 20xx)
KIND_BOOL = "bool"
DATE_FORMATS: dict[str, str] = {KIND_DATE_YMD8: "%Y%m%d", KIND_DATE_ISO: "%Y-%m-%d",
                                KIND_DATE_SLASH: "%Y/%m/%d", KIND_DATE_KOREAN: "%Y년 %m월 %d일",
                                KIND_DATE_DOT: "%Y.%m.%d", KIND_DATE_YY_SLASH: "%y/%m/%d"}


def is_castable(kind: str) -> bool:
    """캐스팅(=miss_kind 기록) 대상 종류 — text 만 제외."""
    return kind != KIND_TEXT


@dataclass(frozen=True)
class ColumnRule:
    src: str                    # 원장 컬럼 실명
    name: str                   # stage 컬럼명 (단위 접미사 규약: _krw · _shr · _pct)
    kind: str
    precision: int | None = None
    scale: int | None = None
    sign: str = "keep"          # abs | strip_plus | keep (§5 부호 정책)
    unit_scale: int | None = None   # 단위 스케일 (백만원 ×1_000_000 → _krw). 캐스트 전 곱
    expected_len: int | None = None
    zero_is_missing: bool = False   # 원문 '0'·'0.00'·'00000000' → NULL + ledger_zero (KRX OHL·KIS)
    normalize_text: bool = False    # §5 문자열 정규화 — 식별자·조인 키에는 금지
    strip_tags: bool = False        # 정규화 뒤 <…> 제거 — WISE 라벨만. DART '<주1>' 은 각주
    key: bool = False
    required: bool = False          # 키는 아니지만 NULL 이면 행이 무의미 → reject(required_null)
    nonempty_flag: str | None = None  # 빈값 여부 불린 컬럼 병기 (예: sect_available)
    blank_is_value: bool = False    # 키의 '' 를 값으로 인정(key_missing 아님) — ws_call_log.pkey
    # 원천이 필드를 옮긴 열 — src 가 NULL 인 행(그 열이 생기기 전에 처음 관측된 행)은 이 원장 열 원문을 쓴다.
    # src 열이 원장에 아예 없으면(옛 판) 전 행이 이 열이다. '' 는 NULL 이 아니라 결측으로 남는다 — ka10060 거래량만
    fallback_src: str | None = None

    def src_sql(self, alias: str, prefix: str = "") -> str:
        """원장 원문 식(`alias."prefix+src"`) — `fallback_src` 가 있으면 src 가 NULL 인 행만 그 열 원문."""
        own = f'{alias}."{prefix}{self.src}"'
        if self.fallback_src is None:
            return own
        return f'coalesce({own}, {alias}."{prefix}{self.fallback_src}")'

    @property
    def decimal_type(self) -> str:
        if self.kind != KIND_NUMERIC or self.precision is None or self.scale is None:
            raise ValueError(f"decimal_type on non-numeric column: {self.name} kind={self.kind}")
        return f"DECIMAL({self.precision},{self.scale})"


@dataclass(frozen=True)
class ExtraColumn:
    """categorize 파생 컬럼 — 같은 행의 원장 컬럼만 참조하는 SQL (`s."원장컬럼"`). §1 1:1 안.

    예외 하나: `normalize_text` 컬럼의 **정규화 판**을 쓰려면 `build.py _stage_sql` 이 거는
    조인 별칭 `nm_<원장컬럼>`(`coalesce(nm_x.norm, s."x")`)을 참조한다 — 소비층이 보는 값은
    원장 원문이 아니라 stage 가 적은 정규화 판이기 때문이다(`stg_fin.account_nm_norm`).
    """

    name: str
    sql: str


@dataclass(frozen=True)
class SourceRef:
    db: str
    table: str
    src_tag: str


@dataclass(frozen=True)
class Invariant:
    """G3 불변식 — stage 컬럼 위 '위반 행' 술어. 0 이어야 통과."""

    key: str
    violation_sql: str


@dataclass(frozen=True)
class CrossCheck:
    """G9 교차 소스 회귀 — 원장 직접 대조 (stage 간 아님)."""

    db: str
    table: str
    join_sql: str          # o = 원장, s = stage
    close_match_sql: str
    volume_match_sql: str


@dataclass(frozen=True)
class BlobSource:
    """§1 예외 (c)·(e) — 원장 blob 을 파이썬 파서로 N행 언네스트. sources[0] 이 원장(ATTACH·G0)."""

    db: str
    table: str
    eps: tuple[str, ...]
    parser: str                                  # parsers.PARSERS 키
    required_columns: tuple[str, ...] = ("cmp_cd", "ep", "pkey", "fetched_date", "body",
                                         "fetched_at")
    # ws_raw 모양이 아닌 blob 원장(`wics_raw` 등)은 RawBlob 6컬럼 별칭을 내는 SELECT 를 직접 준다.
    # `{src}` 가 `"db"."table"` 로 치환된다. None 이면 ws_raw 계약(위 required_columns + ep IN eps).
    select_sql: str | None = None
    # §1 예외 (f) 연속 판 접기(`fold.py`) — 같은 (cmp_cd, ep, pkey) 의 바로 앞 blob 과 원장 sha256 이
    # 같으면 파싱하지 않는다. 원장 sha256 열이 필요하다(required_columns 에 선언). stg_fin_wise·_q 만
    fold_consecutive: bool = False


@dataclass(frozen=True)
class FileSource:
    """§1 예외 — 원장 파일(ZIP)을 파이썬 파서로 N행 언네스트. 파싱은 doc_prepass 가 미리 해
    `<stage_root>/_tmp/doc/<snapshot_id>/<table>/year=*.jsonl` 에 캐시하고, 빌더는 그 캐시를 읽는다.
    sources[0] 은 원장 메타(dart.doc_store) — ATTACH·G0 대상."""

    table: str                                   # 캐시 디렉토리 이름 = stage 테이블 이름
    columns: tuple[str, ...]                     # JSONL 행의 컬럼(전부 VARCHAR)
    required_columns: tuple[str, ...] = ("rcept_no", "zip_ok", "fetched_at")   # doc_store 실물 계약


@dataclass(frozen=True)
class AvailableRule:
    """available_date 부여 규칙 (§6).

    column = 내용일 그대로(default) / lookup = 참조표(derived, 미스는 unknown+NULL) / none = 비부여.
    """

    kind: str                       # column | lookup | none
    column: str | None = None       # kind=column: stage 컬럼명
    table: str | None = None        # kind=lookup: 참조 stage 테이블
    local_key: str | None = None    # kind=lookup: 이 테이블의 조인 컬럼(stage 이름)
    lookup_key: str | None = None   # kind=lookup: 참조 테이블 키 컬럼
    lookup_value: str | None = None  # kind=lookup: 참조 테이블 날짜 컬럼
    basis: str = "default"          # kind=column: default(내용일 대용) | measured(수집일 등 실재)
    # kind=column: column 이 NULL 이면 이 컬럼 + basis default.
    # kind=greatest_ymd8·lookup: 앞 8자리가 YYYYMMDD 인 텍스트 컬럼(접수번호). 날짜가 그보다 이르면
    # 그 날짜로 민다(E08·J-41 — `build._not_before_ymd8_sql` 한 곳). lookup 미스는 NULL 그대로.
    fallback_column: str | None = None


AVAILABLE_NONE = AvailableRule("none")


@dataclass(frozen=True)
class TableRule:
    name: str
    sources: tuple[SourceRef, ...]
    columns: tuple[ColumnRule, ...]
    natural_key: tuple[str, ...]        # stage 컬럼명
    partition_class: str                # date_axis | receipt_axis | whole
    partition_expr: str | None          # 원장 컬럼 기준 표현식 (§4-파티션). whole = None
    partition_src: str | None           # partition_expr 가 참조하는 원장 컬럼
    observed_src: str | None            # 시각 컬럼 실명. None = 면제(corp_map)
    write_mode: str                     # append_only | upsert | first_write_wins
    fanout: int
    payload_exclude: tuple[str, ...]    # payload 투영에서 빼는 원장 컬럼 (req_* 는 항상 제외)
    lag_known: bool
    available: AvailableRule
    payload_columns: tuple[str, ...] | None = None   # 명시하면 이 원장 컬럼들만 payload
    key_unique: bool = False            # G3: natural_key 유일성 (원장 실측으로 확정된 테이블만)
    # 같은 자연키에 페이로드가 다른 판이 둘 이상이면 이 열의 최댓값 판 하나만 남긴다(N-82 — 원천이 값을 바꾼
    # 참조표). 버린 판은 n_dedup 에 들고, 갈린 키 수는 G3 기록형 지표 `n_key_conflict_kept_max`. required 열에
    # 건다 — 지표는 NULL 판을 갈림으로 세지 않는다
    key_conflict_keep_max: str | None = None
    extras: tuple[ExtraColumn, ...] = ()
    invariants: tuple[Invariant, ...] = ()
    cross_check: CrossCheck | None = None
    blob_source: BlobSource | None = None
    file_source: FileSource | None = None
    coverage_from: str | None = None    # §3 temporality ⓑ — 누적 스냅샷 관측 시작일 (ka10099 09-01)
    versioned: bool = True              # False = 판본 없는 로그(콜·유닛) → G6 skip(unversioned)
    rows_never_drop: bool = False       # True = 행이 직전 판본보다 적거나 0 이면 G5 가 새 판본을 버린다(N-100)
    # 아침 확정판 재사용(`reuse.py`, 묶음 7-3) — 원장 지문·규칙 판본·코드 rev 가 저녁 판과 같으면
    # 다시 짓지 않고 저녁 판 파일을 하드링크한 새 m_ 판으로 커밋한다. stg_fin_wise·_q 만
    morning_reuse: bool = False
    # G4 골든 물려받기 — 원천 TR(src_tag)이 같고 이 표의 unit_scale 열이 golden_from 표의 열과 **같은 ColumnRule**
    # 이면 그 표의 골든 픽스처가 스케일을 지킨다(규칙을 공유하면 검증도 한 곳, P4). 첫 수집(10-14) 전에는 원장에
    # 행이 없어 골든 행을 둘 수 없는 표(장 마감 원장)만 쓴다. 수집 뒤 그 표 자기 골든 픽스처를 다는 일은
    # 후속이다. stg_flow_postclose_kiwoom 만
    golden_from: TableRule | None = None
    # 조각 빌드(`slices.py` — 플랜 2026-12-07-stage-wise-slices.md): 원장 `fetched_date` 값 하나가 산출 파일 하나이고,
    # 원장이 그대로인 지난 수집일은 앞 판 파일을 잇는다. 접기 · 중복 판정 창이 수집일을 넘지 않는 표만 선언할 수
    # 있다 — 전제는 아래 `__post_init__` 이 확인한다. WISE blob 8표만
    sliced: bool = False

    def __post_init__(self) -> None:
        if not self.sliced:
            return
        bad: list[str] = []
        if self.blob_source is None or self.blob_source.select_sql is not None:
            bad.append("blob_source 가 ws_raw 모양이 아니다")
        if "fetched_date" not in self.natural_key:
            bad.append("natural_key 에 fetched_date 가 없다")
        if self.partition_src != "fetched_date":
            bad.append(f"partition_src={self.partition_src!r} (fetched_date 여야 한다)")
        if self.available.kind != "column" or self.available.column != "fetched_date":
            bad.append(f"available={self.available.kind}:{self.available.column} (fetched_date 열이어야 한다)")
        if self.cross_check is not None:
            bad.append("cross_check 가 있다")
        if self.key_conflict_keep_max is not None:
            bad.append("key_conflict_keep_max 가 있다(수집일을 넘어 접는다)")
        if bad:
            raise ValueError(f"sliced table precondition failed — table={self.name}: " + "; ".join(bad))

    def column(self, name: str) -> ColumnRule:
        for c in self.columns:
            if c.name == name:
                return c
        raise KeyError(f"no such stage column: table={self.name} column={name}")

    @property
    def castable_columns(self) -> tuple[ColumnRule, ...]:
        return tuple(c for c in self.columns if is_castable(c.kind))

    @property
    def key_columns(self) -> tuple[ColumnRule, ...]:
        return tuple(c for c in self.columns if c.key)


def p_headroom(survey_max_digits: int, scale: int = 0) -> tuple[int, int]:
    """survey v2 최대 자릿수 + 여유 → (precision, scale)."""
    return survey_max_digits + PS_HEADROOM_DIGITS, scale
