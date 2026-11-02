"""Testes sintéticos stdlib: execução direta -I -B, sem conftest/aplicação."""
import importlib.util
import sys
import unittest
from decimal import Decimal as D
from pathlib import Path
from unittest.mock import patch
from io import StringIO

PATH=Path(__file__).resolve().parents[1]/'research/spot_economic_audit.py'
spec=importlib.util.spec_from_file_location('isolated_economic_audit',PATH)
audit=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=audit
spec.loader.exec_module(audit)


def filters():
    return [dict(filterType='LOT_SIZE',minQty='.001',maxQty='100',stepSize='.001'),
            dict(filterType='MARKET_LOT_SIZE',minQty='0',maxQty='80',stepSize='0'),
            dict(filterType='PRICE_FILTER',minPrice='.01',maxPrice='1000000',tickSize='.01'),
            dict(filterType='NOTIONAL',minNotional='5',maxNotional='10000',
                 applyMinToMarket=True,applyMaxToMarket=False,avgPriceMins=5)]


class EconomicsTests(unittest.TestCase):
    def test_zero_cost_identity(self):
        m=audit.Execution('T','T',maker_fee=0,taker_fee=0,spread=0,slip=0)
        for r in (-1,-.03,0,.01,2):
            self.assertAlmostEqual(m.net(r),r)
        self.assertEqual(m.required(),0)

    def test_exact_fee_accounting(self):
        m=audit.Execution('T','T',spread=0,slip=0)
        self.assertAlmostEqual(m.required(),1.001/.999-1)
        self.assertAlmostEqual(m.net(.01),1.01*.999/1.001-1)

    def test_invert_all_targets_modes(self):
        for m in audit.MODES.values():
            for t in (0,.001,.0025,.005,.01):
                self.assertAlmostEqual(m.net(m.required(t)),t,places=12)

    def test_existing_multiplicative_formula(self):
        fn=audit.extract_functions('research/spot_market_selection.py',['cost_estimate'])['cost_estimate']
        existing=fn([dict(spread_bps=2,tickets={'10':dict(buy_impact_bps=0,sell_impact_bps=0)})])
        self.assertAlmostEqual(audit.MODES['TT'].required()*100,existing['breakeven_pct'])

    def test_maker_equal_fee_not_commission_saving(self):
        for m in audit.MODES.values():
            m=audit.Execution(m.entry,m.exit,spread=0,slip=0)
            self.assertAlmostEqual(m.required(),1.001/.999-1)

    def test_cost_monotonicity(self):
        base=audit.MODES['TT'].required()
        for kw in (dict(taker_fee=.0015),dict(spread=.002),dict(slip=.002)):
            self.assertGreater(audit.Execution('T','T',**kw).required(),base)
        self.assertGreater(audit.Execution('M','M',adverse_maker=.002).required(),base)

    def test_invalid_values(self):
        for x in ('NaN','Infinity','-1'):
            with self.assertRaises(ValueError): audit.number(x)
        for x in (1,float('nan'),-.1):
            with self.assertRaises(ValueError): audit.Execution('T','T',taker_fee=x).required()
        with self.assertRaises(ValueError): audit.Execution('X','T').required()
        with self.assertRaises(ValueError): audit.MODES['TT'].net(-1.1)

    def test_grid_decimal_and_disabled(self):
        self.assertEqual(audit.grid('0.00999999','.001'),D('.009'))
        self.assertEqual(audit.grid('0.00900001','.001',up=True),D('.010'))
        self.assertEqual(audit.grid('0.0099','0'),D('.0099'))

    def test_reused_market_validator_edges(self):
        audit.validate('.005','1000',filters())
        for q in ('.004','.0051','81','0'):
            with self.assertRaises(ValueError): audit.validate(q,'1000',filters())
        audit.validate('11','1000',filters())  # maxNotional MARKET desativado.

    def test_market_average_reference_not_last(self):
        with self.assertRaises(ValueError):
            audit.validate('.005','1100',filters(),reference='990')

    def test_market_flags_and_maximum(self):
        fs=filters();fs[-1]['applyMinToMarket']=False
        audit.validate('.001','1000',fs)
        fs[-1]['applyMaxToMarket']=True
        with self.assertRaises(ValueError): audit.validate('11','1000',fs)

    def test_min_notional_legacy_filter(self):
        fs=filters()[:-1]+[dict(filterType='MIN_NOTIONAL',minNotional='5',applyToMarket=True)]
        audit.validate('.005','1000',fs)
        with self.assertRaises(ValueError): audit.validate('.004','1000',fs)

    def test_limit_tick_and_quantity(self):
        audit.validate('.005','1000',filters(),market=False)
        for q,p in (('.005','1000.001'),('.0051','1000'),('.004','1000'),('11','1000')):
            with self.assertRaises(ValueError): audit.validate(q,p,filters(),market=False)

    def test_quote_fee_budget_and_exact_pnl(self):
        r=audit.inventory(37,1000,filters(),base_entry=False,move='.01')
        self.assertLessEqual(r['debit'],D('11.1'))
        self.assertEqual(r['pnl_cash'],r['sell']*D('1010')*D('.999')-r['debit'])
        self.assertGreaterEqual(r['free'],4)

    def test_base_fee_no_double_charge(self):
        r=audit.inventory(37,1000,filters(),move='.01')
        self.assertEqual(r['debit'],D('11'))
        self.assertEqual(r['owned'],D('.010989'))
        self.assertEqual(r['sell'],D('.010'))
        self.assertEqual(r['residual_qty'],D('.000989'))
        self.assertEqual(r['pnl_marked']-r['pnl_cash'],r['residual_mark_usdt'])

    def test_base_fee_sell_reservation_conservation(self):
        r=audit.inventory(37,1000,filters(),base_exit=True)
        self.assertEqual(r['owned'],r['sell']*D('1.001')+r['residual_qty'])
        self.assertGreaterEqual(r['residual_qty'],0)

    def test_discrete_cash_breakeven(self):
        r=audit.inventory(10,1000,filters(),fraction='1',reserve='0',base_exit=True)
        self.assertGreater(r['breakeven_cash'],r['breakeven_marked'])
        closed=audit.inventory(10,1000,filters(),fraction='1',reserve='0',base_exit=True,move=r['breakeven_cash'])
        self.assertLess(abs(closed['pnl_cash']),D('1e-24'))

    def test_capital_reserve_and_commitments(self):
        for c in audit.CAPITALS:
            r=audit.inventory(c,1000,filters())
            self.assertLessEqual(r['debit'],D(str(c))*D('.30'))
            self.assertGreaterEqual(r['free'],4)
        r=audit.inventory(7,1000,filters(),fraction='1')
        self.assertLessEqual(r['debit'],3)
        self.assertFalse(r['entry_ok'])

    def test_no_cash_and_minimum_exit(self):
        for c in (0,3,4):
            r=audit.inventory(c,1000,filters())
            self.assertFalse(r['entry_ok']); self.assertIsNone(r['pnl_cash'])
        r=audit.inventory(5,1000,filters(),fraction='1',reserve='0',move='-.03')
        self.assertTrue(r['entry_ok']); self.assertFalse(r['exit_ok'])
        self.assertIsNone(r['pnl_cash'])

    def test_partial_fill_and_zero_fill(self):
        r=audit.inventory(10,1000,filters(),fraction='1',reserve='0',filled='.25')
        self.assertTrue(r['entry_ok']);self.assertFalse(r['exit_ok'])
        self.assertEqual(r['filled'],D('.0025'))
        r=audit.inventory(10,1000,filters(),filled='0')
        self.assertEqual(r['debit'],0);self.assertIsNone(r['pnl_cash'])

    def test_invalid_inventory(self):
        for kw in (dict(fraction='1.1'),dict(filled='1.1'),dict(move='-2'),dict(fee='1')):
            with self.assertRaises(ValueError): audit.inventory(37,1000,filters(),**kw)

    def test_win_rate_expectancy_and_stop_taker(self):
        for m in audit.MODES.values():
            w,l,p,e=audit.risk_case(m,.01,.02,.5)
            self.assertAlmostEqual(p*w+(1-p)*l,0)
            self.assertAlmostEqual(e,(w+l)/2)
        self.assertAlmostEqual(audit.risk_case(audit.MODES['MM'],.01,.02,.5)[1],
                               audit.MODES['MT'].net(-.01))

    def test_policy_nonfills_not_guaranteed(self):
        self.assertEqual(audit.policy(0,.5,.01,-.01), (0,0))
        self.assertEqual(audit.policy(.5,1,.01,-.01),(.005,.005))
        self.assertAlmostEqual(audit.policy(.5,.25,.01,-.01)[0],-.0025)
        self.assertAlmostEqual(audit.policy(0,.5,.01,-.01,opportunity=.0025)[1],-.0025)

    def test_metadata_reads_one_record_only(self):
        stream=StringIO('{"kind":"meta","data":{"observed_start":"x","exchange_info":{"symbols":'+
                        str([{'symbol':x} for x in audit.SYMBOLS]).replace("'",'"')+
                        '},"booktickers":'+str([{'symbol':x} for x in audit.SYMBOLS]).replace("'",'"')+'}}\nNOT_JSON_HOLDOUT_SENTINEL')
        with patch.object(audit.gzip,'open',return_value=stream):
            self.assertEqual(audit.load_public_metadata()[0],'x')

    def test_no_production_imports(self):
        forbidden=('config.settings','database','exchange.binance_client','execution.live_risk_service','risk.risk_manager')
        self.assertFalse(any(x in sys.modules for x in forbidden))


if __name__=='__main__':
    unittest.main(verbosity=2)