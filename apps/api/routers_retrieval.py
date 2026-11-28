"""Phase 5 HTTP: retrieval runs, candidates, replay, promotion, saved
filters, gold queries, baseline evaluation."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from apps.api.deps import get_principal, get_session, set_rls_context
from apps.api.errors import problem
from apps.api.routers_cases import APIResult, _cid, _domain_error
from apps.api.routers_claims import _claims_error
from civictrace.application.authz import ActorContext
from civictrace.application.cases import get_case_for_read
from civictrace.application.claims import ClaimsError
from civictrace.application.retrieval import (
    RetrievalError,
    eval_baseline,
    promote_candidate,
    replay_run,
    run_retrieval,
    save_filter,
    seed_gold_queries,
)
from civictrace.domain.identity import DomainError
from civictrace.domain.retrieval import rerank_order
from civictrace.infrastructure.models_retrieval import (
    GoldQuery,
    RetrievalCandidate,
    RetrievalRun,
    SavedFilter,
)
from civictrace.infrastructure.models_semantic import RerankRecord
from civictrace.infrastructure.oidc import Principal

router = APIRouter(tags=["retrieval"])


def _ctx(principal: Principal, workspace_id: str, case_id: str) -> ActorContext:
    return ActorContext(principal.user_id, workspace_id, case_id)


def _retrieval_error(request: Request, e: RetrievalError) -> JSONResponse:
    return problem(422, e.code, str(e), _cid(request))


def _run_dto(session: Session, run: RetrievalRun) -> dict[str, Any]:
    candidates = (
        session.query(RetrievalCandidate)
        .filter_by(run_id=run.id)
        .order_by(RetrievalCandidate.fused_rank)
        .all()
    )
    fused = [c for c in candidates if c.fused_rank > 0]
    alternatives = [
        {
            "target_type": c.target_type,
            "target_id": c.target_id,
            "fused_rank": c.fused_rank,
            "fused_score": c.fused_score,
        }
        for c in fused
        if not c.selected
    ]
    rerank_row = (
        session.query(RerankRecord)
        .filter_by(run_id=run.id)
        .order_by(RerankRecord.created_at.desc())
        .first()
    )
    rerank: dict[str, Any] = {"status": "not_requested"}
    if rerank_row is not None:
        scores = rerank_row.scores if isinstance(rerank_row.scores, dict) else {}
        ordered = rerank_order(
            [c.id for c in fused], {cid: float(str(score)) for cid, score in scores.items()}
        )
        rerank = {
            "status": rerank_row.status,
            "model_revision": rerank_row.model_revision,
            "order": ordered,
            "scores": scores,
            "truncation": rerank_row.truncation,
        }
    return {
        "id": run.id,
        "query_hash": run.query_hash,
        "routes": run.routes,
        "router_version": run.router_version,
        "index_version": run.index_version,
        "auth_scope_hash": run.auth_scope_hash,
        "corpus_snapshot": run.corpus_snapshot,
        "timings_ms": run.timings_ms,
        "errors": run.errors,
        "rerank": rerank,
        "candidates": [
            {
                "id": c.id,
                "route": c.route,
                "source_id": c.source_id,
                "source_version_id": c.source_version_id,
                "target_type": c.target_type,
                "target_id": c.target_id,
                "processing_run_id": c.processing_run_id,
                "route_rank": c.route_rank,
                "route_score": c.route_score,
                "fused_rank": c.fused_rank,
                "fused_score": c.fused_score,
                "reason": c.reason,
                "matched_text": c.matched_text,
                "superseded_warning": c.superseded_warning,
                "selected": c.selected,
            }
            for c in fused
        ],
        "alternatives": alternatives,
    }


@router.post("/cases/{case_id}/retrieval-runs", status_code=201, response_model=None)
def post_retrieval_run(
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
        filters = body.get("filters", {})
        requested = body.get("routes_requested")
        forbidden = body.get("routes_forbidden")
        run = run_retrieval(
            session,
            _ctx(principal, workspace_id, case_id),
            query_text=str(body.get("query_text", "")),
            filters=dict(filters) if isinstance(filters, dict) else {},
            routes_requested=list(requested) if isinstance(requested, list) else None,
            routes_forbidden=list(forbidden) if isinstance(forbidden, list) else None,
            rerank=bool(body.get("rerank", False)),
        )
    except RetrievalError as e:
        return _retrieval_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return _run_dto(session, run)


@router.get("/retrieval-runs/{run_id}", response_model=None)
def get_retrieval_run(
    run_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    run = session.query(RetrievalRun).filter_by(id=run_id, workspace_id=workspace_id).one_or_none()
    if run is None:
        return problem(404, "not_found", "Not found.", _cid(request))
    set_rls_context(session, workspace_id, principal.user_id, run.case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, run.case_id), run.case_id)
    except DomainError as e:
        return _domain_error(request, e)
    return _run_dto(session, run)


@router.post("/retrieval-runs/{run_id}/replay", response_model=None)
def post_replay(
    run_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        result = replay_run(session, _ctx(principal, workspace_id, case_id), run_id)
    except RetrievalError as e:
        return _retrieval_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return result


@router.post("/retrieval-candidates/{candidate_id}/promote", response_model=None)
def post_promote(
    candidate_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        link = promote_candidate(
            session,
            _ctx(principal, workspace_id, case_id),
            candidate_id,
            claim_version_id=str(body.get("claim_version_id", "")),
            role=str(body.get("role", "supports")),
        )
    except ClaimsError as e:
        return _claims_error(request, e)
    except RetrievalError as e:
        return _retrieval_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": link.id, "status": link.status}


@router.post("/cases/{case_id}/saved-filters", status_code=201, response_model=None)
def post_saved_filter(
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
        filters = body.get("filters", {})
        row = save_filter(
            session,
            _ctx(principal, workspace_id, case_id),
            name=str(body.get("name", "")),
            filters=dict(filters) if isinstance(filters, dict) else {},
        )
    except RetrievalError as e:
        return _retrieval_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": row.id, "name": row.name}


@router.get("/cases/{case_id}/saved-filters", response_model=None)
def list_saved_filters(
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
    rows = session.query(SavedFilter).filter_by(case_id=case_id).all()
    return {"items": [{"id": r.id, "name": r.name, "filters": r.filters} for r in rows]}


@router.post("/gold-queries/seed", response_model=None)
def post_seed_gold(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    try:
        rows = seed_gold_queries(session, ActorContext(principal.user_id, workspace_id, None))
    except DomainError as e:
        return _domain_error(request, e)
    return {
        "items": [
            {"id": r.id, "query_text": r.query_text, "required_route": r.required_route}
            for r in rows
        ]
    }


@router.get("/gold-queries", response_model=None)
def list_gold(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    rows = session.query(GoldQuery).filter_by(workspace_id=workspace_id).all()
    _ = request
    return {
        "items": [
            {
                "id": r.id,
                "query_text": r.query_text,
                "required_route": r.required_route,
                "top_k": r.top_k,
            }
            for r in rows
        ]
    }


@router.post("/cases/{case_id}/retrieval-eval", response_model=None)
def post_eval(
    case_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
        report = eval_baseline(session, _ctx(principal, workspace_id, case_id))
    except RetrievalError as e:
        return _retrieval_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return report
