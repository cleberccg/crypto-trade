"""Short-lived empty research test database. Never copies the running research ledger."""
import json,re,secrets
from pathlib import Path
import psycopg
from psycopg import sql
ROOT=Path(__file__).resolve().parents[1]
class ResearchTestDatabase:
    def __init__(self):
        self.name='cryptotrade_research_test_'+secrets.token_hex(12)
        private=ROOT/'secrets/research-local'
        self._config=json.loads((private/'config.json').read_text(encoding='utf-8'))
        self._password=(private/'postgres-admin.key').read_text().strip();self.created=False
    def admin(self):return psycopg.connect(host='127.0.0.1',port=55432,dbname='cryptotrade_research',user='research_bootstrap',password=self._password,autocommit=True)
    def create(self):
        with self.admin() as c:c.execute(sql.SQL('CREATE DATABASE {} OWNER research_migrator TEMPLATE template0 ENCODING \'UTF8\'').format(sql.Identifier(self.name)))
        self.created=True
        with psycopg.connect(host='127.0.0.1',port=55432,dbname=self.name,user='research_migrator',password=self._config['migrator_password']) as c:
            c.execute('CREATE SCHEMA research AUTHORIZATION research_migrator');c.execute('CREATE SCHEMA legacy_fixture AUTHORIZATION research_migrator')
            c.execute('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
            for statement in (ROOT/'infra/research/schema.sql').read_text(encoding='utf-8-sig').split(';'):
                if statement.strip():c.execute(statement)
            c.execute('GRANT USAGE ON SCHEMA research TO research_app')
            c.execute('GRANT SELECT ON ALL TABLES IN SCHEMA research TO research_app')
            c.execute('GRANT INSERT,UPDATE,DELETE ON research.sessions,research.login_attempts,research.experiments,research.equity_points,research.preferences,research.market_cache TO research_app')
            c.execute('GRANT INSERT,UPDATE ON research.instruments TO research_app')
            c.execute('GRANT INSERT ON research.audit,research.macro_observations TO research_app')
            c.execute('GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA research TO research_app')
        return self.name
    def close(self):
        if self.created:
            if not re.fullmatch(r'cryptotrade_research_test_[a-f0-9]{24}',self.name):raise RuntimeError('Refusing non-test database cleanup')
            with self.admin() as c:c.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(self.name)))
            self.created=False
