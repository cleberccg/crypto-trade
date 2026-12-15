"""Offline-only fixtures: no real exchange, database, state file, or credentials."""
from dataclasses import replace
import logging
from pathlib import Path
from unittest.mock import Mock, patch

import dotenv
import pytest
import utils.logger

# config.settings normally reads .env and process variables at import time.
with patch.object(dotenv, "load_dotenv", return_value=False), patch(
    "os.getenv", side_effect=lambda key, default=None: "0" if key == "LOG_TO_FILE" else default
), patch.object(utils.logger, "get_logger", side_effect=logging.getLogger):
    from execution.live_trading_service import LivePositionState, LiveTradingService


def position(**changes):
    p = LivePositionState(trade_id=1, symbol="SOL/USDT", timeframe="1d", strategy="Sma200Atr",
                          quantity=0.051, stake_amount=5.1, entry_price=100, stop_loss=90,
                          take_profit=110, opened_at="fixture", exchange_order_id="fixture")
    return replace(p, **changes)


def setup_service(saved=None, db=None, free="0.2", used="0", price="100", filters=None):
    saved = [position()] if saved is None else saved
    db = {p.trade_id: replace(p) for p in saved} if db is None else db
    exchange = Mock()
    exchange.fetch_balance.return_value = {"SOL": {"free": free, "used": used}}
    exchange.fetch_ticker.return_value = {"last": price}
    exchange.fetch_open_orders.return_value = []
    exchange.fetch_symbol_trading_filters.return_value = filters or {
        "step_size": "0.001", "min_qty": "0.001", "min_notional": "5"}
    store = Mock()
    store.load_all.return_value = saved
    executor = Mock()
    service = LiveTradingService(Path("unused"), exchange_factory=lambda: exchange,
                                 position_store_factory=lambda _: store,
                                 order_executor_factory=executor,
                                 db_ops={"load_all_open_trade_states": lambda: db}, sleep_fn=lambda _: None)
    return service, exchange, store, executor


def preview(service, **kw):
    return service.emergency_exit(symbol="SOL/USDT", strategy_name="Sma200Atr", strategy_version="v1", **kw)


@pytest.mark.parametrize("qty,price,expected_qty,expected_notional,would_sell", [
    (0.05, "100", 0.05, 5, True),
    (0.049999, "100", 0.049, 4.9, False),
    (0.050999, "100", 0.05, 5, True),
    (0.051, "98", 0.051, 4.998, False),
    (0.0009, "10000", 0, 0, False),
])
def test_preview_rounding_and_notional(qty, price, expected_qty, expected_notional, would_sell):
    service, exchange, store, executor = setup_service(saved=[position(quantity=qty)], price=price)
    result = preview(service)
    assert result["order_quantity"] == pytest.approx(expected_qty)
    assert result["estimated_notional"] == pytest.approx(expected_notional)
    assert result["would_sell"] is would_sell
    assert result["real_order_sent"] is False and result["dry_run"] is True
    executor.assert_not_called()
    store.save_all.assert_not_called()
    exchange.disconnect.assert_called_once()


@pytest.mark.parametrize("free", ["0.050999999", "0", "NaN", "-1", None])
def test_no_balance_substitution(free):
    service, _, _, executor = setup_service(free=free)
    with pytest.raises(RuntimeError, match="balance"):
        preview(service)
    executor.assert_not_called()


@pytest.mark.parametrize("saved,db", [
    ([position()], {}),
    ([position()], {1: position(quantity=0.052)}),
    ([position()], {1: position(timeframe="4h")}),
    ([position()], {1: position(status="DUST")}),
    ([position(exit_pending=True)], {1: position()}),
    ([position(manual_close_pending="pending")], {1: position()}),
    ([position(timeframe="4h")], {1: position(timeframe="4h")}),
    ([], {1: position()}),
])
def test_mismatched_ownership_blocks(saved, db):
    service, _, store, executor = setup_service(saved=saved, db=db)
    with pytest.raises(RuntimeError):
        preview(service)
    store.save_all.assert_not_called()
    executor.assert_not_called()


def test_other_sol_ownership_requires_coverage():
    other = position(trade_id=2, strategy="Other", quantity=0.1)
    service, _, _, _ = setup_service(saved=[position(), other], free="0.1")
    with pytest.raises(RuntimeError, match="balance"):
        preview(service)


@pytest.mark.parametrize("key,value", [("step_size", "0"), ("min_qty", "NaN"), ("min_notional", "0")])
def test_invalid_filters_block(key, value):
    filters = {"step_size": "0.001", "min_qty": "0.001", "min_notional": "5"}
    filters[key] = value
    service, _, _, _ = setup_service(filters=filters)
    with pytest.raises(RuntimeError, match="filters"):
        preview(service)


def test_open_orders_and_missing_position():
    service, exchange, _, _ = setup_service()
    exchange.fetch_open_orders.return_value = [object()]
    with pytest.raises(RuntimeError, match="open orders"):
        preview(service)
    service, _, _, _ = setup_service(saved=[], db={})
    assert preview(service)["would_sell"] is False


def test_sol_real_order_gate_and_other_contexts_are_closed_before_exchange():
    service, exchange, _, executor = setup_service()
    with pytest.raises(RuntimeError, match="disabled"):
        preview(service, enable_real_orders=True)
    for symbol, name, version in [("SOL/USDT", "Other", "v1"), ("SOL/USDT", "Sma200Atr", "v2"),
                                  ("SOL/USDT", "Sma200Atr", None), ("ETH/USDT", "Sma200Atr", "v1")]:
        with pytest.raises(ValueError):
            service.emergency_exit(symbol=symbol, strategy_name=name, strategy_version=version)
    exchange.connect.assert_not_called()
    executor.assert_not_called()


def test_bnb_preview_remains_compatible():
    p = position(symbol="BNB/USDT", timeframe="4h", strategy="Sma200RegimeGated", quantity=0.01)
    service, exchange, _, executor = setup_service(saved=[p])
    exchange.fetch_balance.return_value = {"BNB": {"free": 0.015}}
    result = service.emergency_exit(symbol=p.symbol, strategy_name=p.strategy)
    assert result["bot_position_quantity"] == 0.01
    assert result["estimated_notional"] == 1.0
    assert result["would_sell"] is True and result["real_order_sent"] is False
    executor.assert_not_called()
