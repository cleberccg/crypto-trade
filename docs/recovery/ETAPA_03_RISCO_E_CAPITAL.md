# Etapa 03 — Gerenciamento de Risco, Capital e Inventário

Data: 13/12/2026. Implementação local; nenhuma ordem real, nenhum endpoint privado, nenhum deploy/push. Dados externos usados: apenas `exchangeInfo` e `ticker/price` **públicos** da Binance (capturados em fixtures versionadas).

## 1. Resumo executivo

O piso de conta pequena (`SMALL_ACCOUNT_MODE`) elevava o stake para ≥ 7 USDT sem reavaliar o risco monetário; com o stop distante usado pela configuração LIVE (~99%) isso significa arriscar ≈ 25% do saldo livre contra um limite configurado de 1%. Agora:

- `risk/exchange_filters.py`: filtros Binance exatos (Decimal) com aplicabilidade por tipo de ordem, snapshot datado e recusa de filtros velhos.
- `risk/sizing.py`: dimensionamento com capital total/disponível/reservado/exposição separados; **a quantidade nunca é aumentada** para atingir mínimos; o risco é recalculado com a quantidade final.
- `execution/live_risk_service.py`: `_enforce_final_limits` recalcula o risco com a quantidade final e rejeita qualquer ordem acima do limite aprovado; o piso de conta pequena que exceda risco ou stake operacional máximo é rejeitado.
- `execution/order_executor.py` + `exchange/binance_client.py`: a quantidade é arredondada **para baixo** aos passos exatos e validada **antes** de gravar a intenção; a mesma quantidade é enviada.
- `risk/protections.py`: proteções configuráveis (exposição, perda diária, drawdown, dados velhos, conectividade, falhas de execução, inconsistência), circuit breaker com trava e reset por operador, stop de emergência independente do sinal, simulação de ordens protetoras (gap/slippage). **Nada é habilitado automaticamente no LIVE.**
- `risk/capital_analysis.py` + `scripts/analyze_small_accounts.py`: grade de viabilidade técnica para 20/35/50/100/250/500/1000 USDT.

**Resultado central:** com os limites do código (risco 1%, stake 2%) o capital técnico mínimo é ≈ 256–271 USDT; com a forma da configuração LIVE (risco 1%, stop ≈ 99%) é ≈ 507–537 USDT. Um saldo de ~29,5 USDT **não comporta** uma operação compatível com os limites. Viabilidade técnica ≠ viabilidade econômica (não avaliada: sem evidência de vantagem).

Status: **GO técnico** (simulação). Impacto operacional: após reinício autorizado, a configuração LIVE atual passará a **rejeitar** entradas enquanto o capital/limites forem incompatíveis (comportamento intencional).

## 2. Objetivo

Garantir que toda ordem respeite limites finais de risco, exposição e disponibilidade, com filtros da exchange aplicados exatamente.

## 3. Problemas investigados

`risk/position_sizer.py`, `risk/risk_manager.py`, `execution/live_risk_service.py` (`_apply_small_account_adjustment`), `exchange/binance_client.py` (`fetch_symbol_trading_filters`), configurações (`config/settings.py`), DUST e inventário (`LiveTradingService`, ledger da Etapa 2).

## 4. Problemas confirmados

