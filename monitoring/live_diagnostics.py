"""Best-effort observations of an already completed LIVE evaluation.

Never calls a strategy, exchange, risk service or order executor.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone

from utils.atomic_io import atomic_write_text


def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def evaluation(strategy, frame, *, symbol, timeframe, version, signal, position=None, reason=None):
    last = frame.iloc[-1]
    price = number(last.get("close"))
    conditions = []
    indicators = {}
    if getattr(strategy, "name", "") == "Sma200RegimeGated":
        base = getattr(strategy, "_base", strategy)
        lookback = int(getattr(base, "_slope_lookback", 20))
        previous = number(frame["sma"].iloc[-1-lookback]) if "sma" in frame and len(frame) > lookback else None
        sma, adx = number(last.get("sma")), number(last.get("adx"))
        threshold = number(getattr(base, "_adx_threshold", 20))
        indicators = {"sma": sma, "sma_previous": previous, "sma_slope": sma-previous if sma is not None and previous is not None else None,
                      "adx": adx, "adx_threshold": threshold, "slope_lookback": lookback,
                      "regime_bull": bool(last["regime_bull"]) if "regime_bull" in last else None}
        for label, left, op, right in [("Close > SMA", price, ">", sma), ("SMA crescente", sma, ">", previous), ("ADX >= limite", adx, ">=", threshold)]:
            passed = None if left is None or right is None else (left > right if op == ">" else left >= right)
            conditions.append({"name": label, "left": left, "operator": op, "right": right, "passed": passed})
    exits = []
    if position is not None:
        for label, op, limit in [("Stop loss", "<=", position.stop_loss), ("Take profit", ">=", position.take_profit)]:
            limit = number(limit)
            exits.append({"name": label, "left": price, "operator": op, "right": limit,
                          "passed": None if price is None or limit is None else (price <= limit if op == "<=" else price >= limit)})
    if indicators:
        bull = indicators["regime_bull"]
        exits.append({"name": "Regime deixou de ser bull", "left": bull, "operator": "=", "right": False,
                      "passed": None if bull is None else not bull})
    return {"at": datetime.now(timezone.utc).isoformat(), "candle_at": frame.index[-1].isoformat(),
            "strategy": getattr(strategy, "name", type(strategy).__name__), "version": version,
            "symbol": symbol, "timeframe": timeframe, "price": price, "indicators": indicators,
            "entry_conditions": conditions, "exit_conditions": exits, "signal": signal,
            "reason": reason or ("Condições de entrada não atendidas" if signal == "HOLD" and position is None else "Resultado real da avaliação; execução depende dos bloqueios do worker"),
            "position": getattr(position, "status", "OPEN") if position else "SEM POSIÇÃO OPEN",
            "trade_id": getattr(position, "trade_id", None), "exit_pending": getattr(position, "exit_pending", False)}


def record_evaluation(root, strategy, frame, **kwargs):
    # Telemetry failure must never change the result or stop the trading loop.
    try:
        path = root / "optimization/results/live_engine_diagnostics.json"
        row = evaluation(strategy, frame, **kwargs)
        try:
            history = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(history, list):
                history = []
        except (OSError, ValueError):
            history = []
        history.append(row)
        atomic_write_text(path, json.dumps(history[-200:], ensure_ascii=False, allow_nan=False))
    except Exception:
        pass
