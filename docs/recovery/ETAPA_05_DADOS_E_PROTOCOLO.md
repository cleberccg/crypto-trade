# Etapa 05 — Base Histórica e Protocolo de Pesquisa

Data: 13/12/2026. Coleta somente de arquivos **públicos** `data.binance.vision`; sem credenciais/endpoints privados, sem banco produtivo, sem migração/deploy/push.

## 1. Resumo executivo

Foi criada uma base histórica completa, para 1d/4h/1h, dos pares Spot líquidos BTC/USDT, ETH/USDT, BNB/USDT e SOL/USDT, desde a primeira data publicada em cada par até o último dia UTC completo (12/12/2026). Arquivos mensais/diários tiveram o SHA-256 oficial verificado; os Parquet e o cache bruto ficam ignorados pelo Git. `docs/recovery/evidence/dataset_catalog.json` registra fonte, cobertura, hashes, gaps, anomalias, proveniência e uso.

Problemas reais da fonte foram **preservados**: BTC/ETH/BNB têm lacunas e 43 timestamps fora da grade em 1h (todos no intervalo de 09/02–10/02/2018 em torno de :28:14/.15); SOL 1h tem 10 lacunas; candles 4h de BTC/ETH/BNB têm 8–9 lacunas. Nenhum candle foi inventado/preenchido. Os datasets 1d (diretos da Binance) têm zero gaps/duplicatas/OHLC inválido e agregam exatamente a partir de 4h; são a fonte **primária** para a Etapa 6. 1h é bloqueado para pesquisa de rotatividade/efeitos executivos até saneamento explícito do conjunto ou exclusão do intervalo anômalo.

Também foram implementados: protocolo de pré-registro append-only com cadeia de hashes e orçamento de variantes, classificação de todo histórico anterior ao programa como **DEVELOPMENT** (incluindo o antigo “holdout” de 01/06/2026, já reutilizado/observado), walk-forward com purge/embargo e benchmarks obrigatórios.

Status: **GO para pesquisa em 1d/4h com lacunas tratadas explicitamente**. GO condicionado: 1h e microestrutura são **NO-GO** nesta base até haver tratamento pré-registrado dos conhecidos.

## 2. Objetivo

Base confiável/representativa, catálogo e protocolo científico que impeçam reutilização furtiva de holdout, resultados sem custos/benchmarks e otimização ilimitada.

## 3. Problemas investigados

Candles ausentes, duplicatas, timestamps/timezone, OHLC, volume, gaps, agregações, listagem, delistagem, proveniência, hashes, cache incremental, registro de hipóteses, variantes, divisões temporais e benchmarks. Fontes anteriores do repositório (`autonomous_*registry`, resultados JSON/MD, MySQL) foram tratadas como histórico já examinado, não como holdout independente.

## 4. Problemas confirmados

- A frequência 1h de BTC/ETH/BNB contém 43 candles off-grid em 09–10/02/2018 (`2018-02-09 09:28:14.789Z`–`2018-02-10 03:28:15.787Z`) publicados assim nos arquivos; a agregação 1h→4h apresenta 10–11 divergências de open, 3–4 de high/low e 10 de close — consistentes com essa janela anômala.
- Lacunas existentes: BTC 1d 0/4h 9 (17 barras)/1h 28 (127); ETH as mesmas; BNB 0/8 (16)/27 (120); SOL 0/0/10 (19).
- O antigo `FINAL_HOLDOUT_START=2026-06-01` **não é independente**: pesquisas anteriores terminaram nele por construção, mas o sistema foi observado em paper/LIVE no mesmo histórico recente e os registries anteriores fizeram seleção/diagnósticos. O protocolo marca `2017-08-01`–`2026-12-13` inteiro como DEVELOPMENT.
- Nenhum registro global anterior impedia alterar critérios depois do resultado ou contava o orçamento de variantes. Corrigido com `ExperimentRegistry`.

## 5. Hipóteses não confirmadas

- Que todas as lacunas resultem de falha a montante ou suspensão oficial do par: a fonte não fornece justificativa. Mantidas como gaps conhecidos; não rotuladas como outage da exchange sem evidência.
- Que os arquivos 1h anômalos possam ser reindexados com segurança: rejeitado; reindexar inventaria candles.
- Que `data.binance.vision` seja livre de erros futuros: cada arquivo continua coberto por checksum e validações.

## 6. Alterações

Novos: `scripts/collect_public_klines.py`, `research_protocol/data_quality.py`, `research_protocol/experiments.py`, `research_protocol/validation.py`, `research_protocol/benchmarks.py`, `research_protocol/__init__.py`, `tests/test_research_protocol.py`, `docs/recovery/evidence/dataset_catalog.json`. `simulation/engine.py` recebeu normalização `.as_unit("ns")` no hash (semântica de simulação inalterada).

Dados locais ignorados: `data/historical/**`, arquivos ZIP e Parquet; catálogo/versionamento de evidência somente (sem expor dados volumosos).

## 7. Arquivos, classes e funções

- `collect_public_klines.parse`: microsegundos (arquivos 2025+) convertidos para ms; `cached_zip`: GET somente, checksum oficial; `collect`: mensal + diário do mês corrente, concorrência limitada.
- `QualityReport`, `check_candles`, `dataset_hash`, `check_aggregation` (`OFF_GRID_TIMESTAMPS`, gaps, OHLC, volume, timezone, hash).
- `ExperimentRegistry`: `set_budget`, `preregister`, `complete`, `verify`, `classify_period`; Genesis guarda todos os dados já examinados; critérios têm `criteria_hash`; nenhuma conclusão pode mudar critérios.
- `walk_forward_folds`/`verify_folds`: `[train][purge+embargo][selection][purge+embargo][test]`; parâmetros só de train, seleção só em selection, avaliação no test.
- `benchmark_suite`: caixa, buy-and-hold ideal, buy-and-hold com custos, exposição comparável, tendência simples.

