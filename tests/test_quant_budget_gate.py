"""Exercise the transactional quant admission gate without a live database."""
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
import threading
import pytest

from research_platform.autonomous_research import config
from research_platform.jobs import Jobs


class Result:
    def __init__(self, value): self.value = value
    def scalar(self): return self.value
    def mappings(self): return self
    def all(self): return self.value


class Connection:
    def __init__(self, attempts=0, used=0, active=0, daily=0, done=0):
        self.attempts, self.used, self.active, self.daily = attempts, used, active, daily
        self.done = done
        self.inserted = False
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def execute(self, query, *args):
        sql = str(query)
        if 'SELECT id,status,config' in sql: return Result([])
        if 'count(DISTINCT' in sql:
            if '= ANY(:plans)' in sql:
                self.required=args[0]['plans']
                return Result(self.done)
            return Result(3)
        if "config->>'automation_plan'=:plan" in sql and 'status IN' not in sql: return Result(self.attempts)
        if "interval '1 hour'" in sql: return Result(self.used)
        if "interval '24 hours'" in sql and "automation_program" not in sql:
            assert 'user_id=:id' in sql and args[0]['id']==1
            return Result(self.daily)
        if "status IN ('QUEUED','RUNNING','CANCEL_REQUESTED')" in sql: return Result(self.active)
        if 'INSERT INTO research.experiments' in sql: self.inserted = True
        return Result(0)


def attempt(connection, paused=False, cpu=20, memory=4*1024**3, symbol='BTCUSDT', strategy='shock_reversion', automatic=True):
    lake = SimpleNamespace(catalog={symbol+'|1d': {'sha256':'0'*64, 'quality_flags':[]}}, verify=lambda *args: True)
    jobs = Jobs.__new__(Jobs)
    jobs.engine = SimpleNamespace(begin=lambda: connection)
    jobs.lake, jobs.provenance, jobs.pool = lake, {}, None
    jobs.lock, jobs.events = threading.Lock(), {}
    cfg = {**config(symbol, strategy), 'automation_program':'quant_v1', 'automation_plan':symbol+'_'+strategy}
    instrument = [{'metadata':{'exchange_info':{'symbol':'BTCUSDT'}}, 'observed_at':datetime.now(timezone.utc)}]
    with patch('research_platform.jobs.rows', return_value=instrument), \
         patch('research_platform.jobs.SymbolFilters.from_binance_symbol', return_value=SimpleNamespace(quote_asset='USDT', status='TRADING')), \
         patch('research_platform.quant_laboratory.load_state', return_value={'paused':paused, 'cpu_percent':cpu, 'available_memory_bytes':memory}), \
         patch('research_platform.jobs.audit'):
        return jobs.submit({'id':1, 'role':'researcher'}, cfg, automatic=automatic)


@pytest.mark.parametrize(('kwargs','reason'), [({'attempts':1}, 'tentado'), ({'used':4}, 'janela'), ({'active':1}, 'serial')])
def test_transaction_rejects_prior_attempt_exhausted_window_or_active_job(kwargs, reason):
    connection = Connection(**kwargs)
    with pytest.raises(ValueError, match=reason): attempt(connection)
    assert not connection.inserted


def test_transaction_accepts_second_job_in_window_and_rejects_overload():
    connection = Connection(used=1)
    attempt(connection)
    assert connection.inserted
    connection = Connection()
    with pytest.raises(ValueError, match='Recursos'): attempt(connection, paused=True)
    assert not connection.inserted


@pytest.mark.parametrize(('cpu','memory'), [(60, 4*1024**3), (20, 3*1024**3-1)])
def test_transaction_uses_reduced_window(cpu, memory):
    connection = Connection(used=1)
    with pytest.raises(ValueError, match='janela'):
        attempt(connection, cpu=cpu, memory=memory)
    assert not connection.inserted


def test_transaction_preserves_daily_limit():
    connection = Connection(daily=20)
    with pytest.raises(ValueError, match='20 experimentos'):
        attempt(connection)
    assert not connection.inserted


@pytest.mark.parametrize(('symbol','strategy','required_count'), [
    ('SOLUSDT','weekly200',9), ('XRPUSDT','weekly200',10), ('LINKUSDT','weekly200',11),
    ('SOLUSDT','band200',12), ('XRPUSDT','band200',13), ('LINKUSDT','band200',14),
])
def test_new_plans_require_every_predecessor_under_transaction(symbol, strategy, required_count):
    from research_platform.quant_laboratory import ORIGINAL_NAMES, EXPANSION_NAMES, ADDITIONAL_NAMES
    conn=Connection(done=required_count-1)
    with pytest.raises(ValueError, match='anteriores'):
        attempt(conn, symbol=symbol, strategy=strategy)
    assert not conn.inserted
    assert conn.required==list(ORIGINAL_NAMES+EXPANSION_NAMES+ADDITIONAL_NAMES[:required_count-9])
    conn=Connection(done=required_count)
    attempt(conn, symbol=symbol, strategy=strategy)
    assert conn.inserted


@pytest.mark.parametrize('strategy', ['weekly200','band200'])
def test_new_strategies_not_available_manually(strategy):
    conn=Connection()
    with pytest.raises(ValueError, match='reservada'):
        attempt(conn, symbol='SOLUSDT', strategy=strategy, automatic=False)
    assert not conn.inserted
