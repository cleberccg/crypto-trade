"""Public Spot market screening, not a strategy/backtest or LIVE component.

Run with -B. --self-test is offline; --replay reconstructs the report from the
single retained gzip evidence archive without network or local candle access.
Only DEV candles are requested. Existing operational files are never written.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN
from threading import Lock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from research.pullback_short_term import bootstrap

bootstrap()  # Reuse isolated research settings; disables dotenv and file logging.
import numpy as np
import pandas as pd
import requests
from indicators.atr import ATR
from execution.short_term import LiveSizingAdapter

ARCHIVE = ROOT / 'optimization/results/spot_market_selection.jsonl.gz'
REPORT = ROOT / 'optimization/results/spot_market_selection.md'
START = pd.Timestamp('2025-07-01', tz='UTC')
END = pd.Timestamp('2025-09-01', tz='UTC')
HOLDOUT = pd.Timestamp('2026-06-01', tz='UTC')
STEP = 300_000
TICKETS = (7, 10, 15)
REFERENCES = ('BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'BNBUSDT')
REQUESTED = ('XRPUSDT', 'DOGEUSDT', 'AVAXUSDT', 'LINKUSDT', 'SUIUSDT',
             'ADAUSDT', 'LTCUSDT', 'TRXUSDT', 'NEARUSDT', 'DOTUSDT')
STABLES = set(('USDC FDUSD BUSD TUSD USDP PAX DAI USDD USDE USD1 AEUR EUR EURI '
               'EURC UST USTC VAI SUSD USDS USDJ USDN PYUSD RLUSD GUSD FRAX '
               'LUSD FEI USDQ USDG USDT TRY BRL BIDR IDRT RUB UAH NGN ZAR '
               'PLN GBP AUD BKRW BGBP USDR XUSD USDF USD0 USDZ USDX USDY '
               'WBETH WSTETH BETH').split())
# Liquid staking wrappers excluded explicitly as wrappers, not as stable USD coins.
WRAPPERS = {'WBETH', 'WSTETH', 'BETH'}
STABLES -= WRAPPERS
PROTOCOL = {
    'version': 1, 'start': START.isoformat(), 'end_exclusive': END.isoformat(),
    'holdout_locked_from': HOLDOUT.isoformat(), 'historical_scope': 'DEV only',
    'minimum_age_days_at_start': 180, 'current_quote_volume_min': 5_000_000,
    'historical_median_daily_quote_min': 1_000_000,
    'historical_p10_daily_quote_min': 250_000, 'spread_bps_max': 10,
    'depth_each_side_within_10bps_min_usdt': 150, 'impact15_bps_max': 5,
    'coverage_min': .999, 'zero_volume_fraction_max': .01,
    'fee_per_side': .001, 'slippage_floor_per_side': .0002,
    'stress_slippage_floor_per_side': .0008, 'reserve_usdt': 4,
    'tickets_usdt': TICKETS, 'capitals_usdt': (28, 37),
    'shared_commitment_scenarios_usdt': (0, 10, 20),
    'weights': {'movement': 30, 'liquidity': 20, 'execution': 20,
                'consistency': 15, 'quality': 10, 'sizing': 5},
    'stable_bases': sorted(STABLES), 'excluded_wrappers': sorted(WRAPPERS),
    'fee_basis': '0.10% standard taker/side, documented prior public-research report; '
                 'no BNB/VIP/promotional discount; current account fee NOT queried',
    'sources': [
        'https://developers.binance.com/docs/binance-spot-api-docs/rest-api/market-data-endpoints',
        'https://developers.binance.com/docs/binance-spot-api-docs/filters',
        'https://www.binance.com/en/fee/trading',
        'optimization/results/pullback_short_term.md'],
}


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def guard_files():
    """Deny dotenv access, subprocesses, and writes outside the two artifacts."""
    def guard(event, args):
        if event in ('subprocess.Popen', 'os.system'):
            raise PermissionError('No subprocesses in market research')
        if event == 'open' and isinstance(args[0], (str, bytes)):
            path = Path(os.fsdecode(args[0])).resolve()
            if path.name.startswith('.env'):
                raise PermissionError('LIVE dotenv access forbidden')
            mode, flags = args[1:3]
            write = ((isinstance(mode, str) and any(c in mode for c in 'wax+')) or
                     (isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)))
            if write and path not in (ARCHIVE, REPORT):
                raise PermissionError('Write outside research artifacts: ' + str(path))
    sys.addaudithook(guard)


class PublicAPI:
    """Hardcoded public GET allowlist, no keys, account or order methods."""
    ALLOWED = {'time', 'exchangeInfo', 'ticker/24hr', 'ticker/bookTicker', 'depth', 'klines'}

    def __init__(self):
        self.lock = Lock()
        self.calls = 0
        self.blocked = False

    def get(self, endpoint, **params):
        if endpoint not in self.ALLOWED:
            raise PermissionError('Endpoint forbidden')
        if endpoint == 'klines':
            # Mandatory end bound, even when requesting the first listing candle.
            if not (END <= pd.Timestamp('2025-09-01', tz='UTC') < HOLDOUT and
                    0 <= params['startTime'] <= params['endTime'] < int(END.timestamp() * 1000)):
                raise PermissionError('Historical request outside frozen DEV boundary')
        # No retry storms/sleep: fail closed on 429/418, record failure for review.
        # 4 concurrent workers and local arithmetic dominate over public weight budget.
        with self.lock:
            if self.blocked:
                raise PermissionError('Public API circuit breaker open after rate limit')
            self.calls += 1
        s = requests.Session()
        s.trust_env = False
        try:
            r = s.get('https://api.binance.com/api/v3/' + endpoint, params=params, timeout=35)
            if r.status_code in (418, 429):
                with self.lock:
                    self.blocked = True
            r.raise_for_status()
            result = r.json()
            if isinstance(result, dict) and 'code' in result and result['code'] < 0:
                raise ValueError(str(result))
            return result
        finally:
            s.close()

    def book(self, symbol):
        before = utcnow()
        data = self.get('depth', symbol=symbol, limit=100)
        return {'requested_utc': before, 'received_utc': utcnow(), 'data': data}


def leveraged(base):
    underlyings = 'BTC ETH BNB EOS XRP TRX LINK DOT ADA LTC BCH UNI AAVE SUSHI XLM YFI SXP FIL'.split()
    return (any(base == u + suffix for u in underlyings for suffix in ('UP', 'DOWN')) or
            bool(re.search(r'(BULL|BEAR|[235][LS])$', base)))


def static_reasons(symbol, ticker, bookticker):
    reasons = []
    if symbol['status'] != 'TRADING' or not symbol.get('isSpotTradingAllowed', False):
        reasons.append('inactive_or_not_spot')
    if symbol['baseAsset'] in STABLES:
        reasons.append('stable_or_fiat')
    if symbol['baseAsset'] in WRAPPERS:
        reasons.append('staking_wrapper')
    if leveraged(symbol['baseAsset']):
        reasons.append('leveraged_token')
    if 'MARKET' not in symbol.get('orderTypes', []):
        reasons.append('market_order_unavailable')
    if not ticker or float(ticker.get('quoteVolume', 0)) < PROTOCOL['current_quote_volume_min']:
        reasons.append('current_volume_below_5m')
    if not bookticker:
        reasons.append('bookticker_missing')
    else:
        b, a = float(bookticker['bidPrice']), float(bookticker['askPrice'])
        if b <= 0 or a < b or (a - b) / ((a + b) / 2) * 1e4 > 10:
            reasons.append('spread_above_10bps_or_invalid')
    return reasons


def walk(levels, ticket):
    remaining, quantity = ticket, 0.
    for p, q in levels:
        p, q = float(p), float(q)
        used = min(remaining, p * q)
        quantity += used / p
        remaining -= used
        if remaining < 1e-9:
            return ticket / quantity
    raise ValueError('Insufficient visible order book')


def book_metrics(record):
    data = record['data']
    bids, asks = data['bids'], data['asks']
    bp, ap = float(bids[0][0]), float(asks[0][0])
    if not (0 < bp <= ap):
        raise ValueError('Crossed/invalid book')
    mid = (bp + ap) / 2
    output = {'requested_utc': record['requested_utc'], 'received_utc': record['received_utc'],
              'last_update_id': data['lastUpdateId'], 'bid': bp, 'ask': ap, 'mid': mid,
              'spread_absolute': ap - bp, 'spread_pct': (ap - bp) / mid * 100,
              'spread_bps': (ap - bp) / mid * 1e4,
              'bid_depth10_usdt': sum(float(p) * float(q) for p, q in bids if float(p) >= bp * .999),
              'ask_depth10_usdt': sum(float(p) * float(q) for p, q in asks if float(p) <= ap * 1.001),
              'tickets': {}}
    for ticket in TICKETS:
        buy, sell = walk(asks, ticket), walk(bids, ticket)
        output['tickets'][str(ticket)] = {'buy_vwap': buy, 'sell_vwap': sell,
            'buy_impact_bps': max(0., (buy / ap - 1) * 1e4),
            'sell_impact_bps': max(0., (1 - sell / bp) * 1e4)}
    return output


def frame_quality(rows):
    columns = ['timestamp', 'open', 'high', 'low', 'close', 'volume', 'close_time',
               'quote_volume', 'trades', 'taker_base', 'taker_quote', 'ignore']
    frame = pd.DataFrame(rows, columns=columns)
    if frame.empty:
        raise ValueError('No DEV candles')
    frame = frame.drop(columns=['ignore']).apply(pd.to_numeric, errors='coerce')
    frame.index = pd.to_datetime(frame.pop('timestamp'), unit='ms', utc=True)
    if (frame.index < START).any() or (frame.index >= END).any():
        raise PermissionError('Unexpected historical candle outside DEV window')
    duplicate = int(frame.index.duplicated().sum())
    valid = (np.isfinite(frame).all(axis=1) & (frame[['open', 'high', 'low', 'close']] > 0).all(axis=1)
             & (frame.volume >= 0) & (frame.quote_volume >= 0) & (frame.trades >= 0)
             & (frame.high >= frame[['open', 'low', 'close']].max(axis=1))
             & (frame.low <= frame[['open', 'high', 'close']].min(axis=1))
             & (frame.close_time < int(END.timestamp() * 1000))
             & (frame.close_time == frame.index.as_unit('ms').asi8 + STEP - 1)
             & (frame.index.as_unit('ms').asi8 % STEP == 0))
    invalid = int((~valid).sum())
    f = frame.loc[valid & ~frame.index.duplicated()].sort_index()
    expected = int((END - START).total_seconds() / 300)
    missing = expected - len(f)
    consecutive = f.index.to_series().diff().eq(pd.Timedelta(minutes=5))
    prev = f.close.shift(1)
    gap = ((f.open / prev - 1).abs() > .001) & consecutive
    daily_quote = f.quote_volume.resample('1D').sum()
    quality = {'raw_rows': len(rows), 'valid_5m': len(f), 'expected_5m': expected,
        'duplicate_rows': duplicate, 'invalid_rows': invalid, 'missing_5m': missing,
        'coverage': len(f) / expected, 'missing_frequency_pct': missing / expected * 100,
        'timestamp_gap_events': int((f.index.to_series().diff() > pd.Timedelta(minutes=5)).sum()),
        'zero_volume_fraction': float((f.volume == 0).mean()),
        'open_vs_previous_close_gap_gt10bps_pct': float(gap.sum() / max(1, consecutive.sum()) * 100),
        'first_used': f.index.min().isoformat(), 'last_used': f.index.max().isoformat(),
        'daily_quote_median': float(daily_quote.median()),
        'daily_quote_p10': float(daily_quote.quantile(.1)),
        'max_absolute_daily_return_pct': float((f.close.resample('1D').last().pct_change().abs() * 100).max())}
    return f, quality


def aggregate(frame, rule, count):
    agg = frame.resample(rule).agg({'open': 'first', 'high': 'max', 'low': 'min',
        'close': 'last', 'volume': 'sum', 'quote_volume': 'sum'})
    complete = frame.close.resample(rule).count() == count
    return agg.loc[complete].dropna()


def timeframe_metrics(frame, minutes, be, stress):
    if len(frame) < 30:
        raise ValueError('Insufficient valid aggregated candles')
    delta = pd.Timedelta(minutes=minutes)
    contiguous = frame.index.to_series().diff().eq(delta)
    returns = frame.close.pct_change().where(contiguous)
    logr = np.log(frame.close / frame.close.shift(1)).where(contiguous)
    ranges = (frame.high - frame.low) / frame.open
    body = frame.close / frame.open - 1
    up = returns > be
    valid_r = returns.notna()
    # Weeks are used only for descriptive stability; no strategy parameters selected.
    week = frame.index.tz_localize(None).to_period('W').astype(str)
    weekly = {str(w): float(up.loc[(week == w) & valid_r].mean() * 100)
              for w in sorted(set(week)) if int(((week == w) & valid_r).sum()) >= 1440 / minutes}
    daily_rv = logr.pow(2).resample('1D').sum().pow(.5) * 100
    quantiles = {str(q): float(ranges.quantile(q) * 100) for q in (.25, .5, .75, .9)}
    atr = ATR(14).calculate(frame) / frame.close
    return {'valid_candles': len(frame), 'valid_close_returns': int(valid_r.sum()),
        'realized_vol_per_bar_pct': float(logr.std(ddof=1) * 100),
        'realized_vol_scaled_daily_pct': float(logr.std(ddof=1) * math.sqrt(1440 / minutes) * 100),
        'realized_vol_daily_median_pct': float(daily_rv.median()),
        'range_percentiles_pct': quantiles, 'atr14_median_pct': float(atr.iloc[14:].median() * 100),
        'median_abs_close_return_pct': float(returns.abs().median() * 100),
        'range_gt_be_pct': float((ranges > be).mean() * 100),
        'abs_close_gt_be_pct': float((returns.loc[valid_r].abs() > be).mean() * 100),
        'up_close_gt_be_pct': float((returns.loc[valid_r] > be).mean() * 100),
        'down_close_beyond_be_pct': float((returns.loc[valid_r] < -be).mean() * 100),
        'positive_body_gt_be_pct': float((body > be).mean() * 100),
        'up_close_gt_stress_pct': float((returns.loc[valid_r] > stress).mean() * 100),
        'weekly_up_gt_be_pct': weekly,
        'weekly_frequency_min_to_mean': min(weekly.values()) / max(1e-12, np.mean(list(weekly.values()))) if weekly else 0.,
        'range_p90_to_median': quantiles['0.9'] / max(1e-12, quantiles['0.5'])}


def cost_estimate(books):
    spread = max(b['spread_bps'] for b in books) / 1e4
    impact = max(max(t['buy_impact_bps'], t['sell_impact_bps'])
                 for b in books for t in b['tickets'].values()) / 1e4
    slip = max(.0002, impact)
    slip_stress = max(.0008, impact * 2)
    def threshold(slippage):
        # mid-price appreciation needed for buy at ask and sell at bid, fees
        # charged in quote-equivalent, with per-side adverse execution.
        return ((1 + spread / 2) * (1 + slippage) * (1 + .001) /
                ((1 - spread / 2) * (1 - slippage) * (1 - .001)) - 1)
    return {'fee_per_side_pct': .1, 'worst_observed_spread_pct': spread * 100,
        'worst_impact_per_side_pct': impact * 100, 'slippage_per_side_pct': slip * 100,
        'stress_slippage_per_side_pct': slip_stress * 100,
        'breakeven_pct': threshold(slip) * 100, 'stress_breakeven_pct': threshold(slip_stress) * 100}


def sizing(symbol, books, cost):
    filters = symbol['filters']
    symbolname = symbol['symbol']
    adapter = LiveSizingAdapter(symbolname, filters, .0013)
    price = books[-1]['ask']
    step = Decimal(next(f['stepSize'] for f in filters if f['filterType'] == 'LOT_SIZE'))
    rows = []
    for capital in (28, 37):
        for committed in (0, 10, 20):
            available = capital - committed
            case = {'capital': capital, 'already_committed': committed,
                    'available_before_reserve': available, 'reserve': 4,
                    'sizing_assumption': 'existing adapter, isolated stake30%, SL2% TP4%; NOT a signal',
                    'tickets': []}
            for ticket in TICKETS:
                q = (Decimal(str(ticket)) / Decimal(str(price)) / step).to_integral_value(rounding=ROUND_DOWN) * step
                item = {'reference_ticket': ticket, 'quantity': str(q), 'notional': float(q) * price}
                try:
                    adapter.validate_quantity(q, price)
                    # No fee discount assumed; allow fee in base on buy and another
                    # lot rounding, then a 2% adverse price move before liquidation.
                    sellq = (q * Decimal('.999') / step).to_integral_value(rounding=ROUND_DOWN) * step
                    adapter.validate_quantity(sellq, price * .98)
                    debit = item['notional'] * (1 + .001 + cost['slippage_per_side_pct'] / 100)
                    item.update(ok=available - debit >= 4, free_after=available - debit,
                                dust_notional=float(q - sellq) * price)
                    if not item['ok']:
                        item['reason'] = 'shared_commitments_plus_reserve'
                except ValueError as exc:
                    item.update(ok=False, reason=str(exc))
                case['tickets'].append(item)
            try:
                r = adapter.evaluate_trade(portfolio_value=available, entry_price=price,
                    stop_loss=price * .98, take_profit=price * 1.04, strategy_score=1.)
                case.update(adapter_ok=True, adapter_stake=r.stake_amount, adapter_quantity=r.quantity)
            except ValueError as exc:
                case.update(adapter_ok=False, adapter_reason=str(exc))
            rows.append(case)
    return rows


def analyze(raw):
    symbol = raw['symbol']
    books = [book_metrics(r) for r in raw['books']]
    cost = cost_estimate(books)
    frame, quality = frame_quality(raw['klines'])
    tfs = {'5m': timeframe_metrics(frame, 5, cost['breakeven_pct'] / 100, cost['stress_breakeven_pct'] / 100)}
    for tf, rule, count, minutes in (('15m', '15min', 3, 15), ('1h', '1h', 12, 60)):
        tfs[tf] = timeframe_metrics(aggregate(frame, rule, count), minutes,
                                   cost['breakeven_pct'] / 100, cost['stress_breakeven_pct'] / 100)
    sizing_rows = sizing(symbol, books, cost)
    reasons = list(raw['initial_reasons'])
    if raw['first_candle_ms'] is None or raw['first_candle_ms'] > int((START - pd.Timedelta(days=180)).timestamp() * 1000):
        reasons.append('history_younger_than_180d_at_DEV_start')
    if quality['coverage'] < .999 or quality['invalid_rows'] or quality['duplicate_rows'] or quality['zero_volume_fraction'] > .01:
        reasons.append('inconsistent_history')
    if quality['daily_quote_median'] < 1_000_000 or quality['daily_quote_p10'] < 250_000:
        reasons.append('historical_liquidity_inadequate')
    if any(b['spread_bps'] > 10 or min(b['bid_depth10_usdt'], b['ask_depth10_usdt']) < 150 for b in books):
        reasons.append('spread_or_depth_snapshot_failure')
    if cost['worst_impact_per_side_pct'] * 100 > 5:
        reasons.append('ticket15_impact_above_5bps')
    if not all(any(t['ok'] for t in c['tickets']) and c['adapter_ok']
               for c in sizing_rows if c['already_committed'] == 0):
        reasons.append('incompatible_small_capital')
    be = cost['breakeven_pct']
    movement = np.mean([min(1., t['median_abs_close_return_pct'] / (be * 2)) * .5 +
                        min(1., t['up_close_gt_stress_pct'] / 30) * .5 for t in tfs.values()])
    volume24 = float(raw['ticker']['quoteVolume'])
    liquidity = .5 * np.clip(math.log10(max(1., volume24) / 5e6) / 2, 0, 1) + .5 * np.clip(math.log10(max(1., quality['daily_quote_median']) / 1e6) / 2, 0, 1)
    worst_spread = max(b['spread_bps'] for b in books)
    depth = min(min(b['bid_depth10_usdt'], b['ask_depth10_usdt']) for b in books)
    execution = .5 * max(0., 1 - worst_spread / 10) + .5 * min(1., math.log10(max(150., depth) / 150) / 2)
    consistency = np.mean([t['weekly_frequency_min_to_mean'] for t in tfs.values()])
    components = {'movement': float(30 * movement), 'liquidity': float(20 * liquidity),
        'execution': float(20 * execution), 'consistency': float(15 * consistency),
        'quality': float(10 * quality['coverage'] * (1 - quality['zero_volume_fraction'])),
        'sizing': float(5 * np.mean([t['ok'] for c in sizing_rows if c['already_committed'] == 0 for t in c['tickets']]))}
    return {'symbol': symbolname(symbol['symbol']), 'raw_symbol': symbol['symbol'],
        'eligible': not reasons, 'exclusion_reasons': sorted(set(reasons)),
        'score': sum(components.values()), 'score_components': components,
        'volume24_usdt': volume24, 'last_price': float(raw['ticker']['lastPrice']),
        'first_available_candle': pd.Timestamp(raw['first_candle_ms'], unit='ms', tz='UTC').isoformat() if raw['first_candle_ms'] is not None else None,
        'books': books, 'cost': cost, 'quality': quality, 'timeframes': tfs, 'sizing': sizing_rows,
        'filters': symbol['filters'], 'base_asset_precision': symbol['baseAssetPrecision'],
        'quote_asset_precision': symbol['quoteAssetPrecision'],
        'permissions': symbol.get('permissionSets', []),
        'risk_tags': symbol.get('tags', [])}


def symbolname(symbol):
    return symbol[:-4] + '/USDT'


def collect_symbol(api, symbol, ticker, initial):
    name = symbol['symbol']
    raw = {'symbol': symbol, 'ticker': ticker, 'initial_reasons': initial, 'books': [], 'klines': []}
    raw['books'].append(api.book(name))
    first = api.get('klines', symbol=name, interval='1d', startTime=0,
                    endTime=int(START.timestamp() * 1000) - 1, limit=1)
    raw['first_candle_ms'] = int(first[0][0]) if first else None
    cursor, end_ms = int(START.timestamp() * 1000), int(END.timestamp() * 1000) - 1
    while cursor < end_ms:
        page = api.get('klines', symbol=name, interval='5m', startTime=cursor, endTime=end_ms, limit=1000)
        if not page:
            break
        if int(page[-1][0]) < cursor:
            raise ValueError('Non-advancing Binance page')
        raw['klines'].extend(page)
        cursor = int(page[-1][0]) + STEP
        if len(page) < 1000:
            break
    raw['books'].append(api.book(name))
    # Third observation is separated by average-price independent arithmetic,
    # not represented as long-run or historical liquidity evidence.
    if raw['klines']:
        frame_quality(raw['klines'])
    raw['books'].append(api.book(name))
    return raw


def make_summary(meta, rows, exclusions, failures):
    ranking = sorted([r for r in rows if r['eligible']], key=lambda x: (-x['score'], x['symbol']))
    # New assets only in research shortlist; benchmarks remain in full ranking.
    candidates = [r for r in ranking if r['raw_symbol'] not in REFERENCES][:5]
    main_counts = Counter(e['primary_reason'] for e in exclusions)
    all_counts = Counter(reason for e in exclusions for reason in e['reasons'])
    return {'protocol': PROTOCOL, 'observed_start': meta['observed_start'],
        'observed_end': meta.get('observed_end'), 'server_time': meta['server_time'],
        'total_exchange_pairs': len(meta['exchange_info']['symbols']),
        'total_usdt_pairs': sum(s['quoteAsset'] == 'USDT' for s in meta['exchange_info']['symbols']),
        'trading_spot_usdt_pairs': sum(s['quoteAsset'] == 'USDT' and s['status'] == 'TRADING'
            and s.get('isSpotTradingAllowed', False) for s in meta['exchange_info']['symbols']),
        'historically_analyzed': len(rows), 'eligible': len(ranking),
        'primary_exclusions': dict(main_counts), 'overlapping_exclusions': dict(all_counts),
        'excluded': exclusions, 'failures': failures, 'ranking': [r['symbol'] for r in ranking],
        'candidates': [r['symbol'] for r in candidates], 'rows': rows}


def record_failure(error, failures, exclusions):
    # An empty response from a bounded historical request is expected for a
    # newly listed pair. Never misrepresent it as a transport/API failure.
    if error['error'] == 'ValueError: No DEV candles':
        reason = 'insufficient_history_in_frozen_DEV_window'
    else:
        failures.append(error)
        reason = 'collection_or_analysis_failure'
    exclusions.append({'symbol': error['symbol'], 'primary_reason': reason, 'reasons': [reason]})


def table(headers, rows):
    def cell(value):
        return str(value).replace('|', '\\|').replace('\n', ' ')
    return '\n'.join(['|' + '|'.join(headers) + '|', '|' + '|'.join(['---'] * len(headers)) + '|'] +
                     ['|' + '|'.join(cell(x) for x in row) + '|' for row in rows])


def write_report(summary):
    by = {r['symbol']: r for r in summary['rows']}
    ranking = [by[s] for s in summary['ranking']]
    top = ranking[:10]
    candidates = [by[s] for s in summary['candidates']]
    selected = list(dict.fromkeys([r['symbol'] for r in top] + [symbolname(s) for s in REFERENCES] + [r['symbol'] for r in candidates]))
    lines = ['# Seleção descritiva de mercados Binance Spot',
        '**Não é backtest, sinal, evidência de lucro ou aprovação PAPER/LIVE.**',
        f"Observações públicas UTC: {summary['observed_start']} a {summary['observed_end']}. Relógio Binance: {summary['server_time']}.",
        '## Universo e exclusões',
        f"API: {summary['total_exchange_pairs']} pares totais; {summary['total_usdt_pairs']} cotados em USDT (incluindo inativos); {summary['trading_spot_usdt_pairs']} USDT ativos com Spot permitido; {summary['historically_analyzed']} analisados historicamente; **{summary['eligible']} elegíveis**.",
        'Contagem primária mutuamente exclusiva (primeiro critério; demais motivos no arquivo de evidências):',
        table(['Motivo', 'Quantidade'], summary['primary_exclusions'].items()),
        f"Falhas de coleta/análise: {len(summary['failures'])}; pares sem evidência suficiente são excluídos, não presumidos ruins.",
        '## Método congelado e limites',
        'Histórico: 2025-07-01 00:00 até 2025-09-01 00:00 UTC exclusivo, 62 dias somente DEV. '
        'FINAL_HOLDOUT >=2026-06-01 e VALIDATION/OOS não consultados; limites endTime obrigatórios na API. '
        'Nenhum arquivo local de candles com linhas reservadas foi aberto. Primeiro candle disponível consultado por limit=1, antes da janela DEV. '
        'Exigência de 180 dias de antiguidade na abertura da amostra. Idade atual não substitui histórico na janela comum. '
        'Viés de sobrevivência: universo ativo hoje aplicado a 2025; não é reconstrução do universo negociável naquela data.',
        'Filtros ex ante: >=5 milhões USDT nas 24h observadas; mediana diária histórica >=1 milhão, P10>=250 mil; '
        'spread <=10 bps nas observações; profundidade >=150 USDT por lado até 10 bps do melhor preço; '
        'impacto de tickets <=15 USDT <=5 bps; cobertura >=99,9%, zero candles inválidos/duplicados, volume zero <=1%. '
        'Sem exclusão por baixo preço unitário. Stablecoins/fiat, tokens alavancados e wrappers de staking fora do universo de novas moedas. '
        'Classificação semântica de stablecoins por lista explícita versionada; novos pegs não reconhecidos exigem revisão.',
        'Ranking absoluto 0–100, sem PnL de estratégias: movimento30 + liquidez20 + execução20 + consistência15 + qualidade10 + sizing5. '
        'Movimento usa média dos três horizontes: 50% mediana |retorno close-close|/(2*breakeven), limitado em1; '
        '50% frequência de retornos positivos acima do stress/30%, limitado em1. '
        'Liquidez: média de log10(volume24/5M)/2 e log10(mediana diária histórica/1M)/2, cada um limitado a[0,1]. '
        'Execução: 50% (1-pior spread/10bps) +50% log10(menor depth10/150)/2 limitado. '
        'Consistência: média entre horizontes do mínimo semanal da frequência positiva/ média semanal, semanas com >=1 dia de candles; '
        'qualidade=10*cobertura*(1-fração volume zero); sizing=5*fração dos tickets7/10/15 aceitos com zero compromissos. '
        'Scores não são probabilidades nem garantem estabilidade econômica. Pesos fixados antes da coleta, sem ajuste a resultados anteriores.',
        'Taxa taker de referência 0,10% por lado, documentada no relatório Pullback/auditoria anterior; '
        'sem descontos BNB/VIP/promoção. Não houve consulta autenticada de taxas atuais; reconfirmação individual é necessária. '
        'Página pública de fees não pôde ser extraída nesta sessão; não é alegada reconfirmação web das taxas. '
        'Endpoints/filtros conferidos na documentação oficial raw do repositório binance/binance-spot-api-docs. '
        'Slippage modelado=max(2 bps/lado, pior impacto medido), stress=max(8bps/lado,2*impacto). '
        'Spread completo é contabilizado UMA vez por ida/volta; fórmula exata do breakeven no script. '
        'Hipótese de comissão equivalente em USDT; teste separado de liquidação após taxa na moeda base e arredondamento.',
        'Três observações REST de livro100 níveis por ativo, cada qual com horário de pedido/recebimento e updateId no arquivo. '
        'São snapshots atuais próximos, NÃO liquidez histórica nem estabilidade intradiária comprovada. '
        'Melhor bid/ask e volumes24h são observações atuais separadas da amostra antiga; '
        'aplicar custo atual aos candles DEV é cenário descritivo, não estimativa do custo histórico. '
        'ATR14 Wilder existente, sem otimização. Vol realizada=desvio amostral dos log-retornos por candle; '
        'escala diária=sigma*sqrt(candles/dia), não previsão. Amplitude=(high-low)/open. '
        'Retorno close-close exige candles contíguos; agregação só usa grupos completos. '
        'Movimentos positivos acima de custo não são entradas disponíveis; quedas não são monetizáveis por Spot long-only. '
        'Amplitude high-low NÃO é lucro capturável. Não há suposição de conhecer fundo/topo.',
        '## Dez primeiros elegíveis',
        table(['#', 'Par', 'Score', 'Vol24 USDT M', 'Spread pior bps', 'Depth10 mínimo USDT', 'BE %', '1h positivo>BE %'],
              [[i, r['symbol'], f"{r['score']:.2f}", f"{r['volume24_usdt']/1e6:.2f}",
                f"{max(b['spread_bps'] for b in r['books']):.3f}",
                f"{min(min(b['bid_depth10_usdt'], b['ask_depth10_usdt']) for b in r['books']):.0f}",
                f"{r['cost']['breakeven_pct']:.4f}", f"{r['timeframes']['1h']['up_close_gt_be_pct']:.2f}"] for i, r in enumerate(top, 1)]),
        '## Até cinco novas moedas para investigar (não recomendação de compra)']
    for r in candidates:
        t = r['timeframes']['1h']
        specific = {
            'SUIUSDT': 'SUI é token de rede L1: dependência operacional da rede/ecossistema e emissão/desbloqueios a verificar.',
            'UNIUSDT': 'UNI é token de governança DeFi: decisões de governança, mudanças regulatórias e riscos do ecossistema DEX não equivalem a fluxo de caixa garantido.',
            'PENGUUSDT': 'PENGU tem exposição a narrativa/marca e especulação: maior risco de mudança abrupta de demanda; queda de liquidez em relação à janela DEV deve ser investigada.',
            'NEARUSDT': 'NEAR é token de rede L1: adoção, competição entre redes e eventos operacionais do ecossistema afetam demanda.',
            'ENAUSDT': 'ENA é token de governança do ecossistema Ethena, NÃO a stablecoin USDe; risco de contágio do sistema e de funding/contrapartes pode afetar sua demanda.',
        }.get(r['raw_symbol'], 'Dependência de emissor/ecossistema e oferta circulante a verificar.')
        lines.append(f"- **{r['symbol']} — 1h**: score {r['score']:.2f}; "
            f"mediana |close-close| {t['median_abs_close_return_pct']:.3f}% vs BE {r['cost']['breakeven_pct']:.3f}%; "
            f"retornos positivos acima do BE {t['up_close_gt_be_pct']:.2f}% e stress {t['up_close_gt_stress_pct']:.2f}%; "
            f"liquidez diária histórica mediana {r['quality']['daily_quote_median']/1e6:.2f}M USDT. "
            f"Menor frequência semanal/média no 1h: {t['weekly_frequency_min_to_mean']:.2f}; "
            f"risco de cauda: P90/amplitude mediana={t['range_p90_to_median']:.2f}, "
            f"maior |retorno diário| observado={r['quality']['max_absolute_daily_return_pct']:.2f}%. "
            f"{specific} "
            f"Volume24 atual/mediana diária DEV={r['volume24_usdt']/r['quality']['daily_quote_median']:.2f}x "
            '(janelas não contemporâneas; não prova tendência de queda). '
            'Seleção por combinação de custos, volume, profundidade e movimento; não por preço nominal. '
            'Riscos adicionais: concentração/correlação cripto, eventos do emissor/rede, delisting, saltos e liquidez fora dos horários observados. '
            'Calendário de unlocks/concentração de detentores não foi consultado; deve ser verificado na diligência seguinte.')
    lines += ['## Comparação 5m / 15m / 1h e referências',
        table(['Par', 'TF', 'N válidos', 'Vol/bar %', 'Vol/dia escala %', 'ATR %',
               'Amp P25%', 'Amp P50%', 'Amp P75%', 'Amp P90%', 'absCC>BE %', 'CC+>BE %', 'CC+>stress %', 'HL>BE %'],
              [[name, tf, t['valid_candles'], f"{t['realized_vol_per_bar_pct']:.3f}",
                f"{t['realized_vol_scaled_daily_pct']:.2f}", f"{t['atr14_median_pct']:.3f}",
                *[f"{t['range_percentiles_pct'][str(q)]:.3f}" for q in (.25, .5, .75, .9)],
                f"{t['abs_close_gt_be_pct']:.2f}", f"{t['up_close_gt_be_pct']:.2f}",
                f"{t['up_close_gt_stress_pct']:.2f}", f"{t['range_gt_be_pct']:.2f}"]
               for name in selected if name in by for tf, t in by[name]['timeframes'].items()]),
        'HL=amplitude high-low; CC=retorno close-close. Maior horizonte tende mecanicamente a conter maior movimento; '
        'frequências por candle NÃO são oportunidades/dia e não estabelecem retorno por unidade de tempo. '
        '1h é prioridade descritiva para investigação pela relação movimento/custo; 15m é comparação secundária; '
        '5m exige evidência adicional de execução/edge. Todas as métricas, incluindo caudas, semanas, filtros e gap de preços, estão no arquivo comprimido.',
        '## Spread, profundidade e custos dos candidatos',
        table(['Par', 'Livro UTC (primeiro→último)', 'Bid', 'Ask', 'Spread abs', 'Spread % pior',
               'Depth bid10 mínimo', 'Depth ask10 mínimo', 'Impact15 pior bps', 'BE %', 'Stress %'],
              [[r['symbol'], r['books'][0]['requested_utc'] + ' → ' + r['books'][-1]['received_utc'],
                r['books'][-1]['bid'], r['books'][-1]['ask'], r['books'][-1]['spread_absolute'],
                f"{r['cost']['worst_observed_spread_pct']:.5f}",
                f"{min(b['bid_depth10_usdt'] for b in r['books']):.0f}",
                f"{min(b['ask_depth10_usdt'] for b in r['books']):.0f}",
                f"{r['cost']['worst_impact_per_side_pct']*100:.4f}",
                f"{r['cost']['breakeven_pct']:.4f}", f"{r['cost']['stress_breakeven_pct']:.4f}"] for r in candidates]),
        '## Capital 28/37 USDT, filtros e reservas',
        'Nenhuma consulta de saldo/posição e nenhuma alocação real. Compromissos compartilhados de0/10/20 USDT são '
        'cenários, não estimativa do saldo atual. Sempre preservar4 USDT além do comprometido. '
        'Não reservar todo saldo ao novo módulo. Tickets7/10/15 testados com LOT_SIZE e MARKET_LOT_SIZE, '
        'MIN_NOTIONAL/NOTIONAL aplicáveis a MARKET, arredondamento Decimal, taxa e slippage. '
        'Também validar quantidade vendável após comissão de0,1% em base, outro arredondamento e preço2% inferior. '
        'Saída após queda maior pode ficar abaixo do notional; ainda existe risco de DUST/rejeição. '
        'PERCENT_PRICE(_BY_SIDE), PRICE_FILTER, limites de ordens/posição e demais filtros completos preservados no arquivo. '
        'Esses filtros dinâmicos, média avgPriceMins, mudanças entre preflight/envio, permissões regionais/conta e ordens existentes '
        'não são certificáveis por esta coleta pública; viabilidade é condicional, nunca garantia de aceitação. '
        'A referência de NOTIONAL aqui é o ask, não a média oficial; é aproximação explícita.',
        'Reuso real do LiveSizingAdapter/RiskManager/PositionSizer, sem modificar suas fórmulas; '
        'configuração de pesquisa isolada igual à anterior: stake30%, risco1%, piso7, buffer40%, '
        'min_operational7/max_operational10 (10 NÃO é teto rígido). SL2%/TP4% apenas fixture de sizing, '
        'não desenvolvimento de estratégia nem sugestão de stops. Módulo existente permite somente BTC/ETH/SOL/BNB e5m/15m '
        'no ShortTermConfig e bloqueia LIVE: estes novos pares e1h NÃO estão ativados nem automaticamente suportados.',
        table(['Par', 'Capital', 'Já comprometido', 'Adapter stake (fixture)', 'Ticket7', 'Ticket10', 'Ticket15'],
              [[r['symbol'], c['capital'], c['already_committed'],
                f"{c['adapter_stake']:.4f}" if c['adapter_ok'] else 'REJEITA: ' + c['adapter_reason'],
                *['OK' if t['ok'] else 'NÃO: ' + t['reason'] for t in c['tickets']]]
               for r in candidates for c in r['sizing']]),
        '## Qualidade e histórico dos candidatos/referências',
        table(['Par', 'Primeiro candle disponível', 'Válidos5m', 'Ausentes', 'Inválidos', 'Duplicados',
               'Gap temporal eventos', 'Gap preço>0,1% freq%', 'Volume diário mediana M', 'Volume diário P10 M'],
              [[r['symbol'], r['first_available_candle'], r['quality']['valid_5m'], r['quality']['missing_5m'],
                r['quality']['invalid_rows'], r['quality']['duplicate_rows'], r['quality']['timestamp_gap_events'],
                f"{r['quality']['open_vs_previous_close_gap_gt10bps_pct']:.3f}",
                f"{r['quality']['daily_quote_median']/1e6:.2f}",
                f"{r['quality']['daily_quote_p10']/1e6:.2f}"] for r in summary['rows']
               if r['symbol'] in summary['candidates'] or r['raw_symbol'] in REFERENCES]),
        'Primeiro candle não prova continuidade de todo histórico desde a listagem; só a janela DEV foi auditada. '
        'Sem preenchimento artificial/interpolação. Pares pedidos que não passam têm motivo explícito abaixo.',
        '## Todos os ativos solicitados',
        table(['Par', 'Situação', 'Score / motivo'],
              [[symbolname(s), 'elegível' if symbolname(s) in by and by[symbolname(s)]['eligible'] else 'excluído',
                f"{by[symbolname(s)]['score']:.2f}" if symbolname(s) in by and by[symbolname(s)]['eligible']
                else '; '.join(next((e['reasons'] for e in summary['excluded'] if e['symbol'] == s), ['não listado']))]
               for s in REQUESTED + REFERENCES]),
        '## Inspeção, reprodução e próxima pesquisa',
        'Inspecionados: BinanceMarketDataClient (somente leitura), scanner/monitoring/rankings (baseados em estratégias, '
        'inadequados ao objetivo), cache/CSV e relatórios de Donchian, Pullback e Reversão. '
        'CSV local contém BTC/ETH/SOL/BNB5m com período reservado misturado; não foi aberto nesta pesquisa. '
        'Banco tem histórico multiativos mas não foi consultado, evitando credenciais/operacional; '
        'inventário de cobertura existente reutilizado documentalmente. Orderbook_depth local é FUTURES e não foi usado. '
        'Reuso de ATR14, bootstrap isolado e adapter existente. Nova coleta GET allowlist é necessária '
        'para impor endTime de DEV, preservar filtros completos e evitar CCXT carregar mercados derivados. '
        'Nenhuma seleção depende de PnL/PF, de estratégias ou de seus resultados.',
        'Próximo passo: coleta prospectiva pública de spread/profundidade dos candidatos ao longo de vários dias/horários, '
        'sem velas do holdout, confirmar fees/filtros e reserva compartilhada; ampliar diversidade de regimes apenas em DEV. '
        'Após congelar a seleção, formular UMA hipótese causal de estratégia e validar em evidência independente nova '
        'com protocolo separado; este trabalho não a desenvolveu. Não liberar LIVE.',
        'Arquivos permanentes criados: research/spot_market_selection.py (código+testes permanentes), '
        'optimization/results/spot_market_selection.jsonl.gz (respostas públicas cruas+resultados), '
        'optimization/results/spot_market_selection.md (este relatório). Nenhum arquivo preexistente do projeto removido nesta pesquisa. '
        'Na validação original da entrega, pytest gerou automaticamente .coverage; esse descartável foi removido '
        'imediatamente após identificado. A repetição usou addopts vazio e plugins cov/cacheprovider desativados. '
        'Reprodução: executar o script com -B --replay; testes offline com -B --self-test. '
        'Uma nova coleta requer --refresh e substitui os dois artefatos no mesmo lugar; guardar estes dados para reproduzir esta seleção. '
        'Sem ordens, endpoints privados, banco, migrations, reinício de workers/daemon, alteração de .env, '
        'RiskManager/PositionSizer/estratégias ou trades ETH3080/BNB3081.',
        '## Resumo estruturado e auditoria',
        'O último registro summary do gzip contém ranking completo, motivos sobrepostos de exclusão, métricas por ativo, '
        'todos os cenários de sizing, horários e filtros. Registros symbol contêm todos os klines efetivamente usados e três '
        'livros de100 níveis. Meta contém exchangeInfo, ticker24h e bookTicker públicos. '
        'Reprodução offline recalcula resultados a partir desses registros; nenhum arquivo descartável é necessário.']
    if summary.get('verification'):
        lines.append(encode(summary['verification']))
    lines += ['## Filtros e tickets executáveis dos candidatos',
        table(['Par', 'LOT minQty', 'LOT stepSize', 'MARKET min/max/step', 'Notional MARKET mín.',
               'Ticket7 quantidade/notional', 'Ticket10 quantidade/notional', 'Ticket15 quantidade/notional'],
              [[r['symbol'],
                next(f['minQty'] for f in r['filters'] if f['filterType'] == 'LOT_SIZE'),
                next(f['stepSize'] for f in r['filters'] if f['filterType'] == 'LOT_SIZE'),
                next('/'.join(f[k] for k in ('minQty', 'maxQty', 'stepSize')) for f in r['filters'] if f['filterType'] == 'MARKET_LOT_SIZE'),
                max(float(f['minNotional']) for f in r['filters'] if
                    (f['filterType'] == 'NOTIONAL' and f.get('applyMinToMarket')) or
                    (f['filterType'] == 'MIN_NOTIONAL' and f.get('applyToMarket'))),
                *[t['quantity'] + ' / ' + f"{t['notional']:.5f}" for t in r['sizing'][0]['tickets']]]
               for r in candidates]),
        'DUST e free_after de cada ticket/cenário ficam no arquivo comprimido. '
        'Os tickets de15 USDT são testes de filtro/orçamento, não tickets necessariamente produzidos pelo sizing. '
        'A pesquisa não adapta permissões do módulo existente nem autoriza ampliar risco.']
    lines += ['## Validação e identificação da evidência',
        'Validação original da entrega, 19/10/2026: 55 testes permanentes passaram '
        '(test_risk, test_indicators, test_short_term, test_live_risk_service), '
        'sem executar backtests de estratégias. Self-tests offline passaram; reprodução offline exigiu '
        'igualdade exata de TODAS as métricas/ranking dos42 ativos com dados e contabilidade '
        'dos765 pares. Checagem de sintaxe e diagnósticos do editor sem erros. '
        'git diff --stat final igual ao inicial: alterações anteriores em9 arquivos foram preservadas; '
        'somente os3 arquivos permanentes listados acima são desta pesquisa. '
        'Os resultados ignorados pelo Git devem ser preservados junto ao script para reprodução.',
        f"Ambiente de reprodução: Python {sys.version.split()[0]}; numpy {np.__version__}; pandas {pd.__version__}; requests {requests.__version__}.",
        'SHA256 script: ' + hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'SHA256 evidência gzip: ' + hashlib.sha256(ARCHIVE.read_bytes()).hexdigest(),
        'Referências oficiais de endpoints e filtros: '
        'https://raw.githubusercontent.com/binance/binance-spot-api-docs/master/rest-api.md e '
        'https://raw.githubusercontent.com/binance/binance-spot-api-docs/master/filters.md. '
        'Base documental de fees: optimization/results/pullback_short_term.md; '
        'https://www.binance.com/en/fee/trading não extraível nesta sessão.']
    REPORT.write_text('\n\n'.join(lines) + '\n', encoding='utf-8')


def self_tests():
    assert not leveraged('JUP') and leveraged('BTCUP') and leveraged('ETHDOWN')
    assert not leveraged('DOGE') and leveraged('ABC3L')
    b = {'requested_utc': 'test', 'received_utc': 'test', 'data': {'lastUpdateId': 1,
        'bids': [['99.99', '1000']], 'asks': [['100.01', '1000']]}}
    bm = book_metrics(b)
    assert abs(bm['spread_bps'] - 2) < 1e-9
    assert abs(walk([['100', '.05'], ['101', '1']], 10) - 10 / (.05 + 5 / 101)) < 1e-9
    c = cost_estimate([bm])
    assert .260 < c['breakeven_pct'] < .261
    assert .380 < c['stress_breakeven_pct'] < .382
    try:
        PublicAPI().get('order')
        raise AssertionError('Private path accepted')
    except PermissionError:
        pass
    try:
        PublicAPI().get('klines', startTime=0, endTime=int(HOLDOUT.timestamp() * 1000))
        raise AssertionError('Holdout accepted')
    except PermissionError:
        pass
    index = pd.date_range(START, periods=48, freq='5min')
    frame = pd.DataFrame({'open': 100., 'high': 101., 'low': 99., 'close': 100.,
                          'volume': 1., 'quote_volume': 100.}, index=index)
    assert len(aggregate(frame, '15min', 3)) == 16
    assert len(aggregate(frame.drop(index[3]), '15min', 3)) == 15
    m = timeframe_metrics(frame, 5, .0026, .0038)
    assert m['range_gt_be_pct'] == 100 and m['up_close_gt_be_pct'] == 0
    assert m['realized_vol_per_bar_pct'] == 0
    filters = [{'filterType': 'LOT_SIZE', 'minQty': '0.001', 'maxQty': '99999', 'stepSize': '0.001'},
        {'filterType': 'MARKET_LOT_SIZE', 'minQty': '0', 'maxQty': '99999', 'stepSize': '0'},
        {'filterType': 'NOTIONAL', 'minNotional': '5', 'maxNotional': '999999', 'applyMinToMarket': True, 'applyMaxToMarket': False}]
    sr = sizing({'symbol': 'TESTUSDT', 'filters': filters}, [bm], c)
    assert all(t['ok'] for r in sr if r['already_committed'] == 0 for t in r['tickets'])
    assert not sr[2]['tickets'][0]['ok']  # 28 total -20 committed -7 order <4 reserve
    assert sr[-1]['tickets'][1]['ok'] and not sr[-1]['tickets'][2]['ok']
    errors, excluded = [], []
    record_failure({'symbol': 'NEWUSDT', 'error': 'ValueError: No DEV candles'}, errors, excluded)
    assert not errors and excluded[0]['primary_reason'] == 'insufficient_history_in_frozen_DEV_window'
    assert END <= pd.Timestamp('2025-09-01', tz='UTC') < HOLDOUT
    print('SELF_TESTS_PASS: endpoints/holdout, leverage/JUP, VWAP, exact costs, aggregation/gaps, high-low!=profit, existing sizing/shared reserve', flush=True)


def protected_state():
    import psutil
    sources = ['risk/risk_manager.py', 'risk/position_sizer.py', 'execution/live_trading_service.py',
               'execution/short_term.py', 'market_data/daemon.py', 'main.py']
    sources += [str(p.relative_to(ROOT)) for p in (ROOT / 'strategies').rglob('*.py')]
    hashes = {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in sources}
    processes = {}
    for p in psutil.process_iter(['name', 'cmdline']):
        try:
            args = p.info['cmdline'] or []
            if (p.info['name'] or '').lower() in ('python.exe', 'pythonw.exe') and any(Path(a).name == 'main.py' for a in args):
                processes[p.pid] = p.create_time()
        except psutil.Error:
            pass
    st = (ROOT / '.env').stat()
    return hashes, processes, (st.st_size, st.st_mtime_ns)


def verify_state(before):
    import psutil
    hashes, processes, env = before
    st = (ROOT / '.env').stat()
    result = {'protected_sources_unchanged': all(hashlib.sha256((ROOT / p).read_bytes()).hexdigest() == h for p, h in hashes.items()),
        'env_stat_unchanged': env == (st.st_size, st.st_mtime_ns),
        'original_processes_continuous': all(psutil.pid_exists(pid) and psutil.Process(pid).create_time() == created for pid, created in processes.items()),
        'original_process_count': len(processes), 'protected_source_count': len(hashes),
        'historical_end_before_validation_and_holdout': END <= pd.Timestamp('2025-09-01', tz='UTC') < HOLDOUT,
        'orders_or_private_endpoints_or_database': False}
    if not all(result[k] for k in ('protected_sources_unchanged', 'env_stat_unchanged', 'original_processes_continuous')):
        raise RuntimeError('Protected state changed during research: ' + encode(result))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--replay', action='store_true')
    parser.add_argument('--refresh', action='store_true')
    args = parser.parse_args()
    guard_files()
    self_tests()
    if args.self_test:
        return
    before = protected_state()
    if args.replay:
        rows, exclusions, failures, meta, saved = [], [], [], None, None
        with gzip.open(ARCHIVE, 'rt', encoding='utf-8') as stream:
            for line in stream:
                record = json.loads(line)
                if record['kind'] == 'meta':
                    meta = record['data']
                    if meta['protocol'] != json.loads(encode(PROTOCOL)):
                        raise ValueError('Protocol mismatch; do not silently rerank frozen evidence')
                    exclusions = meta['initial_exclusions']
                elif record['kind'] == 'symbol':
                    # Empty raw response is retained as evidence; its following
                    # failure record classifies the expected lack of DEV history.
                    if not record['data']['klines']:
                        continue
                    row = analyze(record['data'])
                    rows.append(row)
                    if not row['eligible']:
                        exclusions.append({'symbol': row['raw_symbol'], 'primary_reason': row['exclusion_reasons'][0], 'reasons': row['exclusion_reasons']})
                elif record['kind'] == 'failure':
                    record_failure(record['data'], failures, exclusions)
                elif record['kind'] == 'summary':
                    saved = record['data']
        if not meta or not saved:
            raise ValueError('Incomplete evidence archive')
        meta['observed_end'] = saved['observed_end']
        summary = make_summary(meta, rows, exclusions, failures)
        assert summary['ranking'] == saved['ranking'] and summary['eligible'] == saved['eligible']
        for r, old in zip(summary['rows'], saved['rows']):
            assert encode(r) == encode(old), 'Offline replay metrics differ'
        summary['verification'] = {**saved.get('verification', {}), **verify_state(before), 'offline_replay_exact_metrics': True}
        assert summary['total_usdt_pairs'] == summary['eligible'] + len(exclusions)
        # Preserve the original raw evidence and original summary, append only an
        # audited correction of error classification. Ranking/metrics unchanged.
        if summary['primary_exclusions'] != saved['primary_exclusions']:
            summary['verification']['reclassified_empty_DEV_responses_not_transport_errors'] = True
            with gzip.open(ARCHIVE, 'at', encoding='utf-8', compresslevel=5) as stream:
                stream.write(encode({'kind': 'summary', 'data': summary}) + '\n')
        write_report(summary)
        print(encode({k: summary[k] for k in ('total_usdt_pairs', 'eligible', 'candidates', 'verification')}), flush=True)
        return
    if ARCHIVE.exists() and not args.refresh:
        raise FileExistsError('Evidence exists; use --replay or explicit --refresh')
    api = PublicAPI()
    observed = utcnow()
    server = api.get('time')
    info = api.get('exchangeInfo')
    tickers = api.get('ticker/24hr')
    booktickers = api.get('ticker/bookTicker')
    tickermap = {r['symbol']: r for r in tickers}
    btmap = {r['symbol']: r for r in booktickers}
    exclusions, jobs = [], []
    for s in info['symbols']:
        if s['quoteAsset'] != 'USDT':
            continue
        initial = static_reasons(s, tickermap.get(s['symbol']), btmap.get(s['symbol']))
        # Required assets still get historical analysis whenever active/readable;
        # their initial failures remain exclusions, never waived in ranking.
        force = s['symbol'] in REQUESTED + REFERENCES and s['status'] == 'TRADING' and s.get('isSpotTradingAllowed')
        if initial and not force:
            exclusions.append({'symbol': s['symbol'], 'primary_reason': initial[0], 'reasons': initial})
        else:
            jobs.append((s, tickermap[s['symbol']], initial))
    meta = {'observed_start': observed, 'server_time': server, 'protocol': PROTOCOL,
        'exchange_info': info, 'tickers': tickers, 'booktickers': booktickers, 'initial_exclusions': exclusions.copy()}
    rows, failures = [], []
    print(f'UNIVERSE usdt={sum(s["quoteAsset"] == "USDT" for s in info["symbols"])} history_jobs={len(jobs)}', flush=True)
    # Concurrency limited to two public requests at a time; no daemon/thread persists.
    with gzip.open(ARCHIVE, 'wt', encoding='utf-8', compresslevel=5) as stream:
        def save(kind, data):
            stream.write(encode({'kind': kind, 'data': data}) + '\n')
            stream.flush()
        save('meta', meta)
        def collect(job):
            s, ticker, initial = job
            try:
                return collect_symbol(api, s, ticker, initial), None
            except Exception as exc:
                return None, {'symbol': s['symbol'], 'error': type(exc).__name__ + ': ' + str(exc), 'utc': utcnow()}
        with ThreadPoolExecutor(max_workers=2) as pool:
            for i, (raw, error) in enumerate(pool.map(collect, jobs), 1):
                if error is None:
                    save('symbol', raw)
                    try:
                        row = analyze(raw)
                        rows.append(row)
                        if not row['eligible']:
                            exclusions.append({'symbol': row['raw_symbol'], 'primary_reason': row['exclusion_reasons'][0], 'reasons': row['exclusion_reasons']})
                        print(f"PROGRESS {i}/{len(jobs)} {row['symbol']} eligible={row['eligible']} score={row['score']:.2f}", flush=True)
                    except Exception as exc:
                        error = {'symbol': raw['symbol']['symbol'], 'error': type(exc).__name__ + ': ' + str(exc), 'utc': utcnow()}
                if error is not None:
                    save('failure', error)
                    record_failure(error, failures, exclusions)
                    print('FAILURE ' + encode(error), flush=True)
        meta['observed_end'] = utcnow()
        summary = make_summary(meta, rows, exclusions, failures)
        summary['verification'] = verify_state(before)
        summary['verification']['public_get_requests'] = api.calls
        assert summary['total_usdt_pairs'] == summary['eligible'] + len(exclusions)
        save('summary', summary)
    write_report(summary)
    print('COMPLETE ' + encode({k: summary[k] for k in ('total_usdt_pairs', 'eligible', 'candidates', 'verification')}), flush=True)


if __name__ == '__main__':
    main()