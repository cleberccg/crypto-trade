"""Exact (Decimal) representation of Binance Spot symbol filters and market-order validation.

Pure functions, no network, no settings. Filters are a SNAPSHOT: they carry `captured_at`/`source` and are
refused when stale. Historical filters are NOT assumed to equal current ones (callers pass the snapshot that
applies to the simulated date). Applicability by order type follows the public Binance filter documentation:
MARKET orders use MARKET_LOT_SIZE (when present) in addition to LOT_SIZE, and MIN_NOTIONAL/NOTIONAL only when
`applyToMarket`/`applyMinToMarket` is true; the exchange checks notional against its own price reference
(`avgPriceMins` average), which this module can only approximate through `notional_buffer`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from typing import Any, Iterable, Mapping

ZERO = Decimal(0)


class FilterError(ValueError):
    """Filters missing/invalid: the order must be rejected (fail closed)."""


def _d(value: Any) -> Decimal:
    try:
        result = Decimal(str(value))
    except Exception as exc:  # noqa: BLE001 - normalised below
        raise FilterError(f"INVALID_FILTER_VALUE:{value!r}") from exc
    if not result.is_finite() or result < 0:
        raise FilterError(f"INVALID_FILTER_VALUE:{value!r}")
    return result


@dataclass(frozen=True)
class SymbolFilters:
    symbol: str
    base_asset: str
    quote_asset: str
    status: str
    order_types: tuple[str, ...]
    tick_size: Decimal
    min_price: Decimal
    max_price: Decimal
    lot_min_qty: Decimal
    lot_max_qty: Decimal
    lot_step: Decimal
    market_min_qty: Decimal | None
    market_max_qty: Decimal | None
    market_step: Decimal | None
    min_notional: Decimal
    min_notional_applies_to_market: bool
    max_notional: Decimal | None
    max_notional_applies_to_market: bool
    avg_price_mins: int
    base_precision: int
    quote_precision: int
    captured_at: datetime
    source: str

    @classmethod
    def from_binance_symbol(cls, info: Mapping[str, Any], *, captured_at: datetime, source: str) -> "SymbolFilters":
        by_type = {f.get("filterType"): f for f in info.get("filters", [])}
        price, lot = by_type.get("PRICE_FILTER"), by_type.get("LOT_SIZE")
        if price is None or lot is None:
            raise FilterError("MISSING_PRICE_OR_LOT_FILTER")
        market = by_type.get("MARKET_LOT_SIZE")
        notional = by_type.get("NOTIONAL")
        legacy = by_type.get("MIN_NOTIONAL")
        if notional is not None:
            min_notional = _d(notional.get("minNotional", 0))
            applies = bool(notional.get("applyMinToMarket", True))
            max_notional = _d(notional["maxNotional"]) if notional.get("maxNotional") not in (None, "") else None
            max_applies = bool(notional.get("applyMaxToMarket", False))
            avg_mins = int(notional.get("avgPriceMins", 0) or 0)
        elif legacy is not None:
            min_notional = _d(legacy.get("minNotional", 0))
            applies = bool(legacy.get("applyToMarket", True))
            max_notional, max_applies = None, False
            avg_mins = int(legacy.get("avgPriceMins", 0) or 0)
        else:
            raise FilterError("MISSING_NOTIONAL_FILTER")
        step = _d(lot["stepSize"])
        if step <= 0 or _d(lot["minQty"]) <= 0:
            raise FilterError("INVALID_LOT_SIZE")
        market_step = _d(market["stepSize"]) if market is not None else None
        return cls(
            symbol=str(info["symbol"]), base_asset=str(info["baseAsset"]), quote_asset=str(info["quoteAsset"]),
            status=str(info.get("status", "")), order_types=tuple(info.get("orderTypes", ())),
            tick_size=_d(price["tickSize"]), min_price=_d(price["minPrice"]), max_price=_d(price["maxPrice"]),
            lot_min_qty=_d(lot["minQty"]), lot_max_qty=_d(lot["maxQty"]), lot_step=step,
            market_min_qty=_d(market["minQty"]) if market is not None else None,
            market_max_qty=_d(market["maxQty"]) if market is not None else None,
            market_step=market_step, min_notional=min_notional, min_notional_applies_to_market=applies,
            max_notional=max_notional, max_notional_applies_to_market=max_applies, avg_price_mins=avg_mins,
            base_precision=int(info.get("baseAssetPrecision", 8)), quote_precision=int(info.get("quoteAssetPrecision", 8)),
            captured_at=captured_at, source=source)


def floor_to_step(value: Decimal, step: Decimal) -> Decimal:
    if step <= 0:
        return value
    return (value / step).to_integral_value(rounding=ROUND_FLOOR) * step


def ceil_to_step(value: Decimal, step: Decimal) -> Decimal:
    if step <= 0:
        return value
    return (value / step).to_integral_value(rounding=ROUND_CEILING) * step


def _steps(filters: SymbolFilters) -> list[Decimal]:
    steps = [filters.lot_step]
    if filters.market_step:
        steps.append(filters.market_step)
    return steps


def floor_market_quantity(filters: SymbolFilters, quantity: Decimal) -> Decimal:
    """Round DOWN until the quantity satisfies every step that applies to MARKET orders (never up)."""
    current = quantity
    for _ in range(8):
        rounded = current
        for step in _steps(filters):
            rounded = floor_to_step(rounded, step)
        if rounded == current:
            return current
        current = rounded
    return current


def minimum_market_quantity(filters: SymbolFilters, reference_price: Decimal, notional_buffer: Decimal) -> Decimal:
    """Smallest valid MARKET quantity (rounded UP to the steps) that also clears the notional minimum."""
    candidates = [filters.lot_min_qty]
    if filters.market_min_qty:
        candidates.append(filters.market_min_qty)
    if filters.min_notional_applies_to_market and reference_price > 0:
        candidates.append(filters.min_notional * (1 + notional_buffer) / reference_price)
    quantity = max(candidates)
    for _ in range(8):
        rounded = quantity
        for step in _steps(filters):
            rounded = ceil_to_step(rounded, step)
        if rounded == quantity:
            break
        quantity = rounded
    return quantity


def round_price(filters: SymbolFilters, price: Decimal, *, up: bool) -> Decimal:
    return ceil_to_step(price, filters.tick_size) if up else floor_to_step(price, filters.tick_size)


@dataclass(frozen=True)
class OrderCheck:
    ok: bool
    quantity: Decimal
    notional: Decimal
    reasons: tuple[str, ...]


def check_market_order(
    filters: SymbolFilters, quantity: Decimal, reference_price: Decimal, *, now: datetime | None = None,
    max_age: timedelta = timedelta(hours=24), notional_buffer: Decimal = Decimal("0.02"),
) -> OrderCheck:
    """Validate an ALREADY ROUNDED market order. Returns reasons instead of silently adjusting."""
    reasons: list[str] = []
    now = now or datetime.now(timezone.utc)
    if now - filters.captured_at > max_age or filters.captured_at > now + timedelta(minutes=5):
        reasons.append("FILTERS_STALE_OR_FUTURE")
    if filters.status != "TRADING":
        reasons.append(f"SYMBOL_NOT_TRADING:{filters.status}")
    if "MARKET" not in filters.order_types:
        reasons.append("MARKET_ORDERS_NOT_ALLOWED")
    if quantity <= 0 or reference_price <= 0:
        return OrderCheck(False, quantity, ZERO, tuple(reasons + ["NON_POSITIVE_QUANTITY_OR_PRICE"]))
    for step in _steps(filters):
        if (quantity / step) != (quantity / step).to_integral_value():
            reasons.append(f"QUANTITY_NOT_MULTIPLE_OF_STEP:{step}")
    if quantity < filters.lot_min_qty or (filters.market_min_qty and quantity < filters.market_min_qty):
        reasons.append("BELOW_MIN_QTY")
    if quantity > filters.lot_max_qty or (filters.market_max_qty and quantity > filters.market_max_qty):
        reasons.append("ABOVE_MAX_QTY")
    notional = quantity * reference_price
    if filters.min_notional_applies_to_market and notional < filters.min_notional * (1 + notional_buffer):
        reasons.append("BELOW_MIN_NOTIONAL")
    if filters.max_notional and filters.max_notional_applies_to_market and notional > filters.max_notional:
        reasons.append("ABOVE_MAX_NOTIONAL")
    return OrderCheck(not reasons, quantity, notional, tuple(reasons))


def filters_from_ccxt_market(market: Mapping[str, Any], *, captured_at: datetime) -> SymbolFilters:
    """Build exact filters from ccxt market['info'] (raw Binance symbol dictionary)."""
    info = market.get("info")
    if not isinstance(info, Mapping):
        raise FilterError("MARKET_INFO_UNAVAILABLE")
    return SymbolFilters.from_binance_symbol(info, captured_at=captured_at, source="ccxt.market.info")


def filters_from_exchange_info(payload: Mapping[str, Any], symbol: str, *, captured_at: datetime,
                               source: str = "binance.exchangeInfo") -> SymbolFilters:
    for info in payload.get("symbols", []):
        if info.get("symbol") == symbol:
            return SymbolFilters.from_binance_symbol(info, captured_at=captured_at, source=source)
    raise FilterError(f"SYMBOL_NOT_IN_EXCHANGE_INFO:{symbol}")
