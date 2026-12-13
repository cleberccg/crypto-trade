# CryptoTrade — Roadmap de Recuperação Técnica e Validação Econômica

Atualizado: 2026-12-13 (sessão de implementação local; nenhum push, deploy, ordem real ou acesso a endpoint privado).

Regra do programa: aprovação técnica ≠ aprovação econômica. Um NO-GO fundamentado é resultado válido.

## Linha de base verificada

| Item | Valor |
|---|---|
| Commit de referência da Etapa 1 | `cc0192df` (existe; `git cat-file -t` = commit) |
| Estado Git no início | árvore limpa, HEAD = `cc0192df` |
| Processos Python/worker em execução (somente leitura) | nenhum |
| CCXT instalado | 4.5.60 (user site); `clientOrderId` → `newClientOrderId`; sem id, CCXT injeta id aleatório que se perde em timeout |

SHA-256 dos artefatos operacionais (antes; devem permanecer idênticos — o harness isolado recomputa antes/depois):

| Artefato | SHA-256 |
|---|---|
| .env | FFDC49A4B16D05446D74B7A51525BCA724AD3165C7899AC855474F00F8A2270A |
| optimization/results/live_positions.json | 4AC327579F3D33461F014F2D5DF42E8177EE6E38E9835A7E4F60F316D01D3D1B |
| optimization/results/live_engine_diagnostics.json | 46A593FEEC76638EBF70218984F1C5D964D373BD42E3D852A1BBB2ABEE2D2C66 |
| logs/application.log | F7E7682C804B0A575FD5038B0B2591754B550EFECED38D066A6B43200A2F5727 |
| optimization/results/platform_last_audit.json | 5E932B959896FF73070386F56653149E188F0FC270F5255151D56045925736BE |

Testes: `python -B scripts/run_isolated_tests.py <arquivos>` copia código rastreado/novo para um diretório temporário, remove ambiente herdado, desabilita dotenv, usa banco sintético e bloqueia rede, subprocessos, leitura da árvore original e escrita fora do laboratório. (Interpretador sem `-I`: pytest está no user site.)

## Etapas

| # | Etapa | Status | Commit | Documento |
|---|---|---|---|---|
| 1 | Segurança operacional | CONCLUÍDA (local); provisionamento produtivo PENDENTE | `cc0192df` | `ETAPA_01_SEGURANCA.md` |
| 2 | Integridade financeira e execução confiável | CONCLUÍDA — GO técnico em simulação (semântica real da exchange NÃO validada) | `ca6a3cb6` `fix(execution): implement durable order intents and reconciliation` | `ETAPA_02_INTEGRIDADE_FINANCEIRA.md` |
| 3 | Risco, capital e inventário | CONCLUÍDA — GO técnico (simulação). Capital da conta (~29,5 USDT) incompatível com os limites (mín. técnico 256–537 USDT) | `0c00289b` `fix(risk): enforce final exposure and exchange constraints` | `ETAPA_03_RISCO_E_CAPITAL.md` |
| 4 | Backtesting e simulação confiável | CONCLUÍDA — GO técnico (novo pacote `simulation/`; motor legado e paper NÃO migrados) | `01dd2101` `feat(backtesting): implement realistic execution and accounting` | `ETAPA_04_SIMULACAO_CONFIAVEL.md` |
| 5 | Base histórica e protocolo de pesquisa | CONCLUÍDA — GO condicionado (1d/4h; 1h com anomalias conhecidas bloqueia pesquisa automática) | `a7aac44f` `feat(research): establish historical data and experiment protocol` | `ETAPA_05_DADOS_E_PROTOCOLO.md` |
| 6 | Pesquisa quantitativa | CONCLUÍDA — **NO-GO econômico** (5 famílias/15 variantes; 0 aprovadas) | `ddfb3410` `research: evaluate preregistered quantitative hypotheses` | `ETAPA_06_PESQUISA_QUANTITATIVA.md` |
| 7 | Validação prospectiva / paper | **BLOQUEADA pelo NO-GO da Etapa 6**; nenhuma estratégia qualificada | — | `ETAPA_07_VALIDACAO_PROSPECTIVA.md` |
| 8 | Preparação para retorno ao LIVE | **BLOQUEADA / INELEGÍVEL**; não emitir `READY_FOR_LIVE_APPROVAL` | — | `ETAPA_08_PREPARACAO_LIVE.md` |
| C | Organização e qualidade | CONCLUÍDA, incremental | commit de documentação final | `QUALIDADE_E_MANUTENIBILIDADE.md` |

## Decisão final

- GO técnico: parcial/local em simulação (Etapas 1–5).
- GO econômico: **NO-GO** (Etapa 6).
- GO prospectivo: **NO-GO** (Etapa 7 não iniciada por falta de candidato).
- Elegibilidade para LIVE: **NÃO** (sem estratégia, prospectivo, capital mínimo ou provisionamento).
- Relatório: `RELATORIO_EXECUTIVO_FINAL.md`; continuação: `CONTINUACAO.md`.

Dependências: 2 → 3 → 4 → 5 → 6 → 7 → 8. A progressão automática encerrou-se no NO-GO de 6.

## Bloqueios e riscos globais

- Testes pré-existentes que falham de forma idêntica no commit de referência (não introduzidos pelo programa): `test_asset_ranking_monitor`, `test_binance_audit_env`, `test_donchian_three_year`, `test_execution_framework_optimization`, `test_legacy_close_mysql` (exige MySQL), `test_logging_multiprocess`, `test_manual_close_accounting`, `test_order_capital_safety(_mysql)`, `test_spot_economic_audit`, `test_strategies`. Pendência de correção separada.
- Ledger de intenções é SQLite local (host único); persistência MySQL/InnoDB e consultas reais (`fetch_order_by_client_id`) pendentes de validação autorizada.
- Configuração segura (Etapa 1) ainda não provisionada em produção.
- O processo LIVE em execução (se houver) mantém código antigo em memória; alterações locais só valem após reinício autorizado.
- LIVE (Sma200RegimeGated v1, BNB/USDT, 4h) permanece SEM evidência econômica suficiente.
