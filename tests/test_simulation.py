"""Etapa 4: modelo de execução conservador, contabilidade exata, causalidade, métricas e replay determinístico."""
from __future__ import annotations

from decimal import Decimal as D
import math

import numpy as np
import pandas as pd
import pytest

import execution.order_executor as executor_module
from execution.order_executor import OrderExecutor
from execution.order_intents import OrderIntentLedger
from risk.exchange_filters import SymbolFilters
from simulation.accounting import AccountingError, Portfolio
from simulation.causality import (
    check_future_perturbation,
    check_prefix_invariance,
    closed_bar_join,
    legacy_enriched_causality,
    resample_ohlcv,
)
from simulation.engine import DataError, SimulationConfig, simulate, validate_frame
from simulation.execution_model import ExecutionModel
from simulation.metrics import block_bootstrap_ci, compute_metrics, max_drawdown
from simulation.replay_exchange import ReplayExchange, replay_fills_through_live_path


def make_frame(n=300, seed=1, start=100.0, freq="4h", drift=0.0003, vol=0.01):
    rng = np.random.default_rng(seed)
    close = start * np.exp(np.cumsum(rng.normal(drift, vol, n)))
    open_ = np.concatenate([[start], close[:-1]]) * (1 + rng.normal(0, vol / 5, n))
    high = np.maximum(open_, close) * (1 + rng.uniform(0, vol / 2, n))
    low = np.minimum(open_, close) * (1 - rng.uniform(0, vol / 2, n))
    index = pd.date_range("2024-01-01", periods=n, freq=freq, tz="UTC")
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": rng.uniform(100, 1000, n)}, index=index)


def flat_frame(n=10, price=100.0, freq="4h"):
    index = pd.date_range("2024-01-01", periods=n, freq=freq, tz="UTC")
    return pd.DataFrame({"open": price, "high": price, "low": price, "close": price, "volume": 1000.0}, index=index)


def targets(frame, ones_from=None, ones_until=None):
    t = pd.Series(0.0, index=frame.index)
    if ones_from is not None:
        t.iloc[ones_from:ones_until] = 1.0
    return t


ZERO_COST = ExecutionModel(taker_fee=D(0), spread_bps=D(0), slippage_bps=D(0))


# ------------------------------------------------------------------ execution model
def test_same_bar_close_execution_is_forbidden():
    with pytest.raises(ValueError, match="latency_bars"):
        ExecutionModel(latency_bars=0)


def test_adverse_prices_and_stop_gap_fill():
    m = ExecutionModel(spread_bps=D(2), slippage_bps=D(3))
    assert m.buy_price(D(100)) == D(100) * (1 + D("0.0004")) and m.sell_price(D(100)) < D(100)
    assert m.stop_fill_price(D(95), D(90)) == m.sell_price(D(90))        # gap: fills at the (worse) open
    assert m.stop_fill_price(D(95), D(99)) == m.sell_price(D(95))        # intrabar: fills at the stop


def test_rejection_is_deterministic_and_seeded():
    a = ExecutionModel(reject_rate=D("0.5"), seed=1)
    b = ExecutionModel(reject_rate=D("0.5"), seed=2)
    pattern_a = [a.rejected(i) for i in range(200)]
    assert pattern_a == [a.rejected(i) for i in range(200)] and pattern_a != [b.rejected(i) for i in range(200)]
    assert 60 < sum(pattern_a) < 140
    assert not any(ExecutionModel().rejected(i) for i in range(50))


# ------------------------------------------------------------------ accounting
def test_portfolio_conservation_fees_and_dust():
    p = Portfolio(D(1000))
    p.buy(D("2"), D(100), fee_quote=D("0.2"))
    p.check_conservation(D(100))
    realized = p.sell(D("1.5"), D(110), fee_quote=D("0.165"))
    p.check_conservation(D(110))
    assert realized == D("1.5") * D(110) - D("0.165") - D("1.5") * (D("200.2") / 2)
    p.buy(D("1"), D(100), fee_base=D("0.001"))            # fee in base: less inventory received
    assert p.base == D("0.5") + D("0.999") and p.fees_base_qty == D("0.001")
    p.check_conservation(D(95))
    with pytest.raises(AccountingError):
        p.sell(D(100), D(100))
    with pytest.raises(AccountingError):
        p.buy(D(1000), D(1000))


