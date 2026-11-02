"""One-shot, resumable Binance SPOT history maintenance; never runs strategies.

Canonical storage remains the existing candles table. No schema/bootstrap calls,
private endpoints, trading imports, or persistent duplicate candle files.
Only [2023-06-01, 2026-06-01) is read/written. Existing divergent values are
reported, NEVER silently overwritten. Research can use load_dev_series() to
obtain complete canonical aggregates rather than divergent legacy aggregates.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import requests
from sqlalchemy import inspect, text

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

HOLDOUT = pd.Timestamp("2026-06-01", tz="UTC")
START = pd.Timestamp("2023-06-01", tz="UTC")
SYMBOLS = ("SUI/USDT", "UNI/USDT", "SOL/USDT", "ETH/USDT", "NEAR/USDT", "BNB/USDT")
MINUTES = {"5m": 5, "15m": 15, "30m": 30, "1h": 60, "2h": 120, "4h": 240, "1d": 1440}
OHLCV = ["open", "high", "low", "close", "volume"]
REPORT = ROOT / "optimization/results/spot_history_maintenance.json"
AGG = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}


def bounds(start: Any, end: Any) -> tuple[pd.Timestamp, pd.Timestamp]:
    a, b = pd.Timestamp(start), pd.Timestamp(end)
    if a.tzinfo is None or b.tzinfo is None:
        raise ValueError("Explicit UTC-aware bounds required")
    a, b = a.tz_convert("UTC"), b.tz_convert("UTC")
    if not START <= a < b <= HOLDOUT:
        raise ValueError("DEV only: start >= 2023-06-01 and end <= 2026-06-01 (exclusive)")
    return a, b


def invalid_mask(frame: pd.DataFrame) -> pd.Series:
    finite = np.isfinite(frame[OHLCV].to_numpy(dtype=float)).all(axis=1)
    return pd.Series(~finite, index=frame.index) | (frame[["open", "high", "low", "close"]] <= 0).any(axis=1) | (frame.volume < 0) | (frame.high < frame[["open", "close", "low"]].max(axis=1)) | (frame.low > frame[["open", "close", "high"]].min(axis=1))


def validate_source(frame: pd.DataFrame, start: Any, end: Any) -> None:
    a, b = bounds(start, end)
    if not isinstance(frame.index, pd.DatetimeIndex) or frame.index.tz is None:
        raise ValueError("Source index must be timezone-aware")
    if frame.index.has_duplicates or not frame.index.is_monotonic_increasing:
        raise ValueError("Duplicated or unordered source timestamps")
    if ((frame.index < a) | (frame.index >= b) | (frame.index.as_unit("ns").asi8 % pd.Timedelta(minutes=5).value != 0)).any():
        raise ValueError("Source timestamp outside DEV bounds or 5m grid")
    if invalid_mask(frame).any():
        raise ValueError("Invalid source OHLCV")


def aggregate_complete(frame: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """UTC epoch-aligned, unique, valid and strictly complete 5m groups only."""
    if timeframe not in MINUTES:
        raise ValueError(timeframe)
    if frame.empty:
        return frame[OHLCV].copy()
    validate_source(frame, START, HOLDOUT)
    if timeframe == "5m":
        return frame[OHLCV].copy()
    rule = f"{MINUTES[timeframe]}min"
    groups = frame.resample(rule, origin="epoch", label="left", closed="left")
    result = groups.agg(AGG)
    counts = groups.size()
    return result.loc[counts == MINUTES[timeframe] // 5, OHLCV]


def read_frame(engine: Any, symbol: str, timeframe: str, start: Any, end: Any) -> pd.DataFrame:
    a, b = bounds(start, end)
    # MariaDB's text protocol rounds FLOAT output to ~6 significant digits.
    # CAST reveals the actual stored binary32 value (no schema/data change).
    fields = ",".join(f"CAST({column} AS DOUBLE) AS {column}" for column in OHLCV) if engine.dialect.name == "mysql" else ",".join(OHLCV)
    query = text(f"SELECT open_time,{fields} FROM candles WHERE symbol=:s AND timeframe=:tf AND open_time>=:a AND open_time<:b ORDER BY open_time")
    with engine.connect() as conn:
        rows = conn.execute(query, {"s": symbol, "tf": timeframe, "a": a.tz_localize(None).to_pydatetime(), "b": b.tz_localize(None).to_pydatetime()}).all()
    frame = pd.DataFrame(rows, columns=["open_time", *OHLCV])
    frame.index = pd.DatetimeIndex(pd.to_datetime(frame.pop("open_time"), utc=True), name="open_time")
    return frame.astype(float)


def load_dev_series(engine: Any, symbol: str, timeframe: str, start: Any = START, end: Any = HOLDOUT) -> pd.DataFrame:
    """Safe exploratory entrypoint: reads only DEV 5m; derives, never trusts legacy aggregates."""
    a, b = bounds(start, end)
    base = read_frame(engine, symbol, "5m", a, b)
    return aggregate_complete(base, timeframe)


def ranges(index: pd.DatetimeIndex, minutes: int) -> list[dict[str, Any]]:
    if index.empty:
        return []
    starts = [0, *list(np.flatnonzero(np.diff(index.as_unit("ns").asi8) != pd.Timedelta(minutes=minutes).value) + 1)]
    ends = [*(i - 1 for i in starts[1:]), len(index) - 1]
    return [{"start": str(index[a]), "last_open": str(index[b]), "candles": b - a + 1} for a, b in zip(starts, ends)]


def audit(frame: pd.DataFrame, timeframe: str, start: Any, end: Any) -> dict[str, Any]:
    a, b = bounds(start, end)
    minutes = MINUTES[timeframe]
    step = pd.Timedelta(minutes=minutes)
    expected = pd.date_range(a.ceil(step), b - step, freq=step)
    missing = expected.difference(frame.index)
    valid = frame.loc[~invalid_mask(frame)]
    # Warmup resets after EVERY gap, not just at the first candle.
    lengths = [r["candles"] for r in ranges(valid.index, minutes)]
    usable = sum(max(0, length - 220) for length in lengths)
    normalized = frame[OHLCV].copy()
    normalized.index = normalized.index.as_unit("ns")
    digest = hashlib.sha256(pd.util.hash_pandas_object(normalized, index=True).to_numpy().tobytes()).hexdigest()
    return {"first": str(frame.index.min()) if len(frame) else None, "last": str(frame.index.max()) if len(frame) else None,
            "stored": len(frame), "expected": len(expected), "missing": len(missing), "gap_ranges": ranges(missing, minutes),
            "duplicates": int(frame.index.duplicated().sum()), "out_of_order": int((np.diff(frame.index.as_unit("ns").asi8) < 0).sum()),
            "off_grid": int((frame.index.as_unit("ns").asi8 % step.value != 0).sum()), "invalid_ohlcv": int(invalid_mask(frame).sum()),
            "negative_volume": int((frame.volume < 0).sum()), "incomplete": int((frame.index + step > b).sum()),
            "warmup_bars_per_contiguous_segment": 220, "effective_dev_candles": usable,
            "effective_dev_days": usable * minutes / 1440, "sha256": digest, "dataframe_bytes": int(frame.memory_usage(index=True, deep=True).sum())}


def compare(canonical: pd.DataFrame, stored: pd.DataFrame) -> dict[str, Any]:
    common = canonical.index.intersection(stored.index)
    # MySQL FLOAT columns are single precision; distinguish representation error
    # from substantive divergence. Do not rewrite even substantive divergences.
    left, right = canonical.loc[common, OHLCV], stored.loc[common, OHLCV]
    equal = np.isclose(left.to_numpy(), right.to_numpy(), rtol=2e-6, atol=1e-7)
    bad = ~equal.all(axis=1)
    examples = []
    for stamp in common[bad][:20]:
        examples.append({"open_time": str(stamp), "canonical": left.loc[stamp].to_dict(), "stored": right.loc[stamp].to_dict()})
    return {"compared": len(common), "divergent": int(bad.sum()), "examples": examples,
            "policy": "PRESERVED_LEGACY_USE_LOAD_DEV_SERIES", "rtol": 2e-6, "atol": 1e-7}


class PublicSource:
    """Sequential public requests, bounded backoff, Retry-After and weight headroom."""

    def __init__(self) -> None:
        self.session = requests.Session()
        self.requests = 0
        self.bytes = 0
        self.sources: list[dict[str, Any]] = []

    def get(self, url: str, params: dict[str, Any] | None = None) -> requests.Response:
        for attempt in range(6):
            time.sleep(0.3 if "api.binance.com" in url else 0.1)
            try:
                response = self.session.get(url, params=params, timeout=(10, 90))
                self.requests += 1
                self.bytes += len(response.content)
                if response.status_code in (418, 429):
                    delay = min(3600, max(float(response.headers.get("Retry-After", "60")), 2 ** attempt))
                    time.sleep(delay)
                    continue
                if response.status_code >= 500:
                    response.raise_for_status()
                response.raise_for_status()
                if int(response.headers.get("X-MBX-USED-WEIGHT-1M", "0")) >= 1000:
                    time.sleep(60)
                return response
            except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as exc:
                if isinstance(exc, requests.HTTPError) and exc.response is not None and exc.response.status_code < 500:
                    raise
                if attempt == 5:
                    raise
                time.sleep(min(60, 2 ** attempt))
        raise RuntimeError("Public endpoint retry budget exhausted")

    def page(self, symbol: str, start_ms: int, end_ms: int, limit: int = 1000) -> list[Any]:
        # Reject holdout BEFORE the HTTP request, including raw integer entrypoints.
        if start_ms < 0 or end_ms >= HOLDOUT.value // 1_000_000 or start_ms > end_ms:
            raise ValueError("Public request crosses holdout")
        return self.get("https://api.binance.com/api/v3/klines", {"symbol": symbol.replace("/", ""), "interval": "5m", "startTime": start_ms, "endTime": end_ms, "limit": limit}).json()

    def rest(self, symbol: str, start: Any, end: Any) -> pd.DataFrame:
        a, b = bounds(start, end)
        cursor, end_ms = a.value // 1_000_000, b.value // 1_000_000 - 1
        rows = []
        while cursor <= end_ms:
            batch = self.page(symbol, cursor, end_ms)
            if not batch:
                break
            times = [int(row[0]) for row in batch]
            if times != sorted(set(times)) or times[0] < cursor or times[-1] > end_ms:
                raise ValueError("Invalid REST pagination")
            rows.extend(batch)
            cursor = times[-1] + 300_000
            # A partial page is NOT proof of end-of-history; continue until empty.
        result = parse_rows(rows, "ms")
        validate_source(result, a, b)
        return result

    def month(self, symbol: str, start: Any, end: Any) -> pd.DataFrame:
        a, b = bounds(start, end)
        if a.day != 1 or a != a.normalize() or b != a + pd.offsets.MonthBegin(1):
            raise ValueError("Archives must be whole DEV months")
        raw = symbol.replace("/", "")
        url = f"https://data.binance.vision/data/spot/monthly/klines/{raw}/5m/{raw}-5m-{a:%Y-%m}.zip"
        checksum = self.get(url + ".CHECKSUM").text.split()[0]
        content = self.get(url).content
        actual = hashlib.sha256(content).hexdigest()
        if actual != checksum:
            raise ValueError("Official archive checksum mismatch")
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = archive.namelist()
            if len(names) != 1 or not names[0].endswith(".csv"):
                raise ValueError("Unexpected archive members")
            rows = pd.read_csv(archive.open(names[0]), header=None).values.tolist()
        unit = "us" if a >= pd.Timestamp("2025-01-01", tz="UTC") else "ms"
        result = parse_rows(rows, unit)
        validate_source(result, a, b)
        self.sources.append({"url": url, "sha256": actual, "candles": len(result), "timestamp_unit": unit})
        return result


def parse_rows(rows: list[Any], unit: str) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=OHLCV, index=pd.DatetimeIndex([], tz="UTC", name="open_time")).astype(float)
    raw = pd.DataFrame(rows)
    index = pd.DatetimeIndex(pd.to_datetime(raw[0].astype("int64"), unit=unit, utc=True), name="open_time")
    close = pd.to_datetime(raw[6].astype("int64"), unit=unit, utc=True)
    epsilon = pd.Timedelta(microseconds=1) if unit == "us" else pd.Timedelta(milliseconds=1)
    if not (pd.DatetimeIndex(close) == index + pd.Timedelta(minutes=5) - epsilon).all():
        raise ValueError("Invalid official close_time / interval")
    return pd.DataFrame(raw[[1, 2, 3, 4, 5]].to_numpy(dtype=float), index=index, columns=OHLCV)


def insert_missing(engine: Any, symbol: str, timeframe: str, frame: pd.DataFrame) -> int:
    """Short transactions; preserve existing values and the existing unique key."""
    from database.models import Candle
    validate = aggregate_complete(frame, "5m") if timeframe == "5m" else frame
    if len(validate) != len(frame):
        raise ValueError("Unexpected source rows")
    if frame.empty:
        return 0
    if frame.index.min() < START or (frame.index + pd.Timedelta(minutes=MINUTES[timeframe]) > HOLDOUT).any():
        raise ValueError("Persistence outside DEV")
    inserted = 0
    for offset in range(0, len(frame), 1000):
        batch = frame.iloc[offset:offset + 1000]
        existing = read_frame(engine, symbol, timeframe, batch.index.min(), min(HOLDOUT, batch.index.max() + pd.Timedelta(minutes=MINUTES[timeframe])))
        batch = batch.loc[~batch.index.isin(existing.index)]
        records = [{"symbol": symbol, "timeframe": timeframe, "open_time": stamp.tz_localize(None).to_pydatetime(),
                    "close_time": (stamp + pd.Timedelta(minutes=MINUTES[timeframe]) - pd.Timedelta(milliseconds=1)).tz_localize(None).to_pydatetime(),
                    **{key: float(row[key]) for key in OHLCV}} for stamp, row in batch.iterrows()]
        if records:
            with engine.begin() as conn:
                conn.execute(Candle.__table__.insert(), records)
            inserted += len(records)
    return inserted


def save(report: dict[str, Any]) -> None:
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    temporary = REPORT.with_suffix(".json.tmp")
    try:
        temporary.write_text(json.dumps(report, indent=2, default=str, allow_nan=False), encoding="utf-8")
        temporary.replace(REPORT)
    finally:
        temporary.unlink(missing_ok=True)


def repair_generated_aggregates(engine: Any, symbol: str, timeframe: str, canonical: pd.DataFrame, persisted: pd.DataFrame, initial_existing: int) -> list[dict[str, Any]]:
    """Only task-created series (empty before task); exact old/new audit trail."""
    if initial_existing != 0 or timeframe == "5m":
        return []
    common = canonical.index.intersection(persisted.index)
    equal = np.isclose(canonical.loc[common, OHLCV], persisted.loc[common, OHLCV], rtol=2e-6, atol=1e-7).all(axis=1)
    changes = []
    statement = text("UPDATE candles SET open=:o,high=:h,low=:l,close=:c,volume=:v WHERE symbol=:s AND timeframe=:tf AND open_time=:t")
    for stamp in common[~equal]:
        if stamp < START or stamp + pd.Timedelta(minutes=MINUTES[timeframe]) > HOLDOUT:
            raise ValueError("Repair outside DEV")
        old, new = persisted.loc[stamp], canonical.loc[stamp]
        changes.append({"symbol": symbol, "timeframe": timeframe, "open_time": str(stamp), "before": old.to_dict(), "after": new.to_dict(),
                        "reason": "TASK_CREATED_AGGREGATE_REBUILT_FROM_ACTUAL_FLOAT_VALUES_VIA_CAST_DOUBLE"})
    # Caller persists the full audit trail BEFORE any update (write-ahead log).
    return changes


def run(mode: str) -> int:
    from database.connection import get_db
    engine = get_db().engine
    report = json.loads(REPORT.read_text(encoding="utf-8")) if REPORT.exists() else {}
    report.setdefault("contract", {"market": "BINANCE_SPOT", "start": str(START), "end_exclusive": str(HOLDOUT),
                                  "holdout": "NOT_COLLECTED_NOT_QUERIED", "warmup": "220 bars per contiguous segment; SMA200 + slope20 conservative assumption",
                                  "existing_provenance": "Legacy table has no per-row source; REST samples verify monthly points, NOT all historical prices",
                                  "storage": "Existing candles table only; no migrations; legacy conflicts preserved",
                                  "safe_research_entrypoint": "scripts.maintain_spot_history.load_dev_series"})
    report.setdefault("symbols", {})
    report["status"] = "RUNNING"
    report["mode"] = mode
    source = PublicSource()
    begun = time.monotonic()
    previous_fingerprints = {s: {tf: x["canonical"]["sha256"] for tf, x in e.get("timeframes", {}).items()} for s, e in report["symbols"].items()}
    run_inserts = 0
    lock = engine.connect()
    try:
        if engine.dialect.name == "mysql":
            if lock.execute(text("SELECT GET_LOCK('spot_history_dev_maintenance',0)")).scalar() != 1:
                raise RuntimeError("Another maintenance process holds the lock")
        report["indexes"] = inspect(engine).get_indexes("candles")
        for symbol in SYMBOLS:
            print(f"{symbol} START {mode}", flush=True)
            entry = report["symbols"].setdefault(symbol, {"months": {}})
            read_started = time.monotonic()
            base = read_frame(engine, symbol, "5m", START, HOLDOUT)
            entry.setdefault("initial_5m", audit(base, "5m", START, HOLDOUT))
            entry["read_5m_seconds"] = time.monotonic() - read_started
            if mode == "collect":
                listing = source.page(symbol, 0, int(HOLDOUT.timestamp() * 1000) - 1, 1)
                if not listing:
                    raise RuntimeError(f"No official listing data: {symbol}")
                entry["official_first_open"] = str(pd.Timestamp(int(listing[0][0]), unit="ms", tz="UTC"))
                months = pd.date_range(START, HOLDOUT, freq="MS", inclusive="left")
                for a in months:
                    b = a + pd.offsets.MonthBegin(1)
                    expected = pd.date_range(max(a, pd.Timestamp(entry["official_first_open"]).ceil("5min")), b, freq="5min", inclusive="left")
                    stored = read_frame(engine, symbol, "5m", a, b)
                    missing = expected.difference(stored.index)
                    checkpoint = entry["months"].setdefault(f"{a:%Y-%m}", {})
                    checkpoint.setdefault("initial_missing", len(missing))
                    if invalid_mask(stored).any():
                        raise ValueError(f"Invalid existing OHLCV {symbol} {a}; preserve for explicit logged repair")
                    if len(missing):
                        if len(missing) > 100:
                            try:
                                fetched = source.month(symbol, a, b)
                            except requests.HTTPError as exc:
                                if exc.response is None or exc.response.status_code != 404:
                                    raise
                                fetched = source.rest(symbol, a, b)
                        else:
                            pieces = [source.rest(symbol, pd.Timestamp(r["start"]), pd.Timestamp(r["last_open"]) + pd.Timedelta(minutes=5)) for r in ranges(missing, 5)]
                            fetched = pd.concat(pieces).sort_index()
                        conflict = compare(fetched, stored)
                        checkpoint["official_overlap"] = conflict
                        checkpoint["downloaded_rows"] = checkpoint.get("downloaded_rows", 0) + len(fetched)
                        new = fetched.loc[fetched.index.isin(missing)]
                        inserted_base = insert_missing(engine, symbol, "5m", new)
                        run_inserts += inserted_base
                        checkpoint["inserted"] = checkpoint.get("inserted", 0) + inserted_base
                    # One official point per month verifies provenance without redownloading intact history.
                    if (not checkpoint.get("source_sample") or checkpoint.get("read_precision") != "DOUBLE") and len(stored):
                        sample_start = stored.index[len(stored) // 2]
                        sample = source.rest(symbol, sample_start, sample_start + pd.Timedelta(minutes=5))
                        checkpoint["source_sample"] = {"timestamp": str(sample_start), **compare(sample, stored)}
                        checkpoint["read_precision"] = "DOUBLE"
                    final_month = read_frame(engine, symbol, "5m", a, b)
                    checkpoint["remaining_missing"] = len(expected.difference(final_month.index))
                    checkpoint["status"] = "COMPLETE" if not checkpoint["remaining_missing"] else "OFFICIAL_GAPS"
                    report["source_archives"] = report.get("source_archives", []) + source.sources
                    source.sources.clear()
                    save(report)
                    print(f"{symbol} {a:%Y-%m} missing={len(missing)} remaining={checkpoint['remaining_missing']}", flush=True)
            base = read_frame(engine, symbol, "5m", START, HOLDOUT)
            validate_source(base, START, HOLDOUT)
            entry["final_5m"] = audit(base, "5m", START, HOLDOUT)
            entry["downloaded_5m"] = sum(m.get("downloaded_rows", 0) for m in entry["months"].values())
            entry["inserted_5m"] = entry["final_5m"]["stored"] - entry["initial_5m"]["stored"]
            entry["reused_5m"] = entry["initial_5m"]["stored"]
            previous_frames = entry.get("timeframes", {})
            entry["timeframes"] = {}
            for tf in MINUTES:
                canonical = aggregate_complete(base, tf)
                persisted = read_frame(engine, symbol, tf, START, HOLDOUT)
                before = compare(canonical, persisted)
                previous_item = previous_frames.get(tf, {})
                initial_existing = previous_item.get("initial_existing", previous_item.get("existing_reused", len(persisted)))
                corrections = repair_generated_aggregates(engine, symbol, tf, canonical, persisted, initial_existing) if mode == "collect" else []
                if corrections:
                    report.setdefault("explicit_corrections", []).extend(corrections)
                    save(report)
                    statement = text("UPDATE candles SET open=:o,high=:h,low=:l,close=:c,volume=:v WHERE symbol=:s AND timeframe=:tf AND open_time=:t")
                    for offset in range(0, len(corrections), 500):
                        records = [{"s": symbol, "tf": tf, "t": pd.Timestamp(x["open_time"]).tz_localize(None).to_pydatetime(), **dict(zip(("o", "h", "l", "c", "v"), (x["after"][k] for k in OHLCV)))} for x in corrections[offset:offset + 500]]
                        with engine.begin() as conn:
                            conn.execute(statement, records)
                inserted = insert_missing(engine, symbol, tf, canonical) if mode == "collect" and tf != "5m" else 0
                run_inserts += inserted
                after = read_frame(engine, symbol, tf, START, HOLDOUT)
                item = {"canonical": audit(canonical, tf, START, HOLDOUT), "persisted": audit(after, tf, START, HOLDOUT),
                        "existing_reused": len(persisted), "inserted_this_run": inserted, "comparison_before": before, "comparison": compare(canonical, after),
                        "legacy_without_complete_source": len(after.index.difference(canonical.index)),
                        "reproduction_identical": canonical.equals(aggregate_complete(base.copy(), tf))}
                item["initial_existing"] = initial_existing
                item["inserted_total"] = len(after) - item["initial_existing"]
                prior_hash = previous_fingerprints.get(symbol, {}).get(tf)
                item["previous_fingerprint_equal"] = prior_hash == item["canonical"]["sha256"] if prior_hash else None
                entry["timeframes"][tf] = item
                print(f"{symbol} {tf} canonical={len(canonical)} inserted={inserted} divergent={before['divergent']}", flush=True)
            entry["logical_ohlcv_bytes"] = sum(x["persisted"]["dataframe_bytes"] for x in entry["timeframes"].values())
            save(report)
        with engine.connect() as conn:
            fields = ",".join(f"CAST({column} AS DOUBLE) AS {column}" for column in OHLCV)
            report["query_plans"] = {symbol: [dict(r) for r in conn.execute(text(f"EXPLAIN SELECT open_time,{fields} FROM candles WHERE symbol=:s AND timeframe='5m' AND open_time>='2023-06-01' AND open_time<'2026-06-01' ORDER BY open_time"), {"s": symbol}).mappings()] for symbol in SYMBOLS}
            report["table_size"] = [dict(r) for r in conn.execute(text("SELECT table_name,table_rows,data_length,index_length FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name='candles'")).mappings()]
        report["duration_seconds"] = time.monotonic() - begun
        report["public_requests_this_run"] = source.requests
        report["public_download_bytes_this_run"] = source.bytes
        report["inserted_this_run"] = run_inserts
        report["read_precision"] = "CAST_FLOAT_AS_DOUBLE_NO_SCHEMA_CHANGE"
        report["status"] = "COMPLETED_WITH_PRESERVED_LEGACY_CONFLICTS" if any(x["comparison"]["divergent"] or x["legacy_without_complete_source"] for e in report["symbols"].values() for x in e["timeframes"].values()) else "COMPLETED"
        if mode == "audit":
            report["audit_reproduction"] = {"zero_network_requests": source.requests == 0, "zero_inserts": True}
        save(report)
        return 0
    except BaseException as exc:
        report["status"] = "INTERRUPTED_OR_FAILED"
        report["error"] = f"{type(exc).__name__}: {exc}"
        save(report)
        raise
    finally:
        source.session.close()
        if engine.dialect.name == "mysql":
            lock.execute(text("SELECT RELEASE_LOCK('spot_history_dev_maintenance')"))
        lock.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["collect", "audit"], default="audit")
    args = parser.parse_args()
    raise SystemExit(run(args.mode))