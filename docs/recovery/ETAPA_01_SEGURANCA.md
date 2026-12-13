# Etapa 01 — Segurança Operacional

Data: 13/12/2026, America/Sao_Paulo. Escopo: S1–S6. Implementação local, sem deploy.

## Resumo executivo

Autenticação explícita e fail-closed, Argon2id, JWT estrito e revogável, limitação de login compartilhada, WebSockets autenticados por tickets e defaults restritivos implementados. Controle de processos desabilitado por padrão; quando futuramente habilitado, exige papel operacional, confirmação LIVE e digest da configuração revisada. Auditoria privada, reconciliação, mutex PowerShell e bloqueios de duplicação foram preservados.

GO para revisão/aprovação do código da Etapa 1 depende da suíte final verde registrada abaixo. NÃO constitui autorização de implantação, habilitação de LIVE ou aprovação econômica. A Etapa 2 não foi iniciada.

## Isolamento e preservação

Antes da primeira edição: Git limpo; HEAD `a9446f91`. Consulta somente leitura por Get-CimInstance não identificou Python/worker; processos Node do ambiente de ferramentas estavam presentes. Nenhum processo foi interrompido ou iniciado para operar a plataforma.

O conftest legado importa settings antes de isolar logging; testes antigos também escrevem heartbeat/diagnósticos e carregam serviços. Por isso a suíte global não foi executada na árvore operacional.

`run_security_stage1_tests.py` copia somente código/documentação rastreados, mais testes novos, para um diretório temporário. Não copia .env, bancos, secrets, logs ou optimization/results. Após inventário e hashes, limpa o ambiente herdado, desabilita dotenv, fornece banco SQLite sintético e ativa audit hooks antes dos imports da aplicação. Bloqueia leitura da árvore original, escrita fora do laboratório, bancos fora do laboratório, rede/DNS e subprocessos. A única exceção de conexão é o socketpair interno do asyncio Windows, limitado ao contexto da chamada socketpair e loopback. Nenhum servidor HTTP real é iniciado: HTTP/WebSocket usam TestClient/ASGI em memória.

Os testes usam hashes/senhas sintéticos, mocks da auditoria privada e mocks de Popen. O provisionador foi testado apenas em temporários. As bibliotecas foram instaladas em venv temporário, sem alterar o interpretador produtivo. Frontend, node_modules e build foram copiados para temporários; npm ci --ignore-scripts foi executado somente nessa cópia. Contratos do cliente usam fetch, WebSocket e storage simulados.

SHA-256 antes/depois (devem permanecer iguais):

| Artefato | SHA-256 |
|---|---|
| .env | FFDC49A4B16D05446D74B7A51525BCA724AD3165C7899AC855474F00F8A2270A |
| optimization/results/live_positions.json | 4AC327579F3D33461F014F2D5DF42E8177EE6E38E9835A7E4F60F316D01D3D1B |
| optimization/results/live_engine_diagnostics.json | 46A593FEEC76638EBF70218984F1C5D964D373BD42E3D852A1BBB2ABEE2D2C66 |
| logs/application.log | F7E7682C804B0A575FD5038B0B2591754B550EFECED38D066A6B43200A2F5727 |
| optimization/results/platform_last_audit.json | 5E932B959896FF73070386F56653149E188F0FC270F5255151D56045925736BE |

Estes hashes não contêm credenciais e não foram usados para autenticação. Não houve consulta privada à Binance, migração financeira, alteração de estratégias, parâmetros de risco ou motor de backtesting.

## Decisões e correções

### S1 — Credenciais explícitas

API_AUTH_FILE aponta para JSON privado com usuários explicitamente provisionados: papel, enabled, session_version e password_hash. Não existem contas implícitas. Senhas legadas em API_PASSWORD/API_VIEWER_PASSWORD/API_OPERATOR_PASSWORD causam erro; hashes de senhas padrão conhecidas são rejeitados na inicialização. Provisionador exige senha de pelo menos 16 caracteres e nunca recebe senha por argumento CLI nem a imprime.

