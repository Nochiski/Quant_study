"""blob 언네스트 파서 (§1 예외 c·e) — duckdb 로 못 하는 변환만 파이썬으로 한다.

ws_raw 본문 = zlib(`789C`) → 외부 JSON {chart1: <JSON 문자열>, chart2: <JSON 문자열>} → 내부 JSON.
양쪽 loads 모두 parse_float=Decimal (float 경유 금지). 출력은 전부 VARCHAR|None 이라 stage 캐스팅
규칙이 원장 컬럼과 똑같이 적용된다. 파서는 파이썬 루프지만 blob 이 1.3만 개라 수 초다 (§10 벤치).
"""
from __future__ import annotations

import calendar
import html
import json
import re
import zlib
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class RawBlob:
    cmp_cd: str
    ep: str
    pkey: str            # 대상 연월 (target_period, 예 '202612')
    fetched_date: str    # 'YYYY-MM-DD' (수집일 KST)
    body: bytes
    fetched_at: str      # UTC 무표기 시각 → observed_date 원천
    sha256: str = ""     # 원장 sha256 열(압축 전 원문) — 연속 판 접기 표만 읽는다(fold.py)


@dataclass
class ParseResult:
    rows: list[dict[str, str | None]]
    columns: tuple[str, ...]
    metrics: dict[str, object] = field(default_factory=dict)


CONSENSUS_COLUMNS: tuple[str, ...] = (
    "cmp_cd", "fetched_date", "pkey", "metric", "obs_label", "unit", "consensus", "consensus_min",
    "consensus_max", "close_price_krw", "target_price_krw", "in_5001", "in_5002", "fetched_at",
)
METRIC_BY_NAME = {"EPS": "eps", "매출액": "revenue"}
METRIC_UNKNOWN = "parse_failed"


def decode_ws_body(body: bytes | bytearray | memoryview) -> dict[str, dict[str, object]]:
    """zlib → 외부 JSON → chart 별 내부 JSON. 실패는 예외로 올린다(호출자가 parse_failed 계상)."""
    raw = zlib.decompress(bytes(body))
    outer = json.loads(raw.decode("utf-8"))
    if not isinstance(outer, dict):
        raise ValueError(f"ws body outer JSON is not an object: type={type(outer).__name__}")
    charts: dict[str, dict[str, object]] = {}
    for k, v in outer.items():
        inner = json.loads(v, parse_float=Decimal) if isinstance(v, str) else v
        if not isinstance(inner, dict):
            raise ValueError(f"ws body chart {k} is not an object: type={type(inner).__name__}")
        charts[str(k)] = inner
    return charts


def _s(v: object) -> str | None:
    if v is None:
        return None
    if isinstance(v, float):        # parse_float=Decimal 이라 오지 않지만 방어
        return str(Decimal(str(v)))
    return str(v)


def _list(chart: dict[str, object], key: str) -> list[object]:
    v = chart.get(key)
    return list(v) if isinstance(v, list) else []


