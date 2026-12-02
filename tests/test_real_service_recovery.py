"""Actual loopback Redis, restricted PostgreSQL and separate worker/dispatcher processes.

All data is synthetic. No broker stub or unconfined parser accepts this gate.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import secrets
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pymupdf
import pytest
from psycopg import sql
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from civictrace.application import cases, ingest, processing
from civictrace.application.authz import ActorContext
from civictrace.application.operations import MaintenanceService
from civictrace.domain.audit import verify_chain
from civictrace.domain.corpus import originals_key
from civictrace.domain.identity import CaseScope
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.db import session_factory
from civictrace.infrastructure.delivery_broker import queue_publisher
from civictrace.infrastructure.models_corpus import OriginalArtifact, ProcessingJob, SourceVersion
from civictrace.infrastructure.models_identity import OutboxEvent, User
from civictrace.infrastructure.models_processing import DerivedRepresentation, Page, ProcessingRun
from civictrace.infrastructure.postgres_context import _control_engine, set_scope
from civictrace.infrastructure.storage import FilesystemObjectStore
from scripts.disposable_postgres import guarded_admin, load_state, role_url
from scripts.disposable_services import action, load
from scripts.migrate_postgres import migrate
from tests.test_audit_integrity import events as audit_events
from tests.test_linux_processing_isolation import actual_linux_runtime  # noqa:F401

pytestmark = pytest.mark.integration


def wait_for(predicate, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = predicate()
        except RedisConnectionError:
            result = None
        if result:
            return result
        time.sleep(0.1)
    raise AssertionError("Owned real-service condition did not complete before its deadline")


@pytest.fixture
def live(tmp_path, monkeypatch):
    supplied = os.environ.get("CIVICTRACE_SERVICE_TEST_STATE")
    assert supplied, "Run scripts/verify_service_recovery.py with owned fixture state"
    service_path = Path(supplied)
    services = load(service_path)
    action(service_path, "redis", "start")
    state = copy.deepcopy(load_state(Path(services["postgres_state"])))
    with guarded_admin(state) as admin:
        state["database"] = "ct_test_" + secrets.token_hex(8)
        admin.execute(
            sql.SQL("CREATE DATABASE {} OWNER ct_owner").format(sql.Identifier(state["database"]))
        )
    statefile = Path(state["root"]) / (state["database"] + "-live.json")
    statefile.write_text(json.dumps(state), encoding="utf-8")
    statefile.chmod(0o600)
    assert len(migrate(statefile, True)["executed"]) == 17
    urls = {
        r: role_url(state, r).render_as_string(hide_password=False)
        for r in ("ct_runtime", "ct_identity", "ct_maintenance")
    }
    for name, value in {
        "CIVICTRACE_ENV": "test",
        "AUTH_MODE": "fake",
        "CIVICTRACE_PROCESSING_ISOLATION": "strict",
        "DATABASE_URL": urls["ct_runtime"],
        "CIVICTRACE_AUTH_DATABASE_URL": urls["ct_identity"],
        "CIVICTRACE_MAINTENANCE_DATABASE_URL": urls["ct_maintenance"],
        "REDIS_URL": services["redis_url"],
        "CIVICTRACE_STORE_PATH": str(tmp_path / "store"),
    }.items():
        monkeypatch.setenv(name, value)
    for name in ("CIVICTRACE_UNSAFE_PROCESSING_ACK", "CIVICTRACE_PROCESSING_FIXTURE_SHA256"):
        monkeypatch.delenv(name, raising=False)
    client = Redis.from_url(services["redis_url"], socket_connect_timeout=2, socket_timeout=3)
    wait_for(lambda: client.ping(), timeout=15)
    # The ownership/loopback/image guard above proves this is the new private broker.
    client.flushdb()
    owner = create_engine(
        role_url(state, "ct_migrator"), connect_args={"options": "-c role=ct_owner"}
    )
    factory = session_factory(urls["ct_runtime"])
    actor, target = str(uuid4()), str(uuid4())
    with Session(owner) as session:
        session.add_all(
            [User(id=x, issuer="live-service-fixture", subject=x) for x in (actor, target)]
        )
        session.commit()
    with factory() as session:
        session.info["ct_request_actor"] = actor
        set_scope(session, actor)
        workspace = cases.create_workspace(session, actor, "Synthetic live-service drill")
        wid = workspace.id
        case = cases.create_case(session, ActorContext(actor, wid), CaseScope(title="Live broker"))
        cid = case.id
        cases.set_membership(
            session, ActorContext(actor, wid, cid), cid, target, "investigator", "active"
        )
    ctx = ActorContext(actor, wid, cid)

    @contextmanager
    def connect(user=actor):
        with factory() as session:
            session.info["ct_request_actor"] = user
            set_scope(session, user, wid, cid)
            yield session

    processes = []

    def start(module, code=None, maintenance=False):
        base = {
            "PATH",
            "HOME",
            "LANG",
            "LC_ALL",
            "XDG_RUNTIME_DIR",
            "XDG_CONFIG_HOME",
            "XDG_DATA_HOME",
            "CIVICTRACE_ENV",
            "AUTH_MODE",
            "REDIS_URL",
        }
        service = (
            {"CIVICTRACE_MAINTENANCE_DATABASE_URL"}
            if maintenance
            else {
                "DATABASE_URL",
                "CIVICTRACE_AUTH_DATABASE_URL",
                "CIVICTRACE_STORE_PATH",
                "CIVICTRACE_PROCESSING_IMAGE",
                "CIVICTRACE_PROCESSING_ISOLATION",
            }
        )
        environment = {key: os.environ[key] for key in base | service if key in os.environ}
        credentials = {
            "DATABASE_URL",
            "CIVICTRACE_AUTH_DATABASE_URL",
            "CIVICTRACE_MAINTENANCE_DATABASE_URL",
        }
        expected = (
            {"CIVICTRACE_MAINTENANCE_DATABASE_URL"}
            if maintenance
            else {"DATABASE_URL", "CIVICTRACE_AUTH_DATABASE_URL"}
        )
        assert set(environment) & credentials == expected
        assert "CIVICTRACE_SERVICE_TEST_STATE" not in environment
        (tmp_path / f"process-{len(processes)}-environment-keys.json").write_text(
            json.dumps(sorted(environment)), encoding="utf-8"
        )
        argv = [sys.executable, "-B", "-c", code] if code else [sys.executable, "-B", "-m", module]
        log = tmp_path / f"process-{len(processes)}.log"
        handle = log.open("wb")
        process = subprocess.Popen(  # noqa:S603 -- fixed local worker/fault code, secrets only in env
            argv,
            env=environment,
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
        processes.append((process, handle, log))
        return process, log

    store = FilesystemObjectStore(tmp_path / "store")
    result = {
        "services": services,
        "service_path": service_path,
        "state": state,
        "factory": factory,
        "owner": owner,
        "connect": connect,
        "ctx": ctx,
        "client": client,
        "start": start,
        "store": store,
        "tmp": tmp_path,
        "processes": processes,
        "actor": actor,
        "target": target,
        "workspace": wid,
        "case": cid,
    }
    try:
        yield result
    finally:
        for process, handle, _ in reversed(processes):
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=5)
            handle.close()
        # Restore only this fixture's broker if an outage assertion failed.
        action(service_path, "redis", "start")
        wait_for(lambda: client.ping(), timeout=15)
        client.close()
        with Session(owner) as check:
            ok, detail = verify_chain(audit_events(check, result), wid, require_context=True)
            (tmp_path / "audit-check.json").write_text(
                json.dumps({"ok": ok, "detail": detail}), encoding="utf-8"
            )
            assert ok, detail
        factory.kw["bind"].dispose()
        owner.dispose()
        for role in ("ct_identity", "ct_maintenance"):
            _control_engine(urls[role], role).dispose()
        _control_engine.cache_clear()


def queue(live, content=None):
    if content is None:
        with pymupdf.open() as document:
            document.new_page().insert_text((60, 80), "Synthetic live Redis delivery")
            content = document.tobytes()
    with live["connect"]() as session:
        upload = ingest.create_upload_session(
            session,
            live["ctx"],
            filename="live.pdf",
            declared_mime="application/pdf",
            declared_size=len(content),
            source_type="uploaded",
            access_basis="synthetic fixture",
            idempotency_key=secrets.token_hex(8),
        )
        ingest.store_session_bytes(session, live["ctx"], upload.id, content, live["store"])
        result = ingest.finalize_upload(session, live["ctx"], upload.id, live["store"])
    live.update(job=result.job_id, content=content, version=result.version_id)
    return result.job_id


def dispatch(live):
    from civictrace.workers.dispatcher import maintenance_database

    published = 0
    with maintenance_database() as session:
        for _ in range(30):
            count = ingest.dispatch_pending_outbox(
                session, queue_publisher(), operator=MaintenanceService("outbox")
            )
            published += count
            if not count:
                return published
    raise AssertionError("Private outbox did not drain within its bound")


def job_state(live):
    with Session(live["owner"]) as session:
        job = session.get(ProcessingJob, live["job"])
        return {
            "state": job.state,
            "attempts": job.attempts,
            "error": job.error_code,
            "updated_at": job.updated_at,
            "lease_owner": job.lease_owner,
            "lease_expires_at": job.lease_expires_at,
        }


def completed(live, attempts=1):
    wait_for(lambda: job_state(live)["state"] in {"succeeded", "partial"})
    with Session(live["owner"]) as session:
        assert session.query(Page).filter_by(source_version_id=live["version"]).count() == 1
        derivatives = (
            session.query(DerivedRepresentation).filter_by(source_version_id=live["version"]).all()
        )
        assert len(derivatives) == 2
        assert all(
            x.processor_versions["image"] == os.environ["CIVICTRACE_PROCESSING_IMAGE"]
            for x in derivatives
        )
        assert session.get(ProcessingJob, live["job"]).attempts == attempts
    with live["connect"]() as session:
        version = session.get(SourceVersion, live["version"])
        artifact = session.get(OriginalArtifact, version.artifact_id)
        original = live["store"].get(artifact.object_key)
    assert hashlib.sha256(original).hexdigest() == hashlib.sha256(live["content"]).hexdigest()


def test_actual_delivery_and_duplicate_message_import_once(live):
    queue(live)
    assert dispatch(live) > 0
    process, log = live["start"]("civictrace.workers.main")
    wait_for(lambda: "[worker] started" in log.read_text(encoding="utf-8"))
    completed(live)
    publisher = queue_publisher()
    for _ in range(3):
        publisher(str(uuid4()), "processing_job", {"processing_job_id": live["job"]})
    time.sleep(2)
    completed(live)
    assert process.poll() is None
    with Session(live["owner"]) as session:
        assert session.query(ProcessingRun).filter_by(job_id=live["job"]).count() == 1


def test_real_broker_outage_retains_sql_outbox_and_recovers(live):
    queue(live)
    with Session(live["owner"]) as session:
        before = session.query(OutboxEvent).filter(OutboxEvent.published_at.is_not(None)).count()
    action(live["service_path"], "redis", "stop")
    with pytest.raises(IntegrityError) as failure:
        dispatch(live)
    assert failure.value.code == "broker_unavailable"
    with Session(live["owner"]) as session:
        assert (
            session.query(OutboxEvent).filter(OutboxEvent.published_at.is_not(None)).count()
            == before
        )
    action(live["service_path"], "redis", "start")
    wait_for(lambda: live["client"].ping())
    dispatcher, _ = live["start"]("civictrace.workers.dispatcher", maintenance=True)
    worker, _ = live["start"]("civictrace.workers.main")
    completed(live)
    assert dispatcher.poll() is None and worker.poll() is None


def test_real_ack_then_dispatcher_process_death_rolls_back_sql(live):
    queue(live)
    code = """
