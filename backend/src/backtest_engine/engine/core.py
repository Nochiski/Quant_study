"""코어 선택 (6a): 체결 가격 규칙과 포트폴리오 회계를 Python 또는 Rust 구현으로 제공한다.

Python 구현이 진실 원천이다. Rust 확장(`backtest_core`)은 선택 사항이며, 요청했는데 없으면
`CoreUnavailable`로 실패한다 — 조용히 Python으로 떨어지면 성능 비교가 거짓이 된다.
경계는 원시 타입뿐이다: 종목은 `"venue:symbol"` 키, 수량은 정수, 가격·현금은 float.
"""

from __future__ import annotations

import functools
import importlib
from datetime import datetime
from decimal import ROUND_DOWN, Decimal
from typing import Any, Protocol, cast

from backtest_engine.engine.broker import (
    ExecutionPricing,
    ExecutionStatus,
    PythonQuoteCore,
    QuoteCore,
    QuoteNumbers,
)
from backtest_engine.engine.core_source import (
    BUILD_COMMAND,
    USABLE_STATUSES,
    process_core_status,
)
from backtest_engine.engine.portfolio import Portfolio as PythonPortfolio
from backtest_engine.engine.portfolio import scale_quantity
from backtest_engine.engine.power_projection import ExecutionState, project_execution
from backtest_engine.engine.pricing import PriceDecision, execution_price
from backtest_engine.engine.slippage import (
    FixedBpsSlippage,
    NoSlippage,
    SqrtImpactSlippage,
    VolumeShareSlippage,
)
from backtest_engine.errors import CoreUnavailable, NegativeCashError, NegativePositionError
from backtest_engine.ports.execution import SlippageModel
from backtest_engine.types.events import (
    CorporateActionApplied,
    CorporateActionEvent,
    CostAccrued,
    FillEvent,
    OrderEvent,
)
from backtest_engine.types.instruments import InstrumentId
from backtest_engine.types.market import Bar, MarketSnapshot
from backtest_engine.types.orders import Side
from backtest_engine.types.portfolio import PortfolioSnapshot, Position

CORES = ("python", "rust", "rust_legacy", "rust_persistent")
RUST_CORES = frozenset({"rust", "rust_legacy", "rust_persistent"})
PERSISTENT_RUST_CORES = frozenset({"rust", "rust_persistent"})


class PortfolioLedger(Protocol):
    """`engine.portfolio.Portfolio`와 같은 명령/조회 인터페이스."""

    def apply(self, fill: FillEvent) -> None: ...

    def settle_delisting(self, fill: FillEvent) -> None: ...

    def charge(self, cost: CostAccrued) -> None: ...

    def apply_corporate_action(
        self,
        action: CorporateActionEvent,
        settlement_price: float,
        settled_at: datetime | None = None,
    ) -> CorporateActionApplied | None: ...

    def mark(self, snapshot: MarketSnapshot) -> None: ...

    @property
    def cash(self) -> float: ...

    def held_qty(self, instrument: InstrumentId) -> Decimal: ...

    def snapshot(self, ts: datetime) -> PortfolioSnapshot: ...


def core_available(core: str) -> bool:
    if core == "python":
        return True
    if core in RUST_CORES:
        # 현재 소스보다 오래된 확장은 없는 것과 같이 다룬다. 낡은 코어의 결과가 섞이면 안 된다.
        return process_core_status() in USABLE_STATUSES
    return False


def _require_core(core: str) -> None:
    if core not in CORES:
        raise CoreUnavailable(f"unknown core — core={core!r} available={CORES}")
    if core in RUST_CORES:
        status = process_core_status()
        if status == "missing":
            raise CoreUnavailable(
                f"core extension not installed — core={core!r}; build with "
                f"`{BUILD_COMMAND}` from the backend directory"
            )
        # 백테스트 run은 run마다 새 worker 프로세스라 다시 빌드만 하면 다음 run에 반영된다. 서버
        # 프로세스 자체가 확장을 이미 올렸다면(벤치마크 곡선 등) 그 프로세스는 재시작해야 한다.
        if status == "broken":
            raise CoreUnavailable(
                f"core extension failed to load — core={core!r}; rebuild with "
                f"`{BUILD_COMMAND}` from the backend directory and run again"
            )
        if status == "stale":
            raise CoreUnavailable(
                f"core extension is older than the current Rust source — core={core!r}; "
                f"rebuild with `{BUILD_COMMAND}` from the backend directory and run again "
                "(new runs pick up the rebuilt core; restart the server only if this process "
                "already loaded the old one)"
            )


