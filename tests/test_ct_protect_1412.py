import unittest
from decimal import Decimal
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from scripts.ct_protect_1412 import targets, read_filters, summary
from simulation.engine import SimulationConfig, simulate
from simulation.execution_model import ExecutionModel
from risk.exchange_filters import SymbolFilters


class ProtectTests(unittest.TestCase):
    def test_targets_are_causal_and_gated(self):
        index = pd.date_range('2023-01-01', periods=300, freq='D', tz='UTC')
        asset = pd.Series(100 * np.cumprod(1 + np.sin(np.arange(300)) * .10 + .01), index=index)
        btc = pd.Series(np.arange(100., 400.), index=index)
        original = targets(asset, btc)
        changed_asset, changed_btc = asset.copy(), btc.copy()
        changed_asset.iloc[250:] *= 3
        changed_btc.iloc[250:] /= 5
        pd.testing.assert_series_equal(original.iloc[:250], targets(changed_asset, changed_btc).iloc[:250])
        self.assertEqual(original.iloc[:199].sum(), 0)
        self.assertTrue(((original >= 0) & (original <= 1)).all())
        self.assertTrue((original.iloc[199:] < 1).any())
        self.assertEqual(targets(asset, -btc).sum(), 0)

    def test_next_open_and_rejections(self):
        index = pd.date_range('2024-01-01', periods=3, freq='D', tz='UTC')
        frame = pd.DataFrame({'open': [100., 100., 100.], 'high': [100., 100., 100.],
                              'low': [100., 100., 100.], 'close': [100., 100., 100.], 'volume': [100.] * 3}, index=index)
        signal = pd.Series([1., 0., 0.], index=index)
        cfg = SimulationConfig(initial_capital=Decimal('20'))
        result = simulate(frame, signal, cfg, ExecutionModel())
        fills = [e for e in result.events if e['kind'] == 'FILL']
        self.assertEqual([(e['bar'], e['side']) for e in fills], [(1, 'BUY'), (2, 'SELL')])
        self.assertGreater(summary(result)['drawdown_max_pct'], 0)
        rejected = simulate(frame, signal, cfg, ExecutionModel(reject_rate=Decimal('0.999999999999')))
        self.assertEqual(summary(rejected)['rejections'].get('REJECTED_BY_EXCHANGE'), 1)

    def test_public_filter_rejection_is_reported(self):
        index = pd.date_range('2024-01-01', periods=2, freq='D', tz='UTC')
        frame = pd.DataFrame({k: [100., 100.] for k in ('open', 'high', 'low', 'close', 'volume')}, index=index)
        info = {'symbol': 'SOLUSDT', 'baseAsset': 'SOL', 'quoteAsset': 'USDT', 'status': 'TRADING', 'orderTypes': ['MARKET'],
                'filters': [{'filterType': 'PRICE_FILTER', 'tickSize': '0.01', 'minPrice': '0', 'maxPrice': '100000'},
                            {'filterType': 'LOT_SIZE', 'minQty': '0.001', 'maxQty': '1000', 'stepSize': '0.001'},
                            {'filterType': 'MIN_NOTIONAL', 'minNotional': '100', 'applyToMarket': True}]}
        filters = SymbolFilters.from_binance_symbol(info, captured_at=datetime(2026, 1, 1, tzinfo=timezone.utc), source='test')
        result = simulate(frame, pd.Series([1., 1.], index=index), SimulationConfig(initial_capital=Decimal('20')), ExecutionModel(), filters)
        report = summary(result)
        self.assertEqual(report['rejections']['REJECTED_FILTERS'], 1)
        self.assertIn('BELOW_MIN_NOTIONAL', report['filter_reasons'])
        self.assertEqual(report['final_usdt'], 20)

    def test_missing_full_snapshots_fail_closed(self):
        with self.assertRaisesRegex(ValueError, 'full public snapshots missing'):
            read_filters([])

    def test_missing_days_fail_closed(self):
        from scripts.ct_protect_1412 import load_frames
        class Lake:
            catalog = {'BTCUSDT|1d': {'sha256': 'x', 'quality_flags': []}}
            def verify(self, *args): return True
            def frame(self, *args, **kwargs):
                index = pd.date_range('2023-06-01', periods=2, freq='2D', tz='UTC')
                return pd.DataFrame({k: [1., 1.] for k in ('open', 'high', 'low', 'close', 'volume')}, index=index)
        with self.assertRaisesRegex(ValueError, 'incomplete or unsynchronized'):
            load_frames(Lake())


if __name__ == '__main__':
    unittest.main()
