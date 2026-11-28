"""Phase 10 HTTP: challenge snapshots, review decisions, alternatives,
disputes, approval policy, corrections, retractions, review queue."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from apps.api.deps import get_principal, get_session, set_rls_context
from apps.api.errors import problem
from apps.api.routers_cases import APIResult, _cid, _domain_error
from civictrace.application.authz import ActorContext
from civictrace.application.cases import get_case_for_read
from civictrace.application.integrity import current_version, require_scope
from civictrace.application.review import (
    ReviewError,
    approve_export,
    approve_wording,
    challenge_decide,
    correct_claim,
    decide_alternative,
    full_gates,
    get_policy,
    mark_unresolved,
    open_dispute,
    prepare_challenge,
    propose_alternative,
    request_source_control_review,
    resolve_dispute,
    retract_claim,
    review_change_role,
    review_queue,
    review_reject_link,
    review_status,
    set_policy,
    snapshot_freshness,
)
from civictrace.domain.identity import DomainError
from civictrace.infrastructure.models_review import (
    AlternativeExplanation,
    ChallengeSnapshot,
    Dispute,
    ReviewDecision,
)
from civictrace.infrastructure.oidc import Principal

router = APIRouter(tags=["review"])


def _ctx(principal: Principal, workspace_id: str, case_id: str) -> ActorContext:
    return ActorContext(principal.user_id, workspace_id, case_id)


def _review_error(request: Request, e: ReviewError) -> JSONResponse:
    status = {"self_review": 403, "conflicted": 403, "self_approval": 403}.get(e.code, 422)
    return problem(status, e.code, str(e), _cid(request))


@router.get("/claims/{claim_id}/readiness/full", response_model=None)
def get_full_readiness(
    claim_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        gates = full_gates(session, _ctx(principal, workspace_id, case_id), claim_id)
        status = review_status(session, _ctx(principal, workspace_id, case_id), claim_id)
    except DomainError as e:
        return _domain_error(request, e)
    return {"unmet_gates": gates, "ready": len(gates) == 0, **status}


@router.post("/claims/{claim_id}/challenge/prepare", response_model=None)
def post_prepare(
    claim_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        snapshot = prepare_challenge(session, _ctx(principal, workspace_id, case_id), claim_id)
    except ReviewError as e:
        return _review_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": snapshot.id, "status": snapshot.status, "version_no": snapshot.version_no}


@router.get("/challenge/{snapshot_id}/freshness", response_model=None)
def get_freshness(
    snapshot_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        require_scope(session, _ctx(principal, workspace_id, case_id))
        snapshot = (
            session.query(ChallengeSnapshot)
            .filter_by(id=snapshot_id, workspace_id=workspace_id, case_id=case_id)
            .one_or_none()
        )
        if snapshot is None:
            return problem(404, "not_found", "Not found.", _cid(request))
        fresh, reasons = snapshot_freshness(
            session, _ctx(principal, workspace_id, case_id), snapshot
        )
        status = review_status(session, _ctx(principal, workspace_id, case_id), snapshot.claim_id)
    except DomainError as e:
        return _domain_error(request, e)
    return {"fresh": fresh, "reasons": reasons, "status": snapshot.status, **status}


@router.post("/challenge/{snapshot_id}/decide", response_model=None)
def post_decide(
    snapshot_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        record = challenge_decide(
            session,
            _ctx(principal, workspace_id, case_id),
            snapshot_id,
            decision=str(body.get("decision", "")),
            reason=str(body.get("reason", "")),
            conflict_declared=bool(body.get("conflict_declared", False)),
        )
    except ReviewError as e:
        return _review_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": record.id, "decision": record.decision}


@router.post("/links/{link_id}/review-reject", response_model=None)
def post_review_reject(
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
        link = review_reject_link(
            session,
            _ctx(principal, workspace_id, case_id),
            link_id,
            reason=str(body.get("reason", "")),
        )
    except ReviewError as e:
        return _review_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": link.id, "status": link.status}


@router.post("/links/{link_id}/review-role", response_model=None)
def post_review_role(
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
        link = review_change_role(
            session,
            _ctx(principal, workspace_id, case_id),
            link_id,
            new_role=str(body.get("new_role", "")),
            reason=str(body.get("reason", "")),
        )
    except ReviewError as e:
        return _review_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": link.id, "status": link.status, "role": link.role}


@router.post("/claims/{claim_id}/alternatives", status_code=201, response_model=None)
def post_alternative(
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
        supporting = body.get("supporting_links", [])
        contradicting = body.get("contradicting_links", [])
        alternative = propose_alternative(
            session,
            _ctx(principal, workspace_id, case_id),
            claim_id,
            text=str(body.get("text", "")),
            category=str(body.get("category", "")),
            supporting=list(supporting) if isinstance(supporting, list) else [],
            contradicting=list(contradicting) if isinstance(contradicting, list) else [],
        )
    except ReviewError as e:
        return _review_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": alternative.id, "status": alternative.status}


@router.get("/claims/{claim_id}/alternatives", response_model=None)
def list_alternatives(
    claim_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        current_version(session, _ctx(principal, workspace_id, case_id), claim_id)
    except DomainError as e:
        return _domain_error(request, e)
    rows = (
        session.query(AlternativeExplanation)
        .filter_by(
            claim_id=claim_id,
            workspace_id=workspace_id,
            case_id=case_id,
        )
        .all()
    )
    return {
        "items": [
            {
                "id": a.id,
                "text": a.text,
                "category": a.category,
                "status": a.status,
                "decided_by": a.decided_by,
            }
            for a in rows
        ]
    }


@router.post("/alternatives/{alternative_id}/decide", response_model=None)
def post_decide_alternative(
    alternative_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        alternative = decide_alternative(
            session,
            _ctx(principal, workspace_id, case_id),
            alternative_id,
            status=str(body.get("status", "")),
            reason=str(body.get("reason", "")),
        )
    except ReviewError as e:
        return _review_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": alternative.id, "status": alternative.status}


@router.post("/claim-versions/{version_id}/wording-approval", response_model=None)
def post_wording_approval(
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
        record = approve_wording(
            session,
            _ctx(principal, workspace_id, case_id),
            version_id,
            reason=str(body.get("reason", "")),
        )
    except ReviewError as e:
        return _review_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": record.id, "decision": record.decision}


@router.post("/claims/{claim_id}/source-control-review", response_model=None)
def post_sc_review(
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
        record = request_source_control_review(
            session,
            _ctx(principal, workspace_id, case_id),
            claim_id,
            reason=str(body.get("reason", "")),
        )
    except ReviewError as e:
        return _review_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": record.id, "decision": record.decision}


@router.post("/claims/{claim_id}/disputes", status_code=201, response_model=None)
def post_dispute(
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
        dispute = open_dispute(
            session,
            _ctx(principal, workspace_id, case_id),
            claim_id,
            statement=str(body.get("statement", "")),
        )
    except ReviewError as e:
        return _review_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": dispute.id, "status": dispute.status}


@router.get("/claims/{claim_id}/disputes", response_model=None)
def list_disputes(
    claim_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        current_version(session, _ctx(principal, workspace_id, case_id), claim_id)
    except DomainError as e:
        return _domain_error(request, e)
    rows = (
        session.query(Dispute)
        .filter_by(
            claim_id=claim_id,
            workspace_id=workspace_id,
            case_id=case_id,
        )
        .all()
    )
    return {
        "items": [
            {
                "id": d.id,
                "statement": d.statement,
                "status": d.status,
                "raised_by": d.raised_by,
                "resolution": d.resolution,
            }
            for d in rows
        ]
    }


@router.post("/disputes/{dispute_id}/resolve", response_model=None)
def post_resolve_dispute(
    dispute_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        dispute = resolve_dispute(
            session,
            _ctx(principal, workspace_id, case_id),
            dispute_id,
            resolution=str(body.get("resolution", "")),
            withdraw=bool(body.get("withdraw", False)),
        )
    except ReviewError as e:
        return _review_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": dispute.id, "status": dispute.status}


@router.post("/claims/{claim_id}/unresolved", response_model=None)
def post_unresolved(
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
        claim = mark_unresolved(
            session,
            _ctx(principal, workspace_id, case_id),
            claim_id,
            reason=str(body.get("reason", "")),
        )
    except ReviewError as e:
        return _review_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": claim.id, "state": claim.state}


@router.post("/claims/{claim_id}/approve-export", response_model=None)
def post_approve_export(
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
        record = approve_export(
            session,
            _ctx(principal, workspace_id, case_id),
            claim_id,
            reason=str(body.get("reason", "")),
        )
    except ReviewError as e:
        return _review_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": record.id, "decision": record.decision}


@router.post("/claims/{claim_id}/correct", response_model=None)
def post_correct(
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
        version = correct_claim(
            session,
            _ctx(principal, workspace_id, case_id),
            claim_id,
            reason=str(body.get("reason", "")),
            wording=str(body.get("wording", "")),
            assertion=dict(assertion) if isinstance(assertion, dict) else None,
        )
    except ReviewError as e:
        return _review_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": version.id, "version_no": version.version_no}


@router.post("/claims/{claim_id}/retract", response_model=None)
def post_retract(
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
        retraction = retract_claim(
            session,
            _ctx(principal, workspace_id, case_id),
            claim_id,
            reason=str(body.get("reason", "")),
            authority=str(body.get("authority", "")),
        )
    except ReviewError as e:
        return _review_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": retraction.id}


@router.get("/claims/{claim_id}/decisions", response_model=None)
def list_decisions(
    claim_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        current_version(session, _ctx(principal, workspace_id, case_id), claim_id)
    except DomainError as e:
        return _domain_error(request, e)
    rows = (
        session.query(ReviewDecision)
        .filter_by(claim_id=claim_id, workspace_id=workspace_id, case_id=case_id)
        .order_by(ReviewDecision.created_at)
        .all()
    )
    return {
        "items": [
            {
                "id": d.id,
                "review_type": d.review_type,
                "decision": d.decision,
                "reviewer": d.reviewer,
                "reasons": d.reasons,
            }
            for d in rows
        ]
    }


@router.get("/cases/{case_id}/review-queue", response_model=None)
def get_queue(
    case_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        queue = review_queue(session, _ctx(principal, workspace_id, case_id))
    except DomainError as e:
        return _domain_error(request, e)
    return queue


@router.get("/cases/{case_id}/approval-policy", response_model=None)
def get_approval_policy(
    case_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
        policy = get_policy(session, _ctx(principal, workspace_id, case_id))
    except DomainError as e:
        return _domain_error(request, e)
    return {"policy": policy}


@router.put("/cases/{case_id}/approval-policy", response_model=None)
def put_approval_policy(
    case_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        policy_body = body.get("policy", {})
        if not isinstance(policy_body, dict):
            raise ReviewError("invalid_policy", "policy must be an object")
        row = set_policy(
            session,
            _ctx(principal, workspace_id, case_id),
            dict(policy_body),
        )
    except ReviewError as e:
        return _review_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"policy": row.policy}
