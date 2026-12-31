"""T0.8 — `python -m equity <verb>` CLI."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from equity.__main__ import main
from equity.model import RULES
from stage import manifest

ROWS: list[dict[str, object]] = [
    {"k": 1, "val": "a", "available_date": date(2020, 1, 3), "available_basis": "measured"},
    {"k": 2, "val": "b", "available_date": date(2020, 1, 6), "available_basis": "measured"},
    {"k": 3, "val": "c", "available_date": date(2021, 1, 4), "available_basis": "measured"},
]


def _env(tmp_path: Path, make_stage_tree) -> tuple[list[str], Path]:
    tree = make_stage_tree(tmp_path, "stg_sample", ROWS)
    eq = tmp_path / "equity"
    fx = eq / "fixtures" / "sample_table.json"
    fx.parent.mkdir(parents=True)
    fx.write_text(json.dumps([{"case": "k1_val", "key": {"k": "1"}, "column": "val",
                               "expect": "a", "source": "hand"}]), encoding="utf-8")
    return ["--root", str(eq), "--stage-root", str(tree.stage_root)], eq


def test_서브커맨드_4개(tmp_path: Path, make_stage_tree, capsys) -> None:
    base, eq = _env(tmp_path, make_stage_tree)
    assert main([*base, "pin", "stg_sample"]) == 0
    assert "pinned table=stg_sample" in capsys.readouterr().out
    assert main([*base, "build", "sample_table", "--build-id", "b_eq_1"]) == 0
    assert "ok table=sample_table" in capsys.readouterr().out
    assert main([*base, "gate", "sample_table"]) == 0
    out = capsys.readouterr().out
    assert "ok table=sample_table" in out and "EG0" in out
    assert main([*base, "catalog"]) == 0
    assert "snapshot_id=" in capsys.readouterr().out


def test_없는_테이블은_argparse_에러(tmp_path: Path, make_stage_tree) -> None:
    base, _ = _env(tmp_path, make_stage_tree)
    with pytest.raises(SystemExit) as e:
        main([*base, "build", "없는테이블"])
    assert e.value.code == 2
    # RULES 는 import 된 rules_* 모듈이 채우는 전역 레지스트리라 같은 세션에서 S01·S02 를
    # import 하면 늘어난다. T0 회귀 축은 "sample_table 이 계속 등록돼 있다" 뿐이다.
    assert "sample_table" in RULES


def test_동사를_안_주면_argparse_에러() -> None:
    with pytest.raises(SystemExit) as e:
        main([])
    assert e.value.code == 2


def test_게이트_실패는_종료코드_1(tmp_path: Path, make_stage_tree, capsys) -> None:
    base, eq = _env(tmp_path, make_stage_tree)
    (eq / "fixtures" / "sample_table.json").write_text(
        json.dumps([{"case": "k1_val", "key": {"k": "1"}, "column": "val", "expect": "틀린값",
                     "source": "hand"}]), encoding="utf-8")
    assert main([*base, "build", "sample_table", "--build-id", "b_eq_1"]) == 1
    assert "gate_failed" in capsys.readouterr().out
    assert manifest.load(eq / "sample_table" / "MANIFEST.json").current_build is None


def test_gate는_커밋된_빌드를_폐기하지_않는다(tmp_path: Path, make_stage_tree, capsys) -> None:
    base, eq = _env(tmp_path, make_stage_tree)
    assert main([*base, "build", "sample_table", "--build-id", "b_eq_1"]) == 0
    capsys.readouterr()
    (eq / "fixtures" / "sample_table.json").write_text(
        json.dumps([{"case": "k1_val", "key": {"k": "1"}, "column": "val", "expect": "틀린값",
                     "source": "hand"}]), encoding="utf-8")
    assert main([*base, "gate", "sample_table"]) == 1
    assert "gate_failed" in capsys.readouterr().out
    m = manifest.load(eq / "sample_table" / "MANIFEST.json")
    assert m.current_build == "b_eq_1"            # 재판정은 포인터를 건드리지 않는다
    assert (eq / "sample_table" / "v=b_eq_1").exists()


def test_gate_재판정은_고정한_stage_판의_스냅샷으로_EG13을_다시_잰다(
        tmp_path: Path, make_stage_tree, capsys) -> None:
    """컨트롤러가 서버에서 최근 판을 `equity gate <표> --build <bid>` 로 재판정한다(K1-3a).
    기준일은 `_pinned/<stg>/MANIFEST.json` 의 BuildRecord.snapshot_id 에서 온다 — stage 쪽이
    keep 으로 지워져도 재판정이 선다. 고정 기록의 스냅샷을 공개일보다 이르게 바꾸면 EG13 이
    FAIL 한다."""
    base, eq = _env(tmp_path, make_stage_tree)
    assert main([*base, "build", "sample_table", "--build-id", "b_eq_1"]) == 0
    capsys.readouterr()
    assert main([*base, "gate", "sample_table", "--build", "b_eq_1"]) == 0
    assert "EG13  pass" in capsys.readouterr().out
    pinned_manifest = eq / "_pinned" / "stg_sample" / "MANIFEST.json"
    raw = json.loads(pinned_manifest.read_text(encoding="utf-8"))
    raw["builds"][-1]["snapshot_id"] = "snap_20210103T000000Z"     # 공개일 2021-01-04 행보다 이르다
    pinned_manifest.write_text(json.dumps(raw), encoding="utf-8")
    assert main([*base, "gate", "sample_table", "--build", "b_eq_1"]) == 1
    out = capsys.readouterr().out
    assert "EG13  fail" in out and "n_available_after_snapshot=1" in out
    assert manifest.load(eq / "sample_table" / "MANIFEST.json").current_build == "b_eq_1"


def test_gate는_커밋이_없으면_예외(tmp_path: Path, make_stage_tree) -> None:
    base, _ = _env(tmp_path, make_stage_tree)
    with pytest.raises(FileNotFoundError, match="no committed build to re-adjudicate"):
        main([*base, "gate", "sample_table"])


def test_gate는_빌드와_같은_const를_만든다(tmp_path: Path, make_stage_tree, capsys) -> None:
    """EG1 우변·extra_gates 가 `_const` 를 읽는 테이블(S05 corp_event 의 pool CTE)은 재판정 때도
    같은 상수가 있어야 한다 — 없으면 Binder 오류로 `gate` 가 죽는다."""
    from equity import rules_sample
    from equity.model import EquityTable, register

    base, eq = _env(tmp_path, make_stage_tree)
    sql = tmp_path / "const_gate_table.sql"
    sql.write_text("SELECT s.*, NULL::VARCHAR AS reject_reason FROM stg_sample s "
                   "CROSS JOIN _const c WHERE s.k >= c.k_min", encoding="utf-8")
    if "const_gate_table" not in RULES:
        register(EquityTable(**{
            **rules_sample.SAMPLE_TABLE.__dict__, "name": "const_gate_table",
            "consts": ("k_min",), "sql_path": sql,
            "eg1_rhs_sql": "SELECT count(*) FROM stg_sample s CROSS JOIN _const c "
                           "WHERE s.k >= c.k_min"}))
    bl = tmp_path / "baseline.json"
    bl.write_text(json.dumps({"const_gate_table": {"k_min": 2}}), encoding="utf-8")
    (eq / "fixtures" / "const_gate_table.json").write_text(json.dumps(
        [{"case": "k2", "key": {"k": "2"}, "column": "val", "expect": "b", "source": "hand"}]),
        encoding="utf-8")
    assert main([*base, "--baseline", str(bl), "build", "const_gate_table",
                 "--build-id", "b_c1"]) == 0
    assert "ok table=const_gate_table" in capsys.readouterr().out
    assert main([*base, "--baseline", str(bl), "gate", "const_gate_table"]) == 0
    out = capsys.readouterr().out
    assert "ok table=const_gate_table" in out and "'lhs': 2, 'rhs': 2" in out


# ── `--basis` 빌드 판 (플랜 v2 §4 B.1·B.2) ───────────────────────────────────

def test_basis는_build_id_접두어와_MANIFEST에_실린다(
        tmp_path: Path, make_stage_tree, capsys) -> None:
    base, eq = _env(tmp_path, make_stage_tree)
    assert main([*base, "build", "sample_table", "--basis", "evening"]) == 0
    assert "basis=evening" in capsys.readouterr().out
    m = manifest.load(eq / "sample_table" / "MANIFEST.json")
    assert m.current_build is not None and m.current_build.startswith("e_")
    rec = next(b for b in m.builds if b.build_id == m.current_build)
    assert rec.basis == "evening"
    meta = json.loads((eq / "sample_table" / f"v={rec.build_id}" / "_meta.json")
                      .read_text(encoding="utf-8"))
    assert meta["basis"] == "evening"
    assert main([*base, "gate", "sample_table"]) == 0        # 재판정도 같은 판을 본다
    assert "basis=evening" in capsys.readouterr().out


def test_basis_기본값은_manual이고_접두어는_b(tmp_path: Path, make_stage_tree, capsys) -> None:
    base, eq = _env(tmp_path, make_stage_tree)
    assert main([*base, "build", "sample_table"]) == 0
    assert "basis=manual" in capsys.readouterr().out
    m = manifest.load(eq / "sample_table" / "MANIFEST.json")
    assert m.current_build is not None and m.current_build.startswith("b_")


def test_build_id를_직접_주면_그_접두어가_판이다(
        tmp_path: Path, make_stage_tree, capsys) -> None:
    """id 와 basis 가 갈리면 재판정이 다른 판을 본다 — 접두어가 정본이다."""
    base, eq = _env(tmp_path, make_stage_tree)
    assert main([*base, "build", "sample_table", "--build-id", "m_eq_1",
                 "--basis", "evening"]) == 0
    assert "basis=morning" in capsys.readouterr().out
    rec = manifest.load(eq / "sample_table" / "MANIFEST.json").builds[-1]
    assert rec.build_id == "m_eq_1" and rec.basis == "morning"


def test_어휘_밖_basis는_argparse_에러(tmp_path: Path, make_stage_tree) -> None:
    base, _ = _env(tmp_path, make_stage_tree)
    with pytest.raises(SystemExit) as e:
        main([*base, "build", "sample_table", "--basis", "저녁"])
    assert e.value.code == 2


def test_catalog_meta에_판이_실린다(tmp_path: Path, make_stage_tree, capsys) -> None:
    base, eq = _env(tmp_path, make_stage_tree)
    assert main([*base, "build", "sample_table", "--basis", "evening"]) == 0
    capsys.readouterr()
    assert main([*base, "catalog"]) == 0
    meta = json.loads((eq / "_catalog_meta.json").read_text(encoding="utf-8"))
    assert meta["basis"] == "evening"
    assert meta["table_basis"]["sample_table"] == "evening"


# ── DEFECT-C09: 빌드 순서 정본 하나 (감사 09-19) ──────────────────────────────

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
ORDER_FILE = SCRIPTS / "equity_order.txt"
# 수집 시점의 등록표 — 다른 테스트가 합성 테이블을 RULES 에 넣으므로 여기서 굳힌다.
REGISTERED = frozenset(RULES)


def _order() -> list[str]:
    return [ln.strip() for ln in ORDER_FILE.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]


def test_빌드_순서는_등록된_34표_전건이다() -> None:
    """`equity_gate_all.sh` 의 ORDER 가 28낱말이라 `coverage_daily`(S24, 09-10 신설)가 재판정에서
    통째로 빠졌고, `summary.txt` 에는 아무 표시도 남지 않아 '28표 전부 통과' 를 29로 오독했다."""
    order = _order()
    assert len(order) == len(set(order)) == 34          # 29 + sector_snapshot(S25, 2026-09-20) + S26 3표(10-22) + S27(11-03)
    # `sample_table` 은 T0 샘플이라 빌드 대상이 아니다. `macro_series`(S28, N-101)는 build_chain.sh 가 따로 짓는다 —
    # 여기 넣으면 매크로 하나의 실패로 34표가 모두 되돌아간다
    assert set(order) == REGISTERED - {"sample_table", "macro_series"}


def test_두_스크립트가_순서_파일_하나만_읽는다() -> None:
    for name in ("equity_rebuild_all.sh", "equity_gate_all.sh"):
        body = (SCRIPTS / name).read_text(encoding="utf-8")
        assert "scripts/equity_order.txt" in body, name
        # 표 이름을 스크립트에 다시 적지 않는다 — 두 벌이면 또 어긋난다
        assert "trading_calendar corp security" not in body, name


def test_선행표가_뒤에_오지_않는다() -> None:
    """위상 정렬 — 어떤 표도 자기보다 뒤에 오는 equity 표를 입력으로 읽지 않는다."""
    pos = {t: i for i, t in enumerate(_order())}
    for name, i in pos.items():
        for dep in RULES[name].inputs:
            if dep in pos:
                assert pos[dep] < i, f"{name} 이 뒤의 {dep} 을 읽는다"
