# Painel de monitoramento e diagnóstico — etapa final (02/11/2026)

Correção de 03/11/2026: o pytest inicializava o logger de aplicação no diretório operacional,
misturando cenários simulados ao histórico exibido. `tests/conftest.py` agora redireciona a
configuração de logging do processo de testes para um diretório temporário antes de importar
as estratégias. A configuração operacional e o .env permanecem intactos.
O painel agrupa erros por categoria sanitizada, informa quantidade e primeiro/último registro,
e identifica o log compartilhado como histórico de procedência não comprovada. Esses registros
não comprovam falha atual ou ordens reais; o log original foi preservado, sem exclusão de linhas.

O frontend existente foi mantido: React 18, Vite, TypeScript, Material UI e React Query.
A API existente permanece FastAPI, com autenticação JWT. Nenhum segundo frontend foi criado.

## Uso atual em standby

Abra http://127.0.0.1:5173/ e entre com a conta admin já configurada.
Se apenas o dashboard estiver desligado, execute na raiz:

```powershell
.\scripts\start_live_dashboard.ps1
```

Esse launcher existente abre somente backend/API e frontend. Não inicia worker LIVE nem daemon.
Nenhum processo foi iniciado ou reiniciado durante esta entrega. Processos já carregados não recebem
as alterações Python automaticamente: esta tarefa preserva as instâncias existentes.
A instrumentação ficará disponível em uma futura execução autorizada do worker; não o inicie apenas para obter indicadores.
Não é necessário worker ativo para consultar histórico, posições, candles ou diagnósticos já persistidos.

O painel tem cinco abas:

- **Visão Geral:** fontes, saldo confiável, capital comprometido, OPEN/DUST/legado, alertas com origem e horário de detecção, reconciliação MySQL/JSON e bloqueios persistidos.
- **Mercado e Candles:** seleção entre contextos presentes no banco, inventário, primeiro/último candle, OHLCV, abertura e fechamento previsto, estado temporal, defasagem e gaps na amostra recente.
- **Diagnóstico do Motor:** última avaliação real instrumentada, comparações numéricas de entrada/saída, sinal, posição na avaliação, regime, SMA, diferença da SMA e ADX. Linha do tempo com avaliações e eventos financeiros persistidos.
- **Operações e Posições:** histórico existente de OPEN/CLOSED/DUST e ordens/fills, custos e comissões, com filtros.
- **Serviços e Logs:** estado de worker/daemon, PID, início, última atividade e erros disponíveis; último relatório histórico de sincronização por símbolo/timeframe.

A interface não oferece controles para iniciar, reiniciar ou encerrar serviços. O componente anterior
PlatformControls não é montado. As instruções antigas de retomada abaixo são registro histórico.
O endpoint legado de início de processos não foi modificado nesta etapa e não é chamado pela interface.

RUNNING exige processo único e atividade recente; STOPPED indica ausência na descoberta; STALE indica atividade antiga;
ERROR indica duplicidade; UNKNOWN indica evidência insuficiente. BLOCKED sinaliza fences persistidos de saída/encerramento.
STANDBY não é inferido pelo frontend: não há configuração explícita desse estado no backend atual.
Processo com PID e sem atividade confiável permanece UNKNOWN. Logs genéricos da exchange não comprovam saúde do worker.
API respondendo e conexão MySQL são apresentados separadamente da saúde dos processos.

## Endpoints e fontes

Reutilizados: `GET /api/v1/dashboard`, `/live/overview`, `/live/history`, `/live/brl-quote`.
Novos, autenticados e somente leitura:

- `GET /api/v1/live/market?symbol=BNB%2FUSDT&timeframe=4h`
- `GET /api/v1/live/engine?symbol=BNB%2FUSDT&timeframe=4h&strategy=Sma200RegimeGated`
- `GET /api/v1/live/services`

Candles vêm de consultas SELECT em transação READ ONLY. Inventário e contextos são cacheados por 5 minutos;
o detalhe lê no máximo 2.000 candles do contexto pelo índice existente. Gaps se referem apenas a essa amostra.
`created_at` identifica inserção no banco, não confirmação de atualização pela exchange.
O fechamento previsto é abertura + duração UTC; o estado temporal não prova finalização pela exchange.
Não há percentual artificial de download. O relatório existente `market_data_daemon_latest.json` fornece atividade real histórica.
Erros brutos e credenciais não são publicados.

