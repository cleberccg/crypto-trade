"""Etapa 3: filtros exatos da Binance, dimensionamento sem piso silencioso e protecoes financeiras.

Os filtros abaixo sao FIXTURES SINTETICAS (formato do exchangeInfo), nao os filtros atuais da exchange.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

import pytest

from risk.exchange_filters import (
    FilterError,
    SymbolFilters,
    check_market_order,
    floor_market_quantity,
    minimum_market_quantity,
    round_price,
)
from risk.protections import (
    AccountSnapshot,
    CircuitBreaker,
    ProtectionConfig,
    emergency_stop_triggered,
    evaluate_protections,
    simulate_protective_stop,
)
from risk.sizing import SizingPolicy, SizingRequest, minimum_operational_capital, size_long_position

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def symbol_info(**overrides):
    info = {
        "symbol": "BNBUSDT", "status": "TRADING", "baseAsset": "BNB", "quoteAsset": "USDT",
        "baseAssetPrecision": 8, "quoteAssetPrecision": 8,
        "orderTypes": ["LIMIT", "MARKET", "STOP_LOSS", "STOP_LOSS_LIMIT"],
        "filters": [
            {"filterType": "PRICE_FILTER", "minPrice": "0.01000000", "maxPrice": "100000.00000000", "tickSize": "0.01000000"},
            {"filterType": "LOT_SIZE", "minQty": "0.00100000", "maxQty": "9000.00000000", "stepSize": "0.00100000"},
            {"filterType": "NOTIONAL", "minNotional": "5.00000000", "applyMinToMarket": True,
             "maxNotional": "9000000.00000000", "applyMaxToMarket": False, "avgPriceMins": 5},
            {"filterType": "MARKET_LOT_SIZE", "minQty": "0.00000000", "maxQty": "1000.00000000", "stepSize": "0.00000000"},
        ],
    }
    info.update(overrides)
    return info


def make_filters(**overrides):
    return SymbolFilters.from_binance_symbol(symbol_info(**overrides), captured_at=NOW, source="synthetic-fixture")


def policy(**kwargs):
    values = dict(risk_per_trade_pct=D("0.01"), max_stake_pct=D("0.2"))
    values.update(kwargs)
    return SizingPolicy(**values)


def request(capital="1000", entry="700", stop="665", available=None, **kwargs):
    capital = D(capital)
    return SizingRequest(symbol="BNB/USDT", entry_price=D(entry), stop_price=D(stop), total_capital=capital,
                         available_capital=D(available) if available is not None else capital,
                         reserved_capital=kwargs.pop("reserved", D(0)), filters=kwargs.pop("filters", make_filters()),
                         now=NOW, **kwargs)


# ------------------------------------------------------------------ filters
def test_filters_are_parsed_exactly_and_market_lot_zero_step_is_absent():
    f = make_filters()
    assert f.lot_step == D("0.001") and f.tick_size == D("0.01") and f.min_notional == D(5)
    assert not f.market_step and f.min_notional_applies_to_market and f.avg_price_mins == 5


def test_legacy_min_notional_filter_is_supported_and_missing_notional_fails_closed():
    legacy = symbol_info()
    legacy["filters"] = [x for x in legacy["filters"] if x["filterType"] != "NOTIONAL"] + [
        {"filterType": "MIN_NOTIONAL", "minNotional": "10.0", "applyToMarket": False, "avgPriceMins": 5}]
    parsed = SymbolFilters.from_binance_symbol(legacy, captured_at=NOW, source="s")
    assert parsed.min_notional == 10 and not parsed.min_notional_applies_to_market
    broken = symbol_info()
    broken["filters"] = [x for x in broken["filters"] if x["filterType"] not in ("NOTIONAL",)]
    with pytest.raises(FilterError, match="MISSING_NOTIONAL_FILTER"):
        SymbolFilters.from_binance_symbol(broken, captured_at=NOW, source="s")
    with pytest.raises(FilterError):
        SymbolFilters.from_binance_symbol(symbol_info(filters=[]), captured_at=NOW, source="s")


def test_quantity_is_only_ever_rounded_down_and_respects_both_steps():
    f = make_filters()
    assert floor_market_quantity(f, D("1.23456")) == D("1.234")
    market_step = symbol_info()
    market_step["filters"][3] = {"filterType": "MARKET_LOT_SIZE", "minQty": "0.01", "maxQty": "100", "stepSize": "0.01"}
    f2 = SymbolFilters.from_binance_symbol(market_step, captured_at=NOW, source="s")
    assert floor_market_quantity(f2, D("1.239")) == D("1.23")
    assert minimum_market_quantity(f2, D("700"), D("0.02")) == D("0.01")


def test_minimum_quantity_rounds_up_to_clear_notional_with_buffer():
    f = make_filters()
    qty = minimum_market_quantity(f, D("700"), D("0.02"))
    assert qty == D("0.008") and qty * 700 >= 5 * D("1.02")


def test_market_order_checks_report_reasons_instead_of_adjusting():
    f = make_filters()
    assert check_market_order(f, D("0.01"), D("700"), now=NOW).ok
    reasons = check_market_order(f, D("0.0105"), D("700"), now=NOW).reasons
    assert "QUANTITY_NOT_MULTIPLE_OF_STEP:0.00100000" in reasons or any(r.startswith("QUANTITY_NOT_MULTIPLE") for r in reasons)
    assert "BELOW_MIN_NOTIONAL" in check_market_order(f, D("0.007"), D("700"), now=NOW).reasons
    assert "BELOW_MIN_QTY" in check_market_order(f, D("0.0005"), D("10000"), now=NOW).reasons
    assert "ABOVE_MAX_QTY" in check_market_order(f, D("9001"), D("1"), now=NOW).reasons
    assert "FILTERS_STALE_OR_FUTURE" in check_market_order(f, D("0.01"), D("700"), now=NOW + timedelta(days=2)).reasons


def test_filter_applicability_by_order_type_and_status():
    no_market_notional = symbol_info()
    no_market_notional["filters"][2]["applyMinToMarket"] = False
    f = SymbolFilters.from_binance_symbol(no_market_notional, captured_at=NOW, source="s")
    assert check_market_order(f, D("0.001"), D("700"), now=NOW).ok  # notional minimum not applied to MARKET
    halted = make_filters(status="BREAK")
    assert any(r.startswith("SYMBOL_NOT_TRADING") for r in check_market_order(halted, D("0.01"), D("700"), now=NOW).reasons)
    limit_only = make_filters(orderTypes=["LIMIT"])
    assert "MARKET_ORDERS_NOT_ALLOWED" in check_market_order(limit_only, D("0.01"), D("700"), now=NOW).reasons


def test_price_rounding_uses_tick_size():
    f = make_filters()
    assert round_price(f, D("700.019"), up=False) == D("700.01") and round_price(f, D("700.011"), up=True) == D("700.02")


# ------------------------------------------------------------------ sizing
def test_sizing_separates_capital_and_recomputes_final_risk():
    decision = size_long_position(policy(), request())
    assert decision.approved and decision.quantity == D("0.265") and decision.notional == D("185.5")
    assert decision.risk_budget == D("10") and decision.stop_distance == D(35)
    assert decision.risk_amount_final <= decision.risk_budget and decision.risk_pct_final <= D("0.01")
    assert decision.expected_entry_fee > 0 and decision.expected_exit_fee > 0 and decision.slippage_allowance > 0


def test_remote_stop_with_small_account_is_rejected_not_floored():
    # 29.5 USDT with a 99% stop (current LIVE shape): risk budget 0.295 USDT cannot buy one valid lot.
    decision = size_long_position(policy(), request(capital="29.5", entry="787", stop="7.87"))
    assert not decision.approved and decision.quantity == 0
    assert any(r.startswith("QUANTITY_ZERO_UNDER_LIMIT") for r in decision.reasons)


def test_exchange_minimum_above_risk_limit_rejects_with_explicit_reason():
    decision = size_long_position(policy(), request(capital="20"))
    assert not decision.approved
    assert any(r.startswith("BELOW_EXCHANGE_MINIMUM_UNDER_RISK_LIMIT") for r in decision.reasons)


def test_no_floor_ever_increases_risk_over_a_grid():
    for capital in ("20", "35", "50", "100", "250", "500", "1000"):
        for stop_pct in ("0.01", "0.03", "0.05", "0.10", "0.25"):
            entry = D("700")
            decision = size_long_position(policy(), request(capital=capital, entry="700", stop=str(entry * (1 - D(stop_pct)))))
            if decision.approved:
                assert decision.risk_pct_final <= D("0.01")
                assert decision.notional <= D(capital) * D("0.2") * D("1.001")
                assert decision.quantity % D("0.001") == 0 and decision.check.ok


def test_stake_cash_and_exposure_caps_bind_and_never_raise_quantity():
    tight_stake = size_long_position(policy(max_stake_pct=D("0.05")), request(stop="690"))
    assert tight_stake.approved and tight_stake.notional <= D("50.1") and min(tight_stake.limits, key=tight_stake.limits.get) == "stake"
    little_cash = size_long_position(policy(cash_reserve=D("4")), request(available="40", stop="690"))
    assert little_cash.approved and little_cash.quantity * D("700") * D("1.001") * D("1.001") <= D("36")
    reserved = size_long_position(policy(), request(available="1000", reserved=D(998), stop="690"))
    assert not reserved.approved
    exposed = size_long_position(policy(max_asset_exposure_pct=D("0.3")), request(asset_exposure=D("295"), stop="690"))
    assert not exposed.approved
    aggregate = size_long_position(policy(max_aggregate_exposure_pct=D("0.5")), request(aggregate_exposure=D("500"), stop="690"))
    assert not aggregate.approved


def test_score_factor_can_only_reduce_size_and_invalid_inputs_fail_closed():
    full = size_long_position(policy(), request())
    half = size_long_position(policy(), request(score_factor=D("0.5")))
    assert half.quantity < full.quantity
    assert not size_long_position(policy(), request(score_factor=D("1.5"))).approved
    assert not size_long_position(policy(), request(stop="700")).approved
    assert not size_long_position(policy(), request(capital="0")).approved


def test_minimum_operational_capital_is_a_threshold_for_the_limits():
    p = policy()
    for stop in ("665", "630", "560"):
        minimum = minimum_operational_capital(p, make_filters(), D("700"), D(stop))
        above = size_long_position(p, request(capital=str(minimum.capital * D("1.001")), stop=stop))
        below = size_long_position(p, request(capital=str(minimum.capital * D("0.95")), stop=stop))
        assert above.approved, (stop, minimum)
        assert not below.approved
        assert minimum.binding in minimum.components


# ------------------------------------------------------------------ protections
def snapshot(**kwargs):
    values = dict(total_equity=D(100), peak_equity=D(100), day_start_equity=D(100), data_age=timedelta(seconds=10))
    values.update(kwargs)
    return AccountSnapshot(**values)


CONFIG = ProtectionConfig(max_asset_exposure_pct=D("0.3"), max_aggregate_exposure_pct=D("0.5"),
                          max_daily_loss_pct=D("0.03"), max_drawdown_pct=D("0.15"), max_data_age=timedelta(minutes=5),
                          max_consecutive_execution_failures=3, max_connectivity_failures=5, emergency_stop_pct=D("0.08"))


def test_clean_account_allows_entries_and_exits():
    decision = evaluate_protections(CONFIG, snapshot())
    assert decision.entries_allowed and decision.exits_allowed and not decision.reasons


@pytest.mark.parametrize("kwargs,expected", [
    (dict(total_equity=D("96.9")), "DAILY_LOSS"),
    (dict(total_equity=D(84), day_start_equity=D(84)), "DRAWDOWN"),
    (dict(data_age=timedelta(minutes=6)), "STALE_DATA"),
    (dict(data_age=None), "STALE_DATA"),
    (dict(consecutive_execution_failures=3), "EXECUTION_FAILURES"),
    (dict(connectivity_failures=5), "CONNECTIVITY"),
    (dict(inconsistency_reasons=("UNCERTAIN_ORDER",)), "INCONSISTENCY"),
])
def test_each_protection_blocks_entries_but_never_exits(kwargs, expected):
    decision = evaluate_protections(CONFIG, snapshot(**kwargs))
    assert not decision.entries_allowed and decision.exits_allowed
    assert any(expected in reason for reason in decision.reasons)


def test_exposure_limits_consider_the_proposed_order():
    snap = snapshot(asset_exposures={"BNB/USDT": D(25), "ETH/USDT": D(20)})
    assert evaluate_protections(CONFIG, snap, symbol="BNB/USDT", proposed_notional=D(4)).entries_allowed
    assert "ASSET_EXPOSURE_LIMIT" in evaluate_protections(CONFIG, snap, symbol="BNB/USDT", proposed_notional=D(6)).reasons
    assert "AGGREGATE_EXPOSURE_LIMIT" in evaluate_protections(CONFIG, snap, symbol="SOL/USDT", proposed_notional=D(6)).reasons


def test_disabled_protections_do_not_block():
    assert evaluate_protections(ProtectionConfig(), snapshot(total_equity=D(1), data_age=None)).entries_allowed


def test_circuit_breaker_latches_loss_and_requires_operator_reset():
    breaker = CircuitBreaker(CONFIG)
    assert breaker.evaluate(snapshot(), now=NOW).entries_allowed
    assert not breaker.evaluate(snapshot(total_equity=D(80), day_start_equity=D(80)), now=NOW).entries_allowed
    recovered = breaker.evaluate(snapshot(), now=NOW)  # equity recovered, still latched
    assert not recovered.entries_allowed and recovered.exits_allowed and breaker.tripped
    with pytest.raises(ValueError):
        breaker.reset(" ", "x")
    breaker.reset("op", "reviewed")
    assert breaker.evaluate(snapshot(), now=NOW).entries_allowed


def test_connectivity_and_stale_data_clear_without_operator():
    breaker = CircuitBreaker(CONFIG)
    assert not breaker.evaluate(snapshot(connectivity_failures=9), now=NOW).entries_allowed
    assert breaker.evaluate(snapshot(), now=NOW).entries_allowed and not breaker.tripped


def test_emergency_stop_is_independent_of_the_strategy_signal():
    assert emergency_stop_triggered(D(100), D(91.9), D("0.08")) and not emergency_stop_triggered(D(100), D(92.5), D("0.08"))
    assert not emergency_stop_triggered(D(100), D(1), None)


def test_protective_order_simulation_documents_gap_behavior():
    path = [D(101), D(99), D(94)]
    market = simulate_protective_stop("stop_market", D(99), None, path)
    assert market.filled and market.fill_price == D(99) and market.slippage_vs_stop == 0
    gap = simulate_protective_stop("stop_market", D(99), None, [D(101), D(94)])
    assert gap.filled and gap.fill_price == D(94) and gap.slippage_vs_stop == D(5)  # gap-through = slippage
    limit = simulate_protective_stop("stop_limit", D(99), D("98"), [D(101), D(94), D(93)])
    assert not limit.filled and limit.note == "GAPPED_BELOW_LIMIT_UNFILLED"  # protection did NOT protect
    ok = simulate_protective_stop("stop_limit", D(99), D("98"), [D(101), D("98.5")])
    assert ok.filled and ok.fill_price == D("98.5")
    assert not simulate_protective_stop("stop_market", D(99), None, [D(101), D(100)]).filled
    with pytest.raises(ValueError):
        simulate_protective_stop("stop_limit", D(99), D(100), [D(95)])
