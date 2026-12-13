"""Passive triangular estimates from public bid/ask; NEVER executable signals."""
from decimal import Decimal,ROUND_FLOOR
from datetime import datetime,timezone
from collections import defaultdict
from research_platform.common import rows,clean

D=Decimal

def snapshot_cycles(engine,capital=D('17.82128608')):
    records=rows(engine,"SELECT value FROM research.market_cache WHERE key='book'")
    if not records:return {'items':[],'status':'INSUFFICIENT_DATA','message':'Sem snapshot público de bid/ask.'}
    snapshot=records[0]['value'];at=datetime.fromisoformat(snapshot['observed_at']);age=(datetime.now(timezone.utc)-at).total_seconds()
    if age>300:return {'items':[],'status':'INSUFFICIENT_DATA','message':'Snapshot público de bid/ask defasado (>5min). Atualize o catálogo público; não há execução financeira.'}
    instruments={r['symbol']:r for r in rows(engine,"SELECT * FROM research.instruments WHERE status='TRADING'")}
    edges=defaultdict(list)
    currencies={'USDT','USDC','BRL','EUR','BTC','ETH','BNB'}
    for quote in snapshot['data']:
        instrument=instruments.get(quote['symbol'])
        if not instrument:continue
        base,quote_currency=instrument['base_asset'],instrument['quote_asset']
        if base not in currencies or quote_currency not in currencies:continue
        bid,ask=D(quote['bidPrice']),D(quote['askPrice'])
        if bid<=0 or ask<bid:continue
        meta=instrument['metadata'];filters={f['filterType']:f for f in meta.get('filters',[])}
        step=D(filters.get('LOT_SIZE',{}).get('stepSize','0.00000001'))
        notional=filters.get('NOTIONAL',filters.get('MIN_NOTIONAL',{}));minimum=D(notional.get('minNotional','0'))
        edges[base].append({'target':quote_currency,'symbol':quote['symbol'],'side':'SELL','rate':bid,'price':bid,'step':step,'minimum':minimum,'top_qty':D(quote.get('bidQty','0'))})
        edges[quote_currency].append({'target':base,'symbol':quote['symbol'],'side':'BUY','rate':1/ask,'price':ask,'step':step,'minimum':minimum,'top_qty':D(quote.get('askQty','0'))})
    output=[]
    def walk(node,amount,path,legs,gross,leftovers,reasons):
        if len(legs)==3:return
        for edge in edges[node]:
            target=edge['target']
            if target in path and not(target=='USDT' and len(legs)==2):continue
            gross_next=gross*edge['rate']
            quantity=amount if edge['side']=='SELL' else amount/edge['price']
            quantity=(quantity/edge['step']).to_integral_value(rounding=ROUND_FLOOR)*edge['step']
            notional=quantity*edge['price'];issues=list(reasons)
            if notional<edge['minimum']:issues.append('BELOW_CURRENT_MIN_NOTIONAL:'+edge['symbol'])
            if quantity>edge['top_qty']:issues.append('INSUFFICIENT_TOP_OF_BOOK:'+edge['symbol'])
            out=notional if edge['side']=='SELL' else quantity
            spent=quantity if edge['side']=='SELL' else notional
            residual=amount-spent
            # Fee 10bps + slippage 3bps per leg are research assumptions, not account tariffs.
            out=out*(1-D('0.0013'))
            next_legs=legs+[{'symbol':edge['symbol'],'side':edge['side'],'quantity':str(quantity),'price':str(edge['price'])}]
            if target=='USDT' and len(next_legs)==3:
                output.append({'route':' → '.join(path+[target]),'capital':str(capital),'gross_theoretical_return':str(gross_next/capital-1),'net_estimated_return':str(out/capital-1),'estimated_final_usdt':str(out),'legs':next_legs,'dust':leftovers+[{'currency':node,'amount':str(residual)}],'issues':issues,'source_at':at.isoformat(),'execution_eligible':False,'status':'THEORETICAL_NOT_EXECUTABLE','missing':['Exchange timestamps are not synchronized per leg','Full depth and actual partial fills','Account fees and regional permissions','Historical/current avgPriceMins notional reference','Opportunity duration not observed']})
            else:walk(target,out,path+[target],next_legs,gross_next,leftovers+[{'currency':node,'amount':str(residual)}],issues)
    walk('USDT',capital,['USDT'],[],capital,[],[])
    output.sort(key=lambda r:D(r['net_estimated_return']),reverse=True)
    return {'items':clean(output[:20]),'status':'THEORETICAL_NOT_EXECUTABLE','message':'Estimativas de três pernas com bid/ask, custos assumidos, LOT_SIZE e mínimos atuais. Não comprovam arbitragem executável; DUST não é somado como lucro.','observed_at':at.isoformat(),'snapshot_age_seconds':round(age),'execution_eligible':False}
