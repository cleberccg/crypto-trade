"""Prospective ETH observation. Public market data only; no exchange order client."""
import json,sqlite3,time,signal,threading
from pathlib import Path
from datetime import datetime,timezone
from decimal import Decimal as D,ROUND_DOWN
import httpx
from research_platform.public_data import public_json
from research_platform.config import RUNTIME

CAPITAL=D('20');FEE=D('.001');SLIPPAGE=D('.0003');DAY=86400000
CONFIG={'id':'eth-dip5-v1','symbol':'ETHUSDT','timeframe':'1d','lookback':5,'drop':'-0.08','trend':200,'exit_mean':20,'capital_usdt':'20','fee_per_side':'0.001','slippage_per_side':'0.0003','signal':'Candle close; first available observed quote after close; no retroactive fills','risk':'EXPERIMENTAL_NO_ORDERS'}

def signal_for(closes,holding):
    if len(closes)<201:raise ValueError('INSUFFICIENT_WARMUP')
    c=[D(str(x)) for x in closes];last=c[-1];sma200=sum(c[-200:])/200;sma20=sum(c[-20:])/20;change=last/c[-6]-1
    return {'action':'EXIT' if holding and (last>sma20 or last<sma200) else 'ENTRY' if not holding and change<=D('-.08') and last>sma200 else 'HOLD','close':str(last),'change_5d':str(change),'sma20':str(sma20),'sma200':str(sma200)}

def calculate(action,position,quote,filters):
    bid,ask,bidqty,askqty=(D(str(quote[k])) for k in ['bidPrice','askPrice','bidQty','askQty'])
    if bid<=0 or ask<bid:raise ValueError('INVALID_BOOK')
    by={f['filterType']:f for f in filters['filters']};lot=by['LOT_SIZE'];market=by.get('MARKET_LOT_SIZE',{});notional=by.get('NOTIONAL',by.get('MIN_NOTIONAL',{}))
    step=D(lot['stepSize']);minqty=D(lot['minQty']);maxqty=D(lot['maxQty']);marketmax=D(market.get('maxQty','0'));marketmin=D(market.get('minQty','0'));marketstep=D(market.get('stepSize','0'))
    if marketstep>0:raise ValueError('MARKET_STEP_REQUIRES_COMBINED_VALIDATION')
    minimum=D(notional.get('minNotional','0'));maxnot=D(notional.get('maxNotional','0'));price=ask*(1+SLIPPAGE) if action=='ENTRY' else bid*(1-SLIPPAGE)
    amount=CAPITAL/(price*(1+FEE)) if action=='ENTRY' else D(position['quantity']);qty=(amount/step).to_integral_value(rounding=ROUND_DOWN)*step
    notional_value=qty*price;fee=notional_value*FEE;reasons=[]
    if qty<=0 or qty<max(minqty,marketmin):reasons.append('MIN_QUANTITY')
    if qty>maxqty or (marketmax>0 and qty>marketmax):reasons.append('MAX_QUANTITY')
    if notional_value<minimum:reasons.append('MIN_NOTIONAL_CURRENT_ESTIMATE')
    if notional.get('applyMaxToMarket') and maxnot>0 and notional_value>maxnot:reasons.append('MAX_NOTIONAL_CURRENT_ESTIMATE')
    if qty>(askqty if action=='ENTRY' else bidqty):reasons.append('INSUFFICIENT_TOP_OF_BOOK')
    if filters.get('status')!='TRADING':reasons.append('MARKET_NOT_TRADING')
    return {'action':action,'bid':str(bid),'ask':str(ask),'spread_bps':str((ask-bid)/((ask+bid)/2)*10000),'estimated_price':str(price),'quantity':str(qty),'notional':str(notional_value),'fee':str(fee),'reasons':reasons,'filter_reference':'Current filter estimate; avgPriceMins and account eligibility unknown'}

