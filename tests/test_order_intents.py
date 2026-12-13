"""Testes do ledger duravel de intencoes (maquina de estados, reservas, idempotencia, concorrencia)."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
import sqlite3
import threading

import pytest

from execution.order_intents import (
    EntryBlocked,
    FillObservation,
    IntentRequest,
    LedgerError,
    OrderIntentLedger,
    OrderObservation,
    OrderState,
    TERMINAL,
    TRANSITIONS,
)
from tests.order_sim import Clock, D

S = OrderState


def make_ledger(tmp_path, clock=None, fault=None):
    return OrderIntentLedger(tmp_path / "ledger.sqlite3", clock=clock or Clock(), fault=fault)


def req(symbol="BNB/USDT", side="BUY", qty="1", price="100", key="k1", **kwargs):
    return IntentRequest(symbol=symbol, side=side, quantity=D(qty), reference_price=D(price), strategy="S",
                         decision_key=key, context={"trade_id": 7}, **kwargs)


def observation(rec, *, status="FILLED", fraction=D(1), price=D("100"), fee_asset="USDT", fee_rate=D("0.001"),
                order_id="9001", complete=True, ids=("t1", "t2")):
    executed = rec.quantity * fraction
    halves = [executed / 2, executed - executed / 2] if executed else []
    fills = []
    for fill_id, piece in zip(ids, halves):
        quote = piece * price
        fee = quote * fee_rate if fee_asset == rec.quote_asset else (piece * fee_rate if fee_asset == rec.base_asset
                                                                    else quote * fee_rate / D(300))
        fills.append(FillObservation(fill_id, piece, price, quote, fee, fee_asset))
    return OrderObservation(rec.client_order_id, order_id, rec.symbol, rec.side, status, rec.quantity, executed,
                            sum((f.quote for f in fills), D(0)), tuple(fills), complete)


def reserved_intent(ledger, key="k1", available="1000", **kwargs):
    return ledger.create_intent(req(key=key, **kwargs), available=available)


def dispatched(ledger, **kwargs):
    rec = reserved_intent(ledger, **kwargs)
    return ledger.claim_dispatch(rec.id)


# ------------------------------------------------------------------ creation, reservation, idempotency
def test_intent_is_persisted_and_reserved_before_any_dispatch(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = reserved_intent(ledger)
    assert rec.state == S.RESERVED and rec.attempts == 0
    assert rec.reserved == D("100") * D("1.01") * D("1.002") == rec.held
    assert rec.reserve_asset == "USDT" and 1 <= len(rec.client_order_id) <= 36
    assert [h["to_state"] for h in ledger.history(rec.id)] == ["CREATED", "RESERVED"]
    assert OrderIntentLedger(ledger.path).get(rec.id).state == S.RESERVED  # survives restart
    ledger.check_invariants()


def test_same_decision_key_is_deduplicated_without_second_reservation(tmp_path):
    ledger = make_ledger(tmp_path)
    first = reserved_intent(ledger)
    again = reserved_intent(ledger)
    assert again.id == first.id and ledger.held("USDT") == first.reserved
    with pytest.raises(LedgerError, match="DECISION_KEY_PAYLOAD_CONFLICT"):
        ledger.create_intent(req(qty="2"), available="1000")


def test_insufficient_unreserved_funds_rejects_locally_and_holds_nothing(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = ledger.create_intent(req(), available="100")
    assert rec.state == S.REJECTED and rec.reason == "INSUFFICIENT_UNRESERVED_FUNDS" and rec.held == 0
    assert ledger.held("USDT") == 0


def test_reservations_cannot_exceed_available_capital_across_symbols(tmp_path):
    ledger = make_ledger(tmp_path)
    first = ledger.create_intent(req("AAA/USDT", qty="0.6", key="a"), available="100")
    second = ledger.create_intent(req("BBB/USDT", qty="0.6", key="b"), available="100")
    assert first.state == S.RESERVED and second.state == S.REJECTED
    assert ledger.held("USDT") == first.reserved


def test_cash_floor_is_respected(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = ledger.create_intent(req(cash_floor=D("5")), available="105")
    assert rec.state == S.REJECTED


def test_client_order_id_is_unique_and_binance_compatible(tmp_path):
    ledger = make_ledger(tmp_path)
    ids = {reserved_intent(ledger, symbol=f"A{i}/USDT", key=f"k{i}", qty="0.1").client_order_id for i in range(5)}
    assert len(ids) == 5 and all(i.startswith("ctb-") and len(i) <= 36 for i in ids)


def test_concurrent_creation_of_same_decision_creates_one_intent(tmp_path):
    ledger = make_ledger(tmp_path)
    results, errors = [], []

    def worker():
        try:
            results.append(reserved_intent(ledger).id)
        except Exception as exc:  # pragma: no cover - diagnostic
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(set(results)) == 1 and len(ledger.list_intents()) == 1


def test_concurrent_dispatch_claim_has_exactly_one_winner(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = reserved_intent(ledger)
    winners = []

    def worker():
        if ledger.claim_dispatch(rec.id) is not None:
            winners.append(1)

    threads = [threading.Thread(target=worker) for _ in range(16)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(winners) == 1 and ledger.get(rec.id).state == S.SUBMITTING


# ------------------------------------------------------------------ irreversibility and database-level defenses
def test_claim_is_irreversible_and_blocks_release(tmp_path):
    ledger = make_ledger(tmp_path)
    claimed = dispatched(ledger)
    assert claimed.state == S.SUBMITTING and claimed.attempts == 1
    assert ledger.claim_dispatch(claimed.id) is None
    with pytest.raises(LedgerError, match="NO_RELEASE_AFTER_DISPATCH_CLAIM"):
        ledger.abort_never_dispatched(claimed.id, "x")
    with pytest.raises(sqlite3.DatabaseError, match="DISPATCH_CLAIM_IS_IRREVERSIBLE"):
        _raw(ledger, "UPDATE intents SET attempts=0")


def _raw(ledger, sql):
    connection = sqlite3.connect(ledger.path)
    try:
        connection.execute(sql)
        connection.commit()
    finally:
        connection.close()


def test_terminal_state_and_history_cannot_be_rewritten(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    ledger.record_observation(rec.id, observation(rec))
    with pytest.raises(sqlite3.DatabaseError, match="TERMINAL_STATE_IS_FINAL"):
        _raw(ledger, "UPDATE intents SET state='UNKNOWN'")
    with pytest.raises(sqlite3.DatabaseError, match="INTENTS_ARE_APPEND_ONLY"):
        _raw(ledger, "DELETE FROM intents")


def test_terminal_states_have_no_outgoing_transitions_and_resources_follow_spec():
    assert all(not TRANSITIONS[state] for state in TERMINAL)
    assert S.SUBMITTING in TRANSITIONS[S.RESERVED] and S.UNKNOWN not in TRANSITIONS[S.RESERVED]
    assert S.UNKNOWN in TRANSITIONS[S.SUBMITTING] and S.RECONCILIATION_REQUIRED not in TERMINAL


# ------------------------------------------------------------------ uncertainty
def test_timeout_becomes_unknown_keeps_reservation_and_blocks_entries(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    unknown = ledger.record_submission_error(rec.id, definitive_rejection=False, reason="RequestTimeout")
    assert unknown.state == S.UNKNOWN and unknown.held == rec.reserved
    with pytest.raises(EntryBlocked, match="UNCERTAIN_ORDER"):
        reserved_intent(ledger, symbol="OTHER/USDT", key="k2")  # account-level block
    with pytest.raises(EntryBlocked, match="UNCERTAIN_ORDER"):
        ledger.create_intent(req(side="SELL", key="s1"), available="10")
    assert ledger.entry_block_reason("BNB/USDT").startswith("UNCERTAIN_ORDER:UNKNOWN")


def test_definitive_rejection_releases_reservation_and_allows_new_entry(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    rejected = ledger.record_submission_error(rec.id, definitive_rejection=True, reason="InvalidOrder")
    assert rejected.state == S.REJECTED and rejected.held == 0 and ledger.held("USDT") == 0
    ledger.mark_position_applied(rec.id)
    assert reserved_intent(ledger, key="k2").state == S.RESERVED


def test_late_submission_error_after_evidence_is_ignored(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    ledger.record_observation(rec.id, observation(rec))
    after = ledger.record_submission_error(rec.id, definitive_rejection=True, reason="late")
    assert after.state == S.FILLED


def test_submitting_inside_grace_is_not_marked_unknown(tmp_path):
    clock = Clock()
    ledger = make_ledger(tmp_path, clock)
    rec = dispatched(ledger)
    still = ledger.mark_unknown_if_in_flight(rec.id, "restart", grace=timedelta(seconds=30))
    assert still.state == S.SUBMITTING
    clock.advance(seconds=31)
    assert ledger.mark_unknown_if_in_flight(rec.id, "restart", grace=timedelta(seconds=30)).state == S.UNKNOWN


def test_not_found_is_counter_only_never_state_change(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    ledger.record_submission_error(rec.id, definitive_rejection=False, reason="t")
    for _ in range(3):
        current = ledger.note_not_found(rec.id)
    assert current.state == S.UNKNOWN and current.not_found_count == 3 and current.held == rec.reserved


# ------------------------------------------------------------------ evidence, fills, fees
def test_full_buy_fill_consumes_reservation_and_computes_exact_deltas(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    done = ledger.record_observation(rec.id, observation(rec))
    assert done.state == S.FILLED and done.held == 0
    assert done.executed_quantity == 1 and done.cumulative_quote == 100
    assert done.base_delta == 1 and done.quote_delta == D("-100.1") and done.consumed == D("100.1")
    assert done.fees == {"USDT": D("0.1")} and done.accounting_complete
    assert ledger.ledger_inventory("BNB/USDT") == {"base": D(1), "quote": D("-100.1")}
    ledger.check_invariants()


def test_replayed_observation_does_not_double_count_fills_or_fees(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    first = ledger.record_observation(rec.id, observation(rec))
    second = ledger.record_observation(rec.id, observation(rec))
    # Same fills delivered again through another message (different order of fills): still counted once.
    shuffled = observation(rec)
    shuffled = OrderObservation(**{**shuffled.__dict__, "fills": tuple(reversed(shuffled.fills))})
    third = ledger.record_observation(rec.id, shuffled)
    assert first.fees == second.fees == third.fees == {"USDT": D("0.1")}
    assert third.quote_delta == D("-100.1")
    with sqlite3.connect(ledger.path) as c:
        assert c.execute("SELECT COUNT(*) FROM fills").fetchone()[0] == 2


def test_base_asset_fee_reduces_owned_quantity(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    done = ledger.record_observation(rec.id, observation(rec, fee_asset="BNB"))
    assert done.fees == {"BNB": D("0.001")} and done.base_delta == D("0.999") and done.quote_delta == D("-100")


def test_third_asset_fee_is_tracked_separately_and_not_deducted_from_quote(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger, symbol="ETH/USDT")
    done = ledger.record_observation(rec.id, observation(rec, fee_asset="BNB"))
    assert set(done.fees) == {"BNB"} and done.quote_delta == D("-100") and done.base_delta == 1
    assert done.accounting_complete


def test_partial_fill_then_expiry_commits_only_executed_amount(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    partial = ledger.record_observation(rec.id, observation(rec, status="PARTIALLY_FILLED", fraction=D("0.4")))
    assert partial.state == S.PARTIALLY_FILLED and partial.held == partial.reserved - partial.consumed > 0
    final = ledger.record_observation(rec.id, observation(rec, status="EXPIRED", fraction=D("0.4")))
    assert final.state == S.CANCELED and final.executed_quantity == D("0.4") and final.held == 0
    assert final.consumed == D("40.04") and final.base_delta == D("0.4")
    assert ledger.entry_block_reason("BNB/USDT").startswith("FILLS_NOT_APPLIED_TO_POSITION")
    ledger.mark_position_applied(rec.id)
    assert ledger.entry_block_reason("BNB/USDT") is None


def test_stale_observation_with_fewer_fills_is_ignored(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    ledger.record_observation(rec.id, observation(rec, status="PARTIALLY_FILLED", fraction=D("0.6")))
    stale = ledger.record_observation(rec.id, observation(rec, status="PARTIALLY_FILLED", fraction=D("0.2"), ids=("a", "b")))
    assert stale.state == S.PARTIALLY_FILLED and stale.executed_quantity == D("0.6")
    stale_new = ledger.record_observation(rec.id, observation(rec, status="NEW", fraction=D(0)))
    assert stale_new.executed_quantity == D("0.6")


def test_conflicting_fill_payload_requires_reconciliation_and_keeps_reservation(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    ledger.record_observation(rec.id, observation(rec, status="PARTIALLY_FILLED", fraction=D("0.5")))
    forged = observation(rec, status="PARTIALLY_FILLED", fraction=D("0.5"), price=D("101"))
    after = ledger.record_observation(rec.id, forged)
    assert after.state == S.RECONCILIATION_REQUIRED and after.held > 0
    assert ledger.open_anomalies()
    with pytest.raises(EntryBlocked):
        reserved_intent(ledger, key="k2", symbol="XX/USDT")


def test_identity_mismatch_never_applies_money(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    wrong = OrderObservation(**{**observation(rec).__dict__, "client_order_id": "someone-else"})
    after = ledger.record_observation(rec.id, wrong)
    assert after.state == S.RECONCILIATION_REQUIRED and after.executed_quantity == 0 and after.consumed == 0


def test_contradictory_terminal_evidence_freezes_ledger(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    ledger.record_observation(rec.id, observation(rec))
    ledger.record_observation(rec.id, observation(rec, status="CANCELED", fraction=D(0)))
    assert ledger.get(rec.id).state == S.FILLED  # truth is never rewritten silently
    assert ledger.audit()["frozen"]
    with pytest.raises(EntryBlocked, match="LEDGER_FROZEN"):
        reserved_intent(ledger, key="k2")


def test_observation_for_never_dispatched_intent_is_a_conflict(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = reserved_intent(ledger)
    after = ledger.record_observation(rec.id, observation(rec))
    assert after.state == S.RECONCILIATION_REQUIRED and after.held == rec.reserved


def test_reservation_overrun_opens_blocking_anomaly(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    done = ledger.record_observation(rec.id, observation(rec, price=D("110")))
    assert done.state == S.FILLED and done.consumed > done.reserved
    kinds = [a["kind"] for a in ledger.open_anomalies()]
    assert "RESERVATION_OVERRUN" in kinds
    ledger.mark_position_applied(rec.id)
    with pytest.raises(EntryBlocked, match="OPEN_ANOMALY"):
        reserved_intent(ledger, key="k2")
    for anomaly in ledger.open_anomalies():
        ledger.clear_anomaly(anomaly["id"], operator="op", note="reviewed")
    assert reserved_intent(ledger, key="k2").state == S.RESERVED


def test_missing_fills_mark_accounting_incomplete(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    base = observation(rec)
    stripped = OrderObservation(**{**base.__dict__, "fills": (), "fills_complete": False})
    done = ledger.record_observation(rec.id, stripped)
    assert done.state == S.FILLED and not done.accounting_complete
    assert any(a["kind"] == "FILLS_OR_FEES_INCOMPLETE" for a in ledger.open_anomalies())
    # Later complete evidence upgrades accounting without changing state or double counting.
    upgraded = ledger.record_observation(rec.id, observation(rec))
    assert upgraded.accounting_complete and upgraded.fees == {"USDT": D("0.1")}
    assert not ledger.open_anomalies()


# ------------------------------------------------------------------ reconciliation resolution
def test_reconciliation_required_is_not_cleared_automatically(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    ledger.require_reconciliation(rec.id, "TEST")
    untouched = ledger.record_observation(rec.id, observation(rec))
    assert untouched.state == S.RECONCILIATION_REQUIRED and untouched.executed_quantity == 0
    with pytest.raises(LedgerError, match="OPERATOR_REQUIRED"):
        ledger.resolve_reconciliation(rec.id, operator=" ")
    with pytest.raises(LedgerError, match="INSUFFICIENT_ABSENCE_EVIDENCE"):
        ledger.resolve_reconciliation(rec.id, operator="op", no_execution_evidence={"checked_open_orders": True})
    resolved = ledger.resolve_reconciliation(rec.id, operator="op", observation=observation(rec))
    assert resolved.state == S.FILLED and resolved.held == 0


def test_attested_absence_releases_only_with_complete_evidence(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    ledger.require_reconciliation(rec.id, "NOT_FOUND_PERSISTENT")
    evidence = {"checked_order_by_client_id": True, "checked_open_orders": True, "checked_trade_history": True,
                "checked_balance_delta": True}
    released = ledger.resolve_reconciliation(rec.id, operator="op", no_execution_evidence=evidence)
    assert released.state == S.REJECTED and released.held == 0 and not ledger.open_anomalies()


def test_stale_reservation_release_only_for_never_dispatched(tmp_path):
    clock = Clock()
    ledger = make_ledger(tmp_path, clock)
    crashed_before_send = reserved_intent(ledger, key="a", symbol="AA/USDT")
    claimed = dispatched(ledger, key="b", symbol="BB/USDT")
    clock.advance(minutes=30)
    released = ledger.release_stale_reservations(timedelta(minutes=10))
    assert [r.id for r in released] == [crashed_before_send.id]
    assert ledger.get(crashed_before_send.id).state == S.CANCELED and ledger.get(crashed_before_send.id).held == 0
    assert ledger.get(claimed.id).state == S.SUBMITTING and ledger.get(claimed.id).held == claimed.reserved


# ------------------------------------------------------------------ crash simulation (exceptions, not process kills)
class Crash(Exception):
    pass


def test_crash_before_create_commit_leaves_no_intent_and_no_reservation(tmp_path):
    def fault(stage):
        if stage == "before_create_commit":
            raise Crash

    ledger = make_ledger(tmp_path, fault=fault)
    with pytest.raises(Crash):
        reserved_intent(ledger)
    restarted = OrderIntentLedger(ledger.path)
    assert restarted.list_intents() == [] and restarted.held("USDT") == 0


def test_crash_before_claim_commit_means_never_sent_and_is_still_reserved(tmp_path):
    state = {"armed": False}

    def fault(stage):
        if stage == "before_claim_commit" and state["armed"]:
            raise Crash

    ledger = make_ledger(tmp_path, fault=fault)
    rec = reserved_intent(ledger)
    state["armed"] = True
    with pytest.raises(Crash):
        ledger.claim_dispatch(rec.id)
    restarted = OrderIntentLedger(ledger.path)
    assert restarted.get(rec.id).state == S.RESERVED and restarted.get(rec.id).attempts == 0


def test_crash_after_claim_keeps_submitting_and_forbids_resend(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    restarted = OrderIntentLedger(ledger.path)  # new process view
    assert restarted.get(rec.id).state == S.SUBMITTING
    assert restarted.claim_dispatch(rec.id) is None
    assert restarted.entry_block_reason("BNB/USDT").startswith("UNCERTAIN_ORDER:SUBMITTING")


def test_crash_while_recording_evidence_rolls_back_atomically(tmp_path):
    state = {"armed": False}

    def fault(stage):
        if stage == "after_fills_insert" and state["armed"]:
            raise Crash

    ledger = make_ledger(tmp_path, fault=fault)
    rec = dispatched(ledger)
    state["armed"] = True
    with pytest.raises(Crash):
        ledger.record_observation(rec.id, observation(rec))
    restarted = OrderIntentLedger(ledger.path)
    after = restarted.get(rec.id)
    assert after.state == S.SUBMITTING and after.executed_quantity == 0 and after.fees == {}
    with sqlite3.connect(ledger.path) as c:
        assert c.execute("SELECT COUNT(*) FROM fills").fetchone()[0] == 0
    # Re-delivery after the crash is applied exactly once.
    assert restarted.record_observation(rec.id, observation(rec)).state == S.FILLED


# ------------------------------------------------------------------ SELL reservation and dust
def test_sell_reserves_inventory_and_blocks_second_sell(tmp_path):
    ledger = make_ledger(tmp_path)
    first = ledger.create_intent(req(side="SELL", qty="0.6", key="s1"), available="1")
    assert first.state == S.RESERVED and first.reserve_asset == "BNB" and first.held == D("0.6")
    with pytest.raises(EntryBlocked, match="ACTIVE_SELL_SAME_SYMBOL"):
        ledger.create_intent(req(side="SELL", qty="0.6", key="s2"), available="1")
    too_much = ledger.create_intent(req(side="SELL", symbol="ETH/USDT", qty="2", key="s3"), available="1")
    assert too_much.state == S.REJECTED


def test_dust_remainder_is_preserved_in_ledger_inventory(tmp_path):
    ledger = make_ledger(tmp_path)
    buy = dispatched(ledger, qty="1")
    ledger.record_observation(buy.id, observation(buy, fee_asset="USDT"))
    ledger.mark_position_applied(buy.id)
    sell = ledger.create_intent(req(side="SELL", qty="0.9995", key="s1"), available="1")
    sell = ledger.claim_dispatch(sell.id)
    ledger.record_observation(sell.id, observation(sell, ids=("s-a", "s-b"), order_id="9002"))
    ledger.mark_position_applied(sell.id)
    inventory = ledger.ledger_inventory("BNB/USDT")
    assert inventory["base"] == D("0.0005")  # residual is still owned, never counted as liquidated
    ledger.check_invariants()


def test_invariants_detect_premature_release(tmp_path):
    ledger = make_ledger(tmp_path)
    rec = dispatched(ledger)
    ledger.record_submission_error(rec.id, definitive_rejection=False, reason="t")
    _raw(ledger, f"UPDATE intents SET held='0' WHERE id='{rec.id}'")
    with pytest.raises(LedgerError, match="PREMATURE_RELEASE|RESERVATION_MISMATCH"):
        ledger.check_invariants()
