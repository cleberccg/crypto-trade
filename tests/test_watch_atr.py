from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import runpy
import sys

import httpx
import pandas as pd
import pytest

from scripts import watch_atr as watch
from scripts.ct_exit_signals import exit_target


NOW = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
BOUNDARY = watch.closed_boundary(NOW)


@pytest.fixture
def memory_root(monkeypatch):
    root = Path('synthetic_atr_root')
    files = {}
    monkeypatch.setattr(Path, 'exists', lambda path: str(path) in files)
    monkeypatch.setattr(Path, 'read_text', lambda path, **kw: files[str(path)])
    monkeypatch.setattr(watch, 'atomic_write_text', lambda path, data: files.__setitem__(str(path), data))
    def write_once(path, payload):
        key = str(path)
        if key in files:
            return False
        files[key] = json.dumps(payload)
        return True
    monkeypatch.setattr(watch, 'write_signal_once', write_once)
    return root, files


def candles(boundary=BOUNDARY, price=None):
    end = int(boundary.timestamp() * 1000)
    rows = []
    for i in range(watch.COUNT):
        day = end - (watch.COUNT - i) * watch.DAY_MS
        value = float(price(day) if price else 100)
        rows.append([day, str(value), str(value + 2), str(value - 2), str(value), '10', day + watch.DAY_MS - 1])
    return rows


def client(handler):
    return httpx.Client(base_url=watch.BASE_URL, transport=httpx.MockTransport(handler), trust_env=False)


@pytest.mark.parametrize('defect', ['short', 'gap', 'duplicate', 'close_time', 'nan', 'zero', 'ohlc', 'volume'])
def test_validation_rejects_bad_candles(defect):
    rows = candles()
    if defect == 'short': rows.pop()
    elif defect == 'gap': rows[80][0] += watch.DAY_MS
    elif defect == 'duplicate': rows[80] = rows[79][:]
    elif defect == 'close_time': rows[-1][6] += 1
    elif defect == 'nan': rows[80][4] = 'NaN'
    elif defect == 'zero': rows[80][1] = '0'
    elif defect == 'ohlc': rows[80][2] = '1'
    elif defect == 'volume': rows[80][5] = '-1'
    with pytest.raises(ValueError):
        watch.validate_candles(rows, BOUNDARY)


