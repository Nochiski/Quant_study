"""백테스트 칸 값 감시 — 칸마다 값이 있는 종목 수를 앞 거래일 기록과 견줘 크게 줄면 crit 한 통을 보낸다(N-99).

원장 표 검사(stage 건전성 · equity 게이트 · `daily.silent_loss`)는 표가 멀쩡한데 화면 쪽 고르기 규칙이 줄을 잘못 고른
일을 보지 못한다. 그래서 규칙을 여기 다시 적지 않고 화면의 어댑터를 그대로 부른다 — 서버에서는 배포가 미는 사본
`_engine/strategy_workbench` 이고 부르는 길은 계약 검사와 같은 `equity.contract.load_adapter` 다. 칸 목록도 어댑터가 준다.

기준은 하루 5% 이상 감소 하나다(2024-01 ~ 2026-11 실측 — 근거와 울렸을 날은 N-99). 늘어난 날과 새로 생긴 칸은 조용하다.
원천을 읽을 수 없어 어댑터가 뺀 칸은 0 으로 본다. 앞 거래일 기록이 없거나 깨졌으면 그보다 앞의 가장 가까운 기록과 견주고,
읽을 기록이 하나도 없으면 적기만 한다. 알림을 보내지 못한 날은 기록을 쓰지 않아 다음 날 줄기 전 기록과 견줘 다시 알린다.

쓰는 것은 `logs/value_watch/<D>.json` 과 `scripts/notify.sh` 한 번뿐이다. 원장은 읽기만 한다. 아침 체인(`daily_build.sh`)의
맨 끝에서 돌고, 상한 시간을 넘으면 스스로 죽는다. 실패는 rc 로만 알리고 warn 은 체인이 남긴다.

rc: 0 검사함(알렸든 아니든) · 1 검사하지 못했거나 알림을 보내지 못함 · 그 밖 상한 시간 초과 등으로 죽음.

사용(서버, `$QL_HOME` 에서):
  PYTHONPATH=src .venv/bin/python -m daily.value_watch --date YYYYMMDD [--board-ok] [--dry-run]
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib
import json
import os
import signal
import subprocess
import sys
import time
import traceback
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from equity import contract

OUT_DIR = Path("logs/value_watch")
EQUITY = Path("data/equity")
ENGINE = Path("_engine")
NOTIFY = Path("scripts/notify.sh")
RAW_PORTS = "strategy_workbench.application.portfolio_design.facade.ports"
MARKET, UNIVERSE = "KRX", "krx.all"
DROP_PCT = 5
SHOW_N = 5
TIME_LIMIT_S = 600
TITLE_PREFIX = "백테스트 칸 "      # `daily.window_judge.EXCLUDED_CRIT_PREFIXES` 가 이 접두로 가른다(테스트가 대조한다)
BOARD_OK = "엑셀과 아침 판은 정상입니다."


@dataclass(frozen=True)
class Field:
    label: str
    n: int


@dataclass(frozen=True)
class Drop:
    label: str
    before: int
    after: int


class LedgerFields(dict[str, Field]):
    """칸 id → 값이 있는 종목 수. `unavailable` 은 어댑터가 뺀 칸 id → 까닭이다."""

    unavailable: Mapping[str, str] = {}


def count_fields(equity_root: Path, engine_src: Path, day: dt.date) -> LedgerFields:
    """그날 화면이 값을 내는 종목 수를 칸마다 센다. 원장에 없는 날이면 RuntimeError."""
    adapter = contract.load_adapter(engine_src).provider.EquityDuckdbAdapter(equity_root)
    query = importlib.import_module(RAW_PORTS).RawObservationQuery
    out = LedgerFields()
    # 칸을 하나씩 묻는다 — 한 번에 물으면 WISE 칸 9개가 한 질의에 겹쳐 메모리를 세 배 쓴다
    for profile in adapter.list_fields():
        panel = adapter.load_raw_panel(query(MARKET, UNIVERSE, day, day, (profile.field_id,)))
        if not panel.row_date.size:
            raise RuntimeError(f"원장에 그날 종목이 없다 — date={day} field={profile.field_id} "
                               f"status={panel.status} detail={panel.detail}")
        out[profile.field_id] = Field(profile.label, int(panel.fields[0].has_value.sum()))
    out.unavailable = adapter.unavailable_factor_fields()
    return out


def find_drops(before: Mapping[str, Field], after: Mapping[str, Field],
               unavailable: Mapping[str, str]) -> list[Drop]:
    """크게 준 칸, 많이 준 순서. 오늘 없는 칸은 원천을 못 읽어 빠졌을 때만 0 으로 보고, 선언에서 없앤 칸은 넘어간다."""
    drops = []
    for field_id, old in before.items():
        new = after.get(field_id)
        if new is None and field_id not in unavailable:
            continue
        n = new.n if new is not None else 0
        if n < old.n and (old.n - n) * 100 >= DROP_PCT * old.n:
            drops.append(Drop(old.label, old.n, n))
    return sorted(drops, key=lambda d: d.after / d.before)


def message(before: dt.date, day: dt.date, drops: list[Drop], *, board_ok: bool) -> tuple[str, str]:
    lines = [f"{day.month}월 {day.day}일에 값이 있는 종목 수를 {before.month}월 {before.day}일과 견줬습니다."]
    lines += [f"- {d.label}: {d.before:,}개 → {d.after:,}개 ({(d.before - d.after) / d.before:.0%} 감소)"
              for d in drops[:SHOW_N]]
    if len(drops) > SHOW_N:
        lines.append(f"그 밖에 {len(drops) - SHOW_N}개 칸도 줄었습니다.")
    lines.append("까닭을 확인할 때까지 백테스트에서 이 칸을 쓰지 않는 편이 안전합니다.")
    if board_ok:
        lines.append(BOARD_OK)
    return f"{TITLE_PREFIX}{len(drops)}개의 값이 크게 줄었습니다", "\n".join(lines)


def _path(out: Path, day: dt.date) -> Path:
    return out / f"{day:%Y%m%d}.json"


def write_record(out: Path, day: dt.date, fields: Mapping[str, Field], *, notified: bool) -> None:
    out.mkdir(parents=True, exist_ok=True)
    body = {"date": f"{day:%Y%m%d}", "notified": notified,
            "fields": {k: {"label": v.label, "n": v.n} for k, v in fields.items()}}
    tmp = _path(out, day).with_suffix(".tmp")
    tmp.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, _path(out, day))


def _read(path: Path) -> tuple[dict[str, Field], bool] | None:
    """기록 하나(칸별 수, 알렸나). 못 읽는 파일이면 까닭을 찍고 None."""
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
        return {k: Field(v["label"], int(v["n"])) for k, v in body["fields"].items()}, bool(body["notified"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"  ! 못 읽는 기록을 건너뛴다 — {path.name}: {type(e).__name__}: {e}")
        return None


def _previous(out: Path, day: dt.date) -> tuple[dt.date, dict[str, Field]] | None:
    """`day` 보다 앞의 가장 가까운, 읽을 수 있는 기록."""
    for path in sorted(out.glob("*.json"), reverse=True):
        try:
            before = dt.datetime.strptime(path.stem, "%Y%m%d").date()
        except ValueError as e:
            print(f"  ! 이름이 날짜가 아닌 기록을 건너뛴다 — {path.name}: {e}")
            continue
        if before < day and (record := _read(path)) is not None:
            return before, record[0]
    return None


def watch(home: Path, engine_src: Path, day: dt.date, *, board_ok: bool, dry_run: bool) -> None:
    out = home / OUT_DIR
    started = time.monotonic()
    fields = count_fields(home / EQUITY, engine_src, day)
    previous = _previous(out, day)
    drops = find_drops(previous[1], fields, fields.unavailable) if previous else []
    print(f"칸 {len(fields)}개를 셌다 — date={day} 앞 기록={previous[0] if previous else '없음'} "
          f"크게 준 칸={len(drops)} {time.monotonic() - started:.1f}초")
    today = _read(_path(out, day)) if _path(out, day).exists() else None
    notified = today is not None and today[1]
    if previous is not None and drops:
        title, body = message(previous[0], day, drops, board_ok=board_ok)
        print(f"{title}\n{body}")
        if not dry_run and not notified:
            # 기록보다 먼저 보낸다 — 줄어든 수를 먼저 적으면 발송이 실패한 날의 감소를 다음 날 다시 알리지 못한다
            subprocess.run([str(home / NOTIFY), "crit", title, body], cwd=home, check=True)
            notified = True
    if not dry_run:
        write_record(out, day, fields, notified=notified)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m daily.value_watch")
    ap.add_argument("--date", required=True, type=lambda s: dt.datetime.strptime(s, "%Y%m%d").date())
    ap.add_argument("--home", type=Path, default=Path(os.environ.get("QL_HOME") or Path.cwd()))
    ap.add_argument("--engine-src", type=Path, help="화면 어댑터 소스 루트(기본 <home>/_engine)")
    ap.add_argument("--board-ok", action="store_true", help="그날 엑셀과 아침 판이 정상으로 끝났다 — 알림에 적는다")
    ap.add_argument("--time-limit", type=int, default=TIME_LIMIT_S, help="초. 넘으면 프로세스가 죽는다")
    ap.add_argument("--dry-run", action="store_true", help="세어서 보여 주기만 한다(기록 · 알림 없음)")
    a = ap.parse_args(argv)
    # 파이썬 핸들러를 달지 않는다 — duckdb 질의 안에서는 핸들러가 돌지 못하고, 기본 동작(종료)은 바로 듣는다
    signal.alarm(a.time_limit)
    try:
        watch(a.home, a.engine_src or a.home / ENGINE, a.date, board_ok=a.board_ok, dry_run=a.dry_run)
    except Exception:  # noqa: BLE001  # reason: 어떤 실패든 rc 1 로 끝내 체인이 warn 한 줄로 남긴다
        traceback.print_exc()
        return 1
    finally:
        signal.alarm(0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
