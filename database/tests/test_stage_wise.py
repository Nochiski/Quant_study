"""WISE 잔여 11테이블 — c1050001(T2Y·T2Q·T4)·cF3002/4002·c1010001 HTML 언네스트 + v3 4종 등.

blob 구조는 2026-09-02 서버 ws_raw 실측(§10). 픽스처는 실물 인코딩(zlib+JSON, HTML)을 재현한다.
"""
import hashlib
import json
import sqlite3
import weakref
import zlib
from collections.abc import Iterable
from pathlib import Path

import duckdb
import pytest
from stage import build, gates, model, parsers, rules, rules_wise, snapshot

WS_COLS = ["cmp_cd", "ep", "pkey", "fetched_date", "body", "sha256", "bytes", "fetched_at"]
AT = "2026-09-01T21:05:00"          # UTC → KST 09-02


def _z(obj: object) -> bytes:
    return zlib.compress(json.dumps(obj, ensure_ascii=False).encode("utf-8"))


def _t2(yymm: str, sales: str = "3,022,313.6", eps: str = "8,057", main: str = "IFRS연결") -> dict:
    return {"YYMM": yymm, "SALES": sales, "YOY": "8.09", "OP": "433,766.3", "NP": "547,300.2",
            "EPS": eps, "BPS": "50,817", "PER": "6.86", "PBR": "1.09", "ROE": "17.07",
            "EV": "3.23", "MAIN": main, "TOT_ROW": 7}


def _t4(acc: str, nm: str, vals: list, seq: int = 1, dt: str = "20260901") -> dict:
    row = {"SEQ": seq, "ACC_CD": acc, "ACC_NM": nm, "DT": dt, "YYMM": None}
    row.update({f"VAL{i}": v for i, v in enumerate(vals, 1)})
    return row


YYMM8 = ["2021/12<br />(IFRS연결)", "2022/12<br />(IFRS연결)", "2023/12<br />(IFRS연결)",
         "2024/12<br />(IFRS연결)", "2025/12<br />(IFRS연결)", "2026/12(E)<br />(IFRS연결)",
         "전년대비<br />(YoY)", "전년대비<br />(YoY)"]


def _fin_row(accode: str, nm: str, p: str | None = None, data5: object = 3336059.38) -> dict:
    return {"ACKIND": "A", "ACCODE": accode, "ACC_NM": nm, "LVL": 1, "GRP_TYP": 2, "UNT_TYP": 2,
            "P_ACCODE": p, "DATA1": 2796047.99, "DATA2": 3022313.6, "DATA3": 2589354.9400000004,
            "DATA4": 3008709.03, "DATA5": data5, "DATA6": 7397267.5217391318, "YYOY": 10.88,
            "YEYOY": 121.74, "DATAQ1": 745663.17, "DATAQ4": 1338734.44, "DATAQ5": 1714994.7,
            "DATAQ2": 860617.47, "DATAQ6": None, "QOQ": 28.11, "YOY": 130.0,
            "QOQ_COMMENT": "이전분기 : 1,338,734.44\r최근분기 : 1,714,994.70", "YOY_COMMENT": None,
            "QOQ_E": None, "YOY_E": None, "QOQ_E_COMMENT": None, "YOY_E_COMMENT": None,
            "POINT_CNT": 1}


def _matrix_body() -> bytes:
    return _z({"JsonData": [
        _t4("610100", "투자의견(점수)", [4.04545, 4.04167, 4.04167, 4.04167, 4.0]),
        _t4("121000", "매출액(억원)", [None, 7378931.0, None, 6846861.0, 3317192.0], 2)],
        "YYMM": "2026/12"})


CALL_COLS = ["ts", "cmp_cd", "ep", "pkey", "status", "bytes", "ms"]


def _fin_blob(rows: list[dict], yymm: list[str] = YYMM8) -> bytes:
    return _z({"YYMM": yymm, "DATA": rows, "FIN": "IFRS연결", "FRQ": "연간"})


def _html(cells: list[str] | str, base: str = "2026.09.01",
          broker: str = "<tr><td>LS</td><td>26/08/31</td></tr>") -> bytes:
    if isinstance(cells, str):
        body = f'<tr><td width="353" colspan="5" class="center noline-bottom">{cells}</td></tr>'
    else:
        tds = "".join(f'<td class="noline-bottom line-right center">{c}</td>' for c in cells)
        body = f"<tr>{tds}</tr>"
    html = (
        '<!DOCTYPE HTML><html><body><div class="header-table"><dl><dd><h5><span>투자의견</span>'
        f' 컨센서스</h5></dd><dd class="header-table-cell unit"><p>[기준:{base}]</p></dd></dl>'
        '</div><table class="gHead all-width" id="cTB15" summary="투자의견">'
        '<caption class="blind">투자의견컨센서스</caption>'
        '<tr><td rowspan="2"><span id="pointerVal">4.05</span></td><th scope="col">투자의견</th>'
        '<th scope="col">목표주가<span class="span-sub">(원)</span></th><th>EPS</th><th>PER</th>'
        f'<th>추정기관수</th></tr>{body}</table>'
        f'<table id="cTB24">{broker}</table></body></html>')
    return zlib.compress(html.encode("utf-8"))


# 실물(340450 지씨지놈, 10-01): 요약 표는 EPS·PER 만 있고 투자의견·목표가·추정기관수가 빈칸이며,
# 제공처별 표(cTB24)는 머리 행 + 단일 셀 문구 한 행이다.
NO_OPINION_TB24 = ('<thead><tr><th scope="col">제공처</th><th scope="col">최종일자</th></tr></thead>'
                   '<tbody><tr><td colspan="7" class="center">최근 3개월 이내에 제시된 의견이 '
                   '없습니다.</td></tr></tbody>')


ALERT = b"<script>alert('x');location.replace('../company/c1010001.aspx');</script>"  # 142B 실물
SAMSUNG_CELLS = ["<b>4.05</b>", "487,045", "48,339", "5.40", "22"]


def _row(cmp: str, ep: str, pkey: str, body: bytes, fd: str = "2026-09-02", at: str = AT) -> tuple:
    """ws_raw 한 행. sha256 은 원장 규약대로 압축 전 원문의 해시다(`backfill_wise.py:412` — 접기 표 G8 이
    대조한다). 압축이 깨진 본문은 원문이 없어 본문 바이트 해시로 둔다(파서가 parse_failed 로 센다)."""
    try:
        raw = zlib.decompress(body)
    except zlib.error:
        raw = body
    return (cmp, ep, pkey, fd, body, hashlib.sha256(raw).hexdigest(), len(body), at)


def _blob(cmp: str, ep: str, pkey: str, body: bytes, fd: str = "2026-09-02") -> parsers.RawBlob:
    return parsers.RawBlob(cmp, ep, pkey, fd, body, AT)


def _write_wise(path: Path, rows: list[tuple]) -> None:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE ws_raw (cmp_cd TEXT, ep TEXT, pkey TEXT, fetched_date TEXT,"
                " body BLOB, sha256 TEXT, bytes INTEGER, fetched_at TEXT)")
    con.executemany(f"INSERT INTO ws_raw VALUES ({','.join('?' * len(WS_COLS))})", rows)
    con.commit()
    con.close()


