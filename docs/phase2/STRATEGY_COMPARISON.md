# Comparação de estratégias — Fase 2

## Reavaliação das quinze variantes anteriores

O arquivo anterior foi preservado integralmente. Tabela abaixo transcreve resultados e falhas originais; não é nova validação OOS. Retorno composto de folds/ativos não equivale a uma carteira contínua com capital compartilhado. Lucro bruto por adição de custos é aproximação. Sharpe anualizado, Sortino e custos por componente não são recuperáveis do agregado: permanecem desconhecidos, sem inventar métricas.

| Família | Variante | Retorno agregado | PF | DD pior fold | Operações | Reprovações originais |
|---|---|---:|---:|---:|---:|---|
| relative_momentum | mom_90_top1 | 169.93% | 2.447 | 41.07% | 84 | capital, ci_lower_positive, concentration, drawdown, dsr, positive_folds |
| relative_momentum | mom_180_top1 | 149.56% | 0.849 | 45.32% | 65 | capital, ci_lower_positive, drawdown, dsr, expectancy, positive_folds, stress_expectancy |
| relative_momentum | mom_120_top2 | 118.35% | 1.707 | 50.90% | 91 | capital, ci_lower_positive, concentration, drawdown, dsr, positive_folds |
| sma200_regime_revision | full_gate | 2315.56% | 1.425 | 38.45% | 186 | capital, ci_lower_positive, drawdown, dsr, positive_folds |
| sma200_regime_revision | adx_entry_only | 2092.15% | 0.298 | 38.45% | 108 | capital, ci_lower_positive, concentration, drawdown, dsr, expectancy, positive_folds, stress_expectancy |
| sma200_regime_revision | adx_hysteresis | 4500.98% | 1.594 | 38.45% | 102 | capital, ci_lower_positive, drawdown, positive_folds |
| temporal_momentum | mom_90 | 86.73% | 0.540 | 37.43% | 133 | capital, ci_lower_positive, concentration, drawdown, dsr, expectancy, positive_folds, stress_expectancy |
| temporal_momentum | mom_120 | 120.53% | 0.314 | 50.28% | 96 | capital, ci_lower_positive, concentration, drawdown, dsr, expectancy, positive_folds, stress_expectancy |
| temporal_momentum | mom_180 | 43.68% | 0.249 | 56.37% | 99 | capital, ci_lower_positive, concentration, drawdown, dsr, expectancy, positive_folds, stress_expectancy |
| trend | sma_100 | 112.09% | 0.983 | 41.80% | 149 | capital, ci_lower_positive, concentration, drawdown, dsr, expectancy, positive_folds, stress_expectancy |
| trend | sma_200 | 122.67% | 0.143 | 55.23% | 82 | capital, ci_lower_positive, concentration, drawdown, dsr, expectancy, positive_folds, stress_expectancy |
| trend | sma_300 | 60.23% | 0.040 | 50.99% | 75 | capital, ci_lower_positive, concentration, drawdown, dsr, expectancy, positive_folds, stress_expectancy |
| vol_target | vol_0.20 | 39.03% | 0.250 | 20.55% | 82 | capital, ci_lower_positive, concentration, dsr, expectancy, positive_folds, stress_expectancy |
| vol_target | vol_0.30 | 64.12% | 0.237 | 29.04% | 82 | capital, ci_lower_positive, concentration, dsr, expectancy, positive_folds, stress_expectancy |
| vol_target | vol_0.40 | 84.32% | 0.187 | 36.53% | 82 | capital, ci_lower_positive, concentration, drawdown, dsr, expectancy, positive_folds, stress_expectancy |

Fonte exata: [economic_audit.json](economic_audit.json); relatório original: [Etapa 6](../recovery/evidence/stage6_results.json). Nenhuma reprovação foi revertida.

## Rotação pré-registrada nesta fase

Quatro variantes de momentum90 mensal, posições1/2/3/5, caixa permitido. 176 cenários +88 benchmarks passivos; mesma cronologia e custos. Histórico de desenvolvimento desde 2018, capital inicial hipotético, sem relação com rentabilidade pessoal desde o snapshot. Filtros atuais não reconstituem regras históricas. PF contabiliza vendas realizadas, não trades independentes; posições finais marcadas, não liquidadas.

| Posições | Capital inicial | Final USDT | Retorno | DD | Sharpe | Rejeições |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 17.82128608 | 4.8163 | -72.97% | 87.99% | 0.256 | 70 |
| 2 | 17.82128608 | 189.5207 | 963.45% | 81.82% | 0.745 | 31 |
| 3 | 17.82128608 | 65.8175 | 269.32% | 76.91% | 0.572 | 124 |
| 5 | 17.82128608 | 195.5236 | 997.14% | 73.92% | 0.733 | 176 |

Os quatro cenários de referência falham o gate de DD≤20% e Sharpe≥1. A classificação científica permanece INSUFFICIENT_DATA devido às limitações do desenho; a decisão de aprovação econômica é NO-GO. Retornos positivos isolados não alteram essa decisão. Custos1.5×/2×/3× e os onze capitais estão no JSON imutável. A tabela anual do primeiro lote mede primeiro→último valor dentro de cada ano e omite a variação da primeira barra do ano; usar como descrição aproximada, não agregado OOS ou aprovação.

Validação descritiva complementar: [rotation_validation.json](rotation_validation.json). As quatro curvas foram reproduzidas com capital final exatamente igual; retorno anual foi corrigido para incluir a primeira barra de cada ano. Bootstrap circular pareado com1000 amostras/seed 7 descreve incerteza do excesso contraBTC. Plano adicional registrado antes do cálculo, após conhecer resultados; não é evidência confirmatória prévia, nem novo holdout. JSON original preservado.