class PythonPricing:
    def execution_price(
        self, order: OrderEvent, bar: Bar, already_triggered: bool
    ) -> PriceDecision:
        return execution_price(order, bar, already_triggered)


class RustPricing:
    def __init__(self) -> None:
        self._core = importlib.import_module("backtest_core")

    def execution_price(
        self, order: OrderEvent, bar: Bar, already_triggered: bool
    ) -> PriceDecision:
        price, triggered = self._core.execution_price(
            order.order_type.value,
            order.side.value,
            bar.open,
            bar.high,
            bar.low,
            limit_price=None if order.limit_price is None else float(order.limit_price),
            stop_price=None if order.stop_price is None else float(order.stop_price),
            already_triggered=already_triggered,
        )
        return PriceDecision(price, triggered)


@functools.lru_cache(maxsize=65_536)
def instrument_key(instrument: InstrumentId) -> str:
    """InstrumentId의 모든 필드를 담는다 — 통화·자산군만 다른 종목이 합쳐지면 안 된다.

    InstrumentId는 불변·해시 가능하므로 메모한다 (세션마다 종목 수만큼 호출). 유니버스를
    갈아끼우는 스윕에서 무한히 자라지 않도록 상한을 둔다.
    """
    return (
        f"{instrument.venue}:{instrument.symbol}:{instrument.asset_class.value}:"
        f"{instrument.currency}"
    )