def _snap(tmp_path: Path, rows: list[tuple], extra_tables: dict[str, tuple[list[str], list[tuple]]]
          | None = None) -> snapshot.Snapshot:
    d = tmp_path / "raw"
    d.mkdir(exist_ok=True)
    p = d / "wisereport.db"
    _write_wise(p, rows)
    if extra_tables:
        con = sqlite3.connect(p)
        for t, (cols, trs) in extra_tables.items():
            con.execute(f"CREATE TABLE {t} ({', '.join(c + ' TEXT' for c in cols)})")
            con.executemany(f"INSERT INTO {t} VALUES ({','.join('?' * len(cols))})", trs)
        con.commit()
        con.close()
    return snapshot.make_snapshot({"wise": p}, tmp_path / "snapshots", snapshot_id="s")


def _build(name: str, snap: snapshot.Snapshot, tmp_path: Path, **kw: object) -> build.BuildResult:
    r = build.build_table(rules.RULES[name], snap, tmp_path / "stage", **kw)
    assert r.ok, [g for g in r.gates if g.status is gates.GateStatus.FAIL]
    return r


def _read(tmp_path: Path, r: build.BuildResult) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    root = tmp_path / "stage" / r.table / f"v={r.build_id}"
    glob = str(root / "year=*" / "*.parquet") if (root / "_meta.json").exists() is False or any(
        root.glob("year=*")) else str(root / "*.parquet")
    con.execute(f"CREATE VIEW t AS SELECT * FROM read_parquet('{glob}', hive_partitioning=true)")
    return con


# ── 파서 ─────────────────────────────────────────────────────────────────────────────────────
def test_periodic_parser_filters_pkey_and_derives_period_kind() -> None:
    blobs = [
        _blob("005930", "c1050001_data", "T2Y",
              _z({"JsonData": [_t2("2022.12(A)"), _t2("2026.12(E)")]})),
        _blob("005930", "c1050001_data", "T2Q", _z({"JsonData": [_t2("2025.09(A)")]})),  # 다른 pkey
        _blob("000020", "c1050001_data", "T2Y", _z({"JsonData": []})),                     # 빈 blob
        _blob("000020", "c1050001_data", "", _z({"JsonData": [{"YYMM": "202512", "CK": 0}]})),
    ]
    res = parsers.parse_consensus_annual(blobs)
    assert [(r["period_label"], r["period"], r["period_kind"]) for r in res.rows] == [
        ("2022.12(A)", "202212", "A"), ("2026.12(E)", "202612", "E")]
    assert res.rows[0]["revenue"] == "3,022,313.6" and res.rows[0]["fs_basis"] == "IFRS연결"
    assert res.metrics["n_blobs"] == 2 and res.metrics["n_skipped_pkey"] == 2
    assert res.metrics["n_empty"] == 1 and res.metrics["n_rows_emitted"] == 2
    assert res.metrics["n_parse_failed"] == 0
    q = parsers.parse_consensus_quarterly(blobs)
    assert [r["period_label"] for r in q.rows] == ["2025.09(A)"]


def test_matrix_parser_unnests_val1_to_5_with_measured_lookback_labels() -> None:
    body = _matrix_body()
    res = parsers.parse_consensus_matrix([_blob("005930", "c1050001_data", "T4:202612", body),
                                          _blob("005930", "c1050001_data", "T2Y", b"x"),
                                          _blob("000020", "c1050001_data", "T4:202712",
                                                _z({"JsonData": [], "YYMM": "2027/12"}))])
    assert res.metrics["n_rows_emitted"] == 10 and res.metrics["n_skipped_pkey"] == 1
    assert res.metrics["n_empty"] == 1 and res.metrics["n_parse_failed"] == 0
    r0 = res.rows[0]
    assert (r0["target_period"], r0["target_label"], r0["acc_cd"], r0["base_date"]) == (
        "202612", "2026/12", "121000", "20260901")           # 좌표 정렬: acc_cd 오름차순
    assert [(r["lookback_idx"], r["lookback"]) for r in res.rows[:5]] == [
        ("1", "current"), ("2", "1w"), ("3", "1m"), ("4", "3m"), ("5", "1y")]   # 실측 09-02 대조
    assert [r["value"] for r in res.rows[:5]] == [None, "7378931.0", None, "6846861.0", "3317192.0"]


def test_fin_wise_parser_keeps_one_row_per_data_entry_with_period_labels() -> None:
    body = _fin_blob([_fin_row("200000", "매출액(수익)"), _fin_row("200010", "*내수", "200000")])
    null_data = _z({"YYMM": [], "DATA": None, "FIN": "IFRS별도", "FRQ": "연간"})   # 082640 실측
    res = parsers.parse_fin_wise([_blob("005930", "cF3002", "Y", body),
                                  _blob("005930", "cF4002", "Y", _fin_blob([])),
                                  _blob("082640", "cF3002", "Y", null_data),
                                  _blob("000020", "cF3002", "Y", b"\x78\x9cbroken")])
    assert res.metrics["n_rows_emitted"] == 2 and res.metrics["n_empty"] == 2
    assert res.metrics["n_parse_failed"] == 1
    assert res.metrics["n_blobs"] == {"cF3002": 3, "cF4002": 1}
    r = res.rows[0]
    assert (r["ep"], r["seq"], r["accode"], r["p_accode"]) == ("cF3002", "0", "200000", None)
    assert r["period_label_6"] == "2026/12(E)<br />(IFRS연결)"
    assert r["period_label_1"].startswith("2021/12")
    assert r["val_3"] == "2589354.9400000004" and r["val_q5"] == "1714994.7" and r["val_q6"] is None
    assert r["qoq_comment"].startswith("이전분기")
    assert r["fs_basis"] == "IFRS연결" and r["freq"] == "연간"
    assert res.rows[1]["seq"] == "1" and res.rows[1]["p_accode"] == "200000"


def test_fin_wise_parser_reads_only_the_annual_income_request() -> None:
    """같은 cF3002 로 분기 손익·연간 재무상태·현금흐름(pkey Q:IS·Y:BS·Y:CF, 플랜 2026-09-30 T-Q2)이 들어와도
    stg_fin_wise 는 기존 pkey='Y' 만 읽는다 — 섞이면 (ticker, fetched_date, ep, seq) 키가 겹친다."""
    body = _fin_blob([_fin_row("200000", "매출액(수익)")])
    res = parsers.parse_fin_wise([_blob("005930", "cF3002", "Y", body),
                                  _blob("005930", "cF3002", "Q:IS", body),
                                  _blob("005930", "cF3002", "Y:BS", body),
                                  _blob("005930", "cF3002", "Y:CF", body)])
    assert res.metrics["n_rows_emitted"] == 1 and res.metrics["n_skipped_pkey"] == 3
    assert res.metrics["n_blobs"] == {"cF3002": 1}


def by_ticker(res: parsers.ParseResult) -> dict[str, dict[str, str | None]]:
    return {str(r["cmp_cd"]): r for r in res.rows}


