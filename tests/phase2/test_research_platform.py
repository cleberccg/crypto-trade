from datetime import datetime,timedelta,timezone
from decimal import Decimal,ROUND_DOWN
import copy,hashlib,json,secrets
from pathlib import Path
import jwt,pandas as pd,pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text
from research_platform.auth import REQUIRED
from research_platform.migration import fixture,migrate,MigrationError,convert
from research_platform.multiasset import CurrencyGraph,CurrencyLedger,Quote,MarketCosts,ConversionUnavailable,point_in_time
from research_platform.lake import Lake
from research_protocol.data_quality import dataset_hash
from simulation.engine import simulate,SimulationCancelled
D=Decimal;NOW=datetime(2026,12,13,12,tzinfo=timezone.utc)

def test_migration_exact_and_idempotent(migrator,tmp_path):
    one=migrate(migrator,fixture(),tmp_path)
    two=migrate(migrator,fixture(),tmp_path)
    assert one['tables']==two['tables'] and not one['financially_trusted']
    assert D(one['tables']['positions']['numeric_totals']['pnl'])==D('-0.4572072923183441')
    assert one['tables']['positions']['foreign_keys_valid']

def test_migration_mismatch_does_not_overwrite(migrator,tmp_path):
    changed=fixture();changed['tables']['positions']['rows'][0]['quantity']='1'
    with pytest.raises(MigrationError,match='DIVERGENCE'):migrate(migrator,changed,tmp_path)
    with migrator.connect() as c:assert c.execute(text('SELECT quantity FROM legacy_fixture.positions WHERE id=3081')).scalar()==D('0.000987260020337998')

@pytest.mark.parametrize('value,kind',[(.1,'numeric'),('1.0000000000000000001','numeric'),('2026-12-13T00:00:00','timestamp'),('yes','boolean')])
def test_migration_precision_and_time_fail_closed(value,kind):
    with pytest.raises((MigrationError,ValueError)):convert(value,kind)

def test_migration_duplicate_rejected(migrator,tmp_path):
    f=fixture();f['tables']['positions']['rows']*=2
    with pytest.raises(MigrationError,match='DUPLICATE'):migrate(migrator,f,tmp_path)

def test_backup_corruption_rejected(migrator,tmp_path):
    migrate(migrator,fixture(),tmp_path)
    next(tmp_path.glob('*.gz')).write_bytes(b'corrupt')
    with pytest.raises(Exception):migrate(migrator,fixture(),tmp_path)

def test_auth_wrong_password_revocation_and_roles(auth,identity,migrator):
    user,password=identity
    with pytest.raises(HTTPException) as err:auth.login(user['username'],'wrong','test-origin-'+user['username'])
    assert err.value.status_code==401
    response=auth.login(user['username'],password,'test-origin-'+user['username']);token=response['access_token'];decoded=auth.decode(token)
    assert decoded['role']=='researcher';auth.revoke(decoded)
    with pytest.raises(HTTPException):auth.decode(token)
    token=auth.issue(user)['access_token']
    with migrator.begin() as c:c.execute(text('UPDATE research.users SET role=\'viewer\',version=version+1 WHERE id=:id'),{'id':user['id']})
    with pytest.raises(HTTPException):auth.decode(token)

@pytest.mark.parametrize('claim',REQUIRED)
def test_jwt_claim_required(auth,identity,claim):
    user,_=identity;token=auth.issue(user)['access_token'];payload=jwt.decode(token,auth.key,algorithms=['HS256'],audience='cryptotrade-research-only');payload.pop(claim)
    with pytest.raises(HTTPException):auth.decode(jwt.encode(payload,auth.key,algorithm='HS256'))

def test_rate_limit_account_and_origin(auth,identity):
    user,password=identity;origin='limiter-'+user['username']
    for _ in range(3):
        with pytest.raises(HTTPException) as err:auth.login(user['username'],'wrong',origin)
        assert err.value.status_code==401
    with pytest.raises(HTTPException) as err:auth.login(user['username'],password,'other-'+origin)
    assert err.value.status_code==429

def test_runtime_app_role_minimum_privileges(app_engine):
    with app_engine.connect() as c:
        row=c.execute(text('SELECT rolsuper,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=current_user')).one()
        assert tuple(row)==(False,False,False)
        assert c.execute(text("SELECT has_table_privilege(current_user,'research.users','UPDATE')")).scalar() is False
        assert c.execute(text("SELECT has_schema_privilege(current_user,'research','CREATE')")).scalar() is False

class DummyLake:
    catalog={}
    def datasets(self):return []
class DummyJobs:
    def __init__(self,*args):pass

