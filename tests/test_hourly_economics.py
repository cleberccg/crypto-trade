import unittest
import tempfile
import json
import gzip
from pathlib import Path
from datetime import datetime,timezone,timedelta
from research_platform.hourly_economics import evaluate,run_once

class EconomicsTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,13,23,tzinfo=timezone.utc)
        self.wallet={'symbol':'ETHUSDT','equity':20.,'trades':0,'realized_pnl':0.}
        self.state={'started_at':self.now.isoformat(),'updated_at':self.now.isoformat(),'wallets':{'x':self.wallet}}
        self.quote={'ETHUSDT':{'at':self.now.isoformat(),'bid':99.,'ask':100.,'bid_qty':10.,'ask_qty':10.}}
    def test_common_anchor_costs_and_no_live(self):
        report,anchors=evaluate(self.state,{},self.quote,{}, {},self.now)
        c=report['strategies'][0]['comparisons']; self.assertEqual(c['cash_quote'],20.)
        self.assertLess(c['buy_hold_estimated_quote'],20.); self.assertEqual(c['earn_estimated_quote'],20.)
        self.assertFalse(report['pilot']['execution_allowed']);self.assertIn('x',anchors)
    def test_stale_strategy_does_not_create_comparison(self):
        self.state['updated_at']=(self.now-timedelta(hours=2)).isoformat()
        report,anchors=evaluate(self.state,{},self.quote,{}, {},self.now)
        self.assertFalse(report['state_fresh']);self.assertIsNone(report['strategies'][0]['comparisons']);self.assertFalse(anchors)
    def test_regime_changes_and_no_fdusd_earn_assumption(self):
        self.wallet['symbol']='ETHFDUSD'; q={'ETHFDUSD':self.quote['ETHUSDT']}
        r={'regimes':{'ETHUSDT':{'status':'DESCRIPTIVE_ONLY','features':{'regime':'BAIXA'}}}}
        prev={'regimes':{'ETHUSDT':{'regime':'ALTA'}}}
        report,_=evaluate(self.state,r,q,{},prev,self.now)
        self.assertEqual(len(report['regime_changes']),1);self.assertIsNone(report['strategies'][0]['comparisons']['earn_estimated_quote'])
    def test_persisted_anchors_survive_restarts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/'discovery').mkdir(); (root/'microstructure-continuous').mkdir()
            self.state['last_file']='20261213T230000-x.jsonl.gz'
            (root/'discovery/state.json').write_text(json.dumps(self.state))
            row={'symbol':'ETHUSDT','received_at':self.now.isoformat(),'depth_age_ms':0,'bid':'99','ask':'100','bid_qty':'10','ask_qty':'10'}
            with gzip.open(root/'microstructure-continuous'/self.state['last_file'],'wt') as f:f.write(json.dumps(row)+'\n')
            first=run_once(root,self.now); later=run_once(root,self.now+timedelta(seconds=30))
            self.assertEqual(first['strategies'][0]['comparisons']['since'],later['strategies'][0]['comparisons']['since'])
            self.assertEqual(len(json.loads((root/'economic-summary/history.json').read_text(encoding='utf-8'))),2)

if __name__=='__main__':unittest.main()
