from civictrace.evidence.source_records import Clip
from evals.local_models.scanned_table_records import (
    Reading,
    borderless_scan_records,
    grouped_scan_records,
)

CLIP = Clip("0" * 64, 1, 0, (0, 0, 390, 90))
BOUNDARIES = (0, 25, 140, 168, 195, 240, 285, 335, 390)
ROWS = tuple(
    tuple(
        (float(left), y, float(right), y + 12)
        for left, right in zip(BOUNDARIES, BOUNDARIES[1:], strict=False)
    )
    for y in (36.0, 48.0, 60.0)
)
HEADS: list[Reading] = [
    ((205, 12, 275, 20), "North Builders", 0.99),
    ((300, 12, 373, 20), "West Contractors", 0.99),
    ((145, 27, 189, 34), "Quantity", 0.99),
    ((198, 27, 238, 34), "Unit Price", 0.99),
    ((250, 27, 274, 34), "Amount", 0.99),
    ((290, 27, 332, 34), "Unit Price", 0.99),
    ((346, 27, 376, 34), "Amount", 0.99),
]


def test_printed_name_outside_grid_binds_only_its_rate_and_amount() -> None:
    values: list[Reading] = [
        ((4, 38, 13, 45), "1", 0.99),
        ((29, 38, 126, 45), "Trench excavation", 0.99),
        ((145, 38, 161, 45), "CY", 0.99),
        ((170, 38, 191, 45), "200", 0.99),
        ((196, 38, 202, 45), "$", 0.99),
        ((207, 38, 233, 45), "20.00", 0.99),
        ((251, 38, 280, 45), "4,000.00", 0.99),
        ((292, 38, 320, 45), "21.00", 0.99),
        ((354, 38, 387, 45), "4,200.00", 0.99),
    ]
    records = grouped_scan_records(CLIP, ROWS, [*HEADS, *values], 0.81)
    assert records is not None
    assert [record.text for record in records] == [
        "1 · Trench excavation · North Builders · Unit Price · $ 20.00",
        "1 · Trench excavation · North Builders · Amount · 4,000.00",
        "1 · Trench excavation · West Contractors · Unit Price · 21.00",
        "1 · Trench excavation · West Contractors · Amount · 4,200.00",
        "1 · Trench excavation · Quantity · 200 CY",
    ]


def test_missing_or_ambiguous_group_and_crossing_amount_abstain() -> None:
    values: list[Reading] = [
        ((4, 38, 13, 45), "1", 0.99),
        ((29, 38, 126, 45), "Trench excavation", 0.99),
        ((209, 38, 245, 45), "40.00", 0.99),
        ((350, 38, 380, 45), "9,000.00", 0.99),
    ]
    competing: Reading = ((317, 5, 364, 10), "East LLC", 0.99)
    records = grouped_scan_records(CLIP, ROWS, [*HEADS, *values, competing], 0.81)
    assert records == []


def test_grouped_cells_require_the_current_row_rule_and_a_unique_identity() -> None:
    first, *following = ROWS
    merged = (*first[:4], (195.0, 36.0, 285.0, 48.0), *first[6:])
    values: list[Reading] = [
        ((4, 38, 23, 45), "ABC1", 0.99),
        ((29, 38, 126, 45), "Trench excavation", 0.99),
        ((209, 38, 236, 45), "40.00", 0.99),
        ((350, 38, 380, 45), "9,000.00", 0.99),
    ]
    records = grouped_scan_records(CLIP, (merged, *following), [*HEADS, *values], 0.81)
    assert records and [record.text for record in records] == [
        "ABC1 · Trench excavation · West Contractors · Amount · 9,000.00",
    ]


def test_digit_bearing_company_name_cannot_be_replaced_by_city() -> None:
    values: list[Reading] = [
        ((4, 38, 13, 45), "1", 0.99),
        ((29, 38, 126, 45), "Trench excavation", 0.99),
        ((209, 38, 236, 45), "40.00", 0.99),
    ]
    ambiguous: list[Reading] = [
        ((208, 8, 274, 14), "3 Rivers LLC", 0.99),
        ((214, 17, 267, 23), "Springfield", 0.99),
        *HEADS[1:],
    ]
    assert grouped_scan_records(CLIP, ROWS, [*ambiguous, *values], 0.81) == []


def test_currency_prefix_cannot_combine_with_different_currency() -> None:
    values: list[Reading] = [
        ((4, 38, 13, 45), "1", 0.99),
        ((29, 38, 126, 45), "Trench excavation", 0.99),
        ((196, 38, 202, 45), "$", 0.99),
        ((208, 38, 236, 45), "£40.00", 0.99),
    ]
    assert grouped_scan_records(CLIP, ROWS, [*HEADS, *values], 0.81) == []


