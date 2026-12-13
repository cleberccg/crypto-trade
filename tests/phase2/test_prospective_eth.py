"""Synthetic offline verification of prospective observer, no credentials or orders."""
import json,sqlite3
from datetime import datetime,timezone,timedelta
import pytest
from research_platform.prospective_eth import initialize,poll_once,signal_for,calculate,DAY

QUOTE={'bidPrice':'119.9','askPrice':'120.0','bidQty':'10','askQty':'10'}
FILTERS={'status':'TRADING','filters':[{'filterType':'LOT_SIZE','minQty':'0.0001','maxQty':'1000','stepSize':'0.0001'},{'filterType':'MARKET_LOT_SIZE','minQty':'0','maxQty':'1000','stepSize':'0'},{'filterType':'NOTIONAL','minNotional':'5','maxNotional':'100000','applyMaxToMarket':False}]}
def bars(last,values):
 return [[last-(len(values)-1-i)*DAY,0,0,0,str(v),0,last-(len(values)-1-i)*DAY+DAY-1] for i,v in enumerate(values)]
def test_frozen_signal():
 c=[100]*195+[140,100,100,100,100,120]
 assert signal_for(c,False)['action']=='ENTRY'
 assert signal_for(c,True)['action']=='EXIT'
 with pytest.raises(ValueError):signal_for([100],False)
def test_initial_no_replay_idempotent_and_simulated_entry(tmp_path):
 path=tmp_path/'obs.sqlite3';initialize(path);start=1704067200000;c=[100]*201
 now=datetime.fromtimestamp((start+DAY+2000)/1000,tz=timezone.utc)
 assert poll_once(path,now,bars(start,c),QUOTE,FILTERS)=='STARTED'
 assert poll_once(path,now,bars(start,c),QUOTE,FILTERS)=='WAITING'
 c=[100]*195+[140,100,100,100,100,120]
 assert poll_once(path,now+timedelta(days=1),bars(start+DAY,c),QUOTE,FILTERS)=='ENTRY'
 assert poll_once(path,now+timedelta(days=1),bars(start+DAY,c),QUOTE,FILTERS)=='WAITING'
 with sqlite3.connect(path) as db:
  events=db.execute('SELECT kind,detail FROM observations ORDER BY id').fetchall();position=json.loads(db.execute("SELECT value FROM state WHERE key='position'").fetchone()[0])
 assert [e[0] for e in events]==['STARTED','ENTRY'] and float(position['quantity'])>0
 assert json.loads(events[-1][1])['estimate']['spread_bps']
def test_missed_and_insufficient_book_are_rejected(tmp_path):
 path=tmp_path/'obs.sqlite3';initialize(path);start=1704067200000;now=datetime.fromtimestamp((start+DAY+1000)/1000,tz=timezone.utc)
 poll_once(path,now,bars(start,[100]*201),QUOTE,FILTERS)
 assert poll_once(path,now+timedelta(days=2),bars(start+DAY*2,[100]*201),QUOTE,FILTERS)=='REJECTED'
 assert 'INSUFFICIENT_TOP_OF_BOOK' in calculate('ENTRY',None,{**QUOTE,'askQty':'0.0001'},FILTERS)['reasons']
