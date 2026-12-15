"""Bounded, public-data-only prospective research. No exchange clients or orders."""
import gzip
import json
import math
import time
import copy
from datetime import datetime, timezone
from pathlib import Path
from research_platform.maker_estimate import observe as observe_maker
from research_platform.economic_triage import assess

SOURCE = Path('/app/.research-local/microstructure-continuous')
DEST = Path('/app/.research-local/discovery')
CAPITAL = 20.0
FEE = .001
SLIP = .0003
HORIZON = 30
SYMBOLS = {'BTCUSDT': .00001, 'BTCFDUSD': .00001, 'BNBUSDT': .001, 'BNBFDUSD': .001, 'ETHUSDT': .0001, 'ETHFDUSD': .0001}

def timestamp(row):
    return datetime.fromisoformat(row['received_at']).timestamp()

def initial(files):
    now = datetime.now(timezone.utc).isoformat()
    wallets = {}
    for symbol in SYMBOLS:
        for family in ('reversal', 'momentum'):
            key = family + ':' + symbol
            wallets[key] = {'symbol': symbol, 'family': family, 'capital_initial': CAPITAL, 'cash': CAPITAL, 'position': None, 'pending': None, 'signals': 0, 'rejected': 0, 'trades': 0, 'wins': 0, 'fees': 0.0, 'realized_pnl': 0.0, 'peak_equity': CAPITAL, 'max_drawdown': 0.0, 'equity': CAPITAL, 'recent': []}
    return {'version': 1, 'started_at': now, 'updated_at': now, 'last_file': max((p.name for p in files), default=''), 'protected_through': max((p.name for p in files), default=''), 'wallets': wallets, 'triangle': {'samples': 0, 'positive_snapshots': 0, 'best_usdt': None}, 'events': [], 'classification': 'INSUFFICIENT_DATA', 'live_candidates': 0, 'orders_enabled': False, 'limitations': ['Prospective simulated observations only; no historical replay', 'Maker queue and execution unknown', 'Public filters are provisional and account eligibility is unknown', 'No real money, no automatic parameter tuning']}

def event(state, row, wallet, action, detail):
    state['events'].append({'at': row['received_at'], 'strategy': wallet, 'action': action, 'detail': detail})
    state['events'] = state['events'][-100:]

def step(state, row):
    symbol = row['symbol']
    if symbol not in SYMBOLS or row['depth_age_ms'] > 1500:
        return
    try:
        now = timestamp(row); bid = float(row['bid']); ask = float(row['ask'])
        bqty = float(row['bid_qty']); aqty = float(row['ask_qty'])
        if not all(math.isfinite(x) and x > 0 for x in (bid, ask, bqty, aqty)) or bid > ask:
            return
    except (KeyError, ValueError, TypeError):
        return
    mid = (bid + ask) / 2
    for family in ('reversal', 'momentum'):
        key = family + ':' + symbol; w = state['wallets'][key]
        if state.get('intraday_retired') and not w['position']:
            w['pending'] = None
            continue
        history = w['recent']; history.append([now, mid]); w['recent'] = [v for v in history if now-v[0] <= 12][-20:]
        pos = w['position']; pending = w['pending']
        if pos and now >= pos['entered'] + HORIZON:
            qty = pos['quantity']; proceeds = qty * bid * (1-SLIP); fee = proceeds * FEE
            if qty <= bqty and proceeds >= 5:
                w['cash'] += proceeds-fee; profit = proceeds-fee-pos['cost']; w['realized_pnl'] += profit; w['fees'] += fee; w['trades'] += 1; w['wins'] += int(profit > 0); w['position'] = None
                hour = datetime.fromtimestamp(now,timezone.utc).strftime('%H'); hours = w.setdefault('by_hour_utc',{}); bucket = hours.setdefault(hour,{'trades':0,'net':0.0}); bucket['trades'] += 1; bucket['net'] += profit
                if 'entry_mid' in pos:
                    costs=w.setdefault('cost_diagnostics',{'closed_trades':0,'fees':0.0,'spread':0.0,'slippage':0.0,'midpoint_pnl':0.0})
                    costs['closed_trades']+=1; costs['fees']+=pos['entry_fee']+fee; costs['spread']+=qty*((pos['entry_ask']-pos['entry_mid'])+(mid-bid)); costs['slippage']+=qty*(pos['entry_ask']+bid)*SLIP; costs['midpoint_pnl']+=qty*(mid-pos['entry_mid'])
                event(state, row, key, 'SIMULATED_EXIT', {'quantity': qty, 'bid': bid, 'fee': fee, 'pnl_quote': profit, 'slippage_bps': 3})
            else:
                w['rejected'] += 1
                if not pos.get('exit_rejected'): event(state, row, key, 'EXIT_DEFERRED', {'reason': 'DEPTH_OR_MIN_NOTIONAL'}); pos['exit_rejected'] = True
        elif pending and now > pending['at']:
            w['pending'] = None
            if now - pending['at'] > 2:
                w['rejected'] += 1; event(state, row, key, 'REJECTED', {'reason': 'STALE_ENTRY'})
            else:
                price = ask*(1+SLIP); stepqty = SYMBOLS[symbol]; qty = math.floor(w['cash']/(price*(1+FEE))/stepqty)*stepqty; cost = qty*price; fee = cost*FEE
                if cost < 5 or qty > aqty or cost+fee > w['cash']+1e-9:
                    w['rejected'] += 1; event(state, row, key, 'REJECTED', {'reason': 'MIN_NOTIONAL_DEPTH_OR_CAPITAL'})
                else:
                    w['cash'] -= cost+fee; w['fees'] += fee; w['position'] = {'quantity': qty, 'cost': cost+fee, 'entered': now, 'entry_mid':mid, 'entry_ask':ask, 'entry_fee':fee}
                    event(state, row, key, 'SIMULATED_ENTRY', {'quantity': qty, 'ask': ask, 'fee': fee, 'slippage_bps': 3, 'spread_bps': (ask-bid)/mid*10000})
        elif not pos and not pending:
            old = next((v for v in w['recent'] if 10 <= now-v[0] <= 12), None)
            if old:
                change = mid/old[1]-1
                if (family == 'reversal' and change <= -.0005) or (family == 'momentum' and change >= .0005):
                    w['signals'] += 1; w['pending'] = {'at': now}; event(state, row, key, 'SIGNAL', {'change_10s': change, 'next_snapshot_entry': True})
        pos = w['position']; equity = w['cash'] + (pos['quantity']*bid*(1-SLIP)*(1-FEE) if pos else 0)
        w['equity'] = equity; w['peak_equity'] = max(w['peak_equity'],equity); w['max_drawdown'] = max(w['max_drawdown'], (w['peak_equity']-equity)/w['peak_equity'])

