# Relatório executivo — Fase 2

Data:13/12/2026. **GO técnico restrito para acesso ao laboratório local; NO-GO econômico e financeiro. A Fase 2 completa não está homologada.** Não há candidata aprovada, nem autorização para LIVE/paper operacional. Implementação, testes, simulações e validade econômica são resultados distintos.

## Acesso disponível

- Frontend: http://127.0.0.1:5173
- Backend: http://127.0.0.1:8010 — documentação /docs, health /health, API /api/v2.
- PostgreSQL de pesquisa:127.0.0.1:55432; cryptotrade-research-postgres-1 saudável; base cryptotrade_research, volume dedicado. Redis não necessário.
- Autenticação: consultar **somente localmente** secrets/research-local/ACESSO_LOCAL.txt. Senha aleatória, Argon2id no banco, JWT de 15 min com sessão revogável. Não copiar credenciais para chat, Git ou logs. Conta somente de pesquisa; sem permissão financeira. Origem restrita, proxyheaders desabilitados, sessão Bearer não aparece em URL.
- Aplicação mantida funcionando ao finalizar; Chrome local aberto. Ferramenta de navegador integrada falhou por sandbox; homologação foi feita no Chrome instalado viaPlaywright, sem simulação de navegador.

## Entregue e executado

1. Preservação/inventário somente leitura do estado anterior; MariaDB originaloffline de aproximadamente2.44 GB/65 arquivos preservado. RAG8000 e CyberAudit5433/8080 não foram reconfigurados. Ao iniciar Docker Desktop, containers existentes reiniciaram conforme suas políticas próprias; nenhum foi parado ou removido por comandos desta fase.
2. PostgreSQL 17.12 isolado, SCRAM/UTF8/UTC, roles mínimas e schema versionado. Aplicação sem superuser/createdb/createrole/DDL ou alteração de usuários/configurações; auditoria append-only.192 MiB/0.75 CPU, pool2, timeout10s. Segredos ignorados no Git e ACL local restrita antes do provisionamento.
3. Migração de fixtures idempotente, NUMERIC38,18, IDs/FK/sequences, timestampsUTC e hashes. Corrupção, duplicatas e divergência bloqueadas. Backup consistente PostgreSQL de pesquisa restaurado e validado em base temporária própria:18 tabelas. NÃO houve migração ou backup lógico certificado do MariaDB original; integridade financeira original NÃO VERIFICADA. Semcutover.
4. Descoberta pública inicial de 3768 instrumentos.32pares diários, incluindo20 criptoativos iniciais, ouro/FX;40 datasets totais (12preservados+28novos). Checkpoints/páginas/checksums/ZSTD;32 hashes lógicos conferidos. Download do lote diário encerrado, nenhum job pesado indefinido. Deslistados e timeframes adicionais ainda pendentes.
5. API independente sem imports/credenciais/clientes operacionais. Bloqueio403 deLIVE/paper/orders, sem mocks. Login comArgon2id/rate limiting HMAC por conta/origem, JWT fixoHS256 e claims/sessão/role/versão validados, logoutrevoga. Um executor offline, fila 3, orçamento 20 jobs/usuário/dia, cancelamento cooperativo; duplicateAPI rejeitada antes de alterar jobs.
6. Frontend com design system escuro, navegação por grupos, responsividade, métricas com fonte, mercados/filtros/favoritos, gráficos OHLC/indicadores, portfólio manual separado de simulações/histórico, laboratório/experimentos/exportCSV/JSON, regimes/ranking descritivos, correlações, macro, arbitragem passiva, infraestrutura/auditoria/qualidade. Sem compra/venda ou mocks apresentados como reais.
7. Componentes causais testados: grafo multimoeda Decimal/Fraction sem paridadeUSD/USDT presumida, ledger idempotente de eventos, mínimos de ações, regimes por prefixo, motor cripto multiativo Decimal com um caixa compartilhado, ordens no próximoopen, filtros/rounddown/custos/DUST/rejeições e reconciliação dePnL.
8. Auditoria das15 variantes anteriores, quatro novas variantes congeladas de rotação/momentum90 e176 cenários de capital/custos+88benchmarksBTC/BNB. Preservados registros anteriores; novo registro encadeado porhash e reprovação/evidência acessíveis no frontend. QuantidadeBNB0.03970344 marcada como cenário independente, sem presumir ownership/custo de aquisição.