## Instrumentação do motor

`monitoring/live_diagnostics.py` observa o DataFrame já calculado e o resultado já produzido no ciclo de
`execution/live_trading_service.py`. Não chama calculate/entry_signal/exit_signal novamente.
Registra os valores SMA/ADX e parâmetros usados, comparações, candle, timestamp UTC, preço, sinal e estado da posição.
Entrada Sma200RegimeGated: close > SMA, SMA crescente no lookback configurado, ADX >= limite configurado.
Saída da estratégia: regime_bull falso; no worker, stop loss e take profit são avaliados antes da saída da estratégia.
Os resultados são persistidos atomicamente em `optimization/results/live_engine_diagnostics.json`, até 200 avaliações globais.
Falha de telemetria é isolada e não altera resultado, ordens ou continuidade do ciclo.
A API apenas lê esse arquivo. A ausência inicial aparece como indisponível. Avaliações antigas sempre exibem horário e aviso histórico;
um sinal registrado não comprova ordem enviada, liberada ou executada. A timeline financeira mantém status e origem persistidos.

## Limitações reais

Não há heartbeat dedicado de worker/daemon. Atividade de log/relatório é evidência limitada.
Não são reconstruídos indicadores ou eventos anteriores à instrumentação. Não há métricas persistidas suficientes para
volatilidade/movimento recente nem marcação a mercado inequívoca para PnL não realizado.
Não existe progresso percentual total de download. Contadores de falhas/tentativas do daemon são acumulados da execução registrada.
Reconciliação exibida compara o estado local e MySQL; não substitui auditoria completa de ownership na exchange.
O horário do alerta é o da detecção na consulta; não se inventa o timestamp original de uma inconsistência.

Polling: 30 segundos na aba ativa, cotação BRL a cada 60 segundos; inventário em cache por 5 minutos.
Falha de API mantém aviso explícito sobre dados históricos. As abas independentes continuam acessíveis se a visão geral falhar.
UTC é preservado no backend e Brasília (UTC-03) é indicado na apresentação. Quantidades usam até 12 casas decimais.

## Arquivos alterados e verificação

Páginas: `DashboardPage.tsx`, `LiveHistoryPage.tsx`; layout: `AppLayout.tsx`; novo componente: `OperationalPanels.tsx`;
formatação/tipos: `frontend/src/api/live.ts`. Backend: `live_monitor.py`, `live_routes.py`;
instrumentação: `monitoring/live_diagnostics.py` e dois pontos de observação em `live_trading_service.py`.
Testes: `tests/test_live_dashboard.py`, incluindo mocks offline de rede, banco e processos.

Build local: `$env:VITE_LIVE_MONITOR_ONLY='1'; npm.cmd --prefix frontend run build`.
Regressão segura: dashboard, ciclo LIVE, serviço LIVE, CLI LIVE, controles existentes e contabilidade manual, usando fixtures.
A checagem visual pelo navegador integrado ficou indisponível por falha de permissão do sandbox Windows;
responsividade e polling foram revisados no código, sem validação visual/interação automatizada nesta sessão.
O verificador existente `verify_live_dashboard.py` foi atualizado para o monitoramento e não exige serviços ativos ou saldos fixos;
não foi executado nesta sessão. A validação visual permanece pendente.

Resultados: build TypeScript/Vite aprovado; regressão com 158 testes aprovados e 10 ignorados;
após os testes adicionais de eventos e bloqueios, os 38 testes de dashboard passaram.
Sete asserções executadas sobre as funções reais de formatação do frontend passaram (Brasília, pequenos valores e indisponibilidade).

Nenhuma regra de estratégia, RiskManager, PositionSizer ou envio de ordens foi modificada.
Nenhum backtest, holdout, operação financeira, migração produtiva, alteração de .env LIVE ou escrita no inventário/trades foi realizada.
Os trades 3080 e 3081 permanecem preservados.

---

# Registro anterior do dashboard (referência histórica)
# Dashboard LIVE local - monitoramento e inicializacao controlada

Frontend aproveitado: `frontend/`, React 18 + Vite + TypeScript + Material UI + React Query.
Backend aproveitado: FastAPI `webapi.app:app`, autenticação JWT e credenciais de acesso existentes.
Não iniciar outra arquitetura ou os mocks para monitorar a conta LIVE.

