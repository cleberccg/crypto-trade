"""Read-only Parquet analysis with bounded DuckDB/Polars resources."""
from __future__ import annotations
from datetime import datetime,timezone
import hashlib,json,re
from pathlib import Path
import duckdb
import polars as pl
from research_platform.config import ROOT
from research_platform.common import clean

class Lake:
    def __init__(self,root=ROOT):
        self.root=Path(root)
        self._summaries={}
        self.catalog=json.loads((self.root/'docs/recovery/evidence/dataset_catalog.json').read_text(encoding='utf-8-sig'))['datasets']
        additional=self.root/'docs/phase2/dataset_catalog.json'
        if additional.is_file():
            self.catalog.update(json.loads(additional.read_text(encoding='utf-8'))['datasets'])
    def datasets(self):
        return [{'id':key,**value,'path':value.get('relative_path',f'data/historical/{value["symbol"]}_{value["timeframe"]}.parquet')} for key,value in self.catalog.items()]
    def path(self,symbol,timeframe):
        if f'{symbol}|{timeframe}' not in self.catalog or not re.fullmatch('[A-Z0-9]{3,24}',symbol): raise ValueError('Dataset não disponível.')
        relative=self.catalog[f'{symbol}|{timeframe}'].get('relative_path',f'data/historical/{symbol}_{timeframe}.parquet')
        path=(self.root/relative).resolve()
        if self.root.resolve() not in path.parents or not path.is_file(): raise ValueError('Dataset indisponível.')
        return path
    def frame(self,symbol,timeframe,start=None,end=None,max_rows=12000):
        path=self.path(symbol,timeframe)
        with duckdb.connect(':memory:',config={'threads':1,'memory_limit':'64MB','TimeZone':'UTC'}) as db:
            where=['1=1'];params=[str(path)]
            if start: where.append('open_time >= CAST(? AS TIMESTAMPTZ)');params.append(str(start))
            if end: where.append('open_time <= CAST(? AS TIMESTAMPTZ)');params.append(str(end))
            count=db.execute('SELECT count(*) FROM read_parquet(?) WHERE '+' AND '.join(where),params).fetchone()[0]
            if count>max_rows: raise ValueError('Período excede o limite de barras por job.')
            frame=db.execute('SELECT open_time,open,high,low,close,volume FROM read_parquet(?) WHERE '+' AND '.join(where)+' ORDER BY open_time',params).df()
        if frame.empty: raise ValueError('Não há candles no período.')
        return frame.set_index('open_time')
    def indicators(self,symbol,timeframe='1d',limit=500):
        # Entire available daily history warms up indicators; response remains bounded.
        frame=self.frame(symbol,timeframe,max_rows=100000)
        data=pl.from_pandas(frame.reset_index())
        data=data.with_columns(pl.col('close').rolling_mean(20).alias('sma20'),pl.col('close').rolling_mean(50).alias('sma50'),pl.col('close').rolling_mean(200).alias('sma200'),
            pl.col('close').ewm_mean(span=12,adjust=False).alias('ema12'),pl.col('close').ewm_mean(span=26,adjust=False).alias('ema26'),pl.col('close').diff().alias('change'),
            pl.max_horizontal(pl.col('high')-pl.col('low'),(pl.col('high')-pl.col('close').shift(1)).abs(),(pl.col('low')-pl.col('close').shift(1)).abs()).alias('tr'),pl.col('close').rolling_std(20).alias('std20'))
        data=data.with_columns(pl.col('change').clip(lower_bound=0).ewm_mean(alpha=1/14,adjust=False,min_samples=14).alias('gain'),(-pl.col('change').clip(upper_bound=0)).ewm_mean(alpha=1/14,adjust=False,min_samples=14).alias('loss'),pl.col('tr').ewm_mean(alpha=1/14,adjust=False,min_samples=14).alias('atr'),(pl.col('ema12')-pl.col('ema26')).alias('macd'))
        data=data.with_columns((100-100/(1+pl.col('gain')/pl.col('loss'))).alias('rsi'),pl.col('macd').ewm_mean(span=9,adjust=False).alias('macd_signal'),(pl.col('sma20')+2*pl.col('std20')).alias('bb_upper'),(pl.col('sma20')-2*pl.col('std20')).alias('bb_lower'))
        return clean(data.tail(limit).to_dicts())
    def correlations(self):
        import pandas as pd
        frames={symbol:self.frame(symbol,'1d')['close'].pct_change() for symbol in ['BTCUSDT','ETHUSDT','BNBUSDT','SOLUSDT']}
        merged=pd.DataFrame(frames).dropna().tail(365)
        return {'symbols':list(frames),'matrix':merged.corr().round(4).values.tolist(),'observations':len(merged),'period':'Últimos 365 candles diários comuns; correlação de retornos, não de preços.'}
    def summary(self,symbol):
        if symbol not in self._summaries:
            from research_platform.regimes import features
            frame=self.frame(symbol,'1d')
            last=features(frame).iloc[-1].to_dict()
            self._summaries[symbol]=clean({**last,'asof':frame.index[-1].isoformat(),'sparkline':frame['close'].tail(14).tolist()})
        return self._summaries[symbol]
    def verify(self,symbol,timeframe):
        entry=self.catalog[f'{symbol}|{timeframe}'];path=self.path(symbol,timeframe)
        if entry.get('hash_kind')=='file_sha256':
            return hashlib.sha256(path.read_bytes()).hexdigest()==entry['sha256']
        # Stage-5 catalog hashes normalized UTC/OHLCV contents, not Parquet bytes.
        from research_protocol.data_quality import dataset_hash
        return dataset_hash(self.frame(symbol,timeframe,max_rows=100000))==entry['sha256']
