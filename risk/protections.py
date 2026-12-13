"""Configurable financial protections (opt-in, pure, no I/O). Nothing here is enabled automatically in LIVE.

Entries and exits are separated on purpose: a circuit breaker blocks NEW entries but never abandons a position that
needs management (exits and the emergency stop remain allowed).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Mapping, Sequence

ZERO = Decimal(0)


@dataclass(frozen=True)
class ProtectionConfig:
    """Every limit is optional; None disables that individual protection."""

    max_asset_exposure_pct: Decimal | None = None
    max_aggregate_exposure_pct: Decimal | None = None
    max_daily_loss_pct: Decimal | None = None
    max_drawdown_pct: Decimal | None = None
    max_data_age: timedelta | None = None
    max_consecutive_execution_failures: int | None = None
    max_connectivity_failures: int | None = None
    block_on_inconsistency: bool = True
    emergency_stop_pct: Decimal | None = None    # adverse move from ENTRY, independent of the strategy signal


@dataclass(frozen=True)
class AccountSnapshot:
    total_equity: Decimal
    peak_equity: Decimal
    day_start_equity: Decimal
    asset_exposures: Mapping[str, Decimal] = field(default_factory=dict)
    data_age: timedelta | None = None
    consecutive_execution_failures: int = 0
    connectivity_failures: int = 0
    inconsistency_reasons: Sequence[str] = ()


@dataclass(frozen=True)
class ProtectionDecision:
    entries_allowed: bool
    exits_allowed: bool
    reasons: tuple[str, ...]
    latch: tuple[str, ...]        # reasons that require an operator reset (not auto-clearing)


def evaluate_protections(config: ProtectionConfig, snap: AccountSnapshot, *, symbol: str | None = None,
                         proposed_notional: Decimal = ZERO) -> ProtectionDecision:
    reasons: list[str] = []
    latch: list[str] = []
    equity = snap.total_equity
    if config.block_on_inconsistency and snap.inconsistency_reasons:
        reasons += [f"INCONSISTENCY:{r}" for r in snap.inconsistency_reasons]
        latch.append("INCONSISTENCY")
    if config.max_drawdown_pct is not None and snap.peak_equity > 0:
        drawdown = (snap.peak_equity - equity) / snap.peak_equity
        if drawdown >= config.max_drawdown_pct:
            reasons.append(f"DRAWDOWN:{drawdown:.4f}>={config.max_drawdown_pct}")
            latch.append("DRAWDOWN")
    if config.max_daily_loss_pct is not None and snap.day_start_equity > 0:
        loss = (snap.day_start_equity - equity) / snap.day_start_equity
        if loss >= config.max_daily_loss_pct:
            reasons.append(f"DAILY_LOSS:{loss:.4f}>={config.max_daily_loss_pct}")
            latch.append("DAILY_LOSS")
    if config.max_data_age is not None and (snap.data_age is None or snap.data_age > config.max_data_age):
        reasons.append("STALE_DATA")  # unknown age counts as stale: fail closed
    if (config.max_consecutive_execution_failures is not None
            and snap.consecutive_execution_failures >= config.max_consecutive_execution_failures):
        reasons.append("EXECUTION_FAILURES")
        latch.append("EXECUTION_FAILURES")
    if config.max_connectivity_failures is not None and snap.connectivity_failures >= config.max_connectivity_failures:
        reasons.append("CONNECTIVITY")
    aggregate = sum(snap.asset_exposures.values(), ZERO)
    if equity > 0:
        if config.max_aggregate_exposure_pct is not None and aggregate + proposed_notional > equity * config.max_aggregate_exposure_pct:
            reasons.append("AGGREGATE_EXPOSURE_LIMIT")
        if (config.max_asset_exposure_pct is not None and symbol is not None
                and snap.asset_exposures.get(symbol, ZERO) + proposed_notional > equity * config.max_asset_exposure_pct):
            reasons.append("ASSET_EXPOSURE_LIMIT")
    return ProtectionDecision(not reasons, True, tuple(reasons), tuple(latch))


class CircuitBreaker:
    """Latching breaker: loss/drawdown/inconsistency/execution failures stay OPEN until an operator resets.

    Connectivity and stale-data reasons are not latched: they clear as soon as a fresh evaluation is clean.
    Exits are always allowed.
    """

    def __init__(self, config: ProtectionConfig) -> None:
        self._config = config
        self._latched: dict[str, str] = {}
        self.history: list[tuple[datetime, str, str]] = []

    def evaluate(self, snap: AccountSnapshot, *, symbol: str | None = None, proposed_notional: Decimal = ZERO,
                 now: datetime | None = None) -> ProtectionDecision:
        decision = evaluate_protections(self._config, snap, symbol=symbol, proposed_notional=proposed_notional)
        stamp = now or datetime.now(timezone.utc)
        for reason in decision.latch:
            if reason not in self._latched:
                self._latched[reason] = stamp.isoformat()
                self.history.append((stamp, "TRIPPED", reason))
        if self._latched:
            reasons = tuple(decision.reasons) + tuple(f"LATCHED:{r}" for r in self._latched if f"LATCHED:{r}" not in decision.reasons)
            return ProtectionDecision(False, True, reasons, tuple(self._latched))
        return decision

    def reset(self, operator: str, reason: str) -> None:
        if not operator.strip() or not reason.strip():
            raise ValueError("OPERATOR_AND_REASON_REQUIRED")
        for key in list(self._latched):
            self.history.append((datetime.now(timezone.utc), f"RESET_BY:{operator}", f"{key}:{reason}"))
        self._latched.clear()

    @property
    def tripped(self) -> bool:
        return bool(self._latched)


def emergency_stop_triggered(entry_price: Decimal, last_price: Decimal, emergency_stop_pct: Decimal | None) -> bool:
    """Independent of the strategy: True when price fell `emergency_stop_pct` below ENTRY."""
    if emergency_stop_pct is None or entry_price <= 0 or last_price <= 0:
        return False
    return last_price <= entry_price * (1 - emergency_stop_pct)


@dataclass(frozen=True)
class ProtectiveFill:
    filled: bool
    fill_price: Decimal | None
    slippage_vs_stop: Decimal | None
    note: str


def simulate_protective_stop(kind: str, stop_price: Decimal, limit_price: Decimal | None,
                             price_path: Sequence[Decimal]) -> ProtectiveFill:
    """Simulated Spot protective SELL: `stop_market` (STOP_LOSS) or `stop_limit` (STOP_LOSS_LIMIT).

    The stop triggers when a price in the path is <= stop_price. A stop-market order then fills at the next available
    price (gap-through = slippage); a stop-limit fills only if that price is >= limit_price, otherwise it rests UNFILLED
    while price keeps falling (the failure mode of limit-based protection). Pure model: no queue, no partial fills.
    """
    triggered_at = next((index for index, price in enumerate(price_path) if price <= stop_price), None)
    if triggered_at is None:
        return ProtectiveFill(False, None, None, "NOT_TRIGGERED")
    available = price_path[triggered_at]
    if kind == "stop_market":
        return ProtectiveFill(True, available, stop_price - available, "FILLED_AT_NEXT_PRICE")
    if kind == "stop_limit":
        if limit_price is None or limit_price > stop_price:
            raise ValueError("LIMIT_MUST_NOT_EXCEED_STOP_FOR_SELL")
        for price in price_path[triggered_at:]:
            if price >= limit_price:
                return ProtectiveFill(True, max(price, limit_price) if price > limit_price else limit_price,
                                      stop_price - price, "FILLED_WITHIN_LIMIT")
        return ProtectiveFill(False, None, None, "GAPPED_BELOW_LIMIT_UNFILLED")
    raise ValueError("UNKNOWN_PROTECTIVE_KIND")
