# ROADMAP FASE 2 — Plataforma quantitativa multiativos

Atualizado em 13/12/2026. Escopos original (Etapas 9–31) e complementar (19 partes) integrados. Nenhuma implementação das Etapas 1–8 é descartada. HEAD inicial 7a669043; NO-GO econômico anterior preservado.

## Autorização e bloqueios permanentes

Somente pesquisa e simulação independente, serviços locais em loopback, PostgreSQL isolado e coleta pública. PROIBIDOS: LIVE, paper operacional, ordens reais, endpoints autenticados Binance, credenciais financeiras, conversão de BNB, movimentações financeiras, alterações no ledger original, apagar MariaDB/volumes/backups, docker system prune, push, deploy externo, alavancagem ou enfraquecimento da segurança. Classificação econômica nunca autoriza execução financeira.

Snapshot manual de 13/12/2026: 17.82128608 USDT equivalentes; BNB total/disponível 0.03970344; USDT livre não identificado; Soft Staking informado na interface. Não é consulta atual da Binance. Ownership, preço médio e PnL desconhecidos; não inferir. Usar somente como referência de simulação; não fabricar curva histórica.

## Etapas e critérios

| Etapa | Escopo integrado | Critério de aprovação | Estado inicial |
|---|---|---|---|
| 9 | Reauditar 5 famílias/15 variantes: bruto/líquido, custos, risco, frequência, benchmark e reprovações; revisar capital 256–537 | Evidências preservadas e capital técnico/operacional/estratégico/eficiente separados | EM EXECUÇÃO |
| 10 | Descoberta dinâmica pública: símbolos, classes, base/quote, filtros, liquidez, status, história/listagem/deslistagem | Catálogo com fonte/data; desconhecidos explícitos, sem lista fixa como limite | PLANEJADA |
| 11 | Elegibilidade Brasil: global, regional, API, dados, conta, pesquisa e execução | Fontes oficiais atuais; permissões privadas desconhecidas; execução bloqueada | PLANEJADA |
| 12 | Lake 2018–último completo, desde listagem, universo inicial 20 ativos, delistados quando disponíveis; 8 timeframes | Parquet ZSTD, checkpoints, checksums, dedup, UTC micro/milissegundos, gaps preservados; priorizar 1d/1h | PARCIAL: 12 datasets anteriores preservados |
| 13 | FX/stablecoins: BRL/EUR/USDT/USDC/USD, grafo direto/indireto, PTAX, prêmio/depeg e atribuição cambial | Somente conversão causal com dados válidos, custos por rota e fonte | PLANEJADA |
| 14 | Ouro/commodities: PAXG/XAUT/GLD/SLV/USO/GDX/XLE e descobertos; tracking/custódia | Instrumentos distintos, disponibilidade validada, custos e dados adequados | PLANEJADA |
| 15 | Ações/ETFs: universo solicitado SPY, QQQ, GLD, SLV, TLT, SGOV, XLE, XLK, SMH, EWZ, IWM, DIA, VOO, VTI, XLF, XLV, USO; AAPL, MSFT, NVDA, GOOGL, AMZN, META, AMD, TSLA, AVGO, JPM, BRK.B, KO, WMT, XOM | Disponibilidade individual, calendários, dividendos/splits, fracionamento e taxas mínimas; não confundir tokens e ações | PLANEJADA |
| 16 | BCB/SGS/PTAX/IBGE/FRED/ALFRED/Fed/ECB; juros, inflação, câmbio, índices, commodities e dominância | Referência/publicação/revisão/available_at; desconhecidos não elegíveis a backtest PIT | PLANEJADA |
| 17 | Qualidade central: gaps, OHLC, incompletos, volume, símbolos, calendário, eventos e staleness | Dados inadequados bloqueiam aprovação econômica, sem fabricar preenchimentos | PARCIAL anterior |
| 18 | Motor multiativo/moeda: calendários, ledgers, fractional, rebalance, reservas, DUST, ownership, dividendos e atribuição | Conservação de capital; causalidade e nenhuma dupla utilização/contabilização | PARCIAL anterior, extensão pendente |
| 19 | Custos por mercado: maker/taker/spread/slippage/latência/impacto/parciais/rejeições/filtros/FX/mínimos | Cenários 1x/1.5x/2x/3x e estresses; taxas promocionais não assumidas | PARCIAL anterior |
| 20 | Regimes causais interpretáveis: direção, volatilidade, liquidez, breadth/macro e indefinido | Testes por prefixo e sem quantis futuros; ML somente justificado | PLANEJADA |
| 21 | Hipóteses FX: tendência, momentum, reversão, breakout, PTAX, fim de semana, carry/eventos e rotação | Pré-registro, liquidez/custos e dados adequados; não otimizar ilimitadamente | PLANEJADA |
| 22 | Ouro: momentum, Donchian, ATR, reversão, rotação, aversão, prata, divergência e proteção | Pré-registro e validação líquida contra benchmark | PLANEJADA |
| 23 | Ações/ETFs: B&H, 3/6/12m, dual momentum, setores, SPY/QQQ/GLD/caixa, SMA200, defensivo/vol alvo | Eventos/calendários/taxas mínimas incluídos | PLANEJADA |
| 24 | Prioridade científica: rotação multiativos semanal/mensal, absoluta/relativa, ranking risco/vol/custos/regime; 1/2/3/5 posições | Caixa permitido; carteira compartilhada; hipóteses congeladas e validação do seletor | PLANEJADA |
| 25 | Arbitragem passiva com ciclos descobertos BRL/EUR/USDC/BTC/ETH/BNB | Bid/ask sincronizados, profundidade/custos/filtros/latência; só teórica se faltar evidência; zero ordens | PLANEJADA |
| 26 | Earn passivo: APR/APY/base/promoção/limite/liquidez/resgate/validade/risco/elegibilidade | Fontes públicas; sem aplicações/resgates; taxa desconhecida permanece desconhecida | PLANEJADA |
| 27 | Seletor central: elegibilidade→qualidade→regime→estratégia→custos→risco→capital→correlação→benchmark→ranking/caixa | Rastreabilidade por oportunidade, incerteza e motivos; não inventar aprovadas | PLANEJADA |
| 28 | Protocolo prévio: orçamento, seed, código/dataset hashes, períodos vistos, WF/rolling/expanding/OOS/purge/embargo/bootstrap/MC/DSR/PBO/múltiplas tentativas | Sem reutilizar história vista como holdout inédito; registrar rejeitadas e aprovadas | BASE anterior preservada |
| 29 | Capitais 17.82128608/20/30/50/100/250/500/1000/2500/5000/10000 e cenário 0.03970344 BNB | Cenários independentes com bruto/líquido/CAGR/DD/custos/DUST/rejeições/ociosidade; viabilidade econômica separada | PLANEJADA |
| 30 | Frontend antecipado: design system, sidebar por grupos, dashboard/mercados/portfólio/oportunidades/lab/comparador/arbitragem/Earn/macro/infra e demais seções | Autenticação, tabelas/filtros/jobs reais, português BR, responsive e homologação visual real | PRIORIDADE EM EXECUÇÃO |
| 31 | Classificação econômica final | Critérios congelados: PF líquido≥1.30, Sharpe≥1, DD≤20%, expectativa/OOS positivos, custos2x, robustez/evidência/benchmark | NÃO AVALIADA nesta fase |

