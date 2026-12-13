"""Etapa 5: qualidade de dados, registro de experimentos, validação temporal e benchmarks."""
from __future__ import annotations

from decimal import Decimal as D
import json

import numpy as np
import pandas as pd
import pytest

from research_protocol.benchmarks import benchmark_suite, buy_and_hold_frictionless, exit_cost_adjusted_final
from research_protocol.data_quality import check_aggregation, check_candles, dataset_hash, drop_exact_duplicates
from research_protocol.experiments import ExperimentRegistry, RegistryError
from research_protocol.validation import verify_folds, walk_forward_folds
from simulation.engine import SimulationConfig
from simulation.execution_model import ExecutionModel
from tests.test_simulation import make_frame


# ------------------------------------------------------------------ data quality
def test_clean_frame_has_no_flags_and_stable_hash_across_index_resolution():
    frame = make_frame(100, freq="1h")
    report = check_candles(frame, "XXXUSDT", "1h")
    assert report.ok and report.rows == 100 and report.gaps == []
    ms = frame.copy()
    ms.index = ms.index.as_unit("ms")
    assert dataset_hash(frame) == dataset_hash(ms) and check_candles(ms, "XXXUSDT", "1h").ok   # no false off-grid by unit


def test_gaps_are_reported_never_filled():
    frame = make_frame(100, freq="1h")
    holed = frame.drop(frame.index[40:44])
    report = check_candles(holed, "XXXUSDT", "1h")
    assert "GAPS_PRESENT" in report.flags and report.gap_bars_missing == 4 and report.rows == 96
    assert report.gaps[0]["missing_bars"] == 4 and len(holed) == 96


def test_duplicates_identical_dropped_conflicting_flagged():
    frame = make_frame(50, freq="1h")
    identical = pd.concat([frame, frame.iloc[[10]]]).sort_index()
    cleaned, dropped, conflicting = drop_exact_duplicates(identical)
    assert dropped == 1 and conflicting == 0 and len(cleaned) == 50
    changed = frame.iloc[[10]].copy()
    changed["close"] = changed["close"] * 1.01
    conflict = pd.concat([frame, changed]).sort_index()
    report = check_candles(conflict, "XXXUSDT", "1h")
    assert "CONFLICTING_DUPLICATES" in report.flags and report.duplicates_conflicting == 1


def test_ohlc_volume_grid_and_timezone_problems_are_flagged():
    frame = make_frame(60, freq="1h")
    bad = frame.copy()
    bad.iloc[5, bad.columns.get_loc("high")] = bad["low"].iloc[5] * 0.9
    bad.iloc[6, bad.columns.get_loc("volume")] = -1.0
    flags = check_candles(bad, "XXXUSDT", "1h").flags
    assert "OHLC_INCONSISTENT" in flags and "INVALID_VOLUME" in flags
    shifted = frame.copy()
    shifted.index = shifted.index + pd.Timedelta(minutes=7)
    assert "OFF_GRID_TIMESTAMPS" in check_candles(shifted, "XXXUSDT", "1h").flags
    naive = frame.copy()
    naive.index = naive.index.tz_localize(None)
    assert "TIMEZONE_NOT_UTC" in check_candles(naive, "XXXUSDT", "1h").flags


def test_stale_last_candle_flags_possible_delisting():
    frame = make_frame(50, freq="1d")
    report = check_candles(frame, "XXXUSDT", "1d", expected_end=frame.index[-1] + pd.Timedelta(days=30))
    assert "STALE_LAST_CANDLE_OR_DELISTED" in report.flags


