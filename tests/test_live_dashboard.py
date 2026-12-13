from __future__ import annotations

import json
import asyncio
import httpx
import socket
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

import webapi.live_monitor as monitor
from webapi.app import create_app
from webapi.security import create_access_token


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    # Windows creates a loopback socketpair when constructing the event loop.
    # Construct it before denying connects; all HTTP uses ASGITransport below.
    loop = asyncio.new_event_loop()
    def blocked(*args, **kwargs):
        pytest.fail('Real network forbidden in dashboard tests')
    monkeypatch.setattr(socket.socket, 'connect', blocked)
    monkeypatch.setattr(socket.socket, 'connect_ex', blocked)
    monkeypatch.setattr(socket, 'create_connection', blocked)
    try:
        yield loop
    finally:
        loop.close()


@pytest.fixture
def fixture_reader(tmp_path, monkeypatch):
    (tmp_path / '.env').write_text('MAX_OPEN_POSITIONS=3\n', encoding='utf-8')
    (tmp_path / 'optimization/results').mkdir(parents=True)
    states = [{'trade_id': 3081, 'status': 'DUST', 'quantity': .00098726,
               'symbol': 'BNB/USDT', 'timeframe': '4h', 'strategy': 'Sma200RegimeGated', 'exit_pending': False}]
    (tmp_path / 'optimization/results/live_positions.json').write_text(json.dumps(states))
    reader = monitor.LiveDashboardReader(tmp_path)
    positions = [dict(id=3081, status='DUST', quantity=.00098726, entry_price=787.152,
                      symbol='BNB/USDT', timeframe='4h', strategy_name='Sma200RegimeGated', pnl=-.457207),
                 dict(id=3080, status='OPEN', quantity=.0038, entry_price=1868.32,
                      symbol='ETH/USDT', timeframe='15m', strategy_name='ClassicDonchianBreakout', pnl=None)]
    db = dict(at='2026-10-17T23:00:00+00:00', positions=positions, history=positions[:1],
              orders=[dict(id=170, trade_id=3081, fee_usdt=.00437953)], realized_pnl=-.457207, closed_candle=None)
    monkeypatch.setattr(reader, '_read_db', lambda *a, **k: db)
    monkeypatch.setattr(reader, '_read_account', lambda: ({'USDT': {'free': '28.25577283', 'locked': '0'},
                                                        'BNB': {'free': '.00129057', 'locked': '0'}}, '2026-10-17T23:00:00+00:00'))
    monkeypatch.setattr(monitor, 'process_snapshot', lambda root: {'worker': [], 'daemon': []})
    return reader, db


def test_realized_dust_and_legacy_are_not_active_capital(fixture_reader):
    reader, db = fixture_reader
    result = reader.snapshot()
    assert result['mode'] == 'LIVE' and result['read_only']
    assert result['system_state'] == 'STOPPED'
    assert result['open_positions'] == []
    assert [r['id'] for r in result['dust_positions']] == [3081]
    assert [r['id'] for r in result['preserved_positions']] == [3080]
    assert result['capital']['committed_open'] == 0
    assert result['capital']['tracked_cost_capital'] == 28.25577283
    assert result['capital']['dust_cost'] == pytest.approx(.777124)
    assert result['capital']['realized_pnl'] == -.457207
    assert result['capital']['unrealized_pnl'] is None
    assert 'DATABASE_URL' not in json.dumps(result)


def test_database_unavailable_is_not_zero(fixture_reader, monkeypatch):
    reader, _ = fixture_reader
    monkeypatch.setattr(reader, '_read_db', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('secret-dsn')))
    result = reader.snapshot()
    assert result['open_positions'] is None
    assert result['capital']['committed_open'] is None
    assert result['capital']['tracked_cost_capital'] is None
    assert 'secret-dsn' not in json.dumps(result)


def test_exchange_unavailable_is_not_historical_cash(fixture_reader, monkeypatch):
    reader, _ = fixture_reader
    monkeypatch.setattr(reader, '_read_account', lambda: (None, None))
    result = reader.snapshot()
    assert result['capital']['usdt_free'] is None
    assert result['capital']['tracked_cost_capital'] is None
    assert result['sources']['binance']['status'] == 'unavailable'


