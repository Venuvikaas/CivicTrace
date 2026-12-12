"""Phase 3 commands: sandboxed processing runs, retry/cancel, diagnostics ack,
reviewer correction annotations.

Prepare and result-import transitions use separate scoped, audited transactions;
the parser runs between them without a DB scope lock. Import reauthorizes and
rechecks the active generation before atomic persistence.
Originals survive downstream failure: a failed run never deletes bytes or
prior successful runs; cancellation preserves committed outputs.
"""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext, require_case_capability
from civictrace.application.cases import _audit
from civictrace.application.delivery import database_now
from civictrace.application.integrity import guarded, invalidate_case, invalidate_target, lock_scope
from civictrace.application.transactions import command_commit
from civictrace.domain import new_id
from civictrace.domain.identity import DomainError, utcnow
from civictrace.domain.processing import (
    DIAGNOSTIC_CODES,
    OPTIONAL_STAGES,
    PROFILE,
    PROFILE_VERSION,
    canonical_digest,
    run_key,
    validate_bbox,
)
from civictrace.infrastructure import extract as X
from civictrace.infrastructure.models_corpus import (
    OriginalArtifact,
    ProcessingJob,
    ProcessingStage,
    SourceVersion,
)
from civictrace.infrastructure.models_processing import (
    CorrectionAnnotation,
    DerivedRepresentation,
    Diagnostic,
    ExtractedTable,
    ImageRegion,
    Page,
    ProcessingProfile,
    ProcessingRun,
    Region,
    TableCell,
)
from civictrace.infrastructure.processing_contract import (
    MAX_INPUT,
    RECIPE_EVIDENCE_REVISION,
    BoundaryError,
    Observations,
    encode,
)
from civictrace.infrastructure.processing_contract import Page as ParsedPage
from civictrace.infrastructure.processing_runner import WALL_SECONDS, invoke, make_request
from civictrace.infrastructure.processing_runner import profile as isolation_profile
from civictrace.infrastructure.sandbox import (
    content_hash,
    derivatives_key,
    safe_detail,
)
from civictrace.infrastructure.storage import ObjectStore

STAGE_ORDER = ("inspect", "render", "extract", "layout", "tables", "images", "normalize")


class ProcessingError(DomainError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


def get_or_create_profile(session: Session) -> ProcessingProfile:
    profile = (
        session.query(ProcessingProfile).filter_by(profile_version=PROFILE_VERSION).one_or_none()
    )
    if profile is None:
        profile = ProcessingProfile(
            id=new_id(),
            profile_version=PROFILE_VERSION,
            schema_version=str(PROFILE["schema_version"]),
            spec=dict(PROFILE),
            created_at=utcnow(),
        )
        session.add(profile)
        session.flush()
    return profile


def _get_job_for_write(
    session: Session, ctx: ActorContext, job_id: str, capability: str = "source_write"
) -> ProcessingJob:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), capability
    )
    job = (
        session.query(ProcessingJob)
        .filter_by(id=job_id, case_id=ctx.case_id)
        .with_for_update()
        .one_or_none()
    )
    if job is None:
        raise DomainError("job not found")
    return job


def _store_derivative(
    session: Session,
    ctx: ActorContext,
    store: ObjectStore,
    *,
    run_id: str,
    version_id: str,
    kind: str,
    payload: object,
    source_hash: str,
    processor_versions: dict[str, Any] | None = None,
) -> DerivedRepresentation:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    digest = content_hash(raw)
    key = derivatives_key(source_hash, kind, digest)
    try:
        store.put_if_absent(key, raw)
    except Exception as e:
        raise ProcessingError("store_failure", safe_detail(str(e))) from e
    derived = DerivedRepresentation(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        source_version_id=version_id,
        run_id=run_id,
        kind=kind,
        source_hash=source_hash,
        processor_versions=processor_versions or dict(PROFILE["parsers"]),
        object_hash=digest,
        object_key=key,
        status="ready",
        created_at=utcnow(),
    )
    session.add(derived)
    session.flush()
    return derived


