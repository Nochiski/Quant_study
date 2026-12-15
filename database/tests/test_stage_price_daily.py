"""S1 — stage 빌더 뼈대 + stg_price_daily. 손계산 KRX·키움 픽스처 (DESIGN v2.2 §2·§3·§4·§9)."""
import json
import sqlite3
from pathlib import Path

import duckdb
import pytest

from stage import build, gates, manifest, rules, snapshot

KRX_COLS = ["BAS_DD", "ISU_CD", "ISU_NM", "MKT_NM", "SECT_TP_NM", "TDD_CLSPRC", "CMPPREVDD_PRC",
            "FLUC_RT", "TDD_OPNPRC", "TDD_HGPRC", "TDD_LWPRC", "ACC_TRDVOL", "ACC_TRDVAL", "MKTCAP",
            "LIST_SHRS", "bas_dd_req", "collected_at"]


def _row(bas_dd: str, isu: str, name: str, mkt: str, close: str, o: str, h: str, lo: str,
         vol: str, shrs: str, collected: str = "2026-08-23T15:23:29", mktcap: str | None = None,
         sect: str = "") -> tuple[str, ...]:
    close_i = int(close) if close.isdigit() else 0   # 비숫자 종가(캐스트 실패 픽스처) 허용
    cap = mktcap if mktcap is not None else str(close_i * int(shrs))
    return (bas_dd, isu, name, mkt, sect, close, "0", "0.00", o, h, lo, vol,
            str(int(vol) * close_i), cap, shrs, bas_dd, collected)


STK_ROWS = [
    _row("20180503", "005930", "삼성전자", "KOSPI", "2650000", "2650000", "2660000", "2640000",
         "100", "10"),
    _row("20180504", "005930", "삼성전자", "KOSPI", "51900", "53000", "53900", "51800",
         "500", "500"),
    # 무거래일: O/H/L '0', 거래량 0 → OHL NULL(ledger_zero), 종가 보존
    _row("20160309", "004200", "고려개발", "KOSPI", "4500", "0", "0", "0", "0", "20"),
    # 정지행 예외: OHL '0' 인데 거래량 > 0 (SPEC DEFECT-001 계열, 회귀 125행의 원형)
    _row("20160310", "004200", "고려개발", "KOSPI", "9000", "0", "0", "0", "7", "8"),
    # 영문 포함 티커 — zfill/int 금지 검증. 전각 이름 → NFKC
    _row("20260820", "0001A0", "ＡＢＣ　우선주", "KOSPI", "1000", "1000", "1000", "1000", "1", "1"),
]
KSQ_ROWS = [
    _row("20180503", "035720", "카카오", "KOSDAQ", "10000", "9900", "10100", "9800", "10", "3",
         sect="관리종목(소속부없음)"),
    # 자정 직전 UTC 수집 → KST 로는 다음 날 (observed_date 하루 이동 검증)
    _row("20180504", "035720", "카카오", "KOSDAQ", "10100", "10000", "10200", "9900", "10", "3",
         collected="2026-08-23T18:41:10"),
]
BAD_ROW = _row("20180507", "035720", "카카오", "KOSDAQ", "abc", "10000", "10200", "9900", "10", "3")


def _write_krx(path: Path, stk: list, ksq: list) -> None:
    con = sqlite3.connect(path)
    for t, rows in (("krx_stk_bydd_trd", stk), ("krx_ksq_bydd_trd", ksq)):
        con.execute(f"CREATE TABLE {t} ({', '.join(c + ' TEXT' for c in KRX_COLS)})")
        con.executemany(f"INSERT INTO {t} VALUES ({','.join('?' * len(KRX_COLS))})", rows)
    con.commit()
    con.close()


