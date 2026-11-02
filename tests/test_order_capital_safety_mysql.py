"""Standalone stage2A tests, default OFFLINE. Python -I -B this_file.py.

No production configuration or credentials. MySQL tests require explicit --mysql,
reviewed public manifest and dedicated restricted user secret supplied directly
to the test environment. Default run blocks ALL network and skips real MySQL.
DB-API fault-double tests are NOT InnoDB integration tests.
"""
from contextlib import contextmanager
from dataclasses import asdict, replace
import importlib.util
import json
import multiprocessing as mp
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import uuid

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'research/order_capital_safety_mysql.py'
spec=importlib.util.spec_from_file_location('offline_order_safety_mysql',SOURCE)
lab=importlib.util.module_from_spec(spec);sys.modules[spec.name]=lab;spec.loader.exec_module(lab)
base=lab.base
MYSQL='--mysql' in sys.argv
if MYSQL:
    sys.argv.remove('--mysql')


def guards(event,args):
    if not MYSQL and event in ('socket.connect','socket.getaddrinfo','subprocess.Popen','os.system'):
        raise PermissionError('OFFLINE_ONLY')
    if event=='open' and isinstance(args[0],(str,bytes)):
        p=Path(os.fsdecode(args[0])).resolve()
        if p.name.startswith('.env') or (p.is_relative_to(ROOT) and p not in {
                SOURCE.resolve(),Path(__file__).resolve(),SOURCE.with_name('order_capital_safety.py').resolve()}):
            raise PermissionError('NO_PRODUCTION_FILES')
    if event=='sqlite3.connect':
        name=str(args[0])
        if name.startswith('file:'):
            from urllib.parse import urlparse,unquote
            name=unquote(urlparse(name.split('?',1)[0]).path)
            if os.name=='nt': name=name.lstrip('/')
        p=Path(name).resolve()
        if not p.is_relative_to(Path(tempfile.gettempdir()).resolve()) or not p.parent.name.startswith('crypto-order-safety-') or p.name!='lab.sqlite3':
            raise PermissionError('ONLY_TEMPORARY_SQLITE')


sys.addaudithook(guards)


@contextmanager
def connection(path):
    c=sqlite3.connect(path,timeout=15)
    try:
        with c: yield c
    finally: c.close()


def req(identity='one',**kw):
    return replace(lab.QuoteRequest(identity,'decision:'+identity,'worker','synthetic',
                                    'BNB/USDT','10.12'),**kw)


class FaultCursor:
    def __init__(self,owner):
        self.owner=owner;self.cursor=owner.c.cursor();self.description=None
    def execute(self,sql,args=()):
        self.owner.trace.append(sql)
        if self.owner.deadlock:
            self.owner.deadlock=False
            raise RuntimeError(1213,'synthetic deadlock, not InnoDB')
        if sql.startswith('SET TRANSACTION'):
            self.description=None;return
        sql=sql.replace(' FOR UPDATE','').replace('%s','?').replace('GREATEST(','MAX(')
        self.cursor.execute(sql,args);self.description=self.cursor.description
    def fetchall(self):
        names=[d[0] for d in self.description]
        return [dict(zip(names,row)) for row in self.cursor.fetchall()]
    def close(self): self.cursor.close()


class FaultConnection:
    """SQLite-backed DB-API double for Python adapter logic ONLY."""
    def __init__(self,path,*,failure='',deadlock=False,rollback_failure=False):
        self.c=sqlite3.connect(path,timeout=15,isolation_level=None)
        self.failure=failure;self.deadlock=deadlock;self.rollback_failure=rollback_failure
        self.trace=[];self.closed=False
    def cursor(self): return FaultCursor(self)
    def begin(self): self.c.execute('BEGIN IMMEDIATE')
    def rollback(self):
        if self.rollback_failure: raise OSError('rollback disconnected')
        self.c.rollback()
    def commit(self):
        if self.failure=='before': raise OSError('commit response lost before application')
        self.c.commit()
        if self.failure=='after': raise OSError('commit accepted, response lost')
    def close(self): self.c.close();self.closed=True


