"""Dashboard authentication. No project settings, dotenv or trading imports."""
from __future__ import annotations
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit
import jwt
from argon2 import PasswordHasher, Type, extract_parameters
from argon2.exceptions import Argon2Error
from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

JWT_ALGORITHM = 'HS256'
ISSUER = AUDIENCE = 'cryptotrade-dashboard'
ROLES = {'read-only', 'operator', 'administrator'}
REQUIRED = ['sub','role','exp','iat','nbf','jti','iss','aud','ver','epoch','store']
HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4, type=Type.ID)
log = logging.getLogger('webapi.security')
bearer_scheme = HTTPBearer(auto_error=False)

class SecurityConfigurationError(RuntimeError):
    pass

def allowed_origins():
    values = tuple(x.strip() for x in os.getenv('API_CORS_ORIGINS','http://localhost:5173,http://127.0.0.1:5173').split(',') if x.strip())
    if not values:
        raise SecurityConfigurationError('Explicit API origins required')
    for value in values:
        p = urlsplit(value)
        if p.scheme not in {'http','https'} or not p.hostname or p.username or p.password or p.path or p.query or p.fragment or '*' in value:
            raise SecurityConfigurationError('Invalid API origin')
        if p.scheme != 'https' and p.hostname not in {'localhost','127.0.0.1','::1'}:
            raise SecurityConfigurationError('External origins require HTTPS')
    return values

def require_origin(origin, required=False):
    if (required and not origin) or (origin and origin not in allowed_origins()):
        raise HTTPException(403, 'Origin not allowed')

def client_origin(request: Request):
    """ASGI must retain the transport peer: disable uvicorn proxy_headers."""
    try:
        peer = ipaddress.ip_address(request.client.host if request.client else '')
        networks = [ipaddress.ip_network(v.strip()) for v in os.getenv('API_TRUSTED_PROXIES','').split(',') if v.strip()]
        trusted = lambda ip: any(ip in net for net in networks)
        if not trusted(peer):
            return str(peer)
        forwarded = request.headers.get('x-forwarded-for')
        if not forwarded:
            return str(peer)
        chain = forwarded.split(',')
        if len(chain) > 20:
            raise ValueError()
        for value in reversed(chain):
            if not trusted(peer):
                break
            peer = ipaddress.ip_address(value.strip())
        return str(peer)
    except ValueError:
        raise HTTPException(400,'Invalid client origin') from None