def _write_kiwoom(path: Path) -> None:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE ka10060_investor_flows (ticker TEXT, dt TEXT, cur_prc TEXT, "
                "acc_trde_prica TEXT, acc_trde_qty TEXT, collected_at TEXT)")
    # collected_at = UTC. G9 는 당일 20:00 KST 이후 관측만 대조한다(결정 10 → 11) — 그 전 저녁 관측은 잠정치.
    # acc_trde_qty NULL = 10-22 저녁 키움 응답 변경 전 행(거래량이 acc_trde_prica 에 있다)
    con.executemany("INSERT INTO ka10060_investor_flows VALUES (?,?,?,?,?,?)", [
        ("005930", "20180503", "-2650000", "100", None, "2018-05-03T21:05:00"),   # 부호 접두 → abs 일치 (KST 05-04)
        ("005930", "20180504", "+51900", "500", None, "2018-05-04T21:05:00"),     # KST 05-05
        ("035720", "20180503", "10001", "11", None, "2018-05-03T21:05:00"),       # 종가·거래량 1 차이 → 종가는 기록만, 거래량 불일치 1건
        ("005930", "20180504", "+51900", "999", None, "2018-05-04T09:10:00"),     # 당일 18:10 KST 관측 → 잠정, 대조 제외
        ("005930", "20180504", "+51900", "500", None, "2018-05-04T10:40:00"),     # 당일 19:40 KST 관측 → 애프터마켓 중, 대조 제외
        # 당일 21:10 KST 관측 → 최종, 대조 포함. 변경 뒤 응답 모양 — 거래량은 새 필드, acc_trde_prica 는 거래대금(백만원)
        ("005930", "20180504", "+51900", "26", "500", "2018-05-04T12:10:00"),
    ])
    con.commit()
    con.close()


@pytest.fixture
def raw(tmp_path: Path) -> dict[str, Path]:
    d = tmp_path / "raw"
    d.mkdir()
    _write_krx(d / "krx.db", STK_ROWS, KSQ_ROWS)
    _write_kiwoom(d / "kiwoom.db")
    return {"krx": d / "krx.db", "kiwoom": d / "kiwoom.db"}


@pytest.fixture
def snap(raw: dict[str, Path], tmp_path: Path) -> snapshot.Snapshot:
    return snapshot.make_snapshot(raw, tmp_path / "snapshots", snapshot_id="snap_test")


def _built(snap: snapshot.Snapshot, tmp_path: Path, **kw: object) -> build.BuildResult:
    return build.build_table(rules.RULES["stg_price_daily"], snap, tmp_path / "stage", **kw)


def _read(stage_root: Path, r: build.BuildResult) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    glob = str(stage_root / "stg_price_daily" / f"v={r.build_id}" / "year=*" / "*.parquet")
    con.execute(f"CREATE VIEW t AS SELECT * FROM read_parquet('{glob}', hive_partitioning=true)")
    return con


# ── rules ──────────────────────────────────────────────────────────────────────
def test_rules_price_daily_maps_every_source_column_and_excludes_request_axis() -> None:
    rule = rules.RULES["stg_price_daily"]
    assert [s.table for s in rule.sources] == ["krx_stk_bydd_trd", "krx_ksq_bydd_trd"]
    mapped = sorted(c.src for c in rule.columns)
    assert mapped == sorted(c for c in KRX_COLS if c not in ("bas_dd_req", "collected_at"))
    assert rule.natural_key == ("ticker", "date")
    assert rule.partition_expr == "substr(BAS_DD, 1, 4)"
    assert rule.observed_src == "collected_at"
    assert rule.payload_exclude == ("bas_dd_req", "collected_at")
    assert rule.column("ticker").expected_len == 6
    assert rule.column("close_krw").precision == 9 and rule.column("close_krw").scale == 0


# ── snapshot ───────────────────────────────────────────────────────────────────
def test_snapshot_copies_ledgers_by_vacuum_into(raw: dict[str, Path], tmp_path: Path) -> None:
    s = snapshot.make_snapshot(raw, tmp_path / "snapshots", snapshot_id="snap_x")
    assert s.snapshot_id == "snap_x"
    assert set(s.files) == {"krx", "kiwoom"}
    assert s.files["krx"].bytes > 0
    con = sqlite3.connect(s.files["krx"].path)
    assert con.execute("SELECT count(*) FROM krx_stk_bydd_trd").fetchone()[0] == len(STK_ROWS)
    con.close()


# ── build ──────────────────────────────────────────────────────────────────────
def test_build_unions_sources_with_src_tag(snap: snapshot.Snapshot, tmp_path: Path) -> None:
    r = _built(snap, tmp_path)
    assert r.ok, [g for g in r.gates if g.status is gates.GateStatus.FAIL]
    con = _read(tmp_path / "stage", r)
    assert con.execute("SELECT count(*) FROM t").fetchone()[0] == 7
    assert con.execute("SELECT _src, count(*) FROM t GROUP BY 1 ORDER BY 1").fetchall() == [
        ("ksq", 2), ("stk", 5)]
    assert con.execute("SELECT count(*) FROM t WHERE market <> upper(_src) AND NOT "
                       "(market='KOSPI' AND _src='stk') AND NOT (market='KOSDAQ' AND _src='ksq')"
                       ).fetchone()[0] == 0


