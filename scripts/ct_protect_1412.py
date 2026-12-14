"""One frozen offline screen; prints JSON to stdout, never accesses a database or network."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd
from risk.exchange_filters import SymbolFilters
from simulation.engine import SimulationConfig, simulate, validate_frame
from simulation.execution_model import ExecutionModel

ASSETS = ('SOLUSDT', 'XRPUSDT', 'LINKUSDT')
START, END = '2023-06-01', '2026-11-30'
PLAN = ROOT / 'docs/research/CT_PROTECT_1412_PLANO.md'


def targets(asset: pd.Series, btc: pd.Series) -> pd.Series:
    if not asset.index.equals(btc.index):
        raise ValueError('BTC and asset timestamps differ')
    vol = asset.pct_change(fill_method=None).rolling(20, min_periods=20).std() * math.sqrt(365)
    eligible = (asset > asset.rolling(200, min_periods=200).mean()) & (btc > btc.rolling(200, min_periods=200).mean()) & vol.notna()
    weight = (0.8 / vol.where(vol != 0, float('inf'))).clip(upper=1)
    weight = weight.mask(vol == 0, 1.0)
    return weight.where(eligible, 0.0).fillna(0.0)


def summary(result):
    curve = pd.concat([pd.Series([20.0]), result.equity.reset_index(drop=True)], ignore_index=True)
    counts = Counter(e['kind'] for e in result.events if e['kind'].startswith('REJECTED') or e['kind'] == 'NO_QUANTITY_AFTER_ROUNDING')
    reasons = Counter(e.get('reasons', '') for e in result.events if e['kind'] == 'REJECTED_FILTERS')
    return {'final_usdt': float(result.final_equity), 'drawdown_max_pct': float((1 - curve / curve.cummax()).max() * 100),
            'cash_usdt': str(result.portfolio.cash), 'base_remaining': str(result.portfolio.base),
            'costs_usdt': {k: str(v) for k, v in result.costs.items()}, 'fills': sum(e['kind'] == 'FILL' for e in result.events),
            'rejections': dict(counts), 'filter_reasons': dict(reasons), 'run_hash': result.run_hash}


def read_filters(paths):
    entries = {}
    for path in paths:
        payload = json.loads(Path(path).read_text(encoding='utf-8-sig'))
        for symbol, entry in payload['filters'].items():
            if symbol not in ASSETS:
                continue
            if symbol in entries:
                raise ValueError(f'duplicate filter snapshot: {symbol}')
            info = entry['info']
            if info['symbol'] != symbol or info['quoteAsset'] != 'USDT':
                raise ValueError(f'filter identity mismatch: {symbol}')
            captured = datetime.fromisoformat(entry['captured_at'].replace('Z', '+00:00'))
            if captured.utcoffset() is None:
                raise ValueError(f'filter timestamp lacks timezone: {symbol}')
            filters = SymbolFilters.from_binance_symbol(info, captured_at=captured, source='PRESERVED_PUBLIC_SNAPSHOT')
            if filters.status != 'TRADING' or 'MARKET' not in filters.order_types:
                raise ValueError(f'ineligible snapshot: {symbol}')
            entries[symbol] = (filters, {'captured_at': captured.isoformat(), 'file_sha256': hashlib.sha256(Path(path).read_bytes()).hexdigest()})
    missing = set(ASSETS) - entries.keys()
    if missing:
        raise ValueError('full public snapshots missing: ' + ', '.join(sorted(missing)))
    return entries


def load_frames(lake):
    frames, hashes = {}, {}
    expected = pd.date_range(START, END, freq='1D', tz='UTC')
    for symbol in ('BTCUSDT', *ASSETS):
        entry = lake.catalog.get(symbol + '|1d')
        if not entry or entry.get('quality_flags') or not lake.verify(symbol, '1d'):
            raise ValueError(f'missing, flagged or unverifiable dataset: {symbol}')
        frame = lake.frame(symbol, '1d', START, END, max_rows=2000)
        validate_frame(frame)
        if not frame.index.equals(expected):
            raise ValueError(f'incomplete or unsynchronized daily candles: {symbol}')
        frames[symbol], hashes[symbol] = frame, entry['sha256']
    return frames, hashes


def run(frames, filters, hashes):
    output = {'plan_sha256': hashlib.sha256(PLAN.read_bytes()).hexdigest(),
              'script_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), 'dataset_sha256': hashes,
              'period': [START, END], 'capital_usdt_per_asset': 20, 'cash_benchmark_usdt': 20,
              'filters_are_historical': False, 'independent_oos': False, 'rows': []}
    for symbol in ASSETS:
        frame = frames[symbol]
        signal = targets(frame.close, frames['BTCUSDT'].close)
        filt, provenance = filters[symbol]
        config = SimulationConfig(initial_capital=Decimal('20'), symbol=symbol)
        for multiplier in (1, 2):
            model = ExecutionModel(taker_fee=Decimal('0.001') * multiplier, spread_bps=Decimal('2') * multiplier,
                                   slippage_bps=Decimal('3') * multiplier, latency_bars=1, seed=7)
            strategy = simulate(frame, signal, config, model, filters=filt)
            benchmark = simulate(frame, pd.Series(1.0, index=frame.index), config, model, filters=filt)
            output['rows'].append({'symbol': symbol, 'cost_multiplier': multiplier, 'filter_snapshot': provenance,
                                   'strategy': summary(strategy), 'buy_hold': summary(benchmark)})
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--filters', action='append', required=True, help='JSON plan with filters: SYMBOL -> {info, captured_at}; repeat for multiple files')
    args = parser.parse_args()
    filters = read_filters(args.filters)
    from research_platform.lake import Lake
    frames, hashes = load_frames(Lake())
    print(json.dumps(run(frames, filters, hashes), indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
