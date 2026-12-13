# Etapa 06 — Pesquisa Quantitativa e Busca de Vantagem Econômica

Data: 13/12/2026. **NO-GO econômico.** Pesquisa local em histórico público, sem ordem real, credencial, endpoint privado ou financiamento. 15 variantes no total, todas pré-registradas antes da primeira avaliação.

## 1. Resumo executivo

Nenhuma das cinco famílias investigadas passou em todos os critérios congelados. O registro contém 5 hipóteses/15 variantes: 0 aprovadas, 5 rejeitadas. O resultado dominante é seleção/regime: várias regras exibem retorno líquido acumulado positivo em alguns períodos (inclusive a revisão ADX-histerese no BNB), porém falharam em uma combinação de:

- limite inferior da CI pareada vs buy-and-hold **não positivo** (todas as 15);
- pouquíssimos folds positivos ou DSR baixo;
- expectativa por trade negativa para quase todas as famílias de tendência/momentum;
- drawdown acima do máximo 35%;
- concentração;
- capital mínimo técnico (256–537 USDT) maior que o saldo disponível de ~29,5 USDT;
- dependência de PnL não realizado/mark-to-market no final dos folds, agora liquidado com custo adicional no cálculo final.

Logo: **não há vantagem econômica demonstrada suficiente**. A Etapa 7 (validação prospectiva) NÃO é iniciada. O programa para em NO-GO científico/econômico e segue apenas para documentação/preparação não-produtiva.

## 2. Objetivo e justificativa econômica das hipóteses

Fontes externas consultadas como justificativa exploratória, **não como evidência para este sistema**:

- Moskowitz, Ooi e Pedersen, *Time Series Momentum* (JFE, 2012): persistência de retornos passados pode refletir risco/ajuste lento, mas o prêmio não prova transferibilidade para Spot cripto, custos ou capital pequeno.
- Asness, Moskowitz e Pedersen, *Value and Momentum Everywhere* (JoF, 2013; página AQR consultada): momentum aparece em muitos mercados, com forte estrutura de risco comum; resultados adversos em crises/fundos líquidos não são anômalos. https://www.aqr.com/Insights/Research/Journal-Article/Value-and-Momentum-Everywhere
- Meb Faber, *A Quantitative Approach to Tactical Asset Allocation* (2007): SMA e tendência de longo prazo justificam uma hipótese de baixa rotatividade, mas não um stop remoto de 99%, taxas/precisão ignoradas ou seleção no mesmo histórico.
- Binance Spot filters: os filtros atuais da Etapa 3 são fonte operacional, **não** prova de filtros históricos. Não foi copiada implementação proprietária.

Hipóteses pré-registradas (`docs/recovery/evidence/stage6_experiments.jsonl`):

A. Tendência baixa rotatividade: SMA100/200/300, diário, 4 ativos.
B. Momentum temporal: 90/120/180 dias, long/cash, 4 ativos.
C. Volatilidade-alvo: SMA200 × 20/30/40% aa de vol, diário, 4 ativos.
D. Momentum relativo: 90/180 dias top-1; 120 dias top-2; caixa se todos ≤0; **caixa compartilhada** e portfolio único.
E. Revisão Sma200RegimeGated, BNB 4h: gate contínuo (configuração atual); ADX apenas na entrada; histerese 25/15. Segmentos quebrados nas lacunas reais (sem cruzar gap).

## 3. Orçamento e controle

- 5 registros, 15 variantes: 3 por família; nenhum ciclo adicional de otimização.
- Todos os parâmetros, universo, período, custos, métricas e critérios têm hash no registry antes da avaliação.
- Registro append-only com cadeia SHA; `verify()` passou.
- TODO o histórico (`2017-08-01`–`2026-12-12`) estava previamente examinado. Os testes são walk-forward temporais de robustez, **não OOS independentes**. O relatório não diz “holdout” para resultados passados.

## 4. Protocolo e modelos

- Capital de avaliação: 1.000 USDT para medir a hipótese; separadamente, capital disponível ≈29,5 USDT reprovado pela Etapa 3.
- Base: taxa 0,10%/lado + spread 2 bps + slippage 3 bps; entrada t+1 open; sem maker implícito.
- Stress: taxa 0,15%/lado + spread 4 bps + slippage 5 bps + 2 barras de atraso; posições abertas no final recebem custo de liquidação adicional.
- Walk-forward diário: até 3 anos train, 1 ano selection (parâmetros já fixos), ~180 dias test, 10 dias purge+10 embargo, reset de capital por fold. 4h regime: janelas equivalentes em barras e gaps quebram o segmento.
- Critérios: CI inferior de retorno diário excedente à buy-and-hold > 0; expectativa >0; ≥60% dos folds positivos; ≥4 folds; DSR≥0,95; stress com expectativa >0; drawdown≤35%; top-3≤50% do lucro; ≥30 trades; capital disponível≥mínimo técnico.

