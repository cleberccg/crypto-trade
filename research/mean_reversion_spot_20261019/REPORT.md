# Reversao a media Spot — protocolo unico, 19/10/2026

**Conclusao: REJEITADA.** Nenhuma combinacao passa os requisitos. Nao criar segunda variante, nao promover para PAPER operacional ou LIVE.

## Regras congeladas e justificativa

Bollinger20 com 2 desvios populacionais (ddof=0), ATR14 Wilder e ADX14 existentes. O candle imediatamente anterior deve fechar abaixo de sua banda inferior; o candle de confirmacao posterior fecha dentro das suas bandas (inclusive bordas), com ADX<20. Veto de baixa persistente: close<SMA200 E SMA200 descendente comparada a 20 barras antes. Sem RSI ou volume. Cada sinal so vale para a abertura seguinte; nao existe armado indefinido nem reentrada sem nova confirmacao. Nao entrar se open>=media central conhecida, pois o objetivo ja foi alcancado no gap.

Entrada no proximo open, stop fixo open−2 ATR do candle confirmado; 2 ATR concede uma amplitude moderada sem usar resultados para escolher o multiplicador. Saida por close>=media central atual, no proximo open, sem presumir fill exatamente na media. Timeout no open apos 20 candles de permanencia: uma janela Bollinger, 5h em 15m e 20h em 1h; nao sao exposicoes temporais iguais. Sem trailing ou alvo fixo. Gap abaixo do stop executa no open; stop intrabar executa no stop. Gap stop precede saida pendente; saida de media/timeout no open precede movimentos intrabar posteriores. Se low toca stop e close alcanca media no mesmo candle, stop vence. Forca fechamento no ultimo close de cada split, proibindo ultima entrada. Duracao de stop intrabar aproximada no fim do candle. Sem short/alavancagem, no maximo uma posicao por simulacao e nenhum compartilhamento de capital entre cenarios. Nao somar os resultados como carteira.

## Inspecao, reuso e execucao

Reutilizados BollingerBands, ATR, compute_adx, LiveSizingAdapter e seu ajuste SMALL_ACCOUNT_MODE real, RiskManager/PositionSizer intactos e bootstrap isolado da pesquisa Pullback. BacktestEngine foi inspecionado: o mecanismo de eventos de Pullback permite stop intrabar, mas nao oferece timeout dependente da entrada e media dinamica nesta interface sem adaptacoes. O pequeno simulador local explicita esses eventos, mantendo formulas e dimensionamento existentes. Take-profit passado ao risco e apenas a media conhecida como referencia para dimensionamento, com RR inferido dos niveis via parametro publico; nao se executa alvo fixo. Stop usado e o stop congelado da hipotese.

Sizing: stake30%, risco1%, reserva4 USDT, piso7, buffer notional40%, parametro max_operational10 nao e teto rigido no adaptador existente. Lucros nao aumentam base de sizing; perdas reduzem saldo. Caixa debita compra e custos, sem emprestimo. Snapshot real de exchangeInfo de 17/10/2026 reutilizado de isolated_spot_20261017; LOT_SIZE, MARKET_LOT_SIZE e NOTIONAL conferidos na entrada e saida. Nao e um historico de filtros vigentes em cada data; preco simulado aproxima media do filtro NOTIONAL. Comissao em USDT equivalente, sem modelar DUST/comissao em base/BNB. Falha de filtro de saida seria bloqueio operacional, mesmo com PnL contabilizado; contagem abaixo.

Custos/lado: taxa taker assumida 0,10% conforme auditoria anterior, meio spread 0,01%, slippage0,02% (total0,13%). Estresse: slippage0,08%, total0,19%. Custo debitado proporcionalmente aos notionals de entrada/saida, nao aplicado duas vezes no preco. Slippage e spread sao hipoteses conservadoras para tickets pequenos, nao medicao de book ou garantia de fill. Nao houve consulta autenticada nem conexao de rede no experimento.