def test_build_converts_collected_at_from_utc_to_kst_date(
    snap: snapshot.Snapshot, tmp_path: Path
) -> None:
    r = _built(snap, tmp_path)
    con = _read(tmp_path / "stage", r)
    got = con.execute("SELECT date, observed_date FROM t WHERE ticker='035720' ORDER BY date"
                      ).fetchall()
    assert [str(d) for _, d in got] == ["2026-08-24", "2026-08-24"]  # 15:23Z·18:41Z 모두 KST 08-24
    assert str(got[0][0]) == "2018-05-03"


def test_build_nulls_zero_ohl_independently_and_keeps_close(
    snap: snapshot.Snapshot, tmp_path: Path
) -> None:
    r = _built(snap, tmp_path)
    con = _read(tmp_path / "stage", r)
    row = con.execute("SELECT close_krw, open_krw, high_krw, low_krw, volume_shr,"
                      " miss_kind.open_krw, miss_kind.close_krw FROM t"
                      " WHERE ticker='004200' AND date=DATE '2016-03-10'").fetchone()
    assert row == (9000, None, None, None, 7, "ledger_zero", None)
    assert con.execute("SELECT count(*) FROM t WHERE open_krw IS NULL AND volume_shr > 0"
                       ).fetchone()[0] == 1


def test_build_flags_cast_failure_as_partial_row(raw: dict[str, Path], tmp_path: Path) -> None:
    _write_krx(raw["krx"].with_name("krx2.db"), STK_ROWS, KSQ_ROWS + [BAD_ROW])
    s = snapshot.make_snapshot({"krx": raw["krx"].with_name("krx2.db"), "kiwoom": raw["kiwoom"]},
                               tmp_path / "snapshots", snapshot_id="snap_bad")
    r = _built(s, tmp_path, gate_thresholds={"G2": 1.0})
    con = _read(tmp_path / "stage", r)
    bad = con.execute("SELECT close_krw, _src_flag, _cast_fail_cols, miss_kind.close_krw FROM t "
                      "WHERE ticker='035720' AND date=DATE '2018-05-07'").fetchone()
    assert bad == (None, "partial", ["close_krw"], "cast_failed")
    assert con.execute("SELECT count(*) FROM t WHERE _src_flag='ok'").fetchone()[0] == 7


def test_build_normalizes_text_columns_with_nfkc(snap: snapshot.Snapshot, tmp_path: Path) -> None:
    r = _built(snap, tmp_path)
    con = _read(tmp_path / "stage", r)
    assert con.execute("SELECT name FROM t WHERE ticker='0001A0'").fetchone()[0] == "ABC 우선주"
    assert con.execute("SELECT sect_tp, sect_available FROM t WHERE ticker='035720' "
                       "AND date=DATE '2018-05-03'").fetchone() == ("관리종목(소속부없음)", True)
    stk = con.execute("SELECT sect_available FROM t WHERE ticker='005930' LIMIT 1").fetchone()
    assert stk[0] is False


def test_build_partitions_by_year_and_commits_manifest(
    snap: snapshot.Snapshot, tmp_path: Path
) -> None:
    r = _built(snap, tmp_path)
    root = tmp_path / "stage" / "stg_price_daily"
    years = sorted(p.name for p in (root / f"v={r.build_id}").glob("year=*"))
    assert years == ["year=2016", "year=2018", "year=2026"]
    m = manifest.load(root / "MANIFEST.json")
    assert m.current_build == r.build_id
    assert m.builds[-1].snapshot_id == "snap_test"
    assert {g.name: g.status.value for g in r.gates}["G5"] == "skip"
    assert (root / f"v={r.build_id}" / "year=2018" / "_meta.json").exists()


def test_rebuild_from_same_snapshot_is_reproducible(
    snap: snapshot.Snapshot, tmp_path: Path
) -> None:
    a = _built(snap, tmp_path, build_id="b1")
    b = _built(snap, tmp_path, build_id="b2")
    assert a.content_hash == b.content_hash
    assert a.n_rows == b.n_rows == 7


def test_manifest_gc_keeps_only_three_builds(snap: snapshot.Snapshot, tmp_path: Path) -> None:
    for i in range(4):
        _built(snap, tmp_path, build_id=f"b{i}")
    root = tmp_path / "stage" / "stg_price_daily"
    assert sorted(p.name for p in root.glob("v=*")) == ["v=b1", "v=b2", "v=b3"]
    assert manifest.load(root / "MANIFEST.json").current_build == "b3"


# ── gates ──────────────────────────────────────────────────────────────────────
def _gate(r: build.BuildResult, name: str) -> gates.GateResult:
    return next(g for g in r.gates if g.name == name)


