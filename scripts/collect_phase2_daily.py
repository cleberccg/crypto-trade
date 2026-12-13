"""Finite keyless daily collection; immutable ZSTD versions and restart checkpoints.
Only fixed public GET /api/v3/klines is used. No exchange account or credentials.
"""
from __future__ import annotations
from datetime import datetime,timezone
from pathlib import Path
import hashlib,json,gzip,time,shutil,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx
import pandas as pd
from research_protocol.data_quality import check_candles,drop_exact_duplicates
from research_platform.config import ROOT,RUNTIME

UNIVERSE='BTC ETH BNB SOL XRP ADA DOGE AVAX LINK DOT LTC BCH TRX ATOM NEAR UNI AAVE SUI INJ FIL'.split()
EXTRA=['PAXGUSDT','XAUTUSDT','USDTBRL','USDCBRL','EURUSDT','EURUSDC','USDCUSDT','BTCBRL','ETHBRL','BNBBRL','BTCEUR','ETHEUR']
CATALOG=ROOT/'docs/phase2/dataset_catalog.json'
PROGRESS=RUNTIME/'download_progress.json'

def atomic(path,data):
    temporary=path.with_suffix(path.suffix+'.new');temporary.write_text(json.dumps(data,indent=2,ensure_ascii=False,default=str),encoding='utf-8');temporary.replace(path)

def collect():
    RUNTIME.mkdir(exist_ok=True);raw=RUNTIME/'public_pages';raw.mkdir(exist_ok=True)
    out=ROOT/'data/research_phase2';out.mkdir(parents=True,exist_ok=True)
    previous=json.loads((ROOT/'docs/recovery/evidence/dataset_catalog.json').read_text(encoding='utf-8'))['datasets']
    catalog=json.loads(CATALOG.read_text(encoding='utf-8')) if CATALOG.exists() else {'datasets':{},'method':'PUBLIC_API_DAILY_IMMUTABLE'}
    start=int(datetime(2018,1,1,tzinfo=timezone.utc).timestamp()*1000)
    end=int(datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0).timestamp()*1000)
    symbols=list(dict.fromkeys([asset+'USDT' for asset in UNIVERSE]+EXTRA))
    state={'status':'RUNNING','total':len(symbols),'processed':0,'downloaded':0,'skipped_preserved':0,'errors':[],'started_at':datetime.now(timezone.utc).isoformat(),'live_enabled':False,'paper_operational_enabled':False}
    begun=time.perf_counter();requests=0
    with httpx.Client(base_url='https://data-api.binance.vision',timeout=15,trust_env=False,follow_redirects=False) as client:
        for symbol in symbols:
            key=symbol+'|1d'
            if key in previous or key in catalog['datasets']:
                state['skipped_preserved']+=1;state['processed']+=1;atomic(PROGRESS,state);continue
            if shutil.disk_usage(out).free<1024**3: state['errors'].append('LOW_DISK_SPACE');break
            pages=[];cursor=start;failed=False
            for page_index in range(8):
                cache=raw/f'{symbol}_1d_{cursor}_{end}.json.gz'
                if cache.exists():
                    checksum=cache.with_suffix('.sha256')
                    if not checksum.is_file() or checksum.read_text().strip()!=hashlib.sha256(cache.read_bytes()).hexdigest():
                        state['errors'].append({'symbol':symbol,'reason':'CACHED_RESPONSE_CHECKSUM_MISMATCH'});failed=True;break
                    with gzip.open(cache,'rt',encoding='utf-8') as f:bars=json.load(f)
                else:
                    if requests>=180:state['errors'].append('REQUEST_BUDGET_REACHED');failed=True;break
                    try:
                        response=client.get('/api/v3/klines',params={'symbol':symbol,'interval':'1d','startTime':cursor,'endTime':end-1,'limit':1000});requests+=1
                        response.raise_for_status();bars=response.json()
                        if not isinstance(bars,list):raise ValueError()
                        with gzip.open(cache,'wt',encoding='utf-8') as f:json.dump(bars,f,separators=(',',':'))
                        (cache.with_suffix('.sha256')).write_text(hashlib.sha256(cache.read_bytes()).hexdigest())
                    except Exception:
                        state['errors'].append({'symbol':symbol,'reason':'PUBLIC_ENDPOINT_UNAVAILABLE_OR_UNLISTED','resume_cursor':cursor});failed=True;break
                if not bars:break
                pages.extend(bars);next_cursor=int(bars[-1][0])+86400000
                if next_cursor<=cursor:state['errors'].append({'symbol':symbol,'reason':'NONADVANCING_CURSOR'});failed=True;break
                cursor=next_cursor
                atomic(raw/f'{symbol}_checkpoint.json',{'symbol':symbol,'cursor':cursor,'end':end,'pages':page_index+1,'complete':cursor>=end})
                if len(bars)<1000 or cursor>=end:break
                time.sleep(.15)
            if pages and not failed:
                rows=[]
                for bar in pages:
                    timestamp=int(bar[0]);closed=int(bar[6]);unit='us' if timestamp>=100_000_000_000_000 else 'ms'
                    at=pd.to_datetime(timestamp,unit=unit,utc=True)
                    if at>=pd.to_datetime(end,unit='ms',utc=True) or closed/(1000 if unit=='us' else 1)>=end:continue
                    rows.append({'open_time':at,**{k:float(bar[i]) for k,i in [('open',1),('high',2),('low',3),('close',4),('volume',5)]}})
                frame=pd.DataFrame(rows).set_index('open_time').sort_index()
                frame,dropped,conflicts=drop_exact_duplicates(frame)
                quality=check_candles(frame,symbol,'1d',expected_end=pd.to_datetime(end,unit='ms',utc=True))
                version=quality.sha256[:12];file=out/f'{symbol}_1d_{version}.parquet'
                if not file.exists():frame.to_parquet(file,compression='zstd')
                catalog['datasets'][key]={'symbol':symbol,'timeframe':'1d','relative_path':str(file.relative_to(ROOT)).replace('\\','/'),'rows':len(frame),'first_candle':quality.first_candle,'last_candle':quality.last_candle,'sha256':quality.sha256,'hash_kind':'logical_ohlcv_sha256','file_sha256':hashlib.sha256(file.read_bytes()).hexdigest(),'quality_flags':quality.flags,'quality':quality.as_dict(),'source':'Binance public GET /api/v3/klines; cached response pages with SHA-256','collected_at':datetime.now(timezone.utc).isoformat(),'listing_date':None,'first_observed_candle_is_not_certified_listing':True,'exact_duplicates_dropped':dropped,'conflicting_duplicates':conflicts,'usage_classification':'DEVELOPMENT_ALREADY_ELIGIBLE_FOR_INSPECTION','survivorship_bias_not_eliminated':True}
                atomic(CATALOG,catalog);state['downloaded']+=1
            state['processed']+=1;state['requests']=requests;state['elapsed_seconds']=round(time.perf_counter()-begun,2);state['updated_at']=datetime.now(timezone.utc).isoformat();atomic(PROGRESS,state)
            print(symbol,'complete' if not failed else 'unavailable','progress',state['processed'],'/',len(symbols),flush=True)
    state['status']='COMPLETED_WITH_LIMITATIONS' if state['errors'] else 'COMPLETED';state['updated_at']=datetime.now(timezone.utc).isoformat();atomic(PROGRESS,state)
    print('Public collection stopped:',state['downloaded'],'new datasets;',len(state['errors']),'limitations. No background download remains.')
if __name__=='__main__':collect()
