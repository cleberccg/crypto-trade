# Etapa 04 — Backtesting e Simulação Confiável

Data: 13/12/2026. Implementação local; nenhuma ordem real, nenhum acesso privado, nenhum dado produtivo. O motor legado (`backtesting/engine.py`) e o paper trader (`paper_trading/*`) **não foram alterados** (há processos paper-live que podem rodar com esse código); foi criado o pacote novo `simulation/`.

## 1. Resumo executivo

O motor legado executa entradas e saídas **no fechamento da própria barra do sinal**, sem spread, slippage, latência, rejeições, fills parciais nem filtros da exchange; take-profit é preenchido ao simples toque; stops só consideram gap se uma opção opt-in estiver ligada. Resultados positivos obtidos com ele são **otimistas** e não podem ser usados como evidência econômica. Esta etapa entrega:

- `simulation/execution_model.py`: execução no **próximo open** (latência ≥ 1 barra, validada), meia-spread + slippage adversos, taxa taker (em quote ou em ativo base), rejeições determinísticas por semente, teto de participação em volume (fills parciais), stop-market intrabar com gap pelo open, **sem maker implícito**, ambiguidade OHLC resolvida pelo cenário adverso.
- `simulation/accounting.py`: contabilidade Decimal (caixa, inventário, custo médio, taxas em quote/base, PnL realizado/não realizado, DUST preservado) com invariante de conservação verificada a cada barra.
- `simulation/engine.py`: motor causal de posição-alvo, filtros exatos da Etapa 3, validação estrita de candles (sem reparo silencioso), `run_hash` determinístico.
- `simulation/metrics.py`: todas as métricas obrigatórias e intervalos de confiança por bootstrap em blocos.
- `simulation/causality.py`: invariância por prefixo, perturbação do futuro, junção de timeframe superior somente após fechamento, resample estrito.
- `simulation/replay_exchange.py`: replay determinístico dos fills simulados pelo **mesmo caminho do LIVE** (`OrderExecutor` + ledger da Etapa 2): caixa e inventário finais iguais, em Decimal, entre backtest e caminho LIVE.

Status: **GO técnico**. Isto não é aprovação econômica de nenhuma estratégia.

## 2. Objetivo

Metodologia de simulação que represente limitações reais de negociação e cujo resultado seja reprodutível e auditável.

## 3. Problemas investigados

`backtesting/engine.py` (`BacktestEngine.run`), `paper_trading/paper_broker.py`, `paper_trading/paper_trader.py`, preparação de datasets, preenchimento, taxas, stops, filtros e dimensionamento.

## 4. Problemas confirmados (motor legado)

| # | Local | Operação | Impacto | Evidência |
|---|---|---|---|---|
| B1 | `backtesting/engine.py` `BacktestEngine.run` L209 (`current_price = float(current_bar["close"])`) e bloco de entrada (≈L289–L390) | sinal calculado com o fechamento da barra t executa a compra **nesse mesmo fechamento** | operação não negociável (o preço só é conhecido ao fim da barra) → viés otimista | revisão de código; novo motor executa no open de t+1 (`test_decision_executes_at_next_open_never_on_the_signal_bar`) |
| B2 | idem, saída por estratégia/trailing (`close_price = current_price`) | saída no fechamento da barra do sinal | mesmo viés | idem |
| B3 | L249–L254 | `stop_loss` preenche exatamente em `position.stop_loss`; gap só tratado se `conservative_stop_gaps` (padrão `False`, L44); `take_profit` preenche **ao toque** (`high >= tp`) em `take_profit` | perdas subestimadas em gaps; TP assume execução maker sem fila | `test_stop_gap_through_fills_at_open_not_at_stop` |
| B4 | L263–L265 | taxa fixa 0,1% sem spread/slippage/latência; sem rejeição nem fill parcial | custos subestimados | `test_round_trip_costs_are_explicit_and_match_the_model` |
| B5 | L352 (`lot_min_qty = 1e-8`) | sem LOT_SIZE/NOTIONAL/mínimos da Binance; ordens de centavos | ordens impossíveis no LIVE | `test_exchange_filters_reject_orders_that_cannot_be_placed` |
| B6 | L204 (`prepared_df.iloc[: i + 1]`) | indicadores calculados uma vez sobre todo o dataset; nenhum teste impede normalização global/`shift(-n)`/janela centrada | risco de lookahead não detectado | `test_lookahead_generators_are_detected`; estratégia LIVE verificada em `test_live_strategy_indicators_are_prefix_invariant` |
| B7 | `paper_trading/paper_trader.py` L303/L347 + `paper_broker.py` | paper preenche `create_market_buy/sell` ao preço de fechamento do candle, sem filtros/slippage | paper ≠ LIVE | revisão de código |
| B8 | `paper_trading/paper_broker.py` `PaperBalance.total_value` | retorna apenas o caixa ("posições avaliadas pelo custo") | patrimônio/drawdown incorretos com posição aberta | revisão de código |
| B9 | `research/external_strategy_replication_strategies.py` `NEVER_STOP_FRACTION = 0.01` (stop a 99% da entrada) usado pela Sma200RegimeGated | stop praticamente inexistente | risco monetário por stop ≈ perda total; dimensionamento por risco inviável (ver Etapa 3) | leitura do código |

