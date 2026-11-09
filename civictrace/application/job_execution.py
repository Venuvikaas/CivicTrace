"""Trusted processing-worker entry: persisted job scope, never queue-supplied identity."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext, require_case_capability
from civictrace.domain.identity import DomainError
from civictrace.infrastructure.auth_config import AuthConfigurationError, auth_settings
from civictrace.infrastructure.models_corpus import ProcessingJob, Source, SourceVersion
from civictrace.infrastructure.models_processing import ProcessingRun
from civictrace.infrastructure.storage import ObjectStore


@dataclass(frozen=True)
class ProcessingService:
    """Constructed by the trusted worker process, not decoded from a queue payload."""

    service_id: Literal["processing-worker"] = "processing-worker"


def _configuration() -> dict[str, str]:
    try:
        config = auth_settings()
    except AuthConfigurationError:
        raise DomainError("Worker identity configuration unavailable") from None
    return {
        "profile": config.profile,
        "mode": config.mode,
        "identity_authority": config.issuer if config.mode == "oidc" else "development-selection",
        "audience": config.audience if config.mode == "oidc" else "development-only",
    }


def bind_job_authority(session: Session, ctx: ActorContext, job: ProcessingJob) -> None:
    """Existing JSON column, only on an authenticated enqueue/retry command; no backfill."""
    require_case_capability(session, ctx, "source_write")
    if job.workspace_id != ctx.workspace_id or job.case_id != ctx.case_id:
        raise DomainError("job not found")
    job.progress = {
        **(job.progress if isinstance(job.progress, dict) else {}),
        "authorization": {
            "schema": "processing-authority-v1",
            "actor_id": ctx.user_id,
            "job_id": job.id,
            "workspace_id": job.workspace_id,
            "case_id": job.case_id,
            "source_version_id": job.source_version_id,
            **_configuration(),
        },
    }


def execute_persisted_job(
    session: Session, service: ProcessingService, job_id: str, store: ObjectStore
) -> ProcessingRun:
    if not isinstance(service, ProcessingService) or service.service_id != "processing-worker":
        raise DomainError("lacks processing service capability")
    from sqlalchemy import text

    from civictrace.infrastructure.postgres_context import control_session, is_postgres, set_scope

    if is_postgres(session):
        with control_session() as metadata:
            record = metadata.execute(
                text("SELECT ct_security.job_binding(:j)"), {"j": job_id}
            ).scalar_one_or_none()
        if not record or not isinstance(record.get("authorization"), dict):
            raise DomainError("job authority not found")
        set_scope(
            session,
            str(record["authorization"].get("actor_id", "")),
            record["workspace_id"],
            record["case_id"],
        )
    job = session.query(ProcessingJob).filter_by(id=job_id).one_or_none()
    if job is None:
        raise DomainError("job not found")
    authority = job.progress.get("authorization") if isinstance(job.progress, dict) else None
    expected = {
        "schema": "processing-authority-v1",
        "job_id": job.id,
        "workspace_id": job.workspace_id,
        "case_id": job.case_id,
        "source_version_id": job.source_version_id,
        **_configuration(),
    }
    if (
        not isinstance(authority, dict)
        or set(authority) != set(expected) | {"actor_id"}
        or any(authority.get(key) != value for key, value in expected.items())
        or not isinstance(authority.get("actor_id"), str)
        or not authority["actor_id"]
    ):
        raise DomainError(
            "Job lacks current server-bound execution authority; authorize a new retry"
        )
    version = (
        session.query(SourceVersion)
        .filter_by(id=job.source_version_id, workspace_id=job.workspace_id, case_id=job.case_id)
        .one_or_none()
    )
    source = (
        None
        if version is None
        else session.query(Source)
        .filter_by(id=version.source_id, workspace_id=job.workspace_id, case_id=job.case_id)
        .one_or_none()
    )
    if source is None:
        raise DomainError("job source identity not found")
    ctx = ActorContext(authority["actor_id"], job.workspace_id, job.case_id)
    require_case_capability(session, ctx, "source_write")
    from civictrace.application.processing import run_job

    previous = session.info.get("ct_execution_actor")
    if is_postgres(session):
        session.info["ct_execution_actor"] = ctx.user_id
    try:
        return run_job(session, ctx, job.id, store)
    finally:
        if previous is None:
            session.info.pop("ct_execution_actor", None)
            if not session.info.get("ct_request_actor"):
                session.info.pop("ct_scope", None)
        else:
            session.info["ct_execution_actor"] = previous
