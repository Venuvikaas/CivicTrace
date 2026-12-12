"""Replay independently labeled evidence records from hash-verified native PDF clips."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from threading import Event
from time import perf_counter
from typing import Any

import pymupdf

from civictrace.application.ai import validate_output
from civictrace.domain.ai_ops import SUMMARY_OPERATION, opaque_handle
from civictrace.evidence.record_summary import (
    BindingError,
    BoundFact,
    Box,
    Fragment,
    ProseAnchor,
    bind_prose_fact,
    bind_table_fact,
    check_prose_binding,
    check_table_binding,
    normalize,
    render,
    select_records,
    valid_box,
)


def _box(edges: list[float]) -> Box:
    if len(edges) != 4:
        raise ValueError("A clip must have four coordinates")
    coordinates = (edges[0], edges[1], edges[2], edges[3])
    if not valid_box(coordinates):
        raise ValueError("Invalid clip coordinates")
    return coordinates


def _read_fragment(
    case_id: str, page: Any, digest: str, page_number: int, proof: dict[str, Any], index: int
) -> Fragment:
    box = _box(proof["box"])
    clip = pymupdf.Rect(box)  # type: ignore[no-untyped-call]
    if clip not in page.rect * page.derotation_matrix:
        raise ValueError(f"Out-of-page evidence clip in {case_id}")
    text = normalize(page.get_text("text", clip=clip, sort=True))
    if text != normalize(proof["exact_text"]):
        raise ValueError(f"Original clip differs for {case_id}/{proof['role']}")
    scope = json.dumps([case_id, digest, page_number, box])
    return Fragment(opaque_handle("record", scope, index), digest, page_number, box, text)


def _evaluate_binding(
    case_id: str, check: Callable[[], object], bind: Callable[[], BoundFact]
) -> dict[str, Any]:
    result: dict[str, Any] = {"id": case_id, "binding_verified": False, "rendered": None}
    try:
        check()
        result["binding_verified"] = True
        fact = bind()
        output = render((fact,))
        errors = validate_output(
            SUMMARY_OPERATION, output, [{"handle": cite.handle} for cite in fact.citations]
        )
        if errors:
            raise BindingError(errors[0])
        result["rendered"] = output
    except BindingError as exc:
        result["error"] = str(exc)
    return result


def _table_case(
    case: dict[str, Any], page: Any, digest: str, expectations: dict[str, Any]
) -> dict[str, Any]:
    case_id = case["id"]
    table_box = _box(case["table_box"])
    rectangle = pymupdf.Rect(table_box)  # type: ignore[no-untyped-call]
    if rectangle not in page.rect * page.derotation_matrix:
        raise ValueError(f"Out-of-page table in {case_id}")
    page_number = case["page"]
    inputs = {
        item["role"]: _read_fragment(case_id, page, digest, page_number, item, index)
        for index, item in enumerate(case["proofs"])
    }
    base_roles = {"row_label", "column_header", "value"}
    if len(inputs) != len(case["proofs"]) or set(inputs) not in (
        base_roles,
        base_roles | {"unit_group_header"},
    ):
        raise ValueError(f"Invalid proof roles in {case_id}")
    row, col, value = inputs["row_label"], inputs["column_header"], inputs["value"]
    groups = (inputs["unit_group_header"],) if "unit_group_header" in inputs else ()
    result = _evaluate_binding(
        case_id,
        lambda: check_table_binding(table_box, row, col, value, groups),
        lambda: bind_table_fact(table_box, row, col, value, groups),
    )
    controls = case["negative_controls"]
    if len(controls) != len(expectations) or {item["role"] for item in controls} != set(
        expectations
    ):
        raise ValueError(f"Missing or duplicate table control in {case_id}")
    negatives = []
    for index, other in enumerate(controls, len(inputs)):
        fragment = _read_fragment(case_id, page, digest, page_number, other, index)
        expected = expectations[other["role"]]
        replacement = expected["replacement_fragment"]
        reason = expected["expected_reason"]
        if replacement not in base_roles or reason not in {"row_not_bound", "column_not_bound"}:
            raise ValueError(f"Invalid negative geometry in {case_id}/{other['role']}")
        wrong = inputs | {replacement: fragment}
        observed = "accepted_geometry"
        try:
            check_table_binding(
                table_box, wrong["row_label"], wrong["column_header"], wrong["value"], groups
            )
        except BindingError as exc:
            observed = str(exc)
        state = other.get("state", "text")
        if state != expected["source_state"]:
            raise ValueError(f"Different source state in {case_id}/{other['role']}")
        lexical_result = None
        if state in {"blank", "printed_currency_marker_only"}:
            try:
                # Independently test abstention with the empty text IN the expected cell.
                bind_table_fact(table_box, row, col, replace(value, text=fragment.text), groups)
                lexical_result = "rendered"
            except BindingError as exc:
                lexical_result = str(exc)
        negatives.append(
            {
                "role": other["role"],
                "expected": reason,
                "actual": observed,
                "source_state": state,
                "matching_geometry_blank_check": lexical_result,
            }
        )
    return result | {"negatives": negatives}


def _prose_anchor(fragment: Fragment, page: Any, anchor: dict[str, Any]) -> tuple[int, int, str]:
    boxes = [_box(edges) for edges in anchor["boxes"]]
    words = []
    for box in boxes:
        # Labeled word rectangles are serialized to four decimals. Pad only to
        # absorb rounding, and require each underlying rectangle in the context.
        left, top, right, bottom = box
        if not (
            fragment.box[0] <= left < right <= fragment.box[2]
            and fragment.box[1] <= top < bottom <= fragment.box[3]
        ):
            raise ValueError(f"Anchor outside context for {anchor['role']}")
        clip = pymupdf.Rect(left - 0.001, top - 0.001, right + 0.001, bottom + 0.001)  # type: ignore[no-untyped-call]
        words.append(page.get_text("text", clip=clip, sort=True))
    start, end = anchor["context_char_offsets"]
    text = normalize(anchor["exact_text"])
    if not 0 <= start < end <= len(fragment.text) or fragment.text[start:end] != text:
        raise ValueError(f"Context offsets differ for {anchor['role']}")
    if normalize(" ".join(words)) != text:
        raise ValueError(f"PDF anchor differs for {anchor['role']}")
    return start, end, text


def _prose_case(case: dict[str, Any], page: Any, digest: str) -> dict[str, Any]:
    case_id = case["id"]
    fragment = _read_fragment(case_id, page, digest, case["page"], case["context"], 0)
    anchors = tuple(
        ProseAnchor(*_prose_anchor(fragment, page, anchor)) for anchor in case["anchors"]
    )
    distractors = tuple(
        ProseAnchor(*_prose_anchor(fragment, page, anchor)) for anchor in case["negative_controls"]
    )
    check_prose_binding(fragment, anchors + distractors)
    return _evaluate_binding(
        case_id,
        lambda: check_prose_binding(fragment, anchors),
        lambda: bind_prose_fact(fragment, anchors),
    ) | {
        "verified_anchors": len(anchors),
        "verified_distractor_anchors": len(distractors),
    }


def replay(
    manifest: dict[str, Any], expectations: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if manifest["page_number_base"] != 1 or manifest["coordinates"] != "top_left_pdf_points":
        raise ValueError("Unsupported page or coordinate convention")
    tables, prose = manifest["table_facts"], manifest["prose_facts"]
    ids = {case["id"] for case in [*tables, *prose]}
    if len(ids) != len(tables) + len(prose):
        raise ValueError("Duplicate record IDs")
    if set(expectations) != {case["id"] for case in tables}:
        raise ValueError("Negative geometry does not cover the table sample")
    table_results: list[dict[str, Any]] = []
    prose_results: list[dict[str, Any]] = []
    with ExitStack() as stack:
        documents = {}
        for key, source in manifest["sources"].items():
            path = Path(source["directory"]) / source["file"]
            contents = path.read_bytes()
            digest = hashlib.sha256(contents).hexdigest()
            if digest != source["sha256"]:
                raise ValueError(f"Source hash mismatch for {source['file']}")
            document = pymupdf.open(stream=contents, filetype="pdf")  # type: ignore[no-untyped-call]
            documents[key] = (stack.enter_context(document), digest)
        for cases, results in ((tables, table_results), (prose, prose_results)):
            for case in cases:
                document, digest = documents[case["source"]]
                if type(case["page"]) is not int or not 1 <= case["page"] <= len(document):
                    raise ValueError(f"Invalid source page in {case['id']}")
                page = document[case["page"] - 1]
                if cases is tables:
                    results.append(_table_case(case, page, digest, expectations[case["id"]]))
                else:
                    results.append(_prose_case(case, page, digest))
    return table_results, prose_results


def _selection_probes(
    probes: list[dict[str, Any]], rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    records = {row["id"]: row["rendered"] for row in rows}
    results = []
    for probe in probes:
        available = probe["available_record_ids"]
        expected = probe["expected_record_ids"]
        if (
            len(set(available)) != len(available)
            or len(set(expected)) != len(expected)
            or not set(expected) <= set(available) <= set(records)
        ):
            raise ValueError(f"Invalid selection labels in {probe['id']}")
        eligible = {
            key: records[key]["sentences"][0]["text"]
            for key in available
            if records[key] is not None
        }
        started = perf_counter()
        result = {
            "id": probe["id"],
            "eligible": list(eligible),
            "available": available,
            "expected": expected,
        }
        try:
            selected = list(select_records(probe["review_question"], eligible, Event()))
            result.update(selected=selected, exact=set(selected) == set(expected))
        except BindingError as exc:
            result.update(error=str(exc), exact=False)
        result["seconds"] = round(perf_counter() - started, 3)
        results.append(result)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--negative-expectations", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--select", action="store_true")
    args = parser.parse_args()
    if args.report.exists():
        parser.error("--report must be a new file")
    manifest_bytes = args.manifest.read_bytes()
    manifest_digest = hashlib.sha256(manifest_bytes).hexdigest()
    manifest = json.loads(manifest_bytes)
    negative_bytes = args.negative_expectations.read_bytes()
    negatives = json.loads(negative_bytes)
    if negatives["manifest_sha256"] != manifest_digest:
        raise ValueError("Negative expectations refer to a different manifest")
    tables, prose = replay(manifest, negatives["controls"])
    controls = [control for row in tables for control in row["negatives"]]
    blanks = [item for item in controls if item["matching_geometry_blank_check"] is not None]
    selection = (
        _selection_probes(manifest["selection_probes"], tables + prose) if args.select else []
    )
    metrics = {
        "table_geometry_verified": sum(row["binding_verified"] for row in tables),
        "table_records": len(tables),
        "tables_rendered": sum(row["rendered"] is not None for row in tables),
        "table_negative_reason_matches": sum(
            item["actual"] == item["expected"] for item in controls
        ),
        "table_negative_controls": len(controls),
        "blank_or_symbol_abstentions": sum(
            item["matching_geometry_blank_check"] == "blank_fragment" for item in blanks
        ),
        "blank_or_symbol_controls": len(blanks),
        "prose_bindings_verified": sum(row["binding_verified"] for row in prose),
        "prose_records": len(prose),
        "prose_records_rendered": sum(row["rendered"] is not None for row in prose),
        "prose_anchors_verified": sum(
            row["verified_anchors"] + row["verified_distractor_anchors"] for row in prose
        ),
        "selection_probes_exact": sum(row["exact"] for row in selection),
        "selection_probes_run": len(selection),
    }
    results = {
        "manifest_sha256": manifest_digest,
        "negative_expectations_sha256": hashlib.sha256(negative_bytes).hexdigest(),
        "metrics": metrics,
        "tables": tables,
        "prose": prose,
        "selection": selection,
    }
    with args.report.open("x") as output:
        json.dump(results, output, indent=2, ensure_ascii=False)
        output.write("\n")
    print(metrics)


if __name__ == "__main__":
    main()
