"""Synthetic checks only; no database, network, dotenv or research outcomes."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research import medium_term_trend as study
import numpy as np
import pandas as pd


def filters():
    return [{'filterType': 'LOT_SIZE', 'minQty': '.001', 'maxQty': '100000', 'stepSize': '.001'},
            {'filterType': 'MARKET_LOT_SIZE', 'minQty': '0', 'maxQty': '100000', 'stepSize': '0'},
            {'filterType': 'MIN_NOTIONAL', 'minNotional': '5', 'applyToMarket': True}]


def frame():
    index = pd.date_range('2023-06-01', periods=800, freq='1D', tz='UTC')
    price = 100 + np.arange(len(index)) * .2 + np.sin(np.arange(len(index)) / 20) * 10
    return pd.DataFrame({'open': price, 'high': price + 1, 'low': price - 1, 'close': price + .2, 'volume': 1.}, index=index)


class ResearchTests(unittest.TestCase):
    def test_original_defaults(self):
        s = study.Sma200RegimeGatedStrategy()
        self.assertEqual((s._period, s._adx_period, s._adx_threshold, s._slope_lookback), (200, 14, 20., 20))

    def test_causal_original(self):
        f = frame()
        original = study.Sma200RegimeGatedStrategy()
        pd.testing.assert_frame_equal(original.calculate(f).iloc[:500], original.calculate(f.iloc[:500]))

    def test_next_open_shift(self):
        f = frame()
        prepared = study.prepare(f, '1d')
        expected = study.Sma200RegimeGatedStrategy().calculate(f).regime_bull.shift(1, fill_value=False)
        np.testing.assert_array_equal(prepared.iloc[::2].buy.iloc[:-1], expected.iloc[:-1])
        self.assertFalse(prepared.iloc[-2].buy)
        self.assertTrue(prepared.iloc[-1].horizon)
        self.assertTrue((~prepared.iloc[1::2].buy).all())

    def test_adapter_original_remote_levels(self):
        ev = study.prepare(frame(), '1d')
        i = next(i for i in range(440, len(ev)) if ev.iloc[i].buy)
        signal = study.TimingAdapter().entry_signal(ev.iloc[:i + 1])
        self.assertEqual(signal.stop_loss, ev.iloc[i].signal_close * .01)
        self.assertEqual(signal.take_profit, ev.iloc[i].signal_close * 100)
        self.assertEqual(signal.trailing_stop_pct, .99)
        self.assertEqual(signal.price, ev.iloc[i].open)

    def test_original_exit_delegated(self):
        ev = study.prepare(frame(), '1d')
        ev.iloc[0, ev.columns.get_loc('sell')] = True
        signal = study.TimingAdapter().exit_signal(ev.iloc[:1], 100)
        self.assertEqual(signal.signal, study.SignalType.SELL)
        self.assertEqual(signal.metadata['exit_reason'], 'regime_not_bull')

    def test_horizon(self):
        ev = study.prepare(frame(), '1d')
        self.assertEqual(study.TimingAdapter().exit_signal(ev, 100).metadata['exit_reason'], 'scheduled_liquidation')

    def test_accounting_and_capital(self):
        f = frame()
        mkt = {'base': .0013, 'stress': .0019, 'half_spread': .0001, 'filters': filters()}
        for capital in (28, 37):
            row = study.run_one(f, '1d', 'BTC/USDT', capital, 'base', mkt, study.PERIODS[0])
            m = row['metrics']
            self.assertGreater(m['trades'], 0)
            self.assertAlmostEqual(m['realized_pnl_USDT'], m['capital_final'] - capital)
            self.assertAlmostEqual(m['gross_USDT'] - m['costs_total_USDT'], m['net_USDT'])
            self.assertEqual(m['open_positions_after_liquidation'], 0)
            self.assertLessEqual(m['exposure_time_pct'], 100)
            self.assertGreaterEqual(m['incremental_rounding_dust_USDT'], 0)
            for t in row['trades']:
                self.assertLess(pd.Timestamp(t['decision_open']), pd.Timestamp(t['entry_time']))
                self.assertEqual(t['entry_bar'] % 2, 0)

    def test_bh_costs(self):
        f = frame().iloc[:10]
        b = study.buy_hold(f, '1d', 37, .0013, filters())
        m = b['metrics']
        self.assertAlmostEqual(m['net_USDT'], m['gross_USDT'] - m['costs_total_USDT'])
        self.assertTrue(b['executable'])
        self.assertGreater(m['costs_total_USDT'], 0)

    def test_flat_bh_loses_costs(self):
        f = frame().iloc[:10].copy()
        f[['open', 'high', 'low', 'close']] = 100.
        self.assertLess(study.buy_hold(f, '1d', 28, .0013, filters())['metrics']['net_USDT'], 0)

    def test_bh_minimum_reject(self):
        self.assertFalse(study.buy_hold(frame().iloc[:10], '1d', 1, .0013, filters())['executable'])

    def test_matched_notional_budget(self):
        f = frame().iloc[:10]
        b = study.buy_hold(f, '1d', 37, .0013, filters(), matched_notional=7)
        self.assertLessEqual(b['quantity'] * f.iloc[0].open, 7 + 1e-12)
        self.assertGreater(b['uninvested_cash'], 29)

    def test_year_boundary_preserves_open_position(self):
        idx = pd.date_range(study.START, study.HOLDOUT, freq='1D', inclusive='left')
        equity = pd.Series(np.linspace(37, 50, len(idx)), index=idx)
        trade = {'entry_time': '2024-05-20T00:00:00+00:00', 'exit_time': '2024-06-20T00:00:00+00:00',
                 'pnl': 1., 'gross': 1.1, 'cost': .1, 'holding_hours': 744}
        years = study.annual_attribution(equity, [trade], 37)
        self.assertEqual(years[0]['open_positions_at_boundary'], 1)
        self.assertEqual(years[0]['trades'], 0)
        self.assertEqual(years[1]['trades'], 1)
        self.assertAlmostEqual(sum(y['net_USDT'] for y in years), 13)

    def test_negative_economics_rejected(self):
        metrics = {'trades': 35, 'net_USDT': -1, 'expectancy_USDT': -.02, 'cash_recovery_lower_USDT': -2,
                   'exit_filter_failures': 0, 'max_drawdown_pct': 3, 'return_pct': -3,
                   'profit_factor': .8, 'net_without_best3': -3, 'top3_share_winning_net_pnl': .6, 'return_to_drawdown': -1}
        annual = [{'net_USDT': -1, 'trades': 10} for _ in range(3)]
        rows = [{'symbol': 'BTC/USDT', 'timeframe': '4h', 'capital': c, 'period': 'CONTINUOUS',
                 'scenario': s, 'metrics': metrics, 'continuous_annual_attribution': annual,
                 'bootstrap_lower_daily_mean': -.001, 'baselines': {'buy_hold': {'executable': False}}}
                for c in (28, 37) for s in ('base', 'stress')]
        self.assertEqual(study.classify(rows)[0]['classification'], 'REJEITADA')

    def test_year_attribution_reconciles(self):
        idx = pd.date_range(study.START, study.HOLDOUT, freq='1D', inclusive='left')
        equity = pd.Series(np.linspace(37, 50, len(idx)), index=idx)
        years = study.annual_attribution(equity, [], 37)
        self.assertAlmostEqual(sum(y['net_USDT'] for y in years), 13)

    def test_drawdown(self):
        dd, amount = study.drawdown([37, 40, 32, 41])
        self.assertAlmostEqual(dd, 20)
        self.assertEqual(amount, 8)

    def test_insufficient_matrix_never_candidate(self):
        result = study.classify([])
        self.assertEqual(len(result), 8)
        self.assertTrue(all(r['classification'] == 'INCONCLUSIVA' for r in result))

    def test_bootstrap_deterministic_flat(self):
        idx = pd.date_range('2023-06-01', periods=100, freq='1D', tz='UTC')
        equity = pd.Series(37., index=idx)
        self.assertEqual(study.bootstrap_lower(equity, 37), 0)


if __name__ == '__main__':
    unittest.main()