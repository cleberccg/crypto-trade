"""Mandatory benchmarks, computed with the SAME execution model and accounting as the strategies under test."""
from __future__ import annotations

from decimal import Decimal

import numpy as np
import pandas as pd

from simulation.engine import SimulationConfig, SimulationResult, simulate
from simulation.execution_model import ExecutionModel


def cash_benchmark(frame: pd.DataFrame, initial: float) -> pd.Series:
    return pd.Series(float(initial), index=frame.index, name="cash")


def buy_and_hold_frictionless(frame: pd.DataFrame, initial: float) -> pd.Series:
    """Idealised: buy at the first open, no costs, mark at each close."""
    return (initial * frame["close"] / frame["open"].iloc[0]).rename("buy_and_hold_frictionless")


def buy_and_hold_with_costs(frame: pd.DataFrame, config: SimulationConfig, model: ExecutionModel) -> SimulationResult:
    """Same engine, constant full exposure: pays entry costs, marks to market; exit cost is added by `exit_cost_adjusted_final`."""
    return simulate(frame, pd.Series(1.0, index=frame.index), config, model)


def exit_cost_adjusted_final(result: SimulationResult, model: ExecutionModel) -> float:
    """Final equity after a hypothetical liquidation at the last close (adverse price + taker fee)."""
    position_value = float(result.equity.iloc[-1]) - float(result.portfolio.cash)
    cost = float(model.adverse_fraction() + model.taker_fee) * position_value
    return float(result.equity.iloc[-1]) - cost


def exposure_matched(frame: pd.DataFrame, exposure: float, config: SimulationConfig, model: ExecutionModel) -> SimulationResult:
    """Constant-weight benchmark with the same average exposure as the strategy (rebalanced under the engine tolerance)."""
    return simulate(frame, pd.Series(float(np.clip(exposure, 0.0, 1.0)), index=frame.index), config, model)


def simple_trend(frame: pd.DataFrame, window: int, config: SimulationConfig, model: ExecutionModel) -> SimulationResult:
    """Plain long/flat trend rule on the same bars: weight 1 when close > SMA(window), decided at the close."""
    sma = frame["close"].rolling(window).mean()
    target = (frame["close"] > sma).astype(float).where(sma.notna(), 0.0)
    return simulate(frame, target, config, model)


def benchmark_suite(frame: pd.DataFrame, config: SimulationConfig, model: ExecutionModel, *, strategy_exposure: float,
                    trend_window: int) -> dict[str, pd.Series]:
    initial = float(config.initial_capital)
    return {
        "cash": cash_benchmark(frame, initial),
        "buy_and_hold_frictionless": buy_and_hold_frictionless(frame, initial),
        "buy_and_hold_with_costs": buy_and_hold_with_costs(frame, config, model).equity,
        "exposure_matched": exposure_matched(frame, strategy_exposure, config, model).equity,
        "simple_trend": simple_trend(frame, trend_window, config, model).equity,
    }
