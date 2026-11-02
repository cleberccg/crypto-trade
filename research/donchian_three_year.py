"""Frozen original Donchian experiment. --freeze precedes --run; no LIVE activation.

One artifact contains immutable protocol, all fills/rejections and final report.
Database session is read-only and disposed BEFORE any simulation. No API calls.
"""
from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal, ROUND_DOWN
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from research.pullback_short_term import bootstrap

bootstrap()
import numpy as np
import pandas as pd
import psutil
from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url

from research.adaptive_regime_study import DonchianEvents, Sizing, events
from research import spot_market_selection as market
from scripts.maintain_spot_history import load_dev_series, audit, START, HOLDOUT
from backtesting.engine import BacktestConfig, BacktestEngine
from config.settings import settings
from execution.short_term import LiveSizingAdapter
from strategies.classic_catalog_strategies import ClassicDonchianBreakoutStrategy

ARTIFACT = ROOT / "optimization/results/donchian_three_year.json"
SYMBOLS = ("SOL/USDT", "SUI/USDT", "UNI/USDT")
TIMEFRAMES = ("1h", "2h", "4h")
CAPITALS = (28, 37)
YEARS = (("Y1", "2023-06-01", "2024-06-01"), ("Y2", "2024-06-01", "2025-06-01"), ("Y3", "2025-06-01", "2026-06-01"))
PROTECTED = ("strategies/classic_catalog_strategies.py", "risk/risk_manager.py", "risk/position_sizer.py",
             "execution/short_term.py", "execution/live_risk_service.py", "execution/live_trading_service.py",
             "market_data/daemon.py", "backtesting/engine.py", "research/adaptive_regime_study.py",
             "research/pullback_short_term.py", "scripts/maintain_spot_history.py")
INPUT_ARCHIVE = ROOT / "optimization/results/spot_market_selection.jsonl.gz"
HISTORY_REPORT = ROOT / "optimization/results/spot_history_maintenance.json"


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, default=str)


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(payload):
    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    # Single artifact; crash resume is by completed run keys. No permanent temp copies.
    temporary = ARTIFACT.with_suffix(".json.tmp")
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False, default=str), encoding="utf-8")
        temporary.replace(ARTIFACT)
    finally:
        temporary.unlink(missing_ok=True)


def filter_inputs():
    """Reuse verified public market evidence, not current or holdout candles."""
    output = {}
    with gzip.open(INPUT_ARCHIVE, "rt", encoding="utf-8") as stream:
        for line in stream:
            record = json.loads(line)
            if record["kind"] != "symbol":
                continue
            data = record["data"]
            symbol = data["symbol"]["symbol"]
            if symbol not in {s.replace("/", "") for s in SYMBOLS}:
                continue
            books = [market.book_metrics(b) for b in data["books"]]
            costs = market.cost_estimate(books)
            half_spread = costs["worst_observed_spread_pct"] / 200
            impact = costs["worst_impact_per_side_pct"] / 100
            output[symbol] = {"filters": data["symbol"]["filters"], "half_spread": half_spread,
                              "impact_floor": impact, "base": .001 + half_spread + max(.0002, impact),
                              "stress": .001 + half_spread + max(.0008, 2 * impact), "book_evidence": books}
    assert len(output) == 3
    return output


