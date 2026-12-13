"""Equivalent synthetic workload. No claim about MariaDB without an accessible server."""
from pathlib import Path
from datetime import datetime,timedelta,timezone
from decimal import Decimal
import json,sys,time,statistics,tracemalloc
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import polars as pl,duckdb
from sqlalchemy import text
from research_platform.config import ROOT,RUNTIME,engine_for,guard_database
from research_platform.migration import digest
from research_platform.common import dumps

N=20000

def measured(function):
    wall=[];cpu=[];peak=[];result=None
    for _ in range(3):
        tracemalloc.start();start=time.perf_counter();cstart=time.process_time();result=function();cpu.append(time.process_time()-cstart);wall.append(time.perf_counter()-start);peak.append(tracemalloc.get_traced_memory()[1]);tracemalloc.stop()
    return result,{'wall_seconds_median':statistics.median(wall),'python_client_cpu_seconds_median':statistics.median(cpu),'python_peak_bytes_max':max(peak),'repetitions':3,'cache':'warm/OS-managed, not flushed'}

def run():
    directory=RUNTIME/'benchmarks';directory.mkdir(parents=True,exist_ok=True)
    engine=engine_for('research_migrator');guard_database(engine)
    data=[{'id':i+1,'symbol':['BTCUSDT','ETHUSDT','BNBUSDT','SOLUSDT'][i%4],'at':datetime(2023,1,1,tzinfo=timezone.utc)+timedelta(hours=i),'amount':Decimal(i%100000)/Decimal('100000000')} for i in range(N)]
    with engine.begin() as c:c.execute(text('CREATE TABLE IF NOT EXISTS research.benchmark_fixture(id BIGINT PRIMARY KEY,symbol TEXT NOT NULL,at TIMESTAMPTZ NOT NULL,amount NUMERIC(38,18) NOT NULL)'))
    start=time.perf_counter()
    with engine.begin() as c:c.execute(text('INSERT INTO research.benchmark_fixture VALUES (:id,:symbol,:at,:amount) ON CONFLICT DO NOTHING'),data)
    pg_write=time.perf_counter()-start
    with engine.begin() as c:c.execute(text('CREATE INDEX IF NOT EXISTS ix_benchmark_fixture_symbol_at ON research.benchmark_fixture(symbol,at)'))
    table=pl.DataFrame(data,schema_overrides={'amount':pl.Decimal(38,18)})
    file=directory/'equivalent.parquet';start=time.perf_counter();table.write_parquet(file,compression='zstd');parquet_write=time.perf_counter()-start
    query="""SELECT symbol,date_trunc('month',"at") AS month,sum(amount) AS total,count(*) AS count FROM {source} GROUP BY symbol,date_trunc('month',"at") ORDER BY symbol,month"""
    def postgres():
        with engine.connect() as c:return [dict(r) for r in c.execute(text(query.format(source='research.benchmark_fixture'))).mappings()]
    with duckdb.connect(':memory:',config={'threads':1,'memory_limit':'64MB','TimeZone':'UTC'}) as db:
        def duck():
            result=db.execute(query.format(source='read_parquet(?)'),[str(file)])
            return [dict(zip([c[0] for c in result.description],row)) for row in result.fetchall()]
        pg,pg_result=measured(postgres);dd,dd_result=measured(duck)
    assert digest(pg)==digest(dd),'Equivalent aggregation mismatch'
    with engine.connect() as c:
        pg_bytes=c.execute(text("SELECT pg_total_relation_size('research.benchmark_fixture')")).scalar()
        version=c.execute(text('SELECT version()')).scalar()
    result={'dataset':'SYNTHETIC_EQUIVALENT_20000_ROWS','rows':N,'workload':'Monthly aggregation by symbol, exact NUMERIC sums','postgres':{**pg_result,'write_seconds_insert_idempotent':pg_write,'storage_bytes_table_and_indexes':pg_bytes,'version':version},'duckdb_parquet':{**dd_result,'write_seconds_zstd':parquet_write,'storage_bytes_parquet':file.stat().st_size,'version':duckdb.__version__},'normalized_results_sha256':digest(pg),'equivalent_results':True,'mariadb':{'status':'NOT_BENCHMARKED_ORIGINAL_OFFLINE'},'limitations':['Synthetic workload, not proof of general superiority.','PostgreSQL server CPU/memory and cold-cache times not isolated.','Insert idempotence includes conflict checks; Parquet writes replace only synthetic benchmark file.','Backtest engine speed not inferred from database aggregation.','TimescaleDB/Redis not installed without demonstrated necessity.']}
    (ROOT/'docs/phase2/database_benchmark.json').write_text(dumps(result),encoding='utf-8')
    print(dumps({'equivalent_results':True,'postgres_median_seconds':pg_result['wall_seconds_median'],'duckdb_median_seconds':dd_result['wall_seconds_median'],'mariadb':'NOT_MEASURED'}))
if __name__=='__main__':run()
