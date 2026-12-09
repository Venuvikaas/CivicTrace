"""Regressions for deriving source records without any answer labels."""

from __future__ import annotations

from collections.abc import Mapping

import pytest
from pydantic import ValidationError

from evals.local_models.record_layout import aligned_records
from evals.local_models.record_qualification import Input, render_records, validate_record_output
from evals.local_models.record_raster import _connected_slots
from evals.local_models.record_summary import BindingError, Box
from evals.local_models.source_records import (
    Clip,
    Grid,
    SourceRecord,
    check_record,
    prose_records,
    table_records,
)

CLIP = Clip("a" * 64, 1, 0, (0, 0, 140, 80))
TITLE: Box = (40, 0, 140, 10)
LABEL_HEAD: Box = (0, 10, 40, 20)
AMOUNT_HEAD: Box = (40, 10, 100, 20)
UNIT_HEAD: Box = (100, 10, 140, 20)
LABEL: Box = (0, 30, 40, 40)
SYMBOL: Box = (40, 30, 55, 40)
VALUE: Box = (55, 30, 100, 40)
AMOUNT: Box = (40, 30, 100, 40)
UNIT: Box = (100, 30, 140, 40)


def _grid(texts: Mapping[Box, str]) -> Grid:
    return Grid(
        (0, 0, 140, 40),
        ((TITLE,), (LABEL_HEAD, AMOUNT_HEAD, UNIT_HEAD), (LABEL, SYMBOL, VALUE, UNIT)),
        lambda box: texts.get(box, ""),
    )


def test_grouped_currency_header_binds_printed_credit_to_the_right_band() -> None:
    records = table_records(
        CLIP,
        _grid(
            {
                TITLE: "Current period",
                LABEL_HEAD: "Description",
                AMOUNT_HEAD: "Cost or credit",
                UNIT_HEAD: "Quantity",
                LABEL: "Excavation",
                SYMBOL: "$",
                VALUE: "(1,200.50)",
                AMOUNT: "$ (1,200.50)",
                UNIT: "4",
            }
        ),
    )
    credit, quantity = records
    assert credit.text == "Excavation · Current period · Cost or credit · $ (1,200.50)"
    assert [fragment.box for fragment in credit.citations] == [LABEL, TITLE, AMOUNT_HEAD, AMOUNT]
    assert quantity.citations[-1].box == UNIT


def test_currency_sign_alone_and_two_amounts_under_one_header_are_withheld() -> None:
    common = {
        LABEL_HEAD: "Description",
        AMOUNT_HEAD: "Cost",
        UNIT_HEAD: "Quantity",
        LABEL: "Excavation",
        UNIT: "4",
    }
    ambiguous = table_records(CLIP, _grid(common | {SYMBOL: "10", VALUE: "20", AMOUNT: "10 20"}))
    blank = table_records(CLIP, _grid(common | {SYMBOL: "$", AMOUNT: "$"}))
    assert [fact.citations[-1].box for fact in ambiguous] == [UNIT]
    assert [fact.citations[-1].box for fact in blank] == [UNIT]


def test_quote_keeps_exception_and_withholds_unbound_exception() -> None:
    rule: Box = (8, 10, 115, 22)
    nearby: Box = (8, 25, 115, 36)
    separate: Box = (40, 55, 115, 65)
    sentence = "The owner pays the fee."
    exception = "The only exception applies if the application is withdrawn."
    [bound] = prose_records(CLIP, [(rule, sentence), (nearby, exception)], [])
    assert bound.text.endswith(f"{sentence} {exception}")
    assert [part.box for part in bound.citations] == [rule, nearby]
    assert prose_records(CLIP, [(rule, sentence), (separate, exception)], []) == []


def test_selector_input_rejects_labels_instead_of_ignoring_them() -> None:
    with pytest.raises(ValidationError, match="facts"):
        Input.model_validate(
            {
                "sources": {"a": {"file": "a.pdf", "sha256": "a" * 64}},
                "cases": [
                    {
                        "id": "a",
                        "question": "Which figure is recorded?",
                        "selections": [
                            {"source": "a", "page": 1, "box": [0, 0, 40, 30], "mode": "native"}
                        ],
                        "facts": ["not an input"],
                    }
                ],
            }
        )


def test_verbatim_contract_preserves_formal_milestones_without_accepting_assertions() -> None:
    clause = CLIP.fragment((4, 5, 120, 20), "The payment is due on Substantial Completion.")
    exception = CLIP.fragment((4, 22, 120, 38), "Unless the bond is still outstanding.")
    allowed = SourceRecord("passage", (clause, exception))
    output = render_records((allowed,))
    validate_record_output(output, [allowed])
    output["sentences"][0]["text"] = clause.text
    with pytest.raises(BindingError, match="source_record_rendering_mismatch"):
        validate_record_output(output, [allowed])
    output = render_records((allowed,))
    output["sentences"][0]["citations"].reverse()
    with pytest.raises(BindingError, match="unknown_source_record"):
        validate_record_output(output, [allowed])
    actual = CLIP.fragment((4, 5, 120, 20), "The contractor achieved Substantial Completion.")
    with pytest.raises(BindingError, match="unsafe_source_record"):
        check_record(SourceRecord("passage", (actual,)))
    group = CLIP.fragment(TITLE, "Actual")
    field = CLIP.fragment(AMOUNT_HEAD, "Substantial Completion")
    date = CLIP.fragment(VALUE, "May 10, 2026")
    with pytest.raises(BindingError, match="unsafe_source_record"):
        check_record(SourceRecord("cell", (group, field, date)))


def test_borderless_fields_maintain_scope_for_wrapped_label_and_nearby_amount() -> None:
    rows = [
        ((5, 5, 68, 14), "Original scheduled"),
        ((5, 16, 73, 24), "Completion Date:"),
        ((90, 16, 130, 24), "March 4, 2024"),
        ((5, 33, 70, 41), "Revised schedule date:"),
        ((90, 33, 130, 41), "June 5, 2024"),
        ((5, 51, 68, 60), "Earlier estimate:"),
        ((90, 51, 130, 60), "$300"),
    ]
    records = aligned_records(CLIP, rows)
    assert [record.text for record in records] == [
        "Original scheduled Completion Date: · March 4, 2024",
        "Revised schedule date: · June 5, 2024",
        "Earlier estimate: · $300",
    ]
    assert all(
        not record.text.endswith("· $300") or record.text.startswith("Earlier")
        for record in records
    )


def test_raster_keeps_disconnected_cells_in_separate_grids() -> None:
    first = [(0, 0, 0, 0, 20, 20), (0, 1, 20, 0, 40, 20)]
    second = [(2, 0, 0, 40, 20, 60), (2, 1, 20, 40, 40, 60)]
    assert _connected_slots([*first, *second]) == [first, second]