def test_aggregation_consistency_between_timeframes():
    fine = make_frame(240, freq="1h")
    coarse = fine.resample("4h", label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
    assert check_aggregation(fine, coarse, "1h", "4h")["ok"]
    tampered = coarse.copy()
    tampered.iloc[3, tampered.columns.get_loc("close")] *= 1.001
    result = check_aggregation(fine, tampered, "1h", "4h")
    assert not result["ok"] and result["mismatches"]["close"] == 1


# ------------------------------------------------------------------ experiment registry
def prereg(registry, **overrides):
    values = dict(family="trend", hypothesis="Long-only SMA200 trend filter has positive net expectancy",
                  rationale="Time-series momentum premium documented for crypto", strategy="sma200", params={"window": 200},
                  universe=["BTCUSDT"], periods={"evaluation": ["2027-01-01", "2027-06-30"]}, costs={"fee": "0.001"},
                  metrics=["net_return"], criteria={"min_trades": 30, "lower_ci_positive": True}, variants_planned=3,
                  dataset_ids=["BTCUSDT|1d"], dataset_hashes={"BTCUSDT|1d": "abc"})
    values.update(overrides)
    return registry.preregister(**values)


def test_registry_freezes_criteria_and_counts_variants(tmp_path):
    registry = ExperimentRegistry(tmp_path / "reg.jsonl")
    registry.set_budget("trend", 5, "budget frozen before any experiment")
    exp = prereg(registry)
    frozen = registry.get(exp)["criteria_hash"]
    with pytest.raises(RegistryError, match="CRITERIA_CHANGED"):
        registry.complete(exp, criteria_hash="0" * 64, variants_tested=3, results={}, decision="REJECTED", reason="x")
    with pytest.raises(RegistryError, match="MORE_VARIANTS"):
        registry.complete(exp, criteria_hash=frozen, variants_tested=4, results={}, decision="REJECTED", reason="x")
    registry.complete(exp, criteria_hash=frozen, variants_tested=3, results={"net": -0.1}, decision="REJECTED", reason="negative")
    with pytest.raises(RegistryError, match="ALREADY_COMPLETED"):
        registry.complete(exp, criteria_hash=frozen, variants_tested=1, results={}, decision="REJECTED", reason="again")
    assert registry.variants_used("trend") == 3 and registry.summary()["rejected"] == 1
    with pytest.raises(RegistryError, match="BUDGET_EXCEEDED"):
        prereg(registry, variants_planned=3)          # 3 used + 3 planned > 5
    prereg(registry, variants_planned=2)
    assert registry.verify()


def test_registry_requires_hypothesis_and_rationale_and_rejects_unknowns(tmp_path):
    registry = ExperimentRegistry(tmp_path / "reg.jsonl")
    with pytest.raises(RegistryError):
        prereg(registry, rationale=" ")
    with pytest.raises(RegistryError, match="UNKNOWN"):
        registry.get("EXP-9999")
    exp = prereg(registry)
    with pytest.raises(RegistryError, match="INVALID_DECISION"):
        registry.complete(exp, criteria_hash=registry.get(exp)["criteria_hash"], variants_tested=1, results={}, decision="MAYBE", reason="r")


def test_registry_detects_tampering(tmp_path):
    path = tmp_path / "reg.jsonl"
    registry = ExperimentRegistry(path)
    exp = prereg(registry)
    registry.complete(exp, criteria_hash=registry.get(exp)["criteria_hash"], variants_tested=1, results={"x": 1},
                      decision="REJECTED", reason="no edge")
    assert registry.verify()
    lines = path.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[1])
    record["criteria"]["min_trades"] = 1                 # loosen the criteria after the fact
    lines[1] = json.dumps(record, sort_keys=True, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(RegistryError, match="CHAIN_BROKEN"):
        ExperimentRegistry(path).verify()


def test_examined_periods_are_development_and_never_independent(tmp_path):
    registry = ExperimentRegistry(tmp_path / "reg.jsonl")
    assert registry.classify_period("2024-01-01", "2026-05-31") == "DEVELOPMENT"
    assert registry.classify_period("2026-06-01", "2026-12-12") == "DEVELOPMENT"   # earlier "final holdout" was reused/observed
    assert not registry.independent_evaluation_allowed("2026-06-01", "2026-12-12")
    assert registry.independent_evaluation_allowed("2027-01-01", "2027-03-31")
    exp = prereg(registry)
    assert registry.get(exp)["period_classification"] == {"evaluation": "UNSEEN"}
    registry.complete(exp, criteria_hash=registry.get(exp)["criteria_hash"], variants_tested=1, results={}, decision="REJECTED", reason="r")
    assert registry.classify_period("2027-02-01", "2027-02-28") == "DEVELOPMENT"    # once examined, never independent again


# ------------------------------------------------------------------ walk-forward
def test_walk_forward_folds_have_separation_purge_and_embargo():
    folds = walk_forward_folds(1000, train_bars=300, selection_bars=100, test_bars=100, purge_bars=10, embargo_bars=5)
    assert len(folds) >= 3
    verify_folds(folds, purge_bars=10, embargo_bars=5)
    for fold in folds:
        assert fold.train[1] + 15 <= fold.selection[0] and fold.selection[1] + 15 <= fold.test[0]
        assert fold.test[1] <= 1000
    expanding = walk_forward_folds(1000, train_bars=300, selection_bars=100, test_bars=100, expanding=True)
    assert all(f.train[0] == 0 for f in expanding) and expanding[-1].train[1] > expanding[0].train[1]
    with pytest.raises(ValueError):
        walk_forward_folds(1000, train_bars=0, selection_bars=1, test_bars=1)


# ------------------------------------------------------------------ benchmarks
def test_benchmark_suite_uses_the_same_engine_and_costs_reduce_buy_and_hold():
    frame = make_frame(400, seed=21, freq="1d", drift=0.001, vol=0.02)
    config, model = SimulationConfig(initial_capital=D(1000)), ExecutionModel()
    suite = benchmark_suite(frame, config, model, strategy_exposure=0.5, trend_window=50)
    assert set(suite) == {"cash", "buy_and_hold_frictionless", "buy_and_hold_with_costs", "exposure_matched", "simple_trend"}
    assert (suite["cash"] == 1000.0).all()
    assert suite["buy_and_hold_frictionless"].iloc[-1] == pytest.approx(1000 * frame["close"].iloc[-1] / frame["open"].iloc[0])
    assert suite["buy_and_hold_with_costs"].iloc[-1] < suite["buy_and_hold_frictionless"].iloc[-1]
    assert (suite["exposure_matched"].iloc[-1] - 1000) * 1.0 != 0


def test_exit_cost_adjustment_is_negative_for_open_positions():
    from research_protocol.benchmarks import buy_and_hold_with_costs
    frame = make_frame(200, seed=22, freq="1d")
    result = buy_and_hold_with_costs(frame, SimulationConfig(initial_capital=D(1000)), ExecutionModel())
    assert exit_cost_adjusted_final(result, ExecutionModel()) < float(result.equity.iloc[-1])
