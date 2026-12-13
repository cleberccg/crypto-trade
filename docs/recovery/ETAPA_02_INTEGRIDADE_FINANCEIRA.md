# Etapa 02 — Integridade Financeira e Execução Confiável

Data: 13/12/2026 (America/Sao_Paulo). Implementação local e isolada. Nenhuma ordem real, nenhum endpoint privado, nenhum deploy, nenhum push, nenhuma migration produtiva.

## 1. Resumo executivo

Antes desta etapa uma ordem podia sair sem qualquer registro durável de intenção, o `client order id` era aleatório e se perdia em timeout, e um timeout de compra **cancelava o Trade** embora a ordem pudesse existir na Binance (posse perdida → inventário órfão). Esta etapa introduz:

- `execution/order_intents.py`: ledger durável (SQLite local, transacional) com intenção + reserva de capital/inventário gravadas **antes** do envio, máquina de estados auditável, claim de despacho irreversível, deduplicação de fills/taxas e bloqueios por incerteza.
- `execution/order_reconciler.py`: consultas somente-leitura por client id/trades, normalização Binance/CCXT, política de "não encontrado ≠ inexistente" e auditoria de conta (inventário órfão, DUST, reservas, fills não aplicados).
- Integração: `OrderExecutor` exige o ledger; `BinanceClient.create_market_order` envia o `clientOrderId` persistido; `LiveTradingService` não cancela mais o Trade em timeout, bloqueia novas entradas e aplica uma única vez os resultados recuperados.

Status: **GO técnico em simulação** (todos os critérios 2.7 demonstrados contra Binance simulada). **Não** há garantia sobre a semântica real da exchange (ver §14).

## 2. Objetivo

Consistência entre intenções, ordens, fills, comissões, inventário, reservas e estado persistido, com recuperação determinística após falhas.

## 3. Problemas investigados

Fluxos de compra, venda, cancelamento, fills parciais e reinício em `execution/live_trading_service.py`, `execution/order_executor.py`, `execution/live_risk_service.py`, `exchange/binance_client.py`, persistência direta via SQL no serviço LIVE, legacy close (`execution/legacy_close.py`), DUST e o laboratório `research/order_capital_safety.py` (reaproveitado só como desenho: SQLite `BEGIN IMMEDIATE`, claim antes do envio, nunca reenviar incerto; o laboratório é BUY-only, temp-only e não pode ser importado por produção).

## 4. Problemas confirmados (antes → depois)

| # | Local (antes) | Operação | Impacto | Evidência |
|---|---|---|---|---|
| P1 | `execution/live_trading_service.py` `LiveTradingService._try_open_position` (≈L1132–1160 originais): handlers `ccxt.NetworkError` e `Exception` | `_db_cancel_trade(trade_id)` após timeout/erro | Trade CANCELLED com ordem possivelmente executada: posição sem dono, sem stop/venda | `tests/test_live_intent_integration.py::test_timeout_on_entry_does_not_cancel_trade_and_blocks_next_entry` |
| P2 | `exchange/binance_client.py` `BinanceClient.create_market_order` (≈L211–225 originais) | `create_order(symbol,"market",side,qty)` sem id | CCXT injeta `newClientOrderId` aleatório (CCXT 4.5.60, `binance.py` L5284–5290); impossível consultar ordem após timeout | leitura do código CCXT instalado |
| P3 | `execution/order_executor.py` `OrderExecutor.execute_market_buy/sell` | envio direto sem intenção | nenhuma intenção/reserva durável antes do envio | `test_no_order_without_durable_intent` |
| P4 | `LiveTradingService._try_open_position` | exceção após envio (parse/ORM) caía em `except Exception` e cancelava Trade | perda de ownership | `test_ledger_survives_orders_table_failure_without_losing_ownership` |
| P5 | `OrderExecutor._normalize_and_persist` | falha ao gravar `orders` após fill propagava exceção | idem P4 | idem |
| P6 | `LiveTradingService._reconcile_on_startup` | Trade OPEN com qty 0 gerava `RuntimeError` | impossível reiniciar com entrada incerta sem intervenção | `test_unknown_entry_trade_with_zero_quantity_does_not_break_restart_recovery` |
| P7 | `LiveTradingService._try_close_position` | SELL incerto só marcava `exit_pending` em memória/JSON | sem registro durável independente do MySQL/JSON; sem reconciliação por client id | `test_lost_exit_is_applied_from_ledger_and_position_is_closed_once` |
| P8 | `OrderExecutor` | duas entradas concorrentes não reservavam capital | sobre-alocação do mesmo USDT livre | `test_reservations_cannot_exceed_available_capital_across_symbols` |

