"""Public GET-only discovery; fixed hosts/paths and no authenticated endpoints."""
from __future__ import annotations
from datetime import datetime,timezone
from decimal import Decimal
import json,time
import httpx
from sqlalchemy import text
from research_platform.common import dumps,rows

PUBLIC_PATHS={'/api/v3/exchangeInfo','/api/v3/ticker/24hr','/api/v3/ticker/bookTicker'}
FIAT={'BRL','EUR','USD','TRY','GBP','AUD','JPY','ARS','RUB','ZAR','UAH','RON','PLN'}
STABLE={'USDT','USDC','FDUSD','DAI','TUSD','USDP','PYUSD','USD1','USDE','EURI'}

def asset_class(base):
    return 'Câmbio' if base in FIAT else 'Stablecoin' if base in STABLE else 'Ouro e commodities' if base in {'PAXG','XAUT'} else 'Criptomoeda'

class PublicCollector:
    def __init__(self,engine): self.engine=engine
    def get(self,path):
        if path not in PUBLIC_PATHS: raise ValueError('Public path not allowed')
        with httpx.Client(base_url='https://data-api.binance.vision',timeout=12,trust_env=False,follow_redirects=False,headers={'User-Agent':'CryptoTrade-Research-Public/2'}) as client:
            response=client.get(path);response.raise_for_status();return response.json()
    def cache(self,key,value):
        with self.engine.begin() as c: c.execute(text('INSERT INTO research.market_cache(key,value) VALUES (:key,CAST(:value AS jsonb)) ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_at=now()'),{'key':key,'value':dumps(value)})
    def refresh(self):
        observed=datetime.now(timezone.utc);report={'at':observed.isoformat(),'errors':[],'source':'Binance public market data','execution_eligible':False}
        try:
            info=self.get('/api/v3/exchangeInfo')
            instruments=[]
            for item in info.get('symbols',[]):
                instruments.append({'symbol':item['symbol'],'base':item['baseAsset'],'quote':item['quoteAsset'],'class':asset_class(item['baseAsset']),'market':'Binance Spot','status':item['status'],'metadata':dumps({'filters':item.get('filters',[]),'permissions':item.get('permissions',[]),'order_types':item.get('orderTypes',[]),'regional_availability':'UNKNOWN','account_permission':'UNKNOWN','execution_eligible':False,'listing_date':None,'delisting_date':None,'source':'https://data-api.binance.vision/api/v3/exchangeInfo'}),'at':observed})
            with self.engine.begin() as c:
                if instruments: c.execute(text('INSERT INTO research.instruments VALUES (:symbol,:base,:quote,:class,:market,:status,CAST(:metadata AS jsonb),:at) ON CONFLICT(symbol) DO UPDATE SET status=EXCLUDED.status,metadata=EXCLUDED.metadata,observed_at=EXCLUDED.observed_at'),instruments)
            report['discovered']=len(instruments)
        except Exception: report['errors'].append('Catálogo público indisponível; último catálogo preservado.')
        for path,key in [('/api/v3/ticker/24hr','ticker24'),('/api/v3/ticker/bookTicker','book')]:
            try:
                result=self.get(path);self.cache(key,{'observed_at':observed.isoformat(),'data':result})
            except Exception: report['errors'].append('Atualização de '+key+' indisponível; dados anteriores identificados como defasados.')
        self.cache('public_refresh',report)
        return report
    def macro(self):
        result=[]
        for name,code,unit in [('Selic',432,'% a.a.'),('CDI',12,'% a.d.'),('IPCA',433,'% mês'),('USD/BRL',1,'BRL/USD')]:
            url=f'https://api.bcb.gov.br/dados/serie/bcdata.sgs.{code}/dados/ultimos/1?formato=json'
            item={'indicator':name,'source':'Banco Central do Brasil / SGS','source_url':url,'unit':unit,'value':None,'reference_at':None,'published_at':None,'available_at':datetime.now(timezone.utc).isoformat(),'revision':None,'pit_backtest_eligible':False}
            try:
                with httpx.Client(timeout=8,trust_env=False) as client:
                    response=client.get(url);response.raise_for_status();data=response.json()[-1]
                item.update(value=str(Decimal(data['valor'].replace(',','.'))),reference_at=datetime.strptime(data['data'],'%d/%m/%Y').date().isoformat(),status='OBSERVED_PUBLIC')
            except Exception: item['status']='UNAVAILABLE'
            result.append(item)
        for name in ['EUR/USD','Fed Funds Rate','CPI americano','Treasury 2Y','Treasury 10Y','VIX','Ouro','Petróleo','S&P 500','Nasdaq','Dominância BTC']:
            result.append({'indicator':name,'source':'Fonte pública a integrar/validar','value':None,'reference_at':None,'published_at':None,'status':'INSUFFICIENT_DATA','pit_backtest_eligible':False})
        with self.engine.begin() as c:
            for item in result:
                if item.get('value') is not None and item.get('reference_at'):
                    c.execute(text('INSERT INTO research.macro_observations(series,reference_date,available_at,published_at,revision,value,unit,source) VALUES (:series,:ref,:available,NULL,NULL,:value,:unit,CAST(:source AS jsonb)) ON CONFLICT DO NOTHING'),{'series':item.get('series',item['indicator']),'ref':item['reference_at'],'available':item['available_at'],'value':Decimal(item['value']),'unit':item['unit'],'source':dumps({'name':item['source'],'url':item['source_url'],'publication_unknown':True,'historical_vintage':False})})
        self.cache('macro',result);return result
