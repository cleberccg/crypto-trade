# Continuação do CryptoTrade

A Fase 2 original e complementar está em [ROADMAP_FASE_2.md](ROADMAP_FASE_2.md). Checkpoint operacional, resultados e pendências: [docs/phase2/CONTINUACAO.md](docs/phase2/CONTINUACAO.md). A Fase 2 não está integralmente concluída; ambiente local de pesquisa permanece disponível. Etapas1–8 e evidências anteriores preservadas.


Checkpoint atual: [rentabilidade e preparação incremental](docs/research/PROFITABILITY_FIRST.md). Reversão ETH em RESEARCH; nenhum piloto ou paper autorizado automaticamente. Teste de capital experimental isolado: 40 aprovados, sem certificar caminho LIVE.


Observação ETH prospectiva experimental ativa: container `crypto-trade-prospective-eth`, configuração e limitações em [PROFITABILITY_FIRST.md](docs/research/PROFITABILITY_FIRST.md). Nenhuma ordem real autorizada.


Consulta Binance somente leitura concluída; resultados de conta são privados e não versionados. Novo ciclo intradiário em [relatório](docs/research/INTRADAY_20261213.md), 24 cenários; nenhuma candidata nova. Monitor ETH ativo.


## Checkpoint econômico — 13/12/2026, fim da sessão

**Prioridade permanente:** gerar lucro líquido com capital existente, economizar processamento/créditos e evitar desenvolvimento sem retorno econômico. Sem ciclos extensos adicionais nesta sessão.

**Patrimônio:** consulta autorizada de Spot, comissões, permissões e Simple Earn foi feita somente em leitura. Quantidades, tarifas e limitações de reconciliação estão em [checkpoint privado](secrets/research-local/CONTINUACAO_PATRIMONIO.md) e nos JSONs privados da mesma pasta; não versionar valores da conta porque o remoto principal foi identificado como público. USDT Spot livre era zero na consulta; ativos Earn não são saldo Spot e códigos LD não devem ser somados automaticamente ao Earn. Ownership de BNB é desconhecido. Não executar resgate ou conversão por conta própria.

**Operação em andamento:** `crypto-trade-prospective-eth` saudável, configuração `eth-dip5-v1` preservada e modo observação sem ordens; último heartbeat indicava WAITING, somente evento STARTED e nenhuma posição simulada. Coletor `crypto-trade-market-data` saudável e ativo, sem credenciais financeiras; frontend, backend, PostgreSQL e worker também saudáveis. Verificar estado ao retomar, sem interromper processos produtivos. Frontend http://127.0.0.1:5173. Nenhuma operação financeira autorizada ou executada.

**Não repetir como nova descoberta:** cinco famílias/15 variantes da Etapa 6 e quatro rotações anteriores foram reprovadas/sem validação. Ciclo 1 de breakout/dip5 BTC/ETH; ciclo 2 de reversão ETH, scanner reversão/volume, breakout compressão e momentum relativo; estudo PAXG SMA200/momentum90 já registrados. No ciclo intradiário de outubro a 12/12/2026, 15m/1h em BTC/ETH/SOL, dip4 e breakout20, 24 cenários: melhor BTC 15m dip4 +0,021 USDT em capital hipotético de 20, mas −0,414 com custos 2×; outros 11 cenários base negativos. Dezembro é parcial e todos os períodos são explorados. Ver [relatório intradiário](docs/research/INTRADAY_20261213.md), [ciclo 2](docs/research/ECONOMIC_OPPORTUNITIES_CYCLE_02.md) e [rentabilidade](docs/research/PROFITABILITY_FIRST.md). ETH diário permanece RESEARCH: sem vantagem prospectiva comprovada, baixa frequência e capital Spot livre não demonstrado.

**Rendimento passivo, pesquisa pública:** USDT e ETH já aparecem em posições Simple Earn flexíveis; o BNB Flexible Product é documentado pela Binance, mas elegibilidade da conta, mínimo, APR real, promoções, taxas implícitas e resgate atuais não foram verificados. A Binance informa APR variável, benefícios não garantidos e possíveis limites ou atrasos de resgate. Não presumir APR promocional nem que `canRedeem=true` confirme liquidez imediata; nenhuma nova inscrição, resgate ou conversão. Fontes: [Simple Earn](https://www.binance.com/en/earn-faq/light/simple-earn/faq), [BNB Flexible](https://www.binance.com/en/support/faq/detail/3bd1a6eba20a445da1e94bf6cfa52e80/).

**Até três abordagens diferentes para a próxima sessão — hipóteses, não recomendações:**

1. Comparar manutenção passiva em Earn versus caixa Spot em função de APR efetiva, risco de contraparte, prazo de resgate e perda de disponibilidade de capital; não mover recursos. Medir rendimento líquido absoluto em USDT e oportunidade perdida com taxas reais, usando apenas dados autorizados.
2. Observar desequilíbrio e reposição do livro Spot com snapshots bid/ask e profundidade sincronizados, avaliando sinais curtos em dados prospectivos sem ordens; exigir comparação após spread, taxas, latência e execução parcial. Velas não provam fills. Estratégia de microestrutura distinta do dip4/breakout em candles.
3. Monitorar passivamente o prêmio de stablecoins contra referência cambial oficial disponível no momento, incluindo rotas reais bid/ask, filtros, DUST e custos; separar câmbio de lucro e não supor paridade. Nenhuma conversão. Elegibilidade e conta devem ser verificadas antes de qualquer proposta operacional.

Pré-registrar cada hipótese e orçamento antes de testar, preservar períodos já observados como DEVELOPMENT e usar dados prospectivos para validação. Não abrir observadores adicionais até existir fundamento suficiente. Falhas anteriores de `test_order_capital_safety.py` decorreram de harness inadequado; 40 testes standalone isolados passaram, mas não certificam caminho LIVE completo. Ainda faltam validação prospectiva, integridade operacional e saldo Spot utilizável para propor piloto.


Pesquisa retomada: 120 segundos de microestrutura WS, 28 ciclos hipotéticos negativos e 106 amostras FX sem oportunidade líquida teórica. APRs atuais verificadas somente leitura; detalhes e limitações em [microestrutura](docs/research/MICROESTRUTURA_20261213.md) e [rendimento privado](secrets/research-local/RENDIMENTOS_ATUAIS.md). Nenhuma ordem, resgate ou movimentação.


Análise complementar de fluxo agressor pós-observação: sete ciclos hipotéticos BTC/ETH negativos, nenhum BNB; não é validação independente. Não repetir a mesma janela como OOS. Detalhes em [microestrutura](docs/research/MICROESTRUTURA_20261213.md).
