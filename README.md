# CryptoTrade

![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/UI-React%20%2B%20TypeScript-149ECA?logo=react&logoColor=white)

CryptoTrade is a modular Python platform for researching, simulating and monitoring cryptocurrency trading strategies on Binance Spot. It combines a custom backtesting engine, paper trading, risk controls, research orchestration and a React dashboard.

The project demonstrates Python service design, exchange API integration, event-driven workflows, SQL persistence, automated testing and full-stack development. It connects to a centralized exchange. Blockchain transactions, smart contracts and wallet connections are outside its current scope.

## Implemented capabilities

- Public Binance Spot OHLCV downloads and a market-data ingestion daemon.
- Discoverable strategy registry, shared strategy interfaces and technical indicators.
- Bar-by-bar backtesting with configurable fees, position sizing, stops, equity charts and trade logs.
- Historical paper simulation and paper-live services using stored market data and a simulated broker.
- Parameter-grid optimization, statistical validation, checkpoints and execution recovery services.
- Binance order execution with explicit real-order arming, portfolio-based sizing and exchange-filter checks.
- FastAPI REST/WebSocket endpoints, JWT authentication, SQLAlchemy repositories and structured logging.
- React screens for account/position monitoring, candles, engine diagnostics and execution history.
- Optional Telegram notifications for research/execution events.

