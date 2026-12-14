"""Structured research memory; no model download or financial dependencies."""
from decimal import Decimal, InvalidOperation

FIELDS = ('strategy','symbol','timeframe','start','end','capital','lookback','fee_bps','spread_bps','slippage_bps','cost_multiplier','latency_bars','dataset_sha256','current_filter_snapshot')
NUMERIC = {'capital','lookback','fee_bps','spread_bps','slippage_bps','cost_multiplier','latency_bars'}
ENGINE_FILES = ('simulation/engine.py','simulation/execution_model.py','simulation/metrics.py')
NOTES = (
    {'keys':('momentum90',), 'source':'docs/research/ECONOMIC_OPPORTUNITIES_CYCLE_02.md', 'finding':'Momentum relativo no ciclo 2 teve resultado negativo e histórico reutilizado; estratégia e parâmetros podem diferir.'},
    {'keys':('BTCUSDT','ETHUSDT','SOLUSDT'), 'source':'docs/research/INTRADAY_20261213.md', 'finding':'Reversão e breakout intradiários não demonstraram robustez a custos duplicados; não são equivalentes a esta configuração diária.'},
    {'keys':('ETHUSDT',), 'source':'docs/research/ECONOMIC_OPPORTUNITIES_CYCLE_02.md', 'finding':'Reversão ETH exploratória positiva, sem validação independente e com baixa frequência; não é aprovação.'},
)

def equivalent(a,b):
    for field in FIELDS:
        if field not in a or field not in b: return False
        if field in NUMERIC:
            try:
                if Decimal(str(a[field])) != Decimal(str(b[field])): return False
            except InvalidOperation: return False
        elif a[field] != b[field]: return False
    ah=a.get('code_provenance',{}).get('source_sha256',{}); bh=b.get('code_provenance',{}).get('source_sha256',{})
    files=ENGINE_FILES + (('research_platform/quant_signals.py',) if a.get('strategy') in {'shock_reversion','weekly200','band200'} else ())
    return all(ah.get(k) and ah[k]==bh.get(k) for k in files)

def summarize(config, previous):
    matches=[{'id':v['id'],'status':v['status']} for v in previous if equivalent(config,v['config'])]
    related=[v for v in NOTES if config.get('strategy') in v['keys'] or config.get('symbol') in v['keys']]
    return {'consulted':True,'scope':'same user; latest 200 similar PostgreSQL experiments','matching_count':len(matches),'blocking_match_count':sum(v['status'] in {'DONE','QUEUED','RUNNING','CANCEL_REQUESTED'} for v in matches),'matches':matches[:5], 'related_notes':related,'automatic_repeat_allowed':False,'note':'Exact matches are flagged; explicitly requested manual runs remain permitted. Related notes are context, not equivalent results.'}
