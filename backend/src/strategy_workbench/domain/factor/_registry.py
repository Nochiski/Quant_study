from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum

from ._nodes import (
    BinaryNode,
    BinaryOperator,
    ComparisonNode,
    ConditionalNode,
    ConstantNode,
    CrossSectionalNode,
    CrossSectionalOperator,
    FactorComparisonOperator,
    FactorGraph,
    FieldNode,
    TimeSeriesNode,
    TimeSeriesOperator,
    UnaryNode,
    UnaryOperator,
)
from ._validation import required_field_ids


class FactorCategory(StrEnum):
    PRICE = "price"
    FINANCIAL = "financial"
    CONSENSUS = "consensus"
    FLOW = "flow"
    SHORT = "short"
    CREDIT = "credit"
    EVENT = "event"


class FactorPreference(StrEnum):
    HIGH = "high"
    LOW = "low"


class FactorAvailability(StrEnum):
    IMPLEMENTED = "implemented"
    CATALOG_ONLY = "catalog_only"
    # 기본 graph 는 있지만 연결된 어댑터가 그 graph 의 필드를 주지 않는다. 레지스트리 정의에는
    # 없고 `factor_availability` 만 낸다(#370)
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class FactorDefinition:
    factor_id: str
    label: str
    description: str
    category: FactorCategory
    preference: FactorPreference
    output_unit: str
    required_field_ids: tuple[str, ...]
    minimum_history_sessions: int
    availability: FactorAvailability
    default_graph: FactorGraph | None
    tags: tuple[str, ...] = ()


def factor_availability(
    definition: FactorDefinition, provided_field_ids: Collection[str]
) -> FactorAvailability:
    """연결된 어댑터가 주는 필드 id 집합에서 이 팩터의 가용성을 판정한다(#370).

    `operator_availability` 와 같은 모양이다. 기본 graph 가 읽는 필드를 어댑터가 하나라도 주지
    않으면 그 graph 는 compile 에서 필드 누락으로 막히므로 `unavailable` 이다. 기본 graph 가 없는
    카탈로그 팩터는 정의 값 그대로다.
    """
    graph = definition.default_graph
    if graph is None or all(
        field_id in provided_field_ids for field_id in required_field_ids(graph)
    ):
        return definition.availability
    return FactorAvailability.UNAVAILABLE


class FactorRegistry:
    def __init__(self, *, version: str, definitions: tuple[FactorDefinition, ...]) -> None:
        by_id = {definition.factor_id: definition for definition in definitions}
        if len(by_id) != len(definitions):
            raise ValueError(
                "factor registry contains duplicate identifiers — "
                f"version={version!r} definitions={len(definitions)} unique={len(by_id)}"
            )
        self._version = version
        self._definitions = definitions
        self._by_id = by_id

    @property
    def version(self) -> str:
        return self._version

    def all(self) -> tuple[FactorDefinition, ...]:
        return self._definitions

    def get(self, factor_id: str) -> FactorDefinition:
        try:
            return self._by_id[factor_id]
        except KeyError as error:
            raise KeyError(
                f"unknown factor definition — factor_id={factor_id!r} version={self._version!r}"
            ) from error


@dataclass(frozen=True)
class _CatalogSeed:
    factor_id: str
    label: str
    category: FactorCategory
    preference: FactorPreference
    unit: str
    fields: tuple[str, ...]
    history: int


def _field_graph(field_id: str) -> FactorGraph:
    return FactorGraph(
        nodes=(FieldNode(node_id="source", field_id=field_id, kind="field"),),
        output_node_id="source",
    )


# 가격 변화(수익률·모멘텀·이평·변동성·낙폭·고점 거리·베타)는 수정주가를 읽는다. 원주가
# `price.close`는 분할·증자·병합 날 끊겨 가짜 급등락을 만든다(이슈 #214). 원주가는 같은 날 두 값을
# 견주는 절대 가격 비율(목표주가 괴리·배당수익률·장중 수익률)과 거래대금에만 쓴다.
_ADJUSTED_CLOSE = "price.adj_close"
_RAW_CLOSE = "price.close"


