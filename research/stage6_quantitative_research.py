"""Stage 6 quantitative research on the frozen Stage-5 datasets.

This runner is deliberately finite and preregistered: 5 families, fixed variants, one evaluation pass. It never tunes
parameters after observing the results. All historical periods were already examined before this programme, so walk-forward
tests below are temporal robustness checks, NOT independent out-of-sample evidence.

Usage: python -B research/stage6_quantitative_research.py
Outputs: docs/recovery/evidence/stage6_experiments.jsonl (hash-chained) and stage6_results.json.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any, Callable

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research_protocol.benchmarks import benchmark_suite  # noqa: E402
from research_protocol.experiments import ExperimentRegistry  # noqa: E402
from research_protocol.statistics import deflated_sharpe, mean_return_ci  # noqa: E402
from research_protocol.validation import walk_forward_folds  # noqa: E402
from simulation.engine import SimulationConfig, SimulationResult, simulate  # noqa: E402
from simulation.execution_model import ExecutionModel  # noqa: E402
from simulation.metrics import compute_metrics, concentration  # noqa: E402
from simulation.portfolio_engine import simulate_portfolio  # noqa: E402

DATA = ROOT / "data" / "historical"
EVIDENCE = ROOT / "docs" / "recovery" / "evidence"
CATALOG = json.loads((EVIDENCE / "dataset_catalog.json").read_text(encoding="utf-8"))["datasets"]
REGISTRY_PATH = EVIDENCE / "stage6_experiments.jsonl"
RESULT_PATH = EVIDENCE / "stage6_results.json"

BASE_MODEL = ExecutionModel(taker_fee=Decimal("0.001"), spread_bps=Decimal("2"), slippage_bps=Decimal("3"), latency_bars=1)
STRESS_MODEL = ExecutionModel(taker_fee=Decimal("0.0015"), spread_bps=Decimal("4"), slippage_bps=Decimal("5"), latency_bars=2)
CONFIG = SimulationConfig(initial_capital=Decimal("1000"), max_weight=Decimal(1), rebalance_tolerance=Decimal("0.05"))
FAMILIES = ("trend", "temporal_momentum", "vol_target", "relative_momentum", "sma200_regime_revision")
BUDGETS = {"trend": 3, "temporal_momentum": 3, "vol_target": 3, "relative_momentum": 3, "sma200_regime_revision": 3}
ASSETS = ("BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT")
PERIODS = {"development": ["2017-08-17", "2026-12-12"]}
CRITERIA = {
    "net_expectancy_per_trade_positive": True,
    "paired_daily_return_ci95_lower_positive": True,
    "positive_walk_forward_folds_fraction": 0.60,
    "minimum_walk_forward_folds": 4,
    "deflated_sharpe_probability": 0.95,
    "stress_expectancy_positive": True,
    "maximum_drawdown": 0.35,
    "maximum_top3_profit_share": 0.50,
    "minimum_trades": 30,
    "capital_available_usdt": 29.5,
    "capital_minimum_required_below_available": True,
    "holdout_must_be_unseen": False,  # impossible: all history was examined; temporal OOS is not an independent holdout
}


def _read(symbol: str, timeframe: str) -> pd.DataFrame:
    frame = pd.read_parquet(DATA / f"{symbol}_{timeframe}.parquet")[["open", "high", "low", "close", "volume"]]
    return frame.sort_index()


def _finite(value: Any) -> Any:
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(v) for v in value]
    return value


def _returns(equity: pd.Series) -> np.ndarray:
    values = equity.pct_change().replace([np.inf, -np.inf], np.nan).dropna().to_numpy()
    return values


def _slice_folds(frame: pd.DataFrame) -> list:
    n = len(frame)
    return walk_forward_folds(n, train_bars=min(3 * 365, n // 3), selection_bars=min(365, n // 6),
                               test_bars=min(180, n // 8), purge_bars=10, embargo_bars=10, expanding=False)


def _trade_metrics(results: list[SimulationResult]) -> dict[str, Any]:
    trades = [t for r in results for t in r.trades]
    pnls = [float(t["pnl"]) for t in trades]
    wins, losses = [p for p in pnls if p > 0], [p for p in pnls if p < 0]
    return {"trades": len(trades), "expectancy": float(np.mean(pnls)) if pnls else None,
            "profit_factor": (sum(wins) / -sum(losses)) if losses else (float("inf") if wins else None),
            "gross_profit": sum(wins), "gross_loss": -sum(losses),
            "hit_rate": len(wins) / len(trades) if trades else None,
            "average_win": float(np.mean(wins)) if wins else None,
            "average_loss": float(np.mean(losses)) if losses else None,
            **concentration(trades)}


def _liquidated_final(result: SimulationResult, model: ExecutionModel) -> float:
    position_value = max(0.0, float(result.equity.iloc[-1]) - float(result.portfolio.cash))
    return float(result.equity.iloc[-1]) - position_value * float(model.adverse_fraction() + model.taker_fee)


def _aggregate(results: list[SimulationResult], benchmarks: list[SimulationResult], *, trials: int,
              fold_benchmark_excess: list[np.ndarray]) -> dict[str, Any]:
    tm = _trade_metrics(results)
    fold_returns = np.concatenate([_returns(r.equity) for r in results]) if results else np.array([])
    fold_net = [_liquidated_final(r, r.model) / float(r.config.initial_capital) - 1 for r in results]
    benchmark_model = results[0].model if results else BASE_MODEL
    benchmark_net = [_liquidated_final(r, benchmark_model) / float(r.config.initial_capital) - 1 for r in benchmarks]
    total_costs = [float(r.costs["fees_quote"] + r.costs["fees_base_value"] + r.costs["spread_slippage"]
                         + Decimal(str(max(0.0, float(r.equity.iloc[-1]) - float(r.portfolio.cash)))) * (r.model.adverse_fraction() + r.model.taker_fee)) for r in results]
    gross_folds = [net + cost / float(result.config.initial_capital) for net, cost, result in zip(fold_net, total_costs, results)]
    dsr_returns = np.asarray(fold_returns, dtype=float)
    dsr = deflated_sharpe(dsr_returns, trials, 1 / max(2, len(dsr_returns))) if len(dsr_returns) >= 30 else {
        "sharpe_per_period": None, "dsr": None, "psr_vs_zero": None, "sr0_expected_max": None}
    excess = np.concatenate(fold_benchmark_excess) if fold_benchmark_excess else np.array([])
    ci = mean_return_ci(excess, draws=1000) if len(excess) >= 30 else (None, None)
    m = {
        "folds": len(results), "positive_folds": sum(x > 0 for x in fold_net),
        "positive_folds_fraction": sum(x > 0 for x in fold_net) / len(fold_net) if fold_net else 0,
        "gross_return_compounded_approx": float(np.prod(1 + np.asarray(gross_folds)) - 1) if gross_folds else None,
        "net_return_compounded": float(np.prod(1 + np.asarray(fold_net)) - 1) if fold_net else None,
        "benchmark_net_compounded": float(np.prod(1 + np.asarray(benchmark_net)) - 1) if benchmark_net else None,
        "total_costs_usdt": float(sum(total_costs)),
        "mean_daily_excess_return": float(np.mean(excess)) if len(excess) else None,
        "paired_daily_excess_ci95": ci, "max_drawdown_worst_fold": max((float(compute_metrics(r)["max_drawdown"]) for r in results), default=None),
        "average_exposure": float(np.mean([float(r.exposure.mean()) for r in results])) if results else None,
        **tm, "deflated_sharpe": dsr,
    }
    return _finite(m)


def _evaluate_single(frame: pd.DataFrame, target: pd.Series, *, name: str, model: ExecutionModel = BASE_MODEL,
                     folds=None) -> tuple[list[SimulationResult], dict[str, Any]]:
    folds = folds or _slice_folds(frame)
    results, benches, excess = [], [], []
    for fold in folds:
        start, end = fold.test
        test = frame.iloc[start:end]
        test_target = target.iloc[start:end]
        if len(test) < 30:
            continue
        result = simulate(test, test_target, CONFIG, model)
        bench = simulate(test, pd.Series(1.0, index=test.index), CONFIG, model)
        results.append(result)
        benches.append(bench)
        excess.append(_returns(result.equity) - _returns(bench.equity))
    return results, _aggregate(results, benches, trials=15, fold_benchmark_excess=excess)


def _evaluate_portfolio(frames: dict[str, pd.DataFrame], weights: pd.DataFrame, *, model: ExecutionModel = BASE_MODEL) -> dict[str, Any]:
    index = weights.index
    folds = _slice_folds(pd.DataFrame(index=index))
    results, benches, excess = [], [], []
    for fold in folds:
        start, end = fold.test
        w = weights.iloc[start:end]
        sliced = {s: f.loc[w.index] for s, f in frames.items()}
        result = simulate_portfolio(sliced, w, 1000.0, model)
        bench_w = pd.DataFrame(0.25, index=w.index, columns=w.columns)  # equal-weight long-only benchmark
        bench = simulate_portfolio(sliced, bench_w, 1000.0, model)
        results.append(result)
        benches.append(bench)
        excess.append(_returns(result.equity) - _returns(bench.equity))
    return _aggregate(results, benches, trials=15, fold_benchmark_excess=excess)


def target_sma(frame: pd.DataFrame, window: int) -> pd.Series:
    sma = frame["close"].rolling(window).mean()
    return (frame["close"] > sma).astype(float).where(sma.notna(), 0.0)


def target_momentum(frame: pd.DataFrame, window: int) -> pd.Series:
    momentum = frame["close"] / frame["close"].shift(window) - 1
    return (momentum > 0).astype(float).where(momentum.notna(), 0.0)


def target_vol(frame: pd.DataFrame, window: int = 200, vol_window: int = 20, annual_target: float = 0.30) -> pd.Series:
    base = target_sma(frame, window)
    daily_vol = frame["close"].pct_change().rolling(vol_window).std()
    target_vol_daily = annual_target / math.sqrt(365)
    weight = (target_vol_daily / daily_vol).clip(0.0, 1.0)
    return (base * weight).fillna(0.0)


def _wilder_adx(frame: pd.DataFrame, period: int = 14) -> pd.Series:
    high, low, close = frame["high"], frame["low"], frame["close"]
    up, down = high.diff(), -low.diff()
    plus = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=frame.index)
    minus = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=frame.index)
    tr = pd.concat([(high - low).abs(), (high - close.shift()).abs(), (low - close.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    pdm = plus.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    mdm = minus.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    di_sum = (pdm + mdm).replace(0, np.nan)
    dx = 100 * (pdm - mdm).abs() / di_sum
    return dx.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def target_regime(frame: pd.DataFrame, variant: str) -> pd.Series:
    sma = frame["close"].rolling(200).mean()
    adx = _wilder_adx(frame)
    slope = sma > sma.shift(20)
    bullish = (frame["close"] > sma) & slope
    if variant == "full_gate":
        return (bullish & (adx >= 20)).fillna(False).astype(float)
    if variant == "adx_entry_only":
        target = pd.Series(0.0, index=frame.index)
        in_position = False
        for i, ts in enumerate(frame.index):
            if not in_position and bool(bullish.iloc[i]) and bool(adx.iloc[i] >= 20):
                in_position = True
            elif in_position and float(frame["close"].iloc[i]) <= float(sma.iloc[i]):
                in_position = False
            target.iloc[i] = float(in_position)
        return target
    if variant == "adx_hysteresis":
        target = pd.Series(0.0, index=frame.index)
        in_position = False
        for i in range(len(frame)):
            if not in_position and bool(bullish.iloc[i]) and bool(adx.iloc[i] >= 25):
                in_position = True
            elif in_position and (float(frame["close"].iloc[i]) <= float(sma.iloc[i]) or float(adx.iloc[i]) < 15):
                in_position = False
            target.iloc[i] = float(in_position)
        return target
    raise ValueError(variant)


def target_relative(frames: dict[str, pd.DataFrame], window: int, top_n: int = 1, absolute_filter: bool = True) -> pd.DataFrame:
    index = max(frames.values(), key=len).index
    closes = pd.concat({symbol: frame["close"].reindex(index) for symbol, frame in frames.items()}, axis=1)
    momentum = closes / closes.shift(window) - 1
    weights = pd.DataFrame(0.0, index=index, columns=list(frames))
    for ts in index:
        scores = momentum.loc[ts].dropna()
        if absolute_filter:
            scores = scores[scores > 0]
        if len(scores):
            chosen = scores.sort_values(ascending=False).head(top_n).index
            weights.loc[ts, chosen] = 1.0 / len(chosen)
    return weights


def _contiguous_4h(frame: pd.DataFrame) -> list[pd.DataFrame]:
    delta = frame.index.to_series().diff().dt.total_seconds()
    start = 0
    result = []
    for position in np.flatnonzero(delta.ne(4 * 3600).to_numpy())[1:]:
        segment = frame.iloc[start:position]
        if len(segment) >= 3 * 365 * 6 // 2:
            result.append(segment)
        start = position
    tail = frame.iloc[start:]
    if len(tail) >= 3 * 365 * 6 // 2:
        result.append(tail)
    return result or [frame.iloc[-min(len(frame), 5000):]]


def _criteria_result(summary: dict[str, Any], *, stress: dict[str, Any], eligible_capital: float) -> dict[str, Any]:
    checks = {
        "expectancy": (summary.get("expectancy") or -1) > 0,
        "ci_lower_positive": bool(summary.get("paired_daily_excess_ci95") and summary["paired_daily_excess_ci95"][0] is not None
                                  and summary["paired_daily_excess_ci95"][0] > 0),
        "positive_folds": summary.get("positive_folds_fraction", 0) >= CRITERIA["positive_walk_forward_folds_fraction"],
        "minimum_folds": summary.get("folds", 0) >= CRITERIA["minimum_walk_forward_folds"],
        "dsr": bool(summary.get("deflated_sharpe", {}).get("dsr") is not None and summary["deflated_sharpe"]["dsr"] >= CRITERIA["deflated_sharpe_probability"]),
        "stress_expectancy": (stress.get("expectancy") or -1) > 0,
        "drawdown": bool(summary.get("max_drawdown_worst_fold") is not None and summary["max_drawdown_worst_fold"] <= CRITERIA["maximum_drawdown"]),
        "concentration": bool(summary.get("top3_share_of_gross_profit") is not None and summary["top3_share_of_gross_profit"] <= CRITERIA["maximum_top3_profit_share"]),
        "sample": summary.get("trades", 0) >= CRITERIA["minimum_trades"],
        "capital": eligible_capital <= CRITERIA["capital_available_usdt"],
    }
    return {"passed": all(checks.values()), "checks": checks}


def _preregister(registry: ExperimentRegistry):
    for family, budget in BUDGETS.items():
        if registry.budget(family) is None:
            registry.set_budget(family, budget, "finite pre-registered Stage-6 budget; no post-result variants")
    if any(r["type"] == "PREREGISTERED" for r in registry._lines()):
        return
    catalog_ids = [f"{asset}|1d" for asset in ASSETS] + ["BNBUSDT|4h"]
    hashes = {key: CATALOG[key]["sha256"] for key in catalog_ids}
    definitions = {
        "trend": ("A low-turnover long-only moving-average trend filter retains positive net drift after costs.",
                  "sma_breakout", {"windows": [100, 200, 300]}),
        "temporal_momentum": ("Positive 90-180 day crypto momentum persists to the next day net of costs.",
                              "momentum", {"windows": [90, 120, 180]}),
        "vol_target": ("Inverse-volatility scaling reduces crash exposure without destroying SMA200 edge.",
                       "sma200_vol_target", {"annual_targets": [0.20, 0.30, 0.40]}),
        "relative_momentum": ("Ranking liquid crypto assets with cash when all momentum is nonpositive beats buy-and-hold with shared cash.",
                              "relative_momentum", {"configs": [(90, 1), (180, 1), (120, 2)]}),
        "sma200_regime_revision": ("Causal ADX regime gating of Sma200RegimeGated has robust positive expectancy on BNB/USDT 4h.",
                                   "sma200_regime_revision", {"variants": ["full_gate", "adx_entry_only", "adx_hysteresis"]}),
    }
    metrics = ["net_return", "profit_factor", "expectancy", "drawdown", "ci95", "dsr", "concentration", "cost_stress", "capital"]
    for family in FAMILIES:
        hypothesis, strategy, params = definitions[family]
        registry.preregister(family=family, hypothesis=hypothesis,
                             rationale="Finite hypothesis from time-series momentum / trend-following literature; transfer to crypto is unproven.",
                             strategy=strategy, params=params, universe=list(ASSETS) if family != "sma200_regime_revision" else ["BNBUSDT"],
                             periods=PERIODS, costs={"base": BASE_MODEL.canonical(), "stress": STRESS_MODEL.canonical(), "cost_note": "no real exchange fills"},
                             metrics=metrics, criteria=CRITERIA, variants_planned=BUDGETS[family], dataset_ids=catalog_ids, dataset_hashes=hashes)


def run() -> dict[str, Any]:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    registry = ExperimentRegistry(REGISTRY_PATH)
    registry.verify()
    _preregister(registry)
    daily = {asset: _read(asset, "1d") for asset in ASSETS}
    family_results: dict[str, list[dict[str, Any]]] = {f: [] for f in FAMILIES}

    for family, configs in (("trend", [("sma_100", 100), ("sma_200", 200), ("sma_300", 300)]),
                            ("temporal_momentum", [("mom_90", 90), ("mom_120", 120), ("mom_180", 180)])):
        for label, window in configs:
            per_asset = {}
            stress_per_asset = {}
            for asset, frame in daily.items():
                target = target_sma(frame, window) if family == "trend" else target_momentum(frame, window)
                _, summary = _evaluate_single(frame, target, name=label)
                _, stress = _evaluate_single(frame, target, name=label + "_stress", model=STRESS_MODEL)
                per_asset[asset] = summary
                stress_per_asset[asset] = stress
            pooled = _pool_summaries(per_asset)
            pooled_stress = _pool_summaries(stress_per_asset)
            criteria = _criteria_result(pooled, stress=pooled_stress, eligible_capital=256.0)
            family_results[family].append({"variant": label, "base": pooled, "stress": pooled_stress, "criteria": criteria, "assets": per_asset})

    for annual_target in (0.20, 0.30, 0.40):
        per_asset, stress_per_asset = {}, {}
        for asset, frame in daily.items():
            target = target_volatility(frame, annual_target)
            _, summary = _evaluate_single(frame, target, name="vol")
            _, stress = _evaluate_single(frame, target, name="vol_stress", model=STRESS_MODEL)
            per_asset[asset], stress_per_asset[asset] = summary, stress
        pooled, pooled_stress = _pool_summaries(per_asset), _pool_summaries(stress_per_asset)
        family_results["vol_target"].append({"variant": f"vol_{annual_target:.2f}", "base": pooled, "stress": pooled_stress,
                                             "criteria": _criteria_result(pooled, stress=pooled_stress, eligible_capital=256.0), "assets": per_asset})

    common = daily["SOLUSDT"].index.intersection(daily["BTCUSDT"].index).intersection(daily["ETHUSDT"].index).intersection(daily["BNBUSDT"].index)
    common_frames = {a: f.loc[common] for a, f in daily.items()}
    for window, top_n in ((90, 1), (180, 1), (120, 2)):
        target = target_relative(common_frames, window, top_n)
        base = _evaluate_portfolio(common_frames, target)
        stress = _evaluate_portfolio(common_frames, target, model=STRESS_MODEL)
        family_results["relative_momentum"].append({"variant": f"mom_{window}_top{top_n}", "base": base, "stress": stress,
                                                    "criteria": _criteria_result(base, stress=stress, eligible_capital=256.0)})

    bnb = _read("BNBUSDT", "4h")
    segments = _contiguous_4h(bnb)
    for variant in ("full_gate", "adx_entry_only", "adx_hysteresis"):
        summaries, stresses = [], []
        for frame in segments:
            target = target_regime(frame, variant)
            _, summary = _evaluate_single(frame, target, name=variant)
            _, stress = _evaluate_single(frame, target, name=variant + "_stress", model=STRESS_MODEL)
            summaries.append(summary)
            stresses.append(stress)
        pooled = _pool_summary_list(summaries)
        pooled_stress = _pool_summary_list(stresses)
        family_results["sma200_regime_revision"].append({"variant": variant, "base": pooled, "stress": pooled_stress,
                                                         "criteria": _criteria_result(pooled, stress=pooled_stress, eligible_capital=507.4),
                                                         "segments": len(segments)})

    completed = []
    for family in FAMILIES:
        records = [r for r in registry._lines() if r["type"] == "PREREGISTERED" and r["family"] == family]
        if not records:
            raise RuntimeError(f"MISSING_PREREGISTRATION:{family}")
        prereg = records[0]
        approved = [r for r in family_results[family] if r["criteria"]["passed"]]
        decision = "APPROVED" if approved else "REJECTED"
        if decision == "REJECTED" and any(r["base"].get("trades", 0) == 0 for r in family_results[family]):
            decision = "INCONCLUSIVE"
        if prereg["experiment_id"] not in {r["experiment_id"] for r in registry._lines() if r["type"] == "COMPLETED"}:
            registry.complete(prereg["experiment_id"], criteria_hash=prereg["criteria_hash"], variants_tested=len(family_results[family]),
                              results={"variants": family_results[family]}, decision=decision,
                              reason="APPROVED only if all frozen criteria pass; otherwise rejected/inconclusive with exact failed checks in stage6_results.json.")
        completed.append({"family": family, "decision": decision, "experiment_id": prereg["experiment_id"]})
    registry.verify()
    output = {"protocol": {"commit": "WORKTREE-before-stage6-commit", "all_periods": "DEVELOPMENT (not independent OOS)",
                           "base_model": BASE_MODEL.canonical(), "stress_model": STRESS_MODEL.canonical(), "criteria": CRITERIA,
                           "registry": str(REGISTRY_PATH.relative_to(ROOT)), "trials": sum(len(v) for v in family_results.values())},
              "families": family_results, "completed": completed, "registry_summary": registry.summary(),
              "economic_decision": "NO_GO" if not any(c["decision"] == "APPROVED" for c in completed) else "REQUIRES_REVIEW"}
    RESULT_PATH.write_text(json.dumps(_finite(output), indent=1, sort_keys=True, allow_nan=False), encoding="utf-8")
    return output


def target_volatility(frame: pd.DataFrame, annual_target: float) -> pd.Series:
    return target_vol(frame, annual_target=annual_target)


def _pool_summaries(per_asset: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return _pool_summary_list(list(per_asset.values()), compound_returns=False)


def _pool_summary_list(summaries: list[dict[str, Any]], *, compound_returns: bool = True) -> dict[str, Any]:
    def nums(key):
        return [s[key] for s in summaries if s.get(key) is not None]
    trades = sum(int(s.get("trades") or 0) for s in summaries)
    expectancy_values = [(s.get("expectancy"), int(s.get("trades") or 0)) for s in summaries if s.get("expectancy") is not None and s.get("trades")]
    pooled_expectancy = sum(value * count for value, count in expectancy_values) / sum(count for _, count in expectancy_values) if expectancy_values else None
    ci_points = [s.get("paired_daily_excess_ci95") for s in summaries if s.get("paired_daily_excess_ci95") and s["paired_daily_excess_ci95"][0] is not None]
    lo = min(x[0] for x in ci_points) if ci_points else None
    hi = max(x[1] for x in ci_points) if ci_points else None
    return {"folds": sum(int(s.get("folds") or 0) for s in summaries), "positive_folds": sum(int(s.get("positive_folds") or 0) for s in summaries),
            "positive_folds_fraction": (sum(int(s.get("positive_folds") or 0) for s in summaries) / sum(int(s.get("folds") or 0) for s in summaries))
            if any(s.get("folds") for s in summaries) else 0,
            "gross_return_compounded_approx": (float(np.prod([1 + x for x in nums("gross_return_compounded_approx")]) - 1) if compound_returns else float(np.mean(nums("gross_return_compounded_approx")))) if nums("gross_return_compounded_approx") else None,
            "net_return_compounded": (float(np.prod([1 + x for x in nums("net_return_compounded")]) - 1) if compound_returns else float(np.mean(nums("net_return_compounded")))) if nums("net_return_compounded") else None,
            "benchmark_net_compounded": (float(np.prod([1 + x for x in nums("benchmark_net_compounded")]) - 1) if compound_returns else float(np.mean(nums("benchmark_net_compounded")))) if nums("benchmark_net_compounded") else None,
            "total_costs_usdt": sum(nums("total_costs_usdt")),
            "paired_daily_excess_ci95": [lo, hi], "max_drawdown_worst_fold": max(nums("max_drawdown_worst_fold"), default=None),
            "average_exposure": float(np.mean(nums("average_exposure"))) if nums("average_exposure") else None,
            "trades": trades, "expectancy": pooled_expectancy,
            "hit_rate": (sum((s.get("hit_rate") or 0) * (s.get("trades") or 0) for s in summaries) / trades) if trades else None,
            "average_win": max([s.get("average_win") for s in summaries if s.get("average_win") is not None], default=None),
            "average_loss": min([s.get("average_loss") for s in summaries if s.get("average_loss") is not None], default=None),
            "profit_factor": (sum(s.get("gross_profit") or 0 for s in summaries) / sum(s.get("gross_loss") or 0 for s in summaries))
            if sum(s.get("gross_loss") or 0 for s in summaries) else None,
            "gross_profit": sum(s.get("gross_profit") or 0 for s in summaries),
            "gross_loss": sum(s.get("gross_loss") or 0 for s in summaries),
            "top3_share_of_gross_profit": max([s.get("top3_share_of_gross_profit") for s in summaries if s.get("top3_share_of_gross_profit") is not None], default=None),
            "deflated_sharpe": {"dsr": min([s.get("deflated_sharpe", {}).get("dsr") for s in summaries if s.get("deflated_sharpe", {}).get("dsr") is not None], default=None)}}


if __name__ == "__main__":
    output = run()
    print(json.dumps({"economic_decision": output["economic_decision"], "completed": output["completed"],
                      "registry_summary": output["registry_summary"]}, indent=2), flush=True)