def test_analyst_summary_parser_handles_three_html_shapes_and_alert_body() -> None:
    blobs = [_blob("005930", "c1010001", "", _html(SAMSUNG_CELLS)),
             _blob("000250", "c1010001", "", _html("최근3개월 이내에 제시된 의견이 없습니다")),
             _blob("000020", "c1010001", "", _html(["&nbsp;", "", "999", "12.34", ""])),
             _blob("000030", "c1010001", "", _html(["3.80", "1,000", "-120", "N/A", "3"])),
             _blob("082640", "c1010001", "", ALERT)]
    res = parsers.parse_analyst_summary(blobs)
    assert res.metrics["n_rows_emitted"] == 4 and res.metrics["n_no_data"] == 1
    assert res.metrics["n_na_cells"] == 1                       # PER 'N/A'(EPS 음수) → blank
    assert by_ticker(res)["000030"]["per"] == ""
    assert res.metrics["n_parse_failed"] == 0 and res.metrics["n_no_opinion"] == 1
    by = {r["cmp_cd"]: r for r in res.rows}
    s = by["005930"]
    assert (s["base_date"], s["opinion_score"], s["target_price_krw"], s["eps_krw"], s["per"],
            s["analyst_count"], s["no_opinion_note"]) == (
        "2026.09.01", "4.05", "487,045", "48,339", "5.40", "22", None)
    n = by["000250"]
    # WISE 추정기관수 = 최근 3개월 안에 투자의견을 낸 증권사 수 → '의견 없음' 문구는 0 이다
    assert n["opinion_score"] is None and n["analyst_count"] == "0"
    assert n["no_opinion_note"] == "최근3개월 이내에 제시된 의견이 없습니다"
    e = by["000020"]       # 기관수 빈칸인데 제공처 표에 증권사가 있다 → 모름(빈칸 그대로)
    assert (e["opinion_score"], e["target_price_krw"], e["eps_krw"], e["analyst_count"]) == (
        "", "", "999", "")


def test_analyst_summary_reads_zero_from_broker_table_note() -> None:
    blobs = [_blob("340450", "c1010001", "",
                   _html(["<b>&nbsp;</b>", "", "266", "34.80", ""], broker=NO_OPINION_TB24)),
             # 3개월이 아닌 창이면 우리 규칙(3개월 의견 기준)의 0 이 아니다 → 모름
             _blob("000040", "c1010001", "", _html("최근6개월 이내에 제시된 의견이 없습니다"))]
    res = parsers.parse_analyst_summary(blobs)
    g = by_ticker(res)["340450"]
    assert (g["opinion_score"], g["target_price_krw"], g["eps_krw"], g["per"]) == (
        "", "", "266", "34.80")
    assert g["analyst_count"] == "0"
    assert g["no_opinion_note"] == "최근 3개월 이내에 제시된 의견이 없습니다."
    s = by_ticker(res)["000040"]
    assert s["analyst_count"] is None
    assert s["no_opinion_note"] == "최근6개월 이내에 제시된 의견이 없습니다"


def _broker_row(date: str) -> str:
    cells = ["LS", date, "450,000", "400,000", "12.50", "Buy", "Buy"]
    return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"


def test_analyst_summary_no_opinion_contradicted_by_recent_broker_row_is_unknown() -> None:
    """12-25 06:00 갱신 중 화면(N-118): 요약은 '3개월 의견 없음'인데 같은 화면의 제공처별 표에
    기준일 3달력월 전보다 뒤의 의견이 있으면 0 이 아니라 모름이다. 딱 3개월 앞 의견이 남은 평소 화면은 0 그대로
    - 3 ~ 5월에는 딱 3개월이 89 ~ 90일이라 날수로 가르면 평소 화면을 잡는다."""
    no_op = "최근3개월 이내에 제시된 의견이 없습니다"
    blobs = [_blob("005930", "c1010001", "",
                   _html(no_op, base="2026.12.24", broker=_broker_row("26/12/23"))),
             _blob("950160", "c1010001", "",
                   _html(no_op, base="2026.10.22", broker=_broker_row("26/07/22"))),
             _blob("000660", "c1010001", "",
                   _html(no_op, base="2026.12.24", broker=_broker_row("26/09/25"))),
             _blob("035720", "c1010001", "",
                   _html(no_op, base="2027.03.15", broker=_broker_row("26/12/15"))),
             _blob("035420", "c1010001", "",
                   _html(no_op, base="2027.05.31", broker=_broker_row("27/02/28"))),
             _blob("051910", "c1010001", "",
                   _html(no_op, base="2027.05.31", broker=_broker_row("27/03/01")))]
    res = parsers.parse_analyst_summary(blobs)
    by = by_ticker(res)
    assert by["005930"]["analyst_count"] is None                  # 1일 앞 의견 → 모름
    assert by["005930"]["no_opinion_note"] == no_op
    assert by["950160"]["analyst_count"] == "0"                   # 92일 앞 → 원천 말대로 0
    assert by["000660"]["analyst_count"] is None                  # 90일 앞, 3개월(9-24)보다 뒤 → 모름
    assert by["035720"]["analyst_count"] == "0"                   # 딱 3개월(90일) 앞 → 평소 화면
    assert by["035420"]["analyst_count"] == "0"                   # 5-31 의 3개월 앞은 2-28(달 끝)
    assert by["051910"]["analyst_count"] is None                  # 그 하루 뒤(91일) → 모름
    assert res.metrics["n_no_opinion_contradicted"] == 3


def test_analyst_summary_skips_impossible_dates_instead_of_failing_the_build() -> None:
    """달력에 없는 최종일자 · 기준일이 와도 표 빌드가 멈추지 않는다 - 읽을 수 없는 행은 의견으로 세지 않고,
    읽을 수 없는 기준일은 수집일로 갈음한다(N-118 리뷰)."""
    no_op = "최근3개월 이내에 제시된 의견이 없습니다"
    blobs = [_blob("005930", "c1010001", "", _html(no_op, base="2026.12.24", broker=_broker_row("26/02/30"))),
             _blob("000660", "c1010001", "", _html(no_op, base="2026.13.01", broker=_broker_row("26/12/23")))]
    by = by_ticker(parsers.parse_analyst_summary(blobs))
    assert by["005930"]["analyst_count"] == "0"
    assert by["000660"]["analyst_count"] is None              # 수집일 기준으로도 1일 앞 의견


