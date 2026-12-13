# Etapa 08 — Preparação para Retorno ao LIVE

Data: 13/12/2026.

## Status

**BLOQUEADA / INELEGÍVEL para LIVE.** Nenhuma autorização produtiva. Não emitir `READY_FOR_LIVE_APPROVAL`. Etapas 1–5 estão tecnicamente implementadas localmente; Etapa 6 foi NO-GO econômico; Etapa 7 não ocorreu. Portanto os pré-requisitos 8.1 não são atendidos.

## 1. Resumo executivo

Não foi feito deploy, push, provisionamento de segurança produtiva, migration, consulta privada ou ordem. `--enable-real-orders` permanece inalterado. A configuração LIVE histórica `Sma200RegimeGated v1` não é economicamente aprovada e o capital disponível é inferior ao mínimo técnico. Esta documentação prepara um checklist futuro, sem ativar nada.

## 2–3. Pré-requisitos e problemas investigados

| Pré-requisito | Situação |
|---|---|
| Etapas 2–5 técnicas aprovadas | Sim, localmente/simulação |
| GO econômico Etapa 6 | **Não** — 0/15 aprovadas |
| Validação prospectiva Etapa 7 | **Não realizada** |
| Segurança provisionada | **Não** — controles aprovados localmente, provisionamento pendente |
| Estratégia congelada | **Não** |
| Reconciliação integral | Em simulação; MySQL/InnoDB e exchange real não validados |
| Filtros/capital mínimo | Sim (Etapa 3); capital 29,5 <256–537 USDT |
| Limites de risco, contingência, rollback | Proposta abaixo; não habilitada |

## 4–6. Plano somente documental (NÃO executado)

### Provisionamento futuro (exige autorização separada)

1. Ambiente staging isolado, serviço sem acesso a worker produtivo.
2. Provisionar Argon2id/JWT/session DB com ACL; `API_ENABLE_PROCESS_CONTROL=0` e mocks desabilitados.
3. Backup e hash do banco/ledger. Não restaurar ledger sem revisar intents UNKNOWN.
4. Migration de persistência MySQL apenas em manutenção aprovada; nunca no banco produtivo deste programa.
5. Binance Spot somente; filtros atuais recarregados; sem margem/futuros/alavancagem.
6. Reconciliar ordens por `clientOrderId`, trades/fills, saldos free/total, ownership e DUST.
7. Abrir uma ordem UNKNOWN/RECONCILIATION_REQUIRED bloqueia novas entradas por design.
8. Dry-run privado somente quando houver conta/teste e autorização explícita; ainda sem ordem de piloto.

### Kill switch

- Bloqueia novas entradas imediatamente.
- **Não abandona posições existentes**: permite SELL/stop/emergency-close e reconciliação.
- Fonte de estado em arquivo/flag durável e auditado; não altera posições sozinho.
- Ordem do shutdown: bloquear BUY → cancelar jobs de entrada → concluir/reconciliar ordens incertas → manter gerenciamento de saída.

### Monitoramento/alertas

LIVE/PAPER/BACKTEST/RESEARCH/MOCK separados; capital livre/reservado, exposição, PnL/fees/DUST, UNKNOWN, anomalias, drawdown, motivo de bloqueio, hashes da configuração. Dados simulados sempre marcados `X-CryptoTrade-Data-Source: SIMULATED`.

## 7–10. Piloto proposto (não autorizado)

Não existe piloto elegível. Um futuro piloto só pode ser definido depois de GO econômico/prospectivo e de um capital mínimo da estratégia aprovada. Limites nunca devem ser elevados só para atingir mínimos Binance.

Checklist mínimo futuro:
- capital ≥ mínimo da estratégia (não apenas exchange) + reserva + margem de slippage;
- 1 posição, sem leverage;
- exposição ≤ limite calculado com stop final;
- perda diária/drawdown configurados pelo Etapa 3 (`CircuitBreaker`, opt-in);
- quantidade máxima de posições/turnover definidos pelo experimento;
- duração e número de trades baseados na frequência observada;
- interrupção automática por inconsistency/UNKNOWN/dados stale/limite/credencial expirada;
- revisão a cada fechamento e por datas fixas, sem mudar parâmetros.

## 11–14. Riscos, isolamento, dependências

- SQLite ledger é local/host único; falta validação real/InnoDB e backup operacional.
- Exchange idempotência/visibility por `origClientOrderId` não foi comprovada real.
- Fills/fee BNB em terceiro ativo não estão totalmente validados para decisões reais.
- Configuração de segurança ainda não provisionada, chaves e ACL ausentes.
- Sma200RegimeGated não é candidata; capital insuficiente.

## 15–18. Pendências, rollback, commit, status

Pendentes: Etapa 6 nova/aprovada; Etapa 7 2–3 meses ou amostra justificada; capital; autorização; provisionamento/migração; validação real de execução read-only; execução do plano. Rollback de implantação futura: desarmar flag, bloquear entradas, preservar saídas/reconciliação, restaurar configuração sob aprovação, não apagar ledger. Commit: documentação final. Status: **BLOCKED_BY_ECONOMIC_NO_GO**.

## 19–20. Justificativa

Elegibilidade LIVE exige aprovação econômica prospectiva, não apenas GO técnico. Hoje há prova técnica local de partes críticas e prova econômica contrária/insuficiente. Não solicitar autorização para “testar com pouco dinheiro”: não há candidato qualificado e o saldo não comporta os limites. Retorno e capital NÃO foram aumentados para cumprir a ordem da exchange.
