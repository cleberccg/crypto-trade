"""Consistent backup/restore test of research PostgreSQL ONLY; no MariaDB access."""
from pathlib import Path
from datetime import datetime,timezone
import hashlib,json,secrets,subprocess,sys,os
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import psycopg
from psycopg import sql
from research_platform.config import ROOT,PRIVATE,connection_url
from research_platform.common import dumps

CONTAINER=os.environ.get('RESEARCH_PG_CONTAINER','crypto-trade-postgres')
if CONTAINER not in {'crypto-trade-postgres','cryptotrade-research-postgres-1'}:raise RuntimeError('Unexpected research PostgreSQL container')

def connect(database):
    if database!='cryptotrade_research' and not database.startswith('cryptotrade_research_restore_'):raise RuntimeError('Research backup boundary rejected')
    u=connection_url('research_bootstrap')
    return psycopg.connect(host=u.host,port=u.port,user=u.username,password=u.password,dbname=database)

def counts(connection):
    tables=connection.execute("SELECT table_schema,table_name FROM information_schema.tables WHERE table_schema IN ('research','legacy_fixture') AND table_type='BASE TABLE' ORDER BY 1,2").fetchall()
    return {schema+'.'+table:connection.execute(sql.SQL('SELECT count(*) FROM {}.{}').format(sql.Identifier(schema),sql.Identifier(table))).fetchone()[0] for schema,table in tables}

def backup_and_check():
    directory=PRIVATE/'backups';directory.mkdir(exist_ok=True)
    path=directory/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)+'.dump')
    with connect('cryptotrade_research') as source:
        source.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        snapshot=source.execute('SELECT pg_export_snapshot()').fetchone()[0]
        expected=counts(source)
        with path.open('xb') as stream:
            completed=subprocess.run(['docker','exec',CONTAINER,'pg_dump','-U','research_bootstrap','-d','cryptotrade_research','-Fc','--no-owner','--no-privileges','--snapshot',snapshot],stdout=stream,stderr=subprocess.PIPE)
        if completed.returncode:raise RuntimeError('Research backup failed; details omitted')
    sha=hashlib.sha256(path.read_bytes()).hexdigest()
    target='cryptotrade_research_restore_'+secrets.token_hex(5)
    created=False
    with connect('cryptotrade_research') as admin:
        admin.autocommit=True
        admin.execute(sql.SQL('CREATE DATABASE {} TEMPLATE template0 ENCODING \'UTF8\'').format(sql.Identifier(target)));created=True
    try:
        with path.open('rb') as stream:
            result=subprocess.run(['docker','exec','-i',CONTAINER,'pg_restore','-U','research_bootstrap','-d',target,'--no-owner','--no-privileges','--exit-on-error'],stdin=stream,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        if result.returncode:raise RuntimeError('Research restore test failed; backup retained')
        with connect(target) as restored:
            actual=counts(restored)
            totals=restored.execute('SELECT sum(quantity),sum(fee),sum(pnl) FROM legacy_fixture.positions').fetchone()
        if expected!=actual:raise RuntimeError('Restored row counts diverged; backup not certified')
        report={'scope':'RESEARCH_DATABASE_ONLY_NOT_ORIGINAL_MARIADB','consistent_exported_snapshot':True,'backup_file_private':str(path.relative_to(ROOT)).replace('\\','/'),'sha256':sha,'backup_bytes':path.stat().st_size,'restore_validated':True,'row_counts':actual,'fixture_quantity_fee_pnl_totals':[str(v) for v in totals],'original_mariadb_backup_performed':False,'restored_database_disposable':True}
        (ROOT/'docs/phase2/research_backup_validation.json').write_text(dumps(report),encoding='utf-8')
        print(dumps({'research_backup_validated':True,'tables':len(actual),'bytes':path.stat().st_size,'original_mariadb_backup':False}))
    finally:
        # Only the fresh random database created by this invocation may be dropped.
        if created and target.startswith('cryptotrade_research_restore_'):
            with connect('cryptotrade_research') as admin:
                admin.autocommit=True;admin.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(target)))
def restore_latest_copy():
    report=json.loads((ROOT/'docs/phase2/research_backup_validation.json').read_text(encoding='utf-8'))
    path=(ROOT/report['backup_file_private']).resolve()
    if PRIVATE/'backups' not in path.parents or path.suffix!='.dump':raise RuntimeError('Backup path outside private research directory')
    if hashlib.sha256(path.read_bytes()).hexdigest()!=report['sha256']:raise RuntimeError('Backup checksum mismatch')
    target='cryptotrade_research_restore_'+secrets.token_hex(5)
    with connect('cryptotrade_research') as c:
        c.autocommit=True;c.execute(sql.SQL('CREATE DATABASE {} TEMPLATE template0 ENCODING \'UTF8\'').format(sql.Identifier(target)))
    with path.open('rb') as stream:
        result=subprocess.run(['docker','exec','-i',CONTAINER,'pg_restore','-U','research_bootstrap','-d',target,'--no-owner','--no-privileges','--exit-on-error'],stdin=stream,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    if result.returncode:raise RuntimeError('Restore failed in isolated new research copy; original database preserved')
    with connect(target) as c:restored=counts(c)
    if restored!=report['row_counts']:raise RuntimeError('Restored copy counts diverged; do not use it')
    print(dumps({'restored_database':target,'tables':len(restored),'counts_match_validated_backup':True,'kept_for_review':True,'original_mariadb_touched':False,'research_primary_overwritten':False}))

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--restore-latest-copy',action='store_true',help='Restore the latest validated backup into a fresh database; never overwrite the running research database')
    options=parser.parse_args()
    if options.restore_latest_copy:restore_latest_copy()
    else:backup_and_check()