## Periodos e qualidade

Fonte data/binance_spot_extended_klines.csv.gz. Janela 01/06/2025 00:00 UTC a 01/06/2026 exclusivo. Cada ativo tem 105120 barras completas de 5m; agregado em 35040 barras15m e 8760 barras1h. Calendario exato, OHLC positivo/coerente, volume nao negativo, sem ausentes, duplicatas ou NaN; sem interpolacao. Integridade estrutural nao comprova procedencia economica tick a tick. Hash fonte e inventario total no results.json.

Divisao cronologica 60% DEV / 20% VALIDATION / 20% OOS. Warmup220 barras em DEV; splits seguintes usam indicadores calculados causalmente com passado anterior, sem transferir posicoes ou saldo. Datas exatas por execucao na tabela. As mesmas datas ja foram usadas por Donchian e Pullback: OOS aqui e retrospectivo/exploratorio, nao validacao independente. O arquivo contem linhas posteriores a junho/2026 (inventario abaixo); relatórios anteriores as reservam. Como a regra falha no desenvolvimento/validacao e em custos, nao se consome essa reserva para tentar salva-la. Nao foi comprovada virgindade global desse periodo em todas as pesquisas do repositorio; apenas disponibilidade e reserva documentadas. Nenhum indicador ou metrica usa linhas posteriores ao corte.

Inventario local (somente limites e contagem, nao resultados posteriores): `{"ETHUSDT": {"start": "2024-01-01 00:00:00+00:00", "end": "2026-08-18 18:00:00+00:00", "post_20260601": 22681}, "SOLUSDT": {"start": "2024-01-01 00:00:00+00:00", "end": "2026-08-18 18:00:00+00:00", "post_20260601": 22681}}`.

## Todas as execucoes