## Abrir e iniciar

Abra **http://127.0.0.1:5173/**. Use o usuário/senha da API já configurados.
Use somente `admin`, com a senha configurada em `API_PASSWORD` (padrão local: `admin`).
Isso é somente para localhost; não exponha essas credenciais padrão na rede.

```powershell
Set-Location 'D:\xampp\htdocs\crypto'
.\scripts\start_live_dashboard.ps1
```

O script abre duas janelas PowerShell externas e verifica portas antes de iniciar:
- Backend: `127.0.0.1:8000`, com `API_DASHBOARD_READONLY=1`, sem bootstrap/migração.
- Frontend: `127.0.0.1:5173`, com `VITE_LIVE_MONITOR_ONLY=1`; proxy local `/api` para a API.

Para iniciar apenas uma parte, use `-Component Backend` ou `-Component Frontend`.
Para parar apenas o dashboard, pressione **Ctrl+C nas janelas “Crypto Dashboard - Backend” e “Crypto Dashboard - Frontend”**.
Não use as janelas do worker LIVE nem do market-data daemon. Não é necessário reiniciar o bot.
O script não para nenhum serviço existente. Porta ocupada por outro serviço bloqueia o lançamento.

Comandos equivalentes (cada um em sua janela externa):

```powershell
# Backend, na raiz
$env:API_DASHBOARD_READONLY='1'
C:\Python313\python.exe -B -m uvicorn webapi.app:app --host 127.0.0.1 --port 8000 --no-access-log
```

