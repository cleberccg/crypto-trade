"""Reconciliation of durable order intents against exchange evidence (read-only toward the exchange).

The reconciler only ever LOOKS UP orders/trades. It never submits, resubmits, cancels or sells.
A missing order in a lookup is never treated as proof that the order does not exist.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Mapping, Protocol

from execution.order_intents import (
    FillObservation,
    IntentRecord,
    LedgerError,
    OrderIntentLedger,
    OrderObservation,
    OrderState,
    TERMINAL,
    UNCERTAIN,
    to_decimal,
)

_UNIFIED_STATUS = {"OPEN": "NEW", "CLOSED": "FILLED", "CANCELED": "CANCELED", "CANCELLED": "CANCELED",
                   "EXPIRED": "EXPIRED", "REJECTED": "REJECTED"}


class OrderLookupExchange(Protocol):
    """Read-only lookup contract. `fetch_order_by_client_id` returns None only for 'order not found'."""

    def fetch_order_by_client_id(self, symbol: str, client_order_id: str) -> dict[str, Any] | None: ...

    def fetch_order_trades(self, symbol: str, exchange_order_id: str) -> list[dict[str, Any]]: ...


def _dec(value: Any, default: Decimal | None = None) -> Decimal:
    if value is None or value == "":
        if default is None:
            raise LedgerError("MISSING_NUMERIC_FIELD")
        return default
    return to_decimal(value)


def _info(raw: Mapping[str, Any]) -> Mapping[str, Any]:
    info = raw.get("info")
    return info if isinstance(info, Mapping) else {}


def _fill_from_raw_trade(trade: Mapping[str, Any]) -> FillObservation | None:
    """Accepts Binance order-response fills (tradeId/qty/commission) and ccxt unified myTrades."""
    src: dict[str, Any] = {**trade, **_info(trade)}
    fill_id = src.get("tradeId") if src.get("tradeId") not in (None, "") else src.get("id")
    if fill_id in (None, ""):
        return None
    quantity = _dec(src.get("qty") if src.get("qty") is not None else src.get("amount"))
    price = _dec(src.get("price"))
    if src.get("quoteQty") is not None:
        quote_value = _dec(src["quoteQty"])
    elif src.get("cost") is not None:
        quote_value = _dec(src["cost"])
    else:
        quote_value = quantity * price
    fee_cost, fee_asset = src.get("commission"), src.get("commissionAsset")
    if fee_cost is None and isinstance(trade.get("fee"), Mapping):
        fee_cost, fee_asset = trade["fee"].get("cost"), trade["fee"].get("currency")
    return FillObservation(str(fill_id), quantity, price, quote_value,
                           None if fee_cost is None else _dec(fee_cost), str(fee_asset) if fee_asset else None)


def normalize_exchange_order(raw: Mapping[str, Any], *, trades: list[Mapping[str, Any]] | None = None,
                             symbol: str | None = None) -> OrderObservation:
    """Map a ccxt/Binance order (and optional myTrades list) to an exact OrderObservation."""
    info = _info(raw)
    status = str(info.get("status") or raw.get("status") or "").upper()
    status = _UNIFIED_STATUS.get(status, status)
    executed = _dec(info.get("executedQty") if info.get("executedQty") is not None else raw.get("filled"), Decimal(0))
    cumulative = _dec(info.get("cummulativeQuoteQty") if info.get("cummulativeQuoteQty") is not None
                      else raw.get("cost"), Decimal(0))
    original = _dec(info.get("origQty") if info.get("origQty") is not None else raw.get("amount"))
    if status == "NEW" and executed > 0:
        status = "PARTIALLY_FILLED"
    raw_fills = trades if trades is not None else (info.get("fills") if isinstance(info.get("fills"), list) else [])
    fills: list[FillObservation] = []
    ids_ok = True
    for item in raw_fills:
        fill = _fill_from_raw_trade(item) if isinstance(item, Mapping) else None
        if fill is None:
            ids_ok = False
            continue
        fills.append(fill)
    total = sum((f.quantity for f in fills), Decimal(0))
    complete = ids_ok and total == executed and (executed == 0 or bool(fills))
    side = str(raw.get("side") or info.get("side") or "").upper()
    return OrderObservation(
        client_order_id=str(info.get("clientOrderId") or raw.get("clientOrderId") or ""),
        exchange_order_id=str(info.get("orderId") or raw.get("id") or ""),
        symbol=str(symbol or raw.get("symbol") or ""), side=side, status=status,
        original_quantity=original, executed_quantity=executed, cumulative_quote=cumulative,
        fills=tuple(fills), fills_complete=complete)


@dataclass(frozen=True)
class ReconciliationPolicy:
    in_flight_grace: timedelta = timedelta(seconds=30)
    not_found_review_attempts: int = 5
    not_found_review_age: timedelta = timedelta(hours=1)


@dataclass
class ReconciliationSummary:
    results: list[IntentRecord] = field(default_factory=list)
    lookup_errors: dict[str, str] = field(default_factory=dict)

    @property
    def still_uncertain(self) -> list[IntentRecord]:
        return [r for r in self.results if r.state in UNCERTAIN or r.state in (OrderState.ACKNOWLEDGED, OrderState.PARTIALLY_FILLED)]


class OrderReconciler:
    def __init__(self, ledger: OrderIntentLedger, exchange: OrderLookupExchange, *,
                 policy: ReconciliationPolicy = ReconciliationPolicy(),
                 clock: Callable[[], datetime] | None = None) -> None:
        self._ledger = ledger
        self._exchange = exchange
        self._policy = policy
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def reconcile_intent(self, intent_id: str, errors: dict[str, str] | None = None) -> IntentRecord:
        record = self._ledger.get(intent_id)
        if record.state in TERMINAL or record.state in (OrderState.CREATED, OrderState.RESERVED,
                                                        OrderState.RECONCILIATION_REQUIRED):
            return record
        try:
            raw = self._exchange.fetch_order_by_client_id(record.symbol, record.client_order_id)
        except Exception as exc:  # network/auth failure is NOT evidence about the order
            if errors is not None:
                errors[intent_id] = type(exc).__name__
            if record.state == OrderState.SUBMITTING:
                return self._ledger.mark_unknown_if_in_flight(
                    intent_id, f"LOOKUP_FAILED:{type(exc).__name__}", grace=self._policy.in_flight_grace)
            return record
        if raw is None:
            record = self._ledger.note_not_found(intent_id)
            if record.state == OrderState.SUBMITTING:
                record = self._ledger.mark_unknown_if_in_flight(
                    intent_id, "NOT_FOUND_WHILE_SUBMITTING", grace=self._policy.in_flight_grace)
            return self._escalate_if_persistent(record)
        trades: list[Mapping[str, Any]] | None = None
        info = _info(raw)
        executed = _dec(info.get("executedQty") if info.get("executedQty") is not None else raw.get("filled"), Decimal(0))
        if executed > 0:
            try:
                trades = list(self._exchange.fetch_order_trades(
                    record.symbol, str(info.get("orderId") or raw.get("id") or "")))
            except Exception as exc:
                trades = None
                if errors is not None:
                    errors[intent_id] = "TRADES_" + type(exc).__name__
        try:
            observation = normalize_exchange_order(raw, trades=trades, symbol=record.symbol)
        except (LedgerError, InvalidOperation):
            return self._ledger.require_reconciliation(intent_id, "UNPARSEABLE_EXCHANGE_EVIDENCE")
        return self._ledger.record_observation(intent_id, observation)

    def _escalate_if_persistent(self, record: IntentRecord) -> IntentRecord:
        if record.state in TERMINAL or record.first_not_found_at is None:
            return record
        age = self._clock() - datetime.fromisoformat(record.first_not_found_at)
        if (record.not_found_count >= self._policy.not_found_review_attempts
                and age >= self._policy.not_found_review_age and record.state in (OrderState.UNKNOWN, OrderState.SUBMITTING)):
            return self._ledger.require_reconciliation(
                record.id, "NOT_FOUND_PERSISTENT_NOT_PROOF_OF_ABSENCE",
                {"count": record.not_found_count, "first": record.first_not_found_at})
        return record

    def reconcile_all(self) -> ReconciliationSummary:
        summary = ReconciliationSummary()
        for record in self._ledger.unresolved():
            summary.results.append(self.reconcile_intent(record.id, summary.lookup_errors))
        return summary


@dataclass(frozen=True)
class Finding:
    kind: str
    subject: str
    severity: str  # INFO | WARNING | CRITICAL
    detail: dict[str, str]


@dataclass(frozen=True)
class AccountAudit:
    findings: tuple[Finding, ...]

    @property
    def blocking(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "CRITICAL"]

    def kinds(self) -> set[str]:
        return {f.kind for f in self.findings}


def audit_account(ledger: OrderIntentLedger, *, wallet_totals: Mapping[str, Any], wallet_free: Mapping[str, Any],
                  owned_positions: Mapping[str, Any], prices: Mapping[str, Any], min_notional: Mapping[str, Any],
                  stale_reservation_after: timedelta = timedelta(minutes=10),
                  now: datetime | None = None) -> AccountAudit:
    """Compare exchange balances, bot-owned positions and the ledger. Pure and read-only.

    Assets are base symbols such as 'BNB'; positions/prices/min_notional are keyed by symbol 'BNB/USDT'.
    Residual inventory below minNotional is reported as DUST (preserved, never sold, never an owned-closed position).
    """
    findings: list[Finding] = []
    now = now or datetime.now(timezone.utc)
    for symbol, owned_raw in owned_positions.items():
        base = symbol.split("/")[0]
        owned = to_decimal(owned_raw)
        total = to_decimal(wallet_totals.get(base, 0))
        if total < owned:
            findings.append(Finding("MISSING_INVENTORY", symbol, "CRITICAL",
                                    {"wallet": str(total), "owned": str(owned)}))
        excess = total - owned
        if excess > 0:
            notional = excess * to_decimal(prices.get(symbol, 0))
            threshold = to_decimal(min_notional.get(symbol, 0))
            if notional >= threshold and threshold > 0:
                findings.append(Finding("ORPHAN_INVENTORY", symbol, "CRITICAL",
                                        {"excess": str(excess), "notional": str(notional), "min_notional": str(threshold)}))
            else:
                findings.append(Finding("DUST", symbol, "INFO", {"excess": str(excess), "notional": str(notional)}))
    for record in ledger.list_intents():
        if record.state in TERMINAL and record.held != 0:
            findings.append(Finding("TERMINAL_RESERVATION_NOT_RELEASED", record.id, "CRITICAL", {"held": str(record.held)}))
        if record.state == OrderState.RESERVED and now - datetime.fromisoformat(record.updated_at) > stale_reservation_after:
            findings.append(Finding("STALE_RESERVATION", record.id, "WARNING", {"held": str(record.held)}))
        if record.state in UNCERTAIN:
            findings.append(Finding("UNCERTAIN_ORDER", record.id, "CRITICAL", {"state": record.state.value}))
    for record in ledger.pending_position_application():
        if record.executed_quantity > 0:
            findings.append(Finding("FILLS_NOT_APPLIED", record.id, "CRITICAL", {"executed": str(record.executed_quantity)}))
    for asset in {r.reserve_asset for r in ledger.list_intents()}:
        held = ledger.held(asset)
        free = to_decimal(wallet_free.get(asset, 0))
        if held > free:
            findings.append(Finding("CAPITAL_OVER_RESERVED", asset, "CRITICAL", {"held": str(held), "free": str(free)}))
    for anomaly in ledger.open_anomalies():
        findings.append(Finding("OPEN_ANOMALY", str(anomaly["id"]), "CRITICAL", {"kind": str(anomaly["kind"])}))
    return AccountAudit(tuple(findings))
