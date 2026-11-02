"""Preparacao offline de curto prazo. Nao inicia workers nem envia ordens.

O adapter reproduz o ajuste operacional do LIVE sem tocar nas formulas de risco.
A ativacao permanece indisponivel ate haver edge e isolamento compartilhado.
"""
from dataclasses import dataclass, replace
from decimal import Decimal, ROUND_DOWN
from types import SimpleNamespace


def positive(value):
    number = Decimal(str(value))
    if not number.is_finite() or number <= 0:
        raise ValueError('Filtro/preco/capital invalido')
    return number


@dataclass(frozen=True)
class ShortTermConfig:
    symbol: str
    timeframe: str
    capital_limit: float = 10.0
    max_positions: int = 1
    loss_limit: float = 1.0

    def __post_init__(self):
        if self.symbol not in {'BTC/USDT', 'ETH/USDT', 'SOL/USDT', 'BNB/USDT'}:
            raise ValueError('Ativo nao permitido')
        if self.timeframe not in {'5m', '15m'}:
            raise ValueError('Timeframe nao permitido')
        positive(self.capital_limit)
        positive(self.loss_limit)
        if self.max_positions != 1 or self.loss_limit >= self.capital_limit:
            raise ValueError('Limites experimentais invalidos')

    def require_live_ready(self):
        # Nao ha bypass por variavel de ambiente nem parametro de CLI.
        raise RuntimeError('NAO APTO PARA LIVE: edge, idempotencia e isolamento pendentes')


class LiveSizingAdapter:
    """RiskManager + ajuste SMALL_ACCOUNT_MODE real + filtros MARKET offline.

    Recebe snapshot publico, nunca um cliente de trading. O custo e reserva sao
    verificados depois do arredondamento. O adapter nao eleva capital disponivel.
    reference_price deve ser o preco medio exigido pela Binance em preflight;
    em historico e uma aproximacao explicita pelo preco de execucao.
    """
    def __init__(self, symbol, filters, cost_per_side=0.0013, risk_manager=None):
        from execution.live_risk_service import LiveRiskService
        from risk.risk_manager import RiskManager
        self.symbol = symbol
        self.filters = {f['filterType']: dict(f) for f in filters}
        positive(cost_per_side)
        self.cost = Decimal(str(cost_per_side))
        self.risk = risk_manager or RiskManager()
        self.service = LiveRiskService(SimpleNamespace(exchange=self), risk_manager=self.risk,
                                       portfolio_value_provider=object())
        self.rejected = 0
        self.fetch_symbol_trading_filters(symbol)

    def fetch_symbol_trading_filters(self, symbol):
        if symbol != self.symbol:
            raise ValueError('Snapshot pertence a outro ativo')
        lot = self.filters['LOT_SIZE']
        minimum = []
        for name, flag in [('MIN_NOTIONAL', 'applyToMarket'), ('NOTIONAL', 'applyMinToMarket')]:
            item = self.filters.get(name)
            if item and item.get(flag, False):
                minimum.append(positive(item['minNotional']))
        if not minimum:
            raise ValueError('Filtro notional MARKET ausente')
        return {'min_notional': float(max(minimum)), 'min_qty': float(positive(lot['minQty'])),
                'step_size': float(positive(lot['stepSize']))}

    def validate_quantity(self, quantity, price, reference_price=None):
        q, p = positive(quantity), positive(price if reference_price is None else reference_price)
        for name in ('LOT_SIZE', 'MARKET_LOT_SIZE'):
            if name not in self.filters:
                raise ValueError('Filtros de quantidade incompletos')
            f = self.filters[name]
            for field in ('minQty', 'maxQty', 'stepSize'):
                value = Decimal(str(f[field]))
                if not value.is_finite() or value < 0:
                    raise ValueError('Filtro invalido')
                if value and ((field == 'minQty' and q < value) or
                              (field == 'maxQty' and q > value) or
                              (field == 'stepSize' and q % value != 0)):
                    raise ValueError('Quantidade rejeitada: ' + name + '/' + field)
        for name, lo, hi in [('MIN_NOTIONAL', 'applyToMarket', None),
                             ('NOTIONAL', 'applyMinToMarket', 'applyMaxToMarket')]:
            f = self.filters.get(name, {})
            if f.get(lo) and q * p < positive(f['minNotional']):
                raise ValueError('Notional abaixo do minimo')
            if hi and f.get(hi) and q * p > positive(f['maxNotional']):
                raise ValueError('Notional acima do maximo')
        return q

    def evaluate_trade(self, **kwargs):
        from config.settings import settings
        try:
            params = self.risk.evaluate_trade(**kwargs)
            self.service._apply_small_account_adjustment(
                symbol=self.symbol, entry_price=kwargs['entry_price'],
                portfolio_value=kwargs['portfolio_value'], risk_params=params)
            step = positive(self.filters['LOT_SIZE']['stepSize'])
            q = (positive(params.quantity) / step).to_integral_value(rounding=ROUND_DOWN) * step
            self.validate_quantity(q, kwargs['entry_price'])
            stake = q * positive(kwargs['entry_price'])
            free_after = positive(kwargs['portfolio_value']) - stake * (1 + self.cost)
            reserve = Decimal(str(settings.trading.min_free_usdt_reserve))
            if not reserve.is_finite() or reserve < 0 or free_after < reserve:
                raise ValueError('Saldo insuficiente apos custos e reserva')
            # Atualiza apenas campos de execucao; formulas de risco permanecem intactas.
            return replace(params, quantity=float(q), quantity_after_cap=float(q), stake_amount=float(stake))
        except ValueError:
            self.rejected += 1
            raise

    def check_trailing_stop(self, *args):
        return self.risk.check_trailing_stop(*args)