| # | Local | Operação | Impacto | Evidência |
|---|---|---|---|---|
| R1 | `execution/live_risk_service.py` `LiveRiskService._apply_small_account_adjustment` (≈L97–L175 originais) | `quantity = ceil(stake_final/entry)` com `stake_final ≥ min_operational_stake` | Risco monetário final nunca recalculado; piso aumenta silenciosamente o risco (≈25× o limite com stop de 99%) | `tests/test_live_risk_service.py::test_real_risk_manager_with_remote_stop_and_small_capital_never_sends_an_order`, `::test_small_account_floor_that_exceeds_approved_risk_is_rejected_not_sent` |
| R2 | mesma função, ramo `else: stake_final = min_buffered_notional` | stake final pode exceder `max_operational_stake_usdt` | exposição acima do teto operacional | `::test_floor_above_max_operational_stake_is_rejected` |
| R3 | `risk/risk_manager.py` `RiskManager.evaluate_trade` | quantidade em `float` sem arredondar a LOT_SIZE; ccxt trunca depois, sem recalcular risco | quantidade enviada ≠ quantidade dimensionada | `test_quantity_is_floored_to_exchange_steps_before_the_intent_is_persisted` |
| R4 | `exchange/binance_client.py` `fetch_symbol_trading_filters` (≈L272–L316 originais) | mistura `limits.cost.min`/`MIN_NOTIONAL`/precisão; ignora `MARKET_LOT_SIZE`, `applyMinToMarket`, `avgPriceMins`, `maxQty`, status, tipos de ordem | filtros não aplicáveis ou ausentes | `tests/test_stage3_risk_capital.py` (filtros/aplicabilidade) |
| R5 | `config/settings.py` `RiskSettings.max_daily_loss_percent` / `max_drawdown_pct` | definidos mas **nenhum** módulo de execução/risco os consulta (grep em `execution/ risk/ exchange/ monitoring/ main.py`) | limites de perda diária e drawdown inexistentes na prática | grep; novos mecanismos em `risk/protections.py` |
| R6 | LIVE | sem limite de exposição por ativo/agregada nem circuit breaker | n/a | idem |

## 5. Hipóteses não confirmadas

- Valor real de `STAKE_AMOUNT_PCT`, `RISK_PERCENT` e `MIN_OPERATIONAL_STAKE_USDT` do `.env` produtivo: **não lido** (arquivo de segredos; só hash). Os números usam os defaults do código (`config/settings.py` L210–L258).
- Taxas da conta (maker/taker/BNB discount): usadas 0,1%/lado e slippage 0,1%/lado como **premissas** da grade, não medidas.
- Que a Binance valide `NOTIONAL` de MARKET contra `avgPriceMins`: o módulo aproxima com `notional_buffer` (1% no executor); comportamento real não verificado.
- Ordens protetoras nativas reais: avaliadas só em modelo puro (§6), não em exchange.

## 6. Alterações realizadas

Novos: `risk/exchange_filters.py`, `risk/sizing.py`, `risk/protections.py`, `risk/capital_analysis.py`, `scripts/analyze_small_accounts.py`, `docs/recovery/evidence/etapa03_small_accounts.json`, `tests/fixtures/binance_exchange_info_20261213.json`, `tests/fixtures/binance_prices_20261213.json`, `tests/test_stage3_risk_capital.py`.

Modificados: `execution/live_risk_service.py` (`_enforce_final_limits`, `_apply_small_account_adjustment` retorna se ajustou e rejeita acima do stake operacional máximo; repassa `available_quote`/`cash_floor`), `execution/order_executor.py` (`_exact_quantity`), `exchange/binance_client.py` (`fetch_exact_symbol_filters` com `_markets_loaded_at`, recarga pública a cada 6 h), `tests/test_live_risk_service.py`, `tests/order_sim.py`, `tests/test_order_reconciliation.py`.

### Filtros e regras de arredondamento

- LOT_SIZE e MARKET_LOT_SIZE (quando `stepSize>0`): quantidade arredondada **para baixo** até satisfazer todos os passos; mínimo/máximo; `NOTIONAL` só quando `applyMinToMarket`; `maxNotional` só quando `applyMaxToMarket`; `PRICE_FILTER` via `round_price` (ordens limitadas/protetoras); status `TRADING` e `MARKET` em `orderTypes`.
- Snapshot datado (`captured_at`, `source`): recusado se > 24 h ou no futuro. Filtros históricos **não** são presumidos iguais aos atuais; backtests devem fornecer o snapshot da data (Etapa 4).
- Validação repetida **após** arredondamento (`check_market_order`), com motivos explícitos.

### Dimensionamento (`size_long_position`)

`risk_budget = capital_total × risco%`; `custo por unidade = (entrada−stop) + taxas entrada/saída + slippage adverso`; `quantidade = orçamento / custo`; limites: stake, caixa (disponível − reservado − reserva mínima), exposição por ativo, exposição agregada; arredonda para baixo; valida filtros; **recalcula o risco** (`risk_amount_final`) e rejeita se exceder o orçamento ou o caixa. Fator de score só reduz (0 < f ≤ 1). `minimum_operational_capital` fornece o limiar técnico e qual limite é vinculante.

