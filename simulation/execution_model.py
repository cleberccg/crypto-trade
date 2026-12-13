"""Execution model for conservative, causal simulation (backtest / paper replay).

Rules encoded here (and tested):
  * a decision made with information up to the CLOSE of bar t executes no earlier than the OPEN of bar t+latency (latency >= 1);
  * a market order pays half the spread plus slippage against the open (buy above, sell below) and the taker fee;
  * protective stops are taker orders triggered intrabar; a gap through the stop fills at the (worse) open;
  * take-profit is never assumed to be a resting maker order: touching a price proves nothing about queue position;
  * orders can be rejected (deterministically, by seed) and limited by a volume participation cap (partial fills);
  * when OHLC cannot tell the intrabar order of events the model assumes the adverse sequence (stop before anything else).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from decimal import Decimal
import hashlib

ZERO = Decimal(0)
BPS = Decimal(10000)


@dataclass(frozen=True)
class ExecutionModel:
    taker_fee: Decimal = Decimal("0.001")
    maker_fee: Decimal = Decimal("0.001")          # informational: this model never grants maker fills
    spread_bps: Decimal = Decimal("2")             # full spread; half is paid on each side
    slippage_bps: Decimal = Decimal("3")           # additional adverse movement per side
    latency_bars: int = 1                          # >= 1 : never trade on the bar that produced the signal
    reject_rate: Decimal = ZERO                    # deterministic pseudo-random rejection probability per attempt
    max_participation: Decimal | None = None       # max fraction of the bar's base volume a single order may take
    fee_in_base: bool = False                      # True: taker fee is charged in the base asset on BUYs
    seed: int = 0

    def __post_init__(self) -> None:
        if self.latency_bars < 1:
            raise ValueError("latency_bars must be >= 1 (same-bar close execution is look-ahead)")
        for name in ("taker_fee", "spread_bps", "slippage_bps", "reject_rate"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must be non-negative")
        if not (ZERO <= self.reject_rate < 1):
            raise ValueError("reject_rate must be in [0, 1)")

    # ------------------------------------------------------------------ prices
    def adverse_fraction(self) -> Decimal:
        return (self.spread_bps / 2 + self.slippage_bps) / BPS

    def buy_price(self, reference: Decimal) -> Decimal:
        return reference * (1 + self.adverse_fraction())

    def sell_price(self, reference: Decimal) -> Decimal:
        return reference * (1 - self.adverse_fraction())

    def stop_fill_price(self, stop_price: Decimal, bar_open: Decimal) -> Decimal:
        """Stop-market SELL: a gap down fills at the open (worse), never at the stop; then adverse costs."""
        return self.sell_price(min(stop_price, bar_open))

    def rejected(self, attempt: int) -> bool:
        if self.reject_rate == 0:
            return False
        digest = hashlib.sha256(f"{self.seed}:{attempt}".encode()).digest()
        return Decimal(int.from_bytes(digest[:8], "big")) / Decimal(2**64) < self.reject_rate

    def participation_cap(self, bar_volume: Decimal) -> Decimal | None:
        if self.max_participation is None:
            return None
        return bar_volume * self.max_participation

    def round_trip_cost_fraction(self) -> Decimal:
        """Fee + spread + slippage for one buy and one sell, as a fraction of notional (excludes gaps)."""
        return 2 * (self.taker_fee + self.adverse_fraction())

    def canonical(self) -> dict[str, str]:
        return {key: str(value) for key, value in asdict(self).items()}
