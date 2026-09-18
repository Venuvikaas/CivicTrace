"""Shared Phase 1 test harness: SQLite + TestClient with dependency override."""

from __future__ import annotations

import os

os.environ["AUTH_MODE"] = "fake"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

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


def headers_for(subject: str, issuer: str = "test-issuer") -> dict[str, str]:
    return {"x-test-issuer": issuer, "x-test-subject": subject}
