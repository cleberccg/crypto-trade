# Validação offline e implantação do encerramento legado — 19/10/2026

**Status: APTO PARA IMPLANTAÇÃO com o encerramento legado desabilitado.**
**Não apto para habilitar/vender o ETH 3080 nas condições atuais.**
A comissão permanece bloqueada explicitamente, como permitido nos critérios de aceite.
Nenhuma ordem real, alteração Binance, migration LIVE, edição de .env/JSON de produção,
parada/reinício de worker LIVE ou worker adicional foi executado nesta etapa.

## Pendências resolvidas e arquivos

| Pendência / causa | Solução e evidência |
|---|---|
| SELECT seguido de INSERT concorrente podia expor IntegrityError | `execution/legacy_close.py`: tratar colisão em nova transação, aceitar somente payload idêntico; IDs/payloads conflitantes bloqueiam. Testes simultâneos com duas conexões. |
| Locking não validado | `tests/test_legacy_close_mysql.py`: advisory lock, row lock com erro MySQL 1205, compare-and-set, perda de conexão e dois workers com envio em voo. |
| FLOAT MySQL perde precisão de contabilidade | `database/migrations/20261019_legacy_close.sql`: DOUBLE nos campos utilizados; worker exige tipos adequados antes de processar. Teste de reaplicação da migration. A ampliação não reconstrói precisão histórica já perdida; evidência de fills continua sendo necessária. |
| TEXT pode impedir persistência de páginas grandes de fills | LONGTEXT em intenções, checkpoints, fills e eventos; teste de evidência com mais de 70 KB. Sem essa migration o coordenador bloqueia. |
| CCXT permite retries configuráveis abaixo do coordenador | `execution/legacy_close_gateway.py`: endpoints Spot explícitos, strings decimais e `maxRetriesOnFailure=0` consumido internamente pelo CCXT. Teste com CCXT instalado, fetch simulado e retries do cliente configurados para 3 confirma uma chamada por escrita. |
| Cópia DUST obsoleta podia prevalecer no merge JSON | Atualizar também `_dust_positions` pelo MySQL; testes de memória divergente e falha do JSON depois do commit. |
| Comissão real diferente da estimativa/origem autorizada | Registrar os fills efetivos, marcar `review_required` e bloquear novas intenções legadas; não reenviar nem compensar com BNB externo. |
| Dois HTTP excluídos | `tests/test_live_dashboard.py`: AsyncClient + ASGITransport; event loop criado antes de bloquear sockets. Mantidas autenticação, rotas proibidas e validação de Host. Nenhuma conexão HTTP real. |

`tests/test_legacy_close.py` compartilha fixtures e contém falhas injetadas adicionais.
`scripts/legacy_close_lab.ps1` prepara/controla somente o laboratório segregado.
`docs/legacy_close_coordination.md` contém a arquitetura original e aponta para este aceite atualizado.
As mudanças pré-existentes em `execution/live_trading_service.py` e
`frontend/src/pages/DashboardPage.tsx` foram preservadas; não foram criadas nesta etapa.
`frontend/src/layout/AppLayout.tsx`, estratégias, RiskManager, PositionSizer e fórmulas científicas não foram alterados.

## Comissão: decisão final

A documentação oficial permite desabilitar BNB em taxas Spot por
`POST /sapi/v1/bnbBurn`, campo `spotBNBBurn`. É uma preferência da conta autenticada,
não de uma ordem ou API key isolada; afeta o worker que negocia nessa mesma conta.
Não significa alteração para todos os clientes da Binance. Não foi invocado.

A FAQ explica a comissão sobre o ativo recebido: numa venda ETH/USDT, USDT quando
não se aplica pagamento em BNB. As respostas de comissão expõem desconto habilitado
para conta/símbolo. Não há seletor documentado de ativo de comissão na ordem Spot.
Consultar uma preferência/taxa não a fixa atomicamente para o envio seguinte.
Portanto, **não foi implementado um modo USDT que alegue garantir zero consumo BNB**.
Até um snapshot com desconto desabilitado continua insuficiente para remover o bloqueio.

