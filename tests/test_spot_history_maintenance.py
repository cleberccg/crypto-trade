"""Offline permanent regression tests; no trading, production writes or network."""
import hashlib
import io
import zipfile
from unittest.mock import MagicMock, Mock

import pandas as pd
import pytest
import requests
from sqlalchemy import create_engine

from scripts import maintain_spot_history as history


def frame(n=288, start="2023-06-01"):
    index = pd.date_range(start, periods=n, freq="5min", tz="UTC", name="open_time")
    return pd.DataFrame([[10., 13., 9., 12., float(i + 1)] for i in range(n)], index=index, columns=history.OHLCV)


@pytest.mark.parametrize("tf,count", [("5m", 288), ("15m", 96), ("30m", 48), ("1h", 24), ("2h", 12), ("4h", 6), ("1d", 1)])
def test_complete_utc_ohlcv(tf, count):
    base = frame()
    result = history.aggregate_complete(base, tf)
    assert len(result) == count
    assert result.volume.sum() == base.volume.sum()
    assert result.iloc[0].open == 10
    assert result.iloc[0].high == 13
    assert result.iloc[0].low == 9
    assert result.iloc[-1].close == 12
    pd.testing.assert_frame_equal(result, history.aggregate_complete(base.copy(), tf))


@pytest.mark.parametrize("tf", ["15m", "30m", "1h", "2h", "4h", "1d"])
def test_missing_constituent_removes_whole_bin(tf):
    complete = history.aggregate_complete(frame(), tf)
    result = history.aggregate_complete(frame().drop(frame().index[1]), tf)
    assert len(result) == len(complete) - 1
    assert complete.index[0] not in result.index


def test_partial_first_and_last_bins_removed():
    result = history.aggregate_complete(frame(49).iloc[1:], "2h")
    assert list(result.index) == [pd.Timestamp("2023-06-01 02:00", tz="UTC")]


@pytest.mark.parametrize("kind", ["duplicate", "unordered", "off_grid", "nan", "negative", "ohlc", "holdout"])
def test_invalid_source_fails_closed(kind):
    base = frame(3)
    if kind == "duplicate":
        base = pd.concat([base, base.iloc[:1]])
    elif kind == "unordered":
        base = base.iloc[::-1]
    elif kind == "off_grid":
        base.index += pd.Timedelta(seconds=1)
    elif kind == "nan":
        base.iloc[0, 0] = float("nan")
    elif kind == "negative":
        base.iloc[0, 4] = -1
    elif kind == "ohlc":
        base.iloc[0, 0] = 100
    else:
        base.index = pd.date_range(history.HOLDOUT, periods=3, freq="5min")
    with pytest.raises(ValueError):
        history.aggregate_complete(base, "15m")


def row(stamp, unit="ms"):
    divisor = 1000 if unit == "us" else 1_000_000
    opened = pd.Timestamp(stamp).value // divisor
    step = 300_000_000 if unit == "us" else 300_000
    return [opened, "10", "13", "9", "12", "20", opened + step - 1, 0, 0, 0, 0, 0]