# ── 선언 ─────────────────────────────────────────────────────────────────────────────────────
def test_rules_wise_declares_all_thirteen_tables_per_design_section_4() -> None:
    names = {t.name for t in rules_wise.TABLES}
    assert names == {"stg_consensus_monthly", "stg_consensus_annual", "stg_consensus_quarterly",
                     "stg_consensus_matrix", "stg_analyst_summary", "stg_analyst_broker",
                     "stg_fin_wise", "stg_fin_wise_q",                   # _q: 10-01 T-Q3
                     "stg_v3_revision_daily", "stg_v3_analyst_opinions", "stg_v3_consensus_annual",
                     "stg_v3_revision_compare", "stg_wise_coverage", "stg_calls_wise"}
    assert names <= set(rules.RULES)
    R = rules.RULES
    for n, ex in {"stg_consensus_annual": "substr(fetched_date, 1, 4)",
                  "stg_fin_wise": "substr(fetched_date, 1, 4)",
                  "stg_v3_revision_daily": "substr(base_date, 1, 4)",
                  "stg_v3_analyst_opinions": "substr(snapshot_date, 1, 4)",
                  "stg_v3_consensus_annual": "substr(sync_date, 1, 4)",
                  "stg_v3_revision_compare": "substr(sync_date, 1, 4)"}.items():
        assert R[n].partition_class == "date_axis" and R[n].partition_expr == ex, n
    for n in ("stg_wise_coverage", "stg_calls_wise"):
        assert R[n].partition_class == "whole" and R[n].available is model.AVAILABLE_NONE
    assert R["stg_consensus_matrix"].natural_key == ("ticker", "fetched_date", "target_period",
                                                     "acc_cd", "lookback_idx")
    assert R["stg_fin_wise"].natural_key == ("ticker", "fetched_date", "ep", "seq")
    assert R["stg_fin_wise"].column("val_1").decimal_type == "DECIMAL(38,6)"
    bs = R["stg_consensus_matrix"].blob_source
    assert bs is not None and bs.eps == ("c1050001_data",) and bs.parser == "parse_consensus_matrix"
    assert R["stg_v3_revision_daily"].available == model.AvailableRule(
        "column", column="collected_date", basis="measured", fallback_column="date")
    assert all(R[n].write_mode == "first_write_wins" for n in
               ("stg_v3_revision_daily", "stg_v3_analyst_opinions", "stg_v3_consensus_annual",
                "stg_v3_revision_compare"))
    assert R["stg_wise_coverage"].column("status_current").kind == model.KIND_TEXT
    assert R["stg_wise_coverage"].observed_src == "checked_at"
    assert R["stg_calls_wise"].observed_src == "ts"


# ── 빌드 (blob 5) ─────────────────────────────────────────────────────────────────────────────
def test_build_consensus_annual_and_quarterly(tmp_path: Path) -> None:
    rows = [_row("005930", "c1050001_data", "T2Y",
                 _z({"JsonData": [_t2("2022.12(A)"), _t2("2026.12(E)")]})),
            _row("005930", "c1050001_data", "T2Q",
                 _z({"JsonData": [_t2("2025.09(A)", sales="860,617.5")]})),
            _row("005930", "c1050001_data", "", _z({"JsonData": [{"YYMM": "202512", "CK": 0}]}))]
    snap = _snap(tmp_path, rows)
    a = _build("stg_consensus_annual", snap, tmp_path)
    assert a.n_rows == 2
    con = _read(tmp_path, a)
    got = con.execute("SELECT period, period_kind, revenue, eps, available_date, available_basis,"
                      " observed_date FROM t ORDER BY period").fetchall()
    assert str(got[0][2]) == "3022313.6000" and got[0][3] == 8057 and got[0][:2] == ("202212", "A")
    assert (str(got[0][4]), got[0][5], str(got[0][6])) == ("2026-09-02", "measured", "2026-09-02")
    g8 = next(g for g in a.gates if g.name == "G8")
    assert g8.status is gates.GateStatus.PASS and g8.metrics["n_skipped_pkey"] == 2
    q = _build("stg_consensus_quarterly", snap, tmp_path)
    assert q.n_rows == 1


def test_build_consensus_matrix_rows_and_null_values(tmp_path: Path) -> None:
    body = _matrix_body()
    snap = _snap(tmp_path, [_row("005930", "c1050001_data", "T4:202612", body)])
    r = _build("stg_consensus_matrix", snap, tmp_path)
    assert r.n_rows == 10
    con = _read(tmp_path, r)
    got = con.execute("SELECT lookback, value, miss_kind.value FROM t WHERE acc_cd='121000' "
                      "ORDER BY lookback_idx").fetchall()
    assert got[0] == ("current", None, "ledger_null") and str(got[1][1]) == "7378931.000000"
    assert con.execute("SELECT count(DISTINCT base_date), min(target_period) FROM t"
                       ).fetchone() == (1, "202612")


def test_build_fin_wise_rounds_float_artifacts_into_decimal_38_6(tmp_path: Path) -> None:
    rows = [_row("005930", "cF3002", "Y", _fin_blob([_fin_row("200000", "매출액(수익)"),
                                                     _fin_row("200010", "*내수", "200000")])),
            _row("005930", "cF4002", "Y", _fin_blob([_fin_row("312000", "EPS"),
                                                     _fin_row("312000", "EPS＜당기＞", "382100")]))]
    r = _build("stg_fin_wise", _snap(tmp_path, rows), tmp_path)
    assert r.n_rows == 4                                # cF4002 의 ACCODE 중복은 seq 키로 보존
    con = _read(tmp_path, r)
    got = con.execute("SELECT ep, seq, accode, p_accode, val_3, val_q5, period_label_6 FROM t "
                      "ORDER BY ep, seq").fetchall()
    assert got[0][:4] == ("cF3002", 0, "200000", None) and str(got[0][4]) == "2589354.940000"
    assert str(got[0][5]) == "1714994.700000" and got[0][6] == "2026/12(E)(IFRS연결)"   # 태그 제거
    assert got[3][:4] == ("cF4002", 1, "312000", "382100")


# ── stg_fin_wise_q (cF3002 pkey Q:IS·Y:BS·Y:CF, 플랜 2026-09-30 T-Q3) ──────────────────────────
# 분기 손익 응답의 이름표(10-01 실측): 기간 6 + QoQ/YoY 4. 기간마다 연결/별도가 따로 붙는다.
YYMM_Q = ["2025/06<br />(IFRS별도)", "2025/09<br />(IFRS별도)", "2025/12<br />(IFRS별도)",
          "2026/03<br />(IFRS연결)", "2026/06<br />(IFRS연결)", "2026/09(E)<br />(IFRS연결)",
          "전분기대비<br />(QoQ)", "전년동기대비<br />(YoY)", "전분기대비<br />(QoQ)", "전년동기대비<br />(YoY)"]


def test_fin_wise_q_parser_reads_only_the_three_new_requests() -> None:
    body = _z({"YYMM": YYMM_Q, "DATA": [_fin_row("200000", "매출액(수익)")], "FIN": "IFRS연결",
               "FRQ": "분기"})
    res = parsers.parse_fin_wise_q([_blob("462870", "cF3002", "Y", _fin_blob([_fin_row("1", "x")])),
                                    _blob("462870", "cF3002", "Q:IS", body),
                                    _blob("462870", "cF3002", "Y:BS", _fin_blob([_fin_row("2", "자산총계")])),
                                    _blob("462870", "cF3002", "Y:CF", _fin_blob([]))])
    assert res.metrics["n_skipped_pkey"] == 1 and res.metrics["n_empty"] == 1
    assert res.metrics["n_rows_emitted"] == 2 and res.metrics["n_label_shape_other"] == 0
    q = next(r for r in res.rows if r["pkey"] == "Q:IS")
    assert q["freq"] == "분기" and q["period_label_3"] == "2025/12<br />(IFRS별도)"


