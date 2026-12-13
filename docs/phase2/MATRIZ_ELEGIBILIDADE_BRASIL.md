# Matriz de elegibilidade — Brasil

Verificação documental pública em 13/12/2026. Não foram utilizados login, chaves ou endpoints autenticados da Binance. Regional, API, instrumento e conta são dimensões distintas. Execução financeira bloqueada em todos os casos.

| Produto | Evidência global / Brasil | API e histórico | Conta | Pesquisa / execução |
|---|---|---|---|---|
| Spot cripto / FX / stablecoins | Catálogo exchangeInfo público coletado dinamicamente; existência do par não comprova elegibilidade individual | Dados públicos disponíveis por instrumento; filtros com fonte/data; histórico separado | DESCONHECIDA | Pesquisa quando qualidade suficiente; execução BLOQUEADA |
| PAXG / XAUT | Binance exibe produtos vinculados a ouro; disponibilidade pode depender da jurisdição | Spot público quando listado; não é ouro físico ou ETF | DESCONHECIDA | Avaliar custódia/emissor/peg/liquidez; execução BLOQUEADA |
| Ações/ETFs americanos | Comunicado oficial de 31/08/2026 anuncia acesso a usuários elegíveis no Brasil, via Sim;paul/Alpaca, com liquidação em USDC e mínimo anunciado US$5 | API específica individual NÃO verificada; não usar Spot exchangeInfo como catálogo de ações tradicionais; histórico ajustado ainda necessário | DESCONHECIDA, depende de onboarding/requisitos | Universo solicitado registrado individualmente, sem presumir ativo habilitado; execução BLOQUEADA |
| Earn / Simple Earn | Produtos e limites variam por região/usuário e oferta; APR pode mudar | Lista Simple Earn em documentação é USER_DATA assinada; não consultada nesta fase | DESCONHECIDA | Taxas atuais/promos não inventadas; aplicações/resgates BLOQUEADOS |
| bStocks / tokens de ações | Não confundir com ações tradicionais; regras regionais próprias | Fonte/contrato específico necessário | DESCONHECIDA | INSUFFICIENT_DATA até validação |

Fontes oficiais:

- [Oferta de ações e ETFs no Brasil, 31/08/2026](https://www.binance.com/pt-BR/blog/mercados/1411045749473861962).
- [FAQ Trading de Ações, atualização 17/09/2026](https://www.binance.com/pt-BR/support/faq/detail/a7469c7703524024b5bc2d492b03639d).
- [Binance Earn, atualização 25/09/2026](https://www.binance.com/pt-BR/support/faq/detail/bc076f0eb7fb4ae182de6c5eb8968dec).
- [Restrições e condições Simple Earn](https://www.binance.com/pt-BR/support/faq/detail/af607a50de614350ae57be3e6f616699).
- [PAXG e dependência de jurisdição](https://www.binance.com/pt-BR/how-to-buy/pax-gold).
- [Lista Simple Earn, documentação de endpoint](https://developers.binance.com/docs/simple_earn/earn/account/Get-Simple-Earn-Flexible-Product-List).

AAPL/MSFT/NVDA/GOOGL/AMZN/META/AMD/TSLA/AVGO/JPM/BRK.B/KO/WMT/XOM e SPY/QQQ/GLD/SLV/TLT/SGOV/XLE/XLK/SMH/EWZ/IWM/DIA/VOO/VTI/XLF/XLV/USO: disponibilidade INDIVIDUAL não confirmada por API pública nesta execução. Não extrapolar o anúncio geral para permissões da conta ou custos finais; mínimo promocional/comercial não substitui modelo de custos.

## Custos de ações/ETFs documentados

O FAQ oficial consultado em 13/12/2026 informa taxa mínima de plataforma de US$0,35 para ordens até US$350; acima disso, spread de 0,1% arredondado para cima em centavos. Há custos adicionais possíveis de conversão, ADR, tributos e liquidação. Essa descrição é snapshot documental, não cotação individual da conta. Para o patrimônio de referência, apenas duas taxas mínimas somam US$0,70 (~3,93% de 17,82128608), antes de câmbio, slippage e outros encargos: o mínimo comercial de US$5 não implica eficiência econômica.

Fonte: [FAQ oficial, seção de taxas](https://www.binance.com/pt-BR/support/faq/detail/a7469c7703524024b5bc2d492b03639d). Não foi simulada negociação real de ações sem os dados/condições necessários.
