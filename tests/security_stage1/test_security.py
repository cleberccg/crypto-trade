from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import secrets
import sqlite3
from types import SimpleNamespace
import jwt
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from webapi import security as auth
from webapi.app import create_app

PASSWORD='Synthetic-only-password-2026!'

def headers(name='admin',role='administrator'):
    return {'Authorization':'Bearer '+auth.create_access_token(name,role)}

@pytest.mark.parametrize('key',['API_AUTH_FILE','API_SECURITY_STATE_PATH','API_JWT_SECRET'])
def test_missing_configuration_fails_closed(key,monkeypatch):
    monkeypatch.delenv(key)
    with pytest.raises(auth.SecurityConfigurationError): auth.Security()

@pytest.mark.parametrize('key,value',[('API_PASSWORD','admin'),('API_JWT_SECRET','change-me-in-production-please-use-32-plus-chars'),('API_JWT_SECRET','00'*32),('API_JWT_ALGORITHM','none'),('API_JWT_EXPIRE_MINUTES','480')])
def test_insecure_configuration_rejected(key,value,monkeypatch):
    monkeypatch.setenv(key,value)
    with pytest.raises(auth.SecurityConfigurationError): auth.Security()

def test_default_password_hash_rejected():
    path=Path(os.environ['API_AUTH_FILE'])
    data=json.loads(path.read_text())
    data['users']['admin']['password_hash']=auth.HASHER.hash('admin')
    path.write_text(json.dumps(data))
    with pytest.raises(auth.SecurityConfigurationError): auth.Security()

def test_password_validation_and_safe_logs(caplog):
    assert auth.authenticate('admin','wrong','192.0.2.1') is None
    assert auth.authenticate('unknown','wrong','192.0.2.2') is None
    assert auth.authenticate('admin',PASSWORD,'192.0.2.3')['role']=='administrator'
    assert PASSWORD not in caplog.text and 'wrong' not in caplog.text and '$argon2' not in caplog.text

@pytest.mark.parametrize('claim',auth.REQUIRED)
def test_missing_required_claims(claim):
    manager=auth.security()
    p=manager.decode(manager.issue('admin','administrator'))
    del p[claim]
    with pytest.raises(HTTPException): manager.decode(jwt.encode(p,manager.key,algorithm='HS256'))

@pytest.mark.parametrize('mutation',['tampered','expired','future','role','identity','algorithm','lifetime','numeric_date'])
def test_invalid_tokens(mutation):
    m=auth.security()
    token=m.issue('admin','administrator')
    p=m.decode(token)
    if mutation=='tampered': token=token[:-12]+secrets.token_urlsafe(9)
    elif mutation=='expired': p.update(iat=p['iat']-1000,nbf=p['nbf']-1000,exp=p['iat']-1)
    elif mutation=='future': p.update(iat=p['iat']+60,nbf=p['nbf']+60,exp=p['exp']+60)
    elif mutation=='role': p['role']='read-only'
    elif mutation=='identity': p['sub']='absent'
    elif mutation=='lifetime': p['exp']=p['iat']+3600
    elif mutation=='numeric_date': p['iat']=str(p['iat'])
    if mutation!='tampered': token=jwt.encode(p,m.key,algorithm='HS384' if mutation=='algorithm' else 'HS256')
    with pytest.raises(HTTPException): m.decode(token)

def test_revocation_durable_and_config_invalidation():
    m=auth.security()
    token=m.issue('admin','administrator')
    m.revoke(token)
    other=auth.Security()
    with pytest.raises(HTTPException): other.decode(token)
    token=m.issue('viewer','read-only')
    path=Path(os.environ['API_AUTH_FILE'])
    data=json.loads(path.read_text())
    data['users']['viewer']['session_version']+=1
    path.write_text(json.dumps(data))
    with pytest.raises(HTTPException): m.decode(token)
    token=m.issue('admin','administrator')
    data['session_epoch']=secrets.token_hex(16)
    path.write_text(json.dumps(data))
    with pytest.raises(HTTPException): m.decode(token)

def test_signing_key_rotation_invalidates_tokens(monkeypatch):
    token=auth.create_access_token('admin','administrator')
    monkeypatch.setenv('API_JWT_SECRET',secrets.token_hex(32))
    with pytest.raises(HTTPException): auth.Security().decode(token)

