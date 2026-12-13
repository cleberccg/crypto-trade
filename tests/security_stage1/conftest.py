"""Fixtures used ONLY by run_security_stage1_tests.py in a temporary copy."""
import json
import os
from pathlib import Path
import secrets
import tempfile
import pytest
if not os.getenv('CRYPTO_SECURITY_LAB_ROOT') or not Path.cwd().is_relative_to(Path(os.environ['CRYPTO_SECURITY_LAB_ROOT'])):
    raise RuntimeError('Run stage-1 tests exclusively through scripts/run_security_stage1_tests.py')
from webapi import security as auth

PASSWORD = 'Synthetic-only-password-2026!'
TEST_HASH = auth.HASHER.hash(PASSWORD)

def configure(directory):
    directory.mkdir(parents=True,exist_ok=True)
    document = {'session_epoch':secrets.token_hex(16),'users':{
        name:dict(role=role,enabled=True,session_version=1,password_hash=TEST_HASH)
        for name,role in [('admin','administrator'),('viewer','read-only'),('operator','operator')]}}
    path=directory/'users.json'
    path.write_text(json.dumps(document),encoding='utf-8')
    os.environ.update(API_AUTH_FILE=str(path),API_SECURITY_STATE_PATH=str(directory/'security.sqlite3'),
        API_JWT_SECRET=secrets.token_hex(32),API_ALLOWED_HOSTS='localhost,127.0.0.1,testserver',
        API_DASHBOARD_READONLY='1',API_ENABLE_PROCESS_CONTROL='0',API_JWT_EXPIRE_MINUTES='15')
    return document

configure(Path(tempfile.mkdtemp(prefix='initial-security-')))
from dataclasses import replace
from config.settings import settings
settings.logging = replace(settings.logging,log_dir=Path(tempfile.mkdtemp(prefix='isolated-logs-')))


@pytest.fixture(autouse=True)
def security_fixture(tmp_path,monkeypatch):
    # monkeypatch restores all environment changes made by configure().
    for key in ('API_AUTH_FILE','API_SECURITY_STATE_PATH','API_JWT_SECRET','API_ALLOWED_HOSTS','API_DASHBOARD_READONLY','API_ENABLE_PROCESS_CONTROL','API_JWT_EXPIRE_MINUTES'):
        monkeypatch.setenv(key,os.environ[key])
    configure(tmp_path/'auth')
    monkeypatch.setattr(auth,'_security',None)
    from fastapi.testclient import TestClient
    original=TestClient.__init__
    def init(self,*args,**kwargs):
        kwargs.setdefault('client',('127.0.0.1',50000))
        original(self,*args,**kwargs)
    monkeypatch.setattr(TestClient,'__init__',init)
    yield
