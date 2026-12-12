"""Regressions for deriving source records without any answer labels."""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pymupdf
import pytest
from pydantic import ValidationError

from civictrace.evidence.record_layout import (
    _blank_gap_pixels,
    _continued_grid,
    aligned_records,
    native_records,
)
from civictrace.evidence.record_summary import BindingError, Box
from civictrace.evidence.source_records import (
    Clip,
    Grid,
    SourceRecord,
    check_record,
    prose_records,
    table_records,
)
from evals.local_models.record_qualification import Input, render_records, validate_record_output
from evals.local_models.record_raster import (
    RasterObservation,
    _confirmed_reread,
    _connected_slots,
    _projected_grid_records,
    _trim_white_padding,
)
from evals.local_models.record_vision import Proposal, Proposals, bind_visual_proposals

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


def test_native_passage_keeps_condition_and_leaves_unrelated_sentence_selectable() -> None:
    with pymupdf.open() as doc:
        page = doc.new_page(width=400, height=200)
        page.insert_text(
            (20, 30),
            "The owner may renew only if the fee is paid. The clerk publishes a notice.",
        )
        clip = Clip("a" * 64, 1, 0, (0, 0, 400, 200))
        distinct = [item for item in native_records(page, clip) if item.kind == "passage"]
        assert [item.text for item in distinct] == [
            "The owner may renew only if the fee is paid.",
            "The clerk publishes a notice.",
        ]
        assert distinct[0].citations[0].box[2] <= distinct[1].citations[0].box[0]


def test_aligned_forms_retain_currency_and_treat_missing_entry_as_unreadable() -> None:
    rows = [
        ((5, 5, 65, 14), "Original amount:"),
        ((90, 5, 97, 14), "$"),
        ((100, 5, 130, 14), "100"),
        ((5, 22, 65, 30), "Current change:"),
        ((90, 22, 97, 30), "$"),
        ((100, 22, 130, 30), "55"),
        ((5, 39, 65, 47), "Revised amount:"),
    ]
    records = aligned_records(CLIP, rows)
    assert [record.text for record in records] == [
        "Original amount: · $ 100",
        "Current change: · $ 55",
        "Extraction abstained for field: Revised amount:",
    ]
    assert render_records((records[-1],)) == {"abstain": True}


def test_filled_label_cannot_be_reused_for_next_tightly_spaced_value() -> None:
    rows = [
        ((5, 5, 65, 14), "Prior amount"),
        ((90, 5, 128, 14), "$100"),
        ((5, 18, 65, 27), "Current amount"),
        ((90, 18, 128, 27), "$120"),
    ]
    assert [item.text for item in aligned_records(CLIP, rows)] == [
        "Prior amount · $100",
        "Current amount · $120",
    ]


def test_uncertain_ink_prevents_inferred_extraction_marker() -> None:
    rows = [
        ((5, 5, 65, 14), "Original amount:"),
        ((90, 5, 128, 14), "$100"),
        ((5, 22, 65, 30), "Current change:"),
        ((90, 22, 128, 30), "$55"),
        ((5, 39, 65, 47), "Revised amount:"),
    ]
    records = aligned_records(CLIP, rows, unreadable=[(91, 39, 99, 45)])
    assert all(record.kind != "unread" for record in records)


def test_table_section_and_latest_role_survive_an_empty_body_row() -> None:
    category: Box = (0, 20, 140, 26)
    empty_label: Box = (0, 26, 40, 33)
    empty_amount: Box = (40, 26, 100, 33)
    empty_total: Box = (100, 26, 140, 33)
    road_label: Box = (0, 33, 40, 45)
    cost: Box = (40, 33, 100, 45)
    total: Box = (100, 33, 140, 45)
    texts = {
        LABEL_HEAD: "Description",
        AMOUNT_HEAD: "Unit rate",
        UNIT_HEAD: "Total",
        category: "Alternate schedule",
        empty_label: "Reserved item",
        empty_amount: "$",
        empty_total: "$",
        road_label: "7B Roadwork",
        cost: "$10.00",
        total: "$100.00",
    }
    grid = Grid(
        (0, 10, 140, 45),
        (
            (LABEL_HEAD, AMOUNT_HEAD, UNIT_HEAD),
            (category,),
            (empty_label, empty_amount, empty_total),
            (road_label, cost, total),
        ),
        lambda box: texts.get(box, ""),
    )
    assert [record.text for record in table_records(CLIP, grid)] == [
        "Alternate schedule · 7B Roadwork · Unit rate · $10.00",
        "Alternate schedule · 7B Roadwork · Total · $100.00",
    ]


