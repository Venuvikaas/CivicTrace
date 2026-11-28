"""Shared test harness: SQLite + TestClient with dependency override."""

from __future__ import annotations

import os

os.environ["AUTH_MODE"] = "fake"
os.environ["CIVICTRACE_ENV"] = "test"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import civictrace.infrastructure.models_ai  # noqa: F401 — register tables
import civictrace.infrastructure.models_claims  # noqa: F401 — register tables
import civictrace.infrastructure.models_control  # noqa: F401 — register tables
import civictrace.infrastructure.models_corpus  # noqa: F401 — register tables
import civictrace.infrastructure.models_export  # noqa: F401 — register tables
import civictrace.infrastructure.models_processing  # noqa: F401 — register tables
import civictrace.infrastructure.models_reconcile  # noqa: F401 — register tables
import civictrace.infrastructure.models_retrieval  # noqa: F401 — register tables
import civictrace.infrastructure.models_review  # noqa: F401 — register tables
import civictrace.infrastructure.models_semantic  # noqa: F401 — register tables
from apps.api.deps import get_session
from apps.api.main import app
from civictrace.infrastructure.models_identity import Base

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
Base.metadata.create_all(engine)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)


def _override_session():  # type: ignore[no-untyped-def]
    s = TestingSession()
    try:
        yield s
    finally:
        s.close()


app.dependency_overrides[get_session] = _override_session


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture()
def store_dir(tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv("CIVICTRACE_STORE_PATH", str(tmp_path / "store"))
    return tmp_path / "store"


def headers_for(subject: str, issuer: str = "test-issuer") -> dict[str, str]:
    return {"x-test-issuer": issuer, "x-test-subject": subject}


@pytest.fixture(autouse=True, scope="module")
def explicit_synthetic_processing(request):  # type: ignore[no-untyped-def]
    """Legacy synthetic regressions opt into UNCONFINED processing, not OS evidence.

    The trusted harness pins each generated request digest before dispatch. Strict
    policy/attack tests do not use this fixture. No HTTP input can enable this in
    an application deployment; those require explicit operator-configured pins.
    """
    if request.module.__name__ in {
        "tests.test_processing_boundary",
        "tests.test_linux_processing_isolation",
        "tests.test_linux_processing_output_rejection",
        "tests.test_real_service_recovery",
        "tests.test_browser_identity_linux",
        "tests.test_packaged_browser_identity_linux",
        "tests.test_packaged_browser_journey_linux",
        "tests.test_web_image_identity_linux",
        "tests.test_physical_postgres_recovery",
        "tests.test_native_table_geometry",
    }:
        yield
        return
    import json
    import threading

    from civictrace.application import processing
    from civictrace.infrastructure import processing_runner as runner

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setenv("CIVICTRACE_PROCESSING_ISOLATION", "unsafe-synthetic")
    monkeypatch.setenv("CIVICTRACE_UNSAFE_PROCESSING_ACK", runner.UNSAFE_ACK)
    monkeypatch.setenv("CIVICTRACE_PROCESSING_FIXTURE_SHA256", "[]")
    real_profile = runner.profile
    lock = threading.Lock()

    def pinned_profile(value):  # type: ignore[no-untyped-def]
        if os.environ.get("CIVICTRACE_PROCESSING_ISOLATION") == "unsafe-synthetic":
            with lock:
                pins = json.loads(os.environ["CIVICTRACE_PROCESSING_FIXTURE_SHA256"])
                if value.binding.input_sha256 not in pins:
                    pins.append(value.binding.input_sha256)
                monkeypatch.setenv("CIVICTRACE_PROCESSING_FIXTURE_SHA256", json.dumps(pins))
        return real_profile(value)

    monkeypatch.setattr(runner, "profile", pinned_profile)
    monkeypatch.setattr(processing, "isolation_profile", pinned_profile)
    try:
        yield
    finally:
        monkeypatch.undo()