|Ativo|TF|Capital|Split|Custo/lado|Inicio UTC|Fim exclusivo UTC|Trades|Por dia|PF net|Bruto|Liquido|Exp/trade|Win %|DD %|Minutos|MFE inferior %|MAE inferior %|Taxas|Spread|Slippage|Rejeicoes|Falha saida|Sem melhores3|
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
|ETHUSDT|15min|28.000000|DEV|0.001300|2025-06-03 07:00:00+00:00|2026-01-06 00:00:00+00:00|78|0.359931|0.267946|0.057847|-1.568623|-0.020111|42.307692|5.845104|89.615385|0.375900|-0.466251|1.251131|0.125113|0.250226|0|0|-1.712307|
|ETHUSDT|15min|37.000000|DEV|0.001300|2025-06-03 07:00:00+00:00|2026-01-06 00:00:00+00:00|78|0.359931|0.263643|0.048532|-2.111708|-0.027073|42.307692|5.951731|89.615385|0.375900|-0.466251|1.661723|0.166172|0.332345|0|0|-2.300340|
|ETHUSDT|15min|28.000000|VALIDATION|0.001300|2026-01-06 00:00:00+00:00|2026-03-20 00:00:00+00:00|24|0.328767|0.143843|-0.663741|-1.168274|-0.048678|33.333333|4.351911|90.625000|0.423665|-0.647311|0.388102|0.038810|0.077620|0|0|-1.287066|
|ETHUSDT|15min|37.000000|VALIDATION|0.001300|2026-01-06 00:00:00+00:00|2026-03-20 00:00:00+00:00|24|0.328767|0.143632|-0.880979|-1.548889|-0.064537|33.333333|4.364859|90.625000|0.423665|-0.647311|0.513777|0.051378|0.102755|0|0|-1.706476|
|ETHUSDT|15min|28.000000|OOS|0.001300|2026-03-20 00:00:00+00:00|2026-06-01 00:00:00+00:00|25|0.342466|0.088388|0.003557|-0.528152|-0.021126|24.000000|1.980133|103.800000|0.299054|-0.345496|0.409007|0.040901|0.081801|0|0|-0.571306|
|ETHUSDT|15min|28.000000|OOS|0.001900|2026-03-20 00:00:00+00:00|2026-06-01 00:00:00+00:00|25|0.342466|0.025213|0.003919|-0.770525|-0.030821|4.000000|2.845697|103.800000|0.299054|-0.345496|0.407602|0.040760|0.326082|0|0|-0.784121|
|ETHUSDT|15min|37.000000|OOS|0.001300|2026-03-20 00:00:00+00:00|2026-06-01 00:00:00+00:00|25|0.342466|0.088565|0.005744|-0.701051|-0.028042|24.000000|1.988863|103.800000|0.299054|-0.345496|0.543688|0.054369|0.108738|0|0|-0.758335|
|ETHUSDT|15min|37.000000|OOS|0.001900|2026-03-20 00:00:00+00:00|2026-06-01 00:00:00+00:00|25|0.342466|0.025259|0.002595|-1.025435|-0.041017|4.000000|2.865522|103.800000|0.299054|-0.345496|0.541068|0.054107|0.432855|0|0|-1.043588|
|ETHUSDT|1h|28.000000|DEV|0.001300|2025-06-10 04:00:00+00:00|2026-01-06 00:00:00+00:00|12|0.057188|1.098971|0.292844|0.037695|0.003141|58.333333|1.355875|440.000000|0.773582|-0.816233|0.196268|0.019627|0.039254|0|0|-0.258628|
|ETHUSDT|1h|37.000000|DEV|0.001300|2025-06-10 04:00:00+00:00|2026-01-06 00:00:00+00:00|12|0.057188|1.108197|0.394700|0.054826|0.004569|58.333333|1.351757|440.000000|0.773582|-0.816233|0.261441|0.026144|0.052288|0|0|-0.343160|
|ETHUSDT|1h|28.000000|VALIDATION|0.001300|2026-01-06 00:00:00+00:00|2026-03-20 00:00:00+00:00|2|0.027397|0.635726|-0.017121|-0.060237|-0.030119|50.000000|0.895697|390.000000|1.596613|-1.586699|0.033166|0.003317|0.006633|0|0|0.000000|
|ETHUSDT|1h|37.000000|VALIDATION|0.001300|2026-01-06 00:00:00+00:00|2026-03-20 00:00:00+00:00|2|0.027397|0.648191|-0.019141|-0.076076|-0.038038|50.000000|0.892307|390.000000|1.596613|-1.586699|0.043796|0.004380|0.008759|0|0|0.000000|
|ETHUSDT|1h|28.000000|OOS|0.001300|2026-03-20 00:00:00+00:00|2026-06-01 00:00:00+00:00|3|0.041096|1.605192|0.072460|0.007939|0.002646|33.333333|0.353781|220.000000|0.680698|-0.855266|0.049632|0.004963|0.009926|0|0|0.000000|
|ETHUSDT|1h|28.000000|OOS|0.001900|2026-03-20 00:00:00+00:00|2026-06-01 00:00:00+00:00|3|0.041096|0.336962|0.072460|-0.021840|-0.007280|33.333333|0.388700|220.000000|0.680698|-0.855266|0.049632|0.004963|0.039705|0|0|0.000000|
|ETHUSDT|1h|37.000000|OOS|0.001300|2026-03-20 00:00:00+00:00|2026-06-01 00:00:00+00:00|3|0.041096|1.576293|0.095938|0.010118|0.003373|33.333333|0.359518|220.000000|0.680698|-0.855266|0.066016|0.006602|0.013203|0|0|0.000000|
|ETHUSDT|1h|37.000000|OOS|0.001900|2026-03-20 00:00:00+00:00|2026-06-01 00:00:00+00:00|3|0.041096|0.330943|0.095938|-0.029492|-0.009831|33.333333|0.395003|220.000000|0.680698|-0.855266|0.066016|0.006602|0.052813|0|0|0.000000|
|SOLUSDT|15min|28.000000|DEV|0.001300|2025-06-03 07:00:00+00:00|2026-01-06 00:00:00+00:00|77|0.355316|0.302014|-0.670114|-2.261974|-0.029376|46.753247|8.270104|97.792208|0.564242|-0.610699|1.224508|0.122451|0.244902|0|0|-2.509865|
|SOLUSDT|15min|37.000000|DEV|0.001300|2025-06-03 07:00:00+00:00|2026-01-06 00:00:00+00:00|77|0.355316|0.303305|-0.879183|-2.988224|-0.038808|46.753247|8.269316|97.792208|0.564242|-0.610699|1.622339|0.162234|0.324468|0|0|-3.319978|
|SOLUSDT|15min|28.000000|VALIDATION|0.001300|2026-01-06 00:00:00+00:00|2026-03-20 00:00:00+00:00|28|0.383562|0.534015|0.189364|-0.413298|-0.014761|46.428571|2.215390|91.071429|0.512461|-0.509963|0.463586|0.046359|0.092717|0|0|-0.662762|
|SOLUSDT|15min|37.000000|VALIDATION|0.001300|2026-01-06 00:00:00+00:00|2026-03-20 00:00:00+00:00|28|0.383562|0.534388|0.250144|-0.546429|-0.019515|46.428571|2.218389|91.071429|0.512461|-0.509963|0.612748|0.061275|0.122550|0|0|-0.877605|
|SOLUSDT|15min|28.000000|OOS|0.001300|2026-03-20 00:00:00+00:00|2026-06-01 00:00:00+00:00|25|0.342466|0.178564|-0.097758|-0.633805|-0.025352|36.000000|2.263588|103.200000|0.304849|-0.437033|0.412343|0.041234|0.082469|0|0|-0.724913|
|SOLUSDT|15min|28.000000|OOS|0.001900|2026-03-20 00:00:00+00:00|2026-06-01 00:00:00+00:00|25|0.342466|0.074118|-0.097973|-0.879110|-0.035164|24.000000|3.139680|103.200000|0.304849|-0.437033|0.411125|0.041112|0.328900|0|0|-0.940400|
|SOLUSDT|15min|37.000000|OOS|0.001300|2026-03-20 00:00:00+00:00|2026-06-01 00:00:00+00:00|25|0.342466|0.179291|-0.127133|-0.836436|-0.033457|36.000000|2.260637|103.200000|0.304849|-0.437033|0.545618|0.054562|0.109124|0|0|-0.957192|
|SOLUSDT|15min|37.000000|OOS|0.001900|2026-03-20 00:00:00+00:00|2026-06-01 00:00:00+00:00|25|0.342466|0.074062|-0.128409|-1.161390|-0.046456|24.000000|3.138891|103.200000|0.304849|-0.437033|0.543674|0.054367|0.434939|0|0|-1.242298|
|SOLUSDT|1h|28.000000|DEV|0.001300|2025-06-10 04:00:00+00:00|2026-01-06 00:00:00+00:00|17|0.081017|0.478450|-0.405036|-0.761790|-0.044811|52.941176|3.944046|455.294118|1.000434|-1.275549|0.274426|0.027443|0.054885|0|0|-1.072888|
|SOLUSDT|1h|37.000000|DEV|0.001300|2025-06-10 04:00:00+00:00|2026-01-06 00:00:00+00:00|17|0.081017|0.476344|-0.543603|-1.015638|-0.059743|52.941176|3.964219|455.294118|1.000434|-1.275549|0.363104|0.036310|0.072621|0|0|-1.426089|
|SOLUSDT|1h|28.000000|VALIDATION|0.001300|2026-01-06 00:00:00+00:00|2026-03-20 00:00:00+00:00|4|0.054795|0.852469|0.062780|-0.023647|-0.005912|50.000000|0.569670|660.000000|0.644864|-0.871396|0.066482|0.006648|0.013296|0|0|-0.135273|
|SOLUSDT|1h|37.000000|VALIDATION|0.001300|2026-01-06 00:00:00+00:00|2026-03-20 00:00:00+00:00|4|0.054795|0.856782|0.084259|-0.030329|-0.007582|50.000000|0.569551|660.000000|0.644864|-0.871396|0.088144|0.008814|0.017629|0|0|-0.178561|
|SOLUSDT|1h|28.000000|OOS|0.001300|2026-03-20 00:00:00+00:00|2026-06-01 00:00:00+00:00|4|0.054795|0.463657|0.002111|-0.084555|-0.021139|50.000000|0.857751|420.000000|0.660939|-0.999633|0.066666|0.006667|0.013333|0|0|-0.156136|
|SOLUSDT|1h|28.000000|OOS|0.001900|2026-03-20 00:00:00+00:00|2026-06-01 00:00:00+00:00|4|0.054795|0.298679|0.002111|-0.124555|-0.031139|50.000000|0.964587|420.000000|0.660939|-0.999633|0.066666|0.006667|0.053333|0|0|-0.166044|
|SOLUSDT|1h|37.000000|OOS|0.001300|2026-03-20 00:00:00+00:00|2026-06-01 00:00:00+00:00|4|0.054795|0.463159|0.002446|-0.112245|-0.028061|50.000000|0.857858|420.000000|0.660939|-0.999633|0.088224|0.008822|0.017645|0|0|-0.207086|
|SOLUSDT|1h|37.000000|OOS|0.001900|2026-03-20 00:00:00+00:00|2026-06-01 00:00:00+00:00|4|0.054795|0.298486|0.002446|-0.165179|-0.041295|50.000000|0.964965|420.000000|0.660939|-0.999633|0.088224|0.008822|0.070579|0|0|-0.220227|

