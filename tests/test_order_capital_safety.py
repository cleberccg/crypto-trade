"""Safe standalone offline tests: Python -I -B tests/test_order_capital_safety.py.

No pytest/conftest/app imports. Credentials/endpoints/production DB never used.
Only new OS temp SQLite labs; spawned processes use the same guarded test file.
Network is denied before any tests. Crash tests exit children, NEVER LIVE workers.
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

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'research/order_capital_safety.py'
SPEC = importlib.util.spec_from_file_location('offline_order_capital_safety', SOURCE)
safety = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = safety
SPEC.loader.exec_module(safety)


def guard_environment():
    """Fail if tests accidentally attempt network, dotenv or application data."""
    allowed_repo = {SOURCE.resolve(),Path(__file__).resolve()}
    temp = Path(tempfile.gettempdir()).resolve()
    def guard(event,args):
        if event in ('socket.connect','socket.connect_ex','socket.getaddrinfo','subprocess.Popen','os.system'):
            raise PermissionError('NO_NETWORK_OR_EXTERNAL_COMMANDS_IN_SAFETY_TESTS')
        if event == 'sqlite3.connect':
            path = str(args[0]).split('?',1)[0]
            if path.startswith('file:'):
                from urllib.parse import urlparse, unquote
                path = unquote(urlparse(path).path).lstrip('/') if os.name=='nt' else unquote(urlparse(path).path)
            p=Path(path).resolve()
            if p.name!='lab.sqlite3' or not p.parent.name.startswith('crypto-order-safety-') or not p.is_relative_to(temp):
                raise PermissionError('ONLY_NEW_TEMPORARY_LAB_DB')
        if event=='open' and isinstance(args[0],(str,bytes)):
            p=Path(os.fsdecode(args[0])).resolve()
            if p.name.startswith('.env') or (p.is_relative_to(ROOT) and p not in allowed_repo):
                raise PermissionError('NO_APPLICATION_OR_SECRET_FILES')
    sys.addaudithook(guard)


guard_environment()


@contextmanager
def lab_connection(path):
    connection=sqlite3.connect(path,timeout=15)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def request(identity='intent-1', **changes):
    base = safety.BuyRequest(identity,'decision:'+identity,'worker-A','synthetic-v1','BNB/USDT',
                             '.01','1000','.001','.001','5',max_slippage='.01',max_quote_fee='.001',margin_usdt='.01')
    return replace(base,**changes)


def result(row, *, status='FILLED', qty='.01', quote='10', commission='.01', asset='USDT', fill_id='fill-1', order_id='order-1'):
    fills = () if qty=='0' else (safety.Fill(fill_id,qty,quote,commission,asset),)
    return safety.Observation(row['client_id'],order_id,'BNB/USDT',status,
                              json.loads(row['payload'])['quantity'],qty,quote,fills)


class FakeExchange:
    def __init__(self, observation=None, *, timeout=False, execute=True):
        self.observation=observation
        self.timeout=timeout
        self.execute=execute
        self.submits=0
        self.lookups=0
        self.executed=None

    def submit_buy(self,symbol,quantity,client_id):
        self.submits+=1
        if self.execute:
            self.executed=self.observation
        if self.timeout:
            raise TimeoutError('synthetic response loss')
        return self.observation

    def lookup(self,symbol,client_id):
        self.lookups+=1
        return self.executed


class DurableExchange:
    """Simulator deliberately DOES NOT deduplicate clientOrderId after a fill.

    This demonstrates at-most-one submission comes from ledger, not exchange ID.
    Simulator records are in a separate test-only table in the temporary lab DB.
    """
    def __init__(self,path,*,crash_after_send=False,timeout=False):
        self.path=path
        self.crash_after_send=crash_after_send
        self.timeout=timeout

    def submit_buy(self,symbol,quantity,client_id):
        with lab_connection(self.path) as c:
            cursor=c.execute('INSERT INTO simulated_sends(client_id,payload) VALUES(?,?)',(client_id,'pending'))
            identity=str(cursor.lastrowid)
            obs=safety.Observation(client_id,identity,symbol,'FILLED',quantity,quantity,'10',
                                    (safety.Fill('sim-fill-'+identity,quantity,'10','.01','USDT'),))
            c.execute('UPDATE simulated_sends SET payload=? WHERE id=?',(safety.encode(asdict(obs)),cursor.lastrowid))
        if self.crash_after_send:
            os._exit(71)
        if self.timeout:
            raise TimeoutError('simulated durable execution, lost response')
        return obs

    def lookup(self,symbol,client_id):
        with lab_connection(self.path) as c:
            rows=c.execute('SELECT payload FROM simulated_sends WHERE client_id=?',(client_id,)).fetchall()
        if not rows:
            return None
        if len(rows)!=1:
            raise safety.Blocked('SIMULATED_DUPLICATE_EXPOSURE')
        data=json.loads(rows[0][0]);data['fills']=tuple(safety.Fill(**f) for f in data['fills'])
        return safety.Observation(**data)


def process_job(path, job, identity, start, output):
    """Spawn-compatible: fresh process + fresh connections, never inherited locks."""
    try:
        start.wait(20)
        ledger=safety.SafetyLedger(path)
        if job=='reserve':
            ledger.prepare(request(identity),exchange_free='100')
        elif job=='dispatch':
            ledger.dispatch(identity,DurableExchange(path),exchange_free='100')
        output.put('OK')
    except safety.Blocked as exc:
        output.put('BLOCKED:'+str(exc))
    except BaseException as exc:
        output.put('ERROR:'+type(exc).__name__+':'+str(exc))


def crash_job(path,stage):
    ledger=safety.SafetyLedger(path)
    def crash(point):
        if point==stage:
            os._exit(71)
    if stage=='before_prepare_commit':
        ledger.prepare(request('crash-prepare'),exchange_free='100',fault=crash)
    elif stage=='after_prepare':
        ledger.prepare(request('crash'),exchange_free='100')
        os._exit(71)
    else:
        ledger.dispatch('crash',DurableExchange(path,crash_after_send=stage=='exchange_executed'),
                        exchange_free='100',fault=crash)


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory(prefix='crypto-order-safety-')
        self.addCleanup(self.directory.cleanup)
        self.ledger=safety.SafetyLedger.initialize(self.directory.name,'37',cash_floor='4')
        self.path=str(self.ledger.path)

    def prep(self,identity='intent-1',**changes):
        self.ledger.prepare(request(identity,**changes),exchange_free='100')
        return self.ledger.snapshot(identity)

    def assert_safe(self):
        self.assertTrue(self.ledger.check_invariants())
        audit=self.ledger.audit()
        self.assertGreaterEqual(audit['available'],0)

    def simulator_table(self):
        with lab_connection(self.path) as c:
            c.execute('CREATE TABLE simulated_sends(id INTEGER PRIMARY KEY AUTOINCREMENT,client_id TEXT,payload TEXT)')

    def send_count(self):
        with lab_connection(self.path) as c:
            return c.execute('SELECT COUNT(*) FROM simulated_sends').fetchone()[0]

    def spawn_crash(self,stage):
        ctx=mp.get_context('spawn')
        p=ctx.Process(target=crash_job,args=(self.path,stage))
        p.start();p.join(30)
        if p.is_alive():
            p.terminate();p.join()
            self.fail('Crash child hung')
        self.assertEqual(p.exitcode,71)
        self.ledger=safety.SafetyLedger(self.path)

    def race(self,jobs):
        ctx=mp.get_context('spawn'); start=ctx.Event(); output=ctx.Queue()
        children=[ctx.Process(target=process_job,args=(self.path,job,identity,start,output)) for job,identity in jobs]
        for child in children: child.start()
        start.set()
        answers=[output.get(timeout=30) for _ in children]
        for child in children:
            child.join(30)
            if child.is_alive():
                child.terminate();child.join();self.fail('Concurrent child hung')
            self.assertEqual(child.exitcode,0)
        output.close();output.join_thread()
        self.assertFalse(any(a.startswith('ERROR') for a in answers),answers)
        return answers

    def test_A_normal_buy_and_audit(self):
        row=self.prep();exchange=FakeExchange(result(row))
        done=self.ledger.dispatch(row['id'],exchange,exchange_free='100')
        self.assertEqual(done['state'],'FILLED')
        self.assertEqual(done['reservation']['held'],0)
        self.assertEqual(done['reservation']['committed'],10010000)
        self.assertEqual(exchange.submits,1)
        events=self.ledger.audit()['events']
        self.assertEqual([e['kind'] for e in events],['POOL_INITIALIZED','PREPARED','DISPATCH_CLAIMED','OBSERVATION'])
        self.assert_safe()

    def test_B_timeout_executed_then_reconcile(self):
        row=self.prep();exchange=FakeExchange(result(row),timeout=True)
        self.assertEqual(self.ledger.dispatch(row['id'],exchange,exchange_free='100')['state'],'UNKNOWN')
        self.assertEqual(self.ledger.dispatch(row['id'],exchange,exchange_free='100')['state'],'UNKNOWN')
        self.assertEqual(exchange.submits,1)
        self.assertEqual(self.ledger.reconcile(row['id'],exchange)['state'],'FILLED')
        self.assert_safe()

    def test_C_timeout_not_executed_stays_blocked(self):
        row=self.prep();exchange=FakeExchange(timeout=True,execute=False)
        before=row['reservation']['held']
        self.ledger.dispatch(row['id'],exchange,exchange_free='100')
        for _ in range(3): self.ledger.reconcile(row['id'],exchange)
        state=self.ledger.snapshot(row['id'])
        self.assertEqual(state['state'],'UNKNOWN')
        self.assertEqual(state['reservation']['held'],before)
        self.assertEqual(exchange.submits,1)
        with self.assertRaises(safety.Blocked): self.prep('other')
        self.assert_safe()

    def test_D_timeout_late_response(self):
        row=self.prep();exchange=FakeExchange(result(row),timeout=True)
        self.ledger.dispatch(row['id'],exchange,exchange_free='100')
        self.ledger.record(row['id'],exchange.executed)
        self.ledger.unknown(row['id'],'late timeout from competing observer')
        self.assertEqual(self.ledger.snapshot(row['id'])['state'],'FILLED')
        self.assertEqual(exchange.submits,1)
        self.assert_safe()

    def test_E_same_intent_concurrent_processes(self):
        answers=self.race([('reserve','same')]*4)
        self.assertEqual(answers,['OK']*4)
        self.assertEqual(len([e for e in self.ledger.audit()['events'] if e['kind']=='PREPARED']),1)
        self.simulator_table()
        self.race([('dispatch','same')]*4)
        self.assertEqual(self.send_count(),1)
        self.assertEqual(self.ledger.snapshot('same')['attempts'],1)
        self.assert_safe()

    def test_F_two_workers_cannot_reserve_same_capital(self):
        self.ledger.prepare(request('occupied',quantity='.02'),exchange_free='100')
        answers=self.race([('reserve','worker-'+str(i)) for i in range(4)])
        self.assertEqual(answers.count('OK'),1)
        self.assertEqual(sum(a.startswith('BLOCKED:MANAGED_CAPITAL') for a in answers),3)
        self.assert_safe()

    def test_G_crash_after_prepare_before_claim_is_sendable_once(self):
        self.spawn_crash('after_prepare')
        self.assertEqual(self.ledger.snapshot('crash')['state'],'PREPARED')
        self.simulator_table()
        self.ledger.dispatch('crash',DurableExchange(self.path),exchange_free='100')
        self.ledger.dispatch('crash',DurableExchange(self.path),exchange_free='100')
        self.assertEqual(self.send_count(),1)
        self.assert_safe()

    def test_H_crash_after_claim_before_send_never_resubmits(self):
        self.prep('crash');self.simulator_table()
        self.spawn_crash('after_claim_before_send')
        self.assertEqual(self.send_count(),0)
        self.assertEqual(self.ledger.snapshot('crash')['state'],'SUBMITTING')
        self.ledger.dispatch('crash',DurableExchange(self.path),exchange_free='100')
        self.assertEqual(self.ledger.reconcile('crash',DurableExchange(self.path))['state'],'UNKNOWN')
        self.assertEqual(self.send_count(),0)
        self.assert_safe()

    def test_I_crash_exchange_executed_before_response(self):
        self.prep('crash');self.simulator_table()
        self.spawn_crash('exchange_executed')
        self.assertEqual(self.send_count(),1)
        self.assertEqual(self.ledger.snapshot('crash')['state'],'SUBMITTING')
        self.ledger.recover_pending(DurableExchange(self.path))
        self.assertEqual(self.ledger.snapshot('crash')['state'],'FILLED')
        self.ledger.dispatch('crash',DurableExchange(self.path),exchange_free='100')
        self.assertEqual(self.send_count(),1)
        self.assert_safe()

    def test_I2_crash_response_received_before_result_commit(self):
        for stage in ('after_send_before_record','before_result_commit'):
            with self.subTest(stage=stage):
                with tempfile.TemporaryDirectory(prefix='crypto-order-safety-') as directory:
                    old_ledger,old_path=self.ledger,self.path
                    try:
                        self.ledger=safety.SafetyLedger.initialize(directory,'37',cash_floor='4')
                        self.path=str(self.ledger.path)
                        self.prep('crash');self.simulator_table()
                        self.spawn_crash(stage)
                        self.assertEqual(self.ledger.snapshot('crash')['state'],'SUBMITTING')
                        self.ledger.recover_pending(DurableExchange(self.path))
                        self.assertEqual(self.ledger.snapshot('crash')['state'],'FILLED')
                        self.assertEqual(self.send_count(),1)
                        self.assert_safe()
                    finally:
                        self.ledger,self.path=old_ledger,old_path

    def test_J_reprocess_after_restart(self):
        row=self.prep();exchange=FakeExchange(result(row))
        self.ledger.dispatch(row['id'],exchange,exchange_free='100')
        restarted=safety.SafetyLedger(self.path)
        restarted.prepare(request(),exchange_free='0')
        restarted.dispatch(row['id'],exchange,exchange_free='0')
        self.assertEqual(exchange.submits,1)
        self.assert_safe()

    def test_K_duplicate_observation_and_fills(self):
        row=self.prep();obs=result(row)
        obs=replace(obs,fills=obs.fills+obs.fills)
        exchange=FakeExchange(obs)
        first=self.ledger.dispatch(row['id'],exchange,exchange_free='100')
        events=len(self.ledger.audit()['events'])
        again=self.ledger.record(row['id'],obs)
        self.assertEqual(first,again)
        self.assertEqual(len(self.ledger.audit()['events']),events)
        with lab_connection(self.path) as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM fills').fetchone()[0],1)
        self.assert_safe()

    def test_L_partial_then_terminal_retains_committed_exposure(self):
        row=self.prep();partial=result(row,status='PARTIALLY_FILLED',qty='.004',quote='4',commission='.004')
        state=self.ledger.dispatch(row['id'],FakeExchange(partial),exchange_free='100')
        self.assertEqual(state['state'],'PARTIAL')
        self.assertEqual(state['reservation']['held']+state['reservation']['committed'],row['reservation']['budget'])
        terminal=replace(partial,status='CANCELED')
        done=self.ledger.record(row['id'],terminal)
        self.assertEqual(done['reservation']['committed'],4004000)
        self.assertEqual(done['reservation']['held'],0)
        self.assert_safe()

    def test_L2_partial_then_full_cumulative_fills(self):
        row=self.prep();partial=result(row,status='PARTIALLY_FILLED',qty='.004',quote='4',commission='.004')
        self.ledger.dispatch(row['id'],FakeExchange(partial),exchange_free='100')
        full=replace(partial,status='FILLED',executed_quantity='.01',cumulative_quote='10',
                     fills=partial.fills+(safety.Fill('fill-2','.006','6','.006','USDT'),))
        done=self.ledger.record(row['id'],full)
        self.assertEqual(done['reservation']['committed'],10010000)
        self.assert_safe()

    def test_M_base_commission_reduces_inventory_not_quote_twice(self):
        row=self.prep();obs=result(row,commission='.00001',asset='BNB')
        done=self.ledger.dispatch(row['id'],FakeExchange(obs),exchange_free='100')
        self.assertEqual(done['net_quantity'],'0.00999')
        self.assertEqual(done['reservation']['committed'],10000000)
        self.assertEqual(json.loads(done['fees']),{'BNB':'0.00001'})
        self.assert_safe()

    def test_N_failed_persistence_rolls_back_result_not_claim(self):
        row=self.prep();exchange=FakeExchange(result(row))
        def fail(stage):
            if stage=='before_result_commit': raise sqlite3.OperationalError('synthetic disk full')
        with self.assertRaises(sqlite3.OperationalError):
            self.ledger.dispatch(row['id'],exchange,exchange_free='100',fault=fail)
        self.assertEqual(self.ledger.snapshot(row['id'])['state'],'SUBMITTING')
        self.assertEqual(self.ledger.snapshot(row['id'])['reservation']['committed'],0)
        self.ledger.reconcile(row['id'],exchange)
        self.assertEqual(self.ledger.snapshot(row['id'])['state'],'FILLED')
        self.assertEqual(exchange.submits,1)
        self.assert_safe()

    def test_N2_prepare_transaction_no_orphan(self):
        def fail(stage):
            if stage=='after_intent_insert': raise sqlite3.OperationalError('synthetic write failure')
        with self.assertRaises(sqlite3.OperationalError):
            self.ledger.prepare(request(),exchange_free='100',fault=fail)
        with self.assertRaises(safety.Blocked): self.ledger.snapshot('intent-1')
        self.assertEqual(self.ledger.audit()['held'],0)
        self.prep();self.assert_safe()

    def test_N3_claim_transaction_failure_prevents_send(self):
        row=self.prep()
        def fail(stage): raise sqlite3.OperationalError('claim failed')
        with self.assertRaises(sqlite3.OperationalError): self.ledger.claim(row['id'],exchange_free='100',fault=fail)
        self.assertEqual(self.ledger.snapshot(row['id'])['state'],'PREPARED')
        self.assertEqual(self.ledger.snapshot(row['id'])['attempts'],0)
        self.assert_safe()

    def test_O_inconclusive_reconciliation(self):
        row=self.prep();exchange=FakeExchange(timeout=True,execute=False)
        self.ledger.dispatch(row['id'],exchange,exchange_free='100')
        class FailedLookup(FakeExchange):
            def lookup(self,*args): raise TimeoutError()
        state=self.ledger.reconcile(row['id'],FailedLookup())
        self.assertEqual(state['state'],'UNKNOWN')
        self.assert_safe()

    def test_P_cannot_release_unknown(self):
        row=self.prep();exchange=FakeExchange(timeout=True,execute=False)
        self.ledger.dispatch(row['id'],exchange,exchange_free='100')
        with self.assertRaises(safety.Blocked): self.ledger.abort_prepared(row['id'])
        self.assertEqual(self.ledger.snapshot(row['id'])['reservation']['held'],row['reservation']['budget'])
        self.assert_safe()

    def test_Q_over_budget_rejected_atomically(self):
        with self.assertRaisesRegex(safety.Blocked,'MANAGED_CAPITAL_EXCEEDED'):
            self.ledger.prepare(request(quantity='.04'),exchange_free='1000')
        self.assertEqual(self.ledger.audit()['held'],0)
        self.assert_safe()

    def test_R_exchange_balance_is_additional_constraint(self):
        with self.assertRaisesRegex(safety.Blocked,'EXCHANGE_FREE_CONSTRAINT'):
            self.ledger.prepare(request(),exchange_free='5')
        row=self.prep()
        exchange=FakeExchange(result(row))
        with self.assertRaisesRegex(safety.Blocked,'EXCHANGE_FREE_CONSTRAINT'):
            self.ledger.dispatch(row['id'],exchange,exchange_free='5')
        self.assertEqual(exchange.submits,0)
        self.assertEqual(self.ledger.snapshot(row['id'])['state'],'PREPARED')
        self.assert_safe()

    def test_S_multiple_pending_recovery_without_resubmission(self):
        rows=[self.prep('multi-'+str(i)) for i in range(3)]
        class MultiExchange(FakeExchange):
            def lookup(self,symbol,client):
                return next(result(row,order_id='o'+row['id'],fill_id='f'+row['id']) for row in rows if row['client_id']==client)
        exchange=MultiExchange()
        for row in rows:
            self.ledger.claim(row['id'],exchange_free='100')
            self.ledger.record(row['id'],result(row,status='NEW',qty='0',quote='0',order_id='o'+row['id']))
        recovered=safety.SafetyLedger(self.path).recover_pending(exchange)
        self.assertEqual([r['state'] for r in recovered],['FILLED']*3)
        self.assertEqual(exchange.submits,0)
        self.assert_safe()

    def test_T_real_multiprocess_simulator_reuses_client_id_unsafely(self):
        self.simulator_table();row=self.prep()
        exchange=DurableExchange(self.path)
        exchange.submit_buy('BNB/USDT','.01',row['client_id'])
        exchange.submit_buy('BNB/USDT','.01',row['client_id'])
        self.assertEqual(self.send_count(),2)  # Simulator is intentionally unsafe.
        # Ledger race protection is tested by E: same simulator, only ONE call.

    def test_U_identity_collision_decision_and_payload(self):
        self.prep()
        with self.assertRaisesRegex(safety.Blocked,'INTENT_PAYLOAD_CONFLICT'):
            self.prep(quantity='.02')
        with self.assertRaisesRegex(safety.Blocked,'DECISION_ALREADY_HAS_INTENT'):
            self.prep('other',decision_key='decision:intent-1')
        self.assert_safe()

    def test_V_rejected_order_zero_execution_releases_only_hold(self):
        row=self.prep();obs=result(row,status='REJECTED',qty='0',quote='0')
        done=self.ledger.dispatch(row['id'],FakeExchange(obs),exchange_free='100')
        self.assertEqual(done['state'],'REJECTED')
        self.assertEqual(done['reservation']['held'],0)
        self.assertEqual(done['reservation']['committed'],0)
        self.assert_safe()

    def test_W_malformed_or_wrong_identity_freezes(self):
        for changes in (dict(client_id='WRONG'),dict(side='SELL'),dict(executed_quantity='.02'),dict(cumulative_quote='NaN')):
            with self.subTest(changes=changes):
                with tempfile.TemporaryDirectory(prefix='crypto-order-safety-') as directory:
                    ledger=safety.SafetyLedger.initialize(directory,'37')
                    ledger.prepare(request(),exchange_free='100')
                    row=ledger.snapshot('intent-1')
                    with self.assertRaises(safety.Blocked):
                        ledger.dispatch(row['id'],FakeExchange(replace(result(row),**changes)),exchange_free='100')
                    self.assertEqual(ledger.snapshot(row['id'])['state'],'REVIEW')
                    self.assertEqual(ledger.audit()['frozen'],1)
                    self.assertTrue(ledger.check_invariants())

    def test_X_missing_or_third_asset_fee_retains_budget(self):
        for fee,asset in ((None,None),('.001','OTHER')):
            with self.subTest(asset=asset):
                with tempfile.TemporaryDirectory(prefix='crypto-order-safety-') as directory:
                    ledger=safety.SafetyLedger.initialize(directory,'37')
                    ledger.prepare(request(),exchange_free='100');row=ledger.snapshot('intent-1')
                    state=ledger.dispatch(row['id'],FakeExchange(result(row,commission=fee,asset=asset)),exchange_free='100')
                    self.assertEqual(state['state'],'REVIEW')
                    r=state['reservation']
                    self.assertEqual(r['held']+r['committed'],r['budget'])
                    self.assertEqual(ledger.audit()['frozen'],1)
                    self.assertTrue(ledger.check_invariants())

    def test_Y_actual_market_overrun_is_recorded_not_hidden(self):
        row=self.prep();state=self.ledger.dispatch(row['id'],FakeExchange(result(row,quote='40',commission='.04')),exchange_free='100')
        self.assertEqual(state['state'],'REVIEW')
        self.assertEqual(state['reservation']['committed'],40040000)
        self.assertEqual(self.ledger.audit()['frozen'],1)
        with self.assertRaisesRegex(safety.Blocked,'ACTUAL_EXPOSURE_EXCEEDS_POOL'): self.ledger.check_invariants()
        with self.assertRaises(safety.Blocked): self.prep('other')

    def test_incomplete_evidence_cannot_auto_clear_review(self):
        row=self.prep();obs=replace(result(row),fills_complete=False)
        state=self.ledger.dispatch(row['id'],FakeExchange(obs),exchange_free='100')
        self.assertEqual(state['state'],'REVIEW')
        with self.assertRaisesRegex(safety.Blocked,'MANUAL_REVIEW_REQUIRED'):
            self.ledger.record(row['id'],replace(obs,fills_complete=True))
        self.assertEqual(self.ledger.audit()['frozen'],1)
        self.assertEqual(self.ledger.snapshot(row['id'])['reservation']['held']+
                         self.ledger.snapshot(row['id'])['reservation']['committed'],row['reservation']['budget'])
        self.assert_safe()

    def test_regressing_partial_evidence_preserves_reserve_and_freezes(self):
        row=self.prep();obs=result(row,status='PARTIALLY_FILLED',qty='.004',quote='4',commission='.004')
        self.ledger.dispatch(row['id'],FakeExchange(obs),exchange_free='100')
        with self.assertRaises(safety.Blocked):
            self.ledger.record(row['id'],result(row,status='NEW',qty='0',quote='0'))
        self.assertEqual(self.ledger.snapshot(row['id'])['state'],'REVIEW')
        self.assert_safe()

    def test_partial_invariant_detects_illegal_release(self):
        row=self.prep();obs=result(row,status='PARTIALLY_FILLED',qty='.004',quote='4',commission='.004')
        self.ledger.dispatch(row['id'],FakeExchange(obs),exchange_free='100')
        with lab_connection(self.path) as c:
            c.execute('UPDATE reservations SET held=0 WHERE intent_id=?',(row['id'],))
        with self.assertRaisesRegex(safety.Blocked,'UNCERTAIN_BUDGET_RELEASED'):
            self.ledger.check_invariants()

    def test_exact_limit_never_rounds_balance_up(self):
        with tempfile.TemporaryDirectory(prefix='crypto-order-safety-') as directory:
            ledger=safety.SafetyLedger.initialize(directory,'10.1201009')
            self.assertEqual(ledger.audit()['capital'],10120100)
            with self.assertRaisesRegex(safety.Blocked,'EXCHANGE_FREE_CONSTRAINT'):
                ledger.prepare(request(),exchange_free='10.1200999')
            row=ledger.prepare(request(),exchange_free='10.1201009')
            self.assertEqual(ledger.snapshot(row['id'])['reservation']['budget'],10120100)
            self.assertTrue(ledger.check_invariants())

    def test_Z_aborted_before_claim_is_safe_and_permanent(self):
        row=self.prep();self.ledger.abort_prepared(row['id']);self.ledger.abort_prepared(row['id'])
        self.assertEqual(self.ledger.snapshot(row['id'])['state'],'ABORTED')
        self.assertIsNone(self.ledger.claim(row['id'],exchange_free='100'))
        self.assert_safe()

    def test_conflicting_late_terminal_does_not_reopen(self):
        row=self.prep();obs=result(row)
        self.ledger.dispatch(row['id'],FakeExchange(obs),exchange_free='100')
        with self.assertRaises(safety.Blocked): self.ledger.record(row['id'],replace(obs,status='CANCELED'))
        self.assertEqual(self.ledger.snapshot(row['id'])['state'],'REVIEW')
        self.assertEqual(self.ledger.audit()['frozen'],1)
        self.assert_safe()

    def test_fill_reuse_other_intent_freezes(self):
        a=self.prep('a');b=self.prep('b')
        self.ledger.dispatch('a',FakeExchange(result(a,order_id='a')),exchange_free='100')
        with self.assertRaises(safety.Blocked):
            self.ledger.dispatch('b',FakeExchange(result(b,order_id='b')),exchange_free='100')
        self.assertEqual(self.ledger.snapshot('b')['state'],'REVIEW')
        self.assert_safe()

    def test_crash_mid_prepare_rolls_back_entire_transaction(self):
        self.spawn_crash('before_prepare_commit')
        with self.assertRaises(safety.Blocked): self.ledger.snapshot('crash-prepare')
        self.assertEqual(self.ledger.audit()['held'],0)
        self.assert_safe()

    def test_rounding_money_and_filters(self):
        self.assertEqual(safety.units('1.0000001'),1000001)
        self.assertEqual(safety.units('1.0000009',up=False),1000000)
        row=self.prep(quantity='.01099999')
        self.assertEqual(json.loads(row['payload'])['quantity'],'0.010')
        self.assertLessEqual(len(row['client_id']),36)
        self.assertRegex(row['client_id'],r'^[a-zA-Z0-9_-]+$')
        for value in ('NaN','Infinity','-1',1.0,True):
            with self.assertRaises(safety.Blocked): safety.units(value)
        for changes in (dict(quantity='.0009'),dict(quantity='.004'),dict(step='0'),dict(max_quote_fee='1')):
            with self.assertRaises(safety.Blocked): request('invalid',**changes).prepared()
        self.assert_safe()

    def test_storage_isolation_and_reinitialization_rejected(self):
        with self.assertRaises(safety.Blocked): safety.SafetyLedger(ROOT/'production.sqlite3')
        with self.assertRaises(FileExistsError): safety.SafetyLedger.initialize(self.directory.name,'100')
        self.assertFalse(any(n in sys.modules for n in ('config.settings','ccxt','database.models','execution')))

    def test_safety_guard_rejects_network_and_secret_files(self):
        import socket
        with self.assertRaises(PermissionError): socket.getaddrinfo('api.binance.com',443)
        with self.assertRaises(PermissionError): (ROOT/'.env').read_text()


if __name__=='__main__':
    mp.freeze_support()
    unittest.main(verbosity=2)