def test_api_boundary_auth_and_origin(app_engine,auth,identity):
    from research_platform.app import create_app
    app=create_app(app_engine,DummyLake(),DummyJobs);app.state.auth=auth
    client=TestClient(app,client=('127.0.0.1',1234));user,_=identity
    token=auth.issue(user)['access_token'];headers={'Authorization':'Bearer '+token}
    assert client.get('/health').json()['live_enabled'] is False
    assert client.get('/api/v2/me').status_code==401
    assert client.get('/api/v2/me',headers=headers).status_code==200
    assert client.get('/api/v2/me',headers={**headers,'Origin':'https://evil.example'}).status_code==403
    for path in ['/api/v2/live/start','/api/v2/paper/start','/api/v2/orders','/api/v2/platform/start']:
        assert client.post(path,headers=headers,json={}).status_code==403
    assert client.get('/api/v1/mock/jobs',headers=headers).status_code==404

def test_multicurrency_no_future_stale_or_stablecoin_assumption():
    graph=CurrencyGraph([Quote('USDT','BRL',D('5'),D('5.02'),NOW,'fixture'),Quote('EUR','BRL',D('6'),D('6.02'),NOW,'fixture')])
    result=graph.convert(D('10'),'USDT','EUR',NOW,fee=D(0))
    assert result['amount']==(D('50')/D('6.02')).quantize(D('0.000000000000000001'),rounding=ROUND_DOWN) and result['route']==['USDT','BRL','EUR']
    with pytest.raises(ConversionUnavailable):graph.convert(D(1),'USDT','USD',NOW)
    with pytest.raises(ConversionUnavailable):graph.convert(D(1),'USDT','BRL',NOW-timedelta(seconds=1))
    with pytest.raises(ConversionUnavailable):graph.convert(D(1),'USDT','BRL',NOW+timedelta(hours=1))

def test_currency_ledger_idempotent_dividends_and_no_double_spend():
    ledger=CurrencyLedger({'USD':'10'})
    assert ledger.apply('dividend-1','USD','0.123456789012345678',NOW,NOW,'dividend')
    assert not ledger.apply('dividend-1','USD','0.123456789012345678',NOW,NOW,'dividend')
    assert ledger.balances['USD']==D('10.123456789012345678')
    with pytest.raises(ValueError):ledger.apply('dividend-1','USD','1',NOW,NOW,'dividend')
    with pytest.raises(ValueError):ledger.apply('spend','USD','-11',NOW,NOW,'withdraw')
    with pytest.raises(ValueError):ledger.apply('future','USD','1',NOW+timedelta(days=1),NOW,'dividend')

def test_minimum_securities_costs():
    assert MarketCosts.securities_platform_fee(D('17.82128608'))==D('.35')
    assert MarketCosts.securities_platform_fee(D('400'))==D('.40')
    assert MarketCosts.securities_platform_fee(D('350.01'))==D('.36')

def test_point_in_time_requires_publication_and_available_time():
    data=[{'reference_at':NOW,'available_at':NOW,'published_at':None,'value':1},{'reference_at':NOW,'available_at':NOW+timedelta(days=1),'published_at':NOW,'value':2}]
    assert point_in_time(data,NOW) is None
    data.append({'reference_at':NOW-timedelta(days=1),'available_at':NOW,'published_at':NOW,'value':3})
    assert point_in_time(data,NOW)['value']==3

def sample_frame():
    index=pd.date_range('2020-01-01',periods=250,freq='D',tz='UTC')
    return pd.DataFrame({'open':100.,'high':102.,'low':99.,'close':101.,'volume':1000.},index=index).rename_axis('open_time')

def test_cancellation_is_cooperative_without_external_side_effects():
    frame=sample_frame()
    with pytest.raises(SimulationCancelled):simulate(frame,pd.Series(1.,index=frame.index),cancel_check=lambda:True)

def test_catalog_uses_logical_not_parquet_file_hash(tmp_path):
    frame=sample_frame();(tmp_path/'data/historical').mkdir(parents=True);(tmp_path/'docs/recovery/evidence').mkdir(parents=True)
    file=tmp_path/'data/historical/BTCUSDT_1d.parquet';frame.to_parquet(file)
    entry={'symbol':'BTCUSDT','timeframe':'1d','sha256':dataset_hash(frame)}
    (tmp_path/'docs/recovery/evidence/dataset_catalog.json').write_text(json.dumps({'datasets':{'BTCUSDT|1d':entry}}))
    lake=Lake(tmp_path);assert lake.verify('BTCUSDT','1d')
    frame.iloc[0,0]=99.5;frame.to_parquet(file)
    assert lake.verify('BTCUSDT','1d') is False
from research_platform.rotation import monthly_targets,simulate_rotation
from research_platform.regimes import features

def test_regimes_and_rotation_prefix_invariance():
    frame=sample_frame();frame['close']=range(100,350)
    pd.testing.assert_frame_equal(features(frame).iloc[:230],features(frame.iloc[:230]))
    close=frame[['close']].rename(columns={'close':'TEST'})
    target=monthly_targets(close,1)
    prefix=monthly_targets(close.iloc[:230],1)
    # Last available row may be treated as end boundary but cannot execute within prefix.
    pd.testing.assert_frame_equal(target.iloc[:229],prefix.iloc[:229])

