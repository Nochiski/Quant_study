"""N-108: 원장 `security_span.end_reason` 중 `delisted` 만 백테스트에 폐지로 싣는다."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

pytest.importorskip("duckdb", reason="equity extra not installed — `uv sync --extra equity`")

from strategy_workbench.adapters.outbound.equity_duckdb.facade.provider import EquityDuckdbAdapter
from strategy_workbench.application.backtest_run.facade.ports import (
    BacktestDataQuery,
    DelistingRecord,
)
from tests.equity_fixture import (
    WB_SESSIONS,
    WB_SPANS,
    build_workbench_root,
    span_table,
    write_catalog,
    write_equity_table,
)

LAST_LISTED = date(2023, 12, 29)
OLD, REUSED = "036220:1", "036220:2"


def _root(tmp_path: Path, end_reason: str = "delisted") -> Path:
    root = build_workbench_root(tmp_path / "equity")
    if end_reason != "delisted":
        spans = [(*row[:4], end_reason) if row[4] == "delisted" else row for row in WB_SPANS]
        write_equity_table(root, "security_span", span_table(spans), build_id="b_span_reason")
        write_catalog(root)
    return root


def _delistings(root: Path, end: date) -> tuple[DelistingRecord, ...]:
    query = BacktestDataQuery(WB_SESSIONS[0], end, (OLD, REUSED, "005930:1"), None)
    return EquityDuckdbAdapter(root).load_backtest_dataset(query).delistings


def test_only_the_ended_span_of_a_reused_ticker_is_a_delisting(tmp_path: Path) -> None:
    assert _delistings(_root(tmp_path), WB_SESSIONS[-1]) == (DelistingRecord(OLD, LAST_LISTED),)


def test_a_delisting_on_or_after_the_window_end_is_left_out(tmp_path: Path) -> None:
    """정산할 다음 거래일이 창 안에 없다."""
    assert _delistings(_root(tmp_path), LAST_LISTED) == ()


@pytest.mark.parametrize("reason", ["coverage_gap", "data_gap"])
def test_a_gap_in_the_ledger_is_not_a_delisting(tmp_path: Path, reason: str) -> None:
    assert _delistings(_root(tmp_path, reason), WB_SESSIONS[-1]) == ()
