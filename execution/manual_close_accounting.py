"""Accounting for an ALREADY executed manual close; no exchange or order client.

The SQLite simulator remains isolated. The separately authorized stopped-worker
maintenance entry point imports only the confirmed ETH 3080 sale, under the
launcher mutex and existing MySQL lock, with a durable JSON recovery checkpoint.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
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
    return _commit_manual_close(repository, plan)


def _commit_manual_close(repository, plan, before_apply=None, allocation=None):
    """Shared accounting transaction; production is gated by import_stopped_manual_close."""
    ev = plan['evidence']
    if hashlib.sha256(encode(ev).encode()).hexdigest() != plan['evidence_sha256']:
        raise Blocked('ALTERED_MANUAL_PLAN')
    with repository.engine.begin() as c:
        trade = repository.load_trade(c, 3080)
        if before_apply is not None:
            before_apply(c)
        prior = [json.loads(v) for v in c.execute(text(
            'SELECT payload FROM live_legacy_close_events WHERE trade_id=3080')).scalars()]
        receipts = [v for v in prior if v.get('kind') == 'MANUAL_EXTERNAL_CLOSE']
        if len(receipts) > 1:
            raise Blocked('MANUAL_IMPORT_DUPLICATE_RECEIPT')
        receipt = receipts[0] if receipts else None
        if receipt:
            if any(receipt.get(k) != v for k, v in plan.items()):
                raise Blocked('MANUAL_IMPORT_CONFLICT')
            if trade['status'] != 'CLOSED' or dec(trade['quantity']) != 0:
                raise Blocked('MANUAL_IMPORT_PERSISTENCE_CONFLICT')
            if not _closed_matches(c, trade, plan):
                raise Blocked('MANUAL_IMPORT_PERSISTENCE_CONFLICT')
            if allocation is not None and receipt.get('external_bnb_allocation') != allocation:
                raise Blocked('MANUAL_IMPORT_ALLOCATION_CONFLICT')
            ledger = list(c.execute(select(fills).where(fills.c.trade_id == 3080)).mappings())
            if (len(ledger) != len(ev['exit_fills']) or
                    {r['fill_id'] for r in ledger} != {str(f['id']) for f in ev['exit_fills']}):
                raise Blocked('MANUAL_IMPORT_PERSISTENCE_CONFLICT')
            expected = {str(f['id']): f for f in ev['exit_fills']}
            for row in ledger:
                if json.loads(row['payload']) != expected[row['fill_id']]:
                    raise Blocked('MANUAL_IMPORT_PERSISTENCE_CONFLICT')
                local = c.execute(text('SELECT * FROM orders WHERE id=:id'),
                                  {'id': row['local_order_id']}).mappings().one()
                f = expected[row['fill_id']]
                if (local['trade_id'] != 3080 or str(local['exchange_order_id']) != str(f['orderId'])
                        or local['side'] != 'SELL' or local['status'] != 'FILLED'
                        or local['filled_quantity'] != float(f['qty'])
                        or local['fee'] != float(f['commission'])
                        or local['fee_currency'] != f['commissionAsset']):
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
        updated = c.execute(text("UPDATE trades SET status='CLOSED',quantity=0,original_quantity=:qty,"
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
        if updated.rowcount != 1:
            raise Blocked('MANUAL_IMPORT_COMPARE_AND_SET_FAILED')
        repository.audit(c, 3080, {'kind': 'MANUAL_EXTERNAL_CLOSE', 'before': trade,
            'original_orders': original, **plan,
            **({'external_bnb_allocation': allocation} if allocation is not None else {})})
    return True


def _closed_fields(plan):
    complete = plan['fee_accounting_complete']
    total = dec(plan['entry_fee_usdt']) + dec(plan['exit_fee_usdt']) if complete else None
    return {'status': 'CLOSED', 'quantity': 0, 'original_quantity': float(plan['quantity']),
            'entry_price': float(dec(plan['cost']) / dec(plan['quantity'])),
            'stake_amount': float(plan['cost']), 'exit_price': float(plan['average_price']),
            'exit_time': datetime.fromisoformat(plan['exit_time']),
            'exit_reason': 'MANUAL_EXTERNAL_RECONCILED',
            'gross_pnl': float(plan['gross_pnl']),
            'pnl': float(plan['net_pnl']) if complete else None,
            'total_fees_usdt': float(total) if complete else None,
            'entry_fee_usdt': float(plan['entry_fee_usdt']) if plan['entry_fee_usdt'] is not None else None,
            'exit_fee_usdt': float(plan['exit_fee_usdt']) if plan['exit_fee_usdt'] is not None else None,
            'fee_accounting_complete': bool(complete)}


def _closed_matches(connection, trade, plan):
    expected = _closed_fields(plan)
    actual = dict(trade)
    if isinstance(actual.get('exit_time'), str):
        actual['exit_time'] = datetime.fromisoformat(actual['exit_time'])
    if connection.dialect.name == 'mysql':
        # The installed legacy DATETIME has precision 0. Keep exchange milliseconds
        # in the evidence/event; compare the row at its actual schema precision.
        precision = connection.execute(text(
            "SELECT DATETIME_PRECISION FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='trades' AND COLUMN_NAME='exit_time'"
        )).scalar_one()
        if precision is None or not 0 <= int(precision) <= 6:
            raise Blocked('UNSUPPORTED_EXIT_TIME_PRECISION')
        unit = 10 ** (6 - int(precision))
        stamp = expected['exit_time']
        expected['exit_time'] = stamp.replace(microsecond=stamp.microsecond // unit * unit)
    return all(actual.get(k) == v for k, v in expected.items())


_TABLE_ORDER = {'trades': 'id', 'orders': 'id', 'live_legacy_close_requests': 'trade_id',
                'live_legacy_close_fills': 'symbol,fill_id', 'live_legacy_close_events': 'id'}
MANUAL_CLOSE_AUTHORIZATION = 'RECONCILE_ETH_3080_ORDER_50637570185_EXTERNAL_BNB_20261102'


def manual_close_snapshot(connection, *, lock=False):
    """Finite five-table backup/compare; never includes settings or credentials."""
    suffix = ' FOR UPDATE' if lock and connection.dialect.name == 'mysql' else ''
    return {table: [dict(r) for r in connection.execute(text(
        'SELECT * FROM ' + table + ' ORDER BY ' + order + suffix)).mappings()]
        for table, order in _TABLE_ORDER.items()}


@contextmanager
def _stopped_worker_mutex(root):
    import base64
    import ctypes
    import os
    import psutil
    from ctypes import wintypes
    if os.name != 'nt':
        raise Blocked('WINDOWS_STARTUP_MUTEX_REQUIRED')
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.ReleaseMutex.argtypes = kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    name = 'Local\\CryptoPlatform_worker_' + base64.b64encode(str(root).encode()).decode().replace('/', '_').replace('+', '-')
    handle = kernel.CreateMutexW(None, False, name)
    if not handle:
        raise Blocked('STARTUP_MUTEX_UNAVAILABLE')
    acquired = False
    try:
        acquired = kernel.WaitForSingleObject(handle, 0) in (0, 128)
        if not acquired:
            raise Blocked('WORKER_STARTUP_LOCK_BUSY')
        for process in psutil.process_iter(['name']):
            try:
                if 'python' not in (process.info['name'] or '').lower():
                    continue
                argv = process.cmdline()
                worker = any(Path(v).name.lower() == 'main.py' and argv[i + 1] == 'live'
                             for i, v in enumerate(argv[:-1]))
                backend = 'webapi.app:app' in argv
                if (worker or backend) and Path(process.cwd()).resolve() == root:
                    raise Blocked('STOP_WORKER_AND_BACKEND_BEFORE_MANUAL_IMPORT')
            except psutil.NoSuchProcess:
                continue
        yield
    finally:
        if acquired:
            kernel.ReleaseMutex(handle)
        kernel.CloseHandle(handle)


def _assert_unaffected(snapshot, baseline, plan):
    """Only one trade and the one new order/fill/event may differ from the backup."""
    if next(r for r in snapshot['trades'] if r['id'] == 3080)['status'] == 'OPEN':
        if encode(snapshot) != encode(baseline):
            raise Blocked('BACKUP_NO_LONGER_MATCHES_DATABASE')
        return
    filtered = {t: list(rows) for t, rows in snapshot.items()}
    filtered['trades'] = [r for r in filtered['trades'] if r['id'] != 3080]
    original = {t: list(rows) for t, rows in baseline.items()}
    original['trades'] = [r for r in original['trades'] if r['id'] != 3080]
    sale_orders = [r for r in filtered['orders'] if str(r['exchange_order_id']) == '50637570185']
    sale_fills = [r for r in filtered['live_legacy_close_fills']
                  if r['symbol'] == 'ETH/USDT' and str(r['fill_id']) == '4449775966']
    if len(sale_orders) != 1 or len(sale_fills) != 1:
        raise Blocked('MANUAL_IMPORT_DUPLICATE_OR_MISSING_FILL')
    filtered['orders'] = [r for r in filtered['orders'] if str(r['exchange_order_id']) != '50637570185']
    filtered['live_legacy_close_fills'] = [r for r in filtered['live_legacy_close_fills']
                                        if not (r['symbol'] == 'ETH/USDT' and str(r['fill_id']) == '4449775966')]
    new_events = [r for r in filtered['live_legacy_close_events'] if r not in original['live_legacy_close_events']]
    if len(new_events) != 1:
        raise Blocked('MANUAL_IMPORT_RECEIPT_REQUIRED')
    receipt = json.loads(new_events[0]['payload'])
    before = next(r for r in baseline['trades'] if r['id'] == 3080)
    if receipt.get('evidence_sha256') != plan['evidence_sha256'] or encode(receipt.get('before')) != encode(before):
        raise Blocked('MANUAL_IMPORT_BACKUP_CONFLICT')
    filtered['live_legacy_close_events'] = [r for r in filtered['live_legacy_close_events'] if r not in new_events]
    if encode(filtered) != encode(original):
        raise Blocked('UNRELATED_RECORDS_CHANGED')


def import_stopped_manual_close(repository, plan, *, root, backup_path, authorization):
    """Explicit one-shot accounting maintenance. Never starts a worker or sends orders.

    A restored five-table backup is required. JSON/.bak are fenced BEFORE commit;
    startup refuses that checkpoint until an idempotent retry finishes projection.
    On any DB/JSON error, leave the fence; never restore old financial state.
    """
    from utils.atomic_io import atomic_write_text
    from webapi.platform_control import KNOWN_EXTERNAL_BNB
    root = Path(root).resolve()
    backup_path = Path(backup_path).resolve()
    if repository.engine.dialect.name != 'mysql' or authorization != MANUAL_CLOSE_AUTHORIZATION:
        raise Blocked('EXPLICIT_MYSQL_MANUAL_MAINTENANCE_AUTHORIZATION_REQUIRED')
    if dec(KNOWN_EXTERNAL_BNB) != dec('.00029385'):
        raise Blocked('AUTHORIZED_EXTERNAL_BNB_ALLOCATION_NOT_DOCUMENTED')
    ev = plan['evidence']
    if (str(ev['exit_order']['orderId']) != '50637570185'
            or [str(f['id']) for f in ev['exit_fills']] != ['4449775966']
            or dec(plan['exit_bnb']) != dec('.00000946')):
        raise Blocked('ONLY_CONFIRMED_ETH_3080_MANUAL_SALE')
    if not backup_path.is_relative_to(root / 'optimization/results'):
        raise Blocked('BACKUP_MUST_BE_IN_RESULTS')
    backup = json.loads(backup_path.read_text(encoding='utf-8'))
    digest = hashlib.sha256(encode(backup['snapshot']).encode()).hexdigest()
    if digest != backup['rows_sha256'] or digest != backup.get('restored_rows_sha256'):
        raise Blocked('RESTORED_BACKUP_REQUIRED')
    original_rows = json.loads(backup['state'])
    if (not isinstance(original_rows, list) or len({r['trade_id'] for r in original_rows}) != len(original_rows)
            or any(r.get('exit_pending') or r.get('manual_close_pending') for r in original_rows)):
        raise Blocked('CLEAN_ORIGINAL_JSON_REQUIRED')
    eth = [r for r in original_rows if r['trade_id'] == 3080]
    if len(eth) != 1 or eth[0]['symbol'] != 'ETH/USDT' or eth[0]['status'] != 'OPEN':
        raise Blocked('ORIGINAL_ETH_STATE_REQUIRED')
    pending = [{**r, 'manual_close_pending': plan['evidence_sha256']} if r['trade_id'] == 3080 else r
               for r in original_rows]
    final = [r for r in original_rows if r['trade_id'] != 3080]
    state = root / 'optimization/results/live_positions.json'
    paths = (state, state.with_suffix('.json.bak'))
    allocation = {'asset': 'BNB', 'quantity': '0.00000946', 'source': 'EXTERNAL_DOCUMENTED',
                  'before': '0.00030331', 'after': '0.00029385', 'authorization': authorization,
                  'already_adjusted': True, 'new_balance_debit': False}
    with _stopped_worker_mutex(root), repository.worker_lock() as acquired:
        if not acquired:
            raise Blocked('LEGACY_ACCOUNTING_LOCK_BUSY')
        def precondition(c):
            _assert_unaffected(manual_close_snapshot(c, lock=True), backup['snapshot'], plan)
            for path in paths:
                current = json.loads(path.read_text(encoding='utf-8'))
                if current not in (original_rows, pending, final):
                    raise Blocked('LIVE_JSON_CHANGED_OUTSIDE_MAINTENANCE')
            # Always fence both copies before the database can commit. No stale fallback.
            for path in paths:
                atomic_write_text(path, encode(pending), encoding='utf-8')
        applied = _commit_manual_close(repository, plan, precondition, allocation)
        # A fresh transaction confirms acknowledged durable state before projection.
        with repository.engine.connect() as c:
            _assert_unaffected(manual_close_snapshot(c), backup['snapshot'], plan)
            persisted = repository.load_trade(c, 3080)
            if not _closed_matches(c, persisted, plan):
                raise Blocked('MANUAL_IMPORT_COMMIT_NOT_VERIFIED')
        for path in paths:
            atomic_write_text(path, encode(final), encoding='utf-8')
        if any(json.loads(path.read_text(encoding='utf-8')) != final for path in paths):
            raise Blocked('MANUAL_IMPORT_JSON_NOT_VERIFIED')
    return {'applied': applied, 'trade_id': 3080, 'order_id': '50637570185',
            'fill_id': '4449775966', 'json_trade_ids': [r['trade_id'] for r in final],
            'external_bnb_debited_again': False}