## 5. Hipóteses não confirmadas

- Que a Binance rejeite client id duplicado de forma confiável em todas as janelas: **não verificado** (o simulador rejeita; a documentação pública indica reutilização permitida após ordem FILLED). Por isso a deduplicação é local e o ledger nunca reenvia.
- Que `fetch_order` por `origClientOrderId` enxergue sempre ordens aceitas recentemente: **não verificado**; por isso "não encontrado" só incrementa contador.
- Que `-1007`/5xx signifiquem sempre "executou": tratado como desconhecido (conservador), não como evidência.
- Persistência MySQL do ledger: **não implementada**. O ledger é SQLite local (um host, disco local). Integridade InnoDB/multi-host fica pendente (ver §15).

## 6. Alterações realizadas

Novos: `execution/order_intents.py`, `execution/order_reconciler.py`, `scripts/run_isolated_tests.py`, `tests/order_sim.py`, `tests/test_order_intents.py`, `tests/test_order_reconciliation.py`, `tests/test_live_intent_integration.py`.

Modificados: `exchange/base_exchange.py` (`OrderNotSentError`, `client_order_id` no contrato), `exchange/binance_client.py` (`create_market_order(..., client_order_id)`, `fetch_order_by_client_id`, `fetch_order_trades`, `fetch_exact_symbol_filters`, guard levanta `OrderNotSentError`), `exchange/binance_market_data_client.py`/`audit_live_readiness.py` (assinatura), `execution/order_executor.py` (inclui `_exact_quantity`: a quantidade é arredondada para baixo aos passos da exchange ANTES de gravar a intenção, para que a quantidade da intenção seja igual à enviada), `execution/live_trading_service.py`, `risk/exchange_filters.py` (dependência compartilhada com a Etapa 3), `tests/conftest.py` (ledger isolado por teste), fakes de teste (`test_order_executor.py`, `test_live_execution_cycle.py`, `test_live_trading_service.py`).

## 7. Arquivos, classes, funções (linhas atuais)

- `execution/order_intents.py`: `OrderState` L58; `TRANSITIONS` L78; `OrderIntentLedger` L278; `create_intent` L441; `claim_dispatch` L505; `abort_never_dispatched` L516; `release_stale_reservations` L531; `record_submission_error` L539; `require_reconciliation` L579; `record_observation` L596; `_plan_observation` L652; `mark_position_applied` L757; `resolve_reconciliation` L768; `check_invariants` L858; bloqueios `_entry_block` L398 / `_exit_block` L417.
- `execution/order_reconciler.py`: `normalize_exchange_order`, `OrderReconciler.reconcile_intent/reconcile_all`, `audit_account`.
- `execution/order_executor.py`: `is_definitive_rejection` L41; `OrderExecutor.__init__` L97; `_register_intent` L118; `_dispatch` L139; `execute_market_buy` L177; `execute_market_sell` L214; `_normalize_and_persist` (try/except ORM) L247.
- `execution/live_trading_service.py`: `_RecoveredOrder` L205; `_reconcile_on_startup` L906 (exclui Trades de entrada pendentes); `_cancel_entry_trade` L1054; `_resolve_order_intents` L1074; `_apply_pending_intents` L1100; `_apply_buy_intent` L1130; `_apply_sell_intent` L1154; `_try_open_position` L1183; `_try_close_position` L1535; `_apply_sell_result` L1648 (contabilidade pós-fill extraída sem alteração de fórmulas).

