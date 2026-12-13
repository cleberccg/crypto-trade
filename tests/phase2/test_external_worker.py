"""External PG research worker using only synthetic user-scoped rows and frames."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import threading,json,pytest
from datetime import datetime,timezone
import pandas as pd
from sqlalchemy import text
from research_platform.jobs import Jobs
from research_platform.worker import Worker,DatabaseCancellation

@pytest.fixture(autouse=True)
def synthetic_public_filters(migrator):
    snapshot={'symbol':'TESTUSDT','baseAsset':'TEST','quoteAsset':'USDT','status':'TRADING','orderTypes':['MARKET','LIMIT'],'baseAssetPrecision':8,'quoteAssetPrecision':8,'filters':[{'filterType':'PRICE_FILTER','minPrice':'0.01','maxPrice':'100000000','tickSize':'0.01'},{'filterType':'LOT_SIZE','minQty':'0.0001','maxQty':'1000000','stepSize':'0.0001'},{'filterType':'MIN_NOTIONAL','minNotional':'5','applyToMarket':True,'avgPriceMins':0}]}
    with migrator.begin() as c:
        c.execute(text("INSERT INTO research.instruments VALUES ('TESTUSDT','TEST','USDT','SYNTHETIC','SYNTHETIC','TRADING',CAST(:metadata AS jsonb),:at)"),{'metadata':json.dumps({'exchange_info':snapshot}),'at':datetime.now(timezone.utc)})
    yield
    with migrator.begin() as c:c.execute(text("DELETE FROM research.instruments WHERE symbol='TESTUSDT'"))

class SyntheticLake:
    catalog={'TESTUSDT|1d':{'sha256':'0'*64,'quality_flags':[]}}
    def verify(self,*args):return True
    def frame(self,*args,**kwargs):
        return pd.DataFrame({'open':10.,'high':12.,'low':9.,'close':11.,'volume':10000.},index=pd.date_range('2020-01-01',periods=250,freq='D',tz='UTC'))

def config():return {'strategy':'cash','symbol':'TESTUSDT','timeframe':'1d','start':'2020-01-01','end':'2020-12-31','capital':'20','lookback':200,'fee_bps':'10','spread_bps':'2','slippage_bps':'3','cost_multiplier':'1','latency_bars':1}

def test_api_external_queue_does_not_reset_other_jobs_or_spawn_thread_pool(identity,app_engine):
    user,_=identity;api=Jobs(app_engine,SyntheticLake(),external=True)
    job=api.submit(user,config());assert api.pool is None
    another=Jobs(app_engine,SyntheticLake(),external=True)
    with app_engine.connect() as c:
        row=c.execute(text('SELECT status,config FROM research.experiments WHERE id=:id'),{'id':job}).mappings().one()
    assert row['status']=='QUEUED' and row['config']['dataset_sha256']=='0'*64
    assert 'code_provenance' in row['config']

def test_two_claims_are_distinct_and_scoped(identity,app_engine):
    user,_=identity;worker=Worker(app_engine,SyntheticLake())
    ids={worker.jobs.submit(user,config()),worker.jobs.submit(user,config())}
    with app_engine.connect() as c:
        memory=c.execute(text('SELECT config FROM research.experiments WHERE id IN :ids').bindparams(__import__('sqlalchemy').bindparam('ids',expanding=True)),{'ids':tuple(ids)}).scalars().all()
    assert sorted(v['research_memory']['matching_count'] for v in memory)==[0,1]
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs=list(pool.map(lambda _:worker.claim(user['id']),range(2)))
    assert {v['id'] for v in jobs}==ids
    assert worker.claim(user['id']) is None

def test_automatic_plan_has_transactional_daily_budget(identity,app_engine,migrator):
    user,_=identity
    with migrator.begin() as c:
        c.execute(text("INSERT INTO research.instruments SELECT 'BTCUSDT','BTC','USDT',asset_class,market,status,metadata,observed_at FROM research.instruments WHERE symbol='TESTUSDT'"))
        c.execute(text("UPDATE research.instruments SET metadata=jsonb_set(jsonb_set(jsonb_set(metadata,'{exchange_info,symbol}','\"BTCUSDT\"'),'{exchange_info,baseAsset}','\"BTC\"'),'{exchange_info,quoteAsset}','\"USDT\"') WHERE symbol='BTCUSDT'"))
    try:
        lake=SyntheticLake();lake.catalog={'BTCUSDT|1d':{'sha256':'0'*64,'quality_flags':[]}}
        jobs=Jobs(app_engine,lake,external=True)
        value={**config(),'symbol':'BTCUSDT','automation_program':'baseline_v1','automation_plan':'BTCUSDT_cash'}
        jobs.submit(user,value,automatic=True)
        with pytest.raises(ValueError):jobs.submit(user,{**value,'strategy':'buy_hold','automation_plan':'BTCUSDT_buy_hold'},automatic=True)
    finally:
        with migrator.begin() as c:c.execute(text("DELETE FROM research.instruments WHERE symbol='BTCUSDT'"))

def test_automatic_quant_rejects_nonfrozen_parameters(identity,app_engine,migrator):
    user,_=identity
    with migrator.begin() as c:
        c.execute(text("INSERT INTO research.instruments SELECT 'BTCUSDT','BTC','USDT',asset_class,market,status,metadata,observed_at FROM research.instruments WHERE symbol='TESTUSDT'"))
        c.execute(text("UPDATE research.instruments SET metadata=jsonb_set(jsonb_set(metadata,'{exchange_info,symbol}','\"BTCUSDT\"'),'{exchange_info,baseAsset}','\"BTC\"') WHERE symbol='BTCUSDT'"))
    try:
        lake=SyntheticLake();lake.catalog={'BTCUSDT|1d':{'sha256':'0'*64,'quality_flags':[]}}
        jobs=Jobs(app_engine,lake,external=True)
        value={**config(),'symbol':'BTCUSDT','strategy':'shock_reversion','start':'2023-06-01','end':'2026-11-30','automation_program':'quant_v1','automation_plan':'BTCUSDT_shock_reversion'}
        with pytest.raises(ValueError,match='congelado'):jobs.submit(user,{**value,'fee_bps':'0'},automatic=True)
        jobs.submit(user,value,automatic=True)
        with pytest.raises(ValueError):jobs.submit(user,value,automatic=True)
    finally:
        with migrator.begin() as c:c.execute(text("DELETE FROM research.instruments WHERE symbol='BTCUSDT'"))

def test_continuation_end_to_end_and_restart_dedup(identity,app_engine,migrator):
    user,_=identity
    with migrator.begin() as c:
        c.execute(text("INSERT INTO research.instruments SELECT 'SOLUSDT','SOL','USDT',asset_class,market,status,metadata,observed_at FROM research.instruments WHERE symbol='TESTUSDT'"))
        c.execute(text("UPDATE research.instruments SET metadata=jsonb_set(jsonb_set(metadata,'{exchange_info,symbol}','\"SOLUSDT\"'),'{exchange_info,baseAsset}','\"SOL\"') WHERE symbol='SOLUSDT'"))
        for index,symbol in enumerate(('ETHUSDT','BTCUSDT','BNBUSDT')):
            data={'automation_program':'quant_v1','automation_plan':symbol+'_shock_reversion'}
            c.execute(text("INSERT INTO research.experiments(id,user_id,strategy,symbol,timeframe,status,config,created_at) VALUES (:id,:user,'shock_reversion',:symbol,'1d','DONE',CAST(:cfg AS jsonb),now()-interval '2 days')"),{'id':'synthetic-prior-'+str(index),'user':user['id'],'symbol':symbol,'cfg':json.dumps(data)})
    try:
        lake=SyntheticLake();lake.catalog={'SOLUSDT|1d':{'sha256':'0'*64,'quality_flags':[]}}
        worker=Worker(app_engine,lake)
        value={**config(),'symbol':'SOLUSDT','strategy':'sma200','start':'2023-06-01','end':'2026-11-30','automation_program':'quant_v1','automation_plan':'SOLUSDT_sma200'}
        job=worker.jobs.submit(user,value,automatic=True);claimed=worker.claim(user['id'])
        worker.jobs.run(job,user['id'],claimed['config'],DatabaseCancellation(app_engine,job))
        with app_engine.connect() as c:row=c.execute(text('SELECT status,result FROM research.experiments WHERE id=:id'),{'id':job}).mappings().one()
        assert row['status']=='DONE' and row['result']['execution_allowed'] is False and 'stress_costs_2x' in row['result']
        restarted=Worker(app_engine,lake)
        with pytest.raises(ValueError):restarted.jobs.submit(user,value,automatic=True)
    finally:
        with migrator.begin() as c:c.execute(text("DELETE FROM research.instruments WHERE symbol='SOLUSDT'"))

def test_external_cancel_of_queued_work_is_terminal_without_points(identity,app_engine):
    user,_=identity;worker=Worker(app_engine,SyntheticLake());job=worker.jobs.submit(user,config())
    assert worker.jobs.cancel(job,user)['status']=='CANCEL_REQUESTED'
    assert worker.claim(user['id']) is None
    with app_engine.connect() as c:
        assert c.execute(text('SELECT status FROM research.experiments WHERE id=:id'),{'id':job}).scalar()=='CANCELLED'
        assert c.execute(text('SELECT count(*) FROM research.equity_points WHERE experiment_id=:id'),{'id':job}).scalar()==0

def test_database_cancellation_observes_other_process_request(identity,app_engine):
    user,_=identity;worker=Worker(app_engine,SyntheticLake());job=worker.jobs.submit(user,config());worker.claim(user['id'])
    event=DatabaseCancellation(app_engine,job)
    assert not event.is_set()
    worker.jobs.cancel(job,user);assert event.is_set()
    worker.jobs.status(job,'RUNNING',50)
    with app_engine.connect() as c:assert c.execute(text('SELECT status FROM research.experiments WHERE id=:id'),{'id':job}).scalar()=='CANCEL_REQUESTED'

def test_actual_worker_finishes_exact_synthetic_offline_job(identity,app_engine):
    user,_=identity;worker=Worker(app_engine,SyntheticLake());job=worker.jobs.submit(user,config());claimed=worker.claim(user['id'])
    worker.jobs.run(job,user['id'],claimed['config'],DatabaseCancellation(app_engine,job))
    with app_engine.connect() as c:
        row=c.execute(text('SELECT status,result FROM research.experiments WHERE id=:id'),{'id':job}).mappings().one()
        values=c.execute(text('SELECT equity FROM research.equity_points WHERE experiment_id=:id ORDER BY seq'),{'id':job}).scalars().all()
    assert row['status']=='DONE' and row['result']['execution_allowed'] is False
    assert row['result']['economic_status']=='INSUFFICIENT_DATA'
    assert len(values)==250 and all(v==Decimal('20') for v in values)

def test_quant_cycle_executes_base_and_stress_offline(identity,app_engine):
    user,_=identity;worker=Worker(app_engine,SyntheticLake())
    job=worker.jobs.submit(user,{**config(),'strategy':'shock_reversion','automation_program':'quant_v1'})
    claimed=worker.claim(user['id']);worker.jobs.run(job,user['id'],claimed['config'],DatabaseCancellation(app_engine,job))
    with app_engine.connect() as c:row=c.execute(text('SELECT status,result FROM research.experiments WHERE id=:id'),{'id':job}).mappings().one()
    assert row['status']=='DONE';assert row['result']['execution_allowed'] is False
    assert row['result']['research_decision']=='NEGATIVE_EXPLORATORY';assert 'stress_costs_2x' in row['result']

def test_research_job_rejects_quote_currency_mislabeling(identity,app_engine):
    import pytest
    user,_=identity
    lake=SyntheticLake();lake.catalog={**lake.catalog,'USDTBRL|1d':{'sha256':'1'*64,'quality_flags':[]}}
    jobs=Jobs(app_engine,lake,external=True)
    value=config();value['symbol']='USDTBRL'
    with pytest.raises(ValueError,match='USDT'):jobs.submit(user,value)

def test_container_database_boundary_requires_explicit_research_mode(monkeypatch):
    import pytest
    from types import SimpleNamespace
    from research_platform.config import guard_database
    engine=SimpleNamespace(url=SimpleNamespace(database='cryptotrade_research',host='crypto-trade-postgres',port=5432))
    monkeypatch.delenv('RESEARCH_CONTAINER_MODE',raising=False)
    with pytest.raises(RuntimeError):guard_database(engine)
    monkeypatch.setenv('RESEARCH_CONTAINER_MODE','1');monkeypatch.delenv('RESEARCH_MODE',raising=False)
    with pytest.raises(RuntimeError):guard_database(engine)


def test_tests_never_share_the_running_research_database(app_engine):
    with app_engine.connect() as c:name=c.execute(text('SELECT current_database()')).scalar()
    assert name.startswith('cryptotrade_research_test_') and name!='cryptotrade_research'
