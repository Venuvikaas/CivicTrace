"""Delivery acknowledgement and crash recovery on independent real DB sessions."""

from __future__ import annotations

import copy
import os
from datetime import UTC, timedelta
from pathlib import Path

import pymupdf
import pytest

from civictrace.application import ingest, processing
from civictrace.application.delivery import DeliveryReceipt, database_now
from civictrace.application.operations import MaintenanceService
from civictrace.domain.identity import utcnow
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.models_corpus import ProcessingJob
from civictrace.infrastructure.models_identity import OutboxEvent
from civictrace.infrastructure.models_processing import Page
from civictrace.infrastructure.processing_contract import BoundaryError
from civictrace.infrastructure.storage import FilesystemObjectStore
from scripts.disposable_postgres import load_state, role_url
from tests.test_command_transactions import database as shared_database
from tests.test_command_transactions import world as shared_world

database = shared_database
world = shared_world


@pytest.fixture(autouse=True)
def maintenance_role(database, monkeypatch):
    if database["backend"] == "postgres":
        state = copy.deepcopy(load_state(Path(os.environ["CIVICTRACE_POSTGRES_TEST_STATE"])))
        state["database"] = database["owner"].url.database
        assert state["database"].startswith("ct_test_")
        monkeypatch.setenv(
            "CIVICTRACE_MAINTENANCE_DATABASE_URL",
            role_url(state, "ct_maintenance").render_as_string(hide_password=False),
        )


@pytest.fixture
def queued(world, tmp_path):
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((60, 80), "CivicTrace disposable delivery fixture")
        content = document.tobytes()
    store = FilesystemObjectStore(tmp_path / "queue-store")
    with world["connect"]() as session:
        upload = ingest.create_upload_session(
            session,
            world["ctx"],
            filename="queue-fixture.pdf",
            declared_mime="application/pdf",
            declared_size=len(content),
            source_type="uploaded",
            access_basis="synthetic test",
            idempotency_key="queue-fixture",
        )
        ingest.store_session_bytes(session, world["ctx"], upload.id, content, store)
        result = ingest.finalize_upload(session, world["ctx"], upload.id, store)
    return {**world, "job": result.job_id, "store": store}


def test_noop_publisher_cannot_acknowledge_delivery(queued):
    with queued["connect"]() as session:
        before = session.query(OutboxEvent).filter(OutboxEvent.published_at.is_not(None)).count()
        with pytest.raises(IntegrityError) as failure:
            ingest.dispatch_pending_outbox(
                session, lambda *_: None, operator=MaintenanceService("outbox")
            )
        assert failure.value.code == "delivery_unconfirmed"
        session.commit()
    with queued["connect"]() as session:
        assert (
            session.query(OutboxEvent).filter(OutboxEvent.published_at.is_not(None)).count()
            == before
        )


def test_worker_crash_leaves_an_expiring_generation_lease(queued, monkeypatch):
    def crash(*args, **kwargs):
        raise SystemExit("simulated worker exit after prepare")

    monkeypatch.setattr(processing, "invoke", crash)
    with queued["connect"]() as session:
        with pytest.raises(SystemExit, match="simulated worker exit"):
            processing.run_job(session, queued["ctx"], queued["job"], queued["store"])
    with queued["connect"]() as session:
        job = session.get(ProcessingJob, queued["job"])
        assert job.state == "running"
        assert job.lease_owner
        assert job.lease_expires_at is not None
        instant = job.lease_expires_at
        instant = instant.replace(tzinfo=UTC) if instant.tzinfo is None else instant.astimezone(UTC)
        assert utcnow() < instant <= utcnow() + timedelta(minutes=2)


def accept_all(world):
    receipts = []

    def accept(event_id, aggregate, payload):
        receipts.append((event_id, aggregate, payload))
        return DeliveryReceipt(event_id, "controlled-broker-" + str(len(receipts)))

    with world["connect"]() as session:
        for _ in range(100):
            if (
                ingest.dispatch_pending_outbox(
                    session, accept, operator=MaintenanceService("outbox")
                )
                == 0
            ):
                break
        else:
            raise AssertionError("Controlled outbox drain exceeded its bound")
    return receipts


def job_events(session, world):
    return (
        session.query(OutboxEvent)
        .filter(OutboxEvent.payload["processing_job_id"].as_string() == world["job"])
        .all()
    )


def test_job_envelope_and_acknowledged_publication_are_bound(queued):
    receipts = accept_all(queued)
    matches = [row for row in receipts if row[2].get("processing_job_id") == queued["job"]]
    assert len(matches) == 1
    assert matches[0][2]["workspace_id"] == queued["workspace"]
    assert matches[0][2]["case_id"] == queued["case"]
    with queued["connect"]() as session:
        assert all(row.published_at is not None for row in job_events(session, queued))


