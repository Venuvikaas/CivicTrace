"""Worker transport cannot invent principals/scopes or initialize a database."""

from __future__ import annotations

import importlib
import sqlite3
from pathlib import Path

import dramatiq
import pytest
from dramatiq.brokers.stub import StubBroker

from civictrace.domain.identity import DomainError
from civictrace.infrastructure.worker_db import worker_sessions


@pytest.mark.parametrize("operation", ["process_ingest", "process_extract", "process_ocr"])
def test_legacy_queue_payloads_fail_before_database_access(
    operation: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "must-not-be-created.sqlite"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database.as_posix()}")
    dramatiq.set_broker(StubBroker())  # Delivery infrastructure only; no mocked authorization.
    actors = importlib.import_module("civictrace.workers.actors")
    arguments = ("untrusted-job", "untrusted-secret-bytes", "name.pdf", "application/pdf")
    if operation != "process_ingest":
        arguments = ("untrusted-source",)
    with pytest.raises(DomainError, match="Legacy unscoped worker operation disabled") as error:
        getattr(actors, operation).fn(*arguments)
    assert "untrusted-secret" not in str(error.value)
    assert not database.exists()


def test_worker_requires_explicit_existing_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(DomainError):
        worker_sessions()
    database = tmp_path / "absent.sqlite"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database.as_posix()}")
    with pytest.raises(DomainError):
        worker_sessions()
    assert not database.exists()


def test_worker_file_connection_never_initializes_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "existing.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE sentinel (value TEXT)")
        connection.execute("INSERT INTO sentinel VALUES ('unchanged')")
    before = database.read_bytes()
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database.as_posix()}")
    factory = worker_sessions()
    with factory() as session:
        from sqlalchemy import text

        assert session.execute(text("SELECT value FROM sentinel")).scalar_one() == "unchanged"
        assert session.execute(
            text("SELECT name FROM sqlite_master WHERE type = 'table'")
        ).all() == [("sentinel",)]
    assert database.read_bytes() == before
