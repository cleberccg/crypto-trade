"""Descriptive post-result validation, no new variants or optimization."""
import os,sys,json,hashlib,math
from pathlib import Path
from decimal import Decimal as D
from datetime import datetime,timezone
os.environ.update(RESEARCH_MODE='1',POLARS_MAX_THREADS='1')
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import pandas as pd
import numpy as np
from research_platform.lake import Lake
from research_platform.rotation import monthly_targets,simulate_rotation
from research_platform.common import dumps,clean
OUT=ROOT/'docs/phase2';target=OUT/'rotation_validation.json';registry=OUT/'phase2_experiments.jsonl'
if target.exists():raise SystemExit('Validation artifact exists; preserve it.')
records=[json.loads(v) for v in registry.read_text(encoding='utf-8').splitlines()];previous=records[-1]['hash']
def event(kind,data):
 global previous
 value={'at':datetime.now(timezone.utc).isoformat(),'kind':kind,'previous_hash':previous,**data};value['hash']=hashlib.sha256(dumps(value).encode()).hexdigest()
 with registry.open('a',encoding='utf-8') as f:f.write(dumps(value)+'\n')
 previous=value['hash']
event('DESCRIPTIVE_VALIDATION_PLAN',{'post_result':True,'draws':1000,'seed':7,'paired_circular_block_length':'round(3*n**(1/3))','variants':[1,2,3,5],'capital':'17.82128608','cost_multiplier':'1','no_new_variants':True,'purpose':'Correct annual boundary accounting and describe paired excess uncertainty; no approval'})
original=json.loads((OUT/'rotation_results.json').read_text(encoding='utf-8'));conf=original['config'];lake=Lake();frames={s:lake.frame(s,'1d') for s in conf['dataset_hashes']}
for s in frames:
 if lake.catalog[s+'|1d']['sha256']!=conf['dataset_hashes'][s] or not lake.verify(s,'1d'):raise ValueError('Dataset changed')
close=pd.DataFrame({s:f['close'] for s,f in frames.items()}).sort_index().loc['2018-01-01':];opening=pd.DataFrame({s:f['open'] for s,f in frames.items()}).reindex(close.index)
btc=close[['BTCUSDT']];op=opening[['BTCUSDT']];weights=pd.DataFrame(float('nan'),index=btc.index,columns=btc.columns);weights.iloc[0]=1.
_,benchmark=simulate_rotation(op,btc,weights,{'BTCUSDT':conf['filters']['BTCUSDT']})
b=benchmark.pct_change().fillna(0).to_numpy();output=[]
for positions in [1,2,3,5]:
 metrics,curve=simulate_rotation(opening,close,monthly_targets(close,positions),conf['filters']);row=next(v for v in original['rows'] if v['positions']==positions and v['capital_initial']=='17.82128608' and v['cost_multiplier']=='1')
 if metrics['capital_final']!=row['capital_final']:raise AssertionError('Reproduction diverged')
 returns=curve.pct_change().fillna(0);diff=returns.to_numpy()-b;n=len(diff);block=max(2,round(3*n**(1/3)));rng=np.random.default_rng(7);means=[]
 for _ in range(1000):
  starts=rng.integers(0,n,size=math.ceil(n/block));indices=((starts[:,None]+np.arange(block)).ravel()[:n])%n;means.append(float(diff[indices].mean()))
 output.append({'positions':positions,'reproduced_final_exactly':True,'calendar_year_returns_corrected':{str(y):float((1+g).prod()-1) for y,g in returns.groupby(returns.index.year)},'paired_daily_excess_mean':float(diff.mean()),'paired_mean_excess_ci95':np.percentile(means,[2.5,97.5]).tolist(),'block':block,'observations':n})
result={'post_result_descriptive_only':True,'seed':7,'draws':1000,'rows':output,'approved':0,'limitations':['No independent holdout','Bootstrap preserves only short-range dependence; nonstationarity/heavy tails remain','Not DSR, PBO or Monte Carlo','Annual correction includes first bar return of each year; original artifact preserved'],'original_results_sha256':hashlib.sha256((OUT/'rotation_results.json').read_bytes()).hexdigest(),'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
target.write_text(json.dumps(clean(result),ensure_ascii=False,indent=2),encoding='utf-8');event('DESCRIPTIVE_VALIDATION_COMPLETED',{'artifact_sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'all_four_exact_final_equity_reproduced':True,'approved':0});print('Four exact reproductions and 1000-draw paired block-bootstrap descriptions completed; no approval.')
