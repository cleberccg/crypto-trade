"""Daily public SMA200 + ATR research signals; never places orders."""
from __future__ import annotations

import argparse
from datetime import timedelta
import json
import math
from pathlib import Path
import time

import httpx
import pandas as pd

from research_platform.public_data import public_json
from scripts.ct_exit_signals import exit_target
from scripts.watch_protect import (BASE_URL, DAY_MS, closed_boundary, utc_now,
                                   utc_text, write_signal_once)
from utils.atomic_io import atomic_write_text

ROOT = Path('/app/.research-local/atr')
SYMBOLS = ('SOLUSDT', 'XRPUSDT', 'LINKUSDT')
COUNT = 500
WARMUP = 199  # first valid SMA is the 200th close, at index 199
POLL_SECONDS = 300


def validate_candles(rows, boundary, count=COUNT):
    """Return normalized candles after checking complete, consecutive UTC OHLCV."""
    if boundary != closed_boundary(boundary) or not isinstance(rows, list) or len(rows) != count or count < 1:
        raise ValueError('invalid candle count or boundary')
    end = int(boundary.timestamp() * 1000)
    result = []
    for i, row in enumerate(rows):
        start = end - (count - i) * DAY_MS
        if (not isinstance(row, list) or len(row) < 7 or type(row[0]) is not int or
                type(row[6]) is not int or row[0] != start or row[6] != start + DAY_MS - 1):
            raise ValueError('incomplete or nonconsecutive UTC candle')
        try:
            values = [float(row[j]) for j in range(1, 6)]
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError('invalid candle values') from exc
        o, high, low, close, volume = values
        if (not all(math.isfinite(v) for v in values) or min(o, high, low, close) <= 0 or
                volume < 0 or low > min(o, close) or high < max(o, close) or low > high):
            raise ValueError('inconsistent OHLCV')
        result.append([start, *values, row[6]])
    return result


def fetch_candles(client, symbol, boundary, sleep=time.sleep):
    if symbol not in SYMBOLS:
        raise ValueError('unsupported symbol')
    sleep(1)
    result = public_json(client, '/api/v3/klines', {
        'symbol': symbol, 'interval': '1d', 'limit': COUNT,
        'endTime': int(boundary.timestamp() * 1000) - 1,
    })
    return validate_candles(result.data, boundary)


def merge_history(old, new, boundary):
    """Preserve all known bars; refuse gaps, revisions and clock rollback."""
    if old is None:
        return new
    if not isinstance(old, dict) or set(old) != set(SYMBOLS):
        raise ValueError('invalid history symbols')
    merged = {}
    for symbol in SYMBOLS:
        rows = old[symbol]
        if not isinstance(rows, list) or not rows or not isinstance(rows[-1], list) or not rows[-1] or type(rows[-1][0]) is not int:
            raise ValueError('invalid history')
        old_boundary = pd.Timestamp(rows[-1][0] + DAY_MS, unit='ms', tz='UTC').to_pydatetime()
        previous = validate_candles(rows, old_boundary, len(rows))
        fresh = new[symbol]
        if previous[-1][0] > fresh[-1][0] or fresh[0][0] > previous[-1][0] + DAY_MS:
            raise ValueError('history gap or clock rollback')
        known = {row[0]: row for row in previous}
        for row in fresh:
            if row[0] in known and known[row[0]] != row:
                raise ValueError('historical candle changed')
        combined = previous + [row for row in fresh if row[0] > previous[-1][0]]
        merged[symbol] = validate_candles(combined, boundary, len(combined))
    if any([r[0] for r in merged[s]] != [r[0] for r in merged[SYMBOLS[0]]] for s in SYMBOLS):
        raise ValueError('history dates differ')
    return merged


def signal(rows):
    frame = pd.DataFrame(rows, columns=['time', 'open', 'high', 'low', 'close', 'volume', 'end'])
    base = (frame.close > frame.close.rolling(200, min_periods=200).mean()).astype(float)
    base.iloc[:WARMUP] = 0.0
    # A positive first post-warmup bar could be a continuation from before our window.
    # It remains ambiguous until a subsequent base-zero bar is observed.
    unknown = bool(base.iloc[WARMUP] and base.iloc[WARMUP:].all())
    weight = None if unknown else float(exit_target(frame, base, 'atr').iloc[-1])
    return {'price': float(frame.close.iloc[-1]), 'weight': weight}


def observe(client, root=ROOT, now=utc_now, sleep=time.sleep):
    boundary = closed_boundary(now())
    date = (boundary - timedelta(days=1)).date().isoformat()
    destination = root / 'signals' / f'{date}.json'
    if destination.exists():
        payload = json.loads(destination.read_text(encoding='utf-8'))
        if payload.get('signal_date') != date or set(payload.get('signals', {})) != set(SYMBOLS):
            raise ValueError('invalid stored observation')
        return payload
    fresh = {s: fetch_candles(client, s, boundary, sleep) for s in SYMBOLS}
    observed = now()
    if closed_boundary(observed) != boundary:
        raise ValueError('UTC day changed during observation')
    history_path = root / 'history.json'
    old = json.loads(history_path.read_text(encoding='utf-8')) if history_path.exists() else None
    history = merge_history(old, fresh, boundary)
    signals = {s: signal(history[s]) for s in SYMBOLS}
    payload = {'signal_date': date, 'observed_at': utc_text(observed),
               'source': BASE_URL, 'interval': '1d', 'signals': signals}
    atomic_write_text(history_path, json.dumps(history, allow_nan=False, separators=(',', ':')) + '\n')
    if not write_signal_once(destination, payload):
        # Another observer published first; never overwrite it.
        return observe(client, root, now, sleep)
    return payload


def heartbeat(root, status, signal_date=None, signals=None, **details):
    payload = {'at': utc_text(utc_now()), 'status': status, 'signal_date': signal_date,
               'signals': signals if signals is not None else {}, **details}
    atomic_write_text(root / 'status.json', json.dumps(payload, allow_nan=False, sort_keys=True) + '\n')


def next_delay(now, failed=False):
    """Wake just after the next daily close, even if the last check ran seconds before."""
    start = closed_boundary(now)
    until_close = (start + timedelta(days=1, seconds=5) - now).total_seconds()
    retry = 60 if failed and (now-start).total_seconds() < 900 else POLL_SECONDS
    return min(retry, max(1, until_close))


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    with httpx.Client(base_url=BASE_URL, timeout=15, trust_env=False, follow_redirects=False,
                      headers={'User-Agent': 'CryptoTrade-ATR-Public/1'}) as client:
        while True:
            failed = False
            try:
                result = observe(client)
                heartbeat(ROOT, 'ok', result['signal_date'], result['signals'])
            except Exception as exc:
                failed = True
                heartbeat(ROOT, 'error', error_type=type(exc).__name__)
            time.sleep(next_delay(utc_now(), failed))


if __name__ == '__main__':
    main()
