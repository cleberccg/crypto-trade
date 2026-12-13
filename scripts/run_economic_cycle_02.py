"""Cycle 2: finite fixed hypotheses; shared-cash offline research only."""
import os,sys,json,hashlib,subprocess,time
from pathlib import Path
from datetime import datetime,timezone
from decimal import Decimal as D
os.environ.update(RESEARCH_MODE='1',POLARS_MAX_THREADS='1',OPENBLAS_NUM_THREADS='1',PYTHON_DOTENV_DISABLED='1')
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import numpy as np,pandas as pd
from sqlalchemy import text
from research_platform.lake import Lake
from research_platform.rotation import simulate_rotation
from research_platform.config import engine_for,guard_database
from research_platform.common import clean
OUT=ROOT/'docs/research';PLAN=OUT/'cycle_02_plan.json';RESULT=OUT/'cycle_02_results.json'
SYMBOLS=[x+'USDT' for x in 'ETH BTC SOL BNB XRP DOGE ADA AVAX LINK SUI LTC'.split()]
CAPITALS=['20','35','50','100','250','500'];KINDS=['eth_reversal','scanner_reversal','scanner_volume','compression_breakout','relative_momentum']
def signals(kind,close,high,volume):
    ret=close/close.shift(5)-1;mean=close.rolling(200).mean();sma20=close.rolling(20).mean();rank=ret.copy()
    if kind in {'eth_reversal','scanner_reversal','scanner_volume'}:
        entry=(ret<=-.08)&(close>mean)
        if kind=='scanner_volume':entry &= volume>volume.rolling(20).mean()*1.5
        exit_=(close>sma20)|(close<mean)
        if kind=='eth_reversal':entry.loc[:,entry.columns!='ETHUSDT']=False
        active=pd.DataFrame(False,index=close.index,columns=close.columns)
        for col in close.columns:
            state=False;arr=[]
            for a,b in zip(entry[col].fillna(False),exit_[col].fillna(False)):
                if state and b:state=False
                elif not state and a:state=True
                arr.append(state)
            active[col]=arr
        rank=ret.where(active)
        pick=rank.fillna(float("inf")).idxmin(axis=1).where(rank.notna().any(axis=1))
    elif kind=='compression_breakout':
        vol=close.pct_change().rolling(20).std();compression=vol.shift(1)<vol.shift(1).rolling(90).median();active=(close>high.shift(1).rolling(20).max())&compression
        rank=(close/close.shift(20)-1).where(active);pick=rank.fillna(float("-inf")).idxmax(axis=1).where(rank.notna().any(axis=1))
    else:
        rank=(close/close.shift(20)-1).where(close>mean);rank=rank.where(rank>0);pick=rank.fillna(float("-inf")).idxmax(axis=1).where(rank.notna().any(axis=1));pick=pick.where(close.index.dayofweek==0).ffill()
    return pd.DataFrame({s:(pick==s).astype(float) for s in close.columns},index=close.index)

