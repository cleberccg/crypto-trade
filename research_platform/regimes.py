"""Simple interpretable causal regime features; no future-fit thresholds."""
import math
import numpy as np
import pandas as pd

def features(frame):
    close=frame['close'];high=frame['high'];low=frame['low']
    sma=close.rolling(200).mean();slope=sma>sma.shift(20)
    previous=close.shift();tr=pd.concat([(high-low).abs(),(high-previous).abs(),(low-previous).abs()],axis=1).max(axis=1)
    up=high.diff();down=-low.diff()
    plus=pd.Series(np.where((up>down)&(up>0),up,0),index=frame.index).ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    minus=pd.Series(np.where((down>up)&(down>0),down,0),index=frame.index).ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    adx=(100*(plus-minus).abs()/(plus+minus).replace(0,np.nan)).ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    volatility=close.pct_change().rolling(20).std()*math.sqrt(365)
    direction=pd.Series('INDEFINIDO',index=frame.index)
    direction.loc[adx<20]='LATERAL'
    direction.loc[(close>sma)&slope&(adx>=20)]='ALTA'
    direction.loc[(close<sma)&(sma<sma.shift(20))&(adx>=20)]='BAIXA'
    return pd.DataFrame({'sma200':sma,'adx14':adx,'atr14':tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean(),'volatility':volatility,'momentum90':close/close.shift(90)-1,'change7':close/close.shift(7)-1,'regime':direction,'high_volatility':volatility>.8})