class DriverDoubleLedger(lab.MySQLQuoteLedger):
    """Bypass server verification ONLY in this explicitly named unit double."""
    def __init__(self,path,fence_dir,plans=None):
        self.path=Path(path);self.fence_dir=Path(fence_dir);self.plans=plans or []
        self.connections=[]
    def _verified_connection(self):
        plan=self.plans.pop(0) if self.plans else {}
        c=FaultConnection(str(self.path),**plan);self.connections.append(c)
        return c


class DurableQuoteSimulator(lab.QuoteSimulator):
    def __init__(self,path,request,*,crash=False):
        super().__init__(request);self.path=path;self.crash=crash
    def submit(self,order):
        obs=super().submit(order)
        with connection(self.path) as c:
            c.execute('INSERT INTO simulated_quote(payload) VALUES(?)',(base.encode(asdict(obs)),))
        if self.crash: os._exit(72)
        return obs
    def lookup(self,symbol,client_id):
        with connection(self.path) as c:
            rows=c.execute('SELECT payload FROM simulated_quote').fetchall()
        for raw, in rows:
            data=json.loads(raw)
            if data['client_id']==client_id:
                data['fills']=tuple(base.Fill(**f) for f in data['fills'])
                return lab.QuoteObservation(**data)
        return None


def child(path,kind,identity,start,out):
    ledger=lab.SQLiteQuoteLedger(path)
    start.wait(20)
    try:
        if kind=='prepare': ledger.prepare(req(identity),exchange_free='100')
        else: ledger.dispatch_quote(identity,DurableQuoteSimulator(path,req(identity)),exchange_free='100')
        out.put('OK')
    except base.Blocked as exc: out.put('BLOCKED:'+str(exc))


def crash_child(path,stage):
    ledger=lab.SQLiteQuoteLedger(path)
    def hook(point):
        if point==stage: os._exit(72)
    ledger.dispatch_quote('crash',DurableQuoteSimulator(path,req('crash'),crash=stage=='executed'),
                          exchange_free='100',fault=hook)


class OfflineTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='crypto-order-safety-');self.addCleanup(self.temp.cleanup)
        self.ledger=lab.SQLiteQuoteLedger.initialize(self.temp.name,'37',cash_floor='4')
        self.path=str(self.ledger.path)
    def prepare(self,identity='one',**kw):
        r=req(identity,**kw);self.ledger.prepare(r,exchange_free='100')
        return r,self.ledger.snapshot(identity)
    def safe(self): self.assertTrue(self.ledger.check_invariants())
    def double(self,plans=None): return DriverDoubleLedger(self.path,self.temp.name,plans)

    def test_quote_budget_precision_and_payload(self):
        r,row=self.prepare();order=lab.build_quote_order(row)
        self.assertEqual(order['quoteOrderQty'],'10.08')
        self.assertNotIn('quantity',order)
        self.assertLessEqual(base.units(base.dec(order['quoteOrderQty'])*base.dec('1.001')+base.dec('.02')),row['reservation']['budget'])
        with self.assertRaises(base.Blocked): lab.build_quote_order({**row,'reservation':{**row['reservation'],'budget':1}})
        for budget in ('0','.01','4','37.1'):
            with self.subTest(budget=budget),self.assertRaises(base.Blocked):
                self.ledger.prepare(req('bad'+budget,reservation_usdt=budget),exchange_free='100')
        self.safe()

    def test_quote_filters_and_allowed_flag(self):
        for changes in (dict(quote_allowed=False),dict(quote_precision=9),dict(max_quote_fee='1'),
                        dict(apply_max_market=True,max_notional='8'),dict(step='0')):
            with self.subTest(changes=changes),self.assertRaises(base.Blocked): req(**changes).prepared()

    def test_success_lower_base_quantity_under_slippage(self):
        r,row=self.prepare();sim=lab.QuoteSimulator(r,price='1010')
        done=self.ledger.dispatch_quote('one',sim,exchange_free='100')
        self.assertEqual(done['state'],'FILLED')
        self.assertEqual(base.dec(done['quantity']),base.dec('.009'))
        self.assertEqual(done['reservation']['committed'],9090000)
        self.assertEqual(done['reservation']['held'],0)
        self.safe()

    def test_commission_base_quote_bnb_and_no_discounts(self):
        for index,asset in enumerate(('BASE','USDT','BNB')):
            symbol='ETH/USDT' if asset=='BNB' else 'BNB/USDT'
            r,row=self.prepare(str(index),symbol=symbol)
            done=self.ledger.dispatch_quote(str(index),lab.QuoteSimulator(r,fee_asset=asset),exchange_free='100')
            self.assertEqual(done['state'],'REVIEW' if asset=='BNB' else 'FILLED')
            if asset=='BASE': self.assertEqual(base.dec(done['net_quantity']),base.dec('.00999'))
            if asset=='USDT': self.assertEqual(done['reservation']['committed'],10010000)
        self.safe()

    def test_timeout_before_and_not_found_never_resubmit(self):
        r,row=self.prepare();sim=lab.QuoteSimulator(r,timeout='before')
        for _ in range(3):
            self.ledger.dispatch_quote('one',sim,exchange_free='100');self.ledger.reconcile('one',sim)
        self.assertEqual(sim.submits,1);self.assertEqual(sim.executions,0)
        self.assertEqual(self.ledger.snapshot('one')['state'],'UNKNOWN')
        self.assertEqual(self.ledger.snapshot('one')['reservation']['held'],10120000)
        self.safe()

    def test_timeout_after_temporary_not_found_then_late_success(self):
        r,row=self.prepare();sim=lab.QuoteSimulator(r,timeout='after',hidden_queries=2)
        self.ledger.dispatch_quote('one',sim,exchange_free='100')
        for _ in range(2): self.assertEqual(self.ledger.reconcile('one',sim)['state'],'UNKNOWN')
        self.assertEqual(self.ledger.reconcile('one',sim)['state'],'FILLED')
        self.assertEqual(sim.submits,1);self.safe()

    def test_partial_then_expiry_and_duplicate_fills(self):
        r,row=self.prepare(min_notional='1');sim=lab.QuoteSimulator(r,fraction='.5',status='PARTIALLY_FILLED',duplicate_fills=True)
        partial=self.ledger.dispatch_quote('one',sim,exchange_free='100')
        self.assertEqual(partial['state'],'PARTIAL')
        reserve=partial['reservation'];self.assertEqual(reserve['held']+reserve['committed'],reserve['budget'])
        obs=sim.lookup(r.symbol,row['client_id']);obs=replace(obs,status='EXPIRED_IN_MATCH')
        self.ledger.record('one',obs);self.ledger.record('one',obs)
        done=self.ledger.snapshot('one');self.assertEqual(done['state'],'EXPIRED')
        self.assertEqual(done['reservation']['committed'],5000000);self.safe()

    def test_filter_reject_and_transport_error_conservatively_unknown(self):
        for kw in (dict(filter_reject=True),dict(transport_error=True),dict(market_max='.001')):
            with self.subTest(kw=kw),tempfile.TemporaryDirectory(prefix='crypto-order-safety-') as directory:
                ledger=lab.SQLiteQuoteLedger.initialize(directory,'37')
                r=req(market_max=kw.get('market_max','100'));ledger.prepare(r,exchange_free='100')
                sim=lab.QuoteSimulator(r,**{k:v for k,v in kw.items() if k!='market_max'})
                state=ledger.dispatch_quote('one',sim,exchange_free='100')
                self.assertEqual(state['state'],'UNKNOWN');self.assertGreater(state['reservation']['held'],0)
                self.assertEqual(sim.executions,0)

    def test_ack_response_does_not_invent_fill(self):
        r,row=self.prepare();sim=lab.QuoteSimulator(r,ack_only=True)
        self.assertEqual(self.ledger.dispatch_quote('one',sim,exchange_free='100')['state'],'UNKNOWN')
        self.assertEqual(self.ledger.reconcile('one',sim)['state'],'FILLED');self.assertEqual(sim.submits,1)
        with self.assertRaises(base.Blocked): lab.parse_quote_observation({'orderId':1},[],complete=True)
        self.safe()

    def test_external_quote_fee_and_price_divergences_freeze(self):
        for kw in (dict(override_quote='10.10'),dict(fee_rate='.02'),dict(price='1100')):
            with self.subTest(kw=kw),tempfile.TemporaryDirectory(prefix='crypto-order-safety-') as directory:
                ledger=lab.SQLiteQuoteLedger.initialize(directory,'37');r=req();ledger.prepare(r,exchange_free='100')
                state=ledger.dispatch_quote('one',lab.QuoteSimulator(r,**kw),exchange_free='100')
                self.assertEqual(state['state'],'REVIEW');self.assertEqual(ledger.audit()['frozen'],1)
                self.assertTrue(ledger.check_invariants())

    def test_inconsistent_totals_and_original_quote_freeze(self):
        r,row=self.prepare();sim=lab.QuoteSimulator(r,inconsistent=True)
        with self.assertRaises(base.Blocked): self.ledger.dispatch_quote('one',sim,exchange_free='100')
        self.assertEqual(self.ledger.snapshot('one')['state'],'REVIEW');self.safe()

    def test_original_quote_and_empty_filled_evidence_block(self):
        for mode in ('quote','empty'):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory(prefix='crypto-order-safety-') as directory:
                ledger=lab.SQLiteQuoteLedger.initialize(directory,'37');r=req();ledger.prepare(r,exchange_free='100')
                row=ledger.snapshot('one');ledger.claim('one',exchange_free='100')
                sim=lab.QuoteSimulator(r);obs=sim.submit(lab.build_quote_order(row))
                obs=replace(obs,orig_quote='11') if mode=='quote' else replace(obs,original_quantity='0',executed_quantity='0',cumulative_quote='0',fills=())
                with self.assertRaises(base.Blocked): ledger.record('one',obs)
                self.assertEqual(ledger.snapshot('one')['state'],'REVIEW')
                self.assertTrue(ledger.check_invariants())

    def test_parser_rejects_wrong_trade_and_missing_pages(self):
        r,row=self.prepare();sim=lab.QuoteSimulator(r);obs=sim.submit(lab.build_quote_order(row))
        data=json.loads(obs.raw)
        with self.assertRaises(base.Blocked):lab.parse_quote_observation(data['order'],data['trades'],complete=False)
        with self.assertRaises(base.Blocked):lab.parse_quote_observation({**data['order'],'symbol':'BTC'},data['trades'],complete=True)
        with self.assertRaises(base.Blocked):lab.parse_quote_observation(data['order'],[{**data['trades'][0],'orderId':'different'}],complete=True)

    def test_commit_unknown_release_applied_or_not_stays_fenced(self):
        for failure in ('before','after'):
            with self.subTest(failure=failure),tempfile.TemporaryDirectory(prefix='crypto-order-safety-') as directory:
                sqlite=lab.SQLiteQuoteLedger.initialize(directory,'37');sqlite.prepare(req(),exchange_free='100')
                ledger=DriverDoubleLedger(sqlite.path,directory,[{'failure':failure}])
                with self.assertRaises(lab.CommitUnknown):ledger.abort_prepared('one')
                with self.assertRaises(lab.CommitUnknown):DriverDoubleLedger(sqlite.path,directory).prepare(req('other'),exchange_free='100')
                self.assertEqual(sqlite.snapshot('one')['state'],'ABORTED' if failure=='after' else 'PREPARED')

    def test_excess_external_spend_records_actual_and_freezes_pool(self):
        r,row=self.prepare();sim=lab.QuoteSimulator(r,override_quote='40')
        state=self.ledger.dispatch_quote('one',sim,exchange_free='100')
        self.assertEqual(state['reservation']['committed'],40000000)
        self.assertEqual(state['state'],'REVIEW');self.assertEqual(self.ledger.audit()['frozen'],1)
        with self.assertRaisesRegex(base.Blocked,'ACTUAL_EXPOSURE_EXCEEDS_POOL'):self.ledger.check_invariants()

    def test_same_client_id_is_not_external_exactly_once(self):
        r,row=self.prepare();sim=lab.QuoteSimulator(r);order=lab.build_quote_order(row)
        sim.submit(order);sim.submit(order);self.assertEqual(sim.executions,2)

    def test_failed_reserve_release_rolls_back_state(self):
        r,row=self.prepare();ledger=self.double();original=ledger._event
        def fail(c,intent,kind,payload):
            if kind=='ABORTED_BEFORE_DISPATCH': raise RuntimeError('write failed')
            return original(c,intent,kind,payload)
        ledger._event=fail
        with self.assertRaises(RuntimeError): ledger.abort_prepared('one')
        self.assertEqual(ledger.snapshot('one')['state'],'PREPARED')
        self.assertEqual(ledger.snapshot('one')['reservation']['held'],10120000);self.safe()

    def test_driver_double_deadlock_retries_only_local_body(self):
        ledger=self.double([{'deadlock':True},{}]);ledger.prepare(req(),exchange_free='100')
        self.assertEqual(len(ledger.connections),2)
        r=req();sim=lab.QuoteSimulator(r)
        ledger.plans=[{'deadlock':True},{}]  # dispatch snapshot isn't retry-wrapped; use claim directly.
        claimed=ledger.claim('one',exchange_free='100');self.assertEqual(claimed['attempts'],1)
        ledger.record('one',sim.submit(lab.build_quote_order(ledger.snapshot('one'))))
        self.assertEqual(sim.submits,1);self.safe()

    def test_driver_double_rollback_unconfirmed_no_retry(self):
        ledger=self.double([{'deadlock':True,'rollback_failure':True}])
        with self.assertRaisesRegex(base.Blocked,'ROLLBACK_UNCONFIRMED'):
            ledger.prepare(req(),exchange_free='100')
        self.assertEqual(len(ledger.connections),1);self.assertEqual(self.ledger.audit()['held'],0)

    def test_deadlock_exhaustion_and_other_errors_never_retry(self):
        ledger=self.double([{'deadlock':True}]*3)
        with self.assertRaisesRegex(base.Blocked,'DEADLOCK_RETRY_LIMIT'):ledger.prepare(req(),exchange_free='100')
        self.assertEqual(len(ledger.connections),3)
        ledger=self.double()
        def failure(stage):raise RuntimeError(1205,'synthetic lock timeout')
        with self.assertRaises(RuntimeError):ledger.prepare(req(),exchange_free='100',fault=failure)
        self.assertEqual(len(ledger.connections),1);self.assertEqual(self.ledger.audit()['held'],0)

    def test_commit_unknown_claim_not_applied_also_blocks_new_instance(self):
        self.prepare();ledger=self.double([{'failure':'before'}])
        with self.assertRaises(lab.CommitUnknown):ledger.claim('one',exchange_free='100')
        self.assertEqual(self.ledger.snapshot('one')['state'],'PREPARED')
        with self.assertRaises(lab.CommitUnknown):self.double().claim('one',exchange_free='100')

    def test_commit_unknown_prepare_applied_or_not_is_fenced(self):
        for failure in ('before','after'):
            with self.subTest(failure=failure),tempfile.TemporaryDirectory(prefix='crypto-order-safety-') as directory:
                sqlite=lab.SQLiteQuoteLedger.initialize(directory,'37');ledger=DriverDoubleLedger(sqlite.path,directory,[{'failure':failure}])
                with self.assertRaises(lab.CommitUnknown): ledger.prepare(req(),exchange_free='100')
                restarted=DriverDoubleLedger(sqlite.path,directory)
                with self.assertRaises(lab.CommitUnknown): restarted.claim('one',exchange_free='100')
                self.assertTrue(list(Path(directory).glob('commit-*.fence')))
                self.assertEqual(sqlite.audit()['held'],10120000 if failure=='after' else 0)

    def test_commit_unknown_claim_authorizes_zero_posts(self):
        self.prepare();ledger=self.double([{'failure':'after'}])
        with self.assertRaises(lab.CommitUnknown): ledger.claim('one',exchange_free='100')
        self.assertEqual(self.ledger.snapshot('one')['state'],'SUBMITTING')
        self.assertEqual(self.ledger.snapshot('one')['attempts'],1)
        with self.assertRaises(lab.CommitUnknown): self.double().claim('one',exchange_free='100')

    def test_commit_unknown_result_query_recovers_without_post(self):
        r,row=self.prepare();sim=lab.QuoteSimulator(r);self.ledger.claim('one',exchange_free='100')
        obs=sim.submit(lab.build_quote_order(self.ledger.snapshot('one')))
        ledger=self.double([{'failure':'after'}])
        with self.assertRaises(lab.CommitUnknown): ledger.record('one',obs)
        self.assertEqual(ledger.snapshot('one')['state'],'FILLED')
        self.assertEqual(sim.submits,1)
        with self.assertRaises(lab.CommitUnknown): ledger.prepare(req('new'),exchange_free='100')
        self.safe()

    def test_sql_bridge_and_ddl_preserve_exact_money(self):
        sql="UPDATE reservations SET held=MAX(held,MAX(0,budget-committed)) WHERE intent_id=?"
        self.assertIn('GREATEST',lab.SQLBridge.translate(sql));self.assertIn('%s',lab.SQLBridge.translate(sql))
        ddl=';'.join(lab.mysql_schema())
        self.assertNotIn('FLOAT',ddl);self.assertEqual(ddl.count('ENGINE=InnoDB'),5)
        self.assertIn('FOREIGN KEY',ddl);self.assertIn('UNIQUE',ddl)
        ledger=self.double();ledger.prepare(req(),exchange_free='100')
        trace=[s for c in ledger.connections for s in c.trace]
        self.assertIn('SELECT * FROM pool WHERE id=1 FOR UPDATE',trace)
        self.assertTrue(all(c.closed for c in ledger.connections));self.safe()

    def test_isolation_fails_before_connect(self):
        calls=[]
        target=lab.MySQLLabTarget(self.temp.name,'a'*32)
        with self.assertRaisesRegex(base.Blocked,'ISOLATION_NOT_ATTESTED'):
            lab.MySQLSafetyLedger(target,lambda:calls.append('CONNECTED'))
        self.assertEqual(calls,[])

    def test_concurrent_processes_quote_reserve_and_dispatch_once(self):
        ctx=mp.get_context('spawn');start=ctx.Event();out=ctx.Queue()
        for kind in ('prepare','dispatch'):
            if kind=='dispatch':
                with connection(self.path) as c: c.execute('CREATE TABLE simulated_quote(payload TEXT NOT NULL)')
            jobs=[ctx.Process(target=child,args=(self.path,kind,'same',start,out)) for _ in range(4)]
            for p in jobs:p.start()
            start.set()
            answers=[out.get(timeout=30) for _ in jobs]
            for p in jobs:p.join(30);self.assertEqual(p.exitcode,0)
            self.assertEqual(answers,['OK']*4)
        with connection(self.path) as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM simulated_quote').fetchone()[0],1)
        out.close();out.join_thread();self.safe()

    def test_quote_capital_dispute_separate_processes(self):
        ctx=mp.get_context('spawn');start=ctx.Event();out=ctx.Queue()
        jobs=[ctx.Process(target=child,args=(self.path,'prepare','capital'+str(i),start,out)) for i in range(4)]
        for p in jobs:p.start()
        start.set();answers=[out.get(timeout=30) for _ in jobs]
        for p in jobs:p.join(30);self.assertEqual(p.exitcode,0)
        self.assertEqual(answers.count('OK'),3)
        self.assertEqual(sum(a.startswith('BLOCKED:MANAGED_CAPITAL') for a in answers),1)
        self.assertEqual(self.ledger.audit()['held'],30360000)
        out.close();out.join_thread();self.safe()

    def test_multiple_quote_intents_pending_recovery(self):
        simulators={}
        for i in range(3):self.prepare(str(i))
        for i in range(3):
            identity=str(i);r=req(identity);row=self.ledger.snapshot(identity)
            self.ledger.claim(identity,exchange_free='100')
            sim=lab.QuoteSimulator(r);obs=sim.submit(lab.build_quote_order(row))
            simulators[row['client_id']]=sim
            # accepted with zero cumulative, later fill returned by lookup.
            ack=replace(obs,status='NEW',executed_quantity='0',cumulative_quote='0',fills=())
            self.ledger.record(identity,ack)
        class Lookup:
            def lookup(self,symbol,client):return simulators[client].lookup(symbol,client)
        states=lab.SQLiteQuoteLedger(self.path).recover_pending(Lookup())
        self.assertEqual([s['state'] for s in states],['FILLED']*3)
        self.assertEqual(sum(s.submits for s in simulators.values()),3);self.safe()

    def test_quote_crash_boundaries_and_restart(self):
        for stage in ('after_claim_before_send','executed','after_send_before_record','before_result_commit'):
            with self.subTest(stage=stage),tempfile.TemporaryDirectory(prefix='crypto-order-safety-') as directory:
                ledger=lab.SQLiteQuoteLedger.initialize(directory,'37');ledger.prepare(req('crash'),exchange_free='100')
                path=str(ledger.path)
                with connection(path) as c:c.execute('CREATE TABLE simulated_quote(payload TEXT NOT NULL)')
                p=mp.get_context('spawn').Process(target=crash_child,args=(path,stage));p.start();p.join(30)
                self.assertEqual(p.exitcode,72)
                restarted=lab.SQLiteQuoteLedger(path)
                self.assertEqual(restarted.snapshot('crash')['state'],'SUBMITTING')
                sim=DurableQuoteSimulator(path,req('crash'))
                state=restarted.reconcile('crash',sim)
                self.assertEqual(state['state'],'UNKNOWN' if stage=='after_claim_before_send' else 'FILLED')
                restarted.dispatch_quote('crash',sim,exchange_free='100')
                self.assertEqual(sim.submits,0);self.assertTrue(restarted.check_invariants())