def test_auth_required_and_no_operational_endpoints(monkeypatch, offline):
    app = create_app(read_only=True)
    monkeypatch.setattr('webapi.live_routes.reader.snapshot', lambda: {'mode':'LIVE','read_only':True})
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
            assert (await client.get('/api/v1/dashboard')).status_code == 401
            headers = {'Authorization': 'Bearer ' + create_access_token('admin','administrator')}
            assert (await client.get('/api/v1/dashboard', headers=headers)).json()['mode'] == 'LIVE'
            assert 'database_url' not in (await client.get('/health')).text
            for path in ['/api/v1/orders', '/api/v1/config', '/api/v1/executions/start', '/api/v1/emergency-close']:
                assert (await client.post(path, json={}, headers=headers)).status_code in (404,405)
            assert (await client.get('/api/v1/jobs', headers=headers)).status_code == 404
            assert (await client.get('/health', headers={'host':'evil.example'})).status_code == 400
    offline.run_until_complete(check())
    methods = [(r.path, r.methods) for r in app.routes if hasattr(r,'methods')]
    assert all(not ({'POST','PUT','DELETE','PATCH'} & m) or path in {'/api/v1/auth/login','/api/v1/platform/start','/api/v1/auth/logout','/api/v1/auth/ws-ticket'} for path,m in methods)


def test_log_timestamps_are_brasilia_and_raw_errors_never_exposed(tmp_path):
    file = tmp_path / 'application.log'
    file.write_text('2026-10-17 20:45:35 | INFO     | execution.live_trading_service | MainProcess | [LIVE] BNB/USDT -> HOLD_NO_ACTIVE_POSITION\n'
                    '2026-10-17 20:45:36 | ERROR    | execution.live_trading_service | MainProcess | secret signed-url\n', encoding='utf-8')
    result = monitor.read_log_activity(file, {'worker':[{'started_at':'2026-10-17T23:45:00+00:00'}], 'daemon':[]}, datetime(2026,10,17,23,46,tzinfo=timezone.utc))
    assert result['worker_at'] == '2026-10-17T23:45:36+00:00'
    assert result['decision'] == 'HOLD_NO_ACTIVE_POSITION'
    assert 'secret' not in json.dumps(result)


def test_sql_queries_filter_live_and_history_period(monkeypatch):
    engine = create_engine('sqlite://')
    with engine.begin() as c:
        c.connection.driver_connection.create_function('UTC_TIMESTAMP',0,lambda:'2026-10-17 23:00:00')
        c.execute(text('CREATE TABLE trades (id INTEGER,symbol TEXT,strategy_name TEXT,timeframe TEXT,status TEXT,is_paper INTEGER,quantity FLOAT,entry_price FLOAT,stake_amount FLOAT,pnl FLOAT,total_fees_usdt FLOAT,fee_accounting_complete INTEGER,entry_time TEXT,exit_time TEXT,exit_price FLOAT,exit_reason TEXT)'))
        c.execute(text("INSERT INTO trades VALUES (3081,'BNB/USDT','Sma200RegimeGated','4h','DUST',0,.00098726,787.152,7.08,-.457207,.00969281,1,'2026-10-04',NULL,NULL,NULL),(9999,'BNB/USDT','Sma200RegimeGated','4h','CLOSED',1,1,100,100,999,1,1,'2026-10-04','2026-10-17',100,NULL)"))
        c.execute(text('CREATE TABLE orders (id INTEGER,trade_id INTEGER,exchange_order_id TEXT,symbol TEXT,side TEXT,status TEXT,quantity FLOAT,filled_quantity FLOAT,price FLOAT,fee FLOAT,fee_currency TEXT,fee_usdt FLOAT,fee_source TEXT,fee_conversion_price FLOAT,timestamp TEXT)'))
        c.execute(text('CREATE TABLE candles (symbol TEXT,timeframe TEXT,open_time TEXT)'))
    calls=[]
    class Connection:
        def __enter__(self):
            self.conn=engine.connect();return self
        def __exit__(self,*args):self.conn.close()
        def exec_driver_sql(self,sql):
            assert sql == 'SET SESSION TRANSACTION READ ONLY';calls.append(sql)
        def commit(self):self.conn.commit()
        def begin(self):return self.conn.begin()
        def execute(self,sql,*args):
            assert str(sql).startswith('SELECT ')
            calls.append(str(sql))
            return self.conn.execute(sql,*args)
    class Database:
        def connect(self):return Connection()
    reader=monitor.LiveDashboardReader()
    monkeypatch.setattr(reader,'_database',lambda:Database())
    data=reader._read_db('Sma200RegimeGated','BNB/USDT','4h')
    assert data['realized_pnl'] == -.457207
    assert [r['id'] for r in data['history']] == [3081]
    assert calls[0] == 'SET SESSION TRANSACTION READ ONLY'
    assert all('is_paper=0' in s for s in calls if 'FROM trades' in s)
    engine.dispose()


