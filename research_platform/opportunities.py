"""Fail-closed economic admission. Scientific approval never authorizes execution."""
from decimal import Decimal as D
from math import isfinite

REQUIRED_METRICS={'profit_factor':1.3,'sharpe':1.0,'max_drawdown':.20,'expectancy':0.0}

def assess(candidate,capital):
    reasons=[];metrics=candidate.get('metrics',{})
    def finite(key):
        value=metrics.get(key)
        try:return value is not None and isfinite(float(value))
        except (ValueError,TypeError):return False
    missing=[k for k in REQUIRED_METRICS if not finite(k)]
    failed=[]
    for key,threshold in REQUIRED_METRICS.items():
        if not finite(key):continue
        value=float(metrics[key])
        if (key=='max_drawdown' and value>threshold) or (key=='expectancy' and value<=threshold) or (key not in {'max_drawdown','expectancy'} and value<threshold):failed.append(key)
    evidence=['quality_valid','causal_execution_verified','independent_oos_positive','robust_costs_2x','parameter_stability','statistical_evidence_sufficient','risk_adjusted_benchmark_advantage','historical_filters_valid','capital_conservation_verified','selector_validated']
    unknown=[k for k in evidence if candidate.get(k) is not True]
    minimum=candidate.get('minimum_capital')
    if candidate.get('research_eligible') is not True:status='REGION_RESTRICTED' if candidate.get('research_eligible') is False else 'INSUFFICIENT_DATA';reasons.append('Research eligibility unavailable or restricted')
    elif failed:status='ECONOMIC_NO_GO';reasons.append('Frozen economic gates failed: '+','.join(failed))
    elif missing or unknown or minimum is None:status='INSUFFICIENT_DATA'
    elif D(str(minimum))>D(str(capital)):status='INSUFFICIENT_CAPITAL'
    elif candidate.get('operationally_feasible') is not True:status='OPERATIONALLY_INFEASIBLE'
    else:status='ECONOMIC_GO_RESEARCH_ONLY'
    reasons.extend(['Missing metrics: '+','.join(missing)] if missing else [])
    reasons.extend(['Unverified evidence: '+','.join(unknown)] if unknown else [])
    if minimum is None:reasons.append('Minimum capital not established')
    return {**candidate,'classification':status,'reasons':reasons,'financial_execution_authorized':False,'account_execution_permission':candidate.get('account_execution_permission','UNKNOWN')}

def select(candidates,capital):
    evaluated=[assess(v,capital) for v in candidates]
    approved=[v for v in evaluated if v['classification']=='ECONOMIC_GO_RESEARCH_ONLY']
    # Avoid a fitted ranking when the selector itself lacks independent validation.
    approved.sort(key=lambda v:(-float(v['metrics']['sharpe']),str(v.get('id',''))))
    return {'items':approved,'evaluated':evaluated,'remain_in_cash':not approved,'execution_authorized':False}
