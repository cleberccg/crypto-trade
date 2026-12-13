# Oportunidades econômicas — ciclo 13/12/2026

Nenhuma estratégia aprovada para paper trading ou execução financeira. Dados de desenvolvimento já explorados; resultados não são OOS independente. Capital é simulado, sem pressupor saldo livre ou propriedade de BNB. Taxas de 10 bps por lado, spread 2 bps e slippage 3 bps são cenários, não custos da conta verificados. Filtros atuais não reproduzem regras históricas.

## Fontes e hipóteses

- [Estudo de momentum e reversão intradiários](https://www.sciencedirect.com/science/article/pii/S1062940822000833): motivação para testar persistência e reversão; não demonstra vantagem líquida na conta.
- [Momentum após retornos anormais](https://bura.brunel.ac.uk/handle/2438/20686): hipótese de reação após movimentos fortes, sem garantia de repetição.
- [Estudo de reversão em 15 minutos](https://arxiv.org/abs/2608.21888): reversão estatística pode ser menor que os custos. Pré-publicação; não equivale a resultado replicado no projeto.
- [Binance Spot: tabela pública](https://www.binance.com/en/fee/trading): taxa efetiva depende de conta e instrumento; não consultamos dados privados.
- [Relato comunitário sobre custos](https://www.reddit.com/r/algotradingcrypto/comments/1yhox36/12_crypto_trading_experiments_still_no_profitable/): experiência individual, sem validação independente.

## Orçamento pré-registrado

Duas hipóteses fixas: breakout de 20 dias com saída pela média de 10; reversão após queda de 8% em cinco dias acima da SMA200, com saída pela SMA20 ou perda da SMA200. BTC/USDT e ETH/USDT; seis capitais; custos 1× e 2×: 48 cenários, mais benchmarks equivalentes. Próxima abertura e latência de um candle. 2021–12/12/2026 é DEVELOPMENT; o pré-registro fixa este ciclo, não apaga explorações anteriores. [Plano](cycle_20261213_plan.json), [resultados completos](cycle_20261213_results.json).

## Ranking descritivo para 20 USDT, custos-base

| Ativo | Hipótese | Lucro líquido USDT | Buy-and-hold USDT | DD | Sharpe | Operações | Rejeições | Classificação |
|---|---|---:|---:|---:|---:|---:|---:|---|
| ETHUSDT | dip5 | 30.21 | 19.89 | 19.11% | 0.85 | 28 | 0 | INSUFFICIENT_DATA |
| ETHUSDT | breakout20 | 35.46 | 19.89 | 43.64% | 0.71 | 45 | 0 | INSUFFICIENT_DATA |
| BTCUSDT | breakout20 | 13.44 | 12.41 | 43.28% | 0.47 | 53 | 0 | INSUFFICIENT_DATA |
| BTCUSDT | dip5 | 6.84 | 12.41 | 22.74% | 0.44 | 12 | 0 | INSUFFICIENT_DATA |

Ranking apenas descritivo, não seleção validada. ETH dip5 tem DD abaixo de 20% nesse cenário, mas Sharpe abaixo de 1, menos de 30 operações e sem validação independente; não é candidata aprovada para paper. As demais falham DD ou Sharpe.

## Lucro líquido em USDT por capital — custos-base

| Ativo / hipótese | 20 | 35 | 50 | 100 | 250 | 500 |
|---|---:|---:|---:|---:|---:|---:|
| BTCUSDT breakout20 | 13.44 | 23.96 | 33.73 | 67.47 | 169.49 | 339.11 |
| BTCUSDT dip5 | 6.84 | 12.07 | 17.37 | 34.61 | 86.85 | 173.50 |
| ETHUSDT breakout20 | 35.46 | 62.49 | 89.13 | 178.58 | 446.78 | 893.74 |
| ETHUSDT dip5 | 30.21 | 53.00 | 75.81 | 151.88 | 380.11 | 760.50 |

Resultados são marcação ao fim do histórico, com possível posição aberta; não são lucro realizado da conta. Detalhes em JSON: retorno mensal geométrico, taxas, spread/slippage, expectativa, PF, operações, rejeições, exposição e custos 2×. Sem livro histórico, fills parciais, histórico de filtros ou tarifas da conta, não é possível confirmar executabilidade. DUST exige classificação adicional e quantidade residual está registrada; não assumir que toda quantidade residual é vendável.

## Estudos anteriores e próximos testes

Quinze variantes anteriores foram reprovadas; quatro rotações permanecem sem validação e falham os gates de referência; duas variantes PAXG falharam Sharpe/drawdown. Scanner atual é descritivo com dados públicos; não estima probabilidade de execução ou retorno esperado comprovados. Livro de ofertas e arbitragem exigem snapshots sincronizados e profundidade; candles não comprovam execução. Grid e scalping exigem fills maker/taker e custos medidos; ML exige base suficiente e baseline. Próximo ciclo deve pré-registrar teste horário em datasets sem anomalias, com orçamento finito e custos/latência estressados, seguido de forward test offline futuro; nenhum período já examinado pode ser rotulado holdout inédito.
