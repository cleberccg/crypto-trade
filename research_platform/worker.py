"""PostgreSQL-native offline worker; no financial worker/client imports."""
import signal,threading
from sqlalchemy import text
from research_platform.config import engine_for,guard_database
from research_platform.jobs import Jobs
from research_platform.lake import Lake

WORKER_MUTEX=2186132027
class DatabaseCancellation:
    def __init__(self,engine,job_id,stopping=None):self.engine,self.job_id,self.stopping=engine,job_id,stopping
    def is_set(self):
        if self.stopping is not None and self.stopping.is_set():return True
        with self.engine.connect() as c:
            status=c.execute(text('SELECT status FROM research.experiments WHERE id=:id'),{'id':self.job_id}).scalar()
        return status in {None,'CANCEL_REQUESTED','CANCELLED','ERROR'}

class Worker:
    def __init__(self,engine,lake=None):
        guard_database(engine);self.engine=engine;self.jobs=Jobs(engine,lake or Lake(),external=True)
    def claim(self,user_id=None):
        if user_id is not None and (not isinstance(user_id,int) or user_id<=0):raise ValueError('Invalid research user scope')
        scope=' AND user_id=:owner' if user_id is not None else ''
        params={'owner':user_id} if user_id is not None else {}
        with self.engine.begin() as c:
            c.execute(text("UPDATE research.experiments SET status='CANCELLED',error='Cancelado antes da execução.',updated_at=now() WHERE status='CANCEL_REQUESTED'"))
            job=c.execute(text("SELECT id,user_id,config FROM research.experiments WHERE status='QUEUED'"+scope+" ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1"),params).mappings().first()
            if job is None:return None
            c.execute(text("UPDATE research.experiments SET status='RUNNING',progress=1,updated_at=now() WHERE id=:id"),{'id':job['id']})
            return dict(job)
    def recover(self):
        # Invoked only after the singleton session lock is held. Queued work survives restart.
        with self.engine.begin() as c:
            c.execute(text("UPDATE research.experiments SET status='ERROR',error='Worker offline reiniciado; execução interrompida não é retomada automaticamente.',updated_at=now() WHERE status IN ('RUNNING','CANCEL_REQUESTED')"))

def run_worker():
    from research_platform.services import heartbeat
    engine=engine_for();worker=Worker(engine);stopping=threading.Event()
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:stopping.set())
    with engine.connect() as singleton:
        if not singleton.execute(text('SELECT pg_try_advisory_lock(:key)'),{'key':WORKER_MUTEX}).scalar():raise RuntimeError('Another research worker holds the mutex')
        singleton.commit();worker.recover()
        try:
            while not stopping.is_set():
                job=worker.claim();heartbeat('research-worker',{'state':'RUNNING' if job else 'IDLE','job':job['id'] if job else None})
                if job:worker.jobs.run(job['id'],job['user_id'],job['config'],DatabaseCancellation(engine,job['id'],stopping))
                else:stopping.wait(2)
        finally:
            singleton.execute(text('SELECT pg_advisory_unlock(:key)'),{'key':WORKER_MUTEX});singleton.commit()