def _implemented_graphs() -> dict[str, FactorGraph]:
    return {
        "price.momentum_12_1": FactorGraph(
            nodes=(
                FieldNode("close", _ADJUSTED_CLOSE, "field"),
                TimeSeriesNode(
                    "momentum", TimeSeriesOperator.MOMENTUM, "close", 252, "time_series", 21
                ),
                CrossSectionalNode(
                    "rank",
                    CrossSectionalOperator.RANK,
                    "momentum",
                    "cross_sectional",
                ),
            ),
            output_node_id="rank",
        ),
        "financial.book_to_market": FactorGraph(
            nodes=(
                FieldNode("book", "financial.book_equity", "field"),
                FieldNode("cap", "price.market_cap", "field"),
                BinaryNode("ratio", BinaryOperator.DIVIDE, "book", "cap", "binary"),
                CrossSectionalNode("rank", CrossSectionalOperator.RANK, "ratio", "cross_sectional"),
            ),
            output_node_id="rank",
        ),
        "consensus.forward_eps_growth": _forward_eps_change(20),
        "flow.foreign_net_buy_20d": FactorGraph(
            nodes=(
                FieldNode("flow", "flow.foreign_net_buy", "field"),
                TimeSeriesNode("mean", TimeSeriesOperator.MEAN, "flow", 20, "time_series"),
            ),
            output_node_id="mean",
        ),
        "short.short_balance_ratio": _field_graph("short.short_balance_ratio"),
        # 잔고율(잔고 주식수 / 상장주식수)의 20세션 변화. 원 주식수의 변화율은 분할·병합을 신용
        # 급증으로 읽고(035720 5:1 분할 뒤 +300%) 작은 첫 값에서 폭주했다(#234).
        # 두 필드는 각자 dataset_profile 랙(신용잔고 3 · 주식수 1)대로 들어온다. 기준일로 맞추려고
        # 주식수를 2세션 더 물리지 않는다 — 액면 분할·병합·감자에서 신용잔고 원천은 거래정지
        # 첫날부터 새 주식수 단위로 바뀌어(주식수 급변일보다 대개 0~2세션 앞) 랙 그대로 나눌 때
        # 사건 구간 튐이 가장 작다. 무상증자는 원천이 새 단위로 일부만 바뀌어 척도를 맞출 수 없다
        # — 원장 뷰 `v_credit_balance` 가 그 창의 잔고를 결측으로 가리고, DELTA 는 창 안 결측이
        # 하나라도 있으면 결측이라 그대로 따른다(#249).
        "credit.margin_balance_change_20d": FactorGraph(
            nodes=(
                FieldNode("balance", "credit.margin_balance", "field"),
                FieldNode("shares", "price.shares_outstanding", "field"),
                BinaryNode("ratio", BinaryOperator.DIVIDE, "balance", "shares", "binary"),
                TimeSeriesNode("change", TimeSeriesOperator.DELTA, "ratio", 20, "time_series"),
            ),
            output_node_id="change",
        ),
        "event.earnings_surprise": _field_graph("event.earnings_surprise"),
    }


# 선행 EPS(FY1)와 그 대상 결산기, 다음 결산기(FY2) 추정치와 그 대상 결산기(N-119).
_FORWARD_EPS_FIELDS = (
    "consensus.forward_eps",
    "consensus.forward_eps_period",
    "consensus.forward_eps_fy2",
    "consensus.forward_eps_fy2_period",
)


