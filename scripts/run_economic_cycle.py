"""Finite preregistered offline study. No account/network/order access."""
from pathlib import Path
import os,sys,json,hashlib,subprocess,time
from datetime import datetime,timezone
from decimal import Decimal
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));os.environ.update(RESEARCH_MODE='1',PYTHON_DOTENV_DISABLED='1',POLARS_MAX_THREADS='1',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
from sqlalchemy import text
from research_platform.config import engine_for,guard_database
from research_platform.lake import Lake
from research_platform.common import clean
from risk.exchange_filters import SymbolFilters
from simulation.engine import simulate,SimulationConfig
from simulation.execution_model import ExecutionModel
from simulation.metrics import compute_metrics
OUT=ROOT/'docs/research';OUT.mkdir(parents=True,exist_ok=True)
PLAN=OUT/'cycle_20261213_plan.json';RESULT=OUT/'cycle_20261213_results.json'

def main():
 if PLAN.exists() or RESULT.exists():raise SystemExit('Study already registered; do not overwrite or expand budget.')
 lake=Lake();engine=engine_for();guard_database(engine);assets=['BTCUSDT','ETHUSDT'];capital=['20','35','50','100','250','500'];multipliers=['1','2'];hypotheses=['breakout20','dip5'];snapshots={};hashes={}
 with engine.connect() as c:
  for symbol in assets:
   item=c.execute(text('SELECT metadata,observed_at FROM research.instruments WHERE symbol=:symbol'),{'symbol':symbol}).mappings().one();info=item['metadata']['exchange_info'];snapshots[symbol]={'info':info,'captured_at':item['observed_at'].isoformat()};hashes[symbol]=lake.catalog[symbol+'|1d']['sha256']
   if not lake.verify(symbol,'1d'):raise RuntimeError('Dataset checksum mismatch')
 plan={'registered_at_utc':datetime.now(timezone.utc).isoformat(),'code_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'runner_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'assets':assets,'dataset_sha256':hashes,'start':'2021-01-01','end':'2026-12-12','period_class':'DEVELOPMENT_ALREADY_EXAMINED','independent_holdout':False,'hypotheses':{'breakout20':'Buy when close exceeds previous 20-day high; exit when close below 10-day mean.','dip5':'Buy after five-day return <= -8% while price above SMA200; exit upon recovery above SMA20 or close below SMA200.'},'initial_cash_usdt':capital,'cost_multipliers':multipliers,'fee_bps':10,'spread_bps':2,'slippage_bps':3,'latency_bars':1,'variants_budget':2,'scenarios':48,'benchmark':'same-engine same-cost buy-and-hold','criteria':{'profit_factor_min':1.3,'sharpe_min':1.0,'drawdown_max':0.20,'min_trades':30,'expectancy_positive':True,'independent_oos_positive':True,'costs_2x_robust':True},'filters':snapshots,'filters_are_current_not_historical':True,'source_research':['https://www.sciencedirect.com/science/article/pii/S1062940822000833','https://bura.brunel.ac.uk/handle/2438/20686'],'no_financial_execution':True}
 with PLAN.open('x',encoding='utf-8') as f:json.dump(plan,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
 output=[];start=time.monotonic()
 for symbol in assets:
  frame=lake.frame(symbol,'1d',start=plan['start'],end=plan['end'],max_rows=5000);close=frame.close
  filters=SymbolFilters.from_binance_symbol(snapshots[symbol]['info'],captured_at=datetime.fromisoformat(snapshots[symbol]['captured_at']),source='PUBLIC_CURRENT_SCENARIO')
  for hypothesis in hypotheses:
   if hypothesis=='breakout20':entry=close>frame.high.shift(1).rolling(20).max();exit_=close<close.rolling(10).mean()
   else:entry=(close/close.shift(5)-1<=-.08)&(close>close.rolling(200).mean());exit_=(close>close.rolling(20).mean())|(close<close.rolling(200).mean())
   import pandas as pd
   state=0;target=[]
   for buy,sell in zip(entry.fillna(False),exit_.fillna(False)):
    if state and sell:state=0
    elif not state and buy:state=1
    target.append(float(state))
   signal=pd.Series(target,index=frame.index)
   for cash in capital:
    for mult in multipliers:
     model=ExecutionModel(taker_fee=Decimal('.001')*Decimal(mult),spread_bps=Decimal('2')*Decimal(mult),slippage_bps=Decimal('3')*Decimal(mult),latency_bars=1,seed=7);config=SimulationConfig(initial_capital=Decimal(cash),symbol=symbol)
     result=simulate(frame,signal,config,model,filters=filters);benchmark=simulate(frame,pd.Series(1.,index=frame.index),config,model,filters=filters);m=clean(compute_metrics(result,bootstrap_draws=100));b=clean(compute_metrics(benchmark,bootstrap_draws=100))
     output.append({'symbol':symbol,'hypothesis':hypothesis,'capital':cash,'cost_multiplier':mult,'metrics':m,'net_profit_usdt':float(result.final_equity-Decimal(cash)),'benchmark_net_profit_usdt':float(benchmark.final_equity-Decimal(cash)),'benchmark_max_drawdown':b['max_drawdown'],'classification':'INSUFFICIENT_DATA','financial_execution_authorized':False,'execution_rejections':m['rejections'],'open_base':str(result.portfolio.base),'monthly_geometric_return':(float(result.final_equity/Decimal(cash))**(1/(len(frame)/30.4375))-1) if result.final_equity>0 else None})
   print(symbol,hypothesis,'completed',flush=True)
 RESULT.write_text(json.dumps({'plan_sha256':hashlib.sha256(PLAN.read_bytes()).hexdigest(),'elapsed_seconds':round(time.monotonic()-start,2),'rows':output,'approved':0,'limitations':['Development history previously explored; no independent OOS','Current filters are historical scenarios, not historical exchange rules','Market impact and historic order book unknown','Account fees and free USDT unknown','Not an authorization for paper or live']},ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
 print('48 scenarios finished; no financial approval.')
if __name__=='__main__':main()
