"""원장 매크로 계열 선언(`database/src/equity/rules_s28.OPEN_SERIES`)으로
워크벤치 생성물을 다시 쓴다(N-111).

필드의 이름 · 단위 · 공개 규칙(랙)을 손으로 두 벌 적지 않는다. 원장 선언이 바뀌면 `backend/` 에서
`uv run python scripts/sync_macro_series.py` 를 돌려 같은 PR 에 넣는다. 어긋나면
`tests/contract/test_macro_series_parity.py` 가 실패한다.
"""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from typing import Any

_BACKEND = Path(__file__).resolve().parents[1]
_LEDGER_SRC = _BACKEND.parent / "database" / "src"
OUTPUT = _BACKEND / "src" / "strategy_workbench" / "domain" / "equity" / "_macro_series.py"

_HEADER = '''"""화면에 여는 매크로 계열 — 원장 `rules_s28.OPEN_SERIES` 의 생성물(N-111).

손으로 고치지 않는다. `backend/` 에서 `uv run python scripts/sync_macro_series.py` 로 다시 만든다.
"""

from __future__ import annotations

from ._models import MacroSeries

OPEN_MACRO_SERIES: tuple[MacroSeries, ...] = (
'''


def _open_series() -> tuple[Any, ...]:
    sys.path.insert(0, str(_LEDGER_SRC))
    try:
        return importlib.import_module("equity.rules_s28").OPEN_SERIES
    finally:
        sys.path.remove(str(_LEDGER_SRC))


def _lit(value: object) -> str:
    return "None" if value is None else json.dumps(value, ensure_ascii=False)


def render(series: tuple[Any, ...]) -> str:
    rows = "".join(
        "    MacroSeries(\n"
        f"        {_lit(s.series_id)}, {_lit(s.name)}, {_lit(s.unit)}, {_lit(s.freq)},\n"
        f"        {s.rule.offset_days}, {s.rule.lag_sessions}, {_lit(s.source)}, {_lit(s.jump)},\n"
        + (f"        open_from={_lit(s.open_from)},\n" if s.open_from else "")
        + "    ),\n"
        for s in series
    )
    return _HEADER + rows + ")\n"


def main() -> None:
    OUTPUT.write_text(render(_open_series()), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