## 5. Resultados — 15 variantes

Retornos: `bruto` inclui PnL não realizado antes dos custos de saída; `líquido` liquida as posições no fim de cada fold com spread/taxa. Tendência/momentum/vol em vários ativos são agregados por média de capital igual (não se multiplicam retornos de ativos independentes). Regime 4h compõe somente segmentos temporais sequenciais. “CI” = retorno diário excedente à buy-and-hold de cada fold.

| Família | Variante | Bruto | Líquido | Custos USDT* | PF | Expect. USDT | DD | Exposição | Ops | CI95 excedente (limites) | DSR | Exp. stress |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|
| Relativo | 90/top1 | 247,9% | 169,9% | 338,2 | 2,45 | 41,04 | 41,1% | 66,8% | 84 | [-0,001413; 0,001431] | 0,386 | 29,43 |
| Relativo | 180/top1 | 207,3% | 149,6% | 212,8 | 0,85 | -3,62 | 45,3% | 79,3% | 65 | [-0,001255; 0,001367] | 0,348 | -5,85 |
| Relativo | 120/top2 | 162,0% | 118,4% | 197,2 | 1,71 | 12,65 | 50,9% | 67,7% | 91 | [-0,001384; 0,000799] | 0,332 | 11,02 |
| Regime 4h | full_gate | 4.183,6% | 2.315,6% | 596,6 | 1,42 | 7,31 | 38,5% | 27,7% | 186 | [-0,000245; 0,000157] | 0,950 | 3,25 |
| Regime 4h | ADX entrada | 3.085,2% | 2.092,1% | 373,0 | 0,30 | -16,48 | 38,5% | 40,8% | 108 | [-0,000209; 0,000134] | 0,904 | -19,52 |
| Regime 4h | ADX histerese | 6.341,0% | 4.501,0% | 358,7 | 1,59 | 12,68 | 38,5% | 29,4% | 102 | [-0,000190; 0,000217] | 0,986 | 8,24 |
| Momentum | 90d | 106,2% | 86,7% | 408,9 | 0,54 | -16,77 | 37,4% | 51,9% | 133 | [-0,001791; 0,001321] | 0,122 | -16,49 |
| Momentum | 120d | 136,6% | 120,5% | 313,2 | 0,31 | -26,64 | 50,3% | 50,1% | 96 | [-0,001787; 0,001469] | 0,129 | -29,23 |
| Momentum | 180d | 52,8% | 43,7% | 309,7 | 0,25 | -40,11 | 56,4% | 54,7% | 99 | [-0,001842; 0,000860] | 0,039 | -36,34 |
| Tendência | SMA100 | 137,5% | 112,1% | 451,4 | 0,98 | -0,58 | 41,8% | 50,6% | 149 | [-0,002125; 0,001331] | 0,202 | -3,26 |
| Tendência | SMA200 | 136,0% | 122,7% | 259,3 | 0,14 | -36,77 | 55,2% | 50,4% | 82 | [-0,001815; 0,001562] | 0,046 | -40,60 |
| Tendência | SMA300 | 70,2% | 60,2% | 246,2 | 0,04 | -53,98 | 51,0% | 55,1% | 75 | [-0.001973; 0,001021] | 0,063 | -55,61 |
| Vol-alvo | 20% | 44,4% | 39,0% | 162,5 | 0,25 | -15,02 | 20,6% | 19,7% | 82 | [-0,003816; 0,001361] | 0,079 | -17,69 |
| Vol-alvo | 30% | 73,1% | 64,1% | 235,8 | 0,24 | -21,35 | 29,0% | 28,8% | 82 | [-0,003433; 0,001380] | 0,090 | -25,68 |
| Vol-alvo | 40% | 95,7% | 84,3% | 267,7 | 0,19 | -27,75 | 36,5% | 36,1% | 82 | [-0,003123; 0,001444] | 0,072 | -32,35 |

\* Custos na família de 4 ativos somam 4 simulações de 1.000 USDT; no relatório `stage6_results.json` cada ativo está separado em `assets`. O percentual de custo fica material, mas os critérios usam expectativa/CI e retornos, não o número absoluto isolado.

## 6. Leituras objetivas

