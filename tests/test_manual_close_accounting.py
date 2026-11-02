"""Offline fixtures only: no credentials, .env, exchange connection or LIVE engine."""
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select, text

from execution.legacy_close import Blocked, fills, events
from execution.manual_close_accounting import plan_manual_close, simulate_import
from tests.test_legacy_close import build_setup, trade


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    import socket
    def denied(*args, **kwargs):
        raise AssertionError('Network is forbidden in manual accounting tests')
    monkeypatch.setattr(socket, 'create_connection', denied)
    monkeypatch.setattr(socket.socket, 'connect', denied)


@pytest.fixture
def setup():
    yield from build_setup(create_engine('sqlite:///:memory:'))


def evidence():
    def order(oid, side, quote, time, kind):
        return dict(symbol='ETHUSDT', orderId=oid, side=side, status='FILLED',
                    origQty='.0038', executedQty='.0038', cummulativeQuoteQty=quote,
                    time=time, updateTime=time, type=kind, timeInForce='GTC')
    def fill(fid, oid, qty, price, fee, time, buyer, conversion):
        return dict(symbol='ETHUSDT', id=fid, orderId=oid, qty=qty, price=price,
                    quoteQty=str(Decimal(qty)*Decimal(price)), commission=fee,
                    commissionAsset='BNB', time=time, isBuyer=buyer,
                    fee_usdt=str(Decimal(fee)*Decimal(conversion)),
                    fee_source='REPORTED_BNB_1M_CLOSE_ESTIMATE', conversion_price=conversion)
    return dict(entry_order=order(48790652969, 'BUY', '7.099616', 1785550504473, 'MARKET'),
        entry_fills=[fill(1,48790652969,'.0028','1868.32','.00000665',1785550504473,True,'589.82'),
                     fill(2,48790652969,'.001','1868.32','.00000237',1785550504473,True,'589.82')],
        exit_order=order(50637570185, 'SELL', '9.19885', 1792415866217, 'LIMIT'),
        exit_fills=[fill(3,50637570185,'.0038','2420.75','.00000946',1792415866217,False,'728.89')])


def plan(repo, ev=None):
    return plan_manual_close(trade(repo), **(ev or evidence()))


def test_manual_gtc_import_idempotent_dust_and_entry_preserved(setup):
    repo, gateway, _, _, _ = setup
    before_dust = trade(repo,3081)
    with repo.engine.connect() as c:
        before_entry = dict(c.execute(text('SELECT * FROM orders WHERE id=166')).mappings().one())
    p = plan(repo)
    assert p['net_pnl'] == '2.0870185242'
    assert p['bnb_provenance'] == 'REVIEW_REQUIRED'
    assert simulate_import(repo,p)
    closed = trade(repo)
    assert closed['status'] == 'CLOSED' and closed['quantity'] == 0
    assert closed['stake_amount'] == pytest.approx(7.099616)
    assert closed['pnl'] == pytest.approx(2.0870185242)
    assert not simulate_import(repo,p)
    assert trade(repo) == closed and trade(repo,3081) == before_dust
    with repo.engine.connect() as c:
        assert dict(c.execute(text('SELECT * FROM orders WHERE id=166')).mappings().one()) == before_entry
        assert len(c.execute(select(fills)).all()) == 1
        assert len(c.execute(select(events)).all()) == 1
        assert c.execute(text('SELECT COUNT(*) FROM live_legacy_close_requests')).scalar() == 0
    assert gateway.submits == gateway.cancelled == 0


@pytest.mark.parametrize('mutation', ['duplicate','partial','wrong_side','wrong_symbol','base_fee','totals','negative_fee'])
def test_bad_evidence_blocks_before_any_write(setup, mutation):
    repo = setup[0]; ev = evidence()
    f = ev['exit_fills'][0]
    if mutation == 'duplicate': ev['exit_fills'].append(deepcopy(f))
    if mutation == 'partial': ev['exit_order']['status'] = 'PARTIALLY_FILLED'
    if mutation == 'wrong_side': f['isBuyer'] = True
    if mutation == 'wrong_symbol': f['symbol'] = 'BNBUSDT'
    if mutation == 'base_fee': f['commissionAsset'] = 'ETH'
    if mutation == 'totals': f['quoteQty'] = '9'
    if mutation == 'negative_fee': f['commission'] = '-.01'
    with pytest.raises(Blocked): plan(repo,ev)
    assert trade(repo)['status'] == 'OPEN'


def test_missing_valuation_closes_without_inventing_net_pnl(setup):
    repo=setup[0]; ev=evidence(); ev['entry_fills'][0]['fee_usdt']=None
    p=plan(repo,ev)
    assert p['net_pnl'] is None and not p['fee_accounting_complete']
    simulate_import(repo,p)
    assert trade(repo)['status']=='CLOSED' and trade(repo)['pnl'] is None
    assert not trade(repo)['fee_accounting_complete']


