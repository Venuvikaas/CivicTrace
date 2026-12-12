"""Prepare form-bound evidence at ingestion and query it without opening source files."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, Literal

import pymupdf

from civictrace.domain.reconcile import CURRENCIES
from civictrace.evidence.record_layout import native_records
from civictrace.evidence.record_summary import (
    BindingError,
    Fragment,
    _inside,
    normalize,
)
from civictrace.evidence.source_records import _PRINTED_UNITS, Clip, SourceRecord, check_record

Form = Literal["bid_tabulation", "pay_application", "change_order"]
FieldKind = Literal["quantity", "unit", "amount", "identifier", "date"]

_QUANTITY_LABELS = frozenset({"qty", "quantity", "scheduled quantity", "estimated quantity"})
_UNIT_LABELS = frozenset({"unit", "units", "unit of measure", "uom"})
_PRICE_LABELS = frozenset({"unit price", "unit cost", "unit rate", "extended amount", "total cost"})
_ITEM_LABELS = frozenset({"item number", "item no", "line item", "bid item", "contract number"})
_LABELS: dict[Form, dict[FieldKind, frozenset[str]]] = {
    "bid_tabulation": {
        "quantity": _QUANTITY_LABELS | {"bid quantity"},
        "unit": _UNIT_LABELS,
        "amount": _PRICE_LABELS
        | {
            "bid total",
            "total bid",
            "total price",
            "unit price bid",
            "bid unit price",
            "item subtotal",
            "total base bid",
            "base bid total",
            "bid",
            "bid as submitted",
            "lump sum",
            "adjusted to correct quantities",
        },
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
            "less retainage",
            "less previous payments",
            "subtotal",
        },
        "identifier": _ITEM_LABELS | {"application number", "application no"},
        "date": frozenset(
            {"date", "application date", "period from", "period to", "period ending"}
        ),
    },
    "change_order": {
        "quantity": _QUANTITY_LABELS | {"change in quantity", "revised quantity"},
        "unit": _UNIT_LABELS,
        "amount": _PRICE_LABELS
        | {
            "change order amount",
            "amount",
            "net change",
            "original contract sum",
            "revised contract sum",
            "increase this change order",
            "decrease this change order",
            "contract price incorporating this change order",
        },
        "identifier": _ITEM_LABELS | {"change order number", "change order no"},
        "date": frozenset(
            {
                "change order date",
                "approval date",
                "effective date",
                "revised completion date",
                "original contract substantial completion date",
                "original contract final completion date",
                "substantial completion",
                "ready for final payment",
                "proposed contract completion date",
            }
        ),
    },
}

_NUMBER = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
_DENOMINATION = rf"(?:(?:[$€£]|{'|'.join(sorted(CURRENCIES))})\s*)?"
_MONEY = re.compile(rf"(?:[+−-]?\s*{_DENOMINATION}{_NUMBER}|\(\s*{_DENOMINATION}{_NUMBER}\s*\))")
_QUANTITY_VALUE = re.compile(rf"[+−-]?\s*{_NUMBER}(?:\s*(?P<unit>[a-z%²³]+(?: [a-z]+)?))?", re.I)
_IDENTIFIER = re.compile(r"[A-Z0-9]+(?:[-./][A-Z0-9]+)*", re.I)
_DATE_FORMATS = (
    "%Y-%m-%d",
    "%B %d, %Y",
    "%b %d, %Y",
    "%d %B %Y",
    "%m/%d/%Y",
    "%m/%d/%y",
    "%d/%m/%Y",
    "%d/%m/%y",
)


def _matches_kind(text: str, kind: FieldKind) -> bool:
    if kind == "amount":
        return _MONEY.fullmatch(text) is not None
    if kind == "quantity":
        match = _QUANTITY_VALUE.fullmatch(text)
        return bool(match and (match["unit"] is None or match["unit"].casefold() in _PRINTED_UNITS))
    if kind == "unit":
        return text.casefold() in _PRINTED_UNITS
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
    return NativeArtifact(clip, form, extract_evidence(page, clip))


def extract_evidence(page: Any, clip: Clip) -> tuple[EvidenceRecord, ...]:
    candidates = []
    for record in native_records(page, clip, typed_fields=True):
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
    return tuple(candidates)


def _label(text: str) -> str:
    return normalize(text).casefold().strip(" .:")


def _printed_role(text: str, form: Form) -> str:
    label = _label(text)
    if form == "bid_tabulation" and label in {
        "unit price bid",
        "bid unit price",
        "unit amt",
        "unit bid",
    }:
        return "unit price"
    return label


_BID_AMOUNT_ROW = re.compile(
    r"^(?:base bid|(?:add |bid )?alt(?:ernate)? #?[1-9]\d?|total bid amount)(?:$|[ :#-])"
)
_SURETY_ROLE = re.compile(r"\b(?:insurance|surety|casualty|indemnity)\b")
_PRINTED_MONEY = re.compile(r"[$€£]|\b(?:" + "|".join(sorted(CURRENCIES)) + r")\b")


def _bidder_as_column(labels: tuple[Fragment, ...], value: str, requested: str) -> bool:
    if not _BID_AMOUNT_ROW.match(_label(labels[0].text)) or not _PRINTED_MONEY.search(value):
        return False
    if len(labels) == 2:
        name = _label(labels[-1].text)
    elif len(labels) == 3 and _label(labels[-1].text) in {"total base bid", "total bid"}:
        name = _label(labels[-2].text)
    else:
        return False
    return name == requested


def _bind_field(field: RequestedField, source: NativeArtifact) -> tuple[EvidenceRecord | None, str]:
    printed = _printed_role(field.printed_label, source.form)
    numbered_alternate = (
        source.form == "bid_tabulation"
        and field.kind == "amount"
        and re.fullmatch(r"alternate (?:no\.?|number) [1-9][0-9]?", printed) is not None
    )
    registered = printed in _LABELS[source.form][field.kind] or numbered_alternate
    context = {_label(text) for text in field.context_labels}
    bidder_column = not registered and source.form == "bid_tabulation" and field.kind == "amount"
    if not registered and not (bidder_column and context):
        return None, "unrecognized_header"
    eligible = []
    header_seen = context_seen = False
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
        if bidder_column:
            if (
                proof.kind != "cell"
                or _label(labels[0].text) not in context
                or not _bidder_as_column(labels, value, printed)
            ):
                continue
        elif _printed_role(labels[-1].text, source.form) != printed:
            continue
        header_seen = True
        if (proof.kind == "cell" or printed == "date") and not context:
            continue
        printed_context = {_label(part.text) for part in labels[:-1]}
        if (
            proof.kind == "cell"
            and source.form == "bid_tabulation"
            and field.kind == "amount"
            and len(labels) == 2
            and (numbered_alternate or printed in {"total base bid", "base bid total"})
        ):
            rank = re.fullmatch(r"#[1-9]\d{0,2} (.+)", _label(labels[0].text))
            if rank:
                printed_context.add(rank[1])
        if (
            source.form == "change_order"
            and field.kind == "date"
            and "contract times with all approved change orders" in printed_context
        ):
            printed_context.add("times with all approved change orders")
        if context <= printed_context:
            context_seen = True
            if _matches_kind(value, field.kind):
                eligible.append(option)
    if len(eligible) == 1:
        return eligible[0], "found"
    if eligible:
        return None, "ambiguous_match"
    if context_seen:
        return None, "unrecognized_unit" if field.kind == "unit" else "value_shape_mismatch"
    if header_seen:
        return None, "context_unbound"
    if not registered:
        return None, "unrecognized_header"
    return None, "field_not_extracted" if source.records else "no_records_extracted"


def review_fields(
    fields: Sequence[RequestedField],
    artifacts: Sequence[NativeArtifact | ScanArtifact],
    *,
    diagnostics: dict[str, str] | None = None,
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
        elif isinstance(source, NativeArtifact):
            record, disposition = _bind_field(field, source)
            if diagnostics is not None:
                diagnostics[field.id] = disposition
            if record is None:
                continue
            results[field.id].update(
                status="found",
                citations=[
                    {**asdict(fragment), "text": quote}
                    for fragment, quote in zip(record.bound.citations, record.quotes, strict=True)
                ],
            )
    return {"fields": list(results.values()), "assisted": list(assisted.values())}
