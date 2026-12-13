"""Performance metrics for simulation results, with explicit annualization and block-bootstrap intervals."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from simulation.engine import SimulationResult

_PERIODS_PER_YEAR = {"1h": 24 * 365, "4h": 6 * 365, "1d": 365, "15m": 96 * 365}


def periods_per_year(index: pd.DatetimeIndex) -> float:
    if len(index) < 3:
        return 365.0
    step = pd.Series(index).diff().median()
    return float(pd.Timedelta(days=365) / step)


def max_drawdown(equity: pd.Series) -> float:
    if equity.empty:
        return 0.0
    peak = equity.cummax()
    return float(((peak - equity) / peak).max())


def _safe_ratio(numerator: float, denominator: float) -> float:
    return float(numerator / denominator) if denominator and math.isfinite(denominator) and denominator != 0 else float("nan")


def concentration(trades: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    gains = sorted((t["pnl"] for t in trades if t["pnl"] > 0), reverse=True)
    total = sum(gains)
    return {
        "top1_share_of_gross_profit": _safe_ratio(gains[0], total) if gains else float("nan"),
        "top3_share_of_gross_profit": _safe_ratio(sum(gains[:3]), total) if gains else float("nan"),
        "herfindahl_of_gains": _safe_ratio(sum(g * g for g in gains), total * total) if gains else float("nan"),
    }


def block_bootstrap_ci(returns: np.ndarray, statistic, *, block: int | None = None, draws: int = 1000, seed: int = 7,
                       level: float = 0.95) -> tuple[float, float]:
    """Circular block bootstrap CI of `statistic(returns)`; deterministic for a given seed."""
    n = len(returns)
    if n < 20:
        return (float("nan"), float("nan"))
    block = block or max(2, int(round(n ** (1 / 3) * 3)))
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, n, size=(draws, int(math.ceil(n / block))))
    samples = []
    for row in starts:
        idx = (row[:, None] + np.arange(block)[None, :]).ravel()[:n] % n
        samples.append(statistic(returns[idx]))
    low, high = np.nanpercentile(samples, [(1 - level) / 2 * 100, (1 + level) / 2 * 100])
    return float(low), float(high)


def _sharpe(r: np.ndarray, ppy: float) -> float:
    sd = r.std(ddof=1) if len(r) > 1 else 0.0
    return float(r.mean() / sd * math.sqrt(ppy)) if sd > 0 else float("nan")


def compute_metrics(result: SimulationResult, *, bootstrap_draws: int = 500) -> dict[str, Any]:
    equity = result.equity
    initial = float(result.config.initial_capital)
    returns = equity.pct_change().dropna().to_numpy()
    ppy = periods_per_year(equity.index)
    years = max(1e-9, (equity.index[-1] - equity.index[0]).total_seconds() / (365 * 86400))
    final = float(equity.iloc[-1])
    net_return = final / initial - 1
    trades = result.trades
    wins = [t["pnl"] for t in trades if t["pnl"] > 0]
    losses = [t["pnl"] for t in trades if t["pnl"] < 0]
    downside = returns[returns < 0]
    dd = max_drawdown(equity)
    cagr = (final / initial) ** (1 / years) - 1 if final > 0 else -1.0
    costs = result.costs
    total_costs = float(costs["fees_quote"] + costs["fees_base_value"] + costs["spread_slippage"])
    avg_exposure = float(result.exposure.mean())
    metrics: dict[str, Any] = {
        "net_return": net_return, "cagr": cagr, "final_equity": final,
        "profit_factor": _safe_ratio(sum(wins), -sum(losses)) if losses else (float("inf") if wins else float("nan")),
        "expectancy_per_trade": float(np.mean([t["pnl"] for t in trades])) if trades else float("nan"),
        "max_drawdown": dd, "sharpe": _sharpe(returns, ppy),
        "sortino": float(returns.mean() / math.sqrt((downside ** 2).mean()) * math.sqrt(ppy)) if len(downside) else float("nan"),
        "calmar": _safe_ratio(cagr, dd), "avg_exposure": avg_exposure,
        "time_in_position": float((result.exposure > 0).mean()),
        "turnover_per_year": _safe_ratio(float(result.portfolio.traded_notional) / float(equity.mean()), years),
        "total_costs": total_costs, "costs_pct_of_initial": total_costs / initial,
        "fees_quote": float(costs["fees_quote"]), "fees_base_value": float(costs["fees_base_value"]),
        "spread_slippage": float(costs["spread_slippage"]), "gap_cost": float(costs["gap"]),
        "trades": len(trades), "hit_rate": _safe_ratio(len(wins), len(trades)) if trades else float("nan"),
        "avg_win": float(np.mean(wins)) if wins else float("nan"), "avg_loss": float(np.mean(losses)) if losses else float("nan"),
        "return_per_unit_exposure": _safe_ratio(net_return, avg_exposure), "periods_per_year": ppy, "years": years,
        "rejections": sum(1 for e in result.events if e["kind"].startswith("REJECTED")),
        "open_cycle": result.open_cycle, **concentration(trades),
    }
    if len(returns) >= 20:
        metrics["mean_return_ci95"] = block_bootstrap_ci(returns, np.mean, draws=bootstrap_draws)
        metrics["sharpe_ci95"] = block_bootstrap_ci(returns, lambda r: _sharpe(r, ppy), draws=bootstrap_draws)
    else:
        metrics["mean_return_ci95"] = metrics["sharpe_ci95"] = (float("nan"), float("nan"))
    return metrics
