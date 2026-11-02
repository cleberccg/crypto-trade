"""Auditoria econômica offline. Stdlib apenas; nunca importa a aplicação.

Default: imprime o relatório. --write grava SOMENTE o relatório fixo autorizado.
Lê apenas o PRIMEIRO registro (metadados públicos) do arquivo gzip existente;
não itera registros de candles, não consulta rede, conta, dotenv ou banco.
Testes: executar tests/test_spot_economic_audit.py diretamente com Python -I -B.
"""
from __future__ import annotations

import argparse
import ast
import gzip
import hashlib
import json
import math
import sys
from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / 'optimization/results/spot_economic_audit.md'
ARCHIVE = ROOT / 'optimization/results/spot_market_selection.jsonl.gz'
CAPITALS = (28, 37, 50, 100, 250, 500, 1000)
SYMBOLS = ('BTCUSDT', 'ETHUSDT', 'BNBUSDT', 'SOLUSDT')
D = Decimal


def number(value, *, positive=False):
    result = D(str(value))
    if not result.is_finite() or result < 0 or (positive and result == 0):
        raise ValueError('Número inválido')
    return result


def rate(value):
    result = number(value)
    if result >= 1:
        raise ValueError('Taxa deve ser menor que um')
    return result


def grid(value, step, *, up=False):
    value, step = number(value), number(step)
    if step == 0:  # Filtro explicitamente desativado na Binance.
        return value
    return (value / step).to_integral_value(rounding=ROUND_CEILING if up else ROUND_FLOOR) * step


def extract_functions(relative_path, names, class_name=None):
    """Reusa funções puras existentes, sem executar imports/top-level de produção."""
    path = ROOT / relative_path
    tree = ast.parse(path.read_bytes().decode('utf-8').lstrip('\ufeff'))
    nodes = tree.body
    if class_name:
        nodes = next(n for n in nodes if isinstance(n, ast.ClassDef) and n.name == class_name).body
    selected = [n for n in nodes if isinstance(n, ast.FunctionDef) and n.name in names]
    if {n.name for n in selected} != set(names):
        raise ValueError('Contrato de reuso mudou: ' + relative_path)
    namespace = {'Decimal': D, 'ROUND_DOWN': ROUND_FLOOR}
    if class_name:
        namespace.update(extract_functions(relative_path, ['positive']))
    exec(compile(ast.Module(body=selected, type_ignores=[]), str(path), 'exec'), namespace)
    return {name: namespace[name] for name in names}


def load_public_metadata():
    with gzip.open(ARCHIVE, 'rt', encoding='utf-8') as stream:
        first_line = next(stream)  # Intencional: nunca consumir o restante do arquivo.
    record = json.loads(first_line)
    if record['kind'] != 'meta':
        raise ValueError('Primeiro registro não é metadado público')
    meta = record['data']
    symbols = {s['symbol']: s for s in meta['exchange_info']['symbols'] if s['symbol'] in SYMBOLS}
    books = {b['symbol']: b for b in meta['booktickers'] if b['symbol'] in SYMBOLS}
    if set(symbols) != set(SYMBOLS) or set(books) != set(SYMBOLS):
        raise ValueError('Snapshot público incompleto')
    return meta['observed_start'], symbols, books, hashlib.sha256(first_line.encode()).hexdigest()


@dataclass(frozen=True)
class Execution:
    entry: str
    exit: str
    maker_fee: float = .001
    taker_fee: float = .001
    spread: float = .0002  # Completo: 2 bps, HIPÓTESE reaproveitada dos relatórios.
    slip: float = .0002
    adverse_maker: float = 0.
    capture: bool = False

    def factors(self):
        if self.entry not in ('M', 'T') or self.exit not in ('M', 'T'):
            raise ValueError('Modalidade inválida')
        fm, ft, s, slip, adverse = map(float, map(rate, (
            self.maker_fee, self.taker_fee, self.spread, self.slip, self.adverse_maker)))
        # Maker mid é conservador em preço e ainda condicional a fill; capture é teto idealizado.
        buy = (1 + s / 2) * (1 + slip) if self.entry == 'T' else (1 - s / 2 if self.capture else 1) * (1 + adverse)
        sell = (1 - s / 2) * (1 - slip) if self.exit == 'T' else (1 + s / 2 if self.capture else 1) * (1 - adverse)
        return buy * (1 + (ft if self.entry == 'T' else fm)), sell * (1 - (ft if self.exit == 'T' else fm))

    def net(self, gross_move):
        move = float(gross_move)
        if not math.isfinite(move) or move < -1:
            raise ValueError('Movimento inválido')
        buy, sell = self.factors()
        return (1 + move) * sell / buy - 1

    def required(self, net_target=0.):
        target = float(net_target)
        if not math.isfinite(target) or target < 0:
            raise ValueError('Meta inválida')
        buy, sell = self.factors()
        return (1 + target) * buy / sell - 1


MODES = {'TT': Execution('T', 'T'), 'MT': Execution('M', 'T'),
         'TM': Execution('T', 'M'), 'MM': Execution('M', 'M')}


@lru_cache(maxsize=1)
def market_validator():
    return extract_functions('execution/short_term.py', ['validate_quantity'], 'LiveSizingAdapter')['validate_quantity']


def validate(q, p, filters, *, market=True, reference=None):
    """MARKET reusa exatamente o validador offline existente; LIMIT adiciona PRICE_FILTER."""
    q, p = number(q, positive=True), number(p, positive=True)
    by_type = {f['filterType']: f for f in filters}
    if market:
        validator = market_validator()
        validator(SimpleNamespace(filters=by_type), q, p, reference)
        return
    lot, price = by_type['LOT_SIZE'], by_type['PRICE_FILTER']
    for value, item, lo, hi, step in ((q, lot, 'minQty', 'maxQty', 'stepSize'),
                                      (p, price, 'minPrice', 'maxPrice', 'tickSize')):
        lower, upper, quantum = (number(item[k]) for k in (lo, hi, step))
        if (lower and value < lower) or (upper and value > upper) or (quantum and value % quantum):
            raise ValueError('LOT_SIZE/PRICE_FILTER')
    for name in ('MIN_NOTIONAL', 'NOTIONAL'):
        f = by_type.get(name)
        if f and (q * p < number(f['minNotional'], positive=True) or
                  (name == 'NOTIONAL' and number(f['maxNotional']) and q * p > number(f['maxNotional']))):
            raise ValueError('NOTIONAL LIMIT')


