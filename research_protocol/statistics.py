"""Statistical tools for strategy validation: probabilistic/deflated Sharpe, paired block bootstrap, trade-removal tests.

Assumptions and limits (also stated in the Stage 6 report):
  * Sharpe ratios use per-period (daily) returns; the deflated Sharpe ratio follows Bailey & Lopez de Prado (2014) and
    assumes the trial Sharpe ratios are roughly normal with the supplied variance; it corrects for selection bias, not for
    data snooping done outside the counted trials (earlier research on the same history is NOT countable here);
  * block bootstrap preserves short-range dependence only (block ~ 3*n^(1/3)); heavy tails and regime shifts make the
    intervals optimistic for short samples.
"""
from __future__ import annotations

import math
from typing import Sequence

import numpy as np
import pandas as pd
from scipy import stats

EULER_GAMMA = 0.5772156649015329


def sharpe_per_period(returns: np.ndarray) -> float:
    sd = returns.std(ddof=1) if len(returns) > 1 else 0.0
    return float(returns.mean() / sd) if sd > 0 else float("nan")


def probabilistic_sharpe(sr: float, n: int, skew: float, kurt: float, benchmark: float = 0.0) -> float:
    """P(true Sharpe > benchmark); kurt is the RAW kurtosis (3 for a normal)."""
    denominator = 1 - skew * sr + (kurt - 1) / 4 * sr ** 2
    if n < 3 or denominator <= 0 or not math.isfinite(sr):
        return float("nan")
    return float(stats.norm.cdf((sr - benchmark) * math.sqrt(n - 1) / math.sqrt(denominator)))


def expected_max_sharpe(n_trials: int, sr_variance: float) -> float:
    """Expected maximum Sharpe among n_trials independent trials with zero true skill."""
    if n_trials < 2 or sr_variance <= 0:
        return 0.0
    return float(math.sqrt(sr_variance) * ((1 - EULER_GAMMA) * stats.norm.ppf(1 - 1 / n_trials)
                                           + EULER_GAMMA * stats.norm.ppf(1 - 1 / (n_trials * math.e))))


def deflated_sharpe(returns: np.ndarray, n_trials: int, sr_variance: float) -> dict[str, float]:
    sr = sharpe_per_period(returns)
    skew = float(stats.skew(returns))
    kurt = float(stats.kurtosis(returns, fisher=False))
    sr0 = expected_max_sharpe(n_trials, sr_variance)
    return {"sharpe_per_period": sr, "sr0_expected_max": sr0, "skew": skew, "kurtosis": kurt,
            "psr_vs_zero": probabilistic_sharpe(sr, len(returns), skew, kurt, 0.0),
            "dsr": probabilistic_sharpe(sr, len(returns), skew, kurt, sr0)}


def paired_block_bootstrap_ci(a: np.ndarray, b: np.ndarray, *, draws: int = 2000, seed: int = 17, level: float = 0.95) -> tuple[float, float]:
    """CI of mean(a - b) with circular block bootstrap (same resampled indices for both series)."""
    n = min(len(a), len(b))
    if n < 30:
        return (float("nan"), float("nan"))
    diff = (np.asarray(a[-n:]) - np.asarray(b[-n:]))
    block = max(2, int(round(3 * n ** (1 / 3))))
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, n, size=(draws, int(math.ceil(n / block))))
    means = np.empty(draws)
    offsets = np.arange(block)[None, :]
    for i, row in enumerate(starts):
        means[i] = diff[((row[:, None] + offsets).ravel()[:n]) % n].mean()
    low, high = np.percentile(means, [(1 - level) / 2 * 100, (1 + level) / 2 * 100])
    return float(low), float(high)


def mean_return_ci(returns: np.ndarray, *, draws: int = 2000, seed: int = 19, level: float = 0.95) -> tuple[float, float]:
    return paired_block_bootstrap_ci(returns, np.zeros_like(returns), draws=draws, seed=seed, level=level)


def expectancy_without_top_trades(pnls: Sequence[float], k: int) -> float:
    """Mean PnL per trade after removing the k best trades (NaN when nothing is left)."""
    ordered = sorted(pnls, reverse=True)[k:]
    return float(np.mean(ordered)) if ordered else float("nan")


def calendar_breakdown(returns_by_time: "pd.Series", freq: str = "YE") -> dict[str, float]:  # noqa: F821 - pandas imported by caller
    """Compounded return per calendar year of a return series with DatetimeIndex."""
    grouped = (1 + returns_by_time).groupby(returns_by_time.index.year).prod() - 1
    return {str(year): float(value) for year, value in grouped.items()}
