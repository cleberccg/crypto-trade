"""CT_EXIT_1412. Fixed offline jobs with no access to trading or credentials."""
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
import sys

import pandas as pd
from research_platform.lake import Lake
from scripts.ct_protect_1412 import (read_filters, load_frames, targets, ASSETS,
    SimulationConfig, ExecutionModel, Decimal, simulate)
from scripts.ct_exit_signals import exit_target


def evaluate(task):
    symbol, frame, btc, filt, period, capital = task
    bases = {'sma': (frame.close > frame.close.rolling(200).mean()).astype(float),
             'protect': targets(frame.close, btc)}
    history = frame
    if period:
        frame = frame.loc[f'{period-1}-12-31':f'{period}-12-31']
        assert len(frame) == {2024:367, 2025:366, 2026:335}[period]
    signals = {'hold': pd.Series(1., index=frame.index)}
    for name, full in bases.items():
        base = full.loc[frame.index]
        signals[name] = base
        for mode in ('half', 'atr'):
            signals[name+'_'+mode] = exit_target(history.loc[:frame.index[-1]], base.reindex(history.loc[:frame.index[-1]].index, fill_value=0.), mode).loc[frame.index]
    rows = []
    cfg = SimulationConfig(initial_capital=Decimal(capital), symbol=symbol)
    for mult in (1, 2):
        model = ExecutionModel(taker_fee=Decimal('.001')*mult, spread_bps=Decimal(2)*mult,
                               slippage_bps=Decimal(3)*mult, latency_bars=1, seed=7)
        for key, signal in signals.items():
            assert signal.index.equals(frame.index) and signal.between(0, 1).all()
            r = simulate(frame, signal, cfg, model, filters=filt)
            e = pd.concat([pd.Series([float(capital)]), r.equity.reset_index(drop=True)], ignore_index=True)
            assert e.notna().all()
            rows.append(dict(asset=symbol, year=period, capital=capital, mult=mult, rule=key,
                final=float(r.final_equity), peak=float(e.max()), giveback=float(e.max()-e.iloc[-1]),
                dd=float((1-e/e.cummax()).max()*100), trades=len(r.trades),
                rejects=sum(x['kind'].startswith('REJECTED') or x['kind']=='NO_QUANTITY_AFTER_ROUNDING' for x in r.events),
                costs={k:str(v) for k,v in r.costs.items()}, run_hash=r.run_hash))
    return rows


if __name__ == '__main__':
    filters = read_filters([sys.argv[1]])
    frames, hashes = load_frames(Lake())
    tasks = [(asset, frames[asset], frames['BTCUSDT'].close, filters[asset][0], year, capital)
             for asset in ASSETS for year,capital in [(0,20),(0,10),(2024,20),(2025,20),(2026,20)]]
    with ProcessPoolExecutor(max_workers=6) as pool:
        rows = [r for group in pool.map(evaluate, tasks) for r in group]
    assert len(rows)==210
    print(json.dumps(dict(rows=rows, hashes=hashes, filters={k:v[1] for k,v in filters.items()},
        code={p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in
              ['scripts/ct_exit_signals.py','scripts/ct_exit_batch.py','scripts/ct_protect_1412.py']},
        year_zero='full period', independent_oos=False), indent=2, allow_nan=False))
