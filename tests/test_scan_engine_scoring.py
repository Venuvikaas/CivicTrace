"""The paired OCR score requires the value and both upstream table bindings."""

from evals.local_models.compare_scan_engines import Cell, PageOutput, Reading, score

FIELD = {
    "id": "unit-price",
    "expected": "12500.00",
    "box": [60, 50, 100, 66],
    "row": {"expected": "7", "box": [0, 50, 20, 66]},
    "column": {"expected": "Unit price", "box": [60, 20, 100, 36]},
}


def test_value_on_right_page_without_table_is_diagnostic_only() -> None:
    page = PageOutput(True, [Reading("$12,500.00", (70, 52, 98, 62))], [])
    result = score(page, FIELD)
    assert result["exact_at_location"] is True
    assert result["credited"] is False


def test_table_requires_exact_value_row_and_column_in_one_grid() -> None:
    value = Cell("$12,500.00", (61, 51, 99, 65), (2, 3), (2, 3))
    row = Cell("7", (1, 51, 19, 65), (2, 3), (0, 1))
    column = Cell("Unit price", (61, 21, 99, 35), (0, 1), (2, 3))
    page = PageOutput(True, [], [[value, row, column]])
    assert score(page, FIELD)["credited"] is True

    other_column = Cell("Unit price", column.box, column.rows, (3, 4))
    result = score(PageOutput(True, [], [[value, row, other_column]]), FIELD)
    assert result["correct_row"] is True and result["correct_column"] is False
    assert result["credited"] is False


def test_wrong_location_and_separately_recognized_negative_are_not_credited() -> None:
    other_box = Reading("12500.00", (102, 51, 139, 63))
    minus = Reading("-", (61, 52, 66, 65))
    magnitude = Reading("12500.00", (67, 52, 99, 65))
    assert score(PageOutput(True, [other_box], []), FIELD)["exact_at_location"] is False
    page = PageOutput(True, [minus, magnitude], [])
    assert score(page, FIELD)["exact_at_location"] is False