def main():
    if RESULT.exists():raise SystemExit('Study completed; budget frozen.')
    prior=json.loads(PLAN.read_text(encoding='utf-8')) if PLAN.exists() else None
    lake=Lake();e=engine_for();guard_database(e);data={};filters={};hashes={};excluded={}
    for s in SYMBOLS:
        entry=lake.catalog.get(s+'|1d')
        if not entry or entry.get('quality_flags') or not lake.verify(s,'1d'):excluded[s]='QUALITY_OR_MISSING';continue
        data[s]=lake.frame(s,'1d');hashes[s]=entry['sha256']
    with e.connect() as c:
        for symbol,metadata in c.execute(text('SELECT symbol,metadata FROM research.instruments WHERE symbol=ANY(:s)'),{'s':list(data)}):
            f={v['filterType']:v for v in metadata['filters']};lot=f['LOT_SIZE'];n=f.get('NOTIONAL',f.get('MIN_NOTIONAL',{}));filters[symbol]={'step':lot['stepSize'],'minimum':n.get('minNotional','0'),'min_qty':lot['minQty'],'max_qty':lot['maxQty']}
    if set(data)!=set(filters) or 'ETHUSDT' not in data:raise RuntimeError('Public current filters missing')
    close=pd.DataFrame({s:f.close for s,f in data.items()}).sort_index().loc['2023-06-01':'2026-12-12'];opening=pd.DataFrame({s:f.open for s,f in data.items()}).reindex(close.index);high=pd.DataFrame({s:f.high for s,f in data.items()}).reindex(close.index);volume=pd.DataFrame({s:f.volume for s,f in data.items()}).reindex(close.index)
    if close.isna().any().any() or opening.isna().any().any():raise RuntimeError('Common data gaps: cannot simulate')
    plan={'at':datetime.now(timezone.utc).isoformat(),'commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'runner_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'universe_requested':SYMBOLS,'included':list(data),'excluded':excluded,'data_hashes':hashes,'start':str(close.index[0]),'end':str(close.index[-1]),'prior_period_explored':True,'independent_oos':False,'hypotheses':KINDS,'definitions':'dip5 -8% and SMA200; exit SMA20/SMA200; volume variant >1.5x20d; compression 20d vol below prior90d median and 20d high breakout; 20d positive momentum above SMA200 weekly; scanner chooses ONE ranked position, deterministic fixed symbol order on ties. Daily rebalance except weekly momentum.','cost_multipliers':['1','2'],'capitals':CAPITALS,'filters_snapshot_current_only':filters,'variants_budget':5,'scenarios':60,'execution':'signal close next open; shared cash; maker assumptions not used','criteria':{'pf_min':1.3,'sharpe_min':1,'max_drawdown':.2,'positive_expectancy':True,'independent_oos_positive':True,'robust_costs_2x':True,'risk_adjusted_benchmark':True},'liquidity':'Curated preselected symbols; historical liquidity/spread and delisted membership NOT reconstructed, execution eligibility UNKNOWN','timeframes':'1d primary; intraday existing data gaps block comparison, 15m/30m unavailable','no_execution_authorized':True}
    if prior:
        for key in ['universe_requested','included','data_hashes','start','end','hypotheses','definitions','cost_multipliers','capitals','filters_snapshot_current_only','criteria']:
            if plan[key]!=prior[key]:raise RuntimeError('Prerecorded study input changed: '+key)
    else:
        with PLAN.open('x',encoding='utf-8') as f:json.dump(plan,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
    output=[];started=time.monotonic()
    for kind in KINDS:
        target=signals(kind,close,high,volume)
        for cap in CAPITALS:
            for mult in ['1','2']:
                result,curve=simulate_rotation(opening,close,target,filters,D(cap),D(mult));returns=curve.pct_change().fillna(0);monthly=(1+returns).resample('ME').prod()-1;monthly_profit=curve.resample('ME').last().diff();monthly_profit.iloc[0]=curve.resample('ME').last().iloc[0]-float(cap)
                result.update(kind=kind,cost_multiplier=mult,monthly_median=float(monthly.median()),monthly_profit_usdt_median=float(monthly_profit.median()),months_positive=int((monthly>0).sum()),months_negative=int((monthly<0).sum()),worst_month=float(monthly.min()),monthly_profit_total=float(monthly_profit.sum()),months=len(monthly),fills_per_month=result['fills']/len(monthly),gross_realized_sell_fills_not_trades=result['realized_sell_fills'],benchmark_cash_final=cap,exposure_benchmark='NOT_COMPUTED',economic_status='INSUFFICIENT_DATA')
                output.append(result)
        print(kind,'done',flush=True)
    RESULT.write_text(json.dumps(clean({'plan_sha256':hashlib.sha256(PLAN.read_bytes()).hexdigest(),'elapsed_seconds':round(time.monotonic()-started,2),'rows':output,'approved':0,'financial_authorized':False}),ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
if __name__=='__main__':main()