DD marcado a fechamento, com custo estimado de liquidacao, nao extremo intrabar. MFE e MAE sao limites inferiores em magnitude: candles integralmente anteriores a saida e endpoints; excluem candle ambiguo de saida, inclusive horizonte. Nao representam excursao exata nem potencial capturavel. Trades, horarios, motivos e custos auditaveis em results.json.

## Regimes de entrada — OOS base, 37 USDT

- ETHUSDT 15min: `{"above_SMA200": {"trades": 15, "net": -0.2306988265584705, "pf": 0.21976121085761272}, "below_rising_SMA200": {"trades": 10, "net": -0.47035169418286443, "pf": 0.006639402330019327}}`.
- ETHUSDT 1h: `{"above_SMA200": {"trades": 2, "net": 0.018336435599998813, "pf": 2.963688181435119}, "below_rising_SMA200": {"trades": 1, "net": -0.008218751999999125, "pf": 0.0}}`.
- SOLUSDT 15min: `{"above_SMA200": {"trades": 20, "net": -0.7718218819172888, "pf": 0.13271556521180386}, "below_rising_SMA200": {"trades": 5, "net": -0.06461385349860362, "pf": 0.5000206777652267}}`.
- SOLUSDT 1h: `{"above_SMA200": {"trades": 2, "net": -0.20908371756044447, "pf": 0.0}, "below_rising_SMA200": {"trades": 2, "net": 0.09683906200000165, "pf": null}}`.

