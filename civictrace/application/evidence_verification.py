"""Authenticated, append-only verification of one exact extraction target."""

from __future__ import annotations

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
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.models_integrity import EvidenceValueVerification
from civictrace.infrastructure.models_processing import CorrectionAnnotation


def clean(value: str) -> str:
    return " ".join(value.split())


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
    commit: bool = True,
) -> EvidenceValueVerification:
    if target_type not in ("region", "table_cell"):
        raise IntegrityError(
            "unsupported_target", "Value verification supports regions and cells only."
        )
    resolved = target(session, ctx, source_version_id, target_type, target_id)
    if not resolved["processable"]:
        raise IntegrityError("unavailable_extraction", "Required processing/lineage is incomplete.")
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
    correction = None
    if target_type == "region":
        correction = (
            session.query(CorrectionAnnotation)
            .filter_by(
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id,
                region_id=target_id,
                status="accepted",
            )
            .order_by(CorrectionAnnotation.updated_at.desc(), CorrectionAnnotation.id.desc())
            .first()
        )
    if correction_annotation_id:
        if correction is None or correction.id != correction_annotation_id:
            raise IntegrityError(
                "correction_target_mismatch",
                "Correction is not the current accepted correction on this exact region.",
            )
        if confirmed_value != clean(correction.proposed_text):
            raise IntegrityError(
                "correction_value_mismatch", "Value must match the referenced accepted correction."
            )
    elif correction is not None:
        raise IntegrityError(
            "correction_reference_required", "Reference the current accepted correction explicitly."
        )
    elif confirmed_value != clean(resolved["original_value"]):
        raise IntegrityError(
            "verification_value_mismatch",
            "Value differs from this target's extraction; use a target-bound accepted correction.",
        )
    existing = (
        session.query(EvidenceValueVerification)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            target_digest=resolved["digest"],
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
        target_digest=resolved["digest"],
        raw_extracted_value=resolved["raw_extracted_value"],
        original_value=resolved["original_value"],
        confirmed_value=confirmed_value,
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
        record.target_digest != resolved["digest"]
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
    supplied = str(citation.get("raw", "")) or resolved["original_value"]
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
