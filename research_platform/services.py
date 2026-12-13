"""Health and bounded public market ingestion for isolated Compose roles."""
import json,os,signal,time,threading
from datetime import datetime,timezone
from research_platform.config import RUNTIME,ROOT,engine_for,guard_database

def heartbeat(role,details):
    if role not in {'research-worker','market-data'}:raise ValueError('Unknown role')
    directory=RUNTIME/'service-health';directory.mkdir(parents=True,exist_ok=True)
    path=directory/(role+'.json');temporary=path.with_suffix('.new')
    temporary.write_text(json.dumps({'at':datetime.now(timezone.utc).isoformat(),'mode':'RESEARCH_ONLY','role':role,**details}),encoding='utf-8');temporary.replace(path)

def service_status(role,max_age=300):
    try:
        data=json.loads((RUNTIME/'service-health'/f'{role}.json').read_text(encoding='utf-8'))
        age=(datetime.now(timezone.utc)-datetime.fromisoformat(data['at'])).total_seconds()
        return {**data,'age_seconds':round(age),'status':'healthy' if 0<=age<=max_age else 'stale'}
    except (OSError,ValueError,KeyError):return {'role':role,'status':'unavailable'}

def run_market_data():
    import httpx
    from research_platform.public_data import PublicCollector,public_json
    from research_platform.lake_maintenance import LakeMaintenance
    engine=engine_for();guard_database(engine);collector=PublicCollector(engine);stopping=threading.Event()
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:stopping.set())
    next_history=0;next_catalog=0
    while not stopping.is_set():
        heartbeat('market-data',{'state':'REFRESH_PUBLIC_QUOTES'})
        try:
            full_catalog=time.monotonic()>=next_catalog
            result=collector.refresh(include_instruments=full_catalog)
            if full_catalog and result.get('discovered'):next_catalog=time.monotonic()+3600
            heartbeat('market-data',{'state':'IDLE','public_errors':result.get('errors',[])})
            if os.environ.get('RESEARCH_COLLECT_HISTORY')=='1' and time.monotonic()>=next_history:
                with httpx.Client(base_url='https://data-api.binance.vision',timeout=12,trust_env=False,follow_redirects=False) as client:
                    def fetch(symbol,timeframe,start,end,limit):
                        heartbeat('market-data',{'state':'COLLECT_HISTORY','symbol':symbol,'timeframe':timeframe})
                        if stopping.is_set():raise RuntimeError('Research ingestion stopping')
                        result=public_json(client,'/api/v3/klines',{'symbol':symbol,'interval':timeframe,'startTime':start,'endTime':end,'limit':limit})
                        stopping.wait(.2);return result
                    maintenance=LakeMaintenance(ROOT,fetch,catalog_path=RUNTIME/'lake_maintenance/catalog.json',max_requests=180,max_seconds=150,storage_bytes=512*1024**2)
                    result=maintenance.run(['PAXGUSDT','USDTBRL','EURUSDT','SUIUSDT'],'1h')
                    daily=maintenance.run(['BTCUSDC','ETHUSDC','BNBUSDC'],'1d')
                    result={'hourly':result,'daily':daily}
                    collector.cache('lake_maintenance_last_run',result)
                    collector.cache('lake_runtime_catalog',maintenance.catalog())
                    heartbeat('market-data',{'state':'IDLE','history':result})
                next_history=time.monotonic()+300
        except Exception as exc:heartbeat('market-data',{'state':'DEGRADED','error_type':type(exc).__name__})
        stopping.wait(60)

if __name__=='__main__':
    import sys
    role=sys.argv[1]
    raise SystemExit(0 if service_status(role)['status']=='healthy' else 1)
