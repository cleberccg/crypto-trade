"""Use the real ledger and executor with an exchange double."""
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from execution.order_executor import OrderExecutor
from execution.order_intents import EntryBlocked, OrderIntentLedger


def trade(trade_id):
    return SimpleNamespace(id=trade_id, strategy_name="Sma200Atr", timeframe="1d",
                           signal_date="2026-12-14")


def test_sol_ioc_cap_and_persistent_signal_key(tmp_path, monkeypatch):
    path = tmp_path / "pilot.sqlite3"
    exchange = Mock()
    exchange.create_ioc_limit_buy.side_effect = TimeoutError("lost response")
    ledger = OrderIntentLedger(path)
    executor = OrderExecutor(exchange, ledger)
    monkeypatch.setattr(executor, "_exact_quantity", lambda symbol, side, qty, price: Decimal(str(qty)))

    with pytest.raises(EntryBlocked, match="CAP_OR_IOC"):
        executor.execute_market_buy(trade(1), "SOL/USDT", .1, 100, available_quote=15)
    exchange.create_ioc_limit_buy.assert_not_called()

    record = executor._register_intent(
        trade=trade(1), symbol="SOL/USDT", side="BUY", price=100, quantity=.099,
        available=15, cash_floor=0)
    from execution.order_intents import ExecutionUncertain

    with pytest.raises(ExecutionUncertain):
        executor._dispatch(record, trade_id=1, symbol="SOL/USDT", side="BUY", quantity=.099, price=100)
    exchange.create_ioc_limit_buy.assert_called_once_with(
        "SOL/USDT", Decimal(".099"), Decimal("100"), client_order_id=record.client_order_id)
    exchange.create_market_order.assert_not_called()

    restarted = OrderExecutor(exchange, OrderIntentLedger(path))
    monkeypatch.setattr(restarted, "_exact_quantity", lambda symbol, side, qty, price: Decimal(str(qty)))
    with pytest.raises(EntryBlocked, match="ALREADY_REGISTERED"):
        restarted.execute_market_buy(trade(2), "SOL/USDT", .099, 100, available_quote=15)
    assert exchange.create_ioc_limit_buy.call_count == 1