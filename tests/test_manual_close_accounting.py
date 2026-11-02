"""Offline fixtures and opt-in existing MySQL lab; never .env or production DSN."""
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select, text

from execution.legacy_close import Blocked, fills, events
from execution.manual_close_accounting import plan_manual_close, simulate_import
from tests.test_legacy_close import build_setup, trade


@pytest.fixture(autouse=True)
def no_network(monkeypatch, request):
    import socket
    connect = socket.socket.connect
    create = socket.create_connection
    def allowed(address):
        return 'mysql_setup' in request.fixturenames and tuple(address[:2]) == ('127.0.0.1', 13317)
    def denied(*args, **kwargs):
        raise AssertionError('Network is forbidden in manual accounting tests')
    monkeypatch.setattr(socket, 'create_connection', lambda address, *a, **k:
                        create(address, *a, **k) if allowed(address) else denied())
    monkeypatch.setattr(socket.socket, 'connect', lambda sock, address:
                        connect(sock, address) if allowed(address) else denied())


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


@pytest.fixture
def mysql_setup():
    """Reuse the existing segregated server, with independent datadir verification."""
    from pathlib import Path
    import uuid
    from sqlalchemy.exc import OperationalError
    from execution.legacy_close import LegacyCloseRepository
    lab = 'mysql+pymysql://root:offline-fixture-only@127.0.0.1:13317/'
    admin = create_engine(lab, connect_args={'connect_timeout': 2})
    try:
        with admin.connect() as c:
            actual = Path(c.execute(text('SELECT @@datadir')).scalar_one()).resolve()
            root = Path(__file__).resolve().parents[1]
            assert actual == (root/'optimization/results/legacy_close_lab/mysql_clean').resolve()
    except OperationalError:
        admin.dispose()
        pytest.skip('Existing segregated MySQL lab is unavailable')
    name = 'legacy_close_test_manual_' + uuid.uuid4().hex
    with admin.begin() as c:
        c.execute(text('CREATE DATABASE `' + name + '`'))
    engine = create_engine(lab + name)
    def migrate(engine):
        sql = (root/'database/migrations/20261019_legacy_close.sql').read_text()
        sql = '\n'.join(line for line in sql.splitlines() if not line.startswith('--'))
        with engine.begin() as c:
            for statement in sql.split(';'):
                if statement.strip(): c.execute(text(statement))
    try:
        yield from build_setup(engine, LegacyCloseRepository, migrate)
    finally:
        engine.dispose()
        with admin.begin() as c: c.execute(text('DROP DATABASE `' + name + '`'))
        admin.dispose()


def production_fixture(repo, root):
    import hashlib, json
    from execution.manual_close_accounting import manual_close_snapshot
    from execution.legacy_close import encode
    folder = root/'optimization/results'; folder.mkdir(parents=True)
    states = [dict(trade_id=3080,symbol='ETH/USDT',status='OPEN',quantity=.0038),
              dict(trade_id=3081,symbol='BNB/USDT',status='DUST',quantity=.00098726,
                   last_evaluated_candle='preserve-checkpoint',exit_pending=False)]
    content = encode(states)
    (folder/'live_positions.json').write_text(content,encoding='utf-8')
    (folder/'live_positions.json.bak').write_text(content,encoding='utf-8')
    with repo.engine.connect() as c: snapshot = manual_close_snapshot(c)
    digest = hashlib.sha256(encode(snapshot).encode()).hexdigest()
    backup = folder/'backup.json'
    # This fixture tests backup binding, not backup restoration; deployment restores separately.
    backup.write_text(encode(dict(snapshot=snapshot,rows_sha256=digest,
                                 restored_rows_sha256=digest,state=content)),encoding='utf-8')
    ev = evidence()
    ev['exit_fills'][0]['id'] = 4449775966
    return plan(repo,ev), backup, states


def apply_production(repo, p, root, backup):
    from execution.manual_close_accounting import import_stopped_manual_close, MANUAL_CLOSE_AUTHORIZATION
    return import_stopped_manual_close(repo,p,root=root,backup_path=backup,
                                       authorization=MANUAL_CLOSE_AUTHORIZATION)


def test_production_entry_never_accepts_sqlite_or_missing_authorization(setup,tmp_path):
    from execution.manual_close_accounting import import_stopped_manual_close
    with pytest.raises(Blocked,match='AUTHORIZATION'):
        import_stopped_manual_close(setup[0],{},root=tmp_path,backup_path=tmp_path/'absent',authorization='')


