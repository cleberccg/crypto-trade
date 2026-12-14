"""Observe frozen CT_PROTECT targets from public, closed daily candles only.

Each run observes only yesterday UTC; missed days are never reconstructed.
The resulting weights are research signals, not orders or paper trades.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import tempfile
import time

import httpx
import pandas as pd

from scripts.ct_protect_1412 import ASSETS, targets
from utils.atomic_io import atomic_write_text

ROOT = Path('/app/.research-local/protect')
BASE_URL = 'https://data-api.binance.vision'
SYMBOLS = ('BTCUSDT', *ASSETS)
DAY_MS = 86_400_000
COUNT = 250
POLL_SECONDS = 300
ERROR_SECONDS = 60


class RateLimited(RuntimeError):
    pass


def utc_now():
    return datetime.now(timezone.utc)


def utc_text(value):
    return value.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def closed_boundary(now):
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('timezone-aware observation time required')
    return now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


def validate_candles(rows, boundary):
    """Require exactly 250 consecutive UTC days ending immediately before boundary."""
    if not isinstance(rows, list) or len(rows) != COUNT:
        raise ValueError('expected exactly 250 daily candles')
    if boundary != closed_boundary(boundary):
        raise ValueError('boundary must be UTC midnight')
    end_ms = int(boundary.timestamp() * 1000)
    closes = []
    for i, row in enumerate(rows):
        if not isinstance(row, list) or len(row) < 7:
            raise ValueError('malformed candle')
        opening = end_ms - (COUNT - i) * DAY_MS
        if type(row[0]) is not int or type(row[6]) is not int or row[0] != opening or row[6] != opening + DAY_MS - 1:
            raise ValueError('incomplete, unsynchronized or non-UTC candle')
        try:
            o, h, low, close, volume = (float(row[j]) for j in range(1, 6))
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError('invalid candle values') from exc
        if not all(math.isfinite(x) for x in (o, h, low, close, volume)):
            raise ValueError('non-finite candle values')
        if min(o, h, low, close) <= 0 or volume < 0 or low > min(o, close) or h < max(o, close) or low > h:
            raise ValueError('inconsistent candle values')
        closes.append(close)
    index = pd.date_range(end=boundary - timedelta(days=1), periods=COUNT, freq='D', tz='UTC')
    return pd.Series(closes, index=index, dtype='float64')


def fetch_candles(client, symbol, boundary, sleep=time.sleep):
    if symbol not in SYMBOLS:
        raise ValueError('unsupported symbol')
    if (str(client.base_url).rstrip('/') != BASE_URL or client.auth is not None or
            'Authorization' in client.headers or 'X-MBX-APIKEY' in client.headers):
        raise ValueError('only the public, unauthenticated data host is allowed')
    end_ms = int(boundary.timestamp() * 1000) - 1
    params = {'symbol': symbol, 'interval': '1d', 'limit': COUNT, 'endTime': end_ms}
    for attempt in range(3):
        # Pace every request, including retries and requests for different symbols.
        sleep(1)
        try:
            with client.stream('GET', '/api/v3/klines', params=params, follow_redirects=False) as response:
                if response.status_code in (418, 429):
                    raise RateLimited('public rate limit')
                response.raise_for_status()
                raw = bytearray()
                for chunk in response.iter_bytes():
                    if len(raw) + len(chunk) > 8 * 1024 * 1024:
                        raise ValueError('public response too large')
                    raw.extend(chunk)
            return validate_candles(json.loads(raw), boundary)
        except (httpx.HTTPError, RateLimited) as exc:
            if attempt == 2:
                raise
            sleep(60 if isinstance(exc, RateLimited) else 5 * (attempt + 1))
    raise AssertionError('unreachable')


def write_signal_once(path, payload):
    """Publish complete JSON atomically without replacing an existing observation."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.signal-', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as stream:
            json.dump(payload, stream, ensure_ascii=False, allow_nan=False, sort_keys=True)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(name, path)
            return True
        except FileExistsError:
            return False
    finally:
        os.unlink(name)


def observe(client, root=ROOT, now=utc_now, sleep=time.sleep):
    boundary = closed_boundary(now())
    signal_date = (boundary - timedelta(days=1)).date().isoformat()
    destination = root / 'signals' / f'{signal_date}.json'
    if destination.exists():
        return signal_date, False
    frames = {symbol: fetch_candles(client, symbol, boundary, sleep) for symbol in SYMBOLS}
    observed_at = now()
    if closed_boundary(observed_at) != boundary:
        raise ValueError('UTC day changed during observation')
    btc = frames['BTCUSDT']
    signals = {}
    for symbol in ASSETS:
        asset = frames[symbol]
        if not asset.index.equals(btc.index):
            raise ValueError('BTC and asset dates differ')
        weight = float(targets(asset, btc).iloc[-1])
        if not math.isfinite(weight) or not 0 <= weight <= 1:
            raise ValueError('invalid target weight')
        signals[symbol] = {'price': float(asset.iloc[-1]), 'weight': weight}
    payload = {'date': signal_date, 'observed_at': utc_text(observed_at),
               'source': BASE_URL, 'interval': '1d', 'signals': signals}
    return signal_date, write_signal_once(destination, payload)


def heartbeat(root, status, **details):
    payload = {'at': utc_text(utc_now()), 'status': status, **details}
    atomic_write_text(root / 'status.json', json.dumps(payload, ensure_ascii=False, allow_nan=False, sort_keys=True) + '\n')


def main():
    with httpx.Client(base_url=BASE_URL, timeout=15, trust_env=False, follow_redirects=False,
                      headers={'User-Agent': 'CryptoTrade-Protect-Public/1'}) as client:
        while True:
            try:
                heartbeat(ROOT, 'checking')
                date, created = observe(client)
                heartbeat(ROOT, 'ok', signal_date=date, created=created)
                time.sleep(POLL_SECONDS)
            except Exception as exc:
                # Do not persist request URLs, environment values or credentials.
                heartbeat(ROOT, 'error', error_type=type(exc).__name__)
                time.sleep(ERROR_SECONDS)


if __name__ == '__main__':
    main()