# ------------------------------------------------------------------ engine: timing, costs, stops
def test_decision_executes_at_next_open_never_on_the_signal_bar():
    frame = make_frame(60, seed=3)
    result = simulate(frame, targets(frame, ones_from=20, ones_until=40), SimulationConfig(initial_capital=D(1000)), ExecutionModel())
    buys = [e for e in result.events if e["kind"] == "FILL" and e["side"] == "BUY"]
    sells = [e for e in result.events if e["kind"] == "FILL" and e["side"] == "SELL"]
    assert buys[0]["bar"] == "21" or int(buys[0]["bar"]) == 21          # target[20]=1 known at close of 20 -> open of 21
    assert int(sells[0]["bar"]) == 41
    assert D(buys[0]["price"]) == ExecutionModel().buy_price(D(repr(float(frame["open"].iloc[21]))))


def test_round_trip_costs_are_explicit_and_match_the_model():
    frame = flat_frame(12)
    model = ExecutionModel(taker_fee=D("0.001"), spread_bps=D(2), slippage_bps=D(3))
    result = simulate(frame, targets(frame, ones_from=2, ones_until=6), SimulationConfig(initial_capital=D(1000)), model)
    lost = D(1000) - result.final_equity
    expected = model.round_trip_cost_fraction() * D(1000)
    assert lost > 0 and abs(lost - expected) / expected < D("0.01")
    assert result.costs["fees_quote"] > 0 and result.costs["spread_slippage"] > 0
    assert len(result.trades) == 1 and result.trades[0]["pnl"] < 0


def test_stop_gap_through_fills_at_open_not_at_stop():
    frame = flat_frame(10)
    frame.iloc[6, frame.columns.get_indexer(["open", "high", "low", "close"])] = [80, 80, 79, 79]
    result = simulate(frame, targets(frame, ones_from=1, ones_until=9),
                      SimulationConfig(initial_capital=D(1000), stop_pct=D("0.05")), ZERO_COST)
    stop = next(e for e in result.events if e["kind"] == "FILL" and e.get("reason") == "stop")
    assert D(stop["price"]) == D(80) and result.costs["gap"] > 0          # stop at 95 but gap open at 80
    assert result.final_equity < D(850)


def test_intrabar_stop_triggers_on_the_entry_bar_under_adverse_ordering():
    frame = flat_frame(8)
    frame.iloc[2, frame.columns.get_indexer(["low"])] = 90.0
    result = simulate(frame, targets(frame, ones_from=1, ones_until=7),
                      SimulationConfig(initial_capital=D(1000), stop_pct=D("0.05")), ZERO_COST)
    fills = [e for e in result.events if e["kind"] == "FILL"]
    assert [(e["side"], int(e["bar"])) for e in fills[:2]] == [("BUY", 2), ("SELL", 2)]
    assert D(fills[1]["price"]) == D("95")


def test_reentry_blocked_after_stop_until_target_resets():
    frame = flat_frame(14)
    frame.iloc[4, frame.columns.get_indexer(["low"])] = 80.0
    target = targets(frame, ones_from=1, ones_until=12)
    blocked = simulate(frame, target, SimulationConfig(initial_capital=D(1000), stop_pct=D("0.05")), ZERO_COST)
    free = simulate(frame, target, SimulationConfig(initial_capital=D(1000), stop_pct=D("0.05"), reenter_after_stop=True), ZERO_COST)
    assert sum(1 for e in blocked.events if e["kind"] == "FILL" and e["side"] == "BUY") == 1
    assert sum(1 for e in free.events if e["kind"] == "FILL" and e["side"] == "BUY") > 1