Implementation depth varies. Several auxiliary dashboard routes use mock contracts; see [current limitations](#current-limitations).

## Dashboard preview

Real browser captures of the existing frontend, rendered with isolated synthetic fixtures. No account, operational database or trading worker was connected. The existing LIVE label belongs to the interface; it does not indicate live execution in these captures. Financial results are intentionally unavailable.

![Dashboard with synthetic data and disabled process controls](docs/images/dashboard-synthetic.png)

![Backtest list with a synthetic record and no financial results](docs/images/backtests-synthetic.png)

See [capture provenance and reproduction](docs/images/README.md).

## Technology stack

| Layer | Technology and role |
| --- | --- |
| Backend | Python 3.12+, FastAPI, Uvicorn, PyJWT |
| Exchange | CCXT adapters for Binance Spot; public REST data collection |
| Data and indicators | pandas, NumPy, custom EMA/RSI/ATR/MACD/Bollinger implementations; `ta` is also declared |
| Persistence | SQLAlchemy 2, SQLite for local development, PyMySQL for MySQL/MariaDB |
| Frontend | React 18, TypeScript, Vite 5, Material UI, TanStack Query, React Router, Recharts |
| Reporting | Matplotlib, Plotly, JSON/CSV and report artifacts |
| Verification | pytest, pytest-cov, pytest-asyncio; standalone offline safety suites |

The primary backtest engine is implemented in `backtesting/engine.py`; it does not delegate execution to the similarly named third-party package. `python-binance` is declared, but the primary exchange adapter uses CCXT. PostgreSQL appears in older documentation; its driver is not supplied by the current requirements and it is not the default setup.

## Architecture

```mermaid
flowchart TD
    Public[Binance Spot public data] --> Data[Exchange data adapters / ingestion]
    Data --> DB[(SQLAlchemy / SQL database)]
    CLI[Python CLI] --> Research[Research / optimizer / validation]
    Research --> BT[Custom backtest engine]
    DB --> BT
    Strategies[Strategy registry / indicators] --> BT
    Strategies --> Paper[Paper trader / simulated broker]
    DB --> Paper
    Risk[Risk manager / position sizer] --> BT
    Risk --> Paper
    Strategies --> Live[Live trading service]
    Risk --> Live
    Live --> Guard[Order executor / explicit real-order guard]
    Guard --> Private[Binance Spot authenticated API]
    Research --> Events[Event bus / persistence listeners]
    Events --> DB
    Events --> Logs[Structured logging / optional Telegram]
    Manager[Execution manager / checkpoints / watchdog] --> Research
    DB --> API[FastAPI / REST / WebSocket]
    API --> UI[React dashboard]
    Mocks[Auxiliary mock contracts] -.-> API
```

The diagram shows module responsibilities, not a claim that every strategy or route is enabled in every mode. The operational monitor also reads process/log state and exposes guarded process-start controls: `API_DASHBOARD_READONLY` does not mean that all endpoints are read-only.

### Module organization

| Directory | Responsibility |
| --- | --- |
| `config/`, `database/` | Environment-backed settings, schema bootstrap, models, repositories and history |
| `exchange/`, `market_data/` | Binance adapters, public data and ingestion |
| `indicators/`, `strategies/`, `strategy_catalog/` | Calculations, shared strategy interface, registry and catalog |
| `backtesting/`, `paper_trading/`, `execution/` | Historical simulation, simulated execution and guarded live execution |
| `risk/`, `monitoring/` | Sizing, portfolio value, risk checks and diagnostics |
| `optimizer/`, `validation/`, `research/` | Parameter exploration, validation protocols and research tools |
| `core/events/`, `execution_manager/` | Events, orchestration, checkpoints and recovery |
| `logging_service/`, `notifications/` | Multiprocess logging and notification delivery |
| `webapi/`, `frontend/` | API services and browser dashboard |
| `jobs/`, `scheduler/`, `timeline/`, `scanner/`, `activation/` | Supporting services, prepared contracts and readiness checks |
| `tests/`, `docs/` | Verification and technical documentation |

## Binance integration

`BinanceMarketDataClient` retrieves public mainnet data without private credentials. `BinanceClient` uses CCXT for authenticated Spot operations and enables sandbox mode when `BINANCE_TESTNET=true`. Public historical collection is independent of that sandbox setting.

Execution includes balance providers, quantity/notional checks, order persistence and reconciliation. Real orders require explicit process-local arming through the live CLI's `--enable-real-orders` option. No live-start command is provided here. Do not use operational launchers or dashboard startup controls to preview the project.

## Algorithmic strategies

Strategies implement `BaseStrategy` and are registered with metadata and aliases. Source implementations are the reference for behavior.

| Family | Implementations present in source |
| --- | --- |
| Trend and momentum | TrendV1, TrendV2, SuperTrendV1, Sma200RegimeGated |
| Breakout and mean reversion | BreakoutV1, MeanReversionV1, MaDeviationReversal |
| Classic catalog | EMA/SMA crossovers, MACD trend, RSI/Bollinger reversal, Donchian/ATR breakout, VWAP reversion, Keltner channel, dual momentum |
| Research-derived rules | ReversaoNextGenV1/V2, TradeOutcomeNextGenV1/V1_1 |

Research-derived variants may depend on local generated artifacts or specific research contexts. Registration does not imply profitability, approval for live use or equal validation across modes. See [the catalog](docs/STRATEGY_CATALOG.md) and [strategy sources](strategies/).

## Backtesting, paper trading and risk

Backtests replay candles through the custom engine and generate metrics, equity charts and trade logs. `paper` replays historical data using a simulated broker. Paper-live services consume an updated candle store. Neither proves real execution quality.

Risk modules implement risk-based sizing, stake caps, stop-loss/take-profit/trailing levels and risk/reward validation. The live path adds available-balance/reserve and Binance lot/notional constraints. Controls depend on configuration and execution path; they cannot guarantee a maximum realized loss during gaps, slippage, outages or reconciliation failures.

Fees and fill assumptions are simplified. Do not infer realistic liquidity, partial fills or a universal slippage model from historical metrics. No return or profitability claim is made.

## Installation and configuration

Use a **fresh clone in a separate directory** for evaluation. Do not copy a production `.env`, database, logs or `optimization/results/` into it. Use Python 3.12+ and a Node.js version compatible with Vite 5. The review used Python 3.13; this is not a multi-version compatibility certification.

```bash
git clone https://github.com/cleberccg/crypto-trade.git
cd crypto-trade
python -m venv .venv
```

Activate the environment and copy the template:

```powershell
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
Copy-Item .env.example .env
```

```bash
# Linux / macOS
source .venv/bin/activate
cp .env.example .env
```

```bash
python -m pip install -r requirements-dev.txt
```

Configure your **new local** `.env`:

| Variable | Evaluation guidance |
| --- | --- |
| `MODE` | Use `paper`. The loader reads `MODE`; `PAPER_TRADING` is a legacy variable, not the source of truth. |
| `BINANCE_TESTNET` | Keep `true` for authenticated sandbox adapters. Public downloads still use mainnet public data. |
| `BINANCE_API_KEY`, `BINANCE_API_SECRET` | Leave blank for offline tests/public downloads; private endpoints require separately provisioned credentials. |
| `DATABASE_URL` | Use a new `sqlite:///data/crypto_bot.db`, never an operational database. |
| `STRATEGY` | Select a registered implementation explicitly. Backtest reads this setting; paper also accepts `--strategy-name`. |
| `API_PASSWORD`, `API_JWT_SECRET` | Replace development defaults with a unique password and random secret before starting the API. Current username is hardcoded to `admin`. |
| `TELEGRAM_ENABLED` | Keep `false` unless delivery is intentionally configured. |

Create the directory and schema in the fresh clone:

```bash
python -c "from pathlib import Path; Path('data').mkdir(exist_ok=True); from database.bootstrap import bootstrap_database; bootstrap_database()"
```

### Historical research workflow

These commands write to the evaluation database/report directories. Download requires public Binance access and is subject to regional restrictions and rate limits. Dates and capital are example inputs, not account data or measured results.

```bash
python main.py download --symbol BTC/USDT --timeframe 1h --start 2024-01-01 --end 2024-02-01
python main.py backtest --symbol BTC/USDT --timeframe 1h --start 2024-01-01 --end 2024-02-01 --capital 10000
python main.py paper --strategy-name TrendV1 --symbol BTC/USDT --timeframe 1h --start 2024-01-01 --end 2024-02-01 --capital 10000
```

Set `STRATEGY=TrendV1` in the evaluation `.env` to use the same strategy for the backtest and paper examples. Generated reports are local artifacts, not portfolio performance evidence.

### API and frontend

In two terminals, from the fresh clone with its isolated database:

```bash
python -m uvicorn webapi.app:app --host 127.0.0.1 --port 8000
```

```bash
cd frontend
npm ci
npm run dev
```

Open `http://127.0.0.1:5173`; log in as `admin` with your local `API_PASSWORD`. Vite proxies `/api` and `/health` to port 8000. The standard API exposes documentation at `http://127.0.0.1:8000/docs`.

The current landing page expects the operational monitor's dashboard contract. Standard API and monitor are different application modes; a fresh standard API may not populate that page correctly. Historical backtest/analytics screens and endpoints can be inspected independently. Do not connect a real account or launch trading to fill an empty dashboard.

## Tests and build

Run in the fresh clone with a disposable database, `MODE=paper`, sandbox enabled and no private credentials. Some research imports alter process-wide environment state; suite isolation is a known limitation.

```bash
# Core regression checks
python -m pytest tests/test_indicators.py tests/test_strategies.py tests/test_risk.py tests/test_backtesting.py tests/test_database.py --no-cov

# Broad suite: standalone guards and separate MySQL lab excluded
python -m pytest --ignore=tests/test_order_capital_safety.py --ignore=tests/test_order_capital_safety_mysql.py --ignore=tests/test_legacy_close_mysql.py -k "not mysql" --no-cov

# Run these process-wide guarded suites separately
python -I -B tests/test_order_capital_safety.py
python -I -B tests/test_order_capital_safety_mysql.py
```

The second standalone suite defaults to offline checks; it does not prove InnoDB integration. `tests/test_legacy_close_mysql.py` requires an explicitly provisioned disposable MySQL lab. Never point it at an operational server. See [review results and known failures](docs/PORTFOLIO_REVIEW.md).

```bash
cd frontend
npm run build
```

## Security and privacy

- Keep credentials, backups, databases, private logs, financial exports and runtime state out of Git. Ignoring a file does not remove earlier commits.
- Separate read-only and trading credentials; disable withdrawal permissions and restrict access appropriately.
- Bind local API services to loopback. Default authentication, development CORS, browser token storage and query-string WebSocket tokens need hardening before remote exposure.
- The monitor exposes guarded process control. Treat it as an operational interface, not a public portfolio demo.
- Review research artifacts and screenshots before publishing. Current-file redaction does not clear historical exposure.

See [SECURITY.md](SECURITY.md) and [the audit scope](docs/PORTFOLIO_REVIEW.md). This is an engineering portfolio and research platform, not financial advice.

## Current limitations

- Jobs, scheduler, timeline, notification-center, scanner and several research dashboard routes use `webapi/mock_api_router.py`; UI availability does not prove live integration.
- Standard API and operational dashboard contracts are not fully aligned; no standalone sanitized demo mode is supplied.
- The CLI contains duplicate handlers and some definitions occur after its `__main__` call. Advertised research commands need individual verification.
- Research reproducibility may require local datasets/models intentionally excluded from Git.
- Python dependency ranges are not locked. No repository CI workflow or frontend automated test script was present at review time.
- Tests have collection/isolation and regression issues recorded in the review. Passing individual tests is not a production-readiness certificate.
- Historical documents describe older configurations/runs, not verified current operational state.
- No root license file is present. Reuse/distribution terms require an explicit license decision by the author; no open-source license badge is claimed.

## Technical documentation

- [Architecture and events](docs/architecture.md)
- [API reference](docs/api.md) and [frontend architecture](docs/frontend_architecture.md)
- [Execution manager](docs/execution_manager.md) and [recovery](docs/execution_recovery.md)
- [Logging](docs/logging.md) and [Telegram](docs/telegram.md)
- [Strategy catalog](docs/STRATEGY_CATALOG.md)
- [Portfolio review and validation](docs/PORTFOLIO_REVIEW.md)
