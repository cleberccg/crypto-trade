from __future__ import annotations
from dataclasses import dataclass,field
import json,os
from pathlib import Path
from sqlalchemy import create_engine,text
from sqlalchemy.engine import URL

ROOT=Path(__file__).resolve().parents[1]
PRIVATE=Path(os.environ.get('RESEARCH_PRIVATE_DIR',str(ROOT/'secrets/research-local'))).resolve()
RUNTIME=ROOT/'.research-local'

@dataclass(frozen=True)
class Settings:
    secret: str=field(repr=False)
    username: str
    port: int=8010
    frontend_port: int=5173
    pg_port: int=55432
    @classmethod
    def load(cls):
        if os.environ.get('RESEARCH_MODE')!='1': raise RuntimeError('Explicit RESEARCH_MODE=1 required')
        data=json.loads((PRIVATE/'config.json').read_text(encoding='utf-8'))
        secret=data['jwt_secret']
        if len(secret)!=64 or len(set(bytes.fromhex(secret)))<16: raise RuntimeError('Invalid research signing key')
        return cls(secret=secret,username=data['username'])

def research_database_name():
    candidate=os.environ.get('RESEARCH_TEST_DB')
    if candidate:
        import re
        if os.environ.get('RESEARCH_TEST_MODE')!='1' or os.environ.get('RESEARCH_MODE')!='1' or os.environ.get('RESEARCH_CONTAINER_MODE')=='1' or not re.fullmatch(r'cryptotrade_research_test_[a-f0-9]{24}',candidate):
            raise RuntimeError('Invalid isolated research test database')
        return candidate
    return 'cryptotrade_research'

def connection_url(role='research_app'):
    data=json.loads((PRIVATE/'config.json').read_text(encoding='utf-8'))
    password=(PRIVATE/'postgres-admin.key').read_text().strip() if role=='research_bootstrap' else data['migrator_password' if role=='research_migrator' else 'app_password']
    return URL.create('postgresql+psycopg',username=role,password=password,host='crypto-trade-postgres' if os.environ.get('RESEARCH_CONTAINER_MODE')=='1' else '127.0.0.1',port=5432 if os.environ.get('RESEARCH_CONTAINER_MODE')=='1' else 55432,database=research_database_name())

def engine_for(role='research_app'):
    return create_engine(connection_url(role),pool_size=2,max_overflow=0,pool_pre_ping=True,pool_timeout=5,
        connect_args={'connect_timeout':5,'options':'-c timezone=UTC -c statement_timeout=10000 -c application_name=cryptotrade-research'},echo=False,hide_parameters=True)

def guard_database(engine):
    allowed={('127.0.0.1',55432)}
    if os.environ.get('RESEARCH_CONTAINER_MODE')=='1' and os.environ.get('RESEARCH_MODE')=='1':allowed.add(('crypto-trade-postgres',5432))
    if engine.url.database!=research_database_name() or (engine.url.host,engine.url.port) not in allowed:
        raise RuntimeError('Research database boundary rejected')
    with engine.connect() as c:
        if c.execute(text('SELECT current_database()')).scalar()!=research_database_name(): raise RuntimeError('Wrong database')
