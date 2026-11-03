"""Phase 7 HTTP: contracts, assertions, supersession review, controlling
decisions, impact preview, amendment benchmark."""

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
from civictrace.application.control import (
    ControlError,
    assert_clause,
    assert_document,
    clear_decision,
    create_contract,
    impact_preview,
    propose_supersession,
    review_relationship,
    run_amendment_benchmark,
    set_controlling_decision,
)
from civictrace.domain.identity import DomainError
from civictrace.infrastructure.models_control import (
    ClauseAssertion,
    Contract,
    ContractDocumentAssertion,
    ControllingSourceDecision,
    DependencyRecord,
    SupersessionRelationship,
)
from civictrace.infrastructure.oidc import Principal

router = APIRouter(tags=["control"])


def _ctx(principal: Principal, workspace_id: str, case_id: str) -> ActorContext:
    return ActorContext(principal.user_id, workspace_id, case_id)


def _control_error(request: Request, e: ControlError) -> JSONResponse:
    return problem(422, e.code, str(e), _cid(request))


@router.post("/cases/{case_id}/contracts", status_code=201, response_model=None)
def post_contract(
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
        contract = create_contract(
            session,
            _ctx(principal, workspace_id, case_id),
            identifier=str(body.get("identifier", "")),
            title=str(body.get("title", "")),
        )
    except ControlError as e:
        return _control_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": contract.id, "identifier": contract.identifier}


@router.get("/cases/{case_id}/contracts", response_model=None)
def list_contracts(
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
    rows = session.query(Contract).filter_by(case_id=case_id).all()
    return {
        "items": [
            {"id": c.id, "identifier": c.identifier, "title": c.title, "status": c.status}
            for c in rows
        ]
    }


def _load_contract(
    session: Session,
    request: Request,
    principal: Principal,
    workspace_id: str,
    contract_id: str,
) -> tuple[Contract | None, JSONResponse | None]:
    contract = (
        session.query(Contract).filter_by(id=contract_id, workspace_id=workspace_id).one_or_none()
    )
    if contract is None:
        return None, problem(404, "not_found", "Not found.", _cid(request))
    set_rls_context(session, workspace_id, principal.user_id, contract.case_id)
    try:
        get_case_for_read(
            session, _ctx(principal, workspace_id, contract.case_id), contract.case_id
        )
    except DomainError as e:
        return None, _domain_error(request, e)
    return contract, None


@router.post("/contracts/{contract_id}/documents", status_code=201, response_model=None)
def post_assert_document(
    contract_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        row = assert_document(
            session,
            _ctx(principal, workspace_id, case_id),
            contract_id,
            source_version_id=str(body.get("source_version_id", "")),
            role=str(body.get("role", "original")),
            asserted_effective_date=str(body.get("asserted_effective_date", "")),
            asserted_identifier=str(body.get("asserted_identifier", "")),
        )
    except ControlError as e:
        return _control_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": row.id, "role": row.role}


@router.post("/contracts/{contract_id}/clauses", status_code=201, response_model=None)
def post_assert_clause(
    contract_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        row = assert_clause(
            session,
            _ctx(principal, workspace_id, case_id),
            contract_id,
            source_version_id=str(body.get("source_version_id", "")),
            clause_ref=str(body.get("clause_ref", "")),
            line_item_ref=str(body.get("line_item_ref", "")),
            asserted_value=str(body.get("asserted_value", "")),
            milestone=str(body.get("milestone", "")),
            period_start=str(body.get("period_start", "")),
            period_end=str(body.get("period_end", "")),
        )
    except ControlError as e:
        return _control_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": row.id}


@router.get("/contracts/{contract_id}/timeline", response_model=None)
def get_timeline(
    contract_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    contract, err = _load_contract(session, request, principal, workspace_id, contract_id)
    if err is not None or contract is None:
        return err  # type: ignore[return-value]
    documents = (
        session.query(ContractDocumentAssertion)
        .filter_by(contract_id=contract.id)
        .order_by(ContractDocumentAssertion.created_at)
        .all()
    )
    clauses = session.query(ClauseAssertion).filter_by(contract_id=contract.id).all()
    version_ids = [d.source_version_id for d in documents]
    relationships = (
        session.query(SupersessionRelationship).filter_by(case_id=contract.case_id).all()
    )
    related = [
        r
        for r in relationships
        if r.earlier_version_id in version_ids or r.later_version_id in version_ids
    ]
    decisions = session.query(ControllingSourceDecision).filter_by(case_id=contract.case_id).all()
    return {
        "contract": {"id": contract.id, "identifier": contract.identifier},
        "documents": [
            {
                "id": d.id,
                "source_version_id": d.source_version_id,
                "role": d.role,
                "asserted_effective_date": d.asserted_effective_date,
            }
            for d in documents
        ],
        "clauses": [
            {
                "id": c.id,
                "clause_ref": c.clause_ref,
                "line_item_ref": c.line_item_ref,
                "asserted_value": c.asserted_value,
                "milestone": c.milestone,
            }
            for c in clauses
        ],
        "relationships": [
            {
                "id": r.id,
                "earlier": r.earlier_version_id,
                "later": r.later_version_id,
                "status": r.status,
                "confidence": r.confidence,
                "applicability": r.applicability,
            }
            for r in related
        ],
        "decisions": [
            {
                "id": d.id,
                "status": d.status,
                "selected": d.selected_version_id,
                "scope": d.scope_label,
            }
            for d in decisions
        ],
    }


@router.post("/supersession/propose", status_code=201, response_model=None)
def post_propose(
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        applicability = body.get("applicability", {})
        basis_earlier = body.get("basis_earlier", {})
        basis_later = body.get("basis_later", {})
        relationship = propose_supersession(
            session,
            _ctx(principal, workspace_id, case_id),
            earlier_version_id=str(body.get("earlier_version_id", "")),
            later_version_id=str(body.get("later_version_id", "")),
            applicability=dict(applicability) if isinstance(applicability, dict) else {},
            basis_earlier=dict(basis_earlier) if isinstance(basis_earlier, dict) else None,
            basis_later=dict(basis_later) if isinstance(basis_later, dict) else None,
        )
    except ControlError as e:
        return _control_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {
        "id": relationship.id,
        "status": relationship.status,
        "confidence": relationship.confidence,
        "rule_version": relationship.rule_version,
    }


@router.get("/cases/{case_id}/supersession", response_model=None)
def list_relationships(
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
    rows = session.query(SupersessionRelationship).filter_by(case_id=case_id).all()
    return {
        "items": [
            {
                "id": r.id,
                "earlier": r.earlier_version_id,
                "later": r.later_version_id,
                "status": r.status,
                "confidence": r.confidence,
                "reviewer": r.reviewer,
            }
            for r in rows
        ]
    }


@router.post("/supersession/{relationship_id}/review", response_model=None)
def post_review(
    relationship_id: str,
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
        relationship = review_relationship(
            session,
            _ctx(principal, workspace_id, case_id),
            relationship_id,
            action=str(body.get("action", "")),
            reason=str(body.get("reason", "")),
        )
    except ControlError as e:
        return _control_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": relationship.id, "status": relationship.status}


@router.post("/controlling-decisions", status_code=201, response_model=None)
def post_decision(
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
        dimensions = body.get("dimensions", {})
        candidates = body.get("candidate_version_ids", [])
        target = body.get("selected_target", {})
        if (
            not isinstance(dimensions, dict)
            or not isinstance(candidates, list)
            or not isinstance(target, dict)
        ):
            raise ControlError(
                "invalid_decision", "Dimensions/target must be objects; candidates a list"
            )
        decision = set_controlling_decision(
            session,
            _ctx(principal, workspace_id, case_id),
            claim_id=str(body.get("claim_id", "")),
            claim_version_id=(
                str(body["claim_version_id"]) if "claim_version_id" in body else None
            ),
            input_role=str(body.get("input_role", "")),
            scope_label=str(body.get("scope_label", "")),
            dimensions=dimensions,
            candidate_version_ids=candidates,
            selected_version_id=str(body.get("selected_version_id", "")),
            selected_target=target,
            reason=str(body.get("reason", "")),
        )
    except ControlError as e:
        return _control_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": decision.id, "status": decision.status, "selected": decision.selected_version_id}


@router.get("/cases/{case_id}/controlling-decisions", response_model=None)
def list_decisions(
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
        session.query(ControllingSourceDecision)
        .filter_by(case_id=case_id)
        .order_by(ControllingSourceDecision.created_at)
        .all()
    )
    return {
        "items": [
            {
                "id": d.id,
                "claim_id": d.claim_id,
                "input_role": d.input_role,
                "scope": d.scope_label,
                "candidates": d.candidate_version_ids,
                "selected": d.selected_version_id,
                "status": d.status,
                "reviewer": d.reviewer,
                "reason": d.reason,
            }
            for d in rows
        ]
    }


@router.post("/controlling-decisions/{decision_id}/clear", response_model=None)
def post_clear(
    decision_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
        decision = clear_decision(session, _ctx(principal, workspace_id, case_id), decision_id)
    except ControlError as e:
        return _control_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": decision.id, "status": decision.status}


@router.get("/sources/versions/{version_id}/impact", response_model=None)
def get_impact(
    version_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        preview = impact_preview(session, _ctx(principal, workspace_id, case_id), version_id)
    except ControlError as e:
        return _control_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return preview


@router.get("/cases/{case_id}/dependencies", response_model=None)
def list_dependencies(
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
    rows = session.query(DependencyRecord).filter_by(case_id=case_id).all()
    return {
        "items": [
            {
                "id": d.id,
                "source_version_id": d.source_version_id,
                "dependent_type": d.dependent_type,
                "dependent_id": d.dependent_id,
                "status": d.status,
                "reason": d.reason,
            }
            for d in rows
        ]
    }


@router.post("/cases/{case_id}/amendment-benchmark", response_model=None)
def post_benchmark(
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
    return run_amendment_benchmark()
