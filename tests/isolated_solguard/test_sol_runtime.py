from datetime import datetime, timezone
from unittest.mock import Mock

import pandas as pd
import pytest

from test_solguard import setup_service
from execution.live_trading_service import LiveTradingConfig
from strategies.base_strategy import SignalType


def test_runtime_consumes_validated_sol_signal_and_blocks_real_execution(tmp_path, monkeypatch):
    from execution import sol_pilot_signal

    service, *_ = setup_service()
    cfg = LiveTradingConfig("SOL/USDT", "1d", "Sma200Atr", "v1", sol_signal_root=tmp_path,
                            sol_armed_at=datetime(2026, 12, 13, tzinfo=timezone.utc))
    reader = Mock(return_value="2026-12-14")
    monkeypatch.setattr(sol_pilot_signal, "sol_entry_signal", reader)
    frame = pd.DataFrame({"close": [55.88]}, index=pd.DatetimeIndex(["2026-12-14"], tz="UTC"))
    now = datetime(2026, 12, 15, tzinfo=timezone.utc)
    evaluate = service._runtime_entry_signal
    signal = evaluate(cfg, "SOL/USDT", "1d", None, frame, now=now)
    reader.assert_called_once_with(tmp_path, now, cfg.sol_armed_at)
    assert signal.signal is SignalType.BUY
    assert signal.metadata["sol_signal_date"] == "2026-12-14"
    reader.return_value = "2026-12-13"
    assert evaluate(cfg, "SOL/USDT", "1d", None, frame, now=now) is None
    assert evaluate(cfg, "ETH/USDT", "1d", None, frame, now=now) is None
    factory = Mock()
    service._exchange_factory = factory
    with pytest.raises(RuntimeError, match="disabled"):
        service.run(cfg)
    factory.assert_not_called()