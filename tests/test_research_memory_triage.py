import copy
import unittest
from datetime import datetime,timezone,timedelta
from research_platform.research_memory import equivalent,summarize,ENGINE_FILES
from research_platform.economic_triage import assess

def config():
    return {'strategy':'cash','symbol':'BTCUSDT','timeframe':'1d','start':'2020-01-01','end':'2020-12-31','capital':'20','lookback':200,'fee_bps':'10','spread_bps':'2','slippage_bps':'3','cost_multiplier':'1','latency_bars':1,'dataset_sha256':'a'*64,'current_filter_snapshot':{'status':'TRADING'},'code_provenance':{'source_sha256':{k:'b'*64 for k in ENGINE_FILES}}}

class MemoryAndTriageTests(unittest.TestCase):
    def test_exact_match_and_dataset_filter_or_engine_change(self):
        a=config(); b=copy.deepcopy(a); b['capital']='20.000'; self.assertTrue(equivalent(a,b))
        memory=summarize(a,[{'id':'one','status':'DONE','config':b}]); self.assertEqual(memory['matching_count'],1); self.assertFalse(memory['automatic_repeat_allowed']); self.assertTrue(memory['related_notes'])
        for field,value in [('dataset_sha256','c'*64),('current_filter_snapshot',{'status':'HALT'})]:
            b=copy.deepcopy(a); b[field]=value; self.assertFalse(equivalent(a,b))
        b=copy.deepcopy(a); b['code_provenance']['source_sha256'][ENGINE_FILES[0]]='d'*64; self.assertFalse(equivalent(a,b))

    def test_short_winning_run_never_becomes_live_candidate(self):
        now=datetime.now(timezone.utc); state={'started_at':(now-timedelta(days=2)).isoformat(),'updated_at':now.isoformat(),'wallets':{'x':{'trades':10,'realized_pnl':10,'max_drawdown':0}}}
        result=assess(state); self.assertEqual(result['items'][0]['status'],'INSUFFICIENT_DATA'); self.assertFalse(result['execution_allowed']); self.assertEqual(result['live_candidates'],0)

    def test_investigate_requires_days_with_actual_data(self):
        now=datetime.now(timezone.utc); state={'started_at':(now-timedelta(days=60)).isoformat(),'updated_at':now.isoformat(),'wallets':{'x':{'trades':150,'realized_pnl':1,'max_drawdown':0}},'triage_observed_days':['2026-01-01']}
        self.assertEqual(assess(state)['items'][0]['status'],'INSUFFICIENT_DATA')
        state['triage_observed_days']=[str(i) for i in range(30)]; self.assertEqual(assess(state)['items'][0]['status'],'INVESTIGATE_ONLY'); self.assertEqual(assess(state)['live_candidates'],0)

    def test_slow_frequency_profile_requires_long_observation(self):
        now=datetime.now(timezone.utc); state={'started_at':(now-timedelta(days=366)).isoformat(),'updated_at':now.isoformat(),'wallets':{'slow':{'trades':30,'realized_pnl':1,'max_drawdown':.1,'validation_profile':'daily_slow'}},'triage_observed_days':[str(i) for i in range(119)]}
        self.assertEqual(assess(state)['items'][0]['status'],'INSUFFICIENT_DATA')
        state['triage_observed_days'].append('119');self.assertEqual(assess(state)['items'][0]['status'],'INVESTIGATE_ONLY')
        self.assertFalse(assess(state)['execution_allowed'])

if __name__=='__main__': unittest.main()


def test_new_signal_source_part_of_equivalence():
    for strategy in ('weekly200','band200'):
        a=config();a['strategy']=strategy
        a['code_provenance']['source_sha256']['research_platform/quant_signals.py']='c'*64
        b=copy.deepcopy(a)
        assert equivalent(a,b)
        b['code_provenance']['source_sha256']['research_platform/quant_signals.py']='d'*64
        assert not equivalent(a,b)