def _mark_stage(session: Session, job_id: str, name: str, state: str, detail: str = "") -> None:
    stage = session.query(ProcessingStage).filter_by(job_id=job_id, name=name).one_or_none()
    if stage is None:
        stage = ProcessingStage(id=new_id(), job_id=job_id, name=name, state=state)
        session.add(stage)
    stage.state = state
    stage.error_code = "" if state == "succeeded" else detail[:64]
    stage.detail = safe_detail(detail)
    stage.updated_at = utcnow()
    session.flush()


def run_job(session: Session, ctx: ActorContext, job_id: str, store: ObjectStore) -> ProcessingRun:
    try:
        return _run_job(session, ctx, job_id, store)
    except Exception:
        session.rollback()  # Never leave partially imported rows committable by a caller.
        raise


def _run_job(session: Session, ctx: ActorContext, job_id: str, store: ObjectStore) -> ProcessingRun:
    """Prepare/commit, isolate without a DB lock, then reauthorize/atomically import."""
    lock_scope(session, ctx)
    job = _get_job_for_write(session, ctx, job_id)
    binding = job.progress.get("authorization") if isinstance(job.progress, dict) else None
    from civictrace.application.job_execution import _configuration

    expected_authority = {
        "job_id": job.id,
        "workspace_id": ctx.workspace_id,
        "case_id": ctx.case_id,
        "source_version_id": job.source_version_id,
        "actor_id": ctx.user_id,
        "schema": "processing-authority-v1",
        **_configuration(),
    }
    if not isinstance(binding, dict) or binding != expected_authority:
        raise ProcessingError("processing_authority_required")
    if job.state == "running":
        raise ProcessingError("processing_in_progress")
    if job.state == "canceled":
        raise ProcessingError(
            "unsupported_type", "canceled jobs cannot run; retry path is explicit"
        )
    if job.state == "succeeded":
        existing = (
            session.query(ProcessingRun)
            .filter_by(job_id=job.id)
            .order_by(ProcessingRun.created_at.desc())
            .first()
        )
        if existing is not None:
            return existing

    version = (
        session.query(SourceVersion)
        .filter_by(id=job.source_version_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if version is None:
        raise DomainError("source version not found")
    artifact = session.query(OriginalArtifact).filter_by(id=version.artifact_id).one_or_none()
    if artifact is None:
        raise DomainError("original artifact not found")
    try:
        content = store.get(artifact.object_key)
    except Exception as e:
        raise ProcessingError("store_failure", safe_detail(str(e))) from e
    if len(content) > MAX_INPUT:
        raise ProcessingError("sandbox_input_limit")
    source_hash = hashlib.sha256(content).hexdigest()
    if source_hash != artifact.sha256 or len(content) != artifact.size_bytes:
        raise ProcessingError("sandbox_input_mismatch")

    request = make_request(
        "extract",
        content,
        artifact.detected_mime,
        job_id=job.id,
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        source_version_id=version.id,
    )
    try:
        selected_profile = isolation_profile(request)
    except BoundaryError as error:
        raise ProcessingError(error.code) from None

    profile = get_or_create_profile(session)
    import os

    implementation = (
        os.environ.get("CIVICTRACE_PROCESSING_IMAGE", "")
        if selected_profile == "strict"
        else "synthetic-v1"
    )
    key = run_key(
        source_hash, PROFILE_VERSION + "/isolation-v1:" + selected_profile + implementation
    )
    cached = (
        session.query(ProcessingRun).filter_by(run_key=key, source_version_id=version.id).first()
    )
    if cached is not None and cached.state in ("succeeded", "partial"):
        job.state = cached.state
        job.lease_owner = ""
        job.lease_expires_at = None
        version.processing_status = cached.state
        _audit(
            session,
            ctx.workspace_id,
            ctx.user_id,
            "processing.cache_reused",
            "processing_run",
            cached.id,
            after={"job": job.id},
            case_id=ctx.case_id,
        )
        session.commit()
        return cached  # retry reuses valid cached derivatives; no duplicate import

    if job.attempts >= job.max_attempts:
        # Broker retries and stale-lease recovery cannot expand the native work
        # budget. Preserve historical run records and original bytes unchanged.
        if job.state != "failed" or job.error_code != "processing_attempts_exhausted":
            job.state = "failed"
            job.error_code = "processing_attempts_exhausted"
            job.lease_owner = ""
            job.lease_expires_at = None
            job.updated_at = database_now(session)
            version.processing_status = "failed"
            _audit(
                session,
                ctx.workspace_id,
                ctx.user_id,
                "processing.attempts_exhausted",
                "processing_job",
                job.id,
                after={"attempts": job.attempts},
                case_id=ctx.case_id,
            )
            session.commit()
        raise ProcessingError("processing_attempts_exhausted")

    job.state = "running"
    job.attempts += 1
    job.lease_owner = request.binding.run_id
    job.lease_expires_at = database_now(session) + timedelta(seconds=WALL_SECONDS + 60)
    job.updated_at = database_now(session)
    run = ProcessingRun(
        id=request.binding.run_id,
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        job_id=job.id,
        source_version_id=version.id,
        profile_id=profile.id,
        run_key=key,
        state="running",
        unavailable_capabilities=[],
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(run)
    invalidate_case(session, ctx, "processing generation changed")
    job.progress = {
        **job.progress,
        "active_parser_run": run.id,
        "parser_nonce": request.binding.nonce,
    }
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "processing.started",
        "processing_run",
        run.id,
        after={"job": job.id, "isolation": selected_profile},
        case_id=ctx.case_id,
    )
    session.commit()  # Release the scope lock so cancellation/revocation can proceed.

    diagnostics: list[dict[str, Any]] = []
    unavailable: list[str] = []
    pages: list[ParsedPage] = []
    spans: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    images: list[dict[str, Any]] = []
    classification: dict[str, Any] = {}
    raw_outputs: dict[str, Any] = {}

    def cancelled() -> bool:
        require_case_capability(session, ctx, "source_write")
        session.refresh(job)
        return job.state != "running" or job.progress.get("active_parser_run") != run.id

    try:
        response, execution = invoke(request, cancel=cancelled)
        observed = Observations.model_validate_json(encode(response.payload))
    except (BoundaryError, ValidationError) as error:
        lock_scope(session, ctx)
        session.refresh(job, with_for_update=True)
        session.refresh(run)
        if job.state == "canceled":
            session.rollback()
            return run
        if job.state != "running" or job.progress.get("active_parser_run") != run.id:
            session.rollback()
            raise ProcessingError("sandbox_stale_result") from None
        code = error.code if isinstance(error, BoundaryError) else "sandbox_output_invalid"
        return _finish_failed(session, ctx, job, run, version, code, [])

    lock_scope(session, ctx)  # Fresh grants and current source/run identity before import.
    session.refresh(job, with_for_update=True)
    session.refresh(run)
    session.refresh(version)
    session.refresh(artifact)
    if job.state == "canceled":
        session.rollback()
        return run
    if (
        job.state != "running"
        or run.state != "running"
        or job.progress.get("active_parser_run") != run.id
        or job.progress.get("parser_nonce") != request.binding.nonce
        or version.artifact_id != artifact.id
        or artifact.sha256 != source_hash
        or job.source_version_id != version.id
    ):
        session.rollback()
        raise ProcessingError("sandbox_stale_result")
    pages = observed.pages
    spans = [s.model_dump() for s in observed.spans]
    tables = [t.model_dump() for t in observed.tables]
    images = [i.model_dump() for i in observed.images]
    diagnostics = [d.model_dump() for d in observed.diagnostics]
    unavailable = list(observed.unavailable)
    classification = X.classify_document(spans, artifact.detected_mime)
    raw_outputs = {
        **observed.model_dump(mode="json"),
        "execution": vars(execution),
        "binding": request.binding.model_dump(),
    }
    for name in STAGE_ORDER:
        _mark_stage(session, job.id, name, "succeeded")

    # normalize (required): build normalized JSON + import rows
    normalized_payload = {
        "schema": PROFILE["schema_version"],
        "profile": PROFILE_VERSION,
        "source_hash": source_hash,
        "pages": len(pages),
        "regions": len(spans),
        "classification": classification,
    }

    # Persist raw + normalized derivatives (hash-addressed, immutable).
    raw_derived = _store_derivative(
        session,
        ctx,
        store,
        run_id=run.id,
        version_id=version.id,
        kind="raw_engine_output",
        payload=raw_outputs,
        source_hash=source_hash,
        processor_versions={
            "reported": observed.processors,
            "isolation_protocol": request.protocol,
            "image": execution.image,
        },
    )
    norm_derived = _store_derivative(
        session,
        ctx,
        store,
        run_id=run.id,
        version_id=version.id,
        kind="normalized_json",
        payload=normalized_payload,
        source_hash=source_hash,
        processor_versions={
            "reported": observed.processors,
            "isolation_protocol": request.protocol,
            "image": execution.image,
        },
    )

    if (
        observed.recipe_pages
        and observed.processors.get("recipe_evidence") == RECIPE_EVIDENCE_REVISION
    ):
        _store_derivative(
            session,
            ctx,
            store,
            run_id=run.id,
            version_id=version.id,
            kind="recipe_evidence",
            payload={
                "revision": RECIPE_EVIDENCE_REVISION,
                "pages": [page.model_dump(mode="json") for page in observed.recipe_pages],
            },
            source_hash=source_hash,
            processor_versions={"image": execution.image, "isolation_protocol": request.protocol},
        )

    # Import pages/regions/tables/images/diagnostics.
    page_rows: dict[int, Page] = {}
    for p in pages:
        row = Page(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            source_version_id=version.id,
            run_id=run.id,
            page_index=p.index,
            label=str(p.index + 1),
            width_pt=p.width_pt,
            height_pt=p.height_pt,
            rotation_deg=p.rotation_deg,
            readability=p.readability,
            render_derivative_id=raw_derived.id,
            created_at=utcnow(),
        )
        session.add(row)
        page_rows[p.index] = row
    session.flush()
    order = 0
    for s in spans:
        pi = int(s.get("page_index", 0))
        page = page_rows.get(pi)
        if page is None:
            continue
        bbox = [float(v) for v in s.get("bbox", [72.0, 72.0, 200.0, 86.0])]
        try:
            validate_bbox((bbox[0], bbox[1], bbox[2], bbox[3]), page.width_pt, page.height_pt)
        except DomainError:
            diagnostics.append(
                {
                    "code": "parser_inconsistency",
                    "page_index": pi,
                    "detail": "bbox outside page; region quarantined",
                }
            )
            continue
        conf = float(s.get("confidence", 0.5))
        session.add(
            Region(
                id=new_id(),
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id or "",
                page_id=page.id,
                source_version_id=version.id,
                run_id=run.id,
                kind="text",
                x0=bbox[0],
                y0=bbox[1],
                x1=bbox[2],
                y1=bbox[3],
                reading_order=order,
                raw_text=str(s.get("raw", "")),
                normalized_text=str(s.get("normalized", "")),
                confidence=conf,
                derivative_id=norm_derived.id,
                needs_visual_verification=True,  # Processor confidence is not a security fact.
                created_at=utcnow(),
            )
        )
        order += 1
    for t in tables:
        page = page_rows.get(int(t.get("page_index", 0)))
        if page is None:
            continue
        tbl = ExtractedTable(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            page_id=page.id,
            source_version_id=version.id,
            run_id=run.id,
            n_rows=int(t.get("n_rows", 0)),
            n_cols=int(t.get("n_cols", 0)),
            confidence=float(t.get("confidence", 0.0)),
            caption=str(t.get("caption", "")),
            created_at=utcnow(),
        )
        session.add(tbl)
        session.flush()
        cells = t.get("cells", [])
        if not isinstance(cells, list):
            continue
        for c in cells:
            if not isinstance(c, dict):
                continue
            bx = [float(v) for v in c.get("bbox", [72.0, 200.0, 182.0, 216.0])]
            session.add(
                TableCell(
                    id=new_id(),
                    workspace_id=ctx.workspace_id,
                    case_id=ctx.case_id or "",
                    table_id=tbl.id,
                    page_id=page.id,
                    source_version_id=version.id,
                    run_id=run.id,
                    row=int(c.get("row", 0)),
                    col=int(c.get("col", 0)),
                    raw_value=str(c.get("raw_value", "")),
                    normalized_value=str(c.get("normalized_value", "")),
                    x0=bx[0],
                    y0=bx[1],
                    x1=bx[2],
                    y1=bx[3],
                    confidence=float(c.get("confidence", 0.0)),
                    created_at=utcnow(),
                )
            )
    for im in images:
        if not isinstance(im, dict):
            continue
        page = page_rows.get(int(im.get("page_index", 0)))
        bx = [float(v) for v in im.get("bbox", [0.0, 0.0, 100.0, 100.0])]
        session.add(
            ImageRegion(
                id=new_id(),
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id or "",
                page_id=page.id if page else None,
                source_version_id=version.id,
                run_id=run.id,
                x0=bx[0],
                y0=bx[1],
                x1=bx[2],
                y1=bx[3],
                perceptual_hash=str(im.get("perceptual_hash", "")),
                width_px=int(im.get("width_px", 0)),
                height_px=int(im.get("height_px", 0)),
                derivative_id=raw_derived.id,
                created_at=utcnow(),
            )
        )
    for d in diagnostics:
        if not isinstance(d, dict):
            continue
        code = str(d.get("code", ""))
        if code not in DIAGNOSTIC_CODES:
            code = "parser_inconsistency"
        session.add(
            Diagnostic(
                id=new_id(),
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id or "",
                source_version_id=version.id,
                run_id=run.id,
                page_index=d.get("page_index"),
                code=code,
                detail=safe_detail(str(d.get("detail", ""))),
                created_at=utcnow(),
            )
        )

    partial = bool(unavailable) or any(
        str(d.get("code")) in ("ocr_unavailable", "damaged_table", "unreadable_page")
        for d in diagnostics
        if isinstance(d, dict)
    )
    job.state = "partial" if partial else "succeeded"
    job.lease_owner = ""
    job.lease_expires_at = None
    job.error_code = ""
    job.updated_at = utcnow()
    version.processing_status = job.state
    run.state = job.state
    run.unavailable_capabilities = unavailable
    run.result_digest = canonical_digest(normalized_payload)
    run.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "processing.run",
        "processing_run",
        run.id,
        after={
            "job": job.id,
            "state": run.state,
            "pages": len(pages),
            "regions": order,
            "digest": run.result_digest,
        },
        case_id=ctx.case_id,
    )
    session.commit()
    _ = OPTIONAL_STAGES
    return run


def _finish_failed(
    session: Session,
    ctx: ActorContext,
    job: ProcessingJob,
    run: ProcessingRun,
    version: SourceVersion,
    code: str,
    diagnostics: list[dict[str, Any]],
) -> ProcessingRun:
    job.state = "failed"
    job.lease_owner = ""
    job.lease_expires_at = None
    job.error_code = code
    job.updated_at = utcnow()
    version.processing_status = "failed"
    run.state = "failed"
    run.error_code = code
    run.updated_at = utcnow()
    for d in diagnostics:
        if not isinstance(d, dict):
            continue
        session.add(
            Diagnostic(
                id=new_id(),
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id or "",
                source_version_id=version.id,
                run_id=run.id,
                page_index=d.get("page_index"),
                code=str(d.get("code", "parser_inconsistency")),
                detail=safe_detail(str(d.get("detail", ""))),
                created_at=utcnow(),
            )
        )
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "processing.failed",
        "processing_run",
        run.id,
        after={"job": job.id, "code": code},
        case_id=ctx.case_id,
    )
    session.commit()
    return run