Antes de eventual operação: arquivar `GET /api/v3/account/commission`, condições de
conta/símbolo e taxas standard/special/tax. `POST /api/v3/order/test` com
`computeCommissionRates=true` pode estimar taxas da ordem sem executá-la; não reserva
saldo, taxa nem moeda. Não foi chamado nesta etapa. Depois: conferir ordem pelo
clientOrderId, `GET /api/v3/myTrades` pelo orderId e comissão/ativo de cada fill,
quantidade total, saldos e ledger. Resposta de envio ou status FILLED isolado não basta.

Taxas reais prevalecem sobre estimativas. Conversão BNB por candle fechado é uma
valorização estimada, não comissão nativa em USDT. Sem conversão, reconciliar quantidade,
manter PnL NULL e continuar consulta para enriquecimento. Taxa maior que o teto estimado,
BNB acima da autorização ou ativo inesperado gera quarentena explícita do mecanismo;
não retirar evidência de execução para fazer a estimativa coincidir.

O fluxo já existente com BNB continua exigindo ledger independente e reserva autorizada;
um texto ou saldo excedente não o autoriza. O teto estimado não é um limite de comissão
imposto pela Binance. O orçamento jamais inclui automaticamente o BNB 3081 ou saldo externo.
Não ativar esse caminho como se garantisse ausência de consumo de BNB.

Alternativa operacional mais segura para a exigência de zero BNB: janela exclusiva,
worker de negociação parado de forma controlada, controle de todos os outros emissores
da conta, decisão manual explícita do titular sobre desabilitar BNB e revalidação das
taxas/contabilidade. Essa alternativa exige nova revisão antes de conectar uma modalidade
USDT; o código atual continua bloqueando solicitação sem proveniência BNB. Não fazer
liga/desliga automático de configuração da conta em torno da ordem.

Fontes oficiais consultadas em 19/10/2026:
- https://github.com/binance/binance-spot-api-docs/blob/master/faqs/commission_faq.md
- https://developers.binance.com/en/docs/catalog/core-trading-wallet/api/rest-api/asset
- https://developers.binance.com/en/docs/catalog/core-trading-spot-trading/api/rest-api/trade

## Testes e evidência de locking

Servidor efetivamente testado: **MariaDB 10.4.32 do XAMPP, InnoDB**, protocolo MySQL,
127.0.0.1:13317, datadir `optimization/results/legacy_close_lab/mysql_clean`.
Não apresentar isso como teste em Oracle MySQL 8. Se o servidor de implantação diferir,
repetir nessa versão antes da liberação. O guard da fixture verifica `@@datadir`
antes de criar qualquer banco. Cada teste cria um schema `legacy_close_test_<uuid>`
e o remove ao terminar, sem carregar DSN ou credenciais de produção.

A primeira instância descartável travou em DDL e não recuperou adequadamente; seus
artefatos foram preservados. A instância limpa foi iniciada com diretório de trabalho
do datadir, basedir explícito e I/O normal/síncrono. Não se atribui uma causa única
sem diagnóstico adicional. Nenhum ajuste foi aplicado ao servidor LIVE.

Evidências reproduzíveis na suíte MySQL:
- `test_advisory_lock_excludes_second_connection_and_releases`: primeiro GET_LOCK=true,
  segunda conexão=false; nova aquisição após liberação=true.
- `test_row_lock_prevents_concurrent_update`: SELECT FOR UPDATE retém a linha;
  UPDATE de outra conexão falha com 1205 e não muda o checkpoint.
- `test_simultaneous_submission_claim_has_exactly_one_winner`: resultados [false,true].
- `test_simultaneous_identical_enqueue_is_idempotent`: uma intenção durável.
- `test_simultaneous_conflicting_requests_cannot_replace_winner`: um vencedor, outro bloqueado.
- `test_two_workers_while_submit_is_in_flight_send_once`: uma chamada ao gateway.
- `test_loss_of_advisory_connection_does_not_allow_second_submission`: KILL CONNECTION
  somente no laboratório libera o advisory lock, mas SUBMITTING impede nova submissão.
