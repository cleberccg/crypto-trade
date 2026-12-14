import unittest
from unittest.mock import patch
from research_platform.quant_laboratory import cycle, load_state, GIB, PLAN, EXPANSION, ADDITIONAL, ADDITIONAL_NAMES
from research_platform.autonomous_research import quant_poll_seconds
from types import SimpleNamespace
import pytest

class Result:
    def __init__(self,value):self.value=value
    def mappings(self):return self
    def scalars(self):return self
    def all(self):return self.value
    def scalar(self):return self.value
class Connection:
    def __init__(self,done,used,attempted,active,daily):self.done=done;self.used=used;self.attempted=attempted;self.active=active;self.daily=daily
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def execute(self,query,*args):
        sql=str(query)
        if 'research.users' in sql:return Result([{'id':1,'role':'researcher'}])
        if "interval '1 hour'" in sql:return Result(self.used)
        if "interval '24 hours'" in sql:
            assert 'user_id=:id' in sql and args[0]['id']==1
            return Result(self.daily)
        if 'SELECT count(*)' in sql:return Result(self.active)
        if "status='DONE'" in sql:return Result(self.done)
        return Result(self.attempted)
class Engine:
    def __init__(self,done=(),used=0,attempted=None,active=0,daily=0):self.done=done;self.used=used;self.attempted=done if attempted is None else attempted;self.active=active;self.daily=daily
    def connect(self):return Connection(self.done,self.used,self.attempted,self.active,self.daily)
class Lake:
    catalog={s+'|1d':{'quality_flags':[]} for s in ('ETHUSDT','BTCUSDT','BNBUSDT','SOLUSDT','XRPUSDT','LINKUSDT')}
class Jobs:
    def __init__(self):self.configs=[]
    def submit(self,user,cfg,automatic=False):self.configs.append(cfg);return 'synthetic'

class ContinuationTests(unittest.TestCase):
    @patch('research_platform.quant_laboratory.load_state',return_value={'paused':False,'cpu_percent':20,'available_memory_bytes':4*GIB})
    def test_first_lot_has_priority(self,_):
        jobs=Jobs();out=cycle(Engine(['ETHUSDT_shock_reversion']),Lake(),jobs,'.')
        self.assertEqual(out['plan'],'BTCUSDT_shock_reversion')
    @patch('research_platform.quant_laboratory.load_state',return_value={'paused':False,'cpu_percent':20,'available_memory_bytes':4*GIB})
    def test_continuation_only_after_previous_cases(self,_):
        jobs=Jobs();done=[s+'_shock_reversion' for s in ('ETHUSDT','BTCUSDT','BNBUSDT')]
        out=cycle(Engine(done),Lake(),jobs,'.');self.assertEqual(out['plan'],'SOLUSDT_sma200')
        out=cycle(Engine(done+['SOLUSDT_sma200']),Lake(),jobs,'.');self.assertEqual(out['plan'],'SOLUSDT_momentum90');self.assertEqual(jobs.configs[-1]['lookback'],90)
    @patch('research_platform.quant_laboratory.load_state',return_value={'paused':False,'cpu_percent':20,'available_memory_bytes':4*GIB})
    def test_budget_stops_all_selection(self,_):
        jobs=Jobs();self.assertEqual(cycle(Engine(used=4),Lake(),jobs,'.')['state'],'WAITING_BUDGET');self.assertFalse(jobs.configs)
    @patch('research_platform.quant_laboratory.load_state',return_value={'paused':False,'cpu_percent':20,'available_memory_bytes':4*GIB})
    def test_failed_plan_is_not_retried_and_does_not_unlock_continuation(self,_):
        done=['ETHUSDT_shock_reversion','BTCUSDT_shock_reversion']
        jobs=Jobs();out=cycle(Engine(done,attempted=done+['BNBUSDT_shock_reversion']),Lake(),jobs,'.')
        self.assertEqual(out['state'],'WAITING');self.assertFalse(jobs.configs)
    @patch('research_platform.quant_laboratory.load_state',return_value={'paused':False,'cpu_percent':20,'available_memory_bytes':4*GIB})
    def test_active_job_blocks_and_window_allows_more_than_one(self,_):
        jobs=Jobs();self.assertEqual(cycle(Engine(used=1,active=1),Lake(),jobs,'.')['state'],'WAITING_QUEUE')
        self.assertEqual(cycle(Engine(used=1),Lake(),jobs,'.')['plan'],'ETHUSDT_shock_reversion')
    @patch('research_platform.quant_laboratory.load_state',return_value={'paused':True})
    def test_overload_blocks_submission(self,_):
        jobs=Jobs();self.assertEqual(cycle(Engine(),Lake(),jobs,'.')['state'],'PAUSED_OVERLOAD');self.assertFalse(jobs.configs)

