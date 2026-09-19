"""Phase 11 HTTP: redaction proposals/approvals, export keys, export
request/approve/build/download/retract, package verification."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from apps.api.deps import get_principal, get_session, set_rls_context
from apps.api.errors import problem
from apps.api.routers_cases import APIResult, _cid, _domain_error
from civictrace.application.authz import ActorContext
from civictrace.application.cases import get_case_for_read
from civictrace.application.export import (
    ExportError,
    approve_export_package,
    approve_redaction,
    build_export,
    detect_case_redactions,
    download_export,
    generate_keypair,
    propose_custom_redaction,
    register_key,
    request_export,
    retract_export,
    verify_package_bytes,
)
from civictrace.domain.identity import DomainError
from civictrace.infrastructure.models_export import ExportPackage, RedactionProposal
from civictrace.infrastructure.oidc import Principal
from civictrace.infrastructure.storage import default_store

router = APIRouter(tags=["export"])


def _ctx(principal: Principal, workspace_id: str, case_id: str | None) -> ActorContext:
    return ActorContext(principal.user_id, workspace_id, case_id)


def _export_error(request: Request, e: ExportError) -> JSONResponse:
    status = {"self_approval": 403, "expired": 410}.get(e.code, 422)
    return problem(status, e.code, str(e), _cid(request))


def _dto(package: ExportPackage) -> dict[str, Any]:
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
    rows = session.query(RedactionProposal).filter_by(case_id=case_id).all()
    return {
        "items": [
            {
                "id": r.id,
                "target_type": r.target_type,
                "target_id": r.target_id,
                "pattern": r.pattern,
                "status": r.status,
                "approved_by": r.approved_by,
            }
            for r in rows
        ]
    }


@router.post("/cases/{case_id}/redactions/custom", status_code=201, response_model=None)
def post_custom_redaction(
    case_id: str,
    body: dict[str, Any],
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
            target_type=str(body.get("target_type", "")),
            target_id=str(body.get("target_id", "")),
            literal=str(body.get("literal", "")),
        )
    except ExportError as e:
        return _export_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": row.id, "status": row.status}


@router.post("/redactions/{proposal_id}/approve", response_model=None)
def post_approve_redaction(
    proposal_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        row = approve_redaction(session, _ctx(principal, workspace_id, case_id), proposal_id)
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
    return _dto(package)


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
        .filter_by(case_id=case_id)
        .order_by(ExportPackage.created_at)
        .all()
    )
    return {"items": [_dto(p) for p in rows]}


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
    return _dto(package)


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
    return _dto(package)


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
    return _dto(package)


@router.post("/exports/verify", response_model=None)
async def post_verify_bytes(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    content = await request.body()
    _ = session
    return verify_package_bytes(content)
