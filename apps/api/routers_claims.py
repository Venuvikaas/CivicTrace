"""Phase 4 HTTP: packs/templates, claims/versions, coverage, records,
assignments, manual evidence links, comments, readiness gates."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from apps.api.deps import get_principal, get_session, set_rls_context
from apps.api.errors import problem
from apps.api.routers_cases import APIResult, _cid, _domain_error
from civictrace.application.authz import ActorContext, require_case_capability
from civictrace.application.cases import _Conflict, get_case_for_read
from civictrace.application.claims import (
    ClaimsError,
    adapt_template,
    add_comment,
    confirm_link,
    create_assignment,
    create_claim,
    create_records_request,
    edit_claim,
    get_readiness,
    propose_link,
    reject_link,
    resolve_records_request,
    seed_pack,
    set_coverage,
    transition_claim,
)
from civictrace.domain.identity import DomainError
from civictrace.infrastructure.models_claims import (
    Assignment,
    Claim,
    ClaimComment,
    ClaimTemplate,
    ClaimVersion,
    CoverageEntry,
    CoverageHistory,
    EvidenceLink,
    EvidenceRequirement,
    PolicyPack,
    RecordsRequest,
)
from civictrace.infrastructure.oidc import Principal

router = APIRouter(tags=["claims"])


def _ctx(principal: Principal, workspace_id: str, case_id: str) -> ActorContext:
    return ActorContext(principal.user_id, workspace_id, case_id)


def _claims_error(request: Request, e: ClaimsError) -> JSONResponse:
    status = {"unknown_template": 404, "source_version_mismatch": 422}.get(e.code, 422)
    return problem(status, e.code, str(e), _cid(request))


def _claim_dto(session: Session, claim: Claim) -> dict[str, Any]:
    versions = (
        session.query(ClaimVersion)
        .filter_by(claim_id=claim.id)
        .order_by(ClaimVersion.version_no)
        .all()
    )
    return {
        "id": claim.id,
        "case_id": claim.case_id,
        "template_id": claim.template_id,
        "title": claim.title,
        "state": claim.state,
        "owner": claim.owner,
        "consequence_level": claim.consequence_level,
        "version_no": claim.version_no,
        "versions": [
            {
                "id": v.id,
                "version_no": v.version_no,
                "wording": v.wording,
                "assertion": v.structured_assertion,
                "template_version": v.template_version,
                "reason": v.reason,
            }
            for v in versions
        ],
    }


@router.post("/packs/seed", response_model=None)
def post_seed_pack(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    try:
        pack = seed_pack(session, ActorContext(principal.user_id, workspace_id, None))
    except DomainError as e:
        return _domain_error(request, e)
    return {
        "id": pack.id,
        "pack_id": pack.pack_id,
        "version": pack.version,
        "signature": pack.signature_status,
    }


@router.get("/packs", response_model=None)
def list_packs(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    packs = session.query(PolicyPack).filter_by(workspace_id=workspace_id).all()
    _ = request
    return {
        "items": [
            {
                "id": p.id,
                "pack_id": p.pack_id,
                "version": p.version,
                "authority": p.authority,
                "limitations": p.limitations,
                "status": p.status,
                "signature": p.signature_status,
            }
            for p in packs
        ]
    }


@router.get("/templates", response_model=None)
def list_templates(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    templates = session.query(ClaimTemplate).filter_by(workspace_id=workspace_id).all()
    _ = request
    return {
        "items": [
            {
                "id": t.id,
                "template_key": t.template_key,
                "version": t.version,
                "claim_type": t.claim_type,
                "assertion_schema": t.assertion_schema,
                "evidence_classes": t.evidence_classes,
                "valid_roles": t.valid_roles,
                "controlling_source_needs": t.controlling_source_needs,
                "recipe_refs": t.recipe_refs,
                "review_policy": t.review_policy,
                "wording_rules": t.wording_rules,
            }
            for t in templates
        ]
    }


@router.post("/cases/{case_id}/claims", status_code=201, response_model=None)
def post_claim(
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
        assertion = body.get("assertion", {})
        claim = create_claim(
            session,
            _ctx(principal, workspace_id, case_id),
            template_key=str(body.get("template_key", "")),
            title=str(body.get("title", "")),
            wording=str(body.get("wording", "")),
            assertion=dict(assertion) if isinstance(assertion, dict) else {},
            scope=str(body.get("scope", "")),
            owner=str(body.get("owner", "")),
            consequence_level=str(body.get("consequence_level", "informational")),
        )
    except ClaimsError as e:
        return _claims_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return _claim_dto(session, claim)


@router.get("/cases/{case_id}/claims", response_model=None)
def list_claims(
    case_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
        require_case_capability(session, _ctx(principal, workspace_id, case_id), "source_read")
    except DomainError as e:
        return _domain_error(request, e)
    claims = session.query(Claim).filter_by(case_id=case_id).order_by(Claim.created_at).all()
    return {"items": [_claim_dto(session, c) for c in claims]}


def _load_claim(
    session: Session, request: Request, principal: Principal, workspace_id: str, claim_id: str
) -> tuple[Claim | None, JSONResponse | None]:
    claim = session.query(Claim).filter_by(id=claim_id, workspace_id=workspace_id).one_or_none()
    if claim is None:
        return None, problem(404, "not_found", "Not found.", _cid(request))
    set_rls_context(session, workspace_id, principal.user_id, claim.case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, claim.case_id), claim.case_id)
        require_case_capability(
            session, _ctx(principal, workspace_id, claim.case_id), "source_read"
        )
    except DomainError as e:
        return None, _domain_error(request, e)
    return claim, None


@router.get("/claims/{claim_id}", response_model=None)
def get_claim_detail(
    claim_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    claim, err = _load_claim(session, request, principal, workspace_id, claim_id)
    if err is not None or claim is None:
        return err  # type: ignore[return-value]
    return _claim_dto(session, claim)


@router.post("/claims/{claim_id}/versions", status_code=201, response_model=None)
def post_claim_version(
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
        assertion = body.get("assertion")
        version = edit_claim(
            session,
            _ctx(principal, workspace_id, case_id),
            claim_id,
            expected_version_no=int(body.get("expected_version_no", 0)),
            wording=str(body.get("wording", "")),
            assertion=dict(assertion) if isinstance(assertion, dict) else None,
            reason=str(body.get("reason", "")),
        )
    except _Conflict as e:
        return _domain_error(request, e)
    except ClaimsError as e:
        return _claims_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": version.id, "version_no": version.version_no, "wording": version.wording}


@router.post("/claims/{claim_id}/adapt", response_model=None)
def post_adapt(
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
        version = adapt_template(
            session,
            _ctx(principal, workspace_id, case_id),
            claim_id,
            template_key=str(body.get("template_key", "")),
            reason=str(body.get("reason", "")),
        )
    except ClaimsError as e:
        return _claims_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {
        "id": version.id,
        "version_no": version.version_no,
        "template_version": version.template_version,
    }


@router.post("/claims/{claim_id}/transition", response_model=None)
def post_transition(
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
        claim = transition_claim(
            session, _ctx(principal, workspace_id, case_id), claim_id, str(body.get("to_state", ""))
        )
    except ClaimsError as e:
        return _claims_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": claim.id, "state": claim.state}


@router.get("/claims/{claim_id}/readiness", response_model=None)
def get_readiness_view(
    claim_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        gates = get_readiness(session, _ctx(principal, workspace_id, case_id), claim_id)
    except DomainError as e:
        return _domain_error(request, e)
    return {"unmet_gates": gates, "ready": len(gates) == 0}


@router.get("/claims/{claim_id}/requirements", response_model=None)
def list_requirements(
    claim_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    claim, err = _load_claim(session, request, principal, workspace_id, claim_id)
    if err is not None or claim is None:
        return err  # type: ignore[return-value]
    reqs = session.query(EvidenceRequirement).filter_by(claim_id=claim.id).all()
    items: list[dict[str, Any]] = []
    for req in reqs:
        entry = session.query(CoverageEntry).filter_by(requirement_id=req.id).one_or_none()
        items.append(
            {
                "id": req.id,
                "requirement_key": req.requirement_key,
                "expected_class": req.expected_class,
                "cardinality": req.cardinality,
                "rationale": req.rationale,
                "required": req.required,
                "coverage": {
                    "id": entry.id,
                    "state": entry.state,
                    "notes": entry.notes,
                    "search_scope": entry.search_scope,
                    "searched_at": entry.searched_at,
                    "request_id": entry.request_id,
                }
                if entry
                else None,
            }
        )
    return {"items": items}


@router.post("/requirements/{requirement_id}/coverage", response_model=None)
def post_coverage(
    requirement_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        entry = set_coverage(
            session,
            _ctx(principal, workspace_id, case_id),
            requirement_id,
            state=str(body.get("state", "")),
            notes=str(body.get("notes", "")),
            search_scope=str(body.get("search_scope", "")),
            request_id=str(body.get("request_id", "")),
            reason=str(body.get("reason", "")),
        )
    except ClaimsError as e:
        return _claims_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": entry.id, "state": entry.state}


@router.get("/requirements/{requirement_id}/coverage/history", response_model=None)
def get_coverage_history(
    requirement_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        require_case_capability(session, _ctx(principal, workspace_id, case_id), "source_read")
        req = (
            session.query(EvidenceRequirement)
            .filter_by(id=requirement_id, case_id=case_id)
            .one_or_none()
        )
        if req is None:
            return problem(404, "not_found", "Not found.", _cid(request))
        entry = session.query(CoverageEntry).filter_by(requirement_id=req.id).one_or_none()
        if entry is None:
            return {"items": []}
        rows = (
            session.query(CoverageHistory)
            .filter_by(entry_id=entry.id)
            .order_by(CoverageHistory.created_at)
            .all()
        )
    except DomainError as e:
        return _domain_error(request, e)
    return {
        "items": [
            {"from": h.from_state, "to": h.to_state, "actor": h.actor, "reason": h.reason}
            for h in rows
        ]
    }


@router.post("/claims/{claim_id}/records-requests", status_code=201, response_model=None)
def post_records_request(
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
        rr = create_records_request(
            session,
            _ctx(principal, workspace_id, case_id),
            claim_id,
            title=str(body.get("title", "")),
            requirement_id=str(body.get("requirement_id", "")),
            assignee=str(body.get("assignee", "")),
        )
    except ClaimsError as e:
        return _claims_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": rr.id, "status": rr.status}


@router.get("/claims/{claim_id}/records-requests", response_model=None)
def list_records_requests(
    claim_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    claim, err = _load_claim(session, request, principal, workspace_id, claim_id)
    if err is not None or claim is None:
        return err  # type: ignore[return-value]
    rows = session.query(RecordsRequest).filter_by(claim_id=claim.id).all()
    return {
        "items": [
            {
                "id": r.id,
                "title": r.title,
                "requirement_id": r.requirement_id,
                "assignee": r.assignee,
                "status": r.status,
            }
            for r in rows
        ]
    }


@router.post("/records-requests/{request_id}/resolve", response_model=None)
def post_resolve_request(
    request_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        rr = resolve_records_request(
            session,
            _ctx(principal, workspace_id, case_id),
            request_id,
            fulfilled=bool(body.get("fulfilled", True)),
        )
    except ClaimsError as e:
        return _claims_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": rr.id, "status": rr.status}


@router.post("/claims/{claim_id}/assignments", status_code=201, response_model=None)
def post_assignment(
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
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
        assignment = create_assignment(
            session,
            _ctx(principal, workspace_id, case_id),
            target_type=str(body.get("target_type", "claim")),
            target_id=str(body.get("target_id", claim_id)),
            assignee=str(body.get("assignee", "")),
        )
    except ClaimsError as e:
        return _claims_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": assignment.id, "status": assignment.status}


@router.get("/claims/{claim_id}/assignments", response_model=None)
def list_assignments(
    claim_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    claim, err = _load_claim(session, request, principal, workspace_id, claim_id)
    if err is not None or claim is None:
        return err  # type: ignore[return-value]
    rows = session.query(Assignment).filter_by(case_id=claim.case_id).all()
    mine = [a for a in rows if a.target_id == claim.id]
    return {
        "items": [
            {
                "id": a.id,
                "target_type": a.target_type,
                "target_id": a.target_id,
                "assignee": a.assignee,
                "status": a.status,
            }
            for a in mine
        ]
    }


@router.post("/claim-versions/{version_id}/links", status_code=201, response_model=None)
def post_link(
    version_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        link = propose_link(
            session,
            _ctx(principal, workspace_id, case_id),
            version_id,
            source_version_id=str(body.get("source_version_id", "")),
            target_type=str(body.get("target_type", "")),
            target_id=str(body.get("target_id", "")),
            role=str(body.get("role", "supports")),
        )
    except ClaimsError as e:
        return _claims_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": link.id, "status": link.status}


@router.get("/claim-versions/{version_id}/links", response_model=None)
def list_links(
    version_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        require_case_capability(session, _ctx(principal, workspace_id, case_id), "source_read")
        version = (
            session.query(ClaimVersion).filter_by(id=version_id, case_id=case_id).one_or_none()
        )
        if version is None:
            return problem(404, "not_found", "Not found.", _cid(request))
        links = session.query(EvidenceLink).filter_by(claim_version_id=version.id).all()
    except DomainError as e:
        return _domain_error(request, e)
    return {
        "items": [
            {
                "id": lnk.id,
                "source_version_id": lnk.source_version_id,
                "target_type": lnk.target_type,
                "target_id": lnk.target_id,
                "role": lnk.role,
                "status": lnk.status,
                "visual_verified": lnk.visual_verified,
                "reviewer": lnk.reviewer,
            }
            for lnk in links
        ]
    }


@router.post("/links/{link_id}/confirm", response_model=None)
def post_confirm(
    link_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        link = confirm_link(
            session,
            _ctx(principal, workspace_id, case_id),
            link_id,
            reason=str(body.get("reason", "")),
            visual_verified=body.get("visual_verified") is True,
            verification_id=str(body.get("verification_id", "")),
        )
    except ClaimsError as e:
        return _claims_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": link.id, "status": link.status}


@router.post("/links/{link_id}/reject", response_model=None)
def post_reject(
    link_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        link = reject_link(
            session,
            _ctx(principal, workspace_id, case_id),
            link_id,
            reason=str(body.get("reason", "")),
        )
    except ClaimsError as e:
        return _claims_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": link.id, "status": link.status}


@router.post("/claims/{claim_id}/comments", status_code=201, response_model=None)
def post_comment(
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
        comment = add_comment(
            session,
            _ctx(principal, workspace_id, case_id),
            claim_id,
            body=str(body.get("body", "")),
        )
    except ClaimsError as e:
        return _claims_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": comment.id}


@router.get("/claims/{claim_id}/comments", response_model=None)
def list_comments(
    claim_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    claim, err = _load_claim(session, request, principal, workspace_id, claim_id)
    if err is not None or claim is None:
        return err  # type: ignore[return-value]
    rows = (
        session.query(ClaimComment)
        .filter_by(claim_id=claim.id)
        .order_by(ClaimComment.created_at)
        .all()
    )
    return {"items": [{"id": c.id, "author": c.author, "body": c.body} for c in rows]}
