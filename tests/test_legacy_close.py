from contextlib import contextmanager
from dataclasses import replace
import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select, text

from database.models import Base, Trade, Order
from execution.legacy_close import (
    Blocked, CloseRequest, LegacyCloseCoordinator, LegacyCloseRepository,
    metadata, requests, fills, events,
)


class TestRepository(LegacyCloseRepository):
    __test__ = False

    @contextmanager
    def worker_lock(self):
        # SQLite is used only by tests. Production rejects non-MySQL locks.
        yield True


class Gateway:
    TERMINAL = {"FILLED", "CANCELED", "EXPIRED", "REJECTED"}

    def __init__(self):
        self.submits = 0
        self.cancelled = 0
        self.fail_submit = False
        self.fail_confirm = False
        self.confirmed = []
        self.status = "NEW"
        self.snapshot = {
            "open_orders": [], "base_free": ".0038941", "bnb_free": ".00129057",
            "entry_executed": ".0038", "fee_rate_ceiling": ".001", "bnb_price_floor": "690",
            "entry_fills": [dict(id="1", orderId="48790652969", isBuyer=True, qty=".0028", quoteQty="5.231296", commissionAsset="BNB", fee_usdt=".003922303"),
                            dict(id="2", orderId="48790652969", isBuyer=True, qty=".001", quoteQty="1.86832", commissionAsset="BNB", fee_usdt=".0013978734")],
            "filters": {"step": ".0001", "tick": ".01", "min_qty": ".0001", "min_notional": "5"},
        }

    def preflight(self, *args):
        return self.snapshot

    def validate_limit(self, snapshot, quantity, price):
        assert quantity > 0

    def submit_limit(self, symbol, quantity, price, client_id):
        self.submits += 1
        self.client_id, self.quantity, self.price = client_id, quantity, price
        if self.fail_submit:
            raise TimeoutError()

    def confirm(self, symbol, client_id):
        if self.fail_confirm:
            raise TimeoutError()
        return dict(symbol="ETHUSDT", side="SELL", type="LIMIT", timeInForce="IOC", orderId="999", clientOrderId=client_id,
                    origQty=self.quantity, price=self.price, status=self.status,
                    executedQty=str(sum(float(f["qty"]) for f in self.confirmed))), self.confirmed

    def cancel(self, *args):
        self.cancelled += 1
        self.status = "CANCELED"


def fill(quantity=".0038", fee_usdt=".0069", identity="10"):
    from decimal import Decimal
    return dict(id=identity, orderId="999", isBuyer=False, qty=quantity, price="2420.20",
                quoteQty=str(Decimal(quantity)*Decimal("2420.20")), commission=".0000095", commissionAsset="BNB",
                fee_usdt=fee_usdt, fee_source="REPORTED_BNB_1M_CLOSE_ESTIMATE", conversion_price="726", time=1792411170000)


def build_setup(engine, repository_class=TestRepository, schema_prepare=None):
    Base.metadata.create_all(engine, tables=[Trade.__table__, Order.__table__])
    metadata.create_all(engine)
    if schema_prepare is not None:
        schema_prepare(engine)
    with engine.begin() as c:
        c.execute(Trade.__table__.insert(), [
            dict(id=3080, symbol="ETH/USDT", strategy_name="ClassicDonchianBreakout", timeframe="15m", side="BUY", status="OPEN", is_paper=False,
                 quantity=.0038, entry_price=1868.32, stake_amount=7.09886, entry_time=datetime(2026,8,1)),
            dict(id=3081, symbol="BNB/USDT", strategy_name="Sma200RegimeGated", timeframe="4h", side="BUY", status="DUST", is_paper=False,
                 quantity=.00098726, entry_price=787.152, stake_amount=7.08192, entry_time=datetime(2026,10,4)),
        ])
        c.execute(Order.__table__.insert().values(id=166, trade_id=3080, symbol="ETH/USDT", exchange_order_id="48790652969", side="BUY", order_type="MARKET", status="CLOSED", quantity=.0038, filled_quantity=.0038, fee=.00000902, timestamp=datetime(2026,8,1)))
    repo = repository_class(engine)
    gateway = Gateway()
    coordinator = LegacyCloseCoordinator(repo, lambda exchange: gateway, fee_authorizer=lambda _: True)
    def load():
        with engine.connect() as c:
            return {r.id: SimpleNamespace(trade_id=r.id, quantity=r.quantity, status=r.status, exit_pending=False)
                    for r in c.execute(text("SELECT id,quantity,status FROM trades WHERE status IN ('OPEN','DUST')"))}
    service = SimpleNamespace(_preserved_positions={3080: load()[3080]}, _legacy_close_coordinator=coordinator,
                              _db_load_all_open_trade_states=load)
    request = CloseRequest("eth-3080-test-only", 3080, ".0038", "2420.20", "48790652969", ".00002", "test explicit external fee grant")
    yield repo, gateway, coordinator, service, request
    engine.dispose()


