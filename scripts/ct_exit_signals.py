"""Causal exit overlays for frozen daily target weights."""

from math import isclose

import pandas as pd


def exit_target(frame: pd.DataFrame, base: pd.Series, mode: str) -> pd.Series:
    """Return close-time targets; the execution engine fills at the next open.

    A positive episode uses the open after its first signal as its reference.
    Once an exit fires, the overlay stays at zero until the base returns to zero.
    """
    if mode not in {"half", "atr"}:
        raise ValueError("mode must be 'half' or 'atr'")

    target = base.reindex(frame.index).astype(float).copy()
    close = frame["close"]
    if mode == "atr":
        previous_close = close.shift(1)
        true_range = pd.concat(
            [frame["high"] - frame["low"],
             (frame["high"] - previous_close).abs(),
             (frame["low"] - previous_close).abs()],
            axis=1,
        ).max(axis=1)
        atr = true_range.rolling(14, min_periods=14).mean()

    in_episode = False
    exited = False
    reference = None
    peak = None
    armed = False
    for i in range(len(frame)):
        if target.iat[i] <= 0:
            in_episode = False
            continue
        if not in_episode:
            in_episode = True
            exited = False
            reference = None
            peak = None
            armed = False
            continue
        if exited:
            target.iat[i] = 0.0
            continue
        if reference is None:
            reference = frame["open"].iat[i]
        current = close.iat[i]
        peak = current if peak is None else max(peak, current)
        if current >= 1.10 * reference or isclose(current, 1.10 * reference, rel_tol=1e-14):
            armed = True
        if armed:
            threshold = (reference + (peak - reference) / 2
                         if mode == "half" else peak - 3 * atr.iat[i])
            if current <= threshold or isclose(current, threshold, rel_tol=1e-14):
                target.iat[i] = 0.0
                exited = True
    return target