def freeze():
    if ARTIFACT.exists():
        raise FileExistsError("Frozen artifact exists: never overwrite protocol")
    history = json.loads(HISTORY_REPORT.read_text(encoding="utf-8"))
    assert history["status"] == "COMPLETED"
    inputs = filter_inputs()
    protocol = {
        "version": "ClassicDonchianBreakout-v1-original-three-year-20261019",
        "created_utc": pd.Timestamp.now(tz="UTC").isoformat(),
        "strategy": {"class": "ClassicDonchianBreakoutStrategy", "catalog_version": "v1", "donchian_window": 20,
                     "entry": "close > rolling20(high).max.shift(1), score1; actual original class called",
                     "exit": "original HOLD; engine risk SL=signal_close*0.98, TP=signal_close*1.04, trailing=0.015",
                     "selection": "Only original A/v1; no B/C regime gates, no indicator tuning"},
        "matrix": {"symbols": SYMBOLS, "timeframes": TIMEFRAMES, "capitals": CAPITALS, "costs": ["base", "stress"],
                   "years": YEARS, "capital_configurations": 18, "backtests": 108,
                   "count_clarification": "9 paths x 2 capitals =18 configurations total, not18 per capital; each x2cost x3years"},
        "execution": {"entry": "closed decision i-1 -> next open i; retain original signal-price SL/TP, gap-invalid levels rejected by unchanged risk",
                      "events": "reuse adaptive_regime_study.events: open then OHLC/close at next boundary minus1second",
                      "stops": "existing BacktestEngine conservative_stop_gaps=True; SL before TP on dual touch, gap SL=min(open,stop); TP no favorable gap improvement",
                      "trailing": "existing highest observed open/close, NOT intrabar high; close/open sampled trailing fills at observed mark plus modeled costs; no tick path reconstruction",
                      "final": "forced final close of each year; last opening cannot enter; no balances/positions carried between years",
                      "warmup": "20 complete preceding bars + one-bar signal delay; Y1 first eligible open at index21; Y2/Y3 use prior DEV past and may trade at yearly start",
                      "intrabar_order": "engine stop/target/trailing ordering preserved; no same-event reentry because signals only at open",
                      "position": "one long Spot position, no leverage, no short, independent portfolios not summed as a portfolio"},
        "costs": {"fee_each_side": .001, "BNB_VIP_discount": False, "spread": "half worst measured spread of preserved20261019 snapshots per side",
                  "slippage_base": "max(2bps,measured impact)", "slippage_stress": "max(8bps,2*impact)",
                  "charging": "proportional debit on entry+exit notional; fee fields of engine represent TOTAL friction; no double price charge",
                  "limits": "public snapshots are not historical orderbooks; fees assumed standard taker, not private account verified"},
        "sizing": {"reuse": "LiveSizingAdapter plus existing Sizing subclass; RiskManager/PositionSizer unchanged",
                   "risk_pct": .01, "stake_pct": .30, "small_account_mode": True, "reserve_USDT": 4,
                   "min_operational": 7, "max_operational_setting": 10, "notional_buffer": .40,
                   "capital_base": "min(actual cash,initial capital); profit does not expand sizing; maxOperational10 NOT hard cap",
                   "filters": "LOT_SIZE,MARKET_LOT_SIZE,MIN_NOTIONAL/NOTIONAL at entry and exit; further audit sellable qty after fee in base",
                   "market_constraints": "MARKET internal stops, no resting limit order -> PRICE_FILTER/PERCENT_PRICE for limit price not applied; full snapshots retained. Dynamic avgPriceMins reference approximated by fill; historical filters/account permissions/order counts not provable",
                   "exit_failure": "accounting fill retained as CONDITIONAL hypothetical; any exit filter failure vetoes candidate, not claimed executable"},
        "approval": {"minimum_total_trades_each_cost_capital": 150, "minimum_trades_each_year": 30,
                     "net_each_year_each_cost_gt": 0, "aggregate_base_pf_min": 1.20, "aggregate_stress_pf_min": 1.10,
                     "max_yearly_drawdown_pct": 15, "top3_share_positive_profits_max": .35,
                     "net_without_best3_each_year_each_cost_gt": 0, "exit_filter_failures_max": 0,
                     "bootstrap_mean_lower_gt": 0, "must_pass_both_capitals": True,
                     "classification": "REJEITADA if aggregate net<=0 in base/stress, Y3 net<=0, >=2nonpositive years, exit failures or DD>15%; otherwise INCONCLUSIVA unless EVERY candidate gate passes. Insufficient counts alone imply inconclusive, never approval",
                     "no_auto_deployment": True},
        "statistics": {"bootstrap": "20000 seeded20261019 circular blocks of5 consecutive trades, stratified by calendar year; mean-net per trade; one-sided lower quantile0.05/18; individual capital paths never pooled",
                       "family": "Bonferroni18 capital paths; primary endpoint aggregate stress expectancy. Other periods/costs diagnostics only; no independence assumption between assets/timeframes/capitals",
                       "limits": "30 trades only screen; serial dependence beyond5 and all prior searches not controlled; bootstrap conditional on realized sizing and fills; daily marks omit intrabar equity extrema; no statistical proof of universal edge",
                       "prior_use": "Donchian/Pullback/Bollinger June2025-May2026; market selection/regimes July-Aug2025 SOL,SUI,UNI; older autonomous/external research also touched preJune2026. No year claimed virgin independent holdout. Universe selected from current survivors; selection bias"},
        "data": {"start": str(START), "end_exclusive": str(HOLDOUT), "loader": "scripts.maintain_spot_history.load_dev_series",
                 "holdout": "Never queried >=2026-06-01; all DB sessions read-only; no reserved mixed CSV opened",
                 "history_report_sha256": sha(HISTORY_REPORT), "canonical_hashes": {s: {tf: history["symbols"][s]["timeframes"][tf]["canonical"]["sha256"] for tf in TIMEFRAMES} for s in SYMBOLS}},
        "inputs": inputs, "source_hashes": {p: sha(ROOT / p) for p in PROTECTED},
        "runner_sha256": sha(Path(__file__)), "market_evidence_sha256": sha(INPUT_ARCHIVE),
        "test_sha256": sha(ROOT / "tests/test_donchian_three_year.py"),
    }
    save({"protocol": protocol, "protocol_sha256": digest(protocol), "state": "FROZEN_BEFORE_ANY_BACKTEST", "runs": [], "classifications": []})
    print("FROZEN", protocol["created_utc"], digest(protocol), flush=True)


