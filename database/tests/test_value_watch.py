"""백테스트 칸 값 감시(`daily.value_watch`, N-99) — 종목 수가 화면 어댑터와 같은가 · 언제 알리는가 · 체인을 막지 않는가."""
from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from daily import value_watch as vw
from daily import window_judge as wj

REPO = Path(__file__).resolve().parents[2]
sys.path.append(str(REPO / "backend" / "tests"))

import equity_fixture as fx  # noqa: E402  # reason: 화면 어댑터 시험의 손 원장을 그대로 쓴다 — 위에서 경로를 올린 뒤에야 보인다

ENGINE = REPO / "backend" / "src"
SESSIONS = fx.WB_SESSIONS
D, PREV = SESSIONS[-1], SESSIONS[-2]
PARITY_DAYS = (SESSIONS[0], SESSIONS[4], fx.WB_HALT_DATE, D)


def _ymd(d: dt.date) -> str:
    return d.strftime("%Y%m%d")


@pytest.fixture(scope="module")
def ledger(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return fx.build_workbench_root(tmp_path_factory.mktemp("ledger"), market_index=True)


@pytest.fixture(scope="module")
def counted(ledger: Path) -> vw.LedgerFields:
    return vw.count_fields(ledger, ENGINE, D)


@pytest.fixture
def once(monkeypatch: pytest.MonkeyPatch, counted: vw.LedgerFields) -> None:
    # mock: 한 번 센 진짜 결과를 돌려준다 — 칸마다 원장을 다시 읽으면 시험 하나에 몇 초가 든다
    monkeypatch.setattr(vw, "count_fields", lambda *_: counted)


@pytest.fixture
def home(tmp_path: Path, ledger: Path) -> Path:
    """운영 루트 모양 — data/equity 는 손 원장, notify.sh 는 받은 인자를 적는 대역."""
    (tmp_path / "data").mkdir()
    (tmp_path / "data/equity").symlink_to(ledger)
    (tmp_path / "scripts").mkdir()
    notify = tmp_path / "scripts/notify.sh"
    notify.write_text('#!/usr/bin/env bash\nprintf "%s\\0%s\\0%s\\0" "$1" "$2" "$3" >> sent.bin\n',
                      encoding="utf-8")
    notify.chmod(0o755)
    return tmp_path


def _sent(home: Path) -> list[tuple[str, str, str]]:
    path = home / "sent.bin"
    parts = path.read_text(encoding="utf-8").split("\0")[:-1] if path.exists() else []
    return [(parts[i], parts[i + 1], parts[i + 2]) for i in range(0, len(parts), 3)]


def _run(home: Path, day: dt.date = D, *extra: str) -> int:
    return vw.main(["--date", _ymd(day), "--home", str(home), "--engine-src", str(ENGINE), *extra])


def _record(home: Path, day: dt.date) -> dict:
    return json.loads((home / vw.OUT_DIR / f"{_ymd(day)}.json").read_text(encoding="utf-8"))


def _previous(home: Path, counted: vw.LedgerFields, change: dict[str, int], day: dt.date = PREV) -> None:
    """앞 거래일 기록 — D 에 실제로 센 수에서 `change` 칸만 바꾼 것."""
    fields = dict(counted)
    for field_id, n in change.items():
        fields[field_id] = vw.Field(fields[field_id].label, n)
    vw.write_record(home / vw.OUT_DIR, day, fields, notified=False)


# ── 화면 어댑터와 같은 수 ─────────────────────────────────────────────────────
def test_모든_칸의_날짜별_종목_수가_화면_어댑터의_행과_같다(ledger: Path) -> None:
    """열로 세는 검사를 어댑터의 다른 길(행 관측)로 대조한다. 칸 목록은 화면 선언 전부여야 한다 — 새 칸이 검사에서 빠지면
    여기서 깨진다."""
    from strategy_workbench.adapters.outbound.equity_duckdb._specs import FIELD_SPECS
    from strategy_workbench.adapters.outbound.equity_duckdb.facade.provider import (
        EquityDuckdbAdapter,
    )
    from strategy_workbench.application.portfolio_design.facade.ports import RawObservationQuery

    declared = {spec.field_id: spec.label for spec in FIELD_SPECS}
    adapter = EquityDuckdbAdapter(ledger)
    observed = adapter.load_raw_observations(
        RawObservationQuery("KRX", "krx.all", SESSIONS[0], D, tuple(declared)))
    expected = {day: dict.fromkeys(declared, 0) for day in SESSIONS}
    for row in observed.observations:
        for cell in row.fields:
            expected[row.as_of][cell.field_id] += cell.value is not None
    assert max(n for counts in expected.values() for n in counts.values()) > 1
    for day in PARITY_DAYS:
        got = vw.count_fields(ledger, ENGINE, day)
        assert {f: v.n for f, v in got.items()} == expected[day], day
        assert {f: v.label for f, v in got.items()} == declared


# ── 언제 알리나 ───────────────────────────────────────────────────────────────
def _fields(**counts: int) -> dict[str, vw.Field]:
    return {k: vw.Field(f"이름 {k}", n) for k, n in counts.items()}


@pytest.mark.parametrize(("before", "after", "rings"), [
    (1233, 1170, True),      # 주당 배당금 11-13 — 5.1%
    (1170, 966, True),       # 11-16
    (966, 707, True),        # 11-17
    (100, 95, True),         # 꼭 5%
    (100, 96, False),
    (1252, 1233, False),     # 11-12 — 1.5%
    (2076, 2664, False),     # 비던 칸이 채워진 날
    (500, 500, False),
    (0, 0, False),
    (0, 300, False),
])
def test_하루_5퍼센트_이상_줄면_알린다(before: int, after: int, rings: bool) -> None:
    drops = vw.find_drops(_fields(a=before), _fields(a=after), {})
    assert [(d.before, d.after) for d in drops] == ([(before, after)] if rings else [])


def test_새로_생긴_칸과_선언에서_없앤_칸은_조용하고_원장이_없어_빠진_칸은_0으로_센다() -> None:
    before = _fields(kept=100, removed=100, gone=100)
    drops = vw.find_drops(before, _fields(kept=100, added=3), {"gone": "표가 없다"})
    assert [(d.label, d.before, d.after) for d in drops] == [("이름 gone", 100, 0)]


def test_많이_준_순서로_다섯_칸까지_적는다() -> None:
    before = _fields(a=100, b=100, c=100, d=100, e=100, f=100)
    drops = vw.find_drops(before, _fields(a=90, b=10, c=80, d=70, e=60, f=50), {})
    title, body = vw.message(PREV, D, drops, board_ok=True)
    assert title.startswith(vw.TITLE_PREFIX) and "6개" in title
    lines = [line for line in body.splitlines() if line.startswith("- ")]
    assert [line.split(":")[0] for line in lines] == [
        "- 이름 b", "- 이름 f", "- 이름 e", "- 이름 d", "- 이름 c"]
    assert "100개 → 10개" in lines[0]
    assert "그 밖에 1개" in body and "이름 a" not in body


def test_엑셀이_나간_날에만_정상이라고_적는다() -> None:
    drops = vw.find_drops(_fields(a=100), _fields(a=10), {})
    assert vw.BOARD_OK in vw.message(PREV, D, drops, board_ok=True)[1]
    assert vw.BOARD_OK not in vw.message(PREV, D, drops, board_ok=False)[1]


# ── 하루 한 통 · 기록 ─────────────────────────────────────────────────────────
@pytest.mark.usefixtures("once")
def test_앞_기록이_없는_첫날은_기록만_한다(home: Path) -> None:
    assert _run(home) == 0
    assert _sent(home) == []
    assert _record(home, D)["fields"]["price.close"]["n"] > 0


def test_크게_준_날_crit_한_통이고_같은_날_다시_돌려도_한_통이다(home: Path, counted: vw.LedgerFields) -> None:
    _previous(home, counted, {"price.close": 100})
    assert _run(home, D, "--board-ok") == 0
    assert _run(home, D, "--board-ok") == 0
    [(level, title, body)] = _sent(home)
    assert level == "crit" and title.startswith(vw.TITLE_PREFIX)
    assert "종가(원주가): 100개 → " in body and vw.BOARD_OK in body
    assert _record(home, D)["notified"] is True


@pytest.mark.usefixtures("once")
def test_줄어든_채로_다음_날이_되면_다시_알리지_않는다(home: Path, counted: vw.LedgerFields) -> None:
    now = counted["price.close"].n
    _previous(home, counted, {"price.close": now * 10}, SESSIONS[-3])
    _previous(home, counted, {"price.close": now})
    assert _run(home) == 0
    assert _sent(home) == []


@pytest.mark.usefixtures("once")
def test_휴장이나_검사가_빠진_날이_끼면_가장_가까운_앞_기록과_견준다(home: Path, counted: vw.LedgerFields) -> None:
    _previous(home, counted, {"price.close": 100}, SESSIONS[-4])
    assert _run(home) == 0
    [(_, _, body)] = _sent(home)
    assert f"{SESSIONS[-4].month}월 {SESSIONS[-4].day}일" in body


@pytest.mark.usefixtures("once")
def test_뒤_날짜_기록은_비교에_쓰지_않는다(home: Path, counted: vw.LedgerFields) -> None:
    _previous(home, counted, {"price.close": 100}, D + dt.timedelta(days=3))
    assert _run(home) == 0
    assert _sent(home) == []


def test_원장_표_하나가_없으면_그_표의_칸이_알림에_한글_이름으로_나온다(home: Path, counted: vw.LedgerFields, ledger: Path,
                                                                             tmp_path: Path) -> None:
    broken = tmp_path / "broken"
    shutil.copytree(ledger, broken)
    _previous(home, counted, {"flow.foreign_net_buy": 3})
    shutil.rmtree(broken / "flow_daily")
    fx.write_catalog(broken)
    (home / "data/equity").unlink()
    (home / "data/equity").symlink_to(broken)
    assert _run(home) == 0
    [(_, _, body)] = _sent(home)
    assert "3개 → 0개" in body and "flow." not in body


@pytest.mark.usefixtures("once")
@pytest.mark.parametrize(("name", "content"), [
    (f"{_ymd(PREV)}.json", '{"date": "2024'),                                  # 쓰다 만 파일
    (f"{_ymd(PREV)}.json", "[]"),
    (f"{_ymd(PREV)}.json", '{"notified": false, "fields": {"price.close": {"label": "종가"}}}'),
    (f"{_ymd(PREV)} 2.json", "{}"),                                            # 복사본 이름
    ("memo.json", "{}"),
])
def test_못_읽는_기록은_건너뛰고_그_앞_기록과_견준다(home: Path, counted: vw.LedgerFields, name: str, content: str,
                                                 capsys: pytest.CaptureFixture[str]) -> None:
    _previous(home, counted, {"price.close": 100}, SESSIONS[-3])
    (home / vw.OUT_DIR / name).write_text(content, encoding="utf-8")
    assert _run(home) == 0
    [(_, _, body)] = _sent(home)
    assert f"{SESSIONS[-3].month}월 {SESSIONS[-3].day}일" in body
    assert name in capsys.readouterr().out
    assert _record(home, D)["notified"] is True


@pytest.mark.usefixtures("once")
def test_그날_기록이_깨졌으면_다시_쓴다(home: Path, counted: vw.LedgerFields) -> None:
    _previous(home, counted, {})
    (home / vw.OUT_DIR / f"{_ymd(D)}.json").write_text("{", encoding="utf-8")
    assert _run(home) == 0
    assert _record(home, D)["notified"] is False


def _break_notify(home: Path) -> str:
    notify = home / "scripts/notify.sh"
    good = notify.read_text(encoding="utf-8")
    notify.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
    return good


@pytest.mark.usefixtures("once")
def test_보내지_못한_날은_기록이_없고_다음_날_다시_알린다(home: Path, counted: vw.LedgerFields) -> None:
    _previous(home, counted, {"price.close": 100}, SESSIONS[-4])
    good = _break_notify(home)
    assert _run(home, SESSIONS[-3]) == 1
    assert not (home / vw.OUT_DIR / f"{_ymd(SESSIONS[-3])}.json").exists()
    (home / "scripts/notify.sh").write_text(good, encoding="utf-8")
    assert _run(home, PREV) == 0
    assert len(_sent(home)) == 1
    assert _run(home, D) == 0
    assert len(_sent(home)) == 1


def test_같은_날_다시_돌려_줄었는데_보내지_못하면_첫_기록이_남아_다음_날_알린다(
        home: Path, counted: vw.LedgerFields, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    _previous(home, counted, {}, SESSIONS[-3])
    less = vw.LedgerFields(counted)
    less["price.close"] = vw.Field(counted["price.close"].label, 0)
    now = {"fields": counted}
    # mock: 같은 날 두 번째 실행에서만 수가 준 상황은 손 원장 하나로 만들 수 없다
    monkeypatch.setattr(vw, "count_fields", lambda *_: now["fields"])
    assert _run(home, PREV) == 0
    first = _record(home, PREV)
    good = _break_notify(home)
    now["fields"] = less
    assert _run(home, PREV) == 1
    # 그날 첫 기록이 아니라 앞 거래일 기록과 견준다
    assert f"{SESSIONS[-3].month}월 {SESSIONS[-3].day}일과 견줬습니다" in capsys.readouterr().out
    assert _record(home, PREV) == first
    (home / "scripts/notify.sh").write_text(good, encoding="utf-8")
    assert _run(home, D) == 0
    assert len(_sent(home)) == 1


@pytest.mark.usefixtures("once")
def test_dry_run_은_파일과_알림을_남기지_않는다(home: Path, counted: vw.LedgerFields) -> None:
    _previous(home, counted, {"price.close": 100})
    assert _run(home, D, "--dry-run") == 0
    assert _sent(home) == [] and not (home / vw.OUT_DIR / f"{_ymd(D)}.json").exists()


@pytest.mark.parametrize("day", [dt.date(2024, 1, 6), D + dt.timedelta(days=30)])
def test_원장에_없는_날은_0으로_적지_않고_실패한다(home: Path, counted: vw.LedgerFields, day: dt.date) -> None:
    _previous(home, counted, {})
    assert _run(home, day) == 1
    assert _sent(home) == [] and not (home / vw.OUT_DIR / f"{_ymd(day)}.json").exists()


def test_시간_상한을_넘으면_스스로_죽는다(home: Path) -> None:
    """상한은 duckdb 안에서 도는 동안에도 걸려야 해 신호의 기본 동작(프로세스 종료)을 쓴다 — 진짜 프로세스로 본다."""
    code = ("import sys, time; from daily import value_watch as v; "
            "v.count_fields = lambda *a: time.sleep(60); sys.exit(v.main(sys.argv[1:]))")
    p = subprocess.run([sys.executable, "-c", code, "--date", _ymd(D), "--home", str(home), "--time-limit", "1"],
                       cwd=REPO / "database/src", timeout=30, check=False, capture_output=True)
    assert p.returncode < 0, p.stderr
    assert not (home / vw.OUT_DIR).exists()


# ── 다른 판정에 섞이지 않는가 ─────────────────────────────────────────────────
def test_이_알림은_빌드_실패로_세지_않는다() -> None:
    title, _ = vw.message(PREV, D, vw.find_drops(_fields(a=9), _fields(a=1), {}), board_ok=True)
    assert wj.classify_crit(title) == "excluded"