## 8. Decisões arquiteturais

1. **Ledger separado do MySQL** (SQLite, `synchronous=FULL`, `BEGIN IMMEDIATE`): uma queda do banco operacional não apaga intenções; sem migration produtiva. Caminho: `ORDER_INTENT_DB_PATH` ou `data/order_intents/order_intents.sqlite3` (ignorado pelo Git). Deve ficar em disco local persistente, com backup.
2. **Claim irreversível** (`RESERVED→SUBMITTING`, `attempts` nunca volta a 0, protegido por trigger). Crash entre claim e envio é indistinguível de crash após envio → incerto → reconciliação; nunca reenvio.
3. **Rejeição definitiva** somente se a exchange respondeu com erro explícito não ambíguo (`InvalidOrder`, `InsufficientFunds`, `BadSymbol`, `BadRequest`, `AuthenticationError`, `PermissionDenied`, sem marcadores `-1007/unknown/timeout`) ou `OrderNotSentError` (nada foi enviado). Todo o resto → `UNKNOWN`.
4. **Libertação de recursos** apenas em estado terminal com evidência da exchange, ou `CREATED/RESERVED` nunca despachado (`attempts=0`), ou atestado de ausência por operador com 4 verificações explícitas (`resolve_reconciliation`).
5. **Aplicação única** (`position_applied_at`): fills só alteram Trade/posição uma vez; enquanto pendentes, novas entradas ficam bloqueadas (`FILLS_NOT_APPLIED_TO_POSITION`).
6. **Evidência conflitante nunca altera dinheiro**: vai para `RECONCILIATION_REQUIRED` (reservas mantidas) ou, se o estado já era terminal, abre anomalia e congela o ledger.
7. **Decimal exato** no ledger; floats só na fronteira (`to_decimal(str(x))`).

### Máquina de estados

Estados: CREATED, RESERVED, SUBMITTING, UNKNOWN, ACKNOWLEDGED, PARTIALLY_FILLED, FILLED, CANCEL_PENDING, CANCELED, REJECTED, RECONCILIATION_REQUIRED. Terminais: FILLED, CANCELED, REJECTED. Incertos (bloqueiam entradas da conta): SUBMITTING, UNKNOWN, CANCEL_PENDING, RECONCILIATION_REQUIRED.

```mermaid
stateDiagram-v2
  [*] --> CREATED
  CREATED --> RESERVED: reserva ok
  CREATED --> REJECTED: capital/inventário insuficiente
  RESERVED --> SUBMITTING: claim irreversível
  RESERVED --> CANCELED: nunca despachado
  SUBMITTING --> UNKNOWN: timeout/erro ambíguo
  SUBMITTING --> REJECTED: rejeição definitiva
  SUBMITTING --> ACKNOWLEDGED
  SUBMITTING --> PARTIALLY_FILLED
  SUBMITTING --> FILLED
  UNKNOWN --> ACKNOWLEDGED
  UNKNOWN --> PARTIALLY_FILLED
  UNKNOWN --> FILLED
  UNKNOWN --> CANCELED: EXPIRED/CANCELED com evidência
  ACKNOWLEDGED --> CANCEL_PENDING
  PARTIALLY_FILLED --> CANCEL_PENDING
  CANCEL_PENDING --> CANCELED
  PARTIALLY_FILLED --> CANCELED: expirada após fill parcial
  UNKNOWN --> RECONCILIATION_REQUIRED: evidência conflitante / não encontrado persistente
  ACKNOWLEDGED --> RECONCILIATION_REQUIRED
  PARTIALLY_FILLED --> RECONCILIATION_REQUIRED
  SUBMITTING --> RECONCILIATION_REQUIRED
  RECONCILIATION_REQUIRED --> FILLED: só com evidência e operador
```