def test_partial_pagination_continues_without_losses(monkeypatch):
    source = history.PublicSource()
    a = history.START
    batches = [[row(a)], [row(a + pd.Timedelta(minutes=5))], []]
    calls = []

    def page(symbol, cursor, end):
        calls.append(cursor)
        return batches.pop(0)

    monkeypatch.setattr(source, "page", page)
    result = source.rest("UNI/USDT", a, a + pd.Timedelta(minutes=15))
    assert len(result) == 2
    assert calls == [a.value // 1_000_000 + x for x in (0, 300_000, 600_000)]


def test_holdout_rejected_before_network(monkeypatch):
    source = history.PublicSource()
    monkeypatch.setattr(source, "get", lambda *a, **k: pytest.fail("Holdout network access"))
    with pytest.raises(ValueError):
        source.rest("UNI/USDT", history.START, history.HOLDOUT + pd.Timedelta(minutes=5))
    with pytest.raises(ValueError):
        source.page("UNI/USDT", 0, history.HOLDOUT.value // 1_000_000)
    with pytest.raises(ValueError):
        history.load_dev_series(None, "UNI/USDT", "1h", history.START, history.HOLDOUT + pd.Timedelta(days=1))


def test_retry_after_rate_limit_and_backoff(monkeypatch):
    source = history.PublicSource()
    limited = requests.Response()
    limited.status_code = 429
    limited._content = b"limited"
    limited.headers["Retry-After"] = "2"
    good = requests.Response()
    good.status_code = 200
    good._content = b"[]"
    monkeypatch.setattr(source.session, "get", Mock(side_effect=[requests.Timeout(), limited, good]))
    delays = []
    monkeypatch.setattr(history.time, "sleep", delays.append)
    assert source.get("https://api.binance.com/api/v3/klines") is good
    assert 1 in delays and 2 in delays


@pytest.mark.parametrize("unit,start", [("ms", "2023-06-01T00:00Z"), ("us", "2025-01-01T00:00Z")])
def test_official_archive_checksum_and_timestamp_units(monkeypatch, unit, start):
    source = history.PublicSource()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("x.csv", ",".join(map(str, row(start, unit))) + "\n")
    content = buffer.getvalue()
    checksum = hashlib.sha256(content).hexdigest()
    responses = [Mock(text=checksum + "  x.zip"), Mock(content=content)]
    monkeypatch.setattr(source, "get", lambda *a, **k: responses.pop(0))
    a = pd.Timestamp(start)
    result = source.month("UNI/USDT", a, a + pd.offsets.MonthBegin(1))
    assert result.index[0] == a
    assert source.sources[0]["sha256"] == checksum


def test_bad_checksum_fails_before_parse(monkeypatch):
    source = history.PublicSource()
    responses = [Mock(text="0" * 64), Mock(content=b"bad zip")]
    monkeypatch.setattr(source, "get", lambda *a, **k: responses.pop(0))
    with pytest.raises(ValueError, match="checksum"):
        source.month("UNI/USDT", history.START, history.START + pd.offsets.MonthBegin(1))


def test_idempotent_resume_preserves_divergence_and_research_uses_base():
    from database.models import Candle
    engine = create_engine("sqlite://")
    Candle.__table__.create(engine)
    base = frame(6)
    assert history.insert_missing(engine, "UNI/USDT", "5m", base.iloc[:3]) == 3
    # Simulated interruption: new invocation discovers the committed checkpoint.
    assert history.insert_missing(engine, "UNI/USDT", "5m", base) == 3
    assert history.insert_missing(engine, "UNI/USDT", "5m", base) == 0
    conflicting = base.copy()
    conflicting["close"] = 11
    assert history.insert_missing(engine, "UNI/USDT", "5m", conflicting) == 0
    stored = history.read_frame(engine, "UNI/USDT", "5m", history.START, history.HOLDOUT)
    assert (stored.close == 12).all()
    assert history.compare(conflicting, stored)["divergent"] == 6
    pd.testing.assert_frame_equal(history.load_dev_series(engine, "UNI/USDT", "15m"), history.aggregate_complete(base, "15m"), check_freq=False)


def test_warmup_restarts_after_gaps():
    base = frame(501).drop(frame(501).index[250])
    report = history.audit(base, "5m", history.START, history.START + pd.Timedelta(minutes=501 * 5))
    assert report["missing"] == 1
    assert report["effective_dev_candles"] == 60


def test_mariadb_reads_actual_float_precision_without_changing_storage():
    engine = MagicMock()
    engine.dialect.name = "mysql"
    conn = engine.connect.return_value.__enter__.return_value
    conn.execute.return_value.all.return_value = []
    history.read_frame(engine, "SUI/USDT", "5m", history.START, history.HOLDOUT)
    query = str(conn.execute.call_args.args[0])
    assert "CAST(volume AS DOUBLE) AS volume" in query
    assert "open_time<:b" in query


def test_invalid_official_close_time_rejected():
    official = row(history.START)
    official[6] += 1
    with pytest.raises(ValueError, match="close_time"):
        history.parse_rows([official], "ms")


def test_fingerprint_independent_of_pandas_datetime_resolution():
    base = frame(3)
    same = base.copy()
    same.index = same.index.as_unit("us")
    end = history.START + pd.Timedelta(minutes=15)
    assert history.audit(base, "5m", history.START, end)["sha256"] == history.audit(same, "5m", history.START, end)["sha256"]


def test_correction_log_only_for_task_created_aggregates():
    canonical = history.aggregate_complete(frame(6), "15m")
    altered = canonical.copy()
    altered["volume"] = 1
    assert history.repair_generated_aggregates(None, "UNI/USDT", "15m", canonical, altered, 2) == []
    assert history.repair_generated_aggregates(None, "UNI/USDT", "5m", canonical, altered, 0) == []
    changes = history.repair_generated_aggregates(None, "UNI/USDT", "15m", canonical, altered, 0)
    assert len(changes) == 2
    assert changes[0]["before"]["volume"] == 1
    assert changes[0]["after"]["volume"] == 6