```powershell
# Frontend
Set-Location 'D:\xampp\htdocs\crypto\frontend'
$env:VITE_LIVE_MONITOR_ONLY='1'
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

## Fontes e escopo

- MySQL `trades` e `orders`, com `is_paper=0`, consultas parametrizadas SELECT e transação READ ONLY.
- Estado existente `optimization/results/live_positions.json`, apenas lido.
- Processos Python e atividade recente em `logs/application.log`; o shell pai não conta como worker/daemon.
- Binance Spot MAINNET pelo cliente isolado `BinanceSpotReadOnlyAuditClient`, apenas GET account/openOrders, sem redirecionamentos. O cliente de negociação não é utilizado. Cache de 30 segundos.
- Projeção padrão: Sma200RegimeGated v1, BNB/USDT, 4h. Histórico permite outros filtros LIVE.
- API atualiza a interface a cada 15 segundos. Cada fonte tem horário próprio. Saldo indisponível não reutiliza valor antigo como atual.
- MySQL ingere horários UTC; interface exibe Brasília. Logs operacionais são lidos como horário de Brasília.
- Custo OPEN = quantidade restante × preço de entrada. DUST é separado e não ocupa posição OPEN.
- Capital acompanhado = saldo USDT da conta + custo OPEN do contexto. Não é patrimônio marcado a mercado e não atribui ownership de depósitos USDT. BNB não rastreado e ETH legado não são incorporados ao capital do contexto.
- PnL realizado vem de `trades.pnl`, somado uma vez por trade OPEN/DUST/CLOSED; não se somam fills novamente.
- Histórico limitado aos 200 registros mais recentes por tabela/filtro. Trades usam entrada/saída; ordens usam timestamp de execução. Limpar filtros de estratégia/ativo permite consultar operações LIVE antigas.
- A tabela de ordens representa linhas/fills persistidos. Um exchange_order_id pode aparecer em vários fills.
- Candle disponível no banco não significa candle processado pelo worker. Última avaliação persistida de posição e último sinal registrado são apresentados separadamente.

## Limites explícitos

PnL não realizado e indicadores sem fonte LIVE inequívoca aparecem **Indisponível**. Não são recalculados no dashboard.
O schema atual de sinais/indicadores não separa confiavelmente PAPER/LIVE; o painel não mistura esse histórico com os sinais do worker LIVE.
Conexão Binance indica a última consulta autenticada, não uma conexão contínua.
As credenciais existentes podem ter permissão de escrita: proteção GET/SELECT é de aplicação/transação, não de credencial.

## Segurança

Modo monitor publica saude sem DSN, login JWT, consultas financeiras somente leitura e inicio de processos restrito ao admin.
Nao publica mocks, configuracao, ordens manuais, cancelamento, bootstrap ou migracao. Os controles iniciam apenas os dois comandos fixos aprovados.
API e Vite vinculados apenas a loopback, com autenticação preservada, CORS local e validação de Host.
Chaves, secrets, DATABASE_URL, conteúdo do .env e URLs assinadas não são enviados ao navegador.
Erros de fontes têm mensagens genéricas; logs brutos não são publicados.

## Validação

- Build: `$env:VITE_LIVE_MONITOR_ONLY='1'; npm.cmd --prefix frontend run build`.
- Testes `tests/test_live_dashboard.py` cobrem autenticação, ausência de escrita, SQL LIVE, separação DUST/legado, cache, falhas, horários e processos.
- Regressão inclui webapi, auditoria, CLI LIVE, ciclo LIVE, serviço, ranking e executor.
- Validação visual: `C:\Python313\python.exe -B scripts/verify_live_dashboard.py` usa Chrome headless com perfil temporário isolado; não acessa perfis pessoais. Faz login pela UI, verifica atualização automática, desktop e mobile e salva capturas em `optimization/results/live_dashboard_*.png`.
- O navegador integrado não iniciou nesta sessão por falha de permissões do sandbox Windows; foi utilizado Chrome local isolado para a inspeção visual.

## Arquivos desta entrega

Backend: `webapi/app.py`, `webapi/live_monitor.py`, `webapi/live_routes.py`, `webapi/routers.py`.
Frontend: `frontend/vite.config.ts`, `frontend/src/App.tsx`, `frontend/src/api/client.ts`, `frontend/src/api/live.ts`,
`frontend/src/components/MetricGrid.tsx`, `frontend/src/components/SimpleTable.tsx`, `frontend/src/layout/AppLayout.tsx`,
`frontend/src/pages/DashboardPage.tsx`, `frontend/src/pages/LiveHistoryPage.tsx`, `frontend/src/pages/LoginPage.tsx`, `frontend/src/styles.css`.
Validação/operação: `tests/test_live_dashboard.py`, `scripts/start_live_dashboard.ps1`, `scripts/verify_live_dashboard.py`, este documento.

A duplicação preexistente das rotas de observabilidade HTTP/WebSocket foi removida, preservando o contrato completo e corrigindo a verificação JWT do WebSocket legado. Essas rotas legadas não são montadas no modo monitor.

## Valores em reais

O painel apresenta o saldo USDT da carteira (livre + bloqueado) em R$ e o equivalente do PnL realizado em R$.
A cotação é do mercado público Binance USDT/BRL, via GET fixo `/api/v3/ticker/price?symbol=USDTBRL`, sem credenciais.
A API autenticada expõe `/api/v1/live/brl-quote`, com cache de 60 segundos, origem e horário da consulta.
A conversão serve apenas para apresentação. Não altera valores USDT, contabilidade, estratégia ou dimensionamento.
O equivalente do prejuízo usa a cotação atual, não o câmbio histórico da execução. Outros ativos e DUST permanecem separados.
Se a cotação falhar, os valores convertidos ficam indisponíveis; não se reutiliza uma cotação vencida como atual.

## Custos por transação

O histórico mostra o valor executado de cada fill (quantidade efetivamente executada × preço),
a comissão original e equivalente USDT/R$, a cotação registrada da comissão e a origem dessa informação.
Para compra, apresenta custo equivalente incluindo comissão; para venda, recebimento equivalente descontando comissão.
Comissões pagas em BNB são equivalentes econômicos, não um débito/crédito adicional em USDT.
A tarifa separada de conversão BRL/USDT não consta nos registros existentes: aparece como não registrada, nunca como zero.
A cotação usada para expressar valores em R$ é a atual. A cotação persistida para converter a comissão para USDT é histórica e aparece em coluna própria.
Cada linha é um fill: um order ID pode ter várias parcelas. O total de comissões no card soma apenas os fills exibidos, sinalizando valores faltantes; não é somado de novo ao PnL ou às taxas do trade.
Implementação de apresentação em `webapi/transaction_costs.py`, sem alteração da contabilidade financeira.

## Retomada após reiniciar o Windows

1. Crie um atalho para `D:\xampp\htdocs\crypto\iniciar_dashboard.bat` (botão direito → Enviar para → Área de trabalho).
2. Dê dois cliques no atalho. O launcher inicia/reutiliza apenas backend e frontend, espera localhost responder e abre o navegador padrão.
3. Entre com o único usuário `admin`, usando a senha existente em `API_PASSWORD` (padrão local: `admin`).
4. No bloco **Retomar a plataforma**, clique **Iniciar download de candles**. Aguarde aparecer o PID e a atividade recente do daemon.
5. Clique **Iniciar worker LIVE**, confira o comando e marque a autorização de ordens reais. Clique **Auditar e iniciar LIVE**.
6. Se a auditoria bloquear, nenhum worker novo é iniciado. O motivo aparece no painel; não há reparos, sinais forçados ou rollback automático.

Os botões ficam desabilitados quando o serviço já existe, está iniciando ou o perfil não tem permissão. O LIVE também exige exatamente um daemon com atividade recente.
Não é necessário executar scripts manualmente em cada reboot. Abrir o `.bat` nunca inicia trading automaticamente.
Cada componente é iniciado em uma janela PowerShell externa própria. Para esta tarefa não foram adicionados botões para parar, matar processos ou executar ordens.

A proteção contra duplicatas usa lock na API e mutex do Windows mantido durante toda a execução de cada componente. O launch também confere os processos existentes antes de chamar Python.
Parâmetros do worker e daemon são fixos e preservam os comandos existentes; o navegador não fornece caminhos, argumentos ou comandos arbitrários.
O processo filho carrega o `.env` original, sem herdar overrides acidentais de paper/testnet/SQLite do terminal. O arquivo não é modificado.

A auditoria reutiliza o cliente isolado de quatro rotas GET e consultas MySQL SELECT/READ ONLY. Históricos maiores são divididos em janelas adjacentes de até 24h, conforme os limites Binance.
O primeiro início pelo painel cobre desde a abertura persistida do contexto BNB; os seguintes usam a última auditoria válida com sobreposição de cinco minutos. Lacunas acima de 90 dias, referência temporal inválida, intenção pendente ou divergência exigem revisão manual.
O ownership externo documentado é 0,00029385 BNB; discrepâncias bloqueiam em vez de atribuir saldo ao bot.

Em 02/11/2026, por autorização explícita do usuário, a comissão de 0,00000946 BNB da venda manual ETHUSDT de 19/10/2026 foi atribuída contabilmente à parcela externa: 0,00030331 - 0,00000946 = 0,00029385 BNB. Identificadores Binance: ordem 50637570185, fill 4449775966, execução 19/10/2026 às 13:17:46.217 UTC. Este ajuste altera somente a referência externa da auditoria; não insere outra comissão, não modifica fills, PnL, MySQL ou JSON e não comprova proveniência histórica adicional. O ownership e o estado DUST do trade 3081 permanecem integralmente preservados. O encerramento contábil do trade ETH 3080 continua pendente de procedimento produtivo seguro; a aprovação desta atribuição externa não autoriza sua importação nem a retomada LIVE com posição inconsistente.

Backup anterior ao ajuste, com SHA256 conferido: `optimization/results/bnb_external_adjustment_20261102/`, preservando os caminhos de `webapi/platform_control.py`, `docs/LIVE_DASHBOARD.md` e `tests/test_platform_control.py`. Nenhum registro de banco é modificado por este ajuste. Um backend já em execução pode conservar a constante anterior em memória; esta etapa não reinicia serviços nem inicia o worker.

`optimization/results/platform_last_audit.json` contém somente o horário da auditoria válida para cobertura futura. Não altera positions JSON, trades ou valores financeiros.

Novos arquivos: `iniciar_dashboard.bat`, `scripts/open_live_dashboard.ps1`, `scripts/run_platform_component.ps1`, `webapi/platform_control.py`, `frontend/src/components/PlatformControls.tsx`, `tests/test_platform_control.py`.


### Conta pessoal

A plataforma aceita somente o usuário `admin`, com a senha existente em `API_PASSWORD` (padrão local: `admin`). Os logins viewer/operator e suas sessões antigas são rejeitados. Todos os controles do painel ficam disponíveis ao admin; confirmação de ordens reais e auditoria de início continuam obrigatórias.