def test_rotation_exact_cash_next_open_minimum_and_no_reuse():
    index=pd.date_range('2020-01-01',periods=3,tz='UTC')
    prices=pd.DataFrame({'A':[10.,10.,10.],'B':[10.,10.,10.]},index=index)
    target=pd.DataFrame([[.5,.5],[0.,0.],[float('nan'),float('nan')]],index=index,columns=prices.columns)
    filters={s:{'step':'0.01','minimum':'5'} for s in prices}
    result,equity=simulate_rotation(prices,prices,target,filters,capital=D('20'))
    assert equity.iloc[0]==20 # no same-close fill
    assert result['fills']==4 and D(result['fees'])>0
    assert D(result['capital_final'])<20
    assert D(result['net_profit'])==D(result['realized_pnl'])+D(result['unrealized_pnl'])
    small,_=simulate_rotation(prices,prices,target,filters,capital=D('5'))
    assert small['fills']==0 and small['rejected_orders']==2 and D(small['capital_final'])==D('5')
    bad=target.copy();bad.iloc[0]=[1.,1.]
    with pytest.raises(ValueError,match='leverage'):simulate_rotation(prices,prices,bad,filters)

def test_cancel_cannot_overwrite_concurrent_terminal_status(identity,app_engine):
    import threading,uuid
    from research_platform.jobs import Jobs
    user,_=identity;job_id=uuid.uuid4().hex
    with app_engine.begin() as c:c.execute(text("INSERT INTO research.experiments(id,user_id,strategy,symbol,timeframe,status,config) VALUES (:id,:u,'cash','TEST','1d','RUNNING','{}'::jsonb)"),{'id':job_id,'u':user['id']})
    class TerminalDuringSignal:
        def set(self):
            with app_engine.begin() as c:c.execute(text("UPDATE research.experiments SET status='CANCELLED' WHERE id=:id"),{'id':job_id})
    jobs=Jobs.__new__(Jobs);jobs.engine=app_engine;jobs.lock=threading.Lock();jobs.events={job_id:TerminalDuringSignal()}
    jobs.cancel(job_id,user)
    with app_engine.connect() as c:assert c.execute(text('SELECT status FROM research.experiments WHERE id=:id'),{'id':job_id}).scalar()=='CANCELLED'
    with pytest.raises(ValueError):jobs.cancel(job_id,{'id':-1,'role':'viewer'})

def test_economic_admission_never_approves_missing_evidence_or_execution():
    from research_platform.opportunities import assess,select
    candidate={'id':'synthetic','research_eligible':True,'minimum_capital':'5','operationally_feasible':True,'metrics':{'profit_factor':1.5,'sharpe':1.2,'max_drawdown':.10,'expectancy':.1}}
    assert assess(candidate,20)['classification']=='INSUFFICIENT_DATA'
    for key in ['quality_valid','causal_execution_verified','independent_oos_positive','robust_costs_2x','parameter_stability','statistical_evidence_sufficient','risk_adjusted_benchmark_advantage','historical_filters_valid','capital_conservation_verified','selector_validated']:candidate[key]=True
    approved=assess(candidate,20)
    assert approved['classification']=='ECONOMIC_GO_RESEARCH_ONLY' and approved['financial_execution_authorized'] is False
    assert assess(candidate,2)['classification']=='INSUFFICIENT_CAPITAL'
    candidate['metrics']['max_drawdown']=.8
    result=select([candidate],20)
    assert result['remain_in_cash'] and not result['items'] and not result['execution_authorized']
    assert result['evaluated'][0]['classification']=='ECONOMIC_NO_GO'

def test_research_settings_fail_closed(tmp_path,monkeypatch):
    from research_platform import config
    monkeypatch.setattr(config,'PRIVATE',tmp_path)
    monkeypatch.delenv('RESEARCH_MODE',raising=False)
    with pytest.raises(RuntimeError):config.Settings.load()
    monkeypatch.setenv('RESEARCH_MODE','1')
    with pytest.raises(FileNotFoundError):config.Settings.load()
    (tmp_path/'config.json').write_text(json.dumps({'username':'synthetic','jwt_secret':'0'*64}))
    with pytest.raises(RuntimeError):config.Settings.load()
    (tmp_path/'config.json').write_text(json.dumps({'username':'synthetic','jwt_secret':'invalid'}))
    with pytest.raises((RuntimeError,ValueError)):config.Settings.load()

def test_code_provenance_records_sources_without_subprocess():
    from research_platform.provenance import code_provenance
    value=code_provenance()
    assert len(value['commit'])==40 and len(value['source_sha256'])==5
    assert all(len(v)==64 for v in value['source_sha256'].values())
