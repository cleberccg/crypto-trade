"""Collect public Binance Spot klines (data.binance.vision), verify checksums, validate quality, update the catalog.

Public static files only: no credentials, no private endpoints, no production database. Incremental: immutable monthly
files are cached with their official SHA-256 checksum; only missing files are downloaded.

Usage: python -B scripts/collect_public_klines.py [--symbols BTCUSDT,ETHUSDT,BNBUSDT,SOLUSDT] [--timeframes 1d,4h,1h]
Output: data/historical/<SYMBOL>_<tf>.parquet (git-ignored) and docs/recovery/evidence/dataset_catalog.json
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
from pathlib import Path
import sys
import time
import urllib.error
import urllib.request
import zipfile

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research_protocol.data_quality import check_aggregation, check_candles, drop_exact_duplicates  # noqa: E402

BASE = "https://data.binance.vision/data/spot"
LISTING_START = {"BTCUSDT": (2017, 8), "ETHUSDT": (2017, 8), "BNBUSDT": (2017, 11), "SOLUSDT": (2020, 8)}
COLUMNS = ["open_time", "open", "high", "low", "close", "volume", "close_time", "quote_volume", "trades",
           "taker_buy_base", "taker_buy_quote", "ignore"]
DATA_DIR = ROOT / "data" / "historical"
CATALOG = ROOT / "docs" / "recovery" / "evidence" / "dataset_catalog.json"


def http_get(url: str) -> bytes | None:
    for attempt in range(4):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "cryptotrade-research/1.0"})
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            time.sleep(1 + attempt)
        except Exception:
            time.sleep(1 + attempt)
    raise RuntimeError(f"download failed: {url}")


def cached_zip(url: str, raw_dir: Path) -> bytes | None:
    name = url.rsplit("/", 1)[1]
    zip_path, sum_path = raw_dir / name, raw_dir / (name + ".CHECKSUM")
    if zip_path.exists() and sum_path.exists():
        data = zip_path.read_bytes()
        if hashlib.sha256(data).hexdigest() == sum_path.read_text().split()[0]:
            return data
    data = http_get(url)
    if data is None:
        return None
    checksum = http_get(url + ".CHECKSUM")
    if checksum is None or hashlib.sha256(data).hexdigest() != checksum.decode().split()[0]:
        raise RuntimeError(f"CHECKSUM_MISMATCH {url}")
    raw_dir.mkdir(parents=True, exist_ok=True)
    zip_path.write_bytes(data)
    sum_path.write_bytes(checksum)
    return data


def parse(data: bytes) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        with archive.open(archive.namelist()[0]) as handle:
            frame = pd.read_csv(handle, header=None, names=COLUMNS)
    opens = frame["open_time"].astype("int64")
    unit = opens.where(opens < 10**14, opens // 1000)       # microsecond timestamps (2025+) -> milliseconds
    frame.index = pd.to_datetime(unit, unit="ms", utc=True)
    frame.index.name = "open_time"
    return frame[["open", "high", "low", "close", "volume", "quote_volume", "trades", "taker_buy_base"]].astype("float64")


def month_range(start: tuple[int, int], end: datetime):
    year, month = start
    while (year, month) < (end.year, end.month):
        yield year, month
        month += 1
        if month == 13:
            year, month = year + 1, 1


def collect(symbol: str, timeframe: str, end: datetime) -> tuple[pd.DataFrame, dict]:
    raw_dir = DATA_DIR / "raw" / symbol / timeframe
    monthly = [f"{BASE}/monthly/klines/{symbol}/{timeframe}/{symbol}-{timeframe}-{y}-{m:02d}.zip" for y, m in month_range(LISTING_START[symbol], end)]
    daily = [f"{BASE}/daily/klines/{symbol}/{timeframe}/{symbol}-{timeframe}-{(end.replace(day=1) + timedelta(days=i)):%Y-%m-%d}.zip"
             for i in range((end - end.replace(day=1)).days + 1)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda u: (u, cached_zip(u, raw_dir)), monthly + daily))
    frames, missing = [], []
    for url, data in results:
        if data is None:
            missing.append(url.rsplit("/", 1)[1])
        else:
            frames.append(parse(data))
    frame = pd.concat(frames).sort_index()
    frame, identical, conflicting = drop_exact_duplicates(frame)
    provenance = {"files_used": len(frames), "files_missing_404": missing[:50], "files_missing_total": len(missing),
                  "exact_duplicates_dropped": identical, "conflicting_duplicates": conflicting}
    return frame, provenance


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", default="BTCUSDT,ETHUSDT,BNBUSDT,SOLUSDT")
    parser.add_argument("--timeframes", default="1d,4h,1h")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    end = (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)   # last complete UTC day
    expected_end = pd.Timestamp(end) + pd.Timedelta(days=1)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    catalog = json.loads(CATALOG.read_text(encoding="utf-8")) if CATALOG.exists() else {"datasets": {}}
    frames: dict[tuple[str, str], pd.DataFrame] = {}
    for symbol in args.symbols.split(","):
        for timeframe in args.timeframes.split(","):
            frame, provenance = collect(symbol, timeframe, end)
            report = check_candles(frame, symbol, timeframe, expected_end=expected_end)
            frame.to_parquet(DATA_DIR / f"{symbol}_{timeframe}.parquet")
            frames[(symbol, timeframe)] = frame
            key = f"{symbol}|{timeframe}"
            previous = catalog["datasets"].get(key, {})
            catalog["datasets"][key] = {
                "source": "data.binance.vision public spot klines (monthly + daily files, SHA-256 verified)",
                "exchange": "Binance Spot", "symbol": symbol, "timeframe": timeframe,
                "first_candle": report.first_candle, "last_candle": report.last_candle, "rows": report.rows,
                "gaps": {"count": len(report.gaps), "missing_bars": report.gap_bars_missing, "first_20": report.gaps[:20]},
                "collected_at": now.isoformat(), "sha256": report.sha256, "quality_flags": report.flags,
                "quality": {k: v for k, v in report.as_dict().items() if k not in ("gaps", "flags", "sha256")},
                "provenance": provenance,
                "limitations": ["float64 storage of 8-decimal prices/volumes", "no fills for missing bars (gaps preserved)",
                                "timestamps normalised to UTC; 2025+ microsecond files converted to milliseconds",
                                "exchange-published candles are not guaranteed free of upstream errors"],
                "usage_history": previous.get("usage_history", []),
            }
            print(key, report.rows, report.first_candle, report.last_candle, "gaps", len(report.gaps), report.flags, flush=True)
    for symbol in args.symbols.split(","):
        for fine, coarse in (("1h", "4h"), ("4h", "1d"), ("1h", "1d")):
            if (symbol, fine) in frames and (symbol, coarse) in frames:
                check = check_aggregation(frames[(symbol, fine)], frames[(symbol, coarse)], fine, coarse)
                catalog["datasets"][f"{symbol}|{coarse}"].setdefault("aggregation_checks", {})[f"from_{fine}"] = check
                print("agg", symbol, fine, "->", coarse, check, flush=True)
    CATALOG.parent.mkdir(parents=True, exist_ok=True)
    CATALOG.write_text(json.dumps(catalog, indent=1, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    main()