def test_build_fin_wise_q_derives_period_estimate_and_basis(tmp_path: Path) -> None:
    q = _z({"YYMM": YYMM_Q, "DATA": [_fin_row("200000", "매출액(수익)")], "FIN": "IFRS연결",
            "FRQ": "분기"})
    rows = [_row("462870", "cF3002", "Q:IS", q),
            _row("462870", "cF3002", "Y:BS", _fin_blob([_fin_row("211000", "자산총계")])),
            _row("462870", "cF3002", "Y", _fin_blob([_fin_row("200000", "매출액(수익)")]))]
    r = _build("stg_fin_wise_q", _snap(tmp_path, rows), tmp_path)
    assert r.n_rows == 2                                # pkey 'Y' 는 stg_fin_wise 몫
    con = _read(tmp_path, r)
    got = con.execute("SELECT pkey, period_3, is_est_3, basis_3, period_4, basis_4, period_6, is_est_6 "
                      "FROM t WHERE pkey = 'Q:IS'").fetchone()
    assert got == ("Q:IS", "202512", False, "IFRS별도", "202603", "IFRS연결", "202609", True)
    bs = con.execute("SELECT period_5, is_est_5, basis_5, period_6, is_est_6 FROM t "
                     "WHERE pkey = 'Y:BS'").fetchone()
    assert bs == ("202512", False, "IFRS연결", "202612", True)

def test_build_analyst_summary_from_html(tmp_path: Path) -> None:
    rows = [_row("005930", "c1010001", "", _html(SAMSUNG_CELLS)),
            _row("000250", "c1010001", "", _html("최근3개월 이내에 제시된 의견이 없습니다")),
            _row("340450", "c1010001", "",
                 _html(["<b>&nbsp;</b>", "", "266", "34.80", ""], broker=NO_OPINION_TB24)),
            _row("082640", "c1010001", "", ALERT)]
    r = _build("stg_analyst_summary", _snap(tmp_path, rows), tmp_path)
    assert r.n_rows == 3
    con = _read(tmp_path, r)
    s = con.execute("SELECT base_date, opinion_score, target_price_krw, eps_krw, per,"
                    " analyst_count FROM t WHERE ticker='005930'").fetchone()
    assert (str(s[0]), str(s[1]), s[2], s[3], str(s[4]), s[5]) == (
        "2026-09-01", "4.05", 487045, 48339, "5.40", 22)
    n = con.execute("SELECT analyst_count, miss_kind.analyst_count, no_opinion_note FROM t "
                    "WHERE ticker='000250'").fetchone()
    assert n == (0, None, "최근3개월 이내에 제시된 의견이 없습니다")
    g = con.execute("SELECT analyst_count, miss_kind.analyst_count, no_opinion_note FROM t "
                    "WHERE ticker='340450'").fetchone()
    assert g == (0, None, "최근 3개월 이내에 제시된 의견이 없습니다.")
    assert next(g for g in r.gates if g.name == "G8").metrics["n_no_data"] == 1


# ── 빌드 (평문 6) ────────────────────────────────────────────────────────────────────────────
V3D_COLS = ["stock_code", "base_date", "target_period", "opinion", "revenue", "op", "ni", "eps",
            "per", "bps", "pbr", "roe", "collected_date", "copied_at"]
V3O_COLS = ["stock_code", "snapshot_date", "opinion_score", "target_price", "estimated_eps",
            "estimated_per", "analyst_count", "copied_at"]
V3A_COLS = ["sync_date", "stock_code", "period", "period_type", "data_type", "revenue", "yoy", "op",
            "ni", "eps", "bps", "per", "pbr", "roe", "ev_ebitda", "accounting_standard", "row_hash",
            "copied_at"]
_H = ("1w", "1m", "3m", "1y")
V3C_COLS = ["sync_date", "stock_code", "target_period"] + [
    f"{m}_{h}" for m in ("opinion", "revenue", "op", "ni", "eps", "per", "bps", "pbr", "roe")
    for h in _H] + ["row_hash", "copied_at"]
COPIED = "2026-09-02 06:10:00"


def test_build_v3_revision_daily_falls_back_to_base_date_when_collected_null(
        tmp_path: Path) -> None:
    trs = [("005930", "2026-08-29", "2026/12", "4.0", "7394435.0", "551580.5", "409185.7", "48135",
            "5.4", "86052", "3.02", "17.5", "2026-09-01", COPIED),
           ("005930", "2026-04-03", "2026/12", None, "6846861.0", "500000.0", "380000.0", "43098",
            "6.0", "80000", "3.3", "16.0", None, COPIED)]       # collected_date NULL 1,390행 부류
    snap = _snap(tmp_path, [], {"v3_consensus_revision_daily": (V3D_COLS, trs)})
    r = _build("stg_v3_revision_daily", snap, tmp_path)
    assert r.n_rows == 2
    con = _read(tmp_path, r)
    got = con.execute("SELECT date, available_date, available_basis, coverage_degraded, opinion,"
                      " miss_kind.opinion FROM t ORDER BY date").fetchall()
    assert [str(g[0]) for g in got] == ["2026-04-03", "2026-08-29"]
    assert (str(got[0][1]), got[0][2], got[0][3], got[0][4], got[0][5]) == (
        "2026-04-03", "default", True, None, "ledger_null")
    assert (str(got[1][1]), got[1][2], got[1][3], str(got[1][4])) == (
        "2026-09-01", "measured", False, "4.00")
    g6 = next(g for g in r.gates if g.name == "G6")
    assert g6.status is gates.GateStatus.SKIP        # first_write_wins → G6 skip(write_mode)


def test_build_v3_opinions_annual_compare(tmp_path: Path) -> None:
    opin = [("005930", "2026-08-29", "4.05", "487045", "48339", "5.4", "22", COPIED),
            ("000020", "2026-08-29", None, None, None, None, None, COPIED)]
    annual = [("2026-09-01", "005930", "2026/12", "annual", "estimate", "7394435.0", "121.74",
               "551580.5", "409185.7", "48135", "86052", "5.4", "3.02", "17.5", "3.2",
               "IFRS연결", "h1", COPIED),
              ("2026-09-02", "005930", "2026/12", "annual", "estimate", "7384675.0", "121.5",
               "551580.5", "409185.7", "48139", "86052", "5.4", "3.02", "17.5", "3.2",
               "IFRS연결", "h2", COPIED)]
    comp = [("2026-09-02", "005930", "2026/12") + (None,) * 4 + ("7384675.0", "7378931.0",
            "6846861.0", "3317192.0") + ("1.0",) * 8 + ("48139", "47929", "43098", "5396")
            + ("5.4",) * 4 + ("86052",) * 4 + ("3.0",) * 4 + ("17.5",) * 4 + ("h3", COPIED)]
    snap = _snap(tmp_path, [], {"v3_analyst_opinions": (V3O_COLS, opin),
                                "v3_consensus_annual": (V3A_COLS, annual),
                                "v3_consensus_revision_compare": (V3C_COLS, comp)})
    o = _build("stg_v3_analyst_opinions", snap, tmp_path)
    con = _read(tmp_path, o)
    assert con.execute("SELECT count(*), sum(analyst_count), max(available_basis) FROM t"
                       ).fetchone() == (2, 22, "measured")
    a = _build("stg_v3_consensus_annual", snap, tmp_path)
    con = _read(tmp_path, a)
    assert con.execute("SELECT count(*), count(DISTINCT sync_date), min(eps) FROM t"
                       ).fetchone() == (2, 2, 48135)
    c = _build("stg_v3_revision_compare", snap, tmp_path)
    con = _read(tmp_path, c)
    got = con.execute("SELECT revenue_1w, eps_1y, opinion_1w, miss_kind.opinion_1w, available_date"
                      " FROM t").fetchone()
    assert (str(got[0]), got[1], got[2], got[3], str(got[4])) == (
        "7384675.0", 5396, None, "ledger_null", "2026-09-02")


