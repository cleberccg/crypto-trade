"""Hourly, bounded research assessment. No network or financial operations."""
import gzip
import json
import math
from datetime import datetime,timezone
from pathlib import Path
from research_platform.research_memory import NOTES

CAPITAL_STEPS={'BTCUSDT':.00001,'BTCFDUSD':.00001,'BNBUSDT':.001,'BNBFDUSD':.001,'ETHUSDT':.0001,'ETHFDUSD':.0001}
FEE=.001
SLIP=.0003
EARN_APR=.01167489
EARN_ASOF=datetime(2026,12,13,tzinfo=timezone.utc)

def newest_quotes(source,now,through):
    files=[p for p in sorted(Path(source).glob('*.jsonl.gz')) if p.name<=through][-2:]; result={}
    for path in files:
        with gzip.open(path,'rt',encoding='utf-8') as inp:
            for line in inp:
                row=json.loads(line); symbol=row.get('symbol')
                if symbol not in CAPITAL_STEPS or row.get('depth_age_ms',9999)>1500: continue
                try:
                    at=datetime.fromisoformat(row['received_at']); bid=float(row['bid']); ask=float(row['ask']); bqty=float(row['bid_qty']); aqty=float(row['ask_qty'])
                    if not all(math.isfinite(v) and v>0 for v in (bid,ask,bqty,aqty)) or bid>ask or not 0 <= (now-at).total_seconds() <= 180: continue
                    result[symbol]={'at':row['received_at'],'bid':bid,'ask':ask,'bid_qty':bqty,'ask_qty':aqty}
                except (KeyError,ValueError,TypeError): continue
    return result

def evaluate(state,regime,quotes,anchors,previous,now):
    evaluated=now.isoformat(); items=[]
    try: state_fresh=0 <= (now-datetime.fromisoformat(state['updated_at'])).total_seconds() <= 180
    except (KeyError,TypeError,ValueError): state_fresh=False
    triage={x['strategy']:x for x in state.get('research_triage',{}).get('items',[])}
    changed=[]
    regimes={}
    for symbol,entry in regime.get('regimes',{}).items():
        feat=entry.get('features',{}); label=feat.get('regime') if entry.get('status')=='DESCRIPTIVE_ONLY' else None
        regimes[symbol]={'regime':label,'high_volatility':feat.get('high_volatility'),'asof':feat.get('asof'),'source_at':regime.get('at')}
        old=(previous.get('regimes',{}).get(symbol) or {}).get('regime')
        if old and label and old!=label: changed.append({'symbol':symbol,'from':old,'to':label,'asof':feat.get('asof')})
    for name,w in state.get('wallets',{}).items():
        symbol=w['symbol']; quote=quotes.get(symbol) if state_fresh else None; anchor=anchors.get(name)
        if not anchor and quote and w.get('equity',0)>0:
            amount=float(w['equity']); price=quote['ask']*(1+SLIP); step=CAPITAL_STEPS[symbol]
            qty=math.floor(amount/(price*(1+FEE))/step)*step; cost=qty*price*(1+FEE)
            if qty*price>=5 and qty<=quote['ask_qty'] and cost<=amount+1e-9:
                anchor={'at':quote['at'],'strategy_equity':amount,'buy_hold_qty':qty,'buy_hold_cash':amount-cost,'entry_quote':quote['ask'],'fee_assumption':FEE,'slippage_assumption':SLIP}; anchors[name]=anchor
        comparisons=None
        if anchor and state_fresh:
            start=datetime.fromisoformat(anchor['at']); seconds=max(0,(now-start).total_seconds()); initial=anchor['strategy_equity']
            buyhold=None
            if quote and anchor['buy_hold_qty']<=quote['bid_qty'] and anchor['buy_hold_qty']*quote['bid']>=5:
                buyhold=anchor['buy_hold_cash']+anchor['buy_hold_qty']*quote['bid']*(1-SLIP)*(1-FEE)
            earn=initial*(1+EARN_APR*seconds/(365*86400)) if symbol.endswith('USDT') and 0 <= (now-EARN_ASOF).total_seconds()<=7*86400 else None
            comparisons={'since':anchor['at'],'cash_quote':initial,'buy_hold_estimated_quote':buyhold,'earn_estimated_quote':earn,'strategy_equity_quote':w['equity'],'note':'Benchmarks prospectivos desde a mesma âncora; Earn hipotético e sujeito a elegibilidade; sem conversão cambial.'}
        verdict=triage.get(name,{})
        items.append({'strategy':name,'quote_currency':'FDUSD' if symbol.endswith('FDUSD') else 'USDT','completed_trades':w.get('trades',0),'net_realized_quote':w.get('realized_pnl',0),'expectancy_quote':w.get('realized_pnl',0)/w['trades'] if w.get('trades') else None,'equity_quote':w.get('equity'),'costs':w.get('cost_diagnostics'),'status':verdict.get('status','INSUFFICIENT_DATA'),'reason':verdict.get('reason','Triagem ainda não disponível.'),'comparisons':comparisons})
    ranked=sorted(items,key=lambda v:(v['status']=='INVESTIGATE_ONLY',v['status']!='NEGATIVE_AFTER_COSTS',v['completed_trades']),reverse=True)
    candidate=next((v for v in ranked if v['status']=='INVESTIGATE_ONLY'),None) if state_fresh else None
    pilot={'status':'DRAFT_REQUIRES_VALIDATION' if candidate else 'NOT_READY','strategy':candidate['strategy'] if candidate else None,'reason':'Custos e filtros de conta, execução, amostra e validação independente não comprovados.','capital_virtual_reference':20 if candidate else None,'real_capital_authorized':None,'loss_limit_authorized':None,'execution_allowed':False}
    return {'at':evaluated,'market_data_at':state.get('updated_at'),'state_fresh':state_fresh,'observation_started_at':state.get('started_at'),'mode':'RESEARCH_ONLY','strategies':ranked,'regimes':regimes,'regime_changes':changed,'hypotheses':[{'id':'maker_fdusd_queue','priority':'OBSERVE_ONLY','reason':'Taxa maker anunciada reduzida pode diminuir custos; fila e elegibilidade não comprovadas.'},{'id':'eth_dip5_frozen','priority':'OBSERVE_ONLY','reason':'Resultado histórico exploratório e baixa frequência; requer validação prospectiva independente.'}], 'research_memory_sources':[n['source'] for n in NOTES], 'pilot':pilot,'limits':['Carteiras independentes; não somar patrimônios.','Dados e resultados simulados não demonstram lucro real.','Sem busca autônoma de parâmetros nem acesso financeiro.']},anchors

def write_json(path,data):
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False),encoding='utf-8');tmp.replace(path)

def run_once(runtime,now=None):
    runtime=Path(runtime); folder=runtime/'economic-summary'; folder.mkdir(parents=True,exist_ok=True); now=now or datetime.now(timezone.utc)
    def read(path,default):return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default
    state=read(runtime/'discovery/state.json',{}); regime=read(runtime/'automation/regimes.json',{}); previous=read(folder/'latest.json',{}); anchors=read(folder/'anchors.json',{}); history=read(folder/'history.json',[])
    if not state.get('wallets'): raise ValueError('Discovery state unavailable')
    result,anchors=evaluate(state,regime,newest_quotes(runtime/'microstructure-continuous',now,state.get('last_file','')),anchors,previous,now)
    write_json(folder/'anchors.json',anchors); write_json(folder/'latest.json',result)
    history.append(result);write_json(folder/'history.json',history[-168:])
    return result
