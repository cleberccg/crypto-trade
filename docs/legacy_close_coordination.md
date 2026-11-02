# Encerramento coordenado de posições legadas

Estado em 19/10/2026: código preparado, **não instalado nem ativado no LIVE**.
Nenhuma ordem, cancelamento, migration, solicitação operacional ou alteração dos
JSONs de posição foi executada. O worker em execução não recarrega estes módulos.

## Inspeção e decisão

- `execution/live_trading_service.py`: loop único, `_preserved_positions`,
  `_reconcile_on_startup`, `_store_save_positions`, contabilidade OPEN/DUST.
- `execution/order_executor.py`: normaliza/persiste ordens MARKET; não oferece
  identidade durável por fill nem checkpoint anterior ao envio. Não é usado como
  normalizador das saídas legadas, pois seu fallback de quantidade não comprova fills.
- `exchange/binance_client.py`: mesmo cliente, credenciais e guard de armamento do
  worker. O adaptador novo não conecta outra sessão nem possui executor standalone.
- `utils/atomic_io.py`: fsync + replace, reutilizado pelo position store. Isso não
  constitui locking entre memória, MySQL e JSON.
- `execution_manager`: locks de threads/checkpoints de jobs, não um coordenador
  transacional de ordens Spot. Não reutilizar como autorização de negociação.
- `webapi/live_monitor.py`: já retorna posições de todos os contextos em
  `preserved_positions`. O painel agora apresenta seus detalhes sem endpoint de escrita.

## Fluxo implementado e desligado por padrão

`LegacyCloseRepository.enqueue(CloseRequest(...))` registra uma intenção por trade.
Repetir exatamente a intenção é idempotente; alterar ID/preço/quantidade exige
revisão, sem substituir a intenção anterior. `cancel(trade_id)` registra intenção
de cancelar, sem acessar a exchange. Essas chamadas escrevem no banco quando
invocadas; **não foram invocadas no ambiente real**.

Somente o `LiveTradingService` que recebeu explicitamente o coordenador chama
`tick()` entre ciclos, antes dos contextos de estratégia. Não há thread, processo,
rota HTTP ou CLI adicional capaz de vender. Sem injeção, o comportamento anterior
permanece. Falha do coordenador é registrada e não encerra o loop de estratégia.

O repositório exige MySQL, cinco tabelas InnoDB e um advisory lock de conexão
`crypto:legacy-close`. A transição para SUBMITTING também usa comparação sob row
lock, para impedir dois envios mesmo após perda da conexão do advisory lock.

Estados: REQUESTED → preparação/revalidação → SUBMITTING → WORKING → DONE.
Um cancelamento anterior ao envio resulta em CANCELLED. Timeout, resposta ausente,
ordem não encontrada e crash **nunca autorizam reenviar**. A recuperação consulta
o mesmo `clientOrderId` determinístico. Intenção SUBMITTING sem ordem comprovada
fica bloqueada para investigação, inclusive se o crash ocorreu antes do envio.

As vendas são **LIMIT IOC**, sem fallback MARKET/GTC. IOC permite execução parcial
e limita o tempo de exposição a variações de comissão. Cancelamento explícito de
ordem ainda não terminal é seguido de nova consulta e reconciliação de fills.
Resto negociável permanece OPEN; não negociável permanece DUST. Não há reenvio
automático do resto, nem reaproveitamento do client ID depois de ordem terminal.
O fluxo atual aceita uma tentativa supervisionada por trade; outro encerramento
do remanescente exige revisão e extensão explícita do ciclo de solicitações.

## Persistência e recuperação

As tabelas novas são definidas em metadata separado; não são importadas pelo
bootstrap nem criadas pelo construtor:

- `live_legacy_close_requests`: intenção, checkpoint e evidência da entrada;
- `live_legacy_close_fills`: chave única `(symbol, fill_id)` e vínculo à linha local;
- `live_legacy_close_events`: evidências, snapshots anteriores e eventos de auditoria.

Uma transação única aplica fills novos, linhas de `orders`, quantidade, custos,
fees, PnL e checkpoint. Falha reverte tudo e a próxima consulta reaplica apenas
fills ainda não persistidos. As linhas históricas de entrada, incluindo 166,
não são apagadas, substituídas nem duplicadas. O custo anterior fica no evento
antes de sua reconciliação a partir dos fills confirmados.

Antes de **cada** gravação do position store, o worker equipado relê as posições
legadas do MySQL, remove CLOSED e atualiza quantidades/fees. MySQL é a autoridade;
JSON é projeção recuperável. Se a leitura falhar, não grava JSON obsoleto.
Crash depois do commit MySQL e antes do replace JSON é recuperado na inicialização.
Não editar JSON por fora; escrita atômica não substitui o coordenador.