class Security:
    def __init__(self):
        raw = os.getenv('API_JWT_SECRET','')
        if not re.fullmatch(r'[0-9a-fA-F]{64,128}',raw) or len(raw) % 2:
            raise SecurityConfigurationError('API_JWT_SECRET must be 32-64 random bytes encoded as hex')
        self.key = bytes.fromhex(raw)
        if len(set(self.key)) < 16 or os.getenv('API_JWT_ALGORITHM','HS256') != JWT_ALGORITHM:
            raise SecurityConfigurationError('Weak key or unsupported JWT algorithm')
        if any(os.getenv(k) for k in ('API_PASSWORD','API_VIEWER_PASSWORD','API_OPERATOR_PASSWORD')):
            raise SecurityConfigurationError('Plaintext API passwords are no longer supported')
        try:
            self.ttl = int(os.getenv('API_JWT_EXPIRE_MINUTES','15')) * 60
        except ValueError:
            raise SecurityConfigurationError('Invalid token lifetime') from None
        if not 60 <= self.ttl <= 1800:
            raise SecurityConfigurationError('Token lifetime must be 1-30 minutes')
        self.auth_path = self.path('API_AUTH_FILE')
        self.state_path = self.path('API_SECURITY_STATE_PATH')
        if self.auth_path == self.state_path or self.state_path.suffix != '.sqlite3' or not self.state_path.parent.is_dir():
            raise SecurityConfigurationError('Separate existing security directory required')
        allowed_origins()
        try:
            for value in os.getenv('API_TRUSTED_PROXIES','').split(','):
                if value.strip(): ipaddress.ip_network(value.strip())
        except ValueError:
            raise SecurityConfigurationError('Invalid trusted proxy network') from None
        self.config()
        for user in self.config()['users'].values():
            for default in ('admin', 'password', 'changeme', 'change-me', 'viewer', 'operator'):
                try:
                    if HASHER.verify(user['password_hash'], default):
                        raise SecurityConfigurationError('Default passwords are forbidden')
                except Argon2Error:
                    pass
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS security_meta (name TEXT PRIMARY KEY, value TEXT NOT NULL)')
            db.execute('INSERT OR IGNORE INTO security_meta VALUES (?,?)', ('generation',secrets.token_hex(16)))
            self.store_generation = db.execute('SELECT value FROM security_meta WHERE name=?',('generation',)).fetchone()[0]
            db.execute('CREATE TABLE IF NOT EXISTS revoked (jti TEXT PRIMARY KEY, expires REAL NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS attempts (bucket TEXT PRIMARY KEY, failures INTEGER NOT NULL, expires REAL NOT NULL, blocked REAL NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS tickets (ticket TEXT PRIMARY KEY, token TEXT NOT NULL, path TEXT NOT NULL, origin TEXT NOT NULL, expires REAL NOT NULL)')
    @staticmethod
    def path(name):
        value = os.getenv(name,'')
        if not value or not Path(value).is_absolute():
            raise SecurityConfigurationError(f'{name} must be an explicit absolute path')
        return Path(value).resolve()
    def config(self):
        try:
            data = json.loads(self.auth_path.read_text(encoding='utf-8'))
            if not isinstance(data['session_epoch'],str) or len(data['session_epoch']) < 16 or not data['users']:
                raise ValueError()
            for name, user in data['users'].items():
                if not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{0,99}',name) or user['role'] not in ROLES:
                    raise ValueError()
                p = extract_parameters(user['password_hash'])
                if p.type != Type.ID or not 65536 <= p.memory_cost <= 262144 or not 3 <= p.time_cost <= 10 or not 1 <= p.parallelism <= 8 or p.salt_len < 16 or p.hash_len < 32:
                    raise ValueError()
                if type(user.get('session_version')) is not int or user['session_version'] < 1 or type(user.get('enabled')) is not bool:
                    raise ValueError()
            return data
        except (OSError,ValueError,KeyError,TypeError,AttributeError,Argon2Error):
            raise SecurityConfigurationError('Invalid authentication file; details omitted') from None
    @contextmanager
    def db(self):
        db = sqlite3.connect(self.state_path,timeout=5,isolation_level=None)
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
    def digest(self,value):
        return hmac.new(self.key,value.encode(),hashlib.sha256).hexdigest()
    @staticmethod
    def version(user):
        return hashlib.sha256(json.dumps(user,sort_keys=True).encode()).hexdigest()
    def authenticate(self,username,password,origin):
        config = self.config()
        name = username.strip().lower()
        buckets = [(self.digest('account:'+name),5),(self.digest('origin:'+origin),20)]
        now, limited, valid = time.time(), 0, False
        with self.db() as db:
            db.execute('DELETE FROM attempts WHERE expires<=?',(now,))
            rows = {k:db.execute('SELECT failures,expires,blocked FROM attempts WHERE bucket=?',(k,)).fetchone() for k,_ in buckets}
            for key,limit in buckets:
                row = rows[key]
                if row and (row[0]>=limit or row[2]>now):
                    limited = max(limited,int(max(row[2],row[1] if row[0]>=limit else 0)-now)+1)
            if db.execute('SELECT COUNT(*) FROM attempts').fetchone()[0]>=10000:
                limited = max(limited,60)
            if not limited:
                user = config['users'].get(name)
                check = user or next(iter(config['users'].values()))
                try:
                    valid = HASHER.verify(check['password_hash'],password) and bool(user and user['enabled'])
                except Argon2Error:
                    valid = False
                if password.lower() in {'admin','password','changeme','change-me','viewer','operator'}:
                    valid = False
                if valid:
                    db.execute('DELETE FROM attempts WHERE bucket=?',(buckets[0][0],))
                else:
                    for key,_ in buckets:
                        row = rows[key]
                        count = (row[0] if row else 0)+1
                        expiry = row[1] if row else now+900
                        delay = min(900,2**min(count-2,10)) if count>=3 else 0
                        db.execute('INSERT OR REPLACE INTO attempts VALUES (?,?,?,?)',(key,count,expiry,now+delay))
        if limited:
            log.warning('login_throttled account=%s origin=%s',buckets[0][0][:12],buckets[1][0][:12])
            raise HTTPException(429,'Login temporarily blocked',headers={'Retry-After':str(limited)})
        if not valid:
            log.warning('login_failed account=%s origin=%s',buckets[0][0][:12],buckets[1][0][:12])
            return None
        return {'username':name,'role':config['users'][name]['role']}
    def issue(self,subject,role):
        config = self.config()
        user = config['users'].get(subject)
        if not user or not user['enabled'] or user['role'] != role:
            raise HTTPException(401,'Invalid identity')
        now = int(time.time())
        return jwt.encode(dict(sub=subject,role=role,iat=now,nbf=now,exp=now+self.ttl,jti=secrets.token_hex(16),iss=ISSUER,aud=AUDIENCE,ver=self.version(user),epoch=config['session_epoch'],store=self.store_generation),self.key,algorithm=JWT_ALGORITHM)
    def decode(self,token):
        try:
            p = jwt.decode(token,self.key,algorithms=[JWT_ALGORITHM],issuer=ISSUER,audience=AUDIENCE,options={'require':REQUIRED})
            if any(type(p[k]) is not int for k in ('iat','nbf','exp')) or not 0 < p['exp']-p['iat'] <= self.ttl or p['nbf'] != p['iat'] or not re.fullmatch(r'[0-9a-f]{32}',p['jti']):
                raise ValueError()
            config = self.config()
            user = config['users'].get(p['sub'])
            if not user or not user['enabled'] or p['role']!=user['role'] or p['epoch']!=config['session_epoch'] or not hmac.compare_digest(p['ver'],self.version(user)):
                raise ValueError()
            with self.db() as db:
                generation = db.execute('SELECT value FROM security_meta WHERE name=?',('generation',)).fetchone()
                if not generation or p['store'] != generation[0]:
                    raise ValueError()
                db.execute('DELETE FROM revoked WHERE expires<=?',(time.time(),))
                if db.execute('SELECT 1 FROM revoked WHERE jti=?',(p['jti'],)).fetchone():
                    raise ValueError()
                if p['exp'] <= time.time():
                    raise ValueError()
            return p
        except (jwt.InvalidTokenError,ValueError,TypeError,KeyError):
            raise HTTPException(401,'Invalid or expired session') from None
    def revoke(self,token):
        p = self.decode(token)
        with self.db() as db:
            db.execute('INSERT OR REPLACE INTO revoked VALUES (?,?)',(p['jti'],p['exp']))
    def ticket(self,token,path,origin):
        p = self.decode(token)
        ticket = secrets.token_urlsafe(32)
        with self.db() as db:
            db.execute('DELETE FROM tickets WHERE expires<=?',(time.time(),))
            if db.execute('SELECT COUNT(*) FROM tickets').fetchone()[0]>=1000:
                raise HTTPException(429,'Too many socket tickets')
            db.execute('INSERT INTO tickets VALUES (?,?,?,?,?)',(self.digest(ticket),token,path,origin,min(time.time()+20,p['exp'])))
        return ticket
    def redeem(self,ticket,path,origin):
        with self.db() as db:
            row = db.execute('SELECT token,path,origin,expires FROM tickets WHERE ticket=?',(self.digest(ticket),)).fetchone()
            db.execute('DELETE FROM tickets WHERE ticket=?',(self.digest(ticket),))
        if not row or row[1]!=path or row[2]!=origin or row[3]<=time.time():
            raise HTTPException(401,'Invalid socket ticket')
        self.decode(row[0])
        return row[0]

