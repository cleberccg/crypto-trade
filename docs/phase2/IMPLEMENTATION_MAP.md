# Mapa de implementação da Fase 2

Linhas referentes ao código desta entrega; módulos operacionais originais não são importados pelo laboratório.

| Arquivo | Funções/classes principais e linhas |
|---|---|
| research_platform/__init__.py |  |
| research_platform/app.py | Login:23, Backtest:26, Preferences:40, create_app:45 |
| research_platform/auth.py | Auth:19, current_user:75, researcher:79 |
| research_platform/common.py | clean:7, dumps:16, rows:17, audit:19 |
| research_platform/config.py | Settings:13, connection_url:27, engine_for:32, guard_database:36 |
| research_platform/jobs.py | Jobs:14 |
| research_platform/lake.py | Lake:11 |
| research_platform/macro.py | additional_observations:8 |
| research_platform/migration.py | MigrationError:14, canonical:17, digest:24, convert:28, migrate:52, fixture:101 |
| research_platform/multiasset.py | ConversionUnavailable:9, Quote:11, CurrencyGraph:16, CurrencyLedger:44, MarketCosts:65, point_in_time:75 |
| research_platform/opportunities.py | assess:7, select:33 |
| research_platform/passive.py | snapshot_cycles:9 |
| research_platform/provenance.py | code_provenance:5 |
| research_platform/public_data.py | asset_class:14, PublicCollector:17 |
| research_platform/regimes.py | features:6 |
| research_platform/rotation.py | floor_quantity:9, monthly_targets:13, simulate_rotation:25 |

Frontend: frontend/src/research/ResearchApp.tsx, Charts.tsx e research.css. Entrada preserva modo legado viaflag explícita. Scripts são separados em provisionamento, bootstrap, fixtures/backup, coletores, experimentos, testes, homologação e startup local. simulation/engine.py apenas adiciona cancelamento cooperativo; risk/__init__.py usa exports lazy para que filtros puros não carreguem configurações operacionais.
