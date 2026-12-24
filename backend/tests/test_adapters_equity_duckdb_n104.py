"""duckdb 어댑터가 원장에 있던 값을 여는 필드(N-104).

손 픽스처(`tests/equity_fixture.py` 의 `build_workbench_root(market_index=True)`)로 다음을 본다.

- 시장 지수: 지수 종가는 그날 모든 종목에 붙고, 자기 시장 수익률은 그날 시장 지수 안에서 잰다 -
  시장을 옮긴 날에도 끊기지 않는다. 지수 행이 빠진 날과 그다음 날, 시장 칸이 빈 ETF 는 결측이다.
- 종목 상태: 시장 · 관리 · 상폐 신호를 0/1 로, 상장 경과일을 일 수로 내고 격자 랙(1)을 따른다.
- 투자자 세부 주체: KIS 행에 없는 주체는 0 이 아니라 결측이다.
- 대주잔고 · 조정 고가 · 저가: 원장 뷰가 가린 칸은 MASKED 다.
- 사업보고서 칸(최대주주 한 명 · 감사의견), 공시 지연일, 컨센서스 영업이익 · 순이익 잇기.
- 행 경로(`load_raw_observations`)와 열 경로(`load_raw_panel`)가 같은 셀을 낸다.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from strategy_workbench.application.portfolio_design.facade.ports import (
    RawFieldValueType,
    RawObservationQuery,
    RawPanel,
)
from strategy_workbench.domain.equity.facade.research_data import CellKind
from tests.equity_fixture import (
    WB_INDEX_CLOSES,
    WB_INDEX_FIELDS,
    WB_KOSPI_GAP,
    WB_N104_FIELDS,
    WB_SESSIONS,
    WB_SPLIT_DATE,
    WB_WISE_ZERO,
    build_workbench_root,
    wb_wise_matrix_value,
)

pytest.importorskip("duckdb", reason="backend optional extra `equity` (uv sync --extra equity)")

from strategy_workbench.adapters.outbound.equity_duckdb.facade.provider import (  # noqa: E402
    EquityDuckdbAdapter,
)

FIELDS = (
    *WB_INDEX_FIELDS,
    *WB_N104_FIELDS,
    "event.largest_holder_max_stake",
    "event.audit_non_clean",
)
Cells = dict[tuple[date, str, str], tuple[RawFieldValueType, date, CellKind]]


@pytest.fixture(scope="module")
def adapter(tmp_path_factory: pytest.TempPathFactory) -> EquityDuckdbAdapter:
    root = build_workbench_root(tmp_path_factory.mktemp("n104") / "equity", market_index=True)
    return EquityDuckdbAdapter(root)


@pytest.fixture(scope="module")
def cells(adapter: EquityDuckdbAdapter) -> Cells:
    result = adapter.load_raw_observations(
        RawObservationQuery("KRX", "krx.all", WB_SESSIONS[0], WB_SESSIONS[-1], FIELDS, 0)
    )
    assert result.status.value == "ok", result.detail
    return {
        (observation.as_of, observation.security_id, field.field_id): (
            field.value,
            field.available_date,
            field.kind,
        )
        for observation in result.observations
        for field in observation.fields
    }


def _kospi(day: date) -> float:
    return dict(WB_INDEX_CLOSES["코스피"])[day]


def _kosdaq(day: date) -> float:
    return dict(WB_INDEX_CLOSES["코스닥"])[day]


def test_새_필드가_다_서고_묶음과_랙이_원장과_같다(adapter: EquityDuckdbAdapter) -> None:
    profiles = {p.field_id: p for p in adapter.list_fields()}
    assert set(FIELDS) <= set(profiles)
    assert {profiles[f].group for f in WB_INDEX_FIELDS} == {"시장 지수"}
    assert profiles["universe.is_kospi"].group == "종목 상태"
    assert profiles["flow.bank_net_buy"].group == "수급"
    assert {profiles[f].recommended_lag_sessions for f in WB_INDEX_FIELDS} == {0}
    assert profiles["universe.listing_age_days"].recommended_lag_sessions == 1


def test_지수_표가_없는_루트는_시장_지수_필드만_뺀다(tmp_path) -> None:
    served = {
        p.field_id
        for p in EquityDuckdbAdapter(build_workbench_root(tmp_path / "equity")).list_fields()
    }
    assert not served & set(WB_INDEX_FIELDS)
    assert set(WB_N104_FIELDS) <= served


def test_자기_시장_수익률은_시장을_옮긴_날에도_그날_시장_지수_안에서_잰다(cells: Cells) -> None:
    before, moved = date(2024, 1, 5), WB_SPLIT_DATE  # 035420 은 01-08 에 코스피로 옮긴다
    got = cells[(moved, "035420:1", "benchmark.own_market_return")]
    assert got == (pytest.approx(_kospi(moved) / _kospi(before) - 1), moved, CellKind.OBSERVED)
    day = cells[(before, "035420:1", "benchmark.own_market_return")][0]
    assert day == pytest.approx(_kosdaq(before) / _kosdaq(date(2024, 1, 4)) - 1)
    # 지수 종가는 그날 모든 종목(ETF 포함)에 같은 값이다
    assert cells[(moved, "069500:1", "benchmark.kospi_close")][0] == _kospi(moved)
    assert cells[(moved, "005930:1", "benchmark.kosdaq_close")][0] == _kosdaq(moved)


def test_지수_행이_빠진_날과_다음_날_ETF_는_수익률이_결측이다(cells: Cells) -> None:
    after = WB_SESSIONS[WB_SESSIONS.index(WB_KOSPI_GAP) + 1]
    for day in (WB_KOSPI_GAP, after):
        value, _, kind = cells[(day, "005930:1", "benchmark.own_market_return")]
        assert (value, kind) == (None, CellKind.MISSING), day
    assert cells[(WB_KOSPI_GAP, "005930:1", "benchmark.kospi_close")][2] is CellKind.MISSING
    # 코스닥 종목은 그날도 코스닥 안에서 잰다
    kosdaq = cells[(WB_KOSPI_GAP, "036220:2", "benchmark.own_market_return")][0]
    assert kosdaq == pytest.approx(_kosdaq(WB_KOSPI_GAP) / _kosdaq(WB_SPLIT_DATE) - 1)
    value, _, kind = cells[(WB_SPLIT_DATE, "069500:1", "benchmark.own_market_return")]
    assert (value, kind) == (None, CellKind.MISSING)


def test_종목_상태는_0_1_과_일_수로_내고_격자_랙을_따른다(cells: Cells) -> None:
    # 랙 1 - 01-08 셀은 01-05 행(코스닥), 01-09 셀은 01-08 행(코스피)
    assert cells[(WB_SPLIT_DATE, "035420:1", "universe.is_kospi")][:2] == (0, date(2024, 1, 5))
    assert cells[(date(2024, 1, 9), "035420:1", "universe.is_kospi")][0] == 1
    assert cells[(WB_SPLIT_DATE, "035420:1", "universe.listing_age_days")][0] == 1
    etf = cells[(WB_SPLIT_DATE, "069500:1", "universe.is_kospi")]
    assert (etf[0], etf[2]) == (None, CellKind.MISSING)
    # 036220 재상장 구간은 관리종목, 01-09 공시 신호는 다음 세션 셀에만 선다
    assert cells[(date(2024, 1, 9), "036220:2", "universe.is_admin")][0] == 1
    signal = [cells[(d, "036220:2", "universe.has_delist_signal")][0] for d in WB_SESSIONS[-3:]]
    assert signal == [1, 0, 0]


def test_관리종목은_잰_값만_0_1_로_내고_공시_창_추정은_빈_값이다(cells: Cells) -> None:
    day = date(2024, 1, 9)  # 01-08 행(랙 1)
    admin = "universe.is_admin"
    assert cells[(day, "036220:2", admin)][0] == 1  # 코스닥 소속부로 잰 값
    assert cells[(day, "000660:1", admin)][0] == 0  # 코스피지만 마스터로 잰 값
    assert cells[(day, "069500:1", admin)][0] == 0  # ETF 는 관례상 거짓
    # 코스피의 공시 창 추정은 0 이 아니라 빈 값이다 - 035420 은 코스닥(잰 값)에서 옮긴 뒤 빈다
    assert cells[(day, "005930:1", admin)][::2] == (None, CellKind.MISSING)
    assert cells[(WB_SPLIT_DATE, "035420:1", admin)][0] == 0
    assert cells[(day, "035420:1", admin)][::2] == (None, CellKind.MISSING)


def test_투자자_세부_주체는_KIS_행에_없으면_0_이_아니라_결측이다(cells: Cells) -> None:
    after = date(2024, 1, 9)  # 01-08 행을 랙 1 로 본다
    assert cells[(after, "005930:1", "flow.financial_investment_net_buy")][0] == -200_000
    # 000660 01-08 은 KIS 단독 행 - 은행은 있고 기타금융 · 국가 · 기타외국인은 없다
    assert cells[(after, "000660:1", "flow.bank_net_buy")][0] == -150_000
    for field in (
        "flow.other_financial_net_buy",
        "flow.government_net_buy",
        "flow.other_foreign_net_buy",
    ):
        value, _, kind = cells[(after, "000660:1", field)]
        assert (value, kind) == (None, CellKind.MISSING), field


def test_사업보고서_칸과_공시_지연일은_공개_다음_세션부터_보인다(cells: Cells) -> None:
    holder = "event.largest_holder_max_stake"
    assert cells[(date(2024, 1, 10), "005930:1", holder)][:2] == (12.0, date(2024, 1, 9))
    assert cells[(date(2024, 1, 12), "005930:1", holder)][2] is CellKind.MISSING  # 같음표 줄
    audit = "event.audit_non_clean"
    assert cells[(date(2024, 1, 5), "005930:1", audit)][:2] == (0, date(2024, 1, 4))
    assert cells[(date(2024, 1, 5), "005935:1", audit)][0] == 0  # 종류주도 법인 값
    assert (date(2024, 1, 4), "005930:1", audit) not in cells
    assert cells[(date(2024, 1, 5), "000660:1", audit)][0] == 1
    assert cells[(date(2024, 1, 10), "036220:2", audit)][2] is CellKind.MISSING
    delay = "event.disclosure_delay_days"
    assert cells[(date(2024, 1, 5), "005930:1", delay)][0] == -86
    # 같은 날 낸 원본 지연 1 은 읽지 않는다
    assert cells[(date(2024, 1, 10), "036220:2", delay)][0] == 3
    # 000660 은 01-09 정정본(지연 99)을 읽지 않고 원본 값이 이어진다
    assert cells[(date(2024, 1, 10), "000660:1", delay)][:2] == (0, date(2023, 8, 14))


def test_컨센서스_영업이익은_달마다_먼저_알려진_WISE_행으로_잇는다(cells: Cells) -> None:
    # 12월 관측(12-28 수집, 202312 기) → 1월 관측(01-03 수집 = 01-02 지식, 202412 기)
    december = cells[(date(2023, 12, 29), "005930:1", "consensus.forward_op")]
    assert december[:2] == (1_000.0, date(2023, 12, 28))
    january = cells[(date(2024, 1, 12), "005930:1", "consensus.forward_op")]
    # 같은 달 뒤 수집분(01-04 · 01-05 지식)은 그 달 첫 행을 덮지 않는다
    assert january[:2] == (1_110.0, date(2024, 1, 2))
    assert cells[(date(2024, 1, 12), "005930:1", "consensus.forward_ni")][0] == 610.0


def test_새_필드도_행_경로와_열_경로가_같은_셀을_낸다(adapter: EquityDuckdbAdapter) -> None:
    query = RawObservationQuery("KRX", "krx.all", date(2023, 12, 28), WB_SESSIONS[-1], FIELDS, 2)
    reference = RawPanel.from_observation_set(
        adapter.load_raw_observations(query), field_ids=query.field_ids
    )
    assert list(adapter.load_raw_panel(query).observations()) == list(reference.observations())


@pytest.mark.parametrize(
    ("macro", "absent", "kept", "dropped"),
    [
        (
            "v_holder_annual",
            "largest_holder_max_stake_pct",
            "event.largest_holder_stake",
            {"event.largest_holder_max_stake"},
        ),
    ],
)
def test_새_열이_없는_옛_카탈로그는_새_필드만_빼고_같은_뷰의_기존_필드는_남긴다(
    tmp_path: Path, macro: str, absent: str, kept: str, dropped: set[str]
) -> None:
    import duckdb

    root = build_workbench_root(tmp_path / "equity")
    catalog = duckdb.connect(str(root / "equity.duckdb"))
    try:
        row = catalog.execute(
            "SELECT macro_definition FROM duckdb_functions() WHERE function_name = ?", [macro]
        ).fetchone()
        assert row is not None
        catalog.execute(
            f"CREATE OR REPLACE MACRO {macro}(as_of) AS TABLE "
            f"SELECT * EXCLUDE ({absent}) FROM ({row[0]})"
        )
    finally:
        catalog.close()
    served = {p.field_id for p in EquityDuckdbAdapter(root).list_fields()}
    assert kept in served
    assert not served & dropped


def test_WISE_매출_비교_시점_0_은_그때_컨센서스가_없다는_뜻이라_빈_값이다(
    adapter: EquityDuckdbAdapter,
) -> None:
    acc, _, fetched = WB_WISE_ZERO  # 01-04 수집분(01-04 지식, 랙 1 이라 01-05 세션)
    fields = (
        "wise.consensus_revenue",
        "wise.consensus_revenue_1w_ago",
        "wise.consensus_revenue_3m_ago",
    )
    result = adapter.load_raw_observations(
        RawObservationQuery("KRX", "krx.all", date(2024, 1, 5), date(2024, 1, 8), fields, 0)
    )
    got = {
        (o.as_of, f.field_id): (f.value, f.available_date, f.kind)
        for o in result.observations
        if o.security_id == "005930:1"
        for f in o.fields
    }
    seen = date(2024, 1, 5)
    # 행은 그대로 두고 값만 빈다 - 앞 판(01-02 지식) 값을 잇지 않는다
    assert got[(seen, "wise.consensus_revenue_3m_ago")] == (
        None,
        date(2024, 1, 4),
        CellKind.MISSING,
    )
    assert got[(seen, "wise.consensus_revenue")][0] == wb_wise_matrix_value(
        acc, "202412", "current", fetched
    )
    assert got[(seen, "wise.consensus_revenue_1w_ago")][0] == wb_wise_matrix_value(
        acc, "202412", "1w", fetched
    )
    # 다음 판(01-08 수집)은 값이 있다
    assert got[(date(2024, 1, 8), "wise.consensus_revenue_3m_ago")][0] == wb_wise_matrix_value(
        acc, "202412", "3m", date(2024, 1, 8)
    )
