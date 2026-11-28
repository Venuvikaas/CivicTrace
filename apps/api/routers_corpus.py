"""Phase 2 HTTP: upload sessions, bytes, finalize, sources, jobs, downloads."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from sqlalchemy.orm import Session

from apps.api.deps import get_principal, get_session, set_rls_context
from apps.api.errors import problem
from apps.api.routers_cases import APIResult, _cid, _domain_error
from civictrace.application.authz import ActorContext
from civictrace.application.cases import get_case_for_read
from civictrace.application.ingest import (
    IngestError,
    cancel_job,
    create_upload_session,
    dispatch_pending_outbox,
    finalize_upload,
    recover_stale_leases,
    recover_unstarted_deliveries,
    retry_job,
    store_session_bytes,
)
from civictrace.application.operations import authorize_operations
from civictrace.domain.identity import DomainError
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.delivery_broker import queue_publisher
from civictrace.infrastructure.models_corpus import (
    AcquisitionAssertion,
    OriginalArtifact,
    ProcessingJob,
    ProcessingStage,
    Source,
    SourceVersion,
    SourceVersionLink,
    UploadSession,
)
from civictrace.infrastructure.oidc import Principal
from civictrace.infrastructure.storage import StoreError, default_store

router = APIRouter(tags=["corpus"])

CorpusResult = APIResult | FileResponse | StreamingResponse

ERROR_STATUS = {
    "oversized": 413,
    "mime_mismatch": 422,
    "unsupported_type": 422,
    "malware": 422,
    "archive_unsafe": 422,
    "pdf_unsafe": 422,
    "truncated": 422,
    "upload_incomplete": 409,
    "store_failure": 503,
    "transient": 503,
    "session_expired": 410,
}


def _ingest_error(request: Request, e: IngestError) -> JSONResponse:
    return problem(ERROR_STATUS.get(e.code, 422), e.code, str(e), _cid(request))


def _ctx(principal: Principal, workspace_id: str, case_id: str) -> ActorContext:
    return ActorContext(principal.user_id, workspace_id, case_id)


@router.post("/cases/{case_id}/upload-sessions", status_code=201, response_model=None)
def post_upload_session(
    case_id: str,
    body: dict[str, object],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
        us = create_upload_session(
            session,
            _ctx(principal, workspace_id, case_id),
            filename=str(body.get("filename", "")),
            declared_mime=str(body.get("declared_mime", "")),
            declared_size=int(str(body.get("declared_size", 0) or 0)),
            source_type=str(body.get("source_type", "uploaded")),
            access_basis=str(body.get("access_basis", "")),
            idempotency_key=str(body.get("idempotency_key", "")),
        )
    except IngestError as e:
        return _ingest_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    store = default_store()
    upload_url = (
        f"/api/v1/upload-sessions/{us.id}/bytes?workspace_id={workspace_id}&case_id={case_id}"
    )
    return {
        "session_id": us.id,
        "upload_url": upload_url,
        "expires_in_seconds": 900,
        "backend": type(store).__name__,
    }


@router.put("/upload-sessions/{session_id}/bytes", response_model=None)
async def put_session_bytes(
    session_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
        from civictrace.application.authz import require_case_capability
        from civictrace.infrastructure.processing_contract import MAX_INPUT

        require_case_capability(session, _ctx(principal, workspace_id, case_id), "source_write")
        content_bytes = bytearray()
        async for chunk in request.stream():
            if len(content_bytes) + len(chunk) > MAX_INPUT:
                return problem(
                    413, "oversized", "Upload exceeds the processing input limit.", _cid(request)
                )
            content_bytes.extend(chunk)
        content = bytes(content_bytes)
        us = store_session_bytes(
            session, _ctx(principal, workspace_id, case_id), session_id, content, default_store()
        )
    except IngestError as e:
        return _ingest_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {"session_id": us.id, "status": us.status, "received_bytes": len(content)}


@router.post("/upload-sessions/{session_id}/finalize", response_model=None)
def post_finalize(
    session_id: str,
    body: dict[str, object],
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, case_id), case_id)
        result = finalize_upload(
            session,
            _ctx(principal, workspace_id, case_id),
            session_id,
            default_store(),
            supersedes_version_id=(str(body.get("supersedes_version_id") or "") or None),
            asserted_publisher_date=str(body.get("asserted_publisher_date", "")),
            asserted_effective_date=str(body.get("asserted_effective_date", "")),
            publisher_uri=str(body.get("publisher_uri", "")),
        )
    except IngestError as e:
        return _ingest_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return {
        "source_id": result.source_id,
        "version_id": result.version_id,
        "artifact_sha256": result.artifact_sha256,
        "duplicate_within_case": result.duplicate_within_case,
        "job_id": result.job_id,
        "status": result.status,
    }


@router.get("/cases/{case_id}/sources", response_model=None)
def list_sources(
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
    rows = session.query(Source).filter_by(case_id=case_id).order_by(Source.created_at).all()
    return {
        "items": [
            {
                "id": s.id,
                "source_type": s.source_type,
                "access_basis": s.access_basis,
                "original_filename": s.original_filename,
                "duplicate_of_artifact": bool(s.duplicate_of_artifact_id),
            }
            for s in rows
        ]
    }


@router.get("/sources/{source_id}", response_model=None)
def get_source(
    source_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    s = session.query(Source).filter_by(id=source_id, workspace_id=workspace_id).one_or_none()
    if s is None:
        return problem(404, "not_found", "Not found.", _cid(request))
    set_rls_context(session, workspace_id, principal.user_id, s.case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, s.case_id), s.case_id)
    except DomainError as e:
        return _domain_error(request, e)
    versions = session.query(SourceVersion).filter_by(source_id=s.id).all()
    links = session.query(SourceVersionLink).filter_by(workspace_id=workspace_id).all()
    version_ids = {v.id for v in versions}
    return {
        "id": s.id,
        "case_id": s.case_id,
        "source_type": s.source_type,
        "access_basis": s.access_basis,
        "original_filename": s.original_filename,
        "publisher_uri": s.publisher_uri,
        "duplicate_of_artifact": bool(s.duplicate_of_artifact_id),
        "versions": [
            {
                "id": v.id,
                "version_no": v.version_no,
                "status": v.status,
                "processing_status": v.processing_status,
                "artifact_id": v.artifact_id,
                "asserted_effective_date": v.asserted_effective_date,
            }
            for v in versions
        ],
        "successor_links": [
            {"earlier": lnk.earlier_version_id, "later": lnk.later_version_id, "kind": lnk.kind}
            for lnk in links
            if lnk.earlier_version_id in version_ids or lnk.later_version_id in version_ids
        ],
        "acquisitions": [
            {"kind": a.kind, "detail": a.detail}
            for a in session.query(AcquisitionAssertion).filter_by(source_id=s.id).all()
        ],
    }


@router.get("/sources/versions/{version_id}/original", response_model=None)
def download_original(
    version_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> CorpusResult:
    v = (
        session.query(SourceVersion)
        .filter_by(id=version_id, workspace_id=workspace_id)
        .one_or_none()
    )
    if v is None:
        return problem(404, "not_found", "Not found.", _cid(request))
    set_rls_context(session, workspace_id, principal.user_id, v.case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, v.case_id), v.case_id)
    except DomainError as e:
        return _domain_error(request, e)
    artifact = session.query(OriginalArtifact).filter_by(id=v.artifact_id).one_or_none()
    if artifact is None:
        return problem(404, "not_found", "Not found.", _cid(request))
    store = default_store()
    path = store.local_path(artifact.object_key)
    if path is not None:
        return FileResponse(
            path, media_type=artifact.detected_mime, filename=f"{artifact.sha256[:12]}"
        )
    try:
        content = store.get(artifact.object_key)
    except StoreError:
        return problem(404, "not_found", "Not found.", _cid(request))
    return StreamingResponse(iter([content]), media_type=artifact.detected_mime)


def _job_dto(job: ProcessingJob, session: Session) -> dict[str, object]:
    stages = session.query(ProcessingStage).filter_by(job_id=job.id).all()
    return {
        "id": job.id,
        "state": job.state,
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "error_code": job.error_code,
        "error_detail": job.error_detail,
        "source_version_id": job.source_version_id,
        "stages": [{"name": st.name, "state": st.state} for st in stages],
    }


@router.get("/cases/{case_id}/jobs", response_model=None)
def list_jobs(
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
    jobs = session.query(ProcessingJob).filter_by(case_id=case_id).all()
    return {"items": [_job_dto(j, session) for j in jobs]}


@router.get("/jobs/{job_id}", response_model=None)
def get_job(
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
    return _job_dto(job, session)


@router.post("/jobs/{job_id}/retry", response_model=None)
def post_job_retry(
    job_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        job = retry_job(session, _ctx(principal, workspace_id, case_id), job_id)
    except IngestError as e:
        return _ingest_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return _job_dto(job, session)


@router.post("/jobs/{job_id}/cancel", response_model=None)
def post_job_cancel(
    job_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
    case_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id, case_id)
    try:
        job = cancel_job(session, _ctx(principal, workspace_id, case_id), job_id)
    except IngestError as e:
        return _ingest_error(request, e)
    except DomainError as e:
        return _domain_error(request, e)
    return _job_dto(job, session)


@router.post("/ops/outbox/dispatch", response_model=None)
def post_dispatch_outbox(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    """Dispatcher hook: publish pending outbox rows (sweeper also calls this)."""
    set_rls_context(session, workspace_id, principal.user_id)
    try:
        operator = authorize_operations(session, principal.user_id)
        n = dispatch_pending_outbox(session, queue_publisher(), operator=operator)
    except (DomainError, IntegrityError) as e:
        return _domain_error(request, e)
    return {"dispatched": n, "batch_limit": 20, "has_more": n == 20}


@router.post("/ops/jobs/sweep", response_model=None)
def post_sweep_leases(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    set_rls_context(session, workspace_id, principal.user_id)
    try:
        operator = authorize_operations(session, principal.user_id)
        n = recover_stale_leases(session, operator=operator)
        redelivery = recover_unstarted_deliveries(session, operator=operator, force=True)
    except (DomainError, IntegrityError) as e:
        return _domain_error(request, e)
    _ = _cid(request)
    return {"requeued": n, "redelivery_scheduled": redelivery}


@router.get("/upload-sessions/{session_id}", response_model=None)
def get_upload_session(
    session_id: str,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    principal: Annotated[Principal, Depends(get_principal)],
    workspace_id: str = Query(...),
) -> APIResult:
    us = (
        session.query(UploadSession)
        .filter_by(id=session_id, workspace_id=workspace_id)
        .one_or_none()
    )
    if us is None:
        return problem(404, "not_found", "Not found.", _cid(request))
    set_rls_context(session, workspace_id, principal.user_id, us.case_id)
    try:
        get_case_for_read(session, _ctx(principal, workspace_id, us.case_id), us.case_id)
    except DomainError as e:
        return _domain_error(request, e)
    _ = UploadSession  # keep import surface for future session commands
    return {
        "session_id": us.id,
        "status": us.status,
        "error_code": us.error_code,
        "result_source_id": us.result_source_id,
    }