def test_vision_cannot_bind_neighboring_amount_across_two_cells() -> None:
    observation = RasterObservation(
        b"",
        [
            ((3, 26, 38, 35), "Revised amount:", 0.99),
            ((82, 26, 119, 35), "$200.00", 0.99),
        ],
        (((0, 20, 40, 40), (40, 20, 80, 40), (80, 20, 140, 40)),),
    )
    proposals = Proposals(
        records=[
            Proposal(
                layout="form",
                label="Revised amount:",
                column="",
                scope="",
                value="$200.00",
            )
        ]
    )
    assert bind_visual_proposals(CLIP, observation, proposals) == []


def test_scope_preserves_standalone_accounting_marker_in_the_same_row() -> None:
    rows = [
        ((5, 5, 67, 15), "Original charge"),
        ((73, 5, 81, 15), "$"),
        ((110, 5, 139, 15), "100.23"),
        ((5, 25, 67, 35), "Revised charge"),
        ((73, 25, 81, 35), "$"),
        ((109, 25, 139, 35), "299.45"),
    ]
    assert [record.text for record in aligned_records(CLIP, rows)] == [
        "Original charge · $ 100.23",
        "Revised charge · $ 299.45",
    ]


def test_ruled_table_section_does_not_render_blank_marker_as_value() -> None:
    group: Box = (40, 0, 140, 10)
    section: Box = (0, 20, 140, 30)
    blank: Box = (40, 30, 100, 40)
    data = {
        group: "Published amounts",
        LABEL_HEAD: "Description",
        AMOUNT_HEAD: "Cost",
        UNIT_HEAD: "Quantity",
        section: "Work items",
        LABEL: "Drainage",
        blank: "$",
        SYMBOL: "$",
        UNIT: "12",
    }
    grid = Grid(
        (0, 0, 140, 40),
        ((group,), (LABEL_HEAD, AMOUNT_HEAD, UNIT_HEAD), (section,), (LABEL, SYMBOL, VALUE, UNIT)),
        lambda box: data.get(box, ""),
    )
    marker = next(fact for fact in table_records(CLIP, grid) if fact.kind == "unread")
    assert "Work items" in marker.text
    assert render_records((marker,)) == {"abstain": True}


def test_wide_currency_gap_cannot_steal_a_quantity() -> None:
    rows = [
        ((5, 5, 67, 15), "Original charge"),
        ((73, 5, 81, 15), "$"),
        ((111, 5, 139, 15), "12"),
        ((5, 25, 67, 35), "Revised charge"),
        ((73, 25, 81, 35), "$"),
        ((109, 25, 139, 35), "16"),
    ]
    assert aligned_records(CLIP, rows) == []


def test_raster_header_projection_rejects_crossing_numeric_text() -> None:
    bands: tuple[Box, ...] = (
        (0, 0, 20, 25),
        (20, 0, 70, 25),
        (70, 0, 100, 25),
        (100, 0, 140, 25),
    )
    lines = [
        ((74, 2, 125, 8), "Valuation", 0.99),
        ((73, 11, 98, 21), "Prior", 0.99),
        ((103, 11, 133, 21), "Current", 0.99),
        ((4, 30, 14, 37), "1", 0.99),
        ((22, 30, 65, 37), "Drainage", 0.99),
        ((92, 30, 108, 37), "$200", 0.99),
        ((4, 48, 14, 55), "2", 0.99),
        ((22, 48, 65, 55), "Paving", 0.99),
        ((73, 48, 98, 55), "$300", 0.99),
        ((103, 48, 131, 55), "$400", 0.99),
    ]
    records = _projected_grid_records(CLIP, bands, lines)
    assert [item.text for item in records] == [
        "2 · Paving · Valuation · Prior · $300",
        "2 · Paving · Valuation · Current · $400",
    ]


