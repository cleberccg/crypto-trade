# Reconciliação da venda manual ETH 3080 — 19/10/2026

**Auditoria Binance concluída. Reconciliação em produção BLOQUEADA; não implantada.**

Última projeção consultada: 10:29:42 de Brasília. Consultas Binance exclusivamente
GET; MySQL em transação READ ONLY com guard de SELECT. Nenhuma ordem, cancelamento,
configuração Binance, alteração de .env, reinício ou escrita em MySQL/JSON LIVE.
Nenhum coordenador foi habilitado. Alterações pré-existentes do repositório preservadas.

## Execuções confirmadas

| Item | Confirmação por API |
|---|---|
| Venda manual | Binance 50637570185, LIMIT SELL GTC, FILLED |
| Criação | 19/10/2026 10:15:38.717 Brasília |
| Execução | 19/10/2026 10:17:46.217 Brasília |
| Fill de venda | 4449775966; 0.00380000 ETH; 2420.75000000 USDT/ETH |
| Receita bruta | 9.19885000 USDT |
| Comissão de saída | 0.00000946 BNB, reportada no fill |
| Compra | Binance 48790652969, FILLED; ordem local 166 preservada |
| Fills de compra | 4249104575: 0.0028 ETH, 5.231296 USDT, 0.00000665 BNB; 4249104576: 0.001 ETH, 1.868320 USDT, 0.00000237 BNB |
| Custo executado | 7.09961600 USDT |
| Resultado bruto | 2.09923400 USDT |

Conversão conforme `BinanceLegacyCloseGateway._fills`, reutilizado com adaptador
GET-only: fechamento de candle BNBUSDT de um minuto, já fechado, da execução.
Entrada: 589.82 USDT/BNB; saída: 728.89 USDT/BNB. Valorações de taxas: entrada
0.0053201764 USDT, saída 0.0068952994 USDT. Resultado líquido calculado:
**2.0870185242 USDT**, incluindo valoração estimada das comissões em BNB;
não é uma comissão originalmente cobrada em USDT nem um PnL já persistido.

## Saldos e ownership

| Ativo | Livre atual | Bloqueado |
|---|---:|---:|
| ETH | 0.00009410 | 0 |
| BNB | 0.00128111 | 0 |
| USDT | 37.45462283 | 0 |

Zero ordens abertas na conta no snapshot de auditoria; zero ordens locais
pendentes; zero solicitações/fills/eventos no ledger legado. Histórico ETH desde
a compra contém somente a compra original e esta venda manual. Nenhuma ordem
BNBUSDT desde 13:00 UTC no histórico consultado. Não há uma segunda venda ETH
nessa evidência. Isso não atesta todo movimento possível em toda a conta.

MySQL e JSON concordam: 3080 OPEN, quantidade 0.003800000064074993 ETH;
3081 DUST, quantidade 0.0009872600203379989 BNB, PnL -0.4572072923183441.
A representação histórica FLOAT32 explica a diferença de 0.0038; o cálculo
offline só aceita o decimal exato ou a representação FLOAT32 exata, não uma
tolerância genérica que poderia absorver propriedade real.

O ETH atual de 0.00009410 não foi atribuído ao bot. Binance confirma que a venda
consumiu os 0.0038 ETH da quantidade histórica confirmada pelos fills de compra.

Excedente BNB atual sobre o ownership OPEN+DUST observado:
0.0002938499796620011 BNB. Snapshot anterior da implantação: 0.00129057 livre,
diferença de 0.00000946 BNB, igual à comissão confirmada, abaixo do teto autorizado
de 0.00002000 BNB. **Compatibilidade de saldos não equivale a prova completa de
proveniência ou ausência de dupla alocação.** Não há ledger independente de reserva
validado; o plano registra `bnb_provenance=REVIEW_REQUIRED`. Nenhuma reserva foi
inventada retroativamente, nem comissão debitada do trade 3081. Para resolver a
origem, arquivar movimentos relevantes completos da conta e reservas desde o
snapshot anterior, conferir cobertura agregada e registrar a autorização anterior
com vínculo único ao fill, sem criar posição BNB negociável.

## Estado operacional e bloqueio

Um worker LIVE do projeto: PID 90364. Um daemon: PID 80144. Ambos com atividade
recente nos logs, sem erros na projeção consultada; nenhuma parada ou reinício.
Dashboard: fontes MySQL/Binance disponíveis, ETH legado ainda OPEN e BNB DUST.
Foi consultada a mesma projeção usada pelo painel; não foi realizado novo teste
visual de navegador. Ausência de alertas do painel não comprova reconciliação do ETH.

