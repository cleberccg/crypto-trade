"""Causal, conservative long-only spot simulation engine.

Input is a validated OHLCV frame and a TARGET WEIGHT series where target[t] was computed with information up to the
close of bar t (verified separately by simulation.causality). Orders execute at the open of bar t+latency (>=1) with
spread, slippage and taker fees; stops trigger intrabar (gap-through fills at the worse open); filters, rejections and
participation caps are applied; accounting is exact (Decimal) and conservation is asserted at every bar.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
import hashlib
import json
from typing import Any, Callable, Mapping

import numpy as np
import pandas as pd

from risk.exchange_filters import SymbolFilters, check_market_order, floor_market_quantity, floor_to_step
from simulation.accounting import Portfolio
from simulation.execution_model import ExecutionModel

ZERO = Decimal(0)
ONE = Decimal(1)
SATOSHI = Decimal("0.00000001")


class DataError(ValueError):
    pass


class SimulationCancelled(RuntimeError):
    """Cooperative cancellation of a research simulation; no external side effects."""


def validate_frame(frame: pd.DataFrame) -> None:
    """Fail closed on structurally invalid candles (no silent repair)."""
    for column in ("open", "high", "low", "close", "volume"):
        if column not in frame.columns:
            raise DataError(f"MISSING_COLUMN:{column}")
    if not isinstance(frame.index, pd.DatetimeIndex) or frame.index.tz is None:
        raise DataError("INDEX_MUST_BE_TZ_AWARE_DATETIME")
    if not frame.index.is_monotonic_increasing or frame.index.has_duplicates:
        raise DataError("INDEX_NOT_STRICTLY_INCREASING")
    ohlc = frame[["open", "high", "low", "close"]]
    if ohlc.isna().any().any() or (ohlc <= 0).any().any() or (frame["volume"] < 0).any() or frame["volume"].isna().any():
        raise DataError("NON_POSITIVE_OR_MISSING_VALUES")
    bad = (frame["high"] < frame[["open", "close", "low"]].max(axis=1)) | (frame["low"] > frame[["open", "close", "high"]].min(axis=1))
    if bad.any():
        raise DataError("OHLC_INCONSISTENT")


def frame_hash(frame: pd.DataFrame) -> str:
    digest = hashlib.sha256()
    digest.update(frame.index.as_unit("ns").asi8.tobytes())
    digest.update(np.ascontiguousarray(frame[["open", "high", "low", "close", "volume"]].to_numpy(dtype="float64")).tobytes())
    return digest.hexdigest()


@dataclass(frozen=True)
class SimulationConfig:
    initial_capital: Decimal = Decimal("1000")
    stop_pct: Decimal | None = None             # protective stop distance below average entry (independent of signals)
    max_weight: Decimal = ONE                   # cap on target weight (no leverage)
    rebalance_tolerance: Decimal = Decimal("0.05")  # ignore weight changes smaller than this fraction of equity
    reenter_after_stop: bool = False            # False: wait for the target to go flat before re-entering
    symbol: str = "BASE/USDT"


@dataclass
class SimulationResult:
    equity: pd.Series
    exposure: pd.Series
    trades: list[dict[str, Any]]
    events: list[dict[str, Any]]
    portfolio: Portfolio
    costs: dict[str, Decimal]
    config: SimulationConfig
    model: ExecutionModel
    data_hash: str
    open_cycle: dict[str, Any] | None
    run_hash: str = ""

    @property
    def final_equity(self) -> Decimal:
        return Decimal(str(self.equity.iloc[-1])) if len(self.equity) else self.portfolio.cash


@dataclass
class _Cycle:
    entry_time: Any
    entry_bar: int
    entry_cost: Decimal = ZERO
    pnl: Decimal = ZERO
    fees: Decimal = ZERO
    slippage: Decimal = ZERO
    exit_reason: str = ""


def _d(value: float) -> Decimal:
    return Decimal(repr(float(value)))


def simulate(frame: pd.DataFrame, target: pd.Series, config: SimulationConfig | None = None,
             model: ExecutionModel | None = None, filters: SymbolFilters | None = None, *,
             cancel_check: Callable[[], bool] | None = None) -> SimulationResult:
    config = config or SimulationConfig()
    model = model or ExecutionModel()
    validate_frame(frame)
    if not target.index.equals(frame.index):
        raise DataError("TARGET_INDEX_MISMATCH")
    weights = target.astype("float64").fillna(0.0).clip(0.0, float(config.max_weight)).to_numpy()
    opens, highs, lows, closes, volumes = (frame[c].to_numpy(dtype="float64") for c in ("open", "high", "low", "close", "volume"))
    n = len(frame)
    portfolio = Portfolio(config.initial_capital)
    pending: dict[int, Decimal] = {}
    equity: list[float] = []
    exposure: list[float] = []
    events: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []
    costs = {"fees_quote": ZERO, "fees_base_value": ZERO, "spread_slippage": ZERO, "gap": ZERO}
    cycle: _Cycle | None = None
    attempts = 0
    stopped_out = False
    entry_basis = ZERO

    def min_tradable(price: Decimal) -> Decimal:
        return filters.lot_min_qty if filters is not None else ZERO

    def emit(bar: int, kind: str, **detail: Any) -> None:
        events.append({"bar": bar, "time": frame.index[bar].isoformat(), "kind": kind, **{k: str(v) for k, v in detail.items()}})

    def sellable(quantity: Decimal) -> Decimal:
        return floor_market_quantity(filters, quantity) if filters is not None else floor_to_step(quantity, SATOSHI)

    def close_cycle_if_flat(bar: int, price: Decimal) -> None:
        nonlocal cycle
        if cycle is None:
            return
        if portfolio.base <= 0 or (filters is not None and portfolio.base < filters.lot_min_qty):
            cycle_return = cycle.pnl / cycle.entry_cost if cycle.entry_cost > 0 else ZERO
            trades.append({
                "entry_time": cycle.entry_time.isoformat(), "exit_time": frame.index[bar].isoformat(),
                "entry_bar": cycle.entry_bar, "exit_bar": bar, "bars_held": bar - cycle.entry_bar,
                "pnl": float(cycle.pnl), "return": float(cycle_return), "entry_cost": float(cycle.entry_cost),
                "fees": float(cycle.fees), "slippage": float(cycle.slippage), "exit_reason": cycle.exit_reason or "target",
                "dust_left": str(portfolio.base)})
            cycle = None

    def execute_buy(bar: int, need_value: Decimal, reference: Decimal) -> None:
        nonlocal cycle, attempts, entry_basis
        attempts += 1
        if model.rejected(attempts):
            emit(bar, "REJECTED_BY_EXCHANGE", side="BUY", attempt=attempts)
            return
        price = model.buy_price(reference)
        fee_rate = model.taker_fee
        affordable = portfolio.cash / (price * (1 + (ZERO if model.fee_in_base else fee_rate)))
        quantity = min(need_value / price, affordable)
        cap = model.participation_cap(_d(volumes[bar]))
        if cap is not None and quantity > cap:
            quantity = cap
            emit(bar, "PARTIAL_FILL_PARTICIPATION_CAP", side="BUY", cap=cap)
        quantity = floor_market_quantity(filters, quantity) if filters is not None else floor_to_step(quantity, SATOSHI)
        if quantity <= 0:
            emit(bar, "NO_QUANTITY_AFTER_ROUNDING", side="BUY")
            return
        if filters is not None:
            check = check_market_order(filters, quantity, price, now=filters.captured_at, notional_buffer=ZERO)
            if not check.ok:
                emit(bar, "REJECTED_FILTERS", side="BUY", reasons=",".join(check.reasons))
                return
        fee_quote = ZERO if model.fee_in_base else quantity * price * fee_rate
        fee_base = quantity * fee_rate if model.fee_in_base else ZERO
        if quantity * price + fee_quote > portfolio.cash:
            emit(bar, "REJECTED_INSUFFICIENT_CASH", side="BUY")
            return
        portfolio.buy(quantity, price, fee_quote=fee_quote, fee_base=fee_base)
        slip = quantity * (price - reference)
        costs["fees_quote"] += fee_quote
        costs["fees_base_value"] += fee_base * price
        costs["spread_slippage"] += slip
        if cycle is None:
            cycle = _Cycle(frame.index[bar], bar)
        cycle.entry_cost += quantity * price + fee_quote
        cycle.fees += fee_quote + fee_base * price
        cycle.slippage += slip
        entry_basis = portfolio.cost_basis / portfolio.base if portfolio.base > 0 else ZERO
        emit(bar, "FILL", side="BUY", quantity=quantity, price=price)

    def execute_sell(bar: int, quantity: Decimal, reference: Decimal, *, reason: str, stop: bool = False) -> None:
        nonlocal attempts
        if stop:
            price = model.stop_fill_price(reference, _d(opens[bar]))
            costs["gap"] += max(ZERO, quantity * (reference - min(reference, _d(opens[bar]))))
        else:
            attempts += 1
            if model.rejected(attempts):
                emit(bar, "REJECTED_BY_EXCHANGE", side="SELL", attempt=attempts)
                return
            price = model.sell_price(reference)
        cap = model.participation_cap(_d(volumes[bar]))
        if cap is not None and not stop and quantity > cap:
            quantity = cap
            emit(bar, "PARTIAL_FILL_PARTICIPATION_CAP", side="SELL", cap=cap)
        quantity = sellable(min(quantity, portfolio.base))
        if quantity <= 0:
            return
        if filters is not None:
            check = check_market_order(filters, quantity, price, now=filters.captured_at, notional_buffer=ZERO)
            if not check.ok:
                emit(bar, "REJECTED_FILTERS", side="SELL", reasons=",".join(check.reasons))
                return
        fee = quantity * price * model.taker_fee
        realized = portfolio.sell(quantity, price, fee_quote=fee)
        slip = quantity * (reference - price) if not stop else quantity * (min(reference, _d(opens[bar])) - price)
        costs["fees_quote"] += fee
        costs["spread_slippage"] += max(ZERO, slip)
        if cycle is not None:
            cycle.pnl += realized
            cycle.fees += fee
            cycle.slippage += max(ZERO, slip)
            cycle.exit_reason = reason
        emit(bar, "FILL", side="SELL", quantity=quantity, price=price, reason=reason)
        close_cycle_if_flat(bar, price)

    for t in range(n):
        if cancel_check is not None and t % 128 == 0 and cancel_check():
            raise SimulationCancelled('Research simulation cancelled')
        o, h, low_price, c = _d(opens[t]), _d(highs[t]), _d(lows[t]), _d(closes[t])
        # (a) execute decisions taken `latency_bars` ago, at THIS bar's open
        if t in pending:
            weight = pending.pop(t)
            equity_open = portfolio.equity(o)
            desired_value = equity_open * weight
            current_value = portfolio.base * o
            if weight == 0:
                if portfolio.base > 0:
                    execute_sell(t, portfolio.base, o, reason="target_flat")
            elif desired_value > current_value:
                need = desired_value - current_value
                if portfolio.base == 0 or need >= config.rebalance_tolerance * equity_open:
                    execute_buy(t, need, o)
            elif current_value - desired_value >= config.rebalance_tolerance * equity_open and portfolio.base > 0:
                execute_sell(t, (current_value - desired_value) / o, o, reason="target_reduce")
        # (b) protective stop, evaluated after any fill at the open (adverse ordering assumed)
        if config.stop_pct is not None and portfolio.base > 0 and (filters is None or portfolio.base >= filters.lot_min_qty):
            stop_price = entry_basis * (1 - config.stop_pct)
            if low_price <= stop_price:
                execute_sell(t, portfolio.base, stop_price, reason="stop", stop=True)
                stopped_out = True
        portfolio.check_conservation(c)
        equity.append(float(portfolio.equity(c)))
        exposure.append(float((portfolio.base * c) / portfolio.equity(c)) if portfolio.equity(c) > 0 else 0.0)
        # (c) decision at the CLOSE of bar t; executes at the open of bar t+latency
        decided = _d(weights[t])
        if decided == 0:
            stopped_out = False
        elif stopped_out and not config.reenter_after_stop:
            decided = ZERO
        if t + model.latency_bars < n:
            pending[t + model.latency_bars] = decided

    open_cycle = None
    if cycle is not None:
        open_cycle = {"entry_time": cycle.entry_time.isoformat(), "unrealized": float(portfolio.unrealized(_d(closes[-1]))),
                      "pnl_realized_so_far": float(cycle.pnl)}
    result = SimulationResult(
        equity=pd.Series(equity, index=frame.index, name="equity"), exposure=pd.Series(exposure, index=frame.index, name="exposure"),
        trades=trades, events=events, portfolio=portfolio, costs=costs, config=config, model=model,
        data_hash=frame_hash(frame), open_cycle=open_cycle)
    result.run_hash = _run_hash(result)
    return result


def _run_hash(result: SimulationResult) -> str:
    payload = {
        "config": {k: str(v) for k, v in result.config.__dict__.items()}, "model": result.model.canonical(),
        "data": result.data_hash, "trades": result.trades, "events": len(result.events),
        "final_equity": f"{result.equity.iloc[-1]:.10f}" if len(result.equity) else "0",
        "cash": str(result.portfolio.cash), "base": str(result.portfolio.base),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
