"""Stage2A isolated InnoDB adapter + quoteOrderQty simulator, NEVER LIVE wiring.

No dotenv, production engines, CCXT, network transport or automatic MySQL connect.
Reuse previous ledger methods verbatim through a small DB-API SQL bridge. Drivers
are injected after independent lab isolation attestation. Default usage is offline.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from decimal import Decimal, localcontext, ROUND_FLOOR
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import uuid

_NAME = 'offline_order_capital_safety'
if _NAME not in sys.modules:
    _spec = importlib.util.spec_from_file_location(_NAME,Path(__file__).with_name('order_capital_safety.py'))
    _module = importlib.util.module_from_spec(_spec)
    sys.modules[_NAME] = _module
    _spec.loader.exec_module(_module)
base = sys.modules[_NAME]
Blocked, dec, units = base.Blocked, base.dec, base.units


class CommitUnknown(Blocked):
    """Commit may have succeeded. NEVER retry external work or clear fence."""


class LocalRolledBack(Exception):
    """Only an error1213 with acknowledged rollback permits local retry."""


@dataclass(frozen=True)
class MySQLLabTarget:
    directory: str
    token: str
    host: str = '127.0.0.1'
    port: int = 14327
    reviewed: bool = False
    isolated_instance: bool = False
    exclusive_user: bool = False

    @property
    def database(self):
        return 'safety_lab_' + self.token

    @property
    def user(self):
        return 'safety_user_' + self.token

    @property
    def datadir(self):
        return Path(self.directory).resolve() / 'data'

    def validate(self):
        path = Path(self.directory)
        temp = Path(tempfile.gettempdir()).resolve()
        repo = Path(__file__).resolve().parents[1]
        if (not re.fullmatch('[a-f0-9]{32}',self.token) or self.host!='127.0.0.1' or self.port!=14327
                or not all((self.reviewed,self.isolated_instance,self.exclusive_user))
                or path.name!='crypto-order-safety-mysql-'+self.token or not path.is_dir()
                or path.is_symlink() or not path.resolve().is_relative_to(temp)
                or path.resolve().is_relative_to(repo)):
            raise Blocked('MYSQL_ISOLATION_NOT_ATTESTED_NO_CONNECTION')


class SQLRow(dict):
    def __getitem__(self,key):
        return list(self.values())[key] if isinstance(key,int) else super().__getitem__(key)


class SQLResult:
    def __init__(self,rows):
        self.rows = [SQLRow(row) for row in rows]
    def fetchone(self):
        return self.rows[0] if self.rows else None
    def fetchall(self):
        return self.rows
    def __iter__(self):
        return iter(self.rows)


class SQLBridge:
    """Finite SQL dialect adaptation for inherited, parameterized ledger SQL."""
    def __init__(self,connection):
        self.connection=connection
        self.modified=False

    @staticmethod
    def translate(sql):
        # Original SQLite schema has a text default; avoid MySQL-version-specific
        # LONGTEXT defaults while preserving the inherited INSERT unchanged.
        sql=sql.replace('intents(id,decision_key,payload,client_id,state) VALUES(?,?,?,?,?)',
                        "intents(id,decision_key,payload,client_id,state,fees) VALUES(?,?,?,?,?,'{}')")
        return sql.replace('?', '%s').replace('MAX(held,MAX(0,budget-committed))',
                                              'GREATEST(held,GREATEST(0,budget-committed))')

    def execute(self,sql,args=()):
        if sql.lstrip().split()[0].upper() in {'INSERT','UPDATE','DELETE','CREATE','ALTER','DROP'}:
            self.modified=True
        cursor=self.connection.cursor()
        try:
            cursor.execute(self.translate(sql),args)
            return SQLResult(cursor.fetchall() if cursor.description else [])
        finally:
            cursor.close()


def mysql_schema():
    """DDL only for disposable empty schema. No network or migration performed."""
    common=' ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin'
    return [s+common for s in (
        "CREATE TABLE pool(id BIGINT PRIMARY KEY, format VARCHAR(100) NOT NULL, capital BIGINT NOT NULL CHECK(capital>=0), cash_floor BIGINT NOT NULL CHECK(cash_floor>=0), frozen TINYINT NOT NULL DEFAULT 0 CHECK(frozen IN(0,1)))",
        "CREATE TABLE intents(id VARCHAR(200) PRIMARY KEY, decision_key VARCHAR(200) UNIQUE NOT NULL, payload LONGTEXT NOT NULL, client_id VARCHAR(36) UNIQUE NOT NULL, state VARCHAR(24) NOT NULL, attempts TINYINT NOT NULL DEFAULT 0 CHECK(attempts IN(0,1)), order_id VARCHAR(100) UNIQUE, last_observation LONGTEXT, quantity VARCHAR(160) NOT NULL DEFAULT '0', net_quantity VARCHAR(160) NOT NULL DEFAULT '0', quote VARCHAR(160) NOT NULL DEFAULT '0', fees LONGTEXT NOT NULL)",
        "CREATE TABLE reservations(id VARCHAR(80) PRIMARY KEY, intent_id VARCHAR(200) NOT NULL UNIQUE, worker VARCHAR(200) NOT NULL, strategy VARCHAR(200) NOT NULL, budget BIGINT NOT NULL CHECK(budget>0), held BIGINT NOT NULL CHECK(held>=0), committed BIGINT NOT NULL DEFAULT 0 CHECK(committed>=0), state VARCHAR(24) NOT NULL, FOREIGN KEY(intent_id) REFERENCES intents(id))",
        "CREATE TABLE fills(symbol VARCHAR(24) NOT NULL, fill_id VARCHAR(100) NOT NULL, intent_id VARCHAR(200) NOT NULL, payload LONGTEXT NOT NULL, PRIMARY KEY(symbol,fill_id), FOREIGN KEY(intent_id) REFERENCES intents(id))",
        "CREATE TABLE events(id BIGINT PRIMARY KEY AUTO_INCREMENT, intent_id VARCHAR(200), happened_at VARCHAR(50) NOT NULL, kind VARCHAR(100) NOT NULL, payload LONGTEXT NOT NULL, FOREIGN KEY(intent_id) REFERENCES intents(id))",
    )]


class MySQLSafetyLedger(base.SafetyLedger):
    """Same logical ledger; pool row lock serializes the shared managed budget.

    connection_factory must return PyMySQL connection with DictCursor, autocommit
    false, explicit dedicated target, timeouts and no reconnect. It must NOT use
    defaults/production config. No driver import/connection is made by constructor.
    """
    def __init__(self,target: MySQLLabTarget,connection_factory):
        target.validate()  # BEFORE even invoking factory.
        self.target=target
        self.connection_factory=connection_factory
        self.fence_dir=Path(target.directory).resolve()

    def _verified_connection(self,*,installing=False):
        self.target.validate()
        c=self.connection_factory()
        bridge=SQLBridge(c)
        try:
            server=bridge.execute('SELECT DATABASE() AS db, CURRENT_USER() AS principal, @@port AS port, @@datadir AS datadir, @@innodb_flush_log_at_trx_commit AS flush_mode').fetchone()
            if (server['db']!=self.target.database or server['principal']!=self.target.user+'@127.0.0.1'
                    or int(server['port'])!=self.target.port or int(server['flush_mode'])!=1
                    or Path(server['datadir']).resolve()!=self.target.datadir):
                raise Blocked('MYSQL_SERVER_IDENTITY_MISMATCH')
            grants=bridge.execute('SHOW GRANTS FOR CURRENT_USER()').fetchall()
            scope='`'+self.target.database+'`.*'
            allowed={'SELECT','INSERT','UPDATE','DELETE','CREATE','ALTER','INDEX','REFERENCES'}
            schema_grant=False
            for row in grants:
                grant=str(row[0])
                if re.match(r'^GRANT USAGE ON \*\.\* TO ',grant,re.I) and 'WITH ' not in grant.upper():
                    continue
                match=re.match(r'^GRANT (.*?) ON (.*?) TO ',grant,re.I)
                if (not match or match.group(2)!=scope or 'WITH ' in grant.upper()
                        or not set(match.group(1).upper().split(', '))<=allowed):
                    raise Blocked('MYSQL_USER_PRIVILEGES_NOT_EXCLUSIVE')
                schema_grant=True
            if not schema_grant:
                raise Blocked('MYSQL_SCHEMA_GRANT_MISSING')
            if not installing:
                tables=bridge.execute('SELECT TABLE_NAME AS name, ENGINE AS engine FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE()').fetchall()
                if ({r['name'] for r in tables}!={'pool','intents','reservations','fills','events'}
                        or any(str(r['engine']).upper()!='INNODB' for r in tables)):
                    raise Blocked('MYSQL_SCHEMA_NOT_EXCLUSIVELY_INNODB')
            # Roles/proxy grant syntax is rejected by allowlist above.
            c.rollback()
            return c
        except BaseException:
            c.close()
            raise

    @contextmanager
    def _tx(self):
        c=self._verified_connection()
        bridge=SQLBridge(c)
        fence=None
        phase='BODY'
        try:
            bridge.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED')
            c.begin()
            pool=bridge.execute('SELECT * FROM pool WHERE id=1 FOR UPDATE').fetchone()
            if pool is None or pool['format']!=base.FORMAT:
                raise Blocked('NOT_A_SAFETY_LAB_DATABASE')
            yield bridge
            phase='COMMIT'
            if bridge.modified:
                fence=self.fence_dir / ('commit-'+uuid.uuid4().hex+'.fence')
                with fence.open('x',encoding='ascii') as stream:
                    stream.write('UNKNOWN_UNTIL_COMMIT_ACK\n')
                    stream.flush();os.fsync(stream.fileno())
            c.commit()
            if fence:
                fence.unlink()  # Delete ONLY our own acknowledged marker.
        except BaseException as exc:
            if phase=='COMMIT':
                # Exception even AFTER server commit is NOT rollback proof.
                raise CommitUnknown('MYSQL_COMMIT_UNKNOWN_OR_FENCE_PENDING') from exc
            try:
                c.rollback()
            except BaseException as rollback_error:
                raise Blocked('MYSQL_ROLLBACK_UNCONFIRMED_NO_RETRY') from rollback_error
            if getattr(exc,'args',()) and exc.args[0]==1213:
                raise LocalRolledBack('DEADLOCK_FULL_ROLLBACK_ACKNOWLEDGED') from exc
            raise
        finally:
            c.close()

    def _retry_local(self,operation,*args,**kwargs):
        for attempt in range(3):
            try:
                return operation(*args,**kwargs)
            except LocalRolledBack:
                if attempt==2:
                    raise Blocked('MYSQL_DEADLOCK_RETRY_LIMIT') from None
        raise AssertionError('unreachable')

    def prepare(self,*args,**kwargs):
        self._check_fence()
        return self._retry_local(super().prepare,*args,**kwargs)

    def claim(self,*args,**kwargs):
        self._check_fence()
        return self._retry_local(super().claim,*args,**kwargs)

    def record(self,*args,**kwargs):
        return self._retry_local(super().record,*args,**kwargs)

    def abort_prepared(self,*args,**kwargs):
        self._check_fence()
        return self._retry_local(super().abort_prepared,*args,**kwargs)

    def _entries_allowed(self,c,*,excluding=''):
        self._check_fence()  # Recheck AFTER acquiring database row lock.
        return base.SafetyLedger._entries_allowed(c,excluding=excluding)

    def _check_fence(self):
        if any(self.fence_dir.glob('commit-*.fence')):
            raise CommitUnknown('DURABLE_COMMIT_FENCE_REQUIRES_INVESTIGATION')

    @staticmethod
    def _totals(c):
        row=base.SafetyLedger._totals(c)
        return int(row[0]),int(row[1])  # MySQL SUM(BIGINT) returns DECIMAL.

    @classmethod
    def install_empty_lab(cls,target,connection_factory,capital,*,cash_floor='0'):
        """Explicit opt-in DDL. Never called by tests unless separately enabled."""
        ledger=cls(target,connection_factory)
        ledger._check_fence()
        c=ledger._verified_connection(installing=True)
        try:
            b=SQLBridge(c)
            if b.execute('SHOW TABLES').fetchall():
                raise Blocked('MYSQL_LAB_SCHEMA_NOT_EMPTY')
            amount,floor=units(capital,up=False),units(cash_floor)
            if floor>amount:
                raise Blocked('INVALID_POOL')
            # DDL implicitly commits: incomplete install deliberately unrecoverable.
            for statement in mysql_schema():
                b.execute(statement)
            c.begin()
            b.execute('INSERT INTO pool(id,format,capital,cash_floor) VALUES(1,?,?,?)',
                      (base.FORMAT,amount,floor))
            ledger._event(b,None,'POOL_INITIALIZED',{'capital':amount,'cash_floor':floor})
            fence=ledger.fence_dir/('commit-'+uuid.uuid4().hex+'.fence')
            with fence.open('x',encoding='ascii') as stream:
                stream.write('INSTALL_COMMIT_PENDING\n');stream.flush();os.fsync(stream.fileno())
            try:
                c.commit()
                fence.unlink()
            except BaseException as exc:
                raise CommitUnknown('MYSQL_INSTALL_COMMIT_UNKNOWN') from exc
        finally:
            c.close()
        return ledger


@dataclass(frozen=True)
class QuoteRequest:
    intent_id: str
    decision_key: str
    worker: str
    strategy: str
    symbol: str
    reservation_usdt: str
    max_quote_fee: str = '.001'
    margin_usdt: str = '.02'
    quote_precision: int = 2
    reference_price: str = '1000'
    max_price_deviation: str = '.02'
    step: str = '.001'
    min_quantity: str = '.001'
    max_quantity: str = '100'
    market_step: str = '0'
    market_min: str = '0'
    market_max: str = '100'
    min_notional: str = '5'
    max_notional: str = '10000'
    apply_min_market: bool = True
    apply_max_market: bool = False
    quote_allowed: bool = True

    def prepared(self):
        # Reuse identity validation, without claiming base quantity known ex ante.
        base.BuyRequest(self.intent_id,self.decision_key,self.worker,self.strategy,self.symbol,
                        '1','1','1','0','0').prepared()
        with localcontext() as ctx:
            ctx.prec=60
            budget=units(self.reservation_usdt,up=False)
            fee,margin=dec(self.max_quote_fee),dec(self.margin_usdt)
            if (not isinstance(self.quote_precision,int) or isinstance(self.quote_precision,bool)
                    or not 0<=self.quote_precision<=8 or fee>=1 or not self.quote_allowed
                    or margin>=Decimal(budget)*base.UNIT or dec(self.reference_price)<=0
                    or not 0<dec(self.max_price_deviation)<1 or dec(self.step)<=0):
                raise Blocked('INVALID_QUOTE_ENVELOPE')
            for value in (self.min_quantity,self.max_quantity,self.market_step,self.market_min,
                          self.market_max,self.min_notional,self.max_notional):
                dec(value)
            quantum=Decimal(1).scaleb(-self.quote_precision)
            quote=((Decimal(budget)*base.UNIT-margin)/(1+fee)).quantize(quantum,rounding=ROUND_FLOOR)
            if quote<=0 or units(quote*(1+fee)+margin)>budget:
                raise Blocked('QUOTE_EXCEEDS_RESERVATION')
            if self.apply_min_market and quote<dec(self.min_notional):
                raise Blocked('MIN_NOTIONAL')
            if self.apply_max_market and quote>dec(self.max_notional):
                raise Blocked('MAX_NOTIONAL')
        payload=asdict(self)
        payload.update(mode='QUOTE',quantity='0',quote_order_qty=str(quote))
        return payload,budget


def build_quote_order(row):
    p=json.loads(row['payload'])
    if p.get('mode')!='QUOTE' or not re.fullmatch('[A-Za-z0-9_-]{1,36}',row['client_id']):
        raise Blocked('INVALID_QUOTE_INTENT')
    # Rebuild exact immutable request to detect budget/payload corruption.
    request=QuoteRequest(**{k:p[k] for k in QuoteRequest.__dataclass_fields__})
    expected,budget=request.prepared()
    if expected!=p or (row.get('reservation') and budget!=row['reservation']['budget']):
        raise Blocked('QUOTE_PAYLOAD_BUDGET_CONFLICT')
    return {'symbol':p['symbol'].replace('/',''),'side':'BUY','type':'MARKET',
            'quoteOrderQty':p['quote_order_qty'],'newClientOrderId':row['client_id'],
            'newOrderRespType':'FULL'}


@dataclass(frozen=True)
class QuoteObservation(base.Observation):
    orig_quote: str = '0'
    raw: str = ''


class QuoteLedgerMixin:
    @staticmethod
    def _validate_observation(row,observed):
        req=json.loads(row['payload'])
        if req.get('mode')!='QUOTE':
            return base.SafetyLedger._validate_observation(row,observed)
        if not isinstance(observed,QuoteObservation) or dec(observed.orig_quote)!=dec(req['quote_order_qty']):
            raise base.EvidenceError('ORIGINAL_QUOTE_IDENTITY_MISMATCH')
        # Original base size is exchange-determined; reuse exact fill/fee accounting
        # and original/executed consistency, NOT a reference-price quantity guess.
        proxy=dict(row)
        proxy['payload']=base.encode({**req,'quantity':observed.original_quantity})
        # STP expiry remains in raw evidence; same terminal financial treatment.
        normalized=replace(observed,status='EXPIRED') if observed.status=='EXPIRED_IN_MATCH' else observed
        values=base.SafetyLedger._validate_observation(proxy,normalized)
        fills,q,quote,net,debit,fees,complete,state=values
        if observed.status=='FILLED' and (q<=0 or quote<=0):
            raise base.EvidenceError('FILLED_WITHOUT_EXECUTION')
        fee=dec(req['max_quote_fee'])
        if quote>dec(req['quote_order_qty']) or fees.get('USDT',Decimal(0))>quote*fee:
            complete=False
        base_fee=fees.get(req['symbol'].split('/')[0],Decimal(0))
        if base_fee>q*fee:
            complete=False
        if q:
            deviation=abs(quote/q/dec(req['reference_price'])-1)
            if deviation>dec(req['max_price_deviation']):
                complete=False
        return fills,q,quote,net,debit,fees,complete,state

    def dispatch_quote(self,intent,adapter,*,exchange_free,fault=None):
        row=self.snapshot(intent)
        order=build_quote_order(row)  # No claim if malformed/excess budget.
        claimed=self.claim(intent,exchange_free=exchange_free)
        if claimed is None:
            return self.snapshot(intent)
        self._fault(fault,'after_claim_before_send')
        try:
            observed=adapter.submit(order)
        except Exception as exc:
            self.unknown(intent,type(exc).__name__)
            return self.snapshot(intent)
        self._fault(fault,'after_send_before_record')
        return self.record(intent,observed,fault=fault)


class SQLiteQuoteLedger(QuoteLedgerMixin,base.SafetyLedger):
    pass


class MySQLQuoteLedger(QuoteLedgerMixin,MySQLSafetyLedger):
    pass


def parse_quote_observation(order,trades,*,complete):
    """Pure parser, no GETs. Never infer complete fills from ACK/RESULT alone."""
    try:
        required=('clientOrderId','orderId','symbol','status','origQty','executedQty',
                  'cummulativeQuoteQty','origQuoteOrderQty','side','type')
        if not all(k in order for k in required) or not complete:
            raise Blocked('INCOMPLETE_ORDER_OR_FILL_PAGINATION')
        if not isinstance(order['symbol'],str) or not re.fullmatch('[A-Z0-9]{2,20}USDT',order['symbol']):
            raise Blocked('INVALID_SPOT_USDT_SYMBOL')
        fills=[]
        for t in trades:
            if str(t['orderId'])!=str(order['orderId']) or t['symbol']!=order['symbol'] or t['isBuyer'] is not True:
                raise Blocked('TRADE_ORDER_IDENTITY_CONFLICT')
            fills.append(base.Fill(str(t['id']),str(t['qty']),str(t['quoteQty']),
                                   str(t['commission']),t['commissionAsset']))
        symbol=order['symbol'][:-4]+'/USDT'
        return QuoteObservation(str(order['clientOrderId']),str(order['orderId']),symbol,
            order['status'],order['origQty'],order['executedQty'],order['cummulativeQuoteQty'],
            tuple(fills),True,order['side'],order['type'],order['origQuoteOrderQty'],
            base.encode({'order':order,'trades':trades}))
    except (KeyError,TypeError,ValueError) as exc:
        raise Blocked('MALFORMED_ORDER_EVIDENCE') from exc


class QuoteSimulator:
    """Synthetic liquidity, no sockets, signing, credentials or Binance calls.

    quote is target; base round-down chosen by this simulator, NOT claimed as an
    exchange spending guarantee. Scenario override_quote can violate target to
    test anomaly handling. Reused client IDs after FILLED are deliberately accepted.
    """
    def __init__(self,request: QuoteRequest,*,price='1000',fraction='1',status='FILLED',
                 fee_asset='BASE',fee_rate='.001',timeout='',hidden_queries=0,
                 duplicate_fills=False,override_quote=None,inconsistent=False,
                 filter_reject=False,transport_error=False,ack_only=False):
        self.request=request
        self.price=dec(price);self.fraction=dec(fraction);self.status=status
        self.fee_asset=fee_asset;self.fee_rate=dec(fee_rate)
        self.timeout=timeout;self.hidden_queries=hidden_queries
        self.duplicate_fills=duplicate_fills;self.override_quote=override_quote
        self.inconsistent=inconsistent;self.filter_reject=filter_reject
        self.transport_error=transport_error;self.ack_only=ack_only
        self.submits=0;self.executions=0;self.history={};self.calls=[]

    def submit(self,order):
        self.submits+=1;self.calls.append(dict(order))
        if self.timeout=='before' or self.transport_error:
            raise TimeoutError('SEND_RESULT_UNKNOWN')
        if self.filter_reject:
            raise Blocked('-1013 Filter failure: NOTIONAL')
        if 'quantity' in order or order.get('type')!='MARKET' or order.get('side')!='BUY':
            raise Blocked('UNSUPPORTED_ORDER')
        if self.price<=0 or not 0<self.fraction<=1:
            raise Blocked('INVALID_SYNTHETIC_LIQUIDITY')
        q=(dec(order['quoteOrderQty'])*self.fraction/self.price/dec(self.request.step)).to_integral_value(rounding=ROUND_FLOOR)*dec(self.request.step)
        for lo,hi,step in ((self.request.min_quantity,self.request.max_quantity,self.request.step),
                           (self.request.market_min,self.request.market_max,self.request.market_step)):
            if (dec(lo) and q<dec(lo)) or (dec(hi) and q>dec(hi)) or (dec(step) and q%dec(step)):
                raise Blocked('-1013 LOT_SIZE_OR_MARKET_LOT_SIZE')
        quote=q*self.price if self.override_quote is None else dec(self.override_quote)
        if self.request.apply_min_market and quote<dec(self.request.min_notional):
            raise Blocked('-1013 MIN_NOTIONAL')
        if self.request.apply_max_market and quote>dec(self.request.max_notional):
            raise Blocked('-1013 NOTIONAL_MAX')
        self.executions+=1
        # Independent simulator instances must not invent the same global order/
        # fill ID for different intents. Repeated sends for one client still get
        # different execution IDs, deliberately NOT exchange-side idempotency.
        identity=str(int(base.hashlib.sha256(order['newClientOrderId'].encode()).hexdigest()[:16],16)*100000+self.executions)
        asset=self.request.symbol.split('/')[0] if self.fee_asset=='BASE' else self.fee_asset
        fee=(q if self.fee_asset=='BASE' else quote)*self.fee_rate
        raw={'clientOrderId':order['newClientOrderId'],'orderId':identity,'symbol':order['symbol'],
             'status':self.status,'origQty':str(q if self.status=='FILLED' else q/self.fraction),
             'executedQty':str(q),'cummulativeQuoteQty':str(quote),
             'origQuoteOrderQty':order['quoteOrderQty'],'side':'BUY','type':'MARKET'}
        trades=[{'id':identity,'orderId':identity,'symbol':order['symbol'],'isBuyer':True,
                 'qty':str(q),'quoteQty':str(quote),'commission':str(fee),'commissionAsset':asset}]
        if self.duplicate_fills:
            trades+=trades.copy()
        if self.inconsistent:
            raw['cummulativeQuoteQty']=str(quote+1)
        obs=parse_quote_observation(raw,trades,complete=True)
        self.history[order['newClientOrderId']]=obs
        if self.timeout=='after':
            raise TimeoutError('-1007 SEND_STATUS_UNKNOWN')
        if self.ack_only:
            raise Blocked('ACK_NEEDS_FILL_QUERY')
        return obs

    def lookup(self,symbol,client_id):
        if self.hidden_queries>0:
            self.hidden_queries-=1
            return None  # -2013 may be temporary: never proof of absence.
        return self.history.get(client_id)