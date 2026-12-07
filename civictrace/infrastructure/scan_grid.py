"""Conservative grid reconstruction from ruling and OCR word geometry."""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from typing import Any

import numpy as np

Box = tuple[float, float, float, float]
Word = tuple[float, float, float, float, str, int, int, int]


def _line_centers(coverage: Any, threshold: float) -> list[int]:
    indices = np.flatnonzero(coverage >= threshold)
    if not len(indices):
        return []
    groups = np.split(indices, np.flatnonzero(np.diff(indices) > 2) + 1)
    return [int(group[len(group) // 2]) for group in groups]


def ruled_grid(ink: Any) -> tuple[list[int], list[int]] | None:
    """Find a single consistent grid. Fragmented or borderless tables stay as text."""
    y, x = np.nonzero(ink)
    if not len(x):
        return None
    left, right = np.quantile(x, [0.01, 0.99]).astype(int)
    top, bottom = np.quantile(y, [0.01, 0.99]).astype(int)
    if right - left < 40 or bottom - top < 30:
        return None
    rows = _line_centers(ink[:, left : right + 1].mean(axis=1), 0.66)
    cols = _line_centers(ink[top : bottom + 1, :].mean(axis=0), 0.54)
    if not 3 <= len(rows) <= 102 or not 3 <= len(cols) <= 41:
        return None
    if min(np.diff(rows)) < 5 or min(np.diff(cols)) < 5:
        return None
    # Require a common frame, so alternating rules, underlines and checkboxes
    # cannot collectively look like a grid if they do not actually intersect.
    intersections = [
        ink[max(0, row - 2) : row + 3, max(0, col - 2) : col + 3].any()
        for row in rows
        for col in cols
    ]
    if sum(intersections) < 0.90 * len(intersections):
        return None
    return cols, rows


def ruled_tiles(ink: Any) -> list[tuple[int, int, int, int]]:
    """Locate ink-bearing boxes between rules even when the row grid is irregular."""
    yy, _ = np.nonzero(ink)
    if not len(yy):
        return []
    top, bottom = np.quantile(yy, [0.02, 0.98]).astype(int)
    if bottom - top < 40:
        return []
    cols = _line_centers(ink[top : bottom + 1, :].mean(axis=0), 0.60)
    if not 3 <= len(cols) <= 32:
        return []
    tiles = []
    for left, right in zip(cols, cols[1:], strict=False):
        if right - left < 12:
            continue
        strip = ink[:, left + 2 : right - 2]
        edges = _line_centers(strip.mean(axis=1), 0.75)
        for y0, y1 in zip(edges, edges[1:], strict=False):
            if not 12 <= y1 - y0 <= 140:
                continue
            interior = strip[y0 + 2 : y1 - 2]
            density = interior.mean()
            if 0.004 <= density <= 0.35:
                tiles.append((left + 2, y0 + 2, right - 2, y1 - 2))
    return sorted(tiles, key=lambda box: (box[1], box[0]))


def _closed_cell(ink: Any, left: int, top: int, right: int, bottom: int) -> bool:
    return all(
        edge.mean() >= 0.82
        for edge in (
            ink[max(0, top - 2) : top + 3, left:right].any(axis=0),
            ink[max(0, bottom - 2) : bottom + 3, left:right].any(axis=0),
            ink[top:bottom, max(0, left - 2) : left + 3].any(axis=1),
            ink[top:bottom, max(0, right - 2) : right + 3].any(axis=1),
        )
    )


def grid_cells(
    ink: Any,
    words: list[Word],
    raster_width: int,
    raster_height: int,
    rules: tuple[list[int], list[int]],
) -> tuple[list[tuple[int, int, Box, str]], list[int], list[int]] | None:
    cols, rows = rules
    width_ratio = raster_width / ink.shape[1]
    height_ratio = raster_height / ink.shape[0]
    grouped: dict[tuple[int, int], list[Word]] = defaultdict(list)
    for word in words:
        x0, y0, x1, y1, text, *_ = word
        if not any(c.isalnum() for c in text):
            continue
        col = bisect_right(cols, (x0 + x1) / (2 * width_ratio)) - 1
        row = bisect_right(rows, (y0 + y1) / (2 * height_ratio)) - 1
        if not (0 <= row < len(rows) - 1 and 0 <= col < len(cols) - 1):
            continue
        left, right = cols[col] * width_ratio, cols[col + 1] * width_ratio
        top, bottom = rows[row] * height_ratio, rows[row + 1] * height_ratio
        width = min(right, x1) - max(left, x0)
        height = min(bottom, y1) - max(top, y0)
        if width > 0 and height > 0 and width * height >= 0.88 * (x1 - x0) * (y1 - y0):
            grouped[row, col].append(word)

    cells = []
    for (row, col), entries in grouped.items():
        x0, x1 = cols[col : col + 2]
        y0, y1 = rows[row : row + 2]
        if not _closed_cell(ink, x0, y0, x1, y1):
            continue
        entries.sort(key=lambda word: (word[5], word[6], word[7]))
        text = " ".join(word[4] for word in entries)
        cells.append(
            (
                row,
                col,
                (x0 * width_ratio, y0 * height_ratio, x1 * width_ratio, y1 * height_ratio),
                text,
            )
        )

    if len({row for row, _, _, _ in cells}) < 2 or len({col for _, col, _, _ in cells}) < 2:
        return None
    return sorted(cells), cols, rows