### Proteções (`risk/protections.py`)

Configuráveis e desligadas por padrão (`None`). Perda diária, drawdown, falhas de execução e inconsistência **travam** (`CircuitBreaker`, só reset por operador com justificativa); dados velhos/desconhecidos e conectividade não travam. Entradas bloqueadas; **saídas e stop de emergência permanecem permitidos** (nenhuma posição é abandonada). `emergency_stop_triggered` usa queda a partir da ENTRADA, independente do sinal.

### Ordens protetoras nativas (modelo simulado, `simulate_protective_stop`)

| Tipo | Gap abaixo do stop | Observação |
|---|---|---|
| STOP_LOSS (market) | executa no próximo preço disponível: `slippage = stop − preço` (teste: 5 de slippage) | protege contra queda, não contra gap de preço |
| STOP_LOSS_LIMIT | **não executa** se o preço cai abaixo do limite (`GAPPED_BELOW_LIMIT_UNFILLED`) | pode deixar a posição desprotegida |

Efeitos adicionais a validar em exchange real antes de qualquer uso: a ordem trava o saldo base (conflita com a checagem `OPEN_ORDERS_REQUIRE_RECONCILIATION` do LIVE), fills parciais e falhas de colocação. **Não habilitado.**

## 7. Arquivos, classes, funções

`risk/exchange_filters.py`: `SymbolFilters.from_binance_symbol`, `floor_market_quantity`, `minimum_market_quantity`, `check_market_order`, `round_price`. `risk/sizing.py`: `SizingPolicy`, `SizingRequest`, `SizingDecision`, `size_long_position`, `minimum_operational_capital`. `risk/protections.py`: `ProtectionConfig`, `evaluate_protections`, `CircuitBreaker`, `emergency_stop_triggered`, `simulate_protective_stop`. `execution/live_risk_service.py`: `LiveRiskService.execute_market_buy_with_risk`, `_enforce_final_limits`, `_apply_small_account_adjustment`. `execution/order_executor.py`: `OrderExecutor._exact_quantity`/`_register_intent`. `exchange/binance_client.py`: `BinanceClient.fetch_exact_symbol_filters`.

## 8. Decisões arquiteturais

1. Rejeitar > ajustar: nenhum piso, arredondamento ou taxa pode aumentar o risco aprovado.
2. Decimal em todo cálculo crítico novo; floats só na fronteira com a configuração legada.
3. Os limites do código (risco 1% do saldo livre; stake) permanecem as fontes de verdade; esta etapa não os altera nem propõe aumento de exposição para "caber" no mínimo da exchange.
4. Proteções como biblioteca opt-in (sem religar nada em produção).

## 9. Testes executados / 10. Resultados

Harness isolado (`scripts/run_isolated_tests.py`). Arquivos: `test_stage3_risk_capital` (28), `test_live_risk_service` (11: 7 anteriores + 4 novos), `test_order_reconciliation` (29), `test_order_intents` (38), `test_live_intent_integration` (9) e regressão `test_order_executor`, `test_live_execution_cycle`, `test_live_trading_service`, `test_live_cli`, `test_dust_observability`, `test_live_accounting_schema`, `test_risk`, `test_portfolio_value_provider`: **241 aprovados, 0 falhas** (execução conjunta). Falhas pré-existentes nos demais arquivos foram comparadas com o commit de referência limpo (clone temporário em `cc0192df`): resultados idênticos (ver Etapa 02 §10).

## 11. Evidências de isolamento

`PROTECTED_UNCHANGED=True` no harness; fixtures públicas versionadas (nenhum dado de conta). Nenhum acesso a `.env`.

## 12. Métricas relevantes — viabilidade técnica por capital