def prepare(frame, timeframe):
    original = ClassicDonchianBreakoutStrategy()
    calculated = original.calculate(frame)
    enriched = frame.copy()
    enriched["signal_close"] = frame.close.shift(1)
    enriched["signal_donchian"] = calculated.donchian_high.shift(1)
    enriched["buy"] = (frame.close > calculated.donchian_high).shift(1, fill_value=False)
    enriched["sell"] = False
    expanded = events(enriched, pd.Timedelta(timeframe))
    expanded.iloc[-2, expanded.columns.get_loc("buy")] = False
    expanded.iloc[-1, expanded.columns.get_loc("horizon")] = True
    expanded.iloc[-1, expanded.columns.get_loc("sell")] = True
    return expanded


def run_one(frame, timeframe, symbol, capital, cost, filters, start, end):
    start, end = pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC")
    assert START <= start < end <= HOLDOUT
    lo = frame.index.searchsorted(start)
    hi = frame.index.searchsorted(end)
    warm_start = max(0, lo - 21)
    expanded = prepare(frame.iloc[warm_start:hi], timeframe)
    first = max(lo - warm_start, 21)
    adapter = Sizing(symbol.replace("/", ""), filters, capital, cost, trailing=True)
    engine = BacktestEngine(DonchianEvents(), BacktestConfig(initial_capital=capital, fee_pct=cost,
                            warmup_bars=first * 2, conservative_stop_gaps=True), adapter)
    execution_log = {}
    engine._write_execution_diagnostic = lambda counts, reasons, flow: execution_log.update(counters=counts, reasons=reasons, flow=flow)
    result = engine.run(expanded, symbol=symbol, timeframe=timeframe)
    fills = result.trades
    check = LiveSizingAdapter(symbol.replace("/", ""), filters, cost)
    step = Decimal(next(f["stepSize"] for f in filters if f["filterType"] == "LOT_SIZE"))
    exit_failures, base_fee_failures = [], []
    for trade in fills:
        entry, exit_ = pd.Timestamp(trade["entry_time"]), pd.Timestamp(trade["exit_time"])
        assert start <= entry <= exit_ < end
        assert trade["entry_bar"] % 2 == 0
        previous = entry - pd.Timedelta(timeframe)
        trade["decision_open"] = previous.isoformat()
        trade["decision_confirmed_at"] = entry.isoformat()
        trade["holding_hours"] = (exit_ - entry).total_seconds() / 3600
        trade["gross"] = trade["quantity"] * (trade["exit_price"] - trade["entry_price"])
        trade["cost"] = trade["entry_fee"] + trade["exit_fee"]
        assert abs(trade["gross"] - trade["cost"] - trade["pnl"]) < 1e-8
        check.validate_quantity(trade["quantity"], trade["entry_price"])
        try:
            check.validate_quantity(trade["quantity"], trade["exit_price"])
        except ValueError as exc:
            exit_failures.append({"time": str(exit_), "reason": str(exc)})
        sellable = (Decimal(str(trade["quantity"])) * Decimal(".999") / step).to_integral_value(rounding=ROUND_DOWN) * step
        try:
            check.validate_quantity(sellable, trade["exit_price"])
        except ValueError as exc:
            base_fee_failures.append({"time": str(exit_), "reason": str(exc)})
        trade["entry_time"], trade["exit_time"] = entry.isoformat(), exit_.isoformat()
    realized = sum(t["pnl"] for t in fills)
    assert abs(realized - (float(result.equity_curve.iloc[-1]) - capital)) < 1e-7, "Unliquidated position/accounting mismatch"
    eq = np.r_[capital, result.equity_curve.to_numpy()]
    costs_by_symbol = filter_inputs_cached[symbol.replace("/", "")]
    metrics = statistics(fills, capital, eq, (end - start).days, cost, costs_by_symbol["half_spread"])
    metrics.update(entry_rejections=adapter.rejected, rejection_reasons=dict(adapter.reasons),
                   exit_filter_failures=len(exit_failures), fee_in_base_exit_failures=len(base_fee_failures),
                   first_eligible_open=str(expanded.index[first * 2]), last_event=str(expanded.index[-1]),
                   exit_failure_details=exit_failures, fee_base_failure_details=base_fee_failures)
    return {"metrics": metrics, "trades": fills, "execution_log": execution_log,
            "equity_sha256": hashlib.sha256(np.asarray(eq, dtype="float64").tobytes()).hexdigest()}


