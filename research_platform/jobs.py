"""One bounded in-process research job at a time; never starts trading workers."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from datetime import datetime,timezone
import hashlib,json,threading,uuid
import pandas as pd
from sqlalchemy import text
from simulation.engine import simulate,SimulationConfig,SimulationCancelled
from simulation.execution_model import ExecutionModel
from simulation.metrics import compute_metrics
from research_platform.common import clean,dumps,rows,audit

class Jobs:
    def __init__(self,engine,lake):
        self.engine,self.lake=engine,lake
        from research_platform.provenance import code_provenance
        self.provenance=code_provenance()
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='research-only')
        self.events={};self.lock=threading.Lock()
        with engine.begin() as c:
            c.execute(text("UPDATE research.experiments SET status='ERROR',error='Processo de pesquisa reiniciado; execução não retomada automaticamente.',updated_at=now() WHERE status IN ('RUNNING','QUEUED','CANCEL_REQUESTED')"))
    def submit(self,user,config):
        if config['strategy'] not in {'sma200','momentum90','buy_hold','cash'}: raise ValueError('Estratégia não permitida.')
        entry=self.lake.catalog.get(f'{config["symbol"]}|{config["timeframe"]}')
        if not entry: raise ValueError('Dataset indisponível.')
        if config['timeframe']!='1d': raise ValueError('Pesquisa automática limitada a 1d até resolver anomalias intradiárias.')
        if entry.get('quality_flags'): raise ValueError('Dataset com flags de qualidade; execução automática bloqueada.')
        if not self.lake.verify(config['symbol'],config['timeframe']): raise ValueError('Checksum do dataset divergente.')
        config={**config,'code_provenance':self.provenance,'dataset_sha256':entry['sha256'],'seed':7,'purpose':'EXPLORATORY_REUSED_HISTORY_NOT_INDEPENDENT_OOS','approval_allowed':False}
        job_id=uuid.uuid4().hex
        with self.engine.begin() as c:
            c.execute(text("SELECT pg_advisory_xact_lock(2186132026)"))
            count=c.execute(text("SELECT count(*) FROM research.experiments WHERE created_at>now()-interval '24 hours' AND user_id=:id"),{'id':user['id']}).scalar()
            queued=c.execute(text("SELECT count(*) FROM research.experiments WHERE status IN ('QUEUED','RUNNING','CANCEL_REQUESTED')")).scalar()
            if count>=20 or queued>=3: raise ValueError('Orçamento diário de 20 experimentos ou fila de 3 atingido.')
            c.execute(text("INSERT INTO research.experiments(id,user_id,strategy,symbol,timeframe,status,config) VALUES (:id,:user,:strategy,:symbol,:tf,'QUEUED',CAST(:config AS jsonb))"),{'id':job_id,'user':user['id'],'strategy':config['strategy'],'symbol':config['symbol'],'tf':config['timeframe'],'config':dumps(config)})
        event=threading.Event()
        with self.lock: self.events[job_id]=event
        audit(self.engine,user['id'],'RESEARCH_PREREGISTERED',{'id':job_id,'config':config})
        self.pool.submit(self.run,job_id,user['id'],config,event)
        return job_id
    def status(self,job_id,status,progress=0,result=None,error=None):
        with self.engine.begin() as c: c.execute(text('UPDATE research.experiments SET status=:status,progress=:p,result=CAST(:r AS jsonb),error=:err,updated_at=now() WHERE id=:id'),{'id':job_id,'status':status,'p':progress,'r':dumps(result) if result else None,'err':error})
    def run(self,job_id,user_id,config,event):
        try:
            if event.is_set(): raise SimulationCancelled()
            self.status(job_id,'RUNNING',5)
            frame=self.lake.frame(config['symbol'],config['timeframe'],config['start'],config['end'],max_rows=6000)
            if len(frame)<220: raise ValueError('Selecione pelo menos 220 candles para aquecimento e avaliação.')
            close=frame['close'];lookback=config['lookback']
            if config['strategy']=='sma200': target=(close>close.rolling(lookback).mean()).astype(float)
            elif config['strategy']=='momentum90': target=(close/close.shift(lookback)-1>0).astype(float)
            elif config['strategy']=='buy_hold': target=pd.Series(1.,index=frame.index)
            else: target=pd.Series(0.,index=frame.index)
            model=ExecutionModel(taker_fee=Decimal(str(config['fee_bps']))/10000*Decimal(str(config['cost_multiplier'])),spread_bps=Decimal(str(config['spread_bps']))*Decimal(str(config['cost_multiplier'])),slippage_bps=Decimal(str(config['slippage_bps']))*Decimal(str(config['cost_multiplier'])),latency_bars=config['latency_bars'],seed=7)
            sim=SimulationConfig(initial_capital=Decimal(str(config['capital'])),max_weight=Decimal('1'),symbol=config['symbol'])
            self.status(job_id,'RUNNING',20)
            result=simulate(frame,target,sim,model,cancel_check=event.is_set)
            if event.is_set(): raise SimulationCancelled()
            self.status(job_id,'RUNNING',60)
            benchmark=simulate(frame,pd.Series(1.,index=frame.index),sim,model,cancel_check=event.is_set)
            metrics=clean(compute_metrics(result,bootstrap_draws=100))
            summary={'metrics':metrics,'cost_model':model.canonical(),'run_hash':result.run_hash,'dataset_hash':config['dataset_sha256'],'trades':clean(result.trades),'events':clean(result.events[-200:]),'economic_status':'INSUFFICIENT_DATA','reason':'Exploração com histórico já examinado. Sem holdout independente nem filtros históricos; não concede aprovação econômica.','final_cash':str(result.portfolio.cash),'final_base':str(result.portfolio.base),'benchmark_final':str(benchmark.final_equity),'gross_result_not_recomputed':True,'oos_independent':False,'execution_allowed':False}
            points=[{'id':job_id,'seq':i,'at':ts.to_pydatetime(),'eq':str(value),'be':str(benchmark.equity.iloc[i])} for i,(ts,value) in enumerate(result.equity.items())]
            if event.is_set(): raise SimulationCancelled()
            with self.engine.begin() as c:
                c.execute(text('INSERT INTO research.equity_points VALUES (:id,:seq,:at,:eq,:be)'),points)
            self.status(job_id,'DONE',100,summary)
            audit(self.engine,user_id,'RESEARCH_COMPLETED',{'id':job_id,'run_hash':result.run_hash,'classification':'INSUFFICIENT_DATA'})
        except SimulationCancelled: self.status(job_id,'CANCELLED',0,error='Cancelado pelo usuário; nenhuma operação financeira.')
        except Exception: self.status(job_id,'ERROR',0,error='Pesquisa não concluída. Verifique período, integridade e limites; detalhes sensíveis omitidos.')
        finally:
            with self.lock: self.events.pop(job_id,None)
    def cancel(self,job_id,user):
        job=rows(self.engine,'SELECT user_id,status FROM research.experiments WHERE id=:id',{'id':job_id})
        if not job or (job[0]['user_id']!=user['id'] and user['role']!='administrator'): raise ValueError('Job não disponível.')
        with self.lock:
            event=self.events.get(job_id)
            if event: event.set()
        # Conditional transition cannot overwrite a concurrently completed/cancelled job.
        with self.engine.begin() as c:
            c.execute(text("UPDATE research.experiments SET status='CANCEL_REQUESTED',error='Cancelamento solicitado.',updated_at=now() WHERE id=:id AND status IN ('RUNNING','QUEUED')"),{'id':job_id})
        return {'status':'CANCEL_REQUESTED' if event else job[0]['status']}