## Resultado econômico

Zero estratégias aprovadas. Quinze variantes anteriores permanecemECONOMIC_NO_GO. Quatro variantes novas permanecemINSUFFICIENT_DATA para validação científica e falham gates econômicos de referência. No cenário17.82128608 USDT/custos-base, DD entre 73.9% e88.0%, Sharpe entre 0.26 e0.75. Retornos positivos isolados de algumas variantes NÃO compensam esses riscos nem comprovam vantagem. Não foram ajustados critérios após ver resultados.

Filtros atuais não são reconstrução point-in-time; universo selecionado não elimina sobrevivência; todos os períodos sãoDEVELOPMENT. PF por vendas realizadas não é contagem de operações independentes. Resultados usam posições finais marcadas, sem inventar liquidação. Complemento descritivo reproduziu exatamente quatro capitais finais, corrigiu fronteiras anuais em arquivo separado e calculou bootstrap pareado1000 draws/seed 7 após resultados; não é validação confirmatória ou holdout inédito.

A referência17.82128608 USDT não é saldo disponível confirmado e não comporta a configuração operacional de risco anterior.256–537 USDT eram limites condicionais aos pesos/stop/risco/fixtures, não piso universal daexchange ou garantia econômica. Capital maior não produz vantagem estatística. Ver [CAPITAL_FEASIBILITY.md](CAPITAL_FEASIBILITY.md).

## Testes e homologação

-33 testes novos: migração exata/idempotente, corrupção, auth/JWT/rate/claims/role/revogação, origem/rotas financeiras, permissõesPG, cálculosFX/ledger/custos/PIT, cancelamento, concorrência terminal, prefixos causais, conservação de capital e gates econômicos. Todos aprovados em tmp, rede externa/subprocessos/artefatos financeiros bloqueados. BLOCKED_UNEXPECTED_EVENTS=[] no último lote.
-86 regressões de simulação/protocolo/risco aprovadas em cópia temporária. PROTECTED_UNCHANGED=True; subprocesso legado esperado bloqueado.
-138 regressões de segurança/API anteriores aprovadas em cópia temporária, sem rede. Primeira tentativa não coletou por Argon2 ausente no Python global; dependênciasArgon2 foram copiadas da venv de pesquisa para diretório temporário e o lote completo passou. Nenhuma dependência global ou financeira foi alterada.
-257execuções de testes aprovadas nos três lotes finais. Avisos de depreciaçãoFastAPI/Starlette/Pandas e uma chave sintética usada num teste de algoritmo inválido; nenhuma falha pendente nesses lotes. Não é declaração de cobertura integral de toda a Fase 2.
-TypeScript e build Vite aprovados. Aviso residual de bundle≈860kB (≈255kBgzip), a otimizar antes de distribuição; sem deploy.
-Chrome real:140 combinações tela/resolução, em1366×768,1920×1080,2560×1440,768×1024,390×844; nenhum pageerror, HTTP≥400 ou overflow horizontal da página no lote. Login/busca/favoritos/backtest/exportCSV/sidebar passaram. Cancelamento HTTP separado passou, zero equitypoints persistidos. Capturas revisadas de dashboard mobile/experimentos e demais telas disponíveis na pasta screenshots. Essa automação não substitui teste assistivo/manual de todos os fluxos futuros.
-Startup idempotente executado; scriptsPowerShell de provision/start/stop tiveram sintaxe validada. Stop não foi executado. Probesruntime verificam origem403, mock404, auth401, financial403, logoutrevogado e duplicateAPI sem alterar jobs.

## Evidências

