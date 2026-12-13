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
