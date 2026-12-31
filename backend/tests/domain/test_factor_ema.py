"""지수이동평균 `ema` 는 기간 N 의 네 배 세션을 읽는 정규화 가중 평균이다.

최근에서 i 세션 앞 값의 가중치가 (1 − α)^i, α = 2 / (N + 1) 이고 가중치 합으로 나눈다. 차트의
재귀식은 과거 전체를 읽어 백테스트 시작일에 따라 값이 달라지므로 읽는 창을 4N 세션으로 고정한다.
결측·이력·가린 칸은 그 읽는 창 기준으로 다른 창 연산과 같은 규칙을 탄다 — 빈 칸이 기간보다 멀어도
읽는 창 안이면 결측이다. 값이 멈춘 구간(거래정지 종가, 공시 사이 재무 값)에서 `x > ema(x)` 가 반올림
잡음으로 갈리지 않도록 평평한 창의 값은 그 값 그대로다.

손계산 기준은 기간 2 다: α = 2/3, 가중치 (1/3)^i, 읽는 창 여덟 칸. 오래된 순 1…8 의 가중 합
24604/2187 을 가중치 합 3280/2187 로 나누면 6151/820 이고, 값을 모두 k 올리면 평균도 k 오른다.
두 평가기의 비트 대조는 `tests/parity` L1 이 한다.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

import pytest

from strategy_workbench.domain.factor._statistics import exponential_mean
from strategy_workbench.domain.factor.facade.evaluation import (
    FactorFieldValue,
    FactorObservation,
    evaluate_factor_graph,
)
from strategy_workbench.domain.factor.facade.expression import (
    FactorGraph,
    FieldNode,
    MissingPolicy,
    TimeSeriesNode,
    TimeSeriesOperator,
)
from strategy_workbench.domain.factor.facade.panel_evaluation import (
    FactorPanel,
    evaluate_panel_nodes,
)
from strategy_workbench.domain.factor.facade.trace import (
    TraceSelection,
    TraceValueStatus,
    evaluate_factor_graph_with_trace,
)
from strategy_workbench.domain.factor.facade.validation import validate_factor_graph

_START = date(2024, 1, 1)
_EMA_OF_1_TO_8 = 6151 / 820

_Cell = float | None | FactorFieldValue
_Rows = tuple[FactorObservation, ...]
_Evaluate = Callable[[FactorGraph, _Rows, MissingPolicy], list[float | None]]


def _rows(series: list[_Cell], *, security: str = "S1", first_day: int = 0) -> _Rows:
    return tuple(
        FactorObservation(
            _START + timedelta(days=day),
            security,
            (cell if isinstance(cell, FactorFieldValue) else FactorFieldValue("x", cell),),
        )
        for day, cell in enumerate(series, start=first_day)
    )


def _counting(first: int, last: int) -> list[_Cell]:
    return [float(value) for value in range(first, last + 1)]


def _graph(window: int, lag: int = 0) -> FactorGraph:
    return FactorGraph(
        (
            FieldNode("x", "x", "field"),
            TimeSeriesNode("out", TimeSeriesOperator.EMA, "x", window, "time_series", lag=lag),
        ),
        "out",
    )


def _object(graph: FactorGraph, rows: _Rows, missing: MissingPolicy) -> list[float | None]:
    evaluation = evaluate_factor_graph(graph, observations=rows, missing=missing)
    by_cell = {(value.security_id, value.as_of): value.value for value in evaluation.values}
    return [by_cell[(row.security_id, row.as_of)] for row in rows]


def _columnar(graph: FactorGraph, rows: _Rows, missing: MissingPolicy) -> list[float | None]:
    cache = evaluate_panel_nodes(
        graph, panel=FactorPanel.from_observations(rows, graph), missing=missing
    )
    return [cache.value(graph.output_node_id, row) for row in range(len(rows))]


@pytest.fixture(params=[_object, _columnar], ids=["object", "columnar"])
def evaluate(request: pytest.FixtureRequest) -> _Evaluate:
    return request.param


def _close_to(expected: list[float]) -> object:
    return pytest.approx(expected, rel=1e-12, abs=0.0)


def test_ema_weights_recent_sessions_more_over_four_spans(evaluate: _Evaluate) -> None:
    values = evaluate(_graph(2), _rows(_counting(1, 10)), MissingPolicy.DROP)

    assert values[:7] == [None] * 7
    assert values[7:] == _close_to([_EMA_OF_1_TO_8, _EMA_OF_1_TO_8 + 1, _EMA_OF_1_TO_8 + 2])


def test_ema_lag_moves_the_whole_read_window_back(evaluate: _Evaluate) -> None:
    graph = _graph(2, lag=1)

    values = evaluate(graph, _rows(_counting(1, 10)), MissingPolicy.DROP)

    assert values[:8] == [None] * 8
    assert values[8:] == _close_to([_EMA_OF_1_TO_8, _EMA_OF_1_TO_8 + 1])
    assert validate_factor_graph(graph).minimum_history_sessions == 9


def test_a_missing_session_beyond_the_span_but_inside_the_read_window_blanks_ema(
    evaluate: _Evaluate,
) -> None:
    series = _counting(1, 14)
    series[4] = None

    values = evaluate(_graph(2), _rows(series), MissingPolicy.DROP)

    assert values[:12] == [None] * 12
    assert values[12:] == _close_to([_EMA_OF_1_TO_8 + 5, _EMA_OF_1_TO_8 + 6])


def test_a_masked_session_keeps_the_missing_policy_from_filling_its_read_window(
    evaluate: _Evaluate,
) -> None:
    series = _counting(1, 14)
    series[4] = FactorFieldValue("x", None, masked=True)
    peer_with_a_value_every_day = _rows(_counting(1, 22), security="S2", first_day=-8)
    rows = _rows(series) + peer_with_a_value_every_day

    values = evaluate(_graph(2), rows, MissingPolicy.ZERO)[: len(series)]

    assert values[:12] == [0.0] * 4 + [None] * 8
    assert values[12:] == _close_to([_EMA_OF_1_TO_8 + 5, _EMA_OF_1_TO_8 + 6])


@pytest.mark.parametrize("window", [2, 3, 20])
@pytest.mark.parametrize("level", [0.1, 1 / 3, 1e-7, 123456.789, -2.5e10])
def test_ema_of_a_flat_read_window_is_exactly_that_level(
    evaluate: _Evaluate, window: int, level: float
) -> None:
    values = evaluate(_graph(window), _rows([level] * (4 * window)), MissingPolicy.DROP)

    assert values[-1] == level


def test_ema_with_span_one_is_the_latest_value_once_four_sessions_exist(
    evaluate: _Evaluate,
) -> None:
    values = evaluate(_graph(1), _rows([5.0, 7.0, 1e16, 1.0, 3.0]), MissingPolicy.DROP)

    assert values == [None, None, None, 1.0, 3.0]


def test_exponential_mean_rejects_a_window_without_cells() -> None:
    with pytest.raises(ValueError, match="span=3"):
        exponential_mean([], 3)


def test_trace_reports_warm_up_until_the_read_window_fits() -> None:
    _, trace = evaluate_factor_graph_with_trace(
        _graph(2),
        observations=_rows(_counting(1, 10)),
        missing=MissingPolicy.DROP,
        selection=TraceSelection(node_ids=("out",)),
    )

    assert [row.status for row in trace.nodes[0].values] == [
        *([TraceValueStatus.WARM_UP] * 7),
        *([TraceValueStatus.OK] * 3),
    ]
