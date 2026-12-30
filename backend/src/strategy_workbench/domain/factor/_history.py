"""노드가 읽는 세션 구간의 정본: 평가·최소 이력·가림 구간·trace가 같은 창을 쓴다."""

from __future__ import annotations

from dataclasses import dataclass

from ._nodes import ExpressionNode, TimeSeriesNode, TimeSeriesOperator, UnaryNode, UnaryOperator

_EMA_READ_SPANS = 4


@dataclass(frozen=True)
class SessionReadWindow:
    """현재 관측에서 가까운/먼 쪽으로 몇 세션 앞까지 읽는가(양끝 포함)."""

    near: int = 0
    far: int = 0

    @property
    def cells(self) -> int:
        """읽는 칸 수(양끝 포함)."""
        return self.far - self.near + 1

    def bounds(self, position: int) -> slice:
        """종목별 정렬된 관측 배열에서 읽을 반열린 구간. 음수 시작은 이력 부족이다."""
        return slice(position - self.far, position - self.near + 1)


def node_read_window(node: ExpressionNode) -> SessionReadWindow:
    """노드가 입력에서 읽는 세션 창. 같은 자리 값만 읽는 노드는 (0, 0) 이다.

    지수이동평균은 기간(`window`)의 `_EMA_READ_SPANS` 배를 읽는다. 차트의 재귀식처럼 과거 전체를
    읽으면 평가 시작일에 따라 값이 달라지므로, 가중치 합의 99.97% 를 담는 창으로 고정한다.
    """
    if isinstance(node, UnaryNode) and node.operator is UnaryOperator.LAG:
        periods = node.periods or 0
        return SessionReadWindow(periods, periods)
    if isinstance(node, TimeSeriesNode):
        spans = _EMA_READ_SPANS if node.operator is TimeSeriesOperator.EMA else 1
        return SessionReadWindow(node.lag, node.lag + node.window * spans - 1)
    return SessionReadWindow()