## 5. Hipóteses não confirmadas

- Os relatórios de auditoria do Claude e do Codex **não estão no repositório**; a conciliação de divergências numéricas entre eles não pôde ser feita linha a linha. Substituída por: classificação por método (§12) e reexecução controlada com o novo motor na Etapa 6.
- O impacto numérico do viés do motor legado sobre as estratégias existentes só pode ser medido com os dados da Etapa 5 (feito na Etapa 6, `legacy_vs_realistic`).
- Preenchimento no open do próximo candle é uma aproximação: o preço real de entrada depende da latência real e da fila de ordens.

## 6. Alterações realizadas

Novos: `simulation/__init__.py`, `simulation/execution_model.py`, `simulation/accounting.py`, `simulation/engine.py`, `simulation/metrics.py`, `simulation/causality.py`, `simulation/replay_exchange.py`, `tests/test_simulation.py`. Nenhum arquivo existente alterado nesta etapa (exceto `ROADMAP.md`).

## 7. Arquivos, classes, funções

`ExecutionModel` (`buy_price`, `sell_price`, `stop_fill_price`, `rejected`, `participation_cap`, `round_trip_cost_fraction`); `Portfolio` (`buy`, `sell`, `equity`, `check_conservation`); `simulate`, `SimulationConfig`, `SimulationResult`, `validate_frame`, `frame_hash`; `compute_metrics`, `block_bootstrap_ci`, `max_drawdown`, `concentration`; `check_prefix_invariance`, `check_future_perturbation`, `closed_bar_join`, `resample_ohlcv`, `legacy_enriched_causality`; `ReplayExchange`, `replay_fills_through_live_path`.

## 8. Decisões arquiteturais

1. Estratégias novas são **geradores de posição-alvo causais** (`target[t]` usa informação até o fechamento de t); o motor decide a execução. Isso separa sinal (testável por causalidade) de execução (testável por conservação).
2. Take-profit limitado **não** é modelado como ordem maker repousando: preço tocado não prova execução. Saídas por alvo viram decisão no fechamento → execução taker no próximo open.
3. Ambiguidade OHLC: o stop é verificado após qualquer fill no open e antes de qualquer outro evento da barra (ordem adversa); uma entrada pode ser parada na mesma barra.
4. Reentrada após stop só com reset do alvo (`reenter_after_stop=False`), evitando serrilhado artificial.
5. Filtros: o snapshot de filtros é parâmetro explícito; para histórico, filtros atuais são **assumidos** (limitação registrada), nunca presumidos iguais sem marcação.
6. Taxas em ativo diferente do base/quote (ex.: BNB) estão suportadas no ledger LIVE, mas não no motor (valoração exigiria série de preço do ativo de taxa; fora de escopo): o motor suporta quote e base.

## 9. Testes executados / 10. Resultados