def test_rejections_and_participation_cap_are_modelled():
    frame = flat_frame(30)
    rejecting = simulate(frame, targets(frame, ones_from=1, ones_until=25), SimulationConfig(initial_capital=D(1000)),
                         ExecutionModel(reject_rate=D("0.6"), seed=5))
    assert any(e["kind"] == "REJECTED_BY_EXCHANGE" for e in rejecting.events)
    capped = simulate(frame, targets(frame, ones_from=1, ones_until=25), SimulationConfig(initial_capital=D(10000)),
                      ExecutionModel(max_participation=D("0.02")))   # 2% of 1000 base volume = 20 units per bar
    buys = [D(e["quantity"]) for e in capped.events if e["kind"] == "FILL" and e["side"] == "BUY"]
    assert any(e["kind"] == "PARTIAL_FILL_PARTICIPATION_CAP" for e in capped.events) and all(q <= 20 for q in buys)
    assert len(buys) >= 2


def test_exchange_filters_reject_orders_that_cannot_be_placed():
    from datetime import datetime, timezone
    info = {"symbol": "XXXUSDT", "status": "TRADING", "baseAsset": "XXX", "quoteAsset": "USDT", "orderTypes": ["MARKET"],
            "filters": [{"filterType": "PRICE_FILTER", "minPrice": "0.01", "maxPrice": "1000000", "tickSize": "0.01"},
                        {"filterType": "LOT_SIZE", "minQty": "0.001", "maxQty": "9000", "stepSize": "0.001"},
                        {"filterType": "NOTIONAL", "minNotional": "5", "applyMinToMarket": True, "maxNotional": "9000000",
                         "applyMaxToMarket": False, "avgPriceMins": 5}]}
    filters = SymbolFilters.from_binance_symbol(info, captured_at=datetime(2024, 1, 1, tzinfo=timezone.utc), source="test")
    frame = flat_frame(10)
    tiny = simulate(frame, targets(frame, ones_from=1, ones_until=8), SimulationConfig(initial_capital=D(4)), ZERO_COST, filters)
    assert any(e["kind"] == "REJECTED_FILTERS" for e in tiny.events) and not tiny.trades and tiny.final_equity == D(4)
    ok = simulate(frame, targets(frame, ones_from=1, ones_until=8), SimulationConfig(initial_capital=D(1000)), ZERO_COST, filters)
    assert len(ok.trades) == 1


def test_dust_below_exchange_minimum_stays_in_inventory_and_is_marked():
    from datetime import datetime, timezone
    info = {"symbol": "XXXUSDT", "status": "TRADING", "baseAsset": "XXX", "quoteAsset": "USDT", "orderTypes": ["MARKET"],
            "filters": [{"filterType": "PRICE_FILTER", "minPrice": "0.01", "maxPrice": "1000000", "tickSize": "0.01"},
                        {"filterType": "LOT_SIZE", "minQty": "0.1", "maxQty": "9000", "stepSize": "0.1"},
                        {"filterType": "NOTIONAL", "minNotional": "5", "applyMinToMarket": True, "maxNotional": "9000000",
                         "applyMaxToMarket": False, "avgPriceMins": 5}]}
    filters = SymbolFilters.from_binance_symbol(info, captured_at=datetime(2024, 1, 1, tzinfo=timezone.utc), source="test")
    frame = flat_frame(12, price=37.0)
    result = simulate(frame, targets(frame, ones_from=1, ones_until=6), SimulationConfig(initial_capital=D(1000)),
                      ExecutionModel(taker_fee=D("0.001"), spread_bps=D(0), slippage_bps=D(0), fee_in_base=True), filters)
    assert result.portfolio.base > 0 and result.portfolio.base < D("0.1")          # residual preserved
    assert result.trades and D(result.trades[0]["dust_left"]) == result.portfolio.base
    assert float(result.equity.iloc[-1]) == pytest.approx(float(result.portfolio.cash + result.portfolio.base * D(37)))