Regimes definidos causalmente pelo preco/SMA200 e inclinacao da SMA; baixa persistente excluida antes de avaliar resultados. Nao selecionar retrospectivamente o grupo vencedor.

## Comparacao 15m versus 1h e decisao

15m gera mais operacoes, mas perde liquido nos dois ativos: ETH fica praticamente no zero bruto (+0,00574 USDT com37), enquanto SOL ja perde antes de custos (?0,12713 USDT). 1h reduz frequencia e atrito; ETH tem apenas 3 trades OOS e lucro de cerca de um centavo com37 USDT, que vira perda sob estresse; SOL tambem perde. Nenhum OOS chega ao minimo de30 trades. Aumentar de28 para37 amplia exposicao e perdas monetarias sem resolver expectativa. Os filtros permitem os tickets simulados; isso nao estabelece viabilidade economica nem acesso ao saldo de posicoes existentes. Os cenarios usam carteiras hipoteticas livres, sem ativos de ETH3080/BNB3081.

Criterios fixos: todos splits e estresse positivos, >=30 trades OOS, resultado positivo removendo melhores3, nenhuma falha de saida e evidencia independente para promocao. Todos rejeitados. Nao se afirma ausencia universal de reversao: rejeita-se esta regra neste modelo de custos/amostra. Sem p-valores ou alegacao de superioridade estatistica.