def inventory(capital, price, filters, *, fraction='.30', reserve='4', move='0',
              fee='.001', base_entry=True, base_exit=False, filled='1'):
    """Contabilidade Decimal. Fee base não é debitado novamente em USDT.

    PnL realizado exclui residual, cuja marcação é exibida separadamente. Partial
    fill é fração hipotética da ordem: minNotional não se aplica a cada match.
    """
    c, p = number(capital), number(price, positive=True)
    f, part = rate(fee), number(filled)
    frac, res = number(fraction), number(reserve)
    if frac > 1 or part > 1 or D(str(move)) < -1:
        raise ValueError('Cenário inválido')
    step = number(next(x['stepSize'] for x in filters if x['filterType'] == 'LOT_SIZE'), positive=True)
    budget = min(c * frac, max(D(0), c - res))
    quote_multiplier = D(1) if base_entry else 1 + f
    ordered = grid(budget / (p * quote_multiplier), step)
    qty = ordered * part
    debit = qty * p * quote_multiplier
    entry_fee_base = qty * f if base_entry else D(0)
    owned = qty - entry_fee_base
    sell = grid(owned / (1 + f) if base_exit else owned, step)
    residual = owned - sell * (1 + f) if base_exit else owned - sell
    exit_p = p * (1 + D(str(move)))
    proceeds = sell * exit_p * (D(1) if base_exit else 1 - f)
    def accepted(quantity, price):
        try:
            validate(quantity, price, filters)
            return True
        except ValueError:
            return False
    entry_ok = accepted(ordered, p)
    exit_ok = exit_p > 0 and accepted(sell, exit_p)
    cash_multiplier = sell * p * (D(1) if base_exit else 1 - f)
    marked_multiplier = cash_multiplier + residual * p
    # Sem saída válida não alegar lucro realizado nem venda fictícia.
    return {'ordered': ordered, 'filled': qty, 'owned': owned, 'sell': sell,
            'entry_ok': entry_ok, 'exit_ok': exit_ok, 'debit': debit,
            'free': c - debit, 'entry_fee_usdt_equiv': qty * p * f,
            'residual_qty': residual, 'residual_mark_usdt': residual * exit_p,
            'pnl_cash': proceeds - debit if entry_ok and exit_ok else None,
            'pnl_marked': proceeds + residual * exit_p - debit if entry_ok and exit_ok else None,
            'breakeven_cash': debit / cash_multiplier - 1 if cash_multiplier else None,
            'breakeven_marked': debit / marked_multiplier - 1 if marked_multiplier else None,
            'committed_pct': debit / c * 100 if c else D(0),
            'quantity_rounding_cash': budget - ordered * p * quote_multiplier}


def risk_case(mode, stop, target, win_rate):
    if not 0 < stop < 1 or target <= 0 or not 0 <= win_rate <= 1:
        raise ValueError('Risco inválido')
    win = mode.net(target)
    # Stop urgente NUNCA recebe economia maker de saída.
    urgent = Execution(mode.entry, 'T', mode.maker_fee, mode.taker_fee,
                       mode.spread, mode.slip, mode.adverse_maker, mode.capture)
    loss = urgent.net(-stop)
    threshold = -loss / (win - loss) if win > 0 else None
    return win, loss, threshold, win_rate * win + (1 - win_rate) * loss


def policy(p_entry, p_exit, win, fallback, *, opportunity=0.):
    if not 0 <= p_entry <= 1 or not 0 <= p_exit <= 1 or opportunity < 0:
        raise ValueError('Política inválida')
    cash = p_entry * (p_exit * win + (1 - p_exit) * fallback)
    return cash, cash - (1 - p_entry) * opportunity


def table(headers, rows):
    def cell(x):
        if x is None:
            return 'N/A'
        if isinstance(x, (float, D)):
            return f'{x:.6f}'
        return str(x)
    return '\n'.join(['|' + '|'.join(map(str, headers)) + '|', '|' + '|'.join(['---'] * len(headers)) + '|'] +
                     ['|' + '|'.join(cell(x) for x in row) + '|' for row in rows]) + '\n'


