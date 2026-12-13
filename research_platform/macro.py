"""Current public macro observations. Unknown publication/revisions remain unknown."""
import csv,io
from datetime import datetime,timedelta,timezone
from decimal import Decimal
import httpx

FRED=[('Fed Funds Rate','DFF','% a.a.'),('CPI americano','CPIAUCSL','índice'),('Treasury 2Y','DGS2','% a.a.'),('Treasury 10Y','DGS10','% a.a.'),('VIX','VIXCLS','índice'),('S&P 500','SP500','índice'),('Nasdaq','NASDAQCOM','índice'),('Petróleo','DCOILWTICO','USD/barril'),('Dólar amplo (não DXY)','DTWEXBGS','índice')]
def additional_observations():
    now=datetime.now(timezone.utc);start=(now-timedelta(days=110)).date().isoformat();end=now.date().isoformat();output=[]
    with httpx.Client(timeout=8,trust_env=False,follow_redirects=False) as client:
        for name,series,unit in FRED:
            url=f'https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}&cosd={start}&coed={end}'
            item={'indicator':name,'series':series,'source':'FRED / public graph export','source_url':url,'unit':unit,'value':None,'reference_at':None,'published_at':None,'available_at':now.isoformat(),'revision':None,'pit_backtest_eligible':False}
            try:
                response=client.get(url);response.raise_for_status();records=list(csv.DictReader(io.StringIO(response.text)))
                valid=[r for r in records if r.get(series) not in {None,'.',''}]
                last=valid[-1];item.update(value=str(Decimal(last[series])),reference_at=last.get('observation_date',last.get('DATE')),status='OBSERVED_PUBLIC')
            except Exception:item['status']='UNAVAILABLE'
            output.append(item)
        url=f'https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?startPeriod={start}&format=csvdata'
        item={'indicator':'EUR/USD','series':'EXR.D.USD.EUR.SP00.A','source':'Banco Central Europeu','source_url':url,'unit':'USD/EUR','value':None,'reference_at':None,'published_at':None,'available_at':now.isoformat(),'revision':None,'pit_backtest_eligible':False}
        try:
            response=client.get(url);response.raise_for_status();records=list(csv.DictReader(io.StringIO(response.text)));last=records[-1]
            item.update(value=str(Decimal(last['OBS_VALUE'])),reference_at=last['TIME_PERIOD'],status='OBSERVED_PUBLIC')
        except Exception:item['status']='UNAVAILABLE'
        output.append(item)
    return output
