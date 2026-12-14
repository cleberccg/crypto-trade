"""Bounded research proposal policy; all proposed work remains offline."""
import shutil
import psutil
from sqlalchemy import text
from research_platform.autonomous_research import config as base_config

PROGRAM='quant_v1'
WINDOW_LIMIT=4
PLAN=('ETHUSDT','BTCUSDT','BNBUSDT')
EXPANSION=(('SOLUSDT','sma200'),('SOLUSDT','momentum90'),('XRPUSDT','sma200'),('XRPUSDT','momentum90'),('LINKUSDT','sma200'),('LINKUSDT','momentum90'))

def load_state(path):
    cpu=psutil.cpu_percent(interval=.1); available=psutil.virtual_memory().available; disk=shutil.disk_usage(path).free
    return {'cpu_percent':cpu,'available_memory_bytes':available,'free_disk_bytes':disk,'paused':cpu>=85 or available<1024**3 or disk<2*1024**3}

def cycle(engine,lake,jobs,path):
    resources=load_state(path)
    if resources['paused']:return {'state':'PAUSED_OVERLOAD','resources':resources,'reason':'CPU, memória ou disco abaixo do limite de segurança.'}
    with engine.connect() as c:
        users=c.execute(text("SELECT id,role FROM research.users WHERE enabled=true AND role IN ('researcher','administrator') ORDER BY id LIMIT 2")).mappings().all()
        used=c.execute(text("SELECT count(*) FROM research.experiments WHERE config->>'automation_program'='quant_v1' AND created_at>now()-interval '6 hours'")).scalar()
        active=c.execute(text("SELECT count(*) FROM research.experiments WHERE status IN ('QUEUED','RUNNING','CANCEL_REQUESTED')")).scalar()
        attempted=set(c.execute(text("SELECT config->>'automation_plan' FROM research.experiments WHERE config->>'automation_program'='quant_v1'")).scalars().all())
        completed=set(c.execute(text("SELECT config->>'automation_plan' FROM research.experiments WHERE config->>'automation_program'='quant_v1' AND status='DONE'")).scalars().all())
    if len(users)!=1:return {'state':'BLOCKED_OWNER','resources':resources,'reason':'Conta de pesquisa ambígua.'}
    if used>=WINDOW_LIMIT:return {'state':'WAITING_BUDGET','resources':resources,'reason':'Limite de quatro experimentos quant_v1 em seis horas.'}
    if active:return {'state':'WAITING_QUEUE','resources':resources,'reason':'Outro experimento está em execução ou na fila.'}
    checks=[]
    first=[(symbol,'shock_reversion') for symbol in PLAN]
    earlier_complete=all(symbol+'_shock_reversion' in completed for symbol in PLAN)
    candidates=first+(list(EXPANSION) if earlier_complete else [])
    for symbol,strategy in candidates:
        name=symbol+'_'+strategy
        if name in attempted:continue
        entry=lake.catalog.get(symbol+'|1d')
        if not entry or entry.get('quality_flags'):
            checks.append({'plan':name,'reason':'Dataset ausente ou com flags.'});continue
        candidate={**base_config(symbol,strategy),'lookback':90 if strategy=='momentum90' else 200,'automation_program':PROGRAM,'automation_plan':name}
        try:
            job=jobs.submit(dict(users[0]),candidate,automatic=True)
            return {'state':'QUEUED','job_id':job,'plan':name,'resources':resources,'reason':'Hipótese econômica pré-registrada; dataset elegível e sem duplicata registrada.'}
        except ValueError as exc:checks.append({'plan':name,'reason':str(exc)})
    return {'state':'WAITING','checks':checks,'resources':resources,'reason':'Lote concluído ou bloqueado; não gerar variantes sem novo protocolo.'}
