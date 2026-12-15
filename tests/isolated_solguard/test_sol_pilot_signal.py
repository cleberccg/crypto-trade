from datetime import datetime, timezone
import json

import pytest

from execution.sol_pilot_signal import sol_entry_signal


@pytest.mark.parametrize("previous,current,observed,armed,expected", [
    (0, 1, 15, 14, "2026-12-14"),
    (1, 1, 15, 14, None),
    (0, 0, 15, 14, None),
    (None, 1, 15, 14, None),
    (0, None, 15, 14, None),
    (0, 1, 16, 14, None),
    (0, 1, 15, 15, None),
    (0, True, 15, 14, None),
])
def test_only_fresh_transition_after_arming(tmp_path, previous, current, observed, armed, expected):
    def utc(day, hour=0):
        return datetime(2026, 12, day, hour, tzinfo=timezone.utc)

    signals = tmp_path / "signals"
    signals.mkdir()
    for day, seen, weight in [(13, 14, previous), (14, observed, current)]:
        date = utc(day).date().isoformat()
        (signals / f"{date}.json").write_text(json.dumps({
            "signal_date": date, "interval": "1d", "observed_at": utc(seen).isoformat(),
            "signals": {"SOLUSDT": {"weight": weight}},
        }), encoding="utf-8")
    assert sol_entry_signal(tmp_path, utc(15, 1), utc(armed)) == expected