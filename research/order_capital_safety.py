"""Isolated BUY-intent/capital laboratory. NEVER import from production execution.

Stdlib only, no CLI, credentials, network adapter, production schema or background
process. SQLite files must live in explicitly named OS temporary lab directories.
Pattern reused from legacy_close: durable claim before send, never resend uncertain
submission, transactionally deduplicate fills and append audit events.
"""
from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext, ROUND_CEILING, ROUND_FLOOR
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile
from typing import Protocol


class Blocked(RuntimeError):
    """Fail closed: caller must not replace the intent or retry a POST."""


class EvidenceError(Blocked):
    pass


UNIT = Decimal('0.000001')
MAX_UNITS = 10**18
FORMAT = 'crypto-order-safety-lab-v1'
TERMINAL = frozenset({'FILLED', 'CANCELED', 'EXPIRED', 'REJECTED'})
UNCERTAIN = frozenset({'SUBMITTING', 'UNKNOWN', 'REVIEW'})
TRANSITIONS = {
    'PREPARED': {'SUBMITTING', 'ABORTED'},
    'SUBMITTING': {'UNKNOWN', 'ACKNOWLEDGED', 'PARTIAL', *TERMINAL, 'REVIEW'},
    'UNKNOWN': {'UNKNOWN', 'ACKNOWLEDGED', 'PARTIAL', *TERMINAL, 'REVIEW'},
    'ACKNOWLEDGED': {'UNKNOWN', 'ACKNOWLEDGED', 'PARTIAL', *TERMINAL, 'REVIEW'},
    'PARTIAL': {'UNKNOWN', 'PARTIAL', 'FILLED', 'CANCELED', 'EXPIRED', 'REVIEW'},
    **{s: {'REVIEW'} for s in TERMINAL},
    'REVIEW': {'REVIEW'},  # No automated recovery from conflicting evidence.
    'ABORTED': set(),
}


def dec(value) -> Decimal:
    try:
        if isinstance(value, (float, bool)):
            raise ValueError('Use exact decimal strings, never floats/bools')
        result = Decimal(value)
        if not result.is_finite() or result < 0:
            raise ValueError('Expected finite nonnegative decimal')
        return result
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise Blocked('INVALID_DECIMAL') from exc


def units(value, *, up=True) -> int:
    with localcontext() as ctx:
        ctx.prec = 60
        result = int((dec(value) / UNIT).to_integral_value(rounding=ROUND_CEILING if up else ROUND_FLOOR))
    if result > MAX_UNITS:
        raise Blocked('MONEY_OVERFLOW')
    return result


def canonical(value) -> str:
    return format(dec(value), 'f')