def process(state, rows):
    group = {}
    def triangle(g):
        if not all(s in g for s in ('BNBUSDT','BNBFDUSD','FDUSDUSDT')): return
        a,b,c = (g[s] for s in ('BNBUSDT','BNBFDUSD','FDUSDUSDT'))
        if any(v['depth_age_ms'] > 1500 for v in (a,b,c)): return
        try:
            qty = CAPITAL/float(a['ask'])*(1-FEE); fd = qty*float(b['bid'])*(1-FEE)
            if qty <= min(float(a['ask_qty']),float(b['bid_qty'])) and fd <= float(c['bid_qty']):
                pnl = fd*float(c['bid'])-CAPITAL; x=state['triangle']; x['samples']+=1; x['positive_snapshots']+=int(pnl>0); x['best_usdt']=pnl if x['best_usdt'] is None else max(x['best_usdt'],pnl)
            reverse_fd=CAPITAL/float(c['ask']); reverse_bnb=reverse_fd/float(b['ask'])*(1-FEE)
            if reverse_fd <= float(c['ask_qty']) and reverse_bnb <= min(float(b['ask_qty']),float(a['bid_qty'])):
                reverse_pnl=reverse_bnb*float(a['bid'])*(1-FEE)-CAPITAL
                rev=state.setdefault('triangle_reverse',{'samples':0,'positive_snapshots':0,'best_usdt':None}); rev['samples']+=1; rev['positive_snapshots']+=int(reverse_pnl>0); rev['best_usdt']=reverse_pnl if rev['best_usdt'] is None else max(rev['best_usdt'],reverse_pnl)
        except (KeyError, ValueError, ZeroDivisionError): return
    current = None
    for row in rows:
        at = row.get('received_at')
        if not at or timestamp(row) < datetime.fromisoformat(state['started_at']).timestamp(): continue
        observed=state.setdefault('triage_observed_days',[]); day=at[:10]
        if day not in observed: observed.append(day); del observed[:-400]
        if at != current:
            if group: triangle(group)
            group = {}; current = at
        group[row['symbol']] = row
        step(state,row)
        observe_maker(state,row)
    if group: triangle(group)
    state['updated_at'] = datetime.now(timezone.utc).isoformat()
    state['research_triage'] = assess(state)

def save(state):
    tmp = DEST/'state.tmp'; tmp.write_text(json.dumps(state,allow_nan=False),encoding='utf-8'); tmp.replace(DEST/'state.json')

def run():
    DEST.mkdir(parents=True,exist_ok=True); path = DEST/'state.json'; files = sorted(SOURCE.glob('*.jsonl.gz'))
    state = json.loads(path.read_text(encoding='utf-8')) if path.exists() else initial(files)
    # Retire the fixed 10s/30s cohort only. Keep exits and independent observers.
    state['intraday_retired'] = True
    for wallet in state['wallets'].values():
        wallet['pending'] = None
    save(state)
    while True:
        try:
            for file in sorted(SOURCE.glob('*.jsonl.gz')):
                if file.name <= state['last_file']: continue
                with gzip.open(file,'rt',encoding='utf-8') as stream: rows = [json.loads(line) for line in stream]
                candidate = copy.deepcopy(state)
                process(candidate,rows); candidate['last_file'] = file.name; save(candidate); state = candidate
            # Only remove post-start, already processed segments older than two hours.
            for file in SOURCE.glob('*.jsonl.gz'):
                if state['protected_through'] < file.name <= state['last_file'] and time.time()-file.stat().st_mtime > 7200:
                    file.unlink()
            state.pop('error',None); state['heartbeat_at'] = datetime.now(timezone.utc).isoformat(); save(state)
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            state['error'] = type(exc).__name__; save(state)
        time.sleep(15)

if __name__ == '__main__': run()
