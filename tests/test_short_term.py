"""Testes offline: nunca instancia exchange ou banco real."""
from dataclasses import replace
import pytest
from config.settings import settings
from execution.short_term import LiveSizingAdapter, ShortTermConfig


@pytest.fixture
def adapter(monkeypatch):
    monkeypatch.setattr(settings, 'small_account_mode', True)
    monkeypatch.setattr(settings, 'trading', replace(settings.trading, stake_amount_pct=.30,
        min_free_usdt_reserve=4., min_operational_stake_usdt=7.,
        max_operational_stake_usdt=10., min_notional_buffer_pct=.40))
    monkeypatch.setattr(settings, 'risk', replace(settings.risk, max_risk_per_trade_pct=.01))
    return LiveSizingAdapter('BNB/USDT', [
        {'filterType':'LOT_SIZE','minQty':'0.001','maxQty':'900000','stepSize':'0.001'},
        {'filterType':'MARKET_LOT_SIZE','minQty':'0','maxQty':'5000','stepSize':'0'},
        {'filterType':'NOTIONAL','minNotional':'5','maxNotional':'9000000',
         'applyMinToMarket':True,'applyMaxToMarket':False}])


def evaluate(adapter, capital):
    return adapter.evaluate_trade(portfolio_value=capital, entry_price=600.,
        stop_loss=588., take_profit=624., strategy_score=1.)


def test_reproduces_28_usdt_block_without_live_adjustment(adapter, monkeypatch):
    monkeypatch.setattr(settings, 'small_account_mode', False)
    monkeypatch.setattr(settings, 'trading', replace(settings.trading, stake_amount_pct=.02))
    with pytest.raises(ValueError, match='invalido|Notional'):
        evaluate(adapter, 28.)


@pytest.mark.parametrize('capital,quantity', [(28., .014), (37.45462283, .018)])
def test_small_capital_live_sizing_is_executable(adapter, capital, quantity):
    result = evaluate(adapter, capital)
    assert result.stake_amount == pytest.approx(quantity * 600.)
    assert result.quantity == pytest.approx(quantity)


def test_operational_floor_reuses_live_method(adapter):
    result = evaluate(adapter, 15.)
    assert result.stake_amount == pytest.approx(7.2)


def test_fee_cannot_consume_reserve(adapter):
    with pytest.raises(ValueError, match='Saldo insuficiente'):
        evaluate(adapter, 11.205)


def test_insufficient_balance(adapter):
    with pytest.raises(ValueError):
        evaluate(adapter, 5.)


@pytest.mark.parametrize('quantity', [0, -1, float('nan'), float('inf'), .001, .0121, 5001])
def test_invalid_quantity_and_dust(adapter, quantity):
    with pytest.raises(ValueError):
        adapter.validate_quantity(quantity, 600.)


def test_market_max_notional(adapter):
    adapter.filters['NOTIONAL'].update(applyMaxToMarket=True, maxNotional='7')
    with pytest.raises(ValueError, match='maximo'):
        adapter.validate_quantity('.014', 600)


def test_reference_price_is_used(adapter):
    with pytest.raises(ValueError, match='invalido|Notional'):
        adapter.validate_quantity('.014', 600, reference_price=300)


def test_no_live_bypass():
    for tf in ('5m', '15m'):
        with pytest.raises(RuntimeError, match='NAO APTO'):
            ShortTermConfig('BNB/USDT', tf).require_live_ready()
    with pytest.raises(ValueError):
        ShortTermConfig('BNB/USDT', '4h')


