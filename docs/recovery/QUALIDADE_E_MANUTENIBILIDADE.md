# Qualidade, Organização e Manutenibilidade

Data: 13/12/2026. Escopo incremental, sem refatoração indiscriminada.

## 1. Estado verificado

- `.gitignore` cobre credenciais (`.env`), `data/`, SQLite, logs, `optimization/results`, `backtesting/results`, backups, chaves e node_modules. Nenhuma mudança necessária agora.
- `docs/recovery/evidence` mantém só catálogos/relatórios pequenos; ZIP/Parquet ficam em `data/historical` e não são rastreados.
- Git tem 79 testes, 92 arquivos de pesquisa, 64 frontend, 11 `execution`, 11 `paper_trading`, 8 `risk`, 8 `simulation` (contagem por top-level).
- `main.py` tem 4.580 linhas; `execution/live_trading_service.py` 2.418. Os comandos/eventos estão funcionando, logo divisão é de alto risco sem um contrato novo.
- Muitos runners `run_*.py` e JSON `*_latest` são artefatos históricos/experimentais; não foram excluídos porque há scripts operacionais e de pesquisa referenciados.

## 2. Melhorias já realizadas pelo programa

- Separação forte de pesquisa: `simulation/` e `research_protocol/` não importam o worker/LIVE; `research/stage6_quantitative_research.py` é runner controlado.
- Persistência de ordens separada em `execution/order_intents.py`, reconciliação em `execution/order_reconciler.py`, filtros em `risk/exchange_filters.py`; direção correta para dividir a responsabilidade de `live_trading_service.py` sem reescrevê-lo.
- Testes isolados com `scripts/run_isolated_tests.py`; `.env`, rede, subprocessos e diretórios operacionais bloqueados.
- Decimal em caixa/inventário/risco; Dataclass/typed functions nos módulos novos; `get_errors` sem diagnósticos nos arquivos modificados.
- Cópia de dados e artefatos pesados ignorados; hashes/versionamento de evidência no Git.

## 3. Manutenibilidade sugerida (não executada)

Prioridade alta, futura e somente quando um candidato econômico exigir:

1. Extrair do `main.py` CLI/runtime e loaders (sem alterar comandos).
2. Extrair `LiveTradingService` em componentes: startup/reconciliation, entry coordinator, exit coordinator, persistence adapter. Manter a máquina de estados da Etapa 2 como fonte única.
3. Migrar paper trading para `simulation/` com replay; hoje paper preenche no mesmo close e não é equivalente ao LIVE/backtest novo. Requer parada autorizada e campanha prospectiva.
4. Adicionar `pyproject.toml`/Ruff/Mypy incremental só para `execution`, `risk`, `simulation`, `research_protocol`; baseline de erros não pode bloquear módulos históricos sem correção.
5. Cobertura direcionada: ledger, reconciler, filtros, sizing, simulator, protocols (não buscar 100% global).
6. FastAPI lifespan/CI isolada: manter harness, separar dependências dev. Nenhuma ferramenta paga.

## 4. Scripts temporários/gerados

Não deletar sem rastrear referências. Duplicidades evidentes existem em runners de pesquisa e tarefas históricas, mas podem ser entradas de manifests. Ação segura futura: inventário por AST/import e “último uso por log”, mover para `research/archive` somente após hash/referências. Artefatos `optimization/results` e `data` já são local-only.

## 5. Dashboard e observabilidade

Nenhuma mudança estética. Itens novos relevantes (UNKNOWN, reservas, anomalias, DUST, GO/NO-GO, capital) dependem de adaptar o dashboard a fontes segregadas. Como não existe aprovação econômica, não foi apresentada métrica simulada como LIVE. A separação LIVE/PAPER/BACKTEST/RESEARCH/MOCK permanece obrigação da Etapa 8.

## 6. Riscos residuais

- Monólitos dificultam revisão, mas dividir agora pode introduzir regressões sem benefício econômico.
- Repositório acumula artefatos históricos e ferramentas; `.gitignore` reduz volume, não organiza referências.
- Falhas de testes pré-existentes registradas no roadmap permanecem.

## 7. Status

GO incremental / NO-GO para refatoração ampla: não houve justificativa econômica para reestruturar indiscriminadamente. Mudanças deste programa foram limitadas às etapas técnicas e científicas.
