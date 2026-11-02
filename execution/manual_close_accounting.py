"""Accounting for an ALREADY executed manual close; no exchange or order client.

Offline preparation only. Production use is deliberately unavailable until an
owning-worker integration and a consistent backup procedure have been reviewed.
Reuses the legacy fill/event ledger and its transaction/locking conventions.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import struct

from sqlalchemy import select, text

from execution.legacy_close import Blocked, dec, encode, fills, requests


def same_legacy_quantity(stored, confirmed):
    """Accept exact decimal or its documented historical FLOAT32 representation."""
    return dec(stored) == dec(confirmed) or float(stored) == struct.unpack(
        'f', struct.pack('f', float(confirmed)))[0]


def _executions(order, rows, buyer):
    if (order.get('symbol') != 'ETHUSDT' or order.get('side') != ('BUY' if buyer else 'SELL')
            or order.get('status') != 'FILLED' or not rows or len(rows) >= 1000):
        raise Blocked('INCOMPLETE_OR_UNSUPPORTED_MANUAL_EVIDENCE')
    seen = set()
    for f in rows:
        identity = str(f.get('id', ''))
        if (not identity or identity in seen or str(f.get('orderId')) != str(order['orderId'])
                or f.get('symbol') != 'ETHUSDT' or f.get('isBuyer') is not buyer
                or dec(f['qty']) <= 0 or dec(f['price']) <= 0 or dec(f['commission']) < 0
                or dec(f['quoteQty']) != dec(f['qty']) * dec(f['price'])
                or int(f['time']) < int(order['time'])
                or int(f['time']) > int(order['updateTime'])):
            raise Blocked('INVALID_OR_DUPLICATE_MANUAL_FILL')
        seen.add(identity)
    qty = sum((dec(f['qty']) for f in rows), Decimal(0))
    quote = sum((dec(f['quoteQty']) for f in rows), Decimal(0))
    if (qty != dec(order['executedQty']) or qty != dec(order['origQty'])
            or quote != dec(order['cummulativeQuoteQty'])):
        raise Blocked('MANUAL_FILL_TOTAL_MISMATCH')
    return qty, quote


def _fee(rows):
    total = Decimal(0)
    complete = True
    for f in rows:
        native = dec(f['commission'])
        asset = f['commissionAsset']
        if native == 0:
            continue
        if asset == 'USDT':
            total += native
        elif (asset == 'BNB' and f.get('fee_usdt') is not None
              and f.get('fee_source') == 'REPORTED_BNB_1M_CLOSE_ESTIMATE'
              and f.get('conversion_price') is not None):
            value = dec(f['fee_usdt'])
            if dec(f['conversion_price']) <= 0 or value != native * dec(f['conversion_price']):
                raise Blocked('INVALID_FEE_VALUATION')
            total += value
        else:
            complete = False
    return total if complete else None


def plan_manual_close(trade, entry_order, entry_fills, exit_order, exit_fills):
    """Pure calculation. Evidence must have been obtained through authenticated GETs."""
    if (trade['id'] != 3080 or trade['symbol'] != 'ETH/USDT' or trade['is_paper']
            or trade['status'] != 'OPEN' or trade['strategy_name'] != 'ClassicDonchianBreakout'
            or trade['timeframe'] != '15m' or str(entry_order['orderId']) != '48790652969'
            or exit_order.get('type') != 'LIMIT' or exit_order.get('timeInForce') != 'GTC'):
        raise Blocked('UNEXPECTED_MANUAL_TRADE_IDENTITY')
    quantity, cost = _executions(entry_order, entry_fills, True)
    sold, revenue = _executions(exit_order, exit_fills, False)
    if (quantity != dec('.0038') or sold != quantity
            or not same_legacy_quantity(trade['quantity'], quantity)
            or min(int(f['time']) for f in exit_fills) < max(int(f['time']) for f in entry_fills)):
        raise Blocked('MANUAL_OWNERSHIP_MISMATCH')
    if any(f['commissionAsset'] not in ('BNB', 'USDT') and dec(f['commission']) > 0
           for f in [*entry_fills, *exit_fills]):
        # A base fee would change ownership; this narrow importer does not infer it.
        raise Blocked('UNSUPPORTED_MANUAL_COMMISSION_ASSET')
    entry_fee, exit_fee = _fee(entry_fills), _fee(exit_fills)
    complete = entry_fee is not None and exit_fee is not None
    gross = revenue - cost
    evidence = {'entry_order': entry_order, 'entry_fills': entry_fills,
                'exit_order': exit_order, 'exit_fills': exit_fills}
    exit_bnb = sum((dec(f['commission']) for f in exit_fills
                    if f['commissionAsset'] == 'BNB'), Decimal(0))
    return {'trade_id': 3080, 'evidence': evidence,
            'evidence_sha256': hashlib.sha256(encode(evidence).encode()).hexdigest(),
            'quantity': str(quantity), 'cost': str(cost), 'revenue': str(revenue),
            'entry_fee_usdt': str(entry_fee) if entry_fee is not None else None,
            'exit_fee_usdt': str(exit_fee) if exit_fee is not None else None,
            'gross_pnl': str(gross), 'net_pnl': str(gross-entry_fee-exit_fee) if complete else None,
            'fee_accounting_complete': complete, 'average_price': str(revenue/sold),
            'exit_time': datetime.fromtimestamp(max(int(f['time']) for f in exit_fills)/1000,
                                               timezone.utc).replace(tzinfo=None).isoformat(),
            'exit_bnb': str(exit_bnb), 'authorized_bnb_ceiling': '0.00002000',
            'bnb_ceiling_exceeded': exit_bnb > dec('0.00002000'),
            # Account balance coverage is not a complete account-movement ledger.
            'bnb_provenance': 'REVIEW_REQUIRED'}


def simulate_import(repository, plan):
    """Apply only to a disposable SQLite fixture; NEVER to the production engine.

    Validates the import transaction, deduplication and recovery offline. No LIVE
    flag or environment variable can bypass this guard. Deployment needs a new,
    separately reviewed worker-owned entry point, not removal of this guard.
    """
    if repository.engine.dialect.name != 'sqlite':
        raise Blocked('PRODUCTION_IMPORT_REQUIRES_REVIEWED_WORKER_INTEGRATION')
    ev = plan['evidence']
    if hashlib.sha256(encode(ev).encode()).hexdigest() != plan['evidence_sha256']:
        raise Blocked('ALTERED_MANUAL_PLAN')
    with repository.engine.begin() as c:
        trade = repository.load_trade(c, 3080)
        prior = [json.loads(v) for v in c.execute(text(
            'SELECT payload FROM live_legacy_close_events WHERE trade_id=3080')).scalars()]
        receipt = next((v for v in prior if v.get('kind') == 'MANUAL_EXTERNAL_CLOSE'), None)
        if receipt:
            if any(receipt.get(k) != v for k, v in plan.items()):
                raise Blocked('MANUAL_IMPORT_CONFLICT')
            if trade['status'] != 'CLOSED' or dec(trade['quantity']) != 0:
                raise Blocked('MANUAL_IMPORT_PERSISTENCE_CONFLICT')
            ledger = list(c.execute(select(fills).where(fills.c.trade_id == 3080)).mappings())
            if (len(ledger) != len(ev['exit_fills']) or
                    {r['fill_id'] for r in ledger} != {str(f['id']) for f in ev['exit_fills']}):
                raise Blocked('MANUAL_IMPORT_PERSISTENCE_CONFLICT')
            expected = {str(f['id']): f for f in ev['exit_fills']}
            for row in ledger:
                if json.loads(row['payload']) != expected[row['fill_id']]:
                    raise Blocked('MANUAL_IMPORT_PERSISTENCE_CONFLICT')
            return False
        # Recompute rather than trust mutable computed fields in a supplied plan.
        checked = plan_manual_close(trade, **ev)
        if encode(checked) != encode(plan):
            raise Blocked('ALTERED_MANUAL_PLAN')
        if c.execute(select(requests.c.trade_id)).first():
            raise Blocked('LEGACY_INTENT_REQUIRES_REVIEW')
        pending = c.execute(text("SELECT COUNT(*) FROM orders WHERE UPPER(status) NOT IN "
            "('CLOSED','FILLED','CANCELED','CANCELLED','EXPIRED','EXPIRED_IN_MATCH','REJECTED')")).scalar_one()
        if pending:
            raise Blocked('LOCAL_PENDING_ORDER')
        original = [dict(r) for r in c.execute(text('SELECT * FROM orders WHERE trade_id=3080')).mappings()]
        if (len(original) != 1 or original[0]['id'] != 166
                or str(original[0]['exchange_order_id']) != '48790652969'
                or original[0]['side'] != 'BUY'
                or not same_legacy_quantity(original[0]['filled_quantity'], plan['quantity'])):
            raise Blocked('UNEXPECTED_LOCAL_MANUAL_HISTORY')
        for f in ev['exit_fills']:
            if c.execute(select(fills).where(fills.c.symbol == 'ETH/USDT',
                                             fills.c.fill_id == str(f['id']))).first():
                raise Blocked('MANUAL_FILL_ALREADY_ALLOCATED')
            if c.execute(text('SELECT id FROM orders WHERE exchange_order_id=:id'),
                         {'id': str(f['orderId'])}).first():
                # Multiple fills of this import are inserted below, after this preflight.
                raise Blocked('MANUAL_ORDER_ALREADY_ALLOCATED')
        for f in ev['exit_fills']:
            fee = _fee([f])
            result = c.execute(text("INSERT INTO orders (trade_id,exchange_order_id,symbol,order_type,"
                "side,status,price,quantity,filled_quantity,fee,fee_currency,fee_usdt,fee_source,"
                "fee_conversion_price,base_fee_quantity,timestamp) VALUES "
                "(3080,:oid,'ETH/USDT','LIMIT','SELL','FILLED',:price,:qty,:qty,:fee,:asset,"
                ":usdt,:source,:conversion,0,:time)"),
                {'oid': str(f['orderId']), 'price': float(f['price']), 'qty': float(f['qty']),
                 'fee': float(f['commission']), 'asset': f['commissionAsset'],
                 'usdt': float(fee) if fee is not None else None,
                 'source': f.get('fee_source', 'MISSING'), 'conversion': f.get('conversion_price'),
                 'time': datetime.fromtimestamp(int(f['time'])/1000, timezone.utc).replace(tzinfo=None)})
            c.execute(fills.insert().values(symbol='ETH/USDT', fill_id=str(f['id']), trade_id=3080,
                                           local_order_id=result.lastrowid, payload=encode(f)))
        complete = plan['fee_accounting_complete']
        total_fee = dec(plan['entry_fee_usdt']) + dec(plan['exit_fee_usdt']) if complete else None
        c.execute(text("UPDATE trades SET status='CLOSED',quantity=0,original_quantity=:qty,"
            "entry_price=:entry_price,stake_amount=:cost,exit_price=:exit_price,exit_time=:time,"
            "exit_reason='MANUAL_EXTERNAL_RECONCILED',entry_fee_usdt=:entry_fee,"
            "entry_fee_allocated_usdt=:entry_fee,gross_pnl=:gross,exit_fee_usdt=:exit_fee,"
            "fee_accounting_complete=:complete,total_fees_usdt=:total,fee=:compat,pnl=:net,pnl_pct=:pct "
            "WHERE id=3080 AND status='OPEN' AND is_paper=0"),
            {'qty': float(plan['quantity']), 'entry_price': float(dec(plan['cost'])/dec(plan['quantity'])),
             'cost': float(plan['cost']), 'exit_price': float(plan['average_price']),
             'time': datetime.fromisoformat(plan['exit_time']), 'entry_fee': plan['entry_fee_usdt'],
             'gross': float(plan['gross_pnl']), 'exit_fee': plan['exit_fee_usdt'], 'complete': complete,
             'total': float(total_fee) if complete else None, 'compat': float(total_fee) if complete else 0,
             'net': plan['net_pnl'],
             'pct': float(dec(plan['net_pnl'])/dec(plan['cost'])*100) if complete else None})
        repository.audit(c, 3080, {'kind': 'MANUAL_EXTERNAL_CLOSE', 'before': trade,
            'original_orders': original, **plan})
    return True
