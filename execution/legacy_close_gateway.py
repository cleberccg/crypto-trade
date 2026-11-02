"""Adapter over the SAME armed BinanceClient owned by the LIVE loop.

No credentials, connect(), retries of writes, schema setup or standalone runner.
"""
from decimal import Decimal
import time

from execution.legacy_close import Blocked, dec


class BinanceLegacyCloseGateway:
    TERMINAL = {"FILLED", "CANCELED", "EXPIRED", "EXPIRED_IN_MATCH", "REJECTED"}

    def __init__(self, exchange):
        self.exchange = exchange
        self.client = exchange._client

    def _fills(self, symbol, order_id):
        rows = self.client.private_get_mytrades({"symbol": symbol.replace("/", ""), "orderId": order_id, "limit": 1000})
        if len(rows) >= 1000:
            raise Blocked("FILL_PAGINATION_REQUIRES_REVIEW")
        result = []
        for row in rows:
            f = dict(row)
            fee = dec(f["commission"])
            f.update(fee_usdt=None, fee_source="MISSING", conversion_price=None)
            if f["commissionAsset"] == "USDT" or fee == 0:
                f.update(fee_usdt=str(fee), fee_source="REPORTED_QUOTE", conversion_price="1")
            elif f["commissionAsset"] == "BNB":
                # Preserve the actual asset/quantity. Conversion is explicitly
                # marked as a minute-close valuation, not an exchange USDT fee.
                try:
                    minute = int(f["time"]) // 60000 * 60000
                    bars = self.client.public_get_klines({"symbol": "BNBUSDT", "interval": "1m", "startTime": minute, "limit": 1})
                    if len(bars) != 1 or int(bars[0][0]) != minute or int(bars[0][6]) >= int(time.time()*1000):
                        raise Blocked("FEE_CONVERSION_CANDLE_NOT_CLOSED")
                    price = dec(bars[0][4])
                    f.update(fee_usdt=str(fee*price), fee_source="REPORTED_BNB_1M_CLOSE_ESTIMATE", conversion_price=str(price))
                except Exception:
                    pass  # Quantity still reconciles; net PnL stays unknown.
            result.append(f)
        return result

    def preflight(self, symbol, entry_order_id):
        market = self.client.public_get_exchangeinfo({"symbol": symbol.replace("/", "")})["symbols"][0]
        if market["status"] != "TRADING":
            raise Blocked("SYMBOL_NOT_TRADING")
        filters = {f["filterType"]: f for f in market["filters"]}
        lot, price = filters["LOT_SIZE"], filters["PRICE_FILTER"]
        notional = filters.get("NOTIONAL", filters.get("MIN_NOTIONAL"))
        if not notional:
            raise Blocked("NOTIONAL_FILTER_MISSING")
        known = {"LOT_SIZE", "PRICE_FILTER", "NOTIONAL", "MIN_NOTIONAL", "PERCENT_PRICE_BY_SIDE", "PERCENT_PRICE", "MARKET_LOT_SIZE", "ICEBERG_PARTS", "TRAILING_DELTA", "MAX_NUM_ORDERS", "MAX_NUM_ORDER_LISTS", "MAX_NUM_ALGO_ORDERS", "MAX_NUM_ORDER_AMENDS"}
        if set(filters) - known:
            raise Blocked("UNSUPPORTED_NEW_FILTER")
        account = self.client.private_get_account()
        balances = {b["asset"]: b for b in account["balances"]}
        history = self.client.private_get_allorders({"symbol": symbol.replace("/", ""), "orderId": entry_order_id, "limit": 1000})
        if len(history) != 1 or str(history[0]["orderId"]) != entry_order_id or history[0]["status"] != "FILLED" or history[0]["side"] != "BUY":
            raise Blocked("ADDITIONAL_OR_INCOMPLETE_EXCHANGE_HISTORY")
        fees = self.client.private_get_account_commission({"symbol": symbol.replace("/", "")})
        rate = sum((dec(fees[k]["taker"]) + dec(fees[k]["seller"]) for k in ("standardCommission", "specialCommission", "taxCommission")), Decimal(0))
        if rate < 0 or rate >= 1:
            raise Blocked("INVALID_FEE_RATE")
        bnb = self.client.public_get_ticker_bookticker({"symbol": "BNBUSDT"})
        avg = self.client.public_get_avgprice({"symbol": symbol.replace("/", "")})
        for kind in ("PERCENT_PRICE_BY_SIDE", "PERCENT_PRICE"):
            if kind in filters and int(filters[kind]["avgPriceMins"]) != int(avg["mins"]):
                raise Blocked("FILTER_AVERAGE_WINDOW_MISMATCH")
        return {"entry_fills": self._fills(symbol, entry_order_id), "entry_executed": history[0]["executedQty"],
                "base_free": balances.get(symbol.split("/")[0], {}).get("free", "0"),
                "bnb_free": balances.get("BNB", {}).get("free", "0"),
                "open_orders": self.client.private_get_openorders(),
                "fee_rate_ceiling": str(rate), "bnb_price_floor": str(dec(bnb["bidPrice"])*dec("0.95")),
                "filters": {"step": lot["stepSize"], "tick": price["tickSize"], "min_qty": lot["minQty"],
                            "max_qty": lot["maxQty"], "min_price": price["minPrice"], "max_price": price["maxPrice"],
                            "min_notional": notional["minNotional"], "max_notional": notional.get("maxNotional", "1E30")},
                "raw_filters": filters, "avg": avg["price"], "commission_evidence": fees}

    def validate_limit(self, snapshot, quantity, price):
        f = snapshot["filters"]
        if not dec(f["min_qty"]) <= quantity <= dec(f["max_qty"]):
            raise Blocked("LOT_SIZE")
        if not dec(f["min_price"]) <= price <= dec(f["max_price"]):
            raise Blocked("PRICE_FILTER")
        if not dec(f["min_notional"]) <= quantity*price <= dec(f["max_notional"]):
            raise Blocked("NOTIONAL")
        for kind in ("PERCENT_PRICE_BY_SIDE", "PERCENT_PRICE"):
            rule = snapshot["raw_filters"].get(kind)
            if rule:
                lo, hi = ("askMultiplierDown", "askMultiplierUp") if kind.endswith("BY_SIDE") else ("multiplierDown", "multiplierUp")
                if not dec(snapshot["avg"])*dec(rule[lo]) <= price <= dec(snapshot["avg"])*dec(rule[hi]):
                    raise Blocked(kind)

    def submit_limit(self, symbol, quantity, price, client_id):
        # IOC bounds exposure to drifting fees on a standing order. No fallback
        # to MARKET/GTC, no automatic resubmission after a partial execution.
        self.exchange._guard_live_trading()
        # Use the Spot endpoint explicitly and preserve decimal strings. The
        # CCXT-only retry option is consumed before signing, never sent to Binance.
        return self.client.private_post_order({"symbol": symbol.replace("/", ""),
            "type": "LIMIT", "side": "SELL", "quantity": str(quantity), "price": str(price),
            "newClientOrderId": client_id, "timeInForce": "IOC", "maxRetriesOnFailure": 0})

    def confirm(self, symbol, client_id):
        order = self.client.private_get_order({"symbol": symbol.replace("/", ""), "origClientOrderId": client_id})
        return order, self._fills(symbol, str(order["orderId"]))

    def cancel(self, symbol, order_id):
        self.exchange._guard_live_trading()
        # One call. A timeout is recovered by GET, not a retry decorator.
        return self.client.private_delete_order({"symbol": symbol.replace("/", ""),
            "orderId": order_id, "maxRetriesOnFailure": 0})
