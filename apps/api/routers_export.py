"""Phase 11 HTTP: redaction proposals/approvals, export keys, export
request/approve/build/download/retract, package verification."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from apps.api.deps import get_principal, get_session, set_rls_context
from apps.api.errors import problem
from apps.api.routers_cases import APIResult, _cid, _domain_error
from civictrace.application import disclosure
from civictrace.application.authz import ActorContext
from civictrace.application.cases import get_case_for_read
from civictrace.application.export import (
    ExportError,
    approve_export_package,
    approve_redaction,
    build_export,
    detect_case_redactions,
    disclosure_state,
    download_export,
    generate_keypair,
    propose_custom_redaction,
    register_key,
    request_export,
    retract_export,
    revoke_key,
    verify_package_bytes,
)
from civictrace.domain.identity import ROLE_CAPABILITIES, DomainError
from civictrace.domain.package_integrity import MAX_PACKAGE_BYTES
from civictrace.infrastructure.models_export import ExportPackage, RedactionProposal
from civictrace.infrastructure.models_identity import CaseMembership, User, WorkspaceMembership
from civictrace.infrastructure.oidc import Principal
from civictrace.infrastructure.storage import default_store

router = APIRouter(tags=["export"])


def _ctx(principal: Principal, workspace_id: str, case_id: str | None) -> ActorContext:
    return ActorContext(principal.user_id, workspace_id, case_id)


def _export_error(request: Request, e: ExportError) -> JSONResponse:
    status = {"self_approval": 403, "expired": 410}.get(e.code, 422)
    return problem(status, e.code, str(e), _cid(request))


class RedactionCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    target_type: str = Field(pattern="^(region|table_cell|field|inventory_field)$")
    target_id: str = Field(min_length=1, max_length=128)
    literal: str = Field(min_length=1, max_length=512)
    reason: str = Field(min_length=1, max_length=2000)


class ApprovalCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    reason: str = Field(min_length=1, max_length=2000)


class VerifiedSigner(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    signer_id: str
    key_id: str
    fingerprint: str


class VerificationCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    passed: bool = Field(alias="pass")
    trusted: bool | None = None


class PackageVerification(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ok: bool
    status: Literal["cryptographically_consistent", "trusted_signer", "invalid"]
    trusted: bool
    signer: VerifiedSigner
    checks: list[VerificationCheck]
    errors: list[str]
    warnings: list[str]
    disclaimer: str


def _dto(package: ExportPackage, session: Session, ctx: ActorContext) -> dict[str, Any]:
    return {
        "id": package.id,
        "claim_id": package.claim_id,
        "profile": package.profile,
        "status": package.status,
        "error_code": package.error_code,
        "requested_by": package.requested_by,
        "approved_by": package.approved_by,
        "snapshot_digest": package.snapshot_digest,
        "manifest_digest": package.manifest_digest,
        "package_hash": package.package_hash,
        "signature": package.signature,
        "supersedes_package_id": package.supersedes_package_id,
        **disclosure_state(session, ctx, package),
    }


@router.post("/export/keys", status_code=201, response_model=None)
def post_export_key(
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    try:
        if body.get("generate"):
            generated: dict[str, Any] = generate_keypair(
                session, _ctx(principal, workspace_id, None)
            )
            return generated
        key = register_key(
            session,
            _ctx(principal, workspace_id, None),
            public_key_hex=str(body.get("public_key_hex", "")),
        )
    except ExportError as e:
        return _export_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"key_id": key.key_id, "algorithm": key.algorithm}


@router.post("/cases/{case_id}/redactions/detect", response_model=None)
def post_detect(
    case_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
        rows = detect_case_redactions(session, _ctx(principal, workspace_id, case_id))
    except ExportError as e:
        return _export_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {
        "items": [
            {"id": r.id, "target_type": r.target_type, "pattern": r.pattern, "status": r.status}
            for r in rows
        ]
    }


@router.get("/cases/{case_id}/redactions", response_model=None)
def list_redactions(
    case_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
    except DomainError as e:
        return _domain_error(request, e)
    rows = (
        session.query(RedactionProposal).filter_by(workspace_id=workspace_id, case_id=case_id).all()
    )
    return {
        "items": [
            {
                "id": r.id,
                "target_type": r.target_type,
                "target_id": r.target_id,
                "pattern": r.pattern,
                "status": r.status,
                "approved_by": r.approved_by,
                **disclosure.redaction_status(session, _ctx(principal, workspace_id, case_id), r),
            }
            for r in rows
        ]
    }


@router.post("/cases/{case_id}/redactions/custom", status_code=201, response_model=None)
def post_custom_redaction(
    case_id: str,
    body: RedactionCommand,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
        row = propose_custom_redaction(
            session,
            _ctx(principal, workspace_id, case_id),
            target_type=body.target_type,
            target_id=body.target_id,
            literal=body.literal,
            reason=body.reason,
        )
    except ExportError as e:
        return _export_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": row.id, "status": row.status}


@router.post("/redactions/{proposal_id}/approve", response_model=None)
def post_approve_redaction(
    proposal_id: str,
    body: ApprovalCommand,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        row = approve_redaction(
            session, _ctx(principal, workspace_id, case_id), proposal_id, reason=body.reason
        )
    except ExportError as e:
        return _export_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": row.id, "status": row.status}


@router.post("/claims/{claim_id}/exports/request", status_code=201, response_model=None)
def post_request_export(
    claim_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        package = request_export(
            session,
            _ctx(principal, workspace_id, case_id),
            claim_id,
            supersedes_package_id=str(body.get("supersedes_package_id", "")),
        )
    except ExportError as e:
        return _export_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return _dto(package, session, _ctx(principal, workspace_id, case_id))


@router.get("/cases/{case_id}/exports", response_model=None)
def list_exports(
    case_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
    except DomainError as e:
        return _domain_error(request, e)
    rows = (
        session.query(ExportPackage)
        .filter_by(workspace_id=workspace_id, case_id=case_id)
        .order_by(ExportPackage.created_at)
        .all()
    )
    return {"items": [_dto(p, session, _ctx(principal, workspace_id, case_id)) for p in rows]}


@router.post("/exports/{package_id}/approve", response_model=None)
def post_approve_export(
    package_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        package = approve_export_package(
            session,
            _ctx(principal, workspace_id, case_id),
            package_id,
            reason=str(body.get("reason", "")),
        )
    except ExportError as e:
        return _export_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return _dto(package, session, _ctx(principal, workspace_id, case_id))


@router.post("/exports/{package_id}/build", response_model=None)
def post_build_export(
    package_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        package = build_export(
            session, _ctx(principal, workspace_id, case_id), package_id, default_store()
        )
    except ExportError as e:
        return _export_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return _dto(package, session, _ctx(principal, workspace_id, case_id))


@router.get("/exports/{package_id}/download", response_model=None)
def get_download(
    package_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> Response | JSONResponse:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        content = download_export(
            session, _ctx(principal, workspace_id, case_id), package_id, default_store()
        )
    except ExportError as e:
        return _export_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return Response(
        content=content,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename={package_id}.zip"},
    )


@router.post("/exports/{package_id}/retract", response_model=None)
def post_retract_export(
    package_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        package = retract_export(
            session,
            _ctx(principal, workspace_id, case_id),
            package_id,
            reason=str(body.get("reason", "")),
        )
    except ExportError as e:
        return _export_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return _dto(package, session, _ctx(principal, workspace_id, case_id))


@router.post(
    "/exports/verify",
    response_model=PackageVerification,
    response_model_exclude_none=True,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/zip": {
                    "schema": {"type": "string", "format": "binary", "maxLength": MAX_PACKAGE_BYTES}
                },
                "application/octet-stream": {
                    "schema": {"type": "string", "format": "binary", "maxLength": MAX_PACKAGE_BYTES}
                },
            },
        }
    },
    responses={413: {"description": "Compressed upload exceeds the 16 MiB verification bound."}},
)
async def post_verify_bytes(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    user = session.query(User).filter_by(id=principal.user_id, status="active").one_or_none()
    grants: list[WorkspaceMembership | CaseMembership] = list(
        session.query(WorkspaceMembership).filter_by(
            workspace_id=workspace_id, user_id=principal.user_id, status="active"
        )
    )
    grants.extend(
        session.query(CaseMembership).filter_by(
            workspace_id=workspace_id, user_id=principal.user_id, status="active"
        )
    )
    if user is None or not any(
        "source_read" in ROLE_CAPABILITIES.get(grant.role, frozenset()) for grant in grants
    ):
        return problem(404, "not_found", "Workspace not found.", _cid(request))
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            if not 0 <= int(declared) <= MAX_PACKAGE_BYTES:
                raise ValueError
        except ValueError:
            return problem(
                413, "package_size_limit", "Package exceeds the verification limit.", _cid(request)
            )
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > MAX_PACKAGE_BYTES:
            return problem(
                413, "package_size_limit", "Package exceeds the verification limit.", _cid(request)
            )
        content.extend(chunk)
    return verify_package_bytes(bytes(content))


@router.get("/claims/{claim_id}/disclosure-inventory", response_model=None)
def get_disclosure_inventory(
    claim_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    return disclosure.inventory(session, _ctx(principal, workspace_id, case_id), claim_id)


@router.post("/export/keys/{key_id}/revoke", response_model=None)
def post_revoke_key(
    key_id: str,
    body: ApprovalCommand,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    try:
        revoke_key(session, _ctx(principal, workspace_id, None), key_id, reason=body.reason)
    except ExportError as exc:
        return _export_error(request, exc)
    except DomainError as exc:
        return _domain_error(request, exc)
    return {"key_id": key_id, "status": "revoked"}
