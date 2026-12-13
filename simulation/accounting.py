"""Exact (Decimal) spot accounting for simulation: cash, inventory, cost basis, fees, realized/unrealized PnL.

Conservation invariant (checked): equity - initial_cash == realized_pnl + (inventory*mark - cost_basis).
Fees paid in the base asset reduce the quantity received (and raise the cost per unit); residual inventory that
cannot be sold (below exchange minimums) stays in the inventory and is marked, never counted as liquidated.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

ZERO = Decimal(0)


class AccountingError(RuntimeError):
    pass


@dataclass
class Portfolio:
    initial_cash: Decimal
    cash: Decimal = field(init=False)
    base: Decimal = ZERO
    cost_basis: Decimal = ZERO
    realized_pnl: Decimal = ZERO
    fees_quote: Decimal = ZERO
    fees_base_qty: Decimal = ZERO
    traded_notional: Decimal = ZERO

    def __post_init__(self) -> None:
        if self.initial_cash <= 0:
            raise AccountingError("initial_cash must be positive")
        self.cash = self.initial_cash

    def buy(self, quantity: Decimal, price: Decimal, *, fee_quote: Decimal = ZERO, fee_base: Decimal = ZERO) -> None:
        if quantity <= 0 or price <= 0 or fee_quote < 0 or fee_base < 0 or fee_base >= quantity:
            raise AccountingError("invalid buy")
        notional = quantity * price
        total = notional + fee_quote
        if total > self.cash:
            raise AccountingError("insufficient cash")
        self.cash -= total
        self.base += quantity - fee_base
        self.cost_basis += total
        self.fees_quote += fee_quote
        self.fees_base_qty += fee_base
        self.traded_notional += notional

    def sell(self, quantity: Decimal, price: Decimal, *, fee_quote: Decimal = ZERO) -> Decimal:
        """Returns the realized PnL of this sale (average-cost method)."""
        if quantity <= 0 or price <= 0 or fee_quote < 0 or quantity > self.base:
            raise AccountingError("invalid sell")
        average_cost = self.cost_basis / self.base
        removed_cost = average_cost * quantity if quantity != self.base else self.cost_basis
        proceeds = quantity * price - fee_quote
        realized = proceeds - removed_cost
        self.cash += proceeds
        self.base -= quantity
        self.cost_basis -= removed_cost
        self.realized_pnl += realized
        self.fees_quote += fee_quote
        self.traded_notional += quantity * price
        return realized

    def equity(self, mark: Decimal) -> Decimal:
        return self.cash + self.base * mark

    def unrealized(self, mark: Decimal) -> Decimal:
        return self.base * mark - self.cost_basis

    def check_conservation(self, mark: Decimal, tolerance: Decimal = Decimal("1e-9")) -> None:
        lhs = self.equity(mark) - self.initial_cash
        rhs = self.realized_pnl + self.unrealized(mark)
        if abs(lhs - rhs) > tolerance:
            raise AccountingError(f"CONSERVATION_VIOLATED lhs={lhs} rhs={rhs}")
        if self.cash < -tolerance or self.base < -tolerance:
            raise AccountingError("NEGATIVE_BALANCE")
