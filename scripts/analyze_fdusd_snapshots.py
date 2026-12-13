"""Exploratory public-snapshot study; reads no credentials and never sends orders."""
import bisect
import gzip
import json
import math
from datetime import datetime
from pathlib import Path

ROOT = Path('/app/.research-local/microstructure-continuous')
SIZES = (5, 10, 15, 20, 30)
PAIRS = ('BTCFDUSD', 'BNBFDUSD', 'BTCUSDT', 'BNBUSDT')

def t(row):
    return datetime.fromisoformat(row['received_at']).timestamp()

def main():
    files = sorted(ROOT.glob('*.jsonl.gz'))
    rows = []
    for file in files:
        with gzip.open(file, 'rt', encoding='utf-8') as source:
            rows.extend(json.loads(line) for line in source)
    by_pair = {symbol: [] for symbol in PAIRS}
    groups = {}
    for row in rows:
        if row['depth_age_ms'] > 1500:
            continue
        if row['symbol'] in by_pair:
            by_pair[row['symbol']].append(row)
        groups.setdefault(row['received_at'], {})[row['symbol']] = row
    results = []
    for symbol, data in by_pair.items():
        times = [t(r) for r in data]
        for direction in ('reversal', 'momentum'):
            for size in SIZES:
                pnl = []
                stress = []
                rejected = 0
                next_free = 0
                for i, signal in enumerate(data):
                    if i < next_free:
                        continue
                    previous = bisect.bisect_right(times, times[i] - 10) - 1
                    if previous < 0 or times[i] - times[previous] > 12:
                        continue
                    midpoint = lambda x: (float(x['bid']) + float(x['ask'])) / 2
                    change = midpoint(signal) / midpoint(data[previous]) - 1
                    if not (change <= -.0005 if direction == 'reversal' else change >= .0005):
                        continue
                    entry = i + 1
                    if entry >= len(data) or times[entry] - times[i] > 2:
                        rejected += 1
                        continue
                    end = bisect.bisect_left(times, times[entry] + 30)
                    if end >= len(data) or times[end] - times[entry] > 32:
                        rejected += 1
                        continue
                    ask, bid = float(data[entry]['ask']), float(data[end]['bid'])
                    qty = size / (ask * 1.001)
                    if qty > float(data[entry]['ask_qty']) or qty > float(data[end]['bid_qty']):
                        rejected += 1
                        continue
                    value = qty * bid * .999 - size
                    pnl.append(value)
                    stress.append(qty / 1.0003 * bid * .999 * .9997 - size)
                    next_free = end + 1
                results.append({'pair': symbol, 'hypothesis': direction, 'size': size, 'trades': len(pnl), 'rejected': rejected, 'net': sum(pnl), 'stressed_net': sum(stress), 'wins': sum(v > 0 for v in pnl), 'minimum_trade': min(pnl) if pnl else None})
    triangles = []
    for size in SIZES:
        vals = {'usdt_bnb_fdusd_usdt': [], 'usdt_fdusd_bnb_usdt': []}
        for group in groups.values():
            if not all(s in group for s in ('BNBUSDT', 'BNBFDUSD', 'FDUSDUSDT')):
                continue
            a,b,c = (group[s] for s in ('BNBUSDT','BNBFDUSD','FDUSDUSDT'))
            bnb = size / float(a['ask']) * .999
            fdusd = bnb * float(b['bid']) * .999
            if bnb <= min(float(a['ask_qty']), float(b['bid_qty'])) and fdusd <= float(c['bid_qty']):
                vals['usdt_bnb_fdusd_usdt'].append(fdusd * float(c['bid']) - size)
            fdusd = size / float(c['ask'])
            bnb = fdusd / float(b['ask']) * .999
            if fdusd <= float(c['ask_qty']) and bnb <= min(float(b['ask_qty']),float(a['bid_qty'])):
                vals['usdt_fdusd_bnb_usdt'].append(bnb * float(a['bid']) * .999 - size)
        for direction, outcomes in vals.items():
            triangles.append({'size': size, 'direction': direction, 'samples': len(outcomes), 'best': max(outcomes) if outcomes else None, 'positive': sum(x > 0 for x in outcomes)})
    timestamps = sorted(t(r) for r in rows)
    print(json.dumps({'segments':len(files),'samples':len(rows),'from':datetime.fromtimestamp(timestamps[0]).astimezone().isoformat() if timestamps else None,'to':datetime.fromtimestamp(timestamps[-1]).astimezone().isoformat() if timestamps else None,'taker':results,'triangular':triangles,'warning':'Exploratory snapshots, no symbol filter checks, queue model, rounding, or guaranteed execution; fee and slippage assumptions only.'}, indent=2))

if __name__ == '__main__':
    main()