def test_float32_history_is_explicitly_reconciled_not_arbitrary_tolerance(setup):
    repo=setup[0]
    with repo.engine.begin() as c:
        c.execute(text('UPDATE trades SET quantity=.003800000064074993 WHERE id=3080'))
    p=plan(repo); simulate_import(repo,p)
    assert trade(repo)['quantity']==0
    with repo.engine.connect() as c:
        assert '.003800000064074993' in c.execute(select(events.c.payload)).scalar_one()


def test_changed_ownership_blocks(setup):
    repo=setup[0]
    with repo.engine.begin() as c:
        c.execute(text('UPDATE trades SET quantity=.0038000001 WHERE id=3080'))
    with pytest.raises(Blocked,match='OWNERSHIP'): plan(repo)


def test_failure_after_fill_and_trade_update_rolls_back_then_recovers(setup,monkeypatch):
    repo=setup[0]; p=plan(repo); real=repo.audit
    monkeypatch.setattr(repo,'audit',lambda *a: (_ for _ in ()).throw(RuntimeError('injected')))
    with pytest.raises(RuntimeError): simulate_import(repo,p)
    assert trade(repo)['status']=='OPEN'
    with repo.engine.connect() as c:
        assert len(c.execute(select(fills)).all())==0
        assert c.execute(text('SELECT COUNT(*) FROM orders')).scalar()==1
    monkeypatch.setattr(repo,'audit',real)
    assert simulate_import(repo,p)
    assert not simulate_import(repo,p)


def test_plan_tampering_and_replay_conflict_block(setup):
    repo=setup[0]; p=plan(repo); tampered=deepcopy(p);tampered['net_pnl']='99'
    with pytest.raises(Blocked,match='ALTERED'):simulate_import(repo,tampered)
    simulate_import(repo,p)
    tampered=deepcopy(p);tampered['evidence_sha256']='different'
    with pytest.raises(Blocked,match='ALTERED'):simulate_import(repo,tampered)


def test_no_live_engine_can_be_used():
    repo=SimpleNamespace(engine=SimpleNamespace(dialect=SimpleNamespace(name='mysql')))
    with pytest.raises(Blocked,match='PRODUCTION_IMPORT_REQUIRES'):simulate_import(repo,{})


def test_existing_pending_intent_blocks_manual_import(setup):
    repo,_,_,_,req=setup;p=plan(repo);repo.enqueue(req)
    with pytest.raises(Blocked,match='INTENT'):simulate_import(repo,p)


def test_json_failure_after_commit_recovers_without_duplicate(setup):
    from execution.live_trading_service import LiveTradingService
    repo,_,coordinator,service,_=setup;p=plan(repo)
    service._dust_positions={3081:service._db_load_all_open_trade_states()[3081]}
    simulate_import(repo,p)
    store=SimpleNamespace(save_all=lambda _: (_ for _ in ()).throw(OSError('injected disk failure')))
    with pytest.raises(OSError):LiveTradingService._store_save_positions(service,store,{})
    assert trade(repo)['status']=='CLOSED'
    assert not simulate_import(repo,p)
    saved=[];store.save_all=lambda states:saved.extend(states)
    LiveTradingService._store_save_positions(service,store,{})
    assert [s.trade_id for s in saved]==[3081]
    assert saved[0].status=='DUST'
    # This fixture has a coordinator; the running worker does NOT. Hence no LIVE deployment.


def test_fee_above_authorization_is_a_fact_with_provenance_still_unresolved(setup):
    repo=setup[0];ev=evidence();f=ev['exit_fills'][0]
    f['commission']='.00003';f['fee_usdt']=str(Decimal(f['commission'])*Decimal(f['conversion_price']))
    p=plan(repo,ev)
    assert Decimal(p['exit_bnb'])>Decimal('.00002000')
    assert p['bnb_provenance']=='REVIEW_REQUIRED'
    simulate_import(repo,p)
    assert trade(repo,3081)['status']=='DUST'


def test_multiple_fills_import_individually_once(setup):
    repo=setup[0];ev=evidence();f=ev['exit_fills'][0]
    f['qty']='.0018';f['quoteQty']=str(Decimal(f['qty'])*Decimal(f['price']))
    second=deepcopy(f);second['id']=4;second['qty']='.002'
    second['quoteQty']=str(Decimal(second['qty'])*Decimal(second['price']))
    ev['exit_fills'].append(second)
    p=plan(repo,ev);assert simulate_import(repo,p);assert not simulate_import(repo,p)
    with repo.engine.connect() as c:
        assert len(c.execute(select(fills)).all())==2


def test_corrupt_ledger_is_not_reported_as_successful_replay(setup):
    repo=setup[0];p=plan(repo);simulate_import(repo,p)
    with repo.engine.begin() as c:c.execute(fills.update().values(payload='{}'))
    with pytest.raises(Blocked,match='PERSISTENCE_CONFLICT'):simulate_import(repo,p)
