"""Focused synthetic tests: no DB, exchange, holdout or backtest engine."""
import numpy as np
import pandas as pd
import pytest

from research import spot_behavior_events as study


def candles(n=800):
    rng=np.random.default_rng(42)
    close=100*np.exp(np.cumsum(rng.normal(0,.01,n)))
    open_=np.r_[close[0],close[:-1]]
    return pd.DataFrame({"open":open_,"close":close,"high":np.maximum(open_,close)*1.01,
                         "low":np.minimum(open_,close)*.99,"volume":rng.lognormal(5,.7,n)},
                        index=pd.date_range("2023-06-01",periods=n,freq="h",tz="UTC"))


def test_features_are_prefix_invariant():
    f=candles(); expected=study.features(f)
    changed=f.copy(); changed.iloc[600:]=changed.iloc[600:]*17
    pd.testing.assert_frame_equal(expected.iloc[:600],study.features(changed).iloc[:600])
    pd.testing.assert_frame_equal(expected.iloc[:600],study.features(f.iloc[:600]))


def test_sigma_and_volume_exclude_signal_bar():
    f=candles(); original=study.features(f)
    changed=f.copy(); changed.iloc[500,changed.columns.get_loc("close")]*=2
    changed.iloc[500,changed.columns.get_loc("volume")]*=10
    out=study.features(changed)
    assert out.sigma.iloc[500]==original.sigma.iloc[500]
    assert out.volume_ratio.iloc[500]==pytest.approx(original.volume_ratio.iloc[500]*10)
    assert out.z.iloc[500]>original.z.iloc[500]


def test_next_open_and_fixed_close_not_signal_close_or_best_high():
    f=candles(30)
    f.iloc[11,f.columns.get_loc("open")]=111
    f.iloc[13,f.columns.get_loc("close")]=120
    f.iloc[12,f.columns.get_loc("high")]=200
    out=study.future(f,3)
    assert out.gross.iloc[10]==pytest.approx(120/111-1)
    assert out.mfe.iloc[10]==pytest.approx(200/111-1)
    assert out.gross.iloc[-3:].isna().all()


def test_cost_cash_accounting_and_breakeven():
    for c in study.COSTS.values():
        breakeven=(1+c)/(1-c)-1
        assert study.net(breakeven,c)==pytest.approx(0,abs=1e-14)
        q=37/(100*(1+c))
        cash=q*102*(1-c)
        assert study.net(.02,c)==pytest.approx(cash/37-1)
    assert study.net(.01,.002)<study.net(.01,.0013)


def test_greedy_allows_exit_close_then_next_open():
    assert study.greedy([0,1,2,3,5,6,9],3).tolist()==[0,3,6,9]


def test_matched_pool_excludes_events_and_influence_sums():
    x=np.arange(100)/1000
    selected=np.array([5,15,55,65])
    months=np.repeat(["2023-06","2023-07"],50)
    regimes=np.zeros(100,dtype=int)
    match=study.match_reference(x,np.ones(100,dtype=bool),selected,months,regimes)
    assert match["valid"]
    assert match["weights"][selected].sum()==0
    assert match["weights"].sum()==pytest.approx(len(selected))
    assert match["influence"].sum()==pytest.approx((x[selected]-match["expected"][selected]).sum())
    assert match["expected"][5]==pytest.approx(np.delete(x[:50],[5,15]).mean())


def test_pool_fallback_and_empty():
    x=np.arange(10,dtype=float)
    m=np.repeat("2023-06",10); r=np.arange(10)%2
    v=study.match_reference(x,np.ones(10,dtype=bool),np.array([0]),m,r)
    assert v["fallback"]==1
    assert v["expected"][0]==pytest.approx(x[1:].mean())
    assert not study.match_reference(x,np.ones(10,dtype=bool),np.arange(10),m,r)["valid"]


def test_holm_arbitrary_dependence_known_example():
    np.testing.assert_allclose(study.holm([.01,.04,.03]),[.03,.06,.06])
    np.testing.assert_allclose(study.holm([.9,.001,.9]),[1,.003,1])


def test_calendar_bootstrap_joint_dependence_and_reproducibility():
    rng=np.random.default_rng(13)
    one=rng.normal(size=(90,1,2))
    values=np.repeat(one,2,axis=1)
    counts=np.ones((90,2))
    a,years=study.block_inference([values],[counts],7,replicates=199,seed=7)
    b,_=study.block_inference([values],[counts],7,replicates=199,seed=7)
    np.testing.assert_array_equal(a,b)
    np.testing.assert_array_equal(a[:,0],a[:,1])
    np.testing.assert_array_equal(a,years[0])


def test_bootstrap_constant_event_means_with_sparse_days():
    counts=np.zeros((90,1)); counts[::3]=1
    values=counts[:,:,None]*np.array([.01,.005,.02,1.,1.])
    boot,_=study.block_inference([values],[counts],28,replicates=199)
    np.testing.assert_allclose(boot,np.broadcast_to([.01,.005,.02,1.,1.],boot.shape),atol=1e-14)


def test_loader_refuses_holdout_before_any_connection():
    with pytest.raises(ValueError,match="DEV only"):
        study.load_dev_series(None,"SOL/USDT","1h",study.START,study.HOLDOUT+pd.Timedelta(days=1))


def test_protocol_has_single_frozen_rules_and_family():
    p=study.protocol()
    assert p["statistics"]["replicates"]==9999
    assert "144" in p["statistics"]["multiplicity"]
    assert len(study.SYMBOLS)*len(study.TIMEFRAMES)*len(study.HYPOTHESES)*len(study.HORIZONS)==72


def test_readonly_engine_rejects_remote_or_other_database():
    for url in ("mysql+pymysql://root@example.com/crypto_bot","mysql+pymysql://root@127.0.0.1/other"):
        with pytest.raises(ValueError):
            study.readonly_engine(url)