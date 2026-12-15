import unittest
from datetime import datetime, timezone
from research_platform.continuous_discovery import initial, step, process

def book(seconds, bid='100', ask='100.01', bid_qty='10', ask_qty='10'):
    return {'symbol':'ETHUSDT','received_at':datetime.fromtimestamp(seconds,timezone.utc).isoformat(),'depth_age_ms':0,'bid':bid,'ask':ask,'bid_qty':bid_qty,'ask_qty':ask_qty}

class DiscoveryTests(unittest.TestCase):
    def test_retired_cohort_allows_exit_only(self):
        s = initial([])
        w = s['wallets']['momentum:ETHUSDT']
        w['pending'] = {'at':1000}
        step(s, book(1001))
        self.assertTrue(w['position'])
        s['intraday_retired'] = True
        step(s, book(1032))
        self.assertIsNone(w['position'])
        w['pending'] = {'at':1032}
        step(s, book(1033))
        step(s, book(1043, '102', '102.01'))
        self.assertIsNone(w['pending'])
        self.assertIsNone(w['position'])
        self.assertEqual(w['trades'], 1)

    def test_wallet_conservation_and_taker_costs(self):
        state=initial([]); key='momentum:ETHUSDT'; wallet=state['wallets'][key]
        wallet['pending']={'at':1000}; step(state,book(1001))
        self.assertIsNotNone(wallet['position']); self.assertLess(wallet['equity'],20)
        step(state,book(1032))
        self.assertIsNone(wallet['position']); self.assertEqual(wallet['trades'],1)
        self.assertAlmostEqual(wallet['cash'],20+wallet['realized_pnl'])
        self.assertLess(wallet['realized_pnl'],0); self.assertGreater(wallet['fees'],0)
        c=wallet['cost_diagnostics']
        self.assertAlmostEqual(wallet['realized_pnl'],c['midpoint_pnl']-c['fees']-c['spread']-c['slippage'])
        self.assertEqual(state['wallets']['reversal:ETHUSDT']['cash'],20)

    def test_stale_and_insufficient_depth_are_rejected(self):
        state=initial([]); wallet=state['wallets']['momentum:ETHUSDT']
        wallet['pending']={'at':1000}; step(state,book(1004)); self.assertEqual(wallet['rejected'],1)
        wallet['pending']={'at':1004}; step(state,book(1005,ask_qty='0.00001'))
        self.assertEqual(wallet['rejected'],2); self.assertEqual(wallet['cash'],20)

    def test_old_snapshots_and_no_maker_fills(self):
        state=initial([]); state['started_at']=datetime.fromtimestamp(0,timezone.utc).isoformat(); row=book(1000); row['depth_age_ms']=1501; process(state,[row])
        self.assertTrue(all(w['trades']==0 and w['signals']==0 for w in state['wallets'].values()))
        self.assertFalse(state['orders_enabled']); self.assertEqual(state['live_candidates'],0)

    def test_prestart_samples_are_not_replayed(self):
        state=initial([]); state['started_at']=datetime.fromtimestamp(1002,timezone.utc).isoformat()
        state['wallets']['momentum:ETHUSDT']['pending']={'at':999}
        process(state,[book(1000)])
        self.assertIsNone(state['wallets']['momentum:ETHUSDT']['position'])

    def test_reverse_triangle_does_not_depend_on_forward_depth(self):
        state=initial([]); state['started_at']=datetime.fromtimestamp(0,timezone.utc).isoformat()
        rows=[]
        for symbol,bid,ask,bq,aq in [('BNBUSDT','99','100','1','0.000001'),('BNBFDUSD','99','100','1','1'),('FDUSDUSDT','0.999','1','100','100')]:
            r=book(1000,bid,ask,bq,aq); r['symbol']=symbol; rows.append(r)
        process(state,rows)
        self.assertEqual(state['triangle']['samples'],0)
        self.assertEqual(state['triangle_reverse']['samples'],1)

if __name__ == '__main__': unittest.main()