def _forward_eps_change(window: int) -> FactorGraph:
    """창 처음과 끝의 선행 EPS 변화율. 대상 결산기가 같은 추정치끼리만 견준다(N-119).

    FY1 은 관측 달 이후로 끝나는 가장 가까운 결산기라 1월 관측부터 12월 결산 회사의 FY1 이 한 해
    뒤로 넘어간다. 값만 이으면 그 창 동안 올해 대비 내년 추정치의 차이가 성장으로 잡힌다.
    - 창 처음과 끝의 FY1 결산기가 같으면 끝 / 처음 - 처음 / 처음. 처음이 0 이 아니면 처음 / 처음
      은 정확히 1 이라 MOMENTUM(끝 / 처음 - 1)과 비트까지 같고, 창 칸이 모두 숫자인지는 DELTA 로
      가린다. MOMENTUM 노드를 바로 쓰지 않는 것은 조건 분기의 단위를 맞추려는 것이다(MOMENTUM
      은 입력 단위를 그대로 싣는다).
    - FY1 이 넘어갔으면 창 처음의 FY2 가 지금 FY1 과 같은 결산기일 때 같은 꼴로 그 FY2 와 견준다.
    - 둘 다 아니면 빈칸이다. 0 / 0 이 결측이라는 나누기 규칙으로 만든다.
    """
    far = window - 1
    return FactorGraph(
        nodes=(
            FieldNode("eps", _FORWARD_EPS_FIELDS[0], "field"),
            FieldNode("period", _FORWARD_EPS_FIELDS[1], "field"),
            FieldNode("next_eps", _FORWARD_EPS_FIELDS[2], "field"),
            FieldNode("next_period", _FORWARD_EPS_FIELDS[3], "field"),
            TimeSeriesNode("change", TimeSeriesOperator.DELTA, "eps", window, "time_series"),
            UnaryNode("base", UnaryOperator.LAG, "eps", "unary", far),
            ComparisonNode(
                "window_full", FactorComparisonOperator.EQUAL, "change", "change", "comparison"
            ),
            BinaryNode("ratio", BinaryOperator.DIVIDE, "eps", "base", "binary"),
            BinaryNode("one", BinaryOperator.DIVIDE, "base", "base", "binary"),
            BinaryNode("same_exact", BinaryOperator.SUBTRACT, "ratio", "one", "binary"),
            TimeSeriesNode(
                "period_change", TimeSeriesOperator.DELTA, "period", window, "time_series"
            ),
            ConstantNode("zero", 0.0, "constant"),
            ComparisonNode(
                "same_period",
                FactorComparisonOperator.EQUAL,
                "period_change",
                "zero",
                "comparison",
            ),
            UnaryNode("next_base", UnaryOperator.LAG, "next_eps", "unary", far),
            UnaryNode("next_base_period", UnaryOperator.LAG, "next_period", "unary", far),
            ComparisonNode(
                "rolled",
                FactorComparisonOperator.EQUAL,
                "period",
                "next_base_period",
                "comparison",
            ),
            BinaryNode("rolled_ratio", BinaryOperator.DIVIDE, "eps", "next_base", "binary"),
            BinaryNode("next_one", BinaryOperator.DIVIDE, "next_base", "next_base", "binary"),
            BinaryNode(
                "rolled_growth", BinaryOperator.SUBTRACT, "rolled_ratio", "next_one", "binary"
            ),
            BinaryNode("flat", BinaryOperator.SUBTRACT, "eps", "eps", "binary"),
            BinaryNode("none", BinaryOperator.DIVIDE, "flat", "flat", "binary"),
            ConditionalNode("same_growth", "window_full", "same_exact", "none", "conditional"),
            ConditionalNode("rolled_only", "rolled", "rolled_growth", "none", "conditional"),
            ConditionalNode("growth", "same_period", "same_growth", "rolled_only", "conditional"),
        ),
        output_node_id="growth",
    )


