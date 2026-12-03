"""Phase 9 HTTP: AI proposal operations, review-gated acceptance,
visual index/benchmark/gate, AI evaluation."""

from __future__ import annotations

import asyncio
from threading import Event
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from apps.api.deps import get_principal, get_session, set_rls_context
from apps.api.errors import problem
from apps.api.routers_cases import APIResult, _cid, _domain_error
from civictrace.application.ai import (
    AIError,
    accept,
    ai_eval,
    build_visual_index,
    dismiss,
    local_summary_evidence_current,
    propose,
    run_visual_benchmark,
    set_visual_gate,
)
from civictrace.application.authz import ActorContext
from civictrace.application.cases import get_case_for_read
from civictrace.application.claims import ClaimsError
from civictrace.application.control import ControlError
from civictrace.domain.ai_ops import LOCAL_SUMMARY_MODEL, OPERATIONS, SUMMARY_OPERATION
from civictrace.domain.identity import DomainError
from civictrace.infrastructure import ai_local
from civictrace.infrastructure.models_ai import AIProposal, VisualGate
from civictrace.infrastructure.oidc import Principal

router = APIRouter(tags=["ai"])


def _ctx(principal: Principal, workspace_id: str, case_id: str) -> ActorContext:
    return ActorContext(principal.user_id, workspace_id, case_id)


def _ai_error(request: Request, e: AIError) -> JSONResponse:
    return problem(422, e.code, str(e), _cid(request))


def _dto(session: Session, ctx: ActorContext, proposal: AIProposal) -> dict[str, Any]:
    local = proposal.model == LOCAL_SUMMARY_MODEL and proposal.operation == SUMMARY_OPERATION
    handles = proposal.input_handles or {}
    authorization = handles.get("_authorization")
    binding = authorization if isinstance(authorization, dict) else {}
    stale = (
        local
        and proposal.status != "failed"
        and not local_summary_evidence_current(session, ctx, proposal)
    )
    return {
        "id": proposal.id,
        "operation": proposal.operation,
        "model": proposal.model,
        "model_revision": proposal.model_revision,
        "runtime": proposal.runtime,
        "schema_version": proposal.schema_version,
        "prompt_version": proposal.prompt_version,
        "candidate_ids": proposal.candidate_ids,
        "routes": proposal.routes,
        "output": {} if stale else proposal.output,
        "uncertainty": proposal.uncertainty,
        "abstention_reason": "" if stale else proposal.abstention_reason,
        "tokens": proposal.tokens,
        "cost_estimate": proposal.cost_estimate,
        "latency_ms": proposal.latency_ms,
        "status": "expired" if stale else proposal.status,
        "failure_reasons": ["evidence_changed"] if stale else proposal.failure_reasons,
        "reviewer": proposal.reviewer,
        "contract": OPERATIONS.get(proposal.operation, {}),
        **(
            {
                "generation_settings": binding.get("generation_settings", {}),
                "citations": {
                    handle: target
                    for handle, target in handles.items()
                    if handle != "_authorization"
                }
                if not stale and proposal.status in ("proposed", "accepted", "rejected")
                else {},
            }
            if local
            else {}
        ),
    }


