"""Authenticated, append-only verification of one exact extraction target."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext
from civictrace.application.cases import _audit
from civictrace.application.integrity import (
    eligible_reviewer,
    facts,
    guarded,
    require_scope,
    schema_available,
    target,
)
from civictrace.application.transactions import command_commit
from civictrace.domain import new_id
from civictrace.domain.integrity import IntegrityError, digest
from civictrace.domain.reconcile import QUANTITY_RE, ReconcileError, parse_quantity
from civictrace.infrastructure.models_integrity import EvidenceValueVerification
from civictrace.infrastructure.models_processing import CorrectionAnnotation


def clean(value: str) -> str:
    return " ".join(value.split())


def quantity_at(text: str, start: object, end: object, confirmed_value: str) -> tuple[Decimal, str]:
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
        raise IntegrityError("invalid_text_span", "Select a valid range in the extracted text.")
    selected = text[start:end]
    if selected != confirmed_value or selected != selected.strip():
        raise IntegrityError(
            "invalid_text_span", "Verify the exact selected text, without padding."
        )
    before, after = text[:start], text[end:]
    if (
        (before and (before[-1].isalnum() or before[-1] in "+-−_"))
        or (after and (after[0].isalnum() or after[0] in "%²³/_"))
        or re.search(r"(?:[+−-]\s*|[.,]|\d[.,\s]\s*)$", before)
        or re.match(r"[.,]\s*\d", after)
        or re.match(r"\s*(?:[/⁄∕÷×*·⋅^⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]|per\s+\w)", after, re.IGNORECASE)
    ):
        raise IntegrityError("invalid_text_span", "Select a complete quantity and unit.")
    match = QUANTITY_RE.fullmatch(selected.replace("−", "-"))
    if not match or not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", match[1]):
        raise IntegrityError("invalid_text_span", "Select a supported quantity and unit.")
    try:
        return parse_quantity(selected, "selected evidence")
    except ReconcileError as exc:
        raise IntegrityError("invalid_text_span", "Select a supported quantity and unit.") from exc


def current_correction(resolved: dict[str, Any]) -> dict[str, Any] | None:
    """Current reviewer-approved text without changing the historical target digest."""
    rows: list[dict[str, Any]] = resolved["identity"]["accepted_corrections"]
    return max(rows, key=lambda row: (row["updated_at"], row["id"]), default=None)


def validate_quantity_span(
    resolved: dict[str, Any],
    selection: dict[str, Any],
    confirmed_value: str,
    *,
    correction: dict[str, Any] | None = None,
) -> dict[str, Any]:
    text = correction["proposed_text"] if correction else resolved["original_value"]
    start, end = selection.get("start"), selection.get("end")
    if resolved["digest"] != selection.get("expected_target_digest"):
        raise IntegrityError(
            "stale_verification", "Source or extraction changed. Reopen the source.", 409
        )
    quantity_at(text, start, end, confirmed_value)
    identity = resolved["identity"]
    return {
        "start": start,
        "end": end,
        "page_id": identity["page"]["id"],
        "page_index": identity["page"]["page_index"],
        "bbox": [identity["target"][key] for key in ("x0", "y0", "x1", "y1")],
    }


def _verification_digest(resolved: dict[str, Any], span: dict[str, Any] | None) -> str:
    if span is None:
        return str(resolved["digest"])
    return digest({"target": resolved["digest"], "normalized_text_span_v1": span})


@guarded("review", schema=True)
def verify_value(
    session: Session,
    ctx: ActorContext,
    *,
    source_version_id: str,
    target_type: str,
    target_id: str,
    confirmed_value: str,
    reason: str,
    visually_verified: bool = False,
    correction_annotation_id: str = "",
    text_span: dict[str, Any] | None = None,
    commit: bool = True,
) -> EvidenceValueVerification:
    if target_type not in ("region", "table_cell"):
        raise IntegrityError(
            "unsupported_target", "Value verification supports regions and cells only."
        )
    resolved = target(session, ctx, source_version_id, target_type, target_id)
    if not resolved["processable"]:
        raise IntegrityError("unavailable_extraction", "Required processing/lineage is incomplete.")
    exact_value = confirmed_value
    confirmed_value = clean(confirmed_value)
    if not confirmed_value or not reason.strip():
        raise IntegrityError(
            "invalid_verification", "A confirmed value and reviewer reason are required."
        )
    if resolved["low_confidence"] and not visually_verified:
        raise IntegrityError(
            "visual_verification_required",
            "Low-confidence evidence needs explicit visual confirmation.",
        )
    correction = current_correction(resolved)
    if correction_annotation_id:
        if correction is None or correction["id"] != correction_annotation_id:
            raise IntegrityError(
                "correction_target_mismatch",
                "Correction is not the current accepted correction on this exact region.",
            )
    elif correction is not None:
        raise IntegrityError(
            "correction_reference_required", "Reference the current accepted correction explicitly."
        )
    span = None
    if text_span is not None:
        span = validate_quantity_span(resolved, text_span, exact_value, correction=correction)
    elif correction is not None:
        if confirmed_value != clean(correction["proposed_text"]):
            raise IntegrityError(
                "correction_value_mismatch", "Value must match the referenced accepted correction."
            )
    elif confirmed_value != clean(resolved["original_value"]):
        raise IntegrityError(
            "verification_value_mismatch",
            "Value differs from this target's extraction; use a target-bound accepted correction.",
        )
    target_digest = _verification_digest(resolved, span)
    existing = (
        session.query(EvidenceValueVerification)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            target_digest=target_digest,
            reviewer_id=ctx.user_id,
            confirmed_value=confirmed_value,
            reason=reason.strip(),
            correction_annotation_id=correction_annotation_id,
            visually_verified=visually_verified,
        )
        .one_or_none()
    )
    if existing is not None:
        return existing
    record = EvidenceValueVerification(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        source_version_id=source_version_id,
        target_type=target_type,
        target_id=target_id,
        processing_run_id=resolved["processing_run_id"],
        source_sha256=resolved["source_sha256"],
        target_digest=target_digest,
        raw_extracted_value=resolved["raw_extracted_value"],
        original_value=resolved["original_value"],
        confirmed_value=confirmed_value,
        text_span=span,
        correction_annotation_id=correction_annotation_id,
        visually_verified=visually_verified,
        reviewer_id=ctx.user_id,
        reason=reason.strip(),
    )
    session.add(record)
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "evidence.value_verify",
        "evidence_value_verification",
        record.id,
        reason=record.reason,
        after={
            "source_version_id": source_version_id,
            "target_type": target_type,
            "target_id": target_id,
            "target_digest": record.target_digest,
            **({"text_span": span} if span is not None else {}),
            "reviewer_id": ctx.user_id,
            "reason": record.reason,
        },
        case_id=ctx.case_id,
    )
    if commit:
        command_commit(session)
    return record


def verification_for_citation(
    session: Session,
    ctx: ActorContext,
    citation: dict[str, Any],
) -> EvidenceValueVerification | None:
    """A flag/name cannot supply this proof; stale records are never upgraded."""
    require_scope(session, ctx)
    identity = str(citation.get("verification_id", ""))
    if not identity:
        return None
    if not schema_available(session):
        raise IntegrityError(
            "integrity_schema_required", "P1 verification schema is required.", 503
        )
    record = (
        session.query(EvidenceValueVerification)
        .filter_by(
            id=identity,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
        )
        .one_or_none()
    )
    if record is None:
        raise IntegrityError("invalid_verification", "Verification not found in this scope.")
    if any(
        str(citation.get(key, "")) != getattr(record, key)
        for key in (
            "source_version_id",
            "target_type",
            "target_id",
        )
    ):
        raise IntegrityError(
            "verification_target_mismatch",
            "Verification belongs to a different exact target/version.",
        )
    resolved = target(session, ctx, record.source_version_id, record.target_type, record.target_id)
    if (
        record.target_digest != _verification_digest(resolved, record.text_span)
        or record.processing_run_id != resolved["processing_run_id"]
        or not resolved["processable"]
    ):
        raise IntegrityError(
            "stale_verification",
            "Extraction/correction/processing changed; verify the current target again.",
            409,
        )
    if not eligible_reviewer(session, ctx, record.reviewer_id):
        raise IntegrityError(
            "ineligible_verification",
            "Verification reviewer no longer has the required active grant.",
        )
    if resolved["low_confidence"] and not record.visually_verified:
        raise IntegrityError(
            "visual_verification_required", "No durable visual confirmation exists."
        )
    correction = current_correction(resolved)
    if record.correction_annotation_id != (correction["id"] if correction else ""):
        raise IntegrityError("stale_verification", "The current accepted correction changed.", 409)
    if record.text_span is not None:
        span = record.text_span
        text = correction["proposed_text"] if correction else resolved["original_value"]
        if clean(text[span["start"] : span["end"]]) != record.confirmed_value:
            raise IntegrityError("stale_verification", "Selected quantity changed.", 409)
    default_value = record.confirmed_value if record.text_span else resolved["original_value"]
    raw = citation.get("raw")
    supplied = default_value if raw is None or raw == "" else str(raw)
    if clean(supplied) != clean(record.confirmed_value):
        raise IntegrityError(
            "verification_value_mismatch", "Input value does not match its durable verification."
        )
    if citation.get("reviewer") and citation["reviewer"] != record.reviewer_id:
        raise IntegrityError(
            "reviewer_is_server_owned",
            "Reviewer identity is established by the verification record.",
        )
    return record


def verification_dto(
    session: Session, ctx: ActorContext, record: EvidenceValueVerification
) -> dict[str, Any]:
    data = facts(record)
    if record.text_span is not None and record.correction_annotation_id:
        correction = (
            session.query(CorrectionAnnotation)
            .filter_by(
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id,
                region_id=record.target_id,
                id=record.correction_annotation_id,
                status="accepted",
            )
            .one_or_none()
        )
        if correction is not None:
            data["span_source_text"] = correction.proposed_text
    try:
        verification_for_citation(
            session,
            ctx,
            {
                "verification_id": record.id,
                "source_version_id": record.source_version_id,
                "target_type": record.target_type,
                "target_id": record.target_id,
                "raw": record.confirmed_value,
            },
        )
        data["current"] = True
    except IntegrityError as error:
        data["current"] = False
        data["unmet_reason"] = error.code
    return data