Classificações: ECONOMIC_GO_RESEARCH_ONLY, PROMISING_UNVALIDATED, INSUFFICIENT_DATA, INSUFFICIENT_CAPITAL, OPERATIONALLY_INFEASIBLE, REGION_RESTRICTED, ECONOMIC_NO_GO. Critérios específicos por família definidos antes dos resultados. Nenhuma obrigação de encontrar lucro.

## Complementos obrigatórios

- Inventário MariaDB (schema/versão/ORM/drivers/FK/índices/constraints/views/triggers/procedures/SQL/volume/dependências/backups), relatório ANTES de migrar; backup consistente quando acesso adequado existir. Sem acesso: fixtures, sem alegar migração real.
- PostgreSQL isolado com volume, rede interna, health, UTC/UTF8, pool, privilégios mínimos e segredos fora do Git; preservação IDs/FK/sequences, conversão de tipos, comparação/hash/totais exatos; divergência financeira bloqueia confiança. Rollback sem apagar original.
- Parquet/DuckDB/Polars; Redis somente necessário; TimescaleDB só após benchmark favorável; medir engines com dados equivalentes, sem presumir vencedor.
- UX compacta nas resoluções 1366×768,1920×1080,2560×1440,768×1024,390×844; charts, estados vazio/erro/loading, preferências e teclado; não apresentar mocks como reais nem botões financeiros.
- Inicializar e manter frontend, backend e PG local; não encerrar outros projetos; conferir portas/memória/disco e ausência de workers financeiros; não deixar pesquisas pesadas indefinidamente.
- Testes backend/frontend/integrados/API/auth/permissões/migração/isolamento/regressão/TS/build; navegador real, screenshots e correções, build não substitui homologação visual.