1. **Retorno positivo ≠ edge**: SMA, momentum e vol-target ficaram positivos em alguns bulls/folds, mas a expectativa por trade foi negativa (excepto relativo 90/top1 e top2, que falharam CI, concentração/DD/DSR/capital).
2. **CI não excluiu o buy-and-hold**: todas as 15 limites inferiores foram negativos. Isso reprovou inclusive ADX-histerese, apesar do DSR 0,986.
3. **DD**: 10/15 excederam 35%; vol 20/30 e o gate se mantiveram abaixo em alguns casos, mas não passaram os outros gates.
4. **Custo/stress**: ADX-histerese e relativo top1/top2 preservaram expectativa positiva no stress; tendência/momentum/vol e as outras revisões não. Nenhuma configuração passou *todos* os gates.
5. **Concentração**: tendências e relativos dependem de poucos trades/ganhos; `top3_share` e PF isolado não compensam CI/DSR/DD. `profit factor > 1` não foi usado para aprovação.
6. **Capital**: 256–537 USDT mínimo técnico (Etapa 3) vs ~29,5 USDT disponível. Mesmo uma regra positiva agregada é economicamente inelegível para o saldo atual.
7. **Sma200RegimeGated**: `full_gate` ficou abaixo da histerese no caminho deste histórico, mas a CI incluiu zero, DD 38,5% e capital 507–537 USDT; **não aprovada**. A histerese obteve DSR alto/exp. stress positiva, porém não superou buy-and-hold com CI positiva, capital e fold robustness.

## 7. Comparação com benchmarks e sensibilidade

`stage6_results.json` registra, por variante/ativo: buy-and-hold com custos, exposição, retorno, custos, trade concentration, CI pareada e stress. Nenhum CIs inferior foi >0. Tendência simples também foi executada no `benchmark_suite` da Etapa 5 (coerência do contrato). Não existem métricas reais/LIVE para comparar (ordens reais não consultadas/enviadas).

## 8. Hipóteses rejeitadas / encerradas

- Tendência baixa rotatividade: **REJEITADA** (SMA100/200/300).
- Momentum temporal: **REJEITADA** (90/120/180d).
- Vol-alvo: **REJEITADA** (20/30/40% aa).
- Momentum relativo: **REJEITADA** (3 configurações).
- Sma200RegimeGated e revisões: **REJEITADA** (3 configurações BNB/4h).
- Sem opções futuras pré-registradas restantes nesta passagem. Novas famílias exigem uma nova hipótese econômica, nova versão de dados/período e novo orçamento; não “otimizar mais” a mesma série.

## 9. Estatística e limitações

- DSR usa o desvio esperado de Sharpe entre 15 variantes contadas e distribuição normal aproximada; **não corrige** toda a busca anterior feita no projeto, razão adicional para ser conservador.
- Bootstrap em blocos assume dependência curta; 20 anos de cripto têm mudanças de regime e heavy tails, portanto o CI pode ser otimista.
- O período é todo DEVELOPMENT. Sem holdout independente, o desempenho temporal não é prova prospectiva.
- Filtros atuais foram usados apenas na Etapa 3 para capital mínimo; o backtest não presume filtros históricos. Isso subestima rejeições de ordens antigas, tornando resultados positivos ainda mais otimistas.
- Portfolio de 4 ativos compartilha cash, mas não modela correlação como fator de capital; a exposição agregada é limitada a 100% por construção. Não soma backtests independentes.

## 10. Testes

61 testes aprovados para estratégia/protocolo/carteira/simulação (`test_stage6_quantitative`, `test_portfolio_engine`, `test_research_protocol`, `test_simulation`), 0 falha no conjunto afetado; runner executado três vezes para correções de **métrica (liquidação/agregação)** com as mesmas 15 configurações, sem nova variante. Registry completa uma vez por família (5 concluídos); `verify()` passa. Artefatos protegidos inalterados.

## 11. Riscos residuais

- Não há estratégias de curto prazo (<1h) investigadas: 1h bloqueado pela qualidade da fonte (Etapa 5) e não existe hipótese econômica microestrutural aprovada.
- A série de retorno bruto de regime compõe longos regimes do BNB; alto retorno acumulado é incompatível com o capital atual e pode ser sensível à sobrevivência/anuidades de BNB.
- Sem custo de impacto de mercado, exchange downtime real, taxa de maker efetiva ou taxa da conta.

## 12. Decisão / status

**NO-GO econômico.** Critérios 6.6 não foram atendidos para nenhuma variante. Não iniciar Etapa 7, não congelar estratégia, não preparar paper prospectivo como candidato econômico. A plataforma permanece GO técnico nas Etapas 1–5 e **NO-GO econômico**.

A Etapa 8 permanece inelegível. Nenhum piloto LIVE é proposto. O programa segue somente para documentação final/qualidade e `READY_FOR_LIVE_APPROVAL` **não** será emitido.

## 13. Arquivos / rollback / commit

- `research/stage6_quantitative_research.py`
- `simulation/portfolio_engine.py`
- `research_protocol/statistics.py`
- `tests/test_portfolio_engine.py`, `tests/test_stage6_quantitative.py`
- `docs/recovery/evidence/stage6_experiments.jsonl`
- `docs/recovery/evidence/stage6_results.json`

Rollback: `git revert` do commit da etapa; preservar os arquivos de evidência no histórico para auditoria. Commit local registrado no roadmap.
