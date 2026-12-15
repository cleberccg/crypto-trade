"""Read the SOL observer's daily transition without submitting orders."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path


def sol_entry_signal(root: Path, now: datetime, armed_at: datetime) -> str | None:
    """Return the closed candle date as a stable order-intent key."""
    if now.utcoffset() != timedelta(0) or armed_at.utcoffset() != timedelta(0) or armed_at > now:
        raise ValueError("Valid UTC timestamps required")

    today = now.date()
    last_close = datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc)
    if last_close <= armed_at:
        return None

    def read_weight(days_ago: int) -> int:
        day = (today - timedelta(days=days_ago)).isoformat()
        with (root / "signals" / f"{day}.json").open(encoding="utf-8") as stream:
            observation = json.load(stream)
        observed = datetime.fromisoformat(observation["observed_at"].replace("Z", "+00:00"))
        boundary = last_close - timedelta(days=days_ago - 1)
        weight = observation["signals"]["SOLUSDT"]["weight"]
        if (observation["signal_date"] != day or observation["interval"] != "1d"
                or observed.utcoffset() != timedelta(0)
                or not boundary <= observed < boundary + timedelta(days=1)
                or observed > now or type(weight) not in (int, float) or weight not in (0, 1)):
            raise ValueError("Invalid SOL observation")
        return int(weight)

    try:
        if read_weight(1) == 1 and read_weight(2) == 0:
            return (today - timedelta(days=1)).isoformat()
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return None
    return None