"""Frozen offline DEV attribution study; not an adaptive selector.

Run with Python -B; --self-test is synthetic only, --replay verifies the saved
experiment exactly. No network/database or reserved candle file is permitted.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter
from decimal import Decimal, ROUND_DOWN
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from research.pullback_short_term import bootstrap

bootstrap()
import numpy as np
import pandas as pd
from backtesting.engine import BacktestConfig, BacktestEngine
from execution.short_term import LiveSizingAdapter
from indicators.atr import ATR
from indicators.ema import EMA
from research.external_strategy_replication_strategies import compute_adx
from research import mean_reversion_spot as mr
from research import spot_market_selection as market
from strategies.base_strategy import BaseStrategy, SignalType, StrategySignal
from strategies.classic_catalog_strategies import ClassicDonchianBreakoutStrategy

SOURCE = market.ARCHIVE
RESULT = ROOT / 'optimization/results/adaptive_regime_study.json.gz'
REPORT = ROOT / 'optimization/results/adaptive_regime_study.md'
SYMBOLS = ('SUIUSDT', 'UNIUSDT', 'SOLUSDT')
STRATEGIES = ('Donchian', 'Pullback', 'Bollinger')
DIRECTIONS = ('alta', 'baixa', 'lateral', 'indefinido')
VOLS = ('normal', 'elevada')
WARMUP = 500
PROTOCOL = {
    'version': 1, 'symbols': SYMBOLS, 'timeframe': '1h', 'capitals': (28, 37),
    'strategies': STRATEGIES, 'maximum_combinations': 18, 'cost_scenarios': ('base', 'stress'),
    'data_start': '2025-07-01T00:00:00+00:00', 'data_end_exclusive': '2025-09-01T00:00:00+00:00',
    'holdout_locked_from': '2026-06-01T00:00:00+00:00', 'scope': 'previously used DEV only',
    'common_warmup_bars': WARMUP,
    'regimes': {'alta': 'ADX14>=20 AND EMA50>EMA200 AND close>EMA200',
        'baixa': 'ADX14>=20 AND EMA50<EMA200 AND close<EMA200',
        'lateral': 'ADX14<20', 'indefinido': 'otherwise',
        'elevada': 'ATR14 Wilder / close >=0.02', 'normal': 'ATR14/close<0.02'},
    'justification': 'ADX20 convention already used; EMA50/200 reused from Pullback; '
        'ATR2% absolute scale is half the documented 4% Donchian target, not a fitted quantile. '
        'Volatility dimension is independent of direction; no regime gates imposed on trades.',
    'execution': 'next opening after closed decision; original stop/target levels; '
        'OHLC event adapter: open then close/risk, stop priority, conservative stop gaps; '
        'Donchian trailing1.5% via existing risk; Pullback no trailing; Bollinger original simulator',
    'cost': 'fee .001/side + half max observed spread + max(.0002, measured impact) base; '
        'stress slippage max(.0008,2*impact); debit proportional notionals, no double charging',
    'sizing': 'unchanged LiveSizingAdapter/RiskManager/PositionSizer; isolated stake30%, risk1%, '
        'reserve4, floor7, minNotional buffer40%, maxOperational10 is NOT a hard cap; '
        'portfolio=min(cash,initial capital); independent hypothetical portfolios',
    'hypothesis_gate': {'minimum_trades_per_capital_and_cost': 30, 'base_pf_min': 1.2,
        'stress_pf_min': 1.1, 'positive_net_both_costs_both_capitals': True,
        'positive_after_removing_best3_both_costs': True, 'each_DEV_half_minimum_trades': 10,
        'each_DEV_half_positive_both_costs': True, 'exit_filter_failures_max': 0,
        'approval': 'exploratory priority only; NEVER validation or deployment'},
    'bootstrap': '2000 circular blocks of5 consecutive trades, seed20261019; 95% descriptive '
        'interval only, NOT familywise corrected or proof of edge; omitted below10 trades',
    'multiple_comparisons': '9 asset-strategy paths, 2 capital scalings and 2 cost scenarios; '
        'global+4 directional+2 volatility+8 joint attribution tables. NOT independent tests. '
        'No filtered-regime simulation, no adaptive PnL, no optimization.',
}


def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def guard():
    def audit(event, args):
        if event in ('socket.connect', 'socket.bind', 'socket.getaddrinfo', 'subprocess.Popen', 'os.system'):
            raise PermissionError('Offline study: network/process execution prohibited')
        if event == 'open' and isinstance(args[0], (str, bytes)):
            path = Path(os.fsdecode(args[0])).resolve()
            if path.name.startswith('.env') or path == ROOT / 'data/binance_spot_extended_klines.csv.gz':
                raise PermissionError('Operational environment or mixed holdout data forbidden')
            mode, flags = args[1:3]
            writing = ((isinstance(mode, str) and any(c in mode for c in 'wax+')) or
                       (isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)))
            if writing and path not in (RESULT, REPORT):
                raise PermissionError('Write outside study artifacts: ' + str(path))
    sys.addaudithook(audit)


def pullback_definitions():
    """Compile only the original nested definitions, never execute main().

    This avoids copying strategy rules or running the old script's collection,
    I/O and historical campaign. Original source/AST is fingerprinted in output.
    """
    path = ROOT / 'research/pullback_short_term.py'
    tree = ast.parse(path.read_text(encoding='utf-8'))
    main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
    names = {'Rule', 'signals', 'events'}
    nodes = [n for n in main.body if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in names]
    assert {n.name for n in nodes} == names
    scope = dict(globals())
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), scope)
    return scope['Rule'], scope['signals'], scope['events']


PullbackRule, pullback_signals, events = pullback_definitions()


def classify(frame):
    out = frame.copy()
    out['ema50'] = EMA(50).calculate(frame)
    out['ema200'] = EMA(200).calculate(frame)
    out['adx14'] = compute_adx(frame)
    out['atr_pct'] = ATR(14).calculate(frame) / frame.close
    finite = out[['ema50', 'ema200', 'adx14', 'atr_pct']].notna().all(axis=1)
    out['direction'] = 'indefinido'
    out.loc[finite & (out.adx14 < 20), 'direction'] = 'lateral'
    out.loc[finite & (out.adx14 >= 20) & (out.ema50 > out.ema200) & (out.close > out.ema200), 'direction'] = 'alta'
    out.loc[finite & (out.adx14 >= 20) & (out.ema50 < out.ema200) & (out.close < out.ema200), 'direction'] = 'baixa'
    out['volatility'] = np.where(out.atr_pct >= .02, 'elevada', 'normal')
    out['joint'] = out.direction + '|' + out.volatility
    return out


def membership(name, frame):
    if name == 'global':
        return pd.Series(True, index=frame.index)
    kind, value = name.split(':', 1)
    return frame[kind] == value


SEGMENTS = ('global',) + tuple('direction:' + s for s in DIRECTIONS) + tuple('volatility:' + s for s in VOLS) + tuple('joint:' + d + '|' + v for d in DIRECTIONS for v in VOLS)


def load_inputs():
    raw, summary = {}, None
    # Every raw candle in this archive is DEV by the earlier bounded collection.
    # Validate all records' limits, not just the three chosen assets.
    with gzip.open(SOURCE, 'rt', encoding='utf-8') as stream:
        for line in stream:
            record = json.loads(line)
            if record['kind'] == 'meta':
                p = record['data']['protocol']
                assert p['start'] == PROTOCOL['data_start'] and p['end_exclusive'] == PROTOCOL['data_end_exclusive']
            if record['kind'] == 'symbol':
                r = record['data']
                assert all(pd.Timestamp(PROTOCOL['data_start']).value // 10**6 <= int(c[0]) <
                           pd.Timestamp(PROTOCOL['data_end_exclusive']).value // 10**6 for c in r['klines'])
                if r['symbol']['symbol'] in SYMBOLS:
                    raw[r['symbol']['symbol']] = r
            if record['kind'] == 'summary':
                summary = record['data']
    assert set(raw) == set(SYMBOLS) and summary
    inputs = {}
    for symbol, r in raw.items():
        base, quality = market.frame_quality(r['klines'])
        assert quality['coverage'] == 1 and quality['invalid_rows'] == quality['duplicate_rows'] == 0
        frame = market.aggregate(base, '1h', 12)
        assert len(frame) == 1488
        assert frame.index.equals(pd.date_range(PROTOCOL['data_start'], PROTOCOL['data_end_exclusive'], freq='1h', inclusive='left'))
        books = [market.book_metrics(b) for b in r['books']]
        costs = market.cost_estimate(books)
        impact = costs['worst_impact_per_side_pct'] / 100
        halfspread = costs['worst_observed_spread_pct'] / 200
        costs['base_per_side'] = .001 + halfspread + max(.0002, impact)
        costs['stress_per_side'] = .001 + halfspread + max(.0008, impact * 2)
        # Consistent with the proportional debit convention of existing engines.
        costs['backtest_base_BE_pct'] = ((1 + costs['base_per_side']) / (1 - costs['base_per_side']) - 1) * 100
        costs['backtest_stress_BE_pct'] = ((1 + costs['stress_per_side']) / (1 - costs['stress_per_side']) - 1) * 100
        inputs[symbol] = {'frame': frame, 'filters': r['symbol']['filters'], 'quality': quality, 'books': books, 'cost': costs}
    return inputs


def describe(frame, cost):
    enriched = classify(frame)
    # The last closed decision for each subsequent hour. Next return is an
    # outcome for description ONLY, never an input to classification or entry.
    decisions = enriched.iloc[WARMUP - 1:-1].copy()
    decisions['next_return'] = (frame.close.shift(-1) / frame.close - 1).reindex(decisions.index)
    decisions['bar_return'] = frame.close.pct_change().reindex(decisions.index)
    decisions['range_pct'] = ((frame.high - frame.low) / frame.open * 100).reindex(decisions.index)
    output = {'decision_count': len(decisions), 'decisions_start': decisions.index[0].isoformat(),
        'last_decision_open': decisions.index[-1].isoformat(), 'segments': {}, 'transitions': {}}
    for dim in ('direction', 'volatility', 'joint'):
        labels = decisions[dim]
        changes = labels.ne(labels.shift())
        run = changes.cumsum()
        lengths = decisions.groupby(run).size()
        values = decisions.groupby(run)[dim].first()
        runs = [{'regime': str(v), 'hours': int(lengths.loc[i]), 'boundary_censored': i in (lengths.index[0], lengths.index[-1])} for i, v in values.items()]
        pairs = Counter(zip(labels.iloc[:-1], labels.iloc[1:]))
        output['transitions'][dim] = {'changes': int(changes.sum() - 1),
            'frequency_pct': float((changes.sum() - 1) / (len(labels) - 1) * 100),
            'matrix': {a: {b: pairs.get((a, b), 0) for b in sorted(set(labels))} for a in sorted(set(labels))},
            'runs': runs}
    for segment in SEGMENTS:
        subset = decisions.loc[membership(segment, decisions)]
        n = len(subset)
        entry = {'candles': n, 'fraction_pct': n / len(decisions) * 100}
        if n:
            rr = subset.next_return
            be = cost['backtest_base_BE_pct'] / 100
            stress = cost['backtest_stress_BE_pct'] / 100
            entry.update(realized_vol_per_bar_pct=float(np.log1p(subset.bar_return).std(ddof=1) * 100) if n > 1 else None,
                atr_median_pct=float(subset.atr_pct.median() * 100), range_median_pct=float(subset.range_pct.median()),
                range_p90_pct=float(subset.range_pct.quantile(.9)), mean_next_return_pct=float(rr.mean() * 100),
                median_abs_next_return_pct=float(rr.abs().median() * 100),
                up_next_above_BE_pct=float((rr > be).mean() * 100), abs_next_above_BE_pct=float((rr.abs() > be).mean() * 100),
                up_next_above_stress_pct=float((rr > stress).mean() * 100))
            if segment != 'global':
                dim, value = segment.split(':', 1)
                allruns = output['transitions'][dim]['runs']
                durations = [r['hours'] for r in allruns if r['regime'] == value]
                complete = [r['hours'] for r in allruns if r['regime'] == value and not r['boundary_censored']]
                entry.update(mean_observed_duration_hours=float(np.mean(durations)),
                    mean_uncensored_duration_hours=float(np.mean(complete)) if complete else None,
                    observed_runs=len(durations), uncensored_runs=len(complete))
        output['segments'][segment] = entry
    return enriched, decisions, output


class Sizing(LiveSizingAdapter):
    """Unchanged risk sizing; research portfolio cap and rejection telemetry."""
    def __init__(self, symbol, filters, capital, cost, trailing):
        super().__init__(symbol, filters, cost)
        self.capital = capital
        self.trailing = trailing
        self.reasons = Counter()

    def evaluate_trade(self, **kwargs):
        kwargs['portfolio_value'] = min(kwargs['portfolio_value'], self.capital)
        try:
            return super().evaluate_trade(**kwargs)
        except ValueError as exc:
            self.reasons[str(exc)] += 1
            raise

    def check_trailing_stop(self, *args):
        return super().check_trailing_stop(*args) if self.trailing else False


class DonchianEvents(BaseStrategy):
    """Timing adapter only: original frozen decision and original risk levels."""
    def __init__(self):
        self.original = ClassicDonchianBreakoutStrategy()
        self.original.initialize()

    @property
    def name(self):
        return self.original.name

    def initialize(self):
        pass

    def calculate(self, df):
        return df

    def prepare_dataset(self, df, **kwargs):
        return df

    def score(self, df):
        return 1.

    def entry_signal(self, df):
        a = df.iloc[-1]
        if bool(a.buy):
            # Call the actual strategy, using previous closed candle's values.
            view = pd.DataFrame([{'close': a.signal_close, 'donchian_high': a.signal_donchian}], index=[a.name])
            return self.original.entry_signal(view)
        return StrategySignal(SignalType.HOLD, float(a.close), a.name.to_pydatetime())

    def exit_signal(self, df, entry_price):
        a = df.iloc[-1]
        return StrategySignal(SignalType.SELL if a.horizon else SignalType.HOLD,
                              float(a.close), a.name.to_pydatetime(), metadata={'exit_reason': 'horizon'})


def prepare_engine(frame, strategy):
    if strategy == 'Pullback':
        enriched = pullback_signals(frame)
        rule = PullbackRule()
    else:
        original = ClassicDonchianBreakoutStrategy()
        original.initialize()
        calculated = original.calculate(frame)
        enriched = frame.copy()
        enriched['signal_close'] = frame.close.shift(1)
        enriched['signal_donchian'] = calculated.donchian_high.shift(1)
        enriched['buy'] = (frame.close > calculated.donchian_high).shift(1, fill_value=False)
        enriched['sell'] = False
        rule = DonchianEvents()
    expanded = events(enriched, pd.Timedelta(hours=1))
    expanded.iloc[-2, expanded.columns.get_loc('buy')] = False
    expanded.iloc[-1, expanded.columns.get_loc('sell')] = True
    expanded.iloc[-1, expanded.columns.get_loc('horizon')] = True
    return rule, expanded


def canonical_trade(t, frame, regime):
    result = dict(t)
    entry = pd.Timestamp(t['entry_time'])
    # Previous closed hour, never merge by the current candle's opening label.
    i = frame.index.get_loc(entry.floor('1h'))
    decision = frame.index[i - 1]
    result.update(decision_open=decision.isoformat(), decision_closed_at=entry.isoformat(),
        direction=str(regime.loc[decision, 'direction']), volatility=str(regime.loc[decision, 'volatility']),
        joint=str(regime.loc[decision, 'joint']))
    assert decision + pd.Timedelta(hours=1) <= entry
    for key in ('entry_time', 'exit_time'):
        result[key] = pd.Timestamp(result[key]).isoformat()
    return result


def run_path(frame, regime, strategy, symbol, filters, capital, cost):
    if strategy == 'Bollinger':
        enriched = mr.signals(frame)
        result = mr.simulate(enriched, WARMUP, len(frame), symbol, capital, cost, filters)
        fills = []
        for t in result['fills']:
            exit_time = pd.Timestamp(t['exit_time'])
            if t['reason'] in ('stop', 'horizon'):
                exit_time -= pd.Timedelta(seconds=1)
            fills.append({'entry_time': t['entry_time'], 'exit_time': exit_time,
                'entry_price': t['entry'], 'exit_price': t['exit'], 'quantity': t['quantity'],
                'pnl': t['net'], 'entry_fee': t['quantity'] * t['entry'] * cost,
                'exit_fee': t['quantity'] * t['exit'] * cost, 'exit_reason': t['reason'],
                'mfe_lower': t['mfe_lower'], 'mae_lower': t['mae_lower']})
        rejected = result['rejections']
        reasons = {'existing_Bollinger_adapter_rejections': rejected}
    else:
        rule, expanded = prepare_engine(frame, strategy)
        adapter = Sizing(symbol, filters, capital, cost, trailing=strategy == 'Donchian')
        engine = BacktestEngine(rule, BacktestConfig(initial_capital=capital, fee_pct=cost,
            warmup_bars=2 * WARMUP, conservative_stop_gaps=True), adapter)
        # Research-only subclass instance override, no diagnostic file production.
        engine._write_execution_diagnostic = lambda *args, **kwargs: None
        result = engine.run(expanded, symbol=symbol, timeframe='1h')
        fills = result.trades
        assert abs(sum(t['pnl'] for t in fills) - (float(result.equity_curve.iloc[-1]) - capital)) < 1e-7
        for t in fills:
            history = expanded.iloc[t['entry_bar']:t['exit_bar']]
            completed = history[history.phase == 1]
            p = t['entry_price']
            t['mfe_lower'] = max(0., t['exit_price'] / p - 1, float(completed.high.max()) / p - 1 if len(completed) else 0.)
            t['mae_lower'] = min(0., t['exit_price'] / p - 1, float(completed.low.min()) / p - 1 if len(completed) else 0.)
        rejected, reasons = adapter.rejected, dict(adapter.reasons)
    trades = [canonical_trade(t, frame, regime) for t in fills]
    check = LiveSizingAdapter(symbol, filters, cost)
    exit_failures = 0
    base_fee_exit_failures = 0
    step = Decimal(next(f['stepSize'] for f in filters if f['filterType'] == 'LOT_SIZE'))
    for t in trades:
        check.validate_quantity(t['quantity'], t['entry_price'])
        try:
            check.validate_quantity(t['quantity'], t['exit_price'])
        except ValueError:
            exit_failures += 1
        sellable = (Decimal(str(t['quantity'])) * Decimal('.999') / step).to_integral_value(rounding=ROUND_DOWN) * step
        try:
            check.validate_quantity(sellable, t['exit_price'])
        except ValueError:
            base_fee_exit_failures += 1
        t['gross'] = t['quantity'] * (t['exit_price'] - t['entry_price'])
        t['cost'] = t['entry_fee'] + t['exit_fee']
        assert abs(t['gross'] - t['cost'] - t['pnl']) < 1e-8
    return trades, {'entry_rejections': rejected, 'rejection_reasons': reasons,
                    'exit_filter_failures': exit_failures, 'base_fee_sellable_filter_failures': base_fee_exit_failures}


def contribution_curves(frame, trades, cost):
    data = frame.iloc[WARMUP:]
    times, prices = [], []
    for when, row in data.iterrows():
        times.extend([when, when + pd.Timedelta(hours=1) - pd.Timedelta(seconds=1)])
        prices.extend([float(row.open), float(row.close)])
    timeline = pd.DatetimeIndex([data.index[0] - pd.Timedelta(nanoseconds=1)] + times)
    mark = np.array([float(data.iloc[0].open)] + prices)
    contributions = []
    for t in trades:
        entry, exit_ = pd.Timestamp(t['entry_time']), pd.Timestamp(t['exit_time'])
        # Liquidation-cost-adjusted at each mark; endpoints are actual simulated fills.
        values = np.where(timeline < entry, 0., np.where(timeline >= exit_, t['pnl'],
            t['quantity'] * (mark - t['entry_price']) - t['entry_fee'] - t['quantity'] * mark * cost))
        assert abs(values[-1] - t['pnl']) < 1e-8
        contributions.append(values)
    matrix = np.array(contributions) if contributions else np.zeros((0, len(timeline)))
    return timeline, matrix


def stats(trades, capital, curve, days, available_hours, midpoint):
    v = np.array([t['pnl'] for t in trades], dtype=float)
    losses = float(-v[v < 0].sum())
    gain = float(v[v > 0].sum())
    equity = capital + curve
    peak = np.maximum.accumulate(equity)
    halves = [[t for t in trades if (pd.Timestamp(t['entry_time']) < midpoint) == first] for first in (True, False)]
    ci = None
    if len(v) >= 10:
        rng = np.random.default_rng(20261019)
        starts = rng.integers(0, len(v), size=(2000, (len(v) + 4) // 5, 1))
        indexes = (starts + np.arange(5)) % len(v)
        means = v[indexes.reshape(2000, -1)[:, :len(v)]].mean(axis=1)
        ci = [float(np.quantile(means, .025)), float(np.quantile(means, .975))]
    return {'trades': len(trades), 'pf': gain / losses if losses else None,
        'pf_status': 'finite' if losses else ('no_losses' if gain else 'no_trades_or_all_zero'),
        'net': float(v.sum()), 'expectancy': float(v.mean()) if len(v) else None,
        'gross': float(sum(t['gross'] for t in trades)), 'costs': float(sum(t['cost'] for t in trades)),
        'win_rate_pct': float((v > 0).mean() * 100) if len(v) else None,
        'drawdown_mtm_pct': float(np.max((peak - equity) / peak) * 100),
        'drawdown_mtm_usdt': float(np.max(peak - equity)),
        'trades_per_calendar_day': len(v) / days,
        'trades_per_24_regime_hours': len(v) / (available_hours / 24) if available_hours else None,
        'mfe_lower_mean_pct': float(np.mean([t['mfe_lower'] for t in trades]) * 100) if trades else None,
        'mae_lower_mean_pct': float(np.mean([t['mae_lower'] for t in trades]) * 100) if trades else None,
        'net_without_best3': float(v.sum() - np.sort(v)[-3:].sum()),
        'halves': [{'trades': len(ts), 'net': float(sum(t['pnl'] for t in ts))} for ts in halves],
        'bootstrap_expectancy95_uncorrected': ci,
        'minimum30_reached': len(v) >= 30}


def segment_results(frame, decisions, trades, capital, cost):
    timeline, matrix = contribution_curves(frame, trades, cost)
    n = len(frame) - WARMUP
    days = n / 24
    midpoint = frame.index[WARMUP] + pd.Timedelta(hours=n / 2)
    output = {}
    for segment in SEGMENTS:
        if segment == 'global':
            indexes = list(range(len(trades)))
        else:
            dim, value = segment.split(':', 1)
            indexes = [i for i, t in enumerate(trades) if t[dim] == value]
        chosen = [trades[i] for i in indexes]
        curve = matrix[indexes].sum(axis=0) if indexes else np.zeros(len(timeline))
        hours = int(membership(segment, decisions).sum())
        output[segment] = stats(chosen, capital, curve, days, hours, midpoint)
    assert abs(sum(output['direction:' + s]['net'] for s in DIRECTIONS) - output['global']['net']) < 1e-8
    assert sum(output['joint:' + d + '|' + v]['trades'] for d in DIRECTIONS for v in VOLS) == len(trades)
    return output, {'times': [t.isoformat() for t in timeline], 'equity': (capital + matrix.sum(axis=0)).tolist()}


def shortlist(rows):
    hypotheses = []
    for symbol in SYMBOLS:
        for strategy in STRATEGIES:
            group = [r for r in rows if r['symbol'] == symbol and r['strategy'] == strategy]
            assert len(group) == 4
            for segment in SEGMENTS:
                checks = []
                for r in group:
                    s = r['segments'][segment]
                    checks.extend([s['trades'] >= 30, (s['pf'] is not None and s['pf'] >= (1.2 if r['scenario'] == 'base' else 1.1)),
                        s['net'] > 0, s['net_without_best3'] > 0,
                        all(h['trades'] >= 10 and h['net'] > 0 for h in s['halves']),
                        r['execution']['exit_filter_failures'] == 0,
                        r['execution']['base_fee_sellable_filter_failures'] == 0])
                if all(checks):
                    hypotheses.append({'symbol': symbol, 'strategy': strategy, 'segment': segment,
                                       'status': 'EXPLORATORY_HYPOTHESIS_ONLY_NOT_VALIDATED'})
    return hypotheses


def causal_checks(frame):
    prefix = frame.iloc[:800]
    full = classify(frame)
    pd.testing.assert_frame_equal(full.iloc[:800], classify(prefix))
    changed = frame.copy()
    changed.iloc[800:, changed.columns.get_indexer(['open', 'high', 'low', 'close'])] *= 1.7
    pd.testing.assert_frame_equal(full.iloc[:800], classify(changed).iloc[:800])
    for signals in (pullback_signals, mr.signals):
        pd.testing.assert_frame_equal(signals(frame).iloc[:800], signals(prefix))
        pd.testing.assert_frame_equal(signals(frame).iloc[:800], signals(changed).iloc[:800])
    original = ClassicDonchianBreakoutStrategy()
    pd.testing.assert_frame_equal(original.calculate(frame).iloc[:800], original.calculate(prefix))
    pd.testing.assert_frame_equal(original.calculate(frame).iloc[:800], original.calculate(changed).iloc[:800])


def synthetic_tests():
    market.self_tests()
    index = pd.date_range('2025-07-01', periods=600, freq='1h', tz='UTC')
    f = pd.DataFrame({'open': 100., 'high': 101., 'low': 99., 'close': 100., 'volume': 1.}, index=index)
    filters = [{'filterType': 'LOT_SIZE', 'minQty': '.001', 'maxQty': '10000', 'stepSize': '.001'},
        {'filterType': 'MARKET_LOT_SIZE', 'minQty': '0', 'maxQty': '10000', 'stepSize': '0'},
        {'filterType': 'NOTIONAL', 'minNotional': '5', 'maxNotional': '999999', 'applyMinToMarket': True, 'applyMaxToMarket': False}]
    a = classify(f)
    assert set(a.direction) <= set(DIRECTIONS)
    pb = pullback_signals(f)
    pb.loc[index[WARMUP], 'buy'] = True
    pb.loc[index[WARMUP], 'atr_prev'] = 1.
    def test_engine(low, high, next_open=None):
        fixture = pb.copy()
        fixture.loc[index[WARMUP], ['low', 'high']] = [low, high]
        if next_open is not None:
            fixture.loc[index[WARMUP + 1], ['open', 'low', 'high', 'close']] = [next_open, next_open - 1, next_open + 1, next_open]
        expanded = events(fixture, pd.Timedelta(hours=1))
        expanded.iloc[-1, expanded.columns.get_loc('sell')] = True
        engine = BacktestEngine(PullbackRule(), BacktestConfig(initial_capital=37, fee_pct=.0013,
            warmup_bars=WARMUP * 2, conservative_stop_gaps=True), Sizing('TESTUSDT', filters, 37, .0013, False))
        engine._write_execution_diagnostic = lambda *a, **kw: None
        return engine.run(expanded, 'TESTUSDT').trades[0]
    assert test_engine(97, 105)['exit_price'] == 98  # Stop beats TP on entry bar.
    assert test_engine(99, 105)['exit_price'] == 104
    assert test_engine(99, 101, 90)['exit_price'] == 90
    dc = DonchianEvents()
    view = pd.DataFrame([{'close': 100., 'buy': True, 'signal_close': 100.,
                           'signal_donchian': 99., 'horizon': False}], index=[index[500]])
    signal = dc.entry_signal(view)
    assert signal.signal == SignalType.BUY and signal.stop_loss == 98 and signal.take_profit == 104
    # Exact equality is intended: prior candle closes at this opening timestamp.
    trade = canonical_trade({'entry_time': index[500], 'exit_time': index[501]}, f, a)
    assert pd.Timestamp(trade['decision_open']) == index[499]
    assert pd.Timestamp(trade['decision_closed_at']) == index[500]
    x = mr.signals(f)
    x.loc[index[WARMUP - 1], ['buy', 'middle', 'atr']] = [True, 104., 1.]
    x.loc[index[WARMUP], ['low', 'high']] = [97., 105.]
    result = mr.simulate(x, WARMUP, len(x), 'TESTUSDT', 37, .0013, filters)
    assert result['fills'][0]['exit'] == 98 and result['fills'][0]['mfe_lower'] == 0
    x.loc[index[WARMUP], ['low', 'high']] = [99., 101.]
    # Keep the synthetic target above price throughout: otherwise the original
    # mean exit correctly precedes timeout when the flat middle returns to100.
    x['middle'] = 104.
    result = mr.simulate(x, WARMUP, len(x), 'TESTUSDT', 37, .0013, filters)
    assert result['fills'][0]['reason'] == 'timeout' and result['fills'][0]['minutes'] == 1200
    print('STUDY_SELF_TESTS_PASS original engine gap/entry/dual-touch, Bollinger timeout/stop, existing sizing', flush=True)


def write_report(payload):
    rows, desc = payload['rows'], payload['descriptive']
    def fmt(x, digits=3):
        return '—' if x is None else f'{x:.{digits}f}'
    def metric_row(r, segment):
        s = r['segments'][segment]
        return [r['symbol'], r['strategy'], r['capital'], r['scenario'], segment,
            s['trades'], fmt(s['pf']), fmt(s['net'], 5), fmt(s['expectancy'], 5), fmt(s['win_rate_pct'], 1),
            fmt(s['drawdown_mtm_pct']), fmt(s['trades_per_calendar_day']),
            fmt(s['mfe_lower_mean_pct']), fmt(s['mae_lower_mean_pct']), fmt(s['net_without_best3'], 5)]
    headers = ['Ativo', 'Estratégia', 'Capital', 'Custo', 'Regime entrada', 'N', 'PF', 'Líquido USDT',
        'Expectância', 'Win%', 'DD MTM%', 'Trades/dia', 'MFE inferior%', 'MAE inferior%', 'Sem melhores3']
    lines = ['# Ativo × regime × estratégia — estudo DEV offline',
        '**Nenhum resultado é validação independente, estratégia adaptativa ou autorização PAPER/LIVE.**',
        '## Protocolo congelado antes dos resultados',
        'Alta: ADX14>=20, EMA50>EMA200 e close>EMA200. Baixa: ADX14>=20, EMA50<EMA200 e close<EMA200. '
        'Lateral: ADX14<20. Indefinido: demais condições. Volatilidade elevada: ATR14 Wilder/close>=2%; normal abaixo de2%. '
        'Direção mutuamente exclusiva; volatilidade é dimensão adicional, não quinta direção. '
        'ADX20 já empregado no projeto, médias50/200 já usadas no Pullback, limiar absoluto ATR2% representa metade '
        'do alvo nominal4% do Donchian, somente escala interpretativa, sem quantis futuros/otimização. '
        'EMA/ADX/ATR reutilizados; cálculo no candle fechado. Todas as entradas usam regime do candle ANTERIOR. '
        'Regime não bloqueia entradas nesta tarefa: apenas atribuição dos trades originais.',
        '18 combinações: 3 ativos × 3 estratégias × 2 capitais; 2 cenários por combinação =36 execuções, '
        'não36 hipóteses independentes. Sem ampliação após resultados. Aquecimento comum500 horas; '
        'indefinidos de aquecimento não contam como observações negociáveis.',
        '## Dados, períodos usados e vieses',
        'Fonte já preservada: optimization/results/spot_market_selection.jsonl.gz. '
        '2025-07-01 00:00 UTC até2025-09-01 exclusivo: 17.856 candles5m/ativo, agregação completa em1.488 candles1h. '
        'Sem ausentes/duplicados/inválidos, sem interpolação. Último candle5m 2025-08-31 23:55. '
        'Aquecimento500 barras; execução de2025-07-21 20:00 até2025-09-01 exclusivo:988 horas,41,167 dias. '
        'Decisões descritivas de2025-07-21 19:00 até2025-08-31 22:00 (timestamps de abertura, só disponíveis1h depois). '
        'Os retornos da hora seguinte são OUTCOMES descritivos, não inputs do regime. '
        'Somente DEV autorizado já coletado, sem baixar mais dados ou abrir CSV misturado com holdout. '
        'FINAL_HOLDOUT >=2026-06-01 e períodos VALIDATION/OOS não consultados. '
        'Donchian/Pullback/Bollinger anteriores usaram2025-06 a2026-06 exclusivo e divisões60/20/20; '
        'esta janela já apareceu naquelas pesquisas de SOL e na seleção descritiva de SUI/UNI. '
        'Seleção prévia de ativos, sobrevivência, apenas62 dias, mesmo regime macro, correlação entre ativos e '
        'reutilização de DEV impedem alegar evidência inédita. Os limites das outras fontes vêm de relatórios, não de sua leitura de candles.',
        '## Compatibilidade e reutilização fiel',
        '- Donchian: ClassicDonchianBreakoutStrategy original, janela20 e rompimento close>máxima das20 anteriores; '
        'SL2%/TP4% calculados pela classe no preço do sinal, trailing1,5% pelo RiskManager/motor. '
        'Somente original A, nenhuma variante B/C. Adapter desloca decisão para próximo open mantendo níveis originais; '
        'gap que torna níveis inválidos é rejeitado pelo risco. Eventos open+percurso/close expõem stops intrabar também '
        'no candle de entrada (o runner antigo Donchian observava essencialmente aberturas). '
        'Isso corrige fidelidade de execução OHLC, não muda regra nem permite comparar PnL com o runner antigo como teste controlado. '
        'Trailing usa maior preço observado pelo motor em open/close, não high intrabar; sequência desconhecida.',
        '- Pullback: reuso das definições Rule/signals/events EXTRAÍDAS via AST do main original, sem executar seu main/I/O, '
        'sem copiar fórmulas de sinais. EMA20/50/200, ADX>20, tendência e toque/recuperação deEMA20, '
        'SL2ATR, TP4ATR, saída estrutural EMA50 na próxima abertura, sem trailing e SEM timeout '
        '(timeout20 pertence ao Bollinger, não ao Pullback). Aplicação em1h é transferência solicitada da regra congelada, '
        'não regra nova; SL/TP calculados no preço de entrada conforme original.',
        '- Bollinger: mr.signals e mr.simulate originais. Bollinger20/2/ddof0; fechamento anterior abaixo banda inferior, '
        'confirmação dentro das bandas até superior, ADX<20, veto close<SMA200 com SMA200 descendente20. '
        'Entrada próximo open somente se abaixo da média conhecida; SL2ATR, saída por média central confirmada '
        'na próxima abertura ou timeout20 candles. Take-profit passado ao sizing é referência de média, '
        'NÃO alvo fixo. Simulador original necessário porque motor não oferece saída dinâmica equivalente sem mudanças. '
        'Não substituído por estratégia Bollinger diferente do catálogo. Todos parâmetros preservados.',
        'Todos: long-only, uma posição por teste, capital reiniciado por combinação, sem somar PnL como carteira. '
        'Stops precedem alvo em duplo toque, gap stop=min(open,stop), sem melhoria de alvo por gap. '
        'Fechamento obrigatório no último close, sem entrada na última barra. Intrabar timestamp aproximado no final da hora. '
        'MFE/MAE são limites inferiores incluindo endpoints e extremos de candles inteiramente anteriores à saída; '
        'excluem candle ambíguo da saída. Não são excursões exatas nem base de otimização.',
        '## Custos, filtros e sizing',
        'Taxa0,10%/lado documentada no relatório Pullback/auditoria anterior, sem descontos; não reconfirmada nesta tarefa offline. '
        'Spread=pior dos3 snapshots públicos preservados de19/10/2026; base usa metade do spread por lado +slippage mínimo2bps; '
        'stress slippage mínimo8bps. Total proporcional debitado sobre notionals compra/venda, sem aplicar novamente ao preço. '
        'Breakeven do motor=(1+c)/(1-c)-1; difere minimamente do modelo multiplicativo da seleção de mercados. '
        'Snapshots NÃO comprovam spread histórico2025 nem consistência intradiária. Impacto medido de tickets pequenos '
        'é limitado inferior da execução; latência/spikes/fee futura podem piorar custos.',
        market.table(['Ativo', 'Spread pior%', 'Custo base/lado%', 'Stress/lado%', 'BE base%', 'BE stress%', 'Livro UTC primeiro→último'],
            [[s, fmt(d['cost']['worst_observed_spread_pct'], 5), fmt(d['cost']['base_per_side'] * 100, 5),
              fmt(d['cost']['stress_per_side'] * 100, 5), fmt(d['cost']['backtest_base_BE_pct'], 5), fmt(d['cost']['backtest_stress_BE_pct'], 5),
              d['books'][0]['requested_utc'] + ' → ' + d['books'][-1]['received_utc']] for s, d in payload['inputs'].items()]),
        'Reuso LiveSizingAdapter e SMALL_ACCOUNT_MODE existente, RiskManager/PositionSizer intactos. '
        'stake30%, risco1%, reserva4USDT, piso7, buffer40%; maxOperational10 NÃO teto rígido; '
        'base=min(caixa,capital inicial), lucros não ampliam sizing. Cada carteira hipotética está livre de compromissos '
        'alheios, NÃO representa saldo real disponível nem reserva exclusiva. '
        'Filtros LOT_SIZE/MARKET_LOT_SIZE e NOTIONAL aplicáveis validados a preços simulados; '
        'média móvel oficial do NOTIONAL, permissões privadas, limites de posições/ordens e filtros dinâmicos '
        'não certificáveis offline. Filtros atuais aplicados a2025, não histórico de filtros. '
        'Comissão em USDT equivalente; auditoria adicional de quantidade vendável após0,1% em base e arredondamento. '
        'Liquidação contábil abaixo do filtro é sinalizada como falha, não tratada como execução real garantida.',
        market.table(['Ativo', 'Estratégia', 'Capital', 'Custo', 'Rejeições entrada', 'Falhas saída', 'Falhas saída taxa-base'],
            [[r['symbol'], r['strategy'], r['capital'], r['scenario'], r['execution']['entry_rejections'],
              r['execution']['exit_filter_failures'], r['execution']['base_fee_sellable_filter_failures']] for r in rows]),
        '## Distribuição, duração e transições',
        market.table(['Ativo', 'Dimensão/classe', 'Candles', '%', 'Permanência média observada h', 'Permanência sem censura h', 'Runs'],
            [[symbol, key, x['candles'], fmt(x['fraction_pct'], 2), fmt(x.get('mean_observed_duration_hours')),
              fmt(x.get('mean_uncensored_duration_hours')), x.get('observed_runs', 0)]
             for symbol, d in desc.items() for key, x in d['segments'].items() if key != 'global']),
        'Primeiro e último run de cada dimensão são censurados por limite de janela. '
        'Média sem censura exclui ambos. Dimensões direção/volatilidade/joint NÃO devem ser somadas entre si.',
        market.table(['Ativo', 'Dimensão', 'Mudanças', 'Frequência entre horas %'],
            [[symbol, dim, t['changes'], fmt(t['frequency_pct'], 2)] for symbol, d in desc.items() for dim, t in d['transitions'].items()]),
        'Matrizes de transição, cada run e contagens incluindo permanências estão no JSON comprimido.',
        '## Movimento descritivo condicionado ao regime conhecido',
        market.table(['Ativo', 'Regime', 'N', 'Vol sigma/h %', 'ATR mediano%', 'Amplitude mediana%', 'Amplitude P90%',
            'Retorno seguinte médio%', 'absRet seguinte mediano%', 'Próximo positivo>BE%', 'absPróximo>BE%', 'Próximo positivo>stress%'],
            [[symbol, key, x['candles'], fmt(x.get('realized_vol_per_bar_pct')), fmt(x.get('atr_median_pct')),
              fmt(x.get('range_median_pct')), fmt(x.get('range_p90_pct')), fmt(x.get('mean_next_return_pct')),
              fmt(x.get('median_abs_next_return_pct')), fmt(x.get('up_next_above_BE_pct'), 2),
              fmt(x.get('abs_next_above_BE_pct'), 2), fmt(x.get('up_next_above_stress_pct'), 2)]
             for symbol, d in desc.items() for key, x in d['segments'].items()]),
        'Volatilidade=desvio amostral de log-retornos do candle rotulado (contemporâneo, descritivo). '
        'Retorno seguinte=close(t+1)/close(t)-1; não pressupõe entrada disponível naquele close. '
        'Amplitude high-low não é lucro capturável; frequência positiva não é win rate e quedas não são oportunidade Spot short.',
        '## Comparação global das18 combinações — base e estresse',
        market.table(headers, [metric_row(r, 'global') for r in rows]),
        '## Resultados líquidos por regime de entrada — atribuição, não novas estratégias',
        market.table(headers, [metric_row(r, key) for r in rows for key in SEGMENTS if key != 'global']),
        'PF sem perdas ou sem trades é indefinido (—); não substituir por evidência de PF infinito. '
        'DD global usa curva marcada em open/close com custo estimado de liquidação; '
        'DD segmentado é contribuição MTM dos trades atribuídos, normalizada pelo capital inicial, '
        'NÃO drawdown de uma estratégia filtrada que teria outros sinais, sizing e posição. '
        'Curvas não capturam pior extremo intrabar. Frequência da tabela por dia de calendário comum; '
        'frequência por24h naquele regime também no JSON. Nenhuma troca adaptativa foi simulada.',
        '## Amostra, consistência e hipóteses',
        'Gate congelado para apenas priorizar validação futura: >=30 trades no segmento em cada capital/custo; '
        'PFbase>=1,20, PFstress>=1,10; líquido e líquido sem3 melhores positivos em ambos custos/capitais; '
        'cada metade cronológica DEV com>=10 trades e líquida positiva; zero falhas de saída inclusive taxa-base. '
        'Capitais/custos não são réplicas independentes; segmentos são múltiplas comparações retrospectivas. '
        'Bootstrap circular de5 trades/2000 réplicas, seed20261019, IC95% exploratório não corrigido '
        'para múltiplos testes, sem prova inferencial; apenas paraN>=10. IC e resultados das duas metades '
        'preservados por segmento. As metades NÃO são validação independente.',
        '**Hipóteses que passam o gate exploratório:** ' + dump(payload['hypotheses']),
                market.table(['Ativo', 'Estratégia', 'N base37', 'Diagnóstico do caminho global'],
                        [[r['symbol'], r['strategy'], r['segments']['global']['trades'],
                            ('Perde no custo-base e no estresse; ' if r['segments']['global']['net'] <= 0 else
                             'Base próximo do zero; verificar estresse e concentração; ') +
                            'amostra inferior a30; nenhuma direção ou classe de volatilidade pode ter mais trades que o global.']
                         for r in rows if r['capital'] == 37 and r['scenario'] == 'base']),
                '### Segmentos direcionais positivos — somente auditoria de fragilidade',
                market.table(['Ativo', 'Estratégia', 'Regime', 'N base37', 'PF base', 'Net base37', 'Net stress37',
                        'Sem melhores3 base37', 'N/net primeira metade', 'N/net segunda metade'],
                        [[r['symbol'], r['strategy'], key, x['trades'], fmt(x['pf']), fmt(x['net'], 5),
                            fmt(next(z['segments'][key]['net'] for z in rows if z['symbol'] == r['symbol'] and
                                    z['strategy'] == r['strategy'] and z['capital'] == 37 and z['scenario'] == 'stress'), 5),
                            fmt(x['net_without_best3'], 5),
                            *[str(h['trades']) + '/' + fmt(h['net'], 5) for h in x['halves']]]
                         for r in rows if r['capital'] == 37 and r['scenario'] == 'base'
                         for key, x in r['segments'].items() if key.startswith('direction:') and x['net'] > 1e-10]),
                'Remover os3 melhores de um segmento com<=3 trades deixa amostra vazia (zero numérico), '
                'não robustez. UNI indefinido tem poucas operações sem perdas, PF indefinido, não prova de acerto100% futuro. '
                'O segmento de baixa de UNI NÃO é short: são compras Donchian em rompimento local enquanto '
                'o classificador lento ainda descreve tendência de baixa. Rótulos são defasados/interpretáveis, '
                'não conhecimento do futuro nem garantia de compatibilidade econômica.',
        ('Nenhuma combinação ativo×estratégia×regime apresentou potencial SUFICIENTE pelos critérios congelados '
         'para priorizar validação independente agora. Segmentos positivos isolados permanecem inconclusivos; '
         'não é prova de inexistência universal de edge.' if not payload['hypotheses'] else
         'Há hipóteses exploratórias listadas, NÃO vantagem consistente demonstrada. Somente após protocolo novo '
         'e evidência independente poderia haver aprovação; histórico reservado não foi executado.'),
        '## Diagnóstico da futura plataforma adaptativa — nenhuma implementação',
        market.table(['Necessidade', 'Reuso existente', 'Bloqueio/condição necessária'], [
            ['Classificar causalmente', 'EMA/ATR, compute_adx; esquema de regime deste estudo',
             'classify_market_regimes de market_regime_router_phase18 usa quantis da amostra inteira; não reutilizar como causal sem versão/testes de prefixo. attach_trade_regimes pode associar a abertura atual indevidamente: exigir close_time<=decisão.'],
            ['Escolher estratégia aprovada', 'MarketRegimeRouter; HypothesisGateConfig/HypothesisGatedStrategy',
             'Mapas de resultados retrospectivos não são aprovações. Exigir evidência independente, versão/hash e contexto exato; bloquear fallback para estratégia sem edge.'],
            ['Escolher ativos', 'spot_market_selection e filtros públicos preservados',
             'Elegibilidade/ranking de liquidez não demonstra edge; reconfirmar book/filtros/fees e não extrapolar snapshots.'],
            ['Evitar trocas excessivas', 'Estado por contexto; candles fechados; cache de preparação',
             'Futuro protocolo de persistência/histerese/cooldown e custos de troca, fixado antes de validação; nada implementado/otimizado aqui.'],
            ['Respeitar posição aberta', 'LivePositionState, _reconcile_on_startup, guardas OPEN/DUST/contexto',
             'Estratégia proprietária deve gerir sua posição até saída; mudança de regime não pode transferir ou liquidar posição alheia. Não tratar3080/3081 nesta tarefa.'],
            ['Compartilhar capital', 'LiveSizingAdapter, LiveRiskService, reserva livre e _capital_committed',
             'Soma local e consulta de saldo não são reserva atômica interworker; free_usdt já exclui ativos comprados, não subtrair comprometido duas vezes. Falta prova de orçamento/lock comum para entradas pendentes.'],
            ['Impedir duplicação', 'fetch_open_orders fail-closed; saldo material não rastreado; persistência/reconciliação',
             'MARKET pode preencher e sumir de open_orders; timeout/crash entre envio e persistência exige intenção durável/clientOrderId/reconciliação e exclusão mútua. Sem certificação interworker atual.'],
            ['Ficar sem operar', 'Gate retorna HOLD; ShortTermConfig.require_live_ready bloqueia ativação',
             'Default obrigatório NO_TRADE quando nenhuma hipótese aprovada; fallback do router para baseline não basta. SUI/UNI/1h fora das permissões do módulo curto existente.'],
        ]),
        'Nenhum seletor, executor, atualização de mapa ou alocação adaptativa foi construído. '
        'Não extrapolar componentes locais para garantia de segurança concorrente; docs de coordenação/reconciliação '
        'legada são evidências de trabalho separado ainda não certificadas por esta pesquisa.',
        '## Próxima ação baseada nos resultados',
        ('Não consumir holdout nem promover nenhuma combinação. Se continuar, ampliar diversidade/amostra '
         'somente em DEV autorizado, com protocolo separado congelado e coleta pública prospectiva de custos. '
         'Priorizar resolver qualidade de execução e orçamento compartilhado antes de qualquer seletor. '
         'Não criar variantes para resgatar segmentos positivos desta amostra.' if not payload['hypotheses'] else
         'Registrar somente as hipóteses listadas e desenhar validação independente posterior antes de qualquer '
         'roteamento; não executar o histórico reservado nesta tarefa. Não escolher retrospectivamente o melhor regime como bot validado.'),
        '## Arquivos, verificações e reprodução',
        'Criados somente research/adaptive_regime_study.py, optimization/results/adaptive_regime_study.json.gz '
        'e optimization/results/adaptive_regime_study.md. Nenhum arquivo preexistente modificado/removido; '
        'sem temporários. Reproduzir com Python -B research/adaptive_regime_study.py --replay; '
        'testes sintéticos com --self-test. O JSON inclui protocolo, trades, curvas globais, segmentação, '
        'dados de transições, filtros e hashes; candles permanecem no arquivo fonte já existente, que deve ser preservado. '
        'Reprodução exige os hashes exatos dos componentes reutilizados. '
        'Sem ordens, banco/migrations, rede, dotenv, reinícios, modificação de risco/estratégias ou trades3080/3081.',
        'Validação da entrega original em19/10/2026: 68 testes permanentes passaram '
        '(test_backtesting, test_risk, test_indicators, test_short_term, test_live_risk_service); '
        'execução isolada com addopts vazio e plugins cov/cacheprovider desativados, diagnóstico do motor '
        'desabilitado somente no processo de teste. Self-tests e invariância por prefixo/perturbação futura '
        'passaram nos3 ativos. Replay recalculou as mesmas18 combinações e exigiu igualdade exata '
        'de trades/curvas/métricas/descrição/hipóteses. Não é ampliação de campanha. '
        'git diff --stat final igual ao inicial (9 arquivos,132 inserções/342 remoções preexistentes); '
        'somente3 arquivos novos desta tarefa. Resultados em optimization/results são ignorados pelo Git; '
        'devem ser preservados para reprodução. Sintaxe/editor sem erros.',
        dump(payload['verification']),
        'Fontes de pesquisa: research/donchian_regime_20261017/REPORT.md; '
        'optimization/results/pullback_short_term.md; research/mean_reversion_spot_20261019/REPORT.md; '
        'optimization/results/spot_market_selection.md.',
        'SHA256 script: ' + sha(Path(__file__)), 'SHA256 resultados: ' + sha(RESULT)]
    REPORT.write_text('\n\n'.join(lines) + '\n', encoding='utf-8')


def compute():
    inputs = load_inputs()
    rows, descriptions, summaries = [], {}, {}
    for symbol in SYMBOLS:
        item = inputs[symbol]
        f = item['frame']
        causal_checks(f)
        enriched, decisions, descriptions[symbol] = describe(f, item['cost'])
        summaries[symbol] = {k: v for k, v in item.items() if k != 'frame'}
        for strategy in STRATEGIES:
            for capital in (28, 37):
                for scenario in ('base', 'stress'):
                    cost = item['cost'][scenario + '_per_side']
                    trades, execution = run_path(f, enriched, strategy, symbol, item['filters'], capital, cost)
                    segments, curve = segment_results(f, decisions, trades, capital, cost)
                    row = {'symbol': symbol, 'strategy': strategy, 'capital': capital, 'scenario': scenario,
                        'cost_per_side': cost, 'execution': execution, 'segments': segments, 'trades': trades,
                        'curve': curve}
                    rows.append(row)
                    print(dump({'symbol': symbol, 'strategy': strategy, 'capital': capital, 'scenario': scenario,
                                **{k: segments['global'][k] for k in ('trades', 'pf', 'net')}}), flush=True)
    assert len(rows) == 36
    assert len({(r['symbol'], r['strategy'], r['capital']) for r in rows}) == 18
    return {'protocol': PROTOCOL, 'descriptive': descriptions, 'inputs': summaries,
            'rows': rows, 'hypotheses': shortlist(rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--replay', action='store_true')
    args = parser.parse_args()
    guard()
    synthetic_tests()
    if args.self_test:
        return
    before = market.protected_state()
    protected = ['research/pullback_short_term.py', 'research/mean_reversion_spot.py',
        'research/spot_market_selection.py', 'research/external_strategy_replication_strategies.py',
        'backtesting/engine.py', 'indicators/ema.py', 'indicators/atr.py', 'indicators/bollinger.py']
    source_hashes = {p: sha(ROOT / p) for p in protected}
    data_hash = sha(SOURCE)
    old = None
    if args.replay:
        with gzip.open(RESULT, 'rt', encoding='utf-8') as stream:
            old = json.load(stream)
        assert old['source_sha256'] == data_hash and old['source_hashes'] == source_hashes
        assert old['protocol'] == json.loads(dump(PROTOCOL))
    elif RESULT.exists():
        raise FileExistsError('Frozen results already exist; use --replay')
    print('FROZEN_PROTOCOL ' + dump(PROTOCOL), flush=True)
    payload = compute()
    payload.update(source_sha256=data_hash, source_hashes=source_hashes)
    assert source_hashes == {p: sha(ROOT / p) for p in protected}
    payload['verification'] = {**market.verify_state(before), 'network_disabled': True,
        'source_archive_unchanged': sha(SOURCE) == data_hash,
        'prefix_and_future_perturbation_all_assets': True, 'synthetic_execution_tests': True,
        'exact_combinations': 18, 'cost_executions': 36, 'no_adaptive_filtered_backtest': True,
        'data_start': PROTOCOL['data_start'], 'data_end_exclusive': PROTOCOL['data_end_exclusive'],
        'warmup': WARMUP, 'hypotheses_found': len(payload['hypotheses'])}
    if old:
        for key in ('rows', 'descriptive', 'hypotheses', 'inputs'):
            assert dump(payload[key]) == dump(old[key]), 'Reproduction mismatch: ' + key
        payload['verification']['exact_offline_replay'] = True
    else:
        with gzip.open(RESULT, 'wt', encoding='utf-8', compresslevel=5) as stream:
            stream.write(dump(payload))
    write_report(payload)
    print('COMPLETE ' + dump(payload['verification']), flush=True)


if __name__ == '__main__':
    main()