def statistics(trades, capital, equity, days, cost, halfspread):
    pnl = np.asarray([t["pnl"] for t in trades], dtype=float)
    gain, loss = pnl[pnl > 0].sum(), -pnl[pnl < 0].sum()
    best = np.sort(pnl[pnl > 0])[-3:]
    friction = sum(t["cost"] for t in trades)
    peak = np.maximum.accumulate(equity)
    return {"trades": len(trades), "profit_factor": float(gain / loss) if loss else None,
            "pf_status": "finite" if loss else ("no_losses" if gain else "no_trades"),
            "net_USDT": float(pnl.sum()), "gross_USDT": sum(t["gross"] for t in trades),
            "return_pct": float(pnl.sum() / capital * 100), "expectancy_USDT": float(pnl.mean()) if len(pnl) else None,
            "win_rate_pct": float((pnl > 0).mean() * 100) if len(pnl) else None,
            "max_drawdown_pct": float(np.max(1 - equity / peak) * 100), "max_drawdown_USDT": float(np.max(peak - equity)),
            "trades_per_day": len(trades) / days, "trades_per_30days": len(trades) * 30 / days,
            "mean_holding_hours": float(np.mean([t["holding_hours"] for t in trades])) if trades else None,
            "costs_total": friction, "fees": friction * .001 / cost, "spread": friction * halfspread / cost,
            "slippage": friction * (cost - .001 - halfspread) / cost,
            "top1_share_gross_winning_net_pnl": float(best[-1] / gain) if gain else None,
            "top3_share_gross_winning_net_pnl": float(best.sum() / gain) if gain else None,
            "net_without_best3": float(pnl.sum() - best.sum()), "days": days}


