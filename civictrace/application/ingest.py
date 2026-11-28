"""Phase 2 commands: upload sessions, idempotent finalization, dedupe, jobs.

All durable transitions run in one DB transaction with authorization before
load; every outcome (accepted, duplicate, rejected, quarantined) emits an
audit event plus an outbox row. Originals survive downstream failure: the
processing job is a separate record created after the bytes are immutable.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext, require_case_capability
from civictrace.application.cases import _audit
from civictrace.application.delivery import (
    Publisher,
    acknowledged,
    database_now,
    delivery_unavailable,
)
from civictrace.application.integrity import guarded, invalidate_case
from civictrace.application.job_execution import bind_job_authority
from civictrace.application.operations import (
    MaintenanceService,
    OperationsContext,
    require_operations,
)
from civictrace.application.transactions import command_commit
from civictrace.domain import new_id
from civictrace.domain.corpus import (
    CATEGORY_FOR_MIME,
    JOB_STATES,
    RETRYABLE_ERRORS,
    SOURCE_TYPES,
    IngestLimits,
    originals_key,
    sniff,
)
from civictrace.domain.identity import DomainError, utcnow
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.models_corpus import (
    AcquisitionAssertion,
    OriginalArtifact,
    ProcessingJob,
    ProcessingStage,
    QuarantineRecord,
    Source,
    SourceVersion,
    SourceVersionLink,
    UploadSession,
)
from civictrace.infrastructure.models_identity import Case
from civictrace.infrastructure.processing_contract import MAX_INPUT, BoundaryError
from civictrace.infrastructure.safety import check_pdf, inspect_zip, scan_bytes
from civictrace.infrastructure.storage import ObjectStore, StoreError

STAGE_PLAN = ("inspect", "render", "extract", "layout", "tables", "images", "normalize")

# Upload sessions are short-lived single-object grants (15 minutes).
SESSION_TTL_SECONDS = 15 * 60


def _session_expired(us: UploadSession) -> bool:
    from datetime import UTC, datetime

    created = us.created_at
    if created is None:
        return False
    moment = created if created.tzinfo else created.replace(tzinfo=UTC)
    return (datetime.now(UTC) - moment).total_seconds() > SESSION_TTL_SECONDS


@dataclass(frozen=True)
class FinalizeResult:
    source_id: str
    version_id: str
    artifact_sha256: str
    duplicate_within_case: bool
    job_id: str
    status: str  # accepted | duplicate_accepted


class IngestError(DomainError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


def _limits() -> IngestLimits:
    return IngestLimits(
        max_bytes=min(MAX_INPUT, int(os.environ.get("CIVICTRACE_MAX_UPLOAD_BYTES", str(MAX_INPUT))))
    )


@guarded("source_write")
def create_upload_session(
    session: Session,
    ctx: ActorContext,
    filename: str,
    declared_mime: str,
    declared_size: int,
    source_type: str,
    access_basis: str,
    idempotency_key: str,
) -> UploadSession:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    if declared_mime not in CATEGORY_FOR_MIME:
        raise IngestError("unsupported_type", f"declared MIME not allowlisted: {declared_mime}")
    if source_type not in SOURCE_TYPES:
        raise IngestError("unsupported_type", f"unknown source type: {source_type}")
    if declared_size <= 0 or declared_size > _limits().max_bytes:
        raise IngestError("oversized", f"declared size {declared_size} outside limits")
    if not access_basis.strip():
        raise IngestError("unsupported_type", "access basis is required")
    case = (
        session.query(Case).filter_by(id=ctx.case_id, workspace_id=ctx.workspace_id).one_or_none()
    )
    if case is None:
        raise DomainError("case not found")
    existing = (
        session.query(UploadSession)
        .filter_by(case_id=ctx.case_id, idempotency_key=idempotency_key)
        .one_or_none()
        if idempotency_key
        else None
    )
    if existing is not None:
        return existing
    us = UploadSession(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        created_by=ctx.user_id,
        filename=filename[:512],
        declared_mime=declared_mime,
        declared_size=declared_size,
        source_type=source_type,
        access_basis=access_basis,
        idempotency_key=idempotency_key,
        status="open",
        staging_key=f"quarantine/{new_id()}.bin",
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(us)
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "ingest.session_create",
        "upload_session",
        us.id,
        case_id=ctx.case_id,
        after={"filename": us.filename},
    )
    command_commit(session)
    return us


@guarded("source_write")
def store_session_bytes(
    session: Session, ctx: ActorContext, session_id: str, content: bytes, store: ObjectStore
) -> UploadSession:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    us = session.query(UploadSession).filter_by(id=session_id, case_id=ctx.case_id).one_or_none()
    if us is None:
        raise DomainError("upload session not found")
    if _session_expired(us):
        raise IngestError("session_expired", "upload session expired; create a new session")
    if us.status not in ("open",):
        raise IngestError("upload_incomplete", f"session already {us.status}")
    if len(content) > _limits().max_bytes:
        raise IngestError("oversized", f"payload {len(content)} exceeds limit")
    try:
        store.put_if_absent(us.staging_key, content)
    except StoreError as e:
        raise IngestError("store_failure", str(e)) from e
    us.status = "bytes_received"
    us.updated_at = utcnow()
    command_commit(session)
    return us


@guarded("source_write")
def finalize_upload(
    session: Session,
    ctx: ActorContext,
    session_id: str,
    store: ObjectStore,
    supersedes_version_id: str | None = None,
    asserted_publisher_date: str = "",
    asserted_effective_date: str = "",
    publisher_uri: str = "",
) -> FinalizeResult:
    cctx = ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id)
    require_case_capability(session, cctx, "source_write")
    us = session.query(UploadSession).filter_by(id=session_id, case_id=ctx.case_id).one_or_none()
    if us is None:
        raise DomainError("upload session not found")
    if _session_expired(us):
        raise IngestError("session_expired", "upload session expired; create a new session")
    # Idempotent repeat: return the recorded outcome without reprocessing.
    if us.status == "finalized" and us.result_source_id and us.result_version_id:
        job = (
            session.query(ProcessingJob)
            .filter_by(source_version_id=us.result_version_id)
            .order_by(ProcessingJob.created_at.desc())
            .first()
        )
        return FinalizeResult(
            us.result_source_id, us.result_version_id, "", False, job.id if job else "", "accepted"
        )
    if us.status != "bytes_received":
        raise IngestError("upload_incomplete", "no bytes received for session")
    try:
        content = store.get(us.staging_key)
    except StoreError as e:
        raise IngestError("store_failure", str(e)) from e

    limits = _limits()
    if len(content) > limits.max_bytes:
        return _reject(session, ctx, us, "oversized", f"{len(content)} bytes", store)

    digest = hashlib.sha256(content).hexdigest()
    sniffed = sniff(content)
    expected_category = CATEGORY_FOR_MIME[us.declared_mime]
    actual_category = sniffed.category
    if actual_category == "zip":
        if expected_category != "xlsx":
            return _reject(
                session,
                ctx,
                us,
                "mime_mismatch",
                "Archive is not the declared format.",
                store,
            )
        try:
            report = inspect_zip(
                content,
                limits.max_archive_entries,
                limits.max_archive_uncompressed,
                limits.max_archive_ratio,
                job_id=us.id,
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id or "",
            )
        except BoundaryError as error:
            raise IngestError(error.code) from None
        if not report.safe:
            return _reject(session, ctx, us, report.code, report.detail, store)
        actual_category = "xlsx"  # inspected zip that is a spreadsheet
    if actual_category != expected_category:
        return _reject(
            session,
            ctx,
            us,
            "mime_mismatch",
            f"declared {us.declared_mime} but detected {sniffed.detected_mime}",
            store,
        )
    if actual_category == "pdf":
        pdf = check_pdf(content)
        if not pdf.ok:
            return _reject(session, ctx, us, pdf.code, pdf.detail, store)

    try:
        verdict = scan_bytes(content, host=os.environ.get("CIVICTRACE_CLAMAV_HOST"))
    except BoundaryError as error:
        raise IngestError(error.code) from None
    if not verdict.clean:
        return _reject(session, ctx, us, "malware", verdict.detail, store)

    # Immutable original: conditional create; same bytes never stored twice.
    key = originals_key(digest)
    try:
        store.put_if_absent(key, content)
    except StoreError as e:
        raise IngestError("store_failure", str(e)) from e
    artifact = session.query(OriginalArtifact).filter_by(sha256=digest).one_or_none()
    if artifact is None:
        values = dict(
            id=new_id(),
            sha256=digest,
            size_bytes=len(content),
            detected_mime=sniffed.detected_mime,
            declared_mime=us.declared_mime,
            object_key=key,
            scan_status="clean",
            scan_provenance={"checker": verdict.checker, "detail": verdict.detail},
            created_at=utcnow(),
        )
        from civictrace.infrastructure.postgres_context import artifact_registration, is_postgres

        if is_postgres(session):
            artifact_id = artifact_registration(session, ctx, values)
            artifact = session.query(OriginalArtifact).filter_by(id=artifact_id).one()
        else:
            artifact = OriginalArtifact(**values)
            session.add(artifact)
            session.flush()

    # Duplicate behavior: same bytes in this case -> new Source record pointing at
    # the shared artifact + duplicate acquisition assertion (never a silent merge).
    prior_version = (
        session.query(SourceVersion)
        .filter_by(case_id=ctx.case_id, artifact_id=artifact.id)
        .order_by(SourceVersion.version_no.desc())
        .first()
    )
    duplicate = prior_version is not None
    source = Source(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        source_type=us.source_type,
        access_basis=us.access_basis,
        original_filename=us.filename,
        publisher_uri=publisher_uri,
        duplicate_of_artifact_id=artifact.id if duplicate else None,
        created_by=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(source)
    session.flush()
    version = SourceVersion(
        id=new_id(),
        source_id=source.id,
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        artifact_id=artifact.id,
        version_no=1,
        acquired_at=utcnow(),
        asserted_publisher_date=asserted_publisher_date,
        asserted_effective_date=asserted_effective_date,
        status="accepted",
        processing_status="pending",
    )
    session.add(version)
    invalidate_case(session, ctx, "case corpus acquired a new source version")
    session.flush()
    if duplicate and prior_version is not None:
        session.add(
            AcquisitionAssertion(
                id=new_id(),
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id or "",
                source_id=source.id,
                artifact_id=artifact.id,
                kind="duplicate_bytes",
                detail=f"same bytes as source {prior_version.source_id}",
                created_by=ctx.user_id,
                created_at=utcnow(),
            )
        )
    if supersedes_version_id:
        earlier = (
            session.query(SourceVersion)
            .filter_by(id=supersedes_version_id, case_id=ctx.case_id)
            .one_or_none()
        )
        if earlier is None:
            raise DomainError("superseded version not found in this case")
        session.add(
            SourceVersionLink(
                id=new_id(),
                workspace_id=ctx.workspace_id,
                earlier_version_id=earlier.id,
                later_version_id=version.id,
                kind="possible_successor",
                created_by=ctx.user_id,
                created_at=utcnow(),
            )
        )
        # Phase 7: a new version explicitly invalidates dependent control
        # decisions through dependency records — never a silent switch.
        from civictrace.application.control import invalidate_on_new_version

        invalidate_on_new_version(
            session,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            actor=ctx.user_id,
            new_version_id=version.id,
            earlier_version_id=earlier.id,
        )

    job = ProcessingJob(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        source_version_id=version.id,
        state="queued",
        idempotency_key=f"job:{version.id}",
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    bind_job_authority(session, ctx, job)
    session.add(job)
    session.flush()
    for stage in STAGE_PLAN:
        session.add(
            ProcessingStage(
                id=new_id(), job_id=job.id, name=stage, state="pending", updated_at=utcnow()
            )
        )
    us.status = "finalized"
    us.result_source_id = source.id
    us.result_version_id = version.id
    us.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "ingest.finalize",
        "source",
        source.id,
        processing_job_id=job.id,
        after={
            "sha256": digest,
            "duplicate_within_case": duplicate,
            "version": version.id,
            "job": job.id,
        },
        case_id=ctx.case_id,
    )
    command_commit(session)
    return FinalizeResult(
        source.id,
        version.id,
        digest,
        duplicate,
        job.id,
        "duplicate_accepted" if duplicate else "accepted",
    )


def _reject(
    session: Session,
    ctx: ActorContext,
    us: UploadSession,
    code: str,
    detail: str,
    store: ObjectStore,
) -> FinalizeResult:
    us.status = "failed"
    us.error_code = code
    us.updated_at = utcnow()
    session.add(
        QuarantineRecord(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            session_id=us.id,
            reason_code=code,
            detail=detail[:4000],
            staging_key=us.staging_key,
            created_at=utcnow(),
        )
    )
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "ingest.reject",
        "upload_session",
        us.id,
        after={"code": code, "detail": detail[:500]},
        case_id=ctx.case_id,
    )
    session.commit()
    raise IngestError(code, detail)


@guarded("source_write")
def retry_job(session: Session, ctx: ActorContext, job_id: str) -> ProcessingJob:
    cctx = ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id)
    require_case_capability(session, cctx, "source_write")
    job = session.query(ProcessingJob).filter_by(id=job_id, case_id=ctx.case_id).one_or_none()
    if job is None:
        raise DomainError("job not found")
    if job.state != "failed":
        raise IngestError("unsupported_type", f"only failed jobs retry (state={job.state})")
    if job.attempts >= job.max_attempts:
        raise IngestError("unsupported_type", "max attempts exhausted")
    if job.error_code not in RETRYABLE_ERRORS and job.error_code != "":
        raise IngestError("unsupported_type", f"error {job.error_code} is not retryable")
    bind_job_authority(session, ctx, job)
    job.state = "queued"
    job.lease_owner = ""
    job.lease_expires_at = None
    job.error_code = ""
    job.error_detail = ""
    job.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "job.retry",
        "processing_job",
        job.id,
        processing_job_id=job.id,
        case_id=ctx.case_id,
    )
    command_commit(session)
    return job


@guarded("source_write")
def cancel_job(session: Session, ctx: ActorContext, job_id: str) -> ProcessingJob:
    cctx = ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id)
    require_case_capability(session, cctx, "source_write")
    job = session.query(ProcessingJob).filter_by(id=job_id, case_id=ctx.case_id).one_or_none()
    if job is None:
        raise DomainError("job not found")
    if job.state not in ("queued", "running"):
        raise IngestError("unsupported_type", f"cannot cancel job in {job.state}")
    job.state = "canceled"  # committed outputs preserved; nothing deleted
    job.lease_owner = ""
    job.lease_expires_at = None
    job.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "job.cancel",
        "processing_job",
        job.id,
        case_id=ctx.case_id,
    )
    command_commit(session)
    return job


def recover_stale_leases(
    session: Session,
    now: datetime | None = None,
    *,
    operator: OperationsContext | MaintenanceService,
    limit: int = 20,
) -> int:
    """Atomically requeue expired running jobs; never overwrite a completed job."""
    require_operations(session, operator, "leases")
    if type(limit) is not int or not 1 <= limit <= 20:
        raise IntegrityError("invalid_batch", "Recovery batches must contain 1 to 20 jobs.", 422)
    from sqlalchemy import update

    from civictrace.infrastructure.postgres_context import control_session, is_postgres

    if is_postgres(session) and not session.info.get("ct_metadata"):
        with control_session(maintenance=True) as maintenance:
            return recover_stale_leases(
                maintenance, now, operator=MaintenanceService("leases"), limit=limit
            )
    moment = now or database_now(session)
    try:
        rows = session.execute(
            update(ProcessingJob)
            .where(
                ProcessingJob.state == "running",
                ProcessingJob.lease_expires_at < moment,
                ProcessingJob.id.in_(
                    session.query(ProcessingJob.id)
                    .filter(
                        ProcessingJob.state == "running", ProcessingJob.lease_expires_at < moment
                    )
                    .order_by(ProcessingJob.lease_expires_at, ProcessingJob.id)
                    .limit(limit)
                ),
            )
            .values(state="queued", lease_owner="", lease_expires_at=None, updated_at=moment)
            .returning(ProcessingJob.id)
        ).all()
        _rearm_job_events(session, [str(row[0]) for row in rows])
        session.commit()
        return len(rows)
    except Exception:
        session.rollback()
        raise


def _rearm_job_events(session: Session, job_ids: list[str]) -> None:
    if not job_ids:
        return
    from sqlalchemy import update

    from civictrace.infrastructure.models_identity import OutboxEvent

    session.execute(
        update(OutboxEvent)
        .where(
            OutboxEvent.payload["processing_job_id"].as_string().in_(job_ids),
            OutboxEvent.published_at.is_not(None),
        )
        .values(published_at=None)
    )


def recover_unstarted_deliveries(
    session: Session,
    *,
    operator: OperationsContext | MaintenanceService,
    now: datetime | None = None,
    force: bool = False,
    limit: int = 20,
) -> int:
    """Rearm acknowledged jobs still queued after broker loss/backlog, with backoff.

    Only new explicit job envelopes qualify. No legacy authority is manufactured.
    Delivery leases are tagged metadata on queued jobs; parser leases belong only
    to running jobs. Neither is a human evidence/review decision.
    """
    require_operations(session, operator, "outbox")
    if type(limit) is not int or not 1 <= limit <= 20:
        raise IntegrityError("invalid_batch", "Recovery batches must contain 1 to 20 jobs.", 422)
    from sqlalchemy import or_, update

    from civictrace.infrastructure.models_identity import OutboxEvent
    from civictrace.infrastructure.postgres_context import control_session, is_postgres

    if is_postgres(session) and not session.info.get("ct_metadata"):
        with control_session(maintenance=True) as maintenance:
            return recover_unstarted_deliveries(
                maintenance,
                operator=MaintenanceService("outbox"),
                now=now,
                force=force,
                limit=limit,
            )
    moment = now or database_now(session)
    sent = session.query(OutboxEvent.id).filter(
        OutboxEvent.payload["processing_job_id"].as_string() == ProcessingJob.id,
        OutboxEvent.published_at.is_not(None),
    )
    if not force:
        sent = sent.filter(OutboxEvent.published_at <= moment - timedelta(seconds=60))
    eligible = [ProcessingJob.state == "queued", sent.exists()]
    if not force:
        eligible.extend(
            [
                ProcessingJob.updated_at <= moment - timedelta(seconds=60),
                or_(
                    ProcessingJob.lease_expires_at.is_(None),
                    ProcessingJob.lease_expires_at <= moment,
                ),
            ]
        )
    try:
        rows = (
            session.query(ProcessingJob.id, ProcessingJob.lease_owner)
            .filter(*eligible)
            .order_by(ProcessingJob.updated_at, ProcessingJob.id)
            .with_for_update(skip_locked=True)
            .limit(limit)
            .all()
        )
        changed = []
        for identity, owner in rows:
            prior = re.fullmatch(r"delivery:([0-9]{1,2})", owner or "")
            attempt = min(20, int(prior[1]) + 1) if prior and not force else 1
            conditions = [ProcessingJob.id == identity, ProcessingJob.state == "queued"]
            if not force:
                conditions.append(
                    or_(
                        ProcessingJob.lease_expires_at.is_(None),
                        ProcessingJob.lease_expires_at <= moment,
                    )
                )
            updated = session.execute(
                update(ProcessingJob)
                .where(*conditions)
                .values(
                    lease_owner=f"delivery:{attempt}",
                    lease_expires_at=moment
                    + timedelta(seconds=min(900, 60 * 2 ** min(attempt - 1, 4))),
                    updated_at=moment,
                )
                .returning(ProcessingJob.id)
            ).all()
            if updated:
                changed.append(str(identity))
        _rearm_job_events(session, changed)
        session.commit()
        return len(changed)
    except Exception:
        session.rollback()
        raise delivery_unavailable() from None


def dispatch_pending_outbox(
    session: Session,
    publish: Publisher,
    *,
    operator: OperationsContext | MaintenanceService,
    limit: int = 20,
) -> int:
    """Bounded at-least-once publication; only an event-bound broker receipt acks it."""
    require_operations(session, operator, "outbox")
    if type(limit) is not int or not 1 <= limit <= 20:
        raise IntegrityError("invalid_batch", "Delivery batches must contain 1 to 20 events.", 422)
    from civictrace.infrastructure.models_identity import OutboxEvent
    from civictrace.infrastructure.postgres_context import control_session, is_postgres

    if is_postgres(session) and not session.info.get("ct_metadata"):
        with control_session(maintenance=True) as maintenance:
            return dispatch_pending_outbox(
                maintenance, publish, operator=MaintenanceService("outbox"), limit=limit
            )
    try:
        pending = (
            session.query(OutboxEvent)
            .filter(OutboxEvent.published_at.is_(None))
            .order_by(OutboxEvent.created_at, OutboxEvent.id)
            .with_for_update(skip_locked=True)
            .limit(limit)
            .all()
        )
        for row in pending:
            if not isinstance(row.payload, dict):
                raise IntegrityError(
                    "delivery_unconfirmed", "Invalid outbox envelope; work is retained.", 503
                )
            job_id = row.payload.get("processing_job_id")
            if "processing_job_id" in row.payload:
                parent = (
                    session.query(ProcessingJob.workspace_id, ProcessingJob.case_id)
                    .filter_by(id=job_id)
                    .one_or_none()
                )
                if parent != (row.payload.get("workspace_id"), row.payload.get("case_id")):
                    raise IntegrityError(
                        "delivery_unconfirmed", "Invalid job delivery scope; work is retained.", 503
                    )
            receipt = publish(row.id, row.aggregate, row.payload)
            if not acknowledged(receipt, row.id):
                raise IntegrityError(
                    "delivery_unconfirmed", "No broker acknowledgement; work is retained.", 503
                )
            row.published_at = database_now(session)
        session.commit()
        return len(pending)
    except IntegrityError:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise delivery_unavailable() from None


__all__ = ["JOB_STATES", "FinalizeResult", "IngestError"]