def evidence_links():
    return """## 1. Escopo, fontes e diagnóstico da infraestrutura

Auditoria de 20/10/2026, offline, sem pesquisa/otimização/backtest de sinais.
Nenhuma leitura de credenciais/dotenv, consulta privada, conexão ao banco,
migração, ordem, reconciliação de 3080/3081, reinício ou alteração de processo.
Somente metadados públicos do primeiro registro gzip são consumidos; os demais
registros não são iterados. Nenhum candle/holdout é carregado.

### A — Confirmado no código e em relatórios locais (não tarifa atual verificada)
- [RiskManager](../../risk/risk_manager.py#L181-L240): dimensiona por distância do stop,
  score e teto de stake; risco/reward calculado não incorpora fees/spread/slippage.
- [PositionSizer](../../risk/position_sizer.py#L58-L104): qty=capital*risk_pct/distância;
  isso é risco ideal de preço, não perda máxima garantida em gaps.
- [LiveRiskService](../../execution/live_risk_service.py#L112-L174): SMALL_ACCOUNT_MODE
  eleva ao piso; faixa operacional superior NÃO é teto rígido. Pode elevar exposição
  acima do sizing originalmente sugerido; nenhuma fórmula foi alterada.
- [Relatório operacional anterior](short_term_readiness.md): leitura histórica de
  19/10 registra stake30%, risco1%, reserva4, piso7, faixa7–10, buffer40%, saldo
  livre37,45462283 e maker/taker0,10%. **Evidência indireta de consulta autenticada
  anterior, NÃO reconfirmada nesta auditoria; não extrapolar a outros pares/datas.**
  Os cenários usam 28/37, não alegam saldo atual disponível.
- [OrderExecutor](../../execution/order_executor.py#L69-L174): BUY/SELL MARKET,
  normalização e persistência por fill; comissão base reduz inventário, moedas
  não convertidas impedem afirmar PnL completo. [Contabilidade de apresentação](../../webapi/transaction_costs.py)
  já separa valor executado e fee equivalente, mas não é calculadora maker.
- [BinanceClient](../../exchange/binance_client.py#L209-L319): MARKET e LIMIT
  comuns; LIMIT não impõe post-only. Parser LIVE expõe minQty/step/minNotional,
  não todos os filtros oficiais. Maior completude existe no
  [adapter offline](../../execution/short_term.py#L49-L100), cujo validador MARKET
  é reutilizado por extração AST, sem executar imports de aplicação.
- [Motor de backtest](../../backtesting/engine.py#L225-L284): stops intrabar antes
  de alvo/sinal, entrada no close, fee ad valorem de ambos os lados e flag de
  gaps conservadores; sem fila maker, latência, partial fill real ou dust.
  [Estimativa existente](../../research/spot_market_selection.py#L291-L306) usa
  fórmula multiplicativa mid→ask/bid; reutilizada como teste de equivalência.
  Hipóteses antigas 0,10% fee+0,01% half-spread+0,02% slip/lado não são custos medidos.
- [Auditoria privada anterior](../../audit_binance_spot_readonly.py) e
  [readiness](../../audit_live_readiness.py) foram apenas localizadas, NÃO executadas:
  carregam dependências/conta/banco inadequadas a esta missão offline.
- [Resultados já publicados](short_term_readiness.md): BNB5m OOS PF0,6804 (45),
  estresse0,5636; ETH15m PF0,9933 (7), estresse0,8169. São evidências negativas
  ou insuficientes existentes, não nova avaliação nem prova universal de ausência
  de edge. [Diagnóstico antigo](../../diagnose_oos_failure_latest.json) também
  distingue ausência de edge BRUTO de edge destruído por custos. Não reexecutado.

### B — Observações públicas arquivadas
Fonte original: https://api.binance.com/api/v3/exchangeInfo e
https://api.binance.com/api/v3/ticker/bookTicker . Registro local em
[arquivo de evidências](spot_market_selection.jsonl.gz), já existente.
Horário a seguir é início da coleta, NÃO timestamp exato de cada ticker:
bookTicker sem timestamp individual neste metadado. São snapshots, não livros
históricos, distribuição de spreads, impacto de 1000 USDT ou probabilidade de fill.
Não foi feita consulta pública nova nesta tarefa.

Referências normativas identificadas, não reconsultadas nesta execução offline:
https://developers.binance.com/docs/binance-spot-api-docs/filters ,
https://developers.binance.com/docs/binance-spot-api-docs/rest-api/trading-endpoints ,
https://www.binance.com/en/fee/trading . Não se alega tarifa pública atual confirmada.

### C — Premissas explícitas
Taxas referência maker=taker=0,10%/lado (cenário compatível com relatório anterior),
sem BNB/VIP/promoções. Maker0,05% e zero só sensibilidades contrafactuais, não oferta.
Spread completo2bps; slippage taker2bps/lado; maker ao mid e slip zero são cenários
condicionais a fill, NÃO execução garantida. Stress: spread4bps e slip8bps/lado;
stress adicional de fees0,15%/lado. Probabilidades maker e seleção adversa são
hipóteses, nunca inferidas de OHLCV. Reserva4 e uso30% são estudos, não mudança LIVE.
Custos fixos/energia/VPS/tempo humano/impostos/câmbio/depósitos/saques não medidos;
exemplos fixos mensais1/5/10 USDT são sensibilidades, não faturas reais.

## 2. Contabilidade e interpretação

Para movimento do mid r: compra a m0*a, venda a m0*(1+r)*b.
Com fees em cotação fe/fs: D=q*m0*a*(1+fe), R=q*m0*(1+r)*b*(1-fs).
Retorno líquido sobre DESEMBOLSO D: e=R/D-1; breakeven=a*(1+fe)/(b*(1-fs))-1;
movimento para meta u: (1+u)*a*(1+fe)/(b*(1-fs))-1.
Isso preserva custo em cada lado; não se subtraem percentuais linearmente.
Custos ida/volta abaixo = -e(0), diferentes do movimento de breakeven.
Taxa em base na compra: inventário=q*(1-fe), débito=q*preço; não cobrar fe novamente
em caixa. Venda com fee base: qv=floor(inventário/(1+fs),step), restante separado.
Fee em cotação na venda: receita=qv*preço*(1-fs). Fee em outra moeda exige conversão
no instante do fill e proveniência do inventário; equivalentes não são débito USDT.
Tabelas contínuas não têm arredondamento; inventário Decimal mostra o efeito discreto.
Dust tem valor econômico, mas não liquidez garantida: PnL caixa conservador exclui-o,
PnL marcado inclui-o sem fingir venda. Comprar mais para eliminá-lo não é autorizado.
Arredondamento de compra deixa caixa livre (não é taxa); arredondar venda deixa base.
Preço LIMIT BUY arredonda para baixo e SELL para cima, reduzindo chance de execução;
preço MARKET executado não é arredondado por tick artificialmente nesta auditoria.
"""