def initialize(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(path) as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY,value TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS observations(id INTEGER PRIMARY KEY,at TEXT NOT NULL,candle INTEGER,kind TEXT NOT NULL,detail TEXT NOT NULL)')
        current=db.execute("SELECT value FROM state WHERE key='config'").fetchone();encoded=json.dumps(CONFIG,sort_keys=True)
        if current and current[0]!=encoded:raise RuntimeError('CONFIG_CHANGED_REFUSE_REUSE')
        db.execute("INSERT OR IGNORE INTO state VALUES ('config',?)",(encoded,))

def poll_once(path,now,candles,quote,filters):
    if now.tzinfo is None:raise ValueError('UTC_REQUIRED')
    now_ms=int(now.timestamp()*1000);closed=[v for v in candles if int(v[6])<now_ms];closed=closed[-201:]
    if len(closed)<201 or any(int(b[0])-int(a[0])!=DAY for a,b in zip(closed,closed[1:])):raise ValueError('INCOMPLETE_OR_GAPPED_CANDLES')
    bar=int(closed[-1][0]);closed_at=int(closed[-1][6])+1
    with sqlite3.connect(path) as db:
        db.execute('BEGIN IMMEDIATE');state={k:json.loads(v) for k,v in db.execute("SELECT key,value FROM state WHERE key IN ('last_candle','position')")}
        last=state.get('last_candle');position=state.get('position');at=now.isoformat()
        if last is None:
            db.execute("INSERT INTO state VALUES ('last_candle',?)",(json.dumps(bar),));db.execute('INSERT INTO observations(at,candle,kind,detail) VALUES (?,?,?,?)',(at,bar,'STARTED',json.dumps({'config':CONFIG,'historical_signals_replayed':False})));return 'STARTED'
        if bar<=last:return 'WAITING'
        if bar!=last+DAY or now_ms-closed_at>300000:
            detail={'reason':'MISSED_OR_STALE_CANDLE','last_candle':last,'current_candle':bar,'delay_ms':now_ms-closed_at}
            db.execute('INSERT INTO observations(at,candle,kind,detail) VALUES (?,?,?,?)',(at,bar,'REJECTED',json.dumps(detail)));db.execute("UPDATE state SET value=? WHERE key='last_candle'",(json.dumps(bar),));return 'REJECTED'
        sig=signal_for([x[4] for x in closed],bool(position));detail={'signal':sig,'observed_at':at,'mode':'PROSPECTIVE_SIMULATED_ONLY'};kind=sig['action']
        if kind in {'ENTRY','EXIT'}:
            fill=calculate(kind,position,quote,filters);detail['estimate']=fill
            if fill['reasons']:kind='REJECTED'
            elif kind=='ENTRY':
                position={'quantity':fill['quantity'],'entry_cost':str(D(fill['notional'])+D(fill['fee'])),'entry_at':at,'entry_fee':fill['fee']}
                db.execute("INSERT INTO state VALUES ('position',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(json.dumps(position),))
            else:
                residual=D(position['quantity'])-D(fill['quantity']);detail['estimated_pnl_usdt']=str(D(fill['notional'])-D(fill['fee'])-D(position['entry_cost']));detail['residual_eth']=str(residual)
                if residual!=0:raise ValueError('RESIDUAL_REQUIRES_RECONCILIATION')
                db.execute("DELETE FROM state WHERE key='position'")
        db.execute('INSERT INTO observations(at,candle,kind,detail) VALUES (?,?,?,?)',(at,bar,kind,json.dumps(detail)));db.execute("UPDATE state SET value=? WHERE key='last_candle'",(json.dumps(bar),));return kind

def run():
    path=RUNTIME/'prospective/eth-dip5.sqlite3';initialize(path);stop=threading.Event()
    for sig in (signal.SIGINT,signal.SIGTERM):signal.signal(sig,lambda *_:stop.set())
    with httpx.Client(base_url='https://data-api.binance.vision',timeout=12,trust_env=False,follow_redirects=False) as client:
        while not stop.is_set():
            try:
                bars=public_json(client,'/api/v3/klines',{'symbol':'ETHUSDT','interval':'1d','limit':205}).data
                quote=public_json(client,'/api/v3/ticker/bookTicker',{'symbol':'ETHUSDT'}).data
                info=public_json(client,'/api/v3/exchangeInfo',{'symbol':'ETHUSDT'}).data['symbols'][0]
                now=datetime.now(timezone.utc);status=poll_once(path,now,bars,quote,info)
                heartbeat=path.parent/'heartbeat.json';temporary=heartbeat.with_suffix('.new');temporary.write_text(json.dumps({'at':now.isoformat(),'status':'healthy','last_action':status,'mode':'OBSERVATION_ONLY_NO_ORDERS'}),encoding='utf-8');temporary.replace(heartbeat)
            except Exception as exc:
                now=datetime.now(timezone.utc)
                with sqlite3.connect(path) as db:db.execute('INSERT INTO observations(at,kind,detail) VALUES (?,?,?)',(now.isoformat(),'ERROR',json.dumps({'error_type':type(exc).__name__})))
            stop.wait(60)
