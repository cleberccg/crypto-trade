"""Finite preregistered offline Phase-2 experiment runner; dedicated research inputs only."""
import os,sys,json,hashlib,subprocess,time
from pathlib import Path
from datetime import datetime,timezone
from decimal import Decimal as D
os.environ.update(RESEARCH_MODE='1',PYTHON_DOTENV_DISABLED='1',POLARS_MAX_THREADS='1')
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import pandas as pd
from sqlalchemy import text
from research_platform.lake import Lake
from research_platform.rotation import monthly_targets,simulate_rotation
from research_platform.config import engine_for,guard_database
from research_platform.common import clean,dumps

OUT=ROOT/'docs/phase2';REG=OUT/'phase2_experiments.jsonl';RESULT=OUT/'rotation_results.json'
CAPITALS=['17.82128608','20','30','50','100','250','500','1000','2500','5000','10000']
SYMBOLS=[s+'USDT' for s in 'BTC ETH BNB SOL XRP ADA DOGE AVAX LINK DOT LTC BCH TRX ATOM NEAR UNI AAVE SUI INJ FIL'.split()]

def main():
    if REG.exists() or RESULT.exists():raise SystemExit('Immutable experiment artifacts already exist; do not overwrite or expand budget.')
    engine=engine_for();guard_database(engine);lake=Lake()
    filters={}
    with engine.connect() as c:
        for symbol,metadata in c.execute(text('SELECT symbol,metadata FROM research.instruments WHERE symbol=ANY(:symbols)'),{'symbols':SYMBOLS}):
            fs={v['filterType']:v for v in metadata['filters']};lot=fs['LOT_SIZE'];n=fs.get('NOTIONAL',fs.get('MIN_NOTIONAL',{}))
            filters[symbol]={'step':lot['stepSize'],'minimum':n.get('minNotional','0'),'min_qty':lot['minQty'],'max_qty':lot['maxQty']}
    if set(filters)!=set(SYMBOLS):raise ValueError('Missing current public filters')
    frames={s:lake.frame(s,'1d') for s in SYMBOLS}
    if not all(lake.verify(s,'1d') for s in SYMBOLS):raise ValueError('Invalid dataset hash')
    close=pd.DataFrame({s:f['close'] for s,f in frames.items()}).sort_index();opening=pd.DataFrame({s:f['open'] for s,f in frames.items()}).reindex(close.index)
    close=close.loc['2018-01-01':];opening=opening.reindex(close.index)
    hashes={s:lake.catalog[s+'|1d']['sha256'] for s in SYMBOLS};code=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    sources={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [ROOT/'research_platform/rotation.py',Path(__file__),OUT/'RESEARCH_PROTOCOL.md']}
    config={'seed':7,'code_commit':code,'source_hashes':sources,'dataset_hashes':hashes,'capitals':CAPITALS,'cost_multipliers':['1','1.5','2','3'],'variants':[1,2,3,5],'momentum_lookback':90,'rebalance':'MONTH_END_SIGNAL_NEXT_OPEN','filters':filters,'filters_historical':False,'observed_until':close.index[-1].isoformat(),'independent_oos':False,'survivorship_bias_not_eliminated':True,'fees_bps':10,'half_spread_bps':1,'slippage_bps':3,'financial_execution_authorized':False}
    previous='0'*64
    def event(kind,data):
        nonlocal previous
        record={'at':datetime.now(timezone.utc).isoformat(),'kind':kind,'previous_hash':previous,**data};record['hash']=hashlib.sha256(dumps(record).encode()).hexdigest()
        with REG.open('a',encoding='utf-8') as f:f.write(dumps(record)+'\n')
        previous=record['hash']
    event('PREREGISTERED',{'config':config,'variant_budget':4,'scenario_count':176})
    result={'config':config,'rows':[],'benchmarks':[],'classification':'INSUFFICIENT_DATA','approved':0,'limitations':['DEVELOPMENT reused history, no independent OOS','Current filters are scenarios, not historical filters','Selected survivors; no delisted universe','Daily bar fills, no order book partial fills/impact','Profit factor uses realized sell fills, not independent round trips','Gross cost addback is approximation, not no-cost counterfactual']}
    started=time.monotonic()
    for positions in [1,2,3,5]:
        target=monthly_targets(close,positions)
        for capital in CAPITALS:
            for mult in ['1','1.5','2','3']:
                row,curve=simulate_rotation(opening,close,target,filters,D(capital),D(mult));row.update(positions=positions,cost_multiplier=mult)
                # Temporal stability is descriptive, never labeled fresh OOS.
                row['calendar_year_returns']={str(y):float(g.iloc[-1]/g.iloc[0]-1) for y,g in curve.groupby(curve.index.year) if len(g)>1}
                result['rows'].append(row)
        event('VARIANT_COMPLETED',{'positions':positions,'scenarios':44});print(f'positions={positions} completed; elapsed={time.monotonic()-started:.1f}s',flush=True)
    for symbol in ['BTCUSDT','BNBUSDT']:
        one=close[[symbol]];op=opening[[symbol]];target=pd.DataFrame(float('nan'),index=one.index,columns=one.columns);target.iloc[0]=1.
        for capital in CAPITALS:
            for mult in ['1','1.5','2','3']:
                row,_=simulate_rotation(op,one,target,{symbol:filters[symbol]},D(capital),D(mult));result['benchmarks'].append({'symbol':symbol,'cost_multiplier':mult,**row})
    # Quantity snapshot marked only on dates for which a valid observed BNB close exists.
    bnb=close['BNBUSDT'].dropna();result['bnb_reference']={'quantity':'0.03970344','ownership':'UNKNOWN','first_date':bnb.index[0].isoformat(),'last_date':bnb.index[-1].isoformat(),'first_mark_usdt':str(D('.03970344')*D(str(bnb.iloc[0]))),'last_mark_usdt':str(D('.03970344')*D(str(bnb.iloc[-1]))),'note':'Independent passive historical marks; not user cost basis or realized PnL. No conversion executed.'}
    result['elapsed_seconds']=round(time.monotonic()-started,2)
    RESULT.write_text(json.dumps(clean(result),ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8');event('COMPLETED',{'result_sha256':hashlib.sha256(RESULT.read_bytes()).hexdigest(),'approved':0,'classification':'INSUFFICIENT_DATA'})
    print('176 rotation scenarios + 88 passive benchmark scenarios; no economic approval.')
if __name__=='__main__':main()