def blockers():
    return """## 10. Bloqueios LIVE — apenas diagnóstico estático

Código em disco não comprova versão carregada no worker; nenhum processo foi
inspecionado/reiniciado aqui. Mitigações existentes não devem ser omitidas.

|Risco / implementação atual|Falha possível e gravidade|Solução recomendada / complexidade|Testes necessários (não executados LIVE)|
|---|---|---|---|
|MARKET após timeout: [envio sem ID persistido](../../exchange/binance_client.py#L209-L225), [BUY cancela trade em NetworkError](../../execution/live_trading_service.py#L1114-L1127)|Exchange executa, resposta se perde, local cancela: fill órfão. Checar ordens abertas não encontra MARKET já FILLED. Guard de saldo material mitiga nova compra; NÃO existe retry cego no método de envio inspecionado. Crítica para contabilização; duplicação é possibilidade residual, não falha reproduzida.|Persistir intent/clientOrderId antes do envio; estado UNKNOWN; consultar ordem/fills por ID antes de nova intenção; não presumir dedup eterno de ID após FILLED. Alta.|Timeout antes/depois de aceite, FILLED sem resposta, restart, resposta tardia, SELL incerto, falha de persistência após fill; garantir um único efeito.|
|Reserva de USDT: [free balance e contagem local](../../execution/live_trading_service.py#L550-L608); prévia e reserva não transacionais|Dois executores leem o mesmo free e passam no sizing. Binance impede gasto acima do saldo, mas não garante orçamento justo nem risco agregado. Crítica com múltiplos workers, menor com único proprietário.|Ledger transacional de disponível/reservado/consumido, lock por conta/moeda, lease/fencing e liberação só após resultado conhecido; reserva por ordem maker. Alta.|Compras concorrentes, timeout com reserva, crash entre reserve/submit/commit, partial fill e cancel tardio; soma das reservas <= caixa autorizado.|
|Ownership: [trade_id e soma por base](../../execution/live_trading_service.py#L1299-L1310), context_key símbolo/estratégia/timeframe|Saldos são fungíveis; dois processos podem compartilhar snapshot e tentar gerir mesma posição; contexto não inclui worker/versão. Controles atuais preservam alheias/dust e vendem só quantidade própria. Alta, crítica se concorrência.|Proprietário durável, versão/epoch e lease exclusiva, vínculo intent→ordem→fill→trade; transferência explícita, não inferir saldo=ownership. Alta.|Duas instâncias/contextos, mesma base, saldo manual/dust, restart e versão diferente, saldo livre vs bloqueado, propriedade ambígua deve bloquear.|
|Troca de estratégia: [preserva contextos não alvo](../../execution/live_trading_service.py#L902-L920)|Preservar impede adoção/venda indevida, mas posição legada pode ficar sem monitor de stop; mesma chave com versão nova pode herdar semântica diferente. Alta.|Lifecycle drain-only e handover aprovado, manter saída original e owner; bloquear novas entradas conflitantes. Média/alta.|Troca com OPEN/DUST/UNKNOWN, versão nova com mesmo nome, rollback, processo antigo ainda vivo e stop durante handover.|
|Reconciliação: [DB precede JSON e valida saldo](../../execution/live_trading_service.py#L873-L963), [SELL exit_pending](../../execution/live_trading_service.py#L1337-L1383)|DB/JSON/ordens/fills não são commit único; saldo suficiente não prova quais ordens executaram. Estado incerto bloqueia nova venda (bom), mas pode exigir intervenção e deixar exposição sem saída. Alta/crítica.|Replay durável de fills por ID, constraints de unicidade, máquina de estados intent/submitted/unknown/partial/final, DB autoritativo e snapshots versionados; alertas e operação fail-closed com política de risco. Alta.|Crash em cada fronteira, fill duplicado/fora de ordem, taxa ausente, JSON antigo, saldo externo, ordem aberta, rate-limit, partial e reconexão.|

[LegacyCloseCoordinator](../../execution/legacy_close.py#L192-L252) já demonstra claim
transacional, lock e polling do mesmo client ID após incerteza em um fluxo específico.
Isso é referência para desenho futuro, NÃO prova de cobertura do BUY/SELL geral.
Não executar esse coordenador, migrações ou ações nos trades3080/3081 nesta missão.
Filtro de dust [usa máximo entre preço/last/high](../../execution/live_trading_service.py#L1265-L1274):
não reproduz a média de5min exigida pelo filtro e pode permitir tentativa rejeitada.
BNB SELL [reserva fee base](../../execution/live_trading_service.py#L1313-L1331) pode
consultar tarifa via cliente em produção; esse caminho NÃO foi invocado aqui.

## 11. Comparação dos modelos e maker operacional

|Modelo|Capital mínimo|Economia|Complexidade/infra|Risco e capital28–37|
|---|---|---|---|---|
|A taker/taker|Notional e lote por par; saída também precisa ser válida|Referência≈0,26% RT no cenário, fee≈0,20%|Menor; executor atual, reconciliação e monitoramento ainda obrigatórios|Mecanicamente possível; gaps/slippage e pouco lucro absoluto|
|B maker/taker|Mesmo notional, reserva e lote; não reduz mínimo legal|Sem desconto presumido: economia só de execução condicional|Maior; post-only, estado durável, TTL, cancel/replace, fills e fallback|Ordem bloqueia caixa; pode perder oportunidade ou preencher em queda; candidato a estudo operacional futuro, não implementação agora|
|C maker/maker|Mesmos filtros e inventário; saída maker não é stop garantido|Potencial maior condicionado aos DOIS fills|Mais alta; fila, websocket/recovery, cancel races, fallback urgente|Menos plausível para stops; exposição pode persistir e anular economia|

LIMIT comum pode cruzar e ser taker; garantir maker requer mecanismo post-only
(por exemplo LIMIT_MAKER), que pode ser rejeitado ao cruzar. Nenhum executor novo.
Não contar spread duas vezes: taker paga meio em cada lado; maker ao mid evita
o cruzamento nesse cenário; cotar bid/ask pode capturar spread apenas se preencher.
Não execução não paga fee de trade inexistente, mas bloqueia capital e perde
oportunidades. Execução parcial muda ticket médio e pode tornar saída inviável.
TTL, seleção adversa, cancelamentos/reposicionamentos e limites de ordens/API
exigem medição própria; cancelar não comprova ausência de fill concorrente.
Baixa frequência admite esperar apenas se a oportunidade não expirar e a posição
continuar protegida. Não existe evidência para quantificar isso com os snapshots.
AggTrades isolados e OHLCV não dão posição na fila nem livro sincronizado;
dados de profundidade FUTURES não substituem livro SPOT histórico.

## 12. Requisitos para qualquer pesquisa futura

Objetivos verificáveis: expectativa líquida >0 e limite inferior de confiança >0
fora da amostra com custos/fees/dust/fills reais e stop taker; sobreviver ao cenário
stress e às falhas de execução; nenhuma seleção por máximo da matriz hipotética.
Movimento condicional médio deve exceder a fronteira relevante + margem líquida;
amplitude de candle/MFE ou alvo não demonstram captura nem expectativa positiva.
Determinar tolerância máxima a slip resolvendo E líquido=0 com payoff e fills
medidos; rejeitar se piores observações plausíveis ultrapassarem-na.
Usar custo de0,10% líquido por operação como margem de pesquisa SUGERIDA (não lei):
no TT base uma vitória isolada requer≈0,361%; com0,25% requer≈0,511%.
Frequência deve obedecer capacidade de capital e duração/TTL, nunca metas diárias
de renda. Intervalos maiores podem reduzir turnover, mas não criam edge.
Cronologia DEV→validação→OOS independente, warmup separado, correção de múltiplos
testes e concentração por período/ativo; holdout permanece inacessível aqui.
Mínimo operacional de investigação sugerido:100 trades independentes OOS e
30 por regime relevante, além de potência calculada (não garantia).
Com desvio do retorno2% e edge líquido0,10%, aproximação iid para80% de potência,
95% bilateral: n≈((1,96+0,84)*0,02/0,001)^2=3136. Dependência aumenta n efetivo
necessário; usar blocos e replicação, não descartar estudo só para conseguir n.
Exigir testes sintéticos de execução/crash e PAPER forward antes de autorizar LIVE.

Escolhas humanas (não alteradas): capital arriscável, risco por trade, drawdown
máximo e kill-switch, reserva, remuneração mínima do tempo e custo fixo aceitável.
Exemplo de governança, NÃO limite adotado: risco líquido<=0,5–1% do patrimônio,
DD de pausa5–10%; o piso mínimo não pode sobrepor silenciosamente esse orçamento.
Capital necessário é max(filtros+reserva, perda líquida por ticket/risco tolerado,
custo fixo/(frequência*edge*fração)). Não há número universal de capital lucrativo.

## 13. Decisão e respostas finais

**Suspender novas buscas indiscriminadas de estratégias e expansão LIVE nesta
configuração até fechar os bloqueios estruturais e estabelecer um protocolo
econômico/estatístico falsificável.** Isso é recomendação, não ação em workers.
37 USDT permitem laboratório offline/PAPER e, após segurança e edge comprovados,
um teste mínimo supervisionado; não justificam expectativa de renda nem bancar
infraestrutura complexa de market making. Não é necessário abandonar Binance Spot
agora; mudar primeiro o modelo de desenvolvimento: segurança/contabilidade,
medição passiva SPOT e validação independente antes de novas apostas de sinais.

1. É razoável pesquisar com37? Como orçamento de aprendizado, sim; como plano de
lucro operacional hoje, não há evidência suficiente e o retorno absoluto é pequeno.
2. Principal obstáculo econômico: ausência de vantagem estatística demonstrada;
execução segura é bloqueio de autorização independente. Taxas são grande piso e
capital é limite de granularidade/renda, mas nenhum dos dois demonstra edge.
3. Maker pode melhorar quanto? Com maker=taker0,10%, economia de comissão ZERO;
cenário mid reduz breakeven≈0,2603→0,2303% MT e≈0,2002% MM. Benefício em ticket10
da ordem de0,003/0,006 USDT, antes de não fills/seleção/dust; só com desconto
hipotético haveria economia adicional de fee. Tabelas quantificam sensibilidades.
4. Aumentar capital resolve? Melhora lote/reserva/diversificação e dilui custo fixo;
não resolve retorno percentual negativo, concorrência, timeout ou risco de gap.
Escala exposição e perdas de um sistema sem edge. Cenários não são autorização.
No snapshot BNB, budget10 com fees base deixa aproximadamente0,716USDT em
residual marcado a+1%; o breakeven de RECUPERAÇÃO DE CAIXA ronda8,33%, embora
o breakeven econômico marcado fique próximo de0,20%. Não confundir residual
com comissão/perda definitiva: ele continua ativo, exposto, sem venda garantida.
Esse efeito de granularidade pode dominar a economia maker de≈0,003–0,006USDT.
5. Continuar Spot ou mudar? Manter Spot como ambiente de estudo, não migrar para
alavancagem/futuros para contornar capital; priorizar questões estruturais e
medição de execução, depois reavaliar pesquisa de baixa frequência sob critérios
pré-registrados. Maker não é atalho e não foi demonstrado superior.

Resultado: viabilidade MECÂNICA de tickets pequenos existe nos snapshots; viabilidade
ESTATÍSTICA e OPERACIONAL para lucro sustentável NÃO demonstrada. Preservar capital
e reduzir custo de pesquisa é hoje mais racional que aumentar turnover/exposição.

## 14. Reprodução, arquivos e limites

Três arquivos novos: [calculadora](../../research/spot_economic_audit.py),
[testes](../../tests/test_spot_economic_audit.py) e [este relatório](spot_economic_audit.md).
Nenhum arquivo preexistente alterado/removido pela auditoria. Há modificações
preexistentes de produção e frontend, mantidas fora do escopo.
Executar calculadora via Python3.13 -I -B e argumento --write para regenerar este
único relatório; sem --write imprime. Testes por execução direta do arquivo de
unittest com -I -B, evitando conftest/pytest/plugins/configuração de aplicação.
Guard de execução restringe leitura aos fontes puros e primeiro metadado;
rede/subprocessos e qualquer outra gravação estão proibidos no script.
Validação executada nesta entrega:25 testes sintéticos stdlib aprovados; análise
sintática Pylance sem erros. Regeneração determinística verificada separadamente.
Os testes não certificam produção nem constituem backtest. Taxas efetivas atuais,
slippage distribuído, fila maker, custos fixos reais e parâmetros runtime permanecem
não verificados. MARKET NOTIONAL usa média5min: mid do snapshot é só proxy.
Filtros podem mudar; revalidar publicamente antes de qualquer autorização futura.
"""