## 8. Decisões arquiteturais

1. Diretório de histórico `data/` é local/ignorado; integridade é demonstrada pelo catálogo (hash+rows+qualidade).
2. Não preencher lacunas. Estratégias diárias podem usar os 1d diretos completos; 4h usa os segmentos completos, com gap rejeitado como decisão proibida atravessando o gap; 1h está bloqueado.
3. Um período não é independente só porque se chama OOS: após qualquer `COMPLETED`, ele vira DEVELOPMENT e não pode ser declarado holdout posterior.
4. Critérios são congelados antes da avaliação e armazenados com hash; a amostra e o orçamento de variantes também ficam congelados.

## 9. Cobertura e qualidade

| Par | 1d | 4h | 1h | primeiro candle |
|---|---:|---:|---:|---|
| BTCUSDT | 3.405, 0 gaps | 20.412, 9 gaps/17 barras | 81.589, 28 gaps/127 + 43 off-grid | 2017-08-17 |
| ETHUSDT | 3.405, 0 gaps | 20.412, 9 gaps/17 | 81.589, 28/127 + 43 off-grid | 2017-08-17 |
| BNBUSDT | 3.324, 0 gaps | 19.928, 8 gaps/16 | 79.653, 27/120 + 43 off-grid | 2017-11-06 |
| SOLUSDT | 2.315, 0 gaps | 13.889, 0 gaps | 55.535, 10/19 | 2020-08-11 |

Último candle de todos: 2026-12-12 UTC. 1d agrega exatamente a partir de 4h em todos os 4 pares (BTC 3.394 bins comuns; ETH 3.394; BNB 3.315; SOL 2.314; zero divergências OHLC/volume). A agregação 1h é falha para BTC/ETH/BNB devido à janela de 2018; SOL 1h→4h tem zero divergência de OHLC (3 divergências de volume toleradas como arredondamento float), mas falha de 1h→1d em volume (0 OHLC) — 1h continua reservado para coleta, não estratégia automática.

Hashes e todos os detalhes (incluindo cada gap) estão em `dataset_catalog.json`.

## 10. Protocolo científico congelado para a Etapa 6

- Pré-registro de cada família ANTES da avaliação; variante = qualquer mudança de parâmetro, ativo, timeframe, saída, custo, filtro ou regra.
- Orçamento inicial: até **12** variantes por família (4 famílias prioritárias = 48; 8 regime-adaptativas; 4 revisão Sma200; sem repetição automática).
- Período: train 3 anos, selection 12 meses, test 12 meses; walk-forward diário rolling/expanding, 10 dias de purge+embargo por trade de máxima manutenção (aumentar quando o sinal usar janela de > 10 dias nos rótulos).
- Critérios não são alterados depois dos resultados: expectativa líquida > 0; CI pareado de retorno diário vs benchmark com limite inferior > 0; DSR > 0,95 ou correção equivalente; OOS/walk-forward positivo em ≥ 60% dos folds; no fold/custo normal; DD dentro do orçamento (15%); nenhum top-3 > 50% do lucro bruto; ≥ 30 trades **por hipótese** sem declarar 30 como automaticamente suficiente; stress 0,15%/lado + 5 bps e 2 barras de atraso; mínimo capital técnico da Etapa 3; comparação com todos os benchmarks.
- `PF > 1` isoladamente nunca aprova.

## 11. Testes / 12. Resultados

`tests/test_research_protocol.py`: **13 aprovados** (qualidade, gaps sem preenchimento, duplicata conflitante, timezone/grid/OHLC, hash estável entre ns/ms, agregação, registry/budget/critério imutável/tamper, histórico examinado, walk-forward/purge/embargo, 5 benchmarks/custos). `PROTECTED_UNCHANGED=True`.

## 13. Isolamento

Coleta por URLs públicas e arquivos ZIP; `urllib`, sem header de autenticação. Nenhum import de settings/DB/.env. Rerun do coletor não baixa arquivos com checksum válido (cache local). Testes usam frames sintéticos.

## 14. Riscos residuais

- 1h é bloqueado por anomalias; microestrutura requer novos dados e hipótese específica (não coletados).
- Histórico é sobrevivência apenas dos 4 pares listados; não inferir universo maior.
- Fonte pública não comprova filtros históricos da exchange; backtest precisa snapshot datado quando aplicável.
- DSR/correções não cobrem pesquisa feita antes deste registro em quantidades não recuperáveis.

## 15. Dependências / 16. Pendências

Etapa 6 deve usar 1d e/ou 4h completo com tratamento de gaps; pré-registrar antes de qualquer resultado. Pendência: identificar formalmente a causa das anomalias 1h sem consultar endpoint privado (consulta futura pública aos metadados/arquivo upstream, se necessário).

## 17. Rollback

`git revert` do commit. Dados `data/historical` locais podem ser mantidos (não contêm credenciais e são ignorados).

## 18. Status / 19. Commit / 20. Justificativa

**GO condicionado (dados/protocolo)**. Cobertura/proveniência/hashes conhecidos, qualidade 1d demonstrada, 4h/SOL e gaps de 4h documentados, 1h com NO-GO até tratamento, períodos reutilizados identificados, registry e critérios funcionais, benchmarks disponíveis. Commit registrado no `ROADMAP.md`.