def test_build_coverage_and_calls_as_whole_tables(tmp_path: Path) -> None:
    cov = [("005930", "ok", "2026-09-02T05:12:00"), ("0004Y0", "skipped", "2026-09-01T20:00:00")]
    calls = [("2026-09-01T21:00:01", "005930", "cF5001", "202612", "ok", "1234", "45"),
             ("2026-09-01T21:00:02", "005930", "c1010001", "", "ok", "18114", "120")]
    snap = _snap(tmp_path, [], {"ws_coverage": (["cmp_cd", "status", "checked_at"], cov),
                                "ws_call_log": (CALL_COLS, calls)})
    c = _build("stg_wise_coverage", snap, tmp_path)
    con = _read(tmp_path, c)
    got = con.execute("SELECT ticker, status_current, checked_date_current, observed_date,"
                      " available_date FROM t ORDER BY ticker").fetchall()
    assert (got[0][0], got[0][1], str(got[0][2]), str(got[0][3]), got[0][4]) == (
        "0004Y0", "skipped", "2026-09-02", "2026-09-02", None)      # UTC 20:00 → KST 09-02
    k = _build("stg_calls_wise", snap, tmp_path)
    con = _read(tmp_path, k)
    assert con.execute("SELECT count(*), sum(bytes), max(ms) FROM t").fetchone() == (2, 19348, 120)


def test_g4_requires_no_unit_scale_fixture_for_wise_tables() -> None:
    assert all(c.unit_scale is None for t in rules_wise.TABLES for c in t.columns)  # 단위=데이터


@pytest.mark.parametrize("name", ["stg_consensus_annual", "stg_consensus_quarterly",
                                  "stg_consensus_matrix", "stg_analyst_summary", "stg_fin_wise"])
def test_blob_tables_declare_measured_fetched_date_availability(name: str) -> None:
    r = rules.RULES[name]
    assert r.available == model.AvailableRule("column", column="fetched_date", basis="measured")
    assert r.observed_src == "fetched_at" and r.blob_source is not None and r.key_unique


# ── stg_analyst_broker (c1010001 cTB24 — 제공처별 투자의견·목표주가) ────────────────────────────
def _html_broker(rows: list[list[str]] | None, base: str = "2026.09.01") -> bytes:
    """cTB15 요약표 + cTB24 제공처별 표 (실물 구조 축약). rows=None → '의견 없음' 단일 셀."""
    if rows is None:
        body = ('<tr><td colspan="7" class="center">최근 3개월 이내에 제시된 의견이 없습니다.'
                '</td></tr>')
    else:
        body = "".join("<tr>" + "".join(f'<td class="line">{c}</td>' for c in r) + "</tr>"
                       for r in rows)
    html = (
        f'<html><body><p>[기준:{base}]</p><table id="cTB15"><tr><th>투자의견</th></tr>'
        '<tr><td>4.05</td><td>487,045</td><td>48,339</td><td>5.40</td><td>22</td></tr></table>'
        '<table class="gHead01 all-width" id="cTB24"><thead><tr><th>제공처</th><th>최종일자</th>'
        '<th>목표가</th><th>직전목표가</th><th>변동률</th><th>투자의견</th><th>직전투자의견</th></tr></thead>'
        f'<tbody>{body}</tbody></table></body></html>')
    return zlib.compress(html.encode("utf-8"))


SAMSUNG_BROKERS = [["LS", "26/08/31", "450,000", "400,000", "12.50", "Buy", "Buy"],
                   ["미래에셋", "26/08/25", "370,000", "370,000", "0.00", "매수", "매수"],
                   ["유진투자", "26/08/18", "560,000", "560,000", "0.00", "STRONG BUY",
                    "STRONG BUY"],
                   ["키움", "26/08/11", "", "", "", "HOLD", ""]]      # 목표가 없는 행(실측 72)


def test_broker_parser_unnests_ctb24_rows_and_counts_no_opinion_blobs() -> None:
    blobs = [_blob("005930", "c1010001", "", _html_broker(SAMSUNG_BROKERS)),
             _blob("000250", "c1010001", "", _html_broker(None)),
             _blob("082640", "c1010001", "", ALERT)]
    res = parsers.parse_analyst_broker(blobs)
    assert res.metrics["n_rows_emitted"] == 4 and res.metrics["n_no_opinion"] == 1
    assert res.metrics["n_no_data"] == 1 and res.metrics["n_parse_failed"] == 0
    r0 = res.rows[0]
    assert (r0["cmp_cd"], r0["broker"], r0["opinion_date"], r0["target_price_krw"],
            r0["prev_target_price_krw"], r0["change_pct"], r0["opinion"], r0["prev_opinion"]) == (
        "005930", "LS", "26/08/31", "450,000", "400,000", "12.50", "Buy", "Buy")
    assert res.rows[3]["target_price_krw"] == "" and res.rows[3]["prev_opinion"] == ""


def test_rules_analyst_broker_declares_key_and_two_digit_year_dates() -> None:
    r = rules.RULES["stg_analyst_broker"]
    assert r.natural_key == ("ticker", "fetched_date", "broker", "opinion_date") and r.key_unique
    assert r.column("opinion_date").kind == model.KIND_DATE_YY_SLASH
    assert r.blob_source is not None and r.blob_source.parser == "parse_analyst_broker"
    assert {e.name for e in r.extras} == {"fetched_at_utc", "opinion_class", "prev_opinion_class"}
    assert len(rules_wise.TABLES) == 14          # 13 + stg_fin_wise_q(10-01 T-Q3)


def test_build_analyst_broker_parses_dates_and_classifies_opinions(tmp_path: Path) -> None:
    rows = [_row("005930", "c1010001", "", _html_broker(SAMSUNG_BROKERS)),
            _row("000250", "c1010001", "", _html_broker(None))]
    r = _build("stg_analyst_broker", _snap(tmp_path, rows), tmp_path)
    assert r.n_rows == 4
    con = _read(tmp_path, r)
    got = con.execute("SELECT broker, opinion_date, target_price_krw, change_pct, opinion,"
                      " opinion_class, prev_opinion_class, miss_kind.target_price_krw,"
                      " available_date, available_basis FROM t ORDER BY opinion_date DESC"
                      ).fetchall()
    ls = got[0]
    assert (ls[0], str(ls[1]), ls[2], str(ls[3]), ls[4], ls[5], ls[6]) == (
        "LS", "2026-08-31", 450000, "12.50", "Buy", "buy", "buy")
    assert (got[2][0], got[2][5]) == ("유진투자", "buy")          # STRONG BUY → buy
    kw = got[3]
    assert (kw[0], kw[2], kw[7], kw[5], kw[6]) == (
        "키움", None, "ledger_blank", "hold", None)
    assert str(got[0][8]) == "2026-09-02" and got[0][9] == "measured"
    g8 = next(g for g in r.gates if g.name == "G8")
    assert g8.status is gates.GateStatus.PASS and g8.metrics["n_no_opinion"] == 1


