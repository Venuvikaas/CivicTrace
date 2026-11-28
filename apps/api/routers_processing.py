"""Phase 3 HTTP: processing runs, pages/regions/tables/images, diagnostics ack,
correction proposal/review. Manual citation works without any AI service."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from apps.api.deps import get_principal, get_session, set_rls_context
from apps.api.errors import problem
from apps.api.routers_cases import APIResult, _cid, _domain_error
from civictrace.application.authz import ActorContext
from civictrace.application.cases import get_case_for_read
from civictrace.application.processing import (
    ProcessingError,
    acknowledge_diagnostic,
    cancel_run,
    propose_correction,
    retry_run,
    review_correction,
    run_job,
)
from civictrace.domain.identity import DomainError
from civictrace.infrastructure.models_corpus import ProcessingJob, SourceVersion
from civictrace.infrastructure.models_processing import (
    CorrectionAnnotation,
    Diagnostic,
    ExtractedTable,
    ImageRegion,
    Page,
    ProcessingRun,
    Region,
    TableCell,
)
from civictrace.infrastructure.oidc import Principal
from civictrace.infrastructure.storage import default_store

router = APIRouter(tags=["processing"])


def _ctx(principal: Principal, workspace_id: str, case_id: str) -> ActorContext:
    return ActorContext(principal.user_id, workspace_id, case_id)


def _processing_error(request: Request, e: ProcessingError) -> JSONResponse:
    if e.code in {"sandbox_unavailable", "sandbox_image_required", "sandbox_host_unsupported"}:
        return problem(503, e.code, "Strict processing isolation is unavailable.", _cid(request))
    if e.code in {"processing_in_progress", "sandbox_stale_result"}:
        return problem(
            409, e.code, "Processing generation changed; reload before retry.", _cid(request)
        )
    return problem(422, e.code, str(e), _cid(request))


def _run_dto(run: ProcessingRun) -> dict[str, object]:
    return {
        "id": run.id,
        "job_id": run.job_id,
        "source_version_id": run.source_version_id,
        "run_key": run.run_key,
        "state": run.state,
        "unavailable_capabilities": run.unavailable_capabilities,
        "result_digest": run.result_digest,
        "error_code": run.error_code,
    }


@router.post("/jobs/{job_id}/run", response_model=None)
def post_run_job(
    job_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
        run = run_job(session, _ctx(principal, workspace_id, case_id), job_id, default_store())
    except ProcessingError as e:
        return _processing_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return _run_dto(run)


@router.get("/jobs/{job_id}/runs", response_model=None)
def list_runs(
    job_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    job = session.query(ProcessingJob).filter_by(id=job_id, workspace_id=workspace_id).one_or_none()
    if job is None:
        return problem(404, "not_found", "Not found.", _cid(request))
    set_rls_context(session, workspace_id, principal.user_id, job.case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, job.case_id), job.case_id)
    except DomainError as e:
        return _domain_error(request, e)
    runs = (
        session.query(ProcessingRun)
        .filter_by(job_id=job.id)
        .order_by(ProcessingRun.created_at)
        .all()
    )
    return {"items": [_run_dto(r) for r in runs]}


@router.post("/processing/runs/{run_id}/retry", response_model=None)
def post_retry_run(
    run_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        run = retry_run(session, _ctx(principal, workspace_id, case_id), run_id)
    except ProcessingError as e:
        return _processing_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return _run_dto(run)


@router.post("/processing/runs/{run_id}/cancel", response_model=None)
def post_cancel_run(
    run_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        run = cancel_run(session, _ctx(principal, workspace_id, case_id), run_id)
    except ProcessingError as e:
        return _processing_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return _run_dto(run)


def _version_scope(
    session: Session, request: Request, principal: Principal, workspace_id: str, version_id: str
) -> tuple[SourceVersion | None, JSONResponse | None]:
    v = (
        session.query(SourceVersion)
        .filter_by(id=version_id, workspace_id=workspace_id)
        .one_or_none()
    )
    if v is None:
        return None, problem(404, "not_found", "Not found.", _cid(request))
    set_rls_context(session, workspace_id, principal.user_id, v.case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, v.case_id), v.case_id)
    except DomainError as e:
        return None, _domain_error(request, e)
    return v, None


@router.get("/sources/versions/{version_id}/pages", response_model=None)
def list_pages(
    version_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    v, err = _version_scope(session, request, principal, workspace_id, version_id)
    if err is not None or v is None:
        return err  # type: ignore[return-value]
    pages = session.query(Page).filter_by(source_version_id=v.id).order_by(Page.page_index).all()
    return {
        "items": [
            {
                "id": p.id,
                "page_index": p.page_index,
                "label": p.label,
                "width_pt": p.width_pt,
                "height_pt": p.height_pt,
                "rotation_deg": p.rotation_deg,
                "readability": p.readability,
                "run_id": p.run_id,
            }
            for p in pages
        ]
    }


@router.get("/pages/{page_id}/regions", response_model=None)
def list_regions(
    page_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    page = session.query(Page).filter_by(id=page_id, workspace_id=workspace_id).one_or_none()
    if page is None:
        return problem(404, "not_found", "Not found.", _cid(request))
    set_rls_context(session, workspace_id, principal.user_id, page.case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, page.case_id), page.case_id)
    except DomainError as e:
        return _domain_error(request, e)
    regions = session.query(Region).filter_by(page_id=page.id).order_by(Region.reading_order).all()
    out: list[dict[str, object]] = []
    for r in regions:
        accepted = (
            session.query(CorrectionAnnotation)
            .filter_by(region_id=r.id, status="accepted")
            .order_by(CorrectionAnnotation.updated_at.desc())
            .first()
        )
        out.append(
            {
                "id": r.id,
                "kind": r.kind,
                "bbox": [r.x0, r.y0, r.x1, r.y1],
                "reading_order": r.reading_order,
                "raw_text": r.raw_text,
                "normalized_text": r.normalized_text,
                "effective_text": accepted.proposed_text if accepted else r.normalized_text,
                "confidence": r.confidence,
                "needs_visual_verification": r.needs_visual_verification,
                "run_id": r.run_id,
            }
        )
    return {"items": out}


@router.get("/regions/{region_id}", response_model=None)
def get_region(
    region_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    r = session.query(Region).filter_by(id=region_id, workspace_id=workspace_id).one_or_none()
    if r is None:
        return problem(404, "not_found", "Not found.", _cid(request))
    set_rls_context(session, workspace_id, principal.user_id, r.case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, r.case_id), r.case_id)
    except DomainError as e:
        return _domain_error(request, e)
    page = session.query(Page).filter_by(id=r.page_id).one_or_none()
    corrections = session.query(CorrectionAnnotation).filter_by(region_id=r.id).all()
    return {
        "id": r.id,
        "page_id": r.page_id,
        "page_dimensions": [page.width_pt, page.height_pt] if page else [],
        "bbox": [r.x0, r.y0, r.x1, r.y1],
        "raw_text": r.raw_text,
        "normalized_text": r.normalized_text,
        "confidence": r.confidence,
        "needs_visual_verification": r.needs_visual_verification,
        "corrections": [
            {"id": c.id, "status": c.status, "proposed_text": c.proposed_text} for c in corrections
        ],
    }


@router.get("/sources/versions/{version_id}/tables", response_model=None)
def list_tables(
    version_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    v, err = _version_scope(session, request, principal, workspace_id, version_id)
    if err is not None or v is None:
        return err  # type: ignore[return-value]
    tables = session.query(ExtractedTable).filter_by(source_version_id=v.id).all()
    items: list[dict[str, object]] = []
    for t in tables:
        cells = (
            session.query(TableCell)
            .filter_by(table_id=t.id)
            .order_by(TableCell.row, TableCell.col)
            .all()
        )
        items.append(
            {
                "id": t.id,
                "page_id": t.page_id,
                "n_rows": t.n_rows,
                "n_cols": t.n_cols,
                "confidence": t.confidence,
                "cells": [
                    {
                        "id": c.id,
                        "row": c.row,
                        "col": c.col,
                        "raw_value": c.raw_value,
                        "normalized_value": c.normalized_value,
                        "bbox": [c.x0, c.y0, c.x1, c.y1],
                        "confidence": c.confidence,
                    }
                    for c in cells
                ],
            }
        )
    return {"items": items}


@router.get("/sources/versions/{version_id}/images", response_model=None)
def list_images(
    version_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    v, err = _version_scope(session, request, principal, workspace_id, version_id)
    if err is not None or v is None:
        return err  # type: ignore[return-value]
    images = session.query(ImageRegion).filter_by(source_version_id=v.id).all()
    return {
        "items": [
            {
                "id": i.id,
                "page_id": i.page_id,
                "bbox": [i.x0, i.y0, i.x1, i.y1],
                "perceptual_hash": i.perceptual_hash,
                "width_px": i.width_px,
                "height_px": i.height_px,
            }
            for i in images
        ]
    }


@router.get("/sources/versions/{version_id}/diagnostics", response_model=None)
def list_diagnostics(
    version_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    v, err = _version_scope(session, request, principal, workspace_id, version_id)
    if err is not None or v is None:
        return err  # type: ignore[return-value]
    diags = session.query(Diagnostic).filter_by(source_version_id=v.id).all()
    return {
        "items": [
            {
                "id": d.id,
                "run_id": d.run_id,
                "page_index": d.page_index,
                "code": d.code,
                "detail": d.detail,
                "acknowledged_by": d.acknowledged_by,
            }
            for d in diags
        ]
    }


@router.post("/diagnostics/{diagnostic_id}/ack", response_model=None)
def post_ack(
    diagnostic_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        d = acknowledge_diagnostic(session, _ctx(principal, workspace_id, case_id), diagnostic_id)
    except ProcessingError as e:
        return _processing_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": d.id, "acknowledged_by": d.acknowledged_by}


@router.post("/regions/{region_id}/corrections", response_model=None)
def post_correction(
    region_id: str,
    body: dict[str, object],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        ann = propose_correction(
            session,
            _ctx(principal, workspace_id, case_id),
            region_id,
            str(body.get("proposed_text", "")),
            str(body.get("reason", "")),
        )
    except ProcessingError as e:
        return _processing_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": ann.id, "status": ann.status}


@router.post("/corrections/{correction_id}/accept", response_model=None)
def post_correction_accept(
    correction_id: str,
    body: dict[str, object],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        ann = review_correction(
            session,
            _ctx(principal, workspace_id, case_id),
            correction_id,
            True,
            str(body.get("reason", "")),
        )
    except ProcessingError as e:
        return _processing_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": ann.id, "status": ann.status}


@router.post("/corrections/{correction_id}/reject", response_model=None)
def post_correction_reject(
    correction_id: str,
    body: dict[str, object],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        ann = review_correction(
            session,
            _ctx(principal, workspace_id, case_id),
            correction_id,
            False,
            str(body.get("reason", "")),
        )
    except ProcessingError as e:
        return _processing_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"id": ann.id, "status": ann.status}