def test_unknown_until_a_zero_then_known_and_matches_exit_target():
    rising = watch.validate_candles(candles(price=lambda day: 100 + (day // watch.DAY_MS) / 100), BOUNDARY)
    assert watch.signal(rising)['weight'] is None
    rows = candles()
    for i in range(300, 500):
        p = 100 + (i - 299) * 0.5
        if i > 460: p = 180 - (i - 461) * 0.5
        rows[i][1:5] = [str(p), str(p + 2), str(p - 2), str(p)]
    normalized = watch.validate_candles(rows, BOUNDARY)
    frame = pd.DataFrame(normalized, columns=['time', 'open', 'high', 'low', 'close', 'volume', 'end'])
    base = (frame.close > frame.close.rolling(200).mean()).astype(float)
    assert watch.signal(normalized)['weight'] == exit_target(frame, base, 'atr').iloc[-1]


def test_observe_public_idempotent_and_does_not_forge_missed_days(memory_root):
    tmp_path, files = memory_root
    current = [BOUNDARY]
    calls = []
    def handler(request):
        calls.append(request)
        assert request.method == 'GET' and request.url.path == '/api/v3/klines'
        assert request.url.params['interval'] == '1d' and request.url.params['limit'] == '500'
        assert int(request.url.params['endTime']) == int(current[0].timestamp() * 1000) - 1
        assert 'authorization' not in request.headers and 'x-mbx-apikey' not in request.headers
        return httpx.Response(200, json=candles(current[0]))
    with client(handler) as c:
        result = watch.observe(c, tmp_path, now=lambda: NOW, sleep=lambda _: None)
        assert watch.observe(c, tmp_path, now=lambda: NOW, sleep=lambda _: None) == result
        assert len(calls) == 3
        current[0] += timedelta(days=3)
        later = watch.observe(c, tmp_path, now=lambda: NOW + timedelta(days=3), sleep=lambda _: None)
    assert later['signal_date'] == '2026-12-16'
    assert set(result['signals']) == set(watch.SYMBOLS)
    assert all(v['weight'] == 0 for v in result['signals'].values())
    assert sorted(Path(p).name for p in files if Path(p).parent == tmp_path / 'signals') == ['2026-12-13.json', '2026-12-16.json']
    history = json.loads((tmp_path / 'history.json').read_text())
    assert all(len(history[s]) == 503 for s in watch.SYMBOLS)


def test_history_keeps_episode_beyond_rolling_window_and_rejects_gap_or_revision():
    old = {s: watch.validate_candles(candles(), BOUNDARY) for s in watch.SYMBOLS}
    next_boundary = BOUNDARY + timedelta(days=1)
    fresh = {s: watch.validate_candles(candles(next_boundary), next_boundary) for s in watch.SYMBOLS}
    merged = watch.merge_history(old, fresh, next_boundary)
    assert len(merged['SOLUSDT']) == 501 and merged['SOLUSDT'][0] == old['SOLUSDT'][0]
    fresh['SOLUSDT'][0][1] += 0.5
    with pytest.raises(ValueError, match='changed'):
        watch.merge_history(old, fresh, next_boundary)
    far = BOUNDARY + timedelta(days=501)
    fresh = {s: watch.validate_candles(candles(far), far) for s in watch.SYMBOLS}
    with pytest.raises(ValueError, match='gap'):
        watch.merge_history(old, fresh, far)


def test_bad_fetch_and_midnight_do_not_publish(memory_root):
    tmp_path, files = memory_root
    with client(lambda _: httpx.Response(200, json=candles()[:-1])) as c:
        with pytest.raises(ValueError):
            watch.observe(c, tmp_path, now=lambda: NOW, sleep=lambda _: None)
    times = iter([NOW, BOUNDARY + timedelta(days=1)])
    with client(lambda _: httpx.Response(200, json=candles())) as c:
        with pytest.raises(ValueError, match='day changed'):
            watch.observe(c, tmp_path, now=lambda: next(times), sleep=lambda _: None)
    assert not files


def test_status_and_no_credentials(memory_root, monkeypatch):
    tmp_path, _ = memory_root
    monkeypatch.setattr(watch, 'utc_now', lambda: NOW)
    watch.heartbeat(tmp_path, 'ok', '2026-12-13', {'SOLUSDT': {'weight': None}})
    assert json.loads((tmp_path / 'status.json').read_text()) == {
        'at': '2026-12-14T12:00:00Z', 'status': 'ok', 'signal_date': '2026-12-13',
        'signals': {'SOLUSDT': {'weight': None}}}
    with httpx.Client(base_url=watch.BASE_URL, headers={'X-MBX-APIKEY': 'forbidden'}, trust_env=False) as c:
        with pytest.raises(ValueError):
            watch.fetch_candles(c, 'SOLUSDT', BOUNDARY, sleep=lambda _: None)


def test_module_entrypoint_offline(monkeypatch):
    # Exercise -m semantics without the forbidden network or deployment directory.
    monkeypatch.setattr(sys, 'argv', ['scripts.watch_atr', '--help'])
    with pytest.raises(SystemExit) as exc:
        runpy.run_module('scripts.watch_atr', run_name='__main__')
    assert exc.value.code == 0

def test_first_valid_sma_flat_allows_next_day_entry():
    data = candles()
    for i in range(200, 500):
        price = 1000 + i
        data[i][1:5] = [str(price), str(price + 2), str(price - 2), str(price)]
    for i in range(200):
        data[i][1:5] = ['100', '102', '98', '100']
    assert watch.signal(watch.validate_candles(data, BOUNDARY))['weight'] == 1.0


def test_close_wakeup_and_retry():
    assert watch.next_delay(BOUNDARY - timedelta(seconds=1)) == 6
    assert watch.next_delay(BOUNDARY + timedelta(seconds=5), True) == 60
    assert watch.next_delay(NOW) == 300
    assert watch.next_delay(NOW, True) == 300
