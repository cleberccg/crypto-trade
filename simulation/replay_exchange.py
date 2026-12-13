"""Deterministic replay of simulated fills through the SAME order path used in LIVE (OrderExecutor + intent ledger).

`ReplayExchange` is an in-memory exchange: no network, no credentials, no private endpoint. It fills market orders
at a price queued by the replayer (taken from the simulation event log) and charges the model's taker fee, producing
Binance-shaped responses so that OrderExecutor, the ledger and the reconciler run unchanged. This demonstrates that
backtest accounting and the LIVE accounting path agree on cash, inventory and fees for the same fills; it does NOT
prove anything about the real exchange (queue position, latency, partial fills, rate limits).
"""
from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Mapping, Sequence

from simulation.execution_model import ExecutionModel

D = Decimal


class ReplayExchange:
    def __init__(self, *, cash: Decimal, symbol: str, model: ExecutionModel) -> None:
        self.base, self.quote = symbol.split("/")
        self.symbol = symbol
        self.model = model
        self.balances: dict[str, Decimal] = {self.quote: cash, self.base: Decimal(0)}
        self._queued_price: Decimal | None = None
        self._orders: dict[str, dict[str, Any]] = {}
        self._trade_seq = 0

    def queue_price(self, price: Decimal) -> None:
        self._queued_price = price

    def create_market_order(self, symbol: str, side: str, quantity: float, client_order_id: str | None = None) -> dict[str, Any]:
        if self._queued_price is None:
            raise RuntimeError("REPLAY_PRICE_NOT_QUEUED")
        price, qty = self._queued_price, D(str(quantity))
        self._queued_price = None
        fee_rate = self.model.taker_fee
        if self.model.fee_in_base and side.lower() == "buy":
            fee_amount, fee_asset = qty * fee_rate, self.base
        else:
            fee_amount, fee_asset = qty * price * fee_rate, self.quote
        quote_value = qty * price
        if side.lower() == "buy":
            self.balances[self.quote] -= quote_value + (fee_amount if fee_asset == self.quote else 0)
            self.balances[self.base] += qty - (fee_amount if fee_asset == self.base else 0)
        else:
            self.balances[self.base] -= qty
            self.balances[self.quote] += quote_value - fee_amount
        self._trade_seq += 1
        info = {"orderId": str(1000 + len(self._orders)), "clientOrderId": client_order_id, "status": "FILLED",
                "origQty": str(qty), "executedQty": str(qty), "cummulativeQuoteQty": str(quote_value), "side": side.upper(),
                "type": "MARKET", "fills": [{"tradeId": str(self._trade_seq), "price": str(price), "qty": str(qty),
                                             "quoteQty": str(quote_value), "commission": str(fee_amount),
                                             "commissionAsset": fee_asset}]}
        self._orders[client_order_id or "none"] = info
        return {"id": info["orderId"], "clientOrderId": client_order_id, "symbol": self.symbol, "side": side.lower(),
                "status": "closed", "info": info}

    def fetch_order_by_client_id(self, symbol: str, client_order_id: str):
        info = self._orders.get(client_order_id)
        if info is None:
            return None
        return {"id": info["orderId"], "clientOrderId": client_order_id, "symbol": self.symbol,
                "side": info["side"].lower(), "status": "closed", "info": {k: v for k, v in info.items() if k != "fills"}}

    def fetch_order_trades(self, symbol: str, exchange_order_id: str):
        info = next(o for o in self._orders.values() if o["orderId"] == exchange_order_id)
        return [{"id": f["tradeId"], "info": {"id": f["tradeId"], "qty": f["qty"], "price": f["price"],
                                              "quoteQty": f["quoteQty"], "commission": f["commission"],
                                              "commissionAsset": f["commissionAsset"]}} for f in info["fills"]]

    def fetch_open_orders(self, symbol: str | None = None):
        return []

    def fetch_balance(self):
        return {"free": {k: float(v) for k, v in self.balances.items()}}


def replay_fills_through_live_path(events: Sequence[Mapping[str, Any]], executor, exchange: ReplayExchange) -> int:
    """Send every simulated FILL through OrderExecutor (intent -> claim -> send -> evidence). Returns orders sent."""
    sent = 0
    for number, event in enumerate(e for e in events if e["kind"] == "FILL"):
        trade = SimpleNamespace(id=number + 1, strategy_name="replay", timeframe="")
        price, quantity = D(event["price"]), float(D(event["quantity"]))
        exchange.queue_price(price)
        if event["side"] == "BUY":
            executor.execute_market_buy(trade, exchange.symbol, quantity, float(price), available_quote=float(exchange.balances[exchange.quote]))
        else:
            trade = SimpleNamespace(id=1_000_000 + number, strategy_name="replay", timeframe="")
            executor.execute_market_sell(trade, exchange.symbol, quantity, float(price), available_base=float(exchange.balances[exchange.base]))
        for record in executor.intent_ledger.pending_position_application():
            executor.intent_ledger.mark_position_applied(record.id)
        sent += 1
    return sent