@pytest.mark.parametrize("seed", range(6))
def test_conservation_and_no_negative_balances_over_random_paths(seed):
    frame = make_frame(250, seed=seed, vol=0.03)
    rng = np.random.default_rng(seed + 100)
    target = pd.Series(rng.choice([0.0, 0.5, 1.0], size=len(frame)), index=frame.index)
    model = ExecutionModel(reject_rate=D("0.1"), seed=seed, fee_in_base=bool(seed % 2))
    result = simulate(frame, target, SimulationConfig(initial_capital=D(1000), stop_pct=D("0.08")), model)
    assert result.portfolio.cash >= 0 and result.portfolio.base >= 0
    last_close = D(repr(float(frame["close"].iloc[-1])))
    result.portfolio.check_conservation(last_close)
    assert float(result.equity.iloc[-1]) == pytest.approx(float(result.portfolio.equity(last_close)), rel=1e-12)


def test_engine_is_prefix_invariant_and_deterministic():
    frame = make_frame(200, seed=9)
    target = pd.Series(np.where(frame["close"].rolling(10).mean() > frame["close"].rolling(30).mean(), 1.0, 0.0), index=frame.index)
    full = simulate(frame, target)
    prefix = simulate(frame.iloc[:120], target.iloc[:120])
    assert np.allclose(full.equity.iloc[:120].to_numpy(), prefix.equity.to_numpy(), rtol=0, atol=1e-9)
    assert simulate(frame, target).run_hash == full.run_hash
    assert simulate(frame, target, model=ExecutionModel(slippage_bps=D(9))).run_hash != full.run_hash


def test_invalid_data_fails_closed_without_silent_repair():
    frame = make_frame(30)
    broken = frame.copy()
    broken.iloc[5, broken.columns.get_loc("high")] = broken["low"].iloc[5] * 0.5
    with pytest.raises(DataError, match="OHLC_INCONSISTENT"):
        validate_frame(broken)
    with pytest.raises(DataError):
        validate_frame(pd.concat([frame, frame.iloc[:1]]))
    with pytest.raises(DataError):
        simulate(frame, pd.Series(1.0, index=frame.index[::-1]))


# ------------------------------------------------------------------ metrics
def test_metrics_contain_all_required_fields_with_known_values():
    frame = flat_frame(40)
    frame.iloc[10:, frame.columns.get_indexer(["open", "high", "low", "close"])] = 110.0
    result = simulate(frame, targets(frame, ones_from=5, ones_until=20), SimulationConfig(initial_capital=D(1000)), ZERO_COST)
    m = compute_metrics(result, bootstrap_draws=50)
    required = {"net_return", "profit_factor", "expectancy_per_trade", "max_drawdown", "sharpe", "sortino", "calmar",
                "avg_exposure", "time_in_position", "turnover_per_year", "total_costs", "trades", "hit_rate", "avg_win",
                "avg_loss", "top1_share_of_gross_profit", "return_per_unit_exposure", "mean_return_ci95", "sharpe_ci95"}
    assert required <= set(m)
    assert m["trades"] == 1 and m["hit_rate"] == 1.0 and m["top1_share_of_gross_profit"] == pytest.approx(1.0)
    assert m["net_return"] == pytest.approx(0.10, abs=1e-9) and m["total_costs"] == 0


def test_drawdown_and_bootstrap_are_deterministic():
    equity = pd.Series([100, 120, 90, 95, 130.0])
    assert max_drawdown(equity) == pytest.approx(0.25)
    returns = np.random.default_rng(0).normal(0.001, 0.01, 400)
    a = block_bootstrap_ci(returns, np.mean, draws=200)
    assert a == block_bootstrap_ci(returns, np.mean, draws=200) and a[0] < returns.mean() < a[1]
    assert all(math.isnan(x) for x in block_bootstrap_ci(returns[:10], np.mean))


# ------------------------------------------------------------------ causality
def sma_target(df):
    return (df["close"] > df["close"].rolling(20).mean()).astype(float)


def test_causal_generator_passes_prefix_and_future_perturbation():
    frame = make_frame(300, seed=4)
    cuts = [50, 100, 150, 299]
    assert check_prefix_invariance(sma_target, frame, cuts).ok
    assert check_future_perturbation(sma_target, frame, [60, 120, 200]).ok


