"""Fixed calendar restarts, exploratory only. Prior bar seeds the first open."""
from scripts.ct_protect_1412 import (read_filters,load_frames,targets,ASSETS,
    SimulationConfig,ExecutionModel,Decimal,simulate,summary)
from research_platform.lake import Lake
import json,sys
import pandas as pd

def study(path):
    filters=read_filters([path])
    frames,hashes=load_frames(Lake())
    rows=[]
    for asset in ASSETS:
        frame=frames[asset]
        signal=targets(frame.close,frames['BTCUSDT'].close)
        for year in (2024,2025,2026):
            window=frame.loc[f'{year-1}-12-31':f'{year}-12-31']
            assert len(window)=={2024:367,2025:366,2026:335}[year]
            cfg=SimulationConfig(initial_capital=Decimal('20'),symbol=asset)
            for mult in (1,2):
                model=ExecutionModel(taker_fee=Decimal('.001')*mult,spread_bps=Decimal(2)*mult,slippage_bps=Decimal(3)*mult,latency_bars=1,seed=7)
                def run(t):
                    return summary(simulate(window,t,cfg,model,filters=filters[asset][0]))
                rows.append(dict(asset=asset,year=year,mult=mult,
                    strategy=run(signal.loc[window.index]),
                    hold=run(pd.Series(1.,index=window.index))))
    return dict(hashes=hashes,rows=rows,independent_oos=False,end='2026-11-30',cash=20)

if __name__=='__main__':
    print(json.dumps(study(sys.argv[1]),indent=2,allow_nan=False))