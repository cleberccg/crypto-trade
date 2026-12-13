# Continuação — Fase 2

Checkpoint de 13/12/2026. Todo o escopo original9–31 e complementar está em [ROADMAP_FASE_2.md](../../ROADMAP_FASE_2.md). Não descartar as Etapas1–8 ou seus registros. A Fase 2 NÃO está integralmente concluída. Este checkpoint separa implementação, testes, execução e evidência econômica.

## Ambiente disponível

Frontend http://127.0.0.1:5173 ; API http://127.0.0.1:8010 ; docs http://127.0.0.1:8010/docs ; health /health ; PostgreSQL127.0.0.1:55432. ProjetoCompose cryptotrade-research, volume exclusivo. Redis não necessário. Somentelocalhost, sem credencial financeira. Credenciais locais no arquivo privado secrets/research-local/ACESSO_LOCAL.txt, sem publicação no relatório/Git. API e frontend devem permanecer ligados ao finalizar.

## Matriz de avanço e pendências

| Etapa | Implementado/executado | Pendência / gate objetivo |
|---|---|---|
|9|Auditoria independente das15 variantes e motivos individuais; capitais revisados|Sharpe/Sortino e componentes de custos não recuperáveis do agregado; exigir equity/ledger sincronizados antes de recalcular; não reinventar valores|
|10|Descoberta3768 instrumentos via endpoints públicos, filtros/precisão/status/bid/ask/volume|Listagem/deslistagem oficiais e evolução histórica do universo não certificadas; permissionamento de conta UNKNOWN|
|11|Matriz oficial Brasil, separação global/BR/API/histórico/conta/research/execução|Disponibilidade individual de ações/ETFs e permissões autenticadas não verificadas; não consultar APIs privadas|
|12|40 datasets,32diários,28novos, cache/checkpoint/checksum/ZSTD/retomada, concorrência1|1h ampliado e demais resoluções, arquivosDataVision abrangentes, deslistados e quota global de armazenamento pendentes; gates de qualidade bloqueiam aprovação|
|13|Grafo cambial causal Decimal/Fraction com bid/ask/freshness e taxas; FXdiário coletado|SériePTAX/custo por rota histórico e atribuição cambial integral não integrados; não converter automaticamente USD/USDT|
|14|PAXG/XAUT catalogados e coletados; classificação distinta de ETF/subjacente|Pesquisa econômica ouro/prata/ações/juros e tracking/custódia/emissor ainda não executada|
|15|Fontes oficiaisBrasil e taxa mínima; universo individual na interface|Sem históricos ajustados/calendários/dividendos/splits/FX validados; nenhuma simulação de ação tradicional autorizada como evidência|
|16|ConectoresSGS/FRED/ECB; tabela append-only com referência, ingestão e publicação/revisão desconhecidas|Uma observação disponível na coleta;13indisponíveis. Sem vintagesALFRED/IBGE/PTAX integrados. Unknownpublication bloqueia backtest macro|
|17|ValidaçãoOHLCV/UTC/duplicatas/gaps/hash e bloqueio de jobs comflags|Corporateactions/símbolos/delistados e política de qualidade para todos os mercados pendentes|
|18|Ledger exato multimoeda/eventos/FX e motor exato de rotação cripto; testes de conservação causalidade|Motor unificado com calendários acionários/corporateactions/rendimentos/ownership ainda parcial; não usar componentes isolados como certificação completa|
|19|Taxas/spread/slippage, latência, filtros atuais/rounddown/DUST/rejeições e mínimos de ações|Impacto, L2, preenchimentos parciais, limites históricos, estresse de liquidez/volatilidade e tarifas reais não comprovados|
|20|SMA200/slope20/ADX14/ATR14/vol20/momentum90; prefix invariance; UIreal|Breadth, liquidez e regimes macro/rotação completa não validados; modelos simples descritivos|
|21|Hipóteses cambiais catalogadas no escopo; dados públicos disponíveis|Não houve lote científicoFX; requer protocolo próprio, FX/PIT/custos/benchmarks adequados|
|22|Hipóteses de ouro catalogadas; dados disponíveis|Não houve lote científicoouro; novo protocolo antes de parâmetros/seleção|
|23|Hipóteses ações/ETFs e custos documentados|Sem dataset ajustado/calendário/ações individuais verificados; não fabricar dados|
|24|Quatro variantes congeladas de rotação mensal/momentum90/1,2,3,5 posições/caixa;176 cenários|Falham gates no capital de referência; não otimizar para recuperar resultado; cross-market semanal/regime/risco ainda não validado|
|25|Ciclos públicos de três pernas, filtros atuais, bid/ask, custos, DUST, top-of-book; stale bloqueia|Somente THEORETICAL_NOT_EXECUTABLE; faltam L2 sincronizado, duração e fills; nunca enviar ordens|
|26|Documentação pública e SoftStaking manual identificados|APR/APY/limites/validade reais desconhecidos; sem aplicação/resgate nem endpoints privados|
|27|Gates centrais testados, motivos de rejeição e caixa; nenhuma autorização financeira|Seletor não validado historicamente; correlação/capital/filtros/statisticalevidence completos exigidos antes de GOresearch|
|28|Pré-registro quatro variantes, orçamento 176 cenários, seeds/código/fontes/datasets/hashchain; histórico visto marcadoDEVELOPMENT|Novo lote semDSR/PBO/MC/purging/embargo; bootstrap posterior descritivo1000 draws e correção anual em arquivo separado; critérios e limitações registrados, sem alegar OOS inédito|
|29|Onze capitais×quatro custos×quatro variantes;88benchmarksBTC/BNB; marcação0.03970344BNB|Conversões hipotéticas históricas e simulações acionárias/multimoeda não realizadas sem referências adequadas|
|30|Frontend local antecipado, API real, login, tabelas, gráficos, favoritos, jobs/cancel/export e140 capturas/5resoluções|Partes sem fonte aparecem vazias/desconhecidas; referência multimoeda e preferências avançadas/per-jobCPU ainda parciais; bundle≈860kB tem aviso de tamanho|
|31|15 variantes anterioresECONOMIC_NO_GO, quatro novasINSUFFICIENT_DATA e gatesDD/Sharpe reprovados; zeroaprovadas|Fase 2 global não homologada. GO técnico restrito ao laboratório; NO-GO econômico/financeiro|

