"""Frozen medium-term DEV research. No production changes or live activation.

--inspect reads bounded DEV candles; --freeze records the protocol before --run.
The only output is optimization/results/medium_term_trend.json (including report).
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import replace
from decimal import Decimal, ROUND_DOWN
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# PyMySQL must resolve getpass before the existing bootstrap removes USERNAME.
import pymysql
from research.pullback_short_term import bootstrap
bootstrap()
import numpy as np
import pandas as pd
import psutil
from backtesting.engine import BacktestConfig, BacktestEngine
from execution.short_term import LiveSizingAdapter
from research.adaptive_regime_study import Sizing, events
from research.donchian_three_year import readonly_engine, operational
from research.external_strategy_replication_strategies import Sma200RegimeGatedStrategy
from research.spot_economic_audit import load_public_metadata
from scripts.maintain_spot_history import START, HOLDOUT, load_dev_series, audit
from strategies.base_strategy import BaseStrategy, SignalType, StrategySignal

ARTIFACT = ROOT / 'optimization/results/medium_term_trend.json'
SYMBOLS = ('BTC/USDT', 'ETH/USDT', 'SOL/USDT', 'BNB/USDT')
TIMEFRAMES = ('4h', '1d')
CAPITALS = (37, 28)
PERIODS = (('Y1', '2023-06-01', '2024-06-01'), ('Y2', '2024-06-01', '2025-06-01'),
           ('Y3', '2025-06-01', '2026-06-01'), ('CONTINUOUS', '2023-06-01', '2026-06-01'))
PROTECTED = ('strategies/sma200_regime_gated.py', 'research/external_strategy_replication_strategies.py',
             'backtesting/engine.py', 'backtesting/metrics.py', 'risk/risk_manager.py', 'risk/position_sizer.py',
             'execution/short_term.py', 'execution/live_risk_service.py', 'execution/live_trading_service.py',
             'market_data/daemon.py', 'scripts/maintain_spot_history.py', 'research/pullback_short_term.py',
             'research/adaptive_regime_study.py', 'research/donchian_three_year.py', 'research/spot_economic_audit.py',
             'tests/test_medium_term_trend.py')


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, default=str)


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(payload):
    # No temporary/dump/backup files in the repository. An interrupted write is
    # deliberately fail-closed: it must not silently recreate the frozen protocol.
    ARTIFACT.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False, default=str), encoding='utf-8')


def install_guard(allow_database=False):
    def guard(event, args):
        if event in ('subprocess.Popen', 'os.system', 'socket.bind'):
            raise PermissionError('Offline research: prohibited operation')
        if event == 'socket.connect':
            address = args[1]
            if not allow_database or not isinstance(address, tuple) or address[:2] != ('127.0.0.1', 3306):
                raise PermissionError('Only local read-only candle connection permitted')
        if event == 'socket.getaddrinfo' and (not allow_database or args[0] != '127.0.0.1'):
            raise PermissionError('External DNS forbidden')
        if event == 'open' and isinstance(args[0], (str, bytes)):
            path = Path(os.fsdecode(args[0])).resolve()
            if path.name.startswith('.env') or ROOT / 'data' in path.parents:
                raise PermissionError('LIVE environment / mixed candle files forbidden')
            mode, flags = args[1:3]
            writing = (isinstance(mode, str) and any(c in mode for c in 'wax+')) or (isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC))
            if writing and path != ARTIFACT:
                raise PermissionError('Write outside research artifact: ' + str(path))
    sys.addaudithook(guard)


def inputs():
    observed, symbols, books, metadata_hash = load_public_metadata()
    result = {}
    for symbol in SYMBOLS:
        key = symbol.replace('/', '')
        b = books[key]
        bid, ask = float(b['bidPrice']), float(b['askPrice'])
        half = (ask - bid) / ((ask + bid) / 2) / 2
        result[symbol] = {'filters': symbols[key]['filters'], 'half_spread': max(.0001, half),
                          'base': .001 + max(.0001, half) + .0002,
                          'stress': .001 + max(.0001, half) + .0008}
    return {'observed': observed, 'metadata_sha256': metadata_hash, 'symbols': result}


def load_frames(url):
    engine = readonly_engine(url)
    frames, quality = {}, {}
    try:
        for symbol in SYMBOLS:
            # Audited loader only; no legacy timeframe trust, no new collection.
            for tf in TIMEFRAMES:
                frame = load_dev_series(engine, symbol, tf, START, HOLDOUT)
                q = audit(frame, tf, START, HOLDOUT)
                quality[symbol + '|' + tf] = q
                valid = len(frame) > 220 and all(q[k] == 0 for k in ('missing', 'duplicates', 'out_of_order', 'off_grid', 'invalid_ohlcv', 'incomplete'))
                if valid:
                    frames[symbol, tf] = frame
    finally:
        engine.dispose()
    return frames, quality


def freeze(url):
    if ARTIFACT.exists():
        raise FileExistsError('Never overwrite a frozen study')
    install_guard(allow_database=True)
    _, quality = load_frames(url)  # Data quality only, no signals or outcomes.
    protocol = {
        'version': 'medium-term-Sma200RegimeGated-v1-20261020',
        'frozen_utc': pd.Timestamp.now(tz='UTC').isoformat(),
        'initial_decision': {
            'existing_adequate': True,
            'selection': 'Registered Sma200RegimeGated v1 is exactly the research class, not a new strategy',
            'previous_long_history': 'Older plain SMA200 2017-2026 at10000USDT exists; gated long-history values appear only in repository memory, original artifact not located. Recent gated reference used2025-2026,1000USDT,60/20/20. Neither proves present small-account configuration.',
            'new_information': 'Frozen original transfer to4h/1d, audited complete2023-2026 DEV,28/37USDT actual small-account sizing, next-open execution, full-cost BH and uninterrupted3year positions/cash.',
            'prior_sources': ['external_strategy_replication_latest.json', 'diagnose_oos_failure_latest.json', 'research/isolated_spot_20261017/REPORT.md', 'research/isolated_spot_20261017/protocol.json', 'optimization/results/donchian_three_year.json', 'optimization/results/spot_economic_audit.md'],
            'other_existing': 'Sma200Trend/VolTarget, ApexNoPyramid, QuattroDonchian, FiveEmaWeeklyFilter, VolNormalizedTrend, ClassicDonchianBreakout, TrendV1/V2. Not tested again: unnecessary additional family search.'},
        'strategy': {'registered': 'Sma200RegimeGated', 'version': 'v1', 'parameters': {'sma_period': 200, 'adx_period': 14, 'adx_threshold': 20., 'slope_lookback': 20},
                     'entry': 'Original class BUY when close>SMA200 AND SMA200>SMA200.shift20 AND ADX14>=20; score1',
                     'exit': 'Original class SELL when not regime_bull; otherwise HOLD',
                     'risk_levels': 'Original stop=signal_close*.01 (99% loss, NOT1% stop),TP=signal_close*100,trailing=.99 retained; engine risk precedence unchanged',
                     'positions': 'Spot long-only, one position, no leverage/short/pyramiding; cash outside bull regime; no optimized params'},
        'matrix': {'symbols': SYMBOLS, 'timeframes': TIMEFRAMES, 'capitals': CAPITALS, 'periods': PERIODS, 'costs': ['base', 'stress'], 'maximum_strategy_runs': 128,
                   'missing_policy': 'Exclude asset/TF with incomplete audited DEV, never collect/interpolate/fallback; quality frozen before signals'},
        'data': {'start': str(START), 'end_exclusive': str(HOLDOUT), 'quality': quality,
                 'source': 'Existing local MySQL candles via load_dev_series, CAST DOUBLE, complete5m aggregates; read-only session; no writes/migrations',
                 'warmup': '220 complete bars at initial series start, prior DEV history retained at Y2/Y3; same initial220bar embargo for strategy and BH. No pre2023 history queried. 1d loses220days inY1, explicitly partial effectiveY1.',
                 'gaps': 'Fail closed if any missing/invalid bar; no crossing gaps, no synthetic prices',
                 'holdout': 'No query or candle file access >=2026-06-01; historical reports only, not LIVE state'},
        'execution': {'timing': 'Call original calculate and original entry/exit on prior closed row, execute next open. Existing open+OHLC close events adapter. No same-bar-close signal fills.',
                      'horizon': 'No new entry in last bar; forced final close programmed in advance, with costs. Capture position immediately before liquidation and separate unrealized value. Annual CONTINUOUS attribution uses actual carried equity/position, no reset/liquidation at annual boundaries.',
                      'yearly': 'Separate reset annual experiments plus CONTINUOUS; NEVER add reset annual returns as continuous portfolio.',
                      'stops': 'Engine conservative_stop_gaps=True; stop before TP. Remote trailing sampled open/close as original engine; DD open/close marks can miss intrabar extrema'},
        'costs': {'fee': .001, 'fee_discount': False, 'half_spread': 'max(1bp,public20261019 halfspread); same1bp assumption as prior audits when greater than snapshot',
                  'slippage_base': .0002, 'slippage_stress': .0008,
                  'accounting': 'Engine proportional fee+spread+slippage debit each notional, no double price charge; quote-equivalent primary. Fees separate in report.',
                  'base_commission_audit': 'Same fills, fee in acquired base .1%, sellable quantity rounded down; extra rounding residual is NOT a fee/loss. Report cash-recovery lower bound = quote-equivalent net - incremental rounding residue marked at exit, and retained dust value separately. This is conservative diagnostic, not a second optimized strategy or exact compounding wallet replay. Any unsellable exit or nonpositive cash-recovery gate prevents candidate.',
                  'limits': 'Current public filters/spread snapshot, not historical book/filter reconstruction. Dynamic notional avgPrice approximated by fill. No authenticated fee, maker assumption or BNB discount.'},
        'sizing': {'reuse': 'Unchanged existing Sizing/LiveSizingAdapter/RiskManager/PositionSizer', 'stake_fraction': .30, 'risk_fraction': .01, 'small_account': True,
                   'reserve_USDT': 4, 'floor_USDT': 7, 'notional_buffer': .40, 'max_operational_setting': 10,
                   'capital_base': 'min(actual cash,initial capital); profit does not enlarge ticket; existing max10 setting is NOT a hard cap; floor may exceed1% risk',
                   'filters': 'Entry LOT_SIZE,MARKET_LOT_SIZE,NOTIONAL using existing validator; exit failures flagged and veto candidacy; do not claim hypothetical accounting fill is executable'},
        'baselines': {'USDT': 'Same initial capital, zero nominal yield/cost/trades/DD, no lending',
                      'buy_hold': 'Buy maximum affordable lot after same warmup at first eligible open, costs and filters, keep residual cash, sell final close at cost. Include matched-ticket BH diagnostic alongside full-capital BH. Same eligible period; actual filters checked.',
                      'previous': 'Older1000/10000USDT and different calendar/sizing not directly comparable; no PnL scaling claimed'},
        'criteria': {'rejected': 'CONTINUOUS net<=0 base or stress, realized expectancy<=0, exit filter failure, cash-recovery stress<=0, DD>15%, or at least2 nonpositive continuous-attribution years (partialY1 included with warning). No trades alone => INCONCLUSIVA.',
                     'candidate_all_required': {'continuous_base_return_pct_min': 5, 'continuous_stress_return_pct_min': 3,
                         'continuous_base_pf_min': 1.20, 'continuous_stress_pf_min': 1.10, 'closed_trades_min': 30,
                         'closed_trades_each_year_min': 5, 'all3years_positive_both_costs': True, 'reset_years_positive_both_costs': True,
                         'max_drawdown_pct': 15, 'return_to_dd_at_least_full_BH': True, 'net_without_best3_positive_stress': True,
                         'top3_share_winning_pnl_max': .50, 'familywise_bootstrap_lower_mean_daily_return_gt': 0,
                         'both_capitals_all_gates': True},
                     'inconclusive': 'Any other mix, insufficient trades/data, uncertainty; no LIVE approval possible'},
        'statistics': {'primary': '37USDT CONTINUOUS stress daily marked returns vsUSDT; 8asset/TF family, Bonferroni one-sided .05/8;28USDT operational replication, not independent hypothesis',
                       'bootstrap': '20000 circular30calendar-day blocks, seed20261020; daily close marks from continuous curve; same frozen method for each path, no fitted block size',
                       'concentration': 'Remove best1/best3 realized trades descriptively, not recomputed account; dependent on realized sizing; do not pool correlated assets/trades/capitals',
                       'limits': 'DEV repeatedly explored, not independent validation;8paths/current surviving assets, prior family searches not fully controlled.3years/low-frequency trades may be insufficient; block bootstrap cannot prove future edge; dailyY1 warmup shortens sample.'},
        'inputs': inputs(), 'source_hashes': {p: sha(ROOT / p) for p in PROTECTED}, 'runner_sha256': sha(Path(__file__)),
        'prior_artifact_hashes': {p: sha(ROOT / p) for p in ('external_strategy_replication_latest.json', 'diagnose_oos_failure_latest.json', 'research/isolated_spot_20261017/REPORT.md', 'optimization/results/spot_economic_audit.md')},
    }
    save({'protocol': protocol, 'protocol_sha256': digest(protocol), 'state': 'FROZEN_BEFORE_BACKTESTS', 'runs': []})
    print('FROZEN', protocol['frozen_utc'], digest(protocol), flush=True)


class TimingAdapter(BaseStrategy):
    """Execution timing only; delegates every trading decision to original v1."""
    @property
    def name(self):
        return 'Sma200RegimeGated'

    def initialize(self):
        pass

    def calculate(self, df):
        return df

    def prepare_dataset(self, df, **kwargs):
        return df

    def score(self, df):
        return 1. if bool(df.iloc[-1].buy) else 0.

    def entry_signal(self, df):
        row = df.iloc[-1]
        original = Sma200RegimeGatedStrategy()
        if row.phase == 0 and row.buy:
            signal = original.entry_signal(pd.DataFrame({'close': [row.signal_close], 'regime_bull': [True]}, index=[row.name]))
            return replace(signal, price=float(row.close), timestamp=row.name.to_pydatetime())
        return StrategySignal(SignalType.HOLD, float(row.close), row.name.to_pydatetime())

    def exit_signal(self, df, entry_price):
        row = df.iloc[-1]
        if row.horizon:
            return StrategySignal(SignalType.SELL, float(row.close), row.name.to_pydatetime(), metadata={'exit_reason': 'scheduled_liquidation'})
        if row.phase == 0 and row.sell:
            return Sma200RegimeGatedStrategy().exit_signal(pd.DataFrame({'close': [row.close], 'regime_bull': [False]}, index=[row.name]), entry_price)
        return StrategySignal(SignalType.HOLD, float(row.close), row.name.to_pydatetime())


def prepare(frame, tf):
    calculated = Sma200RegimeGatedStrategy().calculate(frame)
    out = frame.copy()
    out['signal_close'] = frame.close.shift(1)
    out['buy'] = calculated.regime_bull.shift(1, fill_value=False)
    out['sell'] = ~out.buy
    expanded = events(out, pd.Timedelta(tf.upper() if tf == '1d' else tf))
    expanded.iloc[-2, expanded.columns.get_loc('buy')] = False
    expanded.iloc[-1, expanded.columns.get_loc('horizon')] = True
    return expanded


def drawdown(equity):
    values = np.asarray(equity, dtype=float)
    peak = np.maximum.accumulate(values)
    return float(np.max(1 - values / peak) * 100), float(np.max(peak - values))


def summarize(trades, equity, capital, hours):
    pnl = np.asarray([t['pnl'] for t in trades])
    gains = float(pnl[pnl > 0].sum())
    loss = float(-pnl[pnl < 0].sum())
    net = float(equity[-1] - capital)
    dd, dd_usdt = drawdown(equity)
    top = sorted((t['pnl'] for t in trades if t['pnl'] > 0), reverse=True)
    exposure = sum(t['holding_hours'] for t in trades)
    return {'net_USDT': net, 'return_pct': net / capital * 100, 'capital_final': float(equity[-1]),
            'realized_pnl_USDT': float(pnl.sum()), 'unrealized_pnl_final_USDT': 0., 'open_positions_after_liquidation': 0,
            'trades': len(trades), 'profit_factor': gains / loss if loss else None, 'profit_factor_status': 'finite' if loss else 'no_losses_or_no_trades',
            'expectancy_USDT': float(pnl.mean()) if len(pnl) else None, 'win_rate_pct': float((pnl > 0).mean() * 100) if len(pnl) else None,
            'max_drawdown_pct': dd, 'max_drawdown_USDT': dd_usdt, 'return_to_drawdown': net / capital * 100 / dd if dd else None,
            'exposure_time_pct': exposure / hours * 100, 'mean_holding_hours': exposure / len(trades) if trades else None,
            'trades_per_month': len(trades) / (hours / 24 / 30.4375), 'costs_total_USDT': sum(t['cost'] for t in trades),
            'gross_USDT': sum(t['gross'] for t in trades), 'net_without_best1': net - sum(top[:1]), 'net_without_best3': net - sum(top[:3]),
            'top3_share_winning_net_pnl': sum(top[:3]) / gains if gains else None,
            'incremental_rounding_dust_USDT': sum(t.get('rounding_dust_USDT', 0) for t in trades),
            'cash_recovery_lower_USDT': net - sum(t.get('rounding_dust_USDT', 0) for t in trades)}


def annual_attribution(equity, trades, capital):
    output = []
    for name, start, end in PERIODS[:3]:
        a, b = pd.Timestamp(start, tz='UTC'), pd.Timestamp(end, tz='UTC')
        selected = equity[(equity.index >= a) & (equity.index < b)]
        previous = equity[equity.index < a]
        initial = float(previous.iloc[-1]) if len(previous) else capital
        closed = [t for t in trades if a <= pd.Timestamp(t['exit_time']) < b]
        active = [t for t in trades if pd.Timestamp(t['entry_time']) < b and pd.Timestamp(t['exit_time']) >= b]
        metrics = summarize(closed, np.r_[initial, selected.to_numpy()], initial, (b - a).total_seconds() / 3600)
        metrics['unrealized_change_USDT'] = metrics['net_USDT'] - metrics['realized_pnl_USDT']
        metrics['open_positions_at_boundary'] = len(active)
        metrics['open_positions_after_liquidation'] = None
        metrics['unrealized_pnl_final_USDT'] = None
        metrics['cash_recovery_lower_USDT'] = None
        metrics['mean_holding_hours'] = None
        metrics['exposure_time_pct'] = None
        metrics['note'] = 'Equity attribution, no reset; PF/trades only closures in year; unrealized_change includes cost-basis carried from prior year'
        output.append({'year': name, **metrics})
    return output


def bootstrap_lower(equity, capital):
    daily = equity.resample('1D').last().ffill()
    values = np.r_[capital, daily.to_numpy()]
    returns = values[1:] / values[:-1] - 1
    rng = np.random.default_rng(20261020)
    means = np.empty(20000)
    # Small batches avoid a 20000x1100 allocation competing with LIVE memory.
    for offset in range(0, 20000, 200):
        starts = rng.integers(0, len(returns), size=(200, (len(returns) + 29) // 30))
        indexes = ((starts[..., None] + np.arange(30)) % len(returns)).reshape(200, -1)[:, :len(returns)]
        means[offset:offset + 200] = returns[indexes].mean(axis=1)
    return float(np.quantile(means, .05 / 8))


def buy_hold(segment, tf, capital, cost, filters, matched_notional=None):
    check = LiveSizingAdapter('BASELINE', filters, cost)
    price, final = float(segment.iloc[0].open), float(segment.iloc[-1].close)
    step = Decimal(next(f['stepSize'] for f in filters if f['filterType'] == 'LOT_SIZE'))
    qty = float((Decimal(str(capital / (price * (1 + cost)))) / step).to_integral_value(rounding=ROUND_DOWN) * step)
    if matched_notional is not None:
        qty = float((Decimal(str(min(matched_notional, capital / (1 + cost)) / price)) / step).to_integral_value(rounding=ROUND_DOWN) * step)
    failures = []
    try:
        check.validate_quantity(qty, price)
    except ValueError as exc:
        return {'executable': False, 'reason': str(exc)}
    for p in (final,):
        try:
            check.validate_quantity(qty, p)
        except ValueError as exc:
            failures.append(str(exc))
    cash = capital - qty * price * (1 + cost)
    eq = cash + qty * segment.close.to_numpy()
    eq[-1] -= qty * final * cost
    pnl = qty * (final - price) - qty * (price + final) * cost
    delta = pd.Timedelta(tf.upper() if tf == '1d' else tf)
    hours = (segment.index[-1] + delta - segment.index[0]).total_seconds() / 3600
    trade = {'pnl': pnl, 'gross': qty * (final - price), 'cost': qty * (price + final) * cost, 'holding_hours': hours,
             'entry_time': segment.index[0].isoformat(), 'exit_time': (segment.index[-1] + delta - pd.Timedelta(seconds=1)).isoformat()}
    metrics = summarize([trade], np.r_[capital, eq], capital, hours)
    series = pd.Series(eq, index=segment.index + delta - pd.Timedelta(seconds=1))
    return {'executable': not failures, 'exit_failures': failures, 'quantity': qty, 'uninvested_cash': cash, 'metrics': metrics,
            'annual_attribution': annual_attribution(series, [trade], capital),
            'note': 'Single buy/terminal liquidation with costs; realized only at terminal date, annual equity is mark-to-market'}


def run_one(frame, tf, symbol, capital, scenario, market, period):
    name, start, end = period
    start, end = pd.Timestamp(start, tz='UTC'), pd.Timestamp(end, tz='UTC')
    lo, hi = frame.index.searchsorted(start), frame.index.searchsorted(end)
    expanded = prepare(frame.iloc[:hi], tf)  # Preserve all prior DEV indicator history.
    first = max(lo, 220)
    expanded = expanded.iloc[first * 2:]
    assert expanded.index[0] >= start and expanded.index[-1] < end <= HOLDOUT
    cost, filters = market[scenario], market['filters']
    sizing = Sizing(symbol.replace('/', ''), filters, capital, cost, trailing=True)
    engine = BacktestEngine(TimingAdapter(), BacktestConfig(initial_capital=capital, fee_pct=cost, warmup_bars=0, conservative_stop_gaps=True), sizing)
    diagnostics = {}
    engine._write_execution_diagnostic = lambda counts, reasons, flow: diagnostics.update(counters=counts, reasons=reasons)
    result = engine.run(expanded, symbol, tf)
    check = LiveSizingAdapter(symbol.replace('/', ''), filters, cost)
    step = Decimal(next(f['stepSize'] for f in filters if f['filterType'] == 'LOT_SIZE'))
    failures = []
    trades = result.trades
    for trade in trades:
        trade['holding_hours'] = (trade['exit_time'] - trade['entry_time']).total_seconds() / 3600
        trade['gross'] = trade['quantity'] * (trade['exit_price'] - trade['entry_price'])
        trade['cost'] = trade['entry_fee'] + trade['exit_fee']
        assert abs(trade['gross'] - trade['cost'] - trade['pnl']) < 1e-8
        assert trade['entry_bar'] % 2 == 0 and start <= pd.Timestamp(trade['entry_time']) <= pd.Timestamp(trade['exit_time']) < end
        check.validate_quantity(trade['quantity'], trade['entry_price'])
        acquired = Decimal(str(trade['quantity'])) * Decimal('.999')
        sellable = (acquired / step).to_integral_value(rounding=ROUND_DOWN) * step
        # Quote-equivalent already charges0.1% entry fee: only incremental lot
        # residue is removed for cash-recovery audit, never double-charge fee.
        trade['sellable_quantity_base_fee'] = float(sellable)
        trade['rounding_dust_quantity'] = float(acquired - sellable)
        trade['rounding_dust_USDT'] = float(acquired - sellable) * trade['exit_price']
        for mode, qty in (('quote_fee', trade['quantity']), ('base_fee', sellable)):
            try:
                check.validate_quantity(qty, trade['exit_price'])
            except ValueError as exc:
                failures.append({'time': str(trade['exit_time']), 'commission_mode': mode, 'reason': str(exc)})
        trade['entry_time'], trade['exit_time'] = str(trade['entry_time']), str(trade['exit_time'])
        trade['decision_open'] = str(pd.Timestamp(trade['entry_time']) - pd.Timedelta(tf.upper() if tf == '1d' else tf))
    eq = result.equity_curve
    assert abs(sum(t['pnl'] for t in trades) - (eq.iloc[-1] - capital)) < 1e-7
    hours = (end - expanded.index[0]).total_seconds() / 3600
    m = summarize(trades, np.r_[capital, eq.to_numpy()], capital, hours)
    m.update(entry_rejections=sizing.rejected, rejection_reasons=dict(sizing.reasons), exit_filter_failures=len(failures),
             fees_USDT=m['costs_total_USDT'] * .001 / cost,
             spread_USDT=m['costs_total_USDT'] * market['half_spread'] / cost,
             slippage_USDT=m['costs_total_USDT'] * (cost - .001 - market['half_spread']) / cost)
    terminal = [t for t in trades if t['exit_reason'] == 'scheduled_liquidation']
    m['open_positions_before_liquidation'] = len(terminal)
    m['unrealized_before_liquidation_USDT'] = sum(t['pnl'] + t['exit_fee'] for t in terminal)
    m['realized_before_liquidation_USDT'] = sum(t['pnl'] for t in trades if t not in terminal)
    m['capital_before_liquidation'] = float(eq.iloc[-1]) + sum(t['exit_fee'] for t in terminal)
    m['mean_ticket_USDT'] = float(np.mean([t['entry_price'] * t['quantity'] for t in trades])) if trades else None
    boundaries = [expanded.index[0], *[pd.Timestamp(t['exit_time']) for t in trades]]
    entries = [*[pd.Timestamp(t['entry_time']) for t in trades], end]
    m['longest_cash_days'] = max((b - a).total_seconds() / 86400 for a, b in zip(boundaries, entries))
    # Time-weighted capital exposure, including mark changes while holding.
    nominal = pd.Series(0., index=eq.index)
    for t in trades:
        mask = (nominal.index >= pd.Timestamp(t['entry_time'])) & (nominal.index < pd.Timestamp(t['exit_time']))
        nominal.loc[mask] = t['quantity'] * expanded.loc[mask, 'close']
    weights = np.diff(np.r_[eq.index.as_unit('ns').asi8, end.value])
    m['mean_capital_exposure_pct'] = float(np.average(nominal / eq * 100, weights=weights))
    baseline_segment = frame.iloc[first:hi]
    bh = buy_hold(baseline_segment, tf, capital, cost, filters)
    matched = (buy_hold(baseline_segment, tf, capital, cost, filters,
                        matched_notional=trades[0]['quantity'] * trades[0]['entry_price'])
               if trades else {'executable': False, 'reason': 'No strategy entry ticket to match'})
    annual = annual_attribution(eq, trades, capital) if name == 'CONTINUOUS' else []
    for row in annual:
        # Exposure in annual attribution must include crossing positions, not
        # just closed-in-year durations (the latter can exceed one year's100%).
        a = pd.Timestamp(next(p[1] for p in PERIODS if p[0] == row['year']), tz='UTC')
        b = pd.Timestamp(next(p[2] for p in PERIODS if p[0] == row['year']), tz='UTC')
        active_hours = sum(max(0., (min(pd.Timestamp(t['exit_time']), b) - max(pd.Timestamp(t['entry_time']), a)).total_seconds() / 3600) for t in trades)
        row['exposure_time_pct'] = active_hours / ((b - a).total_seconds() / 3600) * 100
    return {'symbol': symbol, 'timeframe': tf, 'capital': capital, 'scenario': scenario, 'period': name,
            'effective_start': str(expanded.index[0]), 'end_exclusive': str(end), 'cost_per_side': cost,
            'metrics': m, 'trades': trades, 'diagnostics': diagnostics, 'exit_failure_details': failures,
            'continuous_annual_attribution': annual, 'bootstrap_lower_daily_mean': bootstrap_lower(eq, capital) if name == 'CONTINUOUS' else None,
            'daily_equity': {str(k): float(v) for k, v in eq.resample('1D').last().items()},
            'baselines': {'USDT': {'net_USDT': 0., 'return_pct': 0., 'max_drawdown_pct': 0., 'capital_final': capital, 'trades': 0, 'costs_total_USDT': 0., 'exposure_time_pct': 0.}, 'buy_hold': bh, 'matched_first_ticket_buy_hold': matched}}


def classify(rows):
    classifications = []
    for symbol in SYMBOLS:
        for tf in TIMEFRAMES:
            capital_labels = []
            for capital in CAPITALS:
                continuous = [r for r in rows if (r['symbol'], r['timeframe'], r['capital'], r['period']) == (symbol, tf, capital, 'CONTINUOUS')]
                reasons, reject = [], False
                if len(continuous) != 2:
                    capital_labels.append({'capital': capital, 'classification': 'INCONCLUSIVA', 'reasons': ['incomplete_data_or_matrix']})
                    continue
                for row in continuous:
                    m, cost = row['metrics'], row['scenario']
                    annual = row['continuous_annual_attribution']
                    if not m['trades']:
                        reasons.append(cost + ':no_trades')
                        continue
                    if (m['net_USDT'] <= 0 or m['expectancy_USDT'] <= 0 or m['cash_recovery_lower_USDT'] <= 0 or
                        m['exit_filter_failures'] or m['max_drawdown_pct'] > 15 or sum(y['net_USDT'] <= 0 for y in annual) >= 2):
                        reject = True
                        reasons.append(cost + ':negative_economics_or_operational_failure')
                    threshold = 5 if cost == 'base' else 3
                    if m['return_pct'] < threshold or (m['profit_factor'] or 0) < (1.2 if cost == 'base' else 1.1):
                        reasons.append(cost + ':economic_threshold_not_met')
                    if m['trades'] < 30 or any(y['trades'] < 5 for y in annual):
                        reasons.append(cost + ':insufficient_trade_sample')
                    reset = [r for r in rows if (r['symbol'], r['timeframe'], r['capital'], r['scenario']) == (symbol, tf, capital, cost) and r['period'] != 'CONTINUOUS']
                    if len(reset) != 3 or any(r['metrics']['net_USDT'] <= 0 for r in reset) or any(y['net_USDT'] <= 0 for y in annual):
                        reasons.append(cost + ':temporal_inconsistency')
                    if m['net_without_best3'] <= 0 or (m['top3_share_winning_net_pnl'] or 1) > .5:
                        reasons.append(cost + ':few_trends_concentration')
                    if row['bootstrap_lower_daily_mean'] <= 0:
                        reasons.append(cost + ':familywise_daily_lower_not_positive')
                    bh = row['baselines']['buy_hold']
                    if not bh['executable'] or m['return_to_drawdown'] is None or bh['metrics']['return_to_drawdown'] is None or m['return_to_drawdown'] < bh['metrics']['return_to_drawdown']:
                        reasons.append(cost + ':risk_return_not_competitive_BH')
                capital_labels.append({'capital': capital, 'classification': 'REJEITADA' if reject else ('INCONCLUSIVA' if reasons else 'CANDIDATA À VALIDAÇÃO'), 'reasons': reasons})
            labels = [c['classification'] for c in capital_labels]
            label = 'CANDIDATA À VALIDAÇÃO' if all(c == 'CANDIDATA À VALIDAÇÃO' for c in labels) else ('REJEITADA' if all(c == 'REJEITADA' for c in labels) else 'INCONCLUSIVA')
            classifications.append({'symbol': symbol, 'timeframe': tf, 'classification': label, 'by_capital': capital_labels})
    return classifications


def report(payload):
    def fmt(x):
        return '—' if x is None else (f'{x:.6f}' if isinstance(x, float) else str(x))
    lines = ['# Tendência de médio prazo — Sma200RegimeGated v1', '',
             '**Pesquisa DEV retrospectiva. Nenhuma aprovação PAPER/LIVE.**', '',
             '## Diagnóstico e informação nova', payload['protocol']['initial_decision']['previous_long_history'],
             payload['protocol']['initial_decision']['new_information'],
             'Outras implementações existentes: ' + payload['protocol']['initial_decision']['other_existing'],
             'OOS recente anterior (1000USDT,20mar–31mai2026) PF BTC0,804/ETH0,310/SOL0,500/BNB0,732; não comparável monetariamente ao presente sizing.',
             'Histórico antigo plain SMA200 BTC4h (10000USDT):131/32/40 trades DEV/VAL/OOS, PF2,481/3,853/0,803. Não confundir plain com gated.',
             'Resultados antigos gated de agosto mencionados em memória não foram localizados como artefato e NÃO são usados como prova.', '',
             '## Protocolo congelado', 'SHA256: ' + payload['protocol_sha256'],
             'Especificação completa, parâmetros originais, hashes, custos, sizing, baselines, critérios e limitações estão no objeto protocol deste mesmo artefato, registrado antes de qualquer backtest.',
             'Stop original em1% DO PREÇO =99% de distância, não stop de1%; TP100x/trailing99%. A regra é tendência/caixa, sem nova proteção ou otimização.', '',
             '## Cobertura histórica', '|Ativo/TF|Barras|Ausentes|Inválidos|Warmup|Dias efetivos|', '|---|---|---|---|---|---|']
    for key, q in payload['quality'].items():
        lines.append('|' + '|'.join(map(str, [key, q['stored'], q['missing'], q['invalid_ohlcv'], 220, q['effective_dev_days']])) + '|')
    lines += ['', 'BTC incluído somente após auditoria read-only atual. Demais ativos sujeitos ao mesmo gate. Sem coleta, sem holdout, sem agregados legados divergentes.',
              'Y1:01jun2023–31mai2024;Y2:01jun2024–31mai2025;Y3:01jun2025–31mai2026. Em1d,Y1 efetivo só começa após220dias; não equivale a3anos completos negociáveis.', '',
              '## Matriz completa — anual reiniciada e contínua',
              '|Ativo|TF|Capital|Período|Custo|N|Net USDT|Ret%|Final|PF|Exp|Win%|DD%|Exposição tempo%|Horas/posição|Trades/mês|Custos|Ret/DD|Caixa mínimo diagnóstico*|', '|' + '---|' * 19]
    for row in payload['runs']:
        m = row['metrics']
        values = [row['symbol'], row['timeframe'], row['capital'], row['period'], row['scenario'], m['trades'], m['net_USDT'], m['return_pct'], m['capital_final'], m['profit_factor'], m['expectancy_USDT'], m['win_rate_pct'], m['max_drawdown_pct'], m['exposure_time_pct'], m['mean_holding_hours'], m['trades_per_month'], m['costs_total_USDT'], m['return_to_drawdown'], m['cash_recovery_lower_USDT']]
        lines.append('|' + '|'.join(fmt(v) for v in values) + '|')
    lines += ['', '*PnL de recuperação de caixa conservador após resíduo incremental de arredondamento em comissão-base; NÃO saldo livre nem perda econômica do dust. Modelo principal é comissão equivalente emUSDT.', '',
              '## Comparação contínua com comprar/manter e caixa', '|Ativo|TF|Capital|Custo|Net estratégia|BH net|BH ret%|BH DD%|BH custos|BH Ret/DD|USDT net|Exposição capital média%|', '|' + '---|' * 12]
    for row in payload['runs']:
        if row['period'] != 'CONTINUOUS':
            continue
        m, bh = row['metrics'], row['baselines']['buy_hold']
        b = bh.get('metrics', {})
        vals = [row['symbol'], row['timeframe'], row['capital'], row['scenario'], m['net_USDT'], b.get('net_USDT'), b.get('return_pct'), b.get('max_drawdown_pct'), b.get('costs_total_USDT'), b.get('return_to_drawdown'), 0, m['mean_capital_exposure_pct']]
        lines.append('|' + '|'.join(fmt(v) for v in vals) + '|')
    lines += ['', '## Anos da carteira contínua — sem reiniciar posições/capital', '|Ativo|TF|Capital|Custo|Ano|Net patrimônio|Ret%|Realizado trades fechados|Variação não realizada/base carregada|Posições na fronteira|DD%|', '|' + '---|' * 11]
    for row in payload['runs']:
        for year in row['continuous_annual_attribution']:
            vals = [row['symbol'], row['timeframe'], row['capital'], row['scenario'], year['year'], year['net_USDT'], year['return_pct'], year['realized_pnl_USDT'], year['unrealized_change_USDT'], year['open_positions_at_boundary'], year['max_drawdown_pct']]
            lines.append('|' + '|'.join(fmt(v) for v in vals) + '|')
    lines += ['', 'Retornos anuais reiniciados NÃO somados como carteira contínua. Atribuições contínuas emUSDT reconciliam patrimônio final menos inicial; percentuais encadeiam por capital no início de cada ano. PF anual só usa fechamentos, portanto pode divergir do resultado patrimonial anual.', '',
              '## Robustez, operações e posições finais', '|Ativo|TF|Capital|Custo|Bruto|Taxas|Spread|Slippage|Sem top3|Share top3|IC inferior diário|Ticket médio|Maior caixa dias|Falhas saída|Dust diagnóstico|PnL não realizado pré-liquidação|Posição pré-liquidação|', '|' + '---|' * 17]
    for row in payload['runs']:
        if row['period'] != 'CONTINUOUS':
            continue
        m = row['metrics']
        vals = [row['symbol'], row['timeframe'], row['capital'], row['scenario'], m['gross_USDT'], m['fees_USDT'], m['spread_USDT'], m['slippage_USDT'], m['net_without_best3'], m['top3_share_winning_net_pnl'], row['bootstrap_lower_daily_mean'], m['mean_ticket_USDT'], m['longest_cash_days'], m['exit_filter_failures'], m['incremental_rounding_dust_USDT'], m['unrealized_before_liquidation_USDT'], m['open_positions_before_liquidation']]
        lines.append('|' + '|'.join(fmt(v) for v in vals) + '|')
    lines += ['', 'Após liquidação programada todos os testes têm zero posição e zero valorização não realizada no modelo principal. Posições e valorização antes dela estão separadas; dust é diagnóstico adicional, não líquido realizado garantido. Falha de filtro invalida executabilidade apesar do fechamento contábil hipotético.', '', '## Classificação final']
    for row in payload['classifications']:
        lines.append(f"- {row['symbol']} {row['timeframe']}: **{row['classification']}**")
        for cap in row['by_capital']:
            lines.append(f"  - {cap['capital']} USDT: {cap['classification']}; {'; '.join(cap['reasons'])}")
    lines += ['', '## Limitações e encerramento',
              'DEV já explorado não é validação independente. Universo atual sofre sobrevivência; ativos/capitais/timeframes correlacionados. Bootstrap em blocos30dias20mil réplicas com Bonferroni8 controla apenas esta família, não todas as pesquisas anteriores. Poucos trades e tendências excepcionais não provam vantagem.',
              'Filtros/spread atuais não reconstruem2023–2026; taxa0,1% sem desconto é hipótese conservadora de auditorias, não consulta privada. Sem book histórico, latência/fills parciais/avgPrice não certificados. DD open/close pode subestimar intrabar. Comissão-base é diagnóstico conservador, não replay exato de carteira com dust acumulado. Não há promessa de saída real.',
              'Sizing original com piso operacional pode elevar risco efetivo acima1%; capital total28/37não significa ticket28/37. BH integral tem exposição maior; BH com ticket inicial igual é diagnóstico disponível em cada run.',
              'Arquivos criados: research/medium_term_trend.py;tests/test_medium_term_trend.py;optimization/results/medium_term_trend.json. Nenhuma fonte original, banco, .env, LIVE, trades3080/3081, daemon ou SafetyLedger foi alterado pela pesquisa.']
    candidates = [r for r in payload['classifications'] if r['classification'] == 'CANDIDATA À VALIDAÇÃO']
    lines.append('Próxima ação: somente protocolo independente separado, sem promoção LIVE.' if candidates else 'Nenhuma combinação alcançou os critérios congelados. Encerrar esta pesquisa; não iniciar outra estratégia, timeframe, variante ou otimização automaticamente.')
    return '\n'.join(lines)


def run(url):
    payload = json.loads(ARTIFACT.read_text(encoding='utf-8'))
    p = payload['protocol']
    assert digest(p) == payload['protocol_sha256'] and sha(Path(__file__)) == p['runner_sha256']
    assert all(sha(ROOT / name) == value for name, value in p['source_hashes'].items())
    before = operational()
    env_stat = (ROOT / '.env').stat()
    proc = psutil.Process()
    if sys.platform == 'win32':
        proc.nice(psutil.IDLE_PRIORITY_CLASS)
        proc.cpu_affinity([proc.cpu_affinity()[-1]])
    install_guard(allow_database=True)
    frames, quality = load_frames(url)
    assert quality == p['data']['quality'], 'Data changed after freeze'
    install_guard()  # Database disposed; no more socket access.
    payload['quality'], payload['state'] = quality, 'RUNNING'
    done = {(r['symbol'], r['timeframe'], r['capital'], r['scenario'], r['period']) for r in payload['runs']}
    for (symbol, tf), frame in frames.items():
        original = Sma200RegimeGatedStrategy()
        prefix = original.calculate(frame.iloc[:500])
        pd.testing.assert_frame_equal(original.calculate(frame).iloc[:500], prefix)
        future = frame.copy()
        future.iloc[500:, future.columns.get_indexer(['open', 'high', 'low', 'close'])] *= 2
        pd.testing.assert_frame_equal(original.calculate(future).iloc[:500], prefix)
        for capital in CAPITALS:
            for scenario in ('base', 'stress'):
                for period in PERIODS:
                    key = symbol, tf, capital, scenario, period[0]
                    if key in done:
                        continue
                    assert operational() == before, 'Operational process changed; stop research only'
                    assert proc.memory_info().rss < 1300 * 1024**2
                    row = run_one(frame, tf, symbol, capital, scenario, p['inputs']['symbols'][symbol], period)
                    payload['runs'].append(row)
                    save(payload)
                    print(len(payload['runs']), key, 'N', row['metrics']['trades'], 'net', round(row['metrics']['net_USDT'], 6), flush=True)
    payload['classifications'] = classify(payload['runs'])
    for r in payload['runs']:
        if r['period'] == 'CONTINUOUS':
            assert abs(sum(y['net_USDT'] for y in r['continuous_annual_attribution']) - r['metrics']['net_USDT']) < 1e-7
    assert all(sha(ROOT / name) == value for name, value in p['source_hashes'].items())
    assert operational() == before
    after = (ROOT / '.env').stat()
    assert (after.st_size, after.st_mtime_ns) == (env_stat.st_size, env_stat.st_mtime_ns)
    payload['verification'] = {'original_sources_unchanged': True, 'env_stat_unchanged': True, 'operational_pids_unchanged': before,
                               'holdout_queries': 0, 'database_writes': 0, 'network_after_load': 0, 'causal_prefix_and_future_perturbation': True,
                               'accounting_and_continuous_annual_reconciliation': True, 'completed_runs': len(payload['runs'])}
    payload['state'] = 'COMPLETED'
    payload['results_sha256'] = digest(payload['runs'])
    payload['report_markdown'] = report(payload)
    save(payload)
    print('COMPLETED', Counter(r['classification'] for r in payload['classifications']), flush=True)


def verify():
    payload = json.loads(ARTIFACT.read_text(encoding='utf-8'))
    assert digest(payload['protocol']) == payload['protocol_sha256']
    assert digest(payload['runs']) == payload['results_sha256']
    assert sha(Path(__file__)) == payload['protocol']['runner_sha256']
    assert classify(payload['runs']) == payload['classifications']
    assert report(payload) == payload['report_markdown']
    print('VERIFY PASS', len(payload['runs']), payload['protocol_sha256'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--freeze', action='store_true')
    parser.add_argument('--run', action='store_true')
    parser.add_argument('--verify', action='store_true')
    parser.add_argument('--db-url', default='mysql+pymysql://root@127.0.0.1:3306/crypto_bot')
    args = parser.parse_args()
    if sum((args.freeze, args.run, args.verify)) != 1:
        parser.error('Choose exactly --freeze, --run or --verify')
    freeze(args.db_url) if args.freeze else (run(args.db_url) if args.run else verify())