@pytest.fixture
def setup():
    yield from build_setup(create_engine("sqlite:///:memory:"))


def tick(setup):
    repo, gateway, coordinator, service, request = setup
    coordinator.tick(service, object(), {("BNB/USDT", "Sma200RegimeGated", "4h")})


def state(repo):
    return json.loads(repo.list_requests()[0]["state"])


def trade(repo, tid=3080):
    with repo.engine.connect() as c:
        return dict(c.execute(text("SELECT * FROM trades WHERE id=:id"), {"id": tid}).mappings().one())


def test_missing_bnb_provenance_blocks_without_touching_trade(setup):
    repo, gateway, _, _, req = setup
    repo.enqueue(replace(req, bnb_budget="0", bnb_authorization=""))
    tick(setup)
    assert gateway.submits == 0
    assert state(repo)["error"] == "BNB_COMMISSION_PROVENANCE_REQUIRED"
    assert trade(repo)["stake_amount"] == 7.09886


def test_submission_is_not_execution(setup):
    repo, gateway, _, service, req = setup
    repo.enqueue(req)
    tick(setup)
    assert gateway.submits == 1
    assert trade(repo)["quantity"] == .0038
    assert trade(repo)["stake_amount"] == 7.09886
    assert service._preserved_positions[3080].exit_pending


def test_confirmed_close_atomic_and_idempotent_preserves_originals(setup):
    repo, gateway, _, service, req = setup
    repo.enqueue(req); repo.enqueue(req)
    gateway.confirmed = [fill()]; gateway.status = "FILLED"
    tick(setup); tick(setup)
    result = trade(repo)
    assert result["status"] == "CLOSED" and result["quantity"] == 0
    assert result["stake_amount"] == pytest.approx(7.099616)
    assert result["pnl"] == pytest.approx(9.19676-7.099616-.0053201764-.0069)
    assert 3080 not in service._preserved_positions
    assert trade(repo, 3081)["quantity"] == .00098726
    assert trade(repo, 3081)["status"] == "DUST"
    with repo.engine.connect() as c:
        assert len(c.execute(select(fills)).all()) == 1
        assert c.execute(text("SELECT COUNT(*) FROM orders")).scalar() == 2
        assert c.execute(text("SELECT fee_currency FROM orders WHERE id=166")).scalar() is None
        assert len(c.execute(select(events)).all()) >= 2
    assert gateway.submits == 1


def test_ambiguous_submission_and_restart_never_resubmits(setup):
    repo, gateway, coordinator, service, req = setup
    repo.enqueue(req); gateway.fail_submit = True; gateway.fail_confirm = True
    tick(setup)
    assert state(repo)["phase"] == "SUBMITTING"
    service._legacy_close_coordinator = LegacyCloseCoordinator(repo, lambda _: gateway, fee_authorizer=lambda _: True)
    service._legacy_close_coordinator.tick(service, object(), set())
    assert gateway.submits == 1
    gateway.fail_confirm = False; gateway.confirmed = [fill()]; gateway.status = "FILLED"
    service._legacy_close_coordinator.tick(service, object(), set())
    assert trade(repo)["status"] == "CLOSED"


