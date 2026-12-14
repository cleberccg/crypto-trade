# CT_PROTECT_1412 — pré-registro exploratório

Registrado antes de executar ou examinar resultados desta triagem. Uma única hipótese, sem seleção de parâmetros nem novas variantes: em contas simuladas independentes de 20 USDT para SOLUSDT, XRPUSDT e LINKUSDT, dados 1d de 2023-06-01 a 2026-11-30 UTC, aquecimento dentro do período. No fechamento, manter alvo zero a menos que o fechamento do ativo e o de BTCUSDT estejam ambos estritamente acima das respectivas SMA200. Quando ambos estiverem acima, alvo = min(1, 0,8 / volatilidade anualizada do ativo), volatilidade = desvio amostral dos últimos 20 retornos diários × sqrt(365); volatilidade zero significa alvo 1. A referência 0,8 reutiliza o limiar de alta volatilidade existente em `research_platform/regimes.py`, não é otimizada. Dados insuficientes implicam alvo zero. Sinal no fechamento, execução na abertura seguinte, sem alavancagem, rebalanceamento com tolerância de 5% do patrimônio do motor existente.

Para cada ativo: cenário base e custos 2×, taxa 10 bps por lado, spread total 2 bps e slippage 3 bps por lado, latência 1 candle, seed 7; buy-and-hold com os mesmos custos e filtros, e caixa constante de 20. Informar patrimônio final marcado a mercado, drawdown máximo incluindo capital inicial, custos e rejeições registradas pelo motor. O motor não emite evento quando uma venda é arredondada para zero; a contagem não inclui esses casos de dust. Não forçar liquidação final. Filtros Spot públicos preservados são aproximações atuais, não históricos; dados e BTC precisam estar íntegros, completos, sincronizados e com hash verificado. Se qualquer insumo obrigatório faltar ou falhar, bloquear sem substituir nem usar rede.

Duplicatas: protocolos locais `QUANT_LAB_V1`, `QUANT_LAB_CONTINUACAO`, `LOTE_NOTURNO_20261213` e ciclos econômicos incluem SMA200, reversão e rotação nos ativos ou período, mas não foi localizada a regra conjunta aqui especificada. A memória PostgreSQL e relatórios não indexados não foram consultados; ausência global de duplicata não foi comprovada. Sobrevivência do universo, histórico explorado, filtros não históricos, múltiplas tentativas e ausência de validação independente impedem aprovação econômica ou operacional. Sem serviços, banco, rede, credenciais, ordens ou alteração de estratégias existentes.

## Execução offline quando os insumos completos estiverem disponíveis

Pré-requisitos: os quatro históricos devem constar nos catálogos locais e estar acessíveis nos diretórios de dados, e `docs/research/ct_protect_filtros_publicos_xrp_link.json` deve conter exclusivamente snapshots públicos completos preservados, no formato `{"filters":{"XRPUSDT":{"info": ..., "captured_at":"..."},"LINKUSDT":{"info": ..., "captured_at":"..."}}}`. O SOL usa o snapshot integral já preservado no plano intradiário. Não são aceitos os resumos parciais do ciclo 2 como filtros completos. Nenhuma aquisição de dados está implícita neste comando.

PowerShell, na raiz do projeto, com a imagem local já disponível:

```powershell
$p = (Get-Location).Path
docker run --rm --pull=never --network none --read-only --cap-drop ALL --security-opt no-new-privileges --memory 512m --cpus 0.5 --pids-limit 96 --tmpfs /tmp:rw,size=64m --entrypoint python `
  --mount "type=bind,source=$p\scripts\ct_protect_1412.py,target=/app/scripts/ct_protect_1412.py,readonly" `
  --mount "type=bind,source=$p\docs\research,target=/app/docs/research,readonly" `
  --mount "type=bind,source=$p\docs\recovery\evidence,target=/app/docs/recovery/evidence,readonly" `
  --mount "type=bind,source=$p\docs\phase2,target=/app/docs/phase2,readonly" `
  --mount "type=bind,source=$p\data\historical,target=/app/data/historical,readonly" `
  --mount "type=bind,source=$p\data\research_phase2,target=/app/data/research_phase2,readonly" `
  crypto-trade-research:local -B /app/scripts/ct_protect_1412.py `
  --filters /app/docs/research/intraday_20261213_plan.json `
  --filters /app/docs/research/ct_protect_filtros_publicos_xrp_link.json
```

O JSON aparece somente na saída padrão; o comando não cria resultados, arquivos ou serviços persistentes. Não repetir a triagem para escolher parâmetros. `file_sha256` identifica o arquivo de snapshot público, e `dataset_sha256` o hash verificado do catálogo; tempos dos snapshots são informados. O catálogo opcional da manutenção em volume não é montado: se os dados estiverem apenas nesse catálogo, é preciso disponibilizar também seu catálogo preservado de forma somente leitura no caminho esperado pelo `Lake`, sem modificar o volume.

CT_PROTECT_1412 - Execucao complementar em Docker isolado, 14/12/2026. Plano original e resultado em 5867c326, antes do apendice de comandos. Consulta somente leitura no PostgreSQL encontrou apenas SMA200 e momentum90 nestes tres ativos e forneceu current_filter_snapshot e filters_captured_at dos registros SMA200 quant_v1. Catalogos e dados montados somente leitura. Simulacao concluida, sem repetir. SOL 30.60, XRP 38.47, LINK 14.79 USDT. Rejeicoes por minimo 107/55/132. Sem validacao independente ou LIVE.
