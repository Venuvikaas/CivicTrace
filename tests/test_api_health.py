"""Phase 0 API tests: health liveness/readiness split, version, Problem Details, correlation IDs."""

from __future__ import annotations

from fastapi.testclient import TestClient

from apps.api.main import app

client = TestClient(app, raise_server_exceptions=False)


def test_live_ok():
    r = client.get("/api/v1/health/live")
    assert r.status_code == 200
    assert r.json() == {"status": "alive"}
    assert r.headers["x-correlation-id"]


def test_ready_distinguishes_dependencies(tmp_path, monkeypatch):
    monkeypatch.setenv("CIVICTRACE_STORE", "filesystem")
    monkeypatch.setenv("CIVICTRACE_STORE_PATH", str(tmp_path))
    r = client.get("/api/v1/health/ready")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ready"
    assert set(body["checks"]) == {"database", "redis", "object_storage"}
    assert body["checks"]["database"] == body["checks"]["object_storage"] == "ok"


def test_version():
    r = client.get("/api/v1/health/live", headers={"x-correlation-id": "test-123"})
    assert r.headers["x-correlation-id"] == "test-123"
    v = client.get("/api/v1/version").json()
    assert v["api"] == "v1" and "version" in v


def test_problem_details_on_404():
    r = client.get("/api/v1/nope")
    assert r.status_code == 404
    body = r.json()
    assert {"code", "detail", "correlationId", "status"} <= set(body)