def test_raster_projection_preserves_upper_tier_and_blocks_uncertain_row_labels() -> None:
    bands: tuple[Box, ...] = (
        (0, 0, 20, 10),
        (20, 0, 70, 10),
        (70, 0, 100, 10),
        (100, 0, 140, 10),
        (0, 10, 20, 25),
        (20, 10, 70, 25),
        (70, 10, 100, 25),
        (100, 10, 140, 25),
    )
    lines = [
        ((73, 2, 98, 8), "Original", 0.99),
        ((103, 2, 132, 8), "Revised", 0.99),
        ((73, 11, 98, 21), "Amount", 0.99),
        ((103, 11, 133, 21), "Amount", 0.99),
        ((4, 30, 14, 37), "1", 0.99),
        ((22, 30, 65, 37), "Drainage", 0.99),
        ((73, 30, 98, 37), "$100", 0.99),
        ((103, 30, 131, 37), "$200", 0.99),
        ((4, 48, 14, 55), "2", 0.99),
        ((22, 48, 65, 55), "Paving", 0.99),
        ((73, 48, 98, 55), "$300", 0.99),
        ((103, 48, 131, 55), "$400", 0.99),
    ]
    assert [item.text for item in _projected_grid_records(CLIP, bands, lines)][:2] == [
        "1 · Drainage · Original · Amount · $100",
        "1 · Drainage · Revised · Amount · $200",
    ]
    assert not _projected_grid_records(CLIP, bands, [*lines, ((52, 47, 63, 56), "(exc.)", 0.55)])


def test_overlapping_form_labels_do_not_steal_preceding_row_amount() -> None:
    rows = [
        ((5, 8, 62, 23), "Previous payment"),
        ((90, 15, 130, 21), "$100.00"),
        ((5, 19, 62, 34), "Amount now due"),
        ((90, 25, 130, 32), "$20.00"),
    ]
    results = aligned_records(CLIP, rows)
    assert [record.text for record in results] == [
        "Previous payment · $100.00",
        "Amount now due · $20.00",
    ]


def test_numeric_reread_preserves_identifier_and_requires_two_agreeing_reads() -> None:
    original = "Job AB7O uses 2,3OO kg with the existing fixtures."
    exact = "Job AB7O uses 2,300 kg with the existing fixtures."
    assert _confirmed_reread(original, [(exact, 0.98), (exact, 0.96)]) == exact
    assert _confirmed_reread(original, [(exact, 0.98), (exact, 0.80)]) == original
    alternate = "Job AB70 uses 2,300 kg with the existing fixtures."
    assert _confirmed_reread(original, [(alternate, 0.98), (exact, 0.96)]) == original


def test_numbered_form_value_uses_the_closest_unambiguous_baseline() -> None:
    rows = [
        ((5, 5, 65, 18), "5. Gross amount"),
        ((90, 13, 130, 17), "$300.00"),
        ((5, 15, 65, 28), "6. Prior payment"),
        ((90, 23, 130, 27), "$200.00"),
        ((5, 25, 65, 38), "7. Current due"),
        ((90, 33, 130, 37), "$100.00"),
        ((5, 35, 65, 48), "8. Balance"),
    ]
    records = aligned_records(CLIP, rows)
    assert [record.text for record in records if record.kind == "field"] == [
        "5. Gross amount · $300.00",
        "6. Prior payment · $200.00",
        "7. Current due · $100.00",
    ]


def test_ink_box_trims_white_padding_but_keeps_an_isolated_sign() -> None:
    pixels = np.full((20, 30, 3), 255, dtype=np.uint8)
    pixels[7, 3:6] = 245
    pixels[4:13, 10:18] = 30
    corners = np.array([[0, 0], [29, 0], [29, 19], [0, 19]])
    assert _trim_white_padding(pixels, corners) == (3, 4, 18, 13)