_security = None
_lock = threading.Lock()
def security():
    global _security
    with _lock:
        if _security is None: _security = Security()
        return _security

def authenticate(username,password,origin='local'):
    return security().authenticate(username,password,origin)
def create_access_token(subject,role):
    return security().issue(subject,role)
def get_current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)) -> dict[str,str]:
    if credentials is None or credentials.scheme.lower()!='bearer':
        raise HTTPException(401,'Missing authorization token')
    p = security().decode(credentials.credentials)
    return {'username':p['sub'],'role':p['role']}
def require_roles(*roles):
    def dependency(user: dict[str,str] = Depends(get_current_user)):
        if user['role'] not in roles: raise HTTPException(403,'Insufficient role permissions')
        return user
    return dependency

def login_response(payload,request):
    require_origin(request.headers.get('origin'))
    user = authenticate(payload.username,payload.password,client_origin(request))
    if user is None: raise HTTPException(401,'Invalid credentials')
    return dict(access_token=create_access_token(user['username'],user['role']),token_type='bearer',role=user['role'])

SOCKET_PATHS = {'/ws/monitor','/ws/observability','/mock/ws/timeline','/mock/ws/notifications','/mock/ws/scheduler'}
session_router = APIRouter()
class TicketRequest(BaseModel):
    path: str = Field(max_length=64)
@session_router.post('/auth/logout',status_code=204)
def logout(request: Request,credentials=Depends(bearer_scheme),_user=Depends(get_current_user)):
    require_origin(request.headers.get('origin'))
    security().revoke(credentials.credentials)
@session_router.post('/auth/ws-ticket')
def ws_ticket(payload: TicketRequest,request: Request,credentials=Depends(bearer_scheme),_user=Depends(get_current_user)):
    origin = request.headers.get('origin')
    require_origin(origin,required=True)
    if payload.path not in SOCKET_PATHS: raise HTTPException(422,'Invalid socket path')
    return {'ticket':security().ticket(credentials.credentials,'/api/v1'+payload.path,origin),'expires_in':20}

async def accept_socket(websocket: WebSocket):
    try:
        origin = websocket.headers.get('origin')
        require_origin(origin,required=True)
        if websocket.query_params: raise HTTPException(401,'Query credentials forbidden')
        protocols = websocket.scope.get('subprotocols',[])
        if len(protocols)!=2 or protocols[0]!='cryptotrade.v1' or not protocols[1].startswith('ticket.'):
            raise HTTPException(401,'Socket ticket required')
        token = security().redeem(protocols[1][7:],websocket.url.path,origin)
    except HTTPException:
        await websocket.close(code=1008)
        return None
    await websocket.accept(subprotocol='cryptotrade.v1')
    return token
async def socket_session_valid(websocket: WebSocket,token):
    try:
        security().decode(token)
        return True
    except (HTTPException,SecurityConfigurationError,sqlite3.Error):
        await websocket.close(code=1008)
        return False
