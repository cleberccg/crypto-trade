"""Frozen deterministic triage; flags research only and never changes strategies."""
from datetime import datetime

# Thresholds flag investigation only; no automatic approval or p-value claims.
PROFILES={'intraday':{'trades':100,'days':30,'observed_days':30},'daily_slow':{'trades':30,'days':365,'observed_days':120}}

def assess(state):
    try:
        duration=max(0,(datetime.fromisoformat(state['updated_at'])-datetime.fromisoformat(state['started_at'])).total_seconds())
    except (ValueError,KeyError,TypeError): duration=0
    results=[]
    for name,w in state.get('wallets',{}).items():
        count=w.get('trades',0); net=w.get('realized_pnl',0); dd=w.get('max_drawdown',0)
        profile=w.get('validation_profile','intraday'); requirements=PROFILES.get(profile,PROFILES['intraday'])
        if count >= 30 and net <= 0:
            decision='NEGATIVE_AFTER_COSTS'
            reason='P&L líquido não positivo após pelo menos 30 operações simuladas; não é avaliação independente.'
        elif count >= requirements['trades'] and duration >= requirements['days']*86400 and len(state.get('triage_observed_days',[])) >= requirements['observed_days'] and net > 0 and dd <= .20:
            decision='INVESTIGATE_ONLY'
            reason='Triagem inicial; requer custos estressados, comparação e evidência independente.'
        else:
            decision='INSUFFICIENT_DATA'; reason='Tempo ou quantidade de operações insuficientes.'
        results.append({'strategy':name,'status':decision,'profile':profile,'trades':count,'net_quote':net,'expectancy':net/count if count else None,'reason':reason,'live_authorized':False})
    for pair,w in state.get('maker_estimates',{}).items():
        results.append({'strategy':'maker_estimate:'+pair,'status':'QUEUE_ESTIMATE_ONLY','trades':w.get('cycles',0),'net_quote':w.get('realized_pnl',0),'expectancy':None,'reason':'Fila e execução não são verificáveis com snapshots públicos.','live_authorized':False})
    return {'evaluated_at':state.get('updated_at'),'observation_seconds':duration,'items':results,'live_candidates':0,'execution_allowed':False,'budget':'no parameter search; no new experiments'}
