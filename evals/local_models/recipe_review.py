"""Prepare form-bound evidence at ingestion and query it without opening source files."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, Literal

import pymupdf

from civictrace.domain.reconcile import CURRENCIES, UNIT_DIMENSIONS
from evals.local_models.recipe_acceptance import FieldKind, Form
from evals.local_models.record_layout import native_records
from evals.local_models.record_summary import (
    BindingError,
    Fragment,
    _inside,
    normalize,
)
from evals.local_models.source_records import Clip, SourceRecord, check_record

_QUANTITY_LABELS = frozenset({"qty", "quantity", "scheduled quantity", "estimated quantity"})
_UNIT_LABELS = frozenset({"unit", "units", "unit of measure", "uom"})
_PRICE_LABELS = frozenset({"unit price", "unit cost", "unit rate", "extended amount", "total cost"})
_ITEM_LABELS = frozenset({"item number", "item no", "line item", "bid item", "contract number"})
_LABELS: dict[Form, dict[FieldKind, frozenset[str]]] = {
    "bid_tabulation": {
        "quantity": _QUANTITY_LABELS | {"bid quantity"},
        "unit": _UNIT_LABELS,
        "amount": _PRICE_LABELS | {"bid total", "total bid", "total price"},
        "identifier": _ITEM_LABELS | {"bid number", "bidder identifier"},
        "date": frozenset({"bid date", "bid opening date"}),
    },
    "pay_application": {
        "quantity": _QUANTITY_LABELS | {"quantity to date", "quantity this period"},
        "unit": _UNIT_LABELS,
        "amount": _PRICE_LABELS
        | {
            "scheduled value",
            "work completed this period",
            "work completed from previous application",
            "materials presently stored",
            "total completed and stored to date",
            "balance to finish",
            "current payment due",
            "total earned less retainage",
            "retainage",
        },
        "identifier": _ITEM_LABELS | {"application number", "application no"},
        "date": frozenset({"application date", "period from", "period to", "period ending"}),
    },
    "change_order": {
        "quantity": _QUANTITY_LABELS | {"change in quantity", "revised quantity"},
        "unit": _UNIT_LABELS,
        "amount": _PRICE_LABELS
        | {"change order amount", "net change", "original contract sum", "revised contract sum"},
        "identifier": _ITEM_LABELS | {"change order number", "change order no"},
        "date": frozenset(
            {"change order date", "approval date", "effective date", "revised completion date"}
        ),
    },
}

_NUMBER = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
_DENOMINATION = rf"(?:(?:[$€£]|{'|'.join(sorted(CURRENCIES))})\s*)?"
_MONEY = re.compile(rf"(?:[+−-]?\s*{_DENOMINATION}{_NUMBER}|\(\s*{_DENOMINATION}{_NUMBER}\s*\))")
_QUANTITY_VALUE = re.compile(rf"[+−-]?\s*{_NUMBER}(?:\s*(?P<unit>[a-z%²³]+(?: [a-z]+)?))?", re.I)
_UNITS = (
    frozenset(UNIT_DIMENSIONS)
    | frozenset(
        "ea each lf sf sy cy ft in m² m³ ft² ft³ lb lbs gal ton tons tonne hr hrs ls".split()
    )
    | {"lump sum"}
)
_IDENTIFIER = re.compile(r"[A-Z0-9]+(?:[-./][A-Z0-9]+)*", re.I)
_DATE_FORMATS = ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%d %B %Y")


def _matches_kind(text: str, kind: FieldKind) -> bool:
    if kind == "amount":
        return _MONEY.fullmatch(text) is not None
    if kind == "quantity":
        match = _QUANTITY_VALUE.fullmatch(text)
        return bool(match and (match["unit"] is None or match["unit"].casefold() in _UNITS))
    if kind == "unit":
        return text.casefold() in _UNITS
    if kind == "identifier":
        return _IDENTIFIER.fullmatch(text) is not None
    for pattern in _DATE_FORMATS:
        try:
            datetime.strptime(text, pattern)
        except ValueError:
            continue
        return True
    return False


@dataclass(frozen=True)
class RequestedField:
    id: str
    kind: FieldKind
    selection: int
    printed_label: str
    # Exact, printed row and group labels supplied by the field request.
    context_labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvidenceRecord:
    bound: SourceRecord
    quotes: tuple[str, ...]


@dataclass(frozen=True)
class NativeArtifact:
    clip: Clip
    form: Form
    records: tuple[EvidenceRecord, ...]


@dataclass(frozen=True)
class ScanArtifact:
    clip: Clip
    ocr: tuple[Fragment, ...]
    status: Literal["available", "unreadable", "ingestion_unavailable"]


def prepare_native(page: Any, clip: Clip, form: Form) -> NativeArtifact:
    """Bind layout and read quotes once while the page is available to ingestion."""
    candidates = []
    for record in native_records(page, clip):
        if record.kind not in {"field", "cell"}:
            continue
        quotes = tuple(
            page.get_text("text", clip=pymupdf.Rect(fragment.box), sort=True)  # type: ignore[no-untyped-call]
            for fragment in record.citations
        )
        if all(
            normalize(quote) == fragment.text
            for quote, fragment in zip(quotes, record.citations, strict=True)
        ):
            candidates.append(EvidenceRecord(record, quotes))
    return NativeArtifact(clip, form, tuple(candidates))


def _label(text: str) -> str:
    return normalize(text).casefold().strip(" .:")


def _bind_field(field: RequestedField, source: NativeArtifact) -> EvidenceRecord | None:
    printed = _label(field.printed_label)
    if printed not in _LABELS[source.form][field.kind]:
        return None
    context = {_label(text) for text in field.context_labels}
    eligible = []
    for option in source.records:
        proof = option.bound
        if proof.kind not in {"field", "cell"} or not proof.value_parts:
            continue
        check_record(proof)
        if len(proof.citations) != len(option.quotes) or any(
            fragment.origin != (source.clip.digest, source.clip.page)
            or not _inside(fragment.box, source.clip.box)
            or normalize(quote) != fragment.text
            for fragment, quote in zip(proof.citations, option.quotes, strict=True)
        ):
            raise BindingError("invalid_ingested_evidence")
        labels = proof.citations[: -proof.value_parts]
        value = normalize(" ".join(part.text for part in proof.citations[-proof.value_parts :]))
        if not _matches_kind(value, field.kind):
            continue
        if proof.kind == "cell" and not context:
            continue
        if _label(labels[-1].text) == printed and context <= {
            _label(fragment.text) for fragment in labels[:-1]
        }:
            eligible.append(option)
    return eligible[0] if len(eligible) == 1 else None


def review_fields(
    fields: Sequence[RequestedField],
    artifacts: Sequence[NativeArtifact | ScanArtifact],
) -> dict[str, Any]:
    """Return each unambiguous exact match and keep scan readback separate."""
    if not fields or len(fields) > 12 or len({field.id for field in fields}) != len(fields):
        raise BindingError("invalid_recipe_fields")
    indexed = {item.clip.selection: item for item in artifacts}
    if len(indexed) != len(artifacts):
        raise BindingError("duplicate_ingested_selection")
    results: dict[str, dict[str, Any]] = {}
    assisted = {}
    for field in fields:
        source = indexed.get(field.selection)
        results[field.id] = {"id": field.id, "status": "not_found"}
        if isinstance(source, ScanArtifact):
            if any(
                part.origin != (source.clip.digest, source.clip.page)
                or not _inside(part.box, source.clip.box)
                for part in source.ocr
            ):
                raise BindingError("invalid_ingested_ocr")
            assisted[field.selection] = {
                "source_sha256": source.clip.digest,
                "page": source.clip.page,
                "crop": source.clip.box,
                "status": source.status,
                "ocr": [asdict(part) for part in source.ocr],
            }
            results[field.id]["status"] = "assisted"
        elif isinstance(source, NativeArtifact) and (record := _bind_field(field, source)):
            results[field.id].update(
                status="found",
                citations=[
                    {**asdict(fragment), "text": quote}
                    for fragment, quote in zip(record.bound.citations, record.quotes, strict=True)
                ],
            )
    return {"fields": list(results.values()), "assisted": list(assisted.values())}