def encode(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


@dataclass(frozen=True)
class BuyRequest:
    intent_id: str
    decision_key: str
    worker: str
    strategy: str
    symbol: str
    quantity: str
    reference_price: str
    step: str
    min_quantity: str
    min_notional: str
    max_slippage: str = '.01'
    max_quote_fee: str = '.001'
    margin_usdt: str = '.01'

    def prepared(self):
        for value in (self.intent_id, self.decision_key, self.worker, self.strategy):
            if not isinstance(value, str) or not value.strip() or len(value) > 200:
                raise Blocked('INVALID_IDENTITY')
        if not re.fullmatch(r'[A-Z0-9]{2,20}/USDT', self.symbol):
            raise Blocked('ONLY_SPOT_USDT_LAB')
        with localcontext() as ctx:
            ctx.prec = 60
            q, step, price = map(dec, (self.quantity, self.step, self.reference_price))
            if min(q, step, price) <= 0:
                raise Blocked('INVALID_ORDER')
            q = (q / step).to_integral_value(rounding=ROUND_FLOOR) * step
            slip, fee = dec(self.max_slippage), dec(self.max_quote_fee)
            if max(slip, fee) >= 1 or q < dec(self.min_quantity) or q <= 0:
                raise Blocked('QUANTITY_OR_RATE_LIMIT')
            if q * price < dec(self.min_notional):
                raise Blocked('MIN_NOTIONAL')
            budget = units(q * price * (1 + slip) * (1 + fee) + dec(self.margin_usdt))
        payload = asdict(self)
        for name in ('quantity', 'reference_price', 'step', 'min_quantity', 'min_notional',
                     'max_slippage', 'max_quote_fee', 'margin_usdt'):
            payload[name] = canonical(q if name == 'quantity' else payload[name])
        return payload, budget


@dataclass(frozen=True)
class Fill:
    fill_id: str
    quantity: str
    quote: str
    commission: str | None
    commission_asset: str | None


@dataclass(frozen=True)
class Observation:
    client_id: str
    order_id: str
    symbol: str
    status: str
    original_quantity: str
    executed_quantity: str
    cumulative_quote: str
    fills: tuple[Fill, ...] = ()
    fills_complete: bool = True
    side: str = 'BUY'
    order_type: str = 'MARKET'


class SimulatedExchange(Protocol):
    """Simulation contract ONLY. Future real adapter requires separate validation.

    Neither method may hide POST retries. None from lookup is inconclusive.
    A terminal Observation is trusted simulator evidence, not a user assertion
    that absence in a real exchange proves non-execution.
    """
    def submit_buy(self, symbol: str, quantity: str, client_id: str) -> Observation: ...
    def lookup(self, symbol: str, client_id: str) -> Observation | None: ...


SCHEMA = """
CREATE TABLE pool (
 id INTEGER PRIMARY KEY CHECK(id=1), format TEXT NOT NULL,
 capital INTEGER NOT NULL CHECK(capital>=0), cash_floor INTEGER NOT NULL CHECK(cash_floor>=0),
 frozen INTEGER NOT NULL DEFAULT 0 CHECK(frozen IN (0,1)));
CREATE TABLE intents (
 id TEXT PRIMARY KEY, decision_key TEXT UNIQUE NOT NULL, payload TEXT NOT NULL,
 client_id TEXT UNIQUE NOT NULL, state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts IN (0,1)),
 order_id TEXT UNIQUE, last_observation TEXT, quantity TEXT NOT NULL DEFAULT '0',
 net_quantity TEXT NOT NULL DEFAULT '0', quote TEXT NOT NULL DEFAULT '0',
 fees TEXT NOT NULL DEFAULT '{}');
CREATE TABLE reservations (
 id TEXT PRIMARY KEY, intent_id TEXT NOT NULL UNIQUE REFERENCES intents(id),
 worker TEXT NOT NULL, strategy TEXT NOT NULL,
 budget INTEGER NOT NULL CHECK(budget>0), held INTEGER NOT NULL CHECK(held>=0),
 committed INTEGER NOT NULL DEFAULT 0 CHECK(committed>=0), state TEXT NOT NULL);
CREATE TABLE fills (
 symbol TEXT NOT NULL, fill_id TEXT NOT NULL, intent_id TEXT NOT NULL REFERENCES intents(id),
 payload TEXT NOT NULL, PRIMARY KEY(symbol,fill_id));
CREATE TABLE events (
 id INTEGER PRIMARY KEY AUTOINCREMENT, intent_id TEXT REFERENCES intents(id),
 happened_at TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL);
"""


class SafetyLedger:
    """One persistence boundary for intents + reservations, not two services.

    SQLite BEGIN IMMEDIATE serializes writers across processes on a local file.
    This is NOT a MySQL implementation and cannot be connected to a LIVE engine.
    No account top-up, position release, schema upgrade or force-retry API exists.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path).absolute()
        parent = self.path.parent
        root = Path(tempfile.gettempdir()).resolve()
        repo = Path(__file__).resolve().parents[1]
        if (self.path.name != 'lab.sqlite3' or not parent.name.startswith('crypto-order-safety-')
                or not parent.resolve().is_relative_to(root) or parent.resolve().is_relative_to(repo)
                or parent.is_symlink() or self.path.is_symlink()):
            raise Blocked('ONLY_EXPLICIT_TEMPORARY_LAB_DATABASE')

    @classmethod
    def initialize(cls, directory, capital, *, cash_floor='0'):
        ledger = cls(Path(directory) / 'lab.sqlite3')
        c, floor = units(capital,up=False), units(cash_floor)
        if floor > c:
            raise Blocked('INVALID_POOL')
        # Exclusive file creation prevents accidentally initializing existing DBs.
        with ledger.path.open('xb'):
            pass
        with closing(ledger._connect()) as connection:
            connection.executescript('BEGIN IMMEDIATE;' + SCHEMA)
            connection.execute('INSERT INTO pool(id,format,capital,cash_floor) VALUES(1,?,?,?)', (FORMAT,c,floor))
            ledger._event(connection, None, 'POOL_INITIALIZED', {'capital':c,'cash_floor':floor})
            connection.commit()
        return ledger

    def _connect(self):
        # mode=rw never silently creates a missing replacement database on restart.
        c = sqlite3.connect(self.path.as_uri() + '?mode=rw', uri=True, timeout=15, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('PRAGMA synchronous=FULL')
        return c

    @contextmanager
    def _tx(self):
        c = self._connect()
        try:
            c.execute('BEGIN IMMEDIATE')
            pool = c.execute('SELECT * FROM pool WHERE id=1').fetchone()
            if pool is None or pool['format'] != FORMAT:
                raise Blocked('NOT_A_SAFETY_LAB_DATABASE')
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    @staticmethod
    def _event(c, intent, kind, payload):
        c.execute('INSERT INTO events(intent_id,happened_at,kind,payload) VALUES(?,?,?,?)',
                  (intent,datetime.now(timezone.utc).isoformat(),kind,encode(payload)))

    @staticmethod
    def _fault(hook, stage):
        if hook:
            hook(stage)

    @staticmethod
    def _row(c, intent):
        row = c.execute('SELECT * FROM intents WHERE id=?',(intent,)).fetchone()
        if row is None:
            raise Blocked('UNKNOWN_INTENT')
        return row

    @staticmethod
    def _transition(c, row, state):
        if state not in TRANSITIONS.get(row['state'], set()):
            raise Blocked('INVALID_TRANSITION:' + row['state'] + '->' + state)
        c.execute('UPDATE intents SET state=? WHERE id=?',(state,row['id']))

    @staticmethod
    def _totals(c):
        return c.execute('SELECT COALESCE(SUM(held),0),COALESCE(SUM(committed),0) FROM reservations').fetchone()

    @staticmethod
    def _entries_allowed(c, *, excluding=''):
        if c.execute('SELECT frozen FROM pool WHERE id=1').fetchone()[0]:
            raise Blocked('ACCOUNT_REVIEW_REQUIRED')
        if c.execute("SELECT 1 FROM intents WHERE state IN ('SUBMITTING','UNKNOWN','REVIEW') AND id<>?",(excluding,)).fetchone():
            raise Blocked('ACCOUNT_UNCERTAIN_EXECUTION')

    def prepare(self, request: BuyRequest, *, exchange_free: str, fault=None):
        payload, budget = request.prepared()
        raw = encode(payload)
        free = units(exchange_free,up=False)
        with self._tx() as c:
            existing = c.execute('SELECT * FROM intents WHERE id=?',(request.intent_id,)).fetchone()
            if existing:
                if existing['payload'] != raw:
                    raise Blocked('INTENT_PAYLOAD_CONFLICT')
                return dict(existing)
            if c.execute('SELECT 1 FROM intents WHERE decision_key=?',(request.decision_key,)).fetchone():
                raise Blocked('DECISION_ALREADY_HAS_INTENT')
            self._entries_allowed(c)
            pool = c.execute('SELECT * FROM pool WHERE id=1').fetchone()
            held, committed = self._totals(c)
            if held + committed + budget + pool['cash_floor'] > pool['capital']:
                raise Blocked('MANAGED_CAPITAL_EXCEEDED')
            if held + budget + pool['cash_floor'] > free:
                raise Blocked('EXCHANGE_FREE_CONSTRAINT')
            client = 'lab-buy-' + hashlib.sha256(request.intent_id.encode()).hexdigest()[:28]
            reservation = 'reserve-' + hashlib.sha256(request.intent_id.encode()).hexdigest()
            c.execute('INSERT INTO intents(id,decision_key,payload,client_id,state) VALUES(?,?,?,?,?)',
                      (request.intent_id,request.decision_key,raw,client,'PREPARED'))
            self._fault(fault,'after_intent_insert')
            c.execute('INSERT INTO reservations(id,intent_id,worker,strategy,budget,held,state) VALUES(?,?,?,?,?,?,?)',
                      (reservation,request.intent_id,request.worker,request.strategy,budget,budget,'HELD'))
            self._event(c,request.intent_id,'PREPARED',{'reservation_id':reservation,'budget':budget,'client_id':client})
            self._fault(fault,'before_prepare_commit')
            return dict(self._row(c,request.intent_id))

    def claim(self, intent: str, *, exchange_free: str, fault=None):
        """Irreversible local dispatch permission; NEVER reset after crash/timeout."""
        free = units(exchange_free,up=False)
        with self._tx() as c:
            row = self._row(c,intent)
            if row['state'] != 'PREPARED' or row['attempts']:
                return None
            self._entries_allowed(c)
            pool = c.execute('SELECT * FROM pool WHERE id=1').fetchone()
            held, _ = self._totals(c)
            if held + pool['cash_floor'] > free:
                raise Blocked('EXCHANGE_FREE_CONSTRAINT')
            self._transition(c,row,'SUBMITTING')
            c.execute('UPDATE intents SET attempts=1 WHERE id=?',(intent,))
            self._event(c,intent,'DISPATCH_CLAIMED',{'client_id':row['client_id']})
            self._fault(fault,'before_claim_commit')
            return dict(self._row(c,intent))

    def abort_prepared(self, intent):
        with self._tx() as c:
            row = self._row(c,intent)
            if row['state'] == 'ABORTED':
                return
            if row['state'] != 'PREPARED' or row['attempts']:
                raise Blocked('NO_RELEASE_AFTER_DISPATCH_CLAIM')
            self._transition(c,row,'ABORTED')
            c.execute("UPDATE reservations SET held=0,state='RELEASED' WHERE intent_id=?",(intent,))
            self._event(c,intent,'ABORTED_BEFORE_DISPATCH',{})

    def unknown(self, intent, reason):
        with self._tx() as c:
            row = self._row(c,intent)
            if row['state'] in TERMINAL or row['state'] in ('REVIEW','ABORTED'):
                self._event(c,intent,'LATE_TRANSPORT_EVENT',{'reason':reason})
                return
            self._transition(c,row,'UNKNOWN')
            self._event(c,intent,'UNKNOWN',{'reason':reason})

    def _review(self, intent, reason, evidence):
        with self._tx() as c:
            row = self._row(c,intent)
            self._transition(c,row,'REVIEW')
            c.execute('UPDATE pool SET frozen=1 WHERE id=1')
            # Recover conservatively the original budget if evidence conflicts.
            c.execute("UPDATE reservations SET held=MAX(held,MAX(0,budget-committed)),state='REVIEW' WHERE intent_id=?",(intent,))
            self._event(c,intent,'REVIEW_REQUIRED',{'reason':reason,'evidence':evidence})

    @staticmethod
    def _validate_observation(row, observed):
        req = json.loads(row['payload'])
        if (observed.client_id != row['client_id'] or observed.symbol != req['symbol']
                or observed.side != 'BUY' or observed.order_type != 'MARKET'
                or not observed.order_id or len(observed.order_id)>100
                or observed.status not in TERMINAL | {'NEW','PARTIALLY_FILLED'}
                or dec(observed.original_quantity) != dec(req['quantity'])
                or (row['order_id'] and observed.order_id != row['order_id'])):
            raise EvidenceError('ORDER_IDENTITY_OR_STATUS_CONFLICT')
        fills = {}
        quantity = quote = base_fee = quote_fee = Decimal(0)
        fees = {}
        complete = observed.fills_complete is True
        base = req['symbol'].split('/')[0]
        for fill in observed.fills:
            if not fill.fill_id or len(fill.fill_id)>100:
                raise EvidenceError('INVALID_FILL_ID')
            data = encode(asdict(fill))
            if fill.fill_id in fills:
                if fills[fill.fill_id] != data:
                    raise EvidenceError('DUPLICATE_FILL_CONFLICT')
                continue
            fills[fill.fill_id] = data
            q, v = dec(fill.quantity), dec(fill.quote)
            if min(q,v) <= 0:
                raise EvidenceError('INVALID_FILL_AMOUNT')
            quantity += q
            quote += v
            if fill.commission is None or not fill.commission_asset:
                complete = False
                continue
            fee = dec(fill.commission)
            fees[fill.commission_asset] = fees.get(fill.commission_asset,Decimal(0)) + fee
            if fill.commission_asset == base:
                base_fee += fee
            elif fill.commission_asset == 'USDT':
                quote_fee += fee
            elif fee:
                complete = False  # No guessed conversion / third-asset authorization.
        executed, cumulative = dec(observed.executed_quantity), dec(observed.cumulative_quote)
        if (quantity != executed or quote != cumulative or quantity > dec(req['quantity'])
                or base_fee > quantity or quantity < dec(row['quantity']) or quote < dec(row['quote'])):
            raise EvidenceError('FILL_TOTALS_OR_REGRESSION')
        if observed.status == 'FILLED' and quantity != dec(req['quantity']):
            raise EvidenceError('FILLED_QUANTITY_MISMATCH')
        if observed.status in ('NEW','REJECTED') and quantity:
            raise EvidenceError('ZERO_FILL_STATUS_CONFLICT')
        if observed.status == 'PARTIALLY_FILLED' and not 0 < quantity < dec(req['quantity']):
            raise EvidenceError('PARTIAL_QUANTITY_MISMATCH')
        state = {'NEW':'ACKNOWLEDGED','PARTIALLY_FILLED':'PARTIAL'}.get(observed.status,observed.status)
        return fills, quantity, quote, quantity-base_fee, quote+quote_fee, fees, complete, state

    def record(self, intent: str, observed: Observation, *, fault=None):
        raw = encode(asdict(observed))
        try:
            with self._tx() as c:
                row = self._row(c,intent)
                if not row['attempts'] or row['state'] == 'ABORTED':
                    raise Blocked('RESULT_WITHOUT_DISPATCH_CLAIM')
                if row['last_observation'] == raw:
                    return self._snapshot(c,intent)
                if row['state'] == 'REVIEW':
                    raise Blocked('MANUAL_REVIEW_REQUIRED')
                try:
                    with localcontext() as ctx:
                        ctx.prec = 60
                        fs,q,quote,net,debit,fees,complete,state = self._validate_observation(row,observed)
                except Blocked as exc:
                    raise EvidenceError(str(exc)) from exc
                # FULL cumulative fill evidence, not delta: omissions are not success.
                previous = c.execute('SELECT * FROM fills WHERE intent_id=?',(intent,)).fetchall()
                if any(f['fill_id'] not in fs or fs[f['fill_id']] != f['payload'] for f in previous):
                    raise EvidenceError('PREVIOUS_FILL_MISSING_OR_CHANGED')
                for identity,data in fs.items():
                    old = c.execute('SELECT * FROM fills WHERE symbol=? AND fill_id=?',(observed.symbol,identity)).fetchone()
                    if old and (old['intent_id'] != intent or old['payload'] != data):
                        raise EvidenceError('FILL_OWNERSHIP_CONFLICT')
                    if not old:
                        c.execute('INSERT INTO fills VALUES(?,?,?,?)',(observed.symbol,identity,intent,data))
                if c.execute('SELECT id FROM intents WHERE order_id=? AND id<>?',(observed.order_id,intent)).fetchone():
                    raise EvidenceError('ORDER_ALREADY_OWNED')
                reservation = c.execute('SELECT * FROM reservations WHERE intent_id=?',(intent,)).fetchone()
                commitment = units(debit)
                needs_review = not complete or commitment > reservation['budget']
                if needs_review:
                    state = 'REVIEW'
                if state not in TRANSITIONS.get(row['state'], set()):
                    raise EvidenceError('INVALID_RESULT_TRANSITION')
                self._transition(c,row,state)
                held = 0 if state in TERMINAL else max(0,reservation['budget']-commitment)
                res_state = 'REVIEW' if needs_review else ('COMMITTED' if state in TERMINAL and commitment else
                            'RELEASED' if state in TERMINAL else 'HELD')
                c.execute('UPDATE reservations SET held=?,committed=?,state=? WHERE intent_id=?',
                          (held,commitment,res_state,intent))
                c.execute('UPDATE intents SET order_id=?,last_observation=?,quantity=?,net_quantity=?,quote=?,fees=? WHERE id=?',
                          (observed.order_id,raw,str(q),str(net),str(quote),encode({k:str(v) for k,v in fees.items()}),intent))
                if needs_review:
                    c.execute('UPDATE pool SET frozen=1 WHERE id=1')
                self._event(c,intent,'OBSERVATION',{'state':state,'observation':json.loads(raw),
                                                  'committed':commitment,'held':held})
                self._fault(fault,'before_result_commit')
                return self._snapshot(c,intent)
        except (EvidenceError, InvalidOperation) as exc:
            self._review(intent,str(exc),json.loads(raw))
            raise Blocked('EVIDENCE_REQUIRES_REVIEW') from exc

    def dispatch(self, intent: str, exchange: SimulatedExchange, *, exchange_free: str, fault=None):
        claimed = self.claim(intent,exchange_free=exchange_free)
        if claimed is None:
            return self.snapshot(intent)
        self._fault(fault,'after_claim_before_send')
        req = json.loads(claimed['payload'])
        try:
            observed = exchange.submit_buy(req['symbol'],req['quantity'],claimed['client_id'])
        except Exception as exc:
            self.unknown(intent,type(exc).__name__)
            return self.snapshot(intent)
        # Persistence failure is NOT a signal to submit again. Claim is durable.
        self._fault(fault,'after_send_before_record')
        return self.record(intent,observed,fault=fault)

    def reconcile(self, intent: str, exchange: SimulatedExchange):
        row = self.snapshot(intent)
        if row['state'] in TERMINAL or row['state'] in ('ABORTED','PREPARED','REVIEW'):
            return row
        req = json.loads(row['payload'])
        try:
            observed = exchange.lookup(req['symbol'],row['client_id'])
        except Exception as exc:
            self.unknown(intent,'LOOKUP_' + type(exc).__name__)
            return self.snapshot(intent)
        if observed is None:
            self.unknown(intent,'NOT_FOUND_IS_NOT_ABSENCE_PROOF')
            return self.snapshot(intent)
        return self.record(intent,observed)

    def recover_pending(self, exchange: SimulatedExchange):
        with self._tx() as c:
            ids = [r[0] for r in c.execute("SELECT id FROM intents WHERE state IN ('SUBMITTING','UNKNOWN','ACKNOWLEDGED','PARTIAL') ORDER BY id")]
        return [self.reconcile(intent,exchange) for intent in ids]

    @staticmethod
    def _snapshot(c,intent):
        row = dict(SafetyLedger._row(c,intent))
        row['reservation'] = dict(c.execute('SELECT * FROM reservations WHERE intent_id=?',(intent,)).fetchone())
        return row

    def snapshot(self,intent):
        with self._tx() as c:
            return self._snapshot(c,intent)

    def audit(self):
        with self._tx() as c:
            pool = dict(c.execute('SELECT * FROM pool WHERE id=1').fetchone())
            held,committed = self._totals(c)
            pool.update(held=held,committed=committed,
                        available=pool['capital']-pool['cash_floor']-held-committed,
                        events=[dict(r) for r in c.execute('SELECT * FROM events ORDER BY id')])
            return pool

    def check_invariants(self):
        with self._tx() as c:
            pool = c.execute('SELECT * FROM pool WHERE id=1').fetchone()
            held,committed = self._totals(c)
            if held+committed+pool['cash_floor'] > pool['capital']:
                raise Blocked('ACTUAL_EXPOSURE_EXCEEDS_POOL')
            for row in c.execute('SELECT i.*,r.held,r.budget,r.committed,r.state AS reserve_state FROM intents i LEFT JOIN reservations r ON i.id=r.intent_id'):
                if row['held'] is None or row['attempts'] not in (0,1):
                    raise Blocked('BROKEN_INTENT_RESERVATION_LINK')
                if row['state'] in ('PREPARED','SUBMITTING','UNKNOWN','ACKNOWLEDGED','PARTIAL','REVIEW') and row['held']+row['committed'] < row['budget']:
                    raise Blocked('UNCERTAIN_BUDGET_RELEASED')
                if row['state'] in TERMINAL and row['held']:
                    raise Blocked('TERMINAL_HOLD_MISMATCH')
                if row['state'] == 'PREPARED' and row['attempts']:
                    raise Blocked('DISPATCH_RESET')
            return True