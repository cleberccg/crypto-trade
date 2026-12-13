"""Fixed public Binance Spot WebSocket study; never uses accounts or sends orders."""
import asyncio,json,time,hashlib,sys,os
from pathlib import Path
from datetime import datetime,timezone
from decimal import Decimal as D
import websockets
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'docs/research';RAW=ROOT/'.research-local/microstructure';PLAN=OUT/'microstructure_20261213_plan.json';RESULT=OUT/'microstructure_20261213_results.json'
SYMBOLS=['btcusdt','ethusdt','bnbusdt','usdtbrl','usdcbrl','usdcusdt'];TRADES={'btcusdt','ethusdt','bnbusdt'}
STREAMS=[s+'@depth5@100ms' for s in SYMBOLS]+[s+'@aggTrade' for s in sorted(TRADES)]
URL='wss://stream.binance.com:443/stream?streams='+'/'.join(STREAMS)

def levels(data):
    bids=[(D(p),D(q)) for p,q in data['bids']];asks=[(D(p),D(q)) for p,q in data['asks']]
    if not bids or not asks or any(p<=0 or q<0 for p,q in bids+asks) or bids[0][0]>=asks[0][0]:raise ValueError('INVALID_BOOK')
    if any(a[0]<b[0] for a,b in zip(bids,bids[1:])) or any(a[0]>b[0] for a,b in zip(asks,asks[1:])):raise ValueError('UNSORTED_BOOK')
    b=sum(p*q for p,q in bids);a=sum(p*q for p,q in asks)
    return {'bid':str(bids[0][0]),'ask':str(asks[0][0]),'bid_qty':str(bids[0][1]),'ask_qty':str(asks[0][1]),'bid_depth_quote':str(b),'ask_depth_quote':str(a),'imbalance':str((b-a)/(b+a)),'spread_bps':str((asks[0][0]-bids[0][0])/((asks[0][0]+bids[0][0])/2)*10000),'update_id':data['lastUpdateId']}

async def observe():
    if RESULT.exists():raise SystemExit('Study already completed')
    plan={'registered_at':datetime.now(timezone.utc).isoformat(),'streams':STREAMS,'duration_seconds':120,'sample_interval_seconds':1,'max_messages':200000,'max_raw_bytes':10485760,'max_depth_age_ms':1500,'hypothesis':'top-5 quote depth imbalance >0.60 predicts positive five-second taker round-trip, after one-side latency and realistic fees','threshold':'.60','execution_latency_min_ms':150,'horizon_seconds':5,'notional_quote':'20','fee_per_side':'.001','slippage_per_side':'.0003','max_simulated_positions_per_symbol':1,'eligibility':'USDT Spot free observed 0; scenario hypothetical only','no_financial_orders':True,'limitations':['Partial top-five snapshots, not full depth reconstruction','Depth feed lacks exchange timestamp; received-time only','Fees conservative account standard, no promotional discount','No historical filters/market impact beyond top level','Finite short observation; no economic approval'],'sources':['https://developers.binance.com/docs/binance-spot-api-docs/web-socket-streams','https://github.com/ccxt/ccxt','https://github.com/ccakirr/binance-microstructure-recorder']}
    if PLAN.exists():raise SystemExit('Immutable plan exists; preserve previous evidence')
    with PLAN.open('x',encoding='utf-8') as f:json.dump(plan,f,indent=2);f.flush();os.fsync(f.fileno())
    RAW.mkdir(parents=True,exist_ok=True);path=RAW/'samples.jsonl';books={};flows={s:[D(0),D(0),0] for s in TRADES};records=0;messages=0;begin=time.monotonic();last_sample=begin;status='COMPLETE';error=None
    with path.open('x',encoding='utf-8') as f:
      try:
       async with websockets.connect(URL,open_timeout=15,close_timeout=5,max_size=1024*1024,proxy=None) as ws:
        while time.monotonic()-begin<120 and messages<200000 and f.tell()<10485760:
         try:msg=await asyncio.wait_for(ws.recv(),timeout=5)
         except asyncio.TimeoutError:continue
         received=time.monotonic();event=json.loads(msg);stream=event['stream'];data=event['data'];symbol=stream.split('@')[0];messages+=1
         if '@depth' in stream:
          try:books[symbol]=(received,levels(data))
          except (ValueError,KeyError,ArithmeticError):continue
         elif symbol in TRADES:
          value=D(data['p'])*D(data['q']);flows[symbol][1 if data['m'] else 0]+=value;flows[symbol][2]+=1
         if received-last_sample>=1:
          at=datetime.now(timezone.utc).isoformat()
          for sym,(stamp,book) in books.items():
           age=int((received-stamp)*1000)
           rec={'received_at':at,'elapsed_ms':round((received-begin)*1000),'symbol':sym.upper(),'depth_age_ms':age,**book}
           if sym in flows:rec.update({'aggressive_buy_quote':str(flows[sym][0]),'aggressive_sell_quote':str(flows[sym][1]),'aggregate_trades':flows[sym][2]})
           f.write(json.dumps(rec,separators=(',',':'))+'\n');records+=1
          flows={s:[D(0),D(0),0] for s in TRADES};last_sample=received
       if time.monotonic()-begin<115:status='STOPPED_BUDGET'
      except Exception as exc:status='ERROR';error=type(exc).__name__
    lines=[json.loads(x) for x in path.read_text(encoding='utf-8').splitlines()];series={s:[v for v in lines if v['symbol']==s.upper() and v['depth_age_ms']<=1500] for s in TRADES};results=[]
    for symbol,data in series.items():
      signals=0;pnl=[];ignored=0;last_exit=-1
      for i,row in enumerate(data):
       if D(row['imbalance'])<=D('.60') or row['elapsed_ms']<last_exit:continue
       signals+=1;future=next((v for v in data[i+1:] if v['elapsed_ms']>=row['elapsed_ms']+150),None)
       if not future or future['elapsed_ms']>row['elapsed_ms']+1500:ignored+=1;continue
       exit_=next((v for v in data[i+1:] if v['elapsed_ms']>=future['elapsed_ms']+5000),None)
       if not exit_ or exit_['elapsed_ms']>future['elapsed_ms']+6500:ignored+=1;continue
       ask,bid=D(future['ask']),D(exit_['bid']);qty=D('20')/(ask*(1+D('.0003'))*(1+D('.001')))
       if qty>D(future['ask_qty']) or qty>D(exit_['bid_qty']):ignored+=1;continue
       buy=qty*ask*(1+D('.0003'))*(1+D('.001'));sell=qty*bid*(1-D('.0003'))*(1-D('.001'));pnl.append(sell-buy);last_exit=exit_['elapsed_ms']
      results.append({'symbol':symbol.upper(),'valid_seconds':len(data),'signals':signals,'hypothetical_roundtrips':len(pnl),'insufficient_quotes_or_depth':ignored,'pnl_usdt':str(sum(pnl)),'mean_pnl_usdt':str(sum(pnl)/len(pnl)) if pnl else None,'profitable_roundtrips':sum(p>0 for p in pnl),'executable':False})
    output={'status':status,'error_type':error,'plan_sha256':hashlib.sha256(PLAN.read_bytes()).hexdigest(),'samples_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'raw_file_ignored':str(path.relative_to(ROOT)).replace('\\','/'),'messages':messages,'samples':records,'elapsed_seconds':round(time.monotonic()-begin,2),'signals':results,'financial_execution_authorized':False}
    RESULT.write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(output,ensure_ascii=False))
if __name__=='__main__':asyncio.run(observe())
