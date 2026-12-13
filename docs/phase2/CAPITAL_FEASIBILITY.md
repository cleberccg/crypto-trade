# Viabilidade de capital — Fase 2

Snapshot17.82128608 USDT e0.03970344BNB é referência manual, não saldo livre, ownership ou capital autorizado do robô. Todos os cenários começam hipoteticamente em2018 e são independentes do patrimônio pessoal. Nenhum ativo foi convertido.

## Quatro conceitos diferentes

- **Técnico:** satisfazer filtros/precisão de uma ordem. Depende de ativo, preço, LOT_SIZE/NOTIONAL e data. Filtros atuais usados apenas como cenário, não reconstrução histórica.
- **Operacional:** técnico mais saldo disponível, custos, reservas, DUST, margem para arredondamento e rejeições; não há USDT livre identificado no snapshot.
- **Estratégico:** satisfazer pesos e limites definidos para aquela estratégia sem aumentar o tamanho só para cumprir o mínimo.
- **Economicamente eficiente:** vantagem líquida robusta após custos e incerteza. Não foi estabelecido para nenhuma estratégia. Capital maior não cria vantagem estatística.

## Revisão dos256–537 USDT

O intervalo anterior é condicional, não piso universal da Binance. A Etapa 3 usava stake máximo2% e risco1%, filtros de aproximadamente5 USDT mais buffers de custo/arredondamento. Mínimo5/0.02≈250 USDT antes de buffers; stop≈99% e risco1% exige5×0.99/0.01≈495 USDT antes de buffers. Daí≈256–271 e≈507–537 USDT nas fixtures anteriores. Esses limites produtivos foram preservados, sem relaxamento. Um cenário de pesquisa com100% alocado não torna essa configuração operacional viável.

Com pesos iguais de 1/k e mínimo hipotético5 USDT por posição, piso algébrico≈5k mais custos/arredondamentos para preencher todas as k posições; não equivale ao piso de risco anterior. Usar filtros/precificação efetivos antes de cada cenário. A conta de 17.82128608 USDT não garante cinco posições simultâneas de 5 USDT.

## Grade executada — custos-base

| Capital USDT | Retorno top1 | Retorno top2 | Retorno top3 | Retorno top5 | Aprovação |
|---:|---:|---:|---:|---:|---|
| 17.82128608 | -72.97% | 963.45% | 269.32% | 997.14% | Nenhuma |
| 20 | -81.74% | 948.86% | 85.54% | 114.12% | Nenhuma |
| 30 | -87.64% | 1098.69% | 1189.15% | -69.34% | Nenhuma |
| 50 | -51.28% | 1149.89% | 1129.22% | 912.80% | Nenhuma |
| 100 | -52.26% | 1171.52% | 1173.73% | 1032.78% | Nenhuma |
| 250 | -52.44% | 1172.22% | 1188.64% | 957.07% | Nenhuma |
| 500 | -52.70% | 1181.29% | 1208.80% | 1022.29% | Nenhuma |
| 1000 | -52.89% | 1180.06% | 1210.75% | 1021.92% | Nenhuma |
| 2500 | -53.01% | 1179.95% | 1215.68% | 1021.78% | Nenhuma |
| 5000 | -53.03% | 1180.00% | 1215.78% | 1021.76% | Nenhuma |
| 10000 | -53.04% | 1180.02% | 1215.84% | 1021.76% | Nenhuma |

Resultados completos de capital inicial/final, lucro líquido, aproximação bruta, CAGR, DD, PF/Sharpe/Sortino, taxas, slippage/spread, DUST, rejeições, capital ocioso, turnover e baseline estão em [rotation_results.json](rotation_results.json). Foram176 cenários +88 benchmarks, quatro multiplicadores. Não confundir lucro marcado de posição aberta com ganho realizado.

## Ações/ETFs e custos mínimos

A FAQ oficial consultada informa taxa mínima de plataforma0.35 USD por ordem até 350 USD. Ida e volta0.70 USD /17.82128608≈3.93%, antes de câmbio, spread, tributos/custos adicionais e eventuais tarifas específicas. Isso é referência de fricção, não afirmação de elegibilidade individual, nem custo completo. Acessar [matriz Brasil](MATRIZ_ELEGIBILIDADE_BRASIL.md) para fontes e limitações. Não há simulação acionária aprovada.

## BNB passivo

Quantidade0.03970344 foi marcada com closes históricos válidos, sem presumir custo de aquisição, ownership, rendimentos ou conversão. Referência completa em bnb_reference no JSON. Conversões hipotéticas para outras moedas e rentabilidade pessoal NÃO foram calculadas sem base histórica/rotas adequadas.

Decisão: **NO-GO econômico para o patrimônio de referência nas estratégias examinadas**. Não é recomendação financeira nem autorização de movimentação.
