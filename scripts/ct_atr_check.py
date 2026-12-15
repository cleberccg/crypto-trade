import json,sys
from datetime import datetime
import pandas as pd
from scripts.ct_exit_batch import Lake,Decimal,ExecutionModel,SimulationConfig,simulate,exit_target
from risk.exchange_filters import SymbolFilters
from simulation.engine import validate_frame

def check(public):
    lake=Lake()
    out=[]
    for start,end,assets in [('2021-01-01','2023-05-31','SOL XRP LINK BTC ETH BNB'),('2023-06-01','2026-11-30','BTC ETH BNB')]:
        for coin in assets.split():
            symbol=coin+'USDT'
            snap,stamp=public[symbol]
            assert snap['symbol']==symbol and snap['status']=='TRADING'
            filters=SymbolFilters.from_binance_symbol(snap,captured_at=datetime.fromisoformat(stamp),source='PUBLIC_CURRENT')
            entry=lake.catalog[symbol+'|1d']
            assert not entry.get('quality_flags') and lake.verify(symbol,'1d',entry['sha256'])
            f=lake.frame(symbol,'1d',start,end,dataset_sha256=entry['sha256'])
            validate_frame(f)
            assert f.index.equals(pd.date_range(start,end,tz='UTC'))
            base=(f.close>f.close.rolling(200).mean()).astype(float)
            cfg=SimulationConfig(initial_capital=Decimal(10),symbol=symbol)
            for mult in [1,2]:
                model=ExecutionModel(taker_fee=Decimal('.001')*mult,spread_bps=Decimal(2)*mult,slippage_bps=Decimal(3)*mult,latency_bars=1,seed=7)
                for name,sig in [('hold',base*0+1),('sma',base),('atr',exit_target(f,base,'atr'))]:
                    r=simulate(f,sig,cfg,model,filters=filters)
                    e=r.equity
                    out.append(dict(symbol=coin,start=start,end=end,mult=mult,rule=name,final=float(r.final_equity),dd=100*float((1-e/e.cummax().clip(lower=10)).max()),trades=len(r.trades),rejects=sum(x['kind'].startswith('REJECTED') or x['kind']=='NO_QUANTITY_AFTER_ROUNDING' for x in r.events),run_hash=r.run_hash,data=entry['sha256'],filters_at=stamp))
    assert len(out)==54
    return out

if __name__=='__main__':
    print(json.dumps(check(json.load(sys.stdin)),indent=2,allow_nan=False))
