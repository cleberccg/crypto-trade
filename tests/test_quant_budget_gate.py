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
    def __init__(self, attempts=0, used=0, active=0):
        self.attempts, self.used, self.active = attempts, used, active
        self.inserted = False
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def execute(self, query, *args):
        sql = str(query)
        if 'SELECT id,status,config' in sql: return Result([])
        if "config->>'automation_plan'=:plan" in sql and 'status IN' not in sql: return Result(self.attempts)
        if "interval '6 hours'" in sql: return Result(self.used)
        if "status IN ('QUEUED','RUNNING','CANCEL_REQUESTED')" in sql: return Result(self.active)
        if 'INSERT INTO research.experiments' in sql: self.inserted = True
        return Result(0)


def attempt(connection, paused=False):
    lake = SimpleNamespace(catalog={'BTCUSDT|1d': {'sha256':'0'*64, 'quality_flags':[]}}, verify=lambda *args: True)
    jobs = Jobs.__new__(Jobs)
    jobs.engine = SimpleNamespace(begin=lambda: connection)
    jobs.lake, jobs.provenance, jobs.pool = lake, {}, None
    jobs.lock, jobs.events = threading.Lock(), {}
    cfg = {**config('BTCUSDT', 'shock_reversion'), 'automation_program':'quant_v1', 'automation_plan':'BTCUSDT_shock_reversion'}
    instrument = [{'metadata':{'exchange_info':{'symbol':'BTCUSDT'}}, 'observed_at':datetime.now(timezone.utc)}]
    with patch('research_platform.jobs.rows', return_value=instrument), \
         patch('research_platform.jobs.SymbolFilters.from_binance_symbol', return_value=SimpleNamespace(quote_asset='USDT', status='TRADING')), \
         patch('research_platform.quant_laboratory.load_state', return_value={'paused':paused}), \
         patch('research_platform.jobs.audit'):
        return jobs.submit({'id':1, 'role':'researcher'}, cfg, automatic=True)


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
