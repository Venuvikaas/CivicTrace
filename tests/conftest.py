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
