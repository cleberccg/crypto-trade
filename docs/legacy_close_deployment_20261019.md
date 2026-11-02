# Implantação controlada das posições legadas — 19/10/2026

**Resultado: IMPLANTAÇÃO CONCLUÍDA. Encerramento legado DESABILITADO.**
Nenhuma compra, venda, ordem de teste, cancelamento ou configuração de comissão Binance
foi enviada pela implantação. Confirmação por histórico Binance ETHUSDT/BNBUSDT desde
09:46:27 de Brasília e por preservação das 170 ordens locais, além dos saldos inalterados.
O worker normal foi retomado após aceite; futuras operações autônomas continuam sob a
estratégia existente e não estão abrangidas por uma promessa de ausência de ordens futuras.

## Resultado por fase

| Fase | Resultado |
|---|---|
| 1 — Pré-implantação | Documentos lidos integralmente. Um worker e um daemon confirmados. Zero ordens Spot abertas em toda a conta; zero ordens locais LIVE pendentes. ETH 3080 OPEN e BNB 3081 DUST; JSON compatível. MariaDB 10.4.32/InnoDB igual ao laboratório. Cerca de 35,35 GB livres. Configuração LIVE preservada. |
| 2 — Backup | Captura preliminar estável, backup final com worker parado e cópia pós-migration. Todas restauradas e comparadas em servidor segregado 127.0.0.1:13317. .env criptografado por DPAPI CurrentUser, recuperação validada em memória; sem segredos em relatórios. |
| 3 — Implantação | Worker anterior encerrado com Ctrl+C na sua console exclusiva, sem force kill. Mutex de startup reutilizado durante DDL. Aplicados 8 comandos DDL da migration preparada; executados 10 conjuntos de consultas de aceite. Exatamente um worker reiniciado pelo launcher existente em PowerShell externo. Daemon preservado. |
| 4 — Validação | Reconciliação concluída antes de liberar qualquer ciclo. Recibo registra zero ciclos e legacy_close_enabled=false. MySQL/JSON consistentes. Painel autenticado desktop/mobile/histórico aprovado, com ETH 3080 e BNB 3081 visíveis; zero erros JS. Zero ordens novas/duplicadas, saldos inalterados, logs do novo worker sem erros. |
| 5 — Rollback | Não necessário. Pacote anterior, configuração criptografada e backups recuperáveis preservados. Nenhuma restauração de banco LIVE foi executada. |

## Processos e operação

| Componente | PID anterior | PID atual | Situação |
|---|---:|---:|---|
| Worker LIVE | 68344 | 90364 | Ativo; Sma200RegimeGated v1, BNB/USDT, 4h; ciclos retomados |
| PowerShell do worker | 86184 | 98784 | Console externa separada do VS Code e do daemon |
| Market-data-daemon | 80144 | 80144 | Preservado, sem parada/reinício |
| Backend do painel | 46640 | 46640 | Preservado |
| Frontend Vite | 45984 | 45984 | Preservado |

A parada controlada ocorreu às 09:53:21 de Brasília; a reconciliação do novo worker
concluiu às 09:55:01. Os ciclos foram liberados às 09:57:15 após aceite, com a mesma
estratégia e parâmetros anteriores. O log confirmou HOLD_NO_ACTIVE_POSITION, OPEN=0/3,
DUST=1 e USDT livre 28.25577283. ETH é legado preservado fora do contexto da estratégia.

## Migration e consultas de aceite

Migration aplicada: `database/migrations/20261019_legacy_close.sql`.
Schema confirmado: `crypto_bot`, MariaDB 10.4.32, porta 3306, datadir `D:/xampp/mysql/data`.
Evidência de cada DDL concluído: `migration_live.json`.

`database/migrations/20261019_legacy_close_checks.sql` produziu dez conjuntos de resultados,
registrados em `acceptance_sql_live.json`: cinco tabelas InnoDB; campos DOUBLE/LONGTEXT;
zero ordens locais pendentes; zero intenções, fills e eventos de encerramento legado.
As linhas históricas de orders foram preservadas. A comparação contra o backup restaurado
confirmou 3.081 trades e 170 ordens, com campos não numéricos/timestamps iguais e valores
numéricos preservados na precisão FLOAT anteriormente exposta.

A conversão FLOAT → DOUBLE torna visíveis casas binárias anteriormente ocultadas na
apresentação de FLOAT. Não se fez arredondamento corretivo nem UPDATE histórico para
forçar valores decimais. O backup pós-migration preserva a representação DOUBLE completa
para recuperação futura; não fazer downgrade de precisão.

| Trade | Estado | Quantidade do bot em apresentação a 8 casas | MySQL/JSON após reconciliação |
|---|---|---:|---|
| 3080 — ETH/USDT | OPEN | 0.00380000 ETH | Exatamente consistentes; nenhuma saída |
| 3081 — BNB/USDT | DUST | 0.00098726 BNB | Exatamente consistentes; nenhuma saída |

