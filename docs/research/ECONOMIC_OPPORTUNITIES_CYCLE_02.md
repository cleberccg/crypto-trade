# Ciclo 2 — oportunidades econômicas

Nenhuma estratégia aprovada para paper trading ou LIVE. Todos os períodos já foram explorados; as medições são exploratórias e não constituem validação independente. Custos da conta, profundidade e filtros históricos são desconhecidos.

## Método e limites

Onze pares Spot previamente escolhidos: ETHUSDT, BTCUSDT, SOLUSDT, BNBUSDT, XRPUSDT, DOGEUSDT, ADAUSDT, AVAXUSDT, LINKUSDT, SUIUSDT, LTCUSDT. Período comum 2023-06-01 a 2026-12-12; o aquecimento de 200 candles ocorre dentro do período. Amostra contém sobreviventes, não reconstrói liquidez histórica, deslistagens, spreads ou permissões regionais; não selecionar por retorno histórico. Timeframes 1h/4h preexistentes apresentam lacunas em grande parte dos ativos; 15m/30m não disponíveis com qualidade suficiente. Não foram comparados.

Orçamento congelado antes do processamento: cinco variantes × seis capitais × custos 1×/2× = 60 cenários. Caixa comum, máximo uma posição, sinais no fechamento e execução na próxima abertura; taxas 10 bps por lado, spread total 2 bps, slippage 3 bps, multiplicados nos cenários 2×. Filtros atuais aplicados a todo o passado são apenas aproximação; LOT_SIZE não representa todos os filtros de mercado. Escala e custo da conta desconhecidos. O scanner não dispõe de spread/liquidez/correlação históricos ou expectativa estimada: ordena exclusivamente pelo sinal de preço; não é seleção executável.

O primeiro processamento falhou antes de gerar resultados por linhas sem sinal no pandas; foi corrigido o tratamento de valores ausentes, mantendo hipóteses e parâmetros. O SHA do plano aponta ao código anterior à correção; código efetivamente executado tem SHA256 `094850f4a8dc5bf43c7fbb35764e03dab0307c7cb8b79a2e9df5c700bbbbdd8d`. Evidência prefixo causal e alocação máxima de uma posição verificados em dados sintéticos. Os resultados usam preços flutuantes como entrada e ledger Decimal; PF/expectativa contabilizam vendas parciais, não ciclos independentes.

## Ranking descritivo — 20 USDT, custo 1×

| Estratégia | Lucro USDT | Drawdown | Sharpe | PF vendas | Execuções | Rejeições | Classificação |
|---|---:|---:|---:|---:|---:|---:|---|
| eth_reversal | 5.66 | 19.02% | 0.46 | 1.85 | 32 | 139 | INSUFFICIENT_DATA |
| compression_breakout | 6.63 | 52.40% | 0.40 | 1.10 | 274 | 27 | INSUFFICIENT_DATA |
| scanner_volume | 2.00 | 42.74% | 0.26 | 1.04 | 134 | 174 | INSUFFICIENT_DATA |
| relative_momentum | -9.82 | 84.24% | 0.11 | 1.01 | 93 | 1043 | INSUFFICIENT_DATA |
| scanner_reversal | -14.88 | 75.95% | -0.51 | 0.77 | 360 | 242 | INSUFFICIENT_DATA |

O maior lucro e o maior Sharpe neste cenário são indicadores descritivos, não comprovação de viabilidade. A reversão ETH é a melhor referência de risco neste lote, porém Sharpe <1 e ausência de OOS impedem aprovação. O scanner de reversão piorou o resultado versus ETH individual neste período e capital. Número de execuções não implica frequência sustentável. Momentum semanal tem limitação: se nenhuma opção for elegível no rebalanceamento, o preenchimento do sinal pode manter o ativo anterior; resultado deve ser interpretado como definido pelo código, não como regra que garante caixa. Não congelar configuração prospectiva até revisar essa semântica.

## Lucro líquido USDT por capital — custos 1×

| Estratégia | 20 | 35 | 50 | 100 | 250 | 500 |
|---|---:|---:|---:|---:|---:|---:|
| eth_reversal | 5.66 | 9.96 | 14.21 | 28.52 | 71.35 | 142.69 |
| scanner_reversal | -14.88 | -26.26 | -37.50 | -75.08 | -187.95 | -376.05 |
| scanner_volume | 2.00 | 3.46 | 4.94 | 9.76 | 24.46 | 48.89 |
| compression_breakout | 6.63 | 11.58 | 16.64 | 33.12 | 82.68 | 165.43 |
| relative_momentum | -9.82 | -17.25 | -24.77 | -49.72 | -124.50 | -249.39 |

Cenários 2×, custos totais, mês mediano, meses positivos/negativos, pior mês, drawdown, Sharpe, PF e expectativa estão em [resultados completos](cycle_02_results.json). Capital mínimo operacional histórico não pode ser estabelecido sem filtros históricos, book e saldo disponível; rejeições simuladas não comprovam viabilidade real. Lucro marcado inclui posições não liquidadas.

## Benchmarks e estatística

Benchmark ETH buy-and-hold e caixa com mesmo custo/filtros: [dados](cycle_02_benchmarks.json). Benchmark de exposição equivalente não foi calculado. Bootstrap, intervalos de confiança, correção global das múltiplas tentativas e separação por regimes não foram executados; não há evidência estatística suficiente. Falta coleta prospectiva isolada, sem ordens, e teste com amostra intocada.

## Fontes e hipóteses futuras

- [Reversão e volume](https://www.sciencedirect.com/science/article/pii/S0378426622001418): resultados variam com liquidez e volume; não garantem retorno líquido nesta conta.
- [Anomalias e restrições econômicas](https://www.sciencedirect.com/science/article/pii/S1057521924001509): momentum pode incorrer em custos significativos.
- [Binance dados públicos](https://github.com/binance/binance-public-data): arquivos Spot de 2025 em diante usam microssegundos e dispõem de checksum.

Compressão de volatilidade e momentum relativo foram explorados no orçamento; descorrelação, exaustão vendedora e reversão normalizada por volatilidade não foram testadas. Próximo passo: obter histórico intradiário íntegro e timestamps/volume point-in-time, pré-registrar outra família e estimar spread, custos e profundidade. Grid e arbitragem precisam de dados de execução, não apenas candles.

[Plano prévio](cycle_02_plan.json) · [Resultados](cycle_02_results.json) · [Benchmarks](cycle_02_benchmarks.json).
