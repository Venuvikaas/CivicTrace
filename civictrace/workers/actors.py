"""Job-ID-only processing actor; legacy unscoped payloads deliberately fail closed."""

from __future__ import annotations

from typing import Any

import dramatiq

from civictrace.application.job_execution import ProcessingService, execute_persisted_job
from civictrace.domain.identity import DomainError
from civictrace.infrastructure.storage import default_store
from civictrace.infrastructure.worker_db import worker_sessions


@dramatiq.actor(max_retries=2, time_limit=600_000)
def process_job(job_id: str) -> dict[str, Any]:
    """Queue supplies one job ID. Scope/actor/bytes come from server persistence."""
    with worker_sessions()() as session:
        run = execute_persisted_job(session, ProcessingService(), job_id, default_store())
        return {"job_id": job_id, "run_id": run.id, "state": run.state}


@dramatiq.actor(max_retries=0)
def process_ingest(job_id: str, content_b64: str, filename: str, mime: str) -> dict[str, Any]:
    raise DomainError("Legacy unscoped worker operation disabled; enqueue a persisted job ID")


@dramatiq.actor(max_retries=0)
def process_extract(source_id: str) -> dict[str, Any]:
    raise DomainError("Legacy unscoped worker operation disabled; enqueue a persisted job ID")


@dramatiq.actor(max_retries=0)
def process_ocr(source_id: str) -> dict[str, Any]:
    raise DomainError("Legacy unscoped worker operation disabled; enqueue a persisted job ID")


def register_actors(broker: Any) -> None:
    for actor in (process_job, process_ingest, process_extract, process_ocr):
        actor.broker = broker
        broker.declare_actor(actor)
