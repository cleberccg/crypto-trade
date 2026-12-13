"""Small-account viability grid built on the exact sizing module. Technical limits only: NOT economic viability.

A technically valid order says nothing about profitability. The grid reports, per symbol/scenario/capital: whether the
limits and exchange minimums are jointly satisfiable, the effective exposure, the cost drag (fees+slippage) and the
dust granularity. `economic_viability` is always NOT_ASSESSED because no edge evidence exists in this module.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Mapping, Sequence

from risk.exchange_filters import SymbolFilters
from risk.sizing import SizingPolicy, SizingRequest, minimum_operational_capital, size_long_position

ZERO = Decimal(0)


@dataclass(frozen=True)
class Scenario:
    name: str
    policy: SizingPolicy
    stop_pct: Decimal       # distance of the (strategy or emergency) stop below entry


def analyze(filters: Mapping[str, SymbolFilters], prices: Mapping[str, Decimal], capitals: Sequence[Decimal],
            scenarios: Sequence[Scenario], now: datetime) -> list[dict]:
    rows: list[dict] = []
    for symbol, symbol_filters in filters.items():
        entry = prices[symbol]
        for scenario in scenarios:
            stop = entry * (1 - scenario.stop_pct)
            minimum = minimum_operational_capital(scenario.policy, symbol_filters, entry, stop)
            for capital in capitals:
                decision = size_long_position(scenario.policy, SizingRequest(
                    symbol=symbol, entry_price=entry, stop_price=stop, total_capital=capital, available_capital=capital,
                    reserved_capital=ZERO, filters=symbol_filters, now=now))
                notional = decision.notional
                round_trip_cost = notional * 2 * (scenario.policy.taker_fee_rate + scenario.policy.slippage_rate)
                rows.append({
                    "symbol": symbol, "scenario": scenario.name, "capital": str(capital),
                    "stop_pct": str(scenario.stop_pct), "approved": decision.approved,
                    "reasons": list(decision.reasons), "quantity": str(decision.quantity),
                    "notional": str(notional.quantize(Decimal("0.0001"))),
                    "exposure_pct": str((notional / capital * 100).quantize(Decimal("0.01"))) if decision.approved else "0",
                    "risk_pct_final": str((decision.risk_pct_final * 100).quantize(Decimal("0.0001"))),
                    "round_trip_cost_usdt": str(round_trip_cost.quantize(Decimal("0.0001"))),
                    "break_even_move_pct": str((2 * (scenario.policy.taker_fee_rate + scenario.policy.slippage_rate) * 100)),
                    "dust_step_value_usdt": str((symbol_filters.lot_step * entry).quantize(Decimal("0.0001"))),
                    "dust_step_pct_of_stake": str((symbol_filters.lot_step * entry / notional * 100).quantize(Decimal("0.01")))
                    if decision.approved else "n/a",
                    "minimum_capital_usdt": str(minimum.capital.quantize(Decimal("0.01"))),
                    "minimum_capital_binding": minimum.binding,
                    "economic_viability": "NOT_ASSESSED_NO_EDGE_EVIDENCE",
                })
    return rows


def rejection_frequency(rows: Sequence[Mapping]) -> dict[str, dict[str, str]]:
    """Share of tested (symbol, scenario) combinations rejected, per capital."""
    totals: dict[str, list[int]] = {}
    for row in rows:
        entry = totals.setdefault(row["capital"], [0, 0])
        entry[0] += 0 if row["approved"] else 1
        entry[1] += 1
    return {capital: {"rejected": str(a), "tested": str(b), "rejection_rate": f"{a / b:.2f}"} for capital, (a, b) in totals.items()}
