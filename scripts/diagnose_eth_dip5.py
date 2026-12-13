"""Reproduce a frozen ETH scenario once for diagnostics, no parameter optimization."""
from pathlib import Path
import os,sys,json,hashlib
from datetime import datetime
from decimal import Decimal as D
os.environ.update(RESEARCH_MODE='1',POLARS_MAX_THREADS='1',OPENBLAS_NUM_THREADS='1');root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
import pandas as pd,numpy as np
from research_platform.lake import Lake
from research_platform.common import clean
from risk.exchange_filters import SymbolFilters
from simulation.engine import simulate,SimulationConfig
from simulation.execution_model import ExecutionModel
p=root/'docs/research';plan=json.loads((p/'cycle_20261213_plan.json').read_text(encoding='utf-8'));old=json.loads((p/'cycle_20261213_results.json').read_text(encoding='utf-8'));entry=next(v for v in old['rows'] if v.get('symbol')=='ETHUSDT' and v.get('hypothesis')=='dip5' and v.get('capital')=='20' and v.get('cost_multiplier')=='1')
lake=Lake();assert lake.verify('ETHUSDT','1d',plan['dataset_sha256']['ETHUSDT']);f=lake.frame('ETHUSDT','1d',start=plan['start'],end=plan['end'],max_rows=5000,dataset_sha256=plan['dataset_sha256']['ETHUSDT']);close=f.close;entry_signal=(close/close.shift(5)-1<=-.08)&(close>close.rolling(200).mean());exit_signal=(close>close.rolling(20).mean())|(close<close.rolling(200).mean());state=0;weights=[]
for buy,sell in zip(entry_signal.fillna(False),exit_signal.fillna(False)):
 if state and sell:state=0
 elif not state and buy:state=1
 weights.append(float(state))
snapshot=plan['filters']['ETHUSDT'];filters=SymbolFilters.from_binance_symbol(snapshot['info'],captured_at=datetime.fromisoformat(snapshot['captured_at']),source='PUBLIC_CURRENT_SCENARIO')
model=ExecutionModel(taker_fee=D('.001'),spread_bps=D('2'),slippage_bps=D('3'),latency_bars=1,seed=7)
result=simulate(f,pd.Series(weights,index=f.index),SimulationConfig(initial_capital=D('20'),symbol='ETHUSDT'),model,filters=filters)
if abs(float(result.final_equity)-float(entry['metrics']['final_equity']))>1e-8:raise RuntimeError('Frozen scenario not reproduced, do not infer results')
print('Causal ETH frozen scenario reproduced; completed trades',len(result.trades));print('trade fields',list(result.trades[0]) if result.trades else [])
rets=result.equity.pct_change().fillna(0);annual={str(y):float((1+x).prod()-1) for y,x in rets.groupby(rets.index.year)}
pnls=[float(v['pnl']) for v in result.trades];arr=np.array(pnls)
contexts=[]
for trade in result.trades:
    i=int(trade['entry_bar'])-1
    if i<200:continue
    timestamp=f.index[i];lookback=f.iloc[max(0,i-19):i+1];vol=float(lookback.close.pct_change().std()*np.sqrt(365));slope=float(close.iloc[i]/close.iloc[i-20]-1);distance=float(close.iloc[i]/close.iloc[i-199:i+1].mean()-1)
    contexts.append({'signal_at':timestamp.isoformat(),'pnl':float(trade['pnl']),'volatility_20d_annual':vol,'momentum_20d':slope,'distance_sma200':distance})
out={'reference_plan_sha256':hashlib.sha256((p/'cycle_20261213_plan.json').read_bytes()).hexdigest(),'reproduced_final_equity':str(result.final_equity),'original_return_match':True,'entry_context':contexts,'trades':clean(result.trades),'distribution':{'count':len(pnls),'wins':sum(x>0 for x in pnls),'losses':sum(x<0 for x in pnls),'median':float(np.median(arr)) if len(arr) else None,'min':float(np.min(arr)) if len(arr) else None,'max':float(np.max(arr)) if len(arr) else None,'q10':float(np.quantile(arr,.1)) if len(arr) else None,'q90':float(np.quantile(arr,.9)) if len(arr) else None,'annual_returns':annual,'positive_total_net_profit':sum(v for v in pnls if v>0),'top_three_profit':sum(sorted((v for v in pnls if v>0),reverse=True)[:3])},'risk_note':'Descriptive post-selection; no independent OOS, no confidence of future return, filters historical unknown.'}
(p/'eth_dip5_diagnostics.json').write_text(json.dumps(clean(out),ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