## Retomada segura

1. VerificarGit/health/portas/processos e hashes dos cinco artefatos protegidos. Preservar serviços de outros projetos (RAG8000/CyberAudit5433/8080).
2. Não repetir run_phase2_rotation.py sobrescrevendo registros: o runner recusa artifacts existentes. Reproduzir em diretório/checkpoint separado, com os mesmos hashes e configuração, quando necessário. Não ampliar orçamento após resultados.
3. Antes de migração real: MariaDB originaloffline precisa de export consistente autorizado somente leitura e restore validado em cópia. Não iniciar/recuperar original automaticamente. Migraçãofixture não comprova finanças reais.
4. Priorizar dadosPIT/filtros históricos/universo comdeslistados, benchmark correto e motores por mercado; só depois preregistrar novas famílias com orçamento explícito. Não fazer busca ilimitada.
5. Manter coletores públicos limitados e testes em tmp, nunca originais. Não iniciarLIVE/paper, ordens, endpointsprivados, conversões, push/deploy.

## Operação local

Ambiente já provisionado. Retomar: powershell -NoProfile -File scripts/start_research.ps1. Parar SOMENTE quando desejado pelo usuário: powershell -NoProfile -File scripts/stop_research.ps1. Não executado ao finalizar. Não usar down-v/prune/removevolume.

Instalação nova: criar .venv-research comPython 3.13 e instalar infra/research/requirements.txt; npmci no frontend; provision_research.ps1 cria apenas segredos aleatóriosprivados e recusa sobrescrita; dockercompose próprio up-dpostgres; bootstrap_research.py; seed_research.py; start_research.ps1. Segredos atuais NÃO devem ser reprovisionados. RESEARCH_MODE=1 é obrigatório aos utilitários; o launcherdefine explicitamente.

Rollback: [DATABASE_ROLLBACK.md](DATABASE_ROLLBACK.md). Não houvecutover. Original preservado, nenhum restorefinanceiro necessário.