def test_repeated_value_headers_need_explicit_group_ownership() -> None:
    left: Box = (40, 30, 100, 40)
    text = {
        LABEL_HEAD: "Line item",
        AMOUNT_HEAD: "Amount",
        UNIT_HEAD: "Amount",
        LABEL: "Mobilization",
        left: "$200",
        UNIT: "$300",
    }
    rows = ((LABEL_HEAD, AMOUNT_HEAD, UNIT_HEAD), (LABEL, left, UNIT))
    assert table_records(CLIP, Grid((0, 10, 140, 40), rows, lambda box: text.get(box, ""))) == []


def test_numbered_form_does_not_steal_value_across_an_intervening_label() -> None:
    rows = [
        ((5, top, 65, top + 9), f"{number}. Gross amount")
        for number, top in enumerate((5, 25, 45), 1)
    ]
    for top in (5, 25, 45):
        rows.extend(
            [
                ((70, top, 85, top + 9), "Tax"),
                ((99, top, 130, top + 9), "$12.00"),
            ]
        )
    assert [record.text for record in aligned_records(CLIP, rows)] == ["Tax · $12.00"] * 3


def test_shared_group_cannot_disambiguate_two_identical_leaves() -> None:
    left: Box = (40, 30, 100, 40)
    text = {
        TITLE: "Bid totals",
        LABEL_HEAD: "Line item",
        AMOUNT_HEAD: "Amount",
        UNIT_HEAD: "Amount",
        LABEL: "Mobilization",
        left: "$200",
        UNIT: "$300",
    }
    rows = ((TITLE,), (LABEL_HEAD, AMOUNT_HEAD, UNIT_HEAD), (LABEL, left, UNIT))
    assert table_records(CLIP, Grid((0, 0, 140, 40), rows, lambda box: text.get(box, ""))) == []


def test_native_passage_keeps_a_referential_sentence_with_its_predecessor() -> None:
    with pymupdf.open() as doc:
        page = doc.new_page(width=420, height=140)
        page.insert_text(
            (15, 27),
            "North wing leak sensors cost $900. These fixtures will be inspected quarterly.\n"
            "Basement exhaust fans cost $400.",
            fontsize=9,
        )
        clip = Clip("a" * 64, 1, 0, (0, 0, 420, 140))
        records = [record for record in native_records(page, clip) if record.kind == "passage"]
    assert [record.text for record in records] == [
        "North wing leak sensors cost $900. These fixtures will be inspected quarterly.",
        "Basement exhaust fans cost $400.",
    ]
    [source_line] = records[0].citations
    assert source_line.text == records[0].text
    assert source_line.box[1] < records[1].citations[0].box[1]


@pytest.mark.parametrize(
    "dependent",
    [
        "This equipment must be inspected quarterly.",
        "These fixtures require quarterly testing.",
        "They will be inspected quarterly.",
    ],
)
def test_detached_references_do_not_become_standalone_passages(dependent: str) -> None:
    assert prose_records(CLIP, [((6, 8, 130, 18), dependent)], []) == []
    with pymupdf.open() as doc:
        page = doc.new_page(width=420, height=140)
        page.insert_text((15, 27), dependent)
        clip = Clip("a" * 64, 1, 0, (0, 0, 420, 140))
        assert not any(record.kind == "passage" for record in native_records(page, clip))


def test_prose_requires_nearby_context_for_a_demonstrative_reference() -> None:
    primary = ((8, 10, 115, 20), "Two bollards require protective sleeves.")
    dependent = "Those assemblies must be tested yearly."
    [bound] = prose_records(CLIP, [primary, ((8, 22, 121, 32), dependent)], [])
    assert bound.text == f"{primary[1]} {dependent}"
    assert len(bound.citations) == 2
    detached = prose_records(CLIP, [primary, ((8, 49, 121, 59), dependent)], [])
    assert [record.text for record in detached] == [primary[1]]


def test_native_prose_citations_stay_within_exact_crop_coordinates() -> None:
    with pymupdf.open() as doc:
        page = doc.new_page(width=420, height=140)
        page.insert_text(
            (15, 27),
            "The requisition arrived through the municipal portal on\nApril 19, 2025.",
            fontsize=9,
        )
        page.insert_text((15, 70), "This sentence belongs to the next section.", fontsize=9)
        first, second, *_ = page.get_text("dict")["blocks"][0]["lines"]
        selected_bottom = round(second["bbox"][3] - 0.4, 3)
        clip = Clip("a" * 64, 1, 0, (2, first["bbox"][1] - 1, 403.793, selected_bottom))
        records = [record for record in native_records(page, clip) if record.kind == "passage"]
    [passage] = records
    assert passage.text == "The requisition arrived through the municipal portal on April 19, 2025."
    assert all(citation.box[3] <= selected_bottom for citation in passage.citations)


