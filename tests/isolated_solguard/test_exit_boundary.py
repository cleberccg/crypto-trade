"""Offline regression: lot rounding can block a 10 USDT pilot at 5 USDT."""
from decimal import Decimal as D
import pytest
from test_solguard import position, setup_service, preview


@pytest.mark.parametrize("price,allowed", [("50", False), ("50.50", False), ("50.51", True)])
def test_exit_boundary_after_base_fee(price, allowed):
    # Synthetic buy at 100 with 0.1% commission paid in SOL.
    qty = D("0.1") * D("0.999")
    service, _, store, executor = setup_service(
        saved=[position(quantity=float(qty), stake_amount=10)], free=str(qty), price=price)
    result = preview(service)
    assert result["order_quantity"] == pytest.approx(0.099)
    assert result["would_sell"] is allowed
    assert result["dry_run"] and not result["real_order_sent"]
    executor.assert_not_called()
    store.save_all.assert_not_called()