"""Generate the small-account sizing grid from the committed public Binance fixtures (read-only, offline).

Usage: python -B scripts/analyze_small_accounts.py
Writes docs/recovery/evidence/etapa03_small_accounts.json and prints a compact markdown summary.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal as D
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from risk.capital_analysis import Scenario, analyze, rejection_frequency  # noqa: E402
from risk.exchange_filters import filters_from_exchange_info  # noqa: E402
from risk.sizing import SizingPolicy  # noqa: E402

SNAPSHOT = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
CAPITALS = [D(c) for c in (20, 35, 50, 100, 250, 500, 1000)]
SYMBOLS = {"BTC/USDT": "BTCUSDT", "ETH/USDT": "ETHUSDT", "BNB/USDT": "BNBUSDT", "SOL/USDT": "SOLUSDT"}


def main() -> None:
    fixtures = ROOT / "tests" / "fixtures"
    info = json.loads((fixtures / "binance_exchange_info_20261213.json").read_text(encoding="utf-8"))
    prices = {item["symbol"]: D(item["price"]) for item in json.loads((fixtures / "binance_prices_20261213.json").read_text("utf-8"))}
    filters = {s: filters_from_exchange_info(info, raw, captured_at=SNAPSHOT) for s, raw in SYMBOLS.items()}
    price_map = {s: prices[raw] for s, raw in SYMBOLS.items()}
    code_defaults = SizingPolicy(risk_per_trade_pct=D("0.01"), max_stake_pct=D("0.02"), cash_reserve=D(4))
    scenarios = [
        Scenario("code_defaults_risk1%_stake2%_stop2%", code_defaults, D("0.02")),
        Scenario("risk1%_stake25%_stop5%", SizingPolicy(D("0.01"), D("0.25"), cash_reserve=D(4)), D("0.05")),
        Scenario("risk1%_stake25%_stop8%", SizingPolicy(D("0.01"), D("0.25"), cash_reserve=D(4)), D("0.08")),
        Scenario("risk1%_stake25%_stop15%", SizingPolicy(D("0.01"), D("0.25"), cash_reserve=D(4)), D("0.15")),
        Scenario("risk1%_stake50%_stop25%", SizingPolicy(D("0.01"), D("0.50"), cash_reserve=D(4)), D("0.25")),
        Scenario("current_live_shape_risk1%_stop99%", SizingPolicy(D("0.01"), D("0.50"), cash_reserve=D(4)), D("0.99")),
    ]
    rows = analyze(filters, price_map, CAPITALS, scenarios, SNAPSHOT)
    out = ROOT / "docs" / "recovery" / "evidence"
    out.mkdir(parents=True, exist_ok=True)
    payload = {"snapshot": SNAPSHOT.isoformat(), "source": "tests/fixtures (public Binance exchangeInfo+ticker, no credentials)",
               "fees": "taker 0.1% + slippage 0.1% per side (assumptions, not account-verified)",
               "rejection_frequency": rejection_frequency(rows), "rows": rows}
    (out / "etapa03_small_accounts.json").write_text(json.dumps(payload, indent=1), encoding="utf-8")
    print("| scenario | symbol | min capital (USDT) | binding | approved at capitals |")
    print("|---|---|---|---|---|")
    seen = set()
    for row in rows:
        key = (row["scenario"], row["symbol"])
        if key in seen:
            continue
        seen.add(key)
        ok = [r["capital"] for r in rows if (r["scenario"], r["symbol"]) == key and r["approved"]]
        print(f"| {key[0]} | {key[1]} | {row['minimum_capital_usdt']} | {row['minimum_capital_binding']} | {','.join(ok) or 'none'} |")
    print(json.dumps(payload["rejection_frequency"]))


if __name__ == "__main__":
    main()
