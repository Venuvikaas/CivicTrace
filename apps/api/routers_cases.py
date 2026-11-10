"""Phase 1 HTTP: workspaces, cases, memberships, audit. Cursor-free list (Phase 0
pagination contract: explicit sort; full cursor pagination lands with corpus scale)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from apps.api.deps import get_principal, get_session, set_rls_context
from apps.api.errors import problem
from civictrace.application.authz import ActorContext
from civictrace.application.cases import (
    _Conflict,
    create_case,
    create_workspace,
    get_case_for_read,
    set_membership,
    update_case,
)
from civictrace.domain.identity import CaseScope, DomainError
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.models_identity import AuditEvent, Case, CaseMembership
from civictrace.infrastructure.oidc import Principal

router = APIRouter(tags=["cases"])

APIResult = dict[str, object] | JSONResponse


class WorkspaceIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class CaseIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    purpose: str = ""
    period_start: str = ""
    period_end: str = ""
    jurisdiction_pack: str = ""
    jurisdiction_pack_version: str = ""
    access_basis: str = ""
    disclosure_status: str = "internal"


class CasePatch(BaseModel):
    title: str | None = None
    purpose: str | None = None
    period_start: str | None = None
    period_end: str | None = None
    access_basis: str | None = None
    disclosure_status: str | None = None
    status: str | None = None


class MembershipIn(BaseModel):
    user_id: str
    role: str
    status: str = "invited"


def _cid(request: Request) -> str:
    return getattr(request.state, "correlation_id", "")


def _domain_error(request: Request, e: DomainError | IntegrityError) -> JSONResponse:
    msg = str(e)
    if isinstance(e, IntegrityError):
        return problem(e.status, e.code, msg, _cid(request))
    if isinstance(e, _Conflict):
        return problem(
            409,
            "version_conflict",
            msg,
            _cid(request),
            errors=[{"current_version": e.current_version}],
        )
    if "not found" in msg or "no case membership" in msg or "no workspace membership" in msg:
        return problem(404, "not_found", "Not found.", _cid(request))
    if "lacks" in msg or "scope required" in msg:
        return problem(403, "forbidden", msg, _cid(request))
    return problem(422, "domain_error", msg, _cid(request))


def _case_dto(c: Case) -> dict[str, object]:
    return {
        "id": c.id,
        "workspace_id": c.workspace_id,
        "title": c.title,
        "purpose": c.purpose,
        "period_start": c.period_start,
        "period_end": c.period_end,
        "jurisdiction_pack": c.jurisdiction_pack,
        "jurisdiction_pack_version": c.jurisdiction_pack_version,
        "access_basis": c.access_basis,
        "disclosure_status": c.disclosure_status,
        "status": c.status,
        "version_no": c.version_no,
    }


@router.post("/workspaces", status_code=201, response_model=None)
def post_workspace(
    body: WorkspaceIn,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
) -> APIResult:
    try:
        ws = create_workspace(session, principal.user_id, body.name)
    except (DomainError, IntegrityError) as e:
        return _domain_error(request, e)
    return {"id": ws.id, "name": ws.name, "status": ws.status}


@router.post("/workspaces/{workspace_id}/cases", status_code=201, response_model=None)
def post_case(
    workspace_id: str,
    body: CaseIn,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    try:
        case = create_case(
            session, ActorContext(principal.user_id, workspace_id), CaseScope(**body.model_dump())
        )
    except (DomainError, IntegrityError) as e:
        return _domain_error(request, e)
    return _case_dto(case)


@router.get("/workspaces/{workspace_id}/cases", response_model=None)
def list_cases(
    workspace_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    sort: str = Query(default="created_at"),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    _ = sort
    rows = session.query(Case).filter_by(workspace_id=workspace_id).order_by(Case.created_at).all()
    # Only cases the principal can read (application-level filter; RLS also guards PG).
    visible = []
    for c in rows:
        try:
            get_case_for_read(session, ActorContext(principal.user_id, workspace_id), c.id)
            visible.append(_case_dto(c))
        except DomainError:
            continue
    if not visible:
        # Distinguish "no membership at all" (empty, not 404: workspace listing is scoped).
        return {"items": [], "sort": "created_at"}
    return {"items": visible, "sort": "created_at"}


@router.get("/cases/{case_id}", response_model=None)
def get_case(
    case_id: str,
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        case = get_case_for_read(session, ActorContext(principal.user_id, workspace_id), case_id)
    except (DomainError, IntegrityError) as e:
        return _domain_error(request, e)
    response.headers["ETag"] = f'"{case.version_no}"'
    return _case_dto(case)


@router.patch("/cases/{case_id}", response_model=None)
def patch_case(
    case_id: str,
    body: CasePatch,
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    if_match: str | None = Header(default=None),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    if if_match is None:
        return problem(
            428, "precondition_required", "If-Match with aggregate version required.", _cid(request)
        )
    try:
        expected = int(if_match.strip().strip('"'))
    except ValueError:
        return problem(
            400, "bad_version", "If-Match must be the integer aggregate version.", _cid(request)
        )
    try:
        case = update_case(
            session,
            ActorContext(principal.user_id, workspace_id),
            case_id,
            {k: v for k, v in body.model_dump().items()},
            expected,
            reason="api patch",
        )
    except (DomainError, IntegrityError) as e:
        return _domain_error(request, e)
    response.headers["ETag"] = f'"{case.version_no}"'
    return _case_dto(case)


@router.post("/cases/{case_id}/members", status_code=201, response_model=None)
def post_member(
    case_id: str,
    body: MembershipIn,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        m = set_membership(
            session,
            ActorContext(principal.user_id, workspace_id),
            case_id,
            body.user_id,
            body.role,
            body.status,
        )
    except (DomainError, IntegrityError) as e:
        return _domain_error(request, e)
    return {"id": m.id, "user_id": m.user_id, "role": m.role, "status": m.status}


@router.get("/cases/{case_id}/audit", response_model=None)
def get_audit(
    case_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, ActorContext(principal.user_id, workspace_id), case_id)
    except (DomainError, IntegrityError) as e:
        return _domain_error(request, e)
    # Audit read requires reviewer-level capability (sensitive action history).
    from civictrace.application.authz import require_case_capability

    try:
        require_case_capability(
            session, ActorContext(principal.user_id, workspace_id, case_id), "review"
        )
    except (DomainError, IntegrityError) as e:
        return _domain_error(request, e)
    events = (
        session.query(AuditEvent)
        .filter_by(workspace_id=workspace_id, case_id=case_id)
        .order_by(AuditEvent.timestamp, AuditEvent.id)
        .all()
    )
    return {
        "items": [
            {
                "id": e.id,
                "actor": e.actor,
                "action": e.action,
                "object_type": e.object_type,
                "object_id": e.object_id,
                "reason": e.reason,
                "timestamp": e.timestamp.isoformat() if e.timestamp else None,
                "prev_hash": e.prev_hash,
                "hash": e.hash,
            }
            for e in events
        ]
    }


@router.get("/cases/{case_id}/members", response_model=None)
def list_members(
    case_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, ActorContext(principal.user_id, workspace_id), case_id)
    except (DomainError, IntegrityError) as e:
        return _domain_error(request, e)
    rows = session.query(CaseMembership).filter_by(case_id=case_id).all()
    return {"items": [{"user_id": m.user_id, "role": m.role, "status": m.status} for m in rows]}