_SEEDS = (
    _CatalogSeed(
        "price.momentum_12_1",
        "12-1개월 모멘텀",
        FactorCategory.PRICE,
        FactorPreference.HIGH,
        "ratio",
        (_ADJUSTED_CLOSE,),
        # 구현 그래프(`window=252` + `lag=21`)가 요구하는 이력이다. 구현 팩터의 이 값은
        # 그래프 검증의 `minimum_history_sessions` 와 같아야 한다 — 테스트가 대조한다
        # (BACKLOG-001).
        273,
    ),
    _CatalogSeed(
        "price.momentum_6_1",
        "6-1개월 모멘텀",
        FactorCategory.PRICE,
        FactorPreference.HIGH,
        "ratio",
        (_ADJUSTED_CLOSE,),
        126,
    ),
    _CatalogSeed(
        "price.reversal_1m",
        "1개월 반전",
        FactorCategory.PRICE,
        FactorPreference.LOW,
        "ratio",
        (_ADJUSTED_CLOSE,),
        21,
    ),
    _CatalogSeed(
        "price.volatility_60d",
        "60일 변동성",
        FactorCategory.PRICE,
        FactorPreference.LOW,
        "ratio",
        (_ADJUSTED_CLOSE,),
        60,
    ),
    _CatalogSeed(
        "price.beta_252d",
        "시장 베타",
        FactorCategory.PRICE,
        FactorPreference.LOW,
        "ratio",
        (_ADJUSTED_CLOSE, "benchmark.close"),
        252,
    ),
    _CatalogSeed(
        "price.max_drawdown_252d",
        "52주 최대 낙폭",
        FactorCategory.PRICE,
        FactorPreference.LOW,
        "ratio",
        (_ADJUSTED_CLOSE,),
        252,
    ),
    _CatalogSeed(
        "price.distance_52w_high",
        "52주 고점 거리",
        FactorCategory.PRICE,
        FactorPreference.HIGH,
        "ratio",
        (_ADJUSTED_CLOSE,),
        252,
    ),
    # 야간 수익률 open[t] / close[t-1]은 날을 건넌다. 수정 시가 필드가 없으므로
    # (adj_close[t] / adj_close[t-1]) × (open[t] / close[t])로 같은 값을 만든다.
    _CatalogSeed(
        "price.overnight_return_20d",
        "야간 수익률",
        FactorCategory.PRICE,
        FactorPreference.HIGH,
        "ratio",
        ("price.open", _RAW_CLOSE, _ADJUSTED_CLOSE),
        21,
    ),
    # 장중 수익률 close[t] / open[t]는 같은 날 원주가끼리라 조정이 필요 없다.
    _CatalogSeed(
        "price.intraday_return_20d",
        "장중 수익률",
        FactorCategory.PRICE,
        FactorPreference.HIGH,
        "ratio",
        ("price.open", _RAW_CLOSE),
        21,
    ),
    # |수익률|은 수정주가, 거래대금(close × volume)은 원주가라야 분할에 불변이다.
    _CatalogSeed(
        "price.liquidity_amihud_20d",
        "Amihud 비유동성",
        FactorCategory.PRICE,
        FactorPreference.LOW,
        "ratio",
        (_ADJUSTED_CLOSE, _RAW_CLOSE, "price.volume"),
        21,
    ),
    _CatalogSeed(
        "financial.book_to_market",
        "장부가치 대비 시가총액",
        FactorCategory.FINANCIAL,
        FactorPreference.HIGH,
        "ratio",
        ("financial.book_equity", "price.market_cap"),
        1,
    ),
    _CatalogSeed(
        "financial.earnings_yield",
        "이익수익률",
        FactorCategory.FINANCIAL,
        FactorPreference.HIGH,
        "ratio",
        ("financial.net_income", "price.market_cap"),
        1,
    ),
    _CatalogSeed(
        "financial.sales_to_price",
        "매출액 대비 시가총액",
        FactorCategory.FINANCIAL,
        FactorPreference.HIGH,
        "ratio",
        ("financial.revenue", "price.market_cap"),
        1,
    ),
    _CatalogSeed(
        "financial.roe",
        "자기자본이익률",
        FactorCategory.FINANCIAL,
        FactorPreference.HIGH,
        "ratio",
        ("financial.net_income", "financial.book_equity"),
        5,
    ),
    _CatalogSeed(
        "financial.roa",
        "총자산이익률",
        FactorCategory.FINANCIAL,
        FactorPreference.HIGH,
        "ratio",
        ("financial.net_income", "financial.total_assets"),
        5,
    ),
    _CatalogSeed(
        "financial.gross_profitability",
        "매출총이익성",
        FactorCategory.FINANCIAL,
        FactorPreference.HIGH,
        "ratio",
        ("financial.gross_profit", "financial.total_assets"),
        5,
    ),
    _CatalogSeed(
        "financial.operating_margin",
        "영업이익률",
        FactorCategory.FINANCIAL,
        FactorPreference.HIGH,
        "ratio",
        ("financial.operating_income", "financial.revenue"),
        5,
    ),
    _CatalogSeed(
        "financial.asset_growth",
        "자산 성장률",
        FactorCategory.FINANCIAL,
        FactorPreference.LOW,
        "ratio",
        ("financial.total_assets",),
        5,
    ),
    _CatalogSeed(
        "financial.accruals",
        "발생액",
        FactorCategory.FINANCIAL,
        FactorPreference.LOW,
        "ratio",
        ("financial.operating_cash_flow", "financial.net_income", "financial.total_assets"),
        5,
    ),
    _CatalogSeed(
        "financial.leverage",
        "재무 레버리지",
        FactorCategory.FINANCIAL,
        FactorPreference.LOW,
        "ratio",
        ("financial.total_liabilities", "financial.total_assets"),
        1,
    ),
    _CatalogSeed(
        "consensus.forward_eps_growth",
        "선행 EPS 성장",
        FactorCategory.CONSENSUS,
        FactorPreference.HIGH,
        "ratio",
        _FORWARD_EPS_FIELDS,
        20,
    ),
    _CatalogSeed(
        "consensus.earnings_revision_1m",
        "1개월 이익 추정치 변경",
        FactorCategory.CONSENSUS,
        FactorPreference.HIGH,
        "ratio",
        _FORWARD_EPS_FIELDS,
        21,
    ),
    _CatalogSeed(
        "consensus.target_price_upside",
        "목표주가 상승여력",
        FactorCategory.CONSENSUS,
        FactorPreference.HIGH,
        "ratio",
        ("consensus.target_price", _RAW_CLOSE),
        1,
    ),
    _CatalogSeed(
        "consensus.recommendation_change",
        "투자의견 변화",
        FactorCategory.CONSENSUS,
        FactorPreference.HIGH,
        "score",
        ("consensus.recommendation",),
        21,
    ),
    _CatalogSeed(
        "consensus.sales_revision_1m",
        "1개월 매출 추정치 변경",
        FactorCategory.CONSENSUS,
        FactorPreference.HIGH,
        "ratio",
        ("consensus.forward_sales",),
        21,
    ),
    _CatalogSeed(
        "consensus.dispersion",
        "이익 추정 분산",
        FactorCategory.CONSENSUS,
        FactorPreference.LOW,
        "ratio",
        ("consensus.eps_dispersion",),
        1,
    ),
    _CatalogSeed(
        "consensus.coverage_change",
        "애널리스트 커버리지 변화",
        FactorCategory.CONSENSUS,
        FactorPreference.HIGH,
        "count",
        ("consensus.analyst_count",),
        21,
    ),
    _CatalogSeed(
        "flow.foreign_net_buy_20d",
        "외국인 20일 순매수",
        FactorCategory.FLOW,
        FactorPreference.HIGH,
        "KRW",
        ("flow.foreign_net_buy",),
        20,
    ),
    _CatalogSeed(
        "flow.institution_net_buy_20d",
        "기관 20일 순매수",
        FactorCategory.FLOW,
        FactorPreference.HIGH,
        "KRW",
        ("flow.institution_net_buy",),
        20,
    ),
    _CatalogSeed(
        "flow.retail_net_buy_20d",
        "개인 20일 순매수",
        FactorCategory.FLOW,
        FactorPreference.LOW,
        "KRW",
        ("flow.retail_net_buy",),
        20,
    ),
    _CatalogSeed(
        "flow.foreign_ownership_change",
        "외국인 지분율 변화",
        FactorCategory.FLOW,
        FactorPreference.HIGH,
        "ratio",
        ("flow.foreign_ownership",),
        20,
    ),
    _CatalogSeed(
        "flow.turnover_20d",
        "20일 회전율",
        FactorCategory.FLOW,
        FactorPreference.HIGH,
        "ratio",
        ("price.volume", "price.shares_outstanding"),
        20,
    ),
    _CatalogSeed(
        "flow.volume_surge",
        "거래량 급증",
        FactorCategory.FLOW,
        FactorPreference.HIGH,
        "ratio",
        ("price.volume",),
        60,
    ),
    _CatalogSeed(
        "flow.block_trade_imbalance",
        "대량매매 불균형",
        FactorCategory.FLOW,
        FactorPreference.HIGH,
        "KRW",
        ("flow.block_buy", "flow.block_sell"),
        20,
    ),
    _CatalogSeed(
        "short.short_balance_ratio",
        "공매도 잔고 비율",
        FactorCategory.SHORT,
        FactorPreference.LOW,
        "ratio",
        ("short.short_balance_ratio",),
        1,
    ),
    _CatalogSeed(
        "short.short_sale_ratio_20d",
        "공매도 거래 비중",
        FactorCategory.SHORT,
        FactorPreference.LOW,
        "ratio",
        ("short.short_sale_value", "price.trading_value"),
        20,
    ),
    _CatalogSeed(
        "short.short_balance_change_20d",
        "공매도 잔고 변화",
        FactorCategory.SHORT,
        FactorPreference.LOW,
        "ratio",
        ("short.short_balance_ratio",),
        20,
    ),
    _CatalogSeed(
        "short.borrow_utilization",
        "대차 활용률",
        FactorCategory.SHORT,
        FactorPreference.LOW,
        "ratio",
        ("short.borrowed_quantity", "price.shares_outstanding"),
        1,
    ),
    _CatalogSeed(
        "short.short_covering",
        "숏커버 강도",
        FactorCategory.SHORT,
        FactorPreference.HIGH,
        "ratio",
        ("short.short_balance_ratio", "price.close"),
        20,
    ),
    _CatalogSeed(
        "credit.margin_balance_change_20d",
        "신용잔고율 변화",
        FactorCategory.CREDIT,
        FactorPreference.LOW,
        "ratio",
        ("credit.margin_balance", "price.shares_outstanding"),
        20,
    ),
    _CatalogSeed(
        "credit.margin_balance_ratio",
        "신용잔고 비율",
        FactorCategory.CREDIT,
        FactorPreference.LOW,
        "ratio",
        ("credit.margin_balance", "price.shares_outstanding"),
        1,
    ),
    _CatalogSeed(
        "credit.credit_net_buy_20d",
        "신용 순매수",
        FactorCategory.CREDIT,
        FactorPreference.LOW,
        "KRW",
        ("credit.net_buy",),
        20,
    ),
    _CatalogSeed(
        "credit.collateral_ratio",
        "담보 비율",
        FactorCategory.CREDIT,
        FactorPreference.HIGH,
        "ratio",
        ("credit.collateral_value", "credit.loan_value"),
        1,
    ),
    _CatalogSeed(
        "credit.forced_liquidation_pressure",
        "반대매매 압력",
        FactorCategory.CREDIT,
        FactorPreference.LOW,
        "ratio",
        ("credit.forced_liquidation", "price.trading_value"),
        20,
    ),
    _CatalogSeed(
        "event.earnings_surprise",
        "실적 서프라이즈",
        FactorCategory.EVENT,
        FactorPreference.HIGH,
        "ratio",
        ("event.earnings_surprise",),
        1,
    ),
    _CatalogSeed(
        "event.dividend_yield_event",
        "배당 공시 수익률",
        FactorCategory.EVENT,
        FactorPreference.HIGH,
        "ratio",
        ("event.dividend_per_share", _RAW_CLOSE),
        1,
    ),
    # 분자(자사주 취득 결정 금액)와 분모(시가총액)는 같은 티커, 곧 같은 주식 종류다. 원장이 금액을
    # 주식 종류별로 싣는다(#589) — 보통주식분은 보통주 티커, 기타주식분은 우선주 티커.
    _CatalogSeed(
        "event.buyback_announcement",
        "자사주 매입 공시",
        FactorCategory.EVENT,
        FactorPreference.HIGH,
        "score",
        ("event.buyback_amount", "price.market_cap"),
        1,
    ),
    _CatalogSeed(
        "event.insider_trade",
        "임원·주요주주 거래",
        FactorCategory.EVENT,
        FactorPreference.HIGH,
        "ratio",
        ("event.insider_net_buy", "price.market_cap"),
        1,
    ),
    _CatalogSeed(
        "event.index_rebalance",
        "지수 편출입",
        FactorCategory.EVENT,
        FactorPreference.HIGH,
        "score",
        ("event.index_membership_change",),
        1,
    ),
    _CatalogSeed(
        "event.disclosure_sentiment",
        "공시 텍스트 심리",
        FactorCategory.EVENT,
        FactorPreference.HIGH,
        "score",
        ("event.disclosure_sentiment",),
        1,
    ),
)


def build_default_factor_registry() -> FactorRegistry:
    implemented = _implemented_graphs()
    definitions = tuple(
        FactorDefinition(
            factor_id=seed.factor_id,
            label=seed.label,
            description=f"{seed.label} 팩터의 PIT 안전 기본 정의",
            category=seed.category,
            preference=seed.preference,
            output_unit=seed.unit,
            required_field_ids=seed.fields,
            minimum_history_sessions=seed.history,
            availability=(
                FactorAvailability.IMPLEMENTED
                if seed.factor_id in implemented
                else FactorAvailability.CATALOG_ONLY
            ),
            default_graph=implemented.get(seed.factor_id),
            tags=(seed.category.value, seed.preference.value),
        )
        for seed in _SEEDS
    )
    return FactorRegistry(version="factor-registry-v1", definitions=definitions)