def test_fin_wise_separate_basis_rows_keep_values_and_fs_basis():
    """별도(IFRS별도) 기준 응답(DQ-5, 수집기 finGubun=MAIN 이후 별도만 내는 회사의 정상 형태)도
    연결과 같은 규약으로 파싱되고 fs_basis 가 'IFRS별도' 로 남는다."""
    yymm = [x.replace("IFRS연결", "IFRS별도") for x in YYMM8[:6]]
    rows = [{"ACCODE": "203170", "ACC_NM": "당기순이익", "P_ACCODE": None, "LVL": 1, "GRP_TYP": "", "UNT_TYP": "",
             "ACKIND": "", "DATA1": 119.1, "DATA2": 151.4, "DATA3": -13.1, "DATA4": 33.2, "DATA5": 150.6, "DATA6": 359.0}]
    body = _z({"YYMM": yymm, "DATA": rows, "FIN": "IFRS별도", "FRQ": "연간"})
    res = parsers.parse_fin_wise([_blob("252990", "cF3002", "Y", body)])
    assert len(res.rows) == 1
    r = res.rows[0]
    assert r["fs_basis"] == "IFRS별도" and r["period_label_5"] == "2025/12<br />(IFRS별도)"
    assert r["val_5"] == "150.6" and r["accode"] == "203170"   # 파서는 값을 문자열로 보존(캐스팅은 stage 규칙)


# ── B-01: stg_fin_wise·_q 를 회사 단위로 나눠 푼다(플랜 2026-10-06 Task 3) ─────────────────────
# 운영 원장 DDL(backfill_wise.DDL)과 같은 키 — 이 키의 색인이 회사 묶음 조회를 받친다.
WS_RAW_PK_DDL = ("CREATE TABLE ws_raw (cmp_cd TEXT NOT NULL, ep TEXT NOT NULL,"
                 " pkey TEXT NOT NULL, fetched_date TEXT NOT NULL, body BLOB NOT NULL,"
                 " sha256 TEXT NOT NULL, bytes INTEGER NOT NULL, fetched_at TEXT NOT NULL,"
                 " PRIMARY KEY (cmp_cd, ep, pkey, fetched_date))")
FIN_CMPS = ["462870", "005930", "0010V0", "000020"]   # 정렬 밖 순서로 적재(rowid ≠ 회사 순)


def _fin_body(k: int, tag: str, n: int) -> bytes:
    return _fin_blob([_fin_row(f"2{k}{i:04d}", f"계정{tag}{i}", data5=1000.5 + 100 * k + i)
                      for i in range(n)])


def _fin_ws_rows(broken: bool) -> list[tuple]:
    """회사 4 × 수집일 2 × (cF3002 Y·Q:IS·Y:BS·Y:CF·X:ZZ · cF4002 Y) + ep 밖 cF5001.

    X:ZZ 는 두 파서가 다 건너뛰는 pkey 다. 첫 회사의 Y 는 12행이라 seq 10·11 이 정수 정렬을
    탄다. 두 수집일의 원문이 같아 10-02 판은 연속 판 접기(2.7.0)로 접힌다 — 사이에 다른 원문(10-01 빈
    DATA·깨진 본문)이 낀 단위만 A→B→A 로 셋 다 남는다(`FIN_FOLDED`).
    """
    rows = []
    for fd in ("2026-10-02", "2026-09-30"):
        for k, cmp in enumerate(FIN_CMPS):
            rows.append(_row(cmp, "cF3002", "Y", _fin_body(k, "Y", 12 if k == 0 else 3), fd))
            rows.append(_row(cmp, "cF4002", "Y", _fin_body(k, "R", 2), fd))
            rows += [_row(cmp, "cF3002", pk, _fin_body(k, pk, 2), fd)
                     for pk in ("Q:IS", "Y:BS", "Y:CF", "X:ZZ")]
            rows.append(_row(cmp, "cF5001", "202612", b"not-read", fd))
    rows.append(_row("005930", "cF3002", "Y:CF", _fin_blob([]), "2026-10-01"))     # 빈 DATA
    if broken:                          # 파서 실패 계상도 묶음 사이에서 더해져야 한다
        rows += [_row("0010V0", "cF4002", "Y", b"\x78\x9cbroken", "2026-10-01"),
                 _row("0010V0", "cF3002", "Q:IS", b"\x78\x9cbroken", "2026-10-01")]
    return rows


# 위 픽스처(broken=True)에서 접히는 blob — 'ep:pkey' → 수. 005930 Y:CF 와 0010V0 cF4002 Y·Q:IS 는 10-01 에
# 다른 원문이 끼어 10-02 판이 남는다.
FIN_FOLDED = {"cF3002:Q:IS": 3, "cF3002:X:ZZ": 4, "cF3002:Y": 4, "cF3002:Y:BS": 4, "cF3002:Y:CF": 3,
              "cF4002:Y": 3}


def _snap_fin(tmp_path: Path, broken: bool, snap_root: Path | None = None) -> snapshot.Snapshot:
    d = tmp_path / "raw"
    d.mkdir(exist_ok=True)
    p = d / "wisereport.db"
    con = sqlite3.connect(p)
    con.execute(WS_RAW_PK_DDL)
    con.executemany(f"INSERT INTO ws_raw VALUES ({','.join('?' * len(WS_COLS))})",
                    _fin_ws_rows(broken))
    con.commit()
    con.close()
    return snapshot.make_snapshot({"wise": p}, snap_root or tmp_path / "snapshots",
                                  snapshot_id="s")


def _load_fin(tmp_path: Path, snap: snapshot.Snapshot, name: str, tag: str, **kw: int
              ) -> tuple[bytes, list[str], dict[str, object], int]:
    """`_load_blob_source` 한 번 → (src_all.jsonl 바이트, 열, metrics, src_all 행 수)."""
    rule = rules.RULES[name]
    d = tmp_path / tag
    d.mkdir()
    con = duckdb.connect()
    con.execute("LOAD sqlite")
    build._attach(con, rule, snap, {})
    cols, metrics = build._load_blob_source(con, rule, d, **kw)
    row = con.execute("SELECT count(*) FROM src_all").fetchone()
    con.close()
    assert row is not None
    return (d / "src_all.jsonl").read_bytes(), cols, metrics, int(row[0])