def _same(a: str | None, b: str | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return Decimal(a) == Decimal(b)


def parse_consensus_monthly(blobs: Iterable[RawBlob]) -> ParseResult:
    """cF5001(select_item·close_price·target_price) + cF5002(avg·min_max) 를 좌표
    (cmp_cd, fetched_date, pkey, metric, obs_label) 로 outer join — 날짜 라벨 기준, 인덱스 zip 금지.

    - 같은 blob 안 라벨 중복은 값이 같으면 접고(카운터), 다르면 value_mismatch 로 계상한다.
    - 5001 과 5002 가 같은 좌표에서 다른 값이면 value_mismatch(5001 값 유지).
    - 한쪽만 빈 값이면 값 충돌이 아니라 한쪽 결측이다 — n_one_side_null 로 따로 세고(G8 은
      실패시키지 않는다) 값은 5001 정본 그대로 둔다(5001 이 비었으면 빈 값, 5002 로 채우지 않음).
      10-08 저녁 474650 2026/09/30 6칸이 이 모양이었다.
    - 무커버 프로브(전부 None)도 행을 만든다 — close_price 실값 보존. 빈 categories 는 0행.
    """
    n_blobs: Counter[str] = Counter()
    n_cells: Counter[str] = Counter()
    n_parse_failed = n_metric_unknown = n_dup = n_mismatch = n_one_side_null = 0

    def cross(a: str | None, b: str | None) -> None:
        nonlocal n_mismatch, n_one_side_null
        if (a is None) != (b is None):
            n_one_side_null += 1
        elif not _same(a, b):
            n_mismatch += 1
    coords: dict[tuple[str, str, str, str, str], dict[str, str | None]] = {}
    for b in blobs:
        n_blobs[b.ep] += 1
        try:
            charts = decode_ws_body(b.body)
        except Exception:  # noqa: BLE001  # reason: blob 손상은 도메인 실패 → parse_failed 계상
            n_parse_failed += 1
            continue
        is_5001 = b.ep == "cF5001"
        for chart in charts.values():
            name = chart.get("select_item_name" if is_5001 else "item_name")
            unit = _s(chart.get("select_item_unit" if is_5001 else "item_unit"))
            metric = METRIC_BY_NAME.get(str(name))
            if metric is None:
                n_metric_unknown += 1
                metric = METRIC_UNKNOWN
            cats = _list(chart, "categories")
            vals = _list(chart, "select_item" if is_5001 else "avg")
            close = _list(chart, "close_price")
            tgt = _list(chart, "target_price")
            mm = _list(chart, "min_max")
            seen: dict[str, str | None] = {}
            for i, label in enumerate(cats):
                lab = str(label)
                val = _s(vals[i]) if i < len(vals) else None
                if lab in seen:
                    n_dup += 1
                    if not _same(seen[lab], val):
                        n_mismatch += 1
                    continue
                seen[lab] = val
                n_cells[b.ep] += 1
                key = (b.cmp_cd, b.fetched_date, b.pkey, metric, lab)
                row: dict[str, str | None] | None = coords.get(key)
                if row is None:
                    row = dict.fromkeys(CONSENSUS_COLUMNS)
                    row.update(cmp_cd=b.cmp_cd, fetched_date=b.fetched_date, pkey=b.pkey,
                               metric=metric, obs_label=lab, unit=unit, in_5001="false",
                               in_5002="false", fetched_at=b.fetched_at)
                    coords[key] = row
                elif b.fetched_at < str(row["fetched_at"]):
                    row["fetched_at"] = b.fetched_at
                if is_5001:
                    if row["in_5002"] == "true":
                        cross(val, row["consensus"])
                    row["consensus"] = val                     # 5001 값이 정본
                    row["close_price_krw"] = _s(close[i]) if i < len(close) else None
                    row["target_price_krw"] = _s(tgt[i]) if i < len(tgt) else None
                    row["in_5001"] = "true"
                else:
                    if row["in_5001"] == "true":
                        cross(row["consensus"], val)
                    else:
                        row["consensus"] = val
                    pair_obj = mm[i] if i < len(mm) else None
                    pair: list[object] = list(pair_obj) if isinstance(pair_obj, list) else []
                    row["consensus_min"] = _s(pair[0]) if len(pair) > 0 else None
                    row["consensus_max"] = _s(pair[1]) if len(pair) > 1 else None
                    row["in_5002"] = "true"
    rows = [coords[k] for k in sorted(coords)]
    metrics: dict[str, object] = {
        "n_blobs": dict(n_blobs), "n_cells": dict(n_cells), "n_rows_emitted": len(rows),
        "n_parse_failed": n_parse_failed, "n_metric_unknown": n_metric_unknown,
        "n_dup_labels_folded": n_dup, "n_value_mismatch": n_mismatch,
        "n_one_side_null": n_one_side_null,
    }
    return ParseResult(rows=rows, columns=CONSENSUS_COLUMNS, metrics=metrics)


PARSERS: dict[str, Callable[[Iterable[RawBlob]], ParseResult]] = {
    "parse_consensus_monthly": parse_consensus_monthly,
}


# ── c1050001_data · cF3002/cF4002 · c1010001 (2026-09-02 서버 실측 구조, DESIGN §10 S4) ─────────
def _decode_json(body: bytes | bytearray | memoryview) -> object:
    """zlib(선택) → JSON 한 겹. c1050001_data·cF3002/4002 는 이중 인코딩이 아니다(실측)."""
    raw = bytes(body)
    if raw[:2] == b"\x78\x9c":
        raw = zlib.decompress(raw)
    return json.loads(raw.decode("utf-8"), parse_float=Decimal)


def _decode_text(body: bytes | bytearray | memoryview) -> str:
    raw = bytes(body)
    if raw[:2] == b"\x78\x9c":
        raw = zlib.decompress(raw)
    return raw.decode("utf-8", errors="replace")


def _json_rows(body: bytes, key: str) -> tuple[dict[str, object] | None, list[object] | None]:
    """(최상위 dict, 행 리스트). 구조가 아니면 (None, None) — 호출자가 parse_failed 계상."""
    d = _decode_json(body)
    if not isinstance(d, dict) or key not in d:
        return None, None
    rows = d[key]
    if rows is None:                 # 키는 있고 값이 null — 데이터 없음(082640 실측) → 빈 blob
        return d, []
    if not isinstance(rows, list):
        return None, None
    return d, list(rows)


PERIODIC_COLUMNS: tuple[str, ...] = (
    "cmp_cd", "fetched_date", "period_label", "period", "period_kind", "fs_basis", "revenue", "yoy",
    "op", "ni", "eps", "bps", "per", "pbr", "roe", "ev_ebitda", "tot_row", "fetched_at",
)
_PERIOD_RE = re.compile(r"^(\d{4})\.(\d{2})\((A|E)\)$")     # '2022.12(A)' · '2026.12(E)' 만 실측
_PERIODIC_MAP = {"SALES": "revenue", "YOY": "yoy", "OP": "op", "NP": "ni", "EPS": "eps",
                 "BPS": "bps", "PER": "per", "PBR": "pbr", "ROE": "roe", "EV": "ev_ebitda",
                 "MAIN": "fs_basis", "TOT_ROW": "tot_row"}


def _parse_periodic(blobs: Iterable[RawBlob], pkey: str) -> ParseResult:
    """c1050001_data pkey=T2Y(연간)/T2Q(분기): JsonData 7행 → (cmp_cd, fetched_date, YYMM 라벨) 행.

    같은 ep 의 다른 pkey('', 반대편 T2*, T4:*)는 건너뛰고 세기만 한다(빌더는 ep 단위로 넘김).
    빈 JsonData(실측 2 blob)는 0행 + n_empty. 라벨 모양이 다르면 period/kind NULL + 카운터.
    """
    n_blobs = n_skipped = n_empty = n_failed = n_dup = n_mismatch = n_unparsed = 0
    coords: dict[tuple[str, str, str], dict[str, str | None]] = {}
    for b in blobs:
        if b.pkey != pkey:
            n_skipped += 1
            continue
        n_blobs += 1
        try:
            _, rows = _json_rows(b.body, "JsonData")
        except Exception:  # noqa: BLE001  # reason: blob 손상은 도메인 실패 → parse_failed 계상
            rows = None
        if rows is None:
            n_failed += 1
            continue
        if not rows:
            n_empty += 1
            continue
        for r in rows:
            if not isinstance(r, dict):
                n_failed += 1
                continue
            label = _s(r.get("YYMM")) or ""
            m = _PERIOD_RE.match(label)
            if m is None:
                n_unparsed += 1
            row: dict[str, str | None] = dict.fromkeys(PERIODIC_COLUMNS)
            row.update(cmp_cd=b.cmp_cd, fetched_date=b.fetched_date, period_label=label or None,
                       period=(m.group(1) + m.group(2)) if m else None,
                       period_kind=m.group(3) if m else None, fetched_at=b.fetched_at)
            for src, dst in _PERIODIC_MAP.items():
                row[dst] = _s(r.get(src))
            key = (b.cmp_cd, b.fetched_date, label)
            prev = coords.get(key)
            if prev is not None:
                n_dup += 1
                if any(prev[c] != row[c] for c in PERIODIC_COLUMNS if c != "fetched_at"):
                    n_mismatch += 1
                continue
            coords[key] = row
    out = [coords[k] for k in sorted(coords)]
    return ParseResult(rows=out, columns=PERIODIC_COLUMNS, metrics={
        "pkey": pkey, "n_blobs": n_blobs, "n_skipped_pkey": n_skipped, "n_empty": n_empty,
        "n_rows_emitted": len(out), "n_parse_failed": n_failed, "n_dup_labels_folded": n_dup,
        "n_value_mismatch": n_mismatch, "n_label_unparsed": n_unparsed})


def parse_consensus_annual(blobs: Iterable[RawBlob]) -> ParseResult:
    return _parse_periodic(blobs, "T2Y")


def parse_consensus_quarterly(blobs: Iterable[RawBlob]) -> ParseResult:
    return _parse_periodic(blobs, "T2Q")


MATRIX_COLUMNS: tuple[str, ...] = (
    "cmp_cd", "fetched_date", "target_period", "target_label", "seq", "acc_cd", "acc_nm",
    "base_date", "lookback_idx", "lookback", "value", "fetched_at",
)
# VAL1~5 의 의미 — 실측 2026-09-02: v3_consensus_revision_compare 의 1w/1m/3m/1y 와 VAL2~5 가
# 각 667·674·699·709건 대각 일치(1,844 쌍), VAL1 은 현재값. 원문 인덱스는 lookback_idx 에 보존.
LOOKBACK_LABELS: dict[int, str] = {1: "current", 2: "1w", 3: "1m", 4: "3m", 5: "1y"}
_T4_PREFIX = "T4:"


def parse_consensus_matrix(blobs: Iterable[RawBlob]) -> ParseResult:
    """c1050001_data pkey='T4:YYYYMM': JsonData 9계정 × VAL1~5 → 45행/blob. 빈 JsonData 는 0행."""
    n_blobs = n_skipped = n_empty = n_failed = n_dup = n_mismatch = n_extra = 0
    coords: dict[tuple[str, str, str, str, str], dict[str, str | None]] = {}
    for b in blobs:
        if not b.pkey.startswith(_T4_PREFIX):
            n_skipped += 1
            continue
        n_blobs += 1
        target_period = b.pkey[len(_T4_PREFIX):]
        try:
            top, rows = _json_rows(b.body, "JsonData")
        except Exception:  # noqa: BLE001  # reason: blob 손상은 도메인 실패 → parse_failed 계상
            top, rows = None, None
        if rows is None or top is None:
            n_failed += 1
            continue
        if not rows:
            n_empty += 1
            continue
        target_label = _s(top.get("YYMM"))
        for r in rows:
            if not isinstance(r, dict):
                n_failed += 1
                continue
            n_extra += sum(1 for k in r if k.startswith("VAL") and k[3:].isdigit()
                           and int(k[3:]) not in LOOKBACK_LABELS)
            acc = _s(r.get("ACC_CD")) or ""
            for i, lab in LOOKBACK_LABELS.items():
                row: dict[str, str | None] = dict.fromkeys(MATRIX_COLUMNS)
                row.update(cmp_cd=b.cmp_cd, fetched_date=b.fetched_date,
                           target_period=target_period, target_label=target_label,
                           seq=_s(r.get("SEQ")), acc_cd=acc or None, acc_nm=_s(r.get("ACC_NM")),
                           base_date=_s(r.get("DT")), lookback_idx=str(i), lookback=lab,
                           value=_s(r.get(f"VAL{i}")), fetched_at=b.fetched_at)
                key = (b.cmp_cd, b.fetched_date, target_period, acc, str(i))
                prev = coords.get(key)
                if prev is not None:
                    n_dup += 1
                    if prev["value"] != row["value"]:
                        n_mismatch += 1
                    continue
                coords[key] = row
    out = [coords[k] for k in sorted(coords)]
    return ParseResult(rows=out, columns=MATRIX_COLUMNS, metrics={
        "n_blobs": n_blobs, "n_skipped_pkey": n_skipped, "n_empty": n_empty,
        "n_rows_emitted": len(out), "n_parse_failed": n_failed, "n_dup_labels_folded": n_dup,
        "n_value_mismatch": n_mismatch, "n_extra_val_slots": n_extra})


_FIN_SLOTS = ("DATA1", "DATA2", "DATA3", "DATA4", "DATA5", "DATA6")
_FIN_QSLOTS = ("DATAQ1", "DATAQ2", "DATAQ4", "DATAQ5", "DATAQ6")      # 실측 키 집합 — Q3 부재
_FIN_SCALARS = {"YYOY": "yyoy", "YEYOY": "yeyoy", "QOQ": "qoq", "YOY": "yoy", "QOQ_E": "qoq_e",
                "YOY_E": "yoy_e", "QOQ_COMMENT": "qoq_comment", "YOY_COMMENT": "yoy_comment",
                "QOQ_E_COMMENT": "qoq_e_comment", "YOY_E_COMMENT": "yoy_e_comment",
                "POINT_CNT": "point_cnt"}
_FIN_ATTRS = {"ACKIND": "ackind", "ACCODE": "accode", "ACC_NM": "acc_nm", "LVL": "lvl",
              "GRP_TYP": "grp_typ", "UNT_TYP": "unt_typ", "P_ACCODE": "p_accode"}
FIN_WISE_COLUMNS: tuple[str, ...] = (
    ("cmp_cd", "fetched_date", "ep", "seq") + tuple(_FIN_ATTRS.values())
    + tuple(f"period_label_{i}" for i in range(1, 7)) + tuple(f"val_{i}" for i in range(1, 7))
    + tuple("val_q" + s[5:] for s in _FIN_QSLOTS) + tuple(_FIN_SCALARS.values())
    + ("fs_basis", "freq", "fetched_at"))
_FIN_LABEL_N = 8          # YYMM 라벨 8 = 기간 6 + '전년대비(YoY)' 2 (실측 1,592/1,614)


# 같은 cF3002 의 추가 요청(backfill_wise.FIN_REQUESTS, 플랜 2026-09-30 T-Q2) — stg_fin_wise_q 가 읽는다.
FIN_WISE_Q_PKEYS: tuple[str, ...] = ("Q:IS", "Y:BS", "Y:CF")
FIN_WISE_Q_COLUMNS: tuple[str, ...] = FIN_WISE_COLUMNS[:3] + ("pkey",) + FIN_WISE_COLUMNS[3:]
_FIN_Q_LABEL_N = (8, 10)   # 연간 재무상태·현금흐름 8(기간 6 + YoY 2) · 분기 손익 10(기간 6 + QoQ·YoY 4)


def _parse_fin(blobs: Iterable[RawBlob], pkeys: tuple[str, ...], columns: tuple[str, ...],
               label_ns: tuple[int, ...]) -> ParseResult:
    """cF3002·cF4002 JSON 공통 — DATA 배열 원소 1개 = 출력 1행(wide). `pkeys` 밖 요청은 건너뛰고 센다."""
    n_blobs: Counter[str] = Counter()
    n_empty = n_failed = n_label_other = n_skipped = 0
    out: list[dict[str, str | None]] = []
    for b in blobs:
        if b.pkey not in pkeys:
            n_skipped += 1
            continue
        n_blobs[b.ep] += 1
        try:
            top, rows = _json_rows(b.body, "DATA")
        except Exception:  # noqa: BLE001  # reason: blob 손상은 도메인 실패 → parse_failed 계상
            top, rows = None, None
        if rows is None or top is None:
            n_failed += 1
            continue
        if not rows:
            n_empty += 1
            continue
        labels_obj = top.get("YYMM")
        labels = [_s(x) for x in labels_obj] if isinstance(labels_obj, list) else []
        if len(labels) not in label_ns:
            n_label_other += 1
        fs_basis, freq = _s(top.get("FIN")), _s(top.get("FRQ"))
        for i, r in enumerate(rows):
            if not isinstance(r, dict):
                n_failed += 1
                continue
            row: dict[str, str | None] = dict.fromkeys(columns)
            row.update(cmp_cd=b.cmp_cd, fetched_date=b.fetched_date, ep=b.ep, seq=str(i),
                       fs_basis=fs_basis, freq=freq, fetched_at=b.fetched_at)
            if "pkey" in row:
                row["pkey"] = b.pkey
            for src, dst in _FIN_ATTRS.items():
                row[dst] = _s(r.get(src))
            for k, slot in enumerate(_FIN_SLOTS, 1):
                row[f"val_{k}"] = _s(r.get(slot))
                row[f"period_label_{k}"] = labels[k - 1] if k - 1 < len(labels) else None
            for slot in _FIN_QSLOTS:
                row["val_q" + slot[5:]] = _s(r.get(slot))
            for src, dst in _FIN_SCALARS.items():
                row[dst] = _s(r.get(src))
            out.append(row)
    out.sort(key=lambda r: (str(r["cmp_cd"]), str(r["fetched_date"]), str(r["ep"]),
                            str(r.get("pkey") or ""), int(str(r["seq"]))))
    return ParseResult(rows=out, columns=columns, metrics={
        "n_blobs": dict(n_blobs), "n_empty": n_empty, "n_rows_emitted": len(out),
        "n_parse_failed": n_failed, "n_value_mismatch": 0, "n_label_shape_other": n_label_other,
        "n_skipped_pkey": n_skipped})


def parse_fin_wise(blobs: Iterable[RawBlob]) -> ParseResult:
    """cF3002(재무제표 244계정)·cF4002(재무비율 36) pkey='Y': DATA 배열 원소 1개 = 출력 1행(wide).

    기간 라벨(YYMM[0..5])은 행마다 period_label_1~6 으로 병기해 DATA1~6 과 짝을 보존한다. DATAQ* 는
    라벨이 blob 에 없어(QOQ/YOY 코멘트가 상대 위치만 말한다) 슬롯명 그대로 val_q* 컬럼에 둔다.
    키는 (cmp_cd, fetched_date, ep, seq=배열 위치) — cF4002 는 같은 ACCODE 가 여러 P_ACCODE 아래
    반복된다(실측 1,614/1,614 blob). 같은 cF3002 의 다른 요청(pkey Q:IS·Y:BS·Y:CF — 분기 손익·연간
    재무상태·현금흐름, 플랜 2026-09-30 T-Q2)은 키가 겹치므로 건너뛰고 세기만 한다(`_parse_periodic` 규약).
    """
    return _parse_fin(blobs, ("Y",), FIN_WISE_COLUMNS, (_FIN_LABEL_N,))


def parse_fin_wise_q(blobs: Iterable[RawBlob]) -> ParseResult:
    """cF3002 pkey Q:IS(분기 손익)·Y:BS(연간 재무상태)·Y:CF(연간 현금흐름) — 열은 stg_fin_wise 와 같고 키에
    pkey 가 더해진다. 분기 응답은 기간 칸마다 연결/별도 이름표가 따로 붙는다('2025/12<br />(IFRS별도)')."""
    return _parse_fin(blobs, FIN_WISE_Q_PKEYS, FIN_WISE_Q_COLUMNS, _FIN_Q_LABEL_N)


ANALYST_COLUMNS: tuple[str, ...] = (
    "cmp_cd", "fetched_date", "base_date", "opinion_score", "target_price_krw", "eps_krw", "per",
    "analyst_count", "no_opinion_note", "fetched_at",
)
_TB15_RE = re.compile(r'id="cTB15".*?</table>', re.S)
_TR_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
_TD_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
_BASE_RE = re.compile(r"\[기준:([^\]]*)\]")
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


_NA_TOKENS = frozenset({"N/A", "n/a", "NA"})   # WISE 표기 결측 — PER 'N/A' 98 blob 실측
# WISE 추정기관수 = 최근 3개월 안에 투자의견을 낸 증권사 수(제공처별 표 cTB24 의 행 수와 같다 —
# 10-05 실측 005930: 21행 = 21). 이 문구는 그 수가 0 이라는 원천의 명시다. 다른 창(N개월)이면
# 우리 규칙(3개월 의견 기준)의 0 이 아니므로 맞추지 않는다.
_NO_OPINION_3M_RE = re.compile(r"최근\s*3\s*개월\s*이내에\s*제시된\s*의견이\s*없습니다")


def _cell_text(fragment: str) -> str:
    """태그 제거 → 엔티티 해제(&nbsp; → 공백) → 공백 축약 → strip. 빈 셀·'N/A' = ''(blank 계상)."""
    t = _WS_RE.sub(" ", html.unescape(_TAG_RE.sub(" ", fragment))).strip()
    return "" if t in _NA_TOKENS else t


def _broker_no_opinion_note(text: str) -> str | None:
    """제공처별 표(cTB24) 본문이 '최근 3개월 … 없습니다' 단일 셀 한 행뿐이면 그 문구, 아니면 None."""
    m = _TB24_RE.search(text)
    if m is None:
        return None
    body = _TBODY_RE.search(m.group(0))
    rows = [[_cell_text(td) for td in _TD_RE.findall(tr)]
            for tr in _TR_RE.findall(body.group(1) if body else m.group(0))]
    rows = [r for r in rows if r]                     # 머리 행(th 뿐)은 빈 목록
    if len(rows) == 1 and len(rows[0]) == 1 and _NO_OPINION_3M_RE.search(rows[0][0]):
        return rows[0][0]
    return None


# '3개월 의견 없음' 요약과 제공처별 표가 어긋났다고 보는 창(N-118): 기준일의 3달력월 전보다 뒤. 평소 어긋남은
# 딱 3개월 앞 의견이 표에 남은 것뿐이고(9-01 ~ 12-24, 92건 - 이 철에는 91 ~ 92일), 12-25 06:00 갱신 중 화면은
# 1 ~ 87일 앞이었다. 날수로 가르지 않는다 - 3 ~ 5월에는 딱 3개월이 89 ~ 90일이다.
_NO_OPINION_CONTRADICT_MONTHS = 3
_BASE_DATE_RE = re.compile(r"(\d{4})\.(\d{2})\.(\d{2})")
_BROKER_DATE_RE = re.compile(r"(\d{2})/(\d{2})/(\d{2})")


def _ymd(y: int, m: int, d: int) -> date | None:
    """달력에 없는 날짜는 None - 그 행 · 기준일을 읽지 못한 것으로 본다(빌드를 멈추지 않는다)."""
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _months_before(ref: date, months: int) -> date:
    """ref 의 months 달력월 전 같은 날(그 달에 없으면 달 끝)."""
    y, m = divmod(ref.year * 12 + ref.month - 1 - months, 12)
    return date(y, m + 1, min(ref.day, calendar.monthrange(y, m + 1)[1]))


def _broker_opinion_after(text: str, since: date) -> bool:
    """제공처별 표(cTB24)에 최종일자(YY/MM/DD)가 since 보다 뒤인 의견 행(7셀)이 있는가."""
    m = _TB24_RE.search(text)
    if m is None:
        return False
    body = _TBODY_RE.search(m.group(0))
    for tr in _TR_RE.findall(body.group(1) if body else m.group(0)):
        cells = [_cell_text(td) for td in _TD_RE.findall(tr)]
        d = _BROKER_DATE_RE.fullmatch(cells[1]) if len(cells) == 7 else None
        day = _ymd(2000 + int(d[1]), int(d[2]), int(d[3])) if d else None
        if day is not None and day > since:
            return True
    return False


def analyst_summary_contradicted(text: str, fetched_date: str) -> bool:
    """c1010001 화면의 요약 표(cTB15)가 '3개월 의견 없음' 단일 셀인데 같은 화면의 제공처별 표에 기준일(없으면
    수집일 YYYY-MM-DD)의 3달력월 전보다 뒤의 의견 행이 있는가 - WISE 가 갱신 중에 준 화면이다(N-118). 파서는 이 화면의
    추정기관수를 0 이 아니라 모름으로 두고, 수집기는 그 종목만 다시 받는다."""
    cells = _summary_cells(text)
    if cells is None or len(cells) != 1 or not _NO_OPINION_3M_RE.search(cells[0]):
        return False
    base = _BASE_RE.search(text)
    bd = _BASE_DATE_RE.search(base.group(1)) if base else None
    ref = (_ymd(int(bd[1]), int(bd[2]), int(bd[3])) if bd else None) or date.fromisoformat(fetched_date)
    return _broker_opinion_after(text, _months_before(ref, _NO_OPINION_CONTRADICT_MONTHS))


def analyst_summary_base_date(text: str) -> str | None:
    """c1010001 화면의 기준일(`[기준:YYYY.MM.DD]`)을 YYYY-MM-DD 로. 없거나 달력에 없으면 None - 수집기가 그날 받은
    다른 화면보다 기준일이 앞선 하루 전 판을 가른다(N-129). stage 는 기준일을 원문 글자 그대로 `base_date` 에 둔다."""
    base = _BASE_RE.search(text)
    bd = _BASE_DATE_RE.search(base.group(1)) if base else None
    day = _ymd(int(bd[1]), int(bd[2]), int(bd[3])) if bd else None
    return day.isoformat() if day else None


def _summary_cells(text: str) -> list[str] | None:
    """요약 표(cTB15) 마지막 행의 셀 글자. 표나 행이 없으면 None."""
    m = _TB15_RE.search(text)
    trs = _TR_RE.findall(m.group(0)) if m else []
    return [_cell_text(td) for td in _TD_RE.findall(trs[-1])] if trs else None


def analyst_summary_settled(text: str) -> bool:
    """요약 표 마지막 행이 추정기관수가 양수인 의견 행(5셀)인가 - 수집기가 다시 받은 화면으로 원장을 바꿔도 되는지 본다(N-118).
    다시 받는 종목은 5분 전 화면에 3개월 안 의견이 있었다. 여전히 '의견 없음'이거나 표가 빠진 화면은 증권사 표가
    함께 비었어도 풀린 것으로 보지 않는다 - 갱신 중 화면이 거짓 0 으로 원장에 들어가지 않게."""
    cells = _summary_cells(text)
    return (cells is not None and len(cells) == 5 and cells[4].isdecimal()
            and int(cells[4]) > 0)


def parse_analyst_summary(blobs: Iterable[RawBlob]) -> ParseResult:
    """c1010001 HTML: `id="cTB15"` 표 마지막 행 → (투자의견·목표주가·EPS·PER·추정기관수) 1행/blob.

    실측 모양 3종(1,612 blob): 5셀 숫자 · 5셀 중 빈칸(&nbsp;/'') · 단일 셀 '최근N개월 이내에 제시된
    의견이 없습니다'(346) → 값 NULL + no_opinion_note. `<script>alert(…)` 리다이렉트 본문(1)은
    데이터 없음(n_no_data, 실패 아님). 기준일은 '[기준:YYYY.MM.DD]'.

    추정기관수 0(2026-10-05): '최근 3개월 … 의견이 없습니다' 가 보이면 추정기관수 = 0 이다 — 요약 표
    단일 셀 문구이거나, 요약 표의 기관수 칸이 비고 제공처별 표(cTB24)가 그 문구 한 행뿐일 때
    (10-01 scope 유니버스의 빈 값 77건 전부가 이 둘, 70건이 뒤쪽). 그 밖의 빈칸은 모름(NULL)으로 둔다
    - 0 과 모름을 섞으면 수집 실패가 '의견 없음'으로 둔갑한다. 단, 요약 단일 셀이 그 문구인데 같은 화면의
    제공처별 표에 기준일(없으면 수집일)의 3달력월 전보다 뒤의 의견 행이 있으면 WISE 가 갱신 중에 준 화면이라 모름으로 둔다
    (N-118, `n_no_opinion_contradicted`).
    """
    n_blobs = n_no_data = n_failed = n_no_opinion = n_dup = n_na = n_contradicted = 0
    coords: dict[tuple[str, str], dict[str, str | None]] = {}
    for b in blobs:
        n_blobs += 1
        try:
            text = _decode_text(b.body)
        except Exception:  # noqa: BLE001  # reason: blob 손상은 도메인 실패 → parse_failed 계상
            n_failed += 1
            continue
        m = _TB15_RE.search(text)
        if m is None:
            if "alert(" in text and len(text) < 1000:
                n_no_data += 1
            else:
                n_failed += 1
            continue
        trs = _TR_RE.findall(m.group(0))
        cells = [_cell_text(td) for td in _TD_RE.findall(trs[-1])] if trs else []
        base = _BASE_RE.search(text)
        row: dict[str, str | None] = dict.fromkeys(ANALYST_COLUMNS)
        row.update(cmp_cd=b.cmp_cd, fetched_date=b.fetched_date,
                   base_date=base.group(1).strip() if base else None, fetched_at=b.fetched_at)
        if len(cells) == 1:
            n_no_opinion += 1
            row["no_opinion_note"] = cells[0]
            if _NO_OPINION_3M_RE.search(cells[0]):
                if analyst_summary_contradicted(text, b.fetched_date):
                    n_contradicted += 1      # 갱신 중 화면: 같은 화면 안에서 어긋남 -> 모름(N-118)
                else:
                    row["analyst_count"] = "0"
        elif len(cells) == 5:
            n_na += sum(1 for td in _TD_RE.findall(trs[-1])
                        if _TAG_RE.sub("", td).strip() in _NA_TOKENS)
            row.update(opinion_score=cells[0], target_price_krw=cells[1], eps_krw=cells[2],
                       per=cells[3], analyst_count=cells[4])
            note = _broker_no_opinion_note(text) if cells[4] == "" else None
            if note is not None:
                row.update(analyst_count="0", no_opinion_note=note)
        else:
            n_failed += 1
            continue
        key = (b.cmp_cd, b.fetched_date)
        if key in coords:
            n_dup += 1
            continue
        coords[key] = row
    out = [coords[k] for k in sorted(coords)]
    return ParseResult(rows=out, columns=ANALYST_COLUMNS, metrics={
        "n_blobs": n_blobs, "n_no_data": n_no_data, "n_no_opinion": n_no_opinion,
        "n_rows_emitted": len(out), "n_parse_failed": n_failed, "n_value_mismatch": 0,
        "n_dup_coords_folded": n_dup, "n_na_cells": n_na,
        "n_no_opinion_contradicted": n_contradicted})


BROKER_COLUMNS: tuple[str, ...] = (
    "cmp_cd", "fetched_date", "broker", "opinion_date", "target_price_krw", "prev_target_price_krw",
    "change_pct", "opinion", "prev_opinion", "fetched_at",
)
_TB24_RE = re.compile(r'id="cTB24".*?</table>', re.S)
_TBODY_RE = re.compile(r"<tbody>(.*?)</tbody>", re.S)


def parse_analyst_broker(blobs: Iterable[RawBlob]) -> ParseResult:
    """c1010001 HTML: `id="cTB24"` 제공처별 표 → 증권사 1행.

    셀 7개(제공처·최종일자·목표가·직전목표가·변동률·투자의견·직전투자의견). 실측(09-03, 2,413 blob):
    7셀 행 9,717 · '최근 3개월 이내에 제시된 의견이 없습니다' 단일 셀 866 blob ·
    (제공처, 최종일자) blob 내 중복 0 · 날짜 전부 YY/MM/DD.
    """
    n_blobs = n_no_data = n_failed = n_no_opinion = n_dup = n_mismatch = 0
    coords: dict[tuple[str, str, str, str], dict[str, str | None]] = {}
    for b in blobs:
        n_blobs += 1
        try:
            text = _decode_text(b.body)
        except Exception:  # noqa: BLE001  # reason: blob 손상은 도메인 실패 → parse_failed 계상
            n_failed += 1
            continue
        m = _TB24_RE.search(text)
        if m is None:
            if "alert(" in text and len(text) < 1000:
                n_no_data += 1
            else:
                n_failed += 1
            continue
        body = _TBODY_RE.search(m.group(0))
        trs = _TR_RE.findall(body.group(1) if body else m.group(0))
        for tr in trs:
            cells = [_cell_text(td) for td in _TD_RE.findall(tr)]
            if len(cells) == 1:
                n_no_opinion += 1
                continue
            if len(cells) != 7:
                n_failed += 1
                continue
            row: dict[str, str | None] = dict.fromkeys(BROKER_COLUMNS)
            row.update(cmp_cd=b.cmp_cd, fetched_date=b.fetched_date, broker=cells[0],
                       opinion_date=cells[1], target_price_krw=cells[2],
                       prev_target_price_krw=cells[3], change_pct=cells[4], opinion=cells[5],
                       prev_opinion=cells[6], fetched_at=b.fetched_at)
            key = (b.cmp_cd, b.fetched_date, cells[0], cells[1])
            prev = coords.get(key)
            if prev is not None:
                n_dup += 1
                if any(prev[c] != row[c] for c in BROKER_COLUMNS if c != "fetched_at"):
                    n_mismatch += 1
                continue
            coords[key] = row
    out = [coords[k] for k in sorted(coords)]
    return ParseResult(rows=out, columns=BROKER_COLUMNS, metrics={
        "n_blobs": n_blobs, "n_no_data": n_no_data, "n_no_opinion": n_no_opinion,
        "n_rows_emitted": len(out), "n_parse_failed": n_failed, "n_dup_coords_folded": n_dup,
        "n_value_mismatch": n_mismatch})


WICS_COLUMNS: tuple[str, ...] = (
    "req_sec_cd", "dt", "cmp_cd", "cmp_kor", "idx_cd", "idx_nm", "sec_cd", "sec_nm", "mkt_val",
    "all_mkt_val", "wgt", "s_wgt", "apt_shr_cnt", "top60", "cal_wgt", "fetched_at",
)
_WICS_FIELDS: tuple[tuple[str, str], ...] = (
    ("cmp_cd", "CMP_CD"), ("cmp_kor", "CMP_KOR"), ("idx_cd", "IDX_CD"), ("idx_nm", "IDX_NM_KOR"),
    ("sec_cd", "SEC_CD"), ("sec_nm", "SEC_NM_KOR"), ("mkt_val", "MKT_VAL"), ("all_mkt_val", "ALL_MKT_VAL"),
    ("wgt", "WGT"), ("s_wgt", "S_WGT"), ("apt_shr_cnt", "APT_SHR_CNT"), ("top60", "TOP60"), ("cal_wgt", "CAL_WGT"),
)


def parse_wics_components(blobs: Iterable[RawBlob]) -> ParseResult:
    """wiseindex `GetIndexComponets` 원문(`wics_raw`, RawBlob 별칭: cmp_cd=요청 sec_cd · pkey=dt) → 종목 행.

    한 blob 의 `list` 가 그대로 행이 된다(WICS_PROBE §2·§8). `info.CNT` 와 `list` 길이가 다르면
    `n_value_mismatch` 로 세어 G8 이 잡는다. 빈 list(휴장일·미공표)는 0행 — 원장 `n_rows=0` 판본은
    `select_sql` 의 `n_rows > 0` 조건으로 애초에 오지 않는다."""
    n_blobs = n_empty = n_failed = n_mismatch = 0
    out: list[dict[str, str | None]] = []
    for b in blobs:
        n_blobs += 1
        try:
            top, rows = _json_rows(b.body, "list")
        except Exception:  # noqa: BLE001  # reason: blob 손상은 도메인 실패 → parse_failed 계상
            top, rows = None, None
        if rows is None or top is None:
            n_failed += 1
            continue
        if not rows:
            n_empty += 1
            continue
        info = top.get("info") if isinstance(top.get("info"), dict) else {}
        cnt = info.get("CNT") if isinstance(info, dict) else None
        if cnt is not None and int(str(cnt)) != len(rows):
            n_mismatch += 1
        for r in rows:
            if not isinstance(r, dict):
                n_mismatch += 1
                continue
            row: dict[str, str | None] = {"req_sec_cd": b.cmp_cd, "dt": b.pkey, "fetched_at": b.fetched_at}
            for name, src in _WICS_FIELDS:
                v = r.get(src)
                row[name] = None if v is None else str(v)
            out.append(row)
    return ParseResult(out, WICS_COLUMNS, {
        "n_blobs": n_blobs, "n_empty_blobs": n_empty, "n_rows_emitted": len(out),
        "n_parse_failed": n_failed, "n_value_mismatch": n_mismatch})


PARSERS.update({
    "parse_wics_components": parse_wics_components,
    "parse_analyst_broker": parse_analyst_broker,
    "parse_consensus_annual": parse_consensus_annual,
    "parse_consensus_quarterly": parse_consensus_quarterly,
    "parse_consensus_matrix": parse_consensus_matrix,
    "parse_fin_wise": parse_fin_wise,
    "parse_fin_wise_q": parse_fin_wise_q,
    "parse_analyst_summary": parse_analyst_summary,
})