def test_startup_refuses_durable_manual_checkpoint_before_database_access():
    from execution.live_trading_service import LiveTradingService
    service = SimpleNamespace(_store_load_positions=lambda _:None,
        _saved_positions={3080:SimpleNamespace(manual_close_pending='evidence-hash')})
    with pytest.raises(RuntimeError,match='MANUAL_CLOSE_JSON_RECOVERY_REQUIRED'):
        LiveTradingService._reconcile_on_startup(service,None,None,None,set())


def test_manual_checkpoint_survives_primary_and_fallback_parser(tmp_path):
    import json
    from execution.live_trading_service import _LivePositionStore
    path=tmp_path/'positions.json'
    row=dict(trade_id=3080,symbol='ETH/USDT',quantity=.0038,entry_price=1,
             stop_loss=0,take_profit=0,manual_close_pending='confirmed-fill-hash')
    path.write_text(json.dumps(row))
    assert _LivePositionStore(path).load().manual_close_pending=='confirmed-fill-hash'
    path.with_suffix('.json.bak').write_text(json.dumps([row]))
    path.write_text('{corrupt')
    assert _LivePositionStore(path).load().manual_close_pending=='confirmed-fill-hash'


def test_mysql_stopped_import_is_atomic_idempotent_and_preserves_dust(mysql_setup,tmp_path):
    import json
    repo=mysql_setup[0]; p,backup,states=production_fixture(repo,tmp_path)
    dust=trade(repo,3081)
    assert apply_production(repo,p,tmp_path,backup)['applied']
    assert not apply_production(repo,p,tmp_path,backup)['applied']
    assert trade(repo,3081)==dust
    assert trade(repo)['pnl']==pytest.approx(2.0870185242)
    for suffix in ('live_positions.json','live_positions.json.bak'):
        assert json.loads((backup.parent/suffix).read_text())==[states[1]]
    with repo.engine.connect() as c:
        assert c.execute(text('SELECT COUNT(*) FROM orders')).scalar_one()==2
        receipt=json.loads(c.execute(select(events.c.payload)).scalar_one())
        assert receipt['external_bnb_allocation']['already_adjusted']
        assert not receipt['external_bnb_allocation']['new_balance_debit']


def test_mysql_transaction_failure_leaves_checkpoint_then_retry_recovers(mysql_setup,tmp_path,monkeypatch):
    import json
    repo=mysql_setup[0];p,backup,_=production_fixture(repo,tmp_path)
    real=repo.audit
    monkeypatch.setattr(repo,'audit',lambda *a:(_ for _ in ()).throw(RuntimeError('rollback-injection')))
    with pytest.raises(RuntimeError,match='rollback-injection'):apply_production(repo,p,tmp_path,backup)
    assert trade(repo)['status']=='OPEN'
    assert json.loads((backup.parent/'live_positions.json').read_text())[0]['manual_close_pending']
    with repo.engine.connect() as c:assert c.execute(text('SELECT COUNT(*) FROM orders')).scalar_one()==1
    monkeypatch.setattr(repo,'audit',real)
    assert apply_production(repo,p,tmp_path,backup)['applied']


def test_mysql_failure_after_commit_recovers_json_without_reapplying(mysql_setup,tmp_path,monkeypatch):
    import json
    import utils.atomic_io as atomic
    repo=mysql_setup[0];p,backup,_=production_fixture(repo,tmp_path)
    real=atomic.atomic_write_text
    def fail_final(path,content,**kwargs):
        if all(r['trade_id']!=3080 for r in json.loads(content)):
            raise OSError('post-commit-json-injection')
        real(path,content,**kwargs)
    monkeypatch.setattr(atomic,'atomic_write_text',fail_final)
    with pytest.raises(OSError,match='post-commit'):apply_production(repo,p,tmp_path,backup)
    assert trade(repo)['status']=='CLOSED'
    assert json.loads((backup.parent/'live_positions.json').read_text())[0]['manual_close_pending']
    monkeypatch.setattr(atomic,'atomic_write_text',real)
    assert not apply_production(repo,p,tmp_path,backup)['applied']
    with repo.engine.connect() as c:assert c.execute(text('SELECT COUNT(*) FROM orders')).scalar_one()==2


