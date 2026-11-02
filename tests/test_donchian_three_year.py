"""No network, production DML, variants or optimization; synthetic fixtures only."""
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from research import donchian_three_year as study
from strategies.classic_catalog_strategies import ClassicDonchianBreakoutStrategy


FILTERS = [
    {"filterType": "LOT_SIZE", "minQty": "0.001", "maxQty": "999999", "stepSize": "0.001"},
    {"filterType": "MARKET_LOT_SIZE", "minQty": "0", "maxQty": "999999", "stepSize": "0"},
    {"filterType": "NOTIONAL", "minNotional": "5", "maxNotional": "9999999", "applyMinToMarket": True, "applyMaxToMarket": False},
]


def fixture():
    index = pd.date_range("2023-06-01", periods=72, freq="1h", tz="UTC")
    data = pd.DataFrame({"open": 100., "high": 101., "low": 99., "close": 100., "volume": 1.}, index=index)
    data.iloc[20, data.columns.get_indexer(["open", "high", "low", "close"])] = [100, 103, 99, 102]
    data.iloc[21, data.columns.get_indexer(["open", "high", "low", "close"])] = [102, 103, 101, 102]
    return data


def simulate(frame, capital=28, filters=None):
    study.filter_inputs_cached = {"SOLUSDT": {"half_spread": .0001}}
    return study.run_one(frame, "1h", "SOL/USDT", capital, .0013, FILTERS if filters is None else filters, "2023-06-01", "2023-06-04")


def test_real_original_channels_and_causal_next_open():
    frame = fixture()
    calculated = ClassicDonchianBreakoutStrategy().calculate(frame)
    assert calculated.iloc[20].donchian_high == 101
    expanded = study.prepare(frame, "1h")
    first = expanded[expanded.buy].index[0]
    assert first == frame.index[21]
    assert expanded.loc[first, "signal_close"] == 102
    prefix = ClassicDonchianBreakoutStrategy().calculate(frame.iloc[:30])
    altered = frame.copy()
    altered.iloc[30:] *= 10
    pd.testing.assert_frame_equal(ClassicDonchianBreakoutStrategy().calculate(altered).iloc[:30], prefix)


def test_same_entry_bar_dual_touch_stop_wins():
    frame = fixture()
    frame.iloc[21, frame.columns.get_loc("low")] = 97
    frame.iloc[21, frame.columns.get_loc("high")] = 110
    result = simulate(frame)
    trade = result["trades"][0]
    assert pd.Timestamp(trade["entry_time"]) == frame.index[21]
    assert trade["entry_price"] == 102
    assert trade["exit_reason"] == "stop_loss"
    assert trade["exit_price"] == pytest.approx(102 * .98)
    assert trade["entry_bar"] + 1 == trade["exit_bar"]
    assert result["metrics"]["entry_rejections"] == 0
    assert Decimal(str(trade["quantity"])) % Decimal(".001") == 0


def test_gap_stop_at_open_not_unreachable_level():
    frame = fixture()
    frame.iloc[22, frame.columns.get_indexer(["open", "high", "low", "close"])] = [90, 91, 89, 90]
    trade = simulate(frame)["trades"][0]
    assert trade["exit_price"] == 90
    assert trade["exit_reason"] == "stop_loss"
    assert trade["exit_time"] == frame.index[22].isoformat()


def test_gap_invalid_original_levels_rejected_not_recentered():
    frame = fixture()
    frame.iloc[21, frame.columns.get_indexer(["open", "high", "low", "close"])] = [90, 91, 89, 90]
    result = simulate(frame)
    assert result["metrics"]["entry_rejections"] == 1
    assert result["metrics"]["trades"] == 0
    assert "stop_loss" in next(iter(result["metrics"]["rejection_reasons"]))


def test_final_forced_close_and_cash_cost_identity():
    frame = fixture()
    frame.iloc[21:, frame.columns.get_indexer(["open", "high", "low", "close"])] = [102, 103, 101, 102]
    result = simulate(frame, 37)
    assert len(result["trades"]) == 1
    trade = result["trades"][0]
    assert trade["exit_reason"] == "horizon"
    assert pd.Timestamp(trade["exit_time"]) < pd.Timestamp("2023-06-04", tz="UTC")
    assert result["metrics"]["net_USDT"] == pytest.approx(-result["metrics"]["costs_total"])
    assert sum(result["metrics"][key] for key in ("fees", "spread", "slippage")) == pytest.approx(result["metrics"]["costs_total"])
    assert "Trade aberto" in "\n".join(result["execution_log"]["flow"])


def test_initial_warmup_no_earlier_entries():
    result = simulate(fixture())
    assert pd.Timestamp(result["metrics"]["first_eligible_open"]) == fixture().index[21]
    assert all(pd.Timestamp(t["entry_time"]) >= fixture().index[21] for t in result["trades"])


def test_holdout_rejected_before_simulation():
    with pytest.raises(AssertionError):
        study.run_one(fixture(), "1h", "SOL/USDT", 28, .0013, FILTERS, "2026-05-01", "2026-06-02")


def test_readonly_engine_rejects_other_database_or_host():
    for url in ("sqlite://", "mysql+pymysql://root@remote/crypto_bot", "mysql+pymysql://root@localhost/other"):
        with pytest.raises(ValueError):
            study.readonly_engine(url)


def test_bootstrap_omits_insufficient_years():
    assert study.bootstrap_lower([[{"pnl": 1}] * 29] * 3) is None


def test_statistics_top3_is_sensitivity_not_strategy():
    trades = [{"pnl": v, "cost": .1, "gross": v + .1, "holding_hours": 2} for v in (1., 2., 3., -1.)]
    metrics = study.statistics(trades, 28, np.array([28., 29., 27., 33.]), 365, .0013, .0001)
    assert metrics["net_USDT"] == 5
    assert metrics["net_without_best3"] == -1
    assert metrics["profit_factor"] == 6
    assert metrics["top3_share_gross_winning_net_pnl"] == 1