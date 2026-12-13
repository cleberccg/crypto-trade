import unittest
from research_platform.autonomous_research import PLAN,config,run_once

class Result:
    def __init__(self,users):self.users=users
    def mappings(self):return self
    def all(self):return self.users
class Connection:
    def __init__(self,users):self.users=users
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def execute(self,*args):return Result(self.users)
class Engine:
    def __init__(self,users):self.users=users
    def connect(self):return Connection(self.users)
class Jobs:
    def __init__(self):self.calls=[]
    def submit(self,user,case,automatic=False):self.calls.append((user,case,automatic));return 'synthetic-job'

class SchedulerTests(unittest.TestCase):
    def test_fixed_offline_budgets(self):
        self.assertEqual(len(PLAN),4)
        self.assertEqual({case[1] for case in PLAN},{'cash','buy_hold'})
        self.assertEqual(config('BTCUSDT','cash')['capital'],'20')
    def test_no_automatic_owner_selection_when_ambiguous(self):
        jobs=Jobs(); result=run_once(Engine([{'id':1},{'id':2}]),None,jobs)
        self.assertEqual(result['state'],'BLOCKED_OWNER');self.assertFalse(jobs.calls)
    def test_only_one_job_queued_in_pass(self):
        jobs=Jobs(); result=run_once(Engine([{'id':1,'role':'researcher'}]),None,jobs)
        self.assertEqual(result['state'],'QUEUED'); self.assertEqual(len(jobs.calls),1); self.assertTrue(jobs.calls[0][2])

if __name__=='__main__':unittest.main()
