"""Reproducible, immutable migration of typed read-only exports into legacy_fixture.
No source database is opened by this module. Original operational data are never edited.
"""
from __future__ import annotations
import gzip,hashlib,json,re
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
from sqlalchemy import MetaData,Table,Column,BigInteger,Integer,String,Boolean,DateTime,Numeric,ForeignKeyConstraint,CheckConstraint,Identity,select,text
from sqlalchemy.dialects.postgresql import JSONB,insert
from research_platform.config import guard_database
from research_platform.common import dumps

class MigrationError(ValueError): pass
IDENTIFIER=re.compile(r'^[a-z][a-z0-9_]{0,62}$')

def canonical(value):
    if isinstance(value,Decimal): return format(value.normalize(),'f') if value else '0'
    if isinstance(value,datetime): return value.astimezone(timezone.utc).isoformat()
    if isinstance(value,dict): return {k:canonical(v) for k,v in sorted(value.items())}
    if isinstance(value,list): return [canonical(v) for v in value]
    return value

def digest(rows):
    normal=sorted([canonical(r) for r in rows],key=lambda r:json.dumps(r,sort_keys=True))
    return hashlib.sha256(json.dumps(normal,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()

def convert(value,kind):
    if value is None:return None
    if kind=='numeric':
        if isinstance(value,float): raise MigrationError('FLOAT_FINANCIAL_VALUE_REQUIRES_SOURCE_REVIEW')
        result=Decimal(str(value))
        if not result.is_finite():raise MigrationError('NONFINITE_FINANCIAL_VALUE')
        # Never silently round a financial export into NUMERIC(38,18).
        if result.as_tuple().exponent < -18 or len(result.as_tuple().digits)+max(result.as_tuple().exponent,0)>38: raise MigrationError('NUMERIC_PRECISION_LOSS')
        return result
    if kind=='timestamp':
        result=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if result.tzinfo is None:raise MigrationError('SOURCE_TIMEZONE_REQUIRED')
        return result.astimezone(timezone.utc)
    if kind=='boolean':
        if type(value) not in {bool,int} or value not in {0,1}:raise MigrationError('INVALID_BOOLEAN')
        return bool(value)
    if kind=='integer':
        result=int(value)
        if str(result)!=str(value):raise MigrationError('INTEGER_LOSS')
        return result
    if kind=='json':return value
    if kind=='text':return str(value)
    raise MigrationError('UNSUPPORTED_SOURCE_TYPE')

def migrate(engine,document,backup_dir):
    guard_database(engine)
    if document.get('source_kind') not in {'SYNTHETIC_FIXTURE','READONLY_EXPORT'}: raise MigrationError('SOURCE_PROVENANCE_REQUIRED')
    source_hash=hashlib.sha256(dumps(document).encode()).hexdigest()
    backup_dir=Path(backup_dir);backup_dir.mkdir(parents=True,exist_ok=True)
    backup=backup_dir/(source_hash+'.json.gz')
    if not backup.exists():
        with gzip.open(backup,'wt',encoding='utf-8') as f:f.write(dumps(document))
    with gzip.open(backup,'rt',encoding='utf-8') as f:
        if hashlib.sha256(f.read().encode()).hexdigest()!=source_hash:raise MigrationError('BACKUP_CHECKSUM_MISMATCH')
    meta=MetaData(schema='legacy_fixture');prepared={};tables={}
    for name,spec in document['tables'].items():
        if not IDENTIFIER.fullmatch(name):raise MigrationError('INVALID_TABLE_NAME')
        columns=[]
        for col,cs in spec['columns'].items():
            if not IDENTIFIER.fullmatch(col):raise MigrationError('INVALID_COLUMN_NAME')
            kind=cs['type'];pk=bool(cs.get('pk'))
            types={'integer':BigInteger,'numeric':Numeric(38,18),'text':String(500),'timestamp':DateTime(timezone=True),'boolean':Boolean,'json':JSONB}
            if kind not in types:raise MigrationError('UNSUPPORTED_SOURCE_TYPE')
            extras=[Identity()] if pk and kind=='integer' else []
            columns.append(Column(col,types[kind],*extras,primary_key=pk,nullable=False if pk else cs.get('nullable',True)))
        for fk in spec.get('foreign_keys',[]):
            if not IDENTIFIER.fullmatch(fk['table']):raise MigrationError('INVALID_FOREIGN_KEY')
            columns.append(ForeignKeyConstraint(fk['columns'],[f'legacy_fixture.{fk["table"]}.{c}' for c in fk['references']]))
        for col,cs in spec['columns'].items():
            if cs.get('unsigned'):columns.append(CheckConstraint(f'"{col}">=0',name=f'ck_{name}_{col}_unsigned'))
        table=Table(name,meta,*columns);tables[name]=table
        data=[{col:convert(row.get(col),cs['type']) for col,cs in spec['columns'].items()} for row in spec['rows']]
        keys=[tuple(r[c.name] for c in table.primary_key) for r in data]
        if len(keys)!=len(set(keys)):raise MigrationError('DUPLICATE_PRIMARY_KEY')
        prepared[name]=data
    report={'source_kind':document['source_kind'],'source_hash':source_hash,'backup_sha256':hashlib.sha256(backup.read_bytes()).hexdigest(),'financially_trusted':False,'original_migration_completed':False,'tables':{},'warnings':document.get('warnings',[]),'source_database_contacted':False}
    with engine.begin() as c:
        meta.create_all(c)
        for table in meta.sorted_tables:
            data=prepared[table.name]
            if data:c.execute(insert(table).on_conflict_do_nothing(),data)
            actual=[dict(r) for r in c.execute(select(table)).mappings()]
            if len(actual)!=len(data) or digest(actual)!=digest(data):raise MigrationError('NORMALIZED_DATA_DIVERGENCE:'+table.name)
            totals={col:str(sum((r[col] or Decimal(0) for r in data),Decimal(0))) for col,cs in document['tables'][table.name]['columns'].items() if cs['type']=='numeric'}
            report['tables'][table.name]={'rows':len(data),'normalized_sha256':digest(actual),'numeric_totals':totals,'foreign_keys_valid':True,'null_counts':{col:sum(r[col] is None for r in actual) for col in document['tables'][table.name]['columns']}}
            for col in table.primary_key:
                if isinstance(col.type,(BigInteger,Integer)):
                    seq=c.execute(text('SELECT pg_get_serial_sequence(:table,:col)'),{'table':'legacy_fixture.'+table.name,'col':col.name}).scalar()
                    if seq:c.execute(text('SELECT setval(CAST(:seq AS regclass),GREATEST(COALESCE((SELECT max("'+col.name+'") FROM legacy_fixture."'+table.name+'"),0),1),EXISTS(SELECT 1 FROM legacy_fixture."'+table.name+'"))'),{'seq':seq})
        c.execute(text('INSERT INTO research.migrations(id,source_kind,source_hash,validated,financially_trusted,report) VALUES (:id,:kind,:hash,true,false,CAST(:report AS jsonb)) ON CONFLICT(id) DO UPDATE SET report=EXCLUDED.report,at=now()'),{'id':source_hash[:24],'kind':document['source_kind'],'hash':source_hash,'report':dumps(report)})
    report['validated']=True
    return report

def fixture():
    return {'source_kind':'SYNTHETIC_FIXTURE','source_timezone':'UTC','warnings':['Synthetic evidence is not an operational migration.'], 'tables':{
      'portfolios':{'columns':{'id':{'type':'integer','pk':True},'name':{'type':'text'},'cash':{'type':'numeric'},'at':{'type':'timestamp'}},'rows':[{'id':77,'name':'SYNTHETIC_ONLY','cash':'17.82128608','at':'2026-12-13T12:00:00+00:00'}]},
      'positions':{'columns':{'id':{'type':'integer','pk':True},'portfolio_id':{'type':'integer','nullable':False},'quantity':{'type':'numeric','unsigned':True},'fee':{'type':'numeric'},'pnl':{'type':'numeric'},'status':{'type':'text'},'ownership':{'type':'text'},'enabled':{'type':'boolean'},'details':{'type':'json'}},'foreign_keys':[{'columns':['portfolio_id'],'table':'portfolios','references':['id']}],'rows':[{'id':3081,'portfolio_id':77,'quantity':'0.000987260020337998','fee':'0.004379528574645519','pnl':'-0.4572072923183441','status':'DUST','ownership':'SYNTHETIC_ROBOT','enabled':1,'details':{'fixture':True}}]}}}
