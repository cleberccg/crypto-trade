"""Offline CT_LOW_1512. Supply filters from first phase2_experiments.jsonl config."""
import json
from decimal import Decimal as D
import pandas as pd
from research_platform.lake import Lake
from research_platform.rotation import monthly_targets, simulate_rotation

if 'filters' not in globals():
    with open('docs/phase2/phase2_experiments.jsonl') as fp:
        filters = json.loads(next(fp))['config']['filters']
lake = Lake()
frames = {}
for asset in 'BTC ETH BNB SOL XRP LINK'.split():
    s = asset+'USDT'
    entry = lake.catalog[s+'|1d']
    assert not entry.get('quality_flags') and lake.verify(s,'1d',entry['sha256'])
    f = lake.frame(s,'1d','2021-01-01','2026-11-30',dataset_sha256=entry['sha256'])
    assert f.index.equals(pd.date_range('2021-01-01','2026-11-30',tz='UTC'))
    frames[s] = f
c = pd.DataFrame({s:f.close for s,f in frames.items()})
o = pd.DataFrame({s:f.open for s,f in frames.items()})
assert (c>0).all().all() and (o>0).all().all()
base = monthly_targets(c)
gate = base.copy()
gate.loc[base.notna().all(axis=1) & ((c>c.rolling(200).mean()).sum(axis=1)<4)] = 0.
hold = base.copy()
hold[:] = float('nan')
hold.loc['2021-07-31'] = [1.,0.,0.,0.,0.,0.]
for name, target in [('breadth',gate),('base',base),('btc',hold)]:
    for m in (1,2):
        start = '2021-07-31'
        r,_ = simulate_rotation(o.loc[start:],c.loc[start:],target.loc[start:],filters,D(20),D(m))
        print(json.dumps(dict(rule=name,m=m,**{k:round(float(r[k]),6) for k in
            ['capital_final','max_drawdown','fees','slippage_and_half_spread','fills','rejected_orders','unrealized_pnl']})))