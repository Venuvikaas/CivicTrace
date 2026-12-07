"""Conservative, source-linked comparison of manually selected document roles."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy.orm import Session
from sqlalchemy.orm.query import RowReturningQuery

from civictrace.application.authz import ActorContext
from civictrace.application.claims import create_claim, propose_link
from civictrace.application.evidence_verification import (
    current_correction,
    quantity_at,
    validate_quantity_span,
)
from civictrace.application.integrity import current_version, guarded, require_scope, target
from civictrace.application.processing import propose_correction, review_correction
from civictrace.application.transactions import command_commit
from civictrace.domain.integrity import IntegrityError, digest
from civictrace.domain.reconcile import UNIT_DIMENSIONS
from civictrace.infrastructure.models_claims import Claim, ClaimTemplate, ClaimVersion, EvidenceLink
from civictrace.infrastructure.models_corpus import OriginalArtifact, Source, SourceVersion
from civictrace.infrastructure.models_processing import CorrectionAnnotation, ProcessingRun, Region

TEMPLATE = "quantity-variance-v1"
MAX_REGIONS = 10_000
MAX_CANDIDATES = 20
MAX_CHOICES = 200
COMPARISON_ID = "quantity_comparison_id"
Role = Literal["permitted", "invoiced"]
_QUANTITY = re.compile(
    r"(?<![\w.+,−-])[+−-]?[0-9,]{1,20}(?:\.[0-9]{1,6})? ?(?P<unit>[a-zA-Z%]{1,8})(?![\w%])"
)
_ITEM = re.compile(
    r"\b(?:line\s+item|item)\s+(?:no\.?\s+|#\s*)?"
    r"(?=[\w.-]{0,31}\d)([A-Z0-9][A-Z0-9_.-]{0,31})\b|\b(LI[-_]\d{1,12})\b",
    re.I,
)
_LABELS = {
    "permitted": re.compile(
        r"\b(?:permitted|approved|authorized|scheduled|contract)(?:\s+quantity)?\s*[:=]?\s*$",
        re.I,
    ),
    "invoiced": re.compile(r"\b(?:invoiced|billed)(?:\s+quantity)?\s*[:=]?\s*$", re.I),
}


@dataclass(frozen=True)
class Reading:
    target_id: str
    item_ref: str
    text: str
    start: int
    end: int
    amount: Decimal
    unit: str
    explicitly_labeled: bool
    correction_id: str = ""


@dataclass(frozen=True)
class QuantityScan:
    readings: list[Reading]
    ambiguous_items: set[str]
    has_ambiguous_quantity: bool


def _item_refs(text: str) -> set[str]:
    return {str(m[1] or m[2]).upper() for m in _ITEM.finditer(text)}


def _reading(region_id: str, text: str, role: Role) -> Reading | None:
    # One quantity per extracted region. Never pick one from a row with several
    # amounts or infer what an isolated number or a unit in another cell means.
    if len(text) > 4096:
        return None
    references = [(m[1] or m[2], m.span(1 if m[1] else 2)) for m in _ITEM.finditer(text)]
    items = {name.upper() for name, _ in references}
    if len(items) > 1:
        return None
    hits = []
    for match in _QUANTITY.finditer(text):
        if any(start < match.end() and match.start() < end for _, (start, end) in references):
            continue
        try:
            parsed = quantity_at(text, match.start(), match.end(), match[0])
        except IntegrityError:
            if match["unit"] in UNIT_DIMENSIONS:
                return None
            continue
        hits.append((match, parsed))
    if len(hits) != 1:
        return None
    match, (amount, unit) = hits[0]
    start, end = match.span()
    if any(other != role and label.search(text[:start]) for other, label in _LABELS.items()):
        return None
    labeled = bool(_LABELS[role].fullmatch(text[:start].strip()))
    return Reading(region_id, next(iter(items), ""), text, start, end, amount, unit, labeled)


def _document_query(
    session: Session, ctx: ActorContext
) -> RowReturningQuery[tuple[SourceVersion, Source]]:
    return (
        session.query(SourceVersion, Source)
        .join(Source, Source.id == SourceVersion.source_id)
        .join(OriginalArtifact, OriginalArtifact.id == SourceVersion.artifact_id)
        .filter(
            SourceVersion.workspace_id == ctx.workspace_id,
            SourceVersion.case_id == ctx.case_id,
            Source.workspace_id == ctx.workspace_id,
            Source.case_id == ctx.case_id,
            SourceVersion.status == "accepted",
            SourceVersion.processing_status.in_(("succeeded", "partial")),
            OriginalArtifact.detected_mime == "application/pdf",
            OriginalArtifact.scan_status == "clean",
        )
    )


def comparison_sources(session: Session, ctx: ActorContext) -> dict[str, Any]:
    require_scope(session, ctx)
    rows = (
        _document_query(session, ctx)
        .order_by(SourceVersion.acquired_at.desc(), SourceVersion.id.desc())
        .limit(MAX_CHOICES + 1)
        .all()
    )
    return {
        "items": [
            {
                "id": version.id,
                "source_id": source.id,
                "filename": source.original_filename,
                "version_no": version.version_no,
                "processing_status": version.processing_status,
            }
            for version, source in rows[:MAX_CHOICES]
        ],
        "limited": len(rows) > MAX_CHOICES,
    }


def _readings(
    session: Session, ctx: ActorContext, version: SourceVersion, role: Role
) -> QuantityScan:
    run = (
        session.query(ProcessingRun)
        .filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id, source_version_id=version.id)
        .order_by(ProcessingRun.created_at.desc(), ProcessingRun.id.desc())
        .first()
    )
    if run is None or run.state not in {"succeeded", "partial"}:
        raise IntegrityError(
            "comparison_source_unavailable", "Open the latest processing result.", 409
        )
    rows = (
        session.query(Region.id, Region.normalized_text)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            source_version_id=version.id,
            run_id=run.id,
        )
        .order_by(Region.reading_order, Region.id)
        .limit(MAX_REGIONS + 1)
        .all()
    )
    if len(rows) > MAX_REGIONS:
        raise IntegrityError(
            "comparison_source_limit", "This document has too many regions to compare."
        )
    corrections = (
        session.query(CorrectionAnnotation)
        .join(Region, Region.id == CorrectionAnnotation.region_id)
        .filter(
            CorrectionAnnotation.workspace_id == ctx.workspace_id,
            CorrectionAnnotation.case_id == ctx.case_id,
            CorrectionAnnotation.status == "accepted",
            Region.workspace_id == ctx.workspace_id,
            Region.case_id == ctx.case_id,
            Region.source_version_id == version.id,
            Region.run_id == run.id,
        )
        .order_by(CorrectionAnnotation.updated_at.desc(), CorrectionAnnotation.id.desc())
    )
    current: dict[str, CorrectionAnnotation] = {}
    for correction in corrections:
        current.setdefault(correction.region_id, correction)
    readings: list[Reading] = []
    ambiguous_items: set[str] = set()
    has_ambiguous_quantity = False
    for region_id, original_text in rows:
        accepted = current.get(region_id)
        text = accepted.proposed_text if accepted else original_text or ""
        reading = _reading(region_id, text, role)
        if reading is not None:
            readings.append(replace(reading, correction_id=accepted.id) if accepted else reading)
        elif any(m["unit"] in UNIT_DIMENSIONS for m in _QUANTITY.finditer(text)):
            ambiguous_items.update(_item_refs(text))
            has_ambiguous_quantity = True
    return QuantityScan(readings, ambiguous_items, has_ambiguous_quantity)


def _pairs(permitted: QuantityScan, invoiced: QuantityScan) -> list[tuple[Reading, Reading]]:
    def by_item(readings: list[Reading]) -> dict[str, list[Reading]]:
        groups: dict[str, list[Reading]] = defaultdict(list)
        for row in readings:
            if row.item_ref:
                groups[row.item_ref].append(row)
        return groups

    left, right = by_item(permitted.readings), by_item(invoiced.readings)
    pairs = [
        (left[key][0], right[key][0])
        for key in sorted(
            (left.keys() & right.keys()) - permitted.ambiguous_items - invoiced.ambiguous_items
        )
        if len(left[key]) == len(right[key]) == 1
    ]
    if (
        not (permitted.has_ambiguous_quantity or invoiced.has_ambiguous_quantity)
        and len(permitted.readings) == len(invoiced.readings) == 1
    ):
        before, after = permitted.readings[0], invoiced.readings[0]
        if (
            not before.item_ref
            and not after.item_ref
            and before.explicitly_labeled
            and after.explicitly_labeled
        ):
            pairs.append((before, after))
    return [(a, b) for a, b in pairs if a.unit == b.unit and a.amount != b.amount]


def _evidence(
    session: Session, ctx: ActorContext, version: SourceVersion, source: Source, reading: Reading
) -> dict[str, Any] | None:
    try:
        resolved = target(session, ctx, version.id, "region", reading.target_id)
    except IntegrityError as error:
        if error.code in {"invalid_target", "invalid_provenance"}:
            return None
        raise
    correction = current_correction(resolved)
    source_text = correction["proposed_text"] if correction else resolved["original_value"]
    if (
        not resolved["processable"]
        or (correction["id"] if correction else "") != reading.correction_id
        or source_text != reading.text
    ):
        return None
    value = reading.text[reading.start : reading.end]
    span = {
        "start": reading.start,
        "end": reading.end,
        "expected_target_digest": resolved["digest"],
    }
    bound = validate_quantity_span(resolved, span, value, correction=correction)
    return {
        "source_version_id": version.id,
        "target_type": "region",
        "target_id": reading.target_id,
        "filename": source.original_filename,
        "page_id": bound["page_id"],
        "page_index": bound["page_index"],
        "bbox": bound["bbox"],
        "target_digest": resolved["digest"],
        "text": reading.text,
        "value": value,
        "span": span,
        "correction_id": reading.correction_id,
        "low_confidence": resolved["low_confidence"],
    }


def _has_template(session: Session, ctx: ActorContext) -> bool:
    return (
        session.query(ClaimTemplate.id)
        .filter_by(
            workspace_id=ctx.workspace_id,
            template_key=TEMPLATE,
        )
        .count()
        == 1
    )


def find_discrepancies(
    session: Session, ctx: ActorContext, permitted_id: str, invoiced_id: str
) -> dict[str, Any]:
    require_scope(session, ctx)
    documents = {
        version.id: (version, source)
        for version, source in _document_query(session, ctx)
        .filter(SourceVersion.id.in_((permitted_id, invoiced_id)))
        .all()
    }
    if permitted_id not in documents or invoiced_id not in documents:
        raise IntegrityError(
            "comparison_source_unavailable", "Choose two processed PDFs in this case.", 409
        )
    permitted, permitted_source = documents[permitted_id]
    invoiced, invoiced_source = documents[invoiced_id]
    if permitted.source_id == invoiced.source_id or permitted.artifact_id == invoiced.artifact_id:
        raise IntegrityError("comparison_sources_must_differ", "Choose two distinct documents.")
    matches = _pairs(
        _readings(session, ctx, permitted, "permitted"),
        _readings(session, ctx, invoiced, "invoiced"),
    )
    candidates = []
    for before, after in matches[:MAX_CANDIDATES]:
        left = _evidence(session, ctx, permitted, permitted_source, before)
        right = _evidence(session, ctx, invoiced, invoiced_source, after)
        if left is None or right is None:
            continue
        identity = digest(
            {
                "rule": "quantity_comparison_v1",
                "workspace": ctx.workspace_id,
                "case": ctx.case_id,
                "permitted": left["target_digest"],
                "invoiced": right["target_digest"],
            }
        )
        candidates.append(
            {
                "id": identity,
                "item_ref": before.item_ref,
                "unit": before.unit,
                "delta": format(after.amount - before.amount, "f"),
                "permitted": left,
                "invoiced": right,
            }
        )
    return {
        "items": candidates,
        "limited": len(matches) > MAX_CANDIDATES,
        "can_save_draft": _has_template(session, ctx),
    }


def _current_candidate(result: dict[str, Any], candidate_id: str) -> dict[str, Any]:
    candidate = next((row for row in result["items"] if row["id"] == candidate_id), None)
    if candidate is None:
        raise IntegrityError("comparison_changed", "The sources changed. Compare them again.", 409)
    return dict(candidate)


@guarded("review", schema=True)
def correct_discrepancy_value(
    session: Session,
    ctx: ActorContext,
    permitted_id: str,
    invoiced_id: str,
    candidate_id: str,
    role: Role,
    value: str,
    reason: str,
) -> str:
    candidate = _current_candidate(
        find_discrepancies(session, ctx, permitted_id, invoiced_id), candidate_id
    )
    value = " ".join(value.split())
    if not reason.strip() or not _QUANTITY.fullmatch(value):
        raise IntegrityError(
            "invalid_quantity_correction", "Enter a complete quantity and a reason."
        )
    quantity_at(value, 0, len(value), value)
    evidence = candidate[role]
    if value == evidence["value"]:
        raise IntegrityError("unchanged_quantity", "Enter a different quantity.")
    passage = evidence["text"]
    span = evidence["span"]
    replacement = passage[: span["start"]] + value + passage[span["end"] :]
    if len(replacement) > 4000:
        raise IntegrityError(
            "comparison_correction_too_long", "This passage is too long to correct here."
        )
    correction = propose_correction(
        session, ctx, evidence["target_id"], replacement, reason.strip()
    )
    review_correction(session, ctx, correction.id, True, reason.strip())
    command_commit(session)
    return correction.id


@guarded("source_write", schema=True)
def save_discrepancy(
    session: Session, ctx: ActorContext, permitted_id: str, invoiced_id: str, candidate_id: str
) -> Claim:
    result = find_discrepancies(session, ctx, permitted_id, invoiced_id)
    candidate = _current_candidate(result, candidate_id)
    if not result["can_save_draft"]:
        raise IntegrityError(
            "comparison_template_required",
            "This workspace needs a quantity-variance claim template.",
            409,
        )
    before, after = candidate["permitted"], candidate["invoiced"]
    item_ref = candidate["item_ref"] or "User-selected document pair"
    assertion = {
        "line_item_ref": item_ref,
        "permitted_quantity": before["value"],
        "invoiced_quantity": after["value"],
        "unit": candidate["unit"],
        COMPARISON_ID: candidate_id,
    }
    expected = {
        (before["source_version_id"], before["target_id"], "defines"),
        (after["source_version_id"], after["target_id"], "supports"),
    }
    existing = (
        session.query(Claim)
        .join(ClaimVersion, ClaimVersion.claim_id == Claim.id)
        .filter(
            Claim.workspace_id == ctx.workspace_id,
            Claim.case_id == ctx.case_id,
            ClaimVersion.workspace_id == ctx.workspace_id,
            ClaimVersion.case_id == ctx.case_id,
            ClaimVersion.version_no == 1,
            ClaimVersion.structured_assertion[COMPARISON_ID].as_string() == candidate_id,
        )
        .all()
    )
    for claim in existing:
        version = current_version(session, ctx, claim.id)
        template = session.get(ClaimTemplate, claim.template_id)
        links = (
            session.query(EvidenceLink)
            .filter_by(
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id,
                claim_version_id=version.id,
                target_type="region",
            )
            .filter(EvidenceLink.status.in_(("proposed", "confirmed")))
            .all()
        )
        if (
            claim.state == "draft"
            and version.version_no == 1
            and version.structured_assertion == assertion
            and template is not None
            and template.workspace_id == ctx.workspace_id
            and template.template_key == TEMPLATE
            and expected <= {(link.source_version_id, link.target_id, link.role) for link in links}
        ):
            command_commit(session)
            return claim
    if existing:
        raise IntegrityError(
            "comparison_draft_changed",
            "The saved claim or its evidence changed. Reopen it from the claim board.",
            409,
        )

    claim = create_claim(
        session,
        ctx,
        template_key=TEMPLATE,
        title=f"Quantity comparison · {item_ref}",
        wording="Review the difference between the quantities in the selected source passages.",
        assertion=assertion,
    )
    version = current_version(session, ctx, claim.id)
    for evidence, role in ((before, "defines"), (after, "supports")):
        propose_link(
            session,
            ctx,
            version.id,
            source_version_id=evidence["source_version_id"],
            target_type="region",
            target_id=evidence["target_id"],
            role=role,
        )
    command_commit(session)
    return claim
