"""Causality (look-ahead) checks for signal/target generators and legacy enriched-frame strategies.

A generator is causal when its value at bar t depends only on bars <= t. We verify it three ways:
  1. prefix invariance: f(df[:k]) == f(df)[:k] for sampled k (catches global normalisation, centered windows, shift(-n));
  2. future perturbation: overwriting every bar after t with different data must not change values up to t;
  3. resampling consistency: signals on a higher timeframe are only usable after that bar CLOSES (join helper below).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class CausalityReport:
    ok: bool
    failures: tuple[str, ...]
    checked_points: int


def _equal(a: pd.Series | pd.DataFrame, b: pd.Series | pd.DataFrame, tol: float = 1e-9) -> bool:
    if a.shape != b.shape:
        return False
    if isinstance(a, pd.DataFrame):
        return all(_equal(a[c], b[c], tol) for c in a.columns)
    af, bf = a.to_numpy(dtype="float64", na_value=np.nan), b.to_numpy(dtype="float64", na_value=np.nan)
    both_nan = np.isnan(af) & np.isnan(bf)
    return bool(np.all(both_nan | (np.abs(af - bf) <= tol * np.maximum(1.0, np.abs(bf)))))


def check_prefix_invariance(generator: Callable[[pd.DataFrame], pd.Series | pd.DataFrame], frame: pd.DataFrame,
                            cut_points: list[int]) -> CausalityReport:
    full = generator(frame)
    failures = []
    for k in cut_points:
        partial = generator(frame.iloc[:k])
        if not _equal(partial, full.iloc[:k]):
            failures.append(f"PREFIX_VARIANT_AT_{k}")
    return CausalityReport(not failures, tuple(failures), len(cut_points))


def check_future_perturbation(generator: Callable[[pd.DataFrame], pd.Series | pd.DataFrame], frame: pd.DataFrame,
                              points: list[int], seed: int = 11) -> CausalityReport:
    base = generator(frame)
    rng = np.random.default_rng(seed)
    failures = []
    for t in points:
        mutated = frame.copy()
        future = mutated.iloc[t + 1:]
        if future.empty:
            continue
        noise = rng.uniform(0.5, 1.5, size=(len(future), 1))
        mutated.iloc[t + 1:, mutated.columns.get_indexer(["open", "high", "low", "close"])] = future[["open", "high", "low", "close"]].to_numpy() * noise
        mutated.iloc[t + 1:, mutated.columns.get_indexer(["volume"])] = future[["volume"]].to_numpy() * noise
        if not _equal(generator(mutated).iloc[: t + 1], base.iloc[: t + 1]):
            failures.append(f"FUTURE_LEAK_AT_{t}")
    return CausalityReport(not failures, tuple(failures), len(points))


def closed_bar_join(base_index: pd.DatetimeIndex, higher: pd.Series, higher_period: pd.Timedelta) -> pd.Series:
    """Align a higher-timeframe series (indexed by bar OPEN time) to base bars, usable only after that bar CLOSES."""
    available_from = higher.copy()
    available_from.index = higher.index + higher_period
    return available_from.reindex(base_index.union(available_from.index)).ffill().reindex(base_index)


def resample_ohlcv(frame: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Strict aggregation: incomplete trailing bins are dropped (never partially built from the future)."""
    agg = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    grouped = frame.resample(rule, label="left", closed="left")
    out = grouped.agg(agg)
    counts = grouped["close"].count()
    expected = int(pd.Timedelta(rule) / pd.Series(frame.index).diff().median())
    return out[counts == expected].dropna()


def legacy_enriched_causality(strategy, frame: pd.DataFrame, cut_points: list[int]) -> CausalityReport:
    """Prefix invariance of a legacy BaseStrategy.calculate() output (the last row at k must not depend on bars > k)."""
    return check_prefix_invariance(lambda df: strategy.calculate(df), frame, cut_points)
