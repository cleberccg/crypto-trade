# Rentabilidade e preparação incremental — checkpoint 13/12/2026

## Estado econômico e operacional

Nenhuma estratégia dispõe de evidência prospectiva de expectativa líquida. Nenhuma está PAPER_READY, LIVE_PILOT_CANDIDATE ou LIVE_APPROVED. LIVE e paper operacional seguem desabilitados. Essa decisão considera os limites de dados, custos, regras e riscos em conjunto; Sharpe <1 ou número de operações isoladamente não é motivo suficiente. A classificação atual é provisória e não altera os critérios congelados das pesquisas anteriores.

| Estratégia | Classificação | Evidência relevante | Próximo passo |
|---|---|---|---|
| Reversão ETH dip5 | RESEARCH | Ciclo 1: capital 20, lucro marcado 30,21 USDT, 28 ciclos, DD 19,11%; custo 2×: lucro 26,43 e DD 19,30%. Ciclo 2: lucro 5,66, DD 19,02%, 16 vendas, 139 rejeições; custo 2×: lucro 4,61 e DD 19,24%. Períodos e motores distintos; nenhum OOS independente. | Medir distribuição por período, sensibilidade a execução e filtros point-in-time; registrar protocolo prospectivo sem permitir ordens. |
| Breakout compressão multiativos | REJECTED | Ciclo 2: 20 USDT, lucro marcado 6,63, DD 52,40%, custos 6,81; com custos 2×, perda 1,76 e DD 58,93%. | Só revisitar com nova hipótese pré-registrada e dados adequados. |
| Reversão multiativos | REJECTED | Ciclo 2: perda 14,88 USDT, DD 75,95%, 360 execuções; scanner baseado em preço, sem liquidez histórica. | Melhorias de execução exigem dados de book e protocolo independente. |
| Reversão com volume | RESEARCH | Ciclo 2: lucro 2,00 USDT, DD 42,74%, PF por venda parcial 1,04, 174 rejeições. Sinal especulativo; não adequado a piloto. | Investigar custos, fragilidade e diferentes regimes com orçamento prévio. |
| Momentum relativo ciclo 2 | REJECTED | Perda 9,82 USDT, DD 84,24%, 1.043 rejeições. Regra de ffill pode manter ativo quando nenhum elegível. | Revisar semântica apenas para pesquisa futura; não alterar o resultado histórico. |
| PAXG SMA200 / momentum90 | RESEARCH | 20 USDT simulados: lucro líquido histórico positivo mesmo a 2×; menor amostra, filtros atuais e nenhum prospectivo. | Testar custos específicos, benchmark e regime com dados independentes. |
| Quinze variantes Etapa 6 e quatro rotações | REJECTED | Falharam critérios originais e permanecem preservadas. Retorno positivo em algumas variantes não comprova vantagem; não renomear reprovação original como aprovação. | Revisar apenas hipóteses com justificativa independente. |

Os valores são simulações marcadas a mercado, não lucro pessoal. A tabela ETH do ciclo 2 conta vendas, inclusive parciais, não operações independentes; rejeições são solicitações simuladas que falharam filtros, não rejeições reais. PF e expectativa dos ciclos não são diretamente comparáveis entre motores. As simulações usam 10 bps taker/lado, spread 2 bps, slippage 3 bps; não se conhecem as tarifas da conta, o USDT livre, o preço médio ou ownership do BNB. O patrimônio manual 17,82128608 USDT equivalentes não prova saldo disponível.

## Custo, capital e risco

O snapshot público de ETHUSDT em 13/12/2026 20:46 UTC registra NOTIONAL mínimo 5 USDT, aplicável a MARKET, referência média 5 minutos, LOT_SIZE mínimo e passo 0,0001 ETH. Isso é um mínimo técnico datado, não garantia de aceitação/saída, nem regra histórica. Necessita preço de referência da exchange, arredondamento, taxas, fundos livres, reservas e validação de região/conta. Não há valor de operação, stop nem perda máxima aprovados. Um stop de mercado não limita a perda durante gaps ou falta de liquidez.

Para parâmetros anteriores de risco 1%, stake máximo 2%, o estudo da Etapa 3 obteve aproximadamente 256–271 USDT; com stop próximo a 99%, 507–537 USDT. São estimativas condicionais, não um piso universal. Não há demonstração de que o saldo disponível suporte um piloto sob os limites aprovados. A expectativa das vendas simuladas em ETH no ciclo 2 foi +0,354 USDT por venda a custos-base e +0,288 a 2×, sem intervalos de confiança e com posição final marcada; não é expectativa de uma operação real.

## Validação de integridade

A suite standalone `tests/test_order_capital_safety.py` foi executada a partir de cópia temporária contendo apenas o teste e o módulo experimental, em diretórios irmãos separados dos laboratórios SQLite: **40 testes passaram**, incluindo processos concorrentes, timeout, duplicação, crash/restart e guardas. As falhas anteriores foram causadas pela execução sob harness incompatível que bloqueava subprocessos ou criava o laboratório dentro da cópia do repositório. Isso valida o componente experimental isolado; seu próprio contrato informa que não é implementação MySQL nem se conecta ao LIVE. Não prova integridade do caminho real completo, ordens de proteção, tarifas, reconciliação com exchange, saldo ou interrupção segura. Não se consultou Binance privada.

## Pesquisa e fonte externa