Premissas: taxa 0,1% e slippage 0,1% por lado (custo de ida e volta ≈ **0,40%** do nocional, ou seja, a vantagem bruta por operação precisa superar 0,40% só para empatar); `MIN_FREE_USDT_RESERVE` = 4 USDT; filtros/preços públicos de 13/12/2026 (BNB 451,32; BTC 47.927,71; ETH 1.481,27; SOL 57,47).

Capital técnico mínimo (USDT, todo o saldo livre, sem outra exposição) — `docs/recovery/evidence/etapa03_small_accounts.json`:

| Cenário | BTC | ETH | BNB | SOL | Limite vinculante |
|---|---|---|---|---|---|
| código: risco 1%, stake 2%, stop 2% | 263,87 | 259,48 | 271,06 | 256,00 | stake |
| risco 1%, stake 25%, stop 5% | 28,42 | 27,94 | 29,19 | 27,57 | risco |
| risco 1%, stake 25%, stop 8% | 44,20 | 43,47 | 45,41 | 42,88 | risco |
| risco 1%, stake 25%, stop 15% | 81,03 | 79,68 | 83,24 | 78,61 | risco |
| risco 1%, stake 50%, stop 25% | 133,65 | 131,43 | 137,29 | 129,66 | risco |
| forma LIVE atual: risco 1%, stop 99% | 523,00 | 514,31 | 537,26 | 507,40 | risco |

Frequência de rejeição (24 combinações símbolo×cenário por capital): 20 USDT 100%; 35 → 83%; 50 → 67%; 100 → 50%; 250 → 33%; 500 → 17%; 1.000 → 0%.

DUST: um passo de lote vale 0,48 (BTC), 0,15 (ETH), 0,45 (BNB), 0,06 (SOL) USDT; com taxa cobrada em ativo base o resíduo de até um passo pode ficar retido. Resíduo é preservado (ownership/custo/PnL), **nunca** tratado como liquidado (ledger `ledger_inventory`/`audit_account`, Etapa 2).

**Viabilidade econômica: NÃO AVALIADA** (nenhuma vantagem estatística demonstrada; custo mínimo de 0,40% por ciclo já consome movimentos pequenos).

## 13. Comparação antes e depois

| Item | Antes | Depois |
|---|---|---|
| Piso de conta pequena | eleva stake sem checar risco | rejeita se risco final > limite ou stake > teto operacional |
| Risco reportado | do RiskManager (pré-ajuste) | recalculado com a quantidade final |
| Quantidade enviada | float truncado pelo ccxt | Decimal arredondado para baixo, validado e persistida na intenção |
| Filtros | dict simplificado | filtros exatos por tipo de ordem, datados |
| Perda diária/drawdown | ignorados no LIVE | mecanismos disponíveis (opt-in), testados |

## 14. Riscos residuais

- Mecanismos de `risk/protections.py` **não** estão ligados ao ciclo LIVE (decisão para não alterar parâmetros automaticamente); entram na Etapa 8/validação prospectiva.
- Risco monetário com stop de 99% é, na prática, o risco de perda total da posição; um stop de emergência (ex.: 8%) exige decisão explícita e teste prospectivo.
- Gaps/slippage: o orçamento inclui slippage adverso configurado, mas não protege contra gaps maiores.
- Filtros reais podem mudar; snapshot é recarregado (6 h) e rejeitado se > 24 h.
- Proteções nativas da exchange não foram validadas em ambiente real.

## 15. Dependências e pendências

Etapa 4 deve consumir `SymbolFilters`/`SizingPolicy` no backtest; Etapa 8 define o capital do piloto sem aumentar exposição apenas para cumprir mínimos.

## 16. Rollback

`git revert` do commit da etapa. A mudança de comportamento (rejeição de entradas incompatíveis) desaparece com o revert.

## 17. Commit

Registrado no `ROADMAP.md`.

## 18–20. Status

**GO técnico** (simulação). Critérios 3.6 atendidos: ordens simuladas respeitam limites finais (teste de grade `test_no_floor_ever_increases_risk_over_a_grid`), nenhum ajuste excede o risco aprovado, filtros aplicados por tipo de ordem, conservação financeira (Etapa 2) e DUST preservados, circuit breakers testados, proteções documentadas, regressões iguais ao baseline.
