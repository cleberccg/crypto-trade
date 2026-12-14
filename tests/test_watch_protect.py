from datetime import datetime, timedelta, timezone
import json

import httpx
import pandas as pd
import pytest

from scripts import watch_protect as watch
from scripts.ct_protect_1412 import targets


NOW = datetime(2026, 12, 14, 12, 30, tzinfo=timezone.utc)
BOUNDARY = watch.closed_boundary(NOW)


def candles(boundary=BOUNDARY, factor=1):
    end = int(boundary.timestamp() * 1000)
    result = []
    for i in range(watch.COUNT):
        start = end - (watch.COUNT - i) * watch.DAY_MS
        price = factor * (100 + i + (i % 7))
        result.append([start, str(price), str(price + 1), str(price - 1), str(price), '10', start + watch.DAY_MS - 1])
    return result


def client_for(handler):
    return httpx.Client(base_url=watch.BASE_URL, transport=httpx.MockTransport(handler), trust_env=False)


def test_observation_is_closed_synchronized_causal_and_idempotent(tmp_path):
    requests = []
    payloads = {s: candles(factor=i + 1) for i, s in enumerate(watch.SYMBOLS)}
    def handler(request):
        requests.append(request)
        assert request.method == 'GET'
        assert request.url.path == '/api/v3/klines'
        assert request.url.params['interval'] == '1d'
        assert request.url.params['limit'] == '250'
        assert int(request.url.params['endTime']) == int(BOUNDARY.timestamp() * 1000) - 1
        assert 'authorization' not in request.headers and 'x-mbx-apikey' not in request.headers
        return httpx.Response(200, json=payloads[request.url.params['symbol']])
    sleeps = []
    with client_for(handler) as client:
        assert watch.observe(client, tmp_path, now=lambda: NOW, sleep=sleeps.append) == ('2026-12-13', True)
        assert watch.observe(client, tmp_path, now=lambda: NOW, sleep=sleeps.append) == ('2026-12-13', False)
    assert len(requests) == 4 and sleeps == [1] * 4
    path = tmp_path / 'signals' / '2026-12-13.json'
    result = json.loads(path.read_text(encoding='utf-8'))
    assert result['observed_at'] == '2026-12-14T12:30:00Z'
    btc = watch.validate_candles(payloads['BTCUSDT'], BOUNDARY)
    for symbol in watch.ASSETS:
        asset = watch.validate_candles(payloads[symbol], BOUNDARY)
        assert result['signals'][symbol] == {'price': asset.iloc[-1], 'weight': targets(asset, btc).iloc[-1]}
    assert not watch.write_signal_once(path, {'replacement': True})
    assert json.loads(path.read_text(encoding='utf-8')) == result
    assert sorted(p.name for p in path.parent.iterdir()) == ['2026-12-13.json']


@pytest.mark.parametrize('corrupt', ['short', 'gap', 'duplicate', 'open_candle', 'close_time', 'nan', 'zero', 'ohlc', 'volume'])
def test_invalid_candles_fail_closed(corrupt):
    rows = candles()
    if corrupt == 'short': rows.pop()
    elif corrupt == 'gap': rows[70][0] += watch.DAY_MS
    elif corrupt == 'duplicate': rows[70] = rows[69][:]
    elif corrupt == 'open_candle': rows[-1][0] += watch.DAY_MS
    elif corrupt == 'close_time': rows[-1][6] += 1
    elif corrupt == 'nan': rows[100][4] = 'NaN'
    elif corrupt == 'zero': rows[100][4] = '0'
    elif corrupt == 'ohlc': rows[100][2] = '1'
    elif corrupt == 'volume': rows[100][5] = '-1'
    with pytest.raises(ValueError):
        watch.validate_candles(rows, BOUNDARY)


def test_unsynchronized_symbol_creates_no_signal(tmp_path):
    def handler(request):
        rows = candles()
        if request.url.params['symbol'] == 'XRPUSDT':
            rows = candles(BOUNDARY - timedelta(days=1))
        return httpx.Response(200, json=rows)
    with client_for(handler) as client, pytest.raises(ValueError):
        watch.observe(client, tmp_path, now=lambda: NOW, sleep=lambda _: None)
    assert not (tmp_path / 'signals').exists()


def test_midnight_during_fetch_does_not_record_stale_signal(tmp_path):
    times = iter([NOW, BOUNDARY + timedelta(days=1, seconds=1)])
    with client_for(lambda _: httpx.Response(200, json=candles())) as client, pytest.raises(ValueError, match='day changed'):
        watch.observe(client, tmp_path, now=lambda: next(times), sleep=lambda _: None)
    assert not (tmp_path / 'signals').exists()


def test_retries_pace_and_recover():
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(429 if len(calls) == 1 else 200, json=candles())
    sleeps = []
    with client_for(handler) as client:
        series = watch.fetch_candles(client, 'BTCUSDT', BOUNDARY, sleep=sleeps.append)
    assert len(series) == 250 and sleeps == [1, 60, 1]


def test_failures_exhaust_retries_and_no_fake_backfill(tmp_path):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(503)
    sleeps = []
    with client_for(handler) as client, pytest.raises(httpx.HTTPStatusError):
        watch.observe(client, tmp_path, now=lambda: NOW, sleep=sleeps.append)
    assert len(calls) == 3 and sleeps == [1, 5, 1, 10, 1]
    assert not (tmp_path / 'signals').exists()
    later = NOW + timedelta(days=3)
    with client_for(lambda _: httpx.Response(200, json=candles(watch.closed_boundary(later)))) as client:
        watch.observe(client, tmp_path, now=lambda: later, sleep=lambda _: None)
    assert [p.name for p in (tmp_path / 'signals').iterdir()] == ['2026-12-16.json']


def test_status_is_utc_atomic_and_replaced(tmp_path, monkeypatch):
    monkeypatch.setattr(watch, 'utc_now', lambda: NOW)
    watch.heartbeat(tmp_path, 'checking')
    watch.heartbeat(tmp_path, 'ok', signal_date='2026-12-13')
    assert json.loads((tmp_path / 'status.json').read_text(encoding='utf-8')) == {
        'at': '2026-12-14T12:30:00Z', 'status': 'ok', 'signal_date': '2026-12-13'}
    assert sorted(p.name for p in tmp_path.iterdir()) == ['status.json']


def test_target_remains_causal():
    btc = watch.validate_candles(candles(), BOUNDARY)
    asset = watch.validate_candles(candles(factor=2), BOUNDARY)
    original = targets(asset, btc)
    asset.iloc[230:] *= 5
    btc.iloc[230:] /= 5
    pd.testing.assert_series_equal(original.iloc[:230], targets(asset, btc).iloc[:230])
