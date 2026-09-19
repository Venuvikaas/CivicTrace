"""Phase 6 HTTP: model registry, embedding builds, semantic evaluation."""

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
from civictrace.application.semantic import (
    SemanticError,
    build_embeddings,
    eval_semantic,
    register_embedding_model,
    retry_build,
    seed_models,
    set_model_status,
)
from civictrace.domain.identity import DomainError
from civictrace.infrastructure.models_semantic import (
    EmbeddingBuild,
    EmbeddingIndex,
    EmbeddingModel,
    ModelEvent,
    RerankerModel,
    SemanticEval,
)
from civictrace.infrastructure.oidc import Principal

router = APIRouter(tags=["semantic"])


def _ctx(principal: Principal, workspace_id: str, case_id: str | None) -> ActorContext:
    return ActorContext(principal.user_id, workspace_id, case_id)


def _semantic_error(request: Request, e: SemanticError) -> JSONResponse:
    status = {"egress_denied": 403}.get(e.code, 422)
    return problem(status, e.code, str(e), _cid(request))


@router.post("/models/seed", response_model=None)
def post_seed_models(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    try:
        result = seed_models(session, _ctx(principal, workspace_id, None))
    except DomainError as e:
        return _domain_error(request, e)
    return result


@router.get("/models", response_model=None)
def list_models(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    _ = request
    embeddings = session.query(EmbeddingModel).filter_by(workspace_id=workspace_id).all()
    rerankers = session.query(RerankerModel).filter_by(workspace_id=workspace_id).all()
    return {
        "embedding_models": [
            {
                "id": m.id,
                "name": m.name,
                "revision": m.revision,
                "dimensions": m.dimensions,
                "instruction": m.instruction,
                "provider": m.provider,
                "egress_class": m.egress_class,
                "status": m.status,
                "max_query_tokens": m.max_query_tokens,
                "max_targets_per_build": m.max_targets_per_build,
            }
            for m in embeddings
        ],
        "reranker_models": [
            {
                "id": m.id,
                "name": m.name,
                "revision": m.revision,
                "provider": m.provider,
                "egress_class": m.egress_class,
                "status": m.status,
                "max_query_tokens": m.max_query_tokens,
                "max_candidates_per_call": m.max_candidates_per_call,
            }
            for m in rerankers
        ],
    }


@router.post("/models/embedding", status_code=201, response_model=None)
def post_register_embedding(
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    try:
        model = register_embedding_model(
            session,
            _ctx(principal, workspace_id, None),
            name=str(body.get("name", "")),
            revision=str(body.get("revision", "")),
            dimensions=int(body.get("dimensions", 0)),
            provider=str(body.get("provider", "fake")),
            egress_class=str(body.get("egress_class", "local")),
        )
    except SemanticError as e:
        return _semantic_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": model.id, "status": model.status}


@router.post("/models/{kind}/{model_id}/status", response_model=None)
def post_model_status(
    kind: str,
    model_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    try:
        set_model_status(
            session,
            _ctx(principal, workspace_id, None),
            kind,
            model_id,
            str(body.get("status", "")),
        )
    except SemanticError as e:
        return _semantic_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": model_id, "status": str(body.get("status", ""))}


@router.get("/models/events", response_model=None)
def list_model_events(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    _ = request
    rows = (
        session.query(ModelEvent)
        .filter_by(workspace_id=workspace_id)
        .order_by(ModelEvent.created_at)
        .all()
    )
    return {
        "items": [
            {
                "model_kind": e.model_kind,
                "model_id": e.model_id,
                "action": e.action,
                "actor": e.actor,
            }
            for e in rows
        ]
    }


@router.post("/cases/{case_id}/embeddings/build", response_model=None)
def post_build(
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
        model_id = body.get("model_id")
        build = build_embeddings(
            session,
            _ctx(principal, workspace_id, case_id),
            str(model_id) if model_id else None,
        )
    except SemanticError as e:
        return _semantic_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {
        "id": build.id,
        "status": build.status,
        "embedded": build.targets_embedded,
        "quarantined": build.targets_quarantined,
        "error_code": build.error_code,
    }


@router.get("/cases/{case_id}/embeddings/builds", response_model=None)
def list_builds(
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
        session.query(EmbeddingBuild)
        .filter_by(case_id=case_id)
        .order_by(EmbeddingBuild.created_at)
        .all()
    )
    indexes = session.query(EmbeddingIndex).filter_by(case_id=case_id).all()
    return {
        "items": [
            {
                "id": b.id,
                "model_id": b.model_id,
                "status": b.status,
                "embedded": b.targets_embedded,
                "quarantined": b.targets_quarantined,
                "error_code": b.error_code,
            }
            for b in rows
        ],
        "indexes": [
            {"id": i.id, "model_id": i.model_id, "strategy": i.strategy, "status": i.status}
            for i in indexes
        ],
    }


@router.post("/embeddings/builds/{build_id}/retry", response_model=None)
def post_retry_build(
    build_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        build = retry_build(session, _ctx(principal, workspace_id, case_id), build_id)
    except SemanticError as e:
        return _semantic_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": build.id, "status": build.status}


@router.post("/cases/{case_id}/semantic-eval", response_model=None)
def post_semantic_eval(
    case_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
        result = eval_semantic(session, _ctx(principal, workspace_id, case_id))
    except SemanticError as e:
        return _semantic_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return result


@router.get("/cases/{case_id}/semantic-evals", response_model=None)
def list_semantic_evals(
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
        session.query(SemanticEval)
        .filter_by(case_id=case_id)
        .order_by(SemanticEval.created_at)
        .all()
    )
    return {"items": [{"id": r.id, "report": r.report, "gates": r.gates} for r in rows]}
