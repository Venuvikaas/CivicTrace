"""Real Dramatiq producer semantics with a stub transport, not Redis evidence."""

from __future__ import annotations

import json
from uuid import uuid4

import pytest
from dramatiq.brokers.stub import StubBroker

from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.delivery_broker import BrokerPublisher, queue_publisher


class StreamTransport:
    def __init__(self):
        self.entries = []

    def xadd(self, stream, fields, **kwargs):
        self.entries.append((stream, fields, kwargs))
        return b"1000-1"


def test_processing_wire_contains_only_the_persisted_job_id():
    broker, client = StubBroker(), StreamTransport()
    publisher = BrokerPublisher(broker, client)
    job, event = str(uuid4()), str(uuid4())
    receipt = publisher(
        event,
        "source",
        {
            "processing_job_id": job,
            "workspace_id": "not-queue-authority",
            "actor_id": "not-queue-authority",
        },
    )
    raw = broker.queues["default"].get_nowait()
    payload = json.loads(raw)
    assert payload["actor_name"] == "process_job"
    assert payload["args"] == [job] and payload["kwargs"] == {}
    assert "not-queue-authority" not in raw.decode()
    assert receipt.event_id == event and receipt.message_id == payload["message_id"]
    assert client.entries == []


def test_audit_notification_receipt_requires_an_actual_transport_call():
    client = StreamTransport()
    receipt = BrokerPublisher(StubBroker(), client)("event", "case", {"audit_event_id": "audit"})
    assert receipt.message_id == "1000-1"
    assert len(client.entries) == 1
    assert client.entries[0][1]["event_id"] == "event"
    assert json.loads(client.entries[0][1]["payload"]) == {"audit_event_id": "audit"}


@pytest.mark.parametrize(
    "url", ["", "redis://remote.test:6379", "https://broker.test", "rediss://[synthetic-secret"]
)
def test_missing_or_insecure_production_broker_never_falls_back(url, monkeypatch):
    monkeypatch.setenv("CIVICTRACE_ENV", "production")
    monkeypatch.setenv("REDIS_URL", url)
    with pytest.raises(IntegrityError) as error:
        queue_publisher()
    assert error.value.status == 503
    assert "synthetic-secret" not in str(error.value)


@pytest.mark.parametrize("module", ["civictrace.workers.main", "civictrace.workers.dispatcher"])
@pytest.mark.parametrize("existing", [False, True])
def test_service_startup_failure_creates_no_database_or_schema(module, existing, tmp_path):
    import os
    import sqlite3
    import subprocess
    import sys
    from pathlib import Path

    database = tmp_path / "startup.sqlite"
    if existing:
        with sqlite3.connect(database) as connection:
            connection.execute("CREATE TABLE sentinel (value TEXT)")
        before = database.read_bytes()
    environment = os.environ.copy()
    for name in list(environment):
        if name.startswith(("CIVICTRACE_", "OIDC_")) or name in {"AUTH_MODE", "REDIS_URL"}:
            environment.pop(name)
    environment.update(
        CIVICTRACE_ENV="test",
        AUTH_MODE="fake",
        DATABASE_URL=f"sqlite:///{database.as_posix()}",
        REDIS_URL="rediss://[synthetic-secret]",
    )
    result = subprocess.run(  # noqa: S603 -- fixed interpreter and allowlisted module params
        [sys.executable, "-B", "-m", module],
        cwd=Path(__file__).resolve().parents[1],
        env=environment,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 1
    assert "unavailable; details withheld" in result.stdout
    assert "started" not in result.stdout
    assert "synthetic-secret" not in result.stdout + result.stderr
    if existing:
        assert database.read_bytes() == before
    else:
        assert not database.exists()


@pytest.mark.parametrize("job_id", [None, "", False, 0, "not-a-uuid"])
def test_invalid_explicit_job_envelope_never_becomes_an_audit_notification(job_id):
    client = StreamTransport()
    broker = StubBroker()
    with pytest.raises(IntegrityError):
        BrokerPublisher(broker, client)("event", "source", {"processing_job_id": job_id})
    assert client.entries == [] and "default" not in broker.queues