class RustPortfolio:
    """`backtest_core.Portfolio` 어댑터. 도메인 타입 변환·Decimal 산술·예외 매핑을 맡는다.

    포지션 순서·equity 합산 순서는 Rust 원장이 Python dict와 같은 삽입 순서로 보존한다.
    """

    def __init__(self, initial_cash: float, *, allow_short: bool, allow_margin: bool) -> None:
        core = importlib.import_module("backtest_core")
        self._inner = core.Portfolio(initial_cash, allow_short, allow_margin)
        self._instruments: dict[str, InstrumentId] = {}
        # (ts, snapshot) 메모 — Python Portfolio와 같은 규칙: 상태를 바꾸는 명령마다 비운다.
        self._snapshot_cache: tuple[datetime, PortfolioSnapshot] | None = None

    def apply(self, fill: FillEvent) -> None:
        if fill.quantity != fill.quantity.to_integral_value():
            raise ValueError(
                f"rust core supports integer share quantities only — fill_id={fill.fill_id} "
                f"quantity={fill.quantity}"
            )
        key = instrument_key(fill.instrument)
        try:
            self._inner.apply(key, fill.side.value, int(fill.quantity), fill.price, fill.fee)
        except ValueError as error:
            message = str(error)
            if message.startswith("negative_position:"):
                raise NegativePositionError(
                    f"{message.removeprefix('negative_position: ')} fill_id={fill.fill_id}"
                ) from error
            if message.startswith("negative_cash:"):
                raise NegativeCashError(
                    f"{message.removeprefix('negative_cash: ')} fill_id={fill.fill_id}"
                ) from error
            raise
        self._instruments.setdefault(key, fill.instrument)
        self._snapshot_cache = None

    def settle_delisting(self, fill: FillEvent) -> None:
        self._inner.settle_delisting(
            instrument_key(fill.instrument), fill.side.value, fill.price, fill.fee
        )
        self._snapshot_cache = None

    def charge(self, cost: CostAccrued) -> None:
        self._inner.charge(cost.amount)
        self._snapshot_cache = None

    def apply_corporate_action(
        self,
        action: CorporateActionEvent,
        settlement_price: float,
        settled_at: datetime | None = None,
    ) -> CorporateActionApplied | None:
        key = instrument_key(action.instrument)
        old_quantity = Decimal(self._inner.held_qty(key))
        if old_quantity == 0:
            return None
        if settlement_price <= 0:
            raise ValueError(
                f"corporate action settlement price must be > 0 — "
                f"instrument={action.instrument.symbol} ts={action.ts} price={settlement_price}"
            )
        old_average = self._inner.average_price(key)
        if old_average is None:  # held_qty != 0이면 원장이 있으므로 방어용
            raise RuntimeError(f"rust portfolio has quantity without ledger — key={key}")
        scaled = scale_quantity(old_quantity, action.ratio)
        new_quantity = scaled.quantize(Decimal(1), rounding=ROUND_DOWN)  # 숏은 0 쪽으로
        cash_paid = float(scaled - new_quantity) * settlement_price
        new_average = old_average / float(action.ratio)
        self._inner.apply_corporate_action(
            key, int(new_quantity), new_average, cash_paid, settlement_price
        )
        self._snapshot_cache = None
        return CorporateActionApplied(
            ts=settled_at if settled_at is not None else action.ts,
            instrument=action.instrument,
            action=action,
            old_quantity=old_quantity,
            new_quantity=new_quantity,
            old_average_price=old_average,
            new_average_price=new_average,
            cash_paid=cash_paid,
        )

    def mark(self, snapshot: MarketSnapshot) -> None:
        self._inner.mark([(instrument_key(bar.instrument), bar.close) for bar in snapshot.bars])
        for bar in snapshot.bars:
            self._instruments.setdefault(instrument_key(bar.instrument), bar.instrument)
        self._snapshot_cache = None

    @property
    def cash(self) -> float:
        return self._inner.cash

    def held_qty(self, instrument: InstrumentId) -> Decimal:
        return Decimal(self._inner.held_qty(instrument_key(instrument)))

    def snapshot(self, ts: datetime) -> PortfolioSnapshot:
        if self._snapshot_cache is not None and self._snapshot_cache[0] == ts:
            return self._snapshot_cache[1]
        built = self._build_snapshot(ts)
        self._snapshot_cache = (ts, built)
        return built

    def _build_snapshot(self, ts: datetime) -> PortfolioSnapshot:
        cash, rows, equity, gross_exposure = self._inner.snapshot()
        # Rust 원장이 삽입 순서를 보존하므로 행 순서가 곧 Python dict 순서다.
        positions = tuple(
            Position(
                instrument=self._instruments[key],
                quantity=Decimal(quantity),
                average_price=average_price,
                market_price=market_price,
                market_value=market_value,
                unrealized_pnl=unrealized_pnl,
            )
            for key, quantity, average_price, market_price, market_value, unrealized_pnl in rows
        )
        return PortfolioSnapshot(
            ts=ts, cash=cash, positions=positions, equity=equity, gross_exposure=gross_exposure
        )


@functools.cache
def route_error_exception() -> type[BaseException]:
    """Rust 드라이버가 라우팅 오류에 쓰는 예외 타입. `args`는 `(code, message)`다.

    확장 심볼 조회를 한 곳에 모으고 세션마다 반복되는 import를 피하려고 메모한다.
    """
    _require_core("rust_persistent")
    return cast(type[BaseException], importlib.import_module("backtest_core").RouteErrorException)


def make_persistent_runtime(
    initial_cash: float,
    *,
    allow_short: bool,
    allow_margin: bool,
    leverage: float,
) -> Any:
    _require_core("rust_persistent")
    core = importlib.import_module("backtest_core")
    return core.PersistentEngine(initial_cash, allow_short, allow_margin, leverage)


PowerState = tuple[
    float,
    float,
    dict[InstrumentId, Decimal],
    dict[InstrumentId, float],
    float,
    dict[InstrumentId, float],
]


class BuyingPowerTracker(Protocol):
    """한 세션 안에서 체결이 진행될 때의 매수 여력 = leverage × equity − 총노출."""

    @property
    def available(self) -> float: ...

    @property
    def leverage(self) -> float: ...

    @property
    def valuation(self) -> tuple[float, float]: ...

    def execution_state(self, instrument: InstrumentId) -> ExecutionState: ...

    def mark_of(self, instrument: InstrumentId) -> float | None: ...

    def quantity_of(self, instrument: InstrumentId) -> Decimal: ...

    def consume_quantity(
        self,
        instrument: InstrumentId,
        side: Side,
        quantity: Decimal,
        price: float,
        fee: float,
        tax: float = 0.0,
    ) -> None: ...

    def checkpoint(self) -> object: ...

    def restore(self, state: object) -> None: ...