- Timeout após aceitação, ordem não encontrada, nova instância de engine/repositório/memória,
  parcial IOC, cancelamento com reconciliação e rollback antes do commit não duplicam venda.
- Conflito de quantidade no banco bloqueia aplicação; crash entre commit e JSON reconstrói
  a projeção; trade 3081 DUST é preservado. Gateway simulado não debita saldos externos.

Asserções de gateway/ownership em fixtures não comprovam execução ou segregação na Binance.
Não se depende apenas da unicidade do clientOrderId: a Binance pode permitir reutilização
depois de ordem concluída; o estado durável local nunca autoriza reenvio automático.

Reprodução, em PowerShell externo:

```powershell
Set-Location D:\xampp\htdocs\crypto
# Init apenas para laboratório ainda inexistente; preserva diretório já existente.
powershell -NoProfile -File scripts/legacy_close_lab.ps1 -Action Init
powershell -NoProfile -File scripts/legacy_close_lab.ps1 -Action Start
powershell -NoProfile -File scripts/legacy_close_lab.ps1 -Action Status
python -m pytest tests/test_legacy_close.py tests/test_legacy_close_mysql.py tests/test_live_dashboard.py tests/test_dust_observability.py tests/test_live_accounting_schema.py tests/test_live_trading_service.py tests/test_live_execution_cycle.py tests/test_live_cli.py tests/test_binance_audit_env.py -o addopts= -q --junitxml=optimization/results/legacy_close_lab/final_tests.xml
powershell -NoProfile -File scripts/legacy_close_lab.ps1 -Action Stop
```

Se o laboratório já existe, pular Init. Exigir zero falhas e zero skips MySQL;
indisponibilidade do laboratório produz skips e **não** constitui validação de locking.
Resultado final: **183 testes passaram, zero falhas, zero skips**, em 21,86 s.
São 35 testes MySQL/InnoDB, 29 legados SQLite/adapter, 20 dashboard e 99 de regressão
relacionada. Os dois testes HTTP estão incluídos. Warnings: depreciações FastAPI/SQLite.
Saída final: `optimization/results/legacy_close_lab/final_tests_v3.txt`.
Ciclo Start/Status/Stop via PowerShell externo validado; laboratório encerrado ao final.
Consultas de aceite SQL executadas em fixture segregada: 10 conjuntos de resultados, sem erro.
Saída final e JUnit ficam em `optimization/results/legacy_close_lab/` (artefatos locais).

## Procedimento de implantação e rollback — somente janela futura autorizada

1. Congelar pacote/hash do código e versões Python, CCXT e banco; revisar diff incluindo
   arquivos ainda untracked. Confirmar único worker e comando original por inspeção somente
   leitura; PIDs históricos 68344/80144 não são identidade permanente. Manter daemon e worker
   em PowerShell externos distintos. Nenhuma destas paradas foi feita nesta etapa.
2. Conferir todas as ordens Spot abertas por consulta de leitura/painel e ordens locais
   pendentes. Conferir checkpoints SUBMITTING/WORKING e ordens por clientOrderId, incluindo
   ausências incertas: ausência em openOrders não prova que não houve fill. Se existir
   incerteza, não prosseguir; reconciliar a mesma ordem sem reenviá-la.
3. Na janela autorizada, parar graciosamente o único worker na janela proprietária (Ctrl+C),
   esperar seu término e provar que não há outro emissor autorizado na conta. Repetir
   conferência de ordens/fills após a parada. Não usar emergency-close nem force kill.
4. Com escritores de estado parados, capturar MySQL consistente (`mysqldump --single-transaction`
   via arquivo de credenciais protegido, sem senha no comando) e copiar JSON + .bak. Registrar
   horário UTC, hashes SHA256, contagens, schema/engines e trades/orders 3080/3081. Conferir dump
   restaurando em banco segregado. Sem congelamento dos escritores, dump e JSON não constituem
   um snapshot conjunto; repetir a captura. Preservar também tabelas legadas/eventos se existentes.
5. Aplicar `database/migrations/20261019_legacy_close.sql` com DBA no schema confirmado,
   somente após backup. DDL MySQL não tem rollback transacional conjunto. Confirmar cinco
   tabelas InnoDB, chaves únicas, campos DOUBLE e LONGTEXT. Não reduzir precisão no rollback.