def test_process_scan_excludes_shell_parent(tmp_path, monkeypatch):
    class Process:
        def __init__(self, pid, name):
            self.info={'pid':pid,'name':name,'cmdline':['python.exe','main.py','market-data-daemon'],'create_time':1}
        def cwd(self):return str(tmp_path)
    monkeypatch.setattr(monitor.psutil,'process_iter',lambda fields:[Process(2264,'powershell.exe'),Process(17832,'python.exe')])
    result=monitor.process_snapshot(tmp_path)
    assert [p['pid'] for p in result['daemon']] == [17832]


def test_shared_exchange_log_is_not_proof_of_worker_health(tmp_path):
    file=tmp_path/'app.log'
    file.write_text('2026-10-17 20:48:00 | INFO | exchange.binance_client | MainProcess | fetch_ohlcv - symbol=BNB/USDT\n')
    result=monitor.read_log_activity(file,{'worker':[{'started_at':'2026-10-17T23:45:00+00:00'}],'daemon':[]},datetime(2026,10,17,23,48,tzinfo=timezone.utc))
    assert result['worker_at'] is None
    assert result['state_at'] is None


def test_binance_cache_uses_isolated_reads_and_discards_failed_balance(monkeypatch):
    reader=monitor.LiveDashboardReader()
    now=[0.0]
    calls=[]
    monkeypatch.setattr(monitor,'monotonic',lambda:now[0])
    monkeypatch.setattr(monitor,'_load_project_env',lambda path:{'BINANCE_API_KEY':'fixture-key','BINANCE_API_SECRET':'fixture-secret'})
    class Client:
        def __init__(self,*args,**kwargs):pass
        def fetch_account(self):
            calls.append('account')
            if now[0] > 30:raise RuntimeError('secret signed URL')
            return {'balances':[{'asset':'USDT','free':'28.25','locked':'0'},{'asset':'BNB','free':'.001','locked':'0'}]}
        def fetch_bnb_usdt_open_orders(self):calls.append('openOrders');return []
        def close(self):calls.append('close')
    monkeypatch.setattr(monitor,'BinanceSpotReadOnlyAuditClient',Client)
    first=reader._read_account()
    assert first[0]['USDT']['free']=='28.25'
    assert reader._read_account()==first
    assert calls==['account','openOrders','close']
    now[0]=31
    assert reader._read_account()==(None,None)
    assert reader._open_orders is None


