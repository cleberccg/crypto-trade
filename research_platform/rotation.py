"""Offline exact cash/quantity rotation; never imports an exchange/operational engine.
Current filters are research scenarios, not point-in-time historical facts.
"""
from decimal import Decimal as D, ROUND_DOWN, localcontext
import math
import numpy as np
import pandas as pd

def floor_quantity(value, step):
    if step <= 0: raise ValueError('Positive quantity step required')
    return (value/step).to_integral_value(rounding=ROUND_DOWN)*step

def monthly_targets(closes, positions=1, lookback=90):
    if positions not in {1,2,3,5}: raise ValueError('Unregistered variant')
    score=closes/closes.shift(lookback)-1
    targets=pd.DataFrame(np.nan,index=closes.index,columns=closes.columns)
    for i in range(lookback,len(closes)):
        # Signal after month-end close, consumed at NEXT available open.
        if i==len(closes)-1 or closes.index[i+1].month!=closes.index[i].month:
            eligible=score.iloc[i].dropna();eligible=eligible[eligible>0].sort_values(ascending=False,kind='stable').head(positions)
            targets.iloc[i]=0.
            if len(eligible): targets.loc[closes.index[i],eligible.index]=1/len(eligible)
    return targets

def simulate_rotation(opens,closes,targets,filters,capital=D('17.82128608'),multiplier=D(1)):
    if not opens.index.equals(closes.index) or not opens.columns.equals(closes.columns) or not targets.index.equals(closes.index) or not targets.columns.equals(closes.columns):raise ValueError('Aligned frames required')
    if capital<=0 or multiplier not in {D(1),D('1.5'),D(2),D(3)}:raise ValueError('Invalid registered scenario')
    symbols=list(opens.columns);cash=capital;qty={s:D(0) for s in symbols};basis=qty.copy();fees=D(0);slip=D(0);realized=D(0);pnl=[];equity=[];idle=[];rejected=0;fills=0;dust=D(0);turnover=D(0)
    fee=D('.001')*multiplier;adverse=D('.0004')*multiplier # half-spread 1bp + slippage 3bp
    o=[[None if pd.isna(v) else D(str(v)) for v in row] for row in opens.to_numpy()]
    c=[[None if pd.isna(v) else D(str(v)) for v in row] for row in closes.to_numpy()]
    marks={s:None for s in symbols}
    for t in range(len(opens)):
        # Missing mark of an existing holding blocks rather than inventing a fill or price.
        for j,s in enumerate(symbols):
            if qty[s]>0 and c[t][j] is None:raise ValueError('Missing held-asset valuation')
            if c[t][j] is not None and c[t][j]<=0:raise ValueError('Non-positive price')
        if t>0 and targets.iloc[t-1].notna().all():
            w=[D(str(v)) for v in targets.iloc[t-1]]
            if any(v<0 for v in w) or sum(w)>D('1.000000000001'):raise ValueError('No leverage or shorting')
            # Normalize tiny floating target noise once, retaining exact cash ledger.
            if sum(w)>1:w=[v/sum(w) for v in w]
            eq=cash+sum(qty[s]*(o[t][j] or marks[s] or D(0)) for j,s in enumerate(symbols))
            desired={s:eq*w[j] for j,s in enumerate(symbols)}
            for side in ['SELL','BUY']:
                for j,s in enumerate(symbols):
                    px=o[t][j]
                    if px is None:continue
                    if px<=0:raise ValueError('Non-positive execution price')
                    f=filters[s];step=D(str(f['step']));minimum=D(str(f['minimum']));minqty=D(str(f.get('min_qty',0)));maximum=D(str(f.get('max_qty','1E30')))
                    delta=desired[s]-qty[s]*px
                    if (side=='BUY' and delta<=0) or (side=='SELL' and delta>=0):continue
                    price=px*(1+adverse if side=='BUY' else 1-adverse)
                    request=min(qty[s],-delta/px) if side=='SELL' else min(delta/price,cash/(price*(1+fee)))
                    quantity=floor_quantity(request,step)
                    if quantity<=0 or quantity<minqty or quantity>maximum or quantity*price<minimum:
                        rejected+=1;continue
                    notional=quantity*price;charge=notional*fee
                    if side=='BUY':
                        cash-=notional+charge;qty[s]+=quantity;basis[s]+=notional+charge
                    else:
                        cost=basis[s]*quantity/qty[s];gain=notional-charge-cost
                        cash+=notional-charge;qty[s]-=quantity;basis[s]-=cost;realized+=gain;pnl.append(gain)
                    fees+=charge;slip+=quantity*abs(price-px);turnover+=notional;fills+=1
                    if cash<0:raise AssertionError('Capital conservation: negative cash')
        for j,s in enumerate(symbols):
            if c[t][j] is not None:marks[s]=c[t][j]
        value=cash+sum(qty[s]*(marks[s] or D(0)) for s in symbols)
        equity.append(value);idle.append(cash/value if value else D(0))
    dust=sum(qty[s]*(marks[s] or D(0)) for s in symbols if qty[s]>0 and (qty[s]<D(str(filters[s].get('min_qty',0))) or qty[s]*(marks[s] or D(0))<D(str(filters[s]['minimum']))))
    unrealized=sum(qty[s]*(marks[s] or D(0))-basis[s] for s in symbols)
    if abs(capital+realized+unrealized-equity[-1])>D('1E-18'):raise AssertionError('PnL reconciliation failed')
    values=pd.Series([float(v) for v in equity],index=opens.index);returns=values.pct_change().dropna();vol=returns.std();down=returns[returns<0].std();gains=sum(v for v in pnl if v>0);losses=-sum(v for v in pnl if v<0);years=(opens.index[-1]-opens.index[0]).days/365.25
    result={'capital_initial':str(capital),'capital_final':str(equity[-1]),'net_profit':str(equity[-1]-capital),'net_return':float(equity[-1]/capital-1),'gross_profit_cost_addback_approx':str(equity[-1]-capital+fees+slip),'cagr':(float(equity[-1]/capital)**(1/years)-1) if years else None,'max_drawdown':float((1-values/values.cummax()).max()),'sharpe':float(returns.mean()/vol*math.sqrt(365)) if vol>0 else None,'sortino':float(returns.mean()/down*math.sqrt(365)) if down>0 else None,'profit_factor':float(gains/losses) if losses>0 else None,'expectancy_realized':str(sum(pnl)/len(pnl)) if pnl else None,'realized_pnl':str(realized),'unrealized_pnl':str(unrealized),'fees':str(fees),'slippage_and_half_spread':str(slip),'dust':str(dust),'rejected_orders':rejected,'fills':fills,'realized_sell_fills':len(pnl),'average_idle_fraction':float(sum(idle)/len(idle)),'turnover':str(turnover),'classification':'INSUFFICIENT_DATA','financial_execution_authorized':False}
    return result,values
