"""One bounded in-process research job at a time; never starts trading workers."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from datetime import datetime,timezone
import threading,uuid,os
import pandas as pd
from sqlalchemy import text
from risk.exchange_filters import SymbolFilters
from simulation.engine import simulate,SimulationConfig,SimulationCancelled
from simulation.execution_model import ExecutionModel
from simulation.metrics import compute_metrics
from research_platform.common import clean,dumps,rows,audit

class Jobs:
    def __init__(self,engine,lake,external=None):
        self.engine,self.lake=engine,lake
        from research_platform.provenance import code_provenance
        self.provenance=code_provenance()
        self.external=(os.environ.get('RESEARCH_EXTERNAL_WORKER')=='1') if external is None else external
        self.pool=None if self.external else ThreadPoolExecutor(max_workers=1,thread_name_prefix='research-only')
        self.events={};self.lock=threading.Lock()
        if not self.external:
            with engine.begin() as c:
                c.execute(text("UPDATE research.experiments SET status='ERROR',error='Processo de pesquisa reiniciado; execução não retomada automaticamente.',updated_at=now() WHERE status IN ('RUNNING','QUEUED','CANCEL_REQUESTED')"))
    def submit(self,user,config,automatic=False):
        if config['strategy'] not in {'sma200','momentum90','buy_hold','cash','shock_reversion','weekly200','band200'}: raise ValueError('Estratégia não permitida.')
        if config['strategy'] in {'weekly200','band200'} and (not automatic or config.get('automation_program')!='quant_v1'): raise ValueError('Estrategia reservada ao protocolo automatico quant_v1.')
        entry=self.lake.catalog.get(f'{config["symbol"]}|{config["timeframe"]}')
        if not entry: raise ValueError('Dataset indisponível.')
        if not config['symbol'].endswith('USDT'):raise ValueError('Simulador atual registra caixa em USDT; pares com outra cotação exigem motor multimoeda validado.')
        if config['timeframe']!='1d': raise ValueError('Pesquisa automática limitada a 1d até resolver anomalias intradiárias.')
        if entry.get('quality_flags'): raise ValueError('Dataset com flags de qualidade; execução automática bloqueada.')
        if not self.lake.verify(config['symbol'],config['timeframe']): raise ValueError('Checksum do dataset divergente.')
        instrument=rows(self.engine,'SELECT metadata,observed_at FROM research.instruments WHERE symbol=:symbol',{'symbol':config['symbol']})
        if not instrument or not instrument[0]['metadata'].get('exchange_info'):raise ValueError('Snapshot público completo dos filtros indisponível; atualize o catálogo antes de simular.')
        captured=instrument[0]['observed_at']
        if (datetime.now(timezone.utc)-captured).total_seconds()>21600:raise ValueError('Snapshot de filtros de pesquisa antigo; atualização pública necessária.')
        snapshot=instrument[0]['metadata']['exchange_info']
        filters=SymbolFilters.from_binance_symbol(snapshot,captured_at=captured,source='BINANCE_PUBLIC_CURRENT_SCENARIO')
        if filters.quote_asset!='USDT' or filters.status!='TRADING':raise ValueError('Instrumento não elegível ao cenário Spot USDT atual.')
        config={**config,'current_filter_snapshot':snapshot,'filters_captured_at':captured.isoformat(),'filters_are_historical':False}
        config={**config,'code_provenance':self.provenance,'dataset_relative_path':entry.get('relative_path',f'data/historical/{config["symbol"]}_{config["timeframe"]}.parquet'),'dataset_sha256':entry['sha256'],'seed':7,'quote_currency':'USDT','purpose':'EXPLORATORY_REUSED_HISTORY_NOT_INDEPENDENT_OOS','approval_allowed':False}
        job_id=uuid.uuid4().hex
        with self.engine.begin() as c:
            c.execute(text("SELECT pg_advisory_xact_lock(2186132026)"))
            from research_platform.research_memory import summarize
            previous=c.execute(text("SELECT id,status,config FROM research.experiments WHERE user_id=:user AND strategy=:strategy AND symbol=:symbol AND timeframe=:tf ORDER BY created_at DESC LIMIT 200"),{'user':user['id'],'strategy':config['strategy'],'symbol':config['symbol'],'tf':config['timeframe']}).mappings().all()
            config['research_memory']=summarize(config,previous)
            if automatic:
                program=config.get('automation_program'); plan=config.get('automation_plan')
                from research_platform.quant_laboratory import ADDITIONAL_NAMES, ORIGINAL_NAMES, EXPANSION_NAMES
                allowed={'baseline_v1':{'BTCUSDT_cash','BTCUSDT_buy_hold','ETHUSDT_cash','ETHUSDT_buy_hold'},'quant_v1':{'ETHUSDT_shock_reversion','BTCUSDT_shock_reversion','BNBUSDT_shock_reversion','SOLUSDT_sma200','SOLUSDT_momentum90','XRPUSDT_sma200','XRPUSDT_momentum90','LINKUSDT_sma200','LINKUSDT_momentum90'} | set(ADDITIONAL_NAMES)}
                if program not in allowed or plan not in allowed[program] or plan!=config['symbol']+'_'+config['strategy']: raise ValueError('Plano automático não autorizado.')
                if program=='quant_v1':
                    from research_platform.quant_laboratory import load_state, admission_state
                    from research_platform.config import ROOT
                    resources=load_state(ROOT)
                    if resources['paused']: raise ValueError('Recursos insuficientes para o lote quantitativo.')
                    frozen={'timeframe':'1d','start':'2023-06-01','end':'2026-11-30','capital':'20','lookback':90 if config['strategy']=='momentum90' else 200,'fee_bps':'10','spread_bps':'2','slippage_bps':'3','cost_multiplier':'1','latency_bars':1}
                    if any(str(config.get(k))!=str(v) for k,v in frozen.items()): raise ValueError('Parâmetros não correspondem ao protocolo congelado.')
                    originals={'ETHUSDT_shock_reversion','BTCUSDT_shock_reversion','BNBUSDT_shock_reversion'}
                    if plan not in originals:
                        done=c.execute(text("SELECT count(DISTINCT config->>'automation_plan') FROM research.experiments WHERE user_id=:user AND config->>'automation_program'='quant_v1' AND config->>'automation_plan' IN ('ETHUSDT_shock_reversion','BTCUSDT_shock_reversion','BNBUSDT_shock_reversion') AND status='DONE'"),{'user':user['id']}).scalar()
                        if done!=3: raise ValueError('Lote anterior ainda não concluído.')
                    if plan in ADDITIONAL_NAMES:
                        required=ORIGINAL_NAMES+EXPANSION_NAMES+ADDITIONAL_NAMES[:ADDITIONAL_NAMES.index(plan)]
                        done=c.execute(text("SELECT count(DISTINCT config->>'automation_plan') FROM research.experiments WHERE user_id=:user AND config->>'automation_program'='quant_v1' AND config->>'automation_plan' = ANY(:plans) AND status='DONE'"),{'user':user['id'],'plans':list(required)}).scalar()
                        if done!=len(required): raise ValueError('Planos anteriores ainda nao concluidos.')
                    attempts=c.execute(text("SELECT count(*) FROM research.experiments WHERE config->>'automation_program'='quant_v1' AND config->>'automation_plan'=:plan"),{'plan':plan}).scalar()
                    if attempts: raise ValueError('Plano já tentado; falhas não são repetidas automaticamente.')
                    used,limit,active=admission_state(c,resources)
                    if used>=limit or active: raise ValueError('Orçamento da janela ou execução serial bloqueia o lote.')
                if config['research_memory']['matching_count' if program=='quant_v1' else 'blocking_match_count']: raise ValueError('Experimento equivalente já registrado.')
                completed=c.execute(text("SELECT count(*) FROM research.experiments WHERE user_id=:user AND config->>'automation_program'=:program AND config->>'automation_plan'=:plan AND status IN ('DONE','QUEUED','RUNNING','CANCEL_REQUESTED')"),{'user':user['id'],'program':program,'plan':plan}).scalar()
                daily=c.execute(text("SELECT count(*) FROM research.experiments WHERE config->>'automation_program'=:program AND created_at>now()-interval '24 hours'"),{'program':program}).scalar()
                if completed or (program!='quant_v1' and daily): raise ValueError('Plano concluído/em fila ou orçamento automático de 24h atingido.')
            count=c.execute(text("SELECT count(*) FROM research.experiments WHERE created_at>now()-interval '24 hours' AND user_id=:id"),{'id':user['id']}).scalar()
            queued=c.execute(text("SELECT count(*) FROM research.experiments WHERE status IN ('QUEUED','RUNNING','CANCEL_REQUESTED')")).scalar()
            if count>=20 or queued>=3: raise ValueError('Orçamento diário de 20 experimentos ou fila de 3 atingido.')
            c.execute(text("INSERT INTO research.experiments(id,user_id,strategy,symbol,timeframe,status,config) VALUES (:id,:user,:strategy,:symbol,:tf,'QUEUED',CAST(:config AS jsonb))"),{'id':job_id,'user':user['id'],'strategy':config['strategy'],'symbol':config['symbol'],'tf':config['timeframe'],'config':dumps(config)})
        event=threading.Event()
        with self.lock: self.events[job_id]=event
        audit(self.engine,user['id'],'RESEARCH_PREREGISTERED',{'id':job_id,'config':config})
        if self.pool is not None:self.pool.submit(self.run,job_id,user['id'],config,event)
        else:
            with self.lock:self.events.pop(job_id,None)
        return job_id
    def status(self,job_id,status,progress=0,result=None,error=None):
        with self.engine.begin() as c: c.execute(text('UPDATE research.experiments SET status=:status,progress=:p,result=CAST(:r AS jsonb),error=:err,updated_at=now() WHERE id=:id AND (status!=\'CANCEL_REQUESTED\' OR :status!=\'RUNNING\')'),{'id':job_id,'status':status,'p':progress,'r':dumps(result) if result else None,'err':error})
    def run(self,job_id,user_id,config,event):
        try:
            if event.is_set(): raise SimulationCancelled()
            if not self.lake.verify(config['symbol'],config['timeframe'],config['dataset_sha256']):raise ValueError('Pinned dataset checksum changed before execution')
            self.status(job_id,'RUNNING',5)
            frame=self.lake.frame(config['symbol'],config['timeframe'],config['start'],config['end'],max_rows=6000,dataset_sha256=config['dataset_sha256'])
            if len(frame)<220: raise ValueError('Selecione pelo menos 220 candles para aquecimento e avaliação.')
            close=frame['close'];lookback=config['lookback']
            if config['strategy']=='sma200': target=(close>close.rolling(lookback).mean()).astype(float)
            elif config['strategy']=='momentum90': target=(close/close.shift(lookback)-1>0).astype(float)
            elif config['strategy']=='shock_reversion':
                from research_platform.quant_signals import shock_reversion
                target=shock_reversion(close)
            elif config['strategy'] in {'weekly200','band200'}:
                from research_platform.quant_signals import weekly200, band200
                target={'weekly200':weekly200,'band200':band200}[config['strategy']](close)
            elif config['strategy']=='buy_hold': target=pd.Series(1.,index=frame.index)
            else: target=pd.Series(0.,index=frame.index)
            model=ExecutionModel(taker_fee=Decimal(str(config['fee_bps']))/10000*Decimal(str(config['cost_multiplier'])),spread_bps=Decimal(str(config['spread_bps']))*Decimal(str(config['cost_multiplier'])),slippage_bps=Decimal(str(config['slippage_bps']))*Decimal(str(config['cost_multiplier'])),latency_bars=config['latency_bars'],seed=7)
            filters=SymbolFilters.from_binance_symbol(config['current_filter_snapshot'],captured_at=datetime.fromisoformat(config['filters_captured_at']),source='BINANCE_PUBLIC_CURRENT_SCENARIO')
            sim=SimulationConfig(initial_capital=Decimal(str(config['capital'])),max_weight=Decimal('1'),symbol=config['symbol'])
            self.status(job_id,'RUNNING',20)
            result=simulate(frame,target,sim,model,filters=filters,cancel_check=event.is_set)
            if event.is_set(): raise SimulationCancelled()
            self.status(job_id,'RUNNING',60)
            benchmark=simulate(frame,pd.Series(1.,index=frame.index),sim,model,filters=filters,cancel_check=event.is_set)
            metrics=clean(compute_metrics(result,bootstrap_draws=100))
            summary={'metrics':metrics,'cost_model':model.canonical(),'run_hash':result.run_hash,'dataset_hash':config['dataset_sha256'],'trades':clean(result.trades),'events':clean(result.events[-200:]),'filters_are_historical':False,'filters_captured_at':config['filters_captured_at'],'quote_currency':'USDT','economic_status':'INSUFFICIENT_DATA','reason':'Exploração com histórico já examinado. Sem holdout independente nem filtros históricos; não concede aprovação econômica.','final_cash':str(result.portfolio.cash),'final_base':str(result.portfolio.base),'benchmark_final':str(benchmark.final_equity),'gross_result_not_recomputed':True,'oos_independent':False,'execution_allowed':False}
            if config.get('automation_program')=='quant_v1':
                stressed=ExecutionModel(taker_fee=model.taker_fee*2,spread_bps=model.spread_bps*2,slippage_bps=model.slippage_bps*2,latency_bars=model.latency_bars,seed=7)
                stressed_result=simulate(frame,target,sim,stressed,filters=filters,cancel_check=event.is_set)
                summary['stress_costs_2x']=clean(compute_metrics(stressed_result,bootstrap_draws=100))
                summary['research_decision']='NEGATIVE_EXPLORATORY' if metrics.get('net_return') is not None and metrics['net_return']<=0 else 'UNVALIDATED_EXPLORATORY'
                summary['limitations']=['Período já explorado; sem OOS independente','Filtros atuais aplicados ao passado','Múltiplas tentativas não corrigidas; sem autorização LIVE']
            points=[{'id':job_id,'seq':i,'at':ts.to_pydatetime(),'eq':str(value),'be':str(benchmark.equity.iloc[i])} for i,(ts,value) in enumerate(result.equity.items())]
            if event.is_set(): raise SimulationCancelled()
            with self.engine.begin() as c:
                state=c.execute(text('SELECT status FROM research.experiments WHERE id=:id FOR UPDATE'),{'id':job_id}).scalar()
                if state=='CANCEL_REQUESTED':raise SimulationCancelled()
                c.execute(text('INSERT INTO research.equity_points VALUES (:id,:seq,:at,:eq,:be)'),points)
                c.execute(text("UPDATE research.experiments SET status='DONE',progress=100,result=CAST(:result AS jsonb),error=NULL,updated_at=now() WHERE id=:id"),{'id':job_id,'result':dumps(summary)})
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
        refreshed=rows(self.engine,'SELECT status FROM research.experiments WHERE id=:id',{'id':job_id})
        audit(self.engine,user['id'],'RESEARCH_CANCEL_REQUESTED',{'id':job_id,'status':refreshed[0]['status']})
        return {'status':refreshed[0]['status']}