Um fill confirmado sem conversão disponível já reduz a quantidade. O PnL líquido
fica NULL e `fee_accounting_complete=false`; novas consultas enriquecem a fee sem
duplicar a execução. Conversão BNB usa fechamento de candle de um minuto **já
fechado**, marcado `REPORTED_BNB_1M_CLOSE_ESTIMATE`. Não confundir a valorização
estimada com uma comissão originalmente cobrada em USDT. Fee em ativo inesperado
fica pendente de revisão. DUST nunca recebe campos de fechamento fictícios.

## ETH 3080 — preparação interrompida por comissão sem origem autorizada

Especificação de referência, **não enfileirada**:

| Campo | Valor |
|---|---|
| trade_id | 3080 |
| símbolo / contexto | ETH/USDT, ClassicDonchianBreakout, 15m |
| quantidade máxima do bot | 0.0038 ETH |
| ordem de entrada / linha local | 48790652969 / 166 |
| custo executado | 7.099616 USDT |
| comissão de entrada | 0.00000902 BNB |
| preço mínimo de saída | pendente de definição e aprovação contemporânea |
| orçamento BNB / autorização | **ausente — bloqueio obrigatório** |

Não usar 0.00098726 BNB do trade 3081. Não usar automaticamente os excedentes
ETH/BNB. Um texto em `bnb_authorization` sozinho não prova propriedade: o
coordenador exige um `fee_authorizer` independente, ausente por padrão, que
valide a autorização e a reserva exclusiva em um ledger revisado.
Sem isso, a preparação para antes de consultar/preparar a venda.

O orçamento aprovado deve estar integralmente livre fora de todas as quantidades
OPEN+DUST de BNB. O fluxo bloqueia outro orçamento concorrente e registra consumo
real por fill. A checagem usa taxa sem desconto como teto e margem na cotação BNB.
Isso **não cria segregação de saldo na Binance**: os ativos são fungíveis e não há
parâmetro de ordem que limite a comissão BNB. Portanto, a origem e a exclusividade
precisam ser garantidas operacionalmente pelo ledger autorizado; variações
extremas ou atividade manual podem invalidar a estimativa. Não ativar com base
apenas no excedente observado ou no lucro histórico de aproximadamente 2.08 USDT.

O preflight relê a entrada e a ausência de ordens posteriores, ordens abertas da
conta, ownership agregado, saldos, filtros oficiais, média exigida pelos filtros e
comissões. O preço é arredondado para cima e a quantidade para baixo. Exige lucro
líquido estritamente acima de `minimum_net_profit` ao preço mínimo. Ordem enviada
ou status FILLED sem os fills correspondentes não altera quantidade nem PnL.

## Implantação futura — depende de aprovação, não executada

1. Revisar o diff e os testes; preservar banco e JSONs antes de implantação.
2. Aprovar a instalação das três tabelas de `execution.legacy_close.metadata` no
   mesmo MySQL, sem reescrever tabelas/histórico existentes. Validar InnoDB e grants.
3. Definir e verificar a origem autorizada da comissão e implementar/conectar o
   `fee_authorizer`. Não há aprovador permissivo de produção neste pacote.
4. Em uma versão carregada do serviço, compor explicitamente
   `LegacyCloseCoordinator(LegacyCloseRepository(engine), BinanceLegacyCloseGateway,
   fee_authorizer=...)` e injetá-lo em `LiveTradingService`. Só então, com autorização
   específica de negociação, enfileirar a solicitação aprovada.
5. O PID atual **não possui hot reload**. Não existe forma suportada de carregar
   este fluxo naquele processo sem implantação. Não anexar debugger, injetar código,
   criar segundo vendedor ou reiniciar para contornar a restrição atual. A definição
   de uma implantação compatível com a continuidade permanece uma decisão operacional.
6. Revalidar a posição, preço, filtros, taxas e processos na futura janela. Após
   uma execução autorizada, conferir fills, comissão debitada, ledger, MySQL e JSON.

## Validação atualizada em 19/10/2026

Ver [validação, política de comissão e runbook atualizados](legacy_close_validation_20261019.md).
A validação integrada em MariaDB/InnoDB segregado foi concluída; migration de precisão
DOUBLE/capacidade LONGTEXT preparada, sem aplicação em LIVE. Os dois testes HTTP
agora usam ASGI em memória. ETH 3080 continua bloqueado; configuração da conta intacta.

## Validação inicial (histórico, anterior à integração MySQL)

Testes novos usam SQLite em memória e gateway simulado, sem rede. A implementação
real rejeita SQLite para coordenação. Testes cobrem bloqueio de fee sem prova,
idempotência, crash/timeout, rollback, parcial, cancelamento, DUST, enriquecimento
de fees e atualização do JSON a partir do banco. GET_LOCK/InnoDB e integração com
a Binance exigem validação em ambiente segregado antes de ativação em produção.
