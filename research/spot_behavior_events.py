"""Frozen DEV event study, not a strategy/backtest. --freeze must precede --run.

Only this runner, its tests and ONE JSON artifact belong to this experiment.
No exchange client, settings, strategy, sizing or execution engine is imported.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from research.pullback_short_term import bootstrap

bootstrap()
import numpy as np
import pandas as pd
from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url

from indicators.atr import ATR
from indicators.bollinger import BollingerBands
from scripts.maintain_spot_history import START, HOLDOUT, load_dev_series, audit

ARTIFACT = ROOT / "optimization/results/spot_behavior_events.json"
TEST = ROOT / "tests/test_spot_behavior_events.py"
HISTORY = ROOT / "optimization/results/spot_history_maintenance.json"
SYMBOLS = ("SOL/USDT", "SUI/USDT", "ETH/USDT")
TIMEFRAMES = ("1h", "4h")
HORIZONS = (1, 3, 6, 12)
HYPOTHESES = ("A", "B", "C")
YEARS = (("Y1", "2023-06-01", "2024-06-01"), ("Y2", "2024-06-01", "2025-06-01"), ("Y3", "2025-06-01", "2026-06-01"))
COSTS = {"base": .0013, "stress": .0020}
SEED = 20261020
REPLICATES = 9999


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def protected_hashes():
    paths = [p for folder in ("strategies", "risk", "execution", "market_data")
             for p in (ROOT / folder).rglob("*.py")]
    paths += [ROOT / "main.py", ROOT / "backtesting/engine.py"]
    return {str(p.relative_to(ROOT)).replace("\\", "/"): sha(p) for p in sorted(paths)}


def save(payload):
    # No temporary files; a partial artifact fails closed on the next invocation.
    ARTIFACT.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def protocol():
    return {
        "version": "spot-behavior-events-v1-20261020",
        "scope": "OFFLINE_EVENT_STUDY_ONLY; no backtest, no optimization, no strategy, no LIVE approval",
        "universe": {"symbols": SYMBOLS, "timeframes": TIMEFRAMES, "horizons": HORIZONS, "capital_reference_USDT": 37,
                     "capital_28": "not evaluated; only after an operational research gate in a later task"},
        "data": {"start_inclusive": str(START), "end_exclusive": str(HOLDOUT),
                 "loader": "scripts.maintain_spot_history.load_dev_series; canonical complete 5m aggregates",
                 "quality_gate": "zero missing/duplicates/invalid/off-grid, exact audited canonical hash; abort otherwise",
                 "warmup": "360 first bars excluded; no history before DEV loaded; past DEV years may warm subsequent years",
                 "years": YEARS, "holdout": "NEVER_QUERIED; mixed historical archive forbidden",
                 "year_edges": "entry and full 12-bar outcome inside same year; common eligible cohort for all horizons"},
        "features": {"r_t": "ln(close_t/close_(t-1))",
                     "sigma_t": "sample std(ddof=1) of r_(t-168)..r_(t-1), strictly prior 168 bars",
                     "z_t": "r_t/sigma_t (not centered); sigma must be positive",
                     "volume_ratio": "volume_t / median(volume_(t-168)..volume_(t-1)); positive reference required",
                     "bandwidth": "existing BollingerBands(20,2).bandwidth using closed candles through t",
                     "compression": "bandwidth_t <= q20(bandwidth_(t-168)..bandwidth_(t-1)); 3 consecutive compressed bars",
                     "volatility_regime": "sigma_t vs q25,q50,q75 of sigma_(t-168)..sigma_(t-1); causal quartile 0..3",
                     "ATR": "existing ATR(14), current closed t; used only for descriptive future expansion"},
        "events": {"A": "z_t >= 2 AND volume_ratio_t >= 2; every qualifying closed candle",
                   "B": "z_t <= -2; every qualifying closed candle, long-only recovery hypothesis",
                   "C": "onset of 3 consecutive compressed closed candles (run becomes true, prior run false); unconditional long diagnostic, NO direction filter",
                   "frozen_direction_probe_C": "sign of signal candle close/open predicts sign of fixed-horizon return; descriptive ONLY, cannot select a variant"},
        "execution": {"decision": "after signal candle t closes; entry open_(t+1)",
                      "exit_h": "close_(t+h), h in 1,3,6,12; full h future candles, never choose best price",
                      "gross": "close_(t+h)/open_(t+1)-1",
                      "net": "(1+gross)*(1-c)/(1+c)-1, c=total friction each side; fee on both notionals, entry cash includes fee",
                      "MFE_MAE": "max(high_(t+1)..high_(t+h))/entry-1 and min(low_(t+1)..low_(t+h))/entry-1, bounded by zero; descriptive, not executable exits",
                      "overlap": "primary ALL events, never portfolio PnL; secondary greedy keep signal t >= previous t+h, independently by hypothesis/symbol/TF/h/year",
                      "capital": "37*mean net is only hypothetical full-budget single-event cash change, NOT stake, portfolio, equity or executable sizing"},
        "costs": {"base": {"fee": .001, "half_spread": .0001, "slippage": .0002, "total_each_side": COSTS["base"]},
                  "stress": {"fee": .001, "half_spread": .0002, "slippage": .0008, "total_each_side": COSTS["stress"]},
                  "assumptions": "fixed conservative scenarios, no BNB/VIP discount; NOT historical observed execution. No orderbook >=holdout accessed; no filters/sizing simulated"},
        "baselines": {"unconditional": "same eligible asset/TF/year and fixed-horizon gross/net returns",
                      "random": "200 seeded without-replacement draws, same monthly event counts, from all eligible bars (may include events); descriptive mean interval, NOT inferential CI",
                      "time_matched": "eligible non-events same UTC entry month, weighted by event counts",
                      "primary_matched": "non-events same UTC entry month x causal sigma quartile; if pool<20 fall back to same month non-events; empty pool invalidates inference",
                      "inference_pool_uncertainty": "linearized matched-mean influence: event(r-mu_pool) minus (n_event/n_pool)*pool(r-mu_pool); summed daily, denominator event count",
                      "matching_limits": "no same-signal return matching; regime/month coarsening leaves residual confounding; full-period pool outcomes used ONLY as retrospective comparison, never signal"},
        "statistics": {"seed": SEED, "replicates": REPLICATES,
                       "primary": "calendar moving circular block bootstrap length28 DAYS, stratified by Y1/Y2/Y3; same resampled calendar days for ALL assets/TF/hypotheses/horizons",
                       "sensitivity": "same method length7 DAYS; not an alternate selected test",
                       "annual": "individual year distributions from same resamples; aggregate sums strata, never treat assets as independent",
                       "CI": "pointwise percentile95% for mean net base/stress, matched excess, positive/breakeven probabilities, gross via affine transform; not simultaneous",
                       "p": "one-sided centered bootstrap null: (1+count(bootstrap-estimate >= estimate))/(B+1); first-order asymptotic, not exact",
                       "multiplicity": "Holm FWER0.05 over ALL 144 primary tests: 3hyp x3assets x2TF x4h x2 endpoints(stress_net,stress_matched_excess). Arbitrary dependence allowed; years/base/7day diagnostics never additional selection endpoints",
                       "resolution_limit": "9999 draws -> min p0.0001; extreme tail precision limited; past research multiplicity NOT covered",
                       "robustness": "remove best1,best3,top5% (ceil) per cell/year; top1/top3 share positive net; nonoverlap; minimum counts and stability gates",
                       "distribution": "mean, median,std,p01,p05,p25,p75,p95,p99,min,max; probabilities positive and cost breakeven; MFE/MAE; P(MAE<-2*sigma_t*sqrt(h))",
                       "C_expansion": "mean true range of future h candles / ATR14_t >=1.5; direction persistence=fraction future candles close>open; compare to matched pools descriptively"},
        "decision": {"cell_promising_ALL": ["N>=150 total and >=30 EACH year", "stress net AND matched excess positive EACH year",
                         "Holm p<=0.05 for BOTH stress endpoints", "pointwise95 lower>0 for BOTH endpoints under BOTH 28day and7day blocks",
                         "base and stress mean after best3 AND top5% removal >0, total AND each year",
                         "greedy nonoverlap N>=75 total and>=15/year; stress net AND matched excess positive total AND each year",
                         "top3<=35% of positive stress net total", "no missing bootstrap denominator/pool"],
                     "cell_rejected": "N>=150 and>=30/year AND (aggregate stress net<=0 OR matched excess<=0 OR >=2 years stress net<=0 OR >=2 years matched excess<=0)",
                     "otherwise": "INCONCLUSIVA; lack of significance alone is not rejection",
                     "hypothesis_promising": "at least one predeclared horizon passes ALL gates in >=2 DISTINCT assets, same timeframe and same horizon; never pool assets or switch horizons by year",
                     "hypothesis_rejected": "ALL 24 cells rejected; otherwise inconclusive unless replication gate passes",
                     "labels": ["REJEITADA", "INCONCLUSIVA", "PROMISSORA PARA PESQUISA OPERACIONAL"],
                     "stop": "no extra hypotheses/variants after results; no LIVE approval; no operational simulation in this task"},
        "limitations": ["Y1/Y2/Y3 already partially researched, NOT independent holdout", "surviving asset universe, selection and prior-search bias",
                        "OHLCV cannot prove fills, market impact, tick path, latency, lot/notional filters, or historical liquidity",
                        "28day bootstrap may miss long memory and regime changes; few effectively independent blocks",
                        "event labels overlap across hypotheses/timeframes/assets; no independent portfolio opportunities",
                        "fixed costs can understate crash slippage; 37USDT does not imply order executability",
                        "compression expansion without net directional edge is not long-only opportunity"],
        "inspection": {"reused": ["research.pullback_short_term.bootstrap", "scripts.maintain_spot_history.load_dev_series/audit", "indicators.atr.ATR", "indicators.bollinger.BollingerBands"],
                       "reviewed_not_imported": ["research/donchian_three_year.py", "research/services/quantitative_discovery_lab.py", "research/short_term_mfe_mae_audit.py", "research/donchian_regime_20261017/run.py"],
                       "reason_new_statistics": "existing trade-block bootstrap not calendar-synchronized and no matched-pool uncertainty; event lab signal-close returns not next-open; global quantile regimes not causal"},
    }


def freeze():
    if ARTIFACT.exists():
        raise FileExistsError("Never overwrite frozen protocol")
    history = json.loads(HISTORY.read_text(encoding="utf-8"))
    assert history["status"] == "COMPLETED"
    p = protocol()
    p["created_utc"] = pd.Timestamp.now(tz="UTC").isoformat()
    p["source_hashes"] = {str(x.relative_to(ROOT)).replace("\\", "/"): sha(x) for x in
                           (Path(__file__), TEST, ROOT / "scripts/maintain_spot_history.py", ROOT / "research/pullback_short_term.py", ROOT / "indicators/atr.py", ROOT / "indicators/bollinger.py", HISTORY)}
    p["protected_hashes"] = protected_hashes()
    p["canonical_hashes"] = {s: {tf: history["symbols"][s]["timeframes"][tf]["canonical"]["sha256"] for tf in TIMEFRAMES} for s in SYMBOLS}
    save({"protocol": p, "protocol_sha256": digest(p), "state": "FROZEN_BEFORE_OUTCOMES", "results": []})
    print("FROZEN", p["created_utc"], digest(p), flush=True)


def features(frame):
    out = pd.DataFrame(index=frame.index)
    r = np.log(frame.close).diff()
    out["sigma"] = r.shift(1).rolling(168).std(ddof=1)
    out["z"] = r / out.sigma.replace(0, np.nan)
    out["volume_ratio"] = frame.volume / frame.volume.shift(1).rolling(168).median().replace(0, np.nan)
    out["bandwidth"] = BollingerBands(20, 2).calculate(frame).bandwidth
    threshold = out.bandwidth.shift(1).rolling(168).quantile(.2)
    compressed = out.bandwidth.le(threshold)
    run = compressed.rolling(3).sum().eq(3)
    out["A"] = out.z.ge(2) & out.volume_ratio.ge(2)
    out["B"] = out.z.le(-2)
    out["C"] = run & ~run.shift(1, fill_value=False)
    out["atr"] = ATR(14).calculate(frame)
    out["regime"] = sum(out.sigma.gt(out.sigma.shift(1).rolling(168).quantile(q)).astype(int) for q in (.25, .5, .75))
    out["signal_direction"] = np.sign(frame.close / frame.open - 1)
    out["eligible_feature"] = (np.arange(len(frame)) >= 360) & out.sigma.gt(0) & out.volume_ratio.notna()
    return out


def future(frame, h):
    entry = frame.open.shift(-1)
    high = pd.concat([frame.high.shift(-j) for j in range(1, h + 1)], axis=1).max(axis=1, skipna=False)
    low = pd.concat([frame.low.shift(-j) for j in range(1, h + 1)], axis=1).min(axis=1, skipna=False)
    tr = pd.concat([frame.high - frame.low, (frame.high-frame.close.shift(1)).abs(), (frame.low-frame.close.shift(1)).abs()], axis=1).max(axis=1)
    return pd.DataFrame({"gross": frame.close.shift(-h) / entry - 1,
                         "mfe": (high / entry - 1).clip(lower=0), "mae": (low / entry - 1).clip(upper=0),
                         "future_tr": pd.concat([tr.shift(-j) for j in range(1, h+1)], axis=1).mean(axis=1, skipna=False),
                         "persistence": pd.concat([(frame.close > frame.open).astype(float).shift(-j) for j in range(1,h+1)], axis=1).mean(axis=1, skipna=False)}, index=frame.index)


def net(gross, cost):
    return (1 + gross) * (1-cost) / (1+cost) - 1


def greedy(indices, horizon):
    kept, next_free = [], -1
    for i in indices:
        if i >= next_free:
            kept.append(i)
            next_free = i + horizon
    return np.asarray(kept, dtype=int)


def distribution(values):
    x = np.asarray(values, dtype=float)
    if not len(x):
        return {"n": 0, "mean": None, "median": None}
    answer = {"n": len(x), "mean": float(x.mean()), "median": float(np.median(x)),
              "std": float(x.std(ddof=1)) if len(x)>1 else None, "min": float(x.min()), "max": float(x.max())}
    answer.update({f"p{int(q*100):02}": float(np.quantile(x,q)) for q in (.01,.05,.25,.75,.95,.99)})
    return answer


def robustness(gross):
    result = {}
    for scenario, cost in COSTS.items():
        x = np.sort(net(np.asarray(gross), cost))
        winners = x[x > 0].sum()
        result[scenario] = {"without_best1": float(x[:-1].mean()) if len(x)>1 else None,
                            "without_best3": float(x[:-3].mean()) if len(x)>3 else None,
                            "without_top5pct": float(x[:-max(1,int(np.ceil(len(x)*.05)))].mean()) if len(x)>1 else None,
                            "top1_share_positive": float(max(0,x[-1])/winners) if winners else None,
                            "top3_share_positive": float(x[x>0][-3:].sum()/winners) if winners else None}
    return result


def match_reference(values, eligible, event_indices, months, regimes, regime_match=True):
    """Exact cell-weighted reference and daily influence, including pool uncertainty."""
    selected = np.zeros(len(values), dtype=bool)
    selected[event_indices] = True
    pool_mask = eligible & ~selected
    expected = np.full(len(values), np.nan)
    correction = np.zeros(len(values))
    fallback = 0
    weights = np.zeros(len(values))
    for month in np.unique(months[event_indices]):
        for regime in np.unique(regimes[event_indices][months[event_indices] == month]):
            ev = event_indices[(months[event_indices] == month) & (regimes[event_indices] == regime)]
            pool = np.flatnonzero(pool_mask & (months == month) & ((regimes == regime) if regime_match else True))
            if regime_match and len(pool) < 20:
                pool = np.flatnonzero(pool_mask & (months == month))
                fallback += len(ev)
            if not len(pool):
                continue
            mean = values[pool].mean()
            expected[ev] = mean
            correction[pool] -= len(ev)/len(pool) * (values[pool]-mean)
            weights[pool] += len(ev)/len(pool)
    valid = bool(np.isfinite(expected[event_indices]).all())
    influence = correction
    if valid:
        influence[event_indices] += values[event_indices] - expected[event_indices]
    return {"expected": expected, "influence": influence, "weights": weights, "valid": valid, "fallback": fallback}


def holm(pvalues):
    p = np.asarray(pvalues, dtype=float)
    order = np.argsort(p, kind="stable")
    adjusted = np.maximum.accumulate(p[order] * (len(p)-np.arange(len(p))))
    result = np.empty(len(p))
    result[order] = np.minimum(1, adjusted)
    return result


def interval(values):
    good = np.asarray(values)[np.isfinite(values)]
    return [float(x) for x in np.quantile(good, [.025,.975])] if len(good) else [None,None]


def block_inference(daily, counts, block_days, replicates=REPLICATES, seed=SEED):
    """Calendar synchronized circular moving blocks, stratified by year.

    daily: list of year arrays [days,cells,endpoints]. Counts [days,cells].
    Matching numerator is first-order influence, not trade-iid resampling.
    """
    rng = np.random.default_rng(seed)
    k, e = daily[0].shape[1:]
    aggregates = np.zeros((replicates,k,e))
    denominators = np.zeros((replicates,k))
    annual = []
    for values, number in zip(daily, counts):
        days = len(values)
        outputs = np.full((replicates,k,e), np.nan)
        for start in range(0,replicates,128):
            batch = min(128,replicates-start)
            origins = rng.integers(0,days,size=(batch,int(np.ceil(days/block_days))))
            indices = ((origins[:,:,None]+np.arange(block_days)) % days).reshape(batch,-1)[:,:days]
            weights = np.zeros((batch,days))
            np.add.at(weights, (np.repeat(np.arange(batch),days),indices.ravel()),1)
            numer = (weights @ values.reshape(days,-1)).reshape(batch,k,e)
            denom = weights @ number
            outputs[start:start+batch] = np.divide(numer,denom[:,:,None],out=np.full_like(numer,np.nan),where=denom[:,:,None]>0)
            aggregates[start:start+batch] += numer
            denominators[start:start+batch] += denom
        annual.append(outputs)
    combined = np.divide(aggregates,denominators[:,:,None],out=np.full_like(aggregates,np.nan),where=denominators[:,:,None]>0)
    return combined, annual


def readonly_engine(url):
    parsed = make_url(url)
    if parsed.host not in ("127.0.0.1", "localhost") or parsed.database != "crypto_bot" or parsed.get_backend_name() != "mysql":
        raise ValueError("Only existing local MySQL crypto_bot permitted")
    engine = create_engine(url, connect_args={"init_command": "SET SESSION TRANSACTION READ ONLY"}, pool_size=1,max_overflow=0)
    @event.listens_for(engine,"before_cursor_execute")
    def guard(conn,cursor,statement,parameters,context,executemany):
        if not statement.lstrip().upper().startswith("SELECT OPEN_TIME,"):
            raise PermissionError("Only bounded canonical candle SELECT permitted")
        if not START.tz_localize(None).to_pydatetime() <= parameters["a"] < parameters["b"] <= HOLDOUT.tz_localize(None).to_pydatetime():
            raise PermissionError("Query outside DEV")
        if parameters["s"] not in SYMBOLS or parameters["tf"] != "5m":
            raise PermissionError("Query outside study universe")
    return engine


def install_guard():
    phase = {"database": True}
    def guard(name,args):
        if name in ("subprocess.Popen", "os.system", "socket.bind"):
            raise PermissionError("Research cannot create processes/listeners")
        if name == "socket.connect":
            address = args[1]
            if not phase["database"] or not isinstance(address,tuple) or address[:2] != ("127.0.0.1",3306):
                raise PermissionError("Only local read-only DB during load permitted")
        if name == "open" and isinstance(args[0],(str,bytes)):
            path = Path(os.fsdecode(args[0])).resolve()
            if path.name.startswith(".env") or path == ROOT / "data/binance_spot_extended_klines.csv.gz":
                raise PermissionError("LIVE secrets/mixed archive forbidden")
            mode,flags = args[1:3]
            writing = (isinstance(mode,str) and any(c in mode for c in "wax+")) or (isinstance(flags,int) and flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC))
            if writing and path != ARTIFACT:
                raise PermissionError("Write outside single artifact forbidden")
    sys.addaudithook(guard)
    return phase


def describe(frame, feat, outcomes, chosen, h, matched):
    gross = outcomes.gross.to_numpy()[chosen]
    result = {"n": len(chosen), "frequency_per_month": len(chosen)/12,
              "gross": distribution(gross), "costs": {}, "robustness": robustness(gross) if len(gross) else {}}
    if not len(gross):
        return result
    result["prob_positive"] = float((gross>0).mean())
    result["mfe"] = distribution(outcomes.mfe.to_numpy()[chosen])
    result["mae"] = distribution(outcomes.mae.to_numpy()[chosen])
    result["prob_adverse_2sigma"] = float((outcomes.mae.to_numpy()[chosen] < -2*feat.sigma.to_numpy()[chosen]*np.sqrt(h)).mean())
    result["expansion_probability"] = float((outcomes.future_tr.to_numpy()[chosen]/feat.atr.to_numpy()[chosen] >=1.5).mean())
    result["up_candle_fraction"] = float(outcomes.persistence.to_numpy()[chosen].mean())
    result["signal_direction_accuracy"] = float((np.sign(gross)==feat.signal_direction.to_numpy()[chosen]).mean())
    for scenario,cost in COSTS.items():
        x = net(gross,cost)
        result["costs"][scenario] = {"distribution": distribution(x), "prob_breakeven": float((x>0).mean()),
                                    "single_full_budget_37USDT_mean": float(37*x.mean()),
                                    "matched_excess_mean": float((x-net(matched[chosen],cost)).mean()) if np.isfinite(matched[chosen]).all() else None}
    return result


def classify_cell(result):
    total = result["periods"]["ALL"]
    years = [result["periods"][y[0]] for y in YEARS]
    sufficient = total["n"]>=150 and all(y["n"]>=30 for y in years)
    def means(x):
        c = x.get("costs",{}).get("stress",{})
        return c.get("distribution",{}).get("mean"), c.get("matched_excess_mean")
    vals = [means(x) for x in [total,*years]]
    valid = all(a is not None and b is not None for a,b in vals)
    gates = {"sample": sufficient, "valid_pools": valid,
             "annual_positive": valid and all(a>0 and b>0 for a,b in vals),
             "holm_both": all(result["inference_28d"][k]["holm_p"]<=.05 for k in ("stress_net","stress_excess")),
             "CI_both_blocks": all(result[f"inference_{block}d"][k]["ci95"][0] is not None and result[f"inference_{block}d"][k]["ci95"][0]>0 for block in (28,7) for k in ("stress_net","stress_excess")),
             "bootstrap_denominators": all(result[f"inference_{b}d"]["valid_replicates"]==REPLICATES for b in (28,7)),
             "trim": all(x.get("robustness",{}).get(c,{}).get(t) is not None and x["robustness"][c][t]>0 for x in [total,*years] for c in COSTS for t in ("without_best3","without_top5pct")),
             "concentration": total.get("robustness",{}).get("stress",{}).get("top3_share_positive") is not None and total["robustness"]["stress"]["top3_share_positive"]<=.35,
             "nonoverlap": True}
    for label,minimum in [("ALL",75), ("Y1",15),("Y2",15),("Y3",15)]:
        x = result["nonoverlap"][label]
        a,b = means(x)
        gates["nonoverlap"] &= x["n"]>=minimum and a is not None and b is not None and a>0 and b>0
    rejected = sufficient and valid and (vals[0][0]<=0 or vals[0][1]<=0 or sum(a<=0 for a,b in vals[1:])>=2 or sum(b<=0 for a,b in vals[1:])>=2)
    label = "PROMISSORA PARA PESQUISA OPERACIONAL" if all(gates.values()) else ("REJEITADA" if rejected else "INCONCLUSIVA")
    return label,gates


def build_report(payload):
    lines = ["# Estudo congelado de comportamentos Spot — relatório final", "",
             f"Protocolo SHA256: {payload['protocol_sha256']}",
             "DEV: 2023-06-01 até 2026-06-01 exclusivo. Y1/Y2/Y3 são diagnósticos cronológicos já pesquisados, não holdouts independentes.",
             "Entrada: próxima abertura. Saída: fechamento da barra futura h. Nenhuma estratégia/backtest/carteira simulada.",
             "Custos por lado: base 13 bps (10 fee +1 half-spread +2 slippage); estresse 20 bps (10+2+8).",
             "IC95 pontuais; Holm controla 144 testes primários. Bootstrap conjunto por dias em blocos28, sensibilidade7.", "",
             "## Decisões por hipótese"]
    for item in payload["hypothesis_decisions"]:
        lines.append(f"- {item['hypothesis']}: **{item['classification']}**. Células: {item['cell_counts']}.")
    lines += ["", "## Todas as células (retornos em %, probabilidades em %)",
              "|Hip|Ativo|TF|h|N|eventos/mês|média bruta|mediana bruta|líq.base|líq.estresse|excesso pareado estresse|IC95 líq.estresse|IC95 excesso|Holm net/excesso|N sem sobreposição|Classe|",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    def pct(v):
        return "NA" if v is None else f"{100*v:.4f}"
    def ci(v):
        return "["+", ".join(pct(x) for x in v)+"]"
    for r in payload["results"]:
        t=r["periods"]["ALL"]
        base=t.get("costs",{}).get("base",{})
        stress=t.get("costs",{}).get("stress",{})
        inf=r["inference_28d"]
        lines.append("|"+"|".join(map(str,[r["hypothesis"],r["symbol"],r["timeframe"],r["horizon"],t["n"],f"{t['frequency_per_month']:.2f}",pct(t["gross"]["mean"]),pct(t["gross"]["median"]),pct(base.get("distribution",{}).get("mean")),pct(stress.get("distribution",{}).get("mean")),pct(stress.get("matched_excess_mean")),ci(inf["stress_net"]["ci95"]),ci(inf["stress_excess"]["ci95"]),f"{inf['stress_net']['holm_p']:.4f}/{inf['stress_excess']['holm_p']:.4f}",r["nonoverlap"]["ALL"]["n"],r["classification"]]))+"|")
    lines += ["", "## Resultados cronológicos (estresse, %)",
              "|Hip|Ativo|TF|h|Ano|N|média líquida|excesso pareado|P(superar custos)|IC95 líquido|IC95 excesso|", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in payload["results"]:
        for year,_,_ in YEARS:
            x=r["periods"][year]; c=x.get("costs",{}).get("stress",{})
            inf=r["annual_inference_28d"][year]
            lines.append("|"+"|".join(map(str,[r["hypothesis"],r["symbol"],r["timeframe"],r["horizon"],year,x["n"],pct(c.get("distribution",{}).get("mean")),pct(c.get("matched_excess_mean")),pct(c.get("prob_breakeven")),ci(inf["stress_net"]),ci(inf["stress_excess"])]))+"|")
    lines += ["", "## Baselines, distribuição, robustez e compressão",
              "Para cada célula/ano, os campos estruturados periods, baselines, nonoverlap, inference_28d/7d e annual_inference_28d preservam todas as médias/medianas, percentis, probabilidades, excursões, ICs, remoção dos melhores eventos, concentração e comparações aleatórias/pareadas.",
              "ALL usa 36 meses (não 12). Pools primários excluem eventos da hipótese; o bootstrap inclui influência da estimação dos pools. Baselines são diagnósticos retrospectivos, nunca features.",
              "Randomização tem 200 sorteios mensais sem reposição; seu intervalo é dispersão Monte Carlo, não IC de vantagem. Não se usa p-value aleatório como gate.",
              "C mede expansão e direção separadamente. Acurácia do sinal anterior e persistência são descritivas, sem autorização para escolher outro filtro.",
              "Eventos sobrepostos não são operações independentes, retornos não são somados/compostos em uma carteira. Sensibilidade greedy não é novo modelo de execução.",
              "37 USDT é referência aritmética de um evento isolado com orçamento integral, sem sizing/filters. 28 USDT não foi simulado.",
              "", "## Limitações e vieses"]
    lines += ["- "+x for x in payload["protocol"]["limitations"]]
    lines += ["- ICs de excursões/medianas/percentis e testes de expansão não são inferidos; são diagnósticos descritivos. Aproximação bootstrap de razão/pareamento é de primeira ordem.",
              "- Gates de robustez sem sobreposição e trimming são verificações de sinal econômico, não novos testes independentes.",
              "", "## Escopo e reprodução",
              "Criados: research/spot_behavior_events.py, tests/test_spot_behavior_events.py, optimization/results/spot_behavior_events.json. Nenhum arquivo preexistente modificado/removido.",
              "Reprodução: executar testes; --freeze somente se artefato não existir; --run exige protocolo e hashes intactos e reutiliza o artefato único. --verify verifica resultados/hashes sem consultar dados.",
              "Infraestrutura LIVE, estratégias, RiskManager, PositionSizer, trades3080/3081, .env e histórico reservado não foram modificados/consultados.",
              "", "## Recomendação", payload["recommendation"]]
    return "\n".join(lines)


def run(url):
    payload=json.loads(ARTIFACT.read_text(encoding="utf-8"))
    p=payload["protocol"]
    assert digest(p)==payload["protocol_sha256"]
    assert all(sha(ROOT/path)==value for path,value in p["source_hashes"].items()), "Source changed after freeze"
    assert protected_hashes()==p["protected_hashes"], "Protected sources changed"
    if payload["state"]=="COMPLETED":
        print(payload["report_markdown"],flush=True)
        return
    import psutil
    proc=psutil.Process()
    if sys.platform=="win32":
        proc.nice(psutil.IDLE_PRIORITY_CLASS)
        proc.cpu_affinity([proc.cpu_affinity()[-1]])
    phase=install_guard()
    frames={}; quality={}
    engine=readonly_engine(url)
    try:
        for symbol in SYMBOLS:
            for tf in TIMEFRAMES:
                f=load_dev_series(engine,symbol,tf)
                q=audit(f,tf,START,HOLDOUT)
                assert all(q[k]==0 for k in ("missing","duplicates","invalid_ohlcv","off_grid","incomplete")), q
                assert q["sha256"]==p["canonical_hashes"][symbol][tf], "Canonical DEV hash mismatch"
                frames[symbol,tf]=f; quality[symbol+"|"+tf]=q
                print("LOADED",symbol,tf,len(f),flush=True)
    finally:
        engine.dispose()
        phase["database"]=False
    payload["quality"]=quality
    payload["state"]="RUNNING_FROZEN"
    save(payload)
    day_index=pd.date_range(START,HOLDOUT-pd.Timedelta(days=1),freq="D")
    year_masks=[(day_index>=pd.Timestamp(a,tz="UTC")) & (day_index<pd.Timestamp(b,tz="UTC")) for _,a,b in YEARS]
    results=[]; numerators=[]; denominators=[]; tapes={}
    rng=np.random.default_rng(SEED)
    for symbol in SYMBOLS:
        for tf in TIMEFRAMES:
            f=frames[symbol,tf]; feat=features(f); step=pd.Timedelta(tf)
            entry=f.index+step
            months=np.asarray(entry.strftime("%Y-%m")); regimes=feat.regime.to_numpy()
            days=((entry-START)/pd.Timedelta(days=1)).astype(int).to_numpy()
            outcomes={h:future(f,h) for h in HORIZONS}
            for hyp in HYPOTHESES:
                tape=[]
                for h in HORIZONS:
                    result={"symbol":symbol,"timeframe":tf,"hypothesis":hyp,"horizon":h,"periods":{},"nonoverlap":{},"baselines":{}}
                    daily=np.zeros((len(day_index),5)); count=np.zeros(len(day_index))
                    all_chosen=[]; all_kept=[]; all_matched=np.full(len(f),np.nan); all_nonmatched=np.full(len(f),np.nan)
                    for label,a,b in YEARS:
                        a=pd.Timestamp(a,tz="UTC"); b=pd.Timestamp(b,tz="UTC")
                        eligible=feat.eligible_feature.to_numpy() & (entry>=a) & (entry+12*step<=b)
                        chosen=np.flatnonzero(eligible & feat[hyp].to_numpy())
                        kept=greedy(chosen,h)
                        gross=outcomes[h].gross.to_numpy()
                        matched=match_reference(gross,eligible,chosen,months,regimes)
                        nonmatched=match_reference(gross,eligible,kept,months,regimes)
                        time_match=match_reference(gross,eligible,chosen,months,regimes,False)
                        assert matched["valid"] and nonmatched["valid"] and time_match["valid"], "Insufficient reference pool"
                        result["periods"][label]=describe(f,feat,outcomes[h],chosen,h,matched["expected"])
                        result["nonoverlap"][label]=describe(f,feat,outcomes[h],kept,h,nonmatched["expected"])
                        all_chosen.extend(chosen); all_kept.extend(kept)
                        all_matched[chosen]=matched["expected"][chosen]; all_nonmatched[kept]=nonmatched["expected"][kept]
                        vals=gross[eligible]
                        ref={"eligible_count":int(eligible.sum()), "unconditional_gross":distribution(vals),
                             "unconditional_net":{c:float(net(vals,k).mean()) for c,k in COSTS.items()},
                             "matched_gross":float(matched["expected"][chosen].mean()) if len(chosen) else None,
                             "time_matched_gross":float(time_match["expected"][chosen].mean()) if len(chosen) else None,
                             "fallback_event_count":matched["fallback"], "random_draws":200}
                        random=[]
                        for _ in range(200):
                            indices=[]
                            for month in np.unique(months[chosen]):
                                pool=np.flatnonzero(eligible & (months==month))
                                n=int((months[chosen]==month).sum())
                                indices.extend(rng.choice(pool,size=n,replace=False))
                            random.append(float(gross[indices].mean()) if len(indices) else np.nan)
                        ref["random_gross_mean_distribution"]=distribution(random) if len(chosen) else {"n":0}
                        if len(chosen):
                            w=matched["weights"]; denom=w.sum()
                            ref["matched_expansion_probability"]=float(np.sum(w*(outcomes[h].future_tr.to_numpy()/feat.atr.to_numpy()>=1.5))/denom)
                            ref["matched_up_candle_fraction"]=float(np.nansum(w*outcomes[h].persistence.to_numpy())/denom)
                            ref["matched_positive_probability"]=float(np.sum(w*(gross>0))/denom)
                            ref["matched_net_means"]={c:float(net(matched["expected"][chosen],k).mean()) for c,k in COSTS.items()}
                            ref["random_net_mean_distribution"]={c:distribution(net(np.asarray(random),k)) for c,k in COSTS.items()}
                        result["baselines"][label]=ref
                        if len(chosen):
                            local_days=days[chosen]
                            np.add.at(count,local_days,1)
                            for col,values in [(0,net(gross[chosen],COSTS["stress"])),(2,net(gross[chosen],COSTS["base"])),(3,(gross[chosen]>0).astype(float)),(4,(net(gross[chosen],COSTS["stress"])>0).astype(float))]:
                                np.add.at(daily[:,col],local_days,values)
                            valid_idx=np.flatnonzero(eligible)
                            np.add.at(daily[:,1],days[valid_idx],matched["influence"][valid_idx]*(1-COSTS["stress"])/(1+COSTS["stress"]))
                    chosen=np.asarray(all_chosen,dtype=int); kept=np.asarray(all_kept,dtype=int)
                    result["periods"]["ALL"]=describe(f,feat,outcomes[h],chosen,h,all_matched)
                    result["periods"]["ALL"]["frequency_per_month"]=len(chosen)/36
                    result["nonoverlap"]["ALL"]=describe(f,feat,outcomes[h],kept,h,all_nonmatched)
                    result["nonoverlap"]["ALL"]["frequency_per_month"]=len(kept)/36
                    results.append(result); numerators.append(daily); denominators.append(count)
                    for i in chosen:
                        tape.append({"signal_open":f.index[i].isoformat(),"entry_time":entry[i].isoformat(),"exit_time":(entry[i]+h*step-pd.Timedelta(nanoseconds=1)).isoformat(),
                                     "h":h,"entry":float(f.open.iloc[i+1]),"exit":float(f.close.iloc[i+h]),"gross":float(outcomes[h].gross.iloc[i]),
                                     "mfe":float(outcomes[h].mfe.iloc[i]),"mae":float(outcomes[h].mae.iloc[i]),"sigma":float(feat.sigma.iloc[i]),"regime":int(regimes[i])})
                tapes[symbol+"|"+tf+"|"+hyp]=tape
                print("MEASURED",symbol,tf,hyp,flush=True)
    daily=np.stack(numerators,axis=1); counts=np.stack(denominators,axis=1)
    endpoint_names=("stress_net","stress_excess","base_net","prob_positive","prob_breakeven_stress")
    for block in (28,7):
        boot,annual=block_inference([daily[m] for m in year_masks],[counts[m] for m in year_masks],block)
        for k,r in enumerate(results):
            point=daily[:,k].sum(axis=0)/counts[:,k].sum() if counts[:,k].sum() else np.full(5,np.nan)
            inf={"valid_replicates":int(np.isfinite(boot[:,k]).all(axis=1).sum())}
            for e,name in enumerate(endpoint_names):
                good=boot[:,k,e][np.isfinite(boot[:,k,e])]
                raw=float((1+np.sum(good-point[e]>=point[e]))/(REPLICATES+1)) if len(good)==REPLICATES else 1.
                inf[name]={"estimate":float(point[e]) if np.isfinite(point[e]) else None,"ci95":interval(good),"p_centered":raw}
            scale=(1-COSTS["stress"])/(1+COSTS["stress"])
            inf["gross_ci95"]=[(x+1)/scale-1 if x is not None else None for x in inf["stress_net"]["ci95"]]
            base_scale=(1-COSTS["base"])/(1+COSTS["base"])
            inf["base_excess_ci95"]=[x*base_scale/scale if x is not None else None for x in inf["stress_excess"]["ci95"]]
            inf["base_excess_estimate"]=point[1]*base_scale/scale if np.isfinite(point[1]) else None
            r[f"inference_{block}d"]=inf
            if block==28:
                r["annual_inference_28d"]={label:{name:interval(annual[j][:,k,e]) for e,name in enumerate(endpoint_names)} for j,(label,_,_) in enumerate(YEARS)}
        print("BOOTSTRAP",block,"days",REPLICATES,"joint draws",flush=True)
    adjusted=holm([r["inference_28d"][name]["p_centered"] for r in results for name in ("stress_net","stress_excess")])
    for k,r in enumerate(results):
        for j,name in enumerate(("stress_net","stress_excess")):
            r["inference_28d"][name]["holm_p"]=float(adjusted[2*k+j])
        r["classification"],r["gates"]=classify_cell(r)
    decisions=[]
    for hyp in HYPOTHESES:
        group=[r for r in results if r["hypothesis"]==hyp]
        counts_by_label={label:sum(r["classification"]==label for r in group) for label in p["decision"]["labels"]}
        replicated=[]
        for tf in TIMEFRAMES:
            for h in HORIZONS:
                assets=[r["symbol"] for r in group if r["timeframe"]==tf and r["horizon"]==h and r["classification"]=="PROMISSORA PARA PESQUISA OPERACIONAL"]
                if len(assets)>=2:
                    replicated.append({"timeframe":tf,"horizon":h,"assets":assets})
        label="PROMISSORA PARA PESQUISA OPERACIONAL" if replicated else ("REJEITADA" if counts_by_label["REJEITADA"]==24 else "INCONCLUSIVA")
        decisions.append({"hypothesis":hyp,"classification":label,"cell_counts":counts_by_label,"replications":replicated})
    payload.update(results=results,event_tapes=tapes,hypothesis_decisions=decisions,
                   recommendation=("Há hipótese com replicação suficiente para pesquisa operacional futura, ainda sem aprovação LIVE; não simular nesta tarefa." if any(x["replications"] for x in decisions) else "Nenhuma hipótese passou os critérios de avanço. Encerrar esta pesquisa; não desenvolver nova estratégia nem iniciar variantes/experimentos para buscar resultado positivo."))
    assert protected_hashes()==p["protected_hashes"]
    payload["safety"]={"protected_sources_unchanged":True,"holdout_accessed":False,"real_orders":0,"backtests":0,"database_writes":0,"capital_28_simulated":False}
    payload["completed_utc"]=pd.Timestamp.now(tz="UTC").isoformat()
    payload["state"]="COMPLETED"
    payload["results_sha256"]=digest({"results":results,"event_tapes":tapes,"decisions":decisions})
    payload["report_markdown"]=build_report(payload)
    save(payload)
    print(payload["report_markdown"],flush=True)


def verify():
    data=json.loads(ARTIFACT.read_text(encoding="utf-8"))
    p=data["protocol"]
    assert digest(p)==data["protocol_sha256"]
    assert all(sha(ROOT/path)==value for path,value in p["source_hashes"].items())
    assert protected_hashes()==p["protected_hashes"]
    assert data["state"]=="COMPLETED"
    assert digest({"results":data["results"],"event_tapes":data["event_tapes"],"decisions":data["hypothesis_decisions"]})==data["results_sha256"]
    assert len(data["results"])==72
    for r in data["results"]:
        assert r["classification"]==classify_cell(r)[0]
        for label,_,_ in YEARS:
            assert r["periods"][label]["n"]>=r["nonoverlap"][label]["n"]
    for tape in data["event_tapes"].values():
        for e in tape:
            assert START<=pd.Timestamp(e["signal_open"])<pd.Timestamp(e["entry_time"])<pd.Timestamp(e["exit_time"])<HOLDOUT
            assert abs(e["exit"]/e["entry"]-1-e["gross"])<1e-12
    print("VERIFIED",data["protocol_sha256"],data["results_sha256"],"72 cells; DEV only; protected sources intact")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--freeze",action="store_true"); mode.add_argument("--run",action="store_true"); mode.add_argument("--verify",action="store_true")
    parser.add_argument("--db-url",default="mysql+pymysql://root@127.0.0.1:3306/crypto_bot")
    args=parser.parse_args()
    if args.freeze: freeze()
    elif args.verify: verify()
    else: run(args.db_url)