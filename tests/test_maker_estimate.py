import unittest
from datetime import datetime,timezone
from research_platform.maker_estimate import observe

def row(t, ticks=None, feed='one', valid=True):
    return {'symbol':'BNBFDUSD','received_at':datetime.fromtimestamp(t,timezone.utc).isoformat(),'depth_age_ms':0,'bid':'100','ask':'101','bid_qty':'1','ask_qty':'1','trade_feed_id':feed,'trade_feed_complete':valid,'agg_trades':ticks or []}

class MakerTest(unittest.TestCase):
    def test_queue_must_be_consumed_before_estimated_fill(self):
        state={}; observe(state,row(0)); w=state['maker_estimates']['BNBFDUSD']; self.assertEqual(w['estimated_fills'],0)
        observe(state,row(1,[['100','1.0',True,1]])); self.assertIsNone(w['position'])
        observe(state,row(2,[['100','0.20',True,2]])); self.assertIsNotNone(w['position']); self.assertEqual(w['estimated_fills'],1)
        observe(state,row(3)); observe(state,row(4,[['101','1.3',False,3]]))
        self.assertEqual(w['cycles'],1); self.assertGreater(w['realized_pnl'],0); self.assertAlmostEqual(w['cash'],20+w['realized_pnl'])

    def test_gap_or_reconnection_cancels_no_fill(self):
        state={}; observe(state,row(0)); observe(state,row(1,[['100','100',True,1]],valid=False))
        w=state['maker_estimates']['BNBFDUSD']; self.assertIsNone(w['position']); self.assertEqual(w['cancellations'],1)
        observe(state,row(2)); observe(state,row(3,[['100','100',True,2]],feed='two'))
        self.assertIsNone(w['position']); self.assertEqual(w['estimated_fills'],0)

if __name__ == '__main__': unittest.main()
