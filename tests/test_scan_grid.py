"""Check that scan geometry cannot silently drop recognized numeric punctuation."""

from __future__ import annotations

import numpy as np

from civictrace.infrastructure.scan_grid import Word, grid_cells, ruled_grid


def test_reconstructed_grid_preserves_separately_recognized_numeric_tokens() -> None:
    ink = np.zeros((64, 100), dtype=np.bool_)
    for y in (5, 31, 57):
        ink[y, 5:95] = True
    for x in (5, 45, 94):
        ink[5:58, x] = True
    rules = ruled_grid(ink)
    assert rules is not None
    words: list[Word] = [
        (8, 10, 32, 20, "Adjustment", 0, 0, 0),
        (52, 10, 54, 20, "-", 0, 0, 1),
        (56, 10, 58, 20, "$", 0, 0, 2),
        (60, 10, 75, 20, "120.50", 0, 0, 3),
        (8, 37, 30, 47, "Completion", 1, 0, 0),
        (52, 37, 62, 47, "75", 1, 0, 1),
        (64, 37, 69, 47, "%", 1, 0, 2),
    ]
    result = grid_cells(ink, words, 100, 64, rules)
    assert result is not None
    cells, _, _ = result
    values = {(row, col): text for row, col, _, text in cells}
    assert values[0, 1] == "- $ 120.50"
    assert values[1, 1] == "75 %"