def test_gate_g1_row_equation_holds(snap: snapshot.Snapshot, tmp_path: Path) -> None:
    r = _built(snap, tmp_path)
    g = _gate(r, "G1")
    assert g.status is gates.GateStatus.PASS
    assert g.metrics == {"n_src": 7, "fanout": 1, "n_dedup": 0, "n_dedup_same_day": 0,
                         "n_reject": 0, "n_stage": 7}


def test_gate_g3_detects_mktcap_identity_violation(raw: dict[str, Path], tmp_path: Path) -> None:
    broken = STK_ROWS + [_row("20200102", "000020", "동화약품", "KOSPI", "100", "100", "100", "100",
                              "1", "10", mktcap="999")]
    _write_krx(raw["krx"].with_name("krx3.db"), broken, KSQ_ROWS)
    s = snapshot.make_snapshot({"krx": raw["krx"].with_name("krx3.db"), "kiwoom": raw["kiwoom"]},
                               tmp_path / "snapshots", snapshot_id="snap_g3")
    r = _built(s, tmp_path)
    assert r.status is build.BuildStatus.GATE_FAILED
    assert _gate(r, "G3").status is gates.GateStatus.FAIL
    assert _gate(r, "G3").metrics["mktcap_violations"] == 1
    assert _gate(r, "G3").metrics["mktcap_samples"] == ["000020 · 2020-01-02"]    # 실패 기록에 원인 키
    assert "000020 · 2020-01-02" in _gate(r, "G3").detail
    assert not (tmp_path / "stage" / "stg_price_daily" / f"v={r.build_id}").exists()
    assert (tmp_path / "stage" / "_failed" / f"{r.build_id}.json").exists()


def test_gate_g7_isolates_out_of_range_date_key_as_reject(
    raw: dict[str, Path], tmp_path: Path
) -> None:
    rows = STK_ROWS + [_row("29230102", "000020", "동화약품", "KOSPI", "100", "100", "100", "100",
                            "1", "10")]
    _write_krx(raw["krx"].with_name("krx4.db"), rows, KSQ_ROWS)
    s = snapshot.make_snapshot({"krx": raw["krx"].with_name("krx4.db"), "kiwoom": raw["kiwoom"]},
                               tmp_path / "snapshots", snapshot_id="snap_g7")
    r = _built(s, tmp_path, gate_thresholds={"G7": 0.2})  # 8행 픽스처 — 기본 0.1% 는 운영 임계
    assert r.ok
    assert _gate(r, "G7").metrics["n_out_of_range"] == 1
    assert _gate(r, "G1").metrics["n_reject"] == 1
    assert r.n_rows == 7
    rej_dir = tmp_path / "stage" / "stg_price_daily" / f"v={r.build_id}" / "_reject"
    rej = list(rej_dir.glob("*.parquet"))
    assert len(rej) == 1


def test_gate_g9_cross_source_match_against_kiwoom(snap: snapshot.Snapshot, tmp_path: Path) -> None:
    r = _built(snap, tmp_path)
    g = _gate(r, "G9")
    assert g.status is gates.GateStatus.PASS
    assert g.metrics["close_joined"] == 4          # 18:10·19:40 관측은 빠지고 21:10 관측만 들어간다(결정 11: 20:00 컷오프)
    assert g.metrics["close_match_ratio"] == pytest.approx(3 / 4)   # 종가 불일치 1건은 기록만 — 판정에 안 들어간다
    assert g.metrics["volume_match_ratio"] == pytest.approx(3 / 4)


def test_gate_g4_fixture_mismatch_fails_build(snap: snapshot.Snapshot, tmp_path: Path) -> None:
    fx = tmp_path / "fixtures.json"
    fx.write_text(json.dumps([
        {"key": {"ticker": "005930", "date": "2018-05-03"}, "column": "close_krw",
         "expect": "2650000"},
        {"key": {"ticker": "005930", "date": "2018-05-04"}, "column": "close_krw", "expect": "1"},
    ]), encoding="utf-8")
    r = _built(snap, tmp_path, fixtures_path=fx)
    assert r.status is build.BuildStatus.GATE_FAILED
    g = _gate(r, "G4")
    assert g.status is gates.GateStatus.FAIL
    assert g.metrics == {"n_fixtures": 2, "n_mismatch": 1}


