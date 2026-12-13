# Auditoria de engenharia ? checkpoint 13/12/2026

Ambiente local `crypto-trade`: cinco servi?os Compose; PostgreSQL reaproveita o volume anterior, MariaDB preservado. Redis dispensado: fila de pesquisa usa PostgreSQL com mutex e SKIP LOCKED. Frontend http://127.0.0.1:5173. A execu??o financeira permanece bloqueada.

Baseline 88227ca3: 875 arquivos rastreados, 29.791.705 bytes; 468 arquivos Python, 117.663 linhas f?sicas. Removidas 142 capturas autom?ticas verificadas: 14.320.378 bytes; isso n?o representa redu??o de c?digo. Playwright captura apenas falhas. Pylance tem indexa??o desativada e exclus?es locais em .vscode/settings.json.

| Componente | Decis?o | Evid?ncia e risco |
|---|---|---|
| Qualidade OHLCV | EXTRA?DO E INTEGRADO LOCALMENTE | ccg-market-quality 0.1.0, wheel fixado SHA256 em infra/research/wheels; API equivalente. 36 testes pr?prios, propriedades e instala??o limpa. |
| Ledger e ownership | PROTECTED / INTERNAL_ONLY | acoplamento operacional e integridade financeira exigem preserva??o. |
| Capital e filtros | EXTRACT_AND_TEST | fun??es pr?prias ?teis; testes de propriedades adicionais antes de publicar. |
| Auditor de backtest | INSUFFICIENT_MATURITY | n?o alegar detec??o universal de vieses. |
| VectorBT / Backtesting.py | INVESTIGATE | licen?as atuais requerem revis?o; n?o substituir motor sem equival?ncia. |
| CCXT / SDK Binance | KEEP / INVESTIGATE | transporte e precis?o n?o substituem regras de risco pr?prias. |

Biblioteca irm? D:/xampp/htdocs/ccg-market-quality, commit local 43f138b, licen?a MIT; n?o publicada. GitHub CLI/autentica??o e CI remoto n?o foram confirmados. Sem URL GitHub/PyPI publicada. A API p?blica do GitHub informa que cleberccg/crypto-trade j? ? p?blico; o remote local corresponde ao mesmo caminho. Nenhuma visibilidade foi alterada, e isso n?o comprova que altera??es locais foram publicadas. Scan limitado Gitleaks em 545 arquivos de c?digo/configura??o atuais: zero ocorr?ncias; hist?rico Git e arquivos protegidos n?o foram examinados.

Coleta incremental preserva vers?es e isola candles incompletos em quarentena; SUIUSDT 1h foi publicado com 31.687 candles, enquanto seis s?ries foram bloqueadas. Dois testes explorat?rios de PAXGUSDT foram pr?-registrados, sem OOS independente: SMA200 e momentum90 falharam gates de drawdown e Sharpe, inclusive com custos dobrados. Nenhuma estrat?gia foi aprovada.

Iniciar: `powershell -NoProfile -File scripts/start_research.ps1`; reconstruir: mesmo comando com `-Rebuild`; parar somente pesquisa: `powershell -NoProfile -File scripts/stop_research.ps1`. Backup: `.venv-research/Scripts/python.exe -B scripts/backup_research.py`; restaura??o em banco novo isolado: acrescentar `--restore-latest-copy`. Nunca usar down -v ou prune. A migra??o real do MariaDB e a integridade financeira original continuam n?o verificadas.


Prioridade atual: evidência econômica em contas pequenas. Ciclo pré-registrado de 48 cenários BTC/ETH concluído; nenhum aprovado para paper ou LIVE. Ver [oportunidades econômicas](docs/research/ECONOMIC_OPPORTUNITIES.md). Custos da conta e filtros históricos permanecem desconhecidos.