def test_rate_limit_account_and_origin(monkeypatch):
    m=auth.security()
    clock=[1000.0]
    monkeypatch.setattr(auth,'time',SimpleNamespace(time=lambda:clock[0]))
    for i in range(3): assert m.authenticate('admin','wrong',f'192.0.2.{i}') is None
    with pytest.raises(HTTPException) as error: m.authenticate('ADMIN',PASSWORD,'192.0.2.100')
    assert error.value.status_code==429
    clock[0]+=3
    assert m.authenticate('admin',PASSWORD,'192.0.2.100')
    for i in range(3): assert m.authenticate(f'unknown{i}','wrong','198.51.100.1') is None
    with pytest.raises(HTTPException) as error: m.authenticate('viewer',PASSWORD,'198.51.100.1')
    assert error.value.status_code==429
    clock[0]+=901
    assert m.authenticate('viewer',PASSWORD,'198.51.100.1')

def test_login_routes_share_policy_and_logout(monkeypatch):
    # Both actual handlers, same durable limiter, without importing full services again.
    from webapi.live_routes import login as monitor_login
    from webapi.routers import login as full_login
    from webapi.schemas import LoginRequest,LoginResponse
    app=FastAPI()
    app.post('/monitor',response_model=LoginResponse)(monitor_login)
    app.post('/full',response_model=LoginResponse)(full_login)
    app.include_router(auth.session_router)
    client=TestClient(app)
    for path in ['/monitor','/full','/monitor']:
        assert client.post(path,json={'username':'admin','password':'wrong'}).status_code==401
    assert client.post('/full',json={'username':'admin','password':PASSWORD}).status_code==429
    token=auth.create_access_token('viewer','read-only')
    response=client.post('/auth/logout',headers={'Authorization':'Bearer '+token})
    assert response.status_code==204
    with pytest.raises(HTTPException): auth.security().decode(token)

@pytest.mark.parametrize('trusted,xff,expected',[
    ('','203.0.113.8','127.0.0.1'),('127.0.0.1/32','203.0.113.8','203.0.113.8'),
    ('127.0.0.1/32','192.0.2.1, 198.51.100.2','198.51.100.2')])
def test_trusted_proxy_chain(trusted,xff,expected,monkeypatch):
    from starlette.requests import Request
    monkeypatch.setenv('API_TRUSTED_PROXIES',trusted)
    request=Request({'type':'http','client':('127.0.0.1',1),'headers':[(b'x-forwarded-for',xff.encode())]})
    assert auth.client_origin(request)==expected

def socket_app():
    from webapi.routers import router
    from webapi.mock_api_router import router as mocks
    app=FastAPI()
    app.include_router(auth.session_router,prefix='/api/v1')
    app.include_router(router,prefix='/api/v1')
    app.include_router(mocks,prefix='/api/v1/mock')
    return app

SOCKETS=sorted(auth.SOCKET_PATHS)
@pytest.mark.parametrize('path',SOCKETS)
@pytest.mark.parametrize('origin',[None,'https://evil.example','http://localhost:5173'])
def test_all_websockets_reject_unauthenticated(path,origin):
    client=TestClient(socket_app())
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect('/api/v1'+path,headers={'Origin':origin} if origin else {}): pass

def test_websocket_ticket_consumption_origin_and_expiration(monkeypatch):
    client=TestClient(socket_app())
    origin='http://localhost:5173'
    token=auth.create_access_token('admin','administrator')
    m=auth.security()
    path='/ws/monitor'
    def ticket():
        response=client.post('/api/v1/auth/ws-ticket',json={'path':path},headers={'Authorization':'Bearer '+token,'Origin':origin})
        assert response.status_code==200
        return response.json()['ticket']
    t=ticket()
    with client.websocket_connect('/api/v1'+path,headers={'Origin':origin},subprotocols=['cryptotrade.v1','ticket.'+t]) as ws:
        assert ws.receive_json()['event']=='monitor_tick'
        m.revoke(token)
        with pytest.raises(WebSocketDisconnect): ws.receive_json()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect('/api/v1'+path,headers={'Origin':origin},subprotocols=['cryptotrade.v1','ticket.'+t]): pass
    token=m.issue('admin','administrator')
    t=ticket()
    with m.db() as db: db.execute('UPDATE tickets SET expires=0')
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect('/api/v1'+path,headers={'Origin':origin},subprotocols=['cryptotrade.v1','ticket.'+t]): pass
    t=ticket()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect('/api/v1'+path,headers={'Origin':'https://evil.example'},subprotocols=['cryptotrade.v1','ticket.'+t]): pass
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect('/api/v1'+path+'?token='+token,headers={'Origin':origin}): pass

