"""Causal currency conversion, exact cash events and conservative per-market costs."""
from dataclasses import dataclass
from datetime import datetime,timedelta,timezone
from decimal import Decimal,ROUND_CEILING,ROUND_DOWN,localcontext
from fractions import Fraction
from collections import defaultdict,deque

D=Decimal
class ConversionUnavailable(ValueError):pass
@dataclass(frozen=True)
class Quote:
    base:str;quote:str;bid:Decimal;ask:Decimal;available_at:datetime;source:str
    def __post_init__(self):
        if self.bid<=0 or self.ask<self.bid or self.available_at.tzinfo is None:raise ValueError('Invalid quote')

class CurrencyGraph:
    def __init__(self,quotes):self.quotes=tuple(quotes)
    def convert(self,amount,source,target,at,fee=D('0.001'),max_age=timedelta(minutes=5),max_hops=3):
        if at.tzinfo is None:raise ValueError('Timezone required')
        if amount<0 or not D(0)<=fee<D(1) or not 1<=max_hops<=5:raise ValueError('Invalid conversion limits')
        if source==target:return {'amount':amount,'route':[source],'costed':True}
        edges=defaultdict(list)
        for q in self.quotes:
            if not timedelta(0)<=at-q.available_at<=max_age:continue
            edges[q.base].append((q.quote,Fraction(q.bid)*(1-Fraction(fee))))
            edges[q.quote].append((q.base,(1/Fraction(q.ask))*(1-Fraction(fee))))
        queue=deque([(source,Fraction(amount),[source])]);candidates=[]
        while queue:
            node,value,path=queue.popleft()
            if len(path)>max_hops:continue
            for nxt,rate in edges[node]:
                if nxt in path:continue
                result=value*rate
                if nxt==target:candidates.append((result,path+[nxt]))
                else:queue.append((nxt,result,path+[nxt]))
        if not candidates:raise ConversionUnavailable('No causal, fresh conversion path; stablecoins are not assumed to equal USD')
        value,path=max(candidates,key=lambda x:x[0])
        with localcontext() as context:
            context.prec=80
            raw=D(value.numerator)/D(value.denominator)
            settled=raw.quantize(D('0.000000000000000001'),rounding=ROUND_DOWN)
            return {'amount':settled,'rounding_loss':raw-settled,'route':path,'costed':True,'execution_eligible':False}

class CurrencyLedger:
    """Exact independent research ledger, idempotent corporate/cash events."""
    def __init__(self,balances):self.balances={k:D(v) for k,v in balances.items()};self.events={}
    def apply(self,event_id,currency,amount,available_at,at,kind):
        payload=(currency,D(amount),available_at,kind)
        if event_id in self.events:
            if self.events[event_id]!=payload:raise ValueError('Conflicting event identity')
            return False
        if available_at>at:raise ValueError('Future event unavailable')
        if self.balances.get(currency,D(0))+D(amount)<0:raise ValueError('Cash cannot be reused or overdrawn')
        self.balances[currency]=self.balances.get(currency,D(0))+D(amount);self.events[event_id]=payload;return True
    def convert(self,event_id,graph,amount,source,target,at,fee=D('0.001')):
        if event_id in self.events:
            previous=self.events[event_id]
            if previous[:3]!=(source,target,amount) or previous[-1]!=at:raise ValueError('Conflicting conversion event')
            return False
        if self.balances.get(source,D(0))<amount:raise ValueError('Insufficient cash')
        result=graph.convert(amount,source,target,at,fee)
        self.balances[source]-=amount;self.balances[target]=self.balances.get(target,D(0))+result['amount'];self.events[event_id]=(source,target,amount,result['amount'],at);return result

@dataclass(frozen=True)
class MarketCosts:
    fee_rate:Decimal=D('0.001');spread_bps:Decimal=D('2');slippage_bps:Decimal=D('3');minimum_fee:Decimal=D(0)
    def cost(self,notional,multiplier=D(1)):
        if notional<0 or multiplier<1:raise ValueError('Invalid cost input')
        return multiplier*(max(self.minimum_fee,notional*self.fee_rate)+notional*(self.spread_bps/2+self.slippage_bps)/10000)
    @staticmethod
    def securities_platform_fee(notional):
        # Official public FAQ snapshot; other FX/regulatory/tax costs remain additional.
        return D('0.35') if notional<=D('350') else (notional*D('0.001')*100).to_integral_value(rounding=ROUND_CEILING)/100

def point_in_time(observations,decision_at):
    eligible=[r for r in observations if r.get('available_at') is not None and r['available_at']<=decision_at and r.get('published_at') is not None and r['published_at']<=decision_at]
    return max(eligible,key=lambda r:(r['reference_at'],r['available_at'])) if eligible else None
