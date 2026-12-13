"""Bounded intraday research with public data and frozen parameters; never accesses account/orders."""
import os,sys,json,hashlib,gzip,time,subprocess
from pathlib import Path
from datetime import datetime,timezone
from decimal import Decimal as D
os.environ.update(RESEARCH_MODE='1',POLARS_MAX_THREADS='1',OPENBLAS_NUM_THREADS='1',PYTHON_DOTENV_DISABLED='1')
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import pandas as pd,httpx
from sqlalchemy import text
from research_platform.config import engine_for,guard_database
from research_platform.common import clean
from research_platform.public_data import public_json
from research_protocol.data_quality import check_candles,dataset_hash
from risk.exchange_filters import SymbolFilters
from simulation.engine import simulate,SimulationConfig
from simulation.execution_model import ExecutionModel
OUT=ROOT/'docs/research';PLAN=OUT/'intraday_20261213_plan.json';RESULT=OUT/'intraday_20261213_results.json';RAW=ROOT/'.research-local/intraday_20261213'
SYMBOLS=['BTCUSDT','ETHUSDT','SOLUSDT'];PERIODS={'15m':900000,'1h':3600000};KINDS=['dip4','breakout20']

def main():
 if RESULT.exists():raise SystemExit('Already completed; budget frozen.')
 old=json.loads(PLAN.read_text(encoding='utf-8')) if PLAN.exists() else None
 if not old:
  engine=engine_for();guard_database(engine);filters={}
  with engine.connect() as c:
   for symbol,metadata,at in c.execute(text('SELECT symbol,metadata,observed_at FROM research.instruments WHERE symbol=ANY(:s)'),{'s':SYMBOLS}):
    if not metadata.get('exchange_info'):raise RuntimeError('Missing public filter snapshot')
    filters[symbol]={'info':metadata['exchange_info'],'captured_at':at.isoformat()}
  if set(filters)!=set(SYMBOLS):raise RuntimeError('Incomplete public filter snapshot')
  plan={'created_at':datetime.now(timezone.utc).isoformat(),'code_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'runner_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'symbols':SYMBOLS,'timeframes':PERIODS,'start':'2026-10-01T00:00:00Z','end_exclusive':'2026-12-13T00:00:00Z','kinds':KINDS,'definitions':{'dip4':'Buy after four-bar fall >=1.5% when close above SMA200; exit at close above SMA20 or below SMA200.','breakout20':'Buy at close above prior 20-bar high when above SMA200; exit when close below SMA20.'},'capital_simulated_usdt':'20','fee_per_side':'0.001','spread_bps':'2','slippage_bps':'3','multipliers':['1','2'],'latency_bars':1,'filters':filters,'filters_historical':False,'independent_oos':False,'dataset_purpose':'DEVELOPMENT_PREVIOUSLY_EXAMINED','max_requests':80,'max_response_bytes':8388608,'criteria':{'positive_net_expectancy':True,'risk_adjusted_benchmark_advantage':True,'independent_prospective':True,'stress_2x_positive':True},'financial_execution_authorized':False}
  with PLAN.open('x',encoding='utf-8') as f:json.dump(plan,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
 else:plan=old
 RAW.mkdir(parents=True,exist_ok=True);start=int(pd.Timestamp(plan['start']).timestamp()*1000);end=int(pd.Timestamp(plan['end_exclusive']).timestamp()*1000);rows=[];quality=[];requests=0;begun=time.monotonic()
 with httpx.Client(base_url='https://data-api.binance.vision',timeout=12,trust_env=False,follow_redirects=False) as client:
  for symbol in SYMBOLS:
   for tf,step in PERIODS.items():
    cursor=start;allbars=[];pages=[];reason=None
    while cursor<end:
     cache=RAW/f'{symbol}_{tf}_{cursor}_{end}.json.gz'
     if cache.exists():
      raw=gzip.decompress(cache.read_bytes());sha=cache.with_suffix('.sha256')
      if not sha.is_file() or hashlib.sha256(raw).hexdigest()!=sha.read_text().strip():reason='CACHE_CHECKSUM_MISMATCH';break
      bars=json.loads(raw)
     else:
      if requests>=plan['max_requests'] or time.monotonic()-begun>240:reason='REQUEST_OR_TIME_BUDGET';break
      try:
       result=public_json(client,'/api/v3/klines',{'symbol':symbol,'interval':tf,'startTime':cursor,'endTime':end-1,'limit':1000});requests+=1;bars=result.data;raw=result.raw_bytes
       cache.write_bytes(gzip.compress(raw,mtime=0));cache.with_suffix('.sha256').write_text(hashlib.sha256(raw).hexdigest());time.sleep(.12)
      except Exception as exc:reason='PUBLIC_DATA_'+type(exc).__name__;break
     pages.append({'start':cursor,'sha256':hashlib.sha256(raw).hexdigest(),'count':len(bars)})
     if not isinstance(bars,list) or not bars:reason='EMPTY_PAGE';break
     if any(len(v)<7 or int(v[6])!=int(v[0])+step-1 or int(v[0])<cursor or int(v[6])>=end for v in bars):reason='INVALID_OR_INCOMPLETE_CANDLE';break
     allbars.extend(bars);nextcursor=int(bars[-1][0])+step
     if nextcursor<=cursor:reason='NONADVANCING';break
     cursor=nextcursor
    if reason:quality.append({'symbol':symbol,'timeframe':tf,'status':'REJECTED','reason':reason,'pages':pages});continue
    frame=pd.DataFrame([{'open_time':pd.to_datetime(int(v[0]),unit='ms',utc=True),**{k:float(v[i]) for k,i in [('open',1),('high',2),('low',3),('close',4),('volume',5)]}} for v in allbars]).set_index('open_time')
    q=check_candles(frame,symbol,tf,expected_end=pd.to_datetime(end,unit='ms',utc=True))
    if q.flags or frame.index[0]!=pd.to_datetime(start,unit='ms',utc=True):quality.append({'symbol':symbol,'timeframe':tf,'status':'REJECTED','flags':q.flags,'pages':pages});continue
    digest=dataset_hash(frame);quality.append({'symbol':symbol,'timeframe':tf,'status':'VALID_FOR_EXPLORATION','rows':len(frame),'dataset_sha256':digest,'pages':pages});entry=plan['filters'][symbol];filt=SymbolFilters.from_binance_symbol(entry['info'],captured_at=datetime.fromisoformat(entry['captured_at']),source='PUBLIC_CURRENT_SCENARIO');close=frame.close
    for kind in KINDS:
     if kind=='dip4':buy=(close/close.shift(4)-1<=-.015)&(close>close.rolling(200).mean())
     else:buy=(close>frame.high.shift(1).rolling(20).max())&(close>close.rolling(200).mean())
     sell=(close>close.rolling(20).mean())|(close<close.rolling(200).mean()) if kind=='dip4' else close<close.rolling(20).mean()
     held=False;weights=[]
     for a,b in zip(buy.fillna(False),sell.fillna(False)):
      if held and b:held=False
      elif not held and a:held=True
      weights.append(float(held))
     signal=pd.Series(weights,index=frame.index)
     for mult in ['1','2']:
      from simulation.metrics import compute_metrics
      model=ExecutionModel(taker_fee=D('.001')*D(mult),spread_bps=D('2')*D(mult),slippage_bps=D('3')*D(mult),latency_bars=1,seed=7);config=SimulationConfig(initial_capital=D('20'),symbol=symbol)
      test=simulate(frame,signal,config,model,filters=filt);base=simulate(frame,pd.Series(1.,index=frame.index),config,model,filters=filt)
      metrics=clean(compute_metrics(test,bootstrap_draws=100));monthly=test.equity.resample('ME').last();previous=monthly.shift(1);previous.iloc[0]=20;profit=(monthly-previous);monthlypct=(monthly/previous-1)
      rows.append({'symbol':symbol,'timeframe':tf,'strategy':kind,'cost_multiplier':mult,'data_sha256':digest,'final_usdt':str(test.final_equity),'net_profit_usdt':float(test.final_equity-D('20')),'benchmark_final_usdt':str(base.final_equity),'monthly_net_usdt':{str(k.date()):float(v) for k,v in profit.items()},'median_monthly_return':float(monthlypct.median()),'metrics':metrics,'classification':'RESEARCH_NOT_PAPER_READY','filters_are_historical':False,'financial_execution_authorized':False})
    print(symbol,tf,'completed',flush=True)
 output={'plan_sha256':hashlib.sha256(PLAN.read_bytes()).hexdigest(),'quality':quality,'rows':rows,'requests':requests,'elapsed_seconds':round(time.monotonic()-begun,1),'account_usdt_free_assumed':False,'capital_note':'20 USDT is synthetic, no claim it is free','independent_oos':False,'approved':0}
 RESULT.write_text(json.dumps(clean(output),ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8');print('Finite intraday study finished:',len(rows),'scenarios; no economic approval.')
if __name__=='__main__':main()
