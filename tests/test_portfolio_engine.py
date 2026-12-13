"""Tests for the shared-cash portfolio simulator used in relative-momentum research."""
from decimal import Decimal as D

import numpy as np
import pandas as pd
import pytest

from simulation.engine import SimulationConfig, simulate
from simulation.execution_model import ExecutionModel
from simulation.portfolio_engine import simulate_portfolio
from tests.test_simulation import flat_frame


def test_single_asset_portfolio_matches_exact_engine_without_costs():
    frame = flat_frame(40)
    target = pd.Series(0.0, index=frame.index)
    target.iloc[5:20] = 1.0
    exact = simulate(frame, target, SimulationConfig(initial_capital=D(1000)), ExecutionModel(taker_fee=D(0), spread_bps=D(0), slippage_bps=D(0)))
    portfolio = simulate_portfolio({"SIM/USDT": frame}, target.to_frame("SIM/USDT"), 1000.0,
                                   ExecutionModel(taker_fee=D(0), spread_bps=D(0), slippage_bps=D(0)))
    assert np.allclose(exact.equity, portfolio.equity, atol=1e-6)
    assert float(portfolio.portfolio.cash) == pytest.approx(float(exact.portfolio.cash), abs=1e-6)


def test_shared_cash_never_exceeds_weights_or_creates_leverage():
    a, b = flat_frame(80, price=100), flat_frame(80, price=50)
    frames = {"AAA/USDT": a, "BBB/USDT": b}
    weights = pd.DataFrame({"AAA/USDT": 0.75, "BBB/USDT": 0.75}, index=a.index)
    result = simulate_portfolio(frames, weights, 1000.0, ExecutionModel(taker_fee=D(0), spread_bps=D(0), slippage_bps=D(0)))
    assert result.exposure.max() <= 1.0000001 and result.portfolio.cash >= -1e-8


def test_unavailable_asset_cannot_receive_weight():
    a, b = flat_frame(20), flat_frame(20)
    b.iloc[:5, :] = np.nan
    weights = pd.DataFrame({"AAA/USDT": 0.0, "BBB/USDT": 1.0}, index=a.index)
    with pytest.raises(ValueError, match="UNAVAILABLE"):
        simulate_portfolio({"AAA/USDT": a, "BBB/USDT": b}, weights, 1000.0, ExecutionModel())


def test_portfolio_fee_in_base_is_explicitly_rejected():
    frame = flat_frame(10)
    with pytest.raises(ValueError, match="QUOTE_FEES"):
        simulate_portfolio({"AAA/USDT": frame}, pd.DataFrame({"AAA/USDT": 1.0}, index=frame.index), 1000.0,
                           ExecutionModel(fee_in_base=True))