def test_partial_fill_cancel_and_dust_remain_owned(setup):
    repo, gateway, _, service, req = setup
    repo.enqueue(req); gateway.confirmed = [fill(".0018")]; gateway.status = "PARTIALLY_FILLED"
    tick(setup)
    assert trade(repo)["quantity"] == pytest.approx(.002)
    assert trade(repo)["status"] == "OPEN"
    repo.cancel(3080); tick(setup)
    assert gateway.cancelled == 1 and gateway.submits == 1
    assert trade(repo)["status"] == "DUST"
    assert trade(repo)["exit_time"] is None
    assert service._preserved_positions[3080].quantity == pytest.approx(.002)


def test_missing_conversion_updates_quantity_then_enriches_without_duplicate(setup):
    repo, gateway, _, _, req = setup
    repo.enqueue(req); gateway.confirmed = [fill(fee_usdt=None)]; gateway.status = "FILLED"
    tick(setup)
    assert trade(repo)["quantity"] == 0 and trade(repo)["pnl"] is None
    assert state(repo)["phase"] == "WORKING"
    gateway.confirmed = [fill()]; tick(setup)
    assert trade(repo)["pnl"] is not None
    assert state(repo)["phase"] == "DONE"
    with repo.engine.connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM orders")).scalar() == 2


@pytest.mark.parametrize("change,error", [
    ({"base_free": ".0037"}, "AGGREGATE_OWNERSHIP_NOT_COVERED"),
    ({"bnb_free": ".00099"}, "AUTHORIZED_BNB_NOT_FREE_OUTSIDE_TRACKED_POSITIONS"),
    ({"open_orders": [{}]}, "EXCHANGE_PENDING_ORDER"),
    ({"entry_executed": ".0039"}, "ENTRY_QUANTITY_MISMATCH"),
])
def test_preflight_blocks(setup, change, error):
    repo, gateway, _, _, req = setup
    repo.enqueue(req); gateway.snapshot.update(change); tick(setup)
    assert gateway.submits == 0 and state(repo)["error"] == error


def test_profit_floor_blocks(setup):
    repo, gateway, _, _, req = setup
    repo.enqueue(replace(req, minimum_price="1800")); tick(setup)
    assert gateway.submits == 0 and state(repo)["error"] == "NET_PROFIT_NOT_POSITIVE_AT_LIMIT"


def test_cancel_before_send(setup):
    repo, gateway, _, _, req = setup
    repo.enqueue(req); repo.cancel(3080); tick(setup)
    assert gateway.submits == 0 and state(repo)["phase"] == "CANCELLED"


def test_different_intent_cannot_reuse_trade(setup):
    repo, _, _, _, req = setup
    repo.enqueue(req)
    with pytest.raises(Blocked, match="TRADE_ALREADY_HAS_AN_INTENT"):
        repo.enqueue(replace(req, request_id="second"))


def test_worker_identity_required(setup):
    _, _, coordinator, service, _ = setup
    service._legacy_close_coordinator = None
    with pytest.raises(Blocked, match="ONLY_OWNING_LIVE_LOOP"):
        coordinator.tick(service, object(), set())


def test_production_repository_rejects_unlocked_sqlite(setup):
    repo, _, _, _, _ = setup
    with pytest.raises(Blocked, match="MYSQL_WORKER_LOCK_REQUIRED"):
        with LegacyCloseRepository(repo.engine).worker_lock():
            pass


def test_authorization_text_without_verified_ledger_cannot_enable_sell(setup):
    repo, gateway, coordinator, _, req = setup
    repo.enqueue(req); coordinator.fee_authorizer = None; tick(setup)
    assert gateway.submits == 0
    assert state(repo)["error"] == "BNB_AUTHORIZATION_NOT_VERIFIED"


