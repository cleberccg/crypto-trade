"""Finite isolated historical simulation; public files only, no network or orders."""
import json
import os
import time
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path

import pandas as pd
import psutil
from research_platform.lake import Lake
from research_platform.quant_signals import shock_reversion
from research_platform.common import clean
from risk.exchange_filters import SymbolFilters
from simulation.engine import simulate,SimulationConfig,SimulationCancelled
from simulation.execution_model import ExecutionModel
from simulation.metrics import compute_metrics

CUTOFF=datetime(2026,12,14,11,tzinfo=timezone.utc)
SYMBOL='SOLUSDT'
ROOT=Path('/app/.research-night')

def expired(now=None):
    return (now or datetime.now(timezone.utc)) >= CUTOFF

def write(path,value):
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(value,ensure_ascii=False,allow_nan=False),encoding='utf-8');tmp.replace(path)

def run():
    partition=os.environ.get('NIGHT_PARTITION')
    if partition not in {'0','1'}: raise ValueError('INVALID_PARTITION')
    output=ROOT/('part-'+partition);output.mkdir(parents=True,exist_ok=True)
    result_path=output/'result.json';status_path=output/'status.json'
    if result_path.exists():
        print('Resultado já existe; nenhuma repetição.')
        return
    state={'state':'STARTING','at':datetime.now(timezone.utc).isoformat(),'cutoff_utc':CUTOFF.isoformat(),'max_runtime_seconds':600,'scenario':int(partition)+1,'symbol':SYMBOL,'financial_orders':False}
    write(status_path,state)
    try:
        if expired(): raise SimulationCancelled('CUTOFF')
        while psutil.cpu_percent(interval=.2)>=85 or psutil.virtual_memory().available<1024**3:
            state.update(state='PAUSED_RESOURCES',at=datetime.now(timezone.utc).isoformat());write(status_path,state)
            if expired(): raise SimulationCancelled('CUTOFF')
            time.sleep(10)
        lake=Lake();entry=lake.catalog.get(SYMBOL+'|1d')
        if not entry or entry.get('quality_flags') or not lake.verify(SYMBOL,'1d'):raise ValueError('DATASET_QUALITY_OR_HASH')
        public=json.loads(Path('/app/public_filters.json').read_text(encoding='utf-8-sig'))['filters'][SYMBOL]
        filters=SymbolFilters.from_binance_symbol(public['info'],captured_at=datetime.fromisoformat(public['captured_at']),source='PUBLIC_PRESERVED_SNAPSHOT_NOT_HISTORICAL')
        frame=lake.frame(SYMBOL,'1d','2023-06-01','2026-11-30',max_rows=6000,dataset_sha256=entry['sha256'])
        if len(frame)<220:raise ValueError('INSUFFICIENT_HISTORY')
        target=shock_reversion(frame['close']); mult=Decimal(int(partition)+1)
        model=ExecutionModel(taker_fee=Decimal('.001')*mult,spread_bps=Decimal('2')*mult,slippage_bps=Decimal('3')*mult,latency_bars=1,seed=7)
        cfg=SimulationConfig(initial_capital=Decimal('20'),max_weight=Decimal('1'),symbol=SYMBOL)
        state.update(state='RUNNING',at=datetime.now(timezone.utc).isoformat(),dataset_sha256=entry['sha256']);write(status_path,state)
        result=simulate(frame,target,cfg,model,filters=filters,cancel_check=expired)
        benchmark=simulate(frame,pd.Series(1.,index=frame.index),cfg,model,filters=filters,cancel_check=expired)
        if expired():raise SimulationCancelled('CUTOFF')
        report={'symbol':SYMBOL,'hypothesis':'shock_reversion','scenario_multiplier':int(mult),'initial_usdt':20,'cash_benchmark_usdt':20,'buy_hold_final_usdt':str(benchmark.final_equity),'metrics':clean(compute_metrics(result,bootstrap_draws=100)),'dataset_sha256':entry['sha256'],'code_revision':os.environ.get('RESEARCH_CODE_REVISION'),'classification':'INSUFFICIENT_DATA','independent_oos':False,'financial_execution':False,'limits':['Development history previously explored','Current public filters applied historically','No multiple-comparisons adjustment','No private account eligibility'], 'completed_at':datetime.now(timezone.utc).isoformat()}
        write(result_path,report);state.update(state='DONE',at=report['completed_at']);write(status_path,state)
        print(json.dumps({'state':'DONE','scenario':int(mult),'symbol':SYMBOL,'net_return':report['metrics'].get('net_return'),'final_equity':report['metrics'].get('final_equity'),'classification':'INSUFFICIENT_DATA'}))
    except (Exception,KeyboardInterrupt) as exc:
        state.update(state='STOPPED' if isinstance(exc,SimulationCancelled) else 'ERROR',error_type=type(exc).__name__,at=datetime.now(timezone.utc).isoformat());write(status_path,state)
        print(json.dumps(state));raise

if __name__=='__main__':run()
