"""Simulated Binance Spot used ONLY by recovery tests. No network, no credentials, no real exchange semantics.

Behaviours that are SIMULATED (not verified against the real exchange): duplicate client-id rejection,
visibility delay of lookups, commission assets, partial fills with EXPIRED market orders.
"""
from __future__ import annotations

from decimal import Decimal
import threading
from typing import Any, Callable

import ccxt

D = Decimal


class Clock:
    """Deterministic UTC clock controlled by the test."""

    def __init__(self) -> None:
        from datetime import datetime, timezone
        self.now = datetime(2026, 12, 13, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, **kwargs) -> None:
        from datetime import timedelta
        self.now += timedelta(**kwargs)


class SimulatedBinance:
    RATE = D("0.001")
    BNB_PRICE = D("300")

    def __init__(self, *, usdt: str = "1000", balances: dict[str, str] | None = None, price: str = "100",
                 fee_mode: str = "USDT") -> None:
        self.balances: dict[str, Decimal] = {"USDT": D(usdt), **{k: D(v) for k, v in (balances or {}).items()}}
        self.price = D(price)
        self.fee_mode = fee_mode  # USDT | BASE | BNB
        self.orders: dict[str, dict[str, Any]] = {}
        self.create_calls: list[dict[str, Any]] = []
        self.lookup_calls = 0
        self.script: list[str] = []  # per create call: ok | timeout_before | timeout_after | reject | partial_expire
        self.hide_lookups = 0
        self.lookup_failures = 0
        self.inside_create: Callable[[], None] | None = None
        self.after_execute: Callable[[], None] | None = None
        self._trade_seq = 0
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ order execution
    def _execute(self, symbol: str, side: str, qty: Decimal, cid: str, fraction: Decimal) -> dict[str, Any]:
        base, quote = symbol.split("/")
        executed = (qty * fraction).quantize(D("0.00000001"))
        pieces = [executed] if executed <= 0 else [(executed / 2).quantize(D("0.00000001")), None]
        if executed > 0:
            pieces[1] = executed - pieces[0]
        fills = []
        for piece in pieces:
            if not piece:
                continue
            self._trade_seq += 1
            quote_value = piece * self.price
            if self.fee_mode == "USDT":
                fee, asset = quote_value * self.RATE, quote
            elif self.fee_mode == "BASE":
                fee, asset = piece * self.RATE, base
            else:
                fee, asset = quote_value * self.RATE / self.BNB_PRICE, "BNB"
            fills.append({"tradeId": str(self._trade_seq), "price": str(self.price), "qty": str(piece),
                          "quoteQty": str(quote_value), "commission": str(fee), "commissionAsset": asset})
        cumulative = sum((D(f["quoteQty"]) for f in fills), D(0))
        for fill in fills:
            fee, asset = D(fill["commission"]), fill["commissionAsset"]
            piece, quote_value = D(fill["qty"]), D(fill["quoteQty"])
            if side == "BUY":
                self.balances[quote] = self.balances.get(quote, D(0)) - quote_value
                self.balances[base] = self.balances.get(base, D(0)) + piece
            else:
                self.balances[base] = self.balances.get(base, D(0)) - piece
                self.balances[quote] = self.balances.get(quote, D(0)) + quote_value
            self.balances[asset] = self.balances.get(asset, D(0)) - fee
        status = "FILLED" if fraction == 1 else "EXPIRED"
        order = {"orderId": str(1000 + len(self.orders)), "clientOrderId": cid, "symbol": symbol.replace("/", ""),
                 "status": status, "origQty": str(qty), "executedQty": str(executed),
                 "cummulativeQuoteQty": str(cumulative), "side": side, "type": "MARKET", "fills": fills,
                 "_symbol": symbol}
        self.orders[cid] = order
        return order

    @staticmethod
    def _ccxt(order: dict[str, Any], *, with_fills: bool) -> dict[str, Any]:
        info = {k: v for k, v in order.items() if k != "_symbol" and (with_fills or k != "fills")}
        status = {"FILLED": "closed", "EXPIRED": "expired"}.get(order["status"], "open")
        return {"id": order["orderId"], "clientOrderId": order["clientOrderId"], "symbol": order["_symbol"],
                "side": order["side"].lower(), "status": status, "info": info}

    def create_market_order(self, symbol: str, side: str, quantity: float, client_order_id: str | None = None):
        with self._lock:
            self.create_calls.append({"symbol": symbol, "side": side, "quantity": quantity, "cid": client_order_id})
            mode = self.script.pop(0) if self.script else "ok"
        if self.inside_create is not None:
            self.inside_create()
        if mode == "timeout_before":
            raise ccxt.RequestTimeout("binance POST timed out")
        if mode == "reject":
            raise ccxt.InvalidOrder('binance {"code":-1013,"msg":"Filter failure: NOTIONAL"}')
        if mode == "unavailable":
            raise ccxt.ExchangeNotAvailable('binance {"code":-1007,"msg":"Timeout waiting for response from backend server"}')
        if client_order_id in self.orders:
            raise ccxt.InvalidOrder('binance {"code":-2010,"msg":"Duplicate order sent."}')
        order = self._execute(symbol, side.upper(), D(str(quantity)), client_order_id or "none",
                              D("0.4") if mode == "partial_expire" else D(1))
        if self.after_execute is not None:
            self.after_execute()
        if mode == "timeout_after":
            raise ccxt.RequestTimeout("binance POST timed out after the order was accepted")
        return self._ccxt(order, with_fills=True)

    # ------------------------------------------------------------------ read-only lookups
    def fetch_order_by_client_id(self, symbol: str, client_order_id: str):
        self.lookup_calls += 1
        if self.lookup_failures > 0:
            self.lookup_failures -= 1
            raise ccxt.NetworkError("lookup unavailable")
        order = self.orders.get(client_order_id)
        if order is None or self.lookup_calls <= self.hide_lookups:
            return None
        return self._ccxt(order, with_fills=False)

    def fetch_order_trades(self, symbol: str, exchange_order_id: str):
        order = next(o for o in self.orders.values() if o["orderId"] == exchange_order_id)
        return [{"id": f["tradeId"], "order": exchange_order_id,
                 "info": {"id": f["tradeId"], "qty": f["qty"], "price": f["price"], "quoteQty": f["quoteQty"],
                          "commission": f["commission"], "commissionAsset": f["commissionAsset"]}}
                for f in order["fills"]]

    def fetch_open_orders(self, symbol: str | None = None):
        return []

    def fetch_symbol_trading_filters(self, symbol: str):
        return {"min_notional": 5.0, "min_qty": 0.001, "step_size": 0.001}

    def fetch_ticker(self, symbol: str):
        return {"last": float(self.price), "high": float(self.price)}

    def fetch_trading_fee(self, symbol: str):
        return {"taker": float(self.RATE), "maker": float(self.RATE)}

    def fetch_balance(self):
        return {"free": {k: float(v) for k, v in self.balances.items()}}

    def fetch_exact_symbol_filters(self, symbol: str):
        from datetime import datetime, timezone
        from risk.exchange_filters import SymbolFilters
        info = {"symbol": symbol.replace("/", ""), "status": "TRADING", "baseAsset": symbol.split("/")[0],
                "quoteAsset": "USDT", "orderTypes": ["MARKET", "LIMIT"], "filters": [
                    {"filterType": "PRICE_FILTER", "minPrice": "0.01", "maxPrice": "100000", "tickSize": "0.01"},
                    {"filterType": "LOT_SIZE", "minQty": "0.001", "maxQty": "9000", "stepSize": "0.001"},
                    {"filterType": "NOTIONAL", "minNotional": "5", "applyMinToMarket": True, "maxNotional": "9000000",
                     "applyMaxToMarket": False, "avgPriceMins": 5}]}
        return SymbolFilters.from_binance_symbol(info, captured_at=datetime.now(timezone.utc), source="sim")