class PythonBuyingPower:
    """MARGIN 없음(leverage 1.0, 롱 전용)이면 정확히 현금과 같다. 체결마다 수량 변화로
    총노출을, 수수료·재평가로 equity를 갱신한다. 가격은 세션 시작 평가가 아니라 체결가를 쓴다."""

    def __init__(
        self, snapshot: PortfolioSnapshot, leverage: float, allow_margin: bool = False
    ) -> None:
        self._leverage = leverage
        self._cash = snapshot.cash
        self._allow_margin = allow_margin
        self._values = {p.instrument: p.market_value for p in snapshot.positions}
        self._equity = snapshot.equity
        self._gross = sum(abs(p.market_value) for p in snapshot.positions)
        self._quantities = {p.instrument: p.quantity for p in snapshot.positions}
        self._marks = {p.instrument: p.market_price for p in snapshot.positions}

    @property
    def available(self) -> float:
        return self._leverage * self._equity - self._gross

    @property
    def leverage(self) -> float:
        return self._leverage

    @property
    def valuation(self) -> tuple[float, float]:
        return self._equity, self._gross

    def execution_state(self, instrument: InstrumentId) -> ExecutionState:
        keys = tuple(self._values)
        index = keys.index(instrument) if instrument in self._values else len(keys)
        return self._cash, tuple(self._values.values()), index, self._allow_margin

    def mark_of(self, instrument: InstrumentId) -> float | None:
        return self._marks.get(instrument)

    def quantity_of(self, instrument: InstrumentId) -> Decimal:
        return self._quantities.get(instrument, Decimal(0))

    def consume_quantity(
        self,
        instrument: InstrumentId,
        side: Side,
        quantity: Decimal,
        price: float,
        fee: float,
        tax: float = 0.0,
    ) -> None:
        old = self._quantities.get(instrument, Decimal(0))
        signed = quantity if side is Side.BUY else -quantity
        new = old + signed
        # 기존 노출은 세션 시작 평가가, 변화분은 체결가가 기준이다. 체결가로 재평가되면
        # 기존 보유분의 평가 손익만큼 equity도 움직인다 (equity = cash + Σ qty × mark).
        self._cash, self._equity, self._gross = project_execution(
            self.execution_state(instrument), side is Side.BUY, quantity, new, price, fee, tax
        )
        self._marks[instrument] = price
        self._quantities[instrument] = new
        if new == 0:
            self._values.pop(instrument, None)
        else:
            self._values[instrument] = float(new) * price

    def checkpoint(self) -> object:
        return (
            self._equity,
            self._gross,
            dict(self._quantities),
            dict(self._marks),
            self._cash,
            dict(self._values),
        )

    def restore(self, state: object) -> None:
        equity, gross, quantities, marks, cash, values = cast(PowerState, state)
        self._equity, self._gross = equity, gross
        self._quantities = dict(quantities)
        self._marks = dict(marks)
        self._cash = cash
        self._values = dict(values)


class RustBuyingPower:
    def __init__(
        self, snapshot: PortfolioSnapshot, leverage: float, allow_margin: bool = False
    ) -> None:
        core = importlib.import_module("backtest_core")
        self._instruments = {instrument_key(p.instrument): p.instrument for p in snapshot.positions}
        self._inner = core.BuyingPower(
            snapshot.equity,
            leverage,
            [
                (instrument_key(p.instrument), int(p.quantity), p.market_price, p.market_value)
                for p in snapshot.positions
            ],
            snapshot.cash,
            allow_margin,
        )

    @property
    def available(self) -> float:
        return self._inner.available

    @property
    def leverage(self) -> float:
        return self._inner.leverage

    @property
    def valuation(self) -> tuple[float, float]:
        return self._inner.valuation

    def execution_state(self, instrument: InstrumentId) -> ExecutionState:
        cash, values, index, allow_margin = self._inner.execution_state(instrument_key(instrument))
        return cash, tuple(values), index, allow_margin

    def mark_of(self, instrument: InstrumentId) -> float | None:
        return self._inner.mark_of(instrument_key(instrument))

    def quantity_of(self, instrument: InstrumentId) -> Decimal:
        return Decimal(self._inner.quantity_of(instrument_key(instrument)))

    def consume_quantity(
        self,
        instrument: InstrumentId,
        side: Side,
        quantity: Decimal,
        price: float,
        fee: float,
        tax: float = 0.0,
    ) -> None:
        self._instruments.setdefault(instrument_key(instrument), instrument)
        self._inner.consume(instrument_key(instrument), side.value, int(quantity), price, fee, tax)

    def checkpoint(self) -> object:
        return self._inner.checkpoint()

    def restore(self, state: object) -> None:
        self._inner.restore(state)

    @property
    def inner(self) -> object:
        """Rust `process_market`에 그대로 넘기는 내부 누산기."""
        return self._inner


