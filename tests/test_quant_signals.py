import unittest
import pandas as pd
import numpy as np
from research_platform.quant_signals import shock_reversion

class SignalTests(unittest.TestCase):
    def test_signal_never_depends_on_later_prices(self):
        rng=np.random.default_rng(4); closes=pd.Series(100*np.cumprod(1+rng.normal(.001,.015,350)))
        original=shock_reversion(closes); altered=closes.copy();altered.iloc[280:]*=3
        pd.testing.assert_series_equal(original.iloc[:280],shock_reversion(altered).iloc[:280])
    def test_constant_prices_do_not_create_signals(self):
        self.assertEqual(shock_reversion(pd.Series([100.]*300)).sum(),0)

if __name__=='__main__':unittest.main()