@router.get("/ai/operations", response_model=None)
def list_operations(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    _ = request
    return {
        "items": [
            {
                "operation": name,
                **{k: v for k, v in spec.items() if k != "models"},
                "model_allowlist": spec["models"],
                **({"local_model": ai_local.readiness()} if name == SUMMARY_OPERATION else {}),
            }
            for name, spec in OPERATIONS.items()
        ]
    }


@router.post("/cases/{case_id}/ai/propose", response_model=None)
async def post_propose(
    case_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    ctx = _ctx(principal, workspace_id, case_id)
    if body.get("model") != LOCAL_SUMMARY_MODEL or body.get("operation") != SUMMARY_OPERATION:
        return await run_in_threadpool(_request_proposal, request, session, ctx, body)

    cancelled = Event()

    async def watch_disconnect() -> None:
        while True:
            if (await request.receive())["type"] == "http.disconnect":
                cancelled.set()
                return

    watcher = asyncio.create_task(watch_disconnect())
    try:
        return await run_in_threadpool(_request_proposal, request, session, ctx, body, cancelled)
    finally:
        cancelled.set()
        watcher.cancel()


def _request_proposal(
    request: Request,
    session: Session,
    ctx: ActorContext,
    body: dict[str, Any],
    cancelled: Event | None = None,
) -> APIResult:
    set_rls_context(session, ctx.workspace_id, ctx.user_id, ctx.case_id or "")
    try:
        get_case_for_read(session, ctx, ctx.case_id or "")
        payload = body.get("payload", {})
        model = body.get("model")
        proposal = propose(
            session,
            ctx,
            str(body.get("operation", "")),
            dict(payload) if isinstance(payload, dict) else {},
            model=str(model) if model else None,
            cancelled=cancelled,
        )
    except AIError as e:
        return _ai_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return _dto(session, ctx, proposal)


@router.get("/cases/{case_id}/ai/proposals", response_model=None)
def list_proposals(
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
        session.query(AIProposal)
        .filter_by(workspace_id=workspace_id, case_id=case_id)
        .order_by(AIProposal.created_at)
        .all()
    )
    ctx = _ctx(principal, workspace_id, case_id)
    return {"items": [_dto(session, ctx, p) for p in rows]}


@router.post("/ai/proposals/{proposal_id}/accept", response_model=None)
def post_accept(
    proposal_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        extra = body.get("extra", {})
        result = accept(
            session,
            _ctx(principal, workspace_id, case_id),
            proposal_id,
            reason=str(body.get("reason", "")),
            extra=dict(extra) if isinstance(extra, dict) else {},
        )
    except AIError as e:
        return _ai_error(request, e)
    except (ClaimsError, ControlError) as e:
        return problem(422, e.code, str(e), _cid(request))
    except DomainError as e:
        return _domain_error(request, e)
    return result


@router.post("/ai/proposals/{proposal_id}/dismiss", response_model=None)
def post_dismiss(
    proposal_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        proposal = dismiss(
            session,
            _ctx(principal, workspace_id, case_id),
            proposal_id,
            reason=str(body.get("reason", "")),
        )
    except AIError as e:
        return _ai_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": proposal.id, "status": proposal.status}


@router.post("/cases/{case_id}/visual/index", response_model=None)
def post_visual_index(
    case_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
        result = build_visual_index(session, _ctx(principal, workspace_id, case_id))
    except AIError as e:
        return _ai_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return result


@router.post("/cases/{case_id}/visual/benchmark", response_model=None)
def post_visual_benchmark(
    case_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
        result = run_visual_benchmark(session, _ctx(principal, workspace_id, case_id))
    except AIError as e:
        return _ai_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return result


@router.post("/visual-gate", response_model=None)
def post_visual_gate(
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    try:
        gate = set_visual_gate(
            session,
            ActorContext(principal.user_id, workspace_id, None),
            passed=bool(body.get("passed", False)),
        )
    except AIError as e:
        return _ai_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"passed": gate.passed, "report": gate.report}


@router.get("/visual-gate", response_model=None)
def get_visual_gate(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    _ = request
    gate = (
        session.query(VisualGate)
        .filter_by(workspace_id=workspace_id)
        .order_by(VisualGate.created_at.desc())
        .first()
    )
    if gate is None:
        return {"passed": False, "report": {}}
    return {"passed": gate.passed, "report": gate.report}


@router.post("/cases/{case_id}/ai/eval", response_model=None)
def post_ai_eval(
    case_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
        result = ai_eval(session, _ctx(principal, workspace_id, case_id))
    except AIError as e:
        return _ai_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return result
