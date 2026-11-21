"""Actual pinned native appliance must retain table-cell positions from a valid PDF."""

from __future__ import annotations

import pytest

from civictrace.infrastructure.extract import bundle
from tests.native_pdf_fixtures import table_pdf
from tests.test_linux_processing_isolation import actual_linux_runtime  # noqa:F401

pytestmark = pytest.mark.integration


def test_real_pdf_table_cells_keep_distinct_exact_page_coordinates():
    result = bundle(table_pdf())
    table = next(table for table in result.tables if table.n_rows == 2 and table.n_cols == 3)
    expected = {
        (row, column): (left, top, right, bottom)
        for row, (top, bottom) in enumerate(((140.0, 180.0), (180.0, 220.0)))
        for column, (left, right) in enumerate(((50.0, 180.0), (180.0, 310.0), (310.0, 500.0)))
    }
    assert len(table.cells) == 6
    for cell in table.cells:
        assert cell.bbox == expected[(cell.row, cell.col)]
    assert next(c for c in table.cells if c.normalized_value == "1260 m").bbox == (
        180.0,
        180.0,
        310.0,
        220.0,
    )


def test_real_merged_cell_retains_its_area_without_fabricating_an_absent_cell():
    result = bundle(table_pdf(merged=True))
    table = next(table for table in result.tables if table.n_rows == 2 and table.n_cols == 3)
    merged = next(cell for cell in table.cells if cell.normalized_value == "Item and quantity")
    assert merged.bbox == (50.0, 140.0, 310.0, 180.0)
    assert not any(cell.row == 0 and cell.col == 1 for cell in table.cells)
    assert len(table.cells) == 5
