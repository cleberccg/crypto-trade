"""Fixed, causal research hypothesis. Signals only; no orders."""
import pandas as pd

def shock_reversion(close):
    returns=close.pct_change(); prior_vol=returns.rolling(20,min_periods=20).std().shift(1)
    sma200=close.rolling(200,min_periods=200).mean(); sma20=close.rolling(20,min_periods=20).mean()
    target=[]; held=False; bars=0
    for price,change,vol,long_mean,short_mean in zip(close,returns,prior_vol,sma200,sma20):
        if held:
            bars+=1
            if price>short_mean or price<long_mean or bars>=10: held=False; bars=0
        elif pd.notna(vol) and vol>0 and pd.notna(long_mean) and price>long_mean and change < -2*vol:
            held=True;bars=0
        target.append(float(held))
    return pd.Series(target,index=close.index)


def weekly200(close):
    """Rebalance only on the UTC Sunday daily close, after 200 closes."""
    if not isinstance(close.index, pd.DatetimeIndex) or close.index.tz is None:
        raise ValueError('UTC-aware daily candle index required')
    mean=close.rolling(200, min_periods=200).mean()
    sunday=close.index.tz_convert('UTC').dayofweek == 6
    decisions=(close > mean).where(sunday & mean.notna())
    return decisions.ffill().fillna(False).astype(float)


def band200(close):
    """Binary position with strict 2% SMA bands and cash warmup."""
    mean=close.rolling(200, min_periods=200).mean()
    target=[]; held=False
    for price, average in zip(close, mean):
        if pd.notna(average):
            if not held and price > 1.02*average: held=True
            elif held and price < 0.98*average: held=False
        target.append(float(held))
    return pd.Series(target, index=close.index)
