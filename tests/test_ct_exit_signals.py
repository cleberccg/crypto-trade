import numpy as np
import pandas as pd
import pytest

from scripts.ct_exit_signals import exit_target


def make_frame(closes, opens=None, spread=1.0):
    closes = np.asarray(closes, dtype=float)
    opens = closes.copy() if opens is None else np.asarray(opens, dtype=float)
    index = pd.date_range("2024-01-01", periods=len(closes), tz="UTC")
    return pd.DataFrame({"open": opens, "high": np.maximum(opens, closes) + spread,
                         "low": np.minimum(opens, closes) - spread,
                         "close": closes}, index=index)


def weights(frame, values):
    return pd.Series(values, index=frame.index, dtype=float, name="weight")


def test_half_uses_next_open_and_resets_only_after_zero():
    frame = make_frame([150, 109, 110, 120, 111, 110, 125, 100, 200, 109, 110, 105],
                       [100, 100, 109, 110, 120, 111, 110, 100, 100, 100, 109, 110])
    base = weights(frame, [.2, .3, .4, .5, .6, .7, .8, 0, .9, .8, .7, .6])
    expected = weights(frame, [.2, .3, .4, .5, .6, 0, 0, 0, .9, .8, .7, 0])
    pd.testing.assert_series_equal(exit_target(frame, base, "half"), expected)


def test_half_does_not_arm_below_ten_percent_and_uses_inclusive_boundary():
    frame = make_frame([100, 109.9, 104, 110, 105.01, 105],
                       [100, 100, 109.9, 104, 110, 105.01])
    base = weights(frame, [1] * len(frame))
    assert exit_target(frame, base, "half").tolist() == [1, 1, 1, 1, 1, 0]


def test_atr_uses_true_range_simple_mean_and_inclusive_boundary():
    # The opening gap contributes to true range, including on the current day.
    frame = make_frame([100] * 14 + [110, 110, 107],
                       [100] * 14 + [100, 110, 110], spread=0)
    base = weights(frame, [0] * 13 + [0.4, 0.5, 0.6, 0.7])
    # TR on the last day depends on the chosen close.
    # Set the last close exactly at peak - 3 * ATR, solving x = 110 - 3*(10 + 110-x)/14.


    boundary = 110 - 30 / 11
    frame.iloc[-1, frame.columns.get_loc("close")] = boundary
    frame.iloc[-1, frame.columns.get_loc("low")] = boundary
    result = exit_target(frame, base, "atr")
    assert result.iloc[14] == 0.5
    assert result.iloc[15] == 0.6
    assert result.iloc[16] == 0


def test_atr_waits_for_fourteen_true_ranges_and_never_exits_before_armed():
    frame = make_frame([100, 110, 100] + [100] * 12, [100] * 15, spread=0.1)
    base = weights(frame, [1] * len(frame))
    result = exit_target(frame, base, "atr")
    assert (result.iloc[:13] == 1).all()
    assert result.iloc[13] == 0
    unarmed = make_frame([100, 109, 90] + [90] * 12, [100] * 15)
    assert (exit_target(unarmed, base.set_axis(unarmed.index), "atr") == 1).all()


@pytest.mark.parametrize("mode", ["half", "atr"])
def test_prefix_causality_and_input_preservation(mode):
    frame = make_frame([100] * 13 + [100, 111, 125, 110, 100, 110, 120, 105, 100],
                       [100] * 15 + [111, 125, 110, 100, 110, 120, 105])
    base = weights(frame, [0] * 13 + [.2, .3, .4, .5, 0, .6, .7, .8, .9])
    before_frame, before_base = frame.copy(deep=True), base.copy(deep=True)
    full = exit_target(frame, base, mode)
    for end in range(1, len(frame) + 1):
        pd.testing.assert_series_equal(exit_target(frame.iloc[:end], base.iloc[:end], mode), full.iloc[:end])
    pd.testing.assert_frame_equal(frame, before_frame)
    pd.testing.assert_series_equal(base, before_base)


def test_invalid_mode():
    frame = make_frame([100])
    with pytest.raises(ValueError):
        exit_target(frame, weights(frame, [1]), "other")



def test_atr_stays_exited_until_zero_then_rearms():
    frame = make_frame([100] * 14 + [115, 100, 100, 100, 115, 100],
                       [100] * 15 + [115, 100, 100, 100, 115], spread=0.1)
    base = weights(frame, [0] * 13 + [.2, .3, .4, 0, .5, .6, .7])
    assert exit_target(frame, base, "atr").iloc[13:].tolist() == [.2, .3, 0, 0, .5, .6, 0]

