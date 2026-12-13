"""Populate research metadata from preserved evidence; not a financial migration."""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import text
from research_platform.config import ROOT,engine_for,guard_database
from research_platform.common import dumps

def seed():
    engine=engine_for('research_migrator');guard_database(engine)
    catalog=json.loads((ROOT/'docs/recovery/evidence/dataset_catalog.json').read_text(encoding='utf-8'))['datasets']
    extra=ROOT/'docs/phase2/dataset_catalog.json'
    if extra.is_file(): catalog.update(json.loads(extra.read_text(encoding='utf-8'))['datasets'])
    evidence=json.loads((ROOT/'docs/recovery/evidence/stage6_results.json').read_text(encoding='utf-8'))
    with engine.begin() as c:
        for key,item in catalog.items():
            c.execute(text('INSERT INTO research.datasets VALUES (:id,:symbol,:tf,:path,:hash,CAST(:meta AS jsonb)) ON CONFLICT(id) DO UPDATE SET relative_path=EXCLUDED.relative_path,sha256=EXCLUDED.sha256,metadata=EXCLUDED.metadata'),{'id':key,'symbol':item['symbol'],'tf':item['timeframe'],'path':item.get('relative_path',f'data/historical/{item["symbol"]}_{item["timeframe"]}.parquet'),'hash':item['sha256'],'meta':dumps(item)})
        for family,variants in evidence['families'].items():
            for i,variant in enumerate(variants):
                key=family+'_'+str(i+1)
                c.execute(text('INSERT INTO research.strategies VALUES (:id,:family,:title,:status,CAST(:evidence AS jsonb)) ON CONFLICT(id) DO NOTHING'),{'id':key,'family':family,'title':variant.get('variant',variant.get('name',key)),'status':'ECONOMIC_NO_GO','evidence':dumps(variant)})
        c.execute(text("INSERT INTO research.settings VALUES ('manual_snapshot',CAST(:value AS jsonb)) ON CONFLICT DO NOTHING"),{'value':dumps({'label':'SNAPSHOT MANUAL — 13/12/2026','reference_date':'2026-12-13','equivalent_usdt':'17.82128608','bnb_total':'0.03970344','bnb_available':'0.03970344','usdt_free':None,'ownership':None,'average_price':None,'realized_pnl':None,'unrealized_pnl':None,'soft_staking_indication':True,'current_exchange_sync':False,'source':'Informado pelo usuário, não consultado na Binance'})})
        c.execute(text("INSERT INTO research.settings VALUES ('economic_baseline',CAST(:value AS jsonb)) ON CONFLICT DO NOTHING"),{'value':dumps({'decision':evidence['economic_decision'],'registry_summary':evidence['registry_summary'],'source':'docs/recovery/evidence/stage6_results.json','new_research_does_not_override':True})})
    print('Research metadata seeded idempotently: datasets and prior evidence preserved; no operational records copied.')
if __name__=='__main__': seed()
