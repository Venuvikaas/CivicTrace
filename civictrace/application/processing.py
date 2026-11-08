"""Phase 3 commands: sandboxed processing runs, retry/cancel, diagnostics ack,
reviewer correction annotations.

All durable transitions run in one DB transaction, authorize before load, and
emit audit events. Controllers must not mutate domain tables directly.
Originals survive downstream failure: a failed run never deletes bytes or
prior successful runs; cancellation preserves committed outputs.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext, require_case_capability
from civictrace.application.cases import _audit
from civictrace.application.integrity import guarded, invalidate_case, invalidate_target
from civictrace.domain import new_id
from civictrace.domain.identity import DomainError, utcnow
from civictrace.domain.processing import (
    DIAGNOSTIC_CODES,
    OPTIONAL_STAGES,
    PROFILE,
    PROFILE_VERSION,
    REQUIRED_STAGES,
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
from civictrace.infrastructure.sandbox import (
    SandboxViolation,
    content_hash,
    derivatives_key,
    execute_stage,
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
    job = session.query(ProcessingJob).filter_by(id=job_id, case_id=ctx.case_id).one_or_none()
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
        processor_versions=dict(PROFILE["parsers"]),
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


@guarded("source_write")
def run_job(session: Session, ctx: ActorContext, job_id: str, store: ObjectStore) -> ProcessingRun:
    """Execute the full stage pipeline for a job (idempotent per run key)."""
    job = _get_job_for_write(session, ctx, job_id)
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
    source_hash = artifact.sha256 or hashlib.sha256(content).hexdigest()

    profile = get_or_create_profile(session)
    key = run_key(source_hash, PROFILE_VERSION)
    cached = (
        session.query(ProcessingRun).filter_by(run_key=key, source_version_id=version.id).first()
    )
    if cached is not None and cached.state in ("succeeded", "partial"):
        return cached  # retry reuses valid cached derivatives; no duplicate import

    job.state = "running"
    job.attempts += 1
    job.lease_owner = ""
    job.lease_expires_at = None
    job.updated_at = utcnow()
    run = ProcessingRun(
        id=new_id(),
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
    session.flush()

    diagnostics: list[dict[str, Any]] = []
    failed_required: str = ""
    unavailable: list[str] = []
    pages: list[X.ExtractedPage] = []
    spans: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    images: list[dict[str, Any]] = []
    classification: dict[str, Any] = {}
    raw_outputs: dict[str, Any] = {}

    def _do(name: str, fn: object) -> object:
        nonlocal failed_required
        try:
            out, _facts = execute_stage(name, fn)  # type: ignore[arg-type]
            _mark_stage(session, job.id, name, "succeeded")
            return out
        except SandboxViolation as e:
            _mark_stage(session, job.id, name, "failed", f"{e.code}: {e}")
            if name in REQUIRED_STAGES:
                failed_required = e.code
            else:
                unavailable.append(name)
                diagnostics.append(
                    {"code": "stage_skipped", "page_index": None, "detail": f"{name}: {e.code}"}
                )
            return None
        except (ValueError, RuntimeError) as e:
            msg = safe_detail(str(e))
            _mark_stage(session, job.id, name, "failed", msg)
            if name in REQUIRED_STAGES:
                failed_required = "extract_failed"
            else:
                unavailable.append(name)
                diagnostics.append(
                    {"code": "stage_skipped", "page_index": None, "detail": f"{name}: {msg[:200]}"}
                )
            return None

    # inspect (required)
    inspected = _do("inspect", lambda: X.inspect_artifact(content, artifact.detected_mime))
    if isinstance(inspected, dict):
        raw_outputs["inspect"] = inspected
        for d in inspected.get("diagnostics", []):
            if not isinstance(d, dict):
                continue
            diagnostics.append(
                {"code": str(d.get("code")), "page_index": d.get("page_index"), "detail": ""}
            )
    if failed_required:
        return _finish_failed(session, ctx, job, run, version, failed_required, diagnostics)

    # render (required)
    rendered = _do("render", lambda: X.render_pages(content, artifact.detected_mime))
    if isinstance(rendered, list):
        pages = rendered
        raw_outputs["render"] = [
            {"index": p.index, "w": p.width_pt, "h": p.height_pt} for p in pages
        ]
    if failed_required:
        return _finish_failed(
            session, ctx, job, run, version, failed_required or "extract_failed", diagnostics
        )

    # extract (required): native text + classification; OCR only for pages needing it
    native = _do("extract", lambda: X.native_text_spans(content, pages))
    if isinstance(native, list):
        spans.extend(native)
        raw_outputs["native_text"] = native
    classified = X.classify_document(spans, artifact.detected_mime)
    classification = classified
    raw_outputs["classification"] = classified
    if classified.get("needs_ocr"):
        diagnostics.append(
            {
                "code": "ocr_required",
                "page_index": 0,
                "detail": "no native text; OCR attempted for required pages",
            }
        )
        ocr_out = _do("extract_ocr", lambda: X.ocr_spans(content, pages))
        # extract_ocr is not in the persisted stage plan; record under extract detail.
        if isinstance(ocr_out, tuple):
            o_spans, o_diags = ocr_out
            spans.extend(o_spans)
            diagnostics.extend(o_diags)
            raw_outputs["ocr"] = o_spans
            if not o_spans or all(not s.get("normalized") for s in o_spans):
                diagnostics.append(
                    {
                        "code": "ocr_unavailable",
                        "page_index": 0,
                        "detail": "OCR produced no verified text; visual confirmation required",
                    }
                )
    if failed_required:
        return _finish_failed(session, ctx, job, run, version, failed_required, diagnostics)
    _mark_stage(session, job.id, "extract", "succeeded")

    # layout (optional)
    laid = _do("layout", lambda: X.layout_regions(spans))
    if isinstance(laid, tuple):
        spans, layout_diags = laid
        diagnostics.extend(layout_diags)
        raw_outputs["layout"] = {"reading_order": [s["reading_order"] for s in spans]}
    # tables (optional)
    tout = _do("tables", lambda: X.extract_tables(content, pages))
    if isinstance(tout, tuple):
        tables, table_diags = tout
        diagnostics.extend(table_diags)
        raw_outputs["tables"] = tables
    # images (optional)
    iout = _do("images", lambda: X.extract_images(content, pages, artifact.detected_mime))
    if isinstance(iout, tuple):
        images, _ = iout
        raw_outputs["images"] = images

    # normalize (required): build normalized JSON + import rows
    normalized_payload = {
        "schema": PROFILE["schema_version"],
        "profile": PROFILE_VERSION,
        "source_hash": source_hash,
        "pages": len(pages),
        "regions": len(spans),
        "classification": classification,
    }
    norm = _do("normalize", lambda: normalized_payload)
    if failed_required or not isinstance(norm, dict):
        return _finish_failed(
            session, ctx, job, run, version, failed_required or "extract_failed", diagnostics
        )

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
                needs_visual_verification=conf < 0.5,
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


def retry_run(session: Session, ctx: ActorContext, run_id: str) -> ProcessingRun:
    """Retry creates a NEW run keyed by source hash + profile versions and
    reuses valid cached derivatives (idempotent run key check in run_job)."""
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    run = session.query(ProcessingRun).filter_by(id=run_id, case_id=ctx.case_id).one_or_none()
    if run is None:
        raise DomainError("processing run not found")
    job = session.query(ProcessingJob).filter_by(id=run.job_id, case_id=ctx.case_id).one_or_none()
    if job is None:
        raise DomainError("job not found")
    if job.state == "canceled":
        raise ProcessingError("unsupported_type", "canceled jobs cannot retry")
    from civictrace.application.job_execution import bind_job_authority

    bind_job_authority(session, ctx, job)
    job.state = "queued"
    job.error_code = ""
    job.updated_at = utcnow()
    session.commit()
    from civictrace.infrastructure.storage import default_store

    return run_job(session, ctx, job.id, default_store())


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
    session.commit()
    return run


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
    session.commit()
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
    session.commit()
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
    session.commit()
    return ann


__all__ = ["ProcessingError", "run_job", "retry_run", "cancel_run"]