def test_brl_quote_public_cache_and_no_stale_rate(monkeypatch):
    import webapi.brl_quote as fx
    clock=[0.0]
    calls=[]
    monkeypatch.setattr(fx,'_cached',None)
    monkeypatch.setattr(fx,'_until',0)
    monkeypatch.setattr(fx,'monotonic',lambda:clock[0])
    class Response:
        status_code=200
        url='https://api.binance.com/api/v3/ticker/price?symbol=USDTBRL'
        def json(self):return {'symbol':'USDTBRL','price':'5.0793'}
    class Session:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def get(self,url,**kwargs):
            assert url=='https://api.binance.com/api/v3/ticker/price'
            assert kwargs['params']=={'symbol':'USDTBRL'}
            assert kwargs['allow_redirects'] is False
            assert 'headers' not in kwargs
            assert self.trust_env is False
            calls.append(url)
            if clock[0]>60:raise RuntimeError('private details must not leak')
            return Response()
    monkeypatch.setattr(fx.requests,'Session',Session)
    assert fx.get_brl_quote()['rate']==5.0793
    assert fx.get_brl_quote()['rate']==5.0793
    assert len(calls)==1
    clock[0]=61
    failed=fx.get_brl_quote()
    assert failed['rate'] is None and failed['at'] is None
    assert 'private' not in json.dumps(failed)


@pytest.mark.parametrize('price',['0','-1','NaN','Infinity','bad'])
def test_brl_quote_rejects_invalid_prices(monkeypatch,price):
    import webapi.brl_quote as fx
    monkeypatch.setattr(fx,'_cached',None)
    class Response:
        status_code=200
        url='https://api.binance.com/api/v3/ticker/price'
        def json(self):return {'symbol':'USDTBRL','price':price}
    class Session:
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def get(self,*a,**k):return Response()
    monkeypatch.setattr(fx.requests,'Session',Session)
    assert fx.get_brl_quote()['rate'] is None


def test_brl_quote_requires_authentication(offline):
    app = create_app(read_only=True)
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
            assert (await client.get('/api/v1/live/brl-quote')).status_code == 401
    offline.run_until_complete(check())


@pytest.mark.parametrize('side,quantity,price,fee,expected',[
    ('BUY', .007, 787.15, .00413254, 5.51418254),
    ('SELL', .008, 731.14, .00437953, 5.84474047),
])
def test_transaction_costs_use_only_fills_and_preserve_input(side,quantity,price,fee,expected):
    from webapi.transaction_costs import transaction_costs
    original={'symbol':'BNB/USDT','side':side,'filled_quantity':quantity,'quantity':99,
              'price':price,'fee_usdt':fee,'fee_currency':'BNB','fee':.00000599}
    before=dict(original)
    result=transaction_costs(original)
    assert original==before
    assert result['executed_value_usdt']==pytest.approx(quantity*price)
    key='buy_cost_equivalent_usdt' if side=='BUY' else 'sell_proceeds_equivalent_usdt'
    assert result[key]==pytest.approx(expected)
    assert result['conversion_charge_usdt'] is None


def test_transaction_costs_do_not_invent_missing_fees_or_requested_fill():
    from webapi.transaction_costs import transaction_costs
    result=transaction_costs({'symbol':'BNB/USDT','side':'BUY','filled_quantity':.01,
                              'price':700,'fee_usdt':None})
    assert result['executed_value_usdt']==7
    assert result['buy_cost_equivalent_usdt'] is None
    result=transaction_costs({'symbol':'BNB/USDT','side':'BUY','filled_quantity':0,
                              'quantity':10,'price':700,'fee_usdt':0})
    assert result['executed_value_usdt']==0
    assert result['buy_cost_equivalent_usdt']==0


def test_transaction_costs_do_not_treat_other_quote_as_usdt():
    from webapi.transaction_costs import transaction_costs
    result=transaction_costs({'symbol':'BNB/BRL','side':'BUY','filled_quantity':1,
                              'price':700,'fee_usdt':1})
    assert result['executed_value_usdt'] is None
    assert result['buy_cost_equivalent_usdt'] is None


