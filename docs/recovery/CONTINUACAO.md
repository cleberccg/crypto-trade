# CONTINUAÇÃO — Estado Exato do Programa

Data: 13/12/2026. Este arquivo permite retomar sem repetir coleta/testes/avaliações já executadas.

## Estado Git

Commits locais (sem push/deploy):
- Etapa 1: `cc0192df`
- Etapa 2: `ca6a3cb6`
- Etapa 3: `0c00289b`
- Etapa 4: `01dd2101`
- Etapa 5: `a7aac44f`
- Etapa 6: `ddfb3410`
- Docs finais/qualidade: hash do próximo commit no roadmap.

Árvore deve estar limpa depois do commit de documentação. Não rebase/reset/amend.

## Decisão de controle

**PARAR A PROGRESSÃO AUTOMÁTICA.** Etapa 6 = NO-GO econômico; Etapa 7 bloqueada; Etapa 8 inelegível. Não iniciar paper/live, não congelar Sma200RegimeGated, não habilitar `--enable-real-orders`, não usar endpoints privados.

## Evidências concluídas

- Segurança: 138 Python + 6 contratos frontend; TypeScript/build OK (Etapa 1).
- Integridade: ledger/reconciler (38+29+9 novos) e 133 regressões; Etapa 2.
- Risco: 28 testes + conjunto afetado 241; análise de capital; Etapa 3.
- Simulação: 31 novos + regressões; Etapa 4.
- Dados: 12 datasets Parquet em `data/historical` (local/ignorados); catálogo versionado; 1d zero gaps; 4h/1h anomalias documentadas; 13+regressões 57; Etapa 5.
- Pesquisa: 5 famílias/15 variantes, 0 aprovadas; 61 testes; evidence JSONL/JSON; Etapa 6.

## Comandos de reprodução (somente local/isolado)

```powershell
python -B scripts/run_isolated_tests.py tests/test_simulation.py tests/test_research_protocol.py tests/test_portfolio_engine.py tests/test_stage6_quantitative.py
python -B scripts/collect_public_klines.py
python -B research/stage6_quantitative_research.py
python -B scripts/analyze_small_accounts.py
```

O runner da Etapa 6 lê o registry existente e não cria novas variantes. Reexecutá-lo apenas recalcula as **mesmas** 15. Não adicionar parâmetros e rodar sem novo pré-registro/novo período.

## O que NÃO fazer

- Não usar `optimization/results` como holdout; arquivos operacionais devem manter hashes do roadmap.
- Não preencher lacunas 1h/4h; não arredondar ou reindexar timestamps off-grid de 2018.
- Não propor piloto para 29,5 USDT; mínimo técnico calculado 256–537 USDT.
- Não chamar endpoints privados, provisionar chaves, rodar migrations, deploy/push, iniciar/interromper workers.
- Não declarar `READY_FOR_LIVE_APPROVAL` nem `WAITING_PROSPECTIVE_DATA` sem candidato.

## Como reabrir o programa legitimamente

1. Definir nova hipótese econômica plausível e dados não examinados; só tempo prospectivo posterior a 13/12/2026 pode ser independente da história desta etapa.
2. Preencher orçamento/critério no `ExperimentRegistry` antes de avaliar; hash e período UNSEEN.
3. Coletar incrementalmente e validar (sem sobrescrever as evidências anteriores).
4. Executar uma passagem limitada; se falhar, encerrar e NO-GO.
5. Só após APPROVED, criar novo commit de freeze e iniciar Etapa 7 com duração 2–3 meses ou amostra justificada.

## Documentos

`docs/recovery/RELATORIO_EXECUTIVO_FINAL.md` consolida a decisão. `ROADMAP.md` é a fonte de status. `ETAPA_06_PESQUISA_QUANTITATIVA.md` contém a tabela de 15 variantes e as razões do NO-GO.