def test_submission_claim_is_compare_and_set(setup):
    repo, _, _, _, req = setup
    repo.enqueue(req)
    candidate = {"phase": "PREPARED", "cancel": False}
    assert repo.claim_submission(req.trade_id, candidate)
    assert not repo.claim_submission(req.trade_id, {"phase": "PREPARED", "cancel": False})
    repo.checkpoint(req.trade_id, {"phase": "REQUESTED", "cancel": False})
    assert state(repo)["phase"] == "SUBMITTING"


def test_fill_transaction_failure_recovers_committed_phase(setup, monkeypatch):
    repo, gateway, _, _, req = setup
    repo.enqueue(req); gateway.confirmed = [fill()]; gateway.status = "FILLED"
    real_save = repo.save
    failed = False
    def fail_once(c, tid, state):
        nonlocal failed
        if state["phase"] == "DONE" and not failed:
            failed = True
            raise RuntimeError("simulated transaction failure")
        return real_save(c, tid, state)
    monkeypatch.setattr(repo, "save", fail_once)
    tick(setup)
    assert state(repo)["phase"] == "SUBMITTING"
    assert trade(repo)["quantity"] == .0038
    with repo.engine.connect() as c:
        assert len(c.execute(select(fills)).all()) == 0
    tick(setup)
    assert trade(repo)["status"] == "CLOSED" and gateway.submits == 1


def test_worker_save_refreshes_legacy_quantity_and_removes_closed(setup):
    from execution.live_trading_service import LiveTradingService
    repo, _, _, service, _ = setup
    service._dust_positions = {}
    stored = []
    store = SimpleNamespace(save_all=lambda states: stored.append(states))
    with repo.engine.begin() as c:
        c.execute(text("UPDATE trades SET quantity=.002 WHERE id=3080"))
    LiveTradingService._store_save_positions(service, store, {})
    assert stored[-1][0].quantity == .002
    with repo.engine.begin() as c:
        c.execute(text("UPDATE trades SET status='CLOSED', quantity=0 WHERE id=3080"))
    LiveTradingService._store_save_positions(service, store, {})
    assert stored[-1] == []


def test_gateway_uses_existing_guard_and_one_ioc_limit_call():
    from execution.legacy_close_gateway import BinanceLegacyCloseGateway
    calls = []
    client = SimpleNamespace(private_post_order=lambda params: calls.append(params))
    exchange = SimpleNamespace(_client=client, _guard_live_trading=lambda: calls.append("guard"))
    BinanceLegacyCloseGateway(exchange).submit_limit("ETH/USDT", ".0038", "2420.20", "lc-id")
    assert calls[0] == "guard"
    assert calls[1] == {"symbol": "ETHUSDT", "type": "LIMIT", "side": "SELL",
        "quantity": ".0038", "price": "2420.20", "newClientOrderId": "lc-id",
        "timeInForce": "IOC", "maxRetriesOnFailure": 0}


def test_gateway_get_methods_exist_in_installed_ccxt():
    import ccxt
    assert all(hasattr(ccxt.binance, name) for name in (
        "private_post_order", "private_delete_order", "private_get_account_commission", "private_get_mytrades", "private_get_order",
        "private_get_allorders", "private_get_openorders", "private_get_account",
        "public_get_exchangeinfo", "public_get_ticker_bookticker", "public_get_avgprice", "public_get_klines"))


def test_ccxt_does_not_retry_writes_even_if_account_client_enables_retries(monkeypatch):
    import ccxt
    from execution.legacy_close_gateway import BinanceLegacyCloseGateway
    client = ccxt.binance({'apiKey':'offline', 'secret':'offline', 'enableRateLimit':False,
                           'options':{'maxRetriesOnFailure':3}})
    calls = []
    def timeout(*args, **kwargs):
        calls.append(args)
        raise ccxt.RequestTimeout('simulated acceptance without response')
    monkeypatch.setattr(client, 'fetch', timeout)
    gateway = BinanceLegacyCloseGateway(SimpleNamespace(_client=client, _guard_live_trading=lambda:None))
    with pytest.raises(ccxt.RequestTimeout):
        gateway.submit_limit('ETH/USDT','.0038','2420.20','offline-id')
    assert len(calls) == 1
    assert 'maxRetriesOnFailure' not in calls[0][3]
    with pytest.raises(ccxt.RequestTimeout):
        gateway.cancel('ETH/USDT','999')
    assert len(calls) == 2