@pytest.mark.parametrize("kind", ["wrong_event", "empty_message"])
def test_invalid_receipts_cannot_make_delivery_durable(queued, kind):
    def invalid(event_id, aggregate, payload):
        return DeliveryReceipt(
            "other-event" if kind == "wrong_event" else event_id,
            "" if kind == "empty_message" else "accepted",
        )

    with queued["connect"]() as session:
        before = [(row.id, row.published_at) for row in job_events(session, queued)]
        with pytest.raises(IntegrityError) as error:
            ingest.dispatch_pending_outbox(session, invalid, operator=MaintenanceService("outbox"))
        assert error.value.code == "delivery_unconfirmed"
        session.commit()
    with queued["connect"]() as session:
        assert [(row.id, row.published_at) for row in job_events(session, queued)] == before


def test_outage_after_acknowledgement_leaves_the_batch_retryable(queued):
    calls = []

    def unavailable(event_id, aggregate, payload):
        calls.append(event_id)
        if len(calls) == 2:
            raise ConnectionError("synthetic-broker-password-must-not-echo")
        return DeliveryReceipt(event_id, "controlled-ack")

    with queued["connect"]() as session:
        with pytest.raises(IntegrityError) as error:
            ingest.dispatch_pending_outbox(
                session, unavailable, operator=MaintenanceService("outbox")
            )
        assert error.value.code == "broker_unavailable"
        assert "synthetic-broker-password" not in str(error.value)
        session.commit()
    # Unknown acknowledgement/commit windows can duplicate a delivery, never lose it.
    retried = accept_all(queued)
    assert calls[0] in {row[0] for row in retried}


def test_acknowledged_but_unstarted_job_is_rearmed_with_backoff(queued):
    accept_all(queued)
    with queued["connect"]() as session:
        now = database_now(session) + timedelta(minutes=2)
        assert (
            ingest.recover_unstarted_deliveries(
                session, operator=MaintenanceService("outbox"), now=now
            )
            >= 1
        )
    with queued["connect"]() as session:
        job = session.get(ProcessingJob, queued["job"])
        assert job.state == "queued" and job.attempts == 0
        assert job.lease_owner == "delivery:1"
        assert all(row.published_at is None for row in job_events(session, queued))
    accept_all(queued)
    with queued["connect"]() as session:
        ingest.recover_unstarted_deliveries(session, operator=MaintenanceService("outbox"), now=now)
    with queued["connect"]() as session:
        assert session.get(ProcessingJob, queued["job"]).lease_owner == "delivery:1"
        assert all(row.published_at is not None for row in job_events(session, queued))


def test_expired_parser_cannot_overwrite_requeued_state_with_its_failure(queued, monkeypatch):
    accept_all(queued)

    def expire_then_fail(*args, **kwargs):
        with queued["connect"]() as check:
            deadline = check.get(ProcessingJob, queued["job"]).lease_expires_at
        with queued["connect"]() as recovery:
            assert (
                ingest.recover_stale_leases(
                    recovery, deadline + timedelta(seconds=1), operator=MaintenanceService("leases")
                )
                >= 1
            )
        raise BoundaryError("sandbox_timeout")

    monkeypatch.setattr(processing, "invoke", expire_then_fail)
    with queued["connect"]() as session:
        with pytest.raises(processing.ProcessingError) as error:
            processing.run_job(session, queued["ctx"], queued["job"], queued["store"])
        assert error.value.code == "sandbox_stale_result"
    with queued["connect"]() as session:
        job = session.get(ProcessingJob, queued["job"])
        assert job.state == "queued" and job.lease_expires_at is None
        assert session.query(Page).filter_by(source_version_id=job.source_version_id).count() == 0
        assert all(row.published_at is None for row in job_events(session, queued))


def test_duplicate_job_messages_do_not_duplicate_imported_pages(queued, monkeypatch):
    import importlib

    import dramatiq
    from dramatiq.brokers.stub import StubBroker

    from civictrace.infrastructure.models_processing import ProcessingRun

    dramatiq.set_broker(StubBroker())
    actors = importlib.import_module("civictrace.workers.actors")
    monkeypatch.setattr(actors, "worker_sessions", lambda: queued["factory"])
    monkeypatch.setattr(actors, "default_store", lambda: queued["store"])
    first = actors.process_job.fn(queued["job"])
    with queued["connect"]() as session:
        job = session.get(ProcessingJob, queued["job"])
        pages = session.query(Page).filter_by(source_version_id=job.source_version_id).count()
        assert pages > 0 and job.state in {"succeeded", "partial"}
        assert job.lease_owner == "" and job.lease_expires_at is None
    second = actors.process_job.fn(queued["job"])
    assert second["run_id"] == first["run_id"]
    with queued["connect"]() as session:
        job = session.get(ProcessingJob, queued["job"])
        assert (
            session.query(Page).filter_by(source_version_id=job.source_version_id).count() == pages
        )
        assert session.query(ProcessingRun).filter_by(job_id=job.id).count() == 1


