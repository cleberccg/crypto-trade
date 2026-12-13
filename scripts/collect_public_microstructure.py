"""Bounded public-only observation; never reads credentials or sends financial requests."""
import asyncio
import gzip
import json
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import websockets
from observe_public_microstructure import levels

ROOT = Path('/app/.research-local/microstructure-continuous')
LIMIT = 20 * 1024 * 1024
SYMBOLS = ('btcusdt', 'ethusdt', 'bnbusdt', 'usdtbrl', 'usdcbrl', 'usdcusdt', 'fdusdusdt', 'btcfdusd', 'ethfdusd', 'bnbfdusd')
TRADES = frozenset(('btcusdt', 'ethusdt', 'bnbusdt', 'btcfdusd', 'bnbfdusd', 'ethfdusd'))
STREAMS = [s + '@depth5@100ms' for s in SYMBOLS] + [s + '@aggTrade' for s in sorted(TRADES)]
URL = 'wss://stream.binance.com:443/stream?streams=' + '/'.join(STREAMS)

def heartbeat(state, used):
    value = {'at': datetime.now(timezone.utc).isoformat(), 'state': state, 'compressed_bytes': used, 'limit_bytes': LIMIT, 'orders_enabled': False}
    tmp = ROOT / 'heartbeat.tmp'
    tmp.write_text(json.dumps(value), encoding='utf-8')
    tmp.replace(ROOT / 'heartbeat.json')

def persist(rows, used):
    if not rows:
        return used, False
    raw = ''.join(json.dumps(row, separators=(',', ':')) + '\n' for row in rows).encode()
    compressed = gzip.compress(raw, mtime=0)
    if used + len(compressed) > LIMIT:
        return used, True
    target = ROOT / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '-' + uuid4().hex + '.jsonl.gz')
    temporary = target.with_suffix('.tmp')
    with temporary.open('xb') as out:
        out.write(compressed)
    temporary.replace(target)
    return used + len(compressed), False

async def run():
    ROOT.mkdir(parents=True, exist_ok=True)
    used = sum(p.stat().st_size for p in ROOT.glob('*.jsonl.gz'))
    full = used >= LIMIT
    while True:
        if full:
            used = sum(p.stat().st_size for p in ROOT.glob('*.jsonl.gz'))
            if used < LIMIT:
                full = False
                continue
            heartbeat('quota_full', used)
            await asyncio.sleep(60)
            continue
        heartbeat('connecting', used)
        rows, books = [], {}
        flow = {s: [Decimal(0), Decimal(0), 0] for s in TRADES}
        ticks = {s: [] for s in TRADES}
        incomplete = {s: False for s in TRADES}
        previous_id = {}
        connection_id = uuid4().hex
        last_sample = last_flush = time.monotonic()
        try:
            async with websockets.connect(URL, open_timeout=15, close_timeout=5, max_size=1048576, max_queue=1000, proxy=None) as ws:
                heartbeat('collecting', used)
                while True:
                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=10)
                    except asyncio.TimeoutError:
                        raise ConnectionError('public stream idle')
                    now = time.monotonic()
                    event = json.loads(msg)
                    symbol = event['stream'].split('@')[0]
                    data = event['data']
                    if '@depth' in event['stream']:
                        try:
                            books[symbol] = (now, levels(data), data['bids'], data['asks'])
                        except (ValueError, KeyError, ArithmeticError):
                            continue
                    elif symbol in flow:
                        flow[symbol][1 if data['m'] else 0] += Decimal(data['p']) * Decimal(data['q'])
                        flow[symbol][2] += 1
                        trade_id = int(data['a'])
                        if symbol in previous_id and trade_id != previous_id[symbol] + 1:
                            incomplete[symbol] = True
                        previous_id[symbol] = trade_id
                        if len(ticks[symbol]) < 500:
                            ticks[symbol].append([data['p'], data['q'], data['m'], trade_id])
                        else:
                            incomplete[symbol] = True
                    if now - last_sample >= 1:
                        at = datetime.now(timezone.utc).isoformat()
                        for sym, (stamp, book, bids, asks) in books.items():
                            row = {'received_at': at, 'symbol': sym.upper(), 'depth_age_ms': round((now-stamp)*1000), **book, 'bids': bids, 'asks': asks}
                            if sym in flow:
                                row.update({'aggressive_buy_quote': str(flow[sym][0]), 'aggressive_sell_quote': str(flow[sym][1]), 'aggregate_trades': flow[sym][2], 'agg_trades': ticks[sym], 'trade_feed_complete': not incomplete[sym], 'trade_feed_id': connection_id})
                            rows.append(row)
                        flow = {s: [Decimal(0), Decimal(0), 0] for s in TRADES}
                        ticks = {s: [] for s in TRADES}
                        incomplete = {s: False for s in TRADES}
                        last_sample = now
                    if now - last_flush >= 60:
                        used = sum(p.stat().st_size for p in ROOT.glob('*.jsonl.gz'))
                        used, full = persist(rows, used)
                        rows = []
                        heartbeat('quota_full' if full else 'collecting', used)
                        last_flush = now
                        if full:
                            break
        except (OSError, ValueError, KeyError, ArithmeticError, websockets.exceptions.WebSocketException):
            used = sum(p.stat().st_size for p in ROOT.glob('*.jsonl.gz'))
            used, full = persist(rows, used)
            heartbeat('quota_full' if full else 'disconnected', used)
            await asyncio.sleep(15)

if __name__ == '__main__':
    asyncio.run(run())
