import unittest
from unittest.mock import patch
from research_platform.quant_laboratory import cycle

class Result:
    def __init__(self,value):self.value=value
    def mappings(self):return self
    def scalars(self):return self
    def all(self):return self.value
    def scalar(self):return self.value
class Connection:
    def __init__(self,done,used):self.done=done;self.used=used
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def execute(self,query,*args):
        sql=str(query)
        if 'research.users' in sql:return Result([{'id':1,'role':'researcher'}])
        if '24 hours' in sql:return Result(self.used)
        if 'SELECT count(*)' in sql:return Result(0)
        return Result(self.done)
class Engine:
    def __init__(self,done=(),used=0):self.done=done;self.used=used
    def connect(self):return Connection(self.done,self.used)
class Lake:
    catalog={s+'|1d':{'quality_flags':[]} for s in ('ETHUSDT','BTCUSDT','BNBUSDT','SOLUSDT','XRPUSDT','LINKUSDT')}
class Jobs:
    def __init__(self):self.configs=[]
    def submit(self,user,cfg,automatic=False):self.configs.append(cfg);return 'synthetic'

class ContinuationTests(unittest.TestCase):
    @patch('research_platform.quant_laboratory.load_state',return_value={'paused':False})
    def test_first_lot_has_priority(self,_):
        jobs=Jobs();out=cycle(Engine(['ETHUSDT_shock_reversion']),Lake(),jobs,'.')
        self.assertEqual(out['plan'],'BTCUSDT_shock_reversion')
    @patch('research_platform.quant_laboratory.load_state',return_value={'paused':False})
    def test_continuation_only_after_previous_cases(self,_):
        jobs=Jobs();done=[s+'_shock_reversion' for s in ('ETHUSDT','BTCUSDT','BNBUSDT')]
        out=cycle(Engine(done),Lake(),jobs,'.');self.assertEqual(out['plan'],'SOLUSDT_sma200')
        out=cycle(Engine(done+['SOLUSDT_sma200']),Lake(),jobs,'.');self.assertEqual(out['plan'],'SOLUSDT_momentum90');self.assertEqual(jobs.configs[-1]['lookback'],90)
    @patch('research_platform.quant_laboratory.load_state',return_value={'paused':False})
    def test_budget_stops_all_selection(self,_):
        jobs=Jobs();self.assertEqual(cycle(Engine(used=1),Lake(),jobs,'.')['state'],'WAITING_BUDGET');self.assertFalse(jobs.configs)

if __name__=='__main__':unittest.main()
