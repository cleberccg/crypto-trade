"""Prospective public-trade queue model. Estimates only; never sends orders."""
import math
from datetime import datetime, timezone

PAIRS = {'BTCFDUSD': .00001, 'BNBFDUSD': .001}
MAX_AGE = 60

def observe(state, row):
    symbol = row.get('symbol')
    if symbol not in PAIRS or 'trade_feed_id' not in row:
        return
    makers = state.setdefault('maker_estimates', {})
    if symbol not in makers:
        makers[symbol] = {'started_at': row['received_at'], 'cash': 20.0, 'capital_initial': 20.0, 'position': None, 'order': None, 'estimated_fills': 0, 'cycles': 0, 'wins': 0, 'realized_pnl': 0.0, 'cancellations': 0, 'equity': 20.0, 'status': 'ESTIMATE_NOT_VERIFIED_FILL', 'fee_assumption': '0% maker promotion, unverified for account'}
    w = makers[symbol]
    try:
        now = datetime.fromisoformat(row['received_at']).timestamp()
        bid, ask = float(row['bid']), float(row['ask'])
        bqty, aqty = float(row['bid_qty']), float(row['ask_qty'])
        if row['depth_age_ms'] > 1500 or not all(math.isfinite(x) and x > 0 for x in (bid,ask,bqty,aqty)) or bid >= ask:
            w['order'] = None
            return
        order = w['order']
        if order:
            same_price = (bid if order['side'] == 'buy' else ask) == order['price']
            if not same_price or not row.get('trade_feed_complete') or row['trade_feed_id'] != order['feed'] or now-order['created'] > MAX_AGE:
                w['order'] = None; w['cancellations'] += 1
            else:
                for price, quantity, buyer_maker, _ in row.get('agg_trades', []):
                    if float(price) == order['price'] and bool(buyer_maker) == (order['side'] == 'buy'):
                        order['traded'] += float(quantity)
                if order['traded'] >= order['queue'] + order['quantity']:
                    qty = order['quantity']; price = order['price']; w['estimated_fills'] += 1
                    if order['side'] == 'buy':
                        w['cash'] -= qty*price; w['position'] = {'quantity': qty, 'cost': qty*price, 'entry_price': price}
                    else:
                        proceeds = qty*price; pnl = proceeds-w['position']['cost']; w['cash'] += proceeds; w['realized_pnl'] += pnl; w['cycles'] += 1; w['wins'] += int(pnl > 0); w['position'] = None
                    w['order'] = None
        elif row.get('trade_feed_complete'):
            pos = w['position']; side = 'sell' if pos else 'buy'; price = ask if pos else bid
            qty = pos['quantity'] if pos else math.floor(w['cash']/price/PAIRS[symbol])*PAIRS[symbol]
            if qty*price >= 5 and (not pos or price >= pos['entry_price']*1.001):
                w['order'] = {'side':side,'price':price,'quantity':qty,'queue':aqty if pos else bqty,'traded':0.0,'created':now,'feed':row['trade_feed_id']}
        pos = w['position']; w['equity'] = w['cash'] + (pos['quantity']*bid*(1-.0013) if pos else 0)
    except (ValueError, TypeError, KeyError, OverflowError):
        w['order'] = None