`tests/test_simulation.py`: **31 aprovados** (modelo de execução, contabilidade e conservação em 6 caminhos aleatórios com rejeições/taxa em base/stop, timing, custos, gap, stop intrabar, reentrada, rejeições/participação, filtros, DUST, determinismo/invariância por prefixo, dados inválidos, métricas, bootstrap, 4 geradores com lookahead detectados, join de timeframe superior, resample, estratégia LIVE causal, replay pelo caminho LIVE). Regressão: `test_backtesting` 13/13, `test_strategies` 11 aprovados e 2 falhas idênticas ao baseline (`cc0192df`), `test_paper_live_hardening`, `test_order_*`, `test_stage3_risk_capital`: 161 aprovados no conjunto executado; `PROTECTED_UNCHANGED=True`.

## 11. Evidências de isolamento

Harness `scripts/run_isolated_tests.py` (sem rede/subprocessos/escrita fora do laboratório). Sem leitura de `.env`, banco ou artefatos operacionais.

## 12. Métricas / classificação de resultados antigos por confiabilidade

Regra: o viés do motor legado é **otimista**; portanto resultados **positivos** são pouco confiáveis, enquanto resultados **negativos** continuam informativos (custos realistas só os piorariam).

| Classe | Significado | Artefatos |
|---|---|---|
| A — confiável | execução realista, causalidade testada, holdout independente | nenhum existente |
| B — rejeição robusta | resultado negativo obtido em motor otimista | `optimization/results/medium_term_trend.json` (protocolo congelado, 0 candidatos), `external_strategy_replication_latest.json` (candidatos rejeitados no OOS), `strategy_discovery_latest.md` (PF < 1), `discovery_microstructure_aggtrades_latest.json`, `explore_orderbook_*` (efeito < custos) |
| C — evidência de desenvolvimento otimista | positivo em motor legado, OOS já reutilizado | `external_strategy_replication_latest.json` (DEV/VAL positivos), configuração Sma200RegimeGated v1, `diagnose_oos_failure_latest.json` |
| D — sujeito a mineração de dados | muitas tentativas sem correção por múltiplos testes | `autonomous_discovery_*_registry.json`, `autonomous_research_v3_registry.json`, `relatorio_final_investigacao_cientifica_v1.md` (PF 1,42 agregado / SOL 1h 3,0 selecionado entre combinações) |
| E — exploratório | amostras pequenas ou piloto | pilotos de order book (7–30 dias) |

Nenhum resultado histórico é promovido a evidência econômica. Resultados de experimentos diferentes (estratégia, período, custos, capital, versão) **não** são comparáveis entre si sem reexecução no novo motor.

## 13. Comparação antes e depois

| Aspecto | Motor legado | Novo motor |
|---|---|---|
| Preço de execução | close da barra do sinal | open da barra seguinte (+ spread/slippage) |
| Latência | 0 | ≥ 1 barra (obrigatório) |
| Stop em gap | só se opt-in | sempre pelo open (pior) |
| Take-profit | ao toque, preço exato | não assumido maker |
| Rejeição / fill parcial | não | sim (semente / participação) |
| Filtros Binance | não | sim (Etapa 3) |
| Contabilidade | float | Decimal, conservação verificada por barra |
| Replay | não | `run_hash` e replay pelo caminho LIVE |
| Lookahead | não testado | invariância por prefixo + perturbação do futuro |

## 14. Riscos residuais

Preenchimento no open é aproximação; spread/slippage são parâmetros (não medidos); sem impacto de mercado além do teto de participação; filtros históricos assumidos iguais aos atuais; taxas em terceiro ativo não modeladas; paper trader e motor legado **continuam com as limitações B1–B8** até migração (fora de escopo para não alterar processos em execução).

## 15. Dependências e pendências

Etapa 5 fornece dados; Etapa 6 usa o motor. Pendência: migrar `paper_trading` para `simulation` (exige parada/reinício autorizados de processos).

## 16. Rollback

`git revert` (somente arquivos novos).

## 17. Commit

Registrado no `ROADMAP.md`.

## 18–20. Status

**GO técnico.** Critérios 4.7: nenhum lookahead nos testes obrigatórios (e detecção comprovada de quatro geradores com lookahead), conservação demonstrada, replay determinístico, custos explícitos, execução conservadora, diferenças documentadas (§13/§14), resultados antigos classificados (§12), regressões iguais ao baseline.
