# Microestrutura, câmbio e rendimento — 13/12/2026

## Pesquisa pública em tempo real

Estudo prospectivo finito pré-registrado por 120 segundos: Binance Spot WebSocket público, partial depth5/100ms e aggTrade para BTC/ETH/BNB, além de livros USDTBRL, USDCBRL e USDCUSDT. Coletadas 691 amostras de livros e 4.857 mensagens. Snapshots têm timestamp local de recebimento, não timestamp de mercado confiável; cinco níveis não são o livro completo. Compras e vendas agressivas inferidas do indicador buyer-maker dos aggTrades, agregadas por janelas locais. Nenhuma chave de conta, ordem ou movimentação.

Hipótese fixada previamente: imbalance >0,60, entrada no ask observado após latência mínima de 150ms, saída no bid após 5s; amostragem de cerca de um segundo, custos 0,10% taker e slippage 0,03% por lado, capital hipotético 20 USDT, exigindo quantidade disponível no melhor nível. Nenhum arredondamento/filtro histórico ou impacto além do melhor nível. Na conta consultada anteriormente, não havia USDT livre; o cenário não está financiado.

| Par | Amostras válidas | Sinais | Ciclos hipotéticos | PnL total USDT | Ciclos positivos |
|---|---:|---:|---:|---:|---:|
| BNBUSDT | 116 | 2 | 2 | -0.0986 | 0 |
| BTCUSDT | 115 | 20 | 15 | -0.7681 | 0 |
| ETHUSDT | 115 | 17 | 11 | -0.5688 | 0 |

Resultado: 28 ciclos hipotéticos e nenhum positivo. Amostra de dois minutos, filtros e execução real não verificados; não basta para descartar toda microestrutura nem comprovar capacidade de execução. Esta configuração não merece piloto ou observador financeiro. As séries agregadas por segundo e o hash estão em [resultados](microstructure_20261213_results.json); dados brutos públicos no armazenamento local ignorado pelo Git.

A [documentação Binance](https://developers.binance.com/docs/binance-spot-api-docs/web-socket-streams) distingue partial depth, aggTrade e atualizações incrementais. [CCXT](https://github.com/ccxt/ccxt) já oferece WebSocket e API genérica; [recorder L2](https://github.com/ccakirr/binance-microstructure-recorder) descreve sincronização com snapshots. Projetos pesquisados são referências técnicas, não evidência de lucro ou dependências instaladas.

## Rotas USDT–USDC–BRL

Em 106 amostras com os três livros recebidos na mesma janela local e idade ≤1.500ms, nenhuma das duas direções estimadas teve lucro após 0,13% de custo por perna. Melhor valor estimado para 20 USDT: -0.0835 USDT numa direção e -0.0730 na outra. Análise descritiva posterior, bid/ask e tamanho superior ignorando filtros, arredondamentos e preenchimento parcial; não é arbitragem executável. Detalhes em [FX](microstructure_20261213_fx.json).

PTAX venda de 11/12/2026 foi 5,7407 BRL/USD; bid USDT/BRL consultado em 13/12 foi 5,7644 BRL/USDT, diferença nominal aproximadamente 0,413%. Referências de sexta e domingo não são simultâneas, moedas não são equivalentes, e PTAX não é oferta de execução. Não interpretar como lucro.

## Rendimentos passivos — parâmetros verificados

Consulta autorizada exclusivamente por GET às posições e à lista Simple Earn; snapshot individual e cálculos permanecem em `secrets/research-local/readonly-earn-rates.json`, ignorado no Git. Em 13/12/2026 às 21:46 UTC, o produto USDT mostrava APR em tempo real 1,167489% a.a. e faixa bônus nominal 3% a.a. até 200 USDT; ETH 0,795574% + faixa 0,1%; BNB 0,048726% + faixa 0,12%. Esses valores mudam, aplicação de faixas e elegibilidade podem variar, e não são garantidos. A conta tinha posição USDT/ETH; produto BNB aparecia disponível mas não havia posição BNB Earn. Nenhuma inscrição ou resgate.

Consulta de USDT mostra recompensa real do dia anterior; estimativas simples de 30 dias, aplicando a taxa atual e sem reinvestimento, são cenários e não previsões. O saldo de Earn não equivale a USDT livre Spot; não somar automaticamente LDUSDT ao saldo Earn. [Binance: funcionamento e APR por faixa](https://www.binance.com/en/academy/articles/how-to-use-simple-earn-flexible-products-via-api) e [limites de resgate](https://www.binance.com/en/earn-faq/light/simple-earn/faq).

## Decisão e continuidade

Sem vantagem econômica demonstrada e sem piloto. Continuar comparando fluxo/imbalance em amostra prospectiva mais longa, com calendário e orçamento pré-definidos, timestamps de exchange, latência medida, filtros e controle de múltiplos testes. Investigar microestrutura em regimes diversos e prazo de retenção diferente apenas sob nova hipótese pré-registrada, sem buscar um parâmetro que transforme a amostra negativa em aprovação. Monitor ETH diário permanece ativo e isolado.


## Análise adicional de fluxo agressor

Amostra já observada, portanto estudo posterior, **não independente**: hipótese registrada separadamente exige compra agressora ≥1.000 USDT no segundo e volume comprador superior a 1,5× o vendedor; preço de entrada observado pelo menos 1 segundo após sinal, saída após 15 segundos, custo total assumido 0,13% por lado, sem ordens. BTC: três ciclos hipotéticos, PnL −0,1446 USDT; ETH: quatro ciclos, −0,1998 USDT; BNB: nenhum ciclo. Não houve ciclo positivo. A amostra é curta e insuficiente para concluir ausência geral de vantagem. [Plano posterior](orderflow_20261213_plan.json) e [resultados](orderflow_20261213_results.json); nenhum piloto autorizado.