@pytest.mark.parametrize('price,sma,old,adx,expected', [
    (110,100,90,25,[True,True,True]),
    (110,100,90,19,[True,True,False]),
    (90,100,110,25,[False,False,True]),
    (110,float('nan'),90,float('nan'),[None,None,None]),
])
def test_engine_observes_existing_values_without_recalculating(price,sma,old,adx,expected):
    import pandas as pd
    from monitoring.live_diagnostics import evaluation
    class Strategy:
        name='Sma200RegimeGated'
        _slope_lookback=20
        _adx_threshold=20
        def calculate(self, *args): pytest.fail('Must not recalculate')
        def entry_signal(self, *args): pytest.fail('Must not generate signals')
    frame=pd.DataFrame({'close':[price]*21,'sma':[old]*20+[sma], 'adx':[adx]*21,
                        'regime_bull':[False]*21},index=pd.date_range('2026-01-01',periods=21,freq='4h',tz='UTC'))
    result=evaluation(Strategy(),frame,symbol='BNB/USDT',timeframe='4h',version='v1',signal='HOLD')
    assert [c['passed'] for c in result['entry_conditions']] == expected
    assert result['signal']=='HOLD'
    json.dumps(result,allow_nan=False)


def test_engine_history_retained_when_worker_stopped(tmp_path):
    import pandas as pd
    from monitoring.live_diagnostics import record_evaluation
    class Strategy: name='OtherStrategy'
    frame=pd.DataFrame({'close':[100]}, index=pd.date_range('2026-01-01',periods=1,tz='UTC'))
    for i in range(205):
        record_evaluation(tmp_path,Strategy(),frame,symbol='BNB/USDT',timeframe='4h',version='v1',signal='BUY')
    reader=monitor.LiveDashboardReader(tmp_path)
    result=reader.diagnostics(strategy='OtherStrategy')
    assert len(result['history'])==200 and result['latest']['signal']=='BUY'
    assert result['historical'] is True
    assert reader.diagnostics(symbol='ETH/USDT',strategy='OtherStrategy')['latest'] is None
    (tmp_path/'optimization/results/live_engine_diagnostics.json').write_text('{broken')
    assert reader.diagnostics()['latest'] is None


def test_instrumentation_failure_is_isolated(tmp_path, monkeypatch):
    import pandas as pd
    import monitoring.live_diagnostics as diagnostic
    monkeypatch.setattr(diagnostic,'evaluation',lambda *a,**k: (_ for _ in ()).throw(RuntimeError('disk unavailable')))
    assert diagnostic.record_evaluation(tmp_path,object(),pd.DataFrame()) is None


def test_exit_diagnostic_observes_stop_takeprofit_and_regime():
    import pandas as pd
    from types import SimpleNamespace
    from monitoring.live_diagnostics import evaluation
    frame=pd.DataFrame({'close':[80]*21,'sma':[100]*21,'adx':[10]*21,'regime_bull':[False]*21},index=pd.date_range('2026-01-01',periods=21,freq='4h',tz='UTC'))
    strategy=SimpleNamespace(name='Sma200RegimeGated')
    position=SimpleNamespace(stop_loss=90,take_profit=150,status='OPEN',trade_id=42,exit_pending=True)
    result=evaluation(strategy,frame,symbol='BNB/USDT',timeframe='4h',version='v1',signal='SELL',position=position,reason='stop_loss')
    assert [r['passed'] for r in result['exit_conditions']]==[True,False,True]
    assert result['signal']=='SELL' and result['reason']=='stop_loss'
    assert result['exit_pending']


@pytest.mark.parametrize('processes,at,expected', [([],None,'STOPPED'),
    ([{'pid':1,'started_at':'2026-01-01T00:00:00+00:00'}],None,'UNKNOWN'),
    ([{'pid':1,'started_at':'2026-01-01T00:00:00+00:00'}],'2026-01-01T00:00:00+00:00','STALE'),
    ([{'pid':1,'started_at':'2026-01-01T00:00:00+00:00'},{'pid':2,'started_at':'2026-01-01T00:00:00+00:00'}],None,'ERROR')])
def test_operational_services_do_not_infer_health(tmp_path,monkeypatch,processes,at,expected):
    monkeypatch.setattr(monitor,'process_snapshot',lambda root:{'worker':processes,'daemon':[]})
    monkeypatch.setattr(monitor,'read_log_activity',lambda *a:{'worker_at':at,'daemon_at':None,'worker_last_known':at,'daemon_last_known':None,'errors':[]})
    result=monitor.LiveDashboardReader(tmp_path).operational()
    assert result['services'][0]['state']==expected
    assert result['standby'] is None


