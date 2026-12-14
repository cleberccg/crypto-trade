import unittest
import pandas as pd
import numpy as np
from research_platform.quant_signals import shock_reversion, weekly200, band200

class SignalTests(unittest.TestCase):
    def test_signal_never_depends_on_later_prices(self):
        rng=np.random.default_rng(4); closes=pd.Series(100*np.cumprod(1+rng.normal(.001,.015,350)))
        original=shock_reversion(closes); altered=closes.copy();altered.iloc[280:]*=3
        pd.testing.assert_series_equal(original.iloc[:280],shock_reversion(altered).iloc[:280])
    def test_constant_prices_do_not_create_signals(self):
        self.assertEqual(shock_reversion(pd.Series([100.]*300)).sum(),0)

if __name__=='__main__':unittest.main()


def test_weekly200_waits_for_sunday_and_holds_until_next_sunday():
    idx=pd.date_range('2024-01-01', periods=225, freq='D', tz='UTC')
    close=pd.Series(100., index=idx)
    first=next(i for i in range(199,len(idx)) if idx[i].dayofweek==6)
    close.iloc[first]=120
    close.iloc[first+1:first+8]=80
    target=weekly200(close)
    assert target.iloc[:first].eq(0).all()
    assert target.iloc[first:first+7].eq(1).all()
    assert target.iloc[first+7]==0
    assert weekly200(pd.Series(100.,index=idx)).eq(0).all()
    pd.testing.assert_series_equal(target, weekly200(close.tz_convert('America/Sao_Paulo')).set_axis(idx))


def test_band200_warmup_entry_hold_exit_and_strict_thresholds():
    close=pd.Series([100.]*199+[100.,104.,100.,96.,100.])
    target=band200(close)
    assert target.tolist()==[0.]*200+[1.,1.,0.,0.]
    equality=pd.Series([100.]*198+[98.,102.])
    assert equality.rolling(200).mean().iloc[-1]==100.
    assert band200(equality).iloc[-1]==0.
    exit_equality=pd.Series([100.]*198+[99.,103.,98.,97.])
    assert exit_equality.rolling(200).mean().iloc[200]==100.
    assert band200(exit_equality).iloc[199:].tolist()==[1.,1.,0.]
    # Constant series is exactly the mean and stays in cash.
    assert band200(pd.Series([100.]*300)).eq(0).all()


def test_new_signals_are_causal():
    idx=pd.date_range('2022-01-01', periods=350, freq='D', tz='UTC')
    rng=np.random.default_rng(7)
    close=pd.Series(100*np.cumprod(1+rng.normal(.001,.02,len(idx))),index=idx)
    changed=close.copy();changed.iloc[280:]*=3
    for signal in (weekly200,band200):
        pd.testing.assert_series_equal(signal(close).iloc[:280],signal(changed).iloc[:280])


def test_signals_execute_at_next_open_in_existing_motor():
    from simulation.engine import simulate
    idx=pd.date_range('2024-01-01',periods=215,freq='D',tz='UTC')
    close=pd.Series(100.,index=idx); close.iloc[200:]=110.
    frame=pd.DataFrame({'open':100.,'high':110.,'low':100.,'close':close,'volume':10000.},index=idx)
    for signal in (weekly200,band200):
        target=signal(close)
        first=int(np.flatnonzero(target.to_numpy())[0])
        result=simulate(frame,target)
        buys=[event for event in result.events if event['kind']=='FILL' and event['side']=='BUY']
        assert buys and buys[0]['bar']==first+1
