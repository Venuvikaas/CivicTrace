from __future__ import annotations

import pytest

from civictrace.evidence.recipe_review import (
    EvidenceRecord,
    NativeArtifact,
    RequestedField,
    ScanArtifact,
    review_fields,
)
from civictrace.evidence.record_layout import _signature_dates
from civictrace.evidence.record_summary import BindingError
from civictrace.evidence.source_records import Clip, Grid, SourceRecord, table_records


def _native(value: str = "$7,318.54", *, row: str = "Pipe anchors") -> NativeArtifact:
    clip = Clip("a" * 64, 2, 0, (0, 0, 180, 100))
    record = SourceRecord(
        "cell",
        (
            clip.fragment((3, 51, 52, 57), row),
            clip.fragment((56, 10, 150, 17), "Sable Civil"),
            clip.fragment((100, 20, 150, 26), "Total cost"),
            clip.fragment((116, 51, 144, 57), value),
        ),
    )
    return NativeArtifact(
        clip,
        "bid_tabulation",
        (EvidenceRecord(record, tuple(f"{p.text}\n" for p in record.citations)),),
    )


def test_query_returns_verbatim_proof_missing_status_and_separate_ocr_assistance() -> None:
    native = _native()
    scan = Clip("b" * 64, 1, 1, (0, 0, 180, 100))
    ocr = scan.fragment((5, 3, 80, 11), "SCAN_ONLY amount 933.99")
    requests = [
        RequestedField("cost", "amount", 0, "Total cost", ("Pipe anchors", "Sable Civil")),
        RequestedField("missing", "amount", 0, "Unit price", ("Pipe anchors",)),
        RequestedField("scan-cost", "amount", 1, "Total cost"),
    ]

    response = review_fields(requests, [native, ScanArtifact(scan, (ocr,), "available")])
    cost, missing, scans = response["fields"]
    assert cost["status"] == "found"
    assert [part["text"] for part in cost["citations"]] == [
        "Pipe anchors\n",
        "Sable Civil\n",
        "Total cost\n",
        "$7,318.54\n",
    ]
    assert missing == {"id": "missing", "status": "not_found"}
    assert scans == {"id": "scan-cost", "status": "assisted"}
    assert response["assisted"][0]["crop"] == scan.box
    assert response["assisted"][0]["ocr"][0]["text"] == ocr.text


def test_no_selection_for_ambiguous_or_incompatible_rows() -> None:
    native = _native()
    duplicate = NativeArtifact(
        native.clip, native.form, (*native.records, *_native("$600.00").records)
    )
    requests = [
        RequestedField("ambiguous", "amount", 0, "Total cost", ("Pipe anchors",)),
        RequestedField("unscoped", "amount", 0, "Total cost"),
        RequestedField("wrong-role", "date", 0, "Total cost", ("Pipe anchors",)),
    ]

    result = review_fields(requests, [duplicate])
    assert [field["status"] for field in result["fields"]] == ["not_found"] * 3


def test_readback_verifies_ingested_quote_text() -> None:
    native = _native()
    [item] = native.records
    altered = EvidenceRecord(item.bound, (*item.quotes[:-1], "$0.00"))
    with pytest.raises(BindingError, match="invalid_ingested_evidence"):
        review_fields(
            [RequestedField("cost", "amount", 0, "Total cost", ("Pipe anchors",))],
            [NativeArtifact(native.clip, native.form, (altered,))],
        )


def test_a_date_under_an_amount_label_never_reaches_model_selection() -> None:
    native = _native("03.12.2026")

    response = review_fields(
        [RequestedField("cost", "amount", 0, "Total cost", ("Pipe anchors", "Sable Civil"))],
        [native],
    )
    assert response["fields"] == [{"id": "cost", "status": "not_found"}]


def test_typed_tables_keep_unit_separate_from_the_printed_row_label() -> None:
    clip = Clip("a" * 64, 1, 0, (0, 0, 160, 90))
    top = ((5, 4, 65, 14), (65, 4, 95, 14), (95, 4, 150, 14))
    body = ((5, 21, 65, 31), (65, 21, 95, 31), (95, 21, 150, 31))
    text = dict(zip((*top, *body), ("Item", "Unit", "Qty", "Gasket", "EA", "27"), strict=True))
    grid = Grid((5, 4, 150, 31), (top, body), lambda box: text.get(box, ""))
    records = table_records(clip, grid, separate_units=True)
    assert [record.text for record in records] == ["Gasket · Unit · EA", "Gasket · Qty · 27"]
    assert records[0].citations[0].box == body[0]
    assert records[0].citations[-1].box == body[1]