- [Matriz de avanço9–31 e pendências](CONTINUACAO.md)
- [Auditoria econômica](STRATEGY_COMPARISON.md), [resultados](rotation_results.json), [validação descritiva](rotation_validation.json), [registro](EXPERIMENT_REGISTRY.md)
- [Qualidade](DATA_QUALITY_REPORT.md), [elegibilidadeBrasil](MATRIZ_ELEGIBILIDADE_BRASIL.md), [protocolo](RESEARCH_PROTOCOL.md)
- [Banco: avaliação](DATABASE_ASSESSMENT.md), [migração](POSTGRES_MIGRATION.md), [validação](DATABASE_VALIDATION.md), [rollback](DATABASE_ROLLBACK.md)
- [Runtime](runtime_validation.json), [homologação visual](visual_validation.json), [cancelamento](cancellation_validation.json), [backup](research_backup_validation.json), [benchmark](database_benchmark.json)
- Capturas: [dashboard1366](screenshots/dashboard-1366x768.png), [mobile390](screenshots/dashboard-390x844.png), [ativoBNB](screenshots/ativo-bnb-1366x768.png), [laboratório](screenshots/laboratorio-resultado-1366.png), [experimentos](screenshots/experimentos-1366x768.png)

Benchmark mediu apenas 20 mil linhas sintéticas equivalentes e uma agregação mensal quente: PG≈15.4 ms, DuckDB≈7.3 ms, resultados/hash iguais. Não compara MariaDBoffline, não mede todas as cargas/CPUservidor/cachefrio nem comprova superioridade geral. Redis/Timescale não instalados sem necessidade demonstrada.

## Limitações e próximos gates

A matriz de continuação lista cada etapa parcial. Principais pendências: export consistente original; estoque ajustado de ações/ETFs/calendários/eventos; filtros históricos e universo comdeslistados; PTAX/vintages macro/ALFRED/IBGE; quotaDataLake/resoluções ampliadas; motor unificado e atribuição cambial; impacto/L2/latência/parciais; estudosFX/ouro/ações com protocolo próprio; validação científica completa do seletor e robustez adicional. Apenas 1observação macro disponível na coleta de 14 séries;13indisponíveis; datas de publicação/revisão desconhecidas bloqueiam uso macro embacktests. API da conta/BinanceEarnAPR/eligibilidade individual continuamUNKNOWN; nenhuma consulta autenticada realizada.

Configuração nova reproduzível e procedimentos de iniciar/parar/rollback estão emCONTINUACAO.md eDATABASE_ROLLBACK.md. Não reprovisionar segredos existentes. Não alterar ledger operacional ou utilizar cópiafixture para finanças. Não iniciar etapasfinanceiras por interpretação deGOtécnico.

## Commits e estado preservado

Commits locais incrementais:1700f29a(infra/migraçãofixture),cbbccb1f(API/componentes),77dfca52(frontend),826139b9(estudo/gates), b1b7ca84(testes/navegação), mais commit final de documentação e documentação/evidências registrados emgitlog. Sempush/deploy. O estado final doGit é verificado após commit de documentação. Cinco hashes originais permaneceram iguais ao baseline, inclusive.env/posições/diagnósticos/log/auditoria; não houve workerfinanceiro iniciado/interrompido, ordem, conversão ou alteração de estado financeiro.

Provisionamento adicional validado em diretório temporário sintético: geração aleatória, ACL antes dos segredos e recusa de sobrescrita; nenhuma credencial atual foi alterada. Evidência: [provisioning_validation.json](provisioning_validation.json).

Proveniência conferida: cadeia completa de eventos e os três hashes físicos de protocolo/motor/runner correspondem aos bytes pré-registrados. Hashes de fontes incluem BOM/quebras de linha; versões de dependências estão em [environment_versions.json](environment_versions.json). Ver [provenance_validation.json](provenance_validation.json). Variantes de rotação admitem até1/2/3/5posições, podendo ter menos ou caixa conforme elegibilidade/sinal.
