"""Integration tests against ONLY the disposable lab server on port 13317.
Run scripts/legacy_close_lab.ps1 first. No .env or production DSN is read.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from pathlib import Path
import json
import uuid

import pytest
from sqlalchemy import create_engine, text, select
from sqlalchemy.exc import OperationalError

from execution.legacy_close import LegacyCloseRepository, Blocked, requests
from tests.test_legacy_close import build_setup, state, tick, trade, fill
# Re-run recovery/accounting scenarios with real InnoDB transactions.
from tests.test_legacy_close import (
    test_missing_bnb_provenance_blocks_without_touching_trade,
    test_submission_is_not_execution,
    test_confirmed_close_atomic_and_idempotent_preserves_originals,
    test_ambiguous_submission_and_restart_never_resubmits,
    test_partial_fill_cancel_and_dust_remain_owned,
    test_missing_conversion_updates_quantity_then_enriches_without_duplicate,
    test_preflight_blocks,
    test_profit_floor_blocks,
    test_cancel_before_send,
    test_different_intent_cannot_reuse_trade,
    test_worker_identity_required,
    test_authorization_text_without_verified_ledger_cannot_enable_sell,
    test_submission_claim_is_compare_and_set,
    test_fill_transaction_failure_recovers_committed_phase,
    test_worker_save_refreshes_legacy_quantity_and_removes_closed,
)

LAB = 'mysql+pymysql://root:offline-fixture-only@127.0.0.1:13317/'

@pytest.fixture
def setup():
    admin = create_engine(LAB, connect_args={'connect_timeout': 2, 'read_timeout': 10, 'write_timeout': 10})
    try:
        with admin.connect() as c:
            actual = Path(c.execute(text('SELECT @@datadir')).scalar_one()).resolve()
            expected = (Path(__file__).resolve().parents[1] / 'optimization/results/legacy_close_lab/mysql_clean').resolve()
            if actual != expected:
                pytest.fail('Refusing writes: server datadir is not the disposable lab')
    except OperationalError:
        admin.dispose()
        pytest.skip('Segregated MySQL lab unavailable; run scripts/legacy_close_lab.ps1')
    name = 'legacy_close_test_' + uuid.uuid4().hex
    with admin.begin() as c:
        c.execute(text(f'CREATE DATABASE `{name}`'))
    engine = create_engine(LAB + name, pool_size=8, connect_args={'read_timeout': 10, 'write_timeout': 10})
    try:
        def migrate(engine):
            sql = (Path(__file__).resolve().parents[1] / 'database/migrations/20261019_legacy_close.sql').read_text()
            sql = '\n'.join(line for line in sql.splitlines() if not line.startswith('--'))
            with engine.begin() as c:
                for statement in sql.split(';'):
                    if statement.strip():
                        c.execute(text(statement))
        yield from build_setup(engine, LegacyCloseRepository, migrate)
    finally:
        engine.dispose()
        with admin.begin() as c:
            c.execute(text(f'DROP DATABASE `{name}`'))
        admin.dispose()


def test_advisory_lock_excludes_second_connection_and_releases(setup):
    repo = setup[0]
    with repo.worker_lock() as first:
        assert first
        with repo.worker_lock() as second:
            assert not second
    with repo.worker_lock() as recovered:
        assert recovered


def test_row_lock_prevents_concurrent_update(setup):
    repo, _, _, _, req = setup
    repo.enqueue(req)
    with repo.engine.begin() as holder:
        holder.execute(select(requests).where(requests.c.trade_id == req.trade_id).with_for_update()).one()
        def contender():
            with repo.engine.connect() as c:
                c.execute(text('SET SESSION innodb_lock_wait_timeout=1'))
                c.commit()
                with c.begin():
                    c.execute(requests.update().where(requests.c.trade_id == req.trade_id).values(state='{}'))
        with ThreadPoolExecutor(max_workers=1) as pool:
            with pytest.raises(OperationalError) as error:
                pool.submit(contender).result(timeout=5)
        assert error.value.orig.args[0] == 1205
    assert state(repo)['phase'] == 'REQUESTED'


def test_simultaneous_submission_claim_has_exactly_one_winner(setup):
    repo, _, _, _, req = setup
    repo.enqueue(req)
    barrier = Barrier(2)
    def claim():
        barrier.wait(timeout=5)
        return repo.claim_submission(req.trade_id, {'phase':'PREPARED','cancel':False})
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(claim) for _ in range(2)]
        assert sorted(j.result(timeout=10) for j in jobs) == [False, True]
    assert state(repo)['phase'] == 'SUBMITTING'


def test_simultaneous_identical_enqueue_is_idempotent(setup):
    repo, _, _, _, req = setup
    barrier = Barrier(2)
    def enqueue():
        barrier.wait(timeout=5)
        repo.enqueue(req)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(enqueue) for _ in range(2)]
        for job in jobs:
            job.result(timeout=10)
    assert len(repo.list_requests()) == 1


def test_two_workers_while_submit_is_in_flight_send_once(setup, monkeypatch):
    repo, gateway, _, _, req = setup
    repo.enqueue(req)
    entered, release = Event(), Event()
    original = gateway.submit_limit
    def pending(*args):
        original(*args)
        entered.set()
        assert release.wait(timeout=10)
    monkeypatch.setattr(gateway, 'submit_limit', pending)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(tick, setup)
        try:
            assert entered.wait(timeout=5)
            pool.submit(tick, setup).result(timeout=5)
            assert gateway.submits == 1
        finally:
            release.set()
        first.result(timeout=5)
    assert gateway.submits == 1


def test_database_conflict_blocks_fill_rewrite(setup):
    repo, gateway, _, _, req = setup
    repo.enqueue(req)
    tick(setup)
    with repo.engine.begin() as c:
        c.execute(text('UPDATE trades SET quantity=.003 WHERE id=3080'))
    gateway.confirmed = [fill()]
    gateway.status = 'FILLED'
    tick(setup)
    assert state(repo)['error'] == 'PERSISTENCE_QUANTITY_CHANGED_OUTSIDE_COORDINATOR'
    assert trade(repo)['quantity'] == pytest.approx(.003)
    assert gateway.submits == 1


# Additional failure injections use the same real transaction fixture.
from tests.test_legacy_close import (
    test_actual_fee_anomaly_preserves_execution_and_quarantines,
    test_order_not_found_after_ambiguous_send_does_not_unclaim,
    test_stale_dust_copy_cannot_override_mysql_when_saving_json,
    test_json_write_failure_after_db_commit_recovers_without_resend,
)


def test_loss_of_advisory_connection_does_not_allow_second_submission(setup):
    repo, _, _, _, req = setup
    repo.enqueue(req)
    # Simulate MySQL disconnect releasing the connection-scoped advisory lock.
    c = repo.engine.connect()
    connection_id = c.execute(text('SELECT CONNECTION_ID()')).scalar_one()
    assert c.execute(text("SELECT GET_LOCK('crypto:legacy-close',0)")).scalar_one() == 1
    assert repo.claim_submission(req.trade_id, {'phase':'PREPARED','cancel':False})
    with repo.engine.connect() as killer:
        killer.execute(text(f'KILL CONNECTION {int(connection_id)}'))
        killer.commit()
    c.invalidate(); c.close()
    with repo.worker_lock() as acquired:
        assert acquired
        assert not repo.claim_submission(req.trade_id, {'phase':'PREPARED','cancel':False})
    assert state(repo)['phase'] == 'SUBMITTING'


def test_precision_migration_is_required_and_repeatable(setup):
    repo = setup[0]
    with repo.engine.begin() as c:
        c.execute(text('ALTER TABLE trades MODIFY COLUMN quantity FLOAT NOT NULL'))
    with pytest.raises(Blocked,match='LEGACY_ACCOUNTING_PRECISION_MIGRATION_REQUIRED'):
        with repo.worker_lock():
            pass
    sql = (Path(__file__).resolve().parents[1] / 'database/migrations/20261019_legacy_close.sql').read_text()
    sql = '\n'.join(line for line in sql.splitlines() if not line.startswith('--'))
    with repo.engine.begin() as c:
        for statement in sql.split(';'):
            if statement.strip():
                c.execute(text(statement))
    with repo.worker_lock() as acquired:
        assert acquired


def test_simultaneous_conflicting_requests_cannot_replace_winner(setup):
    from dataclasses import replace
    repo, _, _, _, req = setup
    barrier = Barrier(2)
    def enqueue(request):
        barrier.wait(timeout=5)
        try:
            repo.enqueue(request)
            return 'accepted'
        except Blocked as exc:
            return str(exc)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(enqueue,req),pool.submit(enqueue,replace(req,request_id='different-request'))]
        outcomes = [job.result(timeout=10) for job in jobs]
    assert sorted(outcomes) == ['TRADE_ALREADY_HAS_AN_INTENT','accepted']
    assert len(repo.list_requests()) == 1


def test_recovery_with_fresh_engine_repository_and_service_memory(setup):
    from types import SimpleNamespace
    from execution.legacy_close import LegacyCloseCoordinator
    repo,gateway,_,service,req = setup
    repo.enqueue(req); gateway.fail_submit=True
    tick(setup)
    assert state(repo)['phase'] == 'SUBMITTING'
    fresh_engine = create_engine(repo.engine.url)
    try:
        fresh_repo = LegacyCloseRepository(fresh_engine)
        fresh = LegacyCloseCoordinator(fresh_repo,lambda _:gateway)
        recovered = SimpleNamespace(_legacy_close_coordinator=fresh,
            _preserved_positions={3080:SimpleNamespace(quantity=999)},
            _db_load_all_open_trade_states=service._db_load_all_open_trade_states)
        gateway.confirmed=[fill()];gateway.status='FILLED'
        fresh.tick(recovered,object(),set())
        assert trade(fresh_repo)['status'] == 'CLOSED'
        assert 3080 not in recovered._preserved_positions
        assert gateway.submits == 1
    finally:
        fresh_engine.dispose()


def test_large_exchange_evidence_is_not_truncated(setup):
    from execution.legacy_close import events
    repo = setup[0]
    evidence = {'fills': 'x' * 70000}
    with repo.engine.begin() as c:
        repo.audit(c,3080,evidence)
    with repo.engine.connect() as c:
        assert json.loads(c.execute(select(events.c.payload)).scalar_one()) == evidence