Argon2id: 64 MiB, três iterações, quatro lanes, salt aleatório, hash de 32 bytes. Parâmetros mínimos/máximos do arquivo são validados. A verificação usa a biblioteca argon2-cffi; usuários inexistentes também passam pela verificação de um hash para reduzir diferenças triviais de tempo. Não há log de senha, hash ou JWT; erros de validação HTTP não ecoam inputs.

Referência: [RFC 9106](https://www.rfc-editor.org/rfc/rfc9106.html), [parâmetros argon2-cffi](https://argon2-cffi.readthedocs.io/en/stable/parameters.html).

### S2 — Política única de login

Os dois handlers delegam a login_response. Contadores por conta normalizada e origem IP ficam em SQLite exclusivo de segurança, com BEGIN IMMEDIATE, compartilháveis entre processos da mesma máquina. Janela de 15 minutos; limites de cinco falhas/conta e vinte/origem; bloqueio progressivo a partir da terceira falha, com teto de 15 minutos. Sucesso limpa somente o contador da conta, não o da origem. Registros expiram; cardinalidade tem teto conservador. Resposta 429 inclui Retry-After. Logs contêm identificadores HMAC truncados para correlação, sem nomes, IPs ou credenciais.

X-Forwarded-For é ignorado salvo se o peer pertence a API_TRUSTED_PROXIES. A cadeia é percorrida da direita para a esquerda até o primeiro peer não confiável. Wildcard não é aceito como rede. O ASGI deve receber o peer original: ambos os launchers documentados desabilitam proxy_headers do uvicorn. Não habilitar processamento duplicado de forwarded headers no servidor.

### S3 — JWT, revogação e rotação

Apenas HS256. Chave obrigatória: 32–64 bytes gerados criptograficamente, codificados em hexadecimal; formato, tamanho e diversidade mínima são verificados. Validação de formato não consegue comprovar a aleatoriedade de uma chave escolhida manualmente: usar exclusivamente o gerador do provisionador.

Claims obrigatórios: sub, role, exp, iat, nbf, jti, iss, aud, ver, epoch, store. São validados assinatura, emissor, audiência, tipos/ordem/duração das datas, identidade habilitada e papel atual. `ver` vincula a sessão ao registro completo do usuário; troca de hash, papel, enabled ou session_version invalida a sessão. `epoch` permite invalidar todas as sessões sem alterar senhas. `store` muda se o banco de segurança for recriado, evitando ressuscitar sessões revogadas pela simples remoção do arquivo.

Validade padrão de 15 minutos (permitido 1–30): reduz exposição de bearer comprometido sem exigir refresh token persistente nesta etapa. Reautenticação é necessária após expiração. Logout revoga jti persistentemente até expirar. Erro de configuração/armazenamento bloqueia acesso. O arquivo de usuários é relido nas validações; a chave é carregada no startup.

Rotação da chave: substituir por novo material aleatório e reiniciar apenas a API em uma implantação futura autorizada; nenhuma chave anterior é aceita. Todos os tokens anteriores deixam de valer. Para revogação sem restart, alterar atomicamente session_epoch ou incrementar session_version do usuário. Não restaurar backup antigo do banco de segurança sem trocar a chave/epoch: restauração pode restaurar estado de revogação antigo.

Referência: [validação explícita de claims PyJWT](https://pyjwt.readthedocs.io/en/stable/api.html).

### S4 — Todos os WebSockets

Cinco endpoints auditados: monitor, observability e, sob /mock, timeline, notifications e scheduler. Todos exigem origem exata e ticket válido ANTES de aceitar. Query strings são recusadas. O cliente solicita POST /api/v1/auth/ws-ticket com bearer por header e path; recebe ticket aleatório de 20 segundos, limitado também pela expiração do JWT. O ticket é vinculado ao caminho e origem e consumido transacionalmente uma única vez.

Handshake usa subprotocols `cryptotrade.v1` e `ticket.<ticket>`; servidor seleciona apenas cryptotrade.v1. Nenhum JWT persistente aparece em URL ou subprotocol. O store privado guarda temporariamente a associação ticket/sessão; exige ACL restritiva. Revogação, expiração e configuração são revalidadas antes de cada payload, em intervalos de aproximadamente 2–3 segundos, sujeitos à carga. Falha fecha com código 1008. Frontend encerra autenticação local ao receber esse código.

Cliente mantém bearer em sessionStorage e remove o legado de localStorage. Logout chama o endpoint de revogação antes de limpar storage. Isso reduz persistência, mas não elimina risco de XSS; sessionStorage continua acessível ao JavaScript da origem.

### S5 — Exposição e dados simulados

APP_ENV ausente assume produção para a API. CORS exige origens explícitas, sem wildcard; HTTP só é permitido para origens loopback. TrustedHost é aplicado aos dois modos. Bind padrão 127.0.0.1; bind externo no entrypoint exige API_ALLOW_EXTERNAL_BIND=1. Proxies externos requerem HTTPS, hosts/origens explícitos e implantação separadamente aprovada. `uvicorn` chamado manualmente pode contornar a política do entrypoint; usar os comandos documentados.

Mocks exigem APP_ENV=development e API_ENABLE_MOCK_ROUTES=1; combinar mocks com produção impede startup. São montados exclusivamente em /api/v1/mock. Placeholders vazios de jobs/notifications/research/scanner foram removidos do namespace operacional. Respostas mock levam X-CryptoTrade-Data-Source: SIMULATED; demais levam OPERATIONAL (origem operacional, não garantia de que todos os registros do banco sejam trades reais). Cache-Control: no-store e nosniff são aplicados.

Para demonstração explícita, frontend usa VITE_SIMULATED_DATA=1: seções mock são redirecionadas ao namespace separado e há indicação visual SIMULADOS. Não usar essa flag no build produtivo. O monitor LIVE continua com sua projeção existente. Não foi feito deploy de nenhum dos modos.

### S6 — Inicialização LIVE

read-only pode monitorar, mas recebe 403 para startup. operator/administrator são contas explícitas; papel enviado pelo cliente não concede acesso. API_ENABLE_PROCESS_CONTROL ausente/0 bloqueia ambos os componentes ANTES de auditoria privada ou lançamento. Nenhuma configuração produtiva foi habilitada nesta etapa.

Quando futuramente habilitado, status fornece digest HMAC de .env, comandos e módulos relevantes de execução/risco/estratégia. O frontend congela o digest ao abrir a confirmação LIVE. Servidor compara o digest antes e depois da auditoria e imediatamente antes do Popen. A sessão também é revalidada depois da auditoria. PowerShell verifica SHA-256 do .env dentro do mutex antes de chamar o worker. O child herda somente variáveis essenciais do sistema; parâmetros financeiros vêm do .env auditado, sem overrides inesperados do ambiente da API.

Preservados: confirmação estrita de ordens reais, estratégia/símbolo/timeframe aprovados, auditoria GET-only, MySQL/JSON reconciliation, pendências, daemon recente, detecção de processos existentes, mutex PowerShell e ausência de retry automático de launch.

## Provisionamento e migração — NÃO executados em produção

1. Em ambiente de implantação separado e aprovado, instalar a dependência argon2-cffi do requirements.txt. Não alterar dependências do worker como efeito colateral.
2. Criar diretório privado fora do repositório, por exemplo C:\CryptoTradePrivate\api-security. Restringir ACL à identidade do serviço da API e administradores responsáveis; remover herança de leitura para usuários comuns. No Windows, mode 0600 do Python NÃO substitui ACL. Não executar os próximos passos sem essa proteção.
3. Provisionar conta somente leitura para uso normal, pelo prompt seguro:

```powershell
python -B scripts/provision_api_security.py --directory C:\CryptoTradePrivate\api-security --username monitor --role read-only
```

4. Provisionar conta operacional distinta apenas quando autorizada, usando o mesmo diretório. O script atualiza somente o usuário informado e incrementa sua versão; não imprime hashes ou segredos. users.json e jwt.key permanecem privados, nunca no Git.
5. Configurar no ambiente do processo/serviço da API (não no .env financeiro):

```powershell
$env:API_AUTH_FILE='C:\CryptoTradePrivate\api-security\users.json'
$env:API_SECURITY_STATE_PATH='C:\CryptoTradePrivate\api-security\sessions.sqlite3'
$env:API_JWT_SECRET=(Get-Content -Raw C:\CryptoTradePrivate\api-security\jwt.key).Trim()
$env:API_JWT_EXPIRE_MINUTES='15'
$env:API_DASHBOARD_READONLY='1'
$env:APP_ENV='production'
$env:API_ENABLE_PROCESS_CONTROL='0'
$env:API_ENABLE_MOCK_ROUTES='0'
$env:API_ALLOWED_HOSTS='localhost,127.0.0.1,::1'
$env:API_CORS_ORIGINS='http://localhost:5173,http://127.0.0.1:5173'
$env:API_TRUSTED_PROXIES=''
```

6. Remover variáveis legadas de senha em texto claro do ambiente da API. Nenhuma credencial atual é convertida automaticamente; escolher senhas novas. Não usar transcrição de terminal nem imprimir as variáveis. JWT e sessões legados serão rejeitados.
7. Validar startup da API e login em staging, com controle desabilitado. Só depois submeter implantação e eventual habilitação de controle a aprovação separada. Esta entrega não executa esses comandos nem reinicia a API/worker.

API não importa dotenv para obter credenciais. Configuração ausente impede startup, deliberadamente. A instalação atual não foi provisionada: tentar iniciar a API sem migração deve falhar.

## Testes e reprodução

Executar apenas por meio do harness, usando venv dedicado com dependências de teste instaladas:

```powershell
<python-do-venv-isolado> -I -B scripts/run_security_stage1_tests.py
```

Não executar pytest na árvore produtiva. O harness cria uma cópia nova em cada execução e imprime SECURITY_LAB e TEST_EXIT_CODE. Artefatos de evidência/result.json ficam no temporário; não contêm credenciais produtivas. Bloqueios de rede/processo/arquivo provocados pelos testes negativos são esperados.

Cobertura obrigatória: ausência de configuração, defaults, chave inválida, senha incorreta, JWT adulterado/expirado/revogado/sem cada claim, limitação por conta/origem, proxies, todos os sockets sem autenticação/origem válida, revogação em todos os sockets e expiração em conexão existente, tickets expirados/reutilizados, mocks em produção, read-only no startup, digest divergente/mudança durante auditoria, revogação durante auditoria, concorrência, duplicação/daemon/pendências e bloqueio de acesso à árvore original.

Regressões: autenticação, API completa/backtests/SQLite sintético, dashboard LIVE, saúde do night runner, endpoints mock em namespace explícito e controller. Corrigido import json ausente no handler legado de heartbeat, descoberto pela regressão; seu contrato de estado preservado.

Resultados finais e referências de linhas são registrados ao concluir a validação. Build e testes de frontend executados exclusivamente na cópia temporária; seis contratos de segurança do cliente aprovados; TypeScript e Vite aprovados, 1.799 módulos transformados.

## Riscos residuais e limites

- Esta etapa não corrige execução incerta, sizing, DUST, backtesting ou vantagem estatística. LIVE continua sem aprovação econômica.
- ACL do diretório de segurança, proteção do ambiente do serviço e TLS/proxy externo dependem de provisionamento futuro. Um administrador local capaz de editar código/segredos permanece fora da proteção da API.
- Hashes e rechecagens reduzem divergência; não tornam o filesystem imutável. Escrita concorrente privilegiada entre última verificação e leitura do worker exige ACL e gestão de mudanças.
- Limitação local persistente não substitui proteção contra DDoS externo. Limites conservadores podem bloquear usuários legítimos; banco ocupado/indisponível falha fechado.
- SQLite é destinado à mesma máquina/disco local. Não compartilhar em filesystem de rede ou entre hosts. Tickets e revogações exigem proteção do banco, journal e backups.
- Fechar uma aba remove a cópia local ao fim da sessão do navegador, mas não revoga automaticamente um JWT já furtado. Logout requer serviço disponível; indisponibilidade deixa validade residual máxima do token.
- Dependências existentes têm avisos de depreciação; atualização geral de frameworks não faz parte desta etapa.
- Nenhum teste contra endpoints privados, banco produtivo, proxy externo ou processo real foi realizado; isso é intencional e não impede validar os contratos com mocks. Smoke test de implantação depende de aprovação futura.

## Rollback

Antes de qualquer implantação futura, manter controle desabilitado. Reverter o commit desta etapa por git revert, preservando alterações posteriores; não usar reset --hard. Reverter código não deve restaurar senhas admin/admin nem segredos padrão. Se houver necessidade operacional de rollback, manter API fechada/local e sem controle até existir alternativa autenticada aprovada. Não remover estado de segurança para recuperar acesso: usar provisionamento e rotação controlados.

Não restaurar .env financeiro, posições ou banco de trades: nenhum deles foi modificado. Não iniciar/parar workers como parte do rollback desta etapa. Dependência Argon2 adicionada só deve ser removida de um venv dedicado se comprovadamente não usada por outro componente.

## Arquivos, funções e linhas

Referências da implementação desta etapa; linhas indicam o início do bloco alterado.

| Arquivo | Função/bloco | Linha |
|---|---|---:|
| webapi/security.py | allowed_origins / require_origin / client_origin | 35 / 47 / 51 |
| webapi/security.py | Security.__init__ / config / db | 74 / 120 / 137 |
| webapi/security.py | Security.authenticate / issue / decode / revoke | 153 / 192 / 199 / 220 |
| webapi/security.py | Security.ticket / redeem | 224 / 233 |
| webapi/security.py | get_current_user / require_roles / login_response | 254 / 259 / 265 |
| webapi/security.py | logout / ws_ticket / accept_socket / socket_session_valid | 276 / 280 / 286 / 300 |
| webapi/app.py | create_app e fronteiras HTTP/CORS/mocks | 13 |
| webapi/live_routes.py | login / PlatformStartRequest / platform_start | 15 / 81 / 93 |
| webapi/routers.py | login / night_runner_health / ws_monitor / ws_observability | 48 / 277 / 326 / 349 |
| webapi/mock_api_router.py | ws_timeline / ws_notifications / ws_scheduler | 273 / 294 / 315 |
| webapi/platform_control.py | _configuration_digest / status / _launch / start | 64 / 75 / 123 / 136 |
| webapi/__main__.py | bind_host / entrypoint | 6 / 15 |
| main.py | argumento --host / duas definições cmd_api | 629 / 1643 / 3527 |
| scripts/run_platform_component.ps1 | parâmetro do hash / verificação dentro do mutex | 1 / 15 |
| scripts/start_live_dashboard.ps1 | uvicorn sem processamento de proxies | 25 |
| scripts/verify_live_dashboard.py | credenciais explícitas por prompt, sem fallback | 64 |
| scripts/provision_api_security.py | provision / CLI offline | 11 / 34 |
| scripts/run_security_stage1_tests.py | cópia, sanitização, guard / execução pytest | 15 / 68 / 97 |
| scripts/test_security_frontend.cjs | contratos do cliente em VM com mocks | 1 |
| frontend/src/api/client.ts | namespace mock, storage, logout, openAuthenticatedSocket | 2 / 9 / 103 / 111 |
| frontend/src/hooks/useMonitorSocket.ts | useMonitorSocket | 12 |
| frontend/src/hooks/useObservabilitySocket.ts | useObservabilitySocket | 39 |
| frontend/src/hooks/useTimelineSocket.ts | useTimelineSocket | 11 |
| frontend/src/hooks/useNotificationsSocket.ts | useNotificationsSocket | 11 |
| frontend/src/hooks/useSchedulerSocket.ts | useSchedulerSocket | 11 |
| frontend/src/components/PlatformControls.tsx | permissão, confirmação e digest congelado | 15 |
| frontend/src/layout/AppLayout.tsx | papel real, logout e marcação SIMULADOS | 45 |
| frontend/vite.config.ts | proxy WebSocket local | 11 |
| requirements.txt | dependência Argon2id | 50 |
| .env.example | exemplos antigos removidos; nova configuração explícita | 102 / 118 |
| tests/security_stage1/conftest.py | fixtures sintéticas, guard de execução e logging isolado | 1 |
| tests/security_stage1/test_security.py | testes S1–S5, isolamento e entrypoints | 1 |
| tests/security_stage1/test_startup.py | testes S6, concorrência e revogação durante auditoria | 1 |
| tests/test_admin_auth.py | contas explícitas, papéis e sessões | 1 |
| tests/test_platform_control.py | regressão de auditoria, mutex/duplicação e novos contratos | 1 |
| tests/test_live_dashboard.py | lista de endpoints permitidos inclui logout/tickets | 105 |
| tests/test_webapi.py | login seguro e handshake por ticket em regressão | 103 |
| tests/test_execution_api.py | mocks explícitos no namespace separado | 6 |
| tests/test_night_runner_health.py | login seguro e preservação do estado legado | 10 |

A revisão de main.py limita-se ao comando da API; nenhuma estratégia, parâmetro de risco, rotina de backtest ou fluxo financeiro foi alterado. As duas definições pré-existentes de cmd_api foram preservadas e alinhadas, sem refatoração do módulo.

## Status individual

| Problema | Status no código | Evidência de validação |
|---|---|---|
| S1 | Corrigido | Configuração ausente/default rejeitada; Argon2id; provisionamento offline |
| S2 | Corrigido | Política compartilhada, bloqueio por conta/origem, proxies e logs sanitizados |
| S3 | Corrigido | Todos os claims obrigatórios, adulteração, expiração, revogação persistida e rotação |
| S4 | Corrigido | Cinco sockets protegidos; origem, ticket único, revogação e expiração |
| S5 | Corrigido | Mocks indisponíveis em produção, namespace/marcação, CORS/hosts/bind local e entrypoints alternativos |
| S6 | Corrigido | read-only bloqueado, digest divergente, alteração/revogação durante auditoria, concorrência e bloqueios legados |

Implantação/provisionamento produtivos: NÃO EXECUTADOS. Não há habilitação de controle ou autorização para operar capital real nesta entrega.

## Resultado definitivo

**GO para aprovação da Etapa 1 — Segurança Operacional.** S1, S2, S3, S4, S5 e S6 corrigidos no código; todos os testes obrigatórios aprovados. Sem falhas críticas conhecidas pendentes dentro do escopo desta etapa. Produção permanece sem deploy/provisionamento/habilitação.

Última execução, após revisão final do launcher: **138 passed, 22 warnings, 70,63 s**, exit code 0. Evidência local: `%TEMP%\cryptotrade-stage1-checks-k3mx1rgv\result.json`. O arquivo registra o diretório sintético, hashes iniciais e bloqueios negativos esperados (DNS, subprocesso, banco não permitido, escrita fora do laboratório e leitura da árvore original).

Ambiente: Python 3.13.5; FastAPI 0.138.1; Starlette 1.3.1; PyJWT 2.13.0; httpx 0.28.1; SQLAlchemy 2.0.51; Pydantic 2.12.5; pandas 3.0.3; numpy 2.3.2; psutil 7.1.0; python-dotenv 1.2.2; Argon2-cffi 25.1.0. As versões principais reproduzem as instaladas originalmente, com Argon2 adicionado exclusivamente no venv de testes.

Frontend final: **6 contratos aprovados** com mocks; **tsc -b e vite build aprovados**, 1.799 módulos. Laboratório: `%TEMP%\cryptotrade-stage1-frontend\frontend`. Dependências originais incompletas (react-router-dom ausente) foram restauradas com npm ci somente no laboratório; package.json/lock e node_modules produtivos não foram alterados.

Sintaxe de dois scripts PowerShell aprovada via Parser em cópias temporárias, sem execução. Sintaxe Python validada por AST, sem imports da aplicação. git diff --check aprovado. Conferência final dos cinco SHA-256 confirmou igualdade com o inventário anterior. Nenhum worker produtivo encontrado na consulta final somente leitura; não houve comando de controle de processos.

Commit solicitado: local, exclusivamente desta etapa, sem push. Sua identificação deve ser consultada no histórico Git da entrega; este documento integra o próprio commit. Etapa 2 aguarda nova autorização.