Reservas: BUY reserva `qty × preço × (1+slippage 1%) × (1+fee 0,2%)` em quote (+ `MIN_FREE_USDT_RESERVE`); SELL reserva a quantidade base. `held = reservado − consumido` enquanto não terminal; zero no terminal (o consumido vira exposição/inventário). Ordem acima da reserva abre anomalia `RESERVATION_OVERRUN` que bloqueia entradas até revisão.

## 9. Testes executados

Todos pelo harness isolado `scripts/run_isolated_tests.py` (cópia temporária, dotenv desabilitado, banco sintético, rede/subprocesso bloqueados).

- Novos: `tests/test_order_intents.py` (38), `tests/test_order_reconciliation.py` (26), `tests/test_live_intent_integration.py` (10).
- Regressão de execução/risco: `test_order_executor`, `test_live_execution_cycle`, `test_live_risk_service`, `test_live_trading_service`, `test_live_cli`, `test_dust_observability`, `test_live_accounting_schema`, `test_risk`, `test_portfolio_value_provider`.
- Regressão geral por arquivo: ver §10.

## 10. Resultados dos testes

- **Novos testes da etapa**: `test_order_intents` 38 aprovados; `test_order_reconciliation` 29 aprovados; `test_live_intent_integration` 9 aprovados (76 no total, 0 falhas).
- **Regressão de execução/risco** (`test_order_executor`, `test_live_execution_cycle`, `test_live_risk_service`, `test_live_trading_service`, `test_live_cli`, `test_dust_observability`, `test_live_accounting_schema`, `test_risk`, `test_portfolio_value_provider`): 133 aprovados antes e depois (os fakes de teste foram atualizados apenas para o novo parâmetro `client_order_id`/`available_quote` e para ecoar `clientOrderId`).
- **Etapa 1 (segurança)**: `scripts/run_security_stage1_tests.py` num venv temporário (`--system-site-packages` + `argon2-cffi`): **138 aprovados** (idêntico ao informado na Etapa 1); nenhum arquivo de API/autenticação foi alterado.
- **Regressão geral por arquivo** (um processo isolado por arquivo, 63 arquivos), comparada com um clone limpo de `cc0192df` em diretório temporário: os arquivos que já falhavam no commit de referência falham de forma **idêntica** (mesma contagem de aprovados/falhas): `test_asset_ranking_monitor` 1F/5P, `test_binance_audit_env` 1F/11P, `test_donchian_three_year` 3F/7P, `test_execution_framework_optimization` 1F/1P, `test_legacy_close_mysql` 35 erros (exige MySQL), `test_logging_multiprocess` 1F, `test_manual_close_accounting` 1F/21P/10E, `test_order_capital_safety` 9F/33P, `test_order_capital_safety_mysql` 6F/28P/1S, `test_spot_economic_audit` 1F/24P, `test_strategies` 2F/11P. Arquivos que exigem o ambiente do harness da Etapa 1 (`test_admin_auth`, `test_platform_control`, `test_live_dashboard`, `test_logging_api`, `test_new_platform_modules`, `test_execution_api`, `test_night_runner_health`, `test_webapi`) e `test_medium_term_trend` (instala audit hook próprio) falham de forma idêntica no baseline neste interpretador; os de segurança foram cobertos pelo item acima. **Regressões introduzidas por esta etapa: 0.** As falhas pré-existentes **não foram corrigidas** (fora do escopo; registradas como pendência).

## 11. Evidências de isolamento

O harness reporta `PROTECTED_UNCHANGED=True` (SHA-256 de `.env`, `live_positions.json`, `live_engine_diagnostics.json`, `application.log`, `platform_last_audit.json` antes/depois, idênticos aos do roadmap) e `BLOCKED_EVENTS` apenas com tentativas de subprocesso bloqueadas (já presentes na linha de base). Nenhum teste toca `data/order_intents` real: `tests/conftest.py` redireciona `ORDER_INTENT_DB_PATH` para o `tmp_path` de cada teste.

