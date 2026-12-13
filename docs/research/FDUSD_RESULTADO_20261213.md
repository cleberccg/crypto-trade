# Pares promocionais: resultado exploratório

Dados públicos: seis segmentos, 3.485 registros entre 21:57:05 e 22:03:03 UTC, 13/12/2026. O [plano](FDUSD_PLANO_20261213.md) foi registrado antes desta análise, mas após o início da coleta. Resultados completos e limites de execução estão em [fdusd_20261213_resultados.json](fdusd_20261213_resultados.json). Não é validação independente nem evidência para LIVE.

A [tabela pública Binance](https://www.binance.com/en/fee/tradingPromote/) mostra maker 0% em BTC/FDUSD e BNB/FDUSD e maker/taker 0% em FDUSD/USDT; nos primeiros dois pares a taxa taker é padrão. A taxa efetiva personalizada e a elegibilidade regional/da conta **não foram confirmadas nesta consulta pública**. Foi utilizada taxa taker conservadora de 0,1% por lado para os pares de BTC e BNB; não foi presumido desconto BNB. Promoções podem mudar.

Os filtros públicos no momento da análise indicavam status TRADING e NOTIONAL mínimo 5 para BTCFDUSD, BNBFDUSD, FDUSDUSDT, BTCUSDT e BNBUSDT. Passos LOT_SIZE: 0,00001 BTC, 0,001 BNB e 1 FDUSD. Tick: 0,01 nas cotações BTC/BNB e 0,0001 em FDUSDUSDT. Portanto 5 USDT de orçamento pode ser insuficiente após taxas e arredondamento; sobretudo, a rota com passo de 1 FDUSD pode deixar DUST significativo. Os resultados abaixo são limites indicativos sem filtrar ou arredondar cada perna, e não são operações executáveis.

## Arbitragem taker

Para cada tamanho foi avaliado o melhor resultado entre as duas direções USDT/BNB/FDUSD/USDT, descontando duas taxas de 0,1%, considerando profundidade do primeiro nível e assumindo FDUSD/USDT sem taxa. Os snapshots são aproximadamente simultâneos, não garantem execução, e não incluem impacto de arredondamento nem latência adicional.

| Capital hipotético USDT | Melhor resultado observado USDT | Amostras positivas |
|---:|---:|---:|
| 5 | -0,00919 | 0 |
| 10 | -0,01839 | 0 |
| 15 | -0,02758 | 0 |
| 20 | -0,03677 | 0 |
| 30 | -0,05516 | 0 |

Houve 24 a 30 snapshots elegíveis por direção e tamanho; os valores acima são o melhor caso observado, não expectativa por operação. Conversão inicial e final integram a rota, mas filtros, DUST e slippage adicional ainda pioram o resultado potencial.

## Outras hipóteses

Na reversão e momentum taker de 10 segundos com saída após 30 segundos, não houve operação nos pares FDUSD. No BTC/USDT, ocorreram uma reversão e um momentum de 20 USDT com resultados respectivamente -0,04934 e -0,05111 USDT; no estresse adicional de 3 bps por lado, -0,06131 e -0,06307. Uma única operação por hipótese não permite inferência estatística. Sem sinais FDUSD, o retorno zero é ausência de operação, não demonstração de lucratividade.

Maker, captura de spread e grid ficaram **não quantificáveis**: snapshots de um segundo não permitem determinar fila, cancelamentos, preenchimentos parciais ou seleção adversa. Não pressupomos preenchimento por simples toque de preço. Uma carteira com posição aberta exige marcação a mercado, reservas e custos de saída; não há P&L total confiável para essas hipóteses. Frequência, lucro diário/mensal, risco de perda e capital mínimo economicamente eficiente são desconhecidos. O saldo Spot anteriormente observado não tinha USDT livre; resgate, conversão ou uso de BNB exigem autorização específica e verificação de ownership.

Próximo passo: manter a coleta pública e investigar mais dados sem repetir indefinidamente os mesmos limiares. Somente avaliar um piloto após evidência independente, tarifas efetivas, saldo e regras de execução verificados, além de limites de perda e autorização explícita.