def mysql_from_manifest():
    """Opt-in only. No credentials read unless caller explicitly enables --mysql."""
    if not MYSQL:
        raise unittest.SkipTest('MySQL isolated instance not attested; NO CONNECTION ATTEMPTED')
    manifest_path=Path(os.environ['ORDER_SAFETY_MYSQL_MANIFEST']).resolve()
    if manifest_path.name!='manifest.json' or not manifest_path.parent.name.startswith('crypto-order-safety-mysql-'):
        raise base.Blocked('INVALID_PUBLIC_LAB_MANIFEST')
    target=lab.MySQLLabTarget(**json.loads(manifest_path.read_text(encoding='utf-8')))
    target.validate()
    # Operator configures dedicated environment directly, never model/user prompt.
    password=os.environ['ORDER_SAFETY_MYSQL_PASSWORD']
    if not password:
        raise base.Blocked('EXCLUSIVE_TEST_CREDENTIAL_REQUIRED')
    import pymysql
    def factory():
        return pymysql.connect(host=target.host,port=target.port,user=target.user,password=password,
            database=target.database,cursorclass=pymysql.cursors.DictCursor,autocommit=False,
            connect_timeout=3,read_timeout=10,write_timeout=10,local_infile=False)
    return target,factory


@unittest.skipUnless(MYSQL,'BLOCKED: no attested isolated MySQL; no connection attempted')
class RealMySQLTests(unittest.TestCase):
    """Prepared minimal integration gates, NOT claimed executed on this machine.

    Requires empty schema on separately administered server. Full failure campaign
    still required after this gate; no automatic DROP or cleanup privileges used.
    """
    def test_explicit_innodb_fixture_prepare_claim_restart(self):
        target,factory=mysql_from_manifest()
        ledger=lab.MySQLQuoteLedger.install_empty_lab(target,factory,'37',cash_floor='4')
        ledger.prepare(req('mysql'),exchange_free='100')
        restarted=lab.MySQLQuoteLedger(target,factory)
        row=restarted.claim('mysql',exchange_free='100')
        self.assertEqual(row['attempts'],1)
        self.assertIsNone(ledger.claim('mysql',exchange_free='100'))
        sim=lab.QuoteSimulator(req('mysql'));obs=sim.submit(lab.build_quote_order(restarted.snapshot('mysql')))
        restarted.record('mysql',obs);restarted.record('mysql',obs)
        self.assertTrue(restarted.check_invariants())
        self.assertEqual(sim.submits,1)


if __name__=='__main__':
    mp.freeze_support()
    unittest.main(verbosity=2)