def test_existing_socket_expires(monkeypatch):
    m=auth.security()
    token=m.issue('admin','administrator')
    p=m.decode(token)
    now=int(__import__('time').time())
    p.update(iat=now-55,nbf=now-55,exp=now+5)
    token=jwt.encode(p,m.key,algorithm='HS256')
    t=m.ticket(token,'/api/v1/ws/monitor','http://localhost:5173')
    with TestClient(socket_app()).websocket_connect('/api/v1/ws/monitor',headers={'Origin':'http://localhost:5173'},subprotocols=['cryptotrade.v1','ticket.'+t]) as ws:
        ws.receive_json()
        with pytest.raises(WebSocketDisconnect):
            for _ in range(4): ws.receive_json()

def test_restrictive_api_and_mock_namespace(monkeypatch):
    app=create_app(read_only=False)
    client=TestClient(app)
    assert client.get('/api/v1/mock/jobs',headers=headers()).status_code==404
    assert client.get('/api/v1/jobs',headers=headers()).status_code==404
    assert client.get('/health',headers={'Origin':'https://evil.example'}).status_code==403
    assert client.get('/health',headers={'Host':'evil.example'}).status_code==400
    monkeypatch.setenv('API_ENABLE_MOCK_ROUTES','1')
    with pytest.raises(auth.SecurityConfigurationError): create_app(read_only=False)
    monkeypatch.setenv('APP_ENV','development')
    client=TestClient(create_app(read_only=False))
    response=client.get('/api/v1/mock/jobs',headers=headers())
    assert response.status_code==200
    assert response.headers['X-CryptoTrade-Data-Source']=='SIMULATED'
    assert client.get('/api/v1/jobs',headers=headers()).status_code==404

@pytest.mark.parametrize('value',['*','http://example.com','https://example.com/path'])
def test_invalid_cors_configuration(value,monkeypatch):
    monkeypatch.setenv('API_CORS_ORIGINS',value)
    with pytest.raises(auth.SecurityConfigurationError): create_app(True)

def test_local_bind_default_and_external_opt_in(monkeypatch):
    # uvicorn is not needed to inspect bind policy.
    import sys
    monkeypatch.setitem(sys.modules,'uvicorn',SimpleNamespace())
    from webapi.__main__ import bind_host
    assert bind_host()=='127.0.0.1'
    monkeypatch.setenv('API_BIND_HOST','0.0.0.0')
    with pytest.raises(RuntimeError): bind_host()
    monkeypatch.setenv('API_ALLOW_EXTERNAL_BIND','1')
    assert bind_host()=='0.0.0.0'

def test_operational_guard_blocks_production_network_and_subprocess():
    import socket, subprocess
    with pytest.raises(PermissionError): socket.create_connection(('api.binance.com',443))
    with pytest.raises(PermissionError): subprocess.Popen(['never-run'])
    with pytest.raises(PermissionError): sqlite3.connect('C:/not-lab.sqlite3')
    # A synthetic poison path confirms writes outside the lab are denied.
    with pytest.raises(PermissionError): Path('C:/stage1-must-not-exist').write_text('blocked')

def test_provisioning_is_offline_and_does_not_emit_secrets(tmp_path,capsys):
    from scripts.provision_api_security import provision
    target=tmp_path/'provision'
    with pytest.raises(ValueError): provision(target,'admin','administrator','admin')
    path=provision(target,'viewer','read-only',PASSWORD)
    data=json.loads(path.read_text())
    assert data['users']['viewer']['password_hash'].startswith('$argon2id$')
    assert PASSWORD not in path.read_text()
    assert capsys.readouterr().out==''

