# CryptoTrade — Relatório Executivo Final do Programa de Recuperação

Data: 13/12/2026. Escopo local e isolado. Sem push, deploy, ordens, endpoints privados, credenciais produtivas, migrations produtivas ou alteração de posições.

## Decisão executiva

| Dimensão | Decisão | Justificativa |
|---|---|---|
| GO técnico | **GO parcial em simulação** | Segurança, execução durável, risco exato, simulação, dados/protocolo e testes isolados implementados. Não valida semântica real da exchange/MySQL/InnoDB.
| GO econômico | **NO-GO** | 5 famílias/15 variantes, 0 aprovadas; CI inferior vs buy-and-hold não positiva, DSR/robustez/DD/capital/custos falham.
| GO prospectivo | **NO-GO** | Etapa 7 bloqueada por ausência de estratégia aprovada; nenhuma observação prospectiva.
| Elegibilidade LIVE | **NÃO** | Estratégia e segurança não provisionadas, capital insuficiente, sem reconciliação real nem validação prospectiva.

A plataforma está mais segura e auditável, porém **não há evidência suficiente para lucro líquido consistente**. Não foi feita promessa de lucratividade.

## Segurança

Etapa 1, commit `cc0192df`:
- credenciais obrigatórias, Argon2id, JWT com claims, revogação/rotação, rate limiting;
- WebSockets autenticados por tickets, origem/CORS/host restritivos, bind local, mocks segregados;
- papéis monitoramento/controle, confirmação e inicialização LIVE desabilitadas por padrão;
- 138 testes Python, 6 contratos frontend, TypeScript/build aprovados.

Riscos residuais: ACL/provisionamento/TLS/chaves dependem de implantação futura; XSS continua fora da API; administrador local está fora do modelo; sem deploy.

## Execução financeira

Etapa 2, `ca6a3cb6`:
- intenção + reserva transacionais **antes** do envio;
- máquina de estados (CREATED→...→terminal), claim irreversível, client order id persistido;
- timeout/rede → UNKNOWN, nunca cancelamento/reenvio;
- reconciliação por client id/trades, dedupe de fills/taxas, aplicação de posição uma única vez;
- DUST preservado; inventário órfão/material bloqueia entrada.

Evidência: 38 testes de ledger +29 de reconciler +9 integração (76), 133 regressões; crash/timeout/fill parcial/rejeição/duplicação/concorrência simulados; 0 reenvio indevido.

Riscos: ledger SQLite host único; MySQL/InnoDB e visibilidade/idempotência real da Binance não validadas; backup e retenção pendentes. Todas as garantias são de simulação, explicitamente.

## Risco, capital e inventário

Etapa 3, `0c00289b`:
- LOT/MARKET_LOT/NOTIONAL/PREÇO representados em Decimal e datados;
- arredondamento só para baixo; ordem revalidada; risco final recalculado;
- piso `SMALL_ACCOUNT_MODE` não pode aumentar risco; rejeição se incompatível;
- exposição, perda diária, drawdown, stale data, conectividade e circuit breaker disponíveis como opt-in;
- stop nativo modelado: market pode sofrer gap; stop-limit pode ficar sem fill.

Capital: mínimo técnico ≈256–271 USDT com os defaults de 2% stake/2% stop; 507–537 USDT para a forma LIVE stop ~99%; saldo histórico ~29,5 USDT é inviável. DUST, ownership e PnL residual continuam preservados. Não houve aumento de exposição para atingir mínimos.

## Simulação e contabilidade

Etapa 4, `01dd2101`:
- entrada no próximo open/latência ≥1, spread/slippage, taxa taker, rejeição, volume/participação, filtros, gaps, stop conservador;
- Decimal: caixa, inventário, taxas, custo base, PnL realizado/não realizado, invariantes;
- causalidade: prefixo, futuro perturbado, resample/join apenas depois do close;
- métricas obrigatórias, bootstrap, replay por `OrderExecutor`/ledger.

O motor legado `BacktestingEngine` e o paper trader foram **não alterados** e continuam idealizados/otimistas: execução no close da barra, sem spread/slippage/filtros. Resultados antigos positivos foram reclassificados, não promovidos.

## Dados e protocolo científico