if __name__=='__main__':unittest.main()


@pytest.mark.parametrize(('cpu','memory','disk','paused','limit'), [
    (59.9, 3*GIB, 2*GIB, False, 4),
    (60, 3*GIB, 2*GIB, False, 1),
    (59, 3*GIB-1, 2*GIB, False, 1),
    (79.9, 1.5*GIB, 2*GIB, False, 1),
    (80, 4*GIB, 2*GIB, True, 1),
    (20, 1.5*GIB-1, 2*GIB, True, 1),
    (20, 4*GIB, 2*GIB-1, True, 4),
])
def test_resource_boundaries(cpu, memory, disk, paused, limit):
    from research_platform.quant_laboratory import window_limit
    with patch('research_platform.quant_laboratory.psutil.cpu_percent', return_value=cpu), \
         patch('research_platform.quant_laboratory.psutil.virtual_memory', return_value=SimpleNamespace(available=memory)), \
         patch('research_platform.quant_laboratory.shutil.disk_usage', return_value=SimpleNamespace(free=disk)):
        resources=load_state('.')
    assert resources['paused'] is paused
    assert window_limit(resources)==limit


def test_complete_precedes_budget_and_pause_but_failed_is_not_complete():
    all_done=[s+'_shock_reversion' for s in PLAN]+[s+'_'+strategy for s,strategy in EXPANSION]+list(ADDITIONAL_NAMES)
    with patch('research_platform.quant_laboratory.load_state', return_value={'paused':True}):
        assert cycle(Engine(all_done,used=4,daily=20),Lake(),Jobs(),'.')['state']=='COMPLETE'
    with patch('research_platform.quant_laboratory.load_state', return_value={'paused':False,'cpu_percent':20,'available_memory_bytes':4*GIB}):
        assert cycle(Engine(all_done[:-1],attempted=all_done),Lake(),Jobs(),'.')['state']=='WAITING'
        assert cycle(Engine(daily=20),Lake(),Jobs(),'.')['state']=='WAITING_BUDGET'


def test_poll_intervals():
    for state in ('QUEUED','WAITING_QUEUE'):
        assert quant_poll_seconds({'state':state})==60
    for state in ('WAITING_BUDGET','PAUSED_OVERLOAD','WAITING','COMPLETE','BLOCKED_OWNER'):
        assert quant_poll_seconds({'state':state})==900


def test_reduced_window_in_cycle():
    resources={'paused':False,'cpu_percent':60,'available_memory_bytes':4*GIB}
    with patch('research_platform.quant_laboratory.load_state', return_value=resources):
        assert cycle(Engine(used=1),Lake(),Jobs(),'.')['state']=='WAITING_BUDGET'
        assert cycle(Engine(used=0),Lake(),Jobs(),'.')['state']=='QUEUED'


@pytest.mark.parametrize('index', range(6))
def test_additional_order_and_prerequisites(index):
    previous=[s+'_shock_reversion' for s in PLAN]+[s+'_'+strategy for s,strategy in EXPANSION]
    completed=previous+list(ADDITIONAL_NAMES[:index])
    resources={'paused':False,'cpu_percent':20,'available_memory_bytes':4*GIB}
    with patch('research_platform.quant_laboratory.load_state', return_value=resources):
        jobs=Jobs()
        assert cycle(Engine(completed),Lake(),jobs,'.')['plan']==ADDITIONAL_NAMES[index]
        assert jobs.configs[0]['lookback']==200
        jobs=Jobs()
        assert cycle(Engine(completed,attempted=completed+[ADDITIONAL_NAMES[index]]),Lake(),jobs,'.')['state']=='WAITING'
        assert not jobs.configs


def test_ninth_must_be_done_before_additional():
    previous=[s+'_shock_reversion' for s in PLAN]+[s+'_'+strategy for s,strategy in EXPANSION]
    with patch('research_platform.quant_laboratory.load_state', return_value={'paused':False,'cpu_percent':20,'available_memory_bytes':4*GIB}):
        jobs=Jobs()
        assert cycle(Engine(previous[:-1],attempted=previous),Lake(),jobs,'.')['state']=='WAITING'
        assert not jobs.configs
