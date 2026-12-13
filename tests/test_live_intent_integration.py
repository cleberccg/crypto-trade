"""LiveTradingService + OrderExecutor reais contra uma Binance SIMULADA: timeout nunca cancela nem reenvia."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import execution.order_executor as executor_module
from execution.live_trading_service import LivePositionState, LiveTradingConfig, LiveTradingService
from execution.order_executor import OrderExecutor
from execution.order_intents import OrderIntentLedger, OrderState
from strategies.base_strategy import SignalType, StrategySignal
from tests.order_sim import Clock, D, SimulatedBinance

S = OrderState
SYMBOL = "ETH/USDT"


class _Session:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def add(self, _item) -> None:
        pass


class _MiniRiskService:
    """Minimal LiveRiskService: fixed quantity, real OrderExecutor (the component under test)."""

    def __init__(self, executor: OrderExecutor) -> None:
        self._order_executor = executor

    def execute_market_buy_with_risk(self, trade, symbol, entry_price, stop_loss, take_profit, **_kw):
        order = self._order_executor.execute_market_buy(trade, symbol, 1.0, entry_price, available_quote=1000.0)
        return SimpleNamespace(order=order, risk_params=SimpleNamespace(stake_amount=100.0), portfolio_value=1000.0)


class _Risk:
    def evaluate_trade(self, **_kwargs):
        return SimpleNamespace(stake_amount=100.0)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setattr(executor_module, "get_session", lambda: _Session())
    clock = Clock()
    sim = SimulatedBinance(balances={"ETH": "0"})
    ledger = OrderIntentLedger(tmp_path / "ledger.sqlite3", clock=clock)
    executor = OrderExecutor(sim, ledger)
    calls = {"create": 0, "cancel": [], "update": [], "exit": []}
    states: dict[int, LivePositionState] = {}

    def create_trade(**_kw):
        calls["create"] += 1
        return 40 + calls["create"]

    def update_after_buy(**kw):
        calls["update"].append(kw)
        states[kw["trade_id"]] = LivePositionState(
            trade_id=kw["trade_id"], symbol=SYMBOL, timeframe="4h", strategy="Sma200RegimeGated",
            quantity=kw["fill_qty"], stake_amount=kw["stake_amount"], entry_price=kw["fill_price"], stop_loss=50.0,
            take_profit=500.0, opened_at=datetime.now(timezone.utc).isoformat(), exchange_order_id="",
            original_quantity=kw["fill_qty"], entry_fee_usdt=kw["entry_fee_usdt"],
            fee_accounting_complete=kw["fee_accounting_complete"])

    db = {"create_trade": create_trade, "update_after_buy": update_after_buy,
          "cancel_trade": lambda **kw: calls["cancel"].append(kw["trade_id"]),
          "load_trade_state": lambda trade_id: states.get(trade_id),
          "record_live_exit": lambda **kw: calls["exit"].append(kw), "close_trade": lambda **kw: None,
          "is_trade_open": lambda **kw: True, "load_all_open_trade_states": lambda: dict(states),
          "mark_dust": lambda **kw: None}
    service = LiveTradingService(base_dir=Path("."), db_ops=db, sleep_fn=lambda _s: None)
    service._intent_ledger = ledger
    return SimpleNamespace(clock=clock, sim=sim, ledger=ledger, executor=executor, service=service, calls=calls,
                           lrs=_MiniRiskService(executor), states=states)


CFG = LiveTradingConfig(symbol=SYMBOL, timeframe="4h", strategy_name="Sma200RegimeGated", strategy_version="v1")


def open_position(lab):
    signal = StrategySignal(SignalType.BUY, 100.0, datetime.now(timezone.utc), score=1, stop_loss=50.0, take_profit=500.0)
    return lab.service._try_open_position(CFG, signal, lab.lrs, _Risk(), lab.sim, 1000.0)


def buy_intent(lab, trade_id):
    return lab.ledger.find(decision_key=f"trade:{trade_id}:BUY")


def test_successful_entry_marks_intent_applied_and_unblocks(lab):
    position = open_position(lab)
    assert position is not None and position.quantity == pytest.approx(1.0)
    record = buy_intent(lab, 41)
    assert record.state == S.FILLED and record.position_applied_at is not None
    assert lab.ledger.entry_block_reason(SYMBOL) is None and lab.calls["cancel"] == []


def test_timeout_on_entry_does_not_cancel_trade_and_blocks_next_entry(lab):
    lab.sim.script = ["timeout_after"]
    assert open_position(lab) is None
    assert lab.calls["cancel"] == []  # timeout is NOT cancellation: the order exists on the exchange
    assert buy_intent(lab, 41).state == S.UNKNOWN
    assert open_position(lab) is None  # blocked by the ledger before creating another trade
    assert lab.calls["create"] == 1 and len(lab.sim.create_calls) == 1


def test_lost_entry_is_recovered_into_a_position_exactly_once(lab):
    lab.sim.script = ["timeout_after"]
    open_position(lab)
    open_positions: dict = {}
    assert lab.service._resolve_order_intents(lab.sim, open_positions) is True
    assert buy_intent(lab, 41).state == S.FILLED and buy_intent(lab, 41).position_applied_at is not None
    position = open_positions[(SYMBOL, "Sma200RegimeGated", "4h")]
    assert position.trade_id == 41 and position.quantity == pytest.approx(1.0)
    assert len(lab.calls["update"]) == 1
    assert lab.calls["update"][0]["entry_fee_usdt"] == pytest.approx(0.1)
    assert lab.calls["update"][0]["fee_accounting_complete"] is True
    assert lab.service._resolve_order_intents(lab.sim, open_positions) is False  # no double application
    assert len(lab.calls["update"]) == 1 and len(lab.sim.create_calls) == 1


def test_unknown_entry_trade_with_zero_quantity_does_not_break_restart_recovery(lab):
    lab.sim.script = ["timeout_after"]
    open_position(lab)
    zero_state = LivePositionState(trade_id=41, symbol=SYMBOL, timeframe="4h", strategy="Sma200RegimeGated",
                                   quantity=0.0, stake_amount=0.0, entry_price=100.0, stop_loss=50.0,
                                   take_profit=500.0, opened_at="2026-12-13T12:00:00+00:00", exchange_order_id="")
    lab.states[41] = zero_state
    assert lab.service._pending_entry_trade_ids() == {41}
    restored = lab.service._reconcile_on_startup(
        cfg=CFG, exchange=lab.sim, store=SimpleNamespace(load_all=lambda: []), target_contexts={(SYMBOL, "Sma200RegimeGated", "4h")})
    assert restored == {}


def test_definitive_rejection_cancels_the_trade_and_releases_ledger(lab):
    lab.sim.script = ["reject"]
    assert open_position(lab) is None
    assert lab.calls["cancel"] == [41]
    record = buy_intent(lab, 41)
    assert record.state == S.REJECTED and record.position_applied_at is not None and record.held == 0
    assert open_position(lab) is not None  # capital released, next signal may trade


def test_local_rejection_by_insufficient_unreserved_capital_never_reaches_exchange(lab):
    signal = StrategySignal(SignalType.BUY, 100.0, datetime.now(timezone.utc), score=1, stop_loss=50.0, take_profit=500.0)

    class Tight(_MiniRiskService):
        def execute_market_buy_with_risk(self, trade, symbol, entry_price, stop_loss, take_profit, **_kw):
            order = self._order_executor.execute_market_buy(trade, symbol, 1.0, entry_price, available_quote=100.0)
            return SimpleNamespace(order=order, risk_params=SimpleNamespace(stake_amount=100.0), portfolio_value=100.0)

    assert lab.service._try_open_position(CFG, signal, Tight(lab.executor), _Risk(), lab.sim, 1000.0) is None
    assert lab.sim.create_calls == [] and lab.calls["cancel"] == [41]


# ------------------------------------------------------------------ exits
def owned_position(lab):
    position = open_position(lab)
    lab.service._active_positions = {position.context_key: position}
    return position


def test_timeout_on_exit_keeps_position_pending_and_never_resends(lab):
    position = owned_position(lab)
    lab.sim.script = ["timeout_after"]
    assert lab.service._try_close_position(position, 100.0, "strategy_exit", lab.executor) is False
    assert position.exit_pending is True and position.quantity == pytest.approx(1.0)
    assert lab.service._try_close_position(position, 100.0, "strategy_exit", lab.executor) is False
    assert len([c for c in lab.sim.create_calls if c["side"] == "sell"]) == 1
    assert lab.calls["exit"] == []


def test_lost_exit_is_applied_from_ledger_and_position_is_closed_once(lab):
    position = owned_position(lab)
    lab.sim.script = ["timeout_after"]
    lab.service._try_close_position(position, 100.0, "strategy_exit", lab.executor)
    open_positions = {position.context_key: position}
    assert lab.service._resolve_order_intents(lab.sim, open_positions) is True
    assert open_positions == {}  # fully closed using only the bot-owned quantity
    assert len(lab.calls["exit"]) == 1 and lab.calls["exit"][0]["fully_closed"] is True
    assert position.exit_pending is False and position.quantity == 0
    sell = lab.ledger.find(decision_key="trade:41:SELL:0")
    assert sell.state == S.FILLED and sell.position_applied_at is not None
    assert lab.service._resolve_order_intents(lab.sim, open_positions) is False
    assert len(lab.calls["exit"]) == 1


def test_exit_blocked_by_ledger_sends_nothing_and_keeps_position(lab):
    position = owned_position(lab)
    lab.sim.script = ["timeout_after"]
    lab.service._try_close_position(position, 100.0, "strategy_exit", lab.executor)
    position.exit_pending = False  # even if local flag were lost, the durable ledger still blocks
    assert lab.service._try_close_position(position, 100.0, "strategy_exit", lab.executor) is False
    assert len([c for c in lab.sim.create_calls if c["side"] == "sell"]) == 1
    assert position.exit_pending is False and position.quantity == pytest.approx(1.0)
