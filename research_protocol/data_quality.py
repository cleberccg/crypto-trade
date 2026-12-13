"""Candle quality checks. Pure functions: nothing is repaired or filled silently; every problem is reported."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from typing import Any

import numpy as np
import pandas as pd

TIMEFRAME_DELTA = {"1m": pd.Timedelta(minutes=1), "5m": pd.Timedelta(minutes=5), "15m": pd.Timedelta(minutes=15),
                   "1h": pd.Timedelta(hours=1), "4h": pd.Timedelta(hours=4), "1d": pd.Timedelta(days=1)}


@dataclass
class QualityReport:
    symbol: str
    timeframe: str
    rows: int
    first_candle: str | None
    last_candle: str | None
    duplicates_identical: int
    duplicates_conflicting: int
    monotonic: bool
    timezone_aware_utc: bool
    off_grid_timestamps: int
    ohlc_violations: int
    invalid_volume: int
    nonpositive_prices: int
    gaps: list[dict[str, Any]]
    gap_bars_missing: int
    sha256: str
    flags: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.flags

    def as_dict(self) -> dict[str, Any]:
        return {**self.__dict__, "ok": self.ok}


def dataset_hash(frame: pd.DataFrame) -> str:
    digest = hashlib.sha256()
    digest.update(np.ascontiguousarray(frame.index.as_unit("ns").asi8).tobytes())
    digest.update(np.ascontiguousarray(frame[["open", "high", "low", "close", "volume"]].to_numpy(dtype="float64")).tobytes())
    return digest.hexdigest()


def drop_exact_duplicates(frame: pd.DataFrame) -> tuple[pd.DataFrame, int, int]:
    """Remove only byte-identical duplicate rows. Returns (frame, identical_dropped, conflicting_remaining)."""
    duplicated = frame.index.duplicated(keep=False)
    if not duplicated.any():
        return frame, 0, 0
    full_dup = frame.duplicated(keep="first") & frame.index.duplicated(keep="first")
    conflicting = int((frame.index.duplicated(keep="first") & ~full_dup).sum())
    return frame[~full_dup], int(full_dup.sum()), conflicting


def check_candles(frame: pd.DataFrame, symbol: str, timeframe: str, *, expected_end: pd.Timestamp | None = None) -> QualityReport:
    step = TIMEFRAME_DELTA[timeframe]
    flags: list[str] = []
    tz_ok = isinstance(frame.index, pd.DatetimeIndex) and frame.index.tz is not None and str(frame.index.tz) == "UTC"
    if not tz_ok:
        flags.append("TIMEZONE_NOT_UTC")
    monotonic = bool(frame.index.is_monotonic_increasing)
    if not monotonic:
        flags.append("NOT_MONOTONIC")
    dup_identical = dup_conflicting = 0
    clean = frame
    if frame.index.has_duplicates:
        clean, dup_identical, dup_conflicting = drop_exact_duplicates(frame)
        flags.append("DUPLICATE_TIMESTAMPS")
        if dup_conflicting:
            flags.append("CONFLICTING_DUPLICATES")
    clean = clean.sort_index()
    off_grid = int(((clean.index.as_unit("ns").asi8 % step.value) != 0).sum()) if tz_ok and len(clean) else 0
    if off_grid:
        flags.append("OFF_GRID_TIMESTAMPS")
    ohlc = clean[["open", "high", "low", "close"]]
    nonpositive = int((ohlc <= 0).any(axis=1).sum()) + int(ohlc.isna().any(axis=1).sum())
    violations = int(((clean["high"] < clean[["open", "close", "low"]].max(axis=1)) | (clean["low"] > clean[["open", "close", "high"]].min(axis=1))).sum())
    bad_volume = int(((clean["volume"] < 0) | clean["volume"].isna()).sum())
    for name, count in (("NONPOSITIVE_OR_MISSING_PRICES", nonpositive), ("OHLC_INCONSISTENT", violations), ("INVALID_VOLUME", bad_volume)):
        if count:
            flags.append(name)
    gaps: list[dict[str, Any]] = []
    missing_total = 0
    if len(clean) > 1 and tz_ok:
        deltas = pd.Series(clean.index[1:] - clean.index[:-1], index=clean.index[1:])
        for ts, delta in deltas[deltas > step].items():
            missing = int(delta / step) - 1
            missing_total += missing
            gaps.append({"after": (ts - delta).isoformat(), "resumes": ts.isoformat(), "missing_bars": missing})
    if gaps:
        flags.append("GAPS_PRESENT")
    if expected_end is not None and len(clean) and clean.index[-1] + step < expected_end:
        flags.append("STALE_LAST_CANDLE_OR_DELISTED")
    return QualityReport(
        symbol=symbol, timeframe=timeframe, rows=len(clean),
        first_candle=clean.index[0].isoformat() if len(clean) else None, last_candle=clean.index[-1].isoformat() if len(clean) else None,
        duplicates_identical=dup_identical, duplicates_conflicting=dup_conflicting, monotonic=monotonic, timezone_aware_utc=tz_ok,
        off_grid_timestamps=off_grid, ohlc_violations=violations, invalid_volume=bad_volume, nonpositive_prices=nonpositive,
        gaps=gaps, gap_bars_missing=missing_total, sha256=dataset_hash(clean) if len(clean) else "", flags=flags)


def check_aggregation(fine: pd.DataFrame, coarse: pd.DataFrame, fine_tf: str, coarse_tf: str, tolerance: float = 1e-9) -> dict[str, Any]:
    """Aggregate `fine` into `coarse` bins (only COMPLETE bins) and compare with the downloaded coarse candles."""
    ratio = int(TIMEFRAME_DELTA[coarse_tf] / TIMEFRAME_DELTA[fine_tf])
    grouped = fine.resample(coarse_tf, label="left", closed="left")
    agg = grouped.agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
    complete = grouped["close"].count() == ratio
    agg = agg[complete]
    common = agg.index.intersection(coarse.index)
    if len(common) == 0:
        return {"compared": 0, "mismatches": {}, "ok": True}
    mismatches = {}
    for column in ("open", "high", "low", "close", "volume"):
        a, b = agg.loc[common, column].to_numpy(dtype="float64"), coarse.loc[common, column].to_numpy(dtype="float64")
        bad = np.abs(a - b) > tolerance * np.maximum(1.0, np.abs(b))
        mismatches[column] = int(bad.sum())
    # volumes are decimal strings summed in float: tolerate rounding at 1e-7 relative
    ok = all(v == 0 for k, v in mismatches.items() if k != "volume") and mismatches["volume"] <= 0.001 * len(common)
    return {"compared": int(len(common)), "mismatches": mismatches, "ok": ok}