def bootstrap_lower(year_trades):
    arrays = [np.asarray([t["pnl"] for t in group]) for group in year_trades]
    if any(len(a) < 30 for a in arrays):
        return None
    rng = np.random.default_rng(20261019)
    total = np.zeros(20000)
    count = sum(map(len, arrays))
    for arr in arrays:
        starts = rng.integers(0, len(arr), size=(20000, (len(arr) + 4) // 5))
        indexes = (starts[..., None] + np.arange(5)) % len(arr)
        total += arr[indexes.reshape(20000, -1)[:, :len(arr)]].sum(axis=1)
    return float(np.quantile(total / count, .05 / 18))


def classify(rows):
    output = []
    for symbol in SYMBOLS:
        for tf in TIMEFRAMES:
            capital_results = []
            for capital in CAPITALS:
                diagnostic = {}
                reasons = []
                reject = False
                for scenario in ("base", "stress"):
                    group = [r for r in rows if (r["symbol"], r["timeframe"], r["capital"], r["scenario"]) == (symbol, tf, capital, scenario)]
                    group.sort(key=lambda r: r["year"])
                    assert len(group) == 3
                    trades = [t for r in group for t in r["trades"]]
                    net = sum(t["pnl"] for t in trades)
                    gains = sum(max(t["pnl"], 0) for t in trades)
                    loss = -sum(min(t["pnl"], 0) for t in trades)
                    pf = gains / loss if loss else None
                    lower = bootstrap_lower([r["trades"] for r in group])
                    no_best3 = net - sum(sorted((max(0, t["pnl"]) for t in trades), reverse=True)[:3])
                    diagnostic[scenario] = {"trades": len(trades), "net_USDT": net, "pf": pf,
                                            "yearly_net": [r["metrics"]["net_USDT"] for r in group],
                                            "net_without_best3": no_best3, "bootstrap_FWER_lower_expectancy": lower}
                    if net <= 0 or group[-1]["metrics"]["net_USDT"] <= 0 or sum(r["metrics"]["net_USDT"] <= 0 for r in group) >= 2:
                        reject = True
                        reasons.append(scenario + ":aggregate_or_final_year_negative_or_two_losing_years")
                    if len(trades) < 150 or any(r["metrics"]["trades"] < 30 for r in group):
                        reasons.append(scenario + ":insufficient_sample")
                    if any(r["metrics"]["net_USDT"] <= 0 for r in group):
                        reasons.append(scenario + ":not_all_years_positive")
                    if pf is None or pf < (1.2 if scenario == "base" else 1.1):
                        reasons.append(scenario + ":PF_below_gate")
                    if any(r["metrics"]["net_without_best3"] <= 0 or (r["metrics"]["top3_share_gross_winning_net_pnl"] or 1) > .35 for r in group):
                        reasons.append(scenario + ":concentrated_or_negative_without_best3")
                    if lower is None or lower <= 0:
                        reasons.append(scenario + ":familywise_expectancy_not_positive")
                    if any(r["metrics"]["exit_filter_failures"] or r["metrics"]["fee_in_base_exit_failures"] or r["metrics"]["max_drawdown_pct"] > 15 for r in group):
                        reject = True
                        reasons.append(scenario + ":operational_or_drawdown_failure")
                label = "REJEITADA" if reject else ("INCONCLUSIVA" if reasons else "CANDIDATA À VALIDAÇÃO")
                capital_results.append({"capital": capital, "classification": label, "reasons": reasons, "aggregate": diagnostic})
            label = "CANDIDATA À VALIDAÇÃO" if all(r["classification"] == "CANDIDATA À VALIDAÇÃO" for r in capital_results) else ("REJEITADA" if all(r["classification"] == "REJEITADA" for r in capital_results) else "INCONCLUSIVA")
            output.append({"symbol": symbol, "timeframe": tf, "classification": label, "by_capital": capital_results})
    return output


def readonly_engine(url):
    parsed = make_url(url)
    if parsed.host not in ("localhost", "127.0.0.1") or parsed.database != "crypto_bot" or parsed.get_backend_name() != "mysql":
        raise ValueError("Only existing local shared MySQL candles; no other infrastructure")
    engine = create_engine(url, connect_args={"init_command": "SET SESSION TRANSACTION READ ONLY"}, pool_size=1, max_overflow=0)

    @event.listens_for(engine, "before_cursor_execute")
    def deny_writes(conn, cursor, statement, parameters, context, executemany):
        if not statement.lstrip().upper().startswith(("SELECT ", "SHOW ", "EXPLAIN ", "SET ")):
            raise PermissionError("Research DB query is not read-only")
    return engine


def operational():
    result = {}
    for p in psutil.process_iter(["name", "cmdline"]):
        try:
            args = p.info["cmdline"] or []
            if (p.info["name"] or "").lower() in ("python.exe", "pythonw.exe") and any(Path(a).name == "main.py" for a in args) and any(a in ("live", "market-data-daemon") for a in args):
                result[str(p.pid)] = p.create_time()
        except psutil.Error:
            pass
    return result


def run(url):
    global filter_inputs_cached
    payload = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    protocol = payload["protocol"]
    assert digest(protocol) == payload["protocol_sha256"]
    assert sha(Path(__file__)) == protocol["runner_sha256"], "Runner changed after freeze"
    assert sha(ROOT / "tests/test_donchian_three_year.py") == protocol["test_sha256"]
    assert all(sha(ROOT / path) == expected for path, expected in protocol["source_hashes"].items())
    assert sha(HISTORY_REPORT) == protocol["data"]["history_report_sha256"]
    assert settings.risk.default_stop_loss_pct == .02 and settings.risk.risk_reward_ratio == 2
    assert settings.risk.default_trailing_stop_pct == .015 and settings.trading.stake_amount_pct == .30
    assert settings.risk.max_risk_per_trade_pct == .01 and settings.small_account_mode
    before_processes = operational()
    env_stat = (ROOT / ".env").stat()
    proc = psutil.Process()
    if sys.platform == "win32":
        proc.nice(psutil.IDLE_PRIORITY_CLASS)
        proc.cpu_affinity([proc.cpu_affinity()[-1]])
    filter_inputs_cached = protocol["inputs"]
    engine = readonly_engine(url)
    frames = {}
    try:
        for symbol in SYMBOLS:
            for tf in TIMEFRAMES:
                frame = load_dev_series(engine, symbol, tf)
                quality = audit(frame, tf, START, HOLDOUT)
                assert quality["sha256"] == protocol["data"]["canonical_hashes"][symbol][tf]
                assert all(quality[k] == 0 for k in ("missing", "duplicates", "invalid_ohlcv", "off_grid"))
                frames[symbol, tf] = frame
        payload["quality"] = {s + "|" + tf: audit(f, tf, START, HOLDOUT) for (s, tf), f in frames.items()}
    finally:
        engine.dispose()

    def guard(event_name, args):
        if event_name in ("socket.connect", "socket.bind", "socket.getaddrinfo", "subprocess.Popen", "os.system"):
            raise PermissionError("Offline frozen backtests: network/process prohibited")
        if event_name == "open" and isinstance(args[0], (str, bytes)):
            path = Path(os.fsdecode(args[0])).resolve()
            if path.name.startswith(".env") or path == ROOT / "data/binance_spot_extended_klines.csv.gz":
                raise PermissionError("LIVE secrets/mixed holdout archive forbidden")
            mode, flags = args[1:3]
            writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC))
            if writing and path not in (ARTIFACT, ARTIFACT.with_suffix(".json.tmp")):
                raise PermissionError("Write outside single experiment artifact")
    sys.addaudithook(guard)
    payload["state"] = "RUNNING"
    done = {(r["symbol"], r["timeframe"], r["capital"], r["year"], r["scenario"]) for r in payload["runs"]}
    begun = time.monotonic()
    for symbol in SYMBOLS:
        for tf in TIMEFRAMES:
            frame = frames[symbol, tf]
            # Causal prefix equality and adversarial future perturbation: original channels only.
            original = ClassicDonchianBreakoutStrategy()
            enriched = original.calculate(frame)
            prefix = original.calculate(frame.iloc[:500])
            pd.testing.assert_frame_equal(enriched.iloc[:500], prefix)
            perturbed = frame.copy()
            perturbed.iloc[500:, perturbed.columns.get_indexer(["open", "high", "low", "close"])] *= 2
            pd.testing.assert_frame_equal(original.calculate(perturbed).iloc[:500], prefix)
            for capital in CAPITALS:
                for year, start, end in YEARS:
                    for scenario in ("base", "stress"):
                        key = symbol, tf, capital, year, scenario
                        if key in done:
                            continue
                        assert operational() == before_processes, "Operational PID changed; stop research only"
                        assert proc.memory_info().rss < 1300 * 1024 ** 2
                        costs = protocol["inputs"][symbol.replace("/", "")]
                        result = run_one(frame, tf, symbol, capital, costs[scenario], costs["filters"], start, end)
                        result.update(symbol=symbol, timeframe=tf, capital=capital, year=year, start=start, end_exclusive=end,
                                      scenario=scenario, cost_per_side=costs[scenario])
                        payload["runs"].append(result)
                        save(payload)
                        m = result["metrics"]
                        print(len(payload["runs"]), "/108", key, "N", m["trades"], "net", round(m["net_USDT"], 6), flush=True)
    payload["classifications"] = classify(payload["runs"])
    assert len(payload["runs"]) == 108
    assert all(sha(ROOT / path) == expected for path, expected in protocol["source_hashes"].items())
    assert operational() == before_processes
    now = (ROOT / ".env").stat()
    assert (now.st_size, now.st_mtime_ns) == (env_stat.st_size, env_stat.st_mtime_ns)
    payload["verification"] = {"causal_prefix_and_future_perturbation": True, "accounting_all_runs": True,
                               "holdout_not_queried": True, "network_after_readonly_load": 0, "database_DML": 0,
                               "protected_sources_unchanged": True, "env_stat_unchanged": True,
                               "operational_PIDs_unchanged": before_processes,
                               "elapsed_simulation_seconds": time.monotonic() - begun}
    payload["state"] = "COMPLETED"
    payload["report"] = report(payload)
    payload["results_sha256"] = digest(payload["runs"])
    save(payload)
    print("COMPLETED", Counter(x["classification"] for x in payload["classifications"]), flush=True)