import os
from civictrace.application.ingest import dispatch_pending_outbox
from civictrace.application.operations import MaintenanceService
from civictrace.infrastructure.delivery_broker import queue_publisher
from civictrace.workers.dispatcher import maintenance_database
real = queue_publisher()
def publish(event, aggregate, payload):
    receipt = real(event, aggregate, payload)
    if payload.get('processing_job_id'):
        os._exit(73)
    return receipt
with maintenance_database() as session:
    dispatch_pending_outbox(session, publish, operator=MaintenanceService('outbox'))
"""
    process, _ = live["start"]("", code=code, maintenance=True)
    assert process.wait(timeout=15) == 73
    with Session(live["owner"]) as session:
        pending = (
            session.query(OutboxEvent)
            .filter(OutboxEvent.payload["processing_job_id"].as_string() == live["job"])
            .one()
        )
        assert pending.published_at is None
    assert live["client"].dbsize() > 0
    dispatch(live)
    live["start"]("civictrace.workers.main")
    completed(live)


def assert_original(live):
    digest = hashlib.sha256(live["content"]).hexdigest()
    assert hashlib.sha256(live["store"].get(originals_key(digest))).hexdigest() == digest


def test_real_redis_loss_rearmed_by_dispatcher_after_sixty_seconds(live):
    queue(live)
    dispatch(live)
    with Session(live["owner"]) as session:
        published = (
            session.query(OutboxEvent)
            .filter(OutboxEvent.payload["processing_job_id"].as_string() == live["job"])
            .one()
            .published_at
        )
    load(
        live["service_path"]
    )  # Ownership and endpoint rechecked immediately before intentional loss.
    live["client"].flushdb()
    dispatcher, _ = live["start"]("civictrace.workers.dispatcher", maintenance=True)
    started = time.monotonic()
    time.sleep(3)
    assert job_state(live)["lease_owner"] == "" and job_state(live)["attempts"] == 0
    recovered = wait_for(
        lambda: row if (row := job_state(live))["lease_owner"] == "delivery:1" else None, timeout=90
    )
    assert (recovered["updated_at"] - published).total_seconds() >= 60
    (live["tmp"] / "redelivery-timing.json").write_text(
        json.dumps(
            {
                "actual_wait_seconds": time.monotonic() - started,
                "sql_delay_seconds": (recovered["updated_at"] - published).total_seconds(),
            }
        ),
        encoding="utf-8",
    )
    worker, _ = live["start"]("civictrace.workers.main")
    completed(live)
    assert worker.poll() is None and dispatcher.poll() is None


def test_real_worker_death_after_prepare_recovered_after_eighty_second_lease(live):
    queue(live)
    dispatch(live)
    code = """
