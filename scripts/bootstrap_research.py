"""Explicit bootstrap of the dedicated research database ONLY."""
import json,secrets,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import psycopg
from psycopg import sql
from argon2 import PasswordHasher
from research_platform.config import PRIVATE,ROOT,connection_url,engine_for,guard_database
from sqlalchemy import text

def bootstrap():
    config=json.loads((PRIVATE/'config.json').read_text(encoding='utf-8'))
    url=connection_url('research_bootstrap')
    with psycopg.connect(host=url.host,port=url.port,dbname=url.database,user=url.username,password=url.password,autocommit=True) as c:
        assert c.execute('SELECT current_database()').fetchone()[0]=='cryptotrade_research'
        for role,key in [('research_migrator','migrator_password'),('research_app','app_password')]:
            if not c.execute('SELECT 1 FROM pg_roles WHERE rolname=%s',(role,)).fetchone():
                c.execute(sql.SQL('CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}').format(sql.Identifier(role),sql.Literal(config[key])))
        c.execute('GRANT CONNECT ON DATABASE cryptotrade_research TO research_migrator,research_app')
        c.execute('CREATE SCHEMA IF NOT EXISTS research AUTHORIZATION research_migrator')
        c.execute('GRANT USAGE ON SCHEMA research TO research_app')
        c.execute('CREATE SCHEMA IF NOT EXISTS legacy_fixture AUTHORIZATION research_migrator')
        c.execute('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
        c.execute('ALTER ROLE research_app SET search_path=research,public')
        c.execute('ALTER ROLE research_migrator SET search_path=research,public')
    engine=engine_for('research_migrator');guard_database(engine)
    with engine.begin() as c:
        # Versioned SQL belongs exclusively to the isolated research schema.
        for statement in (ROOT/'infra/research/schema.sql').read_text(encoding='utf-8-sig').split(';'):
            if statement.strip(): c.execute(text(statement))
        if not c.execute(text('SELECT id FROM users WHERE username=:name'),{'name':config['username']}).first():
            c.execute(text('INSERT INTO users(username,password_hash,role) VALUES (:name,:hash,:role)'),{'name':config['username'],'hash':PasswordHasher(time_cost=3,memory_cost=65536,parallelism=4).hash(config['login_password']),'role':'researcher'})
        c.execute(text("INSERT INTO settings VALUES ('mode',CAST(:value AS jsonb)) ON CONFLICT DO NOTHING"),{'value':json.dumps({'research':True,'live':False,'paper_operational':False})})
        c.execute(text('GRANT SELECT ON ALL TABLES IN SCHEMA research TO research_app'))
        c.execute(text('GRANT INSERT,UPDATE,DELETE ON sessions,login_attempts,experiments,equity_points,preferences,market_cache TO research_app'))
        c.execute(text('GRANT INSERT,UPDATE ON instruments TO research_app'))
        c.execute(text('GRANT INSERT ON audit,macro_observations TO research_app'))
        c.execute(text('GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA research TO research_app'))
    print('Dedicated PostgreSQL research schema ready; app role is not superuser. No original database accessed.')
if __name__=='__main__': bootstrap()
