"""Finite preregistered gold-token exploration via the local offline worker only."""
import json,hashlib,os,sys,time,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
os.environ.update(RESEARCH_MODE='1',PYTHON_DOTENV_DISABLED='1')
import httpx
from research_protocol.experiments import ExperimentRegistry
from research_platform.lake_maintenance import exclusive_collector
from research_platform.common import clean
OUT=ROOT/'docs/phase2';PLAN=OUT/'gold_study.json';JOURNAL=OUT/'gold_experiments.jsonl'

def save(value):
    temporary=PLAN.with_suffix('.new');temporary.write_text(json.dumps(clean(value),indent=2,ensure_ascii=False,allow_nan=False),encoding='utf-8');temporary.replace(PLAN)

def execute():
    credentials=json.loads((ROOT/'secrets/research-local/config.json').read_text(encoding='utf-8'))
    with httpx.Client(base_url='http://127.0.0.1:8010/api/v2',timeout=30,trust_env=False) as client:
        response=client.post('/auth/login',json={'username':credentials['username'],'password':credentials['login_password']});response.raise_for_status();client.headers['Authorization']='Bearer '+response.json()['access_token']
        try:
            if PLAN.exists():plan=json.loads(PLAN.read_text(encoding='utf-8'))
            else:
                if JOURNAL.exists():raise RuntimeError('Unpaired existing scientific registry; preserve and inspect, do not register more trials')
                catalog=client.get('/datasets').json();entry=next(v for v in catalog if v['symbol']=='PAXGUSDT' and v['timeframe']=='1d')
                if entry.get('quality_flags'):raise RuntimeError('Gold dataset has quality flags; no automatic experiment')
                start=entry['first_candle'][:10];end=entry['last_candle'][:10]
                criteria={'net_profit_factor_min':1.30,'annualized_sharpe_min':1.,'max_drawdown_max':.20,'positive_expectancy':True,'min_completed_trades':30,'positive_independent_oos':True,'robust_positive_costs_2x':True,'risk_adjusted_benchmark_advantage':True,'historical_filters_valid':True}
                registry=ExperimentRegistry(JOURNAL);registry.set_budget('gold_daily_baselines',2,'Two existing causal baseline definitions only; no parameter search or changes after results.')
                code=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
                exp=registry.preregister(family='gold_daily_baselines',hypothesis='Daily absolute momentum90 and SMA200 on a public gold token may improve drawdown-adjusted results versus the same-token buy-and-hold benchmark.',rationale='Explore a defensive market using existing causal implementations and explicit friction; selected history is DEVELOPMENT, not independent OOS.',strategy='EXISTING_SMA200_AND_MOMENTUM90',params={'variants':[{'strategy':'sma200','lookback':200},{'strategy':'momentum90','lookback':90}],'seed':7,'capital':'17.82128608','quote_currency':'USDT','code_commit':code,'prior_known_variants':19,'no_financial_execution':True,'filters_are_current_scenarios_not_historical':True},universe=['PAXGUSDT'],periods={'DEVELOPMENT':[start,end]},costs={'fee_bps':10,'spread_bps':2,'slippage_bps':3,'multipliers':[1,2],'latency_bars':1},metrics=['net_return','max_drawdown','sharpe','sortino','profit_factor','expectancy_per_trade','trades','rejections','total_costs','same_cost_buy_and_hold'],criteria=criteria,variants_planned=2,dataset_ids=['PAXGUSDT|1d'],dataset_hashes={'PAXGUSDT|1d':entry['sha256']})
                plan={'experiment_id':exp,'criteria_hash':registry.get(exp)['criteria_hash'],'dataset_sha256':entry['sha256'],'status':'PREREGISTERED','approved':0,'independent_oos':False,'financial_execution_authorized':False,'start':start,'end':end,'scenarios':[]}
                for strategy,lookback in [('sma200',200),('momentum90',90)]:
                    for multiplier in [1,2]:plan['scenarios'].append({'config':{'strategy':strategy,'symbol':'PAXGUSDT','timeframe':'1d','start':start,'end':end,'capital':'17.82128608','lookback':lookback,'fee_bps':'10','spread_bps':'2','slippage_bps':'3','cost_multiplier':str(multiplier),'latency_bars':1},'job_id':None})
                save(plan)
            if plan['status']=='COMPLETED':print('Existing finite gold study preserved; no additional jobs.');return
            registry=ExperimentRegistry(JOURNAL);registry.verify()
            for scenario in plan['scenarios']:
                if not scenario['job_id']:
                    response=client.post('/backtests',json=scenario['config']);response.raise_for_status();scenario['job_id']=response.json()['id'];save(plan)
                deadline=time.monotonic()+120
                while True:
                    response=client.get('/backtests/'+scenario['job_id']);response.raise_for_status();job=response.json()
                    if job['status'] in {'DONE','ERROR','CANCELLED'}:break
                    if time.monotonic()>deadline:raise RuntimeError('Offline study job deadline exceeded; checkpoint preserved, no resubmit')
                    time.sleep(.5)
                scenario['status']=job['status']
                if job['status']!='DONE':save(plan);raise RuntimeError('Offline study not completed; preserve the existing job for inspection')
                result=job['result'];assert result['dataset_hash']==plan['dataset_sha256'] and result['execution_allowed'] is False
                scenario.update(metrics=result['metrics'],benchmark_final=result['benchmark_final'],run_hash=result['run_hash'],filters_are_historical=False,filters_captured_at=result['filters_captured_at'],classification='INSUFFICIENT_DATA')
                save(plan)
                print(scenario['config']['strategy'],'costs',scenario['config']['cost_multiplier'],'DONE',flush=True)
            registry.complete(plan['experiment_id'],criteria_hash=plan['criteria_hash'],variants_tested=2,results={'scenarios':plan['scenarios'],'approved':0,'classification':'INSUFFICIENT_DATA'},decision='INCONCLUSIVE',reason='No independent holdout, current filters only, limited single-instrument sample and no complete selector/multiple-comparison validation; performance is exploratory, not financial authorization.')
            registry.verify();plan['status']='COMPLETED';save(plan)
        finally:client.post('/auth/logout')
    print('Finite gold exploration complete: two variants/four cost scenarios; no economic approval.')
if __name__=='__main__':
    with exclusive_collector(ROOT/'.research-local/gold-study.lock'):execute()
