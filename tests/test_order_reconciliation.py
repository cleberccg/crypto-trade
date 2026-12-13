"""Cenarios de falha e recuperacao: executor + ledger + reconciliador contra uma Binance SIMULADA.

Garantias aqui demonstradas valem para o simulador; semantica real da exchange (janela de idempotencia do
client id, visibilidade de consultas) nao e comprovada por estes testes.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
import sqlite3
from types import SimpleNamespace
import threading

import ccxt
import pytest

import execution.order_executor as executor_module
from exchange.base_exchange import OrderNotSentError
from execution.order_executor import OrderExecutor, is_definitive_rejection
from execution.order_intents import (
    EntryBlocked,
    ExecutionUncertain,
    IntentRequest,
    LedgerError,
    OrderIntentLedger,
    OrderState,
)
from execution.order_reconciler import OrderReconciler, audit_account, normalize_exchange_order
from tests.order_sim import Clock, D, SimulatedBinance

S = OrderState


class _Session:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def add(self, _item) -> None:
        pass


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(executor_module, "get_session", lambda: _Session())
    clock = Clock()
    sim = SimulatedBinance(balances={"BNB": "0"})
    ledger = OrderIntentLedger(tmp_path / "ledger.sqlite3", clock=clock)
    executor = OrderExecutor(sim, ledger)
    reconciler = OrderReconciler(ledger, sim, clock=clock)
    return SimpleNamespace(clock=clock, sim=sim, ledger=ledger, executor=executor, reconciler=reconciler,
                           path=tmp_path / "ledger.sqlite3")


def trade(trade_id=1):
    return SimpleNamespace(id=trade_id, strategy_name="Sma200RegimeGated", timeframe="4h")


def buy(env, trade_id=1, qty=1.0, symbol="BNB/USDT"):
    return env.executor.execute_market_buy(trade(trade_id), symbol, qty, 100.0, available_quote=1000.0)


def sell(env, trade_id=1, qty=1.0, symbol="BNB/USDT"):
    return env.executor.execute_market_sell(trade(trade_id), symbol, qty, 100.0, available_base=qty)


def intent(env, trade_id=1, side="BUY", n=0):
    key = f"trade:{trade_id}:BUY" if side == "BUY" else f"trade:{trade_id}:SELL:{n}"
    return env.ledger.find(decision_key=key)


def assert_conserved(env, symbol="BNB/USDT", opening_usdt=D(1000)):
    """Simulated wallet movement must equal what the ledger derived from fills and fees."""
    inventory = env.ledger.ledger_inventory(symbol)
    base = symbol.split("/")[0]
    assert env.sim.balances["USDT"] == opening_usdt + inventory["quote"]
    assert env.sim.balances[base] == inventory["base"]
    env.ledger.check_invariants()


# ------------------------------------------------------------------ happy path
def test_buy_and_sell_conserve_cash_inventory_and_fees(env):
    result = buy(env)
    assert result.filled_quantity == 1.0 and result.intent_id and result.client_order_id.startswith("ctb-")
    ledger_buy = intent(env)
    assert ledger_buy.state == S.FILLED and ledger_buy.held == 0 and ledger_buy.fees == {"USDT": D("0.1")}
    env.ledger.mark_position_applied(ledger_buy.id)
    sold = sell(env)
    assert sold.filled_quantity == 1.0
    ledger_sell = intent(env, side="SELL")
    env.ledger.mark_position_applied(ledger_sell.id)
    assert env.sim.create_calls[0]["cid"] == ledger_buy.client_order_id
    assert env.ledger.ledger_inventory("BNB/USDT") == {"base": D(0), "quote": D("-0.2")}
    assert_conserved(env)


@pytest.mark.parametrize("fee_mode,symbol", [("USDT", "BNB/USDT"), ("BASE", "BNB/USDT"), ("BNB", "ETH/USDT")])
def test_fees_in_each_asset_are_conserved(env, fee_mode, symbol):
    env.sim.fee_mode = fee_mode
    env.sim.balances["BNB"] = D(10)
    buy(env, symbol=symbol)
    record = env.ledger.find(decision_key="trade:1:BUY")
    base = symbol.split("/")[0]
    assert env.sim.balances["USDT"] == 1000 + record.quote_delta
    opening_base = D(10) if base == "BNB" else D(0)
    assert env.sim.balances[base] == opening_base + record.base_delta
    if fee_mode == "BNB":
        assert abs(env.sim.balances["BNB"] - (D(10) - record.fees["BNB"])) < D("1e-20")
    env.ledger.check_invariants()


# ------------------------------------------------------------------ accepted order with lost response
def test_accepted_order_with_lost_response_is_recovered_without_resend(env):
    env.sim.script = ["timeout_after"]
    with pytest.raises(ExecutionUncertain):
        buy(env)
    assert len(env.sim.create_calls) == 1
    record = intent(env)
    assert record.state == S.UNKNOWN and record.held == record.reserved
    with pytest.raises(ExecutionUncertain):  # same decision, uncertain outcome: never resend
        buy(env)
    with pytest.raises(EntryBlocked):
        buy(env, trade_id=2)
    assert len(env.sim.create_calls) == 1

    summary = env.reconciler.reconcile_all()
    assert not summary.lookup_errors
    done = env.ledger.get(record.id)
    assert done.state == S.FILLED and done.held == 0 and done.executed_quantity == 1
    assert done.fees == {"USDT": D("0.1")} and done.accounting_complete
    assert len(env.sim.create_calls) == 1
    assert_conserved(env)
    env.reconciler.reconcile_all()  # idempotent
    assert env.ledger.get(record.id).fees == {"USDT": D("0.1")}


def test_lost_sell_response_is_recovered_as_fill(env):
    buy(env)
    env.ledger.mark_position_applied(intent(env).id)
    env.sim.script = ["timeout_after"]
    with pytest.raises(ExecutionUncertain):
        sell(env)
    assert intent(env, side="SELL").state == S.UNKNOWN
    with pytest.raises(EntryBlocked, match="UNCERTAIN_ORDER"):  # exit blocked: never a second SELL
        sell(env)
    assert len([c for c in env.sim.create_calls if c["side"] == "sell"]) == 1
    env.reconciler.reconcile_all()
    assert intent(env, side="SELL").state == S.FILLED
    assert_conserved(env)


def test_order_not_yet_visible_stays_unknown_then_resolves(env):
    env.sim.script = ["timeout_after"]
    env.sim.hide_lookups = 2
    with pytest.raises(ExecutionUncertain):
        buy(env)
    for _ in range(2):
        env.reconciler.reconcile_all()
        current = intent(env)
        assert current.state == S.UNKNOWN and current.held == current.reserved
    assert current.not_found_count == 2
    env.reconciler.reconcile_all()
    assert intent(env).state == S.FILLED
    assert_conserved(env)


# ------------------------------------------------------------------ absence is never proof
def test_timeout_before_execution_is_never_released_automatically(env):
    env.sim.script = ["timeout_before"]
    with pytest.raises(ExecutionUncertain):
        buy(env)
    record = intent(env)
    env.reconciler.reconcile_all()
    env.clock.advance(hours=2)
    for _ in range(4):
        env.reconciler.reconcile_all()
    blocked = env.ledger.get(record.id)
    assert blocked.state == S.RECONCILIATION_REQUIRED and blocked.held == blocked.reserved
    assert len(env.sim.create_calls) == 1
    with pytest.raises(EntryBlocked):
        buy(env, trade_id=2)
    evidence = {"checked_order_by_client_id": True, "checked_open_orders": True, "checked_trade_history": True,
                "checked_balance_delta": True}
    env.ledger.resolve_reconciliation(record.id, operator="op", no_execution_evidence=evidence)
    assert env.ledger.get(record.id).state == S.REJECTED and env.ledger.held("USDT") == 0
    assert buy(env, trade_id=2).filled_quantity == 1.0


def test_prolonged_lookup_outage_changes_nothing_then_recovers(env):
    env.sim.script = ["timeout_after"]
    with pytest.raises(ExecutionUncertain):
        buy(env)
    env.sim.lookup_failures = 3
    for _ in range(3):
        summary = env.reconciler.reconcile_all()
        assert summary.lookup_errors and intent(env).state == S.UNKNOWN
    env.reconciler.reconcile_all()
    assert intent(env).state == S.FILLED


# ------------------------------------------------------------------ rejection, partial fills
def test_definitive_rejection_releases_capital_and_does_not_resend(env):
    env.sim.script = ["reject"]
    with pytest.raises(ccxt.InvalidOrder):
        buy(env)
    record = intent(env)
    assert record.state == S.REJECTED and record.held == 0 and len(env.sim.create_calls) == 1
    assert buy(env, trade_id=2).filled_quantity == 1.0


def test_ambiguous_exchange_error_is_unknown_not_rejected(env):
    env.sim.script = ["unavailable"]
    with pytest.raises(ExecutionUncertain):
        buy(env)
    assert intent(env).state == S.UNKNOWN


def test_partial_fill_then_expiry_keeps_executed_inventory_and_blocks_until_applied(env):
    env.sim.script = ["partial_expire"]
    result = buy(env)
    assert result.filled_quantity == pytest.approx(0.4)
    record = intent(env)
    assert record.state == S.CANCELED and record.executed_quantity == D("0.4") and record.held == 0
    assert_conserved(env)
    with pytest.raises(EntryBlocked, match="FILLS_NOT_APPLIED"):
        buy(env, trade_id=2)
    env.ledger.mark_position_applied(record.id)
    assert buy(env, trade_id=2).filled_quantity == 1.0


def test_partial_fill_recovered_by_reconciler_after_lost_response(env):
    env.sim.script = ["partial_expire"]
    env.sim.after_execute = lambda: (_ for _ in ()).throw(ccxt.RequestTimeout("lost"))
    with pytest.raises(ExecutionUncertain):
        buy(env)
    env.sim.after_execute = None
    env.reconciler.reconcile_all()
    record = intent(env)
    assert record.state == S.CANCELED and record.executed_quantity == D("0.4")
    assert_conserved(env)


# ------------------------------------------------------------------ restart, races, duplicates
def test_restart_with_unknown_order_blocks_and_never_resends(env):
    env.sim.script = ["timeout_after"]
    with pytest.raises(ExecutionUncertain):
        buy(env)
    restarted_ledger = OrderIntentLedger(env.path, clock=env.clock)
    restarted = OrderExecutor(env.sim, restarted_ledger)
    assert [r.state for r in restarted_ledger.unresolved()] == [S.UNKNOWN]
    with pytest.raises(ExecutionUncertain):
        restarted.execute_market_buy(trade(1), "BNB/USDT", 1.0, 100.0, available_quote=1000.0)
    with pytest.raises(EntryBlocked):
        restarted.execute_market_buy(trade(2), "BNB/USDT", 1.0, 100.0, available_quote=1000.0)
    assert len(env.sim.create_calls) == 1
    OrderReconciler(restarted_ledger, env.sim, clock=env.clock).reconcile_all()
    assert restarted_ledger.find(decision_key="trade:1:BUY").state == S.FILLED


def test_reconciliation_during_dispatch_does_not_mark_unknown_or_double_count(env):
    seen = {}

    def during_send():
        env.reconciler.reconcile_all()  # order not yet executed: lookup finds nothing
        seen["state"] = intent(env).state

    env.sim.inside_create = during_send
    buy(env)
    assert seen["state"] == S.SUBMITTING
    assert intent(env).state == S.FILLED and intent(env).not_found_count == 1
    assert_conserved(env)


def test_reconciliation_between_execution_and_recording_counts_fills_once(env):
    env.sim.after_execute = lambda: env.reconciler.reconcile_all()  # reconciler wins the race
    buy(env)
    record = intent(env)
    assert record.state == S.FILLED and record.fees == {"USDT": D("0.1")}
    with sqlite3.connect(env.path) as c:
        assert c.execute("SELECT COUNT(*) FROM fills").fetchone()[0] == 2
    assert_conserved(env)


def test_parallel_reconcilers_apply_evidence_once(env):
    env.sim.script = ["timeout_after"]
    with pytest.raises(ExecutionUncertain):
        buy(env)
    errors = []

    def worker():
        try:
            env.reconciler.reconcile_all()
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    record = intent(env)
    assert record.state == S.FILLED and record.fees == {"USDT": D("0.1")} and record.quote_delta == D("-100.1")
    assert_conserved(env)


def test_ledger_survives_orders_table_failure_without_losing_ownership(env, monkeypatch):
    class Broken:
        def __enter__(self):
            raise RuntimeError("database unavailable")

        def __exit__(self, *_a):
            return False

    monkeypatch.setattr(executor_module, "get_session", lambda: Broken())
    result = buy(env)  # order exists on the exchange: must not look like a failed order
    assert result.filled_quantity == 1.0 and intent(env).state == S.FILLED
    assert any(a["kind"] == "ORDERS_TABLE_WRITE_FAILED" for a in env.ledger.open_anomalies())
    with pytest.raises(EntryBlocked):
        buy(env, trade_id=2)


def test_evidence_conflict_in_send_response_is_uncertain_not_success(env):
    original = env.sim.create_market_order

    def forged(*args, **kwargs):
        order = original(*args, **kwargs)
        order["clientOrderId"] = "forged-client-id"
        order["info"]["clientOrderId"] = "forged-client-id"
        return order

    env.sim.create_market_order = forged
    with pytest.raises(ExecutionUncertain, match="EVIDENCE_CONFLICT"):
        buy(env)
    assert intent(env).state == S.RECONCILIATION_REQUIRED


def test_no_order_without_durable_intent(env, monkeypatch):
    def refuse(*_a, **_k):
        raise LedgerError("DISK_FULL")

    monkeypatch.setattr(env.ledger, "create_intent", refuse)
    with pytest.raises(LedgerError):
        buy(env)
    assert env.sim.create_calls == []


def test_local_rejection_never_reaches_exchange(env):
    with pytest.raises(EntryBlocked, match="LOCAL_REJECTION"):
        env.executor.execute_market_buy(trade(1), "BNB/USDT", 1.0, 100.0, available_quote=100.0)
    assert env.sim.create_calls == []


# ------------------------------------------------------------------ classification and normalization
def test_definitive_rejection_classification():
    assert is_definitive_rejection(ccxt.InvalidOrder("binance -1013 Filter failure: LOT_SIZE"))
    assert is_definitive_rejection(ccxt.InsufficientFunds("binance -2010 insufficient balance"))
    assert is_definitive_rejection(OrderNotSentError("Live order rejected: real orders are not armed."))
    assert not is_definitive_rejection(ccxt.InvalidOrder("binance -1007 Timeout waiting; execution status unknown"))
    for exc in (ccxt.RequestTimeout("x"), ccxt.ExchangeNotAvailable("x"), ccxt.RateLimitExceeded("x"),
                ccxt.DDoSProtection("x"), RuntimeError("x"), ValueError("x"), KeyError("x")):
        assert not is_definitive_rejection(exc)


def test_normalize_binance_full_response_and_unified_trades():
    raw = {"id": "1", "clientOrderId": "c", "symbol": "BNB/USDT", "side": "buy", "status": "closed",
           "info": {"orderId": "1", "clientOrderId": "c", "status": "FILLED", "origQty": "1", "executedQty": "1",
                    "cummulativeQuoteQty": "100", "fills": [
                        {"price": "100", "qty": "0.4", "commission": "0.04", "commissionAsset": "USDT", "tradeId": 11},
                        {"price": "100", "qty": "0.6", "commission": "0.06", "commissionAsset": "USDT", "tradeId": 12}]}}
    observation = normalize_exchange_order(raw)
    assert observation.fills_complete and [f.fill_id for f in observation.fills] == ["11", "12"]
    assert observation.cumulative_quote == 100 and observation.status == "FILLED"
    without_ids = {**raw, "info": {**raw["info"], "fills": [{"price": "100", "qty": "1"}]}}
    assert not normalize_exchange_order(without_ids).fills_complete
    partial_open = {"id": "2", "clientOrderId": "c", "symbol": "BNB/USDT", "side": "buy", "status": "open", "filled": "0.3",
                    "amount": "1", "cost": "30"}
    assert normalize_exchange_order(partial_open).status == "PARTIALLY_FILLED"
    with pytest.raises(LedgerError):
        normalize_exchange_order({"id": "3", "status": "closed"})


# ------------------------------------------------------------------ account audit (orphans, dust, reservations)
def _owned(env):
    buy(env)
    env.ledger.mark_position_applied(intent(env).id)


def _audit(env, **overrides):
    values = dict(wallet_totals={"BNB": 1}, wallet_free={"USDT": 900, "BNB": 1}, owned_positions={"BNB/USDT": 1},
                  prices={"BNB/USDT": 100}, min_notional={"BNB/USDT": 5}, now=env.clock())
    values.update(overrides)
    return audit_account(env.ledger, **values)


def test_audit_clean_account_has_no_blocking_findings(env):
    _owned(env)
    assert not _audit(env).blocking


def test_audit_detects_orphan_inventory_but_tolerates_dust(env):
    _owned(env)
    assert "ORPHAN_INVENTORY" in _audit(env, wallet_totals={"BNB": "1.5"}).kinds()
    dust = _audit(env, wallet_totals={"BNB": "1.00003"})
    assert "DUST" in dust.kinds() and not dust.blocking  # preserved, not sold, not blocking


def test_audit_detects_missing_inventory_over_reservation_and_unapplied_fills(env):
    buy(env)  # fills not applied to a position yet
    kinds = _audit(env, wallet_totals={"BNB": "0.5"}, wallet_free={"USDT": 10, "BNB": 0.5}).kinds()
    assert {"MISSING_INVENTORY", "FILLS_NOT_APPLIED"} <= kinds
    env.sim.script = ["timeout_after"]
    env.ledger.mark_position_applied(intent(env).id)
    with pytest.raises(ExecutionUncertain):
        buy(env, trade_id=2)
    audit = _audit(env, wallet_free={"USDT": 50, "BNB": 1})
    assert {"UNCERTAIN_ORDER", "CAPITAL_OVER_RESERVED"} <= audit.kinds()
    assert audit.blocking


def test_stale_reservation_is_reported(env):
    env.ledger.create_intent(
        IntentRequest(symbol="BNB/USDT", side="BUY", quantity=D(1), reference_price=D(100), strategy="S",
                      decision_key="manual"),
        available=1000)
    env.clock.advance(minutes=30)
    assert "STALE_RESERVATION" in _audit(env, owned_positions={}, wallet_totals={}).kinds()


# ------------------------------------------------------------------ exact quantity (Etapa 3 filters x Etapa 2 ledger)
def test_quantity_is_floored_to_exchange_steps_before_the_intent_is_persisted(env):
    result = env.executor.execute_market_buy(trade(1), "BNB/USDT", 0.0123456, 500.0, available_quote=1000.0)
    record = intent(env)
    assert record.quantity == D("0.012") and env.sim.create_calls[0]["quantity"] == 0.012
    assert result.filled_quantity == pytest.approx(0.012) and record.state == S.FILLED
    assert_conserved(env)


def test_order_failing_exchange_filters_is_blocked_before_any_intent_or_send(env):
    with pytest.raises(EntryBlocked, match="EXCHANGE_FILTERS"):
        env.executor.execute_market_buy(trade(1), "BNB/USDT", 0.0004, 500.0, available_quote=1000.0)
    with pytest.raises(EntryBlocked, match="BELOW_MIN_NOTIONAL"):
        env.executor.execute_market_buy(trade(1), "BNB/USDT", 0.01, 100.0, available_quote=1000.0)
    assert env.ledger.list_intents() == [] and env.sim.create_calls == []