## Ordem e checkpoints

Preservação → auditoria econômica → infraestrutura/fixtures migração → frontend e startup local antecipados → ampliação incremental do lake → motores → pesquisas pré-registradas → integração → homologação. Bloqueios documentados não impedem atividades independentes. Commits locais por funcionalidade, sem push/deploy.

Documentos esperados em docs/phase2: DATABASE_ASSESSMENT, POSTGRES_MIGRATION, DATABASE_VALIDATION, DATABASE_ROLLBACK, RESEARCH_PROTOCOL, MATRIZ_ELEGIBILIDADE_BRASIL, DATA_QUALITY_REPORT, EXPERIMENT_REGISTRY, STRATEGY_COMPARISON, CAPITAL_FEASIBILITY, RELATORIO_EXECUTIVO_FASE_2 e CONTINUACAO.

## Entrega verificada

Informar URLs frontend/API/docs, autenticação segura, containers/health/PG/migração/integridade/isolamento, telas e funções testadas, screenshots, testes visuais/automatizados, recursos, ativos/datasets/estratégias avaliadas/aprovadas/reprovadas, viabilidade do snapshot, pendências, commits e Git; comandos para iniciar/parar somente este projeto. Confirmar serviços rodando apenas após verificar. MariaDB preservado ≠ integridade financeira comprovada. Manter LIVE/paper bloqueados.

## Checkpoint — infraestrutura e dados disponíveis

- PostgreSQL 17.12 isolado funcionando em 127.0.0.1:55432; app role mínimo, UTC/UTF8, volume dedicado. MariaDB original preservado e não iniciado.
- Migração de fixtures executada duas vezes, validada com hashes, IDs, FK, NUMERIC e sequences; migração real do original NÃO executada e financially_trusted=false.
- Backup consistente do PostgreSQL de pesquisa restaurado e validado em banco descartável próprio: 17 tabelas; nenhum banco original removido. Evidência research_backup_validation.json.
- Catálogo público: 3.768 instrumentos na coleta inicial; não é permissão da conta. Lake: 12 datasets preservados + 28 novos diários = 40 datasets, 32 instrumentos diários. Todos os checksums lógicos diários conferidos. USDCUSDT possui gaps e está bloqueado para jobs automáticos.
- API/Frontend locais iniciados em 8010/5173. Login e sete endpoints principais verificados. Primeira homologação capturou 60 combinações tela/resolução e encontrou contrato de hash incorreto no job; corrigido e execução offline real passou. Homologação final ainda pendente nesta anotação.
- 27 novos testes da Fase 2 aprovados; 48 regressões do simulador/protocolo aprovadas em cópia isolada; artefatos operacionais originais inalterados.
- Benchmark equivalente sintético PG/DuckDB validado após corrigir fuso UTC; não compara MariaDB offline e não prova superioridade geral.
- LIVE e paper operacional bloqueados; nenhum endpoint autenticado Binance, credencial financeira, ordem, conversão de BNB, push ou deploy externo.

## Checkpoint atualizado — laboratório acessível, Fase 2 parcial

A matriz atual por etapa está em [docs/phase2/CONTINUACAO.md](docs/phase2/CONTINUACAO.md), com entrega/evidência/pendência separadas. Relatório: [RELATORIO_EXECUTIVO_FASE_2.md](docs/phase2/RELATORIO_EXECUTIVO_FASE_2.md). Este checkpoint atualiza os números anteriores:33novos testes+86 regressões+138segurança aprovados;140 combinações visuais passaram;18 tabelas no restore de pesquisa;176 cenários+88 benchmarks concluídos;4reproduções exatas com bootstrap posterior descritivo. Nenhuma candidata aprovada. GO técnico restrito ao laboratório, NO-GO econômico/financeiro; a Fase 2 completa NÃO está homologada.

URLs locais: http://127.0.0.1:5173 e http://127.0.0.1:8010. Credenciais em arquivo privado local, não neste documento. MariaDB original preservado/offline; migração real e integridade financeira original não verificadas. API/Frontend/PG mantidos ligados; LIVE/paper financeiro bloqueados. Todas as demais etapas continuam no roadmap, sem apagar implementações ou registros anteriores.


Prioridade atual: evidência econômica em contas pequenas. Ciclo pré-registrado de 48 cenários BTC/ETH concluído; nenhum aprovado para paper ou LIVE. Ver [oportunidades econômicas](docs/research/ECONOMIC_OPPORTUNITIES.md). Custos da conta e filtros históricos permanecem desconhecidos.