def test_operational_recent_worker_and_discovery_failure(tmp_path,monkeypatch):
    monkeypatch.setattr(monitor,'process_snapshot',lambda root:{'worker':[{'pid':1,'started_at':'2026-01-01T00:00:00+00:00'}],'daemon':[]})
    at=datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(monitor,'read_log_activity',lambda *a:{'worker_at':at,'daemon_at':None,'worker_last_known':at,'daemon_last_known':None,'errors':[]})
    reader=monitor.LiveDashboardReader(tmp_path)
    assert reader.operational()['services'][0]['state']=='RUNNING'
    monkeypatch.setattr(monitor,'process_snapshot',lambda root: (_ for _ in ()).throw(OSError()))
    assert reader.operational()['services'][0]['state']=='UNKNOWN'


def test_historical_decisions_survive_worker_stop(tmp_path):
    path=tmp_path/'app.log'
    path.write_text('2026-01-01 00:00:00 | INFO | execution.live_trading_service | MainProcess | Sinal gerado - symbol=BNB/USDT strategy=Sma200RegimeGated signal=HOLD score=0 price=100 reason=no_entry\n')
    result=monitor.read_log_activity(path,{'worker':[],'daemon':[]},datetime.now(timezone.utc))
    assert result['worker_at'] is None
    assert result['signal']['signal']=='HOLD'
    assert result['signal_at']=='2026-01-01T03:00:00+00:00'


@pytest.mark.parametrize('opened_delta,expected_state',[(1,'CLOSED'),(0,'OPEN')])
def test_market_candles_readonly_cached_inventory(tmp_path,monkeypatch,opened_delta,expected_state):
    from datetime import timedelta
    engine=create_engine('sqlite://')
    now=datetime.now(timezone.utc).replace(tzinfo=None)
    opened=now-timedelta(hours=4*opened_delta)
    with engine.begin() as c:
        c.execute(text('CREATE TABLE candles (symbol TEXT,timeframe TEXT,open_time TIMESTAMP,close_time TIMESTAMP,open FLOAT,high FLOAT,low FLOAT,close FLOAT,volume FLOAT,created_at TIMESTAMP)'))
        for stamp in [opened,opened-timedelta(hours=8)]:
            c.execute(text('INSERT INTO candles VALUES (:symbol,:timeframe,:opened,NULL,100,110,90,105,1,:created)'),{'symbol':'BNB/USDT','timeframe':'4h','opened':stamp,'created':now})
    calls=[]
    class Connection:
        def __enter__(self): self.conn=engine.connect(); return self
        def __exit__(self,*args): self.conn.close()
        def exec_driver_sql(self,sql): assert sql=='SET SESSION TRANSACTION READ ONLY'
        def commit(self): self.conn.commit()
        def begin(self): return self.conn.begin()
        def execute(self,sql,*args):
            assert str(sql).startswith('SELECT ')
            calls.append(str(sql))
            return self.conn.execute(sql,*args)
    class Database:
        def connect(self): return Connection()
    reader=monitor.LiveDashboardReader(tmp_path)
    monkeypatch.setattr(reader,'_database',lambda:Database())
    result=reader.market()
    assert result['inventory']['count']==2
    assert result['latest']['state']==expected_state
    assert result['gaps_in_recent_sample']==1
    reader.market()
    assert len([sql for sql in calls if 'COUNT(*)' in sql])==1
    assert len([sql for sql in calls if 'LIMIT 2000' in sql])==2
    assert reader.market('ETH/USDT')['latest'] is None
    with pytest.raises(ValueError): reader.market(timeframe='invalid')
    engine.dispose()