Etapa 5, `a7aac44f`:
- BTC, ETH, BNB, SOL Spot, 1d/4h/1h de 2017–2020 até 12/12/2026, arquivos públicos com checksum;
- 1d sem gaps/OHLC inválido e concilia com 4h;
- gaps/off-grid 1h preservados, não preenchidos; 1h bloqueado para pesquisa automática;
- catálogo com hashes/proveniência/limitações;
- registry prévio, critérios congelados, cadeia de hashes, orçamento;
- todo histórico até 13/12/2026 classificado DEVELOPMENT; antigo “holdout” de 01/06/2026 não independente;
- walk-forward/purge/embargo/benchmarks implementados.

## Pesquisa quantitativa

Etapa 6, `ddfb3410`:
- 5 famílias/15 variantes; 0 aprovadas;
- 1d: SMA100/200/300, momentum 90/120/180, vol-alvo 20/30/40%; carteira relativa 90/180 top1, 120 top2;
- BNB 4h: Sma200RegimeGated full gate, ADX entrada, histerese;
- base e stress, walk-forward, CI, DSR, concentração, DD, capital, buy-and-hold.

Resumo (melhor de cada família; nenhum aprovou):

| Família | Variante mais promissora | Líquido* | PF | Expect. | DD | CI inferior excedente | DSR | Reprovação dominante |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Tendência | SMA200 | 122,7% | 0,14 | -36,77 USDT | 55,2% | -0,001815 | 0,046 | expectativa/robustez/DD/capital |
| Momentum | 120d | 120,5% | 0,31 | -26,64 | 50,3% | -0,001787 | 0,129 | expectativa/CI/DD/capital |
| Vol-alvo | 40% | 84,3% | 0,19 | -27,75 | 36,5% | -0,003123 | 0,072 | expectativa/DSR/concentração |
| Relativo | 90/top1 | 169,9% | 2,45 | 41,04 | 41,1% | -0,001413 | 0,386 | CI/DD/concentração/capital |
| Regime BNB | ADX histerese | 4.501,0%** | 1,59 | 12,68 | 38,5% | -0,000190 | 0,986 | CI cruza zero/DD/capital/folds |

\* Média de capital igual entre ativos quando aplicável; líquido com custo hipotético de liquidação final. ** Composição de segmentos temporais BNB, não somatório de ativos; retorno alto é incompatível com o capital atual e não passou os gates.

Todos os IC inferiores de excedente à buy-and-hold eram negativos. `PF>1` não aprovou nenhuma. Stress piorou as famílias de baixa robustez; 0/15 aprovadas.

Limitações: bootstrap em blocos pode ser otimista; DSR não corrige toda mineração histórica anterior; dados são DEVELOPMENT, sem holdout independente; filtros históricos e impacto real não completos; sem microestrutura/1h; sem sobrevivência de universo amplo.

## Situação operacional

- Etapas 1–6: concluídas (6 é NO-GO científico/econômico).
- Etapa 7: bloqueada, nenhum processo paper/candidato congelado.
- Etapa 8: inelegível; nenhuma alteração em `--enable-real-orders`/migrations/deploy.
- Dashboard: não alterado para não misturar simulação e LIVE.
- Complementar: `.gitignore`, separação pesquisa/runtime e monólitos auditados; refatoração ampla não executada.
- Testes reprovados gerais: falhas pré-existentes, reproduzidas no clone `cc0192df`, registradas no roadmap; nenhuma regressão nova nos conjuntos afetados.
- Artefatos protegidos: hashes iguais antes/depois em todas as etapas.

## Commits locais

`cc0192df`, `ca6a3cb6`, `0c00289b`, `01dd2101`, `a7aac44f`, `ddfb3410`, seguido pelo commit exclusivo de documentação final. Sem push/deploy.

## Riscos e pendências produtivas

- provisionamento de segurança/ACL/TLS;
- ledger SQLite/backups/MySQL/InnoDB;
- semântica real de client id/idempotência/fills;
- filtros históricos, fees e impacto de mercado;
- dados 1h anômalos;
- nenhuma estratégia aprovada e nenhum prospectivo;
- capital ≈29,5 USDT abaixo do mínimo técnico.

## Decisão final objetiva

- A Etapa 6 falha em expectativa/CI/robustez/custos/capital.
- A Sma200RegimeGated BNB/4h não é aprovada, apesar de retorno histórico alto.
- Não há `READY_FOR_LIVE_APPROVAL`; Etapas 7 e 8 permanecem bloqueadas.
- A continuação requer uma nova hipótese econômica, critérios pré-registrados e dados futuros não examinados; não mais otimização no mesmo histórico.

Relatórios detalhados: `docs/recovery/ETAPA_02...08`, `QUALIDADE_E_MANUTENIBILIDADE.md`, `CONTINUACAO.md` e evidências JSON.
