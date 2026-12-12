from __future__ import annotations

import pytest

from evals.local_models.recipe_review import (
    EvidenceRecord,
    NativeArtifact,
    RequestedField,
    ScanArtifact,
    review_fields,
)
from evals.local_models.record_summary import BindingError
from evals.local_models.source_records import Clip, SourceRecord


def _native(value: str = "$7,318.54") -> NativeArtifact:
    clip = Clip("a" * 64, 2, 0, (0, 0, 180, 100))
    record = SourceRecord(
        "cell",
        (
            clip.fragment((3, 51, 52, 57), "Pipe anchors"),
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
