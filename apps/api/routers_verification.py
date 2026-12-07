"""Explicit human value-verification commands; reviewer identity is never a body field."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from apps.api.deps import get_principal, get_session, set_rls_context
from civictrace.application.authz import ActorContext
from civictrace.application.evidence_verification import (
    current_correction,
    verification_dto,
    verify_value,
)
from civictrace.application.integrity import require_schema, require_scope, target
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.models_integrity import EvidenceValueVerification
from civictrace.infrastructure.oidc import Principal

router = APIRouter(tags=["evidence-verification"])


class VerificationSpan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    start: int = Field(ge=0, le=65536)
    end: int = Field(ge=1, le=65536)
    expected_target_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class VerificationCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source_version_id: str = Field(min_length=1, max_length=36)
    target_type: str = Field(pattern="^(region|table_cell)$")
    target_id: str = Field(min_length=1, max_length=128)
    confirmed_value: str = Field(min_length=1, max_length=8000)
    reason: str = Field(min_length=1, max_length=2000)
    visually_verified: bool = False
    correction_annotation_id: str = Field(default="", max_length=36)
    text_span: VerificationSpan | None = None


@router.post("/cases/{case_id}/evidence-verifications", status_code=201)
def post_verification(
    case_id: str,
    body: VerificationCommand,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> dict[str, object]:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    ctx = ActorContext(principal.user_id, workspace_id, case_id)
    record = verify_value(session, ctx, **body.model_dump())
    return verification_dto(session, ctx, record)


@router.get("/cases/{case_id}/evidence-verifications")
def get_verifications(
    case_id: str,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    source_version_id: str | None = Query(None),
    target_type: str | None = Query(None),
    target_id: str | None = Query(None),
) -> dict[str, object]:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    ctx = ActorContext(principal.user_id, workspace_id, case_id)
    require_scope(session, ctx)
    require_schema(session)
    query = session.query(EvidenceValueVerification).filter_by(
        workspace_id=workspace_id, case_id=case_id
    )
    for field, value in (
        ("source_version_id", source_version_id),
        ("target_type", target_type),
        ("target_id", target_id),
    ):
        if value is not None:
            query = query.filter(getattr(EvidenceValueVerification, field) == value)
    span_source = None
    if source_version_id and target_id and target_type in ("region", "table_cell"):
        try:
            resolved = target(session, ctx, source_version_id, target_type, target_id)
        except IntegrityError as exc:
            if exc.code not in ("invalid_target", "invalid_provenance"):
                raise
        else:
            correction = current_correction(resolved)
            extracted = correction["proposed_text"] if correction else resolved["original_value"]
            if resolved["processable"] and 0 < len(extracted) <= 65536:
                span_source = {
                    "text": extracted,
                    "target_digest": resolved["digest"],
                    **({"correction_annotation_id": correction["id"]} if correction else {}),
                }
    return {
        "span_source": span_source,
        "items": [
            verification_dto(session, ctx, record)
            for record in query.order_by(EvidenceValueVerification.created_at)
        ],
    }