def _unruled_scan() -> list[Reading]:
    lines: list[Reading] = [
        ((211, 8, 277, 17), "North Builders", 0.99),
        ((313, 8, 372, 17), "West Contractors", 0.99),
        ((3, 24, 25, 33), "Item #", 0.99),
        ((61, 24, 124, 33), "Description", 0.99),
        ((200, 25, 238, 34), "Unit Price 1", 0.99),
        ((248, 25, 287, 34), "Amount 1", 0.99),
        ((299, 25, 338, 34), "Unit Price 2", 0.99),
        ((347, 25, 382, 34), "Amount 2", 0.99),
    ]
    for index, top in enumerate((42, 58, 74), 1):
        lines += [
            ((9, top, 15, top + 7), str(index), 0.99),
            ((68, top, 126, top + 7), f"Excavation {index}", 0.99),
            ((210, top, 234, top + 7), "$10.00", 0.99),
            ((255, top, 285, top + 7), "$100.00", 0.99),
            ((310, top, 336, top + 7), "$12.00", 0.99),
            ((350, top, 380, top + 7), "$120.00", 0.99),
        ]
    return lines


def test_borderless_bidder_geometry_proves_repeated_rows_and_columns() -> None:
    result = borderless_scan_records(CLIP, list(reversed(_unruled_scan())), 0.81)
    assert result is not None
    _, records = result
    assert len(records) == 12
    assert records[3].text == "1 · Excavation 1 · West Contractors · Amount 2 · $120.00"
    assert records[4].text == "2 · Excavation 2 · North Builders · Unit Price 1 · $10.00"


def test_borderless_value_on_cutoff_does_not_fill_an_adjacent_lane() -> None:
    lines = _unruled_scan()
    lines[10] = ((230, 42, 255, 49), "$10.00", 0.99)
    result = borderless_scan_records(CLIP, lines, 0.81)
    assert result is not None
    _, records = result
    assert not any(record.text.startswith("1 · Excavation 1 · North") for record in records)
    assert len(records) == 10


def test_inconsistent_table_ordinals_cannot_create_a_new_row() -> None:
    lines = _unruled_scan()
    lines[14] = ((9, 58, 15, 65), "7", 0.99)
    assert borderless_scan_records(CLIP, lines, 0.81) is None


def test_borderless_scan_levels_skew_without_moving_evidence() -> None:
    clip = Clip("0" * 64, 1, 0, (0, 0, 390, 105))
    lines: list[Reading] = []
    for (left, top, right, bottom), label, score in _unruled_scan():
        offset = 0.027 * (left + right) / 2
        lines.append(((left, top + offset, right, bottom + offset), label, score))
    result = borderless_scan_records(clip, lines, 0.81)
    assert result is not None
    _, records = result
    assert len(records) == 12
    assert records[3].citations[-1].box == lines[13][0]


def test_borderless_cells_find_clearance_between_amount_and_next_currency_sign() -> None:
    lines = _unruled_scan()
    lines[10] = ((215, 42, 243, 49), "$10.00", 0.99)
    lines[11] = ((263, 42, 285, 49), "100.00", 0.99)
    lines.append(((245, 42, 251, 49), "$", 0.99))
    result = borderless_scan_records(CLIP, lines, 0.81)
    assert result is not None
    _, records = result
    assert [record.text for record in records[:2]] == [
        "1 · Excavation 1 · North Builders · Unit Price 1 · $10.00",
        "1 · Excavation 1 · North Builders · Amount 1 · $ 100.00",
    ]


def test_borderless_cell_rejects_a_value_between_printed_leaf_headings() -> None:
    lines = _unruled_scan()
    lines[10] = ((239, 42, 246, 49), "40.00", 0.99)
    result = borderless_scan_records(CLIP, lines, 0.81)
    assert result is not None
    _, records = result
    assert all("40.00" not in record.text for record in records)


def test_borderless_rows_abstain_when_description_omits_qualifying_text() -> None:
    for bounds, text, retained in [
        ((130, 42, 181, 49), "ALTERNATE", 8),
        ((130, 42, 182, 49), "ALTERNATE", 8),
        ((70, 49, 135, 54), "EXCLUDES ROCK", 4),
    ]:
        result = borderless_scan_records(CLIP, [*_unruled_scan(), (bounds, text, 0.99)], 0.81)
        assert result is not None
        _, records = result
        assert len(records) == retained
        assert all("Excavation 1" not in record.text for record in records)


def test_borderless_heading_at_crop_edge_cannot_supply_bidder_identity() -> None:
    lines = _unruled_scan()
    lines[1] = ((313, 0, 372, 9), "Contractors", 0.99)
    result = borderless_scan_records(CLIP, lines, 0.81)
    assert result is not None
    _, records = result
    assert len(records) == 6
    assert all("Contractors" not in record.text for record in records)


def test_borderless_overlapping_price_headings_are_rejected() -> None:
    lines = _unruled_scan()
    lines[6] = (lines[5][0], lines[6][1], 0.99)
    assert borderless_scan_records(CLIP, lines, 0.81) is None