def report(payload):
    lines = ["# ClassicDonchianBreakout original — três anos DEV", "",
             "Protocolo SHA256: " + payload["protocol_sha256"],
             "108 backtests fixos; 3 ativos x3 TF x2 capitais x3 anos x2 custos. Nenhum holdout independente foi consumido.",
             "PnL, PF e expectativa líquidos; custos incluem fee+spread+slippage, sem desconto. Carteiras independentes, não somar como carteira.",
             "", "## Matriz anual completa", "", "|Ativo|TF|Capital|Ano|Custo|N|PF|Net USDT|Ret %|Exp|Win %|DD %|Trades/30d|Horas|Custos|Sem top3|Rejeições|Falha saída|",
             "|" + "---|" * 18]
    def fmt(x):
        return "—" if x is None else (f"{x:.6f}" if isinstance(x, float) else str(x))
    for r in payload["runs"]:
        m = r["metrics"]
        vals = [r["symbol"], r["timeframe"], r["capital"], r["year"], r["scenario"], m["trades"], m["profit_factor"], m["net_USDT"], m["return_pct"], m["expectancy_USDT"], m["win_rate_pct"], m["max_drawdown_pct"], m["trades_per_30days"], m["mean_holding_hours"], m["costs_total"], m["net_without_best3"], m["entry_rejections"], m["exit_filter_failures"]]
        lines.append("|" + "|".join(fmt(x) for x in vals) + "|")
    lines += ["", "## Classificação por combinação"]
    for x in payload["classifications"]:
        lines.append(f"- {x['symbol']} {x['timeframe']}: {x['classification']}")
        for cap in x["by_capital"]:
            lines.append(f"  - {cap['capital']} USDT: {cap['classification']}; motivos: {', '.join(cap['reasons'])}")
    lines += ["", "## Limitações e decisão", "Anos reutilizados não são holdout independente; ativos correlacionados não são replicações independentes. Snapshot atual de filtros/spread não é reconstrução de2023-2026. DD marcado open/close, não extrema intrabar. Trailing amostrado conforme motor; OHLC não informa sequência de ticks. Comissão-base/dust são teste adicional, não contabilidade principal. Capital reiniciado anualmente: soma anual é lucro de experiências independentes, não retorno composto de3anos. Aquecimento inicial21 barras; não há operações antes da janela. Não há nova variante, seletor ou otimização."]
    candidates = [x for x in payload["classifications"] if x["classification"] == "CANDIDATA À VALIDAÇÃO"]
    lines.append("Próxima ação: validação independente prospectiva com protocolo separado, sem ativação LIVE." if candidates else "Nenhuma combinação demonstrou vantagem suficiente. Encerrar esta pesquisa; não criar variantes ou otimizações automaticamente. Nenhuma promoção PAPER/LIVE.")
    return "\n".join(lines)


filter_inputs_cached = {}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freeze", action="store_true")
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--db-url", default="mysql+pymysql://root@127.0.0.1:3306/crypto_bot")
    args = parser.parse_args()
    if args.freeze == args.run:
        parser.error("Choose exactly --freeze or --run")
    freeze() if args.freeze else run(args.db_url)