class RustQuoteCore:
    def __init__(self) -> None:
        self._core = importlib.import_module("backtest_core")

    def quote_numbers(
        self,
        side: Side,
        base_price: float,
        remaining: Decimal,
        volume: int,
        participation: float | None,
        slip: float,
        limit_price: Decimal | None,
        buying_power: float,
        held: Decimal,
        fee_rate: float,
        fok: bool,
        sell_tax_rate: float = 0.0,
        leverage: float = 1.0,
        held_mark: float | None = None,
        valuation: tuple[float, float] | None = None,
        execution_state: ExecutionState | None = None,
    ) -> QuoteNumbers:
        price, quantity, applied, status = self._core.quote_numbers(
            side.value,
            base_price,
            int(remaining),
            volume,
            None if participation is None else str(participation),
            slip,
            None if limit_price is None else float(limit_price),
            buying_power,
            int(held),
            fee_rate,
            fok,
            sell_tax_rate,
            leverage,
            held_mark,
            valuation,
            execution_state,
        )
        return QuoteNumbers(price, Decimal(quantity), applied, ExecutionStatus(status))


def slippage_config(model: SlippageModel) -> tuple[str, float, float]:
    """Rust 코어가 아는 내장 슬리피지 모델만 설정 튜플로 바꾼다. 커스텀 모델은 Python 코어 전용."""
    if isinstance(model, NoSlippage):
        return ("none", 0.0, 0.0)
    if isinstance(model, FixedBpsSlippage):
        return ("fixed_bps", model.bps, 0.0)
    if isinstance(model, VolumeShareSlippage):
        return ("volume_share", model.volume_limit, model.price_impact)
    if isinstance(model, SqrtImpactSlippage):
        return ("sqrt", model.max_fraction, 0.0)
    raise CoreUnavailable(
        "rust core supports built-in slippage models only (NoSlippage, FixedBpsSlippage, "
        f"VolumeShareSlippage, SqrtImpactSlippage) — got {type(model).__name__}; "
        f'use core="python" for custom SlippageModel implementations'
    )


def make_quote_core(core: str) -> QuoteCore:
    _require_core(core)
    return RustQuoteCore() if core in RUST_CORES else PythonQuoteCore()


def make_buying_power(
    core: str, snapshot: PortfolioSnapshot, leverage: float, allow_margin: bool = False
) -> BuyingPowerTracker:
    _require_core(core)
    if core in RUST_CORES:
        return RustBuyingPower(snapshot, leverage, allow_margin)
    return PythonBuyingPower(snapshot, leverage, allow_margin)


def make_pricing(core: str) -> ExecutionPricing:
    _require_core(core)
    return RustPricing() if core in RUST_CORES else PythonPricing()


def make_portfolio(
    core: str, initial_cash: float, *, allow_short: bool = False, allow_margin: bool = False
) -> PortfolioLedger:
    _require_core(core)
    if core == "rust_legacy":
        return RustPortfolio(initial_cash, allow_short=allow_short, allow_margin=allow_margin)
    if core in PERSISTENT_RUST_CORES:
        raise CoreUnavailable(
            f"core={core!r} owns its portfolio inside PersistentEngine — "
            "use BacktestEngine(core=...) for engine runs, or core='rust_legacy' for the "
            "standalone backtest_core.Portfolio adapter"
        )
    return PythonPortfolio(initial_cash, allow_short=allow_short, allow_margin=allow_margin)