def test_gate_g4_fixture_null_expectation_matches_sql_null(
    snap: snapshot.Snapshot, tmp_path: Path
) -> None:
    fx = tmp_path / "fixtures.json"
    fx.write_text(json.dumps([
        {"key": {"ticker": "004200", "date": "2016-03-10"}, "column": "open_krw", "expect": None},
        {"key": {"ticker": "004200", "date": "2016-03-10"}, "column": "close_krw", "expect": None},
    ]), encoding="utf-8")
    r = _built(snap, tmp_path, fixtures_path=fx)
    g = _gate(r, "G4")
    assert g.metrics == {"n_fixtures": 2, "n_mismatch": 1}  # open NULL 일치, close 9000 ≠ NULL


# ── G9 회귀 baseline 과 게이트의 모집단 일치 (DEFECT-B02) ───────────────────────
def _price_metrics() -> tuple[object, ...]:
    from stage import baseline
    return tuple(m for m in baseline.METRICS if m.db == "krx+kiwoom")


def test_baseline_이_G9_와_같은_교차조인_술어로_잰다(snap: snapshot.Snapshot,
                                                    tmp_path: Path) -> None:
    """baseline 은 09-02 에 **시각 조건 없는** 조인으로 쟀고 게이트는 20:00 KST 컷오프를 쓴다 —
    두 값이 서로 다른 모집단이라 '회귀' 가 성립하지 않았고 여유가 7행까지 좁아졌다(DEFECT-B02)."""
    from stage import baseline
    g = _gate(_built(snap, tmp_path), "G9")
    data = baseline.measure(snap, _price_metrics(), {}, measured_at="2026-09-19")
    assert data["stg_price_daily"]["close_joined"] == g.metrics["close_joined"] == 4
    assert data["stg_price_daily"]["volume_match_ratio"] == pytest.approx(
        g.metrics["volume_match_ratio"])


def test_gate_g9_는_baseline_허용폭_안의_저하를_통과시킨다(snap: snapshot.Snapshot,
                                                          tmp_path: Path) -> None:
    """결정 11 후속: 기준값 −tol 까지는 통과한다. tol 이 없으면 1행 차이에도 판이 폐기된다."""
    bp = tmp_path / "baseline.json"
    bp.write_text(json.dumps({"stg_price_daily": {
        "volume_match_ratio": 0.80, "volume_match_ratio_tol": 0.06}}), encoding="utf-8")
    r = _built(snap, tmp_path, baseline_path=bp)
    assert _gate(r, "G9").status is gates.GateStatus.PASS      # 실측 0.75 ≥ 0.80 − 0.06
    bp.write_text(json.dumps({"stg_price_daily": {"volume_match_ratio": 0.80}}),
                  encoding="utf-8")
    r = _built(snap, tmp_path, baseline_path=bp)
    g = _gate(r, "G9")
    assert g.status is gates.GateStatus.FAIL and "tol" in g.detail


def test_baseline_only_cli_가_G9_기준값만_갈아끼운다(snap: snapshot.Snapshot,
                                                    tmp_path: Path) -> None:
    """서버 재측정 경로 그대로 — 옛 술어로 측정된 기준값 하나만 결정 11 술어로 갱신한다."""
    from stage import baseline
    out = tmp_path / "baseline.json"
    baseline.write(out, {
        "snapshot_id": "snap_20260902T154207Z", "measured_at": "2026-09-02",
        "stg_price_daily": {"volume_match_ratio": 0.9998641546599197,
                            "close_joined": 7537984, "ohl_zero_vol_pos_rows": 125},
        "stg_fin": {"n_rows": 15375024},
        "_measured": [{"table": "stg_price_daily", "metric": "volume_match_ratio",
                       "db": "krx+kiwoom", "sql": "-", "value": 0.9998641546599197,
                       "measured_at": "2026-09-02", "growing": False}]})
    rc = baseline.main(["--snapshot-id", "snap_test",
                        "--snapshot-root", str(snap.dir.parent),
                        "--out", str(out), "--only", "stg_price_daily.volume_match_ratio",
                        "--note", "결정 11 술어(20:00 KST 컷오프)로 재측정"])
    assert rc == 0
    got = json.loads(out.read_text(encoding="utf-8"))
    assert got["stg_price_daily"]["volume_match_ratio"] == pytest.approx(3 / 4)   # 재측정됨
    assert got["stg_price_daily"]["volume_match_ratio_tol"] == 5e-5               # 선언 상수 주입
    assert got["stg_price_daily"]["close_joined"] == 7537984                      # 보존
    assert got["stg_fin"]["n_rows"] == 15375024 and got["measured_at"] == "2026-09-02"
    e = next(x for x in got["_measured"] if x["metric"] == "volume_match_ratio")
    assert e["snapshot_id"] == "snap_test" and "결정 11" in e["note"]
    assert "INTERVAL 20 HOUR" in e["sql"]