def test_native_crop_cannot_reinterpret_a_truncated_word_as_a_claim() -> None:
    with pymupdf.open() as doc:
        page = doc.new_page(width=420, height=140)
        page.insert_text((15, 28), "Unapproved work totaled $123,456.78.", fontsize=12)
        raw = page.get_text("rawdict")
        characters = raw["blocks"][0]["lines"][0]["spans"][0]["chars"]
        prefix_end = characters[2]["bbox"][0]
        clip = Clip("a" * 64, 1, 0, (prefix_end, 5, 410, 65))
        assert "approved work" in page.get_text("text", clip=pymupdf.Rect(clip.box))
        assert native_records(page, clip) == []


def test_separated_vector_grid_requires_same_lanes_and_blank_header_gap() -> None:
    widths = (0.0, 44.0, 91.0, 140.0)

    def row(top: float) -> tuple[Box, ...]:
        return tuple(
            (left, top, right, top + 9) for left, right in zip(widths[:-1], widths[1:], strict=True)
        )

    leaves, first, second = row(9), row(24), row(33)
    group: Box = (44, 0, 140, 9)
    gap: Box = (0, 18, 140, 24)
    regions = dict(zip(leaves, ("Description", "Unit price", "Total cost"), strict=True))
    regions.update(zip(first, ("Ditch excavation", "$12.00", "$720.00"), strict=True))
    regions.update(zip(second, ("Pipe joints", "$42.00", "$168.00"), strict=True))
    regions[group] = "Cedar Contractors"

    def read(box: Box) -> str:
        return regions.get(box, "")

    header = Grid((0, 0, 140, 18), ((group,), leaves), read)
    body = Grid((0, 24, 140, 42), (first, second), read)

    def blank(box: Box) -> bool:
        return not read(box)

    stitched = _continued_grid(header, body, blank)
    assert stitched is not None
    assert [record.text for record in table_records(CLIP, stitched)] == [
        "Ditch excavation · Cedar Contractors · Unit price · $12.00",
        "Ditch excavation · Cedar Contractors · Total cost · $720.00",
        "Pipe joints · Cedar Contractors · Unit price · $42.00",
        "Pipe joints · Cedar Contractors · Total cost · $168.00",
    ]
    regions[gap] = "Bids submitted under alternate specifications"
    assert _continued_grid(header, body, blank) is None
    del regions[gap]
    shifted = first[0], (45, 24, 91, 33), first[2]
    assert _continued_grid(header, Grid(body.box, (shifted, second), read), blank) is None


def test_native_crop_cannot_drop_a_whole_word_from_a_claim() -> None:
    with pymupdf.open() as doc:
        page = doc.new_page(width=420, height=140)
        page.insert_text((15, 28), "Not approved for payment.", fontsize=12)
        negation, approved, *_ = page.get_text("words")
        crop_left = (negation[2] + approved[0]) / 2
        clip = Clip("a" * 64, 1, 0, (crop_left, 5, 410, 65))
        assert "approved for payment" in page.get_text("text", clip=pymupdf.Rect(clip.box))
        assert native_records(page, clip) == []


def test_vector_grid_gap_detects_an_image_only_separator() -> None:
    with pymupdf.open() as doc:
        page = doc.new_page(width=140, height=80)
        gap: Box = (0, 18, 140, 28)
        assert _blank_gap_pixels(page, gap)
        mark = pymupdf.Pixmap(pymupdf.csGRAY, 35, 5, bytes(175), False)
        page.insert_image(pymupdf.Rect(50, 20, 85, 25), pixmap=mark)
        assert not page.get_text("text", clip=pymupdf.Rect(gap))
        assert not _blank_gap_pixels(page, gap)