## Comparacao com pesquisas anteriores

Pullback v1, OOS base15m com37 USDT: ETH67 trades, PF0,6151, net−1,3625; SOL89 trades, PF0,4147, net−2,7778 (optimization/results/pullback_short_term.md). Reversao tem25 trades por ativo e perdas menores em dinheiro, mas menos exposicao/frequencia; isso nao demonstra superioridade. Periodo geral coincide, warmup e regras diferem; comparacao descritiva, sem combinar trades ou amostras. Pullback nao avaliou1h na matriz principal.

Donchian (research/donchian_regime_20261017): resultados principais usam1000 USDT e dimensionamento distinto; teste pequeno de28 USDT teve zero operacoes por bloqueio de lote/notional nas combinacoes ETH/SOL15m/1h. Nao ha resultado equivalente37 USDT nessa tabela. Execucao antiga ignorava toques somente intrabar e podia favorecer gaps; auditoria posterior confirmou limitacoes. Nao comparar PnL absoluto nem PF como competicao controlada. Nenhuma dessas referencias comprova edge executavel.

## Referencias

[Kitron e Wengrowicz2026](https://arxiv.org/abs/2608.21888) mede reversao direcional em15min, mas reporta edge bruto pequeno frente a custos spot; nao valida esta regra Bollinger. [Bollinger Bands under Varying Market Regimes](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5775962): acesso bloqueado403 nesta sessao; conteudo nao verificado e nenhuma conclusao atribuida. Referencias motivam hipotese, nao rentabilidade da conta.

## Arquivos e verificacoes

Criados apenas research/mean_reversion_spot.py (reproducao e testes permanentes), esta pasta/protocol.json (regras anteriores aos resultados), results.json (metricas, fills, qualidade e hashes) e REPORT.md. Preservados fontes e alteracoes preexistentes, RiskManager/PositionSizer, motor, LIVE, .env e dados. O pytest atualizou o arquivo preexistente .coverage como artefato de verificacao; nao foi removido. Nenhum temporario, migration, executor, ordem ou atualizacao de banco. Processo cientifico bloqueia rede/subprocessos e escrita fora desta pasta; uma CPU, prioridade Idle. Hashes de fontes protegidas e continuidade dos processos conferidos.

Testes embutidos: stop no candle da entrada, gap, media no proximo open, timeout20, veto de gap acima da media, concorrencia, identidades contabeis; 48 testes pytest de indicadores, risco e short_term passaram; prefixo e perturbacao de futuro conferidos nos quatro datasets; integridade OHLC e calendario e contabilidade nas32 execucoes. Comando de regressao: python -B research/mean_reversion_spot.py --self-test. Comando de reproducao completa: python -B research/mean_reversion_spot.py.

Proxima acao: encerrar esta hipotese e preservar periodo reservado; nao otimizar indicadores ou criar segunda variante. Se houver pesquisa futura, formular hipotese independente e protocolo prospectivo antes de acessar holdout. Sem aptidao LIVE; bloqueios operacionais existentes nao foram resolvidos ou reavaliados nesta tarefa.