def build_report():
    observed, symbols, books, digest = load_public_metadata()
    out = ['# Auditoria de viabilidade econômica — Binance Spot\n', evidence_links(),
           f'\nColeta pública arquivada: **{observed}**. SHA256 do registro meta: **{digest}**.\n',
           '### Filtros/preços por ativo (snapshot, não regras eternas)\n']
    rows = []
    for name in SYMBOLS:
        fs = {x['filterType']: x for x in symbols[name]['filters']}
        b, a = D(books[name]['bidPrice']), D(books[name]['askPrice'])
        mid = (a + b) / 2
        if b <= 0 or a < b:
            raise ValueError('Bid/ask inválido')
        rows.append([name, b, a, (a - b) / mid * 10000,
                     fs['LOT_SIZE']['minQty'], fs['LOT_SIZE']['stepSize'],
                     fs['PRICE_FILTER']['tickSize'], fs['NOTIONAL']['minNotional'],
                     fs['MARKET_LOT_SIZE']['maxQty']])
    out.append(table(['Par', 'Bid', 'Ask', 'Spread bps', 'minQty', 'step', 'tick', 'minUSDT', 'MARKET maxQty'], rows))
    out.append('Todos: NOTIONAL mínimo5, applyMinToMarket=true, máximo9000000, '
               'applyMaxToMarket=false, avgPriceMins=5. MARKET minQty/step=0 desativados; '
               'LOT_SIZE continua aplicado. Máximos LOT BTC/ETH9000, BNB900000, SOL90000. '
               'Limites de preço BTC/ETH0,01–1000000; BNB0,01–100000; SOL0,01–10000. '
               'Filtros dinâmicos PERCENT_PRICE_BY_SIDE, limites de ordens/algos e '
               'MAX_POSITION, quando presentes, exigem contexto atual e não são simulados.\n')

    out.append('## 3. Operação concluída: custos e movimentos mínimos\n'
               'M=maker mid condicional; T=taker. Retorno sobre desembolso, sem lotes.\n')
    out.append(table(['Modo', 'Custo RT % a r=0', 'BE %', 'Para +0,10%', 'Para +0,25%', 'Para +0,50%', 'Para +1,00%'],
                     [[key, -mode.net(0) * 100] + [mode.required(t) * 100 for t in (0, .001, .0025, .005, .01)] for key, mode in MODES.items()]))
    out.append('### Resultado USDT com movimento bruto1% (cada célula: uso30% / uso100% idealizado)\n'
               '100% é escala matemática, NÃO alocação recomendada; não inclui reserva/lote.\n')
    out.append(table(['Capital'] + list(MODES), [[c] + [f'{c*.30*m.net(.01):.6f} / {c*m.net(.01):.6f}' for m in MODES.values()] for c in CAPITALS]))
    out.append('### USDT para cada meta LÍQUIDA, no respectivo movimento necessário\n')
    out.append(table(['Capital', 'Débito30%', '+0,10%', '+0,25%', '+0,50%', '+1%', 'Reserva fees quote 0,1% sobre notional30%'],
                     [[c, c*.30] + [c*.30*t for t in (.001, .0025, .005, .01)] + [c*.30*.001] for c in CAPITALS]))
    out.append('### Sensibilidade independente de custos (BE %)\n')
    rows = []
    for fee in (.0005, .001, .0015):
        for spread in (0, .0002, .001, .005):
            for slip in (0, .0002, .0008, .002):
                rows.append([fee*100, spread*100, slip*100] + [Execution(m.entry, m.exit, fee, fee, spread, slip).required()*100 for m in MODES.values()])
    out.append(table(['Fee/side%', 'Spread completo%', 'Slip T/side%'] + list(MODES), rows))
    out.append('### Desconto maker e seleção adversa: não confirmados\n')
    out.append(table(['Fee maker%', 'Penalidade M/side%', 'MT BE%', 'MM BE%'],
                     [[fm*100, adv*100, Execution('M', 'T', maker_fee=fm, adverse_maker=adv).required()*100,
                       Execution('M', 'M', maker_fee=fm, adverse_maker=adv).required()*100]
                      for fm in (.001, .0005, 0) for adv in (0, .0005, .002, .005)]))
    out.append('Teto idealizado bid/ask (capture=True), fee igual0,1%: ' +
               ', '.join(f'{k} BE={Execution(m.entry,m.exit,capture=True).required()*100:.6f}%' for k,m in MODES.items()) +
               '. Apenas condicionado a preenchimento, sem custo de fila/seleção; não previsão.\n')

    out.append('## 4. Capital, quantidades e residual em snapshots reais\n'
               'Budget=min(30% capital,capital−4). Preço ask; BUY fee base0,1%, SELL quote0,1%. '
               'BNB reserva adicional de fee base na saída (cenário conservador). '
               'Stop mecânico usa bid*0,97 após compra; sem gap extra.\n')
    sizing_rows = []
    for name in SYMBOLS:
        fs, p = symbols[name]['filters'], books[name]['askPrice']
        for c in CAPITALS:
            r = inventory(c, p, fs, base_exit=name == 'BNBUSDT')
            stop_move = D(books[name]['bidPrice']) / D(p) * D('.97') - 1
            stop = inventory(c, p, fs, base_exit=name == 'BNBUSDT', move=stop_move)
            slots = int((D(c)-4) // r['debit']) if r['debit'] else 0
            sizing_rows.append([name,c,r['ordered'],r['owned'],r['sell'],r['debit'],r['committed_pct'],r['free'],
                                r['quantity_rounding_cash'],r['residual_mark_usdt'],r['entry_ok'],stop['exit_ok'],slots])
    out.append(table(['Par','Capital','Q ordem','Q pós-fee','Q vendável','Débito','%capital','Caixa livre',
                      'Caixa não alocado por lote','Dust USDT marcado','Entrada válida','Saída -3% válida','Slots aritméticos'],sizing_rows))
    out.append('Slots são orçamento estático com tickets iguais, NÃO slots autorizados, '
               'diversificação independente ou simulação dos limites runtime. Cada BUY aberto bloqueia '
               'notional+possível fee; ordens/posições existentes reduziriam caixa (não consultadas).\n')
    out.append('### Ticket7/10/15 USDT e diferença entre caixa e valor econômico\n')
    rows = []
    for name in SYMBOLS:
        for ticket in (7,10,15):
            for base_entry, base_exit in ((False,False),(True,False),(True,True)):
                r=inventory(ticket,books[name]['askPrice'],symbols[name]['filters'],fraction='1',reserve='0',
                            move='.01',base_entry=base_entry,base_exit=base_exit)
                rows.append([name,ticket,'base' if base_entry else 'quote','base' if base_exit else 'quote',
                             r['debit'],r['pnl_cash'],r['pnl_marked'],r['residual_mark_usdt'],r['entry_ok'],r['exit_ok']])
    out.append(table(['Par','Budget','BUY fee','SELL fee','Débito','PnL caixa +1%','PnL marcado +1%','Dust marcado','Entrada','Saída'],rows))
    out.append('### Breakeven discreto: recuperação de caixa versus marcação do residual\n'
               'Budget10, preço ask de entrada, fees base BUY/SELL. Movimento sobre preço '
               'de execução, SEM spread/slippage adicional (não diretamente comparável ao mid TT). '
               'Caixa exige recuperar todo o débito SOMENTE com a quantidade vendável; '
               'marcado mantém o residual como ativo a preço terminal, sem taxa futura de liquidação.\n')
    out.append(table(['Par','BE caixa%','BE marcado%','Um lote USDT','Um tick bps'],
        [[name,r['breakeven_cash']*100,r['breakeven_marked']*100,
          D(next(f['stepSize'] for f in symbols[name]['filters'] if f['filterType']=='LOT_SIZE'))*D(books[name]['askPrice']),
          D(next(f['tickSize'] for f in symbols[name]['filters'] if f['filterType']=='PRICE_FILTER'))/D(books[name]['askPrice'])*10000]
         for name in SYMBOLS
         for r in [inventory(10,books[name]['askPrice'],symbols[name]['filters'],fraction='1',reserve='0',base_exit=True)]]))
    out.append('### Mínimo mecânico de ida/volta com fee base e queda3%\n')
    rows=[]
    for name in SYMBOLS:
        fs=symbols[name]['filters']; by={x['filterType']:x for x in fs}; p=D(books[name]['askPrice'])
        step=D(by['LOT_SIZE']['stepSize']); q=grid(D(by['NOTIONAL']['minNotional'])/p,step,up=True)
        for _ in range(10000):
            r=inventory(q*p,p,fs,fraction='1',reserve='0',move='-.03',base_exit=name=='BNBUSDT')
            if r['entry_ok'] and r['exit_ok']:
                break
            q+=step
        else:
            raise ValueError('Não encontrado ticket liquidável')
        rows.append([name,q,q*p,q*p+4,max(q*p/D('.30'),q*p+4)])
    out.append(table(['Par','Q mínimo cenário','Notional mínimo robusto ao -3%','Capital ticket+reserva4',
                      'Capital mínimo sob budget30%+reserva4'],rows))
    out.append('A última coluna exige capital>=max(ticket/0,30,ticket+4), sem margem extra. Nenhum mínimo protege '
               'contra queda arbitrária, fee diferente ou alteração de filtro.\n')

    out.append('## 5. Execuções parciais e capital bloqueado\n'
               'Ordem original budget10, frações hipotéticas; encerramento a -3%. '
               'O restante não preenchido continua reservado até cancelamento confirmado.\n')
    rows=[]
    for name in SYMBOLS:
        for part in ('.1','.25','.5','.9','1'):
            r=inventory(10,books[name]['askPrice'],symbols[name]['filters'],fraction='1',reserve='0',
                        filled=part,move='-.03',base_exit=name=='BNBUSDT')
            rows.append([name,part,r['filled'],r['sell'],r['exit_ok'],r['debit'],
                         (r['ordered']-r['filled'])*D(books[name]['askPrice']),r['residual_mark_usdt']])
    out.append(table(['Par','Fração fill','Q fill','Q saída','Saída válida','Consumido','Ainda bloqueado aprox.','Residual após saída teórica'],rows))
    out.append('Se saída inválida, posição inteira preenchida fica exposta: a coluna residual '
               'não é todo o capital retido. Nenhum fill parcial é tratado como trade concluído.\n')

    out.append('## 6. Matriz hipotética stop × alvo × win rate\n'
               'Todas as100 combinações por modo: 4stops×5alvos×5WR, sem escolher vencedora. '
               'Vitória usa saída designada; DERROTA sempre saída T urgente. '
               'E=p*W+(1−p)*L; pBE=−L/(W−L). Valores sobre débito, sem lote. '
               'Colunas monetárias E USDT=30% capital*E. Stress spread4/slip8bps. '
               'Condições hipotéticas não demonstram que o mercado as produz.\n')
    for key, mode in MODES.items():
        out.append(f'### {key}\n')
        rows=[]
        stress=Execution(mode.entry,mode.exit,spread=.0004,slip=.0008)
        for stop in (.005,.01,.02,.03):
            for target in (.01,.02,.03,.04,.06):
                for wr in (.3,.4,.5,.6,.7):
                    w,l,be,e=risk_case(mode,stop,target,wr)
                    se=risk_case(stress,stop,target,wr)[3]
                    rows.append([stop*100,target*100,wr*100,w*100,l*100,None if be is None else be*100,e*100,se*100]+[c*.30*e for c in CAPITALS])
        out.append(table(['SL%','TP%','WR%','W líquido%','L líquido%','WR BE%','E%','E stress%']+[f'E${c}' for c in CAPITALS],rows))

    out.append('## 7. Perdas consecutivas, risco de ruína operacional\n'
               'Reposição contínua30% capital, sem piso/lote: DD=1−(1+0,30*L)^n. '
               'Capital pequeno pode violar filtros antes; stops não limitam gaps.\n')
    rows=[]
    for stop in (.005,.01,.02,.03):
        loss=MODES['TT'].net(-stop)
        for n in (3,5,10,20):
            dd=1-(1+.30*loss)**n
            rows.append([stop*100,n,dd*100]+[c*dd for c in CAPITALS])
    out.append(table(['SL%','Perdas seguidas','DD%']+[f'Perda${c}' for c in CAPITALS],rows))
    out.append('### Stress de gap sem promessa de stop\n'
               'Um stop nominal não impede execução efetiva em−5%/−10%: exemplo TT, uso30%.\n')
    out.append(table(['Queda efetiva%','Perda líquida ticket%','Perda capital%','Perda USDT capital37'],
        [[g*100,-MODES['TT'].net(-g)*100,-.30*MODES['TT'].net(-g)*100,-37*.30*MODES['TT'].net(-g)] for g in (.03,.05,.10)]))
    out.append('Probabilidade de um bloco específico de10 perdas sob iid é(1−p)^10 '
               '(WR30/40/50/60/70%: '+', '.join(f'{(1-p)**10*100:.6f}%' for p in (.3,.4,.5,.6,.7))+'). '
               'Não é probabilidade de ocorrer alguma sequência em toda a carreira; '
               'dependência/regimes podem aumentar agrupamentos.\n')

    out.append('## 8. Política maker: fills e não fills\n'
               'Exemplo puramente hipotético: oportunidade mid+1%; não entrada→caixa0; '
               'entrada preenchida e saída maker não preenchida→fallback urgente no mid−1%. '
               'p saída é condicional à entrada, não independência presumida. '
               'Penalidade maker por lado0/5/20bps altera payoff condicional. '
               'Econômico relativo deduz oportunidade+0,25% SOMENTE dos não ingressos; '
               'isso não é fee real nem valor observado.\n')
    rows=[]
    for key in ('MT','MM'):
        for adv in (0,.0005,.002):
            m=Execution('M',key[1],adverse_maker=adv)
            urgent=Execution('M','T',adverse_maker=adv)
            for pe in (.25,.5,.75,1):
                for px in ((1,) if key=='MT' else (.25,.5,.75,1)):
                    cash,economic=policy(pe,px,m.net(.01),urgent.net(-.01),opportunity=.0025)
                    rows.append([key,adv*100,pe,px,pe*px,cash*100,economic*100,cash*10])
    out.append(table(['Modo','Seleção/side%','p entrada','p saída cond.','p ambos','E caixa/tentativa%','E relativo%','E caixa ticket10'],rows))
    out.append('p=1 é limite algébrico, nunca garantia. Para MM, p saída mínimo para '
               'este exemplo sem seleção: '+f'{-MODES["MT"].net(-.01)/(MODES["MM"].net(.01)-MODES["MT"].net(-.01))*100:.6f}%'+
               '. Comparar E por tentativa e por tempo/capital bloqueado, não só o conjunto '
               'de fills vencedores. TTL hipotético60s/5min/60min bloqueia o mesmo ticket '
               'por tempos distintos; sem taxa de chegada/oportunidades não anualizar retornos.\n')

    out.append('## 9. Escala monetária e custo fixo\n'
               'E líquido hipotético0,10% do ticket,100trades/mês, uso30%: '
               'receita esperada=capital*0,30*0,001*100, NÃO previsão.\n')
    out.append(table(['Capital','Ticket30%','E$/trade','100trades$','Após fixo1','Após fixo5','Após fixo10'],
                     [[c,c*.30,c*.30*.001,c*.03,c*.03-1,c*.03-5,c*.03-10] for c in CAPITALS]))
    out.append('37 USDT: ticket teórico11,10, edge líquido0,10%→0,0111/trade; '
               'para cobrir fixo5/mês seriam≈451trades com o MESMO edge, antes de '
               'impostos/tempo. Frequência não pode ser aumentada sem mudar a distribuição. '
               'Com10trades/mês, receita hipotética cai para0,111USDT. '
               'Capital maior dilui custos fixos mas não transforma edge negativo em positivo.\n')
    out.append(blockers())
    # Reprodutibilidade: hashes dos fontes/relatórios efetivamente reutilizados.
    out.append('\n### Integridade das fontes locais reutilizadas\n')
    paths=['execution/short_term.py','research/spot_market_selection.py',
           'risk/risk_manager.py','risk/position_sizer.py','execution/live_risk_service.py',
           'execution/live_trading_service.py','exchange/binance_client.py','execution/order_executor.py',
           'backtesting/engine.py','optimization/results/short_term_readiness.md']
    out.append(table(['Fonte','SHA256'],[[p,hashlib.sha256((ROOT/p).read_bytes()).hexdigest()] for p in paths]))
    return '\n'.join(out)


def install_guard(write=False):
    allowed_reads = {ARCHIVE, Path(__file__).resolve(),
        *(ROOT / p for p in ('execution/short_term.py','research/spot_market_selection.py',
        'risk/risk_manager.py','risk/position_sizer.py','execution/live_risk_service.py',
        'execution/live_trading_service.py','exchange/binance_client.py','execution/order_executor.py',
        'backtesting/engine.py','optimization/results/short_term_readiness.md'))}
    def guard(event, args):
        if event.startswith('socket.') or event in ('subprocess.Popen','os.system','sqlite3.connect'):
            raise PermissionError('Auditoria estritamente offline')
        if event == 'open' and isinstance(args[0], (str, bytes)):
            path=Path(args[0]).resolve()
            mode,flags=args[1:3]
            writing=(isinstance(mode,str) and any(x in mode for x in 'wax+')) or (isinstance(flags,int) and flags & 0x703)
            if writing and (not write or path != REPORT):
                raise PermissionError('Gravação não autorizada')
            if not writing and path not in allowed_reads:
                raise PermissionError('Leitura fora da allowlist: '+str(path))
    sys.addaudithook(guard)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write',action='store_true')
    args=parser.parse_args()
    install_guard(args.write)
    report=build_report()
    if args.write:
        REPORT.write_text(report,encoding='utf-8')
        print('Auditoria offline gravada; 4 modos, 7 capitais, 400 combinações de risco; nenhuma aplicação importada.')
    else:
        print(report)


if __name__ == '__main__':
    main()