@guarded("source_write")
def _prepare_retry_run(session: Session, ctx: ActorContext, run_id: str) -> str:
    run = session.query(ProcessingRun).filter_by(id=run_id, case_id=ctx.case_id).one_or_none()
    if run is None:
        raise DomainError("processing run not found")
    job = _get_job_for_write(session, ctx, run.job_id)
    if job.state == "running":
        raise ProcessingError("processing_in_progress")
    if job.state == "canceled":
        raise ProcessingError("unsupported_type", "canceled jobs cannot retry")
    if job.state not in {"succeeded", "partial"} and job.attempts >= job.max_attempts:
        raise ProcessingError("processing_attempts_exhausted")
    from civictrace.application.job_execution import bind_job_authority

    bind_job_authority(session, ctx, job)
    job.state = "queued"
    job.lease_owner = ""
    job.lease_expires_at = None
    job.error_code = ""
    job.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "processing.retry",
        "processing_job",
        job.id,
        processing_job_id=job.id,
        case_id=ctx.case_id,
    )
    command_commit(session)
    return job.id


def retry_run(session: Session, ctx: ActorContext, run_id: str) -> ProcessingRun:
    """Authorize a bounded retry, then execute without retaining command locks."""
    job_id = _prepare_retry_run(session, ctx, run_id)
    from civictrace.infrastructure.storage import default_store

    return run_job(session, ctx, job_id, default_store())