@pytest.mark.parametrize('path',SOCKETS)
def test_authenticated_socket_revokes_before_next_payload(path,monkeypatch):
    from webapi import routers, mock_api_router
    monkeypatch.setattr(routers,'get_observability_snapshot',lambda *a:{})
    monkeypatch.setattr(routers,'stream_tail_lines',lambda *a,**k:[])
    for name in ('execution_timeline_snapshot','notifications_snapshot','scheduler_snapshot'):
        monkeypatch.setattr(mock_api_router,name,lambda:{})
    app=socket_app()
    app.dependency_overrides[routers.get_db_session]=lambda: iter(())
    origin='http://localhost:5173'
    manager=auth.security()
    token=manager.issue('viewer','read-only')
    ticket=manager.ticket(token,'/api/v1'+path,origin)
    with TestClient(app).websocket_connect('/api/v1'+path,headers={'Origin':origin},subprotocols=['cryptotrade.v1','ticket.'+ticket]) as ws:
        assert ws.receive_json()['event'].endswith('_tick')
        manager.revoke(token)
        with pytest.raises(WebSocketDisconnect): ws.receive_json()

def test_recreating_security_store_invalidates_old_tokens():
    manager=auth.security()
    token=manager.issue('admin','administrator')
    manager.state_path.unlink()
    replacement=auth.Security()
    with pytest.raises(HTTPException): replacement.decode(token)

def test_token_and_ticket_survive_service_restart_but_ticket_is_single_use():
    manager=auth.security()
    token=manager.issue('admin','administrator')
    ticket=manager.ticket(token,'/api/v1/ws/monitor','http://localhost:5173')
    replacement=auth.Security()
    assert replacement.redeem(ticket,'/api/v1/ws/monitor','http://localhost:5173')==token
    with pytest.raises(HTTPException): replacement.redeem(ticket,'/api/v1/ws/monitor','http://localhost:5173')

def test_validation_response_never_echoes_password():
    secret='SENSITIVE-SYNTHETIC-'*30
    response=TestClient(create_app(True)).post('/api/v1/auth/login',json={'username':'admin','password':secret})
    assert response.status_code==422
    assert secret not in response.text and 'SENSITIVE' not in response.text

def test_disabled_user_and_changed_permissions_invalidate_sessions():
    manager=auth.security()
    token=manager.issue('operator','operator')
    path=Path(os.environ['API_AUTH_FILE'])
    data=json.loads(path.read_text())
    data['users']['operator']['role']='read-only'
    path.write_text(json.dumps(data))
    with pytest.raises(HTTPException): manager.decode(token)
    token=manager.issue('operator','read-only')
    data['users']['operator']['enabled']=False
    path.write_text(json.dumps(data))
    with pytest.raises(HTTPException): manager.decode(token)

def test_invalid_security_configuration_fails_closed_at_runtime():
    app=create_app(True)
    token=auth.create_access_token('admin','administrator')
    Path(os.environ['API_AUTH_FILE']).write_text('{invalid')
    response=TestClient(app).get('/api/v1/platform/status',headers={'Authorization':'Bearer '+token})
    assert response.status_code==503
    assert 'password_hash' not in response.text

def test_harness_denies_reading_original_credentials():
    import __main__
    original=__main__.PROJECT
    with pytest.raises(PermissionError): (original/'.env').read_bytes()

def test_alternative_api_entrypoints_enforce_same_bind_and_proxy_policy(monkeypatch):
    import ast
    import argparse
    import sys
    source=Path('main.py').read_text(encoding='utf-8-sig')
    definitions=[node for node in ast.parse(source).body if isinstance(node,ast.FunctionDef) and node.name=='cmd_api']
    assert len(definitions)==2
    calls=[]
    stub=SimpleNamespace(run=lambda *args,**kwargs:calls.append((args,kwargs)))
    monkeypatch.setitem(sys.modules,'uvicorn',stub)
    monkeypatch.delitem(sys.modules,'webapi.__main__',raising=False)
    for definition in definitions:
        namespace={'argparse':argparse}
        exec(compile(ast.Module(body=[definition],type_ignores=[]),'api-entrypoint','exec'),namespace)
        namespace['cmd_api'](argparse.Namespace(host=None,port=8000,reload=False))
        assert calls[-1][1]['host']=='127.0.0.1'
        assert calls[-1][1]['proxy_headers'] is False
        assert calls[-1][1]['access_log'] is False
        with pytest.raises(RuntimeError): namespace['cmd_api'](argparse.Namespace(host='0.0.0.0',port=8000,reload=False))
    assert len(calls)==2
