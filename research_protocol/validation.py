"""Temporal validation: walk-forward folds with train / selection / evaluation separation, purging and embargo."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Fold:
    train: tuple[int, int]        # [start, end) bar positions
    selection: tuple[int, int]
    test: tuple[int, int]

    def spans(self) -> list[tuple[str, tuple[int, int]]]:
        return [("train", self.train), ("selection", self.selection), ("test", self.test)]


def walk_forward_folds(n: int, *, train_bars: int, selection_bars: int, test_bars: int, step_bars: int | None = None,
                       purge_bars: int = 0, embargo_bars: int = 0, expanding: bool = False) -> list[Fold]:
    """Forward-only folds. Layout: [train] gap [selection] gap [test], gap = purge_bars + embargo_bars.

    purge_bars removes observations whose labels/holding period overlap the next segment; embargo_bars adds a buffer for
    serial dependence. Parameters are fitted on `train`, chosen on `selection`, and reported ONLY on `test`.
    """
    if min(train_bars, selection_bars, test_bars) <= 0 or purge_bars < 0 or embargo_bars < 0:
        raise ValueError("INVALID_WINDOWS")
    gap = purge_bars + embargo_bars
    step = step_bars or test_bars
    folds: list[Fold] = []
    start = 0
    while True:
        train_end = start + train_bars
        sel_start = train_end + gap
        sel_end = sel_start + selection_bars
        test_start = sel_end + gap
        test_end = test_start + test_bars
        if test_end > n:
            break
        folds.append(Fold((0 if expanding else start, train_end), (sel_start, sel_end), (test_start, test_end)))
        start += step
    return folds


def verify_folds(folds: list[Fold], *, purge_bars: int, embargo_bars: int) -> None:
    """Raise AssertionError if segments overlap or the required gaps are not respected."""
    gap = purge_bars + embargo_bars
    for fold in folds:
        assert fold.train[1] + gap <= fold.selection[0], "train/selection gap violated"
        assert fold.selection[1] + gap <= fold.test[0], "selection/test gap violated"
        assert fold.train[0] < fold.train[1] and fold.selection[0] < fold.selection[1] and fold.test[0] < fold.test[1]
    tests = [f.test for f in folds]
    for a, b in zip(tests, tests[1:]):
        assert a[1] <= b[0] or b[0] >= a[0], "non-monotonic tests"
