"""Focused tests for frozen Stage-6 target generators and decision logic (no result tuning)."""
from __future__ import annotations

from decimal import Decimal as D

import pandas as pd
import pytest

from research.stage6_quantitative_research import (
    CRITERIA,
    _criteria_result,
    target_momentum,
    target_regime,
    target_relative,
    target_sma,
    target_vol,
)
from simulation.causality import check_future_perturbation, check_prefix_invariance
from tests.test_simulation import make_frame


def test_all_single_asset_targets_are_causal_and_bounded():
    frame = make_frame(500, seed=31, freq="1d")
    generators = [lambda f: target_sma(f, 200), lambda f: target_momentum(f, 90), lambda f: target_vol(f, 200, 20, 0.3)]
    for generator in generators:
        series = generator(frame)
        assert series.between(0.0, 1.0).all()
        assert check_prefix_invariance(generator, frame, [250, 350, 499]).ok
        assert check_future_perturbation(generator, frame, [260, 360, 450]).ok


def test_relative_momentum_is_shared_cash_top_n_and_filters_negative_momentum():
    a, b, c = (make_frame(250, seed=s, freq="1d", drift=d) for s, d in [(1, .01), (2, -.01), (3, .0)])
    frames = {"AAA/USDT": a, "BBB/USDT": b, "CCC/USDT": c}
    top = target_relative(frames, 20, top_n=1)
    assert top.sum(axis=1).max() <= 1.0 and top.min().min() == 0.0
    assert top.iloc[-1].sum() == 1.0 and top.iloc[-1].idxmax() == "AAA/USDT"
    top2 = target_relative(frames, 20, top_n=2)
    assert top2.sum(axis=1).max() <= 1.0 and (top2 > 0).sum(axis=1).max() <= 2


def test_regime_variants_are_causal_and_never_short():
    frame = make_frame(500, seed=32, freq="4h", vol=0.03)
    for variant in ("full_gate", "adx_entry_only", "adx_hysteresis"):
        fn = lambda f, v=variant: target_regime(f, v)
        result = fn(frame)
        assert set(result.unique()) <= {0.0, 1.0}
        assert check_prefix_invariance(fn, frame, [300, 400, 499]).ok
        assert check_future_perturbation(fn, frame, [320, 400, 470]).ok
    with pytest.raises(ValueError):
        target_regime(frame, "unknown")


def _summary(**override):
    values = {"expectancy": 1.0, "paired_daily_excess_ci95": [0.001, 0.01], "positive_folds_fraction": .7,
              "folds": 5, "deflated_sharpe": {"dsr": .99}, "max_drawdown_worst_fold": .2,
              "top3_share_of_gross_profit": .3, "trades": 40}
    values.update(override)
    return values


def test_frozen_criteria_all_must_pass_including_capital():
    decision = _criteria_result(_summary(), stress=_summary(), eligible_capital=20.0)
    assert decision["passed"] and all(decision["checks"].values())
    rejected = _criteria_result(_summary(), stress=_summary(), eligible_capital=500.0)
    assert not rejected["passed"] and not rejected["checks"]["capital"]


@pytest.mark.parametrize("override,field", [
    ({"expectancy": -1.0}, "expectancy"), ({"paired_daily_excess_ci95": [-.01, .01]}, "ci_lower_positive"),
    ({"positive_folds_fraction": .4}, "positive_folds"), ({"folds": 2}, "minimum_folds"),
    ({"deflated_sharpe": {"dsr": .8}}, "dsr"), ({"max_drawdown_worst_fold": .6}, "drawdown"),
    ({"top3_share_of_gross_profit": .9}, "concentration"), ({"trades": 10}, "sample")])
def test_each_approval_gate_can_reject_by_itself(override, field):
    decision = _criteria_result(_summary(**override), stress=_summary(), eligible_capital=20.0)
    assert not decision["passed"] and not decision["checks"][field]


def test_stress_expectancy_is_an_independent_gate():
    decision = _criteria_result(_summary(), stress=_summary(expectancy=-2.0), eligible_capital=20.0)
    assert not decision["passed"] and not decision["checks"]["stress_expectancy"]
