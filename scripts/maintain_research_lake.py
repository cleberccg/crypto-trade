"""Explicit finite research-only incremental collection; never starts trading workers."""
import os,sys,argparse,json,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
os.environ.update(RESEARCH_MODE='1',PYTHON_DOTENV_DISABLED='1',POLARS_MAX_THREADS='1')
for key in list(os.environ):
    if key.startswith('BINANCE_') or key in {'DATABASE_URL','API_PASSWORD','ORDER_INTENT_DB_PATH'}:os.environ.pop(key,None)
import httpx
from research_platform.lake_maintenance import LakeMaintenance
from research_platform.public_data import public_json

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--symbols',nargs='+',required=True)
    parser.add_argument('--timeframe',choices=['1m','5m','15m','30m','1h','4h','1d','1w'],required=True)
    parser.add_argument('--max-requests',type=int,default=180)
    parser.add_argument('--max-seconds',type=int,default=180)
    parser.add_argument('--storage-mib',type=int,default=512)
    parser.add_argument('--runtime-catalog',action='store_true',help='Publish only to persistent runtime metadata; scientific source catalogs remain read-only')
    parser.add_argument('--reinspect-quarantine',action='store_true',help='Explicitly reinspect a quarantined public response, preserving the prior evidence')
    args=parser.parse_args()
    with httpx.Client(base_url='https://data-api.binance.vision',timeout=12,trust_env=False,follow_redirects=False,headers={'User-Agent':'CryptoTrade-Public-Research/2'}) as client:
        def fetch(symbol,timeframe,start,end,limit):
            result=public_json(client,'/api/v3/klines',{'symbol':symbol,'interval':timeframe,'startTime':start,'endTime':end,'limit':limit})
            time.sleep(.15)
            return result
        report=LakeMaintenance(ROOT,fetch,max_requests=args.max_requests,max_seconds=args.max_seconds,storage_bytes=args.storage_mib*1024**2,reinspect_quarantine=args.reinspect_quarantine,catalog_path=ROOT/'.research-local/lake_maintenance/catalog.json' if args.runtime_catalog else None).run(args.symbols,args.timeframe)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 1 if any(v['status']=='ERROR' for v in report['items']) else 0
if __name__=='__main__':raise SystemExit(main())
