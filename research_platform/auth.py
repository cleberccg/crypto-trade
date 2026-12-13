"""PostgreSQL-backed research sessions; no operational credentials or clients."""
from __future__ import annotations
from datetime import datetime,timedelta,timezone
import hashlib,hmac,logging,secrets
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error
from fastapi import Depends,HTTPException,Request
from fastapi.security import HTTPBearer,HTTPAuthorizationCredentials
from sqlalchemy import text

HASHER=PasswordHasher(time_cost=3,memory_cost=65536,parallelism=4)
BEARER=HTTPBearer(auto_error=False)
ISSUER='cryptotrade-research-only'
REQUIRED=['sub','role','exp','iat','nbf','jti','iss','aud','ver']
UTC=timezone.utc
log=logging.getLogger('research.security')

class Auth:
    def __init__(self,engine,key): self.engine,self.key=engine,bytes.fromhex(key)
    def digest(self,value): return hmac.new(self.key,value.encode(),hashlib.sha256).hexdigest()
    def login(self,username,password,origin):
        name=username.strip().lower()
        buckets=[self.digest('account:'+name),self.digest('origin:'+origin)]
        now=datetime.now(UTC)
        valid=False;user=None;blocked=False
        with self.engine.begin() as c:
            for bucket in sorted(buckets):
                lock=int.from_bytes(bytes.fromhex(bucket[:16]),'big',signed=True)
                c.execute(text('SELECT pg_advisory_xact_lock(:lock)'),{'lock':lock})
            c.execute(text('DELETE FROM research.login_attempts WHERE window_until<:now'),{'now':now})
            attempts={r['bucket']:r for r in c.execute(text('SELECT * FROM research.login_attempts WHERE bucket IN (:a,:b)'),{'a':buckets[0],'b':buckets[1]}).mappings()}
            for bucket,limit in zip(buckets,[5,20]):
                row=attempts.get(bucket)
                if row and (row['blocked_until']>now or row['failures']>=limit): blocked=True
            if not blocked:
                user=c.execute(text('SELECT * FROM research.users WHERE username=:name'),{'name':name}).mappings().first()
                reference=user or c.execute(text('SELECT password_hash FROM research.users LIMIT 1')).mappings().first()
                try: valid=bool(reference and HASHER.verify(reference['password_hash'],password) and user and user['enabled'])
                except Argon2Error: valid=False
                if valid:
                    c.execute(text('DELETE FROM research.login_attempts WHERE bucket=:b'),{'b':buckets[0]})
                else:
                    for bucket in buckets:
                        row=attempts.get(bucket);failures=(row['failures'] if row else 0)+1
                        window=row['window_until'] if row else now+timedelta(minutes=15)
                        delay=min(900,2**min(failures-2,10)) if failures>=3 else 0
                        c.execute(text('INSERT INTO research.login_attempts VALUES (:b,:f,:until,:window) ON CONFLICT(bucket) DO UPDATE SET failures=EXCLUDED.failures,blocked_until=EXCLUDED.blocked_until,window_until=EXCLUDED.window_until'),{'b':bucket,'f':failures,'until':now+timedelta(seconds=delay),'window':window})
        if blocked:
            log.warning('login_throttled account=%s origin=%s',buckets[0][:12],buckets[1][:12])
            raise HTTPException(429,'Aguarde antes de tentar novamente.',headers={'Retry-After':'60'})
        if not valid:
            log.warning('login_failed account=%s origin=%s',buckets[0][:12],buckets[1][:12])
            raise HTTPException(401,'Credenciais inválidas.')
        return self.issue(user)
    def issue(self,user):
        now=datetime.now(UTC);expiry=now+timedelta(minutes=15);jti=secrets.token_hex(16)
        token=jwt.encode({'sub':str(user['id']),'role':user['role'],'iat':int(now.timestamp()),'nbf':int(now.timestamp()),'exp':int(expiry.timestamp()),'jti':jti,'iss':ISSUER,'aud':ISSUER,'ver':user['version']},self.key,algorithm='HS256')
        with self.engine.begin() as c:
            c.execute(text('DELETE FROM research.sessions WHERE expires_at<now()'))
            c.execute(text('INSERT INTO research.sessions VALUES (:id,:user,:expires,false)'),{'id':jti,'user':user['id'],'expires':expiry})
        return {'access_token':token,'token_type':'bearer','role':user['role'],'expires_in':900}
    def decode(self,token):
        try:
            p=jwt.decode(token,self.key,algorithms=['HS256'],issuer=ISSUER,audience=ISSUER,options={'require':REQUIRED})
            if any(type(p[k]) is not int for k in ('exp','iat','nbf')) or not 0<p['exp']-p['iat']<=900 or p['nbf']!=p['iat']: raise ValueError()
            with self.engine.connect() as c:
                user=c.execute(text('SELECT u.id,u.username,u.role,u.version,u.enabled,s.revoked,s.expires_at FROM research.users u JOIN research.sessions s ON s.user_id=u.id WHERE s.id=:jti AND u.id=:user'),{'jti':p['jti'],'user':int(p['sub'])}).mappings().first()
            if not user or not user['enabled'] or user['revoked'] or user['role']!=p['role'] or user['version']!=p['ver'] or user['expires_at']<=datetime.now(UTC): raise ValueError()
            return {'id':user['id'],'username':user['username'],'role':user['role'],'session':p['jti']}
        except (jwt.InvalidTokenError,ValueError,KeyError,TypeError): raise HTTPException(401,'Sessão inválida ou expirada.') from None
    def revoke(self,user):
        with self.engine.begin() as c: c.execute(text('UPDATE research.sessions SET revoked=true WHERE id=:id'),{'id':user['session']})

def current_user(request:Request,credentials:HTTPAuthorizationCredentials|None=Depends(BEARER)):
    if not credentials or credentials.scheme.lower()!='bearer': raise HTTPException(401,'Autenticação necessária.')
    return request.app.state.auth.decode(credentials.credentials)

def researcher(user=Depends(current_user)):
    if user['role'] not in {'researcher','administrator'}: raise HTTPException(403,'Permissão de pesquisa necessária.')
    return user