[Reversão em criptomoedas](https://www.tandfonline.com/doi/abs/10.1080/13504851.2020.1784831) e [volume e provisão de liquidez](https://www.sciencedirect.com/science/article/pii/S0378426622001418) dão plausibilidade à hipótese, mas não validam a configuração selecionada. O [estudo detalhado do Riksbank](https://www.riksbank.se/globalassets/media/rapporter/working-papers/2022/no.-413-trading-volume-and-liquidity-provision-in-cryptocurreny-markets.pdf) explicita dificuldades para estimar spreads/slippage históricos. Não converter efeitos acadêmicos long-short ou execução idealizada em promessa Spot long-only líquida.

Nenhum período histórico até 13/12/2026 pode ser usado como validação inédita. Evidência futura deve ser prospectiva, obtida sem ordens, com timestamps de disponibilidade, book/spread, taxas assumidas, versões imutáveis e regras congeladas antes dos dados. Planejar orçamento finito e critérios antes de observá-los; não selecionar outra janela após ver resultados. Dados OHLC intradiários com lacunas ou candles em quarentena não podem sustentar aprovação. Coleta pública não representa autorização ou disponibilidade da conta.

## Piloto

**Não há proposta de piloto pronta para aprovação.** Capital livre e ownership desconhecidos; custos efetivos, distribuição de perda, evidência prospectiva e caminho de execução completo não certificados. Quando houver candidato, especificar configuração imutável, uma posição Spot, limite de exposição/perda, rejeição de duplicatas, reconciliação e parada; somente então solicitar autorização específica ao proprietário. Nenhuma ordem real autorizada nesta etapa. Preparar ou executar paper isolado somente depois de evidência preliminar suficiente; pesquisa contínua não necessita aguardar plataforma completa.

Próximos trabalhos, em ordem econômica: (1) inferência e sensibilidade sobre sinais ETH já registrados, sem chamar seleção histórica de OOS; (2) protocolo futuro de observação de bid/ask e preenchimentos simulados com custos explícitos; (3) validação de limites de tamanho, DUST e saídas para capital confirmado; (4) nova hipótese de reversão/volume ou intraday com orçamento finito, apenas com dados íntegros; (5) comparação entre pesquisa e observações prospectivas antes de classificar PAPER_READY.


## Atualização — observação prospectiva ETH dip5

Diretriz: gerar lucro líquido com o capital existente; melhorias exigem justificativa econômica ou operacional concreta. Preservar segurança e evidências, economizando processamento e créditos.

O container `crypto-trade-prospective-eth` iniciou em 13/12/2026 21:23 UTC, com dados públicos e rede dedicada, sem credenciais, importação de execução operacional ou chamadas para envio de ordens. A configuração `eth-dip5-v1` replica os sinais: queda de 5 dias ≤−8%, fechamento acima SMA200; saída acima SMA20 ou abaixo SMA200. Somente após fechamento UTC de candle e com a primeira cotação observada em até 5 minutos; perda de candle ou atraso é rejeitada. Não reproduz posições/sinais históricos. O saldo inicial de 20 USDT, taxa 0,1% por lado e slippage 0,03% por lado são **hipóteses**, não saldo ou tarifa da conta. Usa ask na compra e bid na venda, inclui spread, verifica quantidade/notional e profundidade no melhor nível; `avgPriceMins`, múltiplos steps, parciais e permissão da conta não são plenamente modelados. O resultado é observação prospectiva, não paper operacional nem evidência de rentabilidade futura.

Estado e eventos ficam no volume Docker `crypto_trade_research_state_v1`, arquivo `prospective/eth-dip5.sqlite3`; heartbeat `prospective/heartbeat.json`. Consultar sem alterar: `docker exec crypto-trade-prospective-eth python -c "import sqlite3; c=sqlite3.connect('/app/.research-local/prospective/eth-dip5.sqlite3'); print(c.execute('SELECT at,kind,detail FROM observations ORDER BY id DESC LIMIT 10').fetchall())"`. Reinício retoma a posição simulada e os eventos; sem recriar ou limpar volume. O primeiro registro é STARTED; nenhum resultado prospectivo existe até uma entrada e saída observadas. A verificação de saldo/tarifas reais foi solicitada separadamente e depende de autorização explícita; nenhuma consulta privada foi feita.

Reprodução exata do cenário do ciclo 1: 28 operações encerradas, 22 ganhos e 6 perdas, mediana +1,574 USDT, pior −6,166, melhor +4,658; lucro bruto positivo 46,903, três maiores ganhos 12,191. Retornos anuais: 2021 +51,12%, 2022 −13,08%, 2023 +48,87%, 2024 +5,37%, 2025 +25,36%, 2026 −2,80%. Análise posterior e selecionada, não confirmação ou prova causal. Média da volatilidade anualizada nos 20 dias anteriores foi 72,0% nas 22 vencedoras e 58,8% nas 6 perdedoras; momentum médio 20 dias foi −1,6% e −5,6%, respectivamente. Amostra pequena, dependente e sujeita a múltiplas tentativas: não concluir regime ótimo ou mudar parâmetros automaticamente. `eth_dip5_diagnostics.json` registra detalhes.

Os limites de capital estimados permanecem condicionais: mínimo público 5 USDT por ordem, mas capital livre, taxas efetivas, reserva, min-notional da saída e DUST dependem da conta e preço; não se pode afirmar viabilidade. Stop não garante perda máxima. Aumentar frequência exige hipóteses previamente registradas, timeframes sem lacunas e custos medidos; não foram alterados parâmetros. Estratégias alternativas permanecem em pesquisa conforme ciclos preservados.


Consulta privada somente leitura efetuada em 13/12/2026: snapshots Spot e Earn guardados apenas em secrets/research-local, ignorado pelo Git. Disponibilidade Spot deve ser verificada por ativo, sem presumir paridade ou somar automaticamente representações LD a posições Earn. Nenhuma ordem ou movimentação. Pesquisa intradiária adicional de 24 cenários: [relatório](INTRADAY_20261213.md); nenhuma candidata nova aprovada. Observador ETH mantido.