def test_observability_endpoints_auth_and_safe_failure(monkeypatch,offline):
    app=create_app(read_only=True)
    monkeypatch.setattr('webapi.live_routes.reader.market',lambda *a: (_ for _ in ()).throw(RuntimeError('secret')))
    monkeypatch.setattr('webapi.live_routes.reader.diagnostics',lambda *a:{'latest':None,'history':[]})
    monkeypatch.setattr('webapi.live_routes.reader.operational',lambda:{'services':[]})
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://testserver') as client:
            for path in ['/live/market','/live/engine','/live/services']:
                assert (await client.get('/api/v1'+path)).status_code==401
            headers={'Authorization':'Bearer '+create_access_token('admin','administrator')}
            response=await client.get('/api/v1/live/market',headers=headers)
            assert response.status_code==503 and 'secret' not in response.text
            assert (await client.get('/api/v1/live/engine',headers=headers)).json()['latest'] is None
            assert (await client.get('/api/v1/live/services',headers=headers)).status_code==200
    offline.run_until_complete(check())


def test_historical_block_events_are_structured_and_sanitized(tmp_path):
    path=tmp_path/'app.log'
    path.write_text('2026-01-01 00:00:00 | WARNING | execution.live_trading_service | MainProcess | SELL_BLOCKED trade_id=3081 symbol=BNB/USDT qty=0.001 reason=STALE_CLOSED_CANDLE\n'
                    '2026-01-01 00:00:01 | WARNING | execution.live_trading_service | MainProcess | secret signed-url\n')
    result=monitor.read_log_activity(path,{'worker':[],'daemon':[]},datetime.now(timezone.utc))
    assert len(result['events'])==1
    assert 'STALE_CLOSED_CANDLE' in result['events'][0]['detail']
    assert 'secret' not in json.dumps(result)


def test_current_pending_fences_are_readonly_projection(fixture_reader):
    reader,db=fixture_reader
    path=reader.root/'optimization/results/live_positions.json'
    states=json.loads(path.read_text())
    states[0]['manual_close_pending']='fixture-fence'
    path.write_text(json.dumps(states))
    before=path.read_bytes()
    result=reader.snapshot()
    assert result['operational_blocks'][0]['state']=='BLOCKED'
    assert result['system_state']=='BLOCKED'
    assert result['dust_positions'][0]['reconciliation']=='MATCH'
    assert path.read_bytes()==before
    assert 'reconciliation' not in db['positions'][0]


def test_errors_group_categories_without_claiming_current_failure(tmp_path):
    path=tmp_path/'app.log'
    path.write_text('2026-11-02 14:07:42 | ERROR | execution.live_trading_service | MainProcess | [LIVE] BUY bloqueado: saldo BNB/USDT nao rastreado na Binance above limit\n'
                    '2026-11-02 14:12:49 | ERROR | execution.live_trading_service | MainProcess | [LIVE] BUY bloqueado: saldo BNB/USDT nao rastreado na Binance secret-url\n'
                    '2026-11-02 14:12:52 | ERROR | execution.live_trading_service | MainProcess | private exception secret-url\n',encoding='utf-8')
    result=monitor.read_log_activity(path,{'worker':[],'daemon':[]},datetime(2026,11,3,12,tzinfo=timezone.utc))
    assert len(result['errors'])==2
    blocked=result['errors'][0]
    assert blocked['code']=='UNTRACKED_BALANCE_BLOCK'
    assert blocked['count']==2
    assert blocked['first_at']=='2026-11-02T17:07:42+00:00'
    assert blocked['at']=='2026-11-02T17:12:49+00:00'
    assert all(e['historical'] and e['provenance']=='UNVERIFIED' for e in result['errors'])
    assert result['worker_at'] is None
    assert 'secret-url' not in json.dumps(result)


def test_pytest_logger_writes_outside_operational_log():
    import time
    from config.settings import settings
    from logging_service.logger_manager import get_logger, get_logging_status
    logger=get_logger('test.dashboard.logging_isolation')
    destination=Path(get_logging_status()['log_dir']).resolve()
    assert destination != (monitor.ROOT/'logs').resolve()
    assert settings.logging.log_dir.resolve() != (monitor.ROOT/'logs').resolve()
    marker='dashboard-test-log-isolation-marker'
    logger.error(marker)
    for _ in range(100):
        path=destination/'application.log'
        if path.exists() and marker in path.read_text(encoding='utf-8'):
            break
        time.sleep(.01)
    else:
        pytest.fail('Test logger did not write to its isolated destination')
