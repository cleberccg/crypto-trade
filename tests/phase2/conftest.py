"""Stage-2 tests only. Dedicated research PostgreSQL; no financial source access."""
import json,os,secrets
from pathlib import Path
import pytest
from sqlalchemy import text
os.environ.update(RESEARCH_MODE='1',PYTHON_DOTENV_DISABLED='1',POLARS_MAX_THREADS='1')
from research_platform.config import engine_for
from research_platform.auth import HASHER,Auth

@pytest.fixture(scope='session')
def migrator():
    engine=engine_for('research_migrator');yield engine;engine.dispose()
@pytest.fixture(scope='session')
def app_engine():
    engine=engine_for();yield engine;engine.dispose()
@pytest.fixture
def identity(migrator):
    username='pytest_'+secrets.token_hex(8);password=secrets.token_urlsafe(24)
    with migrator.begin() as c:
        user=dict(c.execute(text("INSERT INTO research.users(username,password_hash,role) VALUES (:u,:p,'researcher') RETURNING *"),{'u':username,'p':HASHER.hash(password)}).mappings().one())
    yield user,password
    with migrator.begin() as c:
        c.execute(text('DELETE FROM research.sessions WHERE user_id=:u'),{'u':user['id']})
        c.execute(text('DELETE FROM research.preferences WHERE user_id=:u'),{'u':user['id']})
        c.execute(text('DELETE FROM research.audit WHERE user_id=:u'),{'u':user['id']})
        c.execute(text('DELETE FROM research.experiments WHERE user_id=:u'),{'u':user['id']})
        c.execute(text('DELETE FROM research.users WHERE id=:u'),{'u':user['id']})
@pytest.fixture
def auth(app_engine):return Auth(app_engine,secrets.token_hex(32))
