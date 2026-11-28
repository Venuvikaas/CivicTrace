"""Local startup checks use disposable files, never developer databases."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from apps.api.readiness import core_readiness
from scripts import local_dev


def test_missing_database_readiness_does_not_create_file(tmp_path: Path, monkeypatch):
    path = tmp_path / "absent.db"
    monkeypatch.setenv("CIVICTRACE_STORE_PATH", str(tmp_path))
    monkeypatch.setenv("CIVICTRACE_STORE", "filesystem")
    with Session(create_engine(f"sqlite:///{path.as_posix()}")) as session:
        ok, checks, detail = core_readiness(session)
    assert not ok and checks["database"] == "database_missing"
    assert "init-db" in detail and not path.exists()


def test_missing_schema_returns_actionable_diagnostic(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CIVICTRACE_STORE_PATH", str(tmp_path))
    monkeypatch.setenv("CIVICTRACE_STORE", "filesystem")
    with Session(create_engine("sqlite://")) as session:
        ok, checks, detail = core_readiness(session)
    assert not ok and checks["database"] == "schema_missing"
    assert "existing databases" in detail


def test_new_database_and_refusal_to_overwrite_it(tmp_path: Path, monkeypatch):
    path = tmp_path / "local.db"
    monkeypatch.setattr(local_dev, "LOCAL", tmp_path)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path.as_posix()}")
    monkeypatch.setenv("CIVICTRACE_STORE", "filesystem")
    monkeypatch.setenv("CIVICTRACE_STORE_PATH", str(tmp_path / "store"))
    local_dev.init_database()
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(local_dev.LocalDevError, match="NOT initialized"):
        local_dev.init_database()
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    try:
        with Session(engine) as session:
            ok, checks, _ = core_readiness(session)
        assert ok and checks["database"] == checks["object_storage"] == "ok"
    finally:
        engine.dispose()


def test_init_refuses_postgres_before_connecting(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://localhost/p0_test")
    with pytest.raises(local_dev.LocalDevError, match="separate authorization"):
        local_dev.init_database()


def test_env_file_read_without_overwriting_process_or_file(tmp_path: Path, monkeypatch):
    env = tmp_path / ".env"
    content = "AUTH_MODE=oidc\nDATABASE_URL=sqlite:///selected.db\n"
    env.write_text(content)
    # setdefault additions must not leak to other tests.
    monkeypatch.setattr(local_dev.os, "environ", dict(local_dev.os.environ))
    monkeypatch.setenv("AUTH_MODE", "fake")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    for name in (
        "CIVICTRACE_STORE",
        "CIVICTRACE_STORE_PATH",
        "CIVICTRACE_OCR",
        "NEXT_PUBLIC_API_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    local_dev.configure_environment(env)
    assert local_dev.os.environ["AUTH_MODE"] == "fake"
    assert local_dev.os.environ["DATABASE_URL"] == "sqlite:///selected.db"
    assert env.read_text() == content


@pytest.mark.parametrize(
    "url",
    [
        "/api/v1",
        "file:///api/v1",
        "http://example.org/api/v1",
        "http://user:secret@127.0.0.1/api/v1",
    ],
)
def test_invalid_nonlocal_api_base_rejected(url: str):
    with pytest.raises(local_dev.LocalDevError, match="loopback"):
        local_dev.local_base(url, api=True)


def test_smoke_needs_explicit_write_authorization():
    with pytest.raises(local_dev.LocalDevError, match="confirm-write"):
        local_dev.smoke(
            "http://127.0.0.1:8000/api/v1", "http://127.0.0.1:3000", confirm_write=False
        )


def test_health_503_for_missing_schema(client, tmp_path: Path, monkeypatch):
    from apps.api.deps import get_session
    from apps.api.main import app

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    def empty_session():
        with Session(engine) as session:
            yield session

    previous = app.dependency_overrides[get_session]
    monkeypatch.setenv("CIVICTRACE_STORE", "filesystem")
    monkeypatch.setenv("CIVICTRACE_STORE_PATH", str(tmp_path))
    app.dependency_overrides[get_session] = empty_session
    try:
        response = client.get("/api/v1/health/ready")
        assert response.status_code == 503
        assert response.json()["checks"]["database"] == "schema_missing"
        assert "init-db" in response.json()["detail"]
    finally:
        app.dependency_overrides[get_session] = previous
        engine.dispose()


def test_missing_dependencies_explain_setup(monkeypatch):
    monkeypatch.setattr(local_dev.importlib.util, "find_spec", lambda _: None)
    with pytest.raises(local_dev.LocalDevError, match="local_dev.py setup"):
        local_dev.require_dependencies()


def test_missing_store_is_not_created(tmp_path: Path, monkeypatch):
    from tests.conftest import TestingSession

    store = tmp_path / "missing-store"
    monkeypatch.setenv("CIVICTRACE_STORE", "filesystem")
    monkeypatch.setenv("CIVICTRACE_STORE_PATH", str(store))
    with TestingSession() as session:
        ok, checks, detail = core_readiness(session)
    assert not ok and checks["object_storage"] == "store_unavailable"
    assert "CIVICTRACE_STORE_PATH" in detail and not store.exists()


def test_db_outage_details_are_actionable_and_safe(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CIVICTRACE_STORE", "filesystem")
    monkeypatch.setenv("CIVICTRACE_STORE_PATH", str(tmp_path))
    with Session(create_engine("sqlite://")) as session:

        def unavailable(*args, **kwargs):
            raise OperationalError("SELECT 1", {}, Exception("driver-private-details"))

        monkeypatch.setattr(session, "execute", unavailable)
        ok, checks, detail = core_readiness(session)
    assert not ok and checks["database"] == "database_unavailable"
    assert "DATABASE_URL" in detail and "doctor" in detail
    assert "driver-private-details" not in detail


def test_missing_explicit_env_file_never_falls_back(tmp_path: Path, monkeypatch, capsys):
    missing = tmp_path / "missing.env"
    monkeypatch.setattr(
        local_dev.sys, "argv", ["local_dev.py", "init-db", "--env-file", str(missing)]
    )
    assert local_dev.main() == 1
    assert "Selected environment file does not exist" in capsys.readouterr().err
    assert not missing.exists()
