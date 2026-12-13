"""Shared-cash multi-asset target-weight simulation (float64, vectorised per bar).

Used for portfolio hypotheses (rotation, risk-parity-like sizing). Same execution rules as the single-asset engine:
decision at the close of bar t -> execution at the open of bar t+latency (>=1) with spread/slippage/taker fee, sells
before buys, shared cash, no leverage, no shorting, assets unavailable before their listing cannot be held (weight must be 0).
Floating-point accounting is accepted here for research speed; a consistency test compares it with the exact engine.
"""
from __future__ import annotations

from decimal import Decimal

import numpy as np
import pandas as pd

from simulation.accounting import Portfolio
from simulation.engine import SimulationConfig, SimulationResult, frame_hash
from simulation.execution_model import ExecutionModel


def simulate_portfolio(frames: dict[str, pd.DataFrame], weights: pd.DataFrame, initial_capital: float, model: ExecutionModel,
                       rebalance_tolerance: float = 0.05) -> SimulationResult:
    symbols = list(frames)
    index = frames[symbols[0]].index
    for frame in frames.values():
        if not frame.index.equals(index):
            raise ValueError("FRAMES_MUST_SHARE_ONE_INDEX (use NaN OHLC before listing)")
    if not weights.index.equals(index) or list(weights.columns) != symbols:
        raise ValueError("WEIGHTS_MUST_MATCH_FRAMES")
    if model.fee_in_base:
        raise ValueError("PORTFOLIO_ENGINE_SUPPORTS_QUOTE_FEES_ONLY")
    opens = np.stack([frames[s]["open"].to_numpy(dtype=float) for s in symbols], axis=1)
    closes = np.stack([frames[s]["close"].to_numpy(dtype=float) for s in symbols], axis=1)
    w = weights.fillna(0.0).clip(lower=0.0).to_numpy(dtype=float)
    totals = w.sum(axis=1)
    w = np.where(totals[:, None] > 1.0, w / np.maximum(totals[:, None], 1e-12), w)
    n, m = w.shape
    adverse = float(model.adverse_fraction())
    fee = float(model.taker_fee)
    cash = float(initial_capital)
    qty = np.zeros(m)
    basis = np.zeros(m)
    pending: dict[int, np.ndarray] = {}
    equity = np.empty(n)
    exposure = np.empty(n)
    traded = fees = slip = 0.0
    trades: list[dict] = []
    open_since: dict[int, int] = {}
    cycle_cost = np.zeros(m)
    cycle_pnl = np.zeros(m)
    for t in range(n):
        if t in pending:
            target = pending.pop(t)
            o = opens[t]
            if np.isnan(o[target > 0]).any():
                raise ValueError("WEIGHT_ON_UNAVAILABLE_ASSET")
            valid = ~np.isnan(o)
            eq_open = cash + float(np.nansum(qty * o))
            desired = np.where(valid, target * eq_open, 0.0)
            current = np.where(valid, qty * np.where(valid, o, 0.0), 0.0)
            delta = desired - current
            for i in np.argsort(delta):            # sells (negative deltas) first
                if not valid[i]:
                    continue
                flat_request = target[i] == 0 and qty[i] > 0
                if delta[i] < 0 and (flat_request or -delta[i] >= rebalance_tolerance * eq_open):
                    sell_qty = qty[i] if flat_request else min(qty[i], -delta[i] / o[i])
                    price = o[i] * (1 - adverse)
                    proceeds = sell_qty * price * (1 - fee)
                    avg = basis[i] / qty[i] if qty[i] > 0 else 0.0
                    realized = proceeds - avg * sell_qty
                    cash += proceeds
                    basis[i] -= avg * sell_qty
                    qty[i] -= sell_qty
                    traded += sell_qty * price
                    fees += sell_qty * price * fee
                    slip += sell_qty * (o[i] - price)
                    cycle_pnl[i] += realized
                    if qty[i] <= 1e-12:
                        entry_bar = open_since.pop(i, t)
                        trades.append({"asset": symbols[i], "entry_bar": entry_bar, "exit_bar": t, "pnl": float(cycle_pnl[i]),
                                       "return": float(cycle_pnl[i] / cycle_cost[i]) if cycle_cost[i] > 0 else 0.0,
                                       "entry_time": index[entry_bar].isoformat(), "exit_time": index[t].isoformat(),
                                       "exit_reason": "target"})
                        qty[i], basis[i], cycle_pnl[i], cycle_cost[i] = 0.0, 0.0, 0.0, 0.0
            buys = [(i, delta[i]) for i in range(m) if valid[i] and delta[i] > 0 and (qty[i] == 0 or delta[i] >= rebalance_tolerance * eq_open)]
            budget_needed = sum(d * (1 + adverse) * (1 + fee) for _, d in buys)
            scale = min(1.0, cash / budget_needed) if budget_needed > 0 else 1.0
            for i, d in buys:
                price = o[i] * (1 + adverse)
                spend = d * scale
                buy_qty = spend / (price * (1 + fee)) if False else spend / (o[i] * (1 + adverse) * (1 + fee))
                cost = buy_qty * price * (1 + fee)
                cash -= cost
                if qty[i] == 0:
                    open_since[i] = t
                qty[i] += buy_qty
                basis[i] += cost
                cycle_cost[i] += cost
                traded += buy_qty * price
                fees += buy_qty * price * fee
                slip += buy_qty * (price - o[i])
        c = closes[t]
        equity[t] = cash + float(np.nansum(qty * c))
        exposure[t] = (equity[t] - cash) / equity[t] if equity[t] > 0 else 0.0
        if t + model.latency_bars < n:
            pending[t + model.latency_bars] = w[t]
    portfolio = Portfolio(Decimal(repr(float(initial_capital))))
    portfolio.cash = Decimal(str(float(cash)))
    portfolio.traded_notional = Decimal(str(float(traded)))
    costs = {"fees_quote": Decimal(str(float(fees))), "fees_base_value": Decimal(0), "spread_slippage": Decimal(str(float(slip))), "gap": Decimal(0)}
    config = SimulationConfig(initial_capital=Decimal(repr(float(initial_capital))), symbol="PORTFOLIO")
    result = SimulationResult(equity=pd.Series(equity, index=index), exposure=pd.Series(exposure, index=index), trades=trades,
                              events=[], portfolio=portfolio, costs=costs, config=config, model=model,
                              data_hash=frame_hash(frames[symbols[0]].fillna(method="ffill").fillna(1.0)) if False else "", open_cycle=None)
    return result
