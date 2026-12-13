# RESEARCH PROTOCOL — Fase 2

Registrado em 13/12/2026 ANTES de novos experimentos de larga escala. Herda critérios e histórico de tentativas das Etapas 5/6. Toda história até esta data é DEVELOPMENT nesta fase; expansão do universo não torna automaticamente o período inédito.

## Hipóteses e orçamento inicial

- Rotação mensal de criptoativos elegíveis por momentum absoluto/relativo de 90 dias; caixa quando momentum≤0; variantes congeladas de 1,2,3,5 posições. No máximo quatro variantes, sem trocar janela após resultados.
- Baselines: caixa e BTC buy-and-hold, com mesmo modelo de execução/custos. BNB buy-and-hold é referência complementar do snapshot, sem pressupor ownership ou preço médio.
- Extensões FX/ouro/ações/ETFs dependem de histórico válido, calendários, corporate actions, conversões e elegibilidade. Sem esses requisitos, INSUFFICIENT_DATA, não simular preços ausentes.
- Custos conservadores por lado: taker 10bps, spread total 2bps, slippage 3bps; sensibilidade 1×,1.5×,2×,3× declarada antes de avaliar. São hipóteses de pesquisa, NÃO tarifas verificadas da conta. Latência mínima um candle.
- Universo inicial: BTC,ETH,BNB,SOL,XRP,ADA,DOGE,AVAX,LINK,DOT,LTC,BCH,TRX,ATOM,NEAR,UNI,AAVE,SUI,INJ,FIL; PAXG/XAUT e pares de FX somente quando coletados/validados. Incluir deslistados quando fonte disponível; ausência de delistados deve ser flag de sobrevivência, sem alegar ausência de viés.
- Capitais independentes: 17.82128608,20,30,50,100,250,500,1000,2500,5000,10000 USDT. Snapshot BNB 0.03970344 somente referência de manutenção passiva, conversão hipotética exige preço/rota válida na data inicial.

## Gates congelados

PF líquido≥1.30, Sharpe anualizado≥1.00, DD≤20%, expectativa positiva, agregado temporal OOS positivo, robustez com custos2×, estabilidade por ativo/período/regime, vantagem de risco contra benchmark e evidência estatística suficiente. Adequações à natureza de outras famílias exigem pré-registro separado antes dos resultados. Não flexibilizar critérios após observá-los.

Walk-forward e folds temporais são robustez, não holdout independente. Embargo/purging devem respeitar horizonte de sinais/posições. Block bootstrap, intervalos de confiança, DSR e correção global por tentativas devem ser preservados. PBO/Monte Carlo adicionais só devem ser reportados quando efetivamente executados com desenho válido; implementação ou métrica ausente não será declarada concluída.

Cada experimento: ID, usuário, seed, configuração imutável, custos, dataset hashes, versão do código, classificação e resultados. API exploratória possui limite de 20 execuções por usuário/dia e três na fila; todos ficam explicitamente EXPLORATORY_REUSED_HISTORY_NOT_INDEPENDENT_OOS e não podem conceder aprovação econômica. Esse orçamento de uso da interface não substitui orçamento científico das famílias.

Somente ECONOMIC_GO_RESEARCH_ONLY, PROMISING_UNVALIDATED, INSUFFICIENT_DATA, INSUFFICIENT_CAPITAL, OPERATIONALLY_INFEASIBLE, REGION_RESTRICTED, ECONOMIC_NO_GO. Todas permanecem sem autorização financeira.
