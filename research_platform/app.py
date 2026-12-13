"""Research-only API. Hard financial boundary, no operational app startup."""
from __future__ import annotations
import csv,io,json,time
from datetime import datetime,timezone
from decimal import Decimal
import psutil
from fastapi import FastAPI,Depends,HTTPException,Request,Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse,Response
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel,Field
from sqlalchemy import text
from research_platform.config import ROOT,RUNTIME,Settings,engine_for,guard_database
from research_platform.auth import Auth,current_user,researcher
from research_platform.common import clean,dumps,rows,audit
from research_platform.lake import Lake
from research_platform.jobs import Jobs
from research_platform.public_data import PublicCollector
from research_platform.passive import snapshot_cycles

class Login(BaseModel):
    username:str=Field(min_length=1,max_length=100)
    password:str=Field(min_length=1,max_length=256)
class Backtest(BaseModel):
    strategy:str
    symbol:str=Field(pattern=r'^[A-Z0-9]{3,24}$')
    timeframe:str='1d'
    start:str=Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    end:str=Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    capital:Decimal=Field(default=Decimal('17.82128608'),gt=0,le=100000)
    lookback:int=Field(default=200,ge=20,le=300)
    fee_bps:Decimal=Field(default=Decimal('10'),ge=0,le=100)
    spread_bps:Decimal=Field(default=Decimal('2'),ge=0,le=100)
    slippage_bps:Decimal=Field(default=Decimal('3'),ge=0,le=100)
    cost_multiplier:Decimal=Field(default=Decimal('1'),ge=1,le=3)
    latency_bars:int=Field(default=1,ge=1,le=3)

class Preferences(BaseModel):
    favorites:list[str]=Field(default_factory=list,max_length=200)
    collapsed:bool=False
    columns:list[str]=Field(default_factory=list,max_length=30)