6. Antes de iniciar o worker, manter real orders sem armamento e executar somente as
   consultas de `database/migrations/20261019_legacy_close_checks.sql` com sessão de leitura.
   Comparar resultados com o JSON e a evidência Binance contemporânea: todos os trades
   OPEN/DUST devem estar cobertos pelos saldos agregados, sem atribuir excedentes; exigir
   zero ordens locais/exchange pendentes e zero intenções incertas/quarentena. Conferir
   identidade, quantidade e status por trade ID no JSON. Registrar diferenças e bloqueá-las
   para revisão antes de liberar o comando LIVE. Essa conferência supervisionada é a
   barreira operacional anterior ao armamento; o loop LIVE não é um comando de auditoria.
   Não há CLI separado que faça esse aceite automaticamente. A reconciliação existente
   na inicialização repetirá as verificações aplicáveis quando o worker for liberado.
7. Exigir ETH 3080 OPEN, .0038 ETH, contexto legado preservado; BNB 3081 DUST,
   .00098726 BNB; ordens históricas e saldos externos sem apropriação. Quantidades desta
   lista são referências históricas: divergência contemporânea exige revisão, não UPDATE
   manual para forçar igualdade. Se houver falha, manter worker parado e seguir rollback.
8. Confirmar `_legacy_close_coordinator is None` na composição padrão, sem solicitações
   enfileiradas e sem fee_authorizer permissivo. Não existe flag ambiental que habilite
   silenciosamente o recurso. O pacote pode ser implantado nessa condição desabilitada.
9. Só após aceite da reconciliação iniciar **um** worker com o comando original congelado,
   em PowerShell externo, e acompanhar a reconciliação inicial antes das decisões. Se falhar,
   manter parado; não abrir segundo worker nem descartar JSON para contornar a falha.
10. Habilitação posterior exige composição revisada no mesmo worker, validação de todas
    as guardas, ausência de intenções incertas/quarentena, política de comissão operacional
    aprovada e autorização específica da ordem/preço atual. ETH 3080 permanece bloqueado
    hoje; não injetar fee_authorizer=lambda True, não atribuir BNB 3081 nem saldo externo.
    Não iniciar executor standalone. O construtor aceita injeção; não há CLI de ativação.
11. Após execução futuramente autorizada: comparar ordem, fills e ativos de comissão,
    ledger, linhas orders, quantidades OPEN/DUST/CLOSED, PnL e JSON. Qualquer divergência
    congela novas solicitações; conservar checkpoint e não repetir a intenção.
12. Rollback antes de atividade nova: parar graciosamente, guardar evidências da tentativa,
    voltar ao pacote anterior compatível com DUST e deixar as tabelas aditivas/DOUBLE/LONGTEXT.
    Não apagar ledger, não fazer downgrade para FLOAT/TEXT. Restaurar DB e JSON juntos somente
    se estiver comprovado que não houve ordem/fill/escrita operacional desde o snapshot e
    com procedimento DBA revisado. Se houve atividade, preservar o banco atual; recuperar
    por fills/clientOrderId e correção forward. Intenção SUBMITTING/WORKING impede restaurar
    snapshot antigo que esqueça uma ordem. Se versão anterior não interpreta essas intenções,
    manter o worker parado até reconciliação supervisionada, sem iniciar vendedor antigo.

## Limites remanescentes

- Sem garantia documentada por ordem de taxa exclusivamente USDT; ETH segue bloqueado.
- Nenhuma operação real validada, nenhuma implantação efetuada e nenhum preço aprovado.
- Não há CLI de ativação nem ledger produtivo de autorização BNB. O aceite anterior ao
  armamento é supervisionado pelas consultas de leitura fornecidas; habilitação exige
  revisão/composição explícita e permanece bloqueada para ETH 3080.
- Compatibilidade InnoDB validada no MariaDB XAMPP indicado; outra versão requer validação.
- Erros de depreciação FastAPI/SQLite aparecem como warnings; não houve testes excluídos.