@pytest.mark.parametrize('asset,commission,fee_usdt,error', [
    ('BNB','.00003','.0069','ACTUAL_BNB_FEE_EXCEEDS_AUTHORIZATION'),
    ('USDT','.1','.1','ACTUAL_FEE_EXCEEDS_ESTIMATE'),
    ('OTHER','.00001',None,'UNEXPECTED_COMMISSION_ASSET'),
])
def test_actual_fee_anomaly_preserves_execution_and_quarantines(setup, asset, commission, fee_usdt, error):
    repo, gateway, coordinator, service, req = setup
    repo.enqueue(req)
    execution = fill(fee_usdt=fee_usdt)
    execution.update(commissionAsset=asset, commission=commission)
    gateway.confirmed = [execution]; gateway.status = 'FILLED'
    tick(setup)
    assert trade(repo)['quantity'] == 0
    assert trade(repo,3081)['quantity'] == .00098726
    assert state(repo)['review_required'] and state(repo)['error'] == error
    with pytest.raises(Blocked, match='COMMISSION_REVIEW_REQUIRED'):
        coordinator._prepare(service, gateway, req, {}, set())
    tick(setup)
    assert gateway.submits == 1


def test_order_not_found_after_ambiguous_send_does_not_unclaim(setup, monkeypatch):
    repo, gateway, _, _, req = setup
    repo.enqueue(req); gateway.fail_submit = True
    tick(setup)
    def missing(*args):
        raise Blocked('ORDER_NOT_FOUND_REQUIRES_INVESTIGATION')
    monkeypatch.setattr(gateway,'confirm',missing)
    tick(setup); tick(setup)
    assert state(repo)['phase'] == 'SUBMITTING'
    assert gateway.submits == 1 and trade(repo)['quantity'] == .0038


def test_stale_dust_copy_cannot_override_mysql_when_saving_json(setup):
    from execution.live_trading_service import LiveTradingService
    repo, _, _, service, _ = setup
    service._dust_positions = {3080: SimpleNamespace(quantity=999,status='DUST')}
    stored = []
    store = SimpleNamespace(save_all=lambda states:stored.append(states))
    LiveTradingService._store_save_positions(service,store,{})
    assert len(stored[0]) == 1 and stored[0][0].quantity == .0038
    assert service._dust_positions == {}


def test_json_write_failure_after_db_commit_recovers_without_resend(setup):
    from execution.live_trading_service import LiveTradingService
    repo,gateway,coordinator,service,req = setup
    service._dust_positions = {3081: service._db_load_all_open_trade_states()[3081]}
    repo.enqueue(req); gateway.confirmed=[fill()]; gateway.status='FILLED'
    tick(setup)
    def fail(_):
        raise OSError('simulated interrupted replace')
    with pytest.raises(OSError):
        LiveTradingService._store_save_positions(service,SimpleNamespace(save_all=fail),{})
    service._preserved_positions={3080:SimpleNamespace(quantity=999,status='OPEN')}
    recovered=[]
    LiveTradingService._store_save_positions(service,SimpleNamespace(save_all=lambda s:recovered.extend(s)),{})
    assert [p.trade_id for p in recovered] == [3081]
    assert recovered[0].quantity == .00098726
    tick(setup)
    assert gateway.submits == 1


def test_disabled_bnb_discount_snapshot_does_not_authorize_zero_bnb_mode(setup):
    repo,gateway,_,_,req=setup
    gateway.snapshot['commission_evidence']={'discount':{'enabledForAccount':False,'enabledForSymbol':False}}
    repo.enqueue(replace(req,bnb_budget='0',bnb_authorization=''))
    tick(setup)
    assert gateway.submits == 0
    assert state(repo)['error'] == 'BNB_COMMISSION_PROVENANCE_REQUIRED'