@pytest.mark.parametrize("name,generator", [
    ("shift_negative", lambda df: (df["close"].shift(-1) > df["close"]).astype(float)),
    ("global_normalisation", lambda df: (df["close"] > df["close"].mean()).astype(float)),
    ("centered_window", lambda df: (df["close"] > df["close"].rolling(11, center=True).mean()).astype(float)),
    ("expanding_quantile_global", lambda df: (df["close"] > df["close"].quantile(0.6)).astype(float)),
])
def test_lookahead_generators_are_detected(name, generator):
    frame = make_frame(300, seed=5)
    prefix = check_prefix_invariance(generator, frame, [50, 100, 150, 299])
    future = check_future_perturbation(generator, frame, [60, 120, 200])
    assert not (prefix.ok and future.ok), name


def test_higher_timeframe_join_uses_only_closed_bars():
    frame = make_frame(48, seed=6, freq="4h")
    daily = resample_ohlcv(frame, "1D")
    naive = daily["close"].reindex(frame.index, method="ffill")
    safe = closed_bar_join(frame.index, daily["close"], pd.Timedelta(days=1))
    first_day_bars = frame.index[:6]
    assert naive.loc[first_day_bars].notna().all()                  # naive join leaks the day's close into its own morning
    assert safe.loc[first_day_bars].isna().all()                    # safe join: unavailable until the day has closed
    assert safe.loc[frame.index[6]] == daily["close"].iloc[0]


def test_resample_drops_incomplete_trailing_bins():
    frame = make_frame(26, seed=7, freq="4h")                       # 4 full days + a partial 5th (2 of 6 bars)
    daily = resample_ohlcv(frame, "1D")
    assert len(daily) == 4
    assert daily["open"].iloc[0] == frame["open"].iloc[0] and daily["close"].iloc[0] == frame["close"].iloc[5]
    assert daily["high"].iloc[0] == frame["high"].iloc[:6].max()


def test_live_strategy_indicators_are_prefix_invariant():
    from research.external_strategy_replication_strategies import Sma200RegimeGatedStrategy

    frame = make_frame(500, seed=8, freq="4h", vol=0.02)
    report = legacy_enriched_causality(Sma200RegimeGatedStrategy(), frame, [250, 300, 400, 499])
    assert report.ok, report.failures


# ------------------------------------------------------------------ shared contract: backtest == LIVE accounting path
class _Session:
    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def add(self, _item):
        pass


def test_replay_through_live_order_path_matches_simulation_accounting(tmp_path, monkeypatch):
    monkeypatch.setattr(executor_module, "get_session", lambda: _Session())
    frame = make_frame(120, seed=12, start=100.0)
    target = pd.Series(0.0, index=frame.index)
    target.iloc[10:30] = 0.5
    target.iloc[45:70] = 0.5
    target.iloc[90:100] = 0.5
    model = ExecutionModel(taker_fee=D("0.001"), spread_bps=D(2), slippage_bps=D(3))
    result = simulate(frame, target, SimulationConfig(initial_capital=D(1000), rebalance_tolerance=D("0.05")), model)
    assert len(result.trades) >= 2
    exchange = ReplayExchange(cash=D(1000), symbol="SIM/USDT", model=model)
    ledger = OrderIntentLedger(tmp_path / "ledger.sqlite3")
    sent = replay_fills_through_live_path(result.events, OrderExecutor(exchange, ledger), exchange)
    assert sent == sum(1 for e in result.events if e["kind"] == "FILL")
    assert exchange.balances["USDT"] == result.portfolio.cash                # exact Decimal equality
    assert exchange.balances["SIM"] == result.portfolio.base
    ledger.check_invariants()
    inventory = ledger.ledger_inventory("SIM/USDT")
    assert inventory["base"] == result.portfolio.base
    assert abs(inventory["quote"] - (result.portfolio.cash - D(1000))) < D("1e-18")