@guarded("source_write")
def cancel_run(session: Session, ctx: ActorContext, run_id: str) -> ProcessingRun:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    run = session.query(ProcessingRun).filter_by(id=run_id, case_id=ctx.case_id).one_or_none()
    if run is None:
        raise DomainError("processing run not found")
    job = session.query(ProcessingJob).filter_by(id=run.job_id, case_id=ctx.case_id).one_or_none()
    if job is None or job.state not in ("queued", "running"):
        raise ProcessingError("unsupported_type", "only queued/running runs cancel")
    job.state = "canceled"  # committed outputs preserved; nothing deleted
    job.lease_owner = ""
    job.lease_expires_at = None
    job.updated_at = utcnow()
    run.state = "canceled"
    run.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "processing.cancel",
        "processing_run",
        run.id,
        case_id=ctx.case_id,
    )
    command_commit(session)
    return run


@guarded("source_write")
def acknowledge_diagnostic(session: Session, ctx: ActorContext, diagnostic_id: str) -> Diagnostic:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    diag = session.query(Diagnostic).filter_by(id=diagnostic_id, case_id=ctx.case_id).one_or_none()
    if diag is None:
        raise DomainError("diagnostic not found")
    diag.acknowledged_by = ctx.user_id
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "processing.diagnostic_ack",
        "diagnostic",
        diag.id,
        case_id=ctx.case_id,
    )
    command_commit(session)
    return diag


