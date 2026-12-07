"""Phase 8 HTTP: recipe catalog, computation validate/run/get/replay,
input verification (new run versions)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from apps.api.deps import get_principal, get_session, set_rls_context
from apps.api.errors import problem
from apps.api.routers_cases import APIResult, _cid, _domain_error
from civictrace.application.authz import ActorContext
from civictrace.application.cases import get_case_for_read
from civictrace.application.discrepancies import (
    comparison_sources,
    correct_discrepancy_value,
    find_discrepancies,
    save_discrepancy,
)
from civictrace.application.integrity import computation_problems
from civictrace.application.reconcile import (
    ComputationError,
    replay_computation,
    run_computation,
    seed_recipes,
    validate_computation,
    verify_computation_input,
)
from civictrace.domain.identity import DomainError
from civictrace.domain.reconcile import ReconcileError
from civictrace.infrastructure.models_reconcile import Computation, Recipe, UnitConversion
from civictrace.infrastructure.oidc import Principal

router = APIRouter(tags=["reconciliation"])


def _ctx(principal: Principal, workspace_id: str, case_id: str) -> ActorContext:
    return ActorContext(principal.user_id, workspace_id, case_id)


def _computation_error(request: Request, e: ComputationError | ReconcileError) -> JSONResponse:
    return problem(422, e.code, str(e), _cid(request))


def _dto(computation: Computation, session: Session, ctx: ActorContext) -> dict[str, Any]:
    problems = (
        computation_problems(session, ctx, computation) if computation.state == "complete" else []
    )
    return {
        "id": computation.id,
        "claim_id": computation.claim_id,
        "claim_version_id": computation.claim_version_id,
        "recipe_id": computation.recipe_id,
        "state": "provisional" if problems else computation.state,
        "recorded_state": computation.state,
        "integrity_problems": problems,
        "inputs": computation.inputs,
        "assumptions": computation.assumptions,
        "tolerance": computation.tolerance,
        "outputs": computation.outputs,
        "warnings": computation.warnings,
        "provisional_reasons": list(computation.provisional_reasons or []) + problems,
        "result_digest": computation.result_digest,
        "code_version": computation.code_version,
        "supersedes_id": computation.supersedes_id,
    }


@router.post("/recipes/seed", response_model=None)
def post_seed_recipes(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    try:
        rows = seed_recipes(session, ActorContext(principal.user_id, workspace_id, None))
    except DomainError as e:
        return _domain_error(request, e)
    return {"items": [{"recipe_key": r.recipe_key, "version": r.version} for r in rows]}


@router.get("/recipes", response_model=None)
def list_recipes(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    _ = request
    rows = session.query(Recipe).filter_by(workspace_id=workspace_id).all()
    conversions = (
        session.query(UnitConversion).filter_by(workspace_id=workspace_id, status="active").all()
    )
    return {
        "items": [
            {
                "id": r.id,
                "recipe_key": r.recipe_key,
                "version": r.version,
                "schema": r.schema,
                "code_version": r.code_version,
            }
            for r in rows
        ],
        "unit_conversions": [
            {"from": c.from_unit, "to": c.to_unit, "factor": c.factor, "authority": c.authority}
            for c in conversions
        ],
    }


def _payload(body: dict[str, Any]) -> dict[str, Any]:
    inputs = body.get("inputs", {})
    tolerance = body.get("tolerance", {})
    params = body.get("params", {})
    assumptions = body.get("assumptions", [])
    return {
        "inputs": dict(inputs) if isinstance(inputs, dict) else {},
        "tolerance": dict(tolerance) if isinstance(tolerance, dict) else {},
        "params": dict(params) if isinstance(params, dict) else {},
        "assumptions": list(assumptions) if isinstance(assumptions, list) else [],
    }


@router.post("/cases/{case_id}/computations/validate", response_model=None)
def post_validate(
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
        payload = _payload(body)
        result = validate_computation(
            session,
            _ctx(principal, workspace_id, case_id),
            recipe_key=str(body.get("recipe_key", "")),
            claim_id=str(body.get("claim_id", "")),
            claim_version_id=str(body.get("claim_version_id", "")),
            **payload,
        )
    except (ComputationError, ReconcileError) as e:
        return _computation_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return result


@router.post("/cases/{case_id}/computations", status_code=201, response_model=None)
def post_run(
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
        payload = _payload(body)
        computation = run_computation(
            session,
            _ctx(principal, workspace_id, case_id),
            recipe_key=str(body.get("recipe_key", "")),
            claim_id=str(body.get("claim_id", "")),
            claim_version_id=str(body.get("claim_version_id", "")),
            **payload,
        )
    except (ComputationError, ReconcileError) as e:
        return _computation_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return _dto(computation, session, _ctx(principal, workspace_id, case_id))


@router.get("/cases/{case_id}/computations", response_model=None)
def list_computations(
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
        session.query(Computation).filter_by(case_id=case_id).order_by(Computation.created_at).all()
    )
    return {"items": [_dto(c, session, _ctx(principal, workspace_id, case_id)) for c in rows]}


@router.get("/computations/{computation_id}", response_model=None)
def get_computation(
    computation_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    computation = (
        session.query(Computation)
        .filter_by(id=computation_id, workspace_id=workspace_id)
        .one_or_none()
    )
    if computation is None:
        return problem(404, "not_found", "Not found.", _cid(request))
    set_rls_context(session, workspace_id, principal.user_id, computation.case_id)
    try:
        get_case_for_read(
            session, _ctx(principal, workspace_id, computation.case_id), computation.case_id
        )
    except DomainError as e:
        return _domain_error(request, e)
    return _dto(computation, session, _ctx(principal, workspace_id, computation.case_id))


@router.post("/computations/{computation_id}/replay", response_model=None)
def post_replay(
    computation_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        result = replay_computation(session, _ctx(principal, workspace_id, case_id), computation_id)
    except (ComputationError, ReconcileError) as e:
        return _computation_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return result


@router.post("/computations/{computation_id}/inputs/verify", response_model=None)
def post_verify_input(
    computation_id: str,
    body: dict[str, Any],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        computation = verify_computation_input(
            session,
            _ctx(principal, workspace_id, case_id),
            computation_id,
            role=str(body.get("role", "")),
            verification=str(body.get("verification", "")),
            reviewer=str(body.get("reviewer", "")),
            corrected_raw=str(body.get("corrected_raw", "")),
            correction_annotation_id=str(body.get("correction_annotation_id", "")),
            verification_id=str(body.get("verification_id", "")),
            reason=str(body.get("reason", "")),
            visually_verified=body.get("visually_verified") is True,
        )
    except (ComputationError, ReconcileError) as e:
        return _computation_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return _dto(computation, session, _ctx(principal, workspace_id, case_id))


class QuantityComparison(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    permitted_version_id: str = Field(min_length=1, max_length=36)
    invoiced_version_id: str = Field(min_length=1, max_length=36)


class QuantityCandidateCommand(QuantityComparison):
    candidate_id: str = Field(pattern=r"^[a-f0-9]{64}$")


class QuantityCandidateCorrection(QuantityCandidateCommand):
    role: Literal["permitted", "invoiced"]
    value: str = Field(min_length=1, max_length=48)
    reason: str = Field(min_length=1, max_length=2000)


@router.get("/cases/{case_id}/quantity-comparisons/sources")
def get_quantity_comparison_sources(
    case_id: str,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> dict[str, Any]:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    return comparison_sources(session, _ctx(principal, workspace_id, case_id))


@router.post("/cases/{case_id}/quantity-comparisons/preview")
def post_quantity_comparison(
    case_id: str,
    body: QuantityComparison,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> dict[str, Any]:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    return find_discrepancies(
        session,
        _ctx(principal, workspace_id, case_id),
        body.permitted_version_id,
        body.invoiced_version_id,
    )


@router.post("/cases/{case_id}/quantity-comparisons/draft", response_model=None)
def post_quantity_draft(
    case_id: str,
    body: QuantityCandidateCommand,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        claim = save_discrepancy(
            session,
            _ctx(principal, workspace_id, case_id),
            body.permitted_version_id,
            body.invoiced_version_id,
            body.candidate_id,
        )
    except DomainError as exc:
        return _domain_error(request, exc)
    return {"claim_id": claim.id}


@router.post("/cases/{case_id}/quantity-comparisons/correction", response_model=None)
def post_quantity_correction(
    case_id: str,
    body: QuantityCandidateCorrection,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        correction_id = correct_discrepancy_value(
            session,
            _ctx(principal, workspace_id, case_id),
            body.permitted_version_id,
            body.invoiced_version_id,
            body.candidate_id,
            body.role,
            body.value,
            body.reason,
        )
    except DomainError as exc:
        return _domain_error(request, exc)
    return {"correction_id": correction_id}