## 12. Métricas relevantes

Cenários simulados (Binance simulada): sucesso BUY/SELL, taxas em USDT/base/BNB terceiro ativo, resposta perdida (BUY e SELL), ordem ainda invisível, ausência persistente, rejeição definitiva, erro ambíguo `-1007`, fill parcial + EXPIRED, parcial com resposta perdida, indisponibilidade prolongada de consulta, reinício com UNKNOWN, corrida execução×reconciliação (2 variantes), 8 reconciliadores paralelos, 16 claims paralelos, 12 criações paralelas, falha de tabela `orders`, evidência forjada, ledger indisponível. **Reenvios indevidos: 0** (contagem de `create_market_order` verificada em cada cenário). **Contabilização duplicada: 0** (taxas/fills conferidos por conservação de caixa/inventário contra o saldo do simulador).

## 13. Comparação antes e depois

| Critério | Antes | Depois |
|---|---|---|
| Intenção durável antes do envio | não | sim (`create_intent` + `claim_dispatch`) |
| client order id persistido | não (aleatório CCXT) | sim, derivado do intent id (≤36, `^[A-Za-z0-9_-]+$`) |
| Timeout | Trade cancelado | UNKNOWN, reserva mantida, entradas bloqueadas |
| Reenvio possível | sim (novo ciclo) | não (claim irreversível + dedupe por decisão) |
| Fills/taxas duplicados | possível | impedido por PK `(symbol, fill_id)` e digest |
| Recuperação após reinício | exceção/ownership perdido | determinística via ledger |
| Reserva de capital concorrente | não | sim |

## 14. Riscos residuais

- Semântica real da Binance **não validada**: janela de idempotência de client id, latência de visibilidade em `GET order`, formato exato das respostas `FULL` em casos raros. Exige teste controlado futuro com autorização.
- Ledger SQLite é de host único; MySQL/InnoDB, multi-host e DR **não** implementados. Perda do arquivo do ledger = perda de intenções incertas (backup obrigatório antes do LIVE).
- Crash real de processo (kill) é simulado por exceções em pontos de falha e reabertura do arquivo; não há `os._exit` no harness (subprocessos bloqueados).
- MARKET BUY por quantidade pode exceder o orçamento reservado; tratado como anomalia bloqueante, não como teto absoluto de gasto.
- `_apply_small_account_adjustment` ainda eleva o stake silenciosamente (Etapa 3).
- Stops/proteções nativas e circuit breakers: Etapa 3.
- O processo LIVE em memória, se existir, executa código antigo até reinício autorizado.

## 15. Dependências e pendências

- Etapa 3 consome o ledger para reservas de risco.
- Pendente: persistência MySQL (migration autorizada), teste real controlado das consultas (`fetch_order_by_client_id`, `fetch_order_trades`), política de retenção/backup do ledger, painel do dashboard (UNKNOWN/RECONCILIATION_REQUIRED).

## 16. Procedimento de rollback

`git revert <commit desta etapa>` restaura o fluxo anterior. O arquivo `data/order_intents/order_intents.sqlite3` (se criado em execução futura) não deve ser apagado: contém intenções incertas.

## 17. Commit

Commit local `fix(execution): implement durable order intents and reconciliation` (hash registrado no `ROADMAP.md`; não pode constar no próprio commit). Sem push.

## 18. Status

**GO** (técnico, em simulação) para avançar à Etapa 3.

## 19. Justificativa objetiva

Critérios 2.7 atendidos nos cenários simulados: nenhum reenvio indevido, nenhuma liberação prematura, nenhuma contabilização duplicada, nenhuma perda silenciosa de ownership, recuperação determinística, transições auditáveis (`transitions`/`events`/`anomalies`), reservas consistentes (`check_invariants`), DUST preservado, regressões aprovadas, artefatos operacionais inalterados. Garantias dependentes da exchange real permanecem NÃO demonstradas e estão listadas em §5 e §14.
