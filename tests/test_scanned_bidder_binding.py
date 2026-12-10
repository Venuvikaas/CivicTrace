from evals.local_models.scanned_table_records import Reading, grouped_scan_records
from evals.local_models.source_records import Clip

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