Quantidades DOUBLE efetivas: ETH `0.003800000064074993`, BNB `0.0009872600203379989`.
Saldos Binance permaneceram ETH livre `0.00389410`, BNB livre `0.00129057`, USDT livre
`28.25577283`, todos sem saldo bloqueado. O excedente permanece sem atribuição automática.
O BNB 3081 e o BNB externo não foram consumidos.

## Backups e evidências

Diretório protegido por ACL do usuário atual:
`D:/xampp/htdocs/crypto/optimization/results/legacy_deploy_20261019T124627Z/`.

- `preliminary/`: dump trades/orders, JSON/.bak e validação da restauração; ensaio da migration.
- `final/`: dump anterior ao DDL, JSON/.bak e restauração validada com worker parado.
- `post_migration/`: dump das cinco tabelas com precisão DOUBLE, JSON/.bak e restauração validada.
- `env.dpapi`: configuração criptografada para o usuário Windows atual, sem cópia em texto no relatório.
- `code_before/`: código anterior de main, serviço LIVE e launcher, necessário para desfazer a barreira opcional.
- `deployed_code/` e `deployed_manifest.json`: pacote exato e hashes SHA256 implantados.
- `preflight.json`, `before_stop.json`, `controlled_stop.json`, `worker_start.json`,
  `startup.hold.ready.json`, `acceptance_held_worker.json`, `release.json`, `final_acceptance.json`:
  rastreabilidade dos gates e da reconciliação.
- `ui/`: screenshots desktop, celular e histórico; `ui_check.txt` com resultado do smoke test.
- `deploy_tests.xml` e `deploy_tests_isolated.txt`: **201 testes aprovados**, sem exclusões;
  incluem 35 testes InnoDB e testes da barreira/launcher. Warnings de depreciação apenas.

Schemas de restauração, preservados no servidor de laboratório:
`legacy_deploy_restore_preliminary_20261019124811`,
`legacy_deploy_restore_final_20261019125335`,
`legacy_deploy_restore_post_migration_20261019125603`.
O laboratório foi encerrado ao final; os dumps permanecem disponíveis independentemente dele.

## Ajuste operacional necessário

O startup anterior reconciliava e entrava imediatamente no loop armado. Foi acrescentada
uma barreira **opcional**, sem alterar estratégias, RiskManager ou PositionSizer:

- `LiveTradingConfig.startup_hold_file` e CLI `--startup-hold-file`;
- launcher existente aceita `-StartupHoldFile`, mantendo seus argumentos e mutex;
- após reconciliação e projeção JSON, grava recibo de readiness e aguarda `HOLD`;
- somente `RELEASE` explícito libera os ciclos. Arquivo ausente/inválido falha fechado;
- com barreira ativa, um coordenador legado habilitado é recusado;
- sem o argumento opcional, o comportamento anterior é preservado.

O arquivo desta implantação permanece em RELEASE. Em futuro reinício com esse argumento,
preparar um NOVO arquivo HOLD/repetir o aceite: um arquivo já em RELEASE não autoriza startup.
Não existe autostart/retry automático nesse launcher. A funcionalidade de encerramento
permanece sem injeção em `main.cmd_live`, com `_legacy_close_coordinator=None`; tabelas
vazias e recibo do processo confirmam o estado desabilitado.

Arquivos alterados nesta etapa: `main.py`, `execution/live_trading_service.py`,
`scripts/run_platform_component.ps1`, `tests/test_live_execution_cycle.py` e este relatório.
Os demais arquivos do mecanismo, migration e painel já estavam preparados na etapa anterior.
`.env`, estratégias, RiskManager, PositionSizer e configurações Binance não foram alterados.

As primeiras execuções de testes gravaram falhas simuladas no log compartilhado; isso foi
identificado e preservado. A execução final inicializou o logger em diretório segregado.
Não apagar logs para ocultar essas mensagens. O aceite operacional considerou o novo PID e
logs após seu horário de início, sem erros críticos.

## Contingência futura

Não executar rollback de banco automaticamente. Revalidar ordens/fills Binance, checkpoints,
JSON e qualquer atividade posterior ao backup. Parar graciosamente o único worker em uma
janela autorizada; conservar o daemon se compatível. Preservar o banco e as tabelas de ledger;
preferir rollback de código compatível com DUST e as tabelas aditivas. Não reduzir DOUBLE ou
LONGTEXT, não apagar intenções/fills, não recriar trade e não iniciar segundo vendedor.

Se houver atividade real posterior, reconciliar primeiro pela Binance e corrigir para frente.
Uma restauração integral exige comprovação de ausência de novas execuções/escritas e
procedimento revisado. `env.dpapi` requer o mesmo usuário Windows para recuperação.
ETH 3080 continua bloqueado por comissão, conforme política anterior: esta implantação não
habilita fechamento, não autoriza uma venda e não muda a preferência BNB da conta.