import os,runpy
from civictrace.application import processing
def die_after_prepare(*args, **kwargs):
    os._exit(72)
processing.invoke = die_after_prepare
runpy.run_module('civictrace.workers.main', run_name='__main__')
"""
    crashed, _ = live["start"]("", code=code)
    assert crashed.wait(timeout=20) == 72
    before = job_state(live)
    assert before["state"] == "running" and before["attempts"] == 1 and before["lease_owner"]
    deadline = before["lease_expires_at"]
    dispatcher, _ = live["start"]("civictrace.workers.dispatcher", maintenance=True)
    started = time.monotonic()
    recovered = wait_for(
        lambda: row if (row := job_state(live))["state"] == "queued" else None, timeout=110
    )
    assert recovered["updated_at"] > deadline and recovered["attempts"] == 1
    (live["tmp"] / "lease-timing.json").write_text(
        json.dumps(
            {
                "actual_wait_seconds": time.monotonic() - started,
                "recovery_after_expiry_seconds": (
                    recovered["updated_at"] - deadline
                ).total_seconds(),
            }
        ),
        encoding="utf-8",
    )
    worker, _ = live["start"]("civictrace.workers.main")
    completed(live, attempts=2)
    assert dispatcher.poll() is None and worker.poll() is None
    with Session(live["owner"]) as session:
        # The abandoned historical run is retained; only the new generation imports.
        assert session.query(ProcessingRun).filter_by(job_id=live["job"]).count() == 2


def test_actual_queued_cancellation_blocks_consumer_import(live):
    queue(live)
    dispatch(live)
    with live["connect"]() as session:
        ingest.cancel_job(session, live["ctx"], live["job"])
    _, log = live["start"]("civictrace.workers.main")
    wait_for(lambda: live["job"] in log.read_text(encoding="utf-8"), timeout=20)
    with Session(live["owner"]) as session:
        assert session.get(ProcessingJob, live["job"]).state == "canceled"
        assert session.query(ProcessingRun).filter_by(job_id=live["job"]).count() == 0
        assert session.query(Page).filter_by(source_version_id=live["version"]).count() == 0
    assert_original(live)


def test_actual_grant_revocation_blocks_consumer_before_native_processing(live):
    target = {
        **live,
        "ctx": ActorContext(live["target"], live["workspace"], live["case"]),
        "connect": lambda: live["connect"](live["target"]),
    }
    queue(target)
    dispatch(target)
    with live["connect"]() as session:
        cases.set_membership(
            session, live["ctx"], live["case"], live["target"], "investigator", "revoked"
        )
    _, log = live["start"]("civictrace.workers.main")
    wait_for(lambda: target["job"] in log.read_text(encoding="utf-8"), timeout=20)
    with Session(live["owner"]) as session:
        assert session.get(ProcessingJob, target["job"]).attempts == 0
        assert session.query(ProcessingRun).filter_by(job_id=target["job"]).count() == 0
        assert session.query(Page).filter_by(source_version_id=target["version"]).count() == 0
    assert_original(target)


def test_actual_timeout_attempt_budget_cannot_be_reset_by_retry(live):
    queue(live)
    code = """