def test_mysql_changed_dust_or_unrestored_backup_blocks_before_checkpoint(mysql_setup,tmp_path):
    repo=mysql_setup[0];p,backup,_=production_fixture(repo,tmp_path)
    before=(backup.parent/'live_positions.json').read_bytes()
    with repo.engine.begin() as c:c.execute(text('UPDATE trades SET quantity=.0009 WHERE id=3081'))
    with pytest.raises(Blocked,match='BACKUP_NO_LONGER'):apply_production(repo,p,tmp_path,backup)
    assert (backup.parent/'live_positions.json').read_bytes()==before
    assert trade(repo)['status']=='OPEN'


def test_mysql_advisory_lock_blocks_import_without_json_changes(mysql_setup,tmp_path):
    repo=mysql_setup[0];p,backup,_=production_fixture(repo,tmp_path)
    before=(backup.parent/'live_positions.json').read_bytes()
    with repo.worker_lock() as held:
        assert held
        with pytest.raises(Blocked,match='LOCK_BUSY'):apply_production(repo,p,tmp_path,backup)
    assert (backup.parent/'live_positions.json').read_bytes()==before


def test_mysql_corrupt_local_sale_or_duplicate_order_is_not_a_valid_replay(mysql_setup,tmp_path):
    repo=mysql_setup[0];p,backup,_=production_fixture(repo,tmp_path)
    apply_production(repo,p,tmp_path,backup)
    with repo.engine.begin() as c:
        c.execute(text("UPDATE orders SET fee=.000001 WHERE side='SELL'"))
    with pytest.raises(Blocked,match='PERSISTENCE_CONFLICT'):apply_production(repo,p,tmp_path,backup)


@pytest.mark.parametrize('phase',['pending','final'])
def test_mysql_failure_between_json_copies_is_recoverable(mysql_setup,tmp_path,monkeypatch,phase):
    import json
    import utils.atomic_io as atomic
    repo=mysql_setup[0];p,backup,states=production_fixture(repo,tmp_path)
    real=atomic.atomic_write_text
    def fail_second(path,content,**kwargs):
        rows=json.loads(content)
        is_final=all(r['trade_id']!=3080 for r in rows)
        if path.name.endswith('.bak') and is_final==(phase=='final'):
            raise OSError('second-json-copy-injection')
        real(path,content,**kwargs)
    monkeypatch.setattr(atomic,'atomic_write_text',fail_second)
    with pytest.raises(OSError):apply_production(repo,p,tmp_path,backup)
    assert trade(repo)['status']==('CLOSED' if phase=='final' else 'OPEN')
    monkeypatch.setattr(atomic,'atomic_write_text',real)
    assert apply_production(repo,p,tmp_path,backup)['applied']==(phase=='pending')
    for suffix in ('live_positions.json','live_positions.json.bak'):
        assert json.loads((backup.parent/suffix).read_text())==[states[1]]


def test_mysql_unverified_backup_never_touches_json_or_database(mysql_setup,tmp_path):
    import json
    repo=mysql_setup[0];p,backup,_=production_fixture(repo,tmp_path)
    payload=json.loads(backup.read_text());payload.pop('restored_rows_sha256')
    backup.write_text(json.dumps(payload))
    before=(backup.parent/'live_positions.json').read_bytes()
    with pytest.raises(Blocked,match='RESTORED_BACKUP_REQUIRED'):apply_production(repo,p,tmp_path,backup)
    assert trade(repo)['status']=='OPEN'
    assert (backup.parent/'live_positions.json').read_bytes()==before


def test_mysql_two_maintenance_callers_cannot_apply_twice(mysql_setup,tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    repo=mysql_setup[0];p,backup,_=production_fixture(repo,tmp_path)
    barrier=Barrier(2)
    def run():
        barrier.wait(timeout=5)
        try:return apply_production(repo,p,tmp_path,backup)['applied']
        except Blocked as exc:
            assert str(exc) in ('WORKER_STARTUP_LOCK_BUSY','LEGACY_ACCOUNTING_LOCK_BUSY')
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs=[pool.submit(run) for _ in range(2)]
        assert [j.result(timeout=15) for j in jobs].count(True)==1
    with repo.engine.connect() as c:
        assert c.execute(text('SELECT COUNT(*) FROM orders')).scalar_one()==2
        assert c.execute(select(events.c.id)).all().__len__()==1