def test_force_recovery_rearms_a_queued_job_without_changing_its_authority(queued):
    accept_all(queued)
    with queued["connect"]() as session:
        job = session.get(ProcessingJob, queued["job"])
        authority = copy.deepcopy(job.progress["authorization"])
        ingest.recover_unstarted_deliveries(
            session, operator=MaintenanceService("outbox"), force=True
        )
    with queued["connect"]() as session:
        job = session.get(ProcessingJob, queued["job"])
        assert job.state == "queued" and job.attempts == 0
        assert job.progress["authorization"] == authority
        assert all(row.published_at is None for row in job_events(session, queued))


def test_cancellation_wins_against_an_expired_lease_sweeper(queued, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event, current_thread

    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    def crash(*args, **kwargs):
        raise SystemExit("controlled exit")

    monkeypatch.setattr(processing, "invoke", crash)
    with queued["connect"]() as session:
        with pytest.raises(SystemExit):
            processing.run_job(session, queued["ctx"], queued["job"], queued["store"])
    with queued["connect"]() as session:
        deadline = session.get(ProcessingJob, queued["job"]).lease_expires_at
    cancel_flushed, release_cancel, recovery_reached = Event(), Event(), Event()
    commit = ingest.command_commit

    def hold_commit(session):
        cancel_flushed.set()  # cancel_job has flushed both state and its audit.
        assert release_cancel.wait(15), "Cancellation release was not signaled"
        commit(session)

    def observe(connection, cursor, statement, parameters, context, many):
        if current_thread().name.startswith("queue-recovery") and statement.upper().startswith(
            "UPDATE PROCESSING_JOBS"
        ):
            recovery_reached.set()

    def cancel():
        with queued["connect"]() as session:
            ingest.cancel_job(session, queued["ctx"], queued["job"])

    def recover():
        with queued["connect"]() as session:
            return ingest.recover_stale_leases(
                session, deadline + timedelta(seconds=1), operator=MaintenanceService("leases")
            )

    monkeypatch.setattr(ingest, "command_commit", hold_commit)
    event.listen(Engine, "before_cursor_execute", observe)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="queue-cancel") as canceller:
            canceled = canceller.submit(cancel)
            try:
                assert cancel_flushed.wait(15), "Cancellation never acquired the job row"
                with ThreadPoolExecutor(
                    max_workers=1, thread_name_prefix="queue-recovery"
                ) as sweep:
                    recovered = sweep.submit(recover)
                    try:
                        assert recovery_reached.wait(15), "Recovery never reached its DB update"
                    finally:
                        release_cancel.set()
                    canceled.result(timeout=15)
                    assert recovered.result(timeout=15) == 0
            finally:
                release_cancel.set()
    finally:
        event.remove(Engine, "before_cursor_execute", observe)
    with queued["connect"]() as session:
        job = session.get(ProcessingJob, queued["job"])
        assert job.state == "canceled" and job.lease_expires_at is None


def test_redelivery_backoff_is_bounded_without_spending_native_attempts(queued):
    accept_all(queued)
    with queued["connect"]() as session:
        moment = database_now(session) + timedelta(minutes=2)
    for attempt, seconds in enumerate([60, 120, 240, 480, 900, 900], 1):
        with queued["connect"]() as session:
            ingest.recover_unstarted_deliveries(
                session, operator=MaintenanceService("outbox"), now=moment
            )
        with queued["connect"]() as session:
            job = session.get(ProcessingJob, queued["job"])
            expiry = job.lease_expires_at
            expiry = expiry.replace(tzinfo=UTC) if expiry.tzinfo is None else expiry
            assert job.lease_owner == f"delivery:{attempt}"
            assert expiry == moment + timedelta(seconds=seconds)
            assert job.attempts == 0 and job.state == "queued"
        accept_all(queued)
        moment = expiry + timedelta(seconds=1)


def test_foreign_job_scope_cannot_be_published(queued):
    from sqlalchemy.orm import Session

    # Only the disposable DB owner corrupts this envelope. Runtime cannot edit
    # outbox payloads; the dispatcher must still reject a malformed scope.
    with Session(queued["owner"]) as owner:
        row = job_events(owner, queued)[0]
        row.payload = {**row.payload, "case_id": "foreign-case"}
        owner.commit()
    published = []

    def acknowledge(event_id, aggregate, payload):
        published.append(payload)
        return DeliveryReceipt(event_id, "controlled-ack")

    with queued["connect"]() as session:
        with pytest.raises(IntegrityError) as error:
            for _ in range(100):
                ingest.dispatch_pending_outbox(
                    session, acknowledge, operator=MaintenanceService("outbox")
                )
        assert error.value.code == "delivery_unconfirmed"
    assert not any(item.get("processing_job_id") == queued["job"] for item in published)
    # Restore only our disposable corruption so later shared-DB tests can drain.
    with Session(queued["owner"]) as owner:
        row = job_events(owner, queued)[0]
        row.payload = {**row.payload, "case_id": queued["case"]}
        owner.commit()