def create_app(engine=None,lake=None,jobs_factory=Jobs):
    settings=Settings.load();engine=engine or engine_for();guard_database(engine)
    lake=lake or Lake();collector=PublicCollector(engine);jobs=jobs_factory(engine,lake)
    app=FastAPI(title='CryptoTrade Research API',version='2.0.0',description='Pesquisa isolada. LIVE e paper operacional bloqueados.',docs_url='/docs')
    app.state.engine=engine;app.state.auth=Auth(engine,settings.secret);app.state.jobs=jobs
    origins=['http://127.0.0.1:5173','http://localhost:5173','http://127.0.0.1:8010','http://localhost:8010']
    app.add_middleware(CORSMiddleware,allow_origins=origins,allow_methods=['GET','POST','PUT'],allow_headers=['Authorization','Content-Type'],allow_credentials=False)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1','localhost','testserver'])
    @app.exception_handler(RequestValidationError)
    async def validation(request,exc): return JSONResponse({'detail':'Parâmetros inválidos. Verifique os limites e formatos.'},status_code=422)
    @app.middleware('http')
    async def boundary(request,call_next):
        started=time.perf_counter()
        if request.headers.get('origin') and request.headers['origin'] not in origins: return JSONResponse({'detail':'Origem não autorizada.'},status_code=403)
        if any(part in {'live','paper','orders','order','platform','trade','execution'} for part in request.url.path.split('/')):
            return JSONResponse({'detail':'Execução financeira bloqueada em RESEARCH MODE.'},status_code=403)
        try: response=await call_next(request)
        except Exception: return JSONResponse({'detail':'Serviço de pesquisa indisponível. Nenhuma operação financeira foi realizada.'},status_code=503)
        response.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-CryptoTrade-Mode':'RESEARCH_ONLY','X-Response-Ms':str(round((time.perf_counter()-started)*1000,2))})
        return response
    @app.get('/health')
    def health():
        try:
            with engine.connect() as c: c.execute(text('SELECT 1'))
            status='healthy'
        except Exception: status='unavailable'
        return {'status':status,'mode':'RESEARCH_ONLY','live_enabled':False,'paper_operational_enabled':False,'database':'PostgreSQL isolado','at':datetime.now(timezone.utc).isoformat()}
    @app.post('/api/v2/auth/login')
    def login(payload:Login,request:Request):
        # No proxy header is trusted: uvicorn retains the actual transport peer.
        return app.state.auth.login(payload.username,payload.password,request.client.host)
    @app.post('/api/v2/auth/logout',status_code=204)
    def logout(user=Depends(current_user)): app.state.auth.revoke(user)
    @app.get('/api/v2/me')
    def me(user=Depends(current_user)): return user
    def setting(key):
        result=rows(engine,'SELECT value FROM research.settings WHERE key=:key',{'key':key})
        return result[0]['value'] if result else None
    @app.get('/api/v2/dashboard')
    def dashboard(user=Depends(current_user)):
        return {'snapshot':setting('manual_snapshot'),'economic':setting('economic_baseline'),'approved_strategies':0,'approved_opportunities':0,'datasets':len(lake.catalog),'asset_count':len({v['symbol'] for v in lake.catalog.values()}),'jobs':rows(engine,"SELECT status,count(*)::int AS count FROM research.experiments GROUP BY status"),'recent_experiments':rows(engine,'SELECT id,strategy,symbol,status,progress,created_at,updated_at,error FROM research.experiments WHERE user_id=:user ORDER BY created_at DESC LIMIT 8',{'user':user['id']}),'mode':'RESEARCH_ONLY','equity_history':[],'conversions':['USDT'],'regime':'Consultar ativo / mercado; não há regime global validado.'}
    @app.get('/api/v2/regimes')
    def regimes(user=Depends(current_user)):
        output=[]
        for entry in lake.catalog.values():
            if entry['timeframe']=='1d':
                output.append({'symbol':entry['symbol'],**lake.summary(entry['symbol'])})
        output.sort(key=lambda item:item.get('momentum90') or -999,reverse=True)
        return {'items':output,'classification':'DESCRIPTIVE_NOT_ECONOMIC_APPROVAL','method':'SMA200/slope20, ADX14>=20; momentum90. Daily bars only; no fitted model.'}
    @app.get('/api/v2/research-results')
    def research_results(user=Depends(current_user)):
        path=ROOT/'docs/phase2/rotation_results.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'rows':[],'approved':0,'classification':'INSUFFICIENT_DATA'}
    @app.get('/api/v2/datasets')
    def datasets(user=Depends(current_user)): return clean(lake.datasets())
    @app.get('/api/v2/downloads')
    def downloads(user=Depends(current_user)):
        maintained=RUNTIME/'lake_maintenance/last_run.json'
        if maintained.is_file():
            report=json.loads(maintained.read_text(encoding='utf-8'));items=report.get('items',[])
            return {**report,'status':'COMPLETED' if items and all(v['status'] in {'CURRENT','PUBLISHED'} for v in items) else 'COMPLETED_WITH_LIMITATIONS','total':len(items),'processed':sum(v['status'] in {'CURRENT','PUBLISHED'} for v in items),'downloaded':sum(v['status']=='PUBLISHED' for v in items)}
        path=RUNTIME/'download_progress.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {'status':'NOT_STARTED','processed':0,'total':0}
    @app.get('/api/v2/markets')
    def markets(search:str='',asset_class:str='',sort:str='volume',direction:str='desc',page:int=Query(1,ge=1),limit:int=Query(30,ge=1,le=100),user=Depends(current_user)):
        instruments=rows(engine,'SELECT symbol,base_asset,quote_asset,asset_class,market,status,metadata,observed_at FROM research.instruments WHERE symbol ILIKE :search',{'search':'%'+search[:100]+'%'})
        ticker=rows(engine,"SELECT value FROM research.market_cache WHERE key='ticker24'")
        books=rows(engine,"SELECT value FROM research.market_cache WHERE key='book'")
        tmap={v['symbol']:v for v in ticker[0]['value']['data']} if ticker else {}
        bmap={v['symbol']:v for v in books[0]['value']['data']} if books else {}
        # Real local datasets remain usable when the public discovery endpoint is unavailable.
        found={v['symbol'] for v in instruments}
        for entry in lake.catalog.values():
            if entry['timeframe']=='1d' and entry['symbol'] not in found and search.upper() in entry['symbol']:
                instruments.append({'symbol':entry['symbol'],'base_asset':entry['symbol'].replace('USDT',''),'quote_asset':'USDT','asset_class':'Criptomoeda','market':'Histórico Binance Spot','status':'HISTORICAL_ONLY','metadata':{},'observed_at':None})
        output=[]
        for item in instruments:
            if asset_class and item['asset_class']!=asset_class:
                if asset_class!='Câmbio' or not (item['base_asset'] in {'USDT','USDC','EUR','BRL'} or item['quote_asset'] in {'EUR','BRL'}): continue
            quote=tmap.get(item['symbol']);book=bmap.get(item['symbol']);dataset=lake.catalog.get(item['symbol']+'|1d')
            last=quote.get('lastPrice') if quote else None
            bid=book.get('bidPrice') if book else None;ask=book.get('askPrice') if book else None
            spread=str((Decimal(ask)-Decimal(bid))/Decimal(ask)*10000) if ask and Decimal(ask)>0 and bid else None
            item.update(price=last,change24=quote.get('priceChangePercent') if quote else None,volume=quote.get('quoteVolume') if quote else None,spread_bps=spread,bid=bid,ask=ask,price_at=ticker[0]['value']['observed_at'] if quote else None,historical=bool(dataset),first_candle=dataset.get('first_candle') if dataset else None,last_candle=dataset.get('last_candle') if dataset else None,regional='UNKNOWN',execution_eligible=False,research_status='AVAILABLE_HISTORICAL' if dataset else 'INSUFFICIENT_DATA')
            item['stale']=not item['price_at'] or (datetime.now(timezone.utc)-datetime.fromisoformat(item['price_at'])).total_seconds()>300
            item['features']=lake.summary(item['symbol']) if dataset else None
            output.append(item)
        key=sort if sort in {'symbol','price','change24','volume','spread_bps'} else 'volume'
        def sort_key(item):
            if key=='symbol': return item['symbol']
            return Decimal(item.get(key) or '-1E30')
        output.sort(key=sort_key,reverse=direction!='asc')
        return {'items':clean(output[(page-1)*limit:page*limit]),'total':len(output),'page':page,'limit':limit,'source':'PUBLIC_OR_PRESERVED_HISTORY','execution_eligible':False}
    @app.get('/api/v2/markets/{symbol}')
    def market(symbol:str,timeframe:str='1d',user=Depends(current_user)):
        try: candles=lake.indicators(symbol,timeframe,limit=500)
        except ValueError: raise HTTPException(404,'Histórico não disponível para este instrumento.')
        return {'symbol':symbol,'timeframe':timeframe,'candles':candles,'dataset':lake.catalog.get(symbol+'|'+timeframe),'note':'Candles históricos reais; não representam cotação atual nem permissão de negociação.'}
    @app.post('/api/v2/public/refresh')
    def refresh(user=Depends(researcher)):
        audit(engine,user['id'],'PUBLIC_DISCOVERY_REQUESTED',{})
        return collector.refresh()
    @app.get('/api/v2/strategies')
    def strategies(user=Depends(current_user)): return rows(engine,'SELECT * FROM research.strategies ORDER BY family,id')
    @app.get('/api/v2/opportunities')
    def opportunities(user=Depends(current_user)):
        from research_platform.opportunities import select
        path=ROOT/'docs/phase2/rotation_results.json'
        candidates=[]
        if path.exists():
            result=json.loads(path.read_text(encoding='utf-8'))
            for row in result['rows']:
                if row['capital_initial']=='17.82128608' and row['cost_multiplier']=='1':
                    candidates.append({'id':'monthly_momentum90_top'+str(row['positions']),'asset':'CRYPTO_PORTFOLIO','market':'Binance Spot / historical simulation','strategy':'MONTHLY_MOMENTUM90','regime':'MULTIPLE','research_eligible':True,'minimum_capital':None,'metrics':{'profit_factor':row['profit_factor'],'sharpe':row['sharpe'],'max_drawdown':row['max_drawdown'],'expectancy':row['expectancy_realized']},'costs':{'fees':row['fees'],'spread_slippage':row['slippage_and_half_spread']},'historical_filters_valid':False,'independent_oos_positive':False,'statistical_evidence_sufficient':False})
        report=select(candidates,Decimal('17.82128608'))
        return clean({**report,'message':'Nenhuma oportunidade atende aos critérios econômicos atuais.','approved':len(report['items']),'decision':'ECONOMIC_NO_GO','evidence_source':'Etapa 6 e lote pré-registrado da Fase 2; sem aprovação econômica.'})

    @app.get('/api/v2/discovery')
    def discovery(user=Depends(current_user)):
        path=RUNTIME/'discovery/state.json'
        if not path.is_file(): return {'status':'NOT_STARTED','wallets':{},'live_candidates':0}
        data=json.loads(path.read_text(encoding='utf-8'))
        elapsed=max(0,(datetime.fromisoformat(data['updated_at'])-datetime.fromisoformat(data['started_at'])).total_seconds())
        data['observation_seconds']=elapsed
        triage={item['strategy']:item['status'] for item in data.get('research_triage',{}).get('items',[])}
        for name,wallet in data.get('wallets',{}).items():
            wallet.pop('recent',None)
            count=wallet['trades']; wallet['expectancy']=wallet['realized_pnl']/count if count else None
            wallet['trades_per_day']=count*86400/elapsed if elapsed>=86400 else None
            wallet['research_status']=triage.get(name,'INSUFFICIENT_DATA')
            wallet['cash_benchmark']=wallet['capital_initial']
            wallet['passive_benchmark_estimate']=wallet['capital_initial']*(1+.01167489*elapsed/(365*86400)) if wallet['symbol'].endswith('USDT') else None
        return data

    @app.get('/api/v2/automation')
    def automation(user=Depends(current_user)):
        folder=RUNTIME/'automation'
        def read(name):
            path=folder/name
            return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None
        summary=RUNTIME/'economic-summary/latest.json'
        return {'scheduler':read('status.json'),'regimes':read('regimes.json'),'economic_summary':json.loads(summary.read_text(encoding='utf-8')) if summary.is_file() else None,'mode':'OFFLINE_RESEARCH_ONLY','execution_allowed':False}

    @app.get('/api/v2/portfolio')
    def portfolio(user=Depends(current_user)):
        # Exact whitelisted local state, read only; never a wallet/API reconciliation.
        path=ROOT/'optimization/results/live_positions.json'
        preserved=json.loads(path.read_text(encoding='utf-8-sig')) if path.is_file() else []
        return {'manual':setting('manual_snapshot'),'operational_preserved':clean(preserved),'operational_source':'Arquivo local preservado; não reconciliado nesta fase. Não representa o saldo BNB manual.','simulations':rows(engine,"SELECT id,symbol,strategy,result,created_at FROM research.experiments WHERE user_id=:u AND status='DONE' ORDER BY created_at DESC LIMIT 20",{'u':user['id']}),'equity_history':[]}
    @app.get('/api/v2/correlations')
    def correlations(user=Depends(current_user)): return lake.correlations()
    @app.get('/api/v2/experiments')
    def experiments(user=Depends(current_user)): return rows(engine,'SELECT id,strategy,symbol,timeframe,status,config,result,progress,error,created_at,updated_at FROM research.experiments WHERE user_id=:u ORDER BY created_at DESC LIMIT 100',{'u':user['id']})
    @app.post('/api/v2/backtests')
    def run_backtest(payload:Backtest,user=Depends(researcher)):
        try: job=jobs.submit(user,clean(payload.model_dump()))
        except ValueError as exc: raise HTTPException(422,str(exc)) from None
        return {'id':job,'status':'QUEUED','mode':'RESEARCH_ONLY'}
    @app.post('/api/v2/backtests/{job_id}/cancel')
    def cancel(job_id:str,user=Depends(researcher)):
        try: return jobs.cancel(job_id,user)
        except ValueError: raise HTTPException(404,'Job não disponível.')
    def owned(job_id,user):
        result=rows(engine,'SELECT * FROM research.experiments WHERE id=:id AND user_id=:u',{'id':job_id,'u':user['id']})
        if not result: raise HTTPException(404,'Experimento não encontrado.')
        return result[0]
    @app.get('/api/v2/backtests/{job_id}')
    def details(job_id:str,user=Depends(current_user)):
        job=owned(job_id,user);job['points']=rows(engine,'SELECT at,equity,benchmark FROM research.equity_points WHERE experiment_id=:id ORDER BY seq',{'id':job_id});return clean(job)
    @app.get('/api/v2/backtests/{job_id}/export')
    def export(job_id:str,format:str='json',user=Depends(current_user)):
        job=details(job_id,user)
        if format=='json': return Response(dumps(job),media_type='application/json',headers={'Content-Disposition':f'attachment; filename="research-{job_id}.json"'})
        if format!='csv': raise HTTPException(422,'Formato inválido.')
        stream=io.StringIO();writer=csv.writer(stream);writer.writerow(['at','equity','benchmark'])
        for point in job['points']: writer.writerow([point['at'],point['equity'],point['benchmark']])
        return Response(stream.getvalue(),media_type='text/csv',headers={'Content-Disposition':f'attachment; filename="research-{job_id}.csv"'})
    @app.get('/api/v2/preferences')
    def preferences(user=Depends(current_user)):
        result=rows(engine,'SELECT value FROM research.preferences WHERE user_id=:u',{'u':user['id']});return result[0]['value'] if result else {'favorites':[],'collapsed':False,'columns':[]}
    @app.put('/api/v2/preferences')
    def save_preferences(payload:Preferences,user=Depends(current_user)):
        with engine.begin() as c: c.execute(text('INSERT INTO research.preferences VALUES (:u,CAST(:v AS jsonb)) ON CONFLICT(user_id) DO UPDATE SET value=EXCLUDED.value'),{'u':user['id'],'v':dumps(payload.model_dump())})
        return payload
    @app.get('/api/v2/macroeconomics')
    def macro(user=Depends(current_user)):
        result=rows(engine,"SELECT value FROM research.market_cache WHERE key='macro'");return result[0]['value'] if result else []
    @app.post('/api/v2/macroeconomics/refresh')
    def macro_refresh(user=Depends(researcher)): return collector.macro()
    @app.get('/api/v2/arbitrage')
    def arbitrage(user=Depends(current_user)):
        return snapshot_cycles(engine)
    @app.get('/api/v2/yields')
    def yields(user=Depends(current_user)):
        return {'items':[],'status':'INSUFFICIENT_DATA','message':'Soft Staking informado no snapshot manual. APR/APY, promoção, elegibilidade da conta e validade não verificadas; aplicações e resgates bloqueados.'}
    @app.get('/api/v2/audit')
    def audits(user=Depends(current_user)): return rows(engine,'SELECT action,detail,at FROM research.audit WHERE user_id=:u ORDER BY at DESC LIMIT 100',{'u':user['id']})
    @app.get('/api/v2/infrastructure')
    def infrastructure(user=Depends(current_user)):
        with engine.connect() as c:
            version=c.execute(text('SELECT version()')).scalar();privileges=c.execute(text('SELECT rolsuper,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=current_user')).mappings().one()
        from research_platform.services import service_status
        worker_status=service_status('research-worker');market_status=service_status('market-data')
        memory=psutil.virtual_memory();disk=psutil.disk_usage(str(ROOT))
        return {'services':[{'name':'Backend pesquisa','status':'healthy','port':8010},{'name':'Frontend','status':'verificar no navegador','port':5173},{'name':'PostgreSQL pesquisa','status':'healthy','port':55432},{'name':'Redis','status':'não necessário'},{'name':'Research executor','status':worker_status['status'],'details':worker_status},{'name':'Public market data','status':market_status['status'],'details':market_status},{'name':'LIVE / paper operacional','status':'BLOQUEADOS'}],'postgres_version':version,'database_privileges':dict(privileges),'cpu_percent':psutil.cpu_percent(),'memory_available_mb':round(memory.available/1048576),'memory_used_percent':memory.percent,'disk_free_gb':round(disk.free/1073741824,2),'process_memory_mb':round(psutil.Process().memory_info().rss/1048576,1),'migration':rows(engine,'SELECT id,source_kind,validated,financially_trusted,report,at FROM research.migrations ORDER BY at DESC LIMIT 5'),'original_mariadb':'Preservado; migração real não executada','financial_integrity':'NÃO VERIFICADA no banco original; cópias não autorizam operações','live_enabled':False,'paper_operational_enabled':False,'at':datetime.now(timezone.utc).isoformat()}
    return app