@guarded("source_write")
def propose_correction(
    session: Session, ctx: ActorContext, region_id: str, proposed_text: str, reason: str = ""
) -> CorrectionAnnotation:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    region = session.query(Region).filter_by(id=region_id, case_id=ctx.case_id).one_or_none()
    if region is None:
        raise DomainError("region not found")
    if not proposed_text.strip():
        raise ProcessingError("unsupported_type", "proposed text is required")
    ann = CorrectionAnnotation(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        region_id=region.id,
        proposed_text=proposed_text[:4000],
        status="proposed",
        proposed_by=ctx.user_id,
        reason=reason[:2000],
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(ann)
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "processing.correction_propose",
        "correction_annotation",
        ann.id,
        after={"region": region.id},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return ann


@guarded("review", schema=True)
def review_correction(
    session: Session, ctx: ActorContext, correction_id: str, accept: bool, reason: str = ""
) -> CorrectionAnnotation:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "review"
    )
    ann = (
        session.query(CorrectionAnnotation)
        .filter_by(id=correction_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if ann is None:
        raise DomainError("correction not found")
    if ann.status != "proposed":
        raise ProcessingError("unsupported_type", f"correction already {ann.status}")
    if accept and not reason.strip():
        raise ProcessingError(
            "invalid_correction", "Accepting a correction requires a reviewer reason"
        )
    ann.status = "accepted" if accept else "rejected"
    if accept:
        invalidate_target(
            session, ctx, ann.region_id, "accepted target correction", invalidate_computations=True
        )
    ann.reviewed_by = ctx.user_id
    ann.reason = reason[:2000] or ann.reason
    ann.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "processing.correction_accept" if accept else "processing.correction_reject",
        "correction_annotation",
        ann.id,
        after={"status": ann.status},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return ann


__all__ = ["ProcessingError", "run_job", "retry_run", "cancel_run"]
