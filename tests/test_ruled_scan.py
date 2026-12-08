"""The offline candidate needs actual cell borders before reading the interior."""

import numpy as np

from evals.local_models.ruled_scan import _closed_slots, _ink_lines


def test_faint_grid_rejects_missing_merged_header_divider() -> None:
    scan = np.full((200, 250), 245, dtype=np.uint8)
    for row in (20, 75, 130, 180):
        scan[row, 25:226] = 210
    for col in (25, 225):
        scan[20:181, col] = 210
    scan[75:181, 125] = 210

    slots = _closed_slots(scan)

    assert slots == [
        (1, 0, 25, 75, 125, 130),
        (1, 1, 125, 75, 225, 130),
        (2, 0, 25, 130, 125, 180),
        (2, 1, 125, 130, 225, 180),
    ]


def test_aligned_glyph_strokes_do_not_create_dividers() -> None:
    scan = np.full((200, 250), 245, dtype=np.uint8)
    for row in (20, 70, 120, 170):
        scan[row, 25:226] = 210
    for top in range(25, 165, 12):
        for col in (25, 125, 225):
            scan[top : top + 5, col] = 70

    assert not _closed_slots(scan)


def test_even_shading_has_no_text_line() -> None:
    assert not _ink_lines(np.full((30, 60), 133, dtype=np.uint8))