def test_repeated_worker_crashes_cannot_expand_the_native_attempt_budget(queued, monkeypatch):
    from civictrace.infrastructure.models_identity import AuditEvent
    from civictrace.infrastructure.models_processing import ProcessingRun

    calls = []

    def crash(*args, **kwargs):
        calls.append(True)
        raise SystemExit("controlled crash")

    monkeypatch.setattr(processing, "invoke", crash)
    with queued["connect"]() as session:
        maximum = session.get(ProcessingJob, queued["job"]).max_attempts
    for _ in range(maximum):
        with queued["connect"]() as session:
            with pytest.raises(SystemExit):
                processing.run_job(session, queued["ctx"], queued["job"], queued["store"])
        with queued["connect"]() as session:
            deadline = session.get(ProcessingJob, queued["job"]).lease_expires_at
        with queued["connect"]() as session:
            ingest.recover_stale_leases(
                session, deadline + timedelta(seconds=1), operator=MaintenanceService("leases")
            )
    for _ in range(2):
        with queued["connect"]() as session:
            with pytest.raises(processing.ProcessingError) as error:
                processing.run_job(session, queued["ctx"], queued["job"], queued["store"])
            assert error.value.code == "processing_attempts_exhausted"
    with queued["connect"]() as session:
        job = session.get(ProcessingJob, queued["job"])
        assert job.state == "failed" and job.attempts == maximum == len(calls)
        assert job.lease_owner == "" and job.lease_expires_at is None
        assert session.query(ProcessingRun).filter_by(job_id=job.id).count() == maximum
        assert (
            session.query(AuditEvent)
            .filter_by(object_id=job.id, action="processing.attempts_exhausted")
            .count()
            == 1
        )
        latest = session.query(ProcessingRun).filter_by(job_id=job.id).first()
        with pytest.raises(processing.ProcessingError) as error:
            processing.retry_run(session, queued["ctx"], latest.id)
        assert error.value.code == "processing_attempts_exhausted"


def test_retry_cannot_replace_an_active_generation_and_cancel_clears_lease(queued, monkeypatch):
    from civictrace.infrastructure.models_processing import ProcessingRun

    def crash(*args, **kwargs):
        raise SystemExit("controlled exit")

    monkeypatch.setattr(processing, "invoke", crash)
    with queued["connect"]() as session:
        with pytest.raises(SystemExit):
            processing.run_job(session, queued["ctx"], queued["job"], queued["store"])
    with queued["connect"]() as session:
        active = session.query(ProcessingRun).filter_by(job_id=queued["job"]).one()
        run_id = active.id
        with pytest.raises(processing.ProcessingError) as error:
            processing.retry_run(session, queued["ctx"], run_id)
        assert error.value.code == "processing_in_progress"
    with queued["connect"]() as session:
        assert session.get(ProcessingJob, queued["job"]).lease_owner == run_id
        processing.cancel_run(session, queued["ctx"], run_id)
    with queued["connect"]() as session:
        job = session.get(ProcessingJob, queued["job"])
        assert job.state == "canceled" and job.lease_owner == "" and job.lease_expires_at is None


def test_dispatcher_uses_its_own_database_role_without_running_parsers(queued, monkeypatch):
    from sqlalchemy import text

    from civictrace.workers.dispatcher import dispatch_once, maintenance_database

    monkeypatch.delenv("CIVICTRACE_AUTH_DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    if queued["backend"] == "postgres":
        monkeypatch.setenv("CIVICTRACE_ENV", "production")
    else:
        monkeypatch.setenv("CIVICTRACE_ENV", "test")
        monkeypatch.delenv("CIVICTRACE_MAINTENANCE_DATABASE_URL", raising=False)
        monkeypatch.setenv("DATABASE_URL", str(queued["owner"].url))
    published = []

    def acknowledge(event_id, aggregate, payload):
        published.append(event_id)
        return DeliveryReceipt(event_id, "controlled-ack")

    def forbidden(*args, **kwargs):
        raise AssertionError("Dispatcher must not execute a parser")

    monkeypatch.setattr(processing, "invoke", forbidden)
    with maintenance_database() as session:
        if queued["backend"] == "postgres":
            assert session.execute(text("SELECT current_user")).scalar_one() == "ct_maintenance"
        result = dispatch_once(session, acknowledge)
    assert result["published"] == len(published) <= 20
