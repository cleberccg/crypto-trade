"""Bounded research scheduler. Public datasets and research PostgreSQL only."""
import json
import signal
import threading
import time
from datetime import datetime,timezone
from pathlib import Path
from sqlalchemy import text
from research_platform.config import RUNTIME,engine_for,guard_database
from research_platform.jobs import Jobs
from research_platform.lake import Lake

OUT = RUNTIME/'automation'
PROGRAM = 'baseline_v1'
PLAN = (('BTCUSDT','cash'),('BTCUSDT','buy_hold'),('ETHUSDT','cash'),('ETHUSDT','buy_hold'))

def config(symbol,strategy):
    return {'strategy':strategy,'symbol':symbol,'timeframe':'1d','start':'2023-06-01','end':'2026-11-30','capital':'20','lookback':200,'fee_bps':'10','spread_bps':'2','slippage_bps':'3','cost_multiplier':'1','latency_bars':1,'automation_program':PROGRAM,'automation_plan':symbol+'_'+strategy}

def snapshot_regimes(lake):
    result={}
    for symbol in ('BTCUSDT','ETHUSDT','BNBUSDT'):
        entry=lake.catalog.get(symbol+'|1d')
        if not entry or entry.get('quality_flags'):
            result[symbol]={'status':'INSUFFICIENT_DATA'}; continue
        try:
            if not lake.verify(symbol,'1d'):
                result[symbol]={'status':'CHECKSUM_MISMATCH'}; continue
            result[symbol]={'status':'DESCRIPTIVE_ONLY','features':lake.summary(symbol),'last_candle':entry.get('last_candle'),'dataset_sha256':entry['sha256']}
        except (ValueError,OSError): result[symbol]={'status':'UNAVAILABLE'}
    return result

def run_once(engine,lake,jobs):
    with engine.connect() as c:
        users=c.execute(text("SELECT id,role FROM research.users WHERE enabled=true AND role IN ('researcher','administrator') ORDER BY id LIMIT 2")).mappings().all()
    if len(users)!=1: return {'state':'BLOCKED_OWNER','reason':'É necessário exatamente um pesquisador habilitado; nenhuma conta foi escolhida automaticamente.'}
    user=dict(users[0]); results=[]
    for symbol,strategy in PLAN:
        try:
            job=jobs.submit(user,config(symbol,strategy),automatic=True)
            return {'state':'QUEUED','job_id':job,'plan':symbol+'_'+strategy,'mode':'OFFLINE_RESEARCH_ONLY'}
        except ValueError as exc:
            results.append({'plan':symbol+'_'+strategy,'reason':str(exc)})
    return {'state':'WAITING','checks':results,'mode':'OFFLINE_RESEARCH_ONLY'}

def write(path,data):
    temp=path.with_suffix('.tmp');temp.write_text(json.dumps(data,ensure_ascii=False,default=str),encoding='utf-8');temp.replace(path)

def quant_poll_seconds(result):
    return 60 if result['state'] in ('QUEUED','WAITING_QUEUE') else 900

def run():
    OUT.mkdir(parents=True,exist_ok=True); engine=engine_for();guard_database(engine);lake=Lake();jobs=Jobs(engine,lake,external=True)
    stopping=threading.Event()
    for sig in (signal.SIGINT,signal.SIGTERM):signal.signal(sig,lambda *_:stopping.set())
    status_path=OUT/'status.json'; regime_path=OUT/'regimes.json'; next_attempt=next_regimes=next_quant=0
    summary_path=RUNTIME/'economic-summary/latest.json'; next_summary=0
    if summary_path.is_file():
        try:
            last=datetime.fromisoformat(json.loads(summary_path.read_text(encoding='utf-8'))['at']).timestamp()
            if 0 <= time.time()-last < 3600: next_summary=last+3600
        except (OSError,KeyError,ValueError,TypeError): pass
    state={'state':'STARTING','mode':'OFFLINE_RESEARCH_ONLY','financial_orders':False,'interval_seconds':900,'budget':'at most one queued automatic job per rolling 24 hours; four fixed benchmarks'}
    with engine.connect() as c:
        previous=c.execute(text("SELECT id FROM research.experiments WHERE config->>'automation_program'='baseline_v1' ORDER BY created_at DESC LIMIT 1")).scalar()
    if previous: state['job_id']=previous
    while not stopping.is_set():
        try:
            now=time.time()
            if now>=next_regimes:
                write(regime_path,{'at':datetime.now(timezone.utc).isoformat(),'regimes':snapshot_regimes(lake),'causal_limit':'Daily descriptive dataset; not independent validation or trading signal'})
                next_regimes=now+86400
            if now>=next_summary:
                try:
                    from research_platform.hourly_economics import run_once as summarize_economics
                    summarize_economics(RUNTIME);state['economic_summary']='CURRENT';next_summary=now+3600
                except (OSError,ValueError,KeyError,TypeError) as exc:
                    state['economic_summary']='UNAVAILABLE';state['economic_error_type']=type(exc).__name__;next_summary=now+300
            if now>=next_quant:
                from research_platform.quant_laboratory import cycle
                state['quant_laboratory']=cycle(engine,lake,jobs,OUT);next_quant=now+quant_poll_seconds(state['quant_laboratory'])
            if now>=next_attempt:
                with engine.connect() as c:
                    budget_used=c.execute(text("SELECT count(*) FROM research.experiments WHERE config->>'automation_program'='baseline_v1' AND created_at>now()-interval '24 hours'")).scalar()
                if budget_used: state.update({'state':'WAITING','reason':'Orçamento de um experimento por 24 horas já utilizado.'})
                else: state.update(run_once(engine,lake,jobs))
                next_attempt=now+900
            if state.get('job_id'):
                with engine.connect() as c:
                    job=c.execute(text("SELECT status,error,result->>'economic_status' AS economic_status FROM research.experiments WHERE id=:id"),{'id':state['job_id']}).mappings().first()
                if job: state['job_status']=dict(job)
            with engine.connect() as c:
                quant=c.execute(text("SELECT id,strategy,symbol,status,result->>'research_decision' AS decision,result->'metrics'->>'net_return' AS net_return,result->'stress_costs_2x'->>'net_return' AS stress_return FROM research.experiments WHERE config->>'automation_program'='quant_v1' ORDER BY created_at DESC LIMIT 10")).mappings().all()
            state['quant_recent']=[dict(v) for v in quant]
            state['heartbeat_at']=datetime.now(timezone.utc).isoformat();state['financial_orders']=False;write(status_path,state)
        except Exception as exc:
            state.update({'state':'DEGRADED','error_type':type(exc).__name__,'heartbeat_at':datetime.now(timezone.utc).isoformat(),'financial_orders':False});write(status_path,state);next_attempt=time.time()+900;next_quant=time.time()+900
        stopping.wait(60)

if __name__=='__main__':run()