import runpy
from civictrace.application import processing
real = processing.invoke
def force_real_timeout(request, **kwargs):
    return real(request, timeout=0.001, **kwargs)
processing.invoke = force_real_timeout
runpy.run_module('civictrace.workers.main', run_name='__main__')
"""
    worker, _ = live["start"]("", code=code)
    for attempt in range(1, 4):
        dispatch(live)
        wait_for(lambda: job_state(live)["state"] == "failed")
        assert job_state(live)["attempts"] == attempt
        assert job_state(live)["error"] == "sandbox_timeout"
        if attempt < 3:
            with live["connect"]() as session:
                # Generic upload retry intentionally refuses parser/security failures.
                with pytest.raises(ingest.IngestError):
                    ingest.retry_job(session, live["ctx"], live["job"])
            # A rejected request rolls back its transaction-bound grant. The next
            # authorized command uses a fresh request-scoped session, as HTTP does.
            with live["connect"]() as session:
                run = (
                    session.query(ProcessingRun)
                    .filter_by(job_id=live["job"])
                    .order_by(ProcessingRun.created_at.desc())
                    .first()
                )
                # Use the actual authorize/enqueue part of bounded run-retry; the
                # real consumer executes every native attempt in this drill.
                processing._prepare_retry_run(session, live["ctx"], run.id)
    with live["connect"]() as session:
        run = session.query(ProcessingRun).filter_by(job_id=live["job"]).first()
        with pytest.raises(processing.ProcessingError) as failure:
            processing._prepare_retry_run(session, live["ctx"], run.id)
        assert failure.value.code == "processing_attempts_exhausted"
    assert job_state(live)["attempts"] == 3 and worker.poll() is None
    with Session(live["owner"]) as session:
        assert session.query(Page).filter_by(source_version_id=live["version"]).count() == 0
        assert session.query(ProcessingRun).filter_by(job_id=live["job"]).count() == 3
    assert_original(live)


def test_fixture_guard_cannot_stop_a_different_service(live):
    state = copy.deepcopy(live["services"])
    state["redis"]["id"] = state["postgres"]["id"]
    forged = Path(state["root"]) / "forged-test-state.json"
    forged.write_text(json.dumps(state), encoding="utf-8")
    forged.chmod(0o600)
    with pytest.raises(ValueError):
        action(forged, "redis", "stop")
    assert live["client"].ping()