def test_stacked_signature_date_requires_its_matching_section_and_actor() -> None:
    clip = Clip("a" * 64, 1, 0, (0, 0, 230, 185))
    heading = ((10, 12, 125, 20), "OWNER CERTIFICATION OF PAYMENT:")
    value = ((170, 58, 205, 66), "4/18/26")
    date = ((171, 70, 199, 78), "DATE")
    actor = ((20, 70, 55, 78), "OWNER")
    [record] = _signature_dates(clip, [heading, value, date, actor])
    assert record.citations[-1].text == "4/18/26"
    assert record.citations[0].text == heading[1]
    assert _signature_dates(clip, [heading, value, date]) == []
    other = ((125, 12, 166, 20), "ESTIMATOR:")
    assert _signature_dates(clip, [heading, other, value, date, actor]) == []
    competing_label = ((129, 58, 165, 66), "Received")
    assert _signature_dates(clip, [heading, value, date, actor, competing_label]) == []


def test_short_row_requests_do_not_broaden_qualified_rows() -> None:
    east = _native(row="Pipe anchors (east wing)")
    deduct = _native(row="Pipe anchors (deduct only)")
    field = RequestedField("cost", "amount", 0, "Total cost", ("Pipe anchors", "Sable Civil"))
    assert review_fields([field], [east])["fields"][0]["status"] == "not_found"
    assert review_fields([field], [deduct])["fields"][0]["status"] == "not_found"
    scoped = RequestedField(
        "cost", "amount", 0, "Total cost", ("Pipe anchors (east wing)", "Sable Civil")
    )
    [hit] = review_fields([scoped], [east])["fields"]
    assert hit["citations"][0]["text"] == "Pipe anchors (east wing)\n"


def test_description_matches_only_a_separately_printed_item_cell() -> None:
    clip = Clip("a" * 64, 1, 0, (0, 0, 160, 90))
    top = ((5, 4, 35, 14), (35, 4, 95, 14), (95, 4, 150, 14))
    body = ((5, 21, 35, 31), (35, 21, 95, 31), (95, 21, 150, 31))
    labels = ("Item No.", "Description", "Total cost")
    values = ("AB-17", "Expansion joint (north wing)", "$850.00")
    text = dict(zip((*top, *body), (*labels, *values), strict=True))
    grid = Grid((5, 4, 150, 31), (top, body), lambda box: text.get(box, ""))
    [record] = table_records(clip, grid, separate_units=True)
    assert [part.text for part in record.citations] == [
        "AB-17",
        "Expansion joint (north wing)",
        "Total cost",
        "$850.00",
    ]
    assert [part.box for part in record.citations[:2]] == [body[0], body[1]]


def test_bid_summary_can_match_a_ranked_bidder_without_dropping_the_printed_rank() -> None:
    clip = Clip("a" * 64, 1, 0, (0, 0, 180, 100))
    parts = (
        clip.fragment((6, 51, 95, 57), "#2 Sable Civil"),
        clip.fragment((100, 20, 150, 26), "Total Base Bid"),
        clip.fragment((116, 51, 144, 57), "$600.00"),
    )
    entry = EvidenceRecord(SourceRecord("cell", parts), tuple(part.text for part in parts))
    request = RequestedField("total", "amount", 0, "Total Base Bid", ("Sable Civil",))
    artifact = NativeArtifact(clip, "bid_tabulation", (entry,))
    [matched] = review_fields([request], [artifact])["fields"]
    assert matched["citations"][0]["text"] == "#2 Sable Civil"

    second = (
        clip.fragment((6, 62, 95, 69), "#3 Sable Civil"),
        parts[1],
        clip.fragment((116, 62, 144, 69), "$700.00"),
    )
    distinct = EvidenceRecord(SourceRecord("cell", second), tuple(part.text for part in second))
    ambiguous = NativeArtifact(clip, "bid_tabulation", (entry, distinct))
    assert review_fields([request], [ambiguous])["fields"][0]["status"] == "not_found"
