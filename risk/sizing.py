"""Exact position sizing with explicit capital separation. Quantity is NEVER raised to meet a minimum.

Separated quantities (all in quote currency unless stated): total capital, available capital, reserved capital,
current exposure, monetary risk budget, stop distance, final quantity (base) and expected costs. After rounding to
exchange steps the risk is RECOMPUTED from the final quantity; an operation that cannot satisfy the approved
limits together with the exchange minimums is rejected with explicit reasons.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Mapping

from risk.exchange_filters import (
    OrderCheck,
    SymbolFilters,
    check_market_order,
    floor_market_quantity,
    minimum_market_quantity,
)

ZERO = Decimal(0)


@dataclass(frozen=True)
class SizingPolicy:
    risk_per_trade_pct: Decimal            # fraction of TOTAL capital risked per trade (e.g. 0.01)
    max_stake_pct: Decimal                 # max notional per trade as fraction of total capital
    taker_fee_rate: Decimal = Decimal("0.001")   # per side
    slippage_rate: Decimal = Decimal("0.001")    # adverse, per side
    cash_reserve: Decimal = ZERO           # free quote that must remain after the order
    max_asset_exposure_pct: Decimal | None = None
    max_aggregate_exposure_pct: Decimal | None = None
    notional_buffer: Decimal = Decimal("0.02")


@dataclass(frozen=True)
class SizingRequest:
    symbol: str
    entry_price: Decimal
    stop_price: Decimal
    total_capital: Decimal
    available_capital: Decimal
    reserved_capital: Decimal
    filters: SymbolFilters
    now: datetime
    asset_exposure: Decimal = ZERO
    aggregate_exposure: Decimal = ZERO
    score_factor: Decimal = Decimal(1)     # 0 < factor <= 1; can only REDUCE size


@dataclass(frozen=True)
class SizingDecision:
    approved: bool
    reasons: tuple[str, ...]
    quantity: Decimal
    notional: Decimal
    risk_budget: Decimal
    stop_distance: Decimal
    raw_quantity: Decimal
    expected_entry_fee: Decimal
    expected_exit_fee: Decimal
    slippage_allowance: Decimal
    risk_amount_final: Decimal
    risk_pct_final: Decimal
    limits: Mapping[str, Decimal] = field(default_factory=dict)
    check: OrderCheck | None = None


def _reject(reasons: list[str], **kw) -> SizingDecision:
    base = dict(quantity=ZERO, notional=ZERO, risk_budget=ZERO, stop_distance=ZERO, raw_quantity=ZERO,
                expected_entry_fee=ZERO, expected_exit_fee=ZERO, slippage_allowance=ZERO, risk_amount_final=ZERO,
                risk_pct_final=ZERO)
    base.update(kw)
    return SizingDecision(False, tuple(reasons), **base)


def _final_risk(qty: Decimal, entry: Decimal, stop: Decimal, policy: SizingPolicy) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    entry_fee = qty * entry * policy.taker_fee_rate
    exit_fee = qty * stop * policy.taker_fee_rate
    slippage = qty * (entry + stop) * policy.slippage_rate
    return qty * (entry - stop) + entry_fee + exit_fee + slippage, entry_fee, exit_fee, slippage


def size_long_position(policy: SizingPolicy, request: SizingRequest) -> SizingDecision:
    entry, stop = request.entry_price, request.stop_price
    if not (Decimal(0) < request.score_factor <= 1):
        return _reject(["INVALID_SCORE_FACTOR"])
    if entry <= 0 or stop <= 0 or stop >= entry:
        return _reject(["INVALID_ENTRY_OR_STOP"])
    if request.total_capital <= 0:
        return _reject(["NON_POSITIVE_CAPITAL"])
    stop_distance = entry - stop
    risk_budget = request.total_capital * policy.risk_per_trade_pct
    per_unit = stop_distance + entry * policy.taker_fee_rate + stop * policy.taker_fee_rate \
        + (entry + stop) * policy.slippage_rate
    raw_quantity = risk_budget / per_unit * request.score_factor
    free_after_reserve = request.available_capital - request.reserved_capital - policy.cash_reserve
    unit_cash = entry * (1 + policy.slippage_rate) * (1 + policy.taker_fee_rate)
    caps: dict[str, Decimal] = {
        "risk": raw_quantity,
        "stake": request.total_capital * policy.max_stake_pct / (entry * (1 + policy.slippage_rate)),
        "cash": max(ZERO, free_after_reserve) / unit_cash,
    }
    if policy.max_asset_exposure_pct is not None:
        room = request.total_capital * policy.max_asset_exposure_pct - request.asset_exposure
        caps["asset_exposure"] = max(ZERO, room) / (entry * (1 + policy.slippage_rate))
    if policy.max_aggregate_exposure_pct is not None:
        room = request.total_capital * policy.max_aggregate_exposure_pct - request.aggregate_exposure
        caps["aggregate_exposure"] = max(ZERO, room) / (entry * (1 + policy.slippage_rate))
    binding = min(caps, key=lambda key: caps[key])
    quantity = floor_market_quantity(request.filters, caps[binding])
    common = dict(risk_budget=risk_budget, stop_distance=stop_distance, raw_quantity=raw_quantity, limits=caps)
    if quantity <= 0:
        return _reject([f"QUANTITY_ZERO_UNDER_LIMIT:{binding}"], **common)
    check = check_market_order(request.filters, quantity, entry, now=request.now, notional_buffer=policy.notional_buffer)
    if not check.ok:
        minimum = minimum_market_quantity(request.filters, entry, policy.notional_buffer)
        reasons = [f"EXCHANGE_CHECK:{reason}" for reason in check.reasons]
        if any(r in check.reasons for r in ("BELOW_MIN_QTY", "BELOW_MIN_NOTIONAL")):
            reasons.append(f"BELOW_EXCHANGE_MINIMUM_UNDER_{binding.upper()}_LIMIT(min_qty={minimum})")
        return _reject(reasons, check=check, **common)
    risk_final, entry_fee, exit_fee, slippage = _final_risk(quantity, entry, stop, policy)
    cash_needed = quantity * unit_cash
    reasons: list[str] = []
    if risk_final > risk_budget:
        reasons.append("RISK_EXCEEDS_BUDGET_AFTER_ROUNDING")
    if cash_needed > max(ZERO, free_after_reserve):
        reasons.append("CASH_EXCEEDS_AVAILABLE_AFTER_ROUNDING")
    if reasons:
        return _reject(reasons, check=check, **common)
    return SizingDecision(True, (), quantity, check.notional, risk_budget, stop_distance, raw_quantity, entry_fee,
                          exit_fee, slippage, risk_final, risk_final / request.total_capital, caps, check)


@dataclass(frozen=True)
class MinimumCapital:
    capital: Decimal
    binding: str
    components: Mapping[str, Decimal]


def minimum_operational_capital(policy: SizingPolicy, filters: SymbolFilters, entry: Decimal, stop: Decimal) -> MinimumCapital:
    """Smallest total capital (all of it free, no other exposure) that lets the smallest valid order pass every limit.

    This is a TECHNICAL minimum for the sizing limits; it is not evidence that trading such a capital is profitable.
    """
    quantity = minimum_market_quantity(filters, entry, policy.notional_buffer)
    risk, _, _, _ = _final_risk(quantity, entry, stop, policy)
    unit_cash = entry * (1 + policy.slippage_rate) * (1 + policy.taker_fee_rate)
    parts = {
        "risk": risk / policy.risk_per_trade_pct,
        "stake": quantity * entry * (1 + policy.slippage_rate) / policy.max_stake_pct,
        "cash": quantity * unit_cash + policy.cash_reserve,
    }
    if policy.max_asset_exposure_pct is not None:
        parts["asset_exposure"] = quantity * entry * (1 + policy.slippage_rate) / policy.max_asset_exposure_pct
    if policy.max_aggregate_exposure_pct is not None:
        parts["aggregate_exposure"] = quantity * entry * (1 + policy.slippage_rate) / policy.max_aggregate_exposure_pct
    binding = max(parts, key=lambda key: parts[key])
    return MinimumCapital(parts[binding], binding, parts)