`_store_save_positions` só atualiza legados via `refresh` quando há coordenador
injetado. O worker atual não o possui, e não recarrega código. Além disso,
`_reconcile_on_startup` pode readotar um legado do JSON quando a linha CLOSED
não aparece no SELECT OPEN/DUST. Logo, um UPDATE SQL isolado ou só um reinício
poderia manter/reintroduzir estado antigo. O importador de ordens IOC existente
não aceita esta ordem GTC nem seu clientOrderId manual; não se falsificou IOC,
intenção de envio ou identificador de ordem para passar suas guardas.

## Preparação offline entregue e limites

`execution/manual_close_accounting.py` contém cálculo puro e simulação transacional
da importação, reutilizando `LegacyCloseRepository`, ledger de fills e eventos.
Valida identidade, totais e ownership; mantém ordem 166 intacta; guarda valores
anteriores no evento; insere uma linha por fill; corrige custo e preço médio da
entrada com evidência; calcula taxas uma única vez; fecha só quantidade integral;
mantém PnL NULL se falta valoração de taxa. Divergência de origem BNB fica explícita.
Não aceita execuções parciais neste importador específico; elas são bloqueadas para
revisão, sem alterar os mecanismos existentes de parcial IOC.

A simulação **recusa qualquer engine não SQLite**, não tem CLI, credenciais,
gateway financeiro nem ponto de composição em main/worker. É preparação contábil
offline, **não um importador produtivo pronto para liberação**. Não remover a guarda
para tentar implantar. Faltam integração no worker, backup consistente coordenado,
validação de locks concorrentes em InnoDB e aceite operacional da origem BNB.

173 testes passaram, zero falhas/skips na suíte selecionada: importação manual,
idempotência, múltiplos fills, evidência inválida, ledger conflitante, comissão
acima do limite registrada como fato, ausência de conversão, rollback de transação,
recuperação e projeção JSON na fixture com coordenador, preservação DUST e regressões
LIVE/dashboard. Testes novos negam rede. Logs de falhas simuladas foram segregados.
Não foram executados testes de concorrência MySQL nesta etapa; SQLite não comprova
locking InnoDB nem sincronização do processo atualmente em execução.

## Procedimento necessário para uma futura implantação autorizada

1. Implementar e revisar a integração contábil no loop proprietário, separada do
   envio de ordens, desabilitada por padrão e restrita à evidência/ordem/trade acima.
   Reutilizar o lock `crypto:legacy-close`, row locks, ledger único de fill e eventos;
   impedir importação enquanto houver solicitações incertas ou conflitos de ownership.
   Não compor o coordenador vendedor nem criar executor paralelo.
2. Testar em InnoDB segregado dupla solicitação concorrente, perdas de conexão,
   rollback, falha após commit/antes do JSON e recuperação após crash. Validar
   implantação com encerramento automático desabilitado. Resolver a ressurreição
   do legado CLOSED no startup sem simplesmente descartar JSON ou outras posições.
3. Após revisão/aprovação da implantação, usar a parada graciosa na console
   proprietária e launcher/mutex existentes. Preservar o daemon. Não force-kill.
   Reconsultar GETs e ownership, incluindo atividade posterior a esta auditoria.
4. Com escritores congelados, fazer backup consistente MySQL/JSON/.bak, hashes e
   restauração verificada em laboratório. Os arquivos desta auditoria são evidências,
   **não um backup consistente de implantação**. Não restaurar snapshot anterior à
   venda para fazer a execução desaparecer do histórico local.
5. Importar na integração revisada sob locks, transação e autorização específica;
   salvar evidência original e valores anteriores. Confirmar commit e depois a
   projeção JSON/memória antes de liberar ciclos. Se falhar depois do commit,
   recuperar pela mesma ordem/fills, sem nova ordem ou nova aplicação financeira.
6. Partir em HOLD com arquivo NOVO (o existente está RELEASE); conferir 3080 CLOSED,
   3081 DUST integralmente preservado, saldos, PnL/taxas e ausência de duplicatas.
   Repetir importação idempotente, verificar painel/histórico e liberar somente
   após aceite. Se houver divergência, manter bloqueio com checkpoint preservado.

Nenhuma dessas etapas de implantação foi executada. O usuário determinou aguardar
aprovação quando fosse necessário novo mecanismo ou reinício. O bloqueio atual
é operacional/técnico de sincronização, não ausência de autorização contábil.

## Evidências locais

`optimization/results/manual_reconcile_3080_20261019T132432Z/`:

- `audit.json`: consulta GET e snapshot MySQL/JSON.
- `accounting_plan.json`: plano calculado, sem aplicação em produção.
- `fee_candles.json`: candles usados na valoração histórica das comissões.
- `dashboard_projection.json`: projeção final e atividade dos processos.
- `tests.xml`, `tests.txt`, `test_logs/`: validação offline segregada.

**Conclusão: venda manual confirmada; reconciliação produtiva ainda não concluída.
Nenhuma ordem foi enviada pelo código executado nesta tarefa.**