@pytest.mark.parametrize("name", ["stg_fin_wise", "stg_fin_wise_q"])
def test_fin_blob_source_split_by_company_equals_one_shot(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """회사 1곳씩 나눠 푼 결과가 한 번에 푼 결과와 JSONL 바이트·metrics 까지 같다. 나눠 풀면
    파서를 회사 오름차순으로 여러 번 부르고, 앞 묶음의 파싱 결과는 다음 묶음을 풀기 전에 이미
    놓여 있다 — 한 번에 한 묶음의 행만 메모리에 산다."""
    snap = _snap_fin(tmp_path, broken=True)
    bs = rules.RULES[name].blob_source
    assert bs is not None
    real = parsers.PARSERS[bs.parser]
    calls: list[list[str]] = []
    prev: list[weakref.ref[parsers.ParseResult]] = []

    def spy(blobs: Iterable[parsers.RawBlob]) -> parsers.ParseResult:
        got = list(blobs)
        if got and prev:                    # 앞 묶음 결과가 아직 살아 있으면 두 묶음이 겹친다
            assert prev[-1]() is None, f"previous batch still alive: {calls[-1]}"
        calls.append(sorted({b.cmp_cd for b in got}))
        res = real(got)
        if got:                             # 빈 호출(열·0 metrics)은 누적의 바탕이라 산다
            prev.append(weakref.ref(res))
        return res

    monkeypatch.setitem(parsers.PARSERS, bs.parser, spy)
    with monkeypatch.context() as m:        # 한 번에 푸는 기존 경로(다른 파서와 같은 길)
        m.setattr(build, "CHUNKED_PARSERS", frozenset())
        one = _load_fin(tmp_path, snap, name, "one")
    assert [c for c in calls if c] == [sorted(FIN_CMPS)]
    calls.clear()
    prev.clear()
    per1 = _load_fin(tmp_path, snap, name, "per1", chunk_companies=1)
    assert [c for c in calls if c] == [[c] for c in sorted(FIN_CMPS)]   # 오름차순 1곳씩
    calls.clear()
    prev.clear()
    big = _load_fin(tmp_path, snap, name, "big", chunk_companies=10**9)
    assert [c for c in calls if c] == [sorted(FIN_CMPS)]
    calls.clear()
    prev.clear()
    per3 = _load_fin(tmp_path, snap, name, "per3", chunk_companies=3)   # 끝 묶음이 1곳
    assert [c for c in calls if c] == [sorted(FIN_CMPS)[:3], sorted(FIN_CMPS)[3:]]
    assert one[0] == per1[0] == big[0] == per3[0]       # JSONL 바이트 = src_all 적재 입력
    assert one[1:] == per1[1:] == big[1:] == per3[1:]   # 열 · metrics · src_all 행 수
    pm = one[2]
    skipped = pm["n_skipped_pkey"]
    assert pm["n_rows_emitted"] == one[3] > 0
    assert pm["n_parse_failed"] == 1
    assert isinstance(skipped, int) and skipped > 0     # 건너뛴 pkey 도 센다
    # 연속 판 접기(2.7.0): 두 수집일의 같은 원문은 접히고, 원장 blob 은 남김·건너뜀·접음으로 빠짐없이 갈린다
    want = {k: v for k, v in FIN_FOLDED.items() if k.split(":")[0] in bs.eps}
    assert pm["n_folded"] == want
    n_blobs = pm["n_blobs"]
    assert isinstance(n_blobs, dict)
    assert pm["n_ledger_blobs"] == sum(n_blobs.values()) + skipped + sum(want.values())
    assert pm["n_sha_mismatch"] == 0


def test_build_fin_wise_content_hash_unchanged_when_split_by_company(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """서버 G3(운영 MANIFEST content_hash 대조)의 로컬판 — 한 번에 푼 빌드 · 기본 묶음 ·
    3곳 묶음(4곳이라 끝 묶음이 1곳)의 content_hash · 행 수 · G8 metrics 가 같다. content_hash 는
    행 순서와 무관한 bit_xor 라, 행 순서는 위 JSONL 바이트 비교가 지킨다."""
    snap = _snap_fin(tmp_path, broken=False)
    real = build._load_blob_source
    for name in ("stg_fin_wise", "stg_fin_wise_q"):
        rule = rules.RULES[name]
        with monkeypatch.context() as m:
            m.setattr(build, "CHUNKED_PARSERS", frozenset())
            one = build.build_table(rule, snap, tmp_path / "one")
        dflt = build.build_table(rule, snap, tmp_path / "dflt")
        with monkeypatch.context() as m:
            m.setattr(build, "_load_blob_source",
                      lambda con, r, d: real(con, r, d, chunk_companies=3))
            per3 = build.build_table(rule, snap, tmp_path / "per3")
        got = [(r.ok, r.content_hash, r.n_rows,
                next(g.metrics for g in r.gates if g.name == "G8")) for r in (one, dflt, per3)]
        assert got[0][0] and got[0][2] > 0, name
        assert got[0] == got[1] == got[2], name


def test_fin_blob_source_opens_relative_snapshot_path_with_uri_characters(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """스냅샷 경로가 cwd 기준 상대 경로(운영: QL_HOME 의 `data/snapshots/…`)이고 `#`·`?`·`%` 를
    품어도 ATTACH 한 그 파일을 읽기 전용으로 연다. 날 경로를 URI 에 넣으면 `#`·`?` 에서 잘리고
    mode=ro 가 떨어져, 잘린 이름의 빈 DB 를 rwc 로 만들고 'no such table' 로 죽는다."""
    monkeypatch.chdir(tmp_path)
    snap = _snap_fin(tmp_path, broken=False, snap_root=Path("snap #1?x=%41"))
    assert not snap.files["wise"].path.is_absolute()
    with monkeypatch.context() as m:
        m.setattr(build, "CHUNKED_PARSERS", frozenset())
        one = _load_fin(tmp_path, snap, "stg_fin_wise", "one")
    per = _load_fin(tmp_path, snap, "stg_fin_wise", "per")
    assert per[3] > 0 and per == one
    assert sorted(p.name for p in tmp_path.iterdir()) == ["one", "per", "raw", "snap #1?x=%41"]


@pytest.mark.parametrize("extra, err, words", [
    ({"n_new": 1}, RuntimeError, ("key='n_new'", "parser=parse_fin_wise", "cmp_cd=000020..000020")),
    ({"n_empty": "x"}, TypeError, ("key='n_empty'", "acc=0", "new='x'", "parser=parse_fin_wise")),
])
def test_fin_blob_metrics_merge_errors_carry_context(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extra: dict[str, object],
        err: type[Exception], words: tuple[str, ...]) -> None:
    """parser([]) 에 없는 metrics 키나 더할 수 없는 값이면 파서·키·누적값·새 값·묶음 회사를
    싣고 멈춘다 — 조용히 덮어쓰거나 맥락 없는 KeyError 로 죽지 않는다."""
    snap = _snap_fin(tmp_path, broken=False)
    real = parsers.PARSERS["parse_fin_wise"]

    def bad(blobs: Iterable[parsers.RawBlob]) -> parsers.ParseResult:
        got = list(blobs)
        res = real(got)
        if got:
            res.metrics.update(extra)
        return res

    monkeypatch.setitem(parsers.PARSERS, "parse_fin_wise", bad)
    with pytest.raises(err) as ei:
        _load_fin(tmp_path, snap, "stg_fin_wise", "bad", chunk_companies=1)
    assert all(w in str(ei.value) for w in words), str